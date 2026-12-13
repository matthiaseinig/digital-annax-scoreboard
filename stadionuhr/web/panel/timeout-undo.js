// Issue #370: a timeout pressed by mistake is taken back by holding the team's Auszeit key for 2.5 s, no question asked
// (the timekeepers' feedback of 2026-12-13: in a game there is no time for dialogs). A short tap stays what it was. While held, a bar fills
// the key from the left (CSS .to-holding, its ::before, panel.css: the key's own content stays as it was); at the end POST /api/timeout/undo {team} and the toast "Auszeit
// zurückgenommen". The hold only starts when the team has a timeout to take back.
//
// The phone's Spiel page scrolls as one column: the key keeps the browser's own touch handling (no touch-action, no
// pointer capture), so a swipe that starts on the key scrolls; the browser's pointercancel, or a finger that moves
// more than SLOP_PX, ends the hold. Release, leaving the key, losing focus or the page going hidden end it too.
// After a hold that fired, the click of the same press is swallowed, so the key's tap action does not follow.
import {api, setState, state, t, toast} from './core.js';

export const UNDO_HOLD_MS = 2500;
const SLOP_PX = 12;

const live = new Set();        // the holds in progress: every one ends when the window loses focus or the page is hidden
const endAll = () => [...live].forEach(fn => fn());
window.addEventListener('blur', endAll);
document.addEventListener('visibilitychange', () => { if (document.hidden) endAll(); });

/** Makes ``btn`` (an Auszeit key of team ``side``) take the team's last timeout back when held for ``holdMs``. */
export function timeoutUndoHold(btn, side, {holdMs = UNDO_HOLD_MS} = {}) {
  let timer = null, start = null, fired = false;
  btn.classList.add('to-undo');
  btn.setAttribute('aria-description', t('game.timeoutUndoHint'));
  const undoable = () => !btn.disabled && !btn.classList.contains('mf-locked') && (state?.[side]?.timeouts_used || 0) > 0;

  function stop() {
    if (timer !== null) clearTimeout(timer);
    timer = null;
    start = null;
    live.delete(stop);
    btn.classList.remove('to-holding');
  }

  btn.addEventListener('pointerdown', e => {
    fired = false;
    if (e.button > 0 || !e.isPrimary || !undoable()) return;
    stop();
    start = {x: e.clientX, y: e.clientY, id: e.pointerId};
    btn.style.setProperty('--to-hold-ms', `${holdMs}ms`);
    btn.classList.add('to-holding');
    live.add(stop);
    timer = setTimeout(() => {
      stop();
      fired = true;
      undo();
    }, holdMs);
  });
  btn.addEventListener('pointermove', e => {
    if (start && e.pointerId === start.id && Math.hypot(e.clientX - start.x, e.clientY - start.y) > SLOP_PX) stop();
  });
  for (const ev of ['pointerup', 'pointercancel', 'pointerleave', 'blur']) btn.addEventListener(ev, stop);
  // the click of the press that fired (on a touch screen it may come a task after the pointerup); a press that ended off
  // the key has none, so the flag waits for the next press; a key's click (Enter, Space: detail 0) is never swallowed
  btn.addEventListener('click', e => {
    if (!fired) return;
    fired = false;
    if (e.detail === 0) return;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);
  btn.addEventListener('contextmenu', e => { if (start || fired) e.preventDefault(); });   // a long touch opens no menu

  async function undo() {
    try {
      setState(await api('/api/timeout/undo', {team: side}));
      toast(t('game.timeoutUndone'));
    } catch { /* api() says why (nothing to take back, several fields) */ }
  }
  return {stop};
}
