// "The pregame of a picked mode is open" (#208): the server has no flag for it (a fresh board after a reset and a freshly picked mode look
// the same), so the panel remembers, for this browser tab, that a mode was picked on the Start page. It ends with the pregame (the first
// faceoff, a mode page) and is asked for on every state, so it never outlives it. The Start page shows its red bar and the Spiel tab is lit.
const KEY = 'stadionuhr.pregame.picked';

/** A mode was picked on the Start page: its pregame is open until the game starts. */
export function markPregamePicked() {
  try { sessionStorage.setItem(KEY, '1'); } catch { /* no storage: no bar */ }
}

/** True while the pregame of a picked mode is open (state ``s``). */
export function pregameOpen(s) {
  const on = !!s?.pregame?.active && !s?.disco?.active && s.phase === 'game';
  try {
    if (!on) { sessionStorage.removeItem(KEY); return false; }
    return sessionStorage.getItem(KEY) === '1';
  } catch { return false; }
}
