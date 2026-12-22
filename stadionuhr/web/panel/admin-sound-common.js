// Shared pieces of the Admin > Sounds tabs (admin-sound*.js). Contract: docs/SOUND.md.
// Saves go through the small calls (one playlist, one event) and update only the part of the local board that changed;
// the whole board is sent (PUT /api/sound/board) only for the tile editor and the rare "add an existing tile".
import {api, h, openDialog, t} from './core.js';
import {sound, soundCall} from './sound.js';

export const MB = 1024 * 1024;
export const fmtSize = n => (n >= 1024 * MB ? (n / 1024 / MB).toFixed(1) + ' GB' : n >= MB ? (n / MB).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB');
export const fill = (el, ...nodes) => el.replaceChildren(...nodes.flat().filter(Boolean));
// the panel itself is the browser on the Pi: audio from there would not reach the hall mixer
export const onPanel = () => !window.__panelMock?.notPanel && ['localhost', '127.0.0.1', '::1', '[::1]'].includes(location.hostname);
export const soundById = id => sound.library.sounds.find(s => s.id === id) || null;
export const soundName = id => soundById(id)?.name || '';
export const field = (label, control) => h('div.fld', h('span.field-label', label), control);

export const segs = (items, current, onPick) => {
  const row = h('div.seg-row');
  items.forEach(([v, label]) => {
    const b = h('button.btn.seg' + (v === current ? '.selected' : ''), {'aria-pressed': String(v === current), onclick: () => {
      row.querySelectorAll('.seg').forEach(x => { x.classList.toggle('selected', x === b); x.setAttribute('aria-pressed', String(x === b)); });
      onPick(v);
    }}, label);
    row.append(b);
  });
  return row;
};

export function promptDialog(title, value) {
  return new Promise(resolve => {
    openDialog({title, className: 'dialog-small', onClose: r => resolve(typeof r === 'string' ? r : null), body: (el, close) => {
      const input = h('input.text-input', {type: 'text', maxlength: 200});
      input.value = value || '';
      el.append(input, h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')),
        h('button.btn.btn-large.btn-blue', {onclick: () => close(input.value.trim())}, t('common.save'))));
    }});
  });
}

/** Multipart upload with progress (fetch cannot report it). The mock page provides its own simulation. */
export function upload(path, form, onProgress) {
  if (window.__panelMock?.upload) return window.__panelMock.upload(path, form, onProgress);
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open('POST', path);
    x.upload.onprogress = e => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    x.onerror = () => reject({status: 0, detail: null});
    x.onload = () => {
      let j = null;
      try { j = JSON.parse(x.responseText); } catch { /* not json */ }
      if (x.status >= 200 && x.status < 300) resolve(j);
      else reject({status: x.status, detail: j?.detail});
    };
    x.send(form);
  });
}

/** The whole board, sent whole (admin): the tile editor and adding an existing tile. The board is read again right before the change
 * is applied, so what another panel or a music sync changed while this page was open is not reverted. */
export async function saveBoard(mutate) {
  const b = structuredClone(await soundCall('/api/sound/board', undefined));
  mutate(b);
  sound.board = await soundCall('/api/sound/board', b, {method: 'PUT'});
  sound.libraryStale = true;
  return sound.board;
}

export const newId = (prefix, taken) => {
  let i = taken.length + 1, id;
  do { id = `${prefix}${i++}`; } while (taken.includes(id));
  return id;
};

// ---- small saves: one playlist, one event (the answer is applied to the local board, nothing else is rebuilt) ----------------
const withPlaylist = (id, fn) => ({...sound.board, playlists: sound.board.playlists.map(p => (p.id === id ? fn(p) : p))});

/** PUT /api/sound/playlists/{id} (name, tile_ids, add_sound_ids, shuffle, repeat); the local playlist follows the answer. A new tile
 * (add_sound_ids) also reads the board once, because the server made its tiles. */
export async function savePlaylist(id, body) {
  const view = await soundCall('/api/sound/playlists/' + encodeURIComponent(id), body, {method: 'PUT'});
  sound.board = withPlaylist(id, p => ({...p, name: view.name, tile_ids: view.tracks.map(x => x.tile_id), mode: view.shuffle ? 'shuffle' : 'cycle',
    repeat: view.repeat !== false}));
  // a tile this page does not know (made by add_sound_ids, or by a song another panel added to the list): read the board again
  const known = new Set(sound.board.tiles.map(x => x.id));
  if (body.add_sound_ids?.length || view.tracks.some(x => !known.has(x.tile_id))) sound.board = await api('/api/sound/board', undefined, {quiet: true});
  sound.libraryStale = true;      // "used by" of the library
  return view;
}

export async function createPlaylist(name) {
  const view = await soundCall('/api/sound/playlists', {name});
  sound.board = {...sound.board, playlists: [...sound.board.playlists, {id: view.id, name: view.name, tile_ids: [], mode: 'cycle', repeat: true}]};
  return view;
}

export async function deletePlaylist(id) {
  await soundCall('/api/sound/playlists/' + encodeURIComponent(id), undefined, {method: 'DELETE'});
  const events = Object.fromEntries(Object.entries(sound.board.events).map(([e, b]) => [e, b.playlist_id === id || b.youth_playlist_id === id ? {...b, playlist_id: b.playlist_id === id ? null : b.playlist_id, youth_playlist_id: b.youth_playlist_id === id ? null : b.youth_playlist_id} : b]));
  sound.board = {...sound.board, playlists: sound.board.playlists.filter(p => p.id !== id), events};
  sound.libraryStale = true;
}

/** PUT /api/sound/events/{event}; the playlist, auto, lead-in, combination and gap named in ``body``. The server needs the playlist with every
 * call, so unless ``body`` names one the event is read fresh first (another panel may have bound another playlist meanwhile). */
export async function saveEvent(event, body) {
  const cur = sound.board.events[event] || {playlist_id: null, auto: false};
  const fresh = 'playlist_id' in body ? cur : ((await soundCall('/api/sound/board', undefined)).events[event] || cur);
  const answer = await soundCall('/api/sound/events/' + event, {playlist_id: fresh.playlist_id, ...body}, {method: 'PUT'});
  sound.board = {...sound.board, events: {...sound.board.events, [event]: {...fresh, ...answer}}};
  return sound.board.events[event];
}

export const DEFAULT_TILE = {label: '', color: 'blue', icon: null, sound_id: null, start_ms: 0, end_ms: null, fade_in_ms: 0, fade_out_ms: 0, gain: 1,
  loop: false, kind: 'song', music_bed: 'none', stop_at_faceoff: false};
