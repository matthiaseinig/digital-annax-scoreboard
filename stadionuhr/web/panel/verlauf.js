// Spielverlauf: the Verlauf sub view of the Spiel tab. It is opened by the fixed "Verlauf" button in the Spiel page's action row
// (next to "Alle Strafen"; remembered per device) and left by its back bar at the top, like the Strafen page. LEFT the clock column, always controllable: teams with score and +, phase, clock,
// START/STOPP (Space works as on the Spiel page), HUPE, Drittel beenden, Uhr stellen, the penalty slots of both teams (a
// running one shows number and time and opens its penalty, a free one enters a penalty), and per team Auszeit, Torhüter,
// Strafe. RIGHT the play-by-play (pbp.js: square tiles in the team colours either side of a central time line),
// newest first (⇅ for game order), filters; a local row opens its sheet (time ±1 s / ±10 s, team, number, delete).
// P1: local rows are "nur lokal", hockey-online's rows are marked "HockeyOnline". Names come from the game copy's lineup.
import {api, confirmDialog, h, mmss, openDialog, setState, state, t, teamName, toast} from './core.js';
import {clockDialog, penaltyDialog} from './dialogs.js';
import {endPeriodQuestion, nextPeriodQuestion, penaltyEditDialog} from './penalties.js';
import {goalieButton} from './goalie.js';
import {liveClock} from './livetime.js';
import {markGameKey} from './multifield.js';
import {markTestLocked} from './testmode.js';
import {timeoutUndoHold} from './timeout-undo.js';
import {icon} from './icons.js';
import {scorerSheet} from './scorer.js';
import {goalieWhat, pbpList} from './pbp.js';

const VIEW_KEY = 'stadionuhr.game.view';
const post = (path, body = {}) => api(path, body).then(setState).catch(() => {});
const listeners = new Set();

export function gameView() {
  try { return localStorage.getItem(VIEW_KEY) === 'verlauf' ? 'verlauf' : 'spiel'; } catch { return 'spiel'; }
}
export function setGameView(v) {
  try { localStorage.setItem(VIEW_KEY, v); } catch { /* private window: not remembered */ }
  listeners.forEach(fn => fn(v));
}

const FILTERS = {all: () => true, goal: r => r.kind === 'goal', penalty: r => r.kind === 'penalty', goalie: r => r.kind === 'goalie', timeout: r => r.kind === 'timeout'};

function rowText(r) {
  const who = r.n != null ? `#${r.n}${r.name ? ' ' + r.name : ''}` : (r.name || '');
  if (r.kind === 'goal') {
    const as = (r.assists || []).map(a => `#${a.n}${a.name ? ' ' + a.name : ''}`).join(', ');
    return t('vl.goal', {team: teamName(r.side)}) + (who ? ' · ' + who : ' · ' + t('vl.scorerOpen')) + (as ? ` (${t('vl.assists')}: ${as})` : '');
  }
  if (r.kind === 'penalty') return `${r.minutes ? r.minutes + "'" : ''} ${teamName(r.side)}${who ? ' · ' + who : ''}`.trim();
  if (r.kind === 'timeout') return t('vl.timeout', {team: teamName(r.side)});
  if (r.kind === 'goalie') return `${teamName(r.side)} · ${goalieWhat(r)}${who ? ' · ' + who : ''}`;
  return '';
}

/** Delete after the confirmation, for the sheet and for the play-by-play's Delete key (hockey-online: tap tile, Delete, confirm). */
export async function deleteRow(r, refresh, close) {
  if (!await confirmDialog(t('vl.deleteConfirm'), {ok: t('vl.delete'), danger: true})) return;
  try { await api(`/api/history/${encodeURIComponent(r.id)}/delete`, {}, {quiet: true}); refresh(); close?.(); } catch { toast(t('vl.failed'), 'bad'); }
}

/** The edit sheet of a local row: goal: scorer and assists, time, team, number; penalty: time, team, number; timeout and goalie change: time, team
 * (no player; a goalie change shows what happened). Nothing is applied until Speichern (#301): the title shows the resulting row, Abbrechen
 * and the close key drop the changes. ``del`` false: no Delete key (the play-by-play of the Verlauf view has its own, #279). */
export function rowSheet(r, refresh, {del = true} = {}) {
  const player = r.kind === 'goal' || r.kind === 'penalty';
  openDialog({
    title: `${rowText(r)} · ${r.period}. ${t('vl.period')} ${r.clock}`,
    className: 'dialog-small vl-sheet',
    body: (el, close) => {
      let delta = 0, side = r.side, n = r.n ?? null;
      const len = state?.clock?.period_length || 3600;
      const el0 = Number.isFinite(r.elapsed) ? r.elapsed : 0;
      const header = () => el.parentElement.querySelector('h2');
      const paint = () => {
        const sec = Math.floor(Math.max(0, Math.min(len, el0 + delta)));
        const clock = delta === 0 ? r.clock : `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;
        const now = {...r, side, n};
        header().textContent = `${rowText(now)} · ${r.period}. ${t('vl.period')} ${clock}`;
        save.disabled = delta === 0 && side === r.side && n === (r.n ?? null);
      };
      const save = h('button.btn.btn-large.btn-blue.vl-save', {onclick: async () => {
        const body = {};
        if (delta !== 0) body.delta = delta;
        if (side !== r.side) body.team = side;
        if (player && n !== (r.n ?? null)) body.number = n;
        try { await api(`/api/history/${encodeURIComponent(r.id)}/correct`, body, {quiet: true}); refresh(); close(); }
        catch { toast(t('vl.failed'), 'bad'); }
      }}, t('common.save'));
      const step = d => { delta += d; paint(); };
      const swap = h('button.btn.btn-large.vl-swap', {onclick: () => { side = side === 'home' ? 'guest' : 'home'; paint(); }}, t('vl.swapTeam'));
      const num = h('input.text-input.vl-num', {type: 'number', min: 0, max: 999, inputmode: 'numeric', value: r.n ?? '', placeholder: t('vl.numberOptional'), 'aria-label': t('vl.numberOptional'),
        oninput: () => { n = num.value === '' ? null : Math.max(0, Math.min(999, parseInt(num.value, 10) || 0)); paint(); }});
      el.append(
        ...(r.kind === 'goalie' ? [h('p.vl-info', {role: 'status'}, t('vl.goalieInfo', {what: goalieWhat(r), team: teamName(r.side)}))] : []),
        ...(r.kind === 'goal' ? [h('button.btn.btn-large', {onclick: () => { close(); scorerSheet(r, refresh); }}, t('sc.edit'))] : []),
        h('span.field-label', t('vl.time')),
        h('div.vl-steps', ...[-10, -1, 1, 10].map(d => h('button.btn.btn-large', {onclick: () => step(d)}, (d > 0 ? '+' : '') + d + ' s'))),
        swap,
        ...(player ? [h('div.vl-numrow', num)] : []),
        h('p.muted.vl-note', t('vl.localOnly')),
        h('div.dialog-actions',
          ...(del ? [h('button.btn.btn-large.btn-danger', {onclick: () => deleteRow(r, refresh, close)}, t('vl.delete'))] : []),
          h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')),
          save));
      paint();
    },
  });
}

/** The penalty slots of the clock column: per team its name and its two board slots, running or free. */
export function penaltySlots(s) {
  return ['home', 'guest'].map(side => ({
    side, name: s[side]?.short || teamName(side),
    slots: [0, 1].map(slot => {
      const p = (s[side]?.penalties || [])[slot];
      const on = !!p && p.remaining > 0;
      return {side, slot, on, number: on ? (p.number ?? null) : null, time: on ? mmss(p.remaining) : '', hold: on && !!p.hold};
    }),
  }));
}

/** Per team a row of its two slot buttons (it sits in that team's action column, under the team's name). */
function penaltyRows() {
  const rows = ['home', 'guest'].map(side => {
    const slots = [0, 1].map(slot => h('button.btn.vl-pen', {onclick: () => {
      const p = state?.[side]?.penalties?.[slot];
      if (p && p.remaining > 0) penaltyEditDialog(side, slot); else penaltyDialog(side);
    }}, h('span.vl-pen-num'), h('span.vl-pen-time')));
    return {el: h('div.vl-pen-row', ...slots), slots};
  });
  return {
    el: {home: rows[0].el, guest: rows[1].el},
    update(s) {
      penaltySlots(s).forEach((team, i) => {
        const r = rows[i];
        team.slots.forEach((sl, k) => {
          const b = r.slots[k];
          b.classList.toggle('on', sl.on);
          b.classList.toggle('held', sl.hold);
          b.setAttribute('aria-label', sl.on ? t('pen.openEdit') : t('pen.freeSlot'));
          b.children[0].textContent = sl.on ? (sl.number != null ? '#' + sl.number : t('game.noNumber')) : '-';
          b.children[1].textContent = sl.time;
        });
      });
    },
  };
}

/** The Verlauf's Auszeit key: a tap calls the team's timeout as before; holding it 2.5 s takes the last one back (#370). */
function timeoutKey(side) {
  const btn = markGameKey(h('button.btn.vl-act.btn-timeout', {onclick: () => post('/api/timeout', {team: side})}, icon('timeout', 22), h('span', t('vl.timeoutBtn'))));
  timeoutUndoHold(btn, side);
  return btn;
}

function clockColumn() {
  const team = side => {
    const name = h('span.vl-team-name'), score = h('output.vl-score', '0');
    const plus = markGameKey(h('button.btn.vl-plus.btn-primary', {'aria-label': t('vl.goalFor', {team: teamName(side)}), onclick: () => api('/api/score', {team: side, delta: 1}).then(setState).catch(() => {})}, icon('plus', 28)));
    return {el: h('div.vl-team', name, score, plus), update(s) { name.textContent = s[side].short || teamName(side); score.textContent = String(s[side].score); }};
  };
  const home = team('home'), guest = team('guest');
  const phase = h('span.vl-phase'), clock = h('div.vl-clock');
  const live = liveClock(text => { clock.textContent = text; });   // the last minute counts on every screen refresh (#423)
  const run = markTestLocked(h('button.btn.startstop.vl-run', {onclick: () => (state && state.timeout.active ? post('/api/timeout/cancel') : post('/api/clock/toggle'))}, h('span')));
  const period = h('button.btn.btn-blue.vl-period', {onclick: async () => {
    const s = state;
    if (s.phase === 'intermission') {
      const q = nextPeriodQuestion(s);        // a break in the middle of a period: "next" ends it early (#206)
      if (q === null || await confirmDialog(q)) post('/api/period/next');
    } else if (s.phase !== 'final' && await confirmDialog(endPeriodQuestion(s))) post('/api/period/end');
  }});
  const setClock = h('button.btn.vl-setclock', {onclick: () => { if (state && state.phase !== 'final') clockDialog(); }}, icon('stopwatch', 22), h('span', t('game.setClock')));
  const pens = penaltyRows();   // the slots go in each team's action column
  const goalies = [];
  const perTeam = side => { const gk = goalieButton(side); goalies.push(gk); return h('div.vl-actions-team', h('strong', teamName(side)), pens.el[side],
    timeoutKey(side),
    gk.el,
    markGameKey(h('button.btn.vl-act.btn-penalty', {onclick: () => penaltyDialog(side)}, icon('penalty', 22), h('span', t('vl.penaltyBtn'))))); };
  const acts = h('div.vl-actions', perTeam('home'), perTeam('guest'));
  const el = h('section.vl-col', h('div.vl-teams', home.el, guest.el), h('div.vl-clockbox', phase, clock), run,
    h('div.vl-row', period, setClock), acts);
  return {
    el,
    stop() { live.stop(); },
    update(s) {
      home.update(s); guest.update(s);
      const to = s.timeout.active, pause = s.phase === 'intermission';
      phase.textContent = to ? t('game.timeoutLabel', {team: teamName(s.timeout.team)}) : pause ? t('game.pause') : `${s.period}. ${t('vl.period')}`;
      const counts = !to && !pause && !el.closest('[hidden]');     // a hidden view, a timeout and a break count nothing per frame
      const gameText = counts ? live.feed(s.clock) : (live.stop(), s.clock.display);
      clock.textContent = to ? mmss(s.timeout.remaining) : pause ? s.intermission.display : gameText;
      run.classList.toggle('running', s.clock.running && !to);
      run.children[0].textContent = to ? t('game.endTimeout') : s.clock.running ? t('game.stop') : (pause ? t('game.startNext') : t('game.start'));
      run.disabled = s.phase === 'final';
      period.textContent = pause ? t('game.nextPeriod') : t('game.endPeriod');
      period.disabled = s.phase === 'final';
      pens.update(s);
      goalies.forEach(g => g.update(s));
    },
  };
}

/** What the list's rows depend on: when it changes, the rows have to be fetched again. ``game``: "Spiel fortsetzen" brings back
 *  another game in the same epoch, with no new entry (#445). */
export const journalKey = s => `${s.journal?.epoch}:${s.journal?.game}:${s.journal?.seq}:${s.journal?.pending || 0}:${s.ho?.stand || ''}:${s.ho?.linked ? 1 : 0}`;

/** The two notes above a play-by-play list (the Verlauf sub view and the wide Verlauf view share them): the board's score and the
 *  list's running score differ (a deleted or swapped row), and the journal card is full (rows wait). ``rowsKey`` is the journalKey the
 *  rows were fetched at: while the board is ahead of the rows (a goal from another device), the score hint keeps its last text
 *  instead of comparing the new score with old rows (#273). */
export function listNotes() {
  const hint = h('p.vl-hint', {hidden: true, role: 'status'});
  const jerr = h('p.vl-jerr', {hidden: true, role: 'alert'}, t('vl.journalError'));
  return {
    els: [jerr, hint],
    update(s, rows, rowsKey) {
      jerr.hidden = !s.journal_error;
      if (rowsKey !== journalKey(s)) return;
      const goals = rows.filter(r => r.source === 'local' && r.kind === 'goal'), last = goals.length ? goals[goals.length - 1].score : '0:0';
      const board = `${s.home.score}:${s.guest.score}`;
      hint.hidden = last === board;   // no rows and a board that is not 0:0 differ too (#273)
      if (!hint.hidden) hint.textContent = t('vl.scoreHint', {board, list: last});
    },
  };
}

/** The Verlauf view (shown instead of the Spiel page while the switch says Verlauf). */
export function verlaufView() {
  const col = clockColumn();
  let rows = [], rowsKey = null, filter = 'all', newest = true, seen = null, loading = false, again = false;
  const pbp = pbpList({newestFirst: true, onRow: r => rowSheet(r, refresh)});   // the play-by-play component (pbp.js)
  const list = pbp.el;
  list.classList.add('vl-list');
  const fbtn = k => h('button.btn.seg.vl-filter', {onclick: () => { filter = k; paintList(); }}, t('vl.filter.' + k));
  const fbtns = Object.fromEntries(Object.keys(FILTERS).map(k => [k, fbtn(k)]));
  const order = h('button.btn.vl-order', {'aria-label': t('vl.order'), title: t('vl.order'), onclick: () => { newest = !newest; pbp.setNewestFirst(newest); paintList(); }}, '⇅');
  const back = h('button.btn.btn-quiet.vl-back', {onclick: () => setGameView('spiel')}, icon('back'), h('span', t('common.back')));
  const bar = h('div.vl-bar', back, h('h2', t('vl.title')));   // the back bar at the top, as on the Strafen page
  const head = h('div.vl-head', h('div.seg-row.vl-filters', ...Object.values(fbtns)), order);
  const notes = listNotes();
  const el = h('div.page.page-verlauf', {hidden: true}, bar, col.el, h('section.vl-main', head, ...notes.els, list));

  async function refresh() {
    if (loading) { again = true; return; }
    loading = true;
    const k = seen;
    try { rows = (await api('/api/history', undefined, {quiet: true})).rows; rowsKey = k; } catch { /* keep the last list */ }
    loading = false;
    paintList();
    if (state) notes.update(state, rows, rowsKey);
    if (again) { again = false; refresh(); }
  }
  function paintList() {
    for (const [k, b] of Object.entries(fbtns)) { b.classList.toggle('selected', k === filter); b.setAttribute('aria-pressed', String(k === filter)); }
    const shown = rows.filter(r => r.kind === 'period' || r.kind === 'end' || FILTERS[filter](r));
    pbp.set(shown, state);
  }
  return {
    // returns the unsubscribe: the Spiel page calls it when it goes (#317: each mount of it stayed here, alive and updated on every switch)
    el, onChange: fn => { listeners.add(fn); return () => listeners.delete(fn); },
    update(s) {
      col.update(s);
      notes.update(s, rows, rowsKey);
      const key = journalKey(s);
      if (!el.hidden && key !== seen) { seen = key; refresh(); }
    },
    shown() { seen = null; },
    stop() { col.stop(); },   // the page goes: its clock counts no hundredths any more (#436)
  };
}
