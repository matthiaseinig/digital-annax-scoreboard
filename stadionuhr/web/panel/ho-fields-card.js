// The fields part of the HockeyOnline sheet (issue #217, several fields at one tournament): "Anzahl Felder" 1 / 2 / 3
// (POST /api/ho/fields/count; locked while the clock runs) and, with more than one field, one row per field from
// GET /api/ho/fields: Feld, Kopplung, Verbindung (seit), Spielbericht (Vorbereitung / Vor dem Spiel / Live / Beendet /
// Feld frei), offene Einträge, "Code eingeben" (the scorekeeper's 8 characters, POST /api/ho/fields/{A|B|C}/pair) and
// "Feld trennen" (with confirmation, POST /api/ho/fields/{A|B|C}/unpair). Operator login only.
// With one field the single relay section (ho-relay-card.js) is shown instead; this section then only holds the count.
// A code is never stored or shown again: the field is emptied as soon as it is sent.
import {api, confirmDialog, h, lang, t, toast} from './core.js';
import {codeComplete, CODE_LEN, fieldRow, normaliseCode, visibleFields} from './fields-math.js';

const REFRESH_MS = 3000;
const COUNTS = [1, 2, 3];

/** Text of a refused call: the server's German message for its code in the panel's language, else the message itself. */
export function failText(e) {
  const d = e && e.detail;
  const code = d && typeof d === 'object' ? d.code : null;
  if (code && ['clock_running', 'offer_link', 'multi_field', 'field_off', 'link_in_use', 'bad_count', 'bad_field'].includes(code)) return t('horelay.fields.err.' + code);
  return d && typeof d === 'object' && d.message ? d.message : t('horelay.fields.err.generic');
}

/** The section. ``paint(s)`` is called with every state of the sheet; ``onCount(n)`` tells the sheet to show or hide the
 * single relay section. */
export function fieldsSection({onCount = () => {}} = {}) {
  let ans = null, busy = false, last = 0, clockRunning = false, editing = null, stateCount = 1;
  const countBtns = COUNTS.map(n => h('button.btn.hof-count', {'aria-pressed': 'false', onclick: () => setCount(n)}, String(n)));
  const countHint = h('p.muted.hof-hint', {hidden: true}, t('horelay.fields.countLocked'));
  const rows = h('div.hof-rows');
  const el = h('section.pg-sheet-sec.ho-fields',
    h('h3', t('horelay.fields.title')),
    h('div.hof-count-row', h('span.hof-count-label', t('horelay.fields.count')), h('div.hof-counts', {role: 'group', 'aria-label': t('horelay.fields.count')}, ...countBtns)),
    countHint, rows);

  const count = () => Math.max(1, Number(ans?.count ?? stateCount) || 1);     // before the first read: the count of the state (multi_field.count)

  function paintCount() {
    countBtns.forEach((b, i) => {
      const on = COUNTS[i] === count();
      b.classList.toggle('selected', on);
      b.setAttribute('aria-pressed', String(on));
      b.disabled = clockRunning || busy || COUNTS[i] > (Number(ans?.max) || 3);
    });
    countHint.hidden = !clockRunning;
  }

  function row(f) {
    const v = fieldRow(f, lang);
    const name = h('strong.hof-name', t('horelay.fields.field', {f: v.field}));
    const dot = h('span.ho-dot.' + v.tone);
    const conn = h('span.hof-conn', dot, h('span', (v.connKey === 'online' ? t('horelay.fields.connected') : t('horelay.card.' + v.connKey)) + (v.since ? ' ' + t('horelay.fields.since', {time: v.since}) : '')));
    const mode = h('span.hof-mode' + (v.free ? '.hof-free' : ''), v.modeKey ? t('horelay.fields.mode.' + v.modeKey) : '-');
    const open = h('span.hof-open', v.paired ? t('horelay.pending', {n: v.open}) : '-');
    const pairing = h('span.hof-pairing', v.paired ? t('horelay.fields.paired') : t('horelay.fields.unpaired'));
    const action = v.paired
      ? h('button.btn.hof-act', {onclick: () => unpair(v.field), disabled: busy}, t('horelay.fields.unpair'))
      : h('button.btn.btn-blue.hof-act', {onclick: () => { editing = v.field; paintRows(); }, disabled: busy}, t('horelay.fields.enter'));
    const line = h('div.hof-row', {dataset: {field: v.field}},
      name, conn, h('span.hof-meta', pairing, mode, open), action);
    if (editing !== v.field || v.paired) return line;
    const input = h('input.text-input.ho-code.hof-input', {type: 'text', autocomplete: 'off', autocapitalize: 'characters', spellcheck: false,
      placeholder: t('horelay.fields.codePlaceholder'), 'aria-label': t('horelay.fields.codeFor', {f: v.field}), maxlength: '12', inputmode: 'text'});
    const go = h('button.btn.btn-blue', {disabled: true, onclick: () => pair(v.field, input)}, t('horelay.card.pair'));
    input.addEventListener('input', () => {
      const code = normaliseCode(input.value);
      go.disabled = busy || !codeComplete(code);
      msg.textContent = code.length >= CODE_LEN && !codeComplete(code) ? t('horelay.fields.codeBad') : '';
    });
    input.addEventListener('keydown', e => { if (e.key === 'Enter' && !go.disabled) pair(v.field, input); });
    const msg = h('p.muted.hof-msg', {'aria-live': 'polite'});
    const form = h('div.hof-form', {dataset: {field: v.field}},
      h('div.ho-code-row', input, go, h('button.btn', {onclick: () => { editing = null; paintRows(); }}, t('common.cancel'))), msg);
    setTimeout(() => input.focus(), 0);
    return h('div.hof-block', line, form);
  }

  function paintRows() {
    const multi = count() > 1;
    rows.hidden = !multi;
    if (multi) rows.replaceChildren(...visibleFields(ans).map(row));
    paintCount();
  }

  function show(next) {
    ans = next && typeof next === 'object' && Array.isArray(next.fields) ? next : ans;
    onCount(count());
    paintRows();
  }

  async function read() {
    last = Date.now();
    try { show(await api('/api/ho/fields', undefined, {quiet: true})); } catch { /* not an operator, or an older Pi: the section stays as it was */ }
  }

  async function setCount(n) {
    if (busy || clockRunning || n === count()) return;
    busy = true; paintCount();
    try { await api('/api/ho/fields/count', {count: n}, {quiet: true}); await read(); } catch (e) { toast(failText(e), 'bad'); }
    busy = false; paintRows();
  }

  async function pair(field, input) {
    const code = normaliseCode(input.value);
    if (busy || !codeComplete(code)) return;
    input.value = '';                     // the code is single use and secret: gone from the screen at once
    busy = true; editing = null; paintRows();
    try { await api(`/api/ho/fields/${field}/pair`, {code}, {quiet: true}); await read(); } catch (e) { toast(failText(e), 'bad'); }
    busy = false; paintRows();
  }

  async function unpair(field) {
    if (busy || !await confirmDialog(t('horelay.fields.unpairConfirm', {f: field}), {ok: t('horelay.fields.unpair')})) return;
    busy = true; paintRows();
    try { await api(`/api/ho/fields/${field}/unpair`, {}, {quiet: true}); await read(); } catch (e) { toast(failText(e), 'bad'); }
    busy = false; paintRows();
  }

  paintRows();
  return {
    el,
    known: () => ans !== null,
    paint(s) {
      const run = s?.clock?.running === true;
      const n = Number(s?.multi_field?.count) || 1;
      if (run !== clockRunning || (ans === null && n !== stateCount)) { clockRunning = run; stateCount = n; paintRows(); }
      if (!busy && editing === null && Date.now() - last >= REFRESH_MS) read();
    },
  };
}
