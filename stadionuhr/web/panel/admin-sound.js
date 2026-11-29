// Admin "Sounds": library (upload, ZIP, USB), board editor (tiles, playlists, event bindings), hockey-online import,
// output device. Contract: docs/SOUND.md. Every change is saved at once; the board is always sent whole.
import {api, confirmDialog, h, local, onState, openDialog, state, stepper, switchRow, t, toast} from './core.js';
import {adminOnly, subHead} from './admin.js';
import {icon} from './icons.js';
import {TILE_COLORS, TILE_ICONS, loadSound, mmssMs, sound, soundCall, tileIcon} from './sound.js';
import {oneLine} from './player-math.js';

const EVENTS = ['goal_home', 'goal_guest', 'penalty_home', 'penalty_guest', 'timeout_home', 'timeout_guest', 'period_start', 'period_end',
  'game_end', 'intermission', 'stoppage'];
const MB = 1024 * 1024;
const fmtSize = n => (n >= 1024 * MB ? (n / 1024 / MB).toFixed(1) + ' GB' : n >= MB ? (n / MB).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB');
const fill = (el, ...nodes) => el.replaceChildren(...nodes.flat().filter(Boolean));
// the panel itself is the browser on the Pi: audio from there would not reach the hall mixer
const onPanel = () => !window.__panelMock?.notPanel && ['localhost', '127.0.0.1', '::1', '[::1]'].includes(location.hostname);
const soundName = id => sound.library.sounds.find(s => s.id === id)?.name || '';
const segs = (items, current, onPick) => {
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
const field = (label, control) => h('div.fld', h('span.field-label', label), control);

function promptDialog(title, value) {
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
function upload(path, form, onProgress) {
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

async function saveBoard(mutate) {
  const b = structuredClone(sound.board);
  mutate(b);
  sound.board = await soundCall('/api/sound/board', b, {method: 'PUT'});
  return sound.board;
}

const newId = (prefix, taken) => {
  let i = taken.length + 1, id;
  do { id = `${prefix}${i++}`; } while (taken.includes(id));
  return id;
};
const DEFAULT_TILE = {label: '', color: 'blue', icon: null, sound_id: null, start_ms: 0, end_ms: null, fade_in_ms: 0, fade_out_ms: 0, gain: 1,
  loop: false, kind: 'song', music_bed: 'none', stop_at_faceoff: false};

// ---- library -------------------------------------------------------------------------------------------------------------
function libraryTab(ctx) {
  const result = h('div.up-result');
  const prog = h('div.up-progress', {hidden: true}, h('div.np-bar', h('i')), h('span'));
  const showResult = r => {
    result.replaceChildren(...(r?.added?.length ? [h('p.ok-line', icon('check', 20), t('sound.up.added', {n: r.added.length}))] : []),
      ...(r?.rejected || []).map(x => h('p.bad-line', h('strong', x.name), ' ', t('sound.reject.' + x.reason) )));
  };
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
    await ctx.reload();
  };
  const sendFiles = files => {
    const list = [...files];
    if (!list.length) return;
    const form = new FormData();
    list.forEach(f => form.append('files', f, f.name));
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
  const drop = h('div.dropzone', icon('upload', 34), h('span', t('sound.up.drop')));
  ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', e => sendFiles(e.dataTransfer?.files || []));
  const lib = sound.library;
  const rows = lib.sounds.map(s => {
    const used = s.used_by.length;
    const labels = s.used_by.map(id => sound.board.tiles.find(x => x.id === id)?.label || id).join(', ');
    return h('div.lib-row', {dataset: {sound: s.id}},
      h('div.lib-name', h('strong', s.title || s.name), h('small.muted', [s.artist, s.ext.toUpperCase()].filter(Boolean).join(' · '))),   // tags, the file name when untagged
      h('span.lib-meta', mmssMs(s.duration_ms)),
      h('span.lib-meta', fmtSize(s.size)),
      h('span.lib-use' + (used ? '.used' : ''), {title: labels}, used ? t('sound.lib.usedBy', {n: used}) : t('sound.lib.unused')),
      onPanel() ? null : h('button.btn.btn-small', {'aria-label': t('sound.lib.preview'), onclick: e => previewToggle(e.currentTarget, s)}, icon('play', 20)),
      h('button.btn.btn-small', {'aria-label': t('sound.lib.rename'), onclick: async () => {
        const name = await promptDialog(t('sound.lib.rename'), s.name);
        if (name) { await soundCall(`/api/sound/library/${s.id}`, {name}, {method: 'PATCH'}).catch(() => {}); ctx.reload(); }
      }}, icon('edit', 20)),
      h('button.btn.btn-small', {'aria-label': t('common.delete'), onclick: async () => {
        if (!(await confirmDialog(t('sound.lib.deleteConfirm', {name: s.name}), {danger: true, ok: t('common.delete')}))) return;
        try {
          await api(`/api/sound/library/${s.id}`, undefined, {method: 'DELETE', quiet: true});
          ctx.reload();
        } catch (e) {
          const d = e.detail;
          if (e.status === 409 && d?.usages) openDialog({title: t('sound.lib.inUse'), className: 'dialog-small', body: el => el.append(
            h('p.dialog-text', t('sound.lib.inUseText')), h('ul.usage-list', d.usages.map(u => h('li', u.label || u.tile_id)))) });
          else toast(d?.message || t('err.network'), 'bad');
        }
      }}, icon('trash', 20)));
  });
  const free = lib.free_bytes;
  return h('div.sd-tab',
    h('div.lib-actions',
      h('button.btn.btn-large.btn-blue', {onclick: () => picker.click()}, icon('upload', 24), h('span', t('sound.up.files'))),
      h('button.btn.btn-large', {onclick: () => zipPicker.click()}, icon('upload', 24), h('span', t('sound.up.zip'))),
      h('span.muted.lib-free', t('sound.lib.free', {size: free == null ? '-' : fmtSize(free)})),
      picker, zipPicker),
    drop, prog, result, usbCard(ctx),
    onPanel() ? h('p.muted.small', t('sound.lib.noPreviewPanel')) : null,
    rows.length ? h('div.lib-list', h('div.lib-row.lib-head', h('span', t('sound.lib.name')), h('span.lib-meta', t('sound.lib.duration')), h('span.lib-meta', t('sound.lib.size')), h('span.lib-use', t('sound.lib.usage')), h('span.lib-ico'), h('span.lib-ico'), h('span.lib-ico')), rows)
      : h('p.muted', t('sound.lib.empty')));
}

let previewAudio = null;
function previewToggle(btn, s) {
  if (previewAudio) { previewAudio.pause(); previewAudio = null; document.querySelectorAll('.lib-row .btn.playing').forEach(b => { b.classList.remove('playing'); b.replaceChildren(icon('play', 20)); }); if (btn.dataset.id === s.id) return; }
  previewAudio = new Audio(`/api/sound/library/${s.id}/file`);
  btn.dataset.id = s.id;
  btn.classList.add('playing'); btn.replaceChildren(icon('stop', 20));
  const done = () => { btn.classList.remove('playing'); btn.replaceChildren(icon('play', 20)); previewAudio = null; };
  previewAudio.onended = done;
  previewAudio.play().catch(done);
}

/** The USB-Stick section of the library: sticks, folders with their audio files, select all or a folder, import in
 * batches of 5 (so there is real progress), then the library shows the files, ready for tiles and playlists. */
let usbMem = null;       // survives the library re-render after an import (list and result stay on screen)
function usbCard(ctx) {
  const body = h('div.usb-body');
  const m = usbMem || {};
  let volumes = m.volumes || null, volume = m.volume || null, files = m.files || [], picked = m.picked || new Set(), busy = false, done = m.done || null, loading = false;
  const dirOf = p => (p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : '');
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
    await ctx.reload();      // the library now lists them
  };
  function render() {
    usbMem = {volumes, volume, files, picked, done};
    const dirs = [...new Set(files.map(f => dirOf(f.path)))].sort();
    const tree = dirs.map(d => {
      const inDir = files.filter(f => dirOf(f.path) === d);
      const all = inDir.every(f => picked.has(f.path));
      const dcb = h('input', {type: 'checkbox', 'aria-label': t('sound.usb.folder')});
      dcb.checked = all && inDir.length > 0;
      dcb.addEventListener('change', () => { inDir.forEach(f => (dcb.checked ? picked.add(f.path) : picked.delete(f.path))); render(); });
      return h('div.usb-dir', h('label.check.usb-dir-head', dcb, icon('list', 20), h('strong', d || t('sound.usb.root')), h('small.muted', (inDir.length === 1 ? t('sound.usb.oneFile') : t('sound.usb.nFiles', {n: inDir.length})))),
        inDir.map(f => {
          const cb = h('input', {type: 'checkbox'});
          cb.checked = picked.has(f.path);
          cb.addEventListener('change', () => { if (cb.checked) picked.add(f.path); else picked.delete(f.path); render(); });
          return h('label.check.usb-file', cb, h('span.usb-path', f.path.slice(d ? d.length + 1 : 0)), h('small.muted', fmtSize(f.size)));
        }));
    });
    fill(body,
      h('div.usb-vols', ...(volumes || []).map(v => h('button.btn.btn-large.usb-vol' + (v.path === volume ? '.selected' : ''), {onclick: () => pick(v.path)},
        icon('usb', 24), h('span', h('strong', v.label || v.path), h('small', fmtSize(v.free_bytes) + ' ' + t('sound.usb.free'))))),
        h('button.btn.btn-large', {onclick: load, disabled: busy}, icon('repeat', 22), h('span', t('sound.usb.refresh')))),
      loading ? h('p.muted', t('common.loading')) : null,
      volumes && !volumes.length && !loading ? h('div.usb-empty', icon('usb', 30), h('div', h('strong', t('sound.usb.none0')), h('p.muted.small', t('sound.usb.hint')))) : null,
      volume && !files.length && !loading ? h('p.muted', t('sound.usb.noFiles')) : null,
      files.length ? h('div.usb-tools', h('button.btn.btn-small', {disabled: busy, onclick: () => { picked = new Set(files.map(f => f.path)); render(); }}, t('sound.usb.all')),
        h('button.btn.btn-small', {disabled: busy, onclick: () => { picked = new Set(); render(); }}, t('sound.usb.none')),
        h('span.muted', t('sound.usb.selected', {n: picked.size, total: files.length}))) : null,
      files.length ? h('div.usb-files', tree) : null,
      files.length ? h('div.usb-go', h('button.btn.btn-large.btn-blue.usb-import', {disabled: busy || !picked.size, onclick: runImport}, icon('download', 24),
        h('span', picked.size ? t('sound.usb.importN', {n: picked.size}) : t('sound.usb.import')))) : null,
      done ? h('div.usb-progress', h('div.np-bar', h('i', {style: `width:${done.total ? Math.round((done.n / done.total) * 100) : 100}%`})),
        h('span', busy ? t('sound.usb.progress', {n: done.n, total: done.total}) : t('sound.usb.done', {n: done.added}))) : null,
      done && !busy ? h('div.up-result', ...done.rejected.map(x => h('p.bad-line', h('strong', x.name), ' ', t('sound.reject.' + x.reason))),
        done.added ? h('div.usb-next', icon('check', 22), h('span', t('sound.usb.next')), h('button.btn.btn-blue', {onclick: () => ctx.go('tiles')}, t('sound.usb.toTiles')), h('button.btn', {onclick: () => ctx.go('playlists')}, t('sound.usb.toPlaylists'))) : null) : null);
  }
  if (usbMem) render(); else load();
  return h('section.card.usb-card', h('h2', icon('usb', 24), h('span', t('sound.usb.title'))), h('p.muted.small', t('sound.usb.lead')), body);
}

// ---- tile editor ---------------------------------------------------------------------------------------------------------
function tileDialog(ctx, tile) {
  const isNew = !tile;
  const d = {...DEFAULT_TILE, ...(tile || {})};
  openDialog({title: isNew ? t('sound.tile.new') : t('sound.tile.edit'), className: 'dialog-wide dialog-tile', body: (el, close) => {
    const label = h('input.text-input', {type: 'text', maxlength: 60, placeholder: t('sound.tile.labelPh')});
    label.value = d.label;
    label.addEventListener('input', () => { d.label = label.value; });
    const sel = h('select.text-input', h('option', {value: ''}, t('sound.tile.noSound')),
      sound.library.sounds.map(s => h('option', {value: s.id}, `${s.title ? oneLine(s.title, s.artist) : s.name} (${mmssMs(s.duration_ms)})`)));
    sel.value = d.sound_id || '';
    const colors = h('div.swatches', TILE_COLORS.map(c => h('button.swatch.c-' + c + (d.color === c ? '.selected' : ''), {'aria-label': c, 'aria-pressed': String(d.color === c), onclick: e => {
      d.color = c; colors.querySelectorAll('.swatch').forEach(x => { x.classList.toggle('selected', x === e.currentTarget); x.setAttribute('aria-pressed', String(x === e.currentTarget)); });
    }})));
    const icons = h('div.icon-pick', [null, ...TILE_ICONS].map(i => h('button.btn.icon-btn' + (d.icon === i ? '.selected' : ''), {'aria-label': i || t('sound.tile.noIcon'), 'aria-pressed': String(d.icon === i), onclick: e => {
      d.icon = i; icons.querySelectorAll('.icon-btn').forEach(x => { x.classList.toggle('selected', x === e.currentTarget); x.setAttribute('aria-pressed', String(x === e.currentTarget)); });
    }}, i ? icon(tileIcon(i), 26) : h('span', '-'))));
    const bedRow = h('div.fld', h('span.field-label', t('sound.tile.bed')), segs([['pause', t('sound.bed.pause')], ['duck', t('sound.bed.duck')], ['none', t('sound.bed.none')]], d.music_bed, v => { d.music_bed = v; }), h('small.muted', t('sound.tile.bedHint')));
    const syncKind = () => { bedRow.hidden = d.kind !== 'effect'; };
    const kind = segs([['song', t('sound.kindSong')], ['effect', t('sound.kindEffect')]], d.kind, v => { d.kind = v; syncKind(); });
    syncKind();
    // times in seconds with one decimal
    const sec = ms => (ms == null ? '' : String(Math.round(ms) / 1000));
    const startIn = h('input.text-input', {type: 'number', min: 0, step: 0.1, inputmode: 'decimal', 'aria-label': t('sound.tile.start')});
    const endIn = h('input.text-input', {type: 'number', min: 0, step: 0.1, inputmode: 'decimal', placeholder: t('sound.tile.endPh'), 'aria-label': t('sound.tile.end')});
    startIn.value = sec(d.start_ms); endIn.value = sec(d.end_ms);
    const readTimes = () => {
      d.start_ms = Math.max(0, Math.round((parseFloat(startIn.value) || 0) * 1000));
      d.end_ms = endIn.value === '' ? null : Math.round(parseFloat(endIn.value) * 1000);
    };
    startIn.addEventListener('input', readTimes); endIn.addEventListener('input', readTimes);
    const fadeIn = stepper({value: d.fade_in_ms / 1000, min: 0, max: 10, step: 0.5, fmt: v => v.toFixed(1) + ' s', label: t('sound.tile.fadeIn'), onChange: v => { d.fade_in_ms = Math.round(v * 1000); }});
    const fadeOut = stepper({value: d.fade_out_ms / 1000, min: 0, max: 10, step: 0.5, fmt: v => v.toFixed(1) + ' s', label: t('sound.tile.fadeOut'), onChange: v => { d.fade_out_ms = Math.round(v * 1000); }});
    const gainOut = h('output.vol-out', Math.round(d.gain * 100) + '%');
    const gain = h('input.vol-range', {type: 'range', min: 0, max: 100, step: 1, 'aria-label': t('sound.tile.gain')});
    gain.value = Math.round(d.gain * 100);
    gain.addEventListener('input', () => { d.gain = Number(gain.value) / 100; gainOut.textContent = gain.value + '%'; });

    // ---- start/end helper: a browser preview (laptop, phone) with "mark here"; the panel has no hall-safe preview
    const helper = h('div.time-helper');
    const buildHelper = () => {
      helper.replaceChildren();
      if (onPanel()) { helper.append(h('p.muted.small', icon('speaker', 18), ' ', t('sound.tile.noPreviewPanel'))); return; }
      if (!d.sound_id) { helper.append(h('p.muted.small', t('sound.tile.pickFirst'))); return; }
      const audio = new Audio(`/api/sound/library/${d.sound_id}/file`);
      audio.preload = 'metadata';
      const pos = h('output.th-pos', '0:00.0');
      const seek = h('input.vol-range', {type: 'range', min: 0, max: 1000, step: 1, value: 0, 'aria-label': t('sound.tile.seek')});
      const fmt = s => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;
      const playBtn = h('button.btn', {onclick: () => { if (audio.paused) audio.play().catch(() => {}); else audio.pause(); }}, icon('play', 22), h('span', t('sound.tile.play')));
      const fromStart = h('button.btn', {onclick: () => { audio.currentTime = d.start_ms / 1000; audio.play().catch(() => {}); }}, icon('repeat', 22), h('span', t('sound.tile.playFromStart')));
      const mark = (key, input) => () => { d[key] = Math.round(audio.currentTime * 1000); input.value = sec(d[key]); };
      audio.addEventListener('timeupdate', () => {
        pos.textContent = fmt(audio.currentTime);
        if (audio.duration) seek.value = Math.round((audio.currentTime / audio.duration) * 1000);
        if (d.end_ms && audio.currentTime * 1000 >= d.end_ms) audio.pause();
      });
      audio.addEventListener('play', () => playBtn.replaceChildren(icon('pause', 22), h('span', t('sound.tile.pause'))));
      audio.addEventListener('pause', () => playBtn.replaceChildren(icon('play', 22), h('span', t('sound.tile.play'))));
      seek.addEventListener('input', () => { if (audio.duration) audio.currentTime = (Number(seek.value) / 1000) * audio.duration; });
      helper.append(h('div.th-row', playBtn, fromStart, pos, seek),
        h('div.th-row', h('button.btn', {onclick: mark('start_ms', startIn)}, t('sound.tile.markStart')), h('button.btn', {onclick: mark('end_ms', endIn)}, t('sound.tile.markEnd'))));
      dlg.cleanup = () => audio.pause();
    };
    const dlg = {};
    sel.addEventListener('change', () => {
      d.sound_id = sel.value || null;
      if (d.sound_id && !d.label) { d.label = soundName(d.sound_id).replace(/\.[^.]+$/, ''); label.value = d.label; }
      dlg.cleanup?.(); buildHelper();
    });
    buildHelper();

    el.append(h('div.tile-form',
      field(t('sound.tile.label'), label), field(t('sound.tile.sound'), sel),
      field(t('sound.tile.kind'), kind), bedRow,
      h('div.fld.fld-wide', h('span.field-label', t('sound.tile.cut')), h('div.cut-row', field(t('sound.tile.start'), startIn), field(t('sound.tile.end'), endIn)), h('small.muted', t('sound.tile.startHint')), helper),
      fadeIn.el, fadeOut.el,
      h('div.fld', h('span.field-label', t('sound.tile.gain')), h('div.vol', gain, gainOut)),
      switchRow(t('sound.tile.loop'), d.loop, v => { d.loop = v; }).el,
      switchRow(t('sound.tile.faceoff'), d.stop_at_faceoff, v => { d.stop_at_faceoff = v; }, t('sound.tile.faceoffHint')).el,
      field(t('sound.tile.color'), colors), field(t('sound.tile.icon'), icons)));
    const finish = r => { dlg.cleanup?.(); close(r); };
    el.append(h('div.dialog-actions',
      !isNew ? h('button.btn.btn-large.tile-del', {onclick: async () => {
        if (!(await confirmDialog(t('sound.tile.deleteConfirm', {name: d.label}), {danger: true, ok: t('common.delete')}))) return;
        try { await saveBoard(b => { b.tiles = b.tiles.filter(x => x.id !== d.id); b.playlists.forEach(p => { p.tile_ids = p.tile_ids.filter(i => i !== d.id); }); Object.values(b.events).forEach(e => { if (e.lead_id === d.id) e.lead_id = null; }); }); finish(); ctx.render(); } catch { /* toast */ }
      }}, icon('trash', 22), h('span', t('common.delete'))) : null,
      h('button.btn.btn-large', {onclick: () => finish()}, t('common.cancel')),
      h('button.btn.btn-large.btn-blue', {onclick: async () => {
        readTimes();
        if (d.end_ms !== null && d.end_ms <= d.start_ms) { toast(t('sound.tile.endBeforeStart'), 'bad'); return; }
        const len = sound.library.sounds.find(x => x.id === d.sound_id)?.duration_ms;
        if (len && (d.start_ms >= len || (d.end_ms !== null && d.end_ms > len))) { toast(t('sound.tile.beyondLength', {len: mmssMs(len)}), 'bad'); return; }
        try {
          await saveBoard(b => {
            if (isNew) { d.id = newId('t', b.tiles.map(x => x.id)); b.tiles.push(d); } else b.tiles = b.tiles.map(x => (x.id === d.id ? d : x));
          });
          finish(); ctx.render();
        } catch { /* toast */ }
      }}, t('common.save'))));
  }, onClose: () => { previewAudio?.pause(); }});
}

function tilesTab(ctx) {
  const tiles = sound.board.tiles;
  return h('div.sd-tab',
    h('div.lib-actions', h('button.btn.btn-large.btn-blue', {onclick: () => tileDialog(ctx, null)}, icon('plus', 24), h('span', t('sound.tile.new')))),
    tiles.length ? h('div.sd-tiles', tiles.map(x => h('button.sound-tile.c-' + x.color, {onclick: () => tileDialog(ctx, x)},
      h('span.st-icon', icon(x.icon ? tileIcon(x.icon) : x.kind === 'effect' ? 'megaphone' : 'music', 28)),
      h('span.st-label', x.label || '-'),
      h('span.st-kind', (x.sound_id ? soundName(x.sound_id) : t('sound.noFile')) + ' · ' + t(x.kind === 'effect' ? 'sound.kindEffect' : 'sound.kindSong')))))
      : h('p.muted', t('sound.tile.empty')));
}

// ---- playlists, events ----------------------------------------------------------------------------------------------------
function playlistsTab(ctx) {
  const board = sound.board;
  const edit = async (id, fn) => { try { await saveBoard(b => fn(b.playlists.find(p => p.id === id), b)); ctx.render(); } catch { /* toast */ } };
  const cards = board.playlists.map(p => {
    const rows = p.tile_ids.map((tid, i) => {
      const tile = board.tiles.find(x => x.id === tid);
      return h('div.pl-row', h('span.pl-n', i + 1), h('span.pl-name', tile?.label || tid),
        h('button.btn.btn-small', {disabled: i === 0, 'aria-label': t('sound.pl.up'), onclick: () => edit(p.id, q => { [q.tile_ids[i - 1], q.tile_ids[i]] = [q.tile_ids[i], q.tile_ids[i - 1]]; })}, '↑'),
        h('button.btn.btn-small', {disabled: i === p.tile_ids.length - 1, 'aria-label': t('sound.pl.down'), onclick: () => edit(p.id, q => { [q.tile_ids[i + 1], q.tile_ids[i]] = [q.tile_ids[i], q.tile_ids[i + 1]]; })}, '↓'),
        h('button.btn.btn-small', {'aria-label': t('common.delete'), onclick: () => edit(p.id, q => { q.tile_ids.splice(i, 1); })}, '✕'));
    });
    const add = h('select.text-input', {'aria-label': t('sound.pl.add'), onchange: e => { const v = e.target.value; if (v) edit(p.id, q => { q.tile_ids.push(v); }); }},
      h('option', {value: ''}, t('sound.pl.add')), board.tiles.map(x => h('option', {value: x.id}, x.label || x.id)));
    return h('section.card.pl', {dataset: {playlist: p.id}},
      h('div.pl-head', h('strong.pl-title', p.name || p.id),
        h('button.btn.btn-small', {'aria-label': t('sound.lib.rename'), onclick: async () => { const n = await promptDialog(t('sound.pl.name'), p.name); if (n !== null) edit(p.id, q => { q.name = n; }); }}, icon('edit', 18)),
        segs([['cycle', t('sound.pl.cycle')], ['shuffle', t('sound.pl.shuffle')]], p.mode, v => edit(p.id, q => { q.mode = v; })),
        h('button.btn.btn-small', {'aria-label': t('common.delete'), onclick: async () => {
          if (!(await confirmDialog(t('sound.pl.deleteConfirm', {name: p.name || p.id}), {danger: true, ok: t('common.delete')}))) return;
          try { await saveBoard(b => { b.playlists = b.playlists.filter(q => q.id !== p.id); Object.values(b.events).forEach(e => { if (e.playlist_id === p.id) e.playlist_id = null; }); }); ctx.render(); } catch { /* toast */ }
        }}, icon('trash', 18))),
      rows.length ? rows : h('p.muted.small', t('sound.pl.empty')), add);
  });
  return h('div.sd-tab',
    h('div.lib-actions', h('button.btn.btn-large.btn-blue', {onclick: async () => {
      const name = await promptDialog(t('sound.pl.name'), '');
      if (!name) return;
      try { await saveBoard(b => { b.playlists.push({id: newId('pl', b.playlists.map(x => x.id)), name, tile_ids: [], mode: 'cycle'}); }); ctx.render(); } catch { /* toast */ }
    }}, icon('plus', 24), h('span', t('sound.pl.new')))),
    cards.length ? h('div.pl-grid', cards) : h('p.muted', t('sound.pl.none')));
}

async function eventsTab(ctx) {
  const board = sound.board;
  let settings = null;
  try { settings = await api('/api/sound/settings', undefined, {quiet: true}); } catch { /* shown without */ }
  const effects = board.tiles.filter(x => x.kind === 'effect');
  const rows = EVENTS.map(ev => {
    const b = board.events[ev] || {playlist_id: null, auto: false};
    const save = async fn => { try { await saveBoard(x => { const e = {...x.events[ev]}; fn(e); x.events[ev] = e; }); } catch { ctx.render(); } };
    const sel = h('select.text-input', {'aria-label': t('sound.ev.' + ev), onchange: async () => {
      try { await saveBoard(x => { x.events[ev] = {...x.events[ev], playlist_id: sel.value || null}; }); ctx.render(); } catch { /* toast */ }
    }}, h('option', {value: ''}, t('sound.ev.none')), board.playlists.map(p => h('option', {value: p.id}, p.name || p.id)));
    sel.value = b.playlist_id || '';
    const auto = switchRow(t('sound.ev.auto'), b.auto, v => save(e => { e.auto = v; }));
    // shuffle belongs to the playlist (every event on it shares it): the switch writes the playlist's mode
    const pl = board.playlists.find(p => p.id === b.playlist_id);
    const shared = pl ? EVENTS.filter(o => board.events[o]?.playlist_id === pl.id).length > 1 : false;
    const shuffle = switchRow(t('sound.ev.shuffle'), pl?.mode === 'shuffle', async v => {
      try { await saveBoard(x => { x.playlists.find(p => p.id === pl.id).mode = v ? 'shuffle' : 'cycle'; }); ctx.render(); } catch { ctx.render(); }
    }, shared ? t('sound.ev.shuffleShared') : null);
    shuffle.input.disabled = !pl;
    const main = h('div.ev-main', h('div.ev-name', h('strong', t('sound.ev.' + ev)), h('small.muted', t('sound.evHint.' + ev))), sel, h('div.ev-switches', auto.el, shuffle.el));
    // lead-in sound: an effect tile that plays first, then the song (after it ended, or together with it, ducked)
    const lead = h('select.text-input', {'aria-label': t('sound.ev.lead')}, h('option', {value: ''}, t('sound.ev.leadNone')),
      effects.map(x => h('option', {value: x.id}, x.label || x.id)));
    lead.value = effects.some(x => x.id === b.lead_id) ? b.lead_id : '';
    lead.addEventListener('change', () => save(e => { e.lead_id = lead.value || null; }).then(() => ctx.render()));
    const parts = [h('span.field-label', t('sound.ev.lead')), lead];
    if (b.lead_id) {
      let timer = null;
      const gap = stepper({value: (b.gap_ms || 0) / 1000, min: 0, max: 2, step: 0.1, fmt: v => v.toFixed(1) + ' s', label: t('sound.ev.gap'), onChange: v => {
        clearTimeout(timer);
        timer = setTimeout(() => save(e => { e.gap_ms = Math.round(v * 1000); }), 400);
      }});
      parts.push(segs([['after', t('sound.ev.after')], ['together', t('sound.ev.together')]], b.combo || 'after', v => save(e => { e.combo = v; }).then(() => ctx.render())),
        gap.el, h('small.muted', t('sound.ev.combo.' + (b.combo || 'after'))));
    }
    return h('div.ev-row', {dataset: {event: ev}}, main, h('div.ev-lead', ...parts));
  });
  const delay = settings ? stepper({value: settings.stoppage_delay_s, min: 0, max: 30, step: 1, fmt: v => v + ' s', label: t('sound.ev.stoppageDelay'),
    onChange: v => soundCall('/api/sound/settings', {stoppage_delay_s: v}, {method: 'PUT'}).catch(() => {})}) : null;
  return h('div.sd-tab', h('div.ev-list', rows),
    delay ? h('section.card.ev-delay', delay.el, h('small.muted', t('sound.ev.stoppageDelayHint'))) : null);
}

// ---- hockey-online import --------------------------------------------------------------------------------------------------
function importTab(ctx) {
  let payload = null, fileName = '';
  const out = h('div.imp-out');
  const status = h('span.muted');
  const importBtn = h('button.btn.btn-large.btn-blue', {disabled: true, onclick: async () => {
    if (!(await confirmDialog(t('sound.imp.confirm'), {ok: t('sound.imp.apply')}))) return;
    try { await soundCall('/api/sound/board/import', {export: payload, dry_run: false}); toast(t('sound.imp.done')); await ctx.reload(); } catch { /* toast */ }
  }}, icon('download', 24), h('span', t('sound.imp.apply')));
  const preview = async () => {
    try {
      const r = await soundCall('/api/sound/board/import', {export: payload, dry_run: true});
      const rep = r.report;
      const c = rep.counts || {};
      fill(out,
        h('div.imp-counts', [['matched', rep.matched.length], ['unmatched', rep.unmatched.length], ['dropped', rep.dropped?.length || 0]].map(([k, n]) =>
          h('div.imp-count.' + k, h('strong', n), h('span', t('sound.imp.' + k))))),
        rep.matched.length ? h('section.card', h('h3', t('sound.imp.matched')), h('div.imp-list', rep.matched.map(m => h('div.imp-row.ok', icon('check', 18), h('span.imp-tile', m.label || m.tile_id || m.tile), h('span.muted', '→ ' + (m.sound_name || m.sound || m.name || '')), m.by ? h('small.muted', t('sound.imp.via', {how: m.by})) : null)))) : null,
        rep.unmatched.length ? h('section.card', h('h3', t('sound.imp.unmatched')), h('div.imp-list', rep.unmatched.map(m => h('div.imp-row.bad', icon('stop', 16), h('span.imp-tile', m.label || m.tile_id || m.tile), h('span.muted', t('sound.imp.reason.' + (m.reason || 'no_match'))))))) : null,
        rep.dropped?.length ? h('section.card', h('h3', t('sound.imp.dropped')), h('p.muted.small', rep.dropped.map(x => x.tile + ' (' + t('sound.imp.drop.' + x.reason) + ')').join(', '))) : null,
        rep.notes?.length ? h('section.card', h('h3', t('sound.imp.notes')), h('ul.usage-list', rep.notes.map(n => h('li', typeof n === 'string' ? n : (n.label || '') + ' ' + (n.note || n.reason || ''))))) : null,
        h('p.muted.small', t('sound.imp.hint', {n: c.tiles ?? ''})));
      importBtn.disabled = false;
    } catch { importBtn.disabled = true; }
  };
  const picker = h('input', {type: 'file', accept: '.json,application/json', hidden: true, onchange: async e => {
    const f = e.target.files[0];
    e.target.value = '';
    if (!f) return;
    fileName = f.name;
    const text = await f.text();
    try { payload = JSON.parse(text); } catch { payload = text; }
    status.textContent = fileName;
    out.replaceChildren();
    importBtn.disabled = true;
    preview();
  }});
  return h('div.sd-tab',
    h('section.card', h('h2', icon('download', 24), h('span', t('sound.imp.title'))), h('p', t('sound.imp.text')),
      h('div.lib-actions', h('button.btn.btn-large', {onclick: () => picker.click()}, icon('upload', 24), h('span', t('sound.imp.pick'))), status, picker, importBtn)),
    out);
}

// ---- output ----------------------------------------------------------------------------------------------------
async function outputTab(ctx) {
  let settings = {output_device: '', duck_level: 0.25};
  let devices = [];
  try { settings = await api('/api/sound/settings', undefined, {quiet: true}); } catch { /* defaults */ }
  try { devices = (await api('/api/sound/devices', undefined, {quiet: true})).devices; } catch { /* none */ }
  const cur = settings.output_device || '';
  const sel = h('select.text-input', {'aria-label': t('sound.out.device'), onchange: () => soundCall('/api/sound/settings', {output_device: sel.value}, {method: 'PUT'}).catch(() => {})},
    h('option', {value: ''}, t('sound.out.default')),
    devices.map(d => h('option', {value: d.device}, d.name)),
    cur && !devices.some(d => d.device === cur) ? h('option', {value: cur}, cur) : null);
  sel.value = cur;
  const duckOut = h('output.vol-out', Math.round(settings.duck_level * 100) + '%');
  const duck = h('input.vol-range', {type: 'range', min: 0, max: 100, step: 1, 'aria-label': t('sound.out.duck')});
  duck.value = Math.round(settings.duck_level * 100);
  let timer = null;
  duck.addEventListener('input', () => { duckOut.textContent = duck.value + '%'; clearTimeout(timer); timer = setTimeout(() => soundCall('/api/sound/settings', {duck_level: Number(duck.value) / 100}, {method: 'PUT'}).catch(() => {}), 150); });
  // the music level (songs against effects): a setting here, so the Musik page keeps one volume control (owner)
  const musicLvl = Math.round((settings.volume?.music ?? 1) * 100);
  const musicOut = h('output.vol-out', musicLvl + '%');
  const music = h('input.vol-range', {type: 'range', min: 0, max: 100, step: 5, 'aria-label': t('sound.musicVol')});
  music.value = musicLvl;
  let mtimer = null;
  music.addEventListener('input', () => { musicOut.textContent = music.value + '%'; clearTimeout(mtimer); mtimer = setTimeout(() => soundCall('/api/sound/volume', {music: Number(music.value) / 100}).catch(() => {}), 150); });
  // board backups: every playlist change keeps the previous version (last 20); restore is admin only
  const backups = h('div.bk-list');
  const loadBackups = async () => {
    let list = [];
    try { list = await api('/api/sound/backups', undefined, {quiet: true}); } catch { /* none */ }
    backups.replaceChildren(...(list.length ? list.map(b => h('div.bk-row', h('span.bk-name', new Date(b.saved_at * 1000).toLocaleString()),
      h('button.btn.btn-small', {onclick: async () => {
        if (!(await confirmDialog(t('sound.backup.confirm'), {ok: t('sound.backup.restore')}))) return;
        try { await soundCall('/api/sound/backups/restore', {name: b.name}); toast(t('sound.backup.done'), 'good'); loadBackups(); } catch { /* toast shown */ }
      }}, icon('download', 18), h('span', t('sound.backup.restore'))))) : [h('p.muted', t('sound.backup.none'))]));
  };
  loadBackups();
  return {
    el: h('div.sd-tab', h('div.out-grid',
      h('section.card', h('h2', icon('speaker', 24), h('span', t('sound.out.title'))),
        field(t('sound.out.device'), sel), h('small.muted', t('sound.out.deviceHint')),
        field(t('sound.out.duck'), h('div.vol', duck, duckOut)), h('small.muted', t('sound.out.duckHint')),
        field(t('sound.musicVol'), h('div.vol', music, musicOut)), h('small.muted', t('sound.musicVolHint')),
        h('div.card-actions', h('button.btn.btn-large', {onclick: () => soundCall('/api/sound/test_tone', {}).catch(() => {})}, icon('volume', 24), h('span', t('sound.testTone'))))),
      h('section.card', h('h2', icon('download', 24), h('span', t('sound.backup.title'))), h('small.muted', t('sound.backup.hint')), backups))),
  };
}

/** One-time notices (an old board bound a game event to the Eisdisco list; the binding was cleared): shown until dismissed. */
function noticesBox() {
  const el = h('div.sd-notices', {hidden: true, role: 'status'});
  (async () => {
    let list = [];
    try { list = await api('/api/sound/notices', undefined, {quiet: true}); } catch { return; }
    if (!list.length) return;
    const ok = h('button.btn', {onclick: async () => {
      try { await soundCall('/api/sound/notices/dismiss', {}); el.hidden = true; } catch { /* toast shown */ }
    }}, icon('check', 20), h('span', t('sound.notice.ok')));
    el.replaceChildren(icon('bulb', 24), h('div.sd-notice-list', ...list.map(n => h('p',
      n.code === 'disco_binding_cleared' ? t('sound.notice.discoBinding', {event: t('sound.ev.' + n.event)}) : n.message))), ok);
    el.hidden = false;
  })();
  return el;
}

// ---- page --------------------------------------------------------------------------------------------------------------------
const TABS = [['library', 'sound.tab.library'], ['tiles', 'sound.tab.tiles'], ['playlists', 'sound.tab.playlists'], ['events', 'sound.tab.events'], ['import', 'sound.tab.import'], ['output', 'sound.tab.output']];

export const soundsAdminPage = adminOnly({
  async mount(view) {
    usbMem = null;
    let tab = local.get('soundAdminTab', 'library');
    if (!TABS.some(x => x[0] === tab)) tab = 'library';
    const bar = h('div.seg-row.sd-tabs', {role: 'tablist'});
    const body = h('div.sd-body');
    const ctx = {
      go(k) { tab = k; local.set('soundAdminTab', k); return ctx.render(); },
      async reload() { try { await loadSound(); } catch { /* keep old */ } await ctx.render(); },
      async render() {
        bar.replaceChildren(...TABS.map(([k, key]) => h('button.btn.seg' + (k === tab ? '.selected' : ''), {role: 'tab', 'aria-selected': String(k === tab), onclick: () => { tab = k; local.set('soundAdminTab', k); ctx.render(); }}, t(key))));
        const seq = ctx.seq = (ctx.seq || 0) + 1;
        let content;
        if (tab === 'library') content = libraryTab(ctx);
        else if (tab === 'tiles') content = tilesTab(ctx);
        else if (tab === 'playlists') content = playlistsTab(ctx);
        else if (tab === 'events') content = await eventsTab(ctx);
        else if (tab === 'import') content = importTab(ctx);
        else { const o = await outputTab(ctx); content = o.el; }
        if (seq === ctx.seq) body.replaceChildren(content);
      },
    };
    view.append(h('div.page.page-scroll.page-sound-admin', subHead(t('sound.admin.title')), noticesBox(), bar, body));
    try { await loadSound(); } catch { body.append(h('p.muted', t('err.network'))); return {}; }
    await ctx.render();
    return {update() {}, destroy() { previewAudio?.pause(); previewAudio = null; }};
  },
});
