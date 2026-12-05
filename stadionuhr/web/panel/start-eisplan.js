// The Eisplan column of the Start page (issue #193): the rest of today's slots and tomorrow's, each with time, title and age group,
// and one tap on a slot that suggests a mode starts that mode. The start is the Start page's own (``startPreset`` is applyPreset and
// ``startKind`` is enterMode, handed in by start.js): the same confirmation, nothing is replaced silently while a game is on the
// board. Not "Übernehmen" of eisplan.js (no teams, no pregame-only rule). Operators and admins only, like the whole Start page.
import {api, h, t} from './core.js';
import {icon} from './icons.js';
import {badgeKey, shiftDay, slotStart, startSlots, timeLabel} from './eisplan-math.js';

const REFRESH_MS = 5 * 60 * 1000;
const TICK_MS = 60 * 1000;       // a slot that ended drops out of the list; a failed load is tried again
const berlinToday = () => new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
const fetchDay = date => api('/api/eisplan?date=' + date, undefined, {quiet: true});

const rangeText = e => e.all_day ? t('eplan.allDay') : `${timeLabel(e.start)} - ${timeLabel(e.end)}`;
const whenText = (e, day) => day === 'tomorrow' ? (e.all_day ? t('start.eisTomorrowAllDay') : t('start.eisTomorrow') + ' ' + timeLabel(e.start)) : rangeText(e);

/** eisplanColumn({byKey, presetLabel, startPreset, startKind}) -> {el, destroy()}. ``byKey``: preset key to preset of this clock. */
export function eisplanColumn({byKey, presetLabel, startPreset, startKind}) {
  const body = h('div.start-eis-body');
  const el = h('section.start-eisplan', {'aria-label': t('eplan.title')}, h('h2.start-eis-title', t('start.eisTitle')), body);
  let today = null, tomorrow = null, failed = false, tomorrowFailed = false, dead = false, loading = false, loadedDate = '';

  const modeName = go => go.kind === 'preset' ? presetLabel(go.preset) : t(go.kind + '.title');
  const slot = ({entry: e, day, current}) => {
    const go = slotStart(e, byKey);
    const teams = e.home && e.away ? `${e.home} - ${e.away}` : '';
    const name = go ? modeName(go) : '';
    const btn = go ? h('button.btn.eis-start', {
      'aria-label': t('start.eisStartMode', {mode: name}), title: t('start.eisStartMode', {mode: name}),
      onclick: () => (go.kind === 'preset' ? startPreset(go.preset) : startKind(go.kind)),
    }, icon('play', 26), h('span', t('start.eisStart'))) : null;
    return h('li.eis-slot' + (current ? '.is-current' : '') + (go ? '.has-start' : ''),
      h('span.eis-time', whenText(e, day)),
      h('span.eis-main',
        h('span.eis-head', h('span.chip.epl-badge.epl-t-' + (e.type || 'other'), t(badgeKey(e.type))),
          e.age_class ? h('span.chip', e.age_class) : null, current ? h('span.chip.epl-mark', t('eplan.mark.current')) : null),
        h('span.eis-title', e.title),
        teams ? h('span.eis-teams', teams) : null,
        name ? h('small.muted.eis-mode', name) : null),
      btn);
  };
  const paint = () => {
    if (failed && !today) { body.replaceChildren(h('p.muted.eis-hint', t('eplan.loadFailed'))); return; }
    if (!today) { body.replaceChildren(h('p.muted.eis-hint', t('eplan.loading'))); return; }
    if (today.configured === false) { body.replaceChildren(h('p.muted.eis-hint.eis-none', t('start.eisNone'))); return; }
    const slots = startSlots(today, tomorrow, Date.now(), 8, berlinToday());
    const key = failed ? 'eplan.loadFailed' : tomorrowFailed ? 'start.eisTomorrowFailed' : today.stale ? 'eplan.stale' : null;
    const note = key ? h('p.muted.eis-hint', t(key)) : null;
    body.replaceChildren(...(slots.length
      ? [h('ul.eis-list', slots.map(slot)), note]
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
