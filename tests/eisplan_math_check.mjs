// Pure helpers of the Eisplan card (web/panel/eisplan-math.js). Prints nothing, exits 1 on the first failed check.
import assert from 'node:assert/strict';
import {badgeKey, dayMarks, offerPlan, shiftDay, timeLabel} from '../stadionuhr/web/panel/eisplan-math.js';

assert.equal(shiftDay('2026-11-30', 1), '2026-12-01');
assert.equal(shiftDay('2026-03-01', -1), '2026-02-28');
assert.equal(shiftDay('2026-03-29', 1), '2026-03-30');           // never a time zone step

assert.equal(timeLabel('2026-11-28T09:00:00+01:00'), '09:00');   // the text of the feed, never the browser's zone
assert.equal(timeLabel('2026-07-01T23:30:00+02:00'), '23:30');

for (const [type, key] of [['game', 'game'], ['tournament', 'tournament'], ['cup', 'tournament'], ['training', 'training'], ['public', 'free'],
  ['party', 'disco'], ['reserve', 'other'], ['whatever', 'other'], [null, 'other']]) assert.equal(badgeKey(type), 'eplan.type.' + key, String(type));

const at = (h, m = 0) => new Date(`2026-11-28T${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:00+01:00`).getTime();
const entries = [
  {start: '2026-11-28T08:00:00+01:00', end: '2026-11-28T09:00:00+01:00'},
  {start: '2026-11-28T09:00:00+01:00', end: '2026-11-28T11:00:00+01:00'},
  {start: '2026-11-28T12:00:00+01:00', end: '2026-11-28T13:00:00+01:00'},
  {start: '2026-11-28T14:00:00+01:00', end: '2026-11-28T15:00:00+01:00'},
];
assert.deepEqual(dayMarks(entries, at(10)), {current: 1, next: 2});
assert.deepEqual(dayMarks(entries, at(11, 30)), {current: -1, next: 2});
assert.deepEqual(dayMarks(entries, at(7)), {current: -1, next: 0});
assert.deepEqual(dayMarks(entries, at(16)), {current: -1, next: -1});
assert.deepEqual(dayMarks(entries, null), {current: -1, next: -1});   // another day than today: nothing marked
assert.deepEqual(dayMarks([], at(10)), {current: -1, next: -1});

const pre = {pregame: {active: true}, preset: 'DEB_SENIOR', home: {name: ''}, guest: {name: ''}, disco: {active: false}};
const game = {type: 'game', highlight: true, mode_kind: 'game', mode: 'DEB_U11_A', home: 'ESV Türkheim', away: 'EV Buchloe'};
let p = offerPlan(game, pre, true);
assert.equal(p.ok, true);
assert.deepEqual(p.changes, [{kind: 'preset', key: 'DEB_U11_A'}, {kind: 'team', side: 'home', name: 'ESV Türkheim'}, {kind: 'team', side: 'guest', name: 'EV Buchloe'}]);
// what already holds is not listed
p = offerPlan(game, {...pre, preset: 'DEB_U11_A', home: {name: 'ESV Türkheim'}}, true);
assert.deepEqual(p.changes, [{kind: 'team', side: 'guest', name: 'EV Buchloe'}]);
p = offerPlan(game, {...pre, preset: 'DEB_U11_A', home: {name: 'ESV Türkheim'}, guest: {name: 'EV Buchloe'}}, true);
assert.deepEqual([p.ok, p.reason], [false, 'same']);
// never during a game, never when the game is touched
assert.deepEqual([offerPlan(game, {...pre, pregame: {active: false}}, true).ok, offerPlan(game, {...pre, pregame: {active: false}}, true).reason], [false, 'running']);
assert.deepEqual([offerPlan(game, pre, false).ok, offerPlan(game, pre, false).reason], [false, 'running']);
assert.equal(offerPlan(game, null, true).ok, false);
// tournament without two teams: the mode only
p = offerPlan({type: 'tournament', highlight: true, mode_kind: 'game', mode: 'DEB_U11_A', home: null, away: null, teams: ['A', 'B', 'C']}, pre, true);
assert.deepEqual(p.changes, [{kind: 'preset', key: 'DEB_U11_A'}]);
// free skating and the ice disco switch to those modes
p = offerPlan({type: 'public', highlight: true, mode_kind: 'free', mode: null}, pre, true);
assert.deepEqual(p.changes, [{kind: 'disco', disco: 'free'}]);
p = offerPlan({type: 'party', highlight: true, mode_kind: 'disco', mode: null}, pre, true);
assert.deepEqual(p.changes, [{kind: 'disco', disco: 'disco'}]);
// Eiskunstlauf (and the skating school) switches to its own mode
p = offerPlan({type: 'training', highlight: true, mode_kind: 'figure', mode: null}, pre, true);
assert.deepEqual(p.changes, [{kind: 'disco', disco: 'figure'}]);
// training and the like offer nothing
p = offerPlan({type: 'training', highlight: false, mode_kind: null, mode: null, home: null, away: null}, pre, true);
assert.deepEqual([p.ok, p.reason], [false, 'nothing']);
// a test or practice game that runs, begun or not: "Testspiel beenden und übernehmen" with every wanted change
const testing = {...pre, journal: {test: 'practice'}, pregame: {active: false}, preset: 'DEB_U11_A', home: {name: 'ESV Türkheim'}, guest: {name: 'EV Buchloe'}};
p = offerPlan(game, testing, false);
assert.deepEqual([p.ok, p.endsTest], [true, true]);
assert.deepEqual(p.changes, [{kind: 'preset', key: 'DEB_U11_A'}, {kind: 'team', side: 'home', name: 'ESV Türkheim'}, {kind: 'team', side: 'guest', name: 'EV Buchloe'}]);
assert.equal(offerPlan({type: 'training', mode_kind: null, mode: null, home: null, away: null}, testing, false).reason, 'nothing');
assert.equal(offerPlan(game, pre, true).endsTest, undefined);

// ---- the planned start (issue #420): a changed one, a switched off countdown and a missing one are offered again ----
import {canAdopt} from '../stadionuhr/web/panel/eisplan-math.js';
{
  const T = '2026-11-28T10:30:00+01:00', now = at(9), g = {...game, faceoff: T};
  const held = {...pre, preset: 'DEB_U11_A', home: {name: 'ESV Türkheim'}, guest: {name: 'EV Buchloe'}, idle_clock: {synced: true}, prestart: {faceoff_at: Date.parse(T)},
    pregame: {active: true, auto: {phase: 'warmup'}}};
  assert.equal(offerPlan(g, held, true, now).reason, 'same');
  assert.deepEqual(offerPlan({...g, faceoff: '2026-11-28T11:00:00+01:00'}, held, false, now).changes, [{kind: 'start', at: '2026-11-28T11:00:00+01:00'}]);   // while the warm-up runs
  const off = {...held, pregame: {active: true, auto: null}};
  assert.deepEqual(offerPlan(g, off, true, now).changes, [{kind: 'start', at: T}]);                   // switched off by hand: on again
  assert.equal(offerPlan(g, off, true, at(11)).reason, 'same');                                       // after the start nothing can begin
  assert.equal(offerPlan(g, {...off, idle_clock: {synced: false}}, true, now).reason, 'same');
  assert.deepEqual(offerPlan(game, held, true, now).changes, [{kind: 'start', at: null}]);            // the entry lost its start
  assert.equal(offerPlan(g, {...held, pregame: {active: true, auto: null}}, false, now).reason, 'running');
  const disco = {type: 'party', mode_kind: 'disco', mode: null};
  assert.deepEqual([canAdopt(g, held, false), canAdopt(disco, held, false), canAdopt(disco, held, true)], [true, false, true]);
}

// ---- the Start page's Eisplan column (issue #193) ----
import {slotStart, startSlots} from '../stadionuhr/web/panel/eisplan-math.js';
{
  const e = (start, end, extra = {}) => ({start: `2026-11-28T${start}:00+01:00`, end: `2026-11-28T${end}:00+01:00`, title: start, mode_kind: null, mode: null, ...extra});
  const today = {entries: [e('08:00', '09:00'), e('09:00', '11:00'), e('12:00', '13:00'), e('14:00', '15:00')]};
  const tomorrow = {entries: [{start: '2026-11-29T09:00:00+01:00', end: '2026-11-29T10:00:00+01:00', title: 'tomorrow', mode_kind: null, mode: null}]};
  let s = startSlots(today, tomorrow, at(10), 8, '2026-11-28');
  assert.deepEqual(s.map(x => [x.day, x.current]), [['today', true], ['today', false], ['today', false], ['tomorrow', false]]);   // 08:00 is over
  assert.deepEqual(startSlots(today, tomorrow, at(16), 8, '2026-11-28').map(x => x.entry.title), ['tomorrow']);
  assert.equal(startSlots(today, tomorrow, at(7), 2).length, 2);                    // the limit
  assert.deepEqual(startSlots(null, null, at(7)), []);
  // an entry over midnight is in both answers: listed once, as today (it starts today); one that began before today counts as today
  const night = {start: '2026-11-28T23:00:00+01:00', end: '2026-11-29T01:00:00+01:00', title: 'night', mode_kind: null, mode: null};
  const over = startSlots({entries: [night]}, {entries: [night, ...tomorrow.entries]}, at(10), 8, '2026-11-28');
  assert.deepEqual(over.map(x => [x.entry.title, x.day]), [['night', 'today'], ['tomorrow', 'tomorrow']]);
  assert.equal(startSlots({entries: []}, {entries: [{...night, start: '2026-11-27T23:00:00+01:00'}]}, at(10), 8, '2026-11-28')[0].day, 'today');
  assert.deepEqual(startSlots(today, null, at(14, 30)).map(x => x.current), [true]);
  const by = {DEB_U13: {key: 'DEB_U13'}};
  assert.deepEqual(slotStart({mode_kind: 'game', mode: 'DEB_U13'}, by), {kind: 'preset', preset: by.DEB_U13});
  assert.equal(slotStart({mode_kind: 'game', mode: 'DEB_U15'}, by), null);          // a mode this clock does not have: no start button
  assert.equal(slotStart({mode_kind: 'game', mode: null}, by), null);               // a tournament without an age group
  for (const k of ['free', 'disco', 'figure', 'training']) assert.deepEqual(slotStart({mode_kind: k, mode: null}, by), {kind: k});
  assert.equal(slotStart({mode_kind: null, mode: null}, by), null);                 // training and rentals
  // out-of-order and overlapping feed entries, a slot after midnight: sorted by absolute start, the midnight entry once, tomorrow never before today
  const m = (start, end, title) => ({start, end, title, mode_kind: null, mode: null});
  const late = m('2026-11-28T23:30:00+01:00', '2026-11-29T00:30:00+01:00', 'late');
  const after = m('2026-11-29T00:15:00+01:00', '2026-11-29T01:00:00+01:00', 'after midnight');
  const run = m('2026-11-28T09:30:00+01:00', '2026-11-28T10:30:00+01:00', 'running');
  const early = m('2026-11-28T09:00:00+01:00', '2026-11-28T09:45:00+01:00', 'overlapping');
  const mixed = startSlots({entries: [late, run, early]}, {entries: [after, late, m('2026-11-29T08:00:00+01:00', '2026-11-29T09:00:00+01:00', 'morning')]}, at(9, 40), 8, '2026-11-28');
  assert.deepEqual(mixed.map(x => [x.entry.title, x.day]), [['overlapping', 'today'], ['running', 'today'], ['late', 'today'], ['after midnight', 'tomorrow'], ['morning', 'tomorrow']]);
  assert.deepEqual(mixed.map(x => x.current), [true, true, false, false, false]);
}
{
  const pre = {pregame: {active: true}, journal: {}, preset: 'X', home: {name: ''}, guest: {name: ''}};
  assert.deepEqual(offerPlan({mode_kind: 'training', mode: null}, pre, true).changes, [{kind: 'disco', disco: 'training'}]);   // a training slot offers the Training mode (#244)
}
