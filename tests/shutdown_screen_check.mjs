// Shutdown screen (issue #72) against `serve --mock` on a private port with fake browser timers: with the screensaver up
// and the display off, a shutdown reported in the state wakes the display, closes the saver and shows the shutdown
// screen above everything; the saver does not come back; "failed" is toasted only when the server says so (a state
// without shutdown after a reconnect is silent); the top bar keeps the button right of the clock at 960, 1024, 1180, 1280.
// The dialog (#163): "Neu starten" beside "Herunterfahren", each with its own hold; letting go early or cancelling sends nothing; with a
// game on the board both wait for the switch; every open panel says restart or shutdown, whichever it is, also when it failed.
// Nothing is powered off or restarted: a stub named systemctl, first on the server's PATH, writes down its arguments and fails.
//
//   node tests/shutdown_screen_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). $PYTHON: server python.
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
const SHOTS = process.argv.includes('--shots') ? process.argv[process.argv.indexOf('--shots') + 1] : null;
if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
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
  // the shutdown is requested by another client (a real request to the mock server: the shutdown thread fails at the systemctl stub,
  // so nothing is powered off); the state then says saving, powering_off, failed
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

/** The dialog and both actions at one size, with a second panel (a paired viewer's phone) that must say the same. */
async function dialogScenario(browser, base, w, h, systemctl) {
  const tag = `${w}x${h} dialog: `;
  const post = (u, b = {}) => fetch(base + u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)});
  await post('/api/reset');
  const ctx = await browser.newContext({viewport: {width: w, height: h}, locale: 'de-DE', colorScheme: 'dark'});
  const page = await ctx.newPage(), other = await ctx.newPage();
  const sent = [];
  page.on('request', r => { if (r.method() === 'POST' && r.url().includes('/api/system/')) sent.push(new URL(r.url()).pathname); });
  await other.goto(base + '/panel#board');
  await page.goto(base + '/panel#start');
  const btn = page.locator(w <= 900 ? '.page-head .shutdown-btn' : '#tabbar .shutdown-btn'), dlg = page.locator('.dialog-shutdown');
  const hold = name => dlg.locator('.hold-btn', {hasText: name});
  const press = async (name, ms) => { const b = await hold(name).boundingBox(); await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2); await page.mouse.down(); await page.waitForTimeout(ms); };
  await btn.click();
  await hold('Herunterfahren').waitFor();
  const texts = await dlg.locator('.hold-btn').allInnerTexts();
  check(texts.length === 2 && /^Neu starten/.test(texts[0]) && /^Herunterfahren/.test(texts[1]) && texts.every(x => /Gedrückt halten/.test(x)), tag + `both actions, each with a hold (${JSON.stringify(texts)})`);
  const fit = () => dlg.evaluate(e => { const b = e.querySelector('.dialog-body'), r = e.getBoundingClientRect(), k = [...e.querySelectorAll('.hold-btn')].map(x => x.getBoundingClientRect());
    return {scroll: b.scrollHeight - b.clientHeight, inside: r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth, beside: Math.abs(k[0].top - k[1].top) <= 1, gap: k[1].left - k[0].right, min: Math.min(...k.map(x => x.height)),
      cut: [...e.querySelectorAll('.hold-btn')].some(x => x.scrollWidth > x.clientWidth + 1 || x.scrollHeight > x.clientHeight + 1)}; });
  let f = await fit();
  check(f.scroll <= 1 && f.inside && f.beside && f.gap >= 8 && f.min >= 70 && !f.cut, tag + `beside each other, whole, at least 70 px high (${JSON.stringify(f)})`);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `shutdown-dialog-${w}x${h}.png`)});
  for (const name of ['Neu starten', 'Herunterfahren']) {
    await press(name, 700);
    if (SHOTS) await page.screenshot({path: path.join(SHOTS, `holding-${name === 'Neu starten' ? 'restart' : 'shutdown'}-${w}x${h}.png`)});
    check(/Weiter halten/.test(await hold(name).innerText()) && !/Weiter halten/.test(await hold(name === 'Neu starten' ? 'Herunterfahren' : 'Neu starten').innerText()), tag + `${name}: only the held button says so`);
    await page.mouse.up();
  }
  await page.waitForTimeout(1200);
  await dlg.locator('.btn', {hasText: 'Abbrechen'}).click();
  check(sent.length === 0 && await dlg.count() === 0, tag + 'let go early and cancelled: nothing is sent');

  // a game on the board: both wait for the switch
  await post('/api/clock/start'); await post('/api/clock/stop');
  await page.waitForTimeout(300);
  await btn.click();
  check(await hold('Neu starten').isDisabled() && await hold('Herunterfahren').isDisabled(), tag + 'with a game on the board both are off until the switch');
  await dlg.locator('.switch-row').click();
  check(await hold('Neu starten').isEnabled() && await hold('Herunterfahren').isEnabled(), tag + 'the switch enables both');
  f = await fit();
  check(f.scroll <= 1 && f.inside, tag + `whole with the warning and the switch (${JSON.stringify(f)})`);
  await page.waitForTimeout(300);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `shutdown-dialog-game-${w}x${h}.png`)});

  for (const a of [{name: 'Neu starten', path: '/api/system/restart', verb: 'reboot', says: /Wird neu gestartet/, not: /heruntergefahren/, failed: /Neustart hat nicht geklappt/},
    {name: 'Herunterfahren', path: '/api/system/shutdown', verb: 'poweroff', says: /Wird heruntergefahren/, not: /neu gestartet/, failed: /Herunterfahren hat nicht geklappt/}]) {
    if (!await dlg.count()) { await btn.click(); await dlg.locator('.switch-row').click(); }
    sent.length = 0; systemctl.clear();
    await press(a.name, 1700); await page.mouse.up();
    for (const [who, p] of [['this panel', page], ['the other panel', other]]) {
      await p.waitForSelector('.shutdown-screen', {timeout: 3000});
      const text = await p.locator('.shutdown-screen').innerText();
      check(a.says.test(text) && !a.not.test(text), tag + `${a.name}: ${who} says ${JSON.stringify(text)}`);
    }
    if (SHOTS) await page.screenshot({path: path.join(SHOTS, `screen-${a.verb}-${w}x${h}.png`)});
    check(sent.join() === a.path, tag + `${a.name}: one request to ${a.path} (${sent.join()})`);
    await page.waitForSelector('.shutdown-screen', {state: 'detached', timeout: 10000});
    check(a.failed.test(await toastText(page)), tag + `${a.name}: the failure says which (${await toastText(page)})`);
    await page.waitForFunction(() => document.querySelector('#toast').hidden);      // it lies over the dialog's place at 800x480
    const power = systemctl.calls().filter(c => /^(poweroff|reboot|halt)/.test(c));
    check(power.join() === a.verb, tag + `${a.name}: the server ran systemctl ${a.verb} and no other (${power.join()})`);
  }
  await ctx.close();
  await post('/api/reset');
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
const stub = path.join(data, 'bin'), log = path.join(data, 'systemctl.log');
fs.mkdirSync(stub);
fs.writeFileSync(path.join(stub, 'systemctl'), `#!/bin/sh\necho "$@" >> "${log}"\nexit 1\n`, {mode: 0o755});
const systemctl = {calls: () => (fs.existsSync(log) ? fs.readFileSync(log, 'utf8').split('\n').filter(Boolean) : []), clear: () => fs.rmSync(log, {force: true})};
try {
  const port = await freePort();
  srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, PATH: stub + path.delimiter + process.env.PATH}, stdio: 'ignore'});
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/session')).ok) break; } catch { /* starting */ } await new Promise(r => setTimeout(r, 300)); }
  browser = await loadPlaywright().chromium.launch();
  await saverScenario(browser, base);
  await firstStateScenario(browser, base);
  await dialogScenario(browser, base, 1280, 800, systemctl);
  await dialogScenario(browser, base, 800, 480, systemctl);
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
