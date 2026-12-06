// Pregame card "Eisplan heute" (issue #19, docs/EISPLAN-ANALYSE.md): the rink's plan of the day from the feed, with "Übernehmen"
// for a game or tournament entry (suggested mode and both teams, after a confirmation, never during a game). The operator
// panel only: the board and the fan display never see the plan (titles hold booking and teacher names).
import {api, h, hasKey, onState, openDialog, setState, state, t, toast, ui} from './core.js';
import {badgeKey, dayMarks, offerPlan, shiftDay, timeLabel} from './eisplan-math.js';
import {enterMode, isPristine, loadPresets, presetLabel} from './start.js';
import {entryReference, offerCheck} from './ho-offer.js';
import {soundCall} from './sound.js';
import {confirmEndTest} from './testgame.js';

const REFRESH_MS = 5 * 60 * 1000;
const RETRY_MS = 30 * 1000;      // a failed load is tried again after 30 s, then 60 s, 120 s ... up to REFRESH_MS
const berlinToday = () => new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
const fetchDay = date => api('/api/eisplan?date=' + date, undefined, {quiet: true});
const errMsg = e => {
  const d = e && typeof e.detail === 'object' ? e.detail : null;
  return d?.code && hasKey('eplan.err.' + d.code) ? t('eplan.err.' + d.code) : (d?.message || t('err.network'));
};

const rangeText = e => e.all_day ? t('eplan.allDay') : `${timeLabel(e.start)} - ${timeLabel(e.end)}`;
const dayText = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString(document.documentElement.lang === 'en' ? 'en-GB' : 'de-DE',
  {weekday: 'short', day: '2-digit', month: '2-digit', timeZone: 'UTC'});

/** One line per change, for the confirmation. */
async function changeLines(plan) {
  const {builtIn, custom} = await loadPresets().catch(() => ({builtIn: [], custom: []}));
  return plan.changes.map(c => {
    if (c.kind === 'preset') return t('eplan.change.preset', {mode: presetLabel([...builtIn, ...custom].find(p => p.key === c.key)) || c.key});
    if (c.kind === 'disco') return t('eplan.change.' + c.disco);
    return t(c.side === 'home' ? 'eplan.change.home' : 'eplan.change.guest', {name: c.name});
  });
}

function confirmChanges(lines, endsTest) {
  return new Promise(resolve => openDialog({
    title: t('eplan.confirmTitle'), className: 'dialog-small', onClose: r => resolve(r === true),
    body: (el, close) => el.append(
      h('p.dialog-text', t('eplan.confirmText')),
      h('ul.epl-changes', lines.map(l => h('li', l))),
      h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close(false)}, t('common.cancel')),
        h('button.btn.btn-large', {onclick: () => close(true)}, t(endsTest ? 'eplan.endAdopt' : 'eplan.adopt')))),
  }));
}

/** Apply an entry: one server call (POST /api/eisplan/adopt) checks pregame and pristine and applies the mode and both
 * teams all or nothing; a refusal comes with a code the panel shows in its own words. While a test or practice game runs
 * the server refuses (test_running): the panel asks "Testspiel beenden?", ends it the usual way and adopts again. */
async function adopt(entry, closeAll, date) {
  const plan = offerPlan(entry, state, isPristine(state));
  if (!plan.ok) { toast(t('eplan.cannot.' + plan.reason), 'bad'); return; }
  if (!(await confirmChanges(await changeLines(plan), plan.endsTest))) return;
  const was = state?.disco?.active ? (state.disco.kind || 'disco') : null;
  // The old page's music ends first (like enterMode): the server restores the new mode's volume only while no music plays
  if (was && ['disco', 'free', 'figure', 'training'].includes(entry.mode_kind) && was !== entry.mode_kind) await soundCall('/api/sound/stop', {layer: 'music'}).catch(() => {});
  const adoptCall = () => api('/api/eisplan/adopt', {date, start: entry.start, title: entry.title}, {quiet: true});
  try {
    let s;
    try { s = await adoptCall(); } catch (e) {
      if (e?.detail?.code !== 'test_running') throw e;
      if (!(await confirmEndTest({journal: {test: state?.journal?.test || 'manual-test'}}))) return;
      setState(await api('/api/ho/test/end', {}, {quiet: true}));
      s = await adoptCall();
    }
    setState(s);
    closeAll();
    if (s.disco?.active && entry.mode_kind !== 'game') await enterMode(entry.mode_kind);    // opens the Eisdisco / Freier Lauf page
    else toast(t('eplan.adopted'));
    if (!s.disco?.active) offerCheck('eisplan', entryReference(entry));      // a game mode: offer it to hockey-online (#196)
  } catch (e) { toast(errMsg(e), 'bad'); }
}

function entryRow(e, marks, i, close, date) {
  const mark = marks.current === i ? 'current' : marks.next === i ? 'next' : '';
  const teams = e.home && e.away ? `${e.home} - ${e.away}` : (e.teams || []).join(', ');
  const offerable = !!(e.mode_kind || (e.home && e.away));
  const btn = offerable ? h('button.btn.epl-adopt', {onclick: () => adopt(e, close, date)}, t('eplan.adopt')) : null;
  const row = h('li.epl-row' + (e.highlight ? '.epl-hl' : '') + (mark ? '.epl-' + mark : ''),
    h('span.epl-time', rangeText(e)),
    h('span.epl-main',
      h('span.epl-head', h('span.chip.epl-badge.epl-t-' + (e.type || 'other'), t(badgeKey(e.type))),
        e.age_class ? h('span.chip', e.age_class) : null, mark ? h('span.chip.epl-mark', t('eplan.mark.' + mark)) : null),
      h('span.epl-title', e.title),
      teams ? h('span.epl-teams', teams) : null,
      e.faceoff ? h('small.muted', t('eplan.faceoff', {time: timeLabel(e.faceoff)})) : null),
    btn);
  return {row, btn};
}

/** The day view: the day's entries with the day buttons and "Übernehmen" per entry, in the dialog of the pregame card and on the
 * Eisplan tab. ``closeAll`` runs after an entry was adopted (closes the dialog, leaves the tab). ``destroy`` stops the state listener. */
function dayView(closeAll) {
  let date = berlinToday(), data = null, unsub = null;
  const today = date;
  const label = h('strong.epl-day'), list = h('ul.epl-list'), note = h('p.muted.epl-note');
  const move = n => { date = shiftDay(date, n); load(); };
  const nav = h('div.epl-nav', h('button.btn', {'aria-label': t('eplan.prev'), onclick: () => move(-1)}, '‹'), label,
    h('button.btn', {'aria-label': t('eplan.next'), onclick: () => move(1)}, '›'),
    h('button.btn', {onclick: () => { date = today; load(); }}, t('eplan.today')));
  let buttons = [], token = 0;      // an answer of an earlier day button press is dropped (the label and the entries belong to one day)
  const paintButtons = () => {
    const ends = !!state?.journal?.test;          // a test or practice game runs: "Testspiel beenden und übernehmen"
    const ok = ends || (!!state?.pregame?.active && isPristine(state));
    for (const b of buttons) {
      b.disabled = !ok; b.title = ok ? '' : t('eplan.cannot.running');
      b.textContent = t(ends ? 'eplan.endAdopt' : 'eplan.adopt');
    }
  };
  async function load() {
    label.textContent = dayText(date);
    const mine = ++token, asked = date;
    let got;
    try { got = await fetchDay(asked); } catch (e) { if (mine === token) { data = null; note.textContent = t('eplan.loadFailed'); list.replaceChildren(); } return; }
    if (mine !== token) return;
    data = got;
    const marks = dayMarks(data.entries, date === today ? Date.now() : null);
    const rows = data.entries.map((e, i) => entryRow(e, marks, i, closeAll, date));
    list.replaceChildren(...rows.map(r => r.row));
    buttons = rows.map(r => r.btn).filter(Boolean);
    note.textContent = data.configured === false ? t('start.eisNone') : !data.entries.length ? t(data.covered ? (date === today ? 'eplan.empty' : 'eplan.emptyDay') : 'eplan.notCovered') : data.stale ? t('eplan.stale') : '';
    paintButtons();
  }
  unsub = onState(paintButtons);
  load();
  return {nav, note, list, destroy: () => unsub && unsub()};
}

function dayDialog() {
  let view = null;
  openDialog({
    title: t('eplan.title'), className: 'dialog-wide epl-dialog', onClose: () => view && view.destroy(),
    body: (el, close) => {
      view = dayView(close);
      el.append(view.nav, view.note, view.list, h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
    },
  });
}

/** The Eisplan tab (issue #193): the full day view as a page, a day at a time. An adopted entry leads on to the game page. */
export default {
  mount(view) {
    const day = dayView(() => ui.navigate('#game'));
    view.append(h('div.page.page-scroll.page-eisplan', day.nav, day.note, day.list));
    return {destroy: day.destroy};
  },
};

/** The pregame card: the running or next entry of today in one line, "Tagesplan" opens the day view. Without a feed the
 * card is hidden; a failed load is tried again after 30 s (doubling up to the normal refresh time). */
export function eisplanCard() {
  let data = null, date = '', loadedAt = 0, loading = false, failures = 0;
  const line = h('span.epl-sum.muted');
  const open = h('button.btn.epl-open', {onclick: dayDialog}, t('eplan.openDay'));
  const el = h('section.pg-eis', {hidden: true}, h('strong', t('eplan.title')), line, open);
  const wait = () => failures ? Math.min(RETRY_MS * 2 ** (failures - 1), REFRESH_MS) : REFRESH_MS;
  const paint = () => {
    if (failures) { el.hidden = false; line.textContent = t('eplan.loadFailed'); return; }
    if (!data) { el.hidden = true; return; }                // nothing loaded yet: no card flashes up
    el.hidden = data.configured === false;                  // no feed set up: nothing to show
    const marks = dayMarks(data.entries, Date.now());
    const i = marks.current >= 0 ? marks.current : marks.next;
    const e = i >= 0 ? data.entries[i] : null;
    line.textContent = e ? `${t(marks.current >= 0 ? 'eplan.mark.current' : 'eplan.mark.next')}: ${timeLabel(e.start)} ${t(badgeKey(e.type))} ${e.home && e.away ? e.home + ' - ' + e.away : e.title}`
      : t(data.entries.length ? 'eplan.allDone' : data.covered ? 'eplan.empty' : 'eplan.notCovered');
  };
  async function reload() {
    if (loading) return;
    loading = true;
    try { date = berlinToday(); data = await fetchDay(date); failures = 0; }
    catch { failures += 1; }
    loadedAt = Date.now();
    loading = false;
    paint();
  }
  paint();
  return {
    el,
    /** Called on every state push while the pregame page shows: reload now and then, repaint the marks. */
    update() {
      if (Date.now() - loadedAt > wait() || (data && date !== berlinToday())) reload();
      else paint();
    },
  };
}
