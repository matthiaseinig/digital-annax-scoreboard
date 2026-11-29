// Testspiel and Übungsmodus on the panel. The orange band "TESTSPIEL" (or "ÜBUNG")
// at the top of the Spiel tab while a test game runs, with "Tafel nicht ansteuern" and "Testspiel beenden". It takes its
// own room in the page flow (the pages below shrink), so it never lies on top of a tab or a control. In an Übung
// (Mehr > Übungsmodus, "ohne HockeyOnline üben") the band also carries the guided steps: ten steps, each checked against
// the journal of the practice game, any step can be skipped; the last one is the band's "Testspiel beenden".
import {api, confirmDialog, h, setState, state, switchRow, t, toast, ui} from './core.js';
import {icon} from './icons.js';

const post = (path, body = {}) => api(path, body).then(setState).catch(() => {});

/** The test or practice game that runs: the journal alone says so (the server keeps the hockey-online link in line). */
export function testKind(s) {
  return s?.journal?.test || null;
}

/** Before anything that starts a new game (a mode, "Neues Spiel", Eisdisco, a real hockey-online game, a new Übung)
 * while a test or practice game runs: "Testspiel beenden?". On yes the server ends the test with its files on that very
 * call; on no nothing happens. Without a test game: true, nothing asked. */
export async function confirmEndTest(s = state) {
  if (!testKind(s)) return true;
  return confirmDialog(t('test.endFirst'), {ok: t('test.end')});
}

export async function endTestGame() {
  if (await confirmDialog(t('test.endConfirm'), {ok: t('test.end')})) {
    await post('/api/ho/test/end');
    ui.navigate('#game');
  }
}

/** "Tafel nicht ansteuern" for this game (POST /api/ho/board-mute). */
export function boardMuteSwitch() {
  const sw = switchRow(t('test.mute'), false, on => post('/api/ho/board-mute', {on}), t('test.muteHint'));
  return {el: sw.el, update(s) { sw.input.checked = !!s.board_mute; }};
}

export async function startPractice() {
  if (testKind(state) ? !await confirmEndTest() : !await confirmDialog(t('practice.startConfirm'), {ok: t('practice.start')})) return;
  try {
    setState(await api('/api/practice/start', {}, {quiet: true}));
    ui.navigate('#game');
  } catch (e) { toast(e?.detail?.message || t('practice.failed'), 'bad'); }    // game_running: the server says why
}

// ---- the band ------------------------------------------------------------------------------------------------------------
/** The band; put it first in the view and give the view the class "has-band" while it shows (game.js), so the page
 * below gets the rest of the height. */
export function testBand() {
  const label = h('strong.tb-label'), mute = boardMuteSwitch(), practice = practiceSteps();
  const el = h('div.test-band', {hidden: true, role: 'status'}, label, practice.el, mute.el,
    h('button.btn.btn-danger.btn-end.tb-end', {onclick: endTestGame}, icon('stop', 20), h('span', t('common.end'))));
  return {
    el,
    update(s) {
      const kind = testKind(s);
      el.hidden = !kind;
      practice.update(s);
      if (!kind) return;
      label.textContent = kind === 'practice' ? t('test.bandPractice') : t('test.band');
      mute.update(s);
    },
  };
}

// ---- Übungsmodus -----------------------------------------------------------------------------------------------------------
// Each step: a key for its text and a check on the journal entries (after the previous step's entry) or the state.
const has = (type, body = {}) => e => e.type === type && Object.entries(body).every(([k, v]) => e.body?.[k] === v);
const STEPS = [
  {key: 'connect', state: s => s.journal?.test === 'practice' || !!s.ho?.linked},
  {key: 'countdown', state: s => s.pregame?.countdown?.state === 'done' || !s.pregame?.active},
  {key: 'begin', seq: [has('pregame.begin'), has('clock.run', {running: true}), has('clock.run', {running: false})]},
  {key: 'penalty', seq: [has('penalty.start', {team: 'guest', number: 12, minutes: 2})]},
  {key: 'goal', seq: [has('clock.run', {running: true}), has('goal.mark', {team: 'home'})]},
  {key: 'goalie', seq: [has('goalie.change', {team: 'guest', action: 'empty'}), has('goalie.change', {team: 'guest', action: 'in'})]},
  {key: 'timeout', seq: [has('timeout', {team: 'home'})]},
  {key: 'verlauf', seq: [e => e.type === 'row.correct' && Math.abs((e.body?.gs ?? -99) - (e._target_gs ?? -1)) === 1]},
  {key: 'period', seq: [has('period.end'), e => e.type === 'period.start' && e.period >= 2]},
  {key: 'end', state: () => false},
];

/** Which steps are done, in order, from the entries and the state; ``skipped`` holds step indexes skipped by hand. */
export function practiceProgress(entries, s, skipped = new Set()) {
  const byId = Object.fromEntries(entries.map(e => [e.id, e]));
  const list = entries.map(e => (e.type === 'row.correct' && byId[e.target] ? {...e, _target_gs: byId[e.target].gs} : e));
  let at = 0, done = 0;
  for (let i = 0; i < STEPS.length; i += 1) {
    const st = STEPS[i];
    if (skipped.has(i)) { done = i + 1; continue; }
    if (st.state) { if (!st.state(s)) break; done = i + 1; continue; }
    let ok = true;
    for (const pred of st.seq) {
      const j = list.findIndex((e, k) => k >= at && pred(e));
      if (j < 0) { ok = false; break; }
      at = j + 1;
    }
    if (!ok) break;
    done = i + 1;
  }
  return done;
}

/** The guided steps of an Übung, inside the band (never on top of the page). */
export function practiceSteps() {
  let entries = [], seen = null;
  const skipped = new Set();
  const n = h('span.po-n'), text = h('p.po-text'), bar = h('i');
  const skip = h('button.btn.po-skip', {onclick: () => { skipped.add(current); paint(state); }}, t('practice.skip'));
  const el = h('div.tb-practice', {hidden: true},
    h('div.po-head', h('strong', t('practice.title')), n, h('div.po-bar', bar)), text, skip);
  let current = 0;
  function paint(s) {
    current = practiceProgress(entries, s, skipped);
    const i = Math.min(current, STEPS.length - 1);
    n.textContent = `${i + 1} / ${STEPS.length}`;
    text.textContent = t('practice.step.' + STEPS[i].key);
    bar.style.width = `${(current / STEPS.length) * 100}%`;
    skip.hidden = i === STEPS.length - 1;
  }
  async function load() {
    try { entries = (await api('/api/journal', undefined, {quiet: true})).entries; } catch { /* keep */ }
    paint(state);
  }
  return {
    el,
    update(s) {
      const on = s.journal?.test === 'practice';
      el.hidden = !on;
      if (!on) { skipped.clear(); return; }
      const key = `${s.journal.epoch}:${s.journal.seq}:${s.journal.pending || 0}`;
      if (key !== seen) { seen = key; load(); } else paint(s);
    },
  };
}
