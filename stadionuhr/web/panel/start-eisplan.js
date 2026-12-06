// The Eisplan column of the Start page (issue #193): the rest of today's slots and tomorrow's, each with time, title and age group,
// and one tap on a slot that suggests a mode starts that mode. The start is the Start page's own (``startPreset`` is applyPreset and
// ``startKind`` is enterMode, handed in by start.js): the same confirmation, nothing is replaced silently while a game is on the
// board. Not "Übernehmen" of eisplan.js (no teams, no pregame-only rule). Operators and admins only, like the whole Start page.
import {api, h, lang, t} from './core.js';
import {icon} from './icons.js';
import {entryReference} from './ho-offer.js';
import {badgeKey, shiftDay, slotStart, startSlots, timeLabel} from './eisplan-math.js';

const REFRESH_MS = 5 * 60 * 1000;
const TICK_MS = 60 * 1000;       // a slot that ended drops out of the list; a failed load is tried again
const berlinToday = () => new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
const fetchDay = date => api('/api/eisplan?date=' + date, undefined, {quiet: true});

// the rail of a row: the start time large, the end time small below it; an all-day entry says so instead
const rail = e => e.all_day ? h('span.eis-time', h('small', t('eplan.allDay'))) : h('span.eis-time', h('b', timeLabel(e.start)), h('small', timeLabel(e.end)));
// the calendar leaf of the header: month above, day of the month below, the weekday beside it
function calendarHead(now = new Date()) {
  const loc = lang === 'de' ? 'de-DE' : 'en-GB', tz = 'Europe/Berlin';
  const fmt = o => new Intl.DateTimeFormat(loc, {timeZone: tz, ...o}).format(now);
  return h('div.start-eis-head',
    h('span.eis-leaf', {'aria-hidden': 'true'}, h('span.eis-leaf-month', fmt({month: 'short'}).replace('.', '')), h('span.eis-leaf-day', fmt({day: 'numeric'}))),
    h('div.start-eis-text', h('h2.start-eis-title', t('start.eisTitle')), h('span.start-eis-date', fmt({weekday: 'long'}))));
}

/** eisplanColumn({byKey, presetLabel, startPreset, startKind}) -> {el, destroy()}. ``byKey``: preset key to preset of this clock. */
export function eisplanColumn({byKey, presetLabel, startPreset, startKind}) {
  const body = h('div.start-eis-body');
  let head = calendarHead(), headDate = berlinToday();
  const el = h('section.start-eisplan', {'aria-label': t('eplan.title')}, head, body);
  let today = null, tomorrow = null, failed = false, tomorrowFailed = false, dead = false, loading = false, loadedDate = '';

  const modeName = go => go.kind === 'preset' ? presetLabel(go.preset) : t(go.kind + '.title');
  const dayRow = day => h('li.eis-day', t(day === 'tomorrow' ? 'start.eisTomorrow' : 'start.eisToday'));
  const slot = ({entry: e, current}) => {
    const go = slotStart(e, byKey);
    const teams = e.home && e.away ? `${e.home} - ${e.away}` : '';
    const name = go ? modeName(go) : '';
    const btn = go ? h('button.btn.eis-start', {
      'aria-label': t('start.eisStartMode', {mode: name}), title: t('start.eisStartMode', {mode: name}),
      onclick: () => (go.kind === 'preset' ? startPreset(go.preset, entryReference(e)) : startKind(go.kind)),
    }, icon('play', 28)) : null;
    return h('li.eis-slot' + (current ? '.is-current' : '') + (go ? '.has-start' : ''),
      rail(e),
      h('span.eis-main',
        h('span.eis-head', h('span.chip.epl-badge.epl-t-' + (e.type || 'other'), t(badgeKey(e.type))),
          e.age_class ? h('span.chip', e.age_class) : null, current ? h('span.chip.epl-mark', t('eplan.mark.current')) : null),
        h('span.eis-title', e.title),
        teams ? h('span.eis-teams', teams) : null,
        name && name !== e.age_class ? h('small.muted.eis-mode', name) : null),
      btn);
  };
  const paint = () => {
    if (headDate !== berlinToday()) { const next = calendarHead(); head.replaceWith(next); head = next; headDate = berlinToday(); }      // past midnight the leaf shows the new day
    if (failed && !today) { body.replaceChildren(h('p.muted.eis-hint', t('eplan.loadFailed'))); return; }
    if (!today) { body.replaceChildren(h('p.muted.eis-hint', t('eplan.loading'))); return; }
    if (today.configured === false) { body.replaceChildren(h('p.muted.eis-hint.eis-none', t('start.eisNone'))); return; }
    const slots = startSlots(today, tomorrow, Date.now(), 8, berlinToday());
    const key = failed ? 'eplan.loadFailed' : tomorrowFailed ? 'start.eisTomorrowFailed' : today.stale ? 'eplan.stale' : null;
    const note = key ? h('p.muted.eis-hint', t(key)) : null;
    body.replaceChildren(...(slots.length
      ? [h('ul.eis-list', slots.flatMap((x, i) => (i && x.day === slots[i - 1].day ? [] : [dayRow(x.day)]).concat(slot(x)))), note]
      : [h('p.muted.eis-hint', t(today.entries.length || tomorrow?.entries.length ? 'eplan.allDone' : today.covered ? 'eplan.empty' : 'eplan.notCovered')), note]).filter(Boolean));
  };
  async function reload() {
    if (loading || dead) return;
    loading = true;
    try {
      const d = berlinToday();
      const [a, b] = await Promise.all([fetchDay(d), fetchDay(shiftDay(d, 1)).catch(() => null)]);
      today = a; tomorrow = b; failed = false; tomorrowFailed = !b; loadedDate = d;
    } catch { failed = true; }
    loading = false;
    if (!dead) paint();
  }
  paint();
  reload();
  const timers = [setInterval(reload, REFRESH_MS), setInterval(() => (failed || loadedDate !== berlinToday() ? reload() : paint()), TICK_MS)];
  return {el, destroy() { dead = true; timers.forEach(clearInterval); }};
}
