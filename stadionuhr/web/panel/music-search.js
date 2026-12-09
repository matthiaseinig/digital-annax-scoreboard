// The Musik search (issue #257): a search over every song of the library (not only the selected playlist). It opens the full-screen
// keyboard (osk.js openSearch) with a live results area; every result has Play (the song plays once, outside every playlist,
// POST /api/sound/player/play {sound_id}) and "Zur Playlist hinzufügen" (the selected playlist, once per song).
import {api, h, t, toast} from './core.js';
import {icon} from './icons.js';
import {coverEl} from './cover.js';
import {mmssMs, soundCall} from './sound.js';
import {openSearch} from './osk.js';
import {byAlbumTrack, search} from './player-math.js';

export const MAX_HITS = 30;
export const DEBOUNCE_MS = 120;

const trackLine = s => [s.title || s.name || '-', s.artist || (s.title ? s.name : '')];

/** openMusicSearch({current, add}): ``current()`` is the selected playlist ({id, name, tracks}) or null; ``add(playlistId, soundId)``
 * appends the song to that playlist (resolves when it is saved, rejects after its own error toast). */
export function openMusicSearch({current, add}) {
  const load = () => api('/api/sound/library', undefined, {quiet: true}).then(r => byAlbumTrack(r.sounds || []));
  let loaded = load();
  loaded.catch(() => {});                  // a failure is shown where the hits go (paint), never as "Keine Treffer"
  let timer = null, seq = 0;

  const row = (s, close) => {
    const [title, artist] = trackLine(s);
    const rowBtns = () => [...hit.querySelectorAll('button')];
    const addBtn = h('button.btn.ms-add', {type: 'button', 'aria-label': t('player.searchAdd') + ': ' + title, onclick: async () => {
      const p = current();
      if (!p) { toast(t('player.searchNoList'), 'bad'); return; }
      if (p.tracks.some(x => x.sound_id === s.id)) { toast(t('player.searchHave', {name: title, list: p.name})); return; }
      addBtn.disabled = true;
      try { await add(p.id, s.id); } catch { addBtn.disabled = false; return; }
      addBtn.replaceChildren(icon('check', 24), h('span', t('player.searchAdd')));
      toast(t('player.searchAdded', {name: title, list: p.name}));
    }}, icon('plus', 24), h('span', t('player.searchAdd')));
    const playBtn = h('button.btn.btn-blue.ms-play', {type: 'button', 'aria-label': t('player.playSong', {name: title}), onclick: async () => {
      if (playBtn.disabled) return;
      rowBtns().forEach(b => { b.disabled = true; });                  // one request per tap, a double tap sends one
      try { await soundCall('/api/sound/player/play', {sound_id: s.id}); } catch { rowBtns().forEach(b => { b.disabled = false; }); return; }      // the error toast is shown
      close();
    }}, icon('play', 24), h('span', t('player.searchPlay')));
    const info = h('div.ms-info', coverEl('sm', s.id, s.cover_v), h('span.pa-text', h('span.pa-title', title), h('span.pa-artist', artist)), h('span.pa-time', mmssMs(s.duration_ms)));
    const hit = h('div.ms-hit', {dataset: {sound: s.id}}, info, playBtn, addBtn);
    return hit;
  };

  const paint = async (value, box, ctl) => {
    const mine = ++seq;
    if (!value.trim()) { box.replaceChildren(); return; }               // an empty query shows nothing
    let all;
    try { all = await loaded; } catch {
      if (mine !== seq) return;
      box.replaceChildren(h('div.ms-error', {role: 'alert'}, h('p', t('player.searchLoadFail')),
        h('button.btn.ms-retry', {type: 'button', onclick: () => { loaded = load(); loaded.catch(() => {}); paint(value, box, ctl); }}, t('player.searchRetry'))));
      return;
    }
    const hits = search(all, value).slice(0, MAX_HITS);
    if (mine !== seq) return;                                           // a newer keystroke is already on its way
    box.replaceChildren(...(hits.length ? hits.map(s => row(s, ctl.close)) : [h('p.muted.ms-none', t('player.searchNone'))]));
  };

  openSearch({label: t('player.searchBtn'), placeholder: t('player.search'), live: (value, box, ctl) => {
    clearTimeout(timer);
    if (!value.trim()) { paint(value, box, ctl); return; }
    timer = setTimeout(() => paint(value, box, ctl), DEBOUNCE_MS);
  }});
}
