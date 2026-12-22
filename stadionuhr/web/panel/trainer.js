// The trainer phone page (/trainer, issue #29): a phone paired as trainer by the QR from the panel (trainer-pair.js) runs the music
// and the hall light, nothing else. Phone first (360 px portrait; two columns from 700 px), big touch targets for gloves
// (mode, transport, stop and volume are at least 70 px, the rest 55 px), dark like the panel.
//   * the modes Training, Freier Lauf and Eiskunstlauf: start, switch and "Beenden" (POST /api/disco, only these kinds);
//   * the music: now playing, the playlist pick (every list; the one the running mode remembers is preselected), prev, play/pause,
//     next, "Musik stoppen", the master volume (remembered per mode by the server);
//   * the hall light (a Shelly relay), "Meine Playlists" (create, fill from the library, remove tracks, delete: only the lists the
//     server reports in GET /api/session ``own_playlists``), "Titel hochladen".
// It follows the live state over the WebSocket (no MUSIK STOPP anywhere since issue #372); while a game, Eisdisco,
// Gott-Modus or a test game holds the board the server answers 409 ``trainer_busy`` and the page shows that instead of the controls.
// Every route it calls is on the trainer allow-list (stadionuhr/trainer.py); anything else would be 403.
// An unpaired device (viewer) sees only how to pair. An operator opening /trainer sees the same controls (the audits run as localhost).
import {$, api, confirmDialog, connect, h, loadLang, onState, refreshSession, session, setState, state, t, toast, ui} from './core.js';
import {watchBuild} from './build-watch.js';
import {hallButton} from './hall.js';
import {icon} from './icons.js';
import {needsKeep, orderedLists, showsPause} from './player-math.js';
import {playlistPicker} from './playlist-picker.js';
import {addFromLibrary, duplicatePlaylist} from './player.js';
import {mmssMs} from './sound.js';
import {coverEl, coverThumb} from './cover.js';
import {busyOf, isIdle, isOwn, kindOf, pickList, TRAINER_KINDS, withoutTrack} from './trainer-math.js';
import {volumeButton} from './volume-button.js';

const detailOf = e => (e?.detail && typeof e.detail === 'object' ? e.detail : null);
const MODE_ICON = {training: 'music', free: 'clock', figure: 'music'};
const enc = encodeURIComponent;

/** One call with the trainer's error handling: ``null`` after a toast with the server's German text (409 trainer_busy, 403
 * trainer_forbidden, 423 ...), a revoked device (401) goes back to the "not paired" view. */
async function act(path, body, opts = {}) {
  try {
    return await api(path, body, {quiet: true, allow: [401, 403, 404, 409, 422, 423], ...opts});
  } catch (e) {
    if (e.cancelled) return null;          // the operator said no (#442)
    const d = detailOf(e);
    if (e.status === 401) { await refreshSession().catch(() => {}); ui.onSessionChange(); return null; }
    let msg = d?.message;
    if (!msg) {
      if (e.status === 0) msg = t('err.network');
      else if (e.status === 403) msg = t('trainer.forbidden');
      else if (d?.code === 'trainer_busy') msg = t('trainer.busy');
      else msg = t('err.server', {detail: typeof e.detail === 'string' ? e.detail : String(e.message)});
    }
    toast(msg, 'bad');
    return null;
  }
}

/** The way out: a paired trainer phone has only this page (the server sends it back here), anybody else (an operator previewing it,
 * an unpaired device) gets the link to the panel's start page. */
const backLink = () => (session.role === 'trainer' ? null : h('a.btn.tr-back', {href: '/panel'}, icon('home', 24), h('span', t('tab.home'))));

// ---- the pieces ---------------------------------------------------------------------------------------------------------
function statusCard(onStart) {
  const mode = h('strong.eis-mode');
  const start = onStart ? h('button.btn.btn-large.btn-primary.tr-start', {hidden: true, onclick: onStart}, icon('play', 28), h('span', t('trainer.startTraining'))) : null;
  const el = h('section.card.eis-status.tr-status', icon('board', 30), h('div.eis-status-text', {role: 'status'}, mode), start);     // the live region is the text only, not the button
  return {el, update(s) {
    if (start) start.hidden = !(session.role === 'trainer' && isIdle(s));          // a paired trainer on an idle board only (the server answers 403 / 409 otherwise)
    const kind = kindOf(s);
    const known = TRAINER_KINDS.includes(kind);
    el.dataset.mode = kind || 'idle';
    mode.textContent = !s ? '' : kind ? t('trainer.running', {mode: t('eis.mode.' + (known ? kind : 'disco'))}) : t('trainer.noMode');
  }};
}

function modeButtons(onStart, onEnd) {
  const btn = kind => h('button.btn.btn-large.eis-btn.tr-mode.eis-' + kind, {dataset: {kind}, onclick: () => onStart(kind)},
    icon(MODE_ICON[kind], 30), h('span', t('eis.mode.' + kind)));
  const buttons = Object.fromEntries(TRAINER_KINDS.map(k => [k, btn(k)]));
  const end = h('button.btn.btn-large.btn-danger.btn-end.eis-btn.tr-mode.eis-end', {onclick: onEnd}, icon('stop', 30), h('span', t('common.end')));
  const el = h('section.card.tr-card.tr-modes', h('h2', t('trainer.modes')), h('div.tr-mode-grid', ...Object.values(buttons), end));
  return {el, update(s, off) {
    const kind = kindOf(s);
    for (const k of TRAINER_KINDS) {
      buttons[k].disabled = off || kind === k;
      buttons[k].setAttribute('aria-pressed', String(kind === k));
    }
    end.disabled = off || !TRAINER_KINDS.includes(kind);
  }};
}

// ---- the control page -----------------------------------------------------------------------------------------------------
function controlPage() {
  let lists = [], sel = null, modePick = null, lastKind, editing = null;
  const trainerRole = () => session.role === 'trainer';
  const off = s => trainerRole() && !!busyOf(s);                       // the server would answer 409 trainer_busy

  /** "Training starten" (issue #75): the server checks that the board is idle and says why not (409) if it changed meanwhile. */
  async function startTraining() {
    const s = await act('/api/trainer/training', {});
    if (s) setState(s);
  }
  const status = statusCard(startTraining);
  const busyBanner = h('div.tr-banner.tr-busy', {hidden: true, role: 'status'}, icon('clock', 28), h('span', t('trainer.busy')));

  // modes
  async function startKind(kind) {
    const now = kindOf(state);
    if (now === kind) return;
    if (now) await act('/api/sound/stop', {layer: 'music'});            // switching: the old mode's music ends first
    const s = await act('/api/disco', {active: true, kind});
    if (s) setState(s);
  }
  async function endMode() {
    const s = await act('/api/disco', {active: false});
    if (s) setState(s);
    await act('/api/sound/stop', {layer: 'music'});
  }
  const modes = modeButtons(startKind, endMode);

  // now playing and transport
  const source = h('div.tp-source');
  const title = h('div.tp-title');
  const artist = h('div.tp-artist');
  const bar = h('i');
  const time = h('div.tp-time');
  const cov = coverThumb('md');
  const now = h('div.tp-now.cv-row', cov.el, h('div.cv-text', source, title, artist, h('div.tp-bar', bar), time));
  const tb = (name, key, onclick) => h('button.btn.btn-large.tp-btn', {'aria-label': t(key), title: t(key), onclick}, icon(name, 32));
  // without a source the server would fall back to its default list (maybe empty): name the list the phone shows
  const skipBody = () => (!state?.sound?.player?.playlist_id && canStart() ? {playlist_id: sel} : {});
  const prev = tb('prev', 'player.prev', () => act('/api/sound/player/prev', skipBody()));
  const next = tb('skip', 'player.next', () => act('/api/sound/player/next', skipBody()));
  const play = h('button.btn.btn-large.tp-btn.tp-play', {onclick: async () => {
    if (showsPause(state)) { await act('/api/sound/player/pause', {}); return; }
    const why = playWhy(state);
    if (why) { toast(why, 'bad'); return; }                   // never a request the server would refuse
    await act('/api/sound/player/play', canStart() ? {playlist_id: sel} : {});     // {}: resume the paused track
  }});
  const stop = h('button.btn.btn-large.tr-wide.tr-stop', {onclick: () => act('/api/sound/stop', {layer: 'music'})}, icon('stop', 28), h('span', t('trainer.stopMusic')));
  // the touch picker (playlist-picker.js): my lists carry "(meine)", an empty one "(leer)"; "Playlists verwalten" leads to my lists below
  const picker = playlistPicker({cls: 'tr-picker', label: t('trainer.playlist'), empty: t('trainer.noLists'),
    labelOf: p => { const n = isOwn(p.id, session) ? t('trainer.playlistOwn', {name: p.name}) : p.name; return hasTracks(p) ? n : t('trainer.optEmpty', {name: n}); },
    manage: () => mine.scrollIntoView({block: 'start'}), onPick: id => {
    sel = id;
    picker.set(lists, sel);
    if (kindOf(state) && needsKeep(sel, modePick)) {          // stored for the running mode, so the next start preselects it
      modePick = sel;
      act('/api/mode-memory', {playlist: sel, mode: kindOf(state)}, {method: 'PUT'});
    }
    paintPlay(state);
  }});
  const playList = h('button.btn.btn-large.tr-wide', {onclick: () => canStart() && act('/api/sound/player/play', {playlist_id: sel})}, icon('play', 26), h('span', t('trainer.playList')));
  const volume = volumeButton({label: t('sound.volume'), onInput: v => act('/api/sound/volume', {master: v, mode: kindOf(state) || ''})});
  const why = h('p.tr-why', {role: 'status', hidden: true});
  const music = h('section.card.tr-card.tr-music', h('h2', icon('music', 24), h('span', t('trainer.music'))),
    now, h('div.tp-buttons.tr-buttons', prev, play, next), why, stop,
    h('div.field-label', t('trainer.playlist')), picker.el, playList,
    h('div.tr-vol', volume.el));

  // hall light
  const hall = hallButton();
  const hallNone = h('p.muted.tr-hall-none', t('trainer.hallNone'));
  const hallCard = h('section.card.tr-card.tr-hall', h('h2', icon('hall', 24), h('span', t('trainer.hall'))), hall.el, hallNone);

  // my playlists
  const nameIn = h('input.text-input.tr-name', {type: 'text', maxlength: '60', autocomplete: 'off', placeholder: t('trainer.newName'), 'aria-label': t('trainer.newName'),
    onkeydown: e => { if (e.key === 'Enter') create(); }});
  const rows = h('div.tr-lists');
  const none = h('p.muted.tr-none', t('trainer.mineNone'));
  const picked = h('input', {type: 'file', multiple: true, accept: 'audio/*,.mp3,.ogg,.wav,.m4a,.flac', hidden: true, onchange: e => { upload([...e.target.files]); e.target.value = ''; }});
  const uploadBtn = h('button.btn.tr-wide', {onclick: () => picked.click()}, icon('upload', 24), h('span', t('trainer.upload')));
  const mine = h('section.card.tr-card.tr-mine', h('h2', icon('list', 24), h('span', t('trainer.mine'))), h('p.muted.small', t('trainer.mineHint')),
    rows, none, h('div.tr-new', nameIn, h('button.btn.btn-primary.tr-wide', {onclick: () => create()}, icon('plus', 24), h('span', t('trainer.create')))), uploadBtn, picked);

  const loadLists = async () => { const l = await act('/api/sound/playlists'); if (l) lists = l; };
  async function reloadAll() { await loadLists(); drawPicker(); drawMine(); }
  /** The panel or another phone changed the lists since this page loaded: take them over (an emptied or filled list matters for Play). */
  async function refresh() {
    const before = JSON.stringify(lists);
    await loadLists();
    if (JSON.stringify(lists) === before) return;
    if (sel && !lists.some(p => p.id === sel)) sel = pickList(lists.map(p => p.id), kindOf(state), null, playableIds());
    drawPicker(); drawMine();
  }
  async function put(id, body) {
    const d = await act('/api/sound/playlists/' + enc(id), body, {method: 'PUT'});
    if (!d) return;
    lists = lists.map(p => (p.id === d.id ? d : p));
    drawPicker(); drawMine();
  }
  async function create() {
    const name = nameIn.value.trim();
    if (!name) { nameIn.focus(); return; }
    const d = await act('/api/sound/playlists', {name});
    if (!d) return;
    nameIn.value = '';
    await refreshSession().catch(() => {});                    // the server reports the lists this phone owns
    await loadLists();
    editing = d.id;
    drawPicker(); drawMine();
  }
  /** Duplizieren (issue #447): the copy is one of this phone's lists, opened for editing. */
  async function duplicate(p) {
    const d = await duplicatePlaylist(p.id);
    if (!d) return;
    await refreshSession().catch(() => {});
    await loadLists();
    editing = d.id;
    drawPicker(); drawMine();
  }
  async function remove(p) {
    if (!(await confirmDialog(t('trainer.deleteConfirm', {name: p.name}), {danger: true, ok: t('common.delete')}))) return;
    const r = await act('/api/sound/playlists/' + enc(p.id), undefined, {method: 'DELETE'});
    if (r === null) return;
    if (editing === p.id) editing = null;
    await refreshSession().catch(() => {});
    await loadLists();
    if (sel === p.id) sel = pickList(lists.map(x => x.id), kindOf(state), null, playableIds());
    drawPicker(); drawMine();
  }
  async function upload(files) {
    if (!files.length) return;
    const form = new FormData();
    files.forEach(f => form.append('files', f, f.name));
    uploadBtn.disabled = true;
    const r = await act('/api/sound/library/upload', undefined, {form});
    uploadBtn.disabled = false;
    if (r) toast(t('trainer.uploaded', {n: r.added?.length ?? files.length}), 'good');
  }
  const trackName = tr => tr.title || tr.name || '-';
  function editor(p) {
    const tracks = p.tracks.length ? p.tracks.map(tr => h('div.tr-track',
      coverEl('sm', tr.sound_id, tr.cover),
      h('span.tr-track-name', h('span', trackName(tr)), tr.artist ? h('small.muted', tr.artist) : null),
      h('span.tr-track-time', tr.missing ? '' : mmssMs(tr.duration_ms)),
      h('button.btn.tr-icon', {'aria-label': t('trainer.removeTrack', {name: trackName(tr)}), onclick: () => put(p.id, {tile_ids: withoutTrack(p, tr.tile_id)})}, icon('trash', 22))))
      : [h('p.muted', t('trainer.listEmpty'))];
    return h('div.tr-editor', h('div.tr-tracks', tracks),
      h('button.btn.tr-wide', {onclick: () => addFromLibrary(new Set(p.tracks.map(x => x.sound_id)), ids => put(p.id, {add_sound_ids: ids}))}, icon('plus', 24), h('span', t('trainer.addTracks'))),
      h('button.btn.tr-wide.tr-clone', {onclick: () => duplicate(p)}, icon('copy', 24), h('span', t('trainer.clone'))),
      h('button.btn.btn-danger.tr-wide', {onclick: () => remove(p)}, icon('trash', 24), h('span', t('trainer.deleteList'))));
  }
  function drawMine() {
    const own = orderedLists(lists.filter(p => isOwn(p.id, session)));
    none.hidden = own.length > 0;
    rows.replaceChildren(...own.map(p => h('div.tr-list', {dataset: {id: p.id}},
      h('div.tr-list-head', h('span.tr-list-name', h('strong', p.name), h('small.muted', t('player.count', {n: p.tracks.length}))),
        h('button.btn.tr-edit', {'aria-pressed': String(editing === p.id), onclick: () => { editing = editing === p.id ? null : p.id; drawMine(); }},
          h('span', t(editing === p.id ? 'trainer.editDone' : 'trainer.edit')))),
      editing === p.id ? editor(p) : null)));
  }
  function drawPicker() {
    picker.set(orderedLists(lists), sel && lists.some(p => p.id === sel) ? sel : null);
    paintPlay(state);
  }
  /** The mode changed (this page, the panel or another phone): read its memory and preselect its playlist. Plays nothing. */
  async function syncPick() {
    const kind = kindOf(state);
    if (kind === lastKind && lists.length) return;
    lastKind = kind;
    let mem = null;
    if (kind) { try { mem = await api('/api/mode-memory', undefined, {quiet: true}); } catch { /* the mode's own list stays */ } }
    modePick = kind && mem?.mode === kind ? mem.playlist || null : null;
    sel = pickList(lists.map(p => p.id), kind, mem, playableIds());
    drawPicker();
  }

  const hasTracks = p => p.tracks.some(x => !x.missing);
  const playableIds = () => lists.filter(hasTracks).map(p => p.id);
  const selList = () => lists.find(p => p.id === sel) || null;
  const canStart = () => { const p = selList(); return !!p && hasTracks(p); };
  /** Why the selected playlist cannot be started right now, in the trainer's words ('' when it can, or while the banners say why):
   * the page never sends a request the server refuses. Shown whenever "Playlist abspielen" is off, also while music plays. */
  function startWhy(s) {
    const sn = s?.sound;
    if (!sn || off(s)) return '';
    if (!sn.available) return t('trainer.why.unavailable');
    if (canStart()) return '';
    if (!lists.length) return t('trainer.noLists');
    const p = selList();
    return p ? t('trainer.why.empty', {name: p.name}) : t('trainer.why.noPick');
  }
  /** Play itself also works as a resume of a paused track, whatever the picker shows. */
  const playWhy = s => (s?.sound?.music?.paused && s.sound.player?.tile_id ? '' : startWhy(s));
  /** Next and previous continue the player's own source (or start the picked list when there is none). */
  function skipOk(sn) {
    if (sn?.player?.tile_id) return true;
    const src = lists.find(p => p.id === sn?.player?.playlist_id);
    return src ? hasTracks(src) : canStart();
  }

  function paintPlay(s) {
    const sn = s?.sound;
    const blocked = off(s) || !sn || !sn.available;
    const pause = showsPause(s);
    play.replaceChildren(icon(pause ? 'pause' : 'play', 40));
    play.classList.toggle('is-pause', pause);
    play.setAttribute('aria-label', t(pause ? 'player.pause' : 'player.play'));
    play.disabled = blocked || (!pause && !!playWhy(s));
    prev.disabled = next.disabled = blocked || !skipOk(sn);
    stop.disabled = blocked;
    playList.disabled = blocked || !canStart();
    picker.setDisabled(!lists.length);
    why.textContent = startWhy(s);              // '' while busy: the banner already says that
    why.hidden = !why.textContent;
  }
  function update(s) {
    if (!s) return;
    status.update(s);
    const sn = s.sound;
    const busy = off(s);
    busyBanner.hidden = !busy;
    modes.update(s, busy);
    volume.el.classList.toggle('tr-off', busy);
    volume.el.setAttribute('aria-disabled', String(busy));
    if (sn?.volume) volume.set(sn.volume.master);
    hall.update(s);
    hallCard.dataset.configured = String(!!s.hall_light?.configured);
    if (sn) {
      const m = sn.music || {};
      const pl = sn.player || {};
      const mineNow = pl.tile_id && m.tile_id === pl.tile_id;
      const tr = mineNow ? lists.flatMap(p => p.tracks).find(x => x.tile_id === m.tile_id) : null;
      source.textContent = lists.find(p => p.id === pl.playlist_id)?.name || t('trainer.nowPlaying');
      title.textContent = m.playing || m.held ? (tr?.title || m.name || '-') : (sn.available ? t('sound.nothingPlaying') : t('sound.unavailable'));
      artist.textContent = tr?.artist || m.artist || '';
      cov.set(m.playing || m.held ? m.sound_id : '', m.cover);
      time.textContent = m.held ? t('sound.heldAt', {time: mmssMs(m.pos_ms)}) : m.playing ? mmssMs(m.pos_ms) + (m.dur_ms ? ' / ' + mmssMs(m.dur_ms) : '') + (m.paused ? ' · ' + t('sound.paused') : '') : '';
      bar.style.width = m.pos_ms != null && m.dur_ms ? Math.max(0, Math.min(100, (m.pos_ms / m.dur_ms) * 100)) + '%' : '0';
    }
    paintPlay(s);
    syncPick();
  }

  const el = h('div.page.page-scroll.page-trainer',
    h('div.tr-cols',
      h('div.tr-col.tr-col-main', h('header.page-head', backLink(), h('h1', t('trainer.title'))), status.el, busyBanner, modes.el, hallCard),
      h('div.tr-col.tr-col-side', music, mine)));
  const ready = reloadAll().then(() => { lastKind = undefined; return syncPick(); });
  return {el, update, ready, refresh};
}

// ---- an unpaired device ------------------------------------------------------------------------------------------------------
function viewerPage() {
  const status = statusCard();
  const el = h('div.page.page-scroll.page-trainer.tr-viewer', h('header.page-head', backLink(), h('h1', t('trainer.title'))), status.el,
    h('section.card.tr-card.tr-pair', h('h2', icon('qr', 24), h('span', t('trainer.viewerTitle'))), h('p', t('trainer.viewerHint'))));
  return {el, update: status.update, ready: Promise.resolve()};
}

// ---- start ---------------------------------------------------------------------------------------------------------------------
const view = $('#view');
let current = null, shownRole = null;
async function render() {
  const role = session.role;
  shownRole = role;
  $('#app').dataset.role = role;
  const page = role === 'trainer' || role === 'operator' || role === 'admin' ? controlPage() : viewerPage();
  current = page;
  view.replaceChildren(page.el);
  await page.ready;
  if (current === page && state) page.update(state);
}
ui.onSessionChange = () => { if (session.role !== shownRole) render(); };
onState(s => { current?.update(s); });

async function boot() {
  for (let i = 0; ; i++) {
    try { await refreshSession(); break; } catch {
      view.textContent = 'StadionUhr: …';
      await new Promise(r => setTimeout(r, Math.min(5000, 500 * (i + 1))));
    }
  }
  await loadLang(session.language || 'de');
  document.title = t('trainer.title') + ' · StadionUhr';
  try { setState(await api('/api/state', undefined, {quiet: true})); } catch { /* the socket brings it */ }
  watchBuild();              // reload after an update, like the panel (#163)
  connect();
  await render();
  const refreshLists = () => { if (document.visibilityState === 'visible') current?.refresh?.(); };
  document.addEventListener('visibilitychange', refreshLists);
  setInterval(refreshLists, 10000);
  setInterval(async () => {          // a revoked device becomes a viewer again; pairing as operator changes the role too
    try { await refreshSession(); } catch { return; }
    if (session.role !== shownRole) render();
  }, 15000);
}
boot();
