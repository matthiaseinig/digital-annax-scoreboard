// Issue #607 (Celtics Cup 2026, owner 2026-12-27): the panel part, AC6. The switch "Turnier mit HockeyOnline verbinden" on the cup day page
// at 800x480: there, whole in the window, a touch target, off by default, a tap turns it on at the server (POST /api/cup/connect-all), a
// reload shows it on, a second tap asks first ("Abbrechen" keeps it on, "Ausschalten" turns it off). (The server side, AC1 to AC5, is tests/test_cup_all_607.py.)
//   node tests/cup_all_607_check.mjs [--shots DIR]     Real headless browser against `serve --mock` on a private port. Exit code 1 on a
// failure. Needs playwright (NODE_PATH) and the venv's python (PYTHON).
//
// NO REQUEST MAY REACH THE NETWORK: the server's cup transport is replaced by one that is always offline, POST /api/cup/refresh is answered
// in the browser with the server's GET /api/cup, and the device is not enrolled, so no offer leaves the clock.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {postIn} from './guard_answer.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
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
async function privatePort() {
  for (;;) { const p = await freePort(); if (![8080, 8091].includes(p)) return p; }      // never the ports of a running clock
}
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
  throw new Error('server did not start');
}
const until = async (fn, ms = 6000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

const SERVER = `
import sys
from stadionuhr import cup
from stadionuhr.ho.client import HoError
def offline(host):
    def get(url, headers, max_bytes):
        raise HoError('offline', 'no network in this check')
    return get
cup.HoHttp = offline
from stadionuhr.cli import main
main(['serve', '--mock', '--host', '127.0.0.1', '--http-port', sys.argv[1], '--data', sys.argv[2], '--captures', sys.argv[2] + '/cap'])
`;
const net_ = {refreshSeen: 0, refreshRouted: 0, outside: 0};
const rawView = base => fetch(base + '/api/cup').then(r => r.json());

async function open(browser, base, w, h) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  await ctx.route(u => new URL(u).pathname === '/api/cup/refresh', async r => {
    net_.refreshRouted += 1;
    await r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(await rawView(base))});
  });
  ctx.on('request', r => {
    const u = new URL(r.url());
    if (u.pathname === '/api/cup/refresh') net_.refreshSeen += 1;
    if (!['127.0.0.1', 'localhost'].includes(u.hostname)) net_.outside += 1;
  });
  const page = await ctx.newPage();
  const errors = [], warnings = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'warning' && /i18n: missing key (?!tab\.clock$)/.test(m.text())) warnings.push(m.text()); });
  await page.goto(`${base}/panel#start`); await page.waitForSelector('.page-start');
  await postIn(page, '/api/reset');
  await page.evaluate(() => { location.hash = '#cup/2026-12-28'; });
  await page.reload();
  await page.waitForSelector('.page-cup-day .cup-row');
  return {ctx, page, errors, warnings};
}
const shot = async (page, name) => {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, {recursive: true});
  await until(() => page.evaluate(() => [...document.images].every(i => i.complete)), 3000);
  await page.screenshot({path: path.join(SHOTS, name + '.png')});
};
const sw = page => page.evaluate(() => {
  const s = document.querySelector('.page-cup-day .cup-connect-all');
  const i = s?.querySelector('input[role="switch"]'), row = s?.querySelector('.switch-row');
  const r = row?.getBoundingClientRect();
  return s ? {checked: i.checked, on: s.classList.contains('is-on'), text: row.textContent, top: r.top, bottom: r.bottom, right: r.right, height: r.height} : null;
});

async function run(browser, base) {
  const {ctx, page, errors, warnings} = await open(browser, base, 800, 480);
  let s = await sw(page);
  check(!!s && s.text.startsWith('Turnier mit HockeyOnline verbinden'), `AC6: the cup day page shows "Turnier mit HockeyOnline verbinden" (${s && s.text})`);
  check(!!s && s.top >= 0 && s.bottom <= 480 && s.right <= 800, `AC6: the switch is whole in the window at 800x480 (${JSON.stringify(s)})`);
  check(!!s && s.height >= 55, `AC6: the switch is a touch target of 55 px and more (${s && s.height})`);
  check(!!s && !s.checked && (await rawView(base)).connect_all === false, 'AC2: off by default, in the panel and at the server');
  await page.tap('.page-cup-day .cup-connect-all .switch-row');
  check(await until(async () => (await rawView(base)).connect_all === true), 'AC6: a tap turns it on at the server');
  check(await until(async () => { const x = await sw(page); return x.checked && x.on; }), 'AC6: the switch shows on, its frame marked');
  check((await page.locator('.dialog-small').count()) === 0, 'AC6: turning it on asks nothing');
  await shot(page, 'connect-all-on-800x480');
  await page.reload();
  await page.waitForSelector('.page-cup-day .cup-row');
  check(await until(async () => (await sw(page))?.checked === true), 'AC2: after a reload the switch is still on');
  const dialog = page.locator('.dialog-small');
  const offTap = async () => {
    await page.tap('.page-cup-day .cup-connect-all .switch-row');
    await dialog.waitFor();
  };
  await offTap();
  check((await dialog.textContent()).includes('Turnier-Verbindung ausschalten?'), 'AC4: an off-tap asks first');
  check((await rawView(base)).connect_all === true, 'AC4: still on at the server while it asks');
  await shot(page, 'connect-all-confirm-800x480');
  await dialog.getByRole('button', {name: 'Abbrechen'}).tap();
  await dialog.waitFor({state: 'detached'});
  check(!(await until(async () => (await rawView(base)).connect_all === false, 1500)), 'AC4: "Abbrechen" keeps it on at the server');
  check(await until(async () => { const x = await sw(page); return x.checked && x.on; }), 'AC4: the switch still shows on');
  await offTap();
  await dialog.getByRole('button', {name: 'Ausschalten'}).tap();
  check(await until(async () => (await rawView(base)).connect_all === false), 'AC4: "Ausschalten" turns it off at the server');
  check(await until(async () => (await sw(page)).checked === false), 'AC4: the switch shows off');
  await shot(page, 'connect-all-off-800x480');
  check(errors.length === 0 && warnings.length === 0, `no page errors, no missing text keys (${errors.concat(warnings).join('; ')})`);
  await ctx.close();
  check(net_.refreshSeen === net_.refreshRouted && net_.outside === 0, `no request reached the network (${net_.refreshSeen} refreshes all routed, ${net_.outside} outside requests)`);
}

async function main() {
  const port = await privatePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-cup607-data-'));
  const base = `http://127.0.0.1:${port}`;
  const srv = spawn(process.env.PYTHON || 'python', ['-c', SERVER, String(port), data], {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'ignore']});
  const stop = () => new Promise(r => {
    const late = setTimeout(() => srv.kill('SIGKILL'), 10000);
    srv.once('exit', () => { clearTimeout(late); r(); });
    srv.kill('SIGTERM');
  });
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser, base);
  } finally {
    if (browser) await browser.close();
    await stop();
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
