// Screensaver against burn-in: after N minutes without activity a black screen with the club logo appears.
// Activity: a touch or key on this device, a running clock, timeout or intermission, any change to the game
// (also from a paired phone). The touch that wakes the screen does not press anything underneath.
// The logo moves to a new spot every minute so the saver itself does not burn in.
// The time of day (Europe/Berlin, 24 h) moves with the logo; it is only shown while the server says the clock is
// synchronised (state.idle_clock.synced), never a guess. It is the server's time: the offset to this device's clock is
// taken from the Date header of an API answer, so a phone with a wrong clock shows the right time. It ticks on the
// minute boundary.
// After display_off_minutes in the saver the panel display is switched off (POST /api/display, only on the kiosk
// itself); everything that wakes the saver switches it on again first. Touch input still arrives while it is off.
import {api, h, onState, t} from './core.js';
import {icon} from './icons.js';

let minutes = 10;
let last = Date.now();
let overlay = null;
let moveTimer = null;
let timeTimer = null;
let timeEl = null;
let synced = false;       // the server's sync state of the system clock (state.idle_clock.synced)
let skew = null;          // server time minus this device's time in ms; null = not known yet (no time is shown)
let skewAt = 0;           // when skew was measured
let skewBusy = false;
let skewTimer = null;     // the retry after a failed measurement; independent of the minute tick (timeTimer)
let sizeWatch = null;     // ResizeObserver on the saver box
let sig = '';
let allowed = () => true;
let displayMinutes = 30;   // 0 = the display never goes off
let shownAt = 0;           // when the saver appeared
let displayOff = false;    // we switched the display off and have not switched it on yet
let offBusy = false;
let offRetryAt = 0;        // after a failed or unsupported off call: not before this time
let waking = false;
let needOn = false;       // an on call failed: retry on every tick until it worked
let wakeWanted = false;   // a wake came in while an off call was running
let shuttingDown = false;   // the server is shutting down (state.shutdown): wake the display, no saver, until it is gone
let calling = false;      // a call of the tournament console waits for its answer (state.cup_call, #394): no saver over it
let swallowUntil = 0;   // the rest of the waking gesture (pointerup, click) must not reach the button below

function signature(s) {
  const team = d => [d.score, d.timeouts_used, d.misconduct_remaining > 0, d.penalties.map(p => [p.number, p.length, p.hold])];
  // a stopped clock that gets set counts as a change, a running clock is activity anyway
  // a call of the tournament console (#394 AC21, state.cup_call) is a change too: a new one wakes the panel for its question
  return JSON.stringify([s.period, s.phase, s.preset, s.clock.running ? 'run' : s.clock.seconds, team(s.home), team(s.guest), s.cup_call?.id ?? null]);
}

// Only the kiosk screen itself switches the Pi display: a phone showing the panel must never blank it.
const isKiosk = () => ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);

async function setDisplay(on) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 4000);
  try {
    const res = await fetch('/api/display', {method: 'POST', headers: {'Content-Type': 'application/json'},
      credentials: 'same-origin', body: JSON.stringify({on}), signal: ctl.signal});
    const body = res.ok ? await res.json().catch(() => null) : null;
    return body ? {supported: body.supported !== false, ok: body.ok === true} : {supported: true, ok: false};
  } catch {
    return {supported: true, ok: false};
  } finally { clearTimeout(timer); }
}

async function switchOff() {
  if (offBusy || displayOff || shuttingDown) return;
  offBusy = true;
  const r = await setDisplay(false);
  offBusy = false;
  if (r.ok) displayOff = true;
  else offRetryAt = Date.now() + (r.supported ? 60000 : 24 * 3600000);   // the saver just stays; unsupported: do not ask again
  if (wakeWanted) wake();   // a touch came in while the off call was running: undo it, never leave a dark screen
}

// Switch the display on. The saver (and its input swallow) stays up until that worked or is not supported at all,
// so a dark screen never shows a live button; a failure is retried on the next tick or touch.
function switchOn() {
  if (waking) return;
  waking = true;
  setDisplay(true).then(r => {
    if (r.ok || !r.supported) { displayOff = false; needOn = false; wakeWanted = false; hide(); }
    else needOn = true;
  }).finally(() => { waking = false; });
}

function wake() {
  last = Date.now();
  if (offBusy) { wakeWanted = true; return; }   // the result of the pending off call decides, see switchOff
  if (!displayOff) { wakeWanted = false; hide(); return; }
  switchOn();
}

function hide() {
  if (!overlay) return;
  overlay.remove();
  overlay = null;
  timeEl = null;
  if (sizeWatch) { sizeWatch.disconnect(); sizeWatch = null; }
  clearInterval(moveTimer);
  clearTimeout(timeTimer);
  clearTimeout(skewTimer);
}

const berlinTime = new Intl.DateTimeFormat('de-DE', {timeZone: 'Europe/Berlin', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});

// Offset between the server's clock and this device's clock, from the Date header (1 s resolution, taken at the middle
// of the request). Measured when the saver comes up and then at most every 10 minutes; a failure leaves the time hidden.
async function measureSkew() {
  if (skewBusy) return;
  skewBusy = true;
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 4000);
  let ok = false;
  try {
    const t0 = Date.now();
    const res = await fetch('/api/session', {cache: 'no-store', credentials: 'same-origin', signal: ctl.signal});
    const t1 = Date.now();
    const server = Date.parse(res.headers.get('Date') || '');
    if (Number.isFinite(server)) { skew = server + 500 - (t0 + t1) / 2; skewAt = t1; ok = true; }
  } catch { /* offline or hung: the time stays hidden until the next try */ }
  finally { clearTimeout(timer); skewBusy = false; }
  if (!timeEl) return;
  if (ok) tickTime();
  else { clearTimeout(skewTimer); skewTimer = setTimeout(() => { if (timeEl && synced) measureSkew(); }, 10000); }   // try again soon; the minute tick is not touched
}

// Show HH:MM (the server's time) while the clock is synchronised, nothing otherwise; the next tick is the next full
// minute (no drifting interval).
function tickTime() {
  clearTimeout(timeTimer);
  if (!timeEl) return;
  if (synced && (skew === null || Date.now() - skewAt > 600000)) measureSkew();
  const now = Date.now() + (skew ?? 0);
  timeEl.textContent = synced && skew !== null ? berlinTime.format(now) : '';   // the element has a fixed width (panel.css)
  timeTimer = setTimeout(tickTime, 60000 - (now % 60000) + 20);
}

function bounds(box) {
  const w = window.innerWidth, hgt = window.innerHeight, m = 12;
  return {w, hgt, m, bw: Math.min(box.offsetWidth, w - 2 * m), bh: Math.min(box.offsetHeight, hgt - 2 * m)};
}

// set the box centre; snap: jump there without the 3 s slide (first placement, or a clamp)
function setPos(box, left, top, snap) {
  box.classList.toggle('snap', snap);
  box.style.left = left + 'px';
  box.style.top = top + 'px';
  if (snap) { void box.offsetWidth; box.classList.remove('snap'); }
}

function move(box, snap = false) {
  // the box (logo, time, hint) stays fully on screen: its centre wanders inside the free space around it
  const {w, hgt, m, bw, bh} = bounds(box);
  setPos(box, bw / 2 + m + Math.random() * Math.max(0, w - bw - 2 * m), bh / 2 + m + Math.random() * Math.max(0, hgt - bh - 2 * m), snap);
}

// The box changed size (logo arrived or failed, a smaller screen): keep its spot, only pull it back onto the screen.
function clamp(box) {
  const {w, hgt, m, bw, bh} = bounds(box);
  const left = Math.min(Math.max(parseFloat(box.style.left) || 0, bw / 2 + m), w - bw / 2 - m);
  const top = Math.min(Math.max(parseFloat(box.style.top) || 0, bh / 2 + m), hgt - bh / 2 - m);
  if (left !== parseFloat(box.style.left) || top !== parseFloat(box.style.top)) setPos(box, left, top, true);
}

function show() {
  if (overlay || shuttingDown) return;
  shownAt = Date.now();
  offRetryAt = 0;
  const logo = h('img.saver-logo', {src: '/api/logo?t=' + Date.now(), alt: ''});
  const fallback = h('div.saver-fallback', icon('clock', 96), h('span', 'StadionUhr'));
  fallback.hidden = true;
  logo.addEventListener('error', () => { logo.hidden = true; fallback.hidden = false; });
  timeEl = h('div.saver-time', {'aria-hidden': 'true'});
  const box = h('div.saver-box', logo, fallback, timeEl);   // no hint line (owner 2026-12-05): any touch wakes the panel
  overlay = h('div.saver', {role: 'presentation'}, box);
  document.body.append(overlay);
  tickTime();     // logo, time and hint are in the box before it is placed
  move(box, true);
  // the box changes size when the logo arrives (or fails): keep it on screen where it is
  if (typeof ResizeObserver === 'function') {
    sizeWatch = new ResizeObserver(() => { if (overlay) clamp(box); });   // also fires once on observe: harmless
    sizeWatch.observe(box);
  }
  moveTimer = setInterval(() => move(box), 60000);
}

function onInput(e) {
  if (overlay || Date.now() < swallowUntil) {
    // the waking touch only wakes the screen
    e.preventDefault();
    e.stopPropagation();
    if (overlay && (e.type === 'pointerdown' || e.type === 'keydown' || e.type === 'touchstart')) {
      swallowUntil = Date.now() + 600;
      wake();
    }
    return;
  }
  last = Date.now();
}

export async function loadScreensaverConfig() {
  try {
    const cfg = await api('/api/config', undefined, {quiet: true});
    if (cfg && typeof cfg.screensaver_minutes === 'number') minutes = cfg.screensaver_minutes;
    if (cfg && typeof cfg.display_off_minutes === 'number') displayMinutes = cfg.display_off_minutes;
  } catch { /* viewer or older server: keep the default */ }
}

export function setScreensaverMinutes(m) { minutes = m; last = Date.now(); }
export function setDisplayOffMinutes(m) { displayMinutes = m; }

export function initScreensaver(isAllowed) {
  allowed = isAllowed;
  for (const type of ['pointerdown', 'touchstart', 'keydown', 'click', 'pointerup']) {
    window.addEventListener(type, onInput, {capture: true, passive: false});
  }
  onState(s => {
    const was = synced;
    synced = !!(s.idle_clock && s.idle_clock.synced === true);
    if (synced !== was) { tickTime(); if (overlay) clamp(overlay.firstChild); }
    const sd = s.shutdown === 'saving' || s.shutdown === 'powering_off';
    if (sd !== shuttingDown) { shuttingDown = sd; if (sd) { if (overlay || displayOff || offBusy) wake(); } }   // display on first, then the saver goes
    const now = signature(s);
    if (now !== sig) { sig = now; wake(); }
    // activity: the saver stays away, also while a call of the tournament console waits for its answer (#394), never hiding it
    calling = !!s.cup_call;
    if (s.clock.running || (s.timeout && s.timeout.active) || (s.intermission && s.intermission.active) || calling) last = Date.now();
  });
  loadScreensaverConfig();
  if (isKiosk()) {
    // a reload while the display was off: bring it back; until that worked it counts as possibly off (saver up, retry)
    setDisplay(true).then(r => { if (!r.ok && r.supported) { displayOff = true; needOn = true; if (allowed()) show(); } });
  }
  setInterval(() => {
    if (shuttingDown) { if (overlay || displayOff) wake(); if (needOn) switchOn(); return; }
    if (!minutes || !allowed()) { if (overlay || displayOff) wake(); if (needOn) switchOn(); return; }
    if (calling) last = Date.now();       // a waiting call counts as activity also when no new state comes
    if (Date.now() - last >= minutes * 60000) show();
    else if (displayOff && !overlay) show();   // an earlier switch-on failed: keep the saver up and try again
    if (needOn) switchOn();
    if (overlay && !displayOff && displayMinutes > 0 && isKiosk() && Date.now() >= offRetryAt
        && Date.now() - shownAt >= displayMinutes * 60000) switchOff();
  }, 5000);
}
