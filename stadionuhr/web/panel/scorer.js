// Torschütze: scorer and up to two assists by jersey number, always optional. A tap on "+" only counts the goal (and starts the
// goal music on the server); the entry is opened later from the goal's row in the Verlauf (scorerSheet). Names come from the lineup
// (GET /api/roster/{side}). Saved with POST /api/goal/scorer: a journal entry, the board score is never changed.
import {api, h, openDialog, t, teamName, toast} from './core.js';

const FIELDS = ['scorer', 'a1', 'a2'];
/** The pad's state machine: fields {scorer, a1, a2} hold digit strings; a digit appends (at most 3), "back" removes one. */
export function padKey(fields, active, key) {
  const cur = fields[active] || '';
  if (key === 'back') return {...fields, [active]: cur.slice(0, -1)};
  return /^\d$/.test(key) && cur.length < 3 ? {...fields, [active]: cur + key} : fields;
}

/** The request body for the entered fields: scorer null clears; assists only with a scorer, no duplicates. */
export function scorerBody(fields) {
  const num = v => (v === '' || v == null ? null : parseInt(v, 10));
  const scorer = num(fields.scorer);
  const assists = scorer == null ? [] : [num(fields.a1), num(fields.a2)].filter((n, i, a) => n != null && n !== scorer && a.indexOf(n) === i);
  return {scorer, assists};
}

/** The entry panel: three fields, number pad, Speichern. ``selector`` goes into the request ({goal_id}). */
function entry({side, selector, initial, onSaved, onClose}) {
  let fields = {scorer: initial?.scorer != null ? String(initial.scorer) : '', a1: String(initial?.assists?.[0] ?? ''), a2: String(initial?.assists?.[1] ?? '')};
  let active = 'scorer', players = [];
  const label = k => (k === 'scorer' ? t('sc.scorer') : t('sc.assistShort', {n: k === 'a1' ? 1 : 2}));
  const nameOf = v => (v === '' ? '' : players.find(p => String(p.n) === v)?.name || '');
  const btns = Object.fromEntries(FIELDS.map(k => [k, h('button.btn.sc-field', {onclick: () => { active = k; paint(); }, 'aria-label': k === 'scorer' ? t('sc.scorer') : t('sc.assist', {n: k === 'a1' ? 1 : 2})},
    h('small', label(k)), h('strong.sc-num'), h('small.sc-name'))]));
  const key = k => h('button.btn.sc-key', {onclick: () => { fields = padKey(fields, active, k); paint(); }}, k);
  const save = h('button.btn.btn-blue.sc-save', {onclick: async () => {
    save.disabled = true;
    try {
      await api('/api/goal/scorer', {...selector, ...scorerBody(fields)}, {quiet: true});
      toast(t('sc.saved'));
      onSaved?.();
    } catch (e) {
      toast(e?.detail?.message || t('sc.failed'), 'bad'); save.disabled = false;
    }
  }}, t('sc.save'));
  const back = h('button.btn.sc-back', {onclick: () => { fields = padKey(fields, active, 'back'); paint(); }, 'aria-label': t('sc.back')}, '⌫');
  const el = h('div.sc-body',
    h('div.sc-fields', ...FIELDS.map(k => btns[k])),
    h('div.sc-pad', ...['1', '2', '3', '4', '5', '6', '7', '8', '9', '0'].map(key)),
    h('div.sc-actions', back, save, h('button.btn.sc-close', {onclick: () => onClose?.()}, t('sc.close'))));
  function paint() {
    FIELDS.forEach(k => {
      btns[k].classList.toggle('selected', k === active);
      btns[k].setAttribute('aria-pressed', String(k === active));
      btns[k].querySelector('.sc-num').textContent = fields[k] === '' ? '-' : '#' + fields[k];
      btns[k].querySelector('.sc-name').textContent = nameOf(fields[k]);
    });
  }
  paint();
  api('/api/roster/' + side, undefined, {quiet: true}).then(r => { players = r.players || []; paint(); }).catch(() => { /* no lineup: numbers only */ });
  return el;
}

/** The entry as a dialog, for a goal row of the Verlauf (a later edit). */
function goalSheet({side, selector, initial, refresh}) {
  openDialog({
    title: `${t('sc.title')} · ${teamName(side)}`,
    className: 'dialog-small sc-sheet',
    body: (el, close) => {
      el.append(entry({side, selector, initial, onSaved: () => { refresh?.(); close(); }, onClose: close}));
    }});
}

export function scorerSheet(row, refresh) {
  goalSheet({side: row.side, selector: {goal_id: row.id}, initial: {scorer: row.n, assists: (row.assists || []).map(a => a.n)}, refresh});
}
