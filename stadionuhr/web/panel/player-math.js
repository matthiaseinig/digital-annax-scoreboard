// Pure helpers of the music player (player.js), no DOM, tested under node (tests/player_check.mjs).

/** Search key: lower case, accents and umlauts folded (ä, ae -> a; ß, ss -> s), so "Arzte", "Aerzte" and "Ärzte" match. */
export const fold = s => String(s ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
  .replace(/ß/g, 's').replace(/ae/g, 'a').replace(/oe/g, 'o').replace(/ue/g, 'u').replace(/ss/g, 's');

const COLLATOR = new Intl.Collator('de', {sensitivity: 'base', numeric: true});

/** Playlists (or any items with a ``name``) sorted for a picker: German collation, case-insensitive, numbers in natural order
 * ("Pause 2" before "Pause 10"). A new array; the incoming one is not touched. Items without a name sort by ``id``. */
export const byName = items => [...items].sort((a, b) => COLLATOR.compare(a.name ?? a.id ?? '', b.name ?? b.id ?? ''));

/** The picker groups in their order (issue #179): the game lists, the Eisdisco lists, the other modes' lists, the owner's own. */
export const GROUPS = ['spiel', 'eisdisco', 'weitere', 'eigene'];
/** The game events in game order: the lists bound to them sort in this order where they carry no rank (issue #179). */
// pregame, game_win and postgame (issue #349) in the order of a game: before the first faceoff, at the end, after it
export const EVENT_ORDER = ['pregame', 'goal_home', 'goal_guest', 'penalty_home', 'penalty_guest', 'timeout_home', 'timeout_guest', 'period_start', 'period_end', 'stoppage',
  'intermission', 'game_end', 'game_win', 'postgame'];
/** The place of a list bound to game events in the game order (the first of its events), or null when it is bound to none. */
const eventRank = p => {
  const at = (p?.bound || []).map(e => EVENT_ORDER.indexOf(e)).filter(i => i >= 0);
  return at.length ? Math.min(...at) : null;
};
/** The group of a playlist: ``group`` from the board (set by the music sync); without one a list bound to a game event is a game list
 * (``spiel``), every other the owner's own. */
export const groupOf = p => (GROUPS.includes(p?.group) ? p.group : eventRank(p) !== null ? 'spiel' : 'eigene');

/** Playlists in the order every picker shows them (issue #179): by group, inside a group the stored ``rank`` (the place in the music
 * sync's settings file) first, then the lists bound to game events in game order (EVENT_ORDER), then the rest alphabetically (byName).
 * A new array. */
export function orderedLists(items) {
  const ranked = it => Number.isInteger(it.rank);
  const key = it => GROUPS.indexOf(groupOf(it));
  const sorted = byName(items);          // the alphabetical order is the base: the sort below is stable
  return sorted.map((it, i) => [it, i]).sort(([a, i], [b, j]) => key(a) - key(b)
    || (ranked(a) && ranked(b) ? a.rank - b.rank : ranked(b) - ranked(a))
    || (eventRank(a) !== null && eventRank(b) !== null ? eventRank(a) - eventRank(b) : (eventRank(b) !== null) - (eventRank(a) !== null)) || i - j).map(x => x[0]);
}

/** The ordered playlists split into their groups, ``[{group, items}]``, empty groups left out (the picker's headings). */
export function groupedLists(items) {
  const out = [];
  for (const it of orderedLists(items)) {
    const g = groupOf(it);
    if (out.at(-1)?.group === g) out.at(-1).items.push(it); else out.push({group: g, items: [it]});
  }
  return out;
}

/** Library sounds (or USB files) that match every word of ``query`` in title, artist or file name. */
export function search(items, query) {
  const words = fold(query).split(/\s+/).filter(Boolean);
  if (!words.length) return items;
  return items.filter(it => {
    const hay = fold([it.title, it.artist, it.name, it.path].filter(Boolean).join(' '));
    return words.every(w => hay.includes(w));
  });
}

/** Library or USB songs by album, then track number, when any of them has a track number; else the list as it is (a curated
 * order stays). Songs without an album come last, songs without a number last in their album, ties keep the incoming order. */
export function byAlbumTrack(items) {
  const num = it => (Number.isInteger(it.track) ? it.track : null);
  if (!items.some(it => num(it) !== null)) return items;
  const key = it => [it.album ? 0 : 1, fold(it.album), num(it) ?? 1e6];
  return items.map((it, i) => [it, i, key(it)]).sort(([, i, a], [, j, b]) =>
    a[0] - b[0] || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0) || a[2] - b[2] || i - j).map(x => x[0]);
}

/** One line for a place that has room for one: "Artist - Title", or the title alone. */
export const oneLine = (title, artist) => (artist && title ? `${artist} - ${title}` : title || artist || '');

/** Pregame: the server's explicit flag (docs/SPEC.md 4.11: a fresh game until the first clock start or "Spiel beginnen"),
 * or the first period not started yet (nothing on the clock, no score, no running penalty). */
export function pregame(s) {
  if (s?.pregame?.active) return true;
  return !!s && s.period === 1 && s.phase === 'game' && s.home?.score === 0 && s.guest?.score === 0 && !s.clock?.running &&
    s.clock?.elapsed === 0 && ![...(s.home?.penalties || []), ...(s.guest?.penalties || [])].some(p => p.remaining > 0);
}

/** The game is in play: phase game, no intermission running, not
 * pregame, not Eisdisco. Only then the player's Pause is MUSIK STOPP; intermission, pregame, final (postgame), shootout,
 * Eisdisco and no game make it a plain pause. */
export function locksMusic(s) {
  if (!s || s.disco?.active || s.phase !== 'game' || s.intermission?.active) return false;
  return !pregame(s);
}

/** The game event whose playlist the Play key plays (issue #179): ``stoppage`` while a game is in play (the period runs or the clock
 * is stopped), ``intermission`` in a break, else null (pregame, postgame, Eisdisco, no game): the selected list plays there. */
export function gameEventOf(s) {
  if (!s || s.disco?.active) return null;
  if (s.phase === 'intermission' || (s.phase === 'game' && s.intermission?.active)) return 'intermission';
  if (s.phase === 'shootout') return 'stoppage';             // the shootout is part of the game
  return s.phase === 'game' && !pregame(s) ? 'stoppage' : null;
}

/** A list with a song that can play (a tile without a file does not count). */
export const playable = p => !!p?.tracks?.some(t => !t.missing);

/** The playlist bound to the game event the Play key plays (gameEventOf) among ``lists`` (the playlists' ``bound`` event names),
 * or null: then the selected list plays. Found by the binding, never by a name. */
export const gameListOf = (s, lists) => {
  const ev = gameEventOf(s);
  const l = ev && (lists || []).find(p => p.bound?.includes(ev) && playable(p));
  return l || null;
};

/** The list bound to the game event that has no playable song (then the selected list plays, and the key's label says so), or null. */
export const emptyGameListOf = (s, lists) => {
  const ev = gameEventOf(s);
  const l = ev && (lists || []).find(p => p.bound?.includes(ev));
  return l && !playable(l) ? l : null;
};

/** What Speichern sends after the list was read again (issue #179): the draft's order for the songs still on the device, the draft's
 * deletions applied (``base``: the ids when editing began, a song of it missing from ``draft`` was deleted), songs added elsewhere
 * (on the device, not in ``base``) appended at the end. */
export function mergeEdit(base, draft, device) {
  const on = new Set(device), was = new Set(base), kept = new Set(draft);
  return [...draft.filter(id => on.has(id)), ...device.filter(id => !kept.has(id) && !was.has(id))];
}

/** A game is on (issue #179): phase game after the pregame, an intermission or the shootout; not Eisdisco, not after the end. The Spiel tab shows it. */
export const gameOn = s => !!s && !s.disco?.active && (['intermission', 'shootout'].includes(s.phase) || (s.phase === 'game' && !pregame(s)));

/** Music the player's button controls is audible: a song plays and the operator has not paused it. An effect never
 * counts (a horn or jingle with bed "pause" holds the song for a moment: music.paused, but not user_paused). */
export function musicAudible(sn) {
  const m = sn?.music || {};
  return !!m.playing && !m.held && !(m.user_paused ?? m.paused);
}

/** What the Play/Pause button does (docs/SOUND.md "Transport"): under MUSIK STOPP it unlocks (the held music goes on);
 * while music is audible it pauses (in play: MUSIK STOPP, the lock with held music; otherwise a plain pause);
 * otherwise it plays (resume or start the chosen source). Returns 'unlock' | 'lock' | 'pause' | 'play'. */
export function playAction(s) {
  const sn = s?.sound;
  if (!sn) return 'play';
  if (sn.locked) return 'unlock';
  if (musicAudible(sn)) return locksMusic(s) ? 'lock' : 'pause';
  return 'play';
}

/** The icon the button shows: Pause whenever the player's music is audible (and not locked), else Play. */
export const showsPause = s => ['lock', 'pause'].includes(playAction(s));

/** Move ``from`` to ``to`` in a copy of ``list``. */
export function moved(list, from, to) {
  const o = [...list];
  const [x] = o.splice(from, 1);
  o.splice(Math.max(0, Math.min(o.length, to)), 0, x);
  return o;
}

/** The mode a state shows, as the server keys its memory (stadionuhr/modememory.py): ``disco`` / ``free`` / ``figure`` /
 * ``training`` while one of them runs, else the game mode's preset key; null without a state. */
export function modeKeyOf(s) {
  if (!s) return null;
  if (s.disco?.active) return ['free', 'figure', 'training'].includes(s.disco.kind) ? s.disco.kind : 'disco';
  return s.preset || null;
}

/** The Eisdisco kind (``disco`` / ``free`` / ``figure`` / ``training``) while one runs, else null. The start page and the Eismeister page tag
 * only this (else ""): nothing is remembered under a game mode there. The pregame page, the Musik tab and the Licht page tag
 * ``modeKeyOf`` instead (docs/SPEC.md 4.9). */
export function eisdiscKeyOf(s) {
  return s?.disco?.active ? modeKeyOf(s) : null;
}

/** The key the Musik tab tags its player pick and its master volume with (issue #29): the Eisdisco kind while one runs, else
 * the game mode's preset key only once the board has left the untouched state (a game was started, or the pregame was left
 * or its countdown touched); on the untouched board nothing is remembered (null), so the tab outside any mode never saves
 * under the last game mode. */
export function musikKeyOf(s) {
  if (!s) return null;
  if (s.disco?.active) return modeKeyOf(s);
  const cd = s.pregame?.active ? s.pregame.countdown?.state : null;       // as isPristine (start.js): a missing countdown block is untouched
  const left = !s.pristine || !s.pregame?.active || (!!cd && cd !== 'ready');
  return left ? modeKeyOf(s) : null;
}

/** The playlist a player preselects among ``shownIds``: what the running mode remembers, then the page's own first pick,
 * then the one recalled from the Musik tab, then the first list. Nothing is ever played by this. */
export function preselect(shownIds, {modePick = null, first = null, recalled = null} = {}) {
  return [modePick, first, recalled].find(id => id && shownIds.includes(id)) ?? shownIds[0] ?? null;
}

/** Whether a pick is stored for the running mode: every pick that differs from what THIS mode remembers (``modePick`` is
 * reloaded whenever the mode changes, so a pick equal to the old mode's value is still stored for the new one). */
export const needsKeep = (id, modePick) => !!id && id !== modePick;

/** The light scene the running mode offers as one tap: ``{label, uuid, on}`` when the mode remembers a scene that is still one of
 * the Licht page's scenes and its Touch button exists in the show (a button already on is not offered), else null.
 * ``scenes``: the Licht config's scene list, ``buttons``: the live show's buttons (same lookup as light.js sceneButton). */
export function sceneOffer(remembered, scenes, buttons) {
  if (!remembered) return null;
  const sc = (scenes || []).find(x => x.label === remembered);
  if (!sc) return null;
  const list = buttons || [];
  let b = sc.uuid ? list.find(x => x.uuid === sc.uuid) : null;
  if (!b) {
    const name = (sc.match || (sc.uuid ? '' : sc.label) || '').trim();
    const hits = name ? list.filter(x => String(x.label).trim() === name) : [];
    b = hits.length === 1 ? hits[0] : null;
  }
  return b && !b.on ? {label: sc.label, uuid: b.uuid, on: false} : null;
}
