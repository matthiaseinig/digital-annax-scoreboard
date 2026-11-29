// Shutdown screen (issue #72) against `serve --mock` on a private port with fake browser timers: with the screensaver up
// and the display off, a shutdown reported in the state wakes the display, closes the saver and shows the shutdown
// screen above everything; the saver does not come back; "failed" is toasted only when the server says so (a state
// without shutdown after a reconnect is silent); the top bar keeps the button right of the clock at 960, 1024, 1180, 1280.
// Nothing is powered off: the state is injected into the panel, no shutdown request is sent.
//
//   node tests/shutdown_screen_check.mjs     Exit code 1 on a failure. Needs playwright (NODE_PATH). $PYTHON: server python.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const setShutdown = (page, v) => page.evaluate(async v => {
  const core = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  const s = await (await fetch('/api/state')).json();
  core.setState({...s, shutdown: v});
}, v);
const run = async (page, ms) => { for (let left = ms; left > 0; left -= 3000) { await page.clock.runFor(Math.min(3000, left)); await page.waitForTimeout(25); } await page.waitForTimeout(200); };
const has = (page, sel) => page.evaluate(s => !!document.querySelector(s), sel);
const toastText = page => page.evaluate(() => { const t = document.querySelector('#toast'); return t && !t.hidden ? t.textContent : ''; });

async function saverScenario(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  const display = [];
  await page.route('**/api/display', async route => {
    const on = JSON.parse(route.request().postData() || '{}').on;
    display.push(on);
    await route.fulfill({json: {supported: true, ok: true, on, method: 'mock'}});
  });
  await page.route('**/api/config', async route => {
    if (route.request().method() !== 'GET') return route.continue();
    const res = await route.fetch();
    await route.fulfill({response: res, json: {...(await res.json()), screensaver_minutes: 1, display_off_minutes: 1}});
  });
  await page.clock.install();
  await page.goto(base + '/#start');
  await page.waitForSelector('.page-start');
  await run(page, 70000);
  check(await has(page, '.saver'), 'saver is up after the idle time');
  await run(page, 70000);
  check(display[display.length - 1] === false, 'display was switched off');
  display.length = 0;
  // the shutdown is requested by another client (a real request to the mock server: the shutdown thread fails at systemctl,
  // which does not exist on the test machine, so nothing is powered off); the state then says saving, powering_off, failed
  const res = await fetch(base + '/api/system/shutdown', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({confirm: true, force: true})});
  check(res.status === 202, 'the other client\'s request is accepted');
  await run(page, 3000);
  check(display.includes(true), 'the display is woken');
  check(!(await has(page, '.saver')), 'the saver is closed');
  check(await has(page, '.shutdown-screen'), 'the shutdown screen is shown');
  const top = await page.evaluate(() => document.elementFromPoint(innerWidth / 2, innerHeight / 2)?.closest('.shutdown-screen') !== null);
  check(top, 'the shutdown screen is the topmost element');
  display.length = 0;
  await run(page, 60000);
  check(!(await has(page, '.saver')) && !display.includes(false), 'the saver does not come back and the display stays on');
  for (let i = 0; i < 60 && await has(page, '.shutdown-screen'); i++) await page.waitForTimeout(100);   // the 3 s delay, then systemctl is missing
  check(!(await has(page, '.shutdown-screen')) && /nicht geklappt/.test(await toastText(page)), 'power-off failed (state "failed"): screen gone and toasted');
  await ctx.close();
}

async function firstStateScenario(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  await page.goto(base + '/#start');
  await page.waitForSelector('.page-start');
  // a reconnect to a restarted server while the screen is up: the first state has no shutdown. Silent, never "failed".
  const shown = await page.evaluate(async () => {
    const core = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
    const s = await (await fetch('/api/state')).json();
    core.setState({...s, shutdown: 'powering_off'});
    return !!document.querySelector('.shutdown-screen');
  });
  check(shown, 'powering_off in the state shows the screen');
  await setShutdown(page, null);
  check(!(await has(page, '.shutdown-screen')) && (await toastText(page)) === '', 'reconnect: state without shutdown removes the screen, no toast');
  await page.waitForTimeout(1500);
  check(!(await has(page, '.shutdown-screen')) && (await toastText(page)) === '', 'first state after a (re)load: no screen, no toast');
  await ctx.close();
}

async function headerScenario(browser, base, withGame) {
  for (const w of [800, 960, 1024, 1180, 1280]) {
    const ctx = await browser.newContext({viewport: {width: w, height: w === 800 ? 480 : 800}});
    const page = await ctx.newPage();
    await page.goto(base + '/#start');
    await page.waitForSelector('.page-head .shutdown-btn:not([hidden]), #tabbar .shutdown-btn:not([hidden])', {state: 'attached'});
    await page.waitForTimeout(400);
    const r = await page.evaluate(() => {
      const shown = e => e.getClientRects().length > 0;
      const bar = document.querySelector('#tabbar .shutdown-btn'), head = document.querySelector('.page-head .shutdown-btn');
      const b = bar.getBoundingClientRect(), c = document.querySelector('#st-clock').getBoundingClientRect();
      return {gap: b.left - c.right, right: b.right, w: innerWidth, barShown: shown(bar), headShown: shown(head)};
    });
    // up to 900 px the bar has no room for it: the Start header carries it (panel.css); wider, it is in the bar right of the clock
    const ok = w <= 900 ? r.headShown && !r.barShown : r.barShown && !r.headShown && r.gap >= 0 && r.right <= r.w;
    check(ok, `button in the ${w <= 900 ? 'Start header' : 'top bar, right of the clock'} at ${w} px${withGame ? ' with a game on the board' : ''} (gap ${Math.round(r.gap)})`);
    await ctx.close();
  }
}

let srv, browser;
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'shutscreen-'));
try {
  const port = await freePort();
  srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/session')).ok) break; } catch { /* starting */ } await new Promise(r => setTimeout(r, 300)); }
  browser = await loadPlaywright().chromium.launch();
  await saverScenario(browser, base);
  await firstStateScenario(browser, base);
  await headerScenario(browser, base, false);
  await fetch(base + '/api/clock/start', {method: 'POST'}); await fetch(base + '/api/clock/stop', {method: 'POST'});   // a game on the board: back and light switch show
  await headerScenario(browser, base, true);
} finally {
  if (browser) await browser.close();
  if (srv) srv.kill('SIGTERM');
  fs.rmSync(data, {recursive: true, force: true});
}
console.log(failures.length ? `${failures.length} FAILED` : 'all ok');
process.exit(failures.length ? 1 : 0);
