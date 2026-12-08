// The month calendar of the Eisplan page (issue #244): month arrows, the weekday row and the days of the month; today and the selected
// day are marked. A tap on a day calls ``onPick(iso)``. No data per day (the feed answers one day at a time), so no dots.
import {h, lang, t} from './core.js';
import {monthCells, shiftMonth} from './eisplan-math.js';

const loc = () => (lang === 'en' ? 'en-GB' : 'de-DE');
const monthText = ym => new Date(ym + '-01T12:00:00Z').toLocaleDateString(loc(), {month: 'long', year: 'numeric', timeZone: 'UTC'});
const weekdays = () => Array.from({length: 7}, (_, i) => new Date(Date.UTC(2024, 0, 1 + i, 12)).toLocaleDateString(loc(), {weekday: 'short', timeZone: 'UTC'}).replace('.', ''));

/** monthCalendar({today, selected, onPick}) -> {el, setSelected(iso)}: setSelected shows the month of that day and marks it. */
export function monthCalendar({today, selected, onPick}) {
  let sel = selected, month = selected.slice(0, 7);
  const label = h('strong.cal-month', {'aria-live': 'polite'});
  const grid = h('div.cal-grid');
  const move = n => { month = shiftMonth(month, n); paint(); };
  const paint = () => {
    label.textContent = monthText(month);
    grid.replaceChildren(...weekdays().map(d => h('span.cal-wd', d)), ...monthCells(month).map(c =>
      h('button.cal-day' + (c.inMonth ? '' : '.is-out') + (c.iso === today ? '.is-today' : '') + (c.iso === sel ? '.is-sel' : ''),
        {type: 'button', 'aria-label': new Date(c.iso + 'T12:00:00Z').toLocaleDateString(loc(), {dateStyle: 'full', timeZone: 'UTC'}),
          'aria-pressed': c.iso === sel ? 'true' : 'false', 'data-date': c.iso, onclick: () => onPick(c.iso)}, String(c.day))));
  };
  paint();
  const el = h('div.cal',
    h('div.cal-head', h('button.btn.cal-arrow', {'aria-label': t('eplan.prevMonth'), onclick: () => move(-1)}, '‹'), label,
      h('button.btn.cal-arrow', {'aria-label': t('eplan.nextMonth'), onclick: () => move(1)}, '›')), grid);
  return {el, setSelected(iso) { sel = iso; month = iso.slice(0, 7); paint(); }};
}
