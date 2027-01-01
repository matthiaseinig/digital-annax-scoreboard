// Follow-ups of #564: #575 the Spielvorbereitung bar goes on every device after a discard elsewhere, #577 a reload with the
// Eismeister pair dialog open locks the admin area again, #580 an unlock made on purpose since the code's PIN is never locked,
// #588 the admin area opened for a code is locked by any tab once the code's tab is gone.
//   node tests/pregame_575_check.mjs     Real headless browser against the mock server (pregame_564_serve.py) on a private port.
// Exit code 1 on a failure. Needs playwright (NODE_PATH) and PYTHON.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {post} from './guard_answer.mjs';

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..');
const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const SHOTS = opt('--shots');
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
const until = async (fn, ms = 6000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

let srv = null, data = null, base = '', phoneBase = '', port = 0;
async function start() {
  srv = spawn(process.env.PYTHON || 'python', [path.join(HERE, 'pregame_564_serve.py'), String(port), data], {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  srv.stderr.resume();
  await waitUp(base);
}
async function stop() {
  if (!srv) return;
  const p = srv; srv = null;
  if (p.exitCode !== null) return;
  await new Promise(r => { const t = setTimeout(() => p.kill('SIGKILL'), 3000); p.once('exit', () => { clearTimeout(t); r(); }); p.kill('SIGTERM'); });
}

const visible = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); return !!e && e.getClientRects().length > 0; }, sel);
const state = page => page.evaluate(() => fetch('/api/state').then(r => r.json()));
const hobbyTile = async page => {       // picked on the Start page, as the operator does: the bar knows it then
  await page.evaluate(() => { location.hash = '#start'; });
  await page.locator('.page-start button', {hasText: /^Hobby/}).first().click();
  await page.waitForSelector('.page-pregame:not([hidden])');
};

const role = page => page.evaluate(() => fetch('/api/session').then(r => r.json()).then(s => s.role));
const becomes = (page, want) => until(async () => await role(page) === want);
const settled = async page => { await page.waitForTimeout(800); return role(page); };
const enterPin = async page => {
  for (const d of '0000') await page.locator('#dialog-root button', {hasText: new RegExp(`^${d}$`)}).click();
  await page.locator('#dialog-root button', {hasText: /^(Entsperren|Unlock)$/}).click();
};
const cardCode = async page => {       // the phone code of the hobby pregame, the PIN entered for it only
  await hobbyTile(page);
  await until(() => visible(page, '.pg-phone-key'));
  await page.click('.pg-phone-key');
  await enterPin(page);
  return until(() => visible(page, '.pg-phone-qr svg'));
};
const dialogCode = async (page, pin) => {       // "Gerät koppeln" > Eismeister
  await page.evaluate(() => { location.hash = '#eismeister'; });
  await page.click('.device-pair-btn');
  await page.click('.pair-eismeister');
  if (pin) await enterPin(page);
  await page.waitForSelector('.dialog-trainer-pair .tpair-qr svg');
};
// lock, then unlock on purpose: a session the panel did not open for a code
const unlockOnPurpose = async page => { await post(page, '/api/admin/lock'); await post(page, '/api/admin/unlock', {pin: '0000'}); };

async function panel(browser, hash = '#start') {
  const ctx = await browser.newContext({viewport: {width: 800, height: 480}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  page.on('pageerror', e => failures.push(String(e)));
  await page.goto(`${base}/panel${hash}`); await page.waitForSelector('#app[data-role]');
  return {ctx, page};
}

async function run(browser) {
  // #575 AC1/AC2: two devices prepared the same game
  const a = await panel(browser), b = await panel(browser);
  await hobbyTile(a.page); await hobbyTile(b.page);
  for (const p of [a.page, b.page]) await p.evaluate(() => { location.hash = '#start'; });
  check(await until(async () => await visible(a.page, '.resume-discard-pre') && await visible(b.page, '.resume-discard-pre')), '#575 AC2: both devices show the Spielvorbereitung bar');
  await a.page.click('.resume-discard-pre');
  await a.page.click('#dialog-root .dialog-actions .btn-danger');
  check(await until(async () => !(await visible(b.page, '.resume-running'))), '#575 AC1: the discard elsewhere takes the bar off the second device, without a reload');
  await hobbyTile(b.page);
  await b.page.evaluate(() => { location.hash = '#start'; });
  check(await until(() => visible(b.page, '.resume-discard-pre')), '#575 AC1: the next preparation on that device has its bar again');
  await b.page.reload(); await b.page.waitForSelector('#app[data-role]');
  check(await until(() => visible(b.page, '.resume-discard-pre')), '#575 AC1: and keeps it over a reload');
  await a.ctx.close(); await b.ctx.close();

  // #577 AC1
  let {ctx, page} = await panel(browser, '#eismeister');
  await post(page, '/api/reset');
  await dialogCode(page, true);
  check(await role(page) === 'admin', '#577: admin while the code is shown');
  await page.reload(); await page.waitForSelector('#app[data-role]');
  check(await becomes(page, 'operator'), '#577 AC1: a reload with the pair dialog open locks the admin area again');
  await post(page, '/api/admin/unlock', {pin: '0000'});
  await page.reload(); await page.waitForSelector('#app[data-role="admin"]');
  await dialogCode(page, false);
  await page.reload(); await page.waitForSelector('#app[data-role]');
  check(await settled(page) === 'admin', '#577 AC1: an admin unlocked before the dialog stays admin over the reload');
  await ctx.close();

  // #580 AC1/AC2: another URL in the same tab, lock and unlock there, back to the panel
  for (const [name, show] of [['pregame card', cardCode], ['pair dialog', p => dialogCode(p, true)]]) {
    ({ctx, page} = await panel(browser));
    await show(page);
    await page.goto(`${base}/api/session`);
    await unlockOnPurpose(page);
    await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
    check(await settled(page) === 'admin', `#580 AC1 ${name}: an unlock made on purpose elsewhere stays on return to /panel`);
    await post(page, '/api/admin/lock');
    await ctx.close();
  }
  // the same from another tab while the code is still shown: closing the code must not lock that session
  for (const [name, show, close] of [
    ['pregame card', cardCode, p => p.evaluate(() => { location.hash = '#start'; })],
    ['pair dialog', p => dialogCode(p, true), p => p.click('.dialog-trainer-pair .dialog-x')],
  ]) {
    ({ctx, page} = await panel(browser));
    await show(page);
    const other = await ctx.newPage();
    await other.goto(`${base}/api/session`);
    await unlockOnPurpose(other);
    await close(page);
    check(await settled(page) === 'admin', `#580 AC1 ${name}: closing the code leaves the other tab's unlock`);
    await post(page, '/api/admin/lock');
    await ctx.close();
  }
  // two tabs, each with a code of its own: the second tab's PIN replaced the session, closing that tab locks nothing
  for (const [name, leave] of [
    ['leaving the page', p => p.evaluate(() => { location.hash = '#start'; })],
    ['a reload', p => p.reload()],
  ]) {
    ({ctx, page} = await panel(browser));
    const other = await ctx.newPage();
    await other.goto(`${base}/panel#start`); await other.waitForSelector('#app[data-role="operator"]');
    await cardCode(page);
    await cardCode(other);
    await other.close();
    check(await role(page) === 'admin', `#580 two tabs, ${name}: the second tab's session is still open`);
    await leave(page);
    check(await becomes(page, 'operator'), `#580 two tabs, ${name}: a session another tab opened only for a code is locked`);
    await post(page, '/api/admin/lock');
    await ctx.close();
  }
  // an unlock made between the panel's look at the session and its lock stays
  ({ctx, page} = await panel(browser));
  await cardCode(page);
  const third = await ctx.newPage();
  await third.goto(`${base}/api/session`);
  let raced = false;
  await page.route('**/api/admin/lock', async route => { await unlockOnPurpose(third); raced = true; await route.continue(); });
  await page.evaluate(() => { location.hash = '#start'; });
  check(await until(() => raced) && await settled(third) === 'admin', '#580 race: an unlock made just before the lock stays');
  await post(third, '/api/admin/lock');
  await ctx.close();
  // a lock that does not reach the clock is tried again
  ({ctx, page} = await panel(browser));
  await cardCode(page);
  let lost = 0;
  await page.route('**/api/admin/lock', route => { lost++; return route.abort(); });
  await page.evaluate(() => { location.hash = '#start'; });
  check(await until(() => lost > 0) && await settled(page) === 'admin', '#580 lost lock: the request did not arrive');
  await page.unroute('**/api/admin/lock');
  await page.reload(); await page.waitForSelector('#app[data-role]');
  check(await becomes(page, 'operator'), '#580 lost lock: the next start of the panel locks');
  await ctx.close();
  await run588(browser);
  check(failures.every(f => !f.includes('Error')), 'no page errors');
}

// the 30 s session poll of the panel, run every 300 ms
const fastPoll = page => page.addInitScript(() => {
  const real = window.setInterval;
  window.setInterval = (fn, ms, ...a) => real.call(window, fn, ms === 30000 ? 300 : ms, ...a);
});
const booted = page => page.waitForSelector('#app[data-role]:not([data-role="loading"])');
const open = async (page, hash = '#start') => { await page.goto(`${base}/panel${hash}`); await booted(page); };
const loseLocks = async page => {
  const lost = {n: 0};
  await page.route('**/api/admin/lock', route => { lost.n++; return route.abort(); });
  return lost;
};

async function run588(browser) {
  // AC1, a load: the code's tab is closed, the next tab that loads the panel locks
  let {ctx, page} = await panel(browser);
  await post(page, '/api/admin/lock');
  let next = await ctx.newPage();
  await next.goto(`${base}/api/session`);
  await cardCode(page);
  await page.close();
  check(await role(next) === 'admin', '#588 AC1 load: the session outlives the code\'s tab');
  await open(next);
  check(await becomes(next, 'operator'), '#588 AC1 load: a tab that loads the panel locks it');
  await ctx.close();
  // AC1, a poll: a tab that was open all along
  ({ctx, page} = await panel(browser));
  next = await ctx.newPage();
  await fastPoll(next);
  await loseLocks(next);        // it leaves the code alone while the code's tab is still there
  await open(next);
  await dialogCode(page, true);
  await page.close();
  check(await settled(next) === 'admin', '#588 AC1 poll: the session outlives the code\'s tab');
  await next.unroute('**/api/admin/lock');
  check(await becomes(next, 'operator') && await until(async () => await next.getAttribute('#app', 'data-role') === 'operator'),
    '#588 AC1 poll: the next poll locks it and the tab shows it');
  await ctx.close();
  // AC1: a deliberate unlock since is not on the list
  ({ctx, page} = await panel(browser));
  next = await ctx.newPage();
  await next.goto(`${base}/api/session`);
  await cardCode(page);
  await page.close();
  await unlockOnPurpose(next);
  await fastPoll(next);
  await open(next);
  check(await settled(next) === 'admin', '#588 AC1: an unlock made on purpose since stays, over load and polls');
  await post(next, '/api/admin/lock');
  await ctx.close();
  // AC1: the poll of the tab that shows the code leaves it
  for (const [name, show, qr] of [['pregame card', cardCode, '.pg-phone-qr svg'], ['pair dialog', p => dialogCode(p, true), '.dialog-trainer-pair .tpair-qr svg']]) {
    ({ctx, page} = await panel(browser));
    await fastPoll(page);
    await page.reload(); await booted(page);      // the init script runs on a load only
    await show(page);
    check(await settled(page) === 'admin' && await visible(page, qr), `#588 AC1 ${name}: the own poll leaves a code that is shown`);
    await post(page, '/api/admin/lock');
    await ctx.close();
  }
  // AC1: a second tab leaves a code that the first still shows, beyond the life of one heartbeat
  for (const [name, show, qr] of [['pregame card', cardCode, '.pg-phone-qr svg'], ['pair dialog', p => dialogCode(p, true), '.dialog-trainer-pair .tpair-qr svg']]) {
    ({ctx, page} = await panel(browser));
    await show(page);
    const second = await ctx.newPage();
    await fastPoll(second);
    await open(second);
    await page.waitForTimeout(17000);
    check(await role(second) === 'admin' && await visible(page, qr), `#588 AC1 ${name}: a second tab leaves the code the first still shows`);
    await post(second, '/api/admin/lock');
    await ctx.close();
  }
  // AC1: a tab lost without a goodbye (crash, discarded): its heartbeat stops, a later poll locks
  ({ctx, page} = await panel(browser));
  await page.addInitScript(() => window.addEventListener('pagehide', e => e.stopImmediatePropagation(), true));
  await page.reload(); await booted(page);
  next = await ctx.newPage();
  await fastPoll(next);
  await open(next);
  await cardCode(page);
  await page.close();
  check(await settled(next) === 'admin', '#588 AC1 lost tab: its last heartbeat still counts');
  check(await until(async () => await role(next) === 'operator', 25000), '#588 AC1 lost tab: the heartbeat stops, a later poll locks');
  await ctx.close();
  // a code opened in this page while the lock of the one before is under way stays
  ({ctx, page} = await panel(browser));
  await cardCode(page);
  await page.evaluate(() => {      // the next look at the session (the closing code's) waits for window.__release()
    const real = window.fetch;
    window.fetch = (url, o) => {
      if (window.__release || !String(url).includes('/api/session')) return real(url, o);
      return new Promise(res => { window.__release = () => res(real(url, o)); });
    };
    location.hash = '#start';
  });
  await page.waitForFunction(() => window.__release);
  next = await ctx.newPage();
  await next.goto(`${base}/api/session`);
  await post(next, '/api/admin/lock');
  await page.evaluate(async () => {
    const core = performance.getEntriesByType('resource').find(e => new URL(e.name).pathname.endsWith('/core.js')).name;
    await (await import(core)).refreshSession();
  });
  await dialogCode(page, true);
  await page.evaluate(() => window.__release());
  check(await settled(next) === 'admin' && await visible(page, '.dialog-trainer-pair .tpair-qr svg'), '#588 AC1 a newer code of this page is not locked by the closing one');
  await ctx.close();
  // AC1: a lock lost as the code closed is made up by the poll, without a reload
  ({ctx, page} = await panel(browser));
  await fastPoll(page);
  await page.reload(); await booted(page);
  await cardCode(page);
  let lost = await loseLocks(page);
  await page.evaluate(() => { location.hash = '#start'; });
  check(await until(() => lost.n > 0) && await role(page) === 'admin', '#588 AC1 lost close: the request did not arrive');
  await page.unroute('**/api/admin/lock');
  check(await becomes(page, 'operator'), '#588 AC1 lost close: the next poll locks');
  await ctx.close();
  // AC2, the boot retry: the tab's own flag stays until a lock got through (the shared list is taken away, so only the flag says it)
  ({ctx, page} = await panel(browser));
  await cardCode(page);
  lost = await loseLocks(page);
  await page.reload(); await booted(page);
  check(lost.n > 0 && await role(page) === 'admin', '#588 AC2 boot retry: the lock at the start did not arrive');
  await page.evaluate(() => localStorage.removeItem('stadionuhr.panel.codeSessions'));
  await page.unroute('**/api/admin/lock');
  await page.reload(); await booted(page);
  check(await becomes(page, 'operator'), '#588 AC2 boot retry: the next start locks');
  await ctx.close();
}

async function main() {
  port = await freePort();
  base = `http://127.0.0.1:${port}`;
  phoneBase = `http://[::1]:${port}`;
  data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-pg575-data-'));
  let browser;
  try {
    await start();
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser);
  } finally {
    if (browser) await browser.close();
    await stop();
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(async e => { console.error(e); await stop(); process.exit(2); });
