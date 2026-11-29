// The poll rule of the hall light button (hall.js), without DOM so node can test it (tests/hall_button_check.mjs).
// The state push (engine state ``hall_light``: configured, state, live) is the main source. GET /api/light/hall runs only
// while the button is on screen, the tab is visible, the Shelly is set up and no webhook arrived lately (``live``: the
// Shelly then reports every change itself and the server stops reading it), or the relay was not reachable (a webhook
// would not tell when it is back). The server caches the relay's state, so all open pages together reach the Shelly at
// most every 3 s (an unreachable one every 10 s). While ``live`` the page still reads the status every SAFETY_MS, so a
// single lost webhook never leaves the button stale for long.
export const POLL_MS = 3000;
export const SAFETY_MS = 60000;

export function hallPoller({load, onStatus, alive, visible, setTimer = setTimeout, clearTimer = clearTimeout, ms = POLL_MS}) {
  let timer = null, last = null, stopped = false, inFlight = false;
  const wanted = () => !stopped && !!last && !!last.configured;
  const every = () => (last && last.live && last.state !== 'unreachable') ? SAFETY_MS : ms;

  function arm(delay = every()) {
    if (timer !== null) { clearTimer(timer); timer = null; }
    if (wanted()) timer = setTimer(tick, delay);
  }
  async function tick() {
    timer = null;
    if (!wanted()) return;
    if (!alive()) { stop(); return; }          // the page was left without destroy: end here
    if (visible() && !inFlight) {
      inFlight = true;
      try {
        const s = await load();
        if (s && !stopped) { last = {configured: !!s.configured, state: s.state, live: !!s.live}; onStatus(s); }
      } catch { /* the next tick tries again */ } finally { inFlight = false; }
    }
    arm();
  }
  function stop() {
    stopped = true;
    if (timer !== null) { clearTimer(timer); timer = null; }
  }
  return {
    /** The pushed ``hall_light`` (or a status the page read itself). */
    push(hl) {
      if (stopped) return;
      const before = wanted();
      last = hl ? {configured: !!hl.configured, state: hl.state, live: !!hl.live} : null;
      if (!wanted()) { if (timer !== null) { clearTimer(timer); timer = null; } return; }
      if (!before || timer === null) arm(last.state === 'unknown' ? 0 : every());   // unknown: ask at once
    },
    stop,
    polling: () => timer !== null,
  };
}
