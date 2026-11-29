// Pure rules of the trainer phone page (trainer.js, issue #29), no DOM, tested under node (tests/trainer_check.mjs).
import {preselect} from './player-math.js';

/** The music-only Eisdisco kinds a trainer phone may start and stop (stadionuhr/trainer.py TRAINER_KINDS). */
export const TRAINER_KINDS = ['training', 'free', 'figure'];
/** The playlist each of them starts on when it remembers none (the ids the panel's mode pages use). */
export const OWN_FIRST = {training: 'training', free: 'freierlauf', figure: 'eiskunstlauf'};
/** The lists that belong to a mode: an operator or admin previewing the page never counts them as "mine". */
export const MODE_LISTS = ['eisdisco', 'training', 'freierlauf', 'eiskunstlauf'];

/** The running Eisdisco kind (``disco`` / ``free`` / ``figure`` / ``training``) or null. */
export const kindOf = s => (s?.disco?.active ? s.disco.kind || 'disco' : null);

/** The board is on and idle: no mode, no game, nothing touched (the server's start gate for "Training starten", issue #75). */
export const isIdle = s => !!s && !kindOf(s) && busyOf(s) === null;

/** Why a trainer may not act now, as the server's trainer gate decides it (stadionuhr/server.py trainer_gate): ``null`` (it may), ``'disco'``
 * (Eisdisco), ``'god'`` (Gott-Modus), ``'test'`` (a test game) or ``'game'`` (anything on the board but an untouched fresh game). */
export function busyOf(s) {
  if (!s) return null;
  const kind = kindOf(s);
  if (kind) return TRAINER_KINDS.includes(kind) ? null : 'disco';
  if (s.god?.active) return 'god';
  if (s.journal?.test) return 'test';
  const cd = s.pregame?.active ? s.pregame.countdown?.state : null;
  return s.pregame?.active && s.pristine === true && (!cd || cd === 'ready') ? null : 'game';
}

/** Whether the page lets this device edit and delete the list: a trainer only the ids the server reports in ``own_playlists``
 * (GET /api/session); an operator or admin (preview) every list but the modes' own ones. */
export function isOwn(id, sess) {
  if (sess?.role === 'trainer') return Array.isArray(sess.own_playlists) && sess.own_playlists.includes(id);
  return !MODE_LISTS.includes(id);
}

/** The playlist the picker shows: what the running mode remembers (``mem`` = GET /api/mode-memory, only while it belongs to ``kind``),
 * else the mode's own list, else the first one. Without a running mode: the Training list. ``playable`` (ids of the lists with a
 * playable track, when known): an empty pick gives way to the first playable list, never an empty list while a playable one exists. */
export function pickList(ids, kind, mem, playable = null) {
  const pick = preselect(ids, {modePick: kind && mem?.mode === kind ? mem.playlist || null : null, first: OWN_FIRST[kind] || OWN_FIRST.training});
  if (!playable || playable.includes(pick)) return pick;
  return ids.find(id => playable.includes(id)) ?? pick;
}

/** ``tile_ids`` for PUT /api/sound/playlists/{id}: the tracks that stay, in order, without ``tileId``. */
export const withoutTrack = (list, tileId) => (list?.tracks || []).filter(x => x.tile_id !== tileId).map(x => x.tile_id);
