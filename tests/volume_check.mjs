// node volume_check.mjs <volume-math.js>: asserts snapping, clamping and keyboard steps of the crescendo control.
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';

const m = await import(pathToFileURL(process.argv[2]).href);
// pointer position to percent: left edge 100, track 400 px wide, snaps to 5 %
assert.equal(m.pctFromX(100, 100, 400), 0);
assert.equal(m.pctFromX(500, 100, 400), 100);
assert.equal(m.pctFromX(-50, 100, 400), 0);        // outside: clamped
assert.equal(m.pctFromX(9999, 100, 400), 100);
assert.equal(m.pctFromX(100 + 400 * 0.62, 100, 400), 60);   // 62 % snaps to 60
assert.equal(m.pctFromX(100 + 400 * 0.63, 100, 400), 65);   // 63 % snaps to 65
assert.equal(m.pctFromX(300, 100, 0), 0);          // a track without width never divides by zero
assert.equal(m.snap(37), 35);
assert.equal(m.snap(38), 40);
assert.equal(m.snap(NaN), 0);
// keyboard
assert.equal(m.keyStep('ArrowRight', 50), 55);
assert.equal(m.keyStep('ArrowUp', 50), 55);
assert.equal(m.keyStep('ArrowLeft', 50), 45);
assert.equal(m.keyStep('ArrowDown', 0), 0);
assert.equal(m.keyStep('ArrowRight', 100), 100);
assert.equal(m.keyStep('PageUp', 50), 60);
assert.equal(m.keyStep('PageDown', 5), 0);
assert.equal(m.keyStep('Home', 50), 0);
assert.equal(m.keyStep('End', 50), 100);
assert.equal(m.keyStep('ArrowRight', 52), 55);    // an unsnapped value (from the server) moves to the next step
assert.equal(m.keyStep('ArrowLeft', 52), 50);
assert.equal(m.keyStep('a', 50), null);
// a server push inside the debounce window or before the echo never replaces the user's value
let clock = 0;
const sync = m.volumeSync(() => clock, 1500);
assert.equal(sync.server(40), true);               // nothing pending: show the server value
sync.user(70);
assert.equal(sync.server(40), false);              // still dragging or waiting for the debounce
clock = 10_000;
assert.equal(sync.server(40), false);              // not sent yet: never expires
sync.sent(70);
assert.equal(sync.server(40), false);              // an old push arriving after the send
assert.equal(sync.server(70), true);               // the echo clears it
assert.equal(sync.server(40), true);               // then the server rules again (another panel moved it)
sync.user(20); sync.sent(20);
clock += 1600;
assert.equal(sync.server(55), true);               // no echo within the hold time: the server wins
console.log('ok');
