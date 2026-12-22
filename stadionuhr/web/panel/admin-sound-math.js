// Pure helpers of Admin > Sounds (admin-sound*.js), no DOM, tested under node (tests/admin_sounds_183_check.mjs).
import {fold} from './player-math.js';

/** The rows of a long list that have to exist for the scroll position: [from, to) with ``over`` rows of reserve on both sides. */
export function windowRange({scrollTop, viewH, rowH, count, over = 4}) {
  if (count <= 0 || rowH <= 0) return {from: 0, to: 0};
  const from = Math.max(0, Math.floor(scrollTop / rowH) - over);
  const to = Math.min(count, Math.ceil((scrollTop + viewH) / rowH) + over);
  return {from: Math.min(from, count), to: Math.max(from, to)};
}

/** What a playlist entry shows: title, artist, start point and length of the played part (ms), from its tile and its library sound. */
export function entryOf(tile, snd) {
  const title = (tile && tile.label) || (snd && (snd.title || snd.name)) || '-';
  const artist = snd && snd.artist && (!tile || tile.kind !== 'effect') ? snd.artist : '';
  const start = (tile && tile.start_ms) || 0;
  const full = snd && snd.duration_ms != null ? snd.duration_ms : null;
  const end = tile && tile.end_ms != null ? tile.end_ms : full;
  const length = end == null ? null : Math.max(0, end - start);
  return {title, artist, start, length, missing: !!tile && !!tile.sound_id && !snd};
}

/** The game events in the server's order: the keys of the board's ``events`` (sound/board.py EVENTS), so an event the server adds
 * (Sieg, Postgame, issue #349) gets its row without a change here. */
export const eventNames = board => Object.keys(board?.events || {});

/** An event's readable name for an event without its own label: "post_game" -> "Post game". */
export const plainEventName = ev => { const s = String(ev).replace(/_/g, ' ').trim(); return s ? s[0].toUpperCase() + s.slice(1) : '-'; };

/** The events a playlist plays at (as the list of the event or as its youth list, issue #425), in the order of ``events`` (the board's event names). */
export const eventsOf = (board, playlistId) => Object.keys(board.events || {}).filter(e => board.events[e]?.playlist_id === playlistId || board.events[e]?.youth_playlist_id === playlistId);

/** Library sounds or tiles that match every word of ``query`` in the fields ``pick`` returns (accents and umlauts folded). */
export function filterBy(items, query, pick) {
  const words = fold(query).split(/\s+/).filter(Boolean);
  if (!words.length) return items;
  return items.filter(it => { const hay = fold(pick(it).filter(Boolean).join(' ')); return words.every(w => hay.includes(w)); });
}

export {moved} from './player-math.js';

/** Hockey-online import is offered only for a StadionUhr that is connected to hockey-online (the relay is paired). */
export const importConfigured = relay => !!relay && (relay.paired === true || (!!relay.state && relay.state !== 'unpaired' && relay.state !== 'ended'));
