// node horn_hold_check.mjs <horn-hold.js>: the panel's horn lease controller (press, renew, release), no DOM.
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';

const m = await import(pathToFileURL(process.argv[2]).href);

function rig(opts = {}) {
  const sent = [];
  let tick = null, n = 0, alive = true;
  const c = m.hornHold({
    send: (id, on) => sent.push([id, on]),
    setInterval: (fn, ms) => { assert.equal(ms, m.RENEW_MS); assert.equal(tick, null, 'one renew timer at a time'); tick = fn; return 1; },
    clearInterval: () => { tick = null; },
    newId: () => 'h' + (++n),
    alive: () => alive,
    ...opts,
  });
  return {c, sent, renew: () => tick && tick(), ticking: () => tick !== null, kill: () => { alive = false; }};
}

assert.ok(m.RENEW_MS >= 200 && m.RENEW_MS <= 300, 'renew about every 250 ms (server lease 700 ms)');

// press starts with a new id, renewals carry the same id, release sends one stop and ends the timer
{
  const r = rig();
  assert.equal(r.c.press('pointer'), true);
  assert.deepEqual(r.sent, [['h1', true]]);
  assert.equal(r.c.holding, true);
  r.renew(); r.renew();
  assert.deepEqual(r.sent.slice(1), [['h1', true], ['h1', true]]);
  r.c.release('pointer');
  assert.deepEqual(r.sent.at(-1), ['h1', false]);
  assert.equal(r.ticking(), false);
  assert.equal(r.c.holding, false);
  const before = r.sent.length;
  r.c.release('pointer'); r.c.cancel();               // idempotent: nothing more is sent
  assert.equal(r.sent.length, before);
}
// key auto-repeat never starts a second hold; the next press gets a fresh id
{
  const r = rig();
  r.c.press('key');
  assert.equal(r.c.press('key'), false);
  assert.deepEqual(r.sent, [['h1', true]]);
  r.c.release('key');
  r.c.press('key');
  assert.deepEqual(r.sent.at(-1), ['h2', true]);
  r.c.release('key');
}
// pointer and key at once: one hold, it ends when both are up
{
  const r = rig();
  r.c.press('pointer'); r.c.press('key');
  assert.deepEqual(r.sent, [['h1', true]]);
  r.c.release('key');
  assert.equal(r.c.holding, true);
  r.c.release('pointer');
  assert.deepEqual(r.sent.at(-1), ['h1', false]);
}
// cancel (pointercancel, blur, hidden page, link lost) ends every source at once
{
  const r = rig();
  r.c.press('pointer'); r.c.press('key');
  r.c.cancel();
  assert.deepEqual(r.sent.at(-1), ['h1', false]);
  assert.equal(r.ticking(), false);
  r.c.release('key');
  assert.equal(r.sent.length, 2);
}
// the button left the page while held: the next renew tick releases instead of renewing
{
  const r = rig();
  r.c.press('pointer');
  r.kill();
  r.renew();
  assert.deepEqual(r.sent, [['h1', true], ['h1', false]]);
  assert.equal(r.ticking(), false);
}
// the server ended the lease (cap, refused): stop renewing, no release needed; another id is ignored
{
  const r = rig();
  r.c.press('pointer');
  r.c.ended('other');
  assert.equal(r.c.holding, true);
  r.c.ended('h1');
  assert.equal(r.c.holding, false);
  assert.equal(r.ticking(), false);
  r.c.release('pointer');
  assert.deepEqual(r.sent, [['h1', true]]);
}
// a send that throws (socket closing) never leaves a renew timer running without a hold
{
  const r = rig({send: () => { throw new Error('closed'); }});
  assert.doesNotThrow(() => r.c.press('pointer'));
  assert.doesNotThrow(() => r.c.release('pointer'));
  assert.equal(r.ticking(), false);
}
// ids are unique enough and match the server's pattern
{
  const ids = new Set(Array.from({length: 200}, () => m.newHoldId()));
  assert.equal(ids.size, 200);
  for (const id of ids) assert.match(id, /^[A-Za-z0-9_-]{1,64}$/);
}
// the HTTP fallback (no WebSocket): a reply that says the lease is not active ends the hold locally (review
// finding 1: it kept renewing a capped id); the WebSocket path sends only, its refusal comes as horn_hold_ended
{
  const tick = () => new Promise(res => setTimeout(res, 0));
  function httpRig(reply, wsUp = () => false) {
    const posts = [], ends = [];
    let r = null;
    const send = m.holdSender({
      wsSend: msg => { if (!wsUp()) return false; posts.push(['ws', msg]); return true; },
      post: async (url, body) => { posts.push([url, body]); return reply(body); },
      ended: (id, reason) => { ends.push([id, reason]); r.c.ended(id); },
    });
    r = rig({send});
    return {...r, posts, ends};
  }
  // accepted: nothing ends; the release reply (active false) is not an end either
  {
    const r = httpRig(b => ({id: b.id, active: b.on}));
    r.c.press('pointer');
    await tick();
    assert.deepEqual(r.posts, [['/api/horn/hold', {id: 'h1', on: true}]]);
    r.renew();
    await tick();
    assert.equal(r.c.holding, true);
    r.c.release('pointer');
    await tick();
    assert.deepEqual(r.ends, []);
    assert.deepEqual(r.posts.at(-1), ['/api/horn/hold', {id: 'h1', on: false}]);
  }
  // refused (capped, spent, cool-down): the hold ends here, no more renewals, the button is up
  {
    let renewals = 0;
    const r = httpRig(b => ({id: b.id, active: renewals++ < 2, ...(renewals > 2 ? {reason: 'ended'} : {})}));
    r.c.press('pointer');
    r.renew(); r.renew();
    await tick();
    assert.deepEqual(r.ends, [['h1', 'ended']]);
    assert.equal(r.c.holding, false);
    assert.equal(r.ticking(), false);
    const n = r.posts.length;
    r.c.release('pointer');                               // the finger lifts later: nothing more is sent
    await tick();
    assert.equal(r.posts.length, n);
  }
  // a late refusal of an earlier hold never ends the next one
  {
    let late = null;
    const r = httpRig(b => (b.id === 'h1' && b.on ? new Promise(res => { late = res; }) : {id: b.id, active: b.on}));
    r.c.press('pointer'); r.c.release('pointer');
    r.c.press('pointer');                                 // h2
    await tick();
    late({id: 'h1', active: false, reason: 'ended'});     // the reply to h1's press comes in now
    await tick();
    assert.deepEqual(r.ends, [['h1', 'ended']]);
    assert.equal(r.c.holding, true);                      // h2 still held
    r.c.release('pointer');
  }
  // a failed request (network, 401) is not an end: the server lease runs out by itself
  {
    const r = httpRig(() => { throw new Error('offline'); });
    assert.doesNotThrow(() => r.c.press('pointer'));
    await tick();
    assert.deepEqual(r.ends, []);
    assert.equal(r.c.holding, true);
    r.c.release('pointer');
  }
  // over the WebSocket nothing is posted (its refusal arrives as horn_hold_ended)
  {
    const r = httpRig(() => assert.fail('posted'), () => true);
    r.c.press('pointer');
    await tick();
    assert.deepEqual(r.posts, [['ws', {type: 'horn_hold', id: 'h1', on: true}]]);
    r.c.release('pointer');
  }
}
console.log('horn hold ok');
