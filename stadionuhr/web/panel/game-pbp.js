// The Verlauf view of the Spiel page on wide screens (1280x800 and up, #269, #279): the game's play-by-play (pbp.js, compact) between
// the two teams' keys, newest event on top, following the newest event. A tap on a local row opens Edit and Delete over it, as
// hockey-online's list does; Edit is the row's edit sheet, Delete asks first. The element is hidden by CSS (game-pbp.css) in the
// Zeitnehmer view (the classic layout), outside the wide window and in pregame and postgame; there it holds no list and fetches
// nothing (the window is WIDE, the same as the media query in game-pbp.css).
import {api, h, state, t} from './core.js';
import {pbpList} from './pbp.js';
import {deleteRow, journalKey, listNotes, rowSheet} from './verlauf.js';

export const WIDE = '(min-width: 1200px) and (min-height: 790px)';

export function gamePbp() {
  let rows = [], rowsKey = null, seen = null, looks = null, loading = false, again = false;
  const pbp = pbpList({compact: true, newestFirst: true, actions: {edit: r => rowSheet(r, refresh, {del: false}), del: r => deleteRow(r, refresh)}});
  const notes = listNotes();   // the score hint and the journal-error line of the Verlauf sub view, on top of the list
  const el = h('section.g-pbp', {'aria-label': t('vl.title')}, ...notes.els);   // the list is in it only while it is shown (the Verlauf view has its own .pbp)
  async function refresh() {
    if (loading) { again = true; return; }
    loading = true;
    const k = seen;
    try { rows = (await api('/api/history', undefined, {quiet: true})).rows; rowsKey = k; } catch { /* keep the last list */ }
    loading = false;
    looks = null; pbp.set(rows, state);
    if (last) notes.update(last, rows, rowsKey);
    if (again) { again = false; refresh(); }
  }
  let keys = null, last = null;
  // the clock card's key row (Uhr stellen, Verlauf, Licht) joins the top band in the wide layout; Verlauf is hidden there (CSS), so Uhr stellen and light stay on the right
  const place = wide => {
    if (!keys) return;
    const home = wide ? keys.card.parentElement : keys.card;
    if (keys.ctl.parentElement !== home) { if (wide) home.insertBefore(keys.ctl, keys.card); else home.prepend(keys.ctl); }
  };
  function update(s) {
    last = s;
    const wide = !!el.getClientRects().length;
    place(wide);
    if (wide) notes.update(s, rows, rowsKey);
    if (!wide) { seen = null; pbp.el.remove(); return; }   // not in the layout: no list, no requests
    if (!pbp.el.isConnected) { el.append(pbp.el); looks = null; }
    const look = [s.home?.color, s.guest?.color, s.home?.short, s.guest?.short].join('|');
    if (look !== looks) { looks = look; pbp.set(rows, s); }     // team colours and names follow the board
    const key = journalKey(s);
    if (key !== seen) { seen = key; refresh(); }
  }
  const onResize = () => { if (last) update(last); };
  addEventListener('resize', onResize);
  return {el, update, attach: k => { keys = k; }, destroy: () => { removeEventListener('resize', onResize); pbp.destroy(); }};
}
