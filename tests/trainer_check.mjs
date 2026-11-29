// node trainer_check.mjs <panel dir>: the pure rules of the trainer phone page (web/panel/trainer-math.js, issue #29).
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import path from 'node:path';

const m = await import(pathToFileURL(path.join(process.argv[2], 'trainer-math.js')).href);
const idle = {disco: {active: false, kind: null}, pristine: true, pregame: {active: true, countdown: {state: 'ready'}}, journal: {test: null}, god: {active: false}};
assert.equal(m.busyOf(null), null);
assert.equal(m.busyOf(idle), null);                                                        // an untouched fresh game: the trainer may start
for (const kind of m.TRAINER_KINDS) assert.equal(m.busyOf({...idle, disco: {active: true, kind}}), null);
assert.equal(m.busyOf({...idle, disco: {active: true, kind: 'disco'}}), 'disco');          // Eisdisco: the panel's
assert.equal(m.busyOf({...idle, pristine: false}), 'game');
assert.equal(m.busyOf({...idle, pregame: {active: false}}), 'game');                       // "Spiel beginnen" pressed
assert.equal(m.busyOf({...idle, pregame: {active: true, countdown: {state: 'pregame'}}}), 'game');
assert.equal(m.busyOf({...idle, god: {active: true}}), 'god');
assert.equal(m.busyOf({...idle, journal: {test: 'practice'}}), 'test');
assert.equal(m.isIdle(idle), true);                                                         // "Training starten" only on an idle board (issue #75)
assert.equal(m.isIdle(null), false);
assert.equal(m.isIdle({...idle, disco: {active: true, kind: 'training'}}), false);         // a mode runs
assert.equal(m.isIdle({...idle, pristine: false}), false);                                 // a game is on the board
assert.equal(m.isIdle({...idle, god: {active: true}}), false);
assert.deepEqual(m.TRAINER_KINDS, ['training', 'free', 'figure']);
assert.equal(m.kindOf({disco: {active: true, kind: 'training'}}), 'training');
assert.equal(m.kindOf({disco: {active: true, kind: null}}), 'disco');
assert.equal(m.kindOf(idle), null);

// "mine": a trainer only the ids the server reports; an operator previewing the page every list but the modes' own ones
assert.equal(m.isOwn('pl1', {role: 'trainer', own_playlists: ['pl1']}), true);
assert.equal(m.isOwn('pl2', {role: 'trainer', own_playlists: ['pl1']}), false);
assert.equal(m.isOwn('pl1', {role: 'trainer'}), false);                                    // an old server: none
assert.equal(m.isOwn('training', {role: 'trainer', own_playlists: ['training']}), true);   // what the server says counts
assert.equal(m.isOwn('pl1', {role: 'operator'}), true);
assert.equal(m.isOwn('training', {role: 'admin'}), false);
assert.equal(m.isOwn('eisdisco', {role: 'operator'}), false);

// the playlist the picker shows
const ids = ['eisdisco', 'freierlauf', 'eiskunstlauf', 'training', 'pl1'];
assert.equal(m.pickList(ids, 'training', {mode: 'training', playlist: 'pl1'}), 'pl1');       // the mode's memory wins
assert.equal(m.pickList(ids, 'training', {mode: 'free', playlist: 'pl1'}), 'training');      // memory of another mode: the mode's own list
assert.equal(m.pickList(ids, 'free', null), 'freierlauf');
assert.equal(m.pickList(ids, 'figure', null), 'eiskunstlauf');
assert.equal(m.pickList(ids, null, {mode: 'FRIENDLY', playlist: 'pl1'}), 'training');        // no mode: the Training list, never a game mode's memory
assert.equal(m.pickList(ids, 'training', {mode: 'training', playlist: 'gone'}), 'training');   // a deleted list falls through
assert.equal(m.pickList(['pl1'], 'training', null), 'pl1');
assert.equal(m.pickList([], 'training', null), null);

// never an empty list preselected while a playable one exists (issue #73)
assert.equal(m.pickList(ids, 'training', null, ['pl1']), 'pl1');                              // empty Training list gives way
assert.equal(m.pickList(ids, 'free', null, ['training', 'pl1']), 'training');                 // first playable in display order
assert.equal(m.pickList(ids, 'training', null, ['training', 'pl1']), 'training');            // a playable own list stays
assert.equal(m.pickList(ids, 'training', {mode: 'training', playlist: 'pl1'}, ['pl1']), 'pl1');
assert.equal(m.pickList(ids, 'training', {mode: 'training', playlist: 'pl1'}, ['training']), 'training');   // memory empty, own playable
assert.equal(m.pickList(ids, 'training', null, []), 'training');                              // nothing playable: the own list, marked empty

// removing a track sends the kept tile ids in order
const list = {tracks: [{tile_id: 'a'}, {tile_id: 'b'}, {tile_id: 'c'}]};
assert.deepEqual(m.withoutTrack(list, 'b'), ['a', 'c']);
assert.deepEqual(m.withoutTrack(list, 'x'), ['a', 'b', 'c']);
assert.deepEqual(m.withoutTrack({tracks: []}, 'a'), []);
console.log('ok');
