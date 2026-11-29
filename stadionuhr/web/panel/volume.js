// The crescendo volume control: a wedge that grows from left to right, filled up to the value, with a big handle
// (52 px) that snaps to 5 %, and the percentage right next to the wedge. No icon and no visible label (owner: one
// volume control per page, it explains itself); the label is the aria-label. role slider with aria-valuenow and
// keyboard (arrows, Page keys, Home, End). A server value never replaces a value the user is still setting.
import {h} from './core.js';
import {keyStep, pctFromX, snap, volumeSync} from './volume-math.js';

/** crescendo(label, value 0..1, onInput(0..1)) -> {el, set(0..1)}. ``set`` (a state push) is ignored while a finger is
 * down, while the debounce holds a user value, and until the server echoes the value that was sent. */
export function crescendo(label, value, onInput) {
  let pct = snap(value * 100);
  let dragging = false, timer = null;
  const sync = volumeSync();
  const out = h('output.cres-out');
  const fill = h('i.cres-fill');
  const handle = h('span.cres-handle');
  const track = h('div.cres-track', h('div.cres-wedge', fill), handle);
  const body = h('div.cres-body', track);
  const el = h('div.cres', {role: 'slider', tabindex: '0', 'aria-label': label, 'aria-valuemin': '0', 'aria-valuemax': '100'},
    body, out);
  const paint = () => {
    el.style.setProperty('--v', pct + '%');
    el.setAttribute('aria-valuenow', String(pct));
    el.setAttribute('aria-valuetext', pct + ' %');
    out.textContent = pct + '%';
  };
  const apply = next => {
    if (next === pct) return;
    pct = next;
    sync.user(pct);
    paint();
    clearTimeout(timer);
    timer = setTimeout(() => { sync.sent(pct); onInput(pct / 100); }, 120);   // always the latest value
  };
  const at = e => { const r = track.getBoundingClientRect(); apply(pctFromX(e.clientX, r.left, r.width)); };
  body.addEventListener('pointerdown', e => {
    dragging = true;
    try { body.setPointerCapture(e.pointerId); } catch { /* synthetic events */ }
    at(e);
    e.preventDefault();
  });
  body.addEventListener('pointermove', e => { if (dragging) at(e); });
  ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(ev => body.addEventListener(ev, () => { dragging = false; }));
  el.addEventListener('keydown', e => {
    const next = keyStep(e.key, pct);
    if (next === null) return;
    e.preventDefault();
    apply(next);
  });
  paint();
  return {el, set(v) {
    const n = snap(v * 100);
    if (dragging || !sync.server(n) || n === pct) return;
    pct = n;
    paint();
  }};
}
