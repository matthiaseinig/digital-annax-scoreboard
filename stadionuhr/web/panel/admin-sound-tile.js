// Admin > Sounds: the tile editor and the list of all tiles (Weitere Werkzeuge). A tile is one entry of a playlist with its own
// start point, end, fades and level (docs/SOUND.md "Tile (track)").
import {confirmDialog, h, openDialog, stepper, switchRow, t, toast} from './core.js';
import {icon} from './icons.js';
import {TILE_COLORS, TILE_ICONS, mmssMs, sound, tileIcon} from './sound.js';
import {oneLine} from './player-math.js';
import {DEFAULT_TILE, field, newId, onPanel, saveBoard, segs, soundName} from './admin-sound-common.js';
import {stopPreview} from './admin-sound-library.js';
import {filterBy} from './admin-sound-math.js';
import {vlist} from './admin-sound-vlist.js';

/** The tile editor (name, sound, start and end, fades, level, color, icon). ``onDone`` runs after a save or a delete. */
export function tileDialog(tile, onDone) {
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
        try { await saveBoard(b => { b.tiles = b.tiles.filter(x => x.id !== d.id); b.playlists.forEach(p => { p.tile_ids = p.tile_ids.filter(i => i !== d.id); }); Object.values(b.events).forEach(e => { if (e.lead_id === d.id) e.lead_id = null; }); }); finish(); onDone?.(); } catch { /* toast */ }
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
          finish(); onDone?.();
        } catch { /* toast */ }
      }}, t('common.save'))));
  }, onClose: () => { stopPreview(); }});
}


/** All tiles, searchable, as a list that renders only what is visible. */
export function tilesCard(onChanged) {
  const search = h('input.text-input.sa-search', {type: 'search', placeholder: t('sound.tile.search'), 'aria-label': t('sound.tile.search'), autocomplete: 'off'});
  const count = h('span.muted.small');
  const row = x => h('button.sa-tile-row', {onclick: () => tileDialog(x, () => { onChanged?.(); apply(); })},
    h('span.sa-tile-dot.c-' + x.color), h('span.sa-tile-main', h('strong', x.label || '-'),
      h('small.muted', (x.sound_id ? soundName(x.sound_id) : t('sound.noFile')) + ' \u00b7 ' + t(x.kind === 'effect' ? 'sound.kindEffect' : 'sound.kindSong'))));
  const list = vlist({render: row, label: t('sound.tool.tiles'), className: '.sa-tile-list'});
  const apply = () => {
    const tiles = filterBy(sound.board.tiles, search.value, x => [x.label, x.sound_id ? soundName(x.sound_id) : '']);
    count.textContent = t('sound.tile.count', {n: tiles.length});
    list.setItems(tiles);
  };
  search.addEventListener('input', () => { apply(); list.el.scrollTop = 0; });
  apply();
  return h('section.card.sa-tools-card', h('h2', t('sound.tool.tiles')), h('p.muted.small', t('sound.tool.tilesText')),
    h('div.lib-actions', h('button.btn.btn-large.btn-blue', {onclick: () => tileDialog(null, () => { onChanged?.(); apply(); })}, icon('plus', 24), h('span', t('sound.tile.new'))), search, count),
    sound.board.tiles.length ? list.el : h('p.muted', t('sound.tile.empty')));
}
