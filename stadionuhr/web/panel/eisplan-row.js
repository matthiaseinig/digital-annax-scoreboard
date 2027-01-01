// One row of the Eisplan, shared by the Start column (start-eisplan.js) and the Eisplan page and its day dialog (eisplan.js), so
// every view looks the same: the start time large with the end below, the title in bold, the pills (type, age group, running /
// next) under it, the running row on a light yellow ground with a yellow bar, the start button at the right (or, on a narrow
// screen, under the text). CSS: the ".eis-slot" rules of panel.css.
import {h, t} from './core.js';
import {clubOf, entryBadgeKey, timeLabel} from './eisplan-math.js';

// the rail of a row: the start time large, the end time small below it; an all-day entry says so instead
const rail = e => e.all_day ? h('span.eis-time', h('small', t('eplan.allDay'))) : h('span.eis-time', h('b', timeLabel(e.start)), h('small', timeLabel(e.end)));

/** eisplanRow({entry, current, next, note, action}) -> li.eis-slot. ``note``: a small line at the end of the text (or ''), ``action``: the start button or null. */
export function eisplanRow({entry: e, current = false, next = false, note = '', action = null}) {
  const teams = [e.home && e.away ? `${e.home} - ${e.away}` : (e.teams || []).join(', ')].filter(Boolean);
  const club = clubOf(e);
  const mark = current ? 'current' : next ? 'next' : '';
  return h('li.eis-slot' + (current ? '.is-current' : next ? '.is-next' : '') + (action ? '.has-start' : '') + (club ? '.epl-club-' + club : ''),
    rail(e),
    h('span.eis-main',
      h('span.eis-head', h('span.chip.epl-badge.epl-t-' + (e.type || 'other') + '.epl-k-' + entryBadgeKey(e).split('.').pop(), t(entryBadgeKey(e))),
        e.age_class ? h('span.chip', e.age_class) : null, mark ? h('span.chip.epl-mark.epl-mark-' + mark, t('eplan.mark.' + mark)) : null),
      h('span.eis-title', e.title),
      teams.map(line => h('span.eis-teams', line)),
      note ? h('small.muted.eis-mode', note) : null),
    action);
}
