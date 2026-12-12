// #317 "Uhr wird nach Stunden Laufzeit träge": the panel must not keep the pages it removed. Each mount of the Spiel page
// (every tab switch back to it, every re-render) stayed alive through module-level lists (verlauf.js view listeners,
// testmode.js and multifield.js key lists) and each board page through its document fullscreen listeners. After hours of
// use thousands of dead pages were in memory (more for the garbage collector on every tap), and a tap on Verlauf/Zeit
// updated every one of them.
// In a real browser against `serve --mock` on a private port:
//   check (default): cycle through every tab N times; after a forced GC the DOM node and event listener counts are back at the
//     start values (AC3).
//   --measure: the long-run measurement (AC1/AC2): many cycles (default 240, about a day of tab switches), CPU throttled
//     (--throttle, default 4, roughly a Pi); prints nodes, listeners, heap and the Verlauf/Zeit tap cost (ms the click
//     handlers block the page) at the start and at the end. --hours H also runs the page's own timers for H hours of
//     simulated time on a fake clock in between; the fake clock fakes performance.now too, so the tap cost is not printed then.
//   node tests/panel_growth_317_check.mjs [--cycles N] [--measure] [--hours H] [--throttle X]
// Exit code 1 on a failure. Needs playwright (NODE_PATH). Headless only. The python of the server: $PYTHON, else "python".
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf(n); return i < 0 ? d : Number(args[i + 1]); };
const MEASURE = args.includes('--measure');
const CYCLES = opt('--cycles', MEASURE ? 240 : 4);
const HOURS = opt('--hours', 0);
const THROTTLE = opt('--throttle', MEASURE ? 4 : 1);
const ROUTES = ['start', 'game', 'sound', 'light', 'eisplan', 'mode', 'more', 'board'];

function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not start');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);

async function metrics(cdp) {
  await cdp.send('HeapProfiler.collectGarbage');
  const o = Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map(x => [x.name, x.value]));
  return {nodes: o.Nodes, listeners: o.JSEventListeners, heapMB: +(o.JSHeapUsedSize / 1e6).toFixed(2)};
}

// One tap on Verlauf and one on Zeit on the Spiel page: the time the click handlers block the page (ms; every Spiel page
// still listening is updated here) and the history fetches the tap starts.
async function tapCost(page, history) {
  await page.evaluate(() => { location.hash = '#game'; });
  await page.locator('.g-verlauf').waitFor({state: 'visible', timeout: 8000});
  await page.waitForTimeout(800);
  const before = history.n;
  const ms = await page.evaluate(() => {
    const t0 = performance.now();
    document.querySelector('.g-verlauf').click();
    const t1 = performance.now();
    document.querySelector('.vl-back').click();   // back to the clock (the Zeit side), so the next measurement starts the same
    return {verlauf: +(t1 - t0).toFixed(1), zeit: +(performance.now() - t1).toFixed(1)};
  });
  await page.waitForTimeout(1500);
  return {...ms, historyFetches: history.n - before};
}

async function run(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  const history = {n: 0};
  page.on('request', r => { if (new URL(r.url()).pathname === '/api/history') history.n++; });
  if (HOURS > 0) await page.clock.install();
  await page.goto(`${base}/#game`);
  await post(page, '/api/reset');
  await post(page, '/api/pregame/begin');      // the game itself: the Spiel page with its Verlauf key
  await page.locator('.g-verlauf').waitFor({state: 'visible', timeout: 8000});
  await page.evaluate(() => localStorage.setItem('stadionuhr.game.view', 'spiel'));
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('Performance.enable');
  if (THROTTLE > 1) await cdp.send('Emulation.setCPUThrottlingRate', {rate: THROTTLE});
  await page.waitForTimeout(1500);
  const m0 = await metrics(cdp);
  const tap0 = await tapCost(page, history);
  const m0b = await metrics(cdp);
  console.log('start', JSON.stringify({...m0, tap: tap0}));
  const simStepMs = HOURS > 0 ? HOURS * 3600000 / CYCLES : 0;
  for (let c = 1; c <= CYCLES; c++) {
    for (const r of ROUTES) { await page.evaluate(h => { location.hash = h; }, '#' + r); await page.waitForTimeout(MEASURE ? 120 : 400); }
    await page.evaluate(() => { location.hash = '#game'; });
    await page.waitForTimeout(MEASURE ? 200 : 600);
    if (simStepMs) await page.clock.runFor(simStepMs);   // the page's own timers (polls, screensaver, session) for the simulated time
    if (MEASURE && c % 40 === 0) console.log('cycle', c, JSON.stringify(await metrics(cdp)));
  }
  if (HOURS > 0) await page.clock.resume();
  await page.waitForTimeout(1500);
  const m1 = await metrics(cdp);
  const tap1 = HOURS > 0 ? 'not measured (fake clock)' : await tapCost(page, history);
  console.log('end  ', JSON.stringify({...m1, tap: tap1, cycles: CYCLES, simulatedHours: HOURS, throttle: THROTTLE}));
  // AC3: the removed pages are gone: nodes and listeners back at the start (a small slack for a toast or a lazy element)
  check(m1.nodes - m0b.nodes <= 60, `after ${CYCLES} cycles through ${ROUTES.length} tabs the DOM nodes stay bounded (${m0b.nodes} -> ${m1.nodes})`);
  check(m1.listeners - m0b.listeners <= 10, `after ${CYCLES} cycles the event listeners stay bounded (${m0b.listeners} -> ${m1.listeners})`);
  check(!errors.length, `no page errors (${errors.slice(0, 3).join(' | ')})`);
  await ctx.close();
}

const port = await freePort();
const base = `http://127.0.0.1:${port}`;
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su317-'));
const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
  {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
let serverErr = '';
srv.stderr.on('data', d => { serverErr += d; if (serverErr.length > 200000) serverErr = serverErr.slice(-100000); });
let browser;
try {
  await waitUp(base);
  browser = await loadPlaywright().chromium.launch({headless: true});
  await run(browser, base);
} catch (e) {
  failures.push(String(e && e.stack || e));
  console.error(e);
  console.error(serverErr.slice(-3000));
} finally {
  if (browser) await browser.close();
  srv.kill();
  fs.rmSync(data, {recursive: true, force: true});
}
if (failures.length) { console.error(`\n${failures.length} failure(s)`); process.exit(1); }
console.log('\nall checks passed');
