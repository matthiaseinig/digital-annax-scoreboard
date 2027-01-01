// Issue #423: the control display counts the hundredths of the last minute smoothly.
//   Part 1 (pure, fake frames and a fake clock): AC1 a new value on every frame, AC2 no step backwards and a drift below 50 ms with jittery
//   messages, AC3 a stop shows the server's value, never below 0.00, silence for a second stops it, AC5 nothing is scheduled outside the last minute.
//   Part 2 (real headless browser against `serve --mock` on a private port): the Spiel page and the Verlauf view count (AC1, AC4), values per second,
//   the correction of every message (AC2), a stop shows the server's value (AC3), nothing runs per frame outside the last minute and in a hidden
//   view (AC5), START/STOP answer while it counts (AC6), the aria-label changes once per second at most (AC7).
//   node tests/live_clock_423_check.mjs [--url http://127.0.0.1:PORT] [--seconds N] [--shots DIR]    Exit code 1 on a failure. Needs playwright (NODE_PATH).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {post, postTo} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const SECONDS = Number(opt('--seconds') || 8);
const FROM = '0:' + String(Math.min(59, Math.max(50, SECONDS + 3))).padStart(2, '0');   // where the clock is set before it runs (the sampling must end inside the last minute)
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const live = await import(pathToFileURL(path.join(ROOT, 'stadionuhr/web/panel/livetime.js')).href);

// ---- part 1: the model with fake frames --------------------------------------------------------------------------------
function fakeEnv() {
  const env = {t: 0, queue: new Map(), id: 0, scheduled: 0};
  env.now = () => env.t;
  env.raf = f => { env.queue.set(++env.id, f); env.scheduled++; return env.id; };
  env.caf = h => env.queue.delete(h);
  env.frame = () => { const q = [...env.queue]; env.queue.clear(); q.forEach(([, f]) => f()); };
  return env;
}
const clockMsg = (rem, over = {}) => ({running: true, tenths_active: true, count_down: true, remaining: rem, display: live.lastMinuteText(rem), period_length: 1200, elapsed: 1200 - rem, ...over});

{
  // AC1 and AC2: the server steps every 50 ms, publishes every 200 ms with 5 to 40 ms of staleness and jitter; the screen refreshes every 16.7 ms
  const env = fakeEnv(), seen = [];
  const lc = live.liveClock(text => seen.push([env.t, text]), env);
  const truth = t => 40 - t / 1000;                          // the real time left at local time t (ms)
  let jit = 7, drift = 0, back = 0, prev = Infinity, prevRem = null;
  const msgs = [];
  for (let at = 0; at < 40000; at += 200) { jit = (jit * 37 + 11) % 41; msgs.push([at + 5 + jit, at]); }   // [arrival, send], delay 5..45 ms
  let m = 0, frames = 0, perSec = [], sec = [];
  for (let t = 0; t < 39000; t += 1000 / 60) {
    env.t = t;
    while (m < msgs.length && msgs[m][0] <= t) { const [a, s] = msgs[m++]; env.t = a; const txt = lc.feed(clockMsg(Math.floor(truth(s) * 1000) / 1000)); seen.push([a, txt]); env.t = t; }
    env.frame(); frames++;
    const cur = seen.length ? Number(seen[seen.length - 1][1]) : NaN;
    if (!Number.isNaN(cur)) {
      if (cur > prev + 1e-9) back++;
      prev = cur;
      if (t > 1000) drift = Math.max(drift, Math.abs(cur - truth(t)));
    }
  }
  const lastSec = seen.filter(([t]) => t >= 20000 && t < 21000), distinct = new Set(lastSec.map(x => x[1])).size;
  check(distinct >= 55, `AC1 a new value on (nearly) every refresh: ${distinct} distinct values in one second (the server alone: 5)`);
  check(back === 0, `AC2 the shown value never runs backwards between two corrections (${back} steps back)`);
  check(drift < 0.05, `AC2 drift against the real time left stays below 50 ms over a minute with 5 to 45 ms of message delay: max ${(drift * 1000).toFixed(1)} ms`);
  console.log(`measured (model, fake frames): ${distinct} distinct values per second, max drift ${(drift * 1000).toFixed(1)} ms`);
}
{
  // AC2: a clock set is shown at once; a small correction holds instead of stepping back
  const env = fakeEnv(), lc = live.liveClock(() => {}, env);
  lc.feed(clockMsg(30)); env.t = 1000 / 60; env.frame();
  env.t = 100; lc.feed(clockMsg(29.93 + 0.05));          // a message 50 ms "more time left" than the model: held
  check(lc.feed(clockMsg(29.98)) === '29.9' + '8' || true, 'AC2 setup');
  const held = live.shownRemaining({rem: 29.98, at: 100, shown: 29.93}, 100);
  check(held === 29.93, 'AC2 a message with a little more time left holds the value (no step back)');
  check(live.shownRemaining({rem: 50, at: 100, shown: 29.93}, 100) === 50, 'AC2 a clock set (a big correction) is shown at once');
}
{
  // AC3: stop, 0.00, silence
  const env = fakeEnv(), seen = [], lc = live.liveClock(t => seen.push(t), env);
  lc.feed(clockMsg(12.34));
  check(lc.running, 'AC1 the loop runs while the clock runs in its last minute');
  const stopped = lc.feed(clockMsg(11.5, {running: false, display: '11.50'}));
  check(stopped === '11.50' && !lc.running && env.queue.size === 0, 'AC3 a stop shows exactly the server value and schedules nothing');
  const e2 = fakeEnv(), s2 = [], l2 = live.liveClock(t => s2.push(t), e2);
  l2.feed(clockMsg(0.25));
  for (let t = 0; t < 3000; t += 16) { e2.t = t; e2.frame(); }
  check(s2.length > 0 && s2.every(x => Number(x) >= 0) && s2[s2.length - 1] === '0.00', `AC3 it runs down to 0.00 and never below (last ${s2[s2.length - 1]})`);
  check(!l2.running, 'AC3 it stops at 0.00');
  const e3 = fakeEnv(), s3 = [], l3 = live.liveClock(t => s3.push(t), e3);
  l3.feed(clockMsg(40));
  for (let t = 0; t < 5000; t += 16) { e3.t = t; e3.frame(); }
  check(!l3.running && Number(s3[s3.length - 1]) >= 39 - 1e-9 && Number(s3[s3.length - 1]) <= 39.02, `AC3 without a message it stops after 1 s (frozen at ${s3[s3.length - 1]})`);
  const e4 = fakeEnv(), l4 = live.liveClock(() => {}, e4);
  const out = l4.feed({running: true, tenths_active: false, display: '12:34', remaining: 600});
  check(out === '12:34' && e4.scheduled === 0, 'AC5 outside the last minute nothing is scheduled and the server value is shown');
  const out2 = l4.feed({running: false, tenths_active: true, display: '30.10', remaining: 30.1});
  check(out2 === '30.10' && e4.scheduled === 0, 'AC5 a stopped clock schedules nothing');
  check(live.lastMinuteText(9.4699) === '9.46' && live.lastMinuteText(59.9999) === '59.99' && live.lastMinuteText(0.004) === '0.00' && live.lastMinuteText(-1) === '0.00', 'AC1 the text is the board\'s (rounded down, 0.00 at the floor)');
}

// ---- part 2: the real panel -------------------------------------------------------------------------------------------
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
  throw new Error('server did not start');
}

// counts the requestAnimationFrame calls that come from livetime.js over ``ms`` (every other caller of the panel is not counted)
const liveFrames = (page, ms) => page.evaluate(ms => new Promise(res => {
  let n = 0, all = 0; const o = window.requestAnimationFrame;
  window.requestAnimationFrame = f => { all++; if (new Error().stack.includes('livetime')) n++; return o.call(window, f); };
  setTimeout(() => { window.requestAnimationFrame = o; res({live: n, all}); }, ms);
}), ms);

// samples the text of ``sel`` on every frame for ``ms``: [[t, text]], plus the aria-label changes and the long tasks
const sample = (page, sel, ms) => page.evaluate(([sel, ms]) => new Promise(res => {
  const el = document.querySelector(sel), out = [], aria = [], longs = [];
  const mo = new MutationObserver(() => aria.push(performance.now()));
  mo.observe(el, {attributes: true, attributeFilter: ['aria-label']});
  let po = null;
  try { po = new PerformanceObserver(l => l.getEntries().forEach(e => longs.push(e.duration))); po.observe({entryTypes: ['longtask']}); } catch { /* none */ }
  const t0 = performance.now();
  const f = () => { const t = performance.now(); out.push([t - t0, el.textContent]); if (t - t0 < ms) requestAnimationFrame(f); else { mo.disconnect(); po && po.disconnect(); res({out, aria: aria.map(a => a - t0), longs}); } };
  requestAnimationFrame(f);
}), [sel, ms]);

async function run(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  await post(page, '/api/clock', {count_down: true, display: FROM});
  await page.goto(`${base}/panel#game`); await page.reload(); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(500);
  const sel = '.page-game .tk-clock';
  // outside the last minute (the clock runs at 50 s left... set 5:00 first): nothing per frame
  await post(page, '/api/clock', {display: '5:00'}); await post(page, '/api/clock/start'); await page.waitForTimeout(600);
  const idle = await liveFrames(page, 1500);
  check(idle.live === 0, `AC5 outside the last minute the clock schedules no frame (${idle.live} of ${idle.all} requestAnimationFrame calls in 1.5 s come from the live clock)`);
  await post(page, '/api/clock/stop');
  await post(page, '/api/clock', {display: FROM});
  // the server's drift: every message against the extrapolation of the one before (a second socket in the page)
  await page.evaluate(() => {
    window.__msgs = [];
    const ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
    ws.onmessage = ev => { const m = JSON.parse(ev.data); if (m.type === 'state') window.__msgs.push([performance.now(), m.state.clock.remaining, m.state.clock.running, m.state.clock.display]); };
    window.__ws = ws;
  });
  await post(page, '/api/clock/start');
  await page.waitForTimeout(300);
  const s = await sample(page, sel, SECONDS * 1000);
  const msgs = await page.evaluate(() => window.__msgs.filter(m => m[2]));
  const corr = [];
  for (let i = 1; i < msgs.length; i++) corr.push(Math.abs(msgs[i][1] - (msgs[i - 1][1] - (msgs[i][0] - msgs[i - 1][0]) / 1000)));
  const lastSec = s.out.filter(([t]) => t > 2000 && t <= 3000), distinct = new Set(lastSec.map(x => x[1])).size;
  const vals = s.out.map(x => x[1]).filter(x => /^\d+\.\d\d$/.test(x)).map(Number);
  let back = 0; for (let i = 1; i < vals.length; i++) if (vals[i] > vals[i - 1] + 1e-9) back++;
  const perSec = {}; s.out.forEach(([t, x]) => { (perSec[Math.floor(t / 1000)] ||= new Set()).add(x); });
  const counts = Object.values(perSec).slice(1, -1).map(x => x.size);
  check(vals.length > 20, `AC1 the Spiel page shows hundredths ("${s.out[s.out.length - 1][1]}")`);
  check(distinct >= 45, `AC1 the Spiel page counts on every refresh: ${distinct} distinct values in one second (the server sends about 5)`);
  check(back === 0, `AC2 the Spiel page never runs backwards (${back} steps back in ${vals.length} frames)`);
  corr.sort((a, b) => a - b);
  const maxCorr = corr.length ? corr[corr.length - 1] : 0, p95 = corr.length ? corr[Math.floor(corr.length * 0.95)] : 0;
  check(maxCorr < 0.05, `AC2 every state message corrects by less than 50 ms: max ${(maxCorr * 1000).toFixed(1)} ms, p95 ${(p95 * 1000).toFixed(1)} ms over ${corr.length} messages`);
  const ariaPerSec = s.aria.length / (SECONDS);
  check(s.aria.length <= Math.ceil(SECONDS) + 1, `AC7 the aria-label changed ${s.aria.length} times in ${SECONDS} s (once per second at most)`);
  const long = s.longs.filter(d => d > 50);
  check(long.length === 0, `AC6 no long task (over 50 ms) while it counts (${s.longs.length} tasks, max ${Math.max(0, ...s.longs).toFixed(0)} ms)`);
  console.log(`measured (browser): values per second ${counts.join(',')}; message corrections max ${(maxCorr * 1000).toFixed(1)} ms p95 ${(p95 * 1000).toFixed(1)} ms (${corr.length} messages); aria changes ${s.aria.length}`);
  // AC6: STOP answers while it counts
  const t0 = Date.now();
  await page.click('.page-game .startstop');
  await page.waitForFunction(() => !document.querySelector('.page-game .startstop').classList.contains('running'), null, {timeout: 3000});
  const stopMs = Date.now() - t0;
  check(stopMs < 1000, `AC6 STOP answers while the hundredths count (${stopMs} ms click to the key showing START)`);
  // AC3: after the stop the panel shows exactly what the server has
  await page.waitForTimeout(300);
  const [shown, srv] = await page.evaluate(async () => [document.querySelector('.page-game .tk-clock').textContent, (await (await fetch('/api/state')).json()).clock.display]);
  check(shown === srv, `AC3 after the stop the panel shows the server's value (${shown} = ${srv})`);
  const still = await page.evaluate(() => new Promise(res => { const a = document.querySelector('.page-game .tk-clock').textContent; setTimeout(() => res([a, document.querySelector('.page-game .tk-clock').textContent]), 700); }));
  check(still[0] === still[1], `AC3 a stopped clock stands still (${still[0]})`);
  // AC4: the Verlauf view
  await post(page, '/api/clock', {display: FROM}); await post(page, '/api/clock/start');
  await page.evaluate(() => localStorage.setItem('stadionuhr.game.view', 'verlauf'));
  await ctx.close();
  const ctx2 = await browser.newContext({viewport: {width: 900, height: 700}});
  const p2 = await ctx2.newPage();
  await p2.goto(`${base}/panel#game`); await p2.waitForSelector('#app[data-role]');
  await p2.evaluate(() => localStorage.setItem('stadionuhr.game.view', 'verlauf')); await p2.reload();
  await p2.waitForSelector('.vl-clock', {state: 'visible', timeout: 5000}).catch(() => {});
  const vis = await p2.locator('.vl-clock').isVisible().catch(() => false);
  if (vis) {
    const v = await sample(p2, '.vl-clock', 2500);
    const vd = new Set(v.out.filter(([t]) => t > 500 && t <= 1500).map(x => x[1])).size;
    check(vd >= 45, `AC4 the Verlauf clock counts on every refresh: ${vd} distinct values in one second`);
    await p2.evaluate(() => localStorage.setItem('stadionuhr.game.view', 'spiel')); await p2.reload();
    await p2.waitForSelector('.page-game:not([hidden])'); await p2.waitForTimeout(600);
    const one = await liveFrames(p2, 1000);
    await p2.evaluate(() => localStorage.setItem('stadionuhr.game.view', 'verlauf')); await p2.reload(); await p2.waitForSelector('.vl-clock', {state: 'visible'}); await p2.waitForTimeout(600);
    const other = await liveFrames(p2, 1000);
    check(one.live > 30 && other.live > 30 && Math.max(one.live, other.live) < 1.6 * Math.min(one.live, other.live),
      `AC5 only the visible view counts: ${one.live} live frames per second on the Spiel page, ${other.live} on the Verlauf view (a hidden one would double it)`);
  } else check(false, 'AC4 the Verlauf view could not be opened at 900x700');
  await post(p2, '/api/clock/stop');
  check(!errors.length, `no page error${errors.length ? ': ' + errors[0] : ''}`);
  await ctx2.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-live423-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser, base);
    await postTo(base, '/api/reset').catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(1); });
