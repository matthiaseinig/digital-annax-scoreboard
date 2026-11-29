// The HUPE button's lease (no DOM, tests/horn_hold_check.mjs): press starts a hold with a fresh id, the hold is renewed
// every RENEW_MS while the button is down, release (pointerup, keyup) or cancel (pointercancel, blur, hidden page, lost
// link) ends it. The server keeps the board horn on while a lease is alive and stops it when renewals stop for 700 ms,
// on release, when this WebSocket closes and after 10 s of continuous sound (then 2 s of silence); a quick tap still
// sounds 300 ms there.

export const RENEW_MS = 250;

export function newHoldId() {
  const rnd = globalThis.crypto?.getRandomValues ? globalThis.crypto.getRandomValues(new Uint32Array(3))
    : Uint32Array.from({length: 3}, () => Math.floor(Math.random() * 2 ** 32));
  return Array.from(rnd, n => n.toString(36)).join('-');
}

/** send(id, on): delivers one lease message (WebSocket, or POST /api/horn/hold). alive(): false once the button has
 * left the page, so a renew tick releases instead of holding on until the server's cap. */
export function hornHold({send, alive = () => true, newId = newHoldId, setInterval: si = globalThis.setInterval,
  clearInterval: ci = globalThis.clearInterval, renewMs = RENEW_MS}) {
  let id = null, timer = null;
  const sources = new Set();     // 'pointer', 'key': the hold ends when every source is up
  const deliver = (hid, on) => { try { send(hid, on); } catch (e) { console.warn('horn hold message failed', e); } };
  const stop = () => { if (timer !== null) ci(timer); timer = null; };
  function end() {
    sources.clear();
    stop();
    if (id === null) return;
    const hid = id;
    id = null;
    deliver(hid, false);
  }
  function press(src = 'pointer') {
    if (sources.has(src)) return false;        // key auto-repeat, a second pointerdown
    sources.add(src);
    if (id !== null) return true;              // already held by the other source
    id = newId();
    deliver(id, true);
    timer = si(() => { if (!alive()) end(); else if (id !== null) deliver(id, true); }, renewMs);
    return true;
  }
  function release(src = 'pointer') {
    sources.delete(src);
    if (!sources.size) end();
  }
  /** The server ended this lease (cap, refused): stop renewing, nothing to release. */
  function ended(hid) {
    if (hid === null || hid !== id) return;
    id = null;
    sources.clear();
    stop();
  }
  return {press, release, cancel: end, ended, get holding() { return id !== null; }};
}

/** The lease transport: the live WebSocket, else POST /api/horn/hold. Over HTTP the reply says whether the lease is
 * alive; {active: false} to a press or renewal (capped, spent, cool-down) ends the hold here: ended(id, reason), so
 * the panel stops renewing and the button comes up (over the WebSocket that answer is a horn_hold_ended message).
 * A failed request is not an end: the server lease runs out by itself. */
export function holdSender({wsSend, post, ended}) {
  return (id, on) => {
    if (wsSend({type: 'horn_hold', id, on})) return;
    Promise.resolve()
      .then(() => post('/api/horn/hold', {id, on}))
      .then(r => { if (on && r && r.active === false) ended(id, r.reason); }, () => {});
  };
}
