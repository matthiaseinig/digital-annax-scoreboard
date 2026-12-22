// Pregame card "Eisplan heute" (issue #19, docs/EISPLAN-ANALYSE.md): the rink's plan of the day from the feed, with a start button
// ("Eisdisco starten", ...) for an entry that starts something (suggested mode and both teams, after a confirmation, never during a game). The operator
// panel only: the board and the fan display never see the plan (titles hold booking and teacher names).
import {api, gameLine, h, hasKey, onState, openDialog, setState, state, storedAtStake, t, toast, ui} from './core.js';
import {canAdopt, dayMarks, entryBadgeKey, offerPlan, shiftDay, startNameKey, timeLabel} from './eisplan-math.js';
import {cupLines, hasCup, loadEntry, refreshCup} from './cup.js';
import {entryName, eisplanRow} from './eisplan-row.js';
import {monthCalendar} from './eisplan-calendar.js';
import {icon} from './icons.js';
import {enterMode, isPristine, loadPresets, presetLabel} from './start.js';
import {entryReference, offerCheck} from './ho-offer.js';
import {checkBeforeStart} from './lightcheck.js';
import {soundCall} from './sound.js';
import {confirmEndTest} from './testgame.js';

const REFRESH_MS = 5 * 60 * 1000;
const CUP_MS = 60 * 1000;        // a day with games of the Celtics Cup is read again: the teams of the finals (#394)
const RETRY_MS = 30 * 1000;      // a failed load is tried again after 30 s, then 60 s, 120 s ... up to REFRESH_MS
const berlinToday = () => new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
const fetchDay = date => api('/api/eisplan?date=' + date, undefined, {quiet: true});
const errMsg = e => {
  const d = e && typeof e.detail === 'object' ? e.detail : null;
  return d?.code && hasKey('eplan.err.' + d.code) ? t('eplan.err.' + d.code) : (d?.message || t('err.network'));
};

const dayText = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString(document.documentElement.lang === 'en' ? 'en-GB' : 'de-DE',
  {weekday: 'short', day: '2-digit', month: '2-digit', timeZone: 'UTC'});

/** One line per change, for the confirmation. */
async function changeLines(plan) {
  const {builtIn, custom} = await loadPresets().catch(() => ({builtIn: [], custom: []}));
  return plan.changes.map(c => {
    if (c.kind === 'preset') return t('eplan.change.preset', {mode: presetLabel([...builtIn, ...custom].find(p => p.key === c.key)) || c.key});
    if (c.kind === 'disco') return t('eplan.change.' + c.disco);
    if (c.kind === 'start') return c.at ? t('eplan.faceoff', {time: timeLabel(c.at)}) : t('eplan.change.noStart');
    return t(c.side === 'home' ? 'eplan.change.home' : 'eplan.change.guest', {name: c.name});
  });
}

function confirmChanges(lines, endsTest, name) {
  return new Promise(resolve => openDialog({
    title: t('eplan.confirmTitle', {name}), className: 'dialog-small', onClose: r => resolve(r === true),
    body: (el, close) => el.append(
      h('p.dialog-text', t('eplan.confirmText')),
      h('ul.epl-changes', lines.map(l => h('li', l))),
      h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close(false)}, t('common.cancel')),
        h('button.btn.btn-large', {onclick: () => close(true)}, t(endsTest ? 'eplan.endStart' : 'start.eisStartMode', endsTest ? {name} : {mode: name})))),
  }));
}

/** Apply an entry (also the Start page's Eisplan column, #437): one server call (POST /api/eisplan/adopt) checks pregame and pristine and applies the mode and both
 * teams all or nothing; a refusal comes with a code the panel shows in its own words. While a test or practice game runs
 * the server refuses (test_running): the panel asks "Testspiel beenden?", ends it the usual way and adopts again. A stored game that the
 * new one will replace (``stored``: known already) stands in the question, so "Spiel beginnen" asks nothing more (#442). */
export async function adopt(entry, closeAll, date, {ask = true, stored} = {}) {
  const plan = offerPlan(entry, state, isPristine(state));
  if (!plan.ok) { toast(t('eplan.cannot.' + plan.reason), 'bad'); return false; }
  // ``ask`` false: a game of today tapped in the Start page's column on an untouched board (#437), the tap is the question
  const old = ask && entry.mode_kind === 'game' ? (stored === undefined ? await storedAtStake() : stored) : null;
  const lines = ask ? (await changeLines(plan)).concat(old ? [t('eplan.change.stored', {game: gameLine(old)})] : []) : [];
  if (ask && !(await confirmChanges(lines, plan.endsTest, t(startNameKey(entry))))) return false;
  const was = state?.disco?.active ? (state.disco.kind || 'disco') : null;
  // an entry that starts the Eisdisco: the light check first, before anything starts server-side (#243); a running Eisdisco is not asked again
  if (entry.mode_kind === 'disco' && was !== 'disco' && await checkBeforeStart('disco') === null) return false;
  // The old page's music ends first (like enterMode): the server restores the new mode's volume only while no music plays
  if (was && ['disco', 'free', 'figure', 'training'].includes(entry.mode_kind) && was !== entry.mode_kind) await soundCall('/api/sound/stop', {layer: 'music'}).catch(() => {});
  const adoptCall = () => api('/api/eisplan/adopt', {date, start: entry.start, title: entry.title, confirm: old?.confirm}, {quiet: true});
  try {
    let s;
    try { s = await adoptCall(); } catch (e) {
      if (e?.detail?.code !== 'test_running') throw e;
      if (!(await confirmEndTest({journal: {test: state?.journal?.test || 'manual-test'}}))) return false;
      setState(await api('/api/ho/test/end', {}, {quiet: true}));
      s = await adoptCall();
    }
    setState(s);
    closeAll();
    if (s.disco?.active && entry.mode_kind !== 'game') await enterMode(entry.mode_kind);    // opens the Eisdisco / Freier Lauf page
    else toast(t('eplan.adopted', {name: t(startNameKey(entry))}));
    if (!s.disco?.active) offerCheck('eisplan', entryReference(entry));      // a game mode: offer it to hockey-online (#196)
    return true;
  } catch (e) { toast(errMsg(e), 'bad'); return false; }
}

function entryRow(e, marks, i, close, date) {
  const key = startNameKey(e);
  const label = key ? t('start.eisStartMode', {mode: t(key)}) : '';
  const endLabel = key && !e.cup ? t('eplan.endStart', {name: t(key)}) : label;      // a cup game: its load asks about everything itself (cup.js)
  const start = async () => (e.cup ? await loadEntry(e) && close() : adopt(e, close, date));
  // #298: every key is the same width with the play icon at its right; the label stands in front of it, highlighted, so its length does not show
  const btn = key ? h('button.btn.eis-start.epl-start', {'aria-label': label, onclick: start}, icon('play', 24)) : null;
  const text = key ? h('span.epl-start-text', label) : null;
  const row = eisplanRow({entry: e, current: marks.current === i, next: marks.next === i,
    note: e.faceoff ? t('eplan.faceoff', {time: timeLabel(e.faceoff)}) : '', action: key ? h('span.epl-action', text, btn) : null});
  return {entry: e, row, btn, text, label, endLabel};
}

/** The day view: the day's entries with the day buttons and a start button per entry that starts something ("Eisdisco starten", ...),
 * in the dialog of the pregame card and on the Eisplan tab. ``closeAll`` runs after an entry was adopted (closes the dialog, leaves the
 * tab). ``onLabel``: the date between the arrows is a button (the phone's calendar). ``destroy`` stops the state listener. */
function dayView(closeAll, {onLabel = null} = {}) {
  let date = berlinToday(), data = null, unsub = null, listener = null, timer = null;
  const today = date;
  const label = onLabel ? h('button.btn.epl-day', {'aria-label': t('eplan.pickDay'), onclick: onLabel}) : h('strong.epl-day');
  const list = h('ul.eis-list.epl-list'), note = h('p.muted.epl-note');
  const go = d => { date = d; load(); };
  const nav = h('div.epl-nav', h('button.btn', {'aria-label': t('eplan.prev'), onclick: () => go(shiftDay(date, -1))}, '‹'), label,
    h('button.btn', {'aria-label': t('eplan.next'), onclick: () => go(shiftDay(date, 1))}, '›'),
    h('button.btn', {onclick: () => go(today)}, t('eplan.today')));
  let rows = [], token = 0;      // an answer of an earlier day button press is dropped (the label and the entries belong to one day)
  const paintButtons = () => {
    const ends = !!state?.journal?.test;          // a test or practice game runs: "Testspiel beenden, ... starten"
    for (const r of rows) {
      const ok = ends || r.entry.cup || canAdopt(r.entry, state, isPristine(state));
      const label = ends ? r.endLabel : r.label;
      r.btn.disabled = !ok; r.btn.title = ok ? '' : t('eplan.cannot.running');
      r.btn.setAttribute('aria-label', r.entry.cup ? `${label}: ${entryName(r.entry)}` : label); r.text.textContent = label;
      r.text.classList.toggle('is-off', !ok);
    }
  };
  async function load() {
    clearTimeout(timer);
    label.textContent = dayText(date);
    listener && listener(date);
    const mine = ++token, asked = date;
    let got;
    try { got = await fetchDay(asked); } catch (e) { if (mine === token) { data = null; note.textContent = t('eplan.loadFailed'); list.replaceChildren(); } return; }
    if (mine !== token) return;
    show(got);
    if (hasCup(got)) again(mine, 0);
  }
  /** A day with games of the cup: the results are read, now and then every minute, and the list is made anew when a team is known since. */
  function again(mine, wait) {
    timer = setTimeout(async () => {
      await refreshCup();
      const got = mine === token && await fetchDay(date).catch(() => null);
      if (mine !== token) return;
      if (got && JSON.stringify(got.entries) !== JSON.stringify(data.entries)) show(got);
      again(mine, CUP_MS);
    }, wait);
  }
  function show(got) {
    data = got;
    const marks = dayMarks(data.entries, date === today ? Date.now() : null);
    const all = data.entries.map((e, i) => entryRow(e, marks, i, closeAll, date));
    list.replaceChildren(...all.map(r => r.row));
    rows = all.filter(r => r.btn);
    note.textContent = data.configured === false ? (data.entries.length ? '' : t('start.eisNone')) : !data.entries.length ? t(data.covered ? (date === today ? 'eplan.empty' : 'eplan.emptyDay') : 'eplan.notCovered') : data.stale ? t('eplan.stale') : '';
    paintButtons();
  }
  unsub = onState(paintButtons);
  load();
  return {nav, note, list, today, date: () => date, goto: go, onDate: fn => { listener = fn; }, destroy: () => { token += 1; clearTimeout(timer); unsub && unsub(); }};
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

/** The phone's calendar: a dialog with the month calendar; a tap on a day picks it and closes the dialog. */
function calendarDialog(day) {
  openDialog({title: t('eplan.pickDay'), className: 'dialog-small', body: (el, close) => el.append(
    monthCalendar({today: day.today, selected: day.date(), onPick: d => { day.goto(d); close(); }}).el)});
}

/** The Eisplan tab (issues #193, #244): on a wide screen the day buttons above a month calendar on the left and the day's entries on
 * the right (they scroll on their own); on a narrow one the entries only, the date between the arrows opens the calendar. An adopted
 * entry leads on to the game page. */
export default {
  mount(view) {
    const wide = window.matchMedia('(min-width: 700px)');
    let day = null;
    day = dayView(() => ui.navigate('#game'), {onLabel: () => { if (!wide.matches) calendarDialog(day); }});
    const cal = monthCalendar({today: day.today, selected: day.date(), onPick: day.goto});
    day.onDate(cal.setSelected);
    view.append(h('div.page.page-eisplan', h('aside.epl-side', day.nav, cal.el), h('section.epl-pane', day.note, day.list)));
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
    el.hidden = data.configured === false && !data.entries.length;      // no feed set up: nothing to show
    const marks = dayMarks(data.entries, Date.now());
    const i = marks.current >= 0 ? marks.current : marks.next;
    const e = i >= 0 ? data.entries[i] : null;
    line.textContent = e ? `${t(marks.current >= 0 ? 'eplan.mark.current' : 'eplan.mark.next')}: ${timeLabel(e.start)} ${t(entryBadgeKey(e))} ${e.cup ? entryName(e) + ': ' + cupLines(e.cup).join(', ') : e.home && e.away ? e.home + ' - ' + e.away : e.title}`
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
