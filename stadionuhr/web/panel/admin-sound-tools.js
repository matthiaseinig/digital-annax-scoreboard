// Admin > Sounds > Ausgabe (output device, levels, test tone) and Weitere Werkzeuge (all tiles, hockey-online import when the
// StadionUhr is connected to hockey-online, board backups). Contract: docs/SOUND.md.
import {api, confirmDialog, h, t, toast} from './core.js';
import {icon} from './icons.js';
import {soundCall} from './sound.js';
import {field, fill} from './admin-sound-common.js';
import {importConfigured} from './admin-sound-math.js';
import {tilesCard} from './admin-sound-tile.js';

// ---- hockey-online import ----------------------------------------------------------------------------------------
function importCard(ctx) {
  let payload = null, fileName = '';
  const out = h('div.imp-out');
  const status = h('span.muted');
  const importBtn = h('button.btn.btn-large.btn-blue', {disabled: true, onclick: async () => {
    if (!(await confirmDialog(t('sound.imp.confirm'), {ok: t('sound.imp.apply')}))) return;
    try { await soundCall('/api/sound/board/import', {export: payload, dry_run: false}); toast(t('sound.imp.done')); await ctx.reload({board: true}); } catch { /* toast */ }
  }}, icon('download', 24), h('span', t('sound.imp.apply')));
  const preview = async () => {
    try {
      const r = await soundCall('/api/sound/board/import', {export: payload, dry_run: true});
      const rep = r.report;
      const c = rep.counts || {};
      fill(out,
        h('div.imp-counts', [['matched', rep.matched.length], ['unmatched', rep.unmatched.length], ['dropped', rep.dropped?.length || 0]].map(([k, n]) =>
          h('div.imp-count.' + k, h('strong', n), h('span', t('sound.imp.' + k))))),
        rep.matched.length ? h('section.card', h('h3', t('sound.imp.matched')), h('div.imp-list', rep.matched.slice(0, 200).map(m => h('div.imp-row.ok', icon('check', 18), h('span.imp-tile', m.label || m.tile_id || m.tile), h('span.muted', '→ ' + (m.sound_name || m.sound || m.name || '')), m.by ? h('small.muted', t('sound.imp.via', {how: m.by})) : null)))) : null,
        rep.unmatched.length ? h('section.card', h('h3', t('sound.imp.unmatched')), h('div.imp-list', rep.unmatched.slice(0, 200).map(m => h('div.imp-row.bad', icon('stop', 16), h('span.imp-tile', m.label || m.tile_id || m.tile), h('span.muted', t('sound.imp.reason.' + (m.reason || 'no_match'))))))) : null,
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
  return h('section.card.sa-tools-card', {dataset: {tool: 'import'}}, h('h2', icon('download', 24), h('span', t('sound.imp.title'))), h('p', t('sound.imp.text')),
    h('div.lib-actions', h('button.btn.btn-large', {onclick: () => picker.click()}, icon('upload', 24), h('span', t('sound.imp.pick'))), status, picker, importBtn), out);
}

// ---- board backups: every playlist change keeps the previous version (last 20); restore is admin only ------------------
function backupsCard(ctx) {
  const backups = h('div.bk-list');
  const load = async () => {
    let list = [];
    try { list = await api('/api/sound/backups', undefined, {quiet: true}); } catch { /* none */ }
    backups.replaceChildren(...(list.length ? list.map(b => h('div.bk-row', h('span.bk-name', new Date(b.saved_at * 1000).toLocaleString()),
      h('button.btn.btn-small', {onclick: async () => {
        if (!(await confirmDialog(t('sound.backup.confirm'), {ok: t('sound.backup.restore')}))) return;
        try { await soundCall('/api/sound/backups/restore', {name: b.name}); toast(t('sound.backup.done'), 'good'); await ctx.reload({board: true}); } catch { /* toast shown */ }
      }}, icon('download', 18), h('span', t('sound.backup.restore'))))) : [h('p.muted', t('sound.backup.none'))]));
  };
  load();
  return h('section.card.sa-tools-card', {dataset: {tool: 'backups'}}, h('h2', icon('download', 24), h('span', t('sound.backup.title'))), h('small.muted', t('sound.backup.hint')), backups);
}

/** Weitere Werkzeuge: the tools an operator rarely needs. The import only shows when the relay to hockey-online is paired. */
export function toolsTab(ctx) {
  const slot = h('div.sa-tools-import');
  (async () => {
    let relay = null;
    try { relay = await api('/api/ho/relay/status', undefined, {quiet: true}); } catch { /* not connected */ }
    if (importConfigured(relay)) slot.replaceChildren(importCard(ctx));
  })();
  return h('div.sd-tab', h('h2.sa-tools-head', t('sound.tab.tools')), h('p.muted.small', t('sound.tool.lead')),
    tilesCard(), slot, backupsCard(ctx));
}

// ---- output ----------------------------------------------------------------------------------------------------
export function outputTab() {
  const card = h('section.card', h('h2', icon('speaker', 24), h('span', t('sound.out.title'))), h('p.muted', t('common.loading')));
  (async () => {
    let settings = {output_device: '', duck_level: 0.25};
    let devices = [];
    [settings, devices] = await Promise.all([
      api('/api/sound/settings', undefined, {quiet: true}).catch(() => settings),
      api('/api/sound/devices', undefined, {quiet: true}).then(r => r.devices).catch(() => devices)]);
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
    card.replaceChildren(h('h2', icon('speaker', 24), h('span', t('sound.out.title'))),
      field(t('sound.out.device'), sel), h('small.muted', t('sound.out.deviceHint')),
      field(t('sound.out.duck'), h('div.vol', duck, duckOut)), h('small.muted', t('sound.out.duckHint')),
      field(t('sound.musicVol'), h('div.vol', music, musicOut)), h('small.muted', t('sound.musicVolHint')),
      h('div.card-actions', h('button.btn.btn-large', {onclick: () => soundCall('/api/sound/test_tone', {}).catch(() => {})}, icon('volume', 24), h('span', t('sound.testTone')))));
  })();
  return h('div.sd-tab', h('div.out-grid', card));
}
