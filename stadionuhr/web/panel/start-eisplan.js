// The Eisplan column of the Start page (issue #193): the rest of today's slots and tomorrow's, each with time, title and age group,
// and one tap on a slot that suggests a mode starts that mode. The start is the Start page's own (``startPreset`` is applyPreset and
// ``startKind`` is enterMode, handed in by start.js): the same confirmation, nothing is replaced silently while a game is on the
// board. A game of today is taken over like "Übernehmen" of the Eisplan tab (#437, ``takeOver`` handed in by start.js: teams, mode and
// planned start, when the board is untouched); every other tap is the mode's start. Operators and admins only, like the whole Start page.
import {api, h, lang, t} from './core.js';
import {icon} from './icons.js';
import {hasCup, loadEntry, refreshCup} from './cup.js';
import {entryReference} from './ho-offer.js';
import {shiftDay, slotStart, startNameKey, startSlots} from './eisplan-math.js';
import {entryName, eisplanRow} from './eisplan-row.js';

const REFRESH_MS = 5 * 60 * 1000;
const TICK_MS = 60 * 1000;       // a slot that ended drops out of the list; a failed load is tried again
const berlinToday = () => new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
const fetchDay = date => api('/api/eisplan?date=' + date, undefined, {quiet: true});

// the calendar leaf of the header: month above, day of the month below, the weekday beside it
function calendarHead(open, now = new Date()) {
  const loc = lang === 'de' ? 'de-DE' : 'en-GB', tz = 'Europe/Berlin';
  const fmt = o => new Intl.DateTimeFormat(loc, {timeZone: tz, ...o}).format(now);
  return h('button.start-eis-head', {type: 'button', onclick: open, 'aria-label': t('start.eisOpen'), title: t('start.eisOpen')},     // #299: the title row opens the Eisplan view
    h('span.eis-leaf', {'aria-hidden': 'true'}, h('span.eis-leaf-month', fmt({month: 'short'}).replace('.', '')), h('span.eis-leaf-day', fmt({day: 'numeric'}))),
    h('div.start-eis-text', h('h2.start-eis-title', t('start.eisTitle')), h('span.start-eis-date', fmt({weekday: 'long'}))));
}

/** eisplanColumn({byKey, presetLabel, startPreset, startKind, open, takeOver}) -> {el, destroy()}. ``byKey``: preset key to preset of this clock. */
export function eisplanColumn({byKey, presetLabel, startPreset, startKind, open, takeOver = async () => false}) {
  const body = h('div.start-eis-body');
  let head = calendarHead(open), headDate = berlinToday();
  const el = h('section.start-eisplan', {'aria-label': t('eplan.title')}, head, body);
  let today = null, tomorrow = null, failed = false, tomorrowFailed = false, dead = false, loading = false, loadedDate = '';

  const dayRow = day => h('li.eis-day', t(day === 'tomorrow' ? 'start.eisTomorrow' : 'start.eisToday'));
  const slot = ({entry: e, current}) => {
    const go = e.cup ? {kind: 'cup'} : slotStart(e, byKey);
    const label = go ? t('start.eisStartMode', {mode: t(startNameKey(e))}) + (e.cup ? ': ' + entryName(e) : '') : '';
    const btn = go ? h('button.btn.eis-start', {
      'aria-label': label, title: label,
      onclick: async () => {
        if (e.cup) return loadEntry(e);
        if (go.kind !== 'preset') return startKind(go.kind);
        if (!(await takeOver(e, berlinToday()))) await startPreset(go.preset, entryReference(e));
      },
    }, icon('play', 28)) : null;
    return eisplanRow({entry: e, current, action: btn});
  };
  const paint = () => {
    if (headDate !== berlinToday()) { const next = calendarHead(open); head.replaceWith(next); head = next; headDate = berlinToday(); }      // past midnight the leaf shows the new day
    if (failed && !today) { body.replaceChildren(h('p.muted.eis-hint', t('eplan.loadFailed'))); return; }
    if (!today) { body.replaceChildren(h('p.muted.eis-hint', t('eplan.loading'))); return; }
    if (today.configured === false && !today.entries.length && !tomorrow?.entries.length) { body.replaceChildren(h('p.muted.eis-hint.eis-none', t('start.eisNone'))); return; }
    const slots = startSlots(today, tomorrow, Date.now(), 8, berlinToday());
    const key = failed ? 'eplan.loadFailed' : tomorrowFailed ? 'start.eisTomorrowFailed' : today.configured !== false && today.stale ? 'eplan.stale' : null;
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
      if (hasCup(a)) { paint(); await refreshCup(); today = await fetchDay(d); }
    } catch { failed = true; }
    loading = false;
    if (!dead) paint();
  }
  paint();
  reload();
  const timers = [setInterval(reload, REFRESH_MS), setInterval(() => (failed || hasCup(today) || loadedDate !== berlinToday() ? reload() : paint()), TICK_MS)];
  return {el, destroy() { dead = true; timers.forEach(clearInterval); }};
}
