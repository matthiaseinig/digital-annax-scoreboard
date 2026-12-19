// Issue #307: AC1 the Celtics Start tile is yellow like the Celtics tag in the Eisplan (Young Celtics stays blue), AC2 Eiskunstlauf has its own Eisplan tag colour,
// AC3 "Beenden" asks first (Beenden / Abbrechen) in the "läuft gerade" banner and on the mode page; Abbrechen keeps the mode running.
//   node tests/start_307_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Real headless browser against `serve --mock` on a private port. Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const until = async (fn, ms = 5000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const rgb = s => (s.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
const bgOf = (page, sel) => page.$eval(sel, e => getComputedStyle(e).backgroundColor);
const active = page => page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => !!s.disco?.active));

const berlinIso = ms => {
  const d = new Date(ms);
  const wall = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin', dateStyle: 'short', timeStyle: 'medium'}).format(d).replace(' ', 'T');
  const off = new Intl.DateTimeFormat('en-US', {timeZone: 'Europe/Berlin', timeZoneName: 'longOffset'}).formatToParts(d).find(p => p.type === 'timeZoneName').value.replace('GMT', '') || '+00:00';
  return wall + off;
};
const entry = (title, from, to, extra = {}) => ({title, start: berlinIso(Date.now() + from * 60000), end: berlinIso(Date.now() + to * 60000), all_day: false, type: 'training',
  mode_kind: null, mode: null, highlight: false, age_class: null, home: null, away: null, home_text: null, away_text: null, teams: [], faceoff: null, ...extra});
const PLAN = [
  entry('Training U9', 60, 120, {age_class: 'U9', mode_kind: 'training', highlight: true}),
  entry('Eiskunstlauf Kinder', 130, 190, {mode_kind: 'figure', highlight: true, age_class: 'U9'}),
  entry('Spiel Senioren', 200, 300, {type: 'game', mode_kind: 'game', mode: 'FRIENDLY', highlight: true, home: 'ESV Türkheim', away: 'EV Fürstenfeldbruck'}),
  entry('Spiel U13', 310, 400, {type: 'game', mode_kind: 'game', mode: 'DEB_U13', highlight: true, home: 'ESV Türkheim', away: 'EV Buchloe'}),
];

async function open(browser, base, hash) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.route(/\/api\/eisplan\?date=/, route => route.fulfill({json: {date: new URL(route.request().url()).searchParams.get('date'), configured: true, covered: true, stale: false, entries: PLAN}}));
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/reset'); await post(page, '/api/disco', {active: false});
  await page.reload(); await page.waitForSelector('.page-start');
  return {ctx, page, errors};
}
const dialogKeys = page => page.$$eval('.dialog-small .dialog-actions .btn', els => els.map(e => e.textContent.trim()));

async function run(browser, base) {
  // AC1 + AC2
  {
    const {ctx, page, errors} = await open(browser, base, '#start');
    await page.waitForSelector('.tile-main');
    const tile = await bgOf(page, '.tile-main');
    await shot(page, 'after-start-1280x800');
    await page.evaluate(() => { location.hash = '#eisplan'; });
    await page.waitForSelector('.page-eisplan .eis-slot');
    const celtics = await bgOf(page, '.page-eisplan .epl-club-celtics .epl-k-game'), young = await bgOf(page, '.page-eisplan .epl-club-young .epl-k-game').catch(() => null);
    const [r, g, b] = rgb(tile);
    check(tile === celtics && r > 200 && g > 170 && b < 80, `AC1: the Celtics Start tile is yellow and equals the Eisplan Celtics tag (${tile} vs ${celtics})`);
    // Young Celtics: the youth tile has no filled colour, the Eisplan tag stays blue
    if (young) { const [yr, , yb] = rgb(young); check(yb > 150 && yr < 80, `AC1: Young Celtics stays blue (${young})`); }
    const tags = {};
    for (const k of ['disco', 'free', 'training', 'figure']) tags[k] = await bgOf(page, '.page-eisplan .epl-k-' + k).catch(() => null);
    check(!!tags.figure && !!tags.training && tags.figure !== tags.training, `AC2: the Eiskunstlauf tag differs from Training (${tags.figure} vs ${tags.training})`);
    check(new Set([tags.training, tags.figure, celtics, ...(young ? [young] : [])]).size === 3 + (young ? 1 : 0), 'AC2: the Eiskunstlauf tag is distinct from Training, Spiel (Celtics and Young Celtics)');
    check(await page.$eval('.page-eisplan .epl-k-figure', e => e.textContent.trim()) === 'Eiskunstlauf', 'AC2: the tag says Eiskunstlauf');
    const [fr, fg, fb] = rgb(tags.figure), ink = rgb(await page.$eval('.page-eisplan .epl-k-figure', e => getComputedStyle(e).color));
    const lum = ([x, y, z]) => { const f = c => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(x) + 0.7152 * f(y) + 0.0722 * f(z); };
    const L1 = lum([fr, fg, fb]), L2 = lum(ink), ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
    check(ratio >= 4.5, `AC2: the Eiskunstlauf tag is readable (contrast ${ratio.toFixed(1)})`);
    await shot(page, 'after-eisplan-1280x800');
    check(errors.length === 0, `AC1/AC2: no page errors (${errors.join('; ')})`);
    await ctx.close();
  }
  // AC3 banner
  {
    const {ctx, page, errors} = await open(browser, base, '#start');
    await post(page, '/api/disco', {active: true, kind: 'free'});
    await page.waitForSelector('.resume-running .resume-end:not([hidden])');
    await page.click('.resume-running .resume-end');
    check(await until(() => page.$('.dialog-small .dialog-actions .btn-danger').then(Boolean)), 'AC3 banner: Beenden opens a confirm dialog');
    const keys = await dialogKeys(page);
    check(keys.join('|') === 'Abbrechen|Beenden', `AC3 banner: the dialog offers Abbrechen and Beenden (${keys.join('|')})`);
    check(await active(page), 'AC3 banner: the mode is still running while the dialog is open');
    await shot(page, 'after-confirm-1280x800');
    await page.click('.dialog-small .dialog-actions .btn:first-child');
    check(await until(async () => !(await page.$('.dialog-small'))), 'AC3 banner: Abbrechen closes the dialog');
    check(await active(page) && await page.evaluate(() => !document.querySelector('.resume-running').hidden), 'AC3 banner: Abbrechen keeps the mode running and the banner shown');
    await page.click('.resume-running .resume-end'); await page.waitForSelector('.dialog-small .btn-danger');
    await page.click('.dialog-small .dialog-actions .btn-danger');
    check(await until(async () => !(await active(page))), 'AC3 banner: confirming Beenden ends the mode');
    check(errors.length === 0, `AC3 banner: no page errors (${errors.join('; ')})`);
    await ctx.close();
  }
  // AC3 mode page
  {
    const {ctx, page, errors} = await open(browser, base, '#start');
    await post(page, '/api/disco', {active: true, kind: 'free'});
    await page.waitForSelector('.resume-running .resume-end:not([hidden])');     // the panel's own snapshot knows the mode: an older one would send the page back to Start
    await page.evaluate(() => { location.hash = '#free'; });
    await page.waitForSelector('.page-free .disco-leave');
    await page.waitForTimeout(800);
    await page.$eval('.page-free .disco-leave', e => e.click());
    await page.waitForSelector('.dialog-small .btn-danger');
    check((await dialogKeys(page)).join('|') === 'Abbrechen|Beenden', 'AC3 mode page: Beenden opens the same Abbrechen / Beenden dialog');
    await page.click('.dialog-small .dialog-actions .btn:first-child');
    check(await until(async () => !(await page.$('.dialog-small'))) && await active(page) && await page.evaluate(() => location.hash === '#free'), 'AC3 mode page: Abbrechen keeps the mode running and stays on the page');
    await page.$eval('.page-free .disco-leave', e => e.click()); await page.waitForSelector('.dialog-small .btn-danger');
    await page.click('.dialog-small .dialog-actions .btn-danger');
    check(await until(async () => !(await active(page)) && await page.evaluate(() => location.hash === '#start')), 'AC3 mode page: confirming ends the mode and leads to the Start page');
    check(errors.length === 0, `AC3 mode page: no page errors (${errors.join('; ')})`);
    await ctx.close();
  }
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-start307-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    await fetch(`${base}/api/config`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({language: 'de'})});
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser, base);
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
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
main().catch(e => { console.error(e); process.exit(2); });
