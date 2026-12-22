// #437: what a tap on a slot of the Start page's Eisplan column does (web/panel/eisplan-math.js columnTap). Prints one JSON object, one boolean per
// acceptance criterion (tests/test_start_adopt_437.py asserts each by name).
import {columnTap} from '../stadionuhr/web/panel/eisplan-math.js';

const TODAY = '2026-12-20', now = Date.parse('2026-12-20T18:00:00+01:00');
const game = (over = {}) => ({type: 'game', mode_kind: 'game', mode: 'DEB_SENIOR', home: 'ESV Muster', away: 'Testdorf', start: '2026-12-20T19:00:00+01:00',
  faceoff: '2026-12-20T20:30:00+01:00', ...over});
const fresh = (over = {}) => ({pregame: {active: true, auto: null}, journal: {}, preset: 'BEV_BAYERNLIGA', home: {name: ''}, guest: {name: ''}, disco: {active: false}, ...over});
const tap = (entry, s, pristine, stored) => columnTap(entry, s, pristine, TODAY, stored, now);

const out = {};
out.ac1_untouched_board_takes_the_game_over_without_a_question = JSON.stringify(tap(game(), fresh(), true, false)) === '{"ask":false}';
out.ac2_a_stored_game_offered_asks_first = JSON.stringify(tap(game(), fresh(), true, true)) === '{"ask":true}';
out.ac2_a_test_game_asks_first = JSON.stringify(tap(game(), fresh({journal: {test: 'manual-test'}}), false, false)) === '{"ask":true}';
out.ac2_another_entrys_warmup_asks_first = JSON.stringify(tap(game({title: 'B'}), fresh({pregame: {active: true, auto: {phase: 'before'}}, home: {name: 'ESV Muster'}}), false, false)) === '{"ask":true}';
out.ac3_a_game_on_the_board_is_todays_start = tap(game(), fresh({pregame: {active: false}}), false, false) === null
  && tap(game(), fresh(), false, false) === null;
out.ac4_a_game_of_another_day_is_todays_start = tap(game({start: '2026-12-21T19:00:00+01:00'}), fresh(), true, false) === null
  && tap(game({start: '2026-12-19T19:00:00+01:00'}), fresh(), true, false) === null;
out.ac5_entries_that_are_no_game_stay_todays_start = ['free', 'disco', 'figure', 'training', null].every(k => tap({mode_kind: k, mode: null, start: '2026-12-20T19:00:00+01:00'}, fresh(), true, false) === null);
out.ac6_what_holds_already_is_todays_start = tap(game(), fresh({preset: 'DEB_SENIOR', home: {name: 'ESV Muster'}, guest: {name: 'Testdorf'}, prestart: {faceoff_at: Date.parse('2026-12-20T20:30:00+01:00')}}), true, false) === null;
console.log(JSON.stringify(out));
