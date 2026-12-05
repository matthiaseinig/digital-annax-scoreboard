// node tests/build_watch_check.mjs [panel dir]: the decisions of build-watch.js (#163) under node: which build a page is, when it wants
// a reload and what it waits for. The real reload, with a server that is swapped under open pages, is tests/build_reload_check.mjs.
import assert from 'node:assert/strict';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

globalThis.document = {documentElement: {classList: {add() {}}}, addEventListener() {}};      // core.js reads them at import
globalThis.location = {search: '', hostname: 'localhost'};
const panel = process.argv[2] || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'stadionuhr', 'web', 'panel');
const {blocked, buildOf, giveUpFor, wantsReload} = await import(pathToFileURL(path.join(panel, 'build-watch.js')).href);

const A = 'aaaaaaaaaaaa', B = 'bbbbbbbbbbbb';
assert.equal(buildOf(`http://127.0.0.1:8080/panel/v/${A}/panel/build-watch.js`), A);
assert.equal(buildOf('http://127.0.0.1:8080/panel/build-watch.js'), null, 'an unversioned page has no build');
assert.equal(buildOf('http://127.0.0.1:8080/panel/v/nothexnothex/panel/x.js'), null);

assert.equal(wantsReload(A, B, null), true, 'another build');
assert.equal(wantsReload(A, A, null), false, 'the same build');
assert.equal(wantsReload(A, B, B), false, 'already reloaded for it and still old: stay put');
assert.equal(wantsReload(A, B, 'cccccccccccc'), true, 'a try for an older target does not count');
assert.equal(wantsReload(null, B, null), false, 'a page without a build never reloads');
assert.equal(wantsReload(A, undefined, null), false, 'a server that names no build (older, mock)');

const calm = {online: true, s: {clock: {running: false}, shutdown: null, horn_hold: {on: false}}, dialog: false, typing: false, keyboard: false, unsaved: false, idleMs: Infinity, quietMs: 0};
assert.equal(blocked(calm), null);
assert.equal(blocked({...calm, online: false}), 'offline');
assert.equal(blocked({...calm, s: null}), 'offline');
assert.equal(blocked({...calm, s: {...calm.s, clock: {running: true}}}), 'clock');
assert.equal(blocked({...calm, s: {...calm.s, horn_hold: {on: true}}}), 'horn');
assert.equal(blocked({...calm, dialog: true}), 'dialog');
assert.equal(blocked({...calm, typing: true}), 'typing');
assert.equal(blocked({...calm, keyboard: true}), 'keyboard', 'the full-screen keyboard is open: its text would be lost');
assert.equal(blocked({...calm, unsaved: true}), 'unsaved', 'a field the user changed and has not saved');
const GIVE_UP = 15 * 60000;
assert.equal(blocked({...calm, typing: true, quietMs: GIVE_UP - 1}), 'typing');
assert.equal(blocked({...calm, typing: true, quietMs: GIVE_UP}), null, 'a forgotten page with the focus in a field still updates');
assert.equal(blocked({...calm, unsaved: true, quietMs: GIVE_UP - 1}), 'unsaved');
assert.equal(blocked({...calm, unsaved: true, quietMs: GIVE_UP}), null, 'a forgotten unsaved value does not hold the update for ever');
assert.equal(blocked({...calm, keyboard: true, quietMs: 10 * GIVE_UP}), 'keyboard', 'an open keyboard never gives up');
assert.equal(blocked({...calm, dialog: true, quietMs: 10 * GIVE_UP}), 'dialog');
assert.equal(blocked({...calm, unsaved: true, quietMs: 5000, giveUpMs: 5000}), null, 'the limit can be set (?givewait)');
assert.equal(blocked({...calm, idleMs: 500}), 'input');
assert.equal(blocked({...calm, idleMs: 3000}), null);
for (const phase of ['saving', 'powering_off']) assert.equal(blocked({...calm, s: {...calm.s, shutdown: phase}}), 'shutdown');
assert.equal(blocked({...calm, s: {...calm.s, shutdown: 'failed'}}), null, 'a failed shutdown is over');
const DEFAULT_GIVE_UP = 15 * 60000;
assert.equal(giveUpFor(''), DEFAULT_GIVE_UP);
assert.equal(giveUpFor('?givewait=6'), 6000);
assert.equal(giveUpFor('?givewait=0.5'), 500);
assert.equal(giveUpFor('?givewait=99999'), DEFAULT_GIVE_UP, 'never longer than the 15 minutes');
for (const bad of ['-5', '-0.1', '0', 'abc', '', '6s', 'NaN', 'Infinity']) assert.equal(giveUpFor('?givewait=' + bad), DEFAULT_GIVE_UP, `?givewait=${bad} is refused`);
console.log('ok');
