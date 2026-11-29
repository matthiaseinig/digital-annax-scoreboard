// The volume button: a speaker icon and the percentage; a tap opens a popover with the crescendo slider (volume.js). The
// popover closes on a tap outside, on Escape, and after 4 s without a touch on the slider. One shared component: the top bar
// uses it now (topbar.js), the music pages will use it too (issue #50). The caller owns the server call (onInput) and
// the state push (set), exactly like crescendo().
import {h} from './core.js';
import {icon} from './icons.js';
import {crescendo} from './volume.js';
import {volumeIcon} from './volume-math.js';

export const IDLE_MS = 4000;

/** volumeButton({label, value 0..1, onInput(0..1), idleMs}) -> {el, set(0..1), close(), destroy()}. ``set`` is the state
 * push (ignored by the slider while a finger is down); ``el`` goes into the page, the popover lives inside it. */
export function volumeButton({label, value = 0.8, onInput, idleMs = IDLE_MS} = {}) {
  let open = false, timer = null, down = false, pct = Math.round(value * 100);
  const ic = h('span.vol-btn-icon');
  const out = h('span.vol-btn-pct');
  const btn = h('button.btn.vol-btn', {type: 'button', 'aria-label': label, title: label, 'aria-haspopup': 'dialog', 'aria-expanded': 'false'}, ic, out);
  const slider = crescendo(label, value, v => { show(Math.round(v * 100)); arm(); onInput(v); });
  const pop = h('div.vol-pop', {role: 'dialog', 'aria-label': label, hidden: true}, slider.el);
  const el = h('div.vol-wrap', btn, pop);

  function show(p) {
    pct = p;
    out.textContent = p + '%';
    ic.replaceChildren(icon(volumeIcon(p), 30));
  }
  const arm = () => { clearTimeout(timer); if (open && !down) timer = setTimeout(close, idleMs); };      // never while a finger rests on the slider
  const lift = () => { down = false; arm(); };
  const outside = e => { if (!el.contains(e.target)) close(); };
  const onKey = e => { if (e.key === 'Escape') close(); };
  function place() {                       // fixed under the button (above it when the window is too low), kept inside the window
    const r = btn.getBoundingClientRect();
    const w = Math.min(360, innerWidth - 16), ph = pop.offsetHeight, gap = 6, m = 8;
    pop.style.width = w + 'px';
    pop.style.left = Math.max(m, Math.min(r.left, innerWidth - w - m)) + 'px';
    const below = r.bottom + gap, above = r.top - gap - ph;
    const top = below + ph + m <= innerHeight || above < m ? below : above;
    pop.style.top = Math.max(m, Math.min(top, innerHeight - ph - m)) + 'px';
  }
  function openPop() {
    open = true;
    pop.hidden = false;
    place();
    btn.setAttribute('aria-expanded', 'true');
    btn.classList.add('is-open');
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('keydown', onKey);
    arm();
  }
  function close() {
    if (!open) return;
    open = false;
    clearTimeout(timer);
    down = false;
    pop.hidden = true;
    btn.setAttribute('aria-expanded', 'false');
    btn.classList.remove('is-open');
    document.removeEventListener('pointerdown', outside, true);
    document.removeEventListener('keydown', onKey);
  }
  btn.addEventListener('click', () => { if (open) close(); else openPop(); });
  pop.addEventListener('pointerdown', () => { down = true; arm(); });   // any touch on the slider keeps it open
  pop.addEventListener('pointermove', arm);
  document.addEventListener('pointerup', lift);
  document.addEventListener('pointercancel', lift);
  pop.addEventListener('keydown', arm);
  show(pct);
  return {
    el,
    set(v) { slider.set(v); show(Number(slider.el.getAttribute('aria-valuenow'))); },   // the label shows what the slider shows: it ignores a push while a finger is down or until the echo of the value it sent
    close,
    destroy() { close(); document.removeEventListener('pointerup', lift); document.removeEventListener('pointercancel', lift); },
  };
}
