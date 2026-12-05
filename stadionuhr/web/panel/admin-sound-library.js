// Admin > Sounds > Bibliothek: how songs get here (USB stick on the panel, upload from a phone or laptop, the music sync tool from a
// computer, drag and drop in a desktop browser) and the library itself: search, a list that renders only what is visible,
// preview (not on the panel), rename, delete. Contract: docs/SOUND.md.
import {api, confirmDialog, h, openDialog, t, toast} from './core.js';
import {icon} from './icons.js';
import {coverEl} from './cover.js';
import {mmssMs, sound, soundCall} from './sound.js';
import {fill, fmtSize, onPanel, promptDialog, upload} from './admin-sound-common.js';
import {filterBy} from './admin-sound-math.js';
import {vlist} from './admin-sound-vlist.js';

let previewAudio = null;
export function stopPreview() { previewAudio?.pause(); previewAudio = null; }
function previewToggle(btn, s) {
  if (previewAudio) { previewAudio.pause(); previewAudio = null; document.querySelectorAll('.lib-row .btn.playing').forEach(b => { b.classList.remove('playing'); b.replaceChildren(icon('play', 20)); }); if (btn.dataset.id === s.id) return; }
  previewAudio = new Audio(`/api/sound/library/${s.id}/file`);
  btn.dataset.id = s.id;
  btn.classList.add('playing'); btn.replaceChildren(icon('stop', 20));
  const done = () => { btn.classList.remove('playing'); btn.replaceChildren(icon('play', 20)); previewAudio = null; };
  previewAudio.onended = done;
  previewAudio.play().catch(done);
}

/** The USB-Stick section: sticks, folders with their audio files (a list that renders only what is visible: a stick can hold 500),
 * select all or a folder, import in batches of 5 (so there is real progress). ``onImported`` runs when the library has new songs. */
let usbMem = null;       // survives the re-render of the tab after an import (list and result stay on screen)
export function resetUsb() { usbMem = null; }
function usbCard(go, onImported) {
  const body = h('div.usb-body');
  const m = usbMem || {};
  let volumes = m.volumes || null, volume = m.volume || null, files = m.files || [], picked = m.picked || new Set(), busy = false, done = m.done || null, loading = false;
  const dirOf = p => (p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : '');
  const rowsOf = () => [...new Set(files.map(f => dirOf(f.path)))].sort().flatMap(d => {
    const inDir = files.filter(f => dirOf(f.path) === d);
    return [{dir: d, inDir}, ...inDir.map(f => ({file: f, dir: d}))];
  });
  const render1 = it => {
    if (it.file) {
      const f = it.file, cb = h('input', {type: 'checkbox'});
      cb.checked = picked.has(f.path);
      cb.addEventListener('change', () => { if (cb.checked) picked.add(f.path); else picked.delete(f.path); render(); });
      return h('label.check.usb-file', cb, h('span.usb-path', f.path.slice(it.dir ? it.dir.length + 1 : 0)), h('small.muted', fmtSize(f.size)));
    }
    const dcb = h('input', {type: 'checkbox', 'aria-label': t('sound.usb.folder')});
    dcb.checked = it.inDir.length > 0 && it.inDir.every(f => picked.has(f.path));
    dcb.addEventListener('change', () => { it.inDir.forEach(f => (dcb.checked ? picked.add(f.path) : picked.delete(f.path))); render(); });
    return h('label.check.usb-dir-head', dcb, icon('list', 20), h('strong', it.dir || t('sound.usb.root')), h('small.muted', (it.inDir.length === 1 ? t('sound.usb.oneFile') : t('sound.usb.nFiles', {n: it.inDir.length}))));
  };
  const tree = vlist({render: render1, label: t('sound.usb.title'), className: '.usb-files'});
  const load = async () => {
    loading = true; render();
    try { volumes = (await api('/api/sound/usb', undefined, {quiet: true})).volumes; } catch { volumes = []; toast(t('err.network'), 'bad'); }
    loading = false;
    if (volume && !volumes.some(v => v.path === volume)) { volume = null; files = []; picked = new Set(); }
    if (!volume && volumes.length === 1) await pick(volumes[0].path); else render();
  };
  const pick = async path => {
    volume = path; picked = new Set(); done = null;
    try { files = (await soundCall('/api/sound/usb/files?volume=' + encodeURIComponent(path), undefined)).files; } catch { files = []; }
    render();
  };
  const runImport = async () => {
    const paths = [...picked];
    busy = true; done = {total: paths.length, n: 0, added: 0, rejected: []}; render();
    for (let i = 0; i < paths.length; i += 5) {
      try {
        const r = await soundCall('/api/sound/usb/import', {volume, paths: paths.slice(i, i + 5)});
        done.added += r.added.length; done.rejected.push(...r.rejected);
      } catch { break; }
      done.n = Math.min(paths.length, i + 5); render();
    }
    done.n = done.total; busy = false; picked = new Set();
    await onImported();      // the library now lists them
    render();
  };
  function render() {
    usbMem = {volumes, volume, files, picked, done};
    const hasList = files.length > 0;
    if (hasList) tree.setItems(rowsOf());
    fill(body,
      h('div.usb-vols', ...(volumes || []).map(v => h('button.btn.btn-large.usb-vol' + (v.path === volume ? '.selected' : ''), {onclick: () => pick(v.path)},
        icon('usb', 24), h('span', h('strong', v.label || v.path), h('small', fmtSize(v.free_bytes) + ' ' + t('sound.usb.free'))))),
        h('button.btn.btn-large' + (volumes ? '' : '.btn-blue.usb-find'), {onclick: load, disabled: busy}, icon(volumes ? 'repeat' : 'usb', 22), h('span', t(volumes ? 'sound.usb.refresh' : 'sound.usb.find')))),
      loading ? h('p.muted', t('common.loading')) : null,
      volumes && !volumes.length && !loading ? h('div.usb-empty', icon('usb', 30), h('div', h('strong', t('sound.usb.none0')), h('p.muted.small', t('sound.usb.hint')))) : null,
      volume && !hasList && !loading ? h('p.muted', t('sound.usb.noFiles')) : null,
      hasList ? h('div.usb-tools', h('button.btn.btn-small', {disabled: busy, onclick: () => { picked = new Set(files.map(f => f.path)); render(); }}, t('sound.usb.all')),
        h('button.btn.btn-small', {disabled: busy, onclick: () => { picked = new Set(); render(); }}, t('sound.usb.none')),
        h('span.muted', t('sound.usb.selected', {n: picked.size, total: files.length}))) : null,
      hasList ? tree.el : null,
      hasList ? h('div.usb-go', h('button.btn.btn-large.btn-blue.usb-import', {disabled: busy || !picked.size, onclick: runImport}, icon('download', 24),
        h('span', picked.size ? t('sound.usb.importN', {n: picked.size}) : t('sound.usb.import')))) : null,
      done ? h('div.usb-progress', h('div.np-bar', h('i', {style: `width:${done.total ? Math.round((done.n / done.total) * 100) : 100}%`})),
        h('span', busy ? t('sound.usb.progress', {n: done.n, total: done.total}) : t('sound.usb.done', {n: done.added}))) : null,
      done && !busy ? h('div.up-result', ...done.rejected.map(x => h('p.bad-line', h('strong', x.name), ' ', t('sound.reject.' + x.reason))),
        done.added ? h('div.usb-next', icon('check', 22), h('span', t('sound.usb.next')), h('button.btn.btn-blue', {onclick: () => go('playlists')}, t('sound.usb.toPlaylists'))) : null) : null);
  }
  render();      // without a search yet the card is the one "find" button
  return h('section.card.usb-card', h('h2', icon('usb', 24), h('span', t('sound.usb.title'))), h('p.muted.small', t('sound.usb.lead')), body);
}

/** The tab. ``ctx``: {go(tab), reloadLibrary()}. The list is updated in place after an upload, an import, a rename or a delete. */
export function libraryTab(ctx) {
  const result = h('div.up-result');
  const prog = h('div.up-progress', {hidden: true}, h('div.np-bar', h('i')), h('span'));
  const showResult = r => {
    result.replaceChildren(...(r?.added?.length ? [h('p.ok-line', icon('check', 20), t('sound.up.added', {n: r.added.length}))] : []),
      ...(r?.rejected || []).map(x => h('p.bad-line', h('strong', x.name), ' ', t('sound.reject.' + x.reason))));
  };
  const search = h('input.text-input.sa-search', {type: 'search', placeholder: t('sound.lib.search'), 'aria-label': t('sound.lib.search'), autocomplete: 'off'});
  const count = h('span.muted.small.lib-count');
  const free = h('span.muted.lib-free');
  const empty = h('p.muted', t('sound.lib.empty'));
  const head = h('div.lib-row.lib-head', h('span', t('sound.lib.name')), h('span.lib-meta', t('sound.lib.duration')), h('span.lib-meta', t('sound.lib.size')), h('span.lib-use', t('sound.lib.usage')), h('span.lib-ico'), h('span.lib-ico'), h('span.lib-ico'));
  const row = s => {
    const used = s.used_by.length;
    const labels = s.used_by.map(id => sound.board.tiles.find(x => x.id === id)?.label || id).join(', ');
    return h('div.lib-row', {dataset: {sound: s.id}},
      h('div.lib-title', coverEl('sm', s.id, s.cover_v), h('div.lib-name', h('strong', s.title || s.name), h('small.muted', [s.artist, s.ext.toUpperCase()].filter(Boolean).join(' · ')))),   // tags, the file name when untagged
      h('span.lib-meta', mmssMs(s.duration_ms)),
      h('span.lib-meta', fmtSize(s.size)),
      h('span.lib-use' + (used ? '.used' : ''), {title: labels}, used ? t('sound.lib.usedBy', {n: used}) : t('sound.lib.unused')),
      onPanel() ? null : h('button.btn.btn-small', {'aria-label': t('sound.lib.preview'), onclick: e => previewToggle(e.currentTarget, s)}, icon('play', 20)),
      h('button.btn.btn-small', {'aria-label': t('sound.lib.rename'), onclick: async () => {
        const name = await promptDialog(t('sound.lib.rename'), s.name);
        if (name) { await soundCall(`/api/sound/library/${s.id}`, {name}, {method: 'PATCH'}).catch(() => {}); refresh(); }
      }}, icon('edit', 20)),
      h('button.btn.btn-small', {'aria-label': t('common.delete'), onclick: async () => {
        if (!(await confirmDialog(t('sound.lib.deleteConfirm', {name: s.name}), {danger: true, ok: t('common.delete')}))) return;
        try {
          await api(`/api/sound/library/${s.id}`, undefined, {method: 'DELETE', quiet: true});
          refresh();
        } catch (e) {
          const d = e.detail;
          if (e.status === 409 && d?.usages) openDialog({title: t('sound.lib.inUse'), className: 'dialog-small', body: el => el.append(
            h('p.dialog-text', t('sound.lib.inUseText')), h('ul.usage-list', d.usages.map(u => h('li', u.label || u.tile_id)))) });
          else toast(d?.message || t('err.network'), 'bad');
        }
      }}, icon('trash', 20)));
  };
  const list = vlist({render: row, label: t('sound.tab.library'), className: '.sa-lib-list'});
  const apply = ({top = false} = {}) => {
    const lib = sound.library;
    const shown = filterBy(lib.sounds, search.value, s => [s.title, s.artist, s.name]);
    count.textContent = t('sound.lib.count', {shown: shown.length, n: lib.sounds.length});
    free.textContent = t('sound.lib.free', {size: lib.free_bytes == null ? '-' : fmtSize(lib.free_bytes)});
    empty.textContent = t(lib.sounds.length ? 'sound.lib.noMatch' : 'sound.lib.empty');
    empty.hidden = shown.length > 0;
    head.hidden = list.el.hidden = !shown.length;
    list.setItems(shown, {top});
  };
  const refresh = async () => { await ctx.reloadLibrary(); apply(); };
  search.addEventListener('input', () => apply({top: true}));

  const send = async (path, form) => {
    prog.hidden = false;
    const bar = prog.querySelector('i'), txt = prog.querySelector('span');
    bar.style.width = '0'; txt.textContent = '0 %';
    try {
      const r = await upload(path, form, p => { bar.style.width = Math.round(p * 100) + '%'; txt.textContent = Math.round(p * 100) + ' %'; });
      showResult(r);
    } catch (e) {
      const d = e.detail && typeof e.detail === 'object' ? e.detail : null;
      toast(d?.message || t('err.network'), 'bad');
    }
    prog.hidden = true;
    await refresh();
  };
  const sendFiles = files => {
    const items = [...files];
    if (!items.length) return;
    const form = new FormData();
    items.forEach(f => form.append('files', f, f.name));
    send('/api/sound/library/upload', form);
  };
  const picker = h('input', {type: 'file', multiple: true, accept: 'audio/*,.mp3,.ogg,.wav,.m4a,.flac', hidden: true, onchange: e => { sendFiles(e.target.files); e.target.value = ''; }});
  const zipPicker = h('input', {type: 'file', accept: '.zip,application/zip', hidden: true, onchange: e => {
    const f = e.target.files[0];
    e.target.value = '';
    if (!f) return;
    const form = new FormData();
    form.append('file', f, f.name);
    send('/api/sound/library/zip', form);
  }});
  // drag and drop only where a mouse exists: a desktop browser (the touch panel has none)
  const drop = onPanel() ? null : h('div.dropzone', icon('upload', 34), h('span', t('sound.up.drop')));
  if (drop) {
    ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
    ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
    drop.addEventListener('drop', e => sendFiles(e.dataTransfer?.files || []));
  }
  apply();
  return h('div.sd-tab',
    h('p.muted.lib-lead', t('sound.lib.sources')),
    usbCard(ctx.go, refresh),
    h('section.card.lib-upload', h('h2', icon('upload', 24), h('span', t('sound.lib.deviceTitle'))), h('p.muted.small', t('sound.lib.deviceText')),
      h('div.lib-actions',
        h('button.btn.btn-large' + (onPanel() ? '' : '.btn-blue'), {onclick: () => picker.click()}, icon('upload', 24), h('span', t('sound.up.files'))),
        h('button.btn.btn-large', {onclick: () => zipPicker.click()}, icon('upload', 24), h('span', t('sound.up.zip'))), picker, zipPicker),
      drop, prog, result),
    h('section.card.lib-card', h('h2', icon('music', 24), h('span', t('sound.lib.title'))),
      h('div.lib-actions', search, count, free),
      onPanel() ? h('p.muted.small', t('sound.lib.noPreviewPanel')) : null,
      empty, h('div.lib-list', head, list.el)));
}
