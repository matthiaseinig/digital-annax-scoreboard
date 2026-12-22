// Display off after the screensaver (panel side), against `serve --mock` on a private port with fake browser timers:
// the display call is stubbed, so no real display is touched. Checks: switched on at load, off exactly once after N
// minutes in the saver, the saver stays when the call fails or is unsupported, the waking touch switches on first and
// presses nothing underneath, a state change wakes it too, and the saver stays while an on call fails or an off call is still running.
//
//   node tests/display_off_check.mjs        Exit code 1 on a failure. Needs playwright (NODE_PATH). $PYTHON: server python.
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

async function scenario(browser, base, name, reply, fn) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  const calls = [];
  // the state stream passes through; page.__push(change) adds keys to every state from then on (a state of the server as it would send it)
  let toPage = null, last = null, extra = {};
  const withExtra = st => ({...st, ...extra});
  await page.routeWebSocket(u => new URL(u).pathname === '/ws', ws => {
    const server = ws.connectToServer();
    toPage = ws;
    server.onMessage(m => {
      let o = null;
      try { o = JSON.parse(m); } catch { /* not ours */ }
      if (o?.type !== 'state') return ws.send(m);
      last = o.state;
      ws.send(JSON.stringify({...o, state: withExtra(o.state)}));
    });
    ws.onMessage(m => server.send(m));
  });
  page.__push = change => { extra = {...extra, ...change}; if (toPage && last) toPage.send(JSON.stringify({type: 'state', state: withExtra(last)})); };
  await page.route('**/api/display', async route => {
    const on = JSON.parse(route.request().postData() || '{}').on;
    calls.push(on);
    const {delay, ...res} = reply(on, calls.length);   // calls.length: 1 = the call at load
    if (delay) await new Promise(r => setTimeout(r, delay));
    await route.fulfill(res);
  });
  // saver after 1 minute, display off 2 minutes later
  await page.route('**/api/config', async route => {
    if (route.request().method() !== 'GET') return route.continue();
    const res = await route.fetch();
    await route.fulfill({response: res, json: {...(await res.json()), screensaver_minutes: 1, display_off_minutes: 2}});
  });
  await page.clock.install();
  const cfgSeen = page.waitForResponse(r => r.url().endsWith('/api/config') && r.request().method() === 'GET');
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  await cfgSeen;
  await page.waitForTimeout(500);   // real time: the panel applies the answer before the fake timers run
  await page.evaluate(() => {
    window.__clicks = 0;
    document.addEventListener('click', () => { window.__clicks++; });   // bubbling: a swallowed click never gets here
  });
  page.on('console', m => process.env.VERBOSE && console.log('console:', m.text()));
  page.on('pageerror', e => console.log('pageerror:', e.message));
  console.log('--', name);
  try { await fn(page, calls); } finally { await ctx.close(); }
}

const ok = on => ({json: {supported: true, ok: true, on, method: 'wlopm'}});
// fake time in steps (shorter than the 4 s abort timer of a display call), with a little real time in between so the stubbed fetches can finish
const run = async (page, ms) => {
  for (let left = ms; left > 0; left -= 3000) { await page.clock.runFor(Math.min(3000, left)); await page.waitForTimeout(25); }   // < 4 s: the call's own abort timer
  await page.waitForTimeout(300);
};
const saver = page => page.locator('.saver').count();

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-display-data-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/session')).ok) break; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
    browser = await chromium.launch({args: ['--no-sandbox']});

    await scenario(browser, base, 'off after N minutes, touch wakes', ok, async (page, calls) => {
      check(calls.length === 1 && calls[0] === true, 'display switched on at load: ' + JSON.stringify(calls));
      await run(page, 70000);
      check(await saver(page) === 1, 'saver visible after 1 minute');
      await run(page, 100000);
      check(calls.length === 1, 'no off call before N minutes in the saver: ' + JSON.stringify(calls));
      await run(page, 40000);
      check(JSON.stringify(calls) === '[true,false]', 'one off call after 2 minutes in the saver: ' + JSON.stringify(calls));
      await run(page, 300000);
      check(calls.length === 2, 'off is not repeated: ' + JSON.stringify(calls));
      check(await saver(page) === 1, 'saver stays while the display is off');
      await page.mouse.click(640, 400);
      await run(page, 500);
      check(JSON.stringify(calls) === '[true,false,true]', 'waking touch calls on: ' + JSON.stringify(calls));
      check(await saver(page) === 0, 'saver gone after the waking touch');
      check(await page.evaluate(() => window.__clicks) === 0, 'waking touch pressed nothing underneath');
    });

    await scenario(browser, base, 'off call fails: the saver just stays', on => (on ? ok(on) : {status: 502, json: {detail: 'display_failed'}}), async (page, calls) => {
      await run(page, 70000 + 130000);
      check(calls.filter(c => c === false).length === 1 && await saver(page) === 1, 'one failed off call, saver stays: ' + JSON.stringify(calls));
      await page.mouse.click(640, 400);
      await run(page, 500);
      check(await saver(page) === 0 && !calls.slice(1).includes(true), 'wake without an on call (display was never off)');
    });

    // the on call fails: the saver and its input swallow stay up, a retry brings the display back
    await scenario(browser, base, 'on call fails: saver stays, retried', (on, n) => (on && (n === 3 || n === 4)
      ? {status: 502, json: {detail: 'display_failed'}} : ok(on)), async (page, calls) => {
      await run(page, 70000 + 130000);
      check(JSON.stringify(calls) === '[true,false]' && await saver(page) === 1, 'display off');
      await page.mouse.click(640, 400);
      await page.waitForTimeout(400);
      check(JSON.stringify(calls) === '[true,false,true]' && await saver(page) === 1, 'on failed: the saver stays: ' + JSON.stringify(calls));
      await page.mouse.click(640, 400);                 // a button under the dark screen must not be pressed
      await page.waitForTimeout(400);
      check(await page.evaluate(() => window.__clicks) === 0 && await saver(page) === 1, 'second touch pressed nothing, saver still up');
      await run(page, 6000);
      check(calls[calls.length - 1] === true && calls.length >= 5 && await saver(page) === 0, 'retry worked, saver gone: ' + JSON.stringify(calls));
      check(await page.evaluate(() => window.__clicks) === 0, 'nothing was pressed');
    });

    await scenario(browser, base, 'on call at load fails: saver up until it worked', (on, n) => (n <= 2
      ? {status: 502, json: {detail: 'display_failed'}} : ok(on)), async (page, calls) => {
      check(await saver(page) === 1, 'saver up while the display may be off: ' + JSON.stringify(calls));
      await run(page, 6000);
      check(calls.length >= 2 && calls[1] === true && await saver(page) === 0, 'retried, saver gone: ' + JSON.stringify(calls));
    });

    await scenario(browser, base, 'touch during the off call: switched on after it', on => (on ? ok(on) : {...ok(on), delay: 1500}), async (page, calls) => {
      await run(page, 70000 + 100000);
      for (let i = 0; i < 40 && !calls.includes(false); i++) { await page.clock.runFor(1000); await page.waitForTimeout(25); }   // stop right at the off call (its abort timer runs on fake time)
      check(JSON.stringify(calls) === '[true,false]' && await saver(page) === 1, 'off call in flight');
      await page.mouse.click(640, 400);
      await page.waitForTimeout(2200);
      await page.clock.runFor(100);
      await page.waitForTimeout(300);
      check(JSON.stringify(calls) === '[true,false,true]' && await saver(page) === 0, 'on after the pending off, saver gone: ' + JSON.stringify(calls));
      check(await page.evaluate(() => window.__clicks) === 0, 'nothing was pressed');
    });

    await scenario(browser, base, 'unsupported: asked once, not again', on => ({json: {supported: false, ok: false, on, method: null}}), async (page, calls) => {
      await run(page, 70000 + 130000 + 300000);
      check(calls.filter(c => c === false).length === 1 && await saver(page) === 1, 'unsupported: one off call only: ' + JSON.stringify(calls));
    });

    // #394 (staging test 2026-12-22): a call of the tournament console ("HockeyOnline: U13, Spiel 3 laden?", state.cup_call) wakes the
    // panel and the display, and the saver stays away while the call waits, so the question is never hidden behind it
    const CALL = {id: 'c394wake', slot: 'u13-g3', division: 'u13', division_name: 'U13', nos: [3], label: 'Spiel 3', games: [],
      teams: {home: {name: 'ESV Türkheim'}, away: {name: 'EV Pfronten'}}, pick: null, time_only: false};
    await scenario(browser, base, 'a call of the tournament console wakes the display and keeps the saver away', ok, async (page, calls) => {
      await run(page, 70000 + 130000);
      check(calls.includes(false) && await saver(page) === 1, 'display off');
      page.__push({cup_call: CALL});
      await page.waitForTimeout(500);
      await run(page, 2000);
      check(calls[calls.length - 1] === true && await saver(page) === 0, 'the call switched on and hid the saver: ' + JSON.stringify(calls));
      check(await page.locator('.cup-call:not([hidden])').count() === 1, 'the question shows');
      await run(page, 5 * 60000);
      check(await saver(page) === 0 && calls[calls.length - 1] === true, 'no saver while the call waits (5 minutes): ' + JSON.stringify(calls));
      page.__push({cup_call: undefined});
      await page.waitForTimeout(300);
      await run(page, 70000);
      check(await saver(page) === 1, 'once the call is gone the saver comes back after its minute');
    });

    await scenario(browser, base, 'a game change wakes the display too', ok, async (page, calls) => {
      await run(page, 70000 + 130000);
      check(calls.includes(false) && await saver(page) === 1, 'display off');
      await page.evaluate(() => fetch('/api/clock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({seconds: 777})}));
      await page.waitForTimeout(500);
      await run(page, 2000);
      check(calls[calls.length - 1] === true && await saver(page) === 0, 'game change switched on and hid the saver: ' + JSON.stringify(calls));
    });
  } finally {
    if (browser) await browser.close();
    // stop the server (and its sound process) first, so nothing writes into the folder while it is deleted
    await new Promise(res => { if (srv.exitCode !== null) return res(); srv.once('exit', res); srv.kill('SIGTERM'); setTimeout(() => { srv.kill('SIGKILL'); res(); }, 8000); });
    fs.rmSync(data, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
  }
  if (failures.length) { console.error(failures.length + ' failure(s)'); process.exit(1); }
  console.log('PASS');
}
main().catch(e => { console.error(e); process.exit(1); });
