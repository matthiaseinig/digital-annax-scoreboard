// The control display in the last minute (#423): the server sends a state message about five times a second, the panel counts the
// hundredths between two of them on every screen refresh. The server stays the only truth: every message corrects the value, a
// stop shows exactly the server's value. Pure functions (tested in tests/live_clock_423_check.mjs) and one small driver.

export const STALE_MS = 1000;     // without a message for this long the clock stops counting
export const SET_JUMP_S = 0.3;    // a correction bigger than this is a clock set (or a restart), not drift: shown at once

/** Whole hundredths of the time left, rounded down, 0 to 5999 (protocol.last_minute_hundredths). */
export function hundredths(rem) {
  if (!(rem > 0)) return 0;
  if (rem >= 60) return 5999;
  return Math.min(5999, Math.floor(rem * 100 + 1e-6));
}

/** The last minute as the board shows it: "9.47", "59.99", "0.00" (state.fmt_last_minute). */
export function lastMinuteText(rem) {
  const c = hundredths(rem);
  return `${Math.floor(c / 100)}.${String(c % 100).padStart(2, '0')}`;
}

/** The time left the server sent: the precise field, else period length minus elapsed (a server of an older build). */
export const remainingOf = clock => (typeof clock.remaining === 'number' ? clock.remaining : Math.max(0, clock.period_length - clock.elapsed));

/** True when the panel counts by itself: the clock runs in its last minute. */
export const isLive = clock => !!clock && !!clock.running && !!clock.tenths_active && remainingOf(clock) > 0;

/** The time left at local time ``nowMs`` (ms of a monotonic clock) from the last message ``{rem, at}``: never below 0 and
 *  never past ``STALE_MS`` after the message. */
export function estimate(model, nowMs) {
  const dt = Math.min(Math.max(0, nowMs - model.at), STALE_MS) / 1000;
  return Math.max(0, model.rem - dt);
}

/** What is shown: the estimate, but drift never makes it run backwards (a message that says a little more time is left holds the
 *  value until the clock has caught up); a big correction is taken as it is. */
export function shownRemaining(model, nowMs) {
  const est = estimate(model, nowMs);
  const was = model.shown;
  return was != null && est > was && est - was <= SET_JUMP_S ? was : est;
}

/** The driver of one clock display. ``paint(text)`` is called on every screen refresh while the clock counts by itself;
 *  ``feed(clock)`` is called with every state message and returns the text to show now (the server's own ``display`` when
 *  the clock does not count by itself). Outside the last minute nothing is scheduled. ``env`` is for tests. */
export function liveClock(paint, env = {}) {
  const raf = env.raf || (f => requestAnimationFrame(f));
  const caf = env.caf || (h => cancelAnimationFrame(h));
  const now = env.now || (() => performance.now());
  let model = null, handle = 0, text = null;
  const cancel = () => { if (handle) { caf(handle); handle = 0; } };
  const frame = () => {
    handle = 0;
    if (!model) return;
    const t = now();
    const rem = shownRemaining(model, t);
    model.shown = rem;
    const next = lastMinuteText(rem);
    if (next !== text) { text = next; paint(next); }
    if (rem > 0 && t - model.at < STALE_MS) handle = raf(frame);   // it stops at 0.00 and without a message for a second
  };
  return {
    feed(clock) {
      if (!isLive(clock)) { model = null; cancel(); text = null; return clock.display; }
      const t = now();
      model = {rem: remainingOf(clock), at: t, shown: model ? model.shown : null};
      const rem = shownRemaining(model, t);
      model.shown = rem;
      text = lastMinuteText(rem);
      if (!handle) handle = raf(frame);
      return text;
    },
    stop() { model = null; cancel(); text = null; },
    get running() { return !!handle; },
  };
}
