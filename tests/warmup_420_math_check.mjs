// Issue #420, AC8 to AC10: what the pregame page says about the countdown (web/panel/warmup-math.js). Exits 1 on the first failed check.
import assert from 'node:assert/strict';
import {MAX_COUNTDOWN_S, berlinTime, countdownView} from '../stadionuhr/web/panel/warmup-math.js';

const at = iso => Date.parse(iso);
const T = at('2026-11-28T19:30:00+01:00'), MIN = 60000;
assert.equal(berlinTime(T), '19:30');
assert.equal(berlinTime(at('2026-07-01T00:05:00+02:00')), '00:05');      // never "24:05", never the device's zone
assert.equal(MAX_COUNTDOWN_S, 3600);

const auto = phase => ({phase, opens_at: T - 30 * MIN, horn_at: T - 15 * MIN, start_at: T, shows_start_at: T - MIN, board: '19:17'});
const state = (pregame, more = {}) => ({idle_clock: {active: true, synced: true, dark: false}, clock: {display: '00:00'}, prestart: {faceoff_at: null},
  ...more, pregame: {active: true, mode: 'countdown', auto: null, ...pregame, countdown: {state: 'ready', kind: 'warmup', remaining: 1200, display: '20:00', ...pregame.countdown}}});
const vars = {open: '19:00', horn: '19:15', start: '19:30', shows: '19:29', board: '19:17'};

// AC2: earlier than T-30 the time of day stays, the line says when the warm-up starts
let v = countdownView(state({mode: 'clock', auto: auto('before')}));
assert.deepEqual([v.mode, v.face, v.name, v.hint], ['clock', null, null, {key: 'pre.auto.before', vars}]);
// AC10: the two countdowns have their own names, the planned start is in the line of both
v = countdownView(state({auto: auto('warmup'), countdown: {state: 'running', remaining: 754.2, display: '12:35'}}));
assert.deepEqual([v.mode, v.face, v.name, v.hint, v.seconds], ['countdown', '12:35', 'pre.warmup', {key: 'pre.auto.warmup', vars}, 755]);
assert.deepEqual([v.go, v.pauses, v.canGo, v.canReset], ['pre.pause', true, true, true]);
v = countdownView(state({auto: auto('start'), countdown: {state: 'running', kind: 'start', remaining: 60, display: '01:00'}}));
assert.deepEqual([v.face, v.name, v.hint.key, v.hint.vars.start, v.hint.vars.board], ['01:00', 'pre.toStart', 'pre.auto.start', '19:30', '19:17']);
// AC5: at the planned start the page stays on 0:00, nothing starts; a new time can still be typed
v = countdownView(state({auto: auto('over'), countdown: {state: 'done', kind: 'start', remaining: 0, display: '00:00'}}));
assert.deepEqual([v.face, v.name, v.hint.key, v.canGo, v.canReset, v.seconds], ['00:00', 'pre.toStart', 'pre.auto.over', false, true, 0]);
// the clock lost its synchronisation: the sequence waits
assert.equal(countdownView(state({mode: 'clock', auto: auto(null)}, {idle_clock: {active: false, synced: false}})).hint.key, 'pre.auto.waits');
// AC9: stopped by hand: the page says so, in both modes
const planned = {prestart: {faceoff_at: T}};
assert.deepEqual(countdownView(state({mode: 'clock'}, planned)).hint, {key: 'pre.auto.off', vars: {start: '19:30'}});
v = countdownView(state({countdown: {state: 'paused', remaining: 300, display: '05:00'}}, planned));
assert.deepEqual([v.face, v.name, v.go, v.hint], ['05:00', 'pre.warmup', 'pre.resume', {key: 'pre.auto.offHorn', vars: {start: '19:30'}}]);
// AC7: without a planned start every line is as before
assert.equal(countdownView(state({mode: 'clock'})).hint.key, 'pre.hint.clock');
assert.equal(countdownView(state({mode: 'clock'}, {idle_clock: {active: true, dark: true, synced: true}})).hint.key, 'pre.hint.cleared');
assert.equal(countdownView(state({mode: 'clock'}, {idle_clock: {active: false, synced: false}})).hint.key, 'pre.hint.unsynced');
assert.equal(countdownView(state({mode: 'clock'}, {idle_clock: {active: false, synced: true}})).hint.key, 'pre.hint.noClock');
v = countdownView(state({}));
assert.deepEqual([v.face, v.go, v.canGo, v.canReset, v.hint.key, v.seconds], ['20:00', 'pre.countdown.start', true, false, 'pre.hint.countdown', 1200]);
v = countdownView(state({countdown: {state: 'done', remaining: 0, display: '00:00'}}));
assert.deepEqual([v.face, v.name, v.canGo, v.canReset, v.hint.key], [null, null, false, true, 'pre.hint.done']);      // the card shows the starting time
// "Tafel leeren" before the warm-up: the card is a key, that line comes first
assert.equal(countdownView(state({mode: 'clock', auto: auto('before')}, {idle_clock: {active: true, dark: true, synced: true}})).hint.key, 'pre.hint.cleared');
