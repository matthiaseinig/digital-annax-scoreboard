// "The pregame of a picked mode is open" (#208): the server has no flag for it (a fresh board after a reset and a freshly picked mode look
// the same), so the panel remembers, for this browser tab, that a mode was picked on the Start page. It ends with the pregame (the first
// faceoff, a mode page) and is asked for on every state, so it never outlives it. The Start page shows its red bar and the Spiel tab is lit.
const KEY = 'stadionuhr.pregame.picked';

// The flag holds the state's ``pregame.discarded`` of the pick: a later "Verwerfen" (on any device) raises it (#575).
const discards = s => s?.pregame?.discarded || 0;

/** A mode was picked on the Start page: its pregame is open until the game starts. ``s``: the state after the pick. */
export function markPregamePicked(s) {
  try { sessionStorage.setItem(KEY, String(discards(s))); } catch { /* no storage: no bar */ }
}

/** The prepared game was discarded (#564): no bar any more. */
export function clearPregamePicked() {
  try { sessionStorage.removeItem(KEY); } catch { /* no storage: no bar */ }
}

/** True while the pregame of a picked mode is open (state ``s``). */
export function pregameOpen(s) {
  const on = !!s?.pregame?.active && !s?.disco?.active && s.phase === 'game';
  try {
    if (!on) { sessionStorage.removeItem(KEY); return false; }
    const at = sessionStorage.getItem(KEY);
    if (at !== null && discards(s) > Number(at)) { sessionStorage.removeItem(KEY); return false; }
    return at !== null;
  } catch { return false; }
}
