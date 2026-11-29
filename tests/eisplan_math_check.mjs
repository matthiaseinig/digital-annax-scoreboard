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
