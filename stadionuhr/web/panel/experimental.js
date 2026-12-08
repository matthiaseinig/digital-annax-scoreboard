// Experimentell: effects, raw send, capture replay, live telegram log (today's "Labor" in index.html).
import {api, h, onMessage, state, t, toast} from './core.js';
import {icon} from './icons.js';
import {adminOnly, subHead} from './admin.js';
import {markTestLocked} from './testmode.js';
import {markGameKey} from './multifield.js';

const QUICK = [
  'XP T15 Start/Stop', 'XP T13 Ergebnis Heim', 'XP T14 Ergebnis Gast', 'XP SHIFT+T13 Heim -1', 'XP SHIFT+T14 Gast -1',
  'XP T10 Spielabschnitt', 'XP T5 Minuten', 'XP T6 Sekunden', 'XP T4 Normalzeit', 'XP T3 Vor/Rück',
  'XP T7 Hupe', 'XP T9 Auszeit Heim', 'XP T11 Auszeit Gast', 'XP T2 Sportart', 'XP T1 Löschen',
  'XD Strafe Heim 2 min', 'XD Strafe Gast 2 min', 'XD Strafe 5 min', 'XD Strafe löschen', 'XD 10 Min Heim', 'XD 10 Min Gast',
  'XD 30" Auszeit Heim', 'XD 30" Auszeit Gast'];

const time = v => (typeof v === 'number'
  ? new Date(v * 1000).toLocaleTimeString('de-DE', {hour12: false}) + '.' + String(Math.floor((v % 1) * 1000)).padStart(3, '0')
  : v);

export const experimentalPage = adminOnly({
  mount(view) {
    // effects
    const effects = h('div.button-wrap');
    api('/api/effects', undefined, {quiet: true}).then(e => {
      effects.replaceChildren(...e.available.map(name => markTestLocked(markGameKey(h('button.btn', {
        onclick: () => api('/api/effects/play', {name, max_duration_s: name === 'nibble_sweep' ? 40 : 30}).catch(() => {}),
      }, t('exp.fx.' + name))))), h('button.btn.btn-danger', {onclick: () => api('/api/effects/stop', {}).catch(() => {})}, t('exp.effectStop')));
    }).catch(() => effects.replaceChildren(h('p.muted', t('exp.loadFailed'))));

    // raw send
    let line = 'xp';
    const hex = h('input.text-input.mono', {type: 'text', value: 'a7 81 9d 81 9f 81 97 81 81 bf f9', 'aria-label': t('exp.hex'), spellcheck: 'false', autocomplete: 'off'});
    const out = h('pre.raw-out');
    const lineBtns = ['xp', 'xd'].map(l => h('button.btn.seg' + (l === line ? '.selected' : ''), {
      onclick: () => { line = l; lineBtns.forEach((b, i) => b.classList.toggle('selected', ['xp', 'xd'][i] === l)); },
    }, t('lab.line.' + l)));
    const send = repeat => api('/api/send/raw', {hex: hex.value, repeat, line}).then(d => { out.textContent = t('exp.sent', {n: repeat, hex: d.sent}); }).catch(() => {});

    // capture replay
    const capSel = h('select.text-input', {'aria-label': t('exp.capture')});
    const capTable = h('div.cap-table');
    const loadCaps = () => api('/api/captures', undefined, {quiet: true}).then(files => {
      capSel.replaceChildren(...files.map(f => h('option', {value: f}, f)));
    }).catch(() => {});
    const loadCap = async () => {
      const file = capSel.value;
      if (!file) return;
      try {
        const rows = await api('/api/captures/' + encodeURIComponent(file));
        capTable.replaceChildren(...rows.map(r => (r.mark !== undefined
          ? h('div.log-row.mark', h('span', time(r.t)), h('span', '- ' + r.mark))
          : h('div.log-row', h('span', time(r.t)), h('code', `${(r.line || 'xp').toUpperCase()} ${r.hex}`), h('span.small', `${r.kind} ${JSON.stringify(r.fields)}`),
            h('button.btn.btn-small', {onclick: () => api('/api/replay', {file, index: r.i}).then(() => toast(t('exp.replayed'))).catch(() => {})}, t('exp.replay'))))));
      } catch { /* toast shown */ }
    };

    // live log
    const hideDup = h('input', {type: 'checkbox', checked: true});
    const log = h('div.live-log');
    let lastHex = null;
    const addRow = f => {
      if (f.mark) {
        lastHex = null;
        log.prepend(h('div.log-row.mark', h('span', time(f.t)), h('span', '- ' + f.mark)));
      } else {
        if (hideDup.checked && f.hex === lastHex) return;
        lastHex = f.hex;
        log.prepend(h('div.log-row.' + (f.dir || 'rx'), h('span', time(f.t)), h('span', `${(f.line || 'xp').toUpperCase()} ${f.dir}`), h('code', f.hex), h('span.small', `${f.kind} ${JSON.stringify(f.fields)}`)));
      }
      while (log.children.length > 300) log.lastChild.remove();
    };
    const offF = onMessage('frame', m => addRow(m.frame));
    const offM = onMessage('mark', m => addRow(m.mark));
    api('/api/frames?limit=50', undefined, {quiet: true}).then(rows => rows.forEach(addRow)).catch(() => {});

    const markText = h('input.text-input', {type: 'text', 'aria-label': t('exp.markText')});
    markText.setAttribute('placeholder', t('exp.markPh'));
    const tx = h('span.chip');
    const upd = s => { tx.textContent = s.link.tx_enabled ? t('status.txOn', {transport: s.link.transport}) : t('status.txOff'); tx.className = 'chip ' + (s.link.tx_enabled ? 'chip-ok' : ''); };
    if (state) upd(state);

    view.append(h('div.page.page-scroll.page-exp',
      subHead(t('admin.experimental')),
      h('p.muted', t('exp.intro'), ' ', tx),
      h('div.exp-grid',
        h('section.card', h('h2', t('exp.effects')), h('p.muted.small', t('exp.effectsHint')), effects),
        h('section.card', h('h2', t('exp.raw')), hex, h('div.seg-row', ...lineBtns),
          h('div.button-wrap',
            h('button.btn', {onclick: () => api('/api/decode', {hex: hex.value}).then(d => { out.textContent = JSON.stringify(d, null, 1); }).catch(() => {})}, t('exp.decode')),
            h('button.btn.btn-blue', {onclick: () => send(1)}, icon('send', 20), h('span', t('exp.send'))),
            h('button.btn', {onclick: () => send(2)}, t('exp.send2'))),
          out),
        h('section.card', h('h2', t('exp.mark')), h('div.inline-row', markText,
          h('button.btn', {onclick: () => { const v = markText.value.trim(); if (v) api('/api/mark', {label: v}).then(() => { markText.value = ''; }).catch(() => {}); }}, t('exp.markBtn'))),
        h('div.button-wrap.quick-marks', ...QUICK.map(q => h('button.btn.btn-small', {onclick: () => api('/api/mark', {label: q}).catch(() => {})}, q)))),
        h('section.card', h('h2', t('exp.replayTitle')), h('div.inline-row', capSel, h('button.btn', {onclick: loadCap}, t('exp.load'))), capTable),
        h('section.card.span-2', h('h2', t('exp.live')),
          h('div.inline-row', h('label.check', hideDup, h('span', t('exp.hideDup'))), h('button.btn', {onclick: () => { log.replaceChildren(); lastHex = null; }}, t('exp.clear'))),
          log))));
    loadCaps();
    return {update: upd, destroy: () => { offF(); offM(); }};
  },
});

