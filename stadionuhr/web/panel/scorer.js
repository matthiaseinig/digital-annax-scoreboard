// Torschütze: scorer and up to two assists by jersey number, always optional and
// never blocking the game. After a goal ("+") a compact number pad is docked inside the scoring team's column over its
// penalty rows (in the Verlauf: a strip above the list), never over the clock, Start, the score buttons, Auszeit, Strafe
// or the tab bar. At small heights (800x480, max-height 560px) the docked element is only one "Torschütze" button whose
// tap opens the same entry as a dialog (keys at the touch minimum). It ends after 8 s without a touch (every touch renews
// the 8 s), on save, on "Schließen", on a change of page or view and when the goal is revoked; it targets the goal by the id the goal answer carries. The goal's row
// sheet in the Verlauf opens the same entry for a later edit. Names come from the lineup (GET /api/roster/{side}). Saved with POST /api/goal/scorer: a journal entry,
// the board score is never changed.
import {api, h, onState, openDialog, state, t, teamName, toast} from './core.js';

const AUTO_MS = 8000;
const FIELDS = ['scorer', 'a1', 'a2'];
const SMALL = '(max-height: 560px)';   // the media query of the panel's 800x480 layout
let floating = null;                 // the open quick entry (a newer goal replaces it)
window.addEventListener('hashchange', () => closeGoalPrompt());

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

/** The entry panel: three fields, number pad, Speichern. ``selector`` goes into the request ({goal_id} or {team, index}). */
function entry({side, selector, initial, onSaved, onClose, onGone}) {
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
      if (e?.status === 404 && onGone) { onGone(); return; }          // the goal was revoked meanwhile: say so, nothing saved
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

/** Closes the open quick entry (page or view change). */
export function closeGoalPrompt() { floating?.close(); }

/** After a goal of ``side``, ``goalId`` the id the goal answer carries: the optional quick entry, docked in ``host`` (an
 * element or a function giving it), never modal. The clock and every other control stay usable and uncovered. */
export function goalPrompt(side, goalId, host) {
  floating?.close();
  const dock = typeof host === 'function' ? host() : host;
  if (!goalId || !dock) return;
  const goals = state?.[side]?.score ?? 0;
  let timer = null;
  const close = () => { clearTimeout(timer); off(); el.remove(); if (floating?.el === el) floating = null; };
  const renew = () => { clearTimeout(timer); timer = setTimeout(close, AUTO_MS); };       // each touch: 8 s more, never forever
  const gone = () => { toast(t('sc.gone'), 'bad'); close(); };
  const small = window.matchMedia(SMALL).matches;
  const open = () => { close(); goalSheet({side, selector: {goal_id: goalId}, goals, onGone: () => toast(t('sc.gone'), 'bad')}); };
  const content = small ? h('button.btn.btn-blue.sc-open', {onclick: open}, t('sc.open'))
    : entry({side, selector: {goal_id: goalId}, onSaved: close, onClose: close, onGone: gone});
  const el = h('section.sc-dock' + (small ? '.sc-dock-btn' : ''), {role: 'group', 'aria-label': `${t('sc.title')} · ${teamName(side)}`}, content);
  el.addEventListener('pointerdown', renew);
  const off = onState(s => { if (!dock.isConnected || dock.closest('[hidden]') || (s[side]?.score ?? 0) < goals) close(); });   // revoked, or left
  dock.append(el);
  renew();
  floating = {el, close};
}

/** The entry as a dialog: for a goal row of the Verlauf (a later edit) and for the docked button at small heights (``goals``:
 * the score after the goal; the dialog closes with the message when the score falls below it, a revoke from another device). */
function goalSheet({side, selector, initial, refresh, onGone, goals}) {
  let off = null;
  openDialog({
    title: `${t('sc.title')} · ${teamName(side)}`,
    className: 'dialog-small sc-sheet',
    onClose: () => off?.(),
    body: (el, close) => {
      el.append(entry({side, selector, initial, onSaved: () => { refresh?.(); close(); }, onClose: close,
        onGone: onGone && (() => { onGone(); close(); })}));
      if (goals != null && onGone) off = onState(s => { if ((s[side]?.score ?? 0) < goals) { onGone(); close(); } });   // revoked elsewhere
    }});
}

export function scorerSheet(row, refresh) {
  goalSheet({side: row.side, selector: {goal_id: row.id}, initial: {scorer: row.n, assists: (row.assists || []).map(a => a.n)}, refresh});
}
