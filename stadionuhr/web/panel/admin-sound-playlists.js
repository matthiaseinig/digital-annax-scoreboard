// Admin > Sounds > Playlists: the playlists on the left (name, number of songs, the events it plays at), the opened playlist on the
// right as readable rows (title, artist, start point, length), one at a time, a list that renders only what is visible.
// Songs are added from a search sheet. Every change is one small call for that playlist (admin-sound-common.js).
import {api, confirmDialog, h, local, openDialog, t, toast} from './core.js';
import {icon} from './icons.js';
import {mmssMs, sound} from './sound.js';
import {mergeEdit, orderedLists} from './player-math.js';
import {trackDrag} from './list-drag.js';
import {duplicatePlaylist} from './player.js';
import {createPlaylist, deletePlaylist, promptDialog, saveBoard, savePlaylist, segs, soundById, soundName} from './admin-sound-common.js';
import {entryOf, eventsOf, filterBy, moved} from './admin-sound-math.js';
import {eventLabel} from './admin-sound-events.js';
import {tileDialog} from './admin-sound-tile.js';
import {vlist} from './admin-sound-vlist.js';

const evNames = pid => eventsOf(sound.board, pid).map(eventLabel);
const tileIndex = () => new Map(sound.board.tiles.map(x => [x.id, x]));
const lengthOf = e => (e.length == null ? '-:--' : mmssMs(e.length));

/** The sheet to add songs: library songs (one new tile each) or tiles that exist already; search, tick, one button. */
function addSheet(pl, onAdded) {
  openDialog({title: t('sound.pl.add'), className: 'dialog-wide dialog-sa-add', body: (el, close) => {
    let source = 'library';
    const picked = {library: new Set(), tiles: new Set()};
    const have = new Set(pl.tile_ids.map(id => tileIndex().get(id)?.sound_id).filter(Boolean));
    const inList = new Set(pl.tile_ids);
    const search = h('input.text-input.sa-search', {type: 'search', placeholder: t('sound.pl.addSearch'), 'aria-label': t('sound.pl.addSearch'), autocomplete: 'off'});
    const go = h('button.btn.btn-large.btn-blue', {disabled: true}, t('sound.pl.addGo'));
    const count = h('span.muted');
    const row = it => {
      const isLib = source === 'library';
      const id = it.id, taken = isLib ? have.has(id) : false;
      const cb = h('input', {type: 'checkbox', disabled: taken});
      cb.checked = taken || picked[source].has(id);
      cb.addEventListener('change', () => { if (cb.checked) picked[source].add(id); else picked[source].delete(id); sync(); });
      const title = isLib ? it.title || it.name : it.label || '-';
      const sub = isLib ? [it.artist, mmssMs(it.duration_ms)].filter(Boolean).join(' · ') : (it.sound_id ? soundName(it.sound_id) : t('sound.noFile')) + ' · ' + t(it.kind === 'effect' ? 'sound.kindEffect' : 'sound.kindSong');
      return h('label.check.sa-add-row', cb, h('span.sa-row-text', h('strong', title), h('small.muted', taken ? t('sound.pl.already') : sub)));
    };
    const list = vlist({render: row, label: t('sound.pl.add'), className: '.sa-add-list'});
    const candidates = () => (source === 'library'
      ? filterBy(sound.library.sounds, search.value, s => [s.title, s.artist, s.name])
      : filterBy(sound.board.tiles.filter(x => !inList.has(x.id)), search.value, x => [x.label, x.sound_id ? soundName(x.sound_id) : '']));
    const sync = () => {
      const n = picked[source].size;
      go.disabled = n === 0;
      count.textContent = n ? t('sound.pl.picked', {n}) : '';
    };
    const apply = () => { list.setItems(candidates(), {top: true}); sync(); };
    search.addEventListener('input', apply);
    go.addEventListener('click', async () => {
      go.disabled = true;
      try {
        if (source === 'library') await savePlaylist(pl.id, {add_sound_ids: [...picked.library]});
        else await saveBoard(b => { const p = b.playlists.find(x => x.id === pl.id); p.tile_ids = [...p.tile_ids, ...picked.tiles]; });
      } catch { go.disabled = false; return; }
      close();
      onAdded();
    });
    el.append(segs([['library', t('sound.pl.fromLibrary')], ['tiles', t('sound.pl.fromTiles')]], source, v => { source = v; apply(); }),
      search, list.el,
      h('div.dialog-actions', count, h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')), go));
    apply();
  }});
}

export function playlistsTab(ctx) {
  let sel = local.get('soundAdminPlaylist', null);
  const items = new Map();     // playlist id -> its element on the left
  const itemsEl = h('div.sa-pl-items', {role: 'list'});
  const detail = h('section.card.sa-pl-detail');
  const byId = id => sound.board.playlists.find(p => p.id === id);
  const current = () => byId(sel) || null;

  // ---- left: one item per playlist; a change repaints that item only
  const itemOf = p => {
    const ev = evNames(p.id);
    const b = h('button.sa-pl-item' + (p.id === sel ? '.selected' : ''), {role: 'listitem', 'aria-current': String(p.id === sel), dataset: {playlist: p.id}, onclick: () => open(p.id)},
      h('strong.sa-pl-name', p.name || p.id),
      h('small.muted', t(p.tile_ids.length === 1 ? 'sound.pl.one' : 'sound.pl.count', {n: p.tile_ids.length})),
      h('small.sa-pl-plays' + (ev.length ? '' : '.muted'), ev.length ? t('sound.pl.playsAt', {events: ev.join(', ')}) : t('sound.pl.playsNowhere')));
    return b;
  };
  const paintItem = id => {
    const p = byId(id), old = items.get(id);
    if (!p || !old) return;
    const el = itemOf(p);
    old.replaceWith(el); items.set(id, el);
  };
  const paintItems = () => {
    items.clear();
    const els = orderedLists(sound.board.playlists).map(p => { const e = itemOf(p); items.set(p.id, e); return e; });
    itemsEl.replaceChildren(...els);
  };

  // ---- right: the opened playlist
  // the edit mode of the music player (issue #179): Bearbeiten opens it, nothing reaches the device until Speichern, Verwerfen restores
  let draft = null;       // the tile ids in the order and with the deletions of the edit mode (null: normal mode)
  let base = [];          // the tile ids when the edit mode began
  let dragId = null;      // the row being dragged
  const entries = p => { const idx = tileIndex(); return (draft || p.tile_ids).filter(id => idx.has(id) || draft).map(id => ({id, tile: idx.get(id)})); };
  let list = null;
  const hint = h('p.muted.sa-empty', t('sound.pl.empty'));
  const setList = id => { const p = byId(id); const n = entries(p).length; list.setItems(entries(p)); hint.hidden = n > 0; list.el.hidden = n === 0; };
  const edit = async (fn, after) => { try { await fn(); } catch { return; } after?.(); };
  const lockSide = on => { itemsEl.closest('.sa-pl-side').inert = on; detail.classList.toggle('editing', on); };
  function drag(handle, id) {
    handle.addEventListener('pointerdown', e => {
      dragId = id;
      trackDrag(e, {
        box: list.el,
        onMove: ev => {
          const r = list.el.getBoundingClientRect();
          const to = Math.max(0, Math.min(draft.length - 1, Math.floor((ev.clientY - r.top + list.el.scrollTop) / list.rowH)));
          const from = draft.indexOf(id);
          if (to !== from) { draft = moved(draft, from, to); list.setItems(entries(current())); }       // the numbers follow
        },
        onEnd: () => { dragId = null; list.setItems(entries(current())); },
      });
    });
  }
  function row(it, i) {
    const p = current();
    const tile = it.tile, e = entryOf(tile, tile && tile.sound_id ? soundById(tile.sound_id) : null);
    const editing = !!draft;
    const text = [h('strong.sa-title', e.title), h('small.muted.sa-artist', e.artist || '\u00a0'),
      h('small.muted.sa-inline', `${e.artist ? e.artist + ' \u00b7 ' : ''}${t('sound.pl.start')} ${mmssMs(e.start)} \u00b7 ${t('sound.pl.length')} ${lengthOf(e)}`)];
    const cells = [h('span.sa-cell.sa-start', h('small.muted', t('sound.pl.start')), mmssMs(e.start)),
      h('span.sa-cell.sa-len', h('small.muted', t('sound.pl.length')), lengthOf(e))];
    if (!editing) {
      return h('div.sa-row' + (e.missing ? '.missing' : ''), {dataset: {tile: it.id}}, h('span.sa-n', i + 1),
        h('button.sa-row-main', {'aria-label': t('sound.tile.edit') + ': ' + e.title, onclick: () => tile && tileDialog(tile, () => { paintItem(p.id); setList(p.id); paintHead(); })}, ...text), ...cells);
    }
    const handle = h('span.pl-handle', {role: 'img', 'aria-label': t('player.drag')}, icon('grip', 24));
    drag(handle, it.id);
    return h('div.sa-row.editing' + (e.missing ? '.missing' : '') + (dragId === it.id ? '.dragging' : ''), {dataset: {tile: it.id}}, handle, h('span.sa-n', i + 1),
      h('div.sa-row-main', ...text), ...cells,
      h('button.btn.btn-small.sa-del', {'aria-label': t('player.remove', {name: e.title}), title: t('player.remove', {name: e.title}),
        onclick: () => { draft = draft.filter(x => x !== it.id); setList(p.id); paintHead(); }}, icon('trash', 20)));
  }
  const endEdit = () => { draft = null; base = []; lockSide(false); };
  function beginEdit() {
    const p = current();
    if (!p || !p.tile_ids.length) return;
    draft = [...p.tile_ids]; base = [...draft];
    lockSide(true);
    setList(p.id); paintHead();
  }
  /** Speichern: read the lists again and merge (mergeEdit: the draft's order and deletions, songs added elsewhere at the end), then one PUT.
   * Edit mode ends only after the save worked. */
  async function saveEdit() {
    const p = current();
    if (!p || !draft) return;
    let fresh;
    try { fresh = await api('/api/sound/playlists', undefined, {quiet: true}); } catch { toast(t('player.saveKept'), 'bad'); return; }
    const now = fresh.find(x => x.id === p.id);
    if (!now) { toast(t('player.saveGone'), 'bad'); endEdit(); return; }
    const device = now.tracks.map(x => x.tile_id);
    const ids = mergeEdit(base, draft, device);
    if (ids.join() !== device.join()) {
      try { await savePlaylist(p.id, {tile_ids: ids}); } catch { toast(t('player.saveKept'), 'bad'); return; }
    }
    endEdit();
    // songs another panel added meanwhile are in the list now: read the board again, so the rows, the count and the tiles agree
    try { sound.board = await api('/api/sound/board', undefined, {quiet: true}); sound.libraryStale = true; } catch { /* the next visit reads it */ }
    paintItem(p.id); setList(p.id); paintHead();
  }
  /** Duplizieren (issue #447): the server makes the copy; the board is read again (its tiles are new) and the copy is opened. */
  async function cloneIt() {
    const p = current();
    if (!p) return;
    const d = await duplicatePlaylist(p.id);
    if (!d) return;
    try { sound.board = await api('/api/sound/board', undefined, {quiet: true}); } catch { /* the next visit reads it */ }
    paintItems();
    open(d.id);
  }
  const head = h('div.sa-pl-head');
  function paintHead() {
    const p = current();
    if (!p) return;
    const all = entries(p).map(it => entryOf(it.tile, it.tile && it.tile.sound_id ? soundById(it.tile.sound_id) : null));
    const total = all.reduce((s, e) => s + (e.length || 0), 0);
    const ev = evNames(p.id);
    head.replaceChildren(
      h('div.sa-pl-title', h('h2', p.name || p.id),
        h('button.btn.btn-small', {'aria-label': t('sound.lib.rename'), disabled: !!draft, onclick: async () => { const n = await promptDialog(t('sound.pl.name'), p.name); if (n) edit(() => savePlaylist(p.id, {name: n}), () => { paintItems(); paintHead(); }); }}, icon('edit', 18)),
        h('button.btn.btn-small', {'aria-label': t('common.delete'), disabled: !!draft, onclick: async () => {
          if (!(await confirmDialog(t('sound.pl.deleteConfirm', {name: p.name || p.id}), {danger: true, ok: t('common.delete')}))) return;
          edit(() => deletePlaylist(p.id), () => { sel = null; open(orderedLists(sound.board.playlists)[0]?.id || null); });
        }}, icon('trash', 18))),
      h('p.muted.small.sa-pl-sum', [t(all.length === 1 ? 'sound.pl.one' : 'sound.pl.count', {n: all.length}), total ? mmssMs(total) : '',
        ev.length ? t('sound.pl.playsAt', {events: ev.join(', ')}) : t('sound.pl.playsNowhere')].filter(Boolean).join(' · ')),
      h('div.sa-pl-tools', draft
        ? [h('button.btn.btn-large.pl-discard', {onclick: () => { endEdit(); setList(p.id); paintHead(); }}, icon('back', 22), h('span', t('player.discard'))),
          h('button.btn.btn-large.btn-blue.pl-save', {onclick: saveEdit}, icon('check', 22), h('span', t('common.save')))]
        : [segs([['cycle', t('sound.pl.cycle')], ['shuffle', t('sound.pl.shuffle')]], p.mode, v => edit(() => savePlaylist(p.id, {shuffle: v === 'shuffle'}), () => paintItem(p.id))),
          h('button.btn.btn-large.pl-edit', {'aria-label': t('player.edit'), title: t('player.edit'), disabled: !p.tile_ids.length, onclick: beginEdit}, icon('edit', 22), h('span', t('player.edit'))),
          h('button.btn.btn-large.pl-clone', {'aria-label': t('player.clone'), title: t('player.clone'), onclick: cloneIt}, icon('copy', 22), h('span', t('player.clone'))),
          h('button.btn.btn-large.btn-blue', {onclick: () => addSheet(p, () => { setList(p.id); paintItem(p.id); paintHead(); })}, icon('plus', 22), h('span', t('sound.pl.add')))]));
  }
  function paintDetail() {
    const p = current();
    if (!p) { list = null; detail.replaceChildren(h('p.muted', t('sound.pl.none'))); return; }
    list = vlist({render: row, label: p.name, className: '.sa-pl-rows'});
    detail.replaceChildren(head, hint, list.el);
    setList(p.id);
    paintHead();
  }
  function open(id) {
    if (draft) endEdit();
    sel = id;
    local.set('soundAdminPlaylist', id);
    itemsEl.querySelectorAll('.sa-pl-item').forEach(b => { const on = b.dataset.playlist === id; b.classList.toggle('selected', on); b.setAttribute('aria-current', String(on)); });
    if (!items.has(id)) paintItems();
    paintDetail();
  }
  // an emptied list shows its hint instead of a list; the next add needs the list again
  const reopen = () => { paintItems(); paintDetail(); };

  if (!current()) sel = orderedLists(sound.board.playlists)[0]?.id || null;
  paintItems();
  paintDetail();
  return h('div.sd-tab',
    h('div.sa-pl-cols',
      h('section.card.sa-pl-side',
        h('button.btn.btn-large.btn-blue', {onclick: async () => {
          const name = await promptDialog(t('sound.pl.name'), '');
          if (!name) return;
          try { const v = await createPlaylist(name); sel = v.id; reopen(); } catch { /* toast */ }
        }}, icon('plus', 24), h('span', t('sound.pl.new'))),
        itemsEl),
      detail));
}
