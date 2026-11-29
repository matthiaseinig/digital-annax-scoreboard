// node hall_button_check.mjs: the poll rule of the hall light button (web/panel/hall-poll.js), no DOM. Polls only while
// the button is on screen, the tab is visible and the Shelly is set up (every 3 s, or every 60 s while webhooks arrive);
// stops for good when the page is left.
import assert from 'node:assert/strict';
import {fileURLToPath, pathToFileURL} from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const m = await import(pathToFileURL(path.join(here, '..', 'stadionuhr', 'web', 'panel', 'hall-poll.js')).href);

function rig({answer = {configured: true, state: 'off', live: false}} = {}) {
  const timers = new Map();
  let id = 0, loads = 0, alive = true, visible = true;
  const seen = [];
  const p = m.hallPoller({
    load: async () => { loads++; return typeof answer === 'function' ? answer() : answer; },
    onStatus: s => seen.push(s),
    alive: () => alive,
    visible: () => visible,
    setTimer: (fn, ms) => { timers.set(++id, {fn, ms}); return id; },
    clearTimer: t => { timers.delete(t); },
  });
  const fire = async () => {
    const [[k, t]] = [...timers];
    timers.delete(k);
    await t.fn();
  };
  return {p, timers, fire, loads: () => loads, seen, leave: () => { alive = false; }, hide: v => { visible = !v; },
    setAnswer: a => { answer = a; }};
}

assert.equal(m.POLL_MS, 3000);

// not set up: never polls
{
  const r = rig();
  r.p.push({configured: false, state: 'unconfigured', live: false});
  assert.equal(r.timers.size, 0);
}

// webhooks arrive (live): only a safety read every 60 s (a lost webhook); not live: every 3 s
{
  const r = rig();
  assert.equal(m.SAFETY_MS, 60000);
  r.p.push({configured: true, state: 'on', live: true});
  assert.equal(r.timers.size, 1);
  assert.equal([...r.timers.values()][0].ms, 60000, 'live: a safety read every 60 s, no 3 s poll');
  r.p.push({configured: true, state: 'on', live: false});
  assert.equal(r.timers.size, 1);
  r.p.push({configured: true, state: 'on', live: true});
  assert.equal(r.timers.size, 1, 'pushes never stack timers');
}

// set up, no webhook: one timer at a time, a load per tick, every push keeps the single timer
{
  const r = rig();
  r.p.push({configured: true, state: 'off', live: false});
  for (let i = 0; i < 20; i++) r.p.push({configured: true, state: 'off', live: false});
  assert.equal(r.timers.size, 1, 'pushes never stack timers');
  await r.fire();
  assert.equal(r.loads(), 1);
  assert.equal(r.timers.size, 1);
  assert.deepEqual(r.seen.at(-1), {configured: true, state: 'off', live: false});
  // the server says a webhook arrived meanwhile: the poll slows to the 60 s safety read
  r.setAnswer({configured: true, state: 'on', live: true});
  await r.fire();
  assert.equal(r.loads(), 2);
  assert.equal(r.timers.size, 1, 'live in the answer keeps the safety read');
  assert.equal([...r.timers.values()][0].ms, 60000);
}

// live but the relay was not reachable: poll until it answers again (a webhook would not say when it is back)
{
  const r = rig({answer: {configured: true, state: 'on', live: true}});
  r.p.push({configured: true, state: 'unreachable', live: true});
  assert.equal(r.timers.size, 1);
  assert.equal([...r.timers.values()][0].ms, 3000, 'unreachable: the normal poll even while live');
  await r.fire();
  assert.equal(r.loads(), 1);
  assert.equal([...r.timers.values()][0].ms, 60000, 'reachable and live again: back to the safety read');
}

// unknown state: ask at once
{
  const r = rig();
  r.p.push({configured: true, state: 'unknown', live: false});
  assert.equal([...r.timers.values()][0].ms, 0);
}

// hidden tab: no load, the timer keeps resting; visible again: loads
{
  const r = rig();
  r.p.push({configured: true, state: 'off', live: false});
  r.hide(true);
  await r.fire();
  assert.equal(r.loads(), 0, 'no request while the tab is hidden');
  assert.equal(r.timers.size, 1);
  r.hide(false);
  await r.fire();
  assert.equal(r.loads(), 1);
}

// page left (element gone, or destroy): stops for good
{
  const r = rig();
  r.p.push({configured: true, state: 'off', live: false});
  r.leave();
  await r.fire();
  assert.equal(r.loads(), 0);
  assert.equal(r.timers.size, 0);
  r.p.push({configured: true, state: 'off', live: false});
  assert.equal(r.timers.size, 0, 'a stopped poller never starts again');
}
{
  const r = rig();
  r.p.push({configured: true, state: 'off', live: false});
  r.p.stop();
  assert.equal(r.timers.size, 0);
  assert.equal(r.p.polling(), false);
}

// a failed load does not end the poll
{
  const r = rig({answer: () => { throw new Error('offline'); }});
  r.p.push({configured: true, state: 'off', live: false});
  await r.fire();
  assert.equal(r.timers.size, 1);
}

console.log('hall button poll rule ok');
