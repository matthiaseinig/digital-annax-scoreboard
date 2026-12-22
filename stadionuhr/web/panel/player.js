// The music player shared by the Musik tab and the Eisdisco page (docs/SOUND.md "Musik und Playlists"): one transport
// (Prev, Play/Pause, Next, Shuffle, Repeat, a wide now-playing), a source panel (a playlist: a tap on a row plays it, "Bearbeiten"
// opens the edit mode with drag handles and delete, Verwerfen or Speichern ends it; "add from the library" with search; a USB stick
// played directly; or an external device), the touch playlist picker (playlist-picker.js) and the playlist management.
// Play/Pause (player-math.js, docs/SOUND.md "Transport"): a plain pause everywhere, also while the game is in play (issue #372:
// no MUSIK STOPP; the next clock stop starts the stoppage music). It shows Pause whenever the player's music is audible; effects
// never change it. Play on a USB queue resends the queue: the server
// resumes the same queue where it stood. While a game is on, Play plays the list bound to the stoppage event (in play) or to the
// intermission event (in a break), whatever list is selected (player-math.js gameListOf); elsewhere the selected list.
import {api, confirmDialog, h, openDialog, state, t, toast, ui} from './core.js';
import {icon} from './icons.js';
import {trackDrag} from './list-drag.js';
import {byAlbumTrack, fold, emptyGameListOf, gameEventOf, gameListOf, mergeEdit, modeKeyOf, musicAudible, needsKeep, orderedLists, playAction, preselect, search} from './player-math.js';
import {playlistPicker} from './playlist-picker.js';
import {openMusicSearch} from './music-search.js';
import {bluetoothBox} from './bluetooth.js';
import {mmssMs, soundCall} from './sound.js';
import {coverEl, coverThumb} from './cover.js';

const LAST = 'stadionuhr.player.playlist';
const remember = id => { try { localStorage.setItem(LAST, id); } catch { /* private mode */ } };
/** The playlist the player starts on next time it is drawn (after an update: the one selected before, never played). */
export const rememberPlaylist = id => remember(id);
export const recalled = () => { try { return localStorage.getItem(LAST); } catch { return null; } };
const trackLine = tr => [tr.title || tr.name || tr.path?.split('/').pop() || '-', tr.artist || ''];

// The players that are built, by the route of their page (``musicPlayer({route})``: sound, eismeister, disco, free, figure, training;
// the page's destroy clears the entry). The top bar reads the selection of the player of the current route while it is on the page
// (isConnected); on any other route the live snapshot decides.
const mounted = new Map();
const mountedFor = route => { const p = route && mounted.get(route); return p && p.el.isConnected ? p : null; };
const PLAY_CALL = {phone: '/api/sound/external/playpause', pause: '/api/sound/player/pause', play: '/api/sound/player/play'};

// The playlists with their event bindings (``bound``) as last read: the Play key needs the stoppage and the intermission list on every
// page, also where no player is mounted (the top bar). A mounted player hands its list over on every reload; elsewhere it is read
// at most every 30 s while a game is on, and always fresh at the tap (``playerToggle``).
let gameLists = [];
let gameListsAt = 0;
let gameListsBusy = false;
const GAME_LISTS_MS = 30000;
const setGameLists = lists => { gameLists = lists; gameListsAt = Date.now(); };
async function loadGameLists() {
  if (gameListsBusy) return;
  gameListsBusy = true;
  try { setGameLists(await api('/api/sound/playlists', undefined, {quiet: true})); } catch { /* the last list stays */ } finally { gameListsBusy = false; }
}
const staleGameLists = s => !!gameEventOf(s) && !gameListsBusy && Date.now() - gameListsAt > GAME_LISTS_MS;

/** The connected Bluetooth phone is what Play/Pause controls: the live snapshot says a phone is connected and no own music is
 * audible (own music has priority, docs/SOUND.md "Eine Musikquelle zur Zeit"). With a mounted player's selection the phone must be
 * the selected source; without one (the top bar off the page of a player) the phone counts while it plays or while no own track is loaded. */
function phoneTarget(sn, local) {
  const bt = sn.bluetooth;
  if (!bt?.connected || musicAudible(sn)) return false;
  if (local) return local.sel.kind === 'external';
  return !!bt.playing || !(sn.music?.playing || sn.music?.held);
}

/** The one decision behind the player's Play/Pause (the Musik tab's main button, the Eisdisco and Eismeister players' and the top
 * bar's): ``{pause, disabled, action, body}``. ``local`` is a mounted player's selection ({sel, ext(), playUsb}), or null.
 * 1. The Bluetooth phone (phoneTarget): AVRCP play/pause, its state from the snapshot; a player without AVRCP controls is disabled.
 * 2. The player: audible music pauses (a plain pause, also while the game is in play: no MUSIK STOPP since issue #372);
 *    otherwise, while a game is on, the list bound to the stoppage or the intermission event plays (gameListOf, not the selected list; a USB queue or phone the operator chose stays); else the local selection plays (the
 *    playlist, the USB queue), and without one Play resumes the server's current source (``{}``). A selected phone that is not
 *    connected disables it, so does missing sound. ``name`` is the list a Play would start (for the label), when known. */
function decide(s, local, lists = gameLists) {
  const sn = s?.sound;
  if (!sn) return {pause: false, disabled: true, action: null};
  const act = playAction(s);
  if (phoneTarget(sn, local)) return {pause: !!sn.bluetooth.playing, disabled: !!local && !local.ext()?.controls, action: 'phone'};
  const disabled = !sn.available;
  if (act === 'pause') return {pause: true, disabled, action: 'pause'};
  if (local?.sel.kind === 'external') return {pause: false, disabled: true, action: null};
  if (local?.sel.kind === 'usb') return {pause: false, disabled, action: 'usb'};
  const game = gameListOf(s, lists);
  if (game) return {pause: false, disabled, action: 'play', body: {playlist_id: game.id}, name: game.name};
  const own = local?.name?.();
  const empty = emptyGameListOf(s, lists);       // the game's list has no playable song: the selected list plays and the label says so
  const name = empty ? (own ? t('player.playFallback', {name: own, event: empty.name}) : t('player.playFallbackNone', {event: empty.name})) : own;
  return {pause: false, disabled, action: 'play', body: local?.sel.id ? {playlist_id: local.sel.id} : {}, name};
}

// ``own``: a player's own selection (its main button); ``page``: the top bar's current route (the player of that page counts only there)
const localOf = ({own = null, page = null} = {}) => own || mountedFor(page);

/** What the player's Play/Pause button shows: ``{pause, disabled, name}`` (decide; ``name``: the list Play starts, for the label).
 * ``where``: ``{own}`` or ``{page}`` (localOf). */
export function playerButton(s, where) {
  if (staleGameLists(s)) loadGameLists().then(() => ui.playerChanged?.());
  const {pause, disabled, name} = decide(s, localOf(where));
  return {pause, disabled, name: pause ? undefined : name};
}

/** The label of the Play/Pause button: Pause, or Play with the name of the list it starts. */
export const playLabel = ({pause, name}) => (pause ? t('player.pause') : name ? t('player.playNamed', {name}) : t('player.play'));

/** What a tap on the player's Play/Pause does: decide on the state at tap time, then its one call (or the USB queue). */
export async function playerToggle(where) {
  const local = localOf(where);
  if (gameEventOf(state) && !phoneTarget(state?.sound || {}, local)) { await loadGameLists(); ui.playerChanged?.(); }     // the binding as it is now, and the label with it
  const d = decide(state, local);
  if (d.disabled || !d.action) return;
  if (d.action === 'usb') return local.playUsb(0);
  return soundCall(PLAY_CALL[d.action], d.body || {}).catch(() => {});
}

/** Library picker with search (title, artist, file name; umlauts folded). ``done(ids)`` gets the chosen sound ids. */
export async function addFromLibrary(have, done) {
  let sounds = [];
  try { sounds = (await api('/api/sound/library', undefined, {quiet: true})).sounds; } catch { /* empty list */ }
  const free = byAlbumTrack(sounds.filter(s => !have.has(s.id)));
  const picked = new Set();
  openDialog({
    title: t('player.addTitle'), className: 'dialog-wide',
    body: (el, close) => {
      const ok = h('button.btn.btn-large.btn-primary', {disabled: true, onclick: () => { close(); done(free.filter(s => picked.has(s.id)).map(s => s.id)); }}, h('span', t('player.addOk', {n: 0})));
      const list = h('div.pl-add-list');
      const q = h('input.pl-search', {type: 'search', placeholder: t('player.search'), 'aria-label': t('player.search'), oninput: () => fill()});
      const fill = () => {
        const hits = search(free, q.value);
        list.replaceChildren(...(hits.length ? hits.map(s => {
          const [title, artist] = trackLine(s);
          const row = h('button.pl-add-row', {'aria-pressed': String(picked.has(s.id)), onclick: () => {
            if (picked.has(s.id)) picked.delete(s.id); else picked.add(s.id);
            row.setAttribute('aria-pressed', String(picked.has(s.id)));
            ok.disabled = !picked.size;
            ok.firstChild.textContent = t('player.addOk', {n: picked.size});
          }}, icon('check', 22), coverEl('sm', s.id, s.cover_v), h('span.pa-text', h('span.pa-title', title), h('span.pa-artist', artist || (s.title ? s.name : ''))), h('span.pa-time', mmssMs(s.duration_ms)));
          return row;
        }) : [h('p.muted', t(sounds.length ? 'player.noHits' : 'player.libraryEmpty'))]));
      };
      fill();
      el.append(h('div.pl-search-row', icon('search', 22), q), list, h('div.pl-add-actions', ok));
    },
  });
}

/** "Duplizieren" (issue #447): the server copies the list in one step ("<name> (Kopie)"), then the name is offered for change.
 * Resolves with the copy's view (with the new name when it was changed); null when the copy could not be made (the error toast was shown).
 * Cancelling the name dialog keeps the name the server gave. The caller reloads its lists and opens the copy. */
export async function duplicatePlaylist(id) {
  let view;
  try { view = await soundCall('/api/sound/playlists/' + encodeURIComponent(id) + '/clone', {}); } catch { return null; }
  const name = await new Promise(resolve => openDialog({
    title: t('player.cloneName'), className: 'dialog-small', onClose: r => resolve(typeof r === 'string' ? r : null),
    body: (el, close) => {
      const input = h('input.text-input.pl-clone-name', {type: 'text', maxlength: '60', 'aria-label': t('player.cloneName')});
      input.value = view.name;
      el.append(input, h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')),
        h('button.btn.btn-large.btn-blue.pl-clone-save', {onclick: () => close(input.value.trim())}, t('common.save'))));
      input.focus(); input.select();
    },
  }));
  if (name && name !== view.name) {
    try { view = await soundCall('/api/sound/playlists/' + encodeURIComponent(view.id), {name}, {method: 'PUT'}); } catch { /* the copy keeps its name */ }
  }
  return view;
}

/** The playlist management: create, rename, delete. ``changed()`` reloads the lists. */
export function managePlaylists(lists, changed) {
  openDialog({
    title: t('player.manageTitle'), className: 'dialog-wide',
    body: (el) => {
      const rows = h('div.pm-list');
      const draw = items => rows.replaceChildren(...items.map(p => {
        const name = h('input.pm-name', {value: p.name, 'aria-label': t('player.rename'), maxlength: '60'});
        const save = h('button.btn', {onclick: async () => {
          if (!name.value.trim() || name.value.trim() === p.name) return;
          await soundCall('/api/sound/playlists/' + encodeURIComponent(p.id), {name: name.value.trim()}, {method: 'PUT'}).catch(() => {});
          draw(orderedLists(await changed()));
        }}, icon('check', 20), h('span', t('common.save')));
        const del = h('button.btn.pm-del', {'aria-label': t('player.delete', {name: p.name}), onclick: async () => {
          const warn = p.bound?.length ? ' ' + t('player.deleteBound') : '';
          if (!(await confirmDialog(t('player.deleteConfirm', {name: p.name}) + warn, {danger: true, ok: t('common.delete')}))) return;
          await soundCall('/api/sound/playlists/' + encodeURIComponent(p.id), undefined, {method: 'DELETE'}).catch(() => {});
          draw(orderedLists(await changed()));
        }}, icon('trash', 20));
        return h('div.pm-row', icon('list', 22), name, h('span.pm-meta', t('player.count', {n: p.tracks.length}) +
          (p.bound?.length ? ' · ' + t('player.boundTo') : '')), save, del);
      }));
      const fresh = h('input.pm-name', {placeholder: t('player.newName'), 'aria-label': t('player.newName'), maxlength: '60'});
      const create = h('button.btn.btn-primary', {onclick: async () => {
        if (!fresh.value.trim()) return;
        await soundCall('/api/sound/playlists', {name: fresh.value.trim()}).catch(() => {});
        fresh.value = '';
        draw(orderedLists(await changed()));
      }}, icon('plus', 20), h('span', t('player.create')));
      draw(orderedLists(lists));
      el.append(rows, h('div.pm-new', fresh, create), h('p.muted.pm-hint', t('player.backupHint')));
    },
  });
}

/** The player: {transport, panel, update(s)}. The page places both. ``first``: the playlist id a page starts on (Freier Lauf:
 * its own list) instead of the one remembered from the Musik tab; such a page does not overwrite that memory.
 * The running mode's own memory (GET /api/mode-memory, issue #20) wins over both: the playlist picked the last time this
 * mode ran is preselected (never played), and every pick is stored for the mode (PUT /api/mode-memory) under the key ``tag(state)``
 * names (default ``modeKeyOf``; the Eismeister passes ``eisdiscKeyOf``: it tags only a running Eisdisco kind, else "").
 * ``route``: the route of the page that shows this player (sound, eismeister, disco, free, figure, training); the top bar's Play/Pause
 * follows its selection while that route is shown, and the page calls ``destroy()`` when it is left. ``extra``: elements that join the
 * transport keys (the Musik tab's volume key). */
export function musicPlayer({first = null, tag = modeKeyOf, route = null, extra = [], search: withSearch = false, headExtra = []} = {}) {
  const firstId = () => (typeof first === 'function' ? first(state) : first);     // a page that changes mode (Eismeister) passes a function
  let lists = [];
  let usb = {volumes: [], files: [], shuffle: false, repeat: true};
  let ext = null;
  const sel = {kind: 'playlist', id: null};
  let modePick = null;    // the playlist the running mode remembers
  let lastMode;           // the mode the picker shows; when it changes the new mode's memory is read (mode()'s reload)

  // ---- transport ----
  const srcLabel = h('div.tp-source');
  const title = h('div.tp-title');
  const artist = h('div.tp-artist');
  const time = h('div.tp-time');
  const bar = h('i');
  const cov = coverThumb('lg');     // the cover of the song that plays: left of its text, above it on the Musik page (docs/SOUND.md "Titelbilder")
  const now = h('div.tp-now.cv-row', h('div.cv-cell', cov.el), h('div.cv-text', srcLabel, title, artist, h('div.tp-bar', bar), time));
  const tb = (name, key, onclick) => h('button.btn.btn-large.tp-btn', {'aria-label': t(key), title: t(key), onclick}, icon(name, 32));
  const prev = tb('prev', 'player.prev', () => skip('prev'));
  const play = h('button.btn.btn-large.tp-btn.tp-play', {onclick: () => playerToggle({own})});
  const next = tb('skip', 'player.next', () => skip('next'));
  const shuffle = tb('shuffle', 'player.shuffle', () => mode('shuffle'));
  const repeat = tb('repeat', 'player.repeat', () => mode('repeat'));
  const transport = h('section.card.transport', now, h('div.tp-buttons', prev, play, next, shuffle, repeat, ...extra));
  const own = {sel, ext: () => ext, playUsb, name: () => current()?.name, el: transport};     // this player's selection (decide's ``local``)

  const current = () => lists.find(p => p.id === sel.id) || null;
  function skip(dir) {
    if (sel.kind === 'external') return soundCall('/api/sound/external/' + dir, {}).catch(() => {});
    return soundCall('/api/sound/player/' + dir, {}).catch(() => {});
  }
  async function mode(which) {
    if (sel.kind === 'usb') { usb[which] = !usb[which]; paintModes(); return; }
    const p = current();
    if (!p) return;
    await put(p.id, {[which]: !p[which]});
  }
  async function put(id, body) {
    try {
      const d = await soundCall('/api/sound/playlists/' + encodeURIComponent(id), body, {method: 'PUT'});
      lists = lists.map(p => (p.id === d.id ? d : p));
      if (!lists.some(p => p.id === d.id)) lists.push(d);
      drawList();
    } catch { /* toast shown */ }
  }
  /** Appends a library song to a playlist (PUT add_sound_ids); rejects after the error toast. */
  async function addSound(id, soundId) {
    const d = await soundCall('/api/sound/playlists/' + encodeURIComponent(id), {add_sound_ids: [soundId]}, {method: 'PUT'});
    lists = lists.map(p => (p.id === d.id ? d : p));
    drawList();
  }
  const usbShown = () => byAlbumTrack(search(usb.files, usbQuery.value));     // the list as shown, also what plays and imports
  function playUsb(from) {
    const files = usbShown();
    if (!files.length || !usb.volumes.length) return;
    const paths = [...files.slice(from), ...files.slice(0, from)].map(f => f.path);
    return soundCall('/api/sound/player/play', {usb: {volume: usb.volumes[0].path, paths, shuffle: usb.shuffle, repeat: usb.repeat}}).catch(() => {});
  }
  const paintModes = () => {
    const p = sel.kind === 'usb' ? usb : current();
    shuffle.setAttribute('aria-pressed', String(!!p?.shuffle));
    repeat.setAttribute('aria-pressed', String(p ? p.repeat !== false : true));
  };

  // ---- source panel ----
  const picker = playlistPicker({label: t('player.playlist'), manage: () => managePlaylists(lists, async () => { await reload(); return lists; }),
    onPick: id => { sel.id = id; if (!firstId()) remember(id); keep(id); drawList(); }});
  function keep(id) {
    if (!needsKeep(id, modePick)) return;
    modePick = id;
    api('/api/mode-memory', {playlist: id, mode: tag(state) || ''}, {method: 'PUT', quiet: true}).catch(() => {});
  }
  /** The mode changed under the page (the Eismeister's buttons, another panel): read the new mode's memory and preselect its
   * playlist (its own default list when it remembers none). The pick of the old mode is no longer ``modePick``, so the
   * next pick is stored for the new mode even when it equals the old mode's value. */
  async function modeChanged() {
    let mem = null;
    try { mem = await api('/api/mode-memory', undefined, {quiet: true}); } catch { /* the default list stays */ }
    modePick = mem?.playlist || null;
    sel.id = null;
    endEdit();
    drawList();
  }
  const count = h('span.muted.pl-count');
  const addBtn = h('button.btn', {'aria-label': t('player.add'), title: t('player.add'), onclick: () => { const p = current(); if (p) addFromLibrary(new Set(p.tracks.map(x => x.sound_id)), ids => put(p.id, {add_sound_ids: ids})); }},
    icon('plus', 22), h('span', t('player.add')));
  // the edit mode (issue #179): "Bearbeiten" opens it, nothing reaches the device until "Speichern"; "Verwerfen" restores the list
  const editBtn = h('button.btn.pl-edit', {'aria-label': t('player.edit'), title: t('player.edit'), onclick: () => beginEdit()}, icon('edit', 22), h('span', t('player.edit')));
  const cloneBtn = h('button.btn.pl-clone', {'aria-label': t('player.clone'), title: t('player.clone'), onclick: () => cloneCurrent()}, icon('copy', 22), h('span', t('player.clone')));
  const discardBtn = h('button.btn.pl-discard', {hidden: true, 'aria-label': t('player.discard'), title: t('player.discard'), onclick: () => { endEdit(); drawList(); }}, icon('back', 22), h('span', t('player.discard')));
  const saveBtn = h('button.btn.btn-blue.pl-save', {hidden: true, 'aria-label': t('common.save'), title: t('common.save'), onclick: () => saveEdit()}, icon('check', 22), h('span', t('common.save')));
  let draft = null;       // the tile ids in the order and with the deletions of the edit mode (null: normal mode)
  let base = [];          // the tile ids when the edit mode began (a song of it missing from the draft was deleted)
  const syncHint = h('p.muted.pl-sync-hint', {hidden: true}, t('player.syncHint'));
  const rows = h('ol.pl-list');
  const empty = h('p.muted.pl-empty', t('player.empty'));
  // ``headExtra``: the page's own keys in the list's header, after the list's keys, hidden in the edit mode (the Musik tab: Playlisten für Ereignisse, issue #350)
  const plBox = h('div.pl-box', h('div.pl-head', count, addBtn, editBtn, cloneBtn, discardBtn, saveBtn, ...headExtra), syncHint, h('div.pl-scroll', rows, empty));
  let revealed = null;    // the tile the list was last scrolled to: the song that plays is kept in view once per song, so a manual scroll stays
  const usbQuery = h('input.pl-search', {type: 'search', placeholder: t('player.search'), 'aria-label': t('player.search'), 'data-autosave': true, oninput: () => drawUsb()});
  const usbRows = h('ol.pl-list');
  const usbImport = h('button.btn', {onclick: async () => {
    const files = usbShown();
    if (!files.length || !usb.volumes.length) return;
    try {
      const r = await soundCall('/api/sound/usb/import', {volume: usb.volumes[0].path, paths: files.map(f => f.path)}, {timeout: 300000});
      toast(t('player.usbImported', {n: r.added.length}), r.rejected.length ? 'bad' : 'good');
    } catch { /* toast shown */ }
  }}, icon('download', 22), h('span', t('player.usbImport')));
  const usbBox = h('div.pl-box', {hidden: true}, h('div.pl-head', h('span.pl-usb-label', icon('usb', 22), h('span.usb-name')), h('div.pl-search-row', icon('search', 20), usbQuery), usbImport),
    h('div.pl-scroll', usbRows));
  // the external source: Bluetooth (pairing, known phones, AVRCP) (bluetooth.js)
  const bt = bluetoothBox({onLeave: () => setSource('playlist'), changed: e => { ext = e; update(state); }});
  const extBox = bt.el;
  const tab = (key, ic, kind) => h('button.btn.src-tab', {'aria-pressed': 'false', 'aria-label': t(key), title: t(key), dataset: {kind}, onclick: () => setSource(kind)}, icon(ic, 22), h('span', t(key)));
  const tabs = {playlist: tab('player.srcPlaylists', 'list', 'playlist'), usb: tab('player.srcUsb', 'usb', 'usb')};
  tabs.usb.hidden = true;
  const connect = h('button.btn.src-connect', {'aria-label': t('player.connect'), title: t('player.connect'), onclick: () => setSource('external')}, icon('bluetooth', 22), h('span', t('player.connect')));
  // [Playlists][dropdown][USB-Stick]: one joined group, so the dropdown visibly belongs to the Playlists source; it is hidden for USB
  const group = h('div.src-group', {role: 'group', 'aria-label': t('player.source')}, tabs.playlist, picker.el, tabs.usb);
  // the search over the whole library (issue #257, the Musik page only): right of the source group
  const searchBtn = withSearch ? h('button.btn.src-search', {type: 'button', 'aria-label': t('player.searchAll'), title: t('player.searchAll'),
    onclick: () => openMusicSearch({current, add: (id, soundId) => addSound(id, soundId)})}, icon('search', 22), h('span', t('player.searchBtn'))) : null;
  const panel = h('section.card.player-panel', h('div.src-tabs', group, searchBtn, connect), plBox, usbBox, extBox);

  function setSource(kind) {
    sel.kind = kind;
    plBox.hidden = kind !== 'playlist';
    usbBox.hidden = kind !== 'usb';
    extBox.hidden = kind !== 'external';
    picker.el.hidden = kind !== 'playlist';
    if (kind !== 'playlist') endEdit();
    for (const [k, b] of Object.entries(tabs)) b.setAttribute('aria-pressed', String(k === kind));
    connect.setAttribute('aria-pressed', String(kind === 'external'));
    if (kind === 'usb') loadUsbFiles();
    if (kind === 'external') loadExternal();
    paintModes();
    update(state);
  }

  /** The numbers follow the rows' order, while dragging and after a delete. */
  const renumber = () => [...rows.children].forEach((r, i) => { const n = r.querySelector('.pl-num'); if (n) n.textContent = String(i + 1); });

  function drag(handle, row) {
    handle.addEventListener('pointerdown', e => {
      row.classList.add('dragging');
      trackDrag(e, {
        box: rows.closest('.pl-scroll'),
        onMove: ev => {
          for (const other of [...rows.children]) {
            if (other === row) continue;
            const r = other.getBoundingClientRect();
            if (ev.clientY > r.top && ev.clientY < r.bottom) {
              const below = ev.clientY > r.top + r.height / 2;
              const after = row.compareDocumentPosition(other) & Node.DOCUMENT_POSITION_FOLLOWING;
              if (after && below) other.after(row); else if (!after && !below) other.before(row);
              renumber();
              break;
            }
          }
        },
        onEnd: () => {
          row.classList.remove('dragging');
          draft = [...rows.children].map(r => r.dataset.tile);       // kept in the draft only: Speichern sends it
          renumber();
        },
      });
    });
  }

  /** Duplizieren: the copy becomes the picked list (shown, not played; remembered like any pick). */
  async function cloneCurrent() {
    const p = current();
    if (!p || cloneBtn.disabled) return;
    cloneBtn.disabled = true;
    try {
      const d = await duplicatePlaylist(p.id);
      if (!d) return;
      await reload();
      sel.id = d.id; if (!firstId()) remember(d.id); keep(d.id);
      drawList();
    } finally { cloneBtn.disabled = !current(); }
  }
  function beginEdit() {
    const p = current();
    if (!p || !p.tracks.length) return;
    draft = p.tracks.map(x => x.tile_id);
    base = [...draft];
    drawList();
  }
  function endEdit() { draft = null; }
  /** Speichern: read the list again and merge (mergeEdit: the draft's order and deletions, songs added elsewhere at the end), then one PUT.
   * Edit mode ends only after the save worked; on a failure the draft stays open and says what happened. */
  async function saveEdit() {
    const p = current();
    if (!p || !draft) return;
    saveBtn.disabled = discardBtn.disabled = true;
    try {
      let fresh;
      try { fresh = await api('/api/sound/playlists', undefined, {quiet: true}); } catch { toast(t('player.saveKept'), 'bad'); return; }
      lists = fresh;
      setGameLists(fresh);
      const now = fresh.find(x => x.id === p.id);
      if (!now) { toast(t('player.saveGone'), 'bad'); endEdit(); return; }
      const device = now.tracks.map(x => x.tile_id);
      const ids = mergeEdit(base, draft, device);
      if (ids.join() !== device.join()) {
        try {
          const d = await soundCall('/api/sound/playlists/' + encodeURIComponent(p.id), {tile_ids: ids}, {method: 'PUT'});
          lists = lists.map(x => (x.id === d.id ? d : x));
        } catch { toast(t('player.saveKept'), 'bad'); return; }       // the draft stays open (the server's reason was shown)
      }
      endEdit();
    } finally {
      saveBtn.disabled = discardBtn.disabled = false;
      drawList();
    }
  }
  /** A tap on a row plays that song of the list now (the server goes on after it). */
  const playTile = (p, tr) => soundCall('/api/sound/player/play', {playlist_id: p.id, tile_id: tr.tile_id}).catch(() => {});

  function drawList() {
    const shown = orderedLists(lists);     // every list, also the ones bound to game events (group Spiel): the owner may pick and play them by hand
    if (!shown.some(p => p.id === sel.id)) sel.id = preselect(shown.map(p => p.id), {modePick, first: firstId(), recalled: recalled()});
    picker.set(shown, sel.id);
    const p = current();
    if (!p) endEdit();
    const byTile = new Map((p ? p.tracks : []).map(x => [x.tile_id, x]));
    if (draft) draft = draft.filter(id => byTile.has(id));      // a song removed elsewhere leaves the draft
    const tracks = draft ? draft.map(id => byTile.get(id)) : (p ? p.tracks : []);
    const editing = !!draft;
    count.textContent = t('player.count', {n: tracks.length});
    empty.hidden = tracks.length > 0;
    addBtn.disabled = !p;
    addBtn.hidden = editing;
    editBtn.hidden = cloneBtn.hidden = editing;
    cloneBtn.disabled = !p;
    for (const el of headExtra) el.hidden = editing;
    editBtn.disabled = !p || !p.tracks.length;
    discardBtn.hidden = saveBtn.hidden = !editing;
    syncHint.hidden = !(editing && Number.isInteger(p?.rank));     // a list of the settings file: the next sync puts its order back
    picker.setDisabled(editing);                                // another list only after Verwerfen or Speichern
    plBox.classList.toggle('editing', editing);
    rows.replaceChildren(...tracks.map((tr, i) => {
      const [ttl, art] = trackLine(tr);
      const text = [h('span.pl-num', String(i + 1)), coverEl('sm', tr.sound_id, tr.cover), h('span.pl-text', h('span.pl-title', ttl), h('span.pl-artist', art)),
        h('span.pl-time', tr.missing ? t('sound.noFile') : mmssMs(tr.duration_ms))];
      if (editing) {
        const handle = h('span.pl-handle', {role: 'img', 'aria-label': t('player.drag')}, icon('grip', 24));
        const row = h('li.pl-row.editing' + (tr.missing ? '.missing' : ''), {dataset: {tile: tr.tile_id}}, handle, ...text,
          h('button.btn.btn-small.pl-btn.pl-del', {'aria-label': t('player.remove', {name: ttl}), title: t('player.remove', {name: ttl}),
            onclick: () => { draft = draft.filter(id => id !== tr.tile_id); drawList(); }}, icon('trash', 20)));
        drag(handle, row);
        return row;
      }
      const play = () => { if (!tr.missing) playTile(p, tr); };
      return h('li.pl-row' + (tr.missing ? '.missing' : ''), {dataset: {tile: tr.tile_id}, tabindex: tr.missing ? null : '0', role: 'button',
        'aria-label': t('player.playSong', {name: ttl}), onclick: play, onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); play(); } }}, ...text);
    }));
    paintModes();
    update(state);
  }

  /** Scrolls the list (never the page) so the playing row is inside it, centred when it was out of view. */
  function reveal(row) {
    const box = row.closest('.pl-scroll');
    const r = row.getBoundingClientRect(), b = box.getBoundingClientRect();
    if (r.top >= b.top && r.bottom <= b.bottom) return;
    box.scrollTop += (r.top - b.top) - (b.height - r.height) / 2;
  }

  function drawUsb() {
    const files = usbShown();
    usbRows.replaceChildren(...files.map((f, i) => {
      const [ttl, art] = trackLine(f);
      return h('li.pl-row.pl-usb-row', {dataset: {tile: 'usb:' + f.path}, onclick: () => playUsb(i)},
        h('span.pl-num', String(i + 1)), h('span.pl-text', h('span.pl-title', ttl), h('span.pl-artist', art || f.path)), icon('play', 22));
    }));
    if (!files.length) usbRows.append(h('li.muted', t(usb.files.length ? 'player.noHits' : 'player.usbEmpty')));
  }
  async function loadUsb() {
    try { usb.volumes = (await api('/api/sound/usb', undefined, {quiet: true})).volumes || []; } catch { usb.volumes = []; }
    tabs.usb.hidden = !usb.volumes.length;
    if (!usb.volumes.length && sel.kind === 'usb') setSource('playlist');
    usbBox.querySelector('.usb-name').textContent = usb.volumes[0]?.label || '';
  }
  async function loadUsbFiles() {
    if (!usb.volumes.length) return;
    try { usb.files = (await api('/api/sound/usb/files?volume=' + encodeURIComponent(usb.volumes[0].path), undefined, {quiet: true})).files || []; } catch { usb.files = []; }
    drawUsb();
  }
  const loadExternal = () => bt.refresh();
  async function reload() {
    try { lists = await api('/api/sound/playlists', undefined, {quiet: true}); setGameLists(lists); } catch { lists = []; }
    drawList();
  }

  // a page's player (route) also repaints the top bar's button (its selection decides there while it is on the page)
  function update(s) {
    paint(s);
    if (route) ui.playerChanged?.();
  }
  function paint(s) {
    const mk = modeKeyOf(s);
    if (s && lastMode !== undefined && mk !== lastMode) modeChanged();
    if (s) lastMode = mk;
    const sn = s?.sound;
    const external = sel.kind === 'external';
    transport.classList.toggle('external', external);
    if (external) {
      bt.update(s);
      const np = ext?.now_playing;
      const on = !!ext?.source;
      const name = ext?.bluetooth?.connected?.name || 'Bluetooth';
      srcLabel.textContent = on ? t('player.extSource', {name}) : t('player.extNone');
      title.textContent = np?.title || (on ? t('player.extConnected') : t('player.extWaiting'));
      artist.textContent = np?.artist || '';
      time.textContent = '';
      bar.style.width = '0';
      cov.set('', false);
      const pb = playerButton(s, {own});     // the phone's live play state comes with the snapshot (no request per change)
      for (const b of [prev, next]) b.disabled = !ext?.controls;
      play.disabled = pb.disabled;
      shuffle.disabled = repeat.disabled = true;
      play.replaceChildren(icon(pb.pause ? 'pause' : 'play', 40));
      play.classList.toggle('is-pause', pb.pause);
      play.setAttribute('aria-label', t(pb.pause ? 'player.pause' : 'player.play'));
      return;
    }
    shuffle.disabled = repeat.disabled = false;
    if (!sn) return;
    const m = sn.music || {};
    const pl = sn.player || {};
    const mine = pl.tile_id && m.tile_id === pl.tile_id;
    const src = pl.source === 'usb' ? t('player.srcUsb') : (lists.find(p => p.id === pl.playlist_id)?.name || current()?.name || '');
    srcLabel.textContent = (mine || m.playing) ? (mine ? src : t('sound.nowPlaying')) : src;
    const tr = mine && pl.source !== 'usb' ? lists.flatMap(p => p.tracks).find(x => x.tile_id === m.tile_id) : null;
    const uf = mine && pl.source === 'usb' ? usb.files.find(f => 'usb:' + f.path === m.tile_id) : null;   // tags as listed
    title.textContent = m.playing || m.held ? (tr?.title || uf?.title || m.name || '-') : (sn.available ? t('sound.nothingPlaying') : t('sound.unavailable'));
    artist.textContent = tr?.artist || uf?.artist || m.artist || '';
    cov.set(m.playing || m.held ? m.sound_id : '', m.cover);
    time.textContent = m.held ? t('sound.heldAt', {time: mmssMs(m.pos_ms)}) : m.playing ? mmssMs(m.pos_ms) + (m.dur_ms ? ' / ' + mmssMs(m.dur_ms) : '') + (m.paused ? ' · ' + t('sound.paused') : '') : '';
    bar.style.width = m.pos_ms != null && m.dur_ms ? Math.max(0, Math.min(100, (m.pos_ms / m.dur_ms) * 100)) + '%' : '0';
    const pb = playerButton(s, {own});
    const pause = pb.pause;
    play.replaceChildren(icon(pause ? 'pause' : 'play', 40));
    play.classList.toggle('is-pause', pause);
    play.setAttribute('aria-label', playLabel(pb));
    play.title = play.getAttribute('aria-label');
    play.disabled = pb.disabled;
    prev.disabled = next.disabled = !sn.available;
    let playingRow = null;
    for (const r of [...rows.children, ...usbRows.children]) {
      const on = !!mine && r.dataset?.tile === m.tile_id;
      r.classList?.toggle('playing', on);
      if (on) playingRow = r;
    }
    if (!playingRow) revealed = null;
    else if (revealed !== m.tile_id && !playingRow.closest('[hidden]')) { revealed = m.tile_id; reveal(playingRow); }
    if (sn.error === 'usb_gone' && sel.kind === 'usb') loadUsb();
  }

  if (route) mounted.set(route, own);
  setSource('playlist');
  const ready = api('/api/mode-memory', undefined, {quiet: true}).then(m => { modePick = m?.playlist || null; }, () => {})
    .then(() => Promise.all([reload(), loadUsb()]));
  // the page left: the top bar no longer reads this player (and does not keep it alive)
  function destroy() {
    if (mounted.get(route) !== own) return;
    mounted.delete(route);
    ui.playerChanged?.();
  }
  return {transport, panel, update, ready, fold, destroy};
}
