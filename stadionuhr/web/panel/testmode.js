// Testmodus (#223), the part every screen shares: the banner under the top bar and the lock for HUPE and START while
// state.test_mode.active. The device sends nothing by itself then, so the keys that would send stay in place, greyed; a tap says why.
// The test page itself is admin-testmode.js.
import {$, h, onState, state, t, toast} from './core.js';
import {icon} from './icons.js';

export const testActive = s => !!(s === undefined ? state : s)?.test_mode?.active;

let on = testActive();
// The marked keys are found in the page when the test mode toggles, never kept in a list: a list held every HUPE and START key
// of every page mounted since the start (it was emptied only on a toggle), and with each key its whole removed page, its
// listeners and closures. After hours of use the panel answered taps slowly (#317).
const KEY_ATTR = 'data-tm-key';

function paint(el) {
  el.classList.toggle('tm-locked', on);
  if (on) el.setAttribute('aria-disabled', 'true'); else el.removeAttribute('aria-disabled');
}

onState(s => {
  const next = testActive(s);
  if (next === on) return;
  on = next;
  document.querySelectorAll(`[${KEY_ATTR}]`).forEach(paint);
});

/** Marks a key that would send (HUPE, START): greyed and answering with the hint while the test mode is on. A press never reaches
 * the key's own handlers (capture phase). Returns the element. */
export function markTestLocked(el) {
  const isKey = e => e.key === ' ' || e.key === 'Enter';
  const stop = e => { e.preventDefault(); e.stopImmediatePropagation(); };
  el.addEventListener('pointerdown', e => { if (on) stop(e); }, true);
  el.addEventListener('click', e => { if (on) { stop(e); toast(t('tm.locked'), 'bad mf-hint'); } }, true);
  el.addEventListener('keydown', e => { if (on && isKey(e)) { stop(e); if (!e.repeat) toast(t('tm.locked'), 'bad mf-hint'); } }, true);
  el.setAttribute(KEY_ATTR, '');
  paint(el);
  return el;
}

/** For handlers that are not a key (the Space shortcut): true (and the hint) while the test mode is on. */
export function testBlocks() {
  if (!on) return false;
  toast(t('tm.locked'), 'bad mf-hint');
  return true;
}

/** The banner row under the top bar (every screen, every role); the grid row comes from #app[data-testmode]. */
export function mountTestBanner() {
  const text = h('span');
  const el = h('div.tm-banner', {role: 'status', hidden: true}, icon('signal', 22), text);
  $('#tabbar').after(el);
  const sync = s => {
    const a = testActive(s);
    el.hidden = !a;
    $('#app').dataset.testmode = String(a);
    if (a) text.textContent = t('tm.banner');
  };
  onState(sync);
  sync(state);
}
