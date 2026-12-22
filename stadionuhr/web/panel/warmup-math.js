// What the pregame page says about the countdown (issue #420, docs/SPEC.md 4.11): no DOM, no imports, so node can check it.
// The server works out the phase (stadionuhr/warmup.py); this file only turns the state into the lines of the page.

const HM = new Intl.DateTimeFormat('de-DE', {timeZone: 'Europe/Berlin', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
/** "HH:MM" in Berlin of epoch ms, whatever the time zone of the device. */
export const berlinTime = ms => HM.format(new Date(ms));

export const MAX_COUNTDOWN_S = 3600;

/**
 * ``s``: the state of the server (pregame, prestart, clock, idle_clock). Returns
 * ``mode``: 'clock' | 'countdown' (the key that is lit),
 * ``face``: the countdown to show on the clock card or null (the card then shows the time of day or the starting time),
 * ``name``: text key of the countdown that runs ("Aufwärmen", "Bis Spielbeginn"), or null when none shows,
 * ``hint``: {key, vars}, the line under it,
 * ``go``: text key of the start / pause key, ``canGo``, ``canReset``, ``pauses`` (the key pauses), ``seconds``: what "Zeit stellen" opens with.
 */
export function countdownView(s) {
  const pg = s.pregame, cd = pg.countdown, auto = pg.auto || null, ph = auto ? auto.phase : null;
  const running = cd.state === 'running', done = cd.state === 'done';
  const byItself = ph === 'warmup' || ph === 'start' || ph === 'over';
  const shows = pg.mode === 'countdown' && (byItself || !done);      // at 0:00 of a countdown by hand the card shows the starting time
  return {
    mode: pg.mode,
    face: shows ? cd.display : null,
    name: shows ? (cd.kind === 'start' ? 'pre.toStart' : 'pre.warmup') : null,
    hint: hintOf(s, auto, ph, done),
    go: running ? 'pre.pause' : cd.state === 'paused' ? 'pre.resume' : 'pre.countdown.start',
    pauses: running, canGo: !done, canReset: cd.state !== 'ready',
    seconds: Math.min(MAX_COUNTDOWN_S, Math.ceil(cd.remaining || 0)),
  };
}

function hintOf(s, auto, ph, done) {
  const ic = s.idle_clock || {}, at = s.prestart?.faceoff_at, byHand = s.pregame.mode === 'countdown';
  if (!byHand && ic.active && ic.dark) return {key: 'pre.hint.cleared', vars: {}};      // the card is a key now: that comes first
  if (auto) {
    const vars = {open: berlinTime(auto.opens_at), horn: berlinTime(auto.horn_at), start: berlinTime(auto.start_at), shows: berlinTime(auto.shows_start_at), board: auto.board || s.clock?.display || ''};
    if (ph === 'warmup') return {key: 'pre.auto.warmup', vars};
    if (ph === 'start') return {key: 'pre.auto.start', vars};
    if (ph === 'over') return {key: 'pre.auto.over', vars};
    return {key: ph === 'before' ? 'pre.auto.before' : 'pre.auto.waits', vars};
  }
  if (byHand && done) return {key: 'pre.hint.done', vars: {}};
  if (at) return {key: byHand ? 'pre.auto.offHorn' : 'pre.auto.off', vars: {start: berlinTime(at)}};
  if (byHand) return {key: 'pre.hint.countdown', vars: {}};
  return {key: ic.active ? 'pre.hint.clock' : !ic.synced ? 'pre.hint.unsynced' : 'pre.hint.noClock', vars: {}};
}
