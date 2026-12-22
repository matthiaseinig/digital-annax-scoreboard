// Issue #437: a game of today in the Eisplan column of the Start page takes the entry over (POST /api/eisplan/adopt: teams, mode, planned start, so the
// automatic warm-up of #420 runs) when the board is untouched; with a stored game offered, another entry's warm-up or a test game it asks the question of
// the Eisplan tab first; a game on the board, a game of another day and a non-game entry are today's start of the mode. Real headless browser against
// a mock server with fictional Eisplan entries and a wall clock at 20:00 (tests/start_adopt_437_serve.py), 1280x800, 800x480 and 390x844.
//   node tests/start_adopt_437_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH), PYTHON.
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
const sleep = ms => new Promise(r => setTimeout(r, ms));
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 5000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await sleep(50); } return false; };
const SIZES = [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}];

let base = '', jar = '';
async function api(p, body) {
  const r = await fetch(base + p, {method: body === undefined ? 'GET' : 'POST', headers: {'Content-Type': 'application/json', Cookie: jar}, body: body === undefined ? undefined : JSON.stringify(body)});
  const c = r.headers.get('set-cookie'); if (c) jar = c.split(';')[0];
  const j = await r.json().catch(() => null);
  if (r.status === 409 && j?.detail?.confirm) return api(p, {...body, confirm: j.detail.confirm});       // the check's own request replaces a game (#442)
  if (!r.ok) throw new Error(`${p}: ${r.status} ${JSON.stringify(j)}`);
  return j;
}
const stateOf = () => api('/api/state');
const noSaved = pg => pg.route('**/api/game/saved', r => r.fulfill({status: 404, json: {detail: {code: 'none', message: 'none'}}}));
const offBoard = pg => pg.route('**/api/game/saved', r => (r.request().method() === 'GET'
  ? r.fulfill({json: {home_name: 'Heim', guest_name: 'Gast', home: 1, guest: 0, period: 1, clock: '19:00', preset_label: 'DEB Standard 3x20', saved_at: Date.now() / 1000, on_board: false, id: 'x', confirm: 'stored:x'}}) : r.fallback()));

async function open(browser, size, pre = noSaved, hash = 'start') {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: size.w < 700, isMobile: size.w < 700});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [], offers = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('request', r => { if (r.url().endsWith('/api/ho/offer/check')) offers.push(r.postData()); });
  await pre(page);
  await page.goto(`${base}/panel#${hash}`);
  return {ctx, page, errors, offers};
}
const slot = (page, text) => page.locator('.start-eisplan li.eis-slot', {hasText: text}).locator('.eis-start');
const scrim = page => page.locator('#dialog-root .scrim').count();
async function fresh() { await api('/api/reset', {}); for (const side of ['home', 'guest']) await api('/api/team/' + side, {name: ''}); await sleep(150); }
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
/** Nothing sticks out of the window: no sideways scroll, every key of the open dialog inside it and whole. */
const fits = page => page.evaluate(() => {
  const keys = [...document.querySelectorAll('#dialog-root button')].filter(b => b.getClientRects().length);
  const box = document.querySelector('#dialog-root .dialog, #dialog-root [role=dialog]');
  const r = box?.getBoundingClientRect();
  return {wide: document.documentElement.scrollWidth > innerWidth + 1, keys: keys.length, bad: keys.filter(b => { const q = b.getBoundingClientRect(); return q.left < -0.5 || q.right > innerWidth + 0.5 || q.top < -0.5 || q.bottom > innerHeight + 0.5; }).length,
    box: r ? r.left >= -0.5 && r.right <= innerWidth + 0.5 && r.top >= -0.5 && r.bottom <= innerHeight + 0.5 : null};
});
const confirmKey = page => page.locator('#dialog-root .dialog-actions .btn').last();
const cancelKey = page => page.locator('#dialog-root .dialog-actions .btn').first();

/** AC1, AC7: an untouched board, one tap on a game of today: teams, mode and planned start are taken over, no question; the hockey-online check is the Eisplan tab's. */
async function untouched(browser, size) {
  const tag = `${size.w}x${size.h} untouched: `;
  await fresh();
  const {ctx, page, errors, offers} = await open(browser, size);
  await page.waitForSelector('.start-eisplan .eis-slot');
  await shot(page, `start-column-${size.w}x${size.h}`);
  await slot(page, 'Musterstadt').click();
  check(await until(async () => { const s = await stateOf(); return !!s.guest.name && !!s.pregame.auto; }), tag + 'one tap takes over the teams and the planned start (the warm-up runs by itself)');
  const s = await stateOf();
  check(/Musterstadt/.test(s.guest.name) && !!s.home.name, tag + `both teams are set (${s.home.name} - ${s.guest.name})`);
  check(s.pregame.auto && s.pregame.auto.phase === 'before' && s.pregame.auto.start_at - s.pregame.auto.horn_at === 15 * 60000, tag + `the warm-up runs before the planned start (${s.pregame.auto?.phase})`);
  check(await scrim(page) === 0, tag + 'no question on an untouched board with nothing stored');
  check(await until(() => page.evaluate(() => location.hash === '#game')), tag + 'and leads to the game page');
  check(await until(() => offers.length > 0), tag + 'the hockey-online check was asked');
  check(errors.length === 0, tag + `no page errors ${errors.join('|')}`);
  if (size.w === 1280) {
    // the same entry through the Eisplan tab: the hockey-online check is the same (trigger and reference time)
    const viaColumn = offers.slice();
    await fresh();
    const tab = await open(browser, size, noSaved, 'eisplan');
    await tab.page.waitForSelector('.page-eisplan .eis-slot');
    await tab.page.locator('.page-eisplan li.eis-slot', {hasText: 'Musterstadt'}).locator('.epl-start').click();
    await confirmKey(tab.page).click();
    check(await until(() => tab.offers.length > 0), tag + 'the Eisplan tab asks the hockey-online check too');
    const eisplan = list => list.filter(x => /"trigger":"eisplan"/.test(x));
    check(JSON.stringify(eisplan(viaColumn)) === JSON.stringify(eisplan(tab.offers)) && eisplan(viaColumn).length === 1 && /"reference_ms":\d+/.test(eisplan(viaColumn)[0]), tag + `the column sends the check as the tab does (${eisplan(viaColumn)} against ${eisplan(tab.offers)})`);
    await tab.ctx.close();
  }
  await ctx.close();
}

/** AC2: another entry's warm-up runs: the question of the tab comes first; Abbrechen changes nothing. */
async function warmupRuns(browser, size) {
  const tag = `${size.w}x${size.h} warm-up runs: `;
  await fresh();
  const {ctx, page} = await open(browser, size);
  await page.waitForSelector('.start-eisplan .eis-slot');
  await slot(page, 'Musterstadt').click();
  await until(async () => (await stateOf()).pregame.auto);
  await until(() => page.evaluate(() => location.hash === '#game'));
  await page.goto('about:blank');
  await page.goto(`${base}/panel#start`);      // a fresh load: leaving the Spiel page by a tab throws on main (vl.stop is not a function, reported in the PR)
  await page.waitForSelector('.start-eisplan .eis-slot');
  await slot(page, 'Beispielburg').click();
  check(await until(async () => await scrim(page) === 1), tag + 'the question of the Eisplan tab comes first');
  await shot(page, `question-${size.w}x${size.h}`);
  const f = await fits(page);
  check(!f.wide && f.keys >= 2 && f.bad === 0 && f.box !== false, tag + `the question fits the window (${JSON.stringify(f)})`);
  await cancelKey(page).click();
  await sleep(500);
  check(/Musterstadt/.test((await stateOf()).guest.name), tag + 'Abbrechen keeps the entry on the board');
  await slot(page, 'Beispielburg').click();
  await page.waitForSelector('#dialog-root .scrim');
  await confirmKey(page).click();
  check(await until(async () => /Beispielburg/.test((await stateOf()).guest.name)), tag + 'the confirmation takes the other entry over');
  await ctx.close();
}

/** AC2: a stored game is still offered. */
async function stored(browser, size) {
  const tag = `${size.w}x${size.h} stored game offered: `;
  await fresh();
  const {ctx, page} = await open(browser, size, offBoard);
  await page.waitForSelector('.start-eisplan .eis-slot');
  await page.waitForSelector('.resume-card:not(.resume-running)');
  await shot(page, `start-stored-${size.w}x${size.h}`);
  await slot(page, 'Musterstadt').click();
  check(await until(async () => await scrim(page) === 1), tag + 'the tap asks first');
  const f = await fits(page);
  check(!f.wide && f.keys >= 2 && f.bad === 0 && f.box !== false, tag + `the question fits the window (${JSON.stringify(f)})`);
  await cancelKey(page).click();
  await sleep(500);
  const s = await stateOf();
  check(!s.guest.name && !s.pregame.auto, tag + 'Abbrechen changes nothing');
  await slot(page, 'Musterstadt').click();
  await page.waitForSelector('#dialog-root .scrim');
  await confirmKey(page).click();
  check(await until(async () => /Musterstadt/.test((await stateOf()).guest.name)), tag + 'the confirmation takes the entry over');
  await ctx.close();
}

/** AC3, AC4, AC5: a game on the board, a game of another day and a non-game entry are today's start of the mode (no teams, no planned start). */
async function asToday(browser, size) {
  const tag = `${size.w}x${size.h}: `;
  await fresh();
  await api('/api/pregame/begin', {});
  await api('/api/score', {team: 'home', delta: 1});
  let {ctx, page} = await open(browser, size);
  await page.waitForSelector('.start-eisplan .eis-slot');
  await slot(page, 'Musterstadt').click();
  check(await until(async () => await scrim(page) === 1), tag + 'a game on the board: the Start page asks as before');
  await cancelKey(page).click();
  await sleep(400);
  check((await stateOf()).home.score === 1, tag + 'Abbrechen keeps the game');
  await slot(page, 'Musterstadt').click();
  await page.waitForSelector('#dialog-root .scrim');
  await page.locator('#dialog-root .btn-danger').click();
  check(await until(async () => (await stateOf()).home.score === 0), tag + 'the confirmation starts the mode as before');
  const s = await stateOf();
  check(!s.guest.name && !s.pregame.auto, tag + `...without teams and without a planned start (${s.guest.name || 'no team'})`);
  await ctx.close();
  await fresh();
  ({ctx, page} = await open(browser, size));
  await page.waitForSelector('.start-eisplan .eis-slot');
  await slot(page, 'Testdorf').click();
  check(await until(async () => (await stateOf()).preset !== 'BEV_BAYERNLIGA' || (await page.evaluate(() => location.hash === '#game'))), tag + "tomorrow's game starts the mode");
  await sleep(500);
  const t = await stateOf();
  check(!t.guest.name && !t.pregame.auto && await scrim(page) === 0, tag + "...as before: no teams, no planned start, no question");
  await ctx.close();
  await fresh();
  ({ctx, page} = await open(browser, size));
  await page.waitForSelector('.start-eisplan .eis-slot');
  await slot(page, 'Publikumslauf').click();
  check(await until(async () => { const x = await stateOf(); return x.disco?.active && x.disco.kind === 'free'; }), tag + 'a non-game entry starts its mode as before (Freier Lauf)');
  await api('/api/disco', {active: false});
  await ctx.close();
}

/** The server refuses the take-over (the panel's state was old: a game is on the board by now). The message shows and nothing else happens:
 * the tap was about the entry, so it does not turn into the start of the mode. */
async function refused(browser, size) {
  const tag = `${size.w}x${size.h} refused: `;
  await fresh();
  const {ctx, page} = await open(browser, size);
  const presets = [];
  page.on('request', r => { if (new URL(r.url()).pathname === '/api/preset') presets.push(r.postData()); });
  await page.route('**/api/eisplan/adopt', r => r.fulfill({status: 409, json: {detail: {code: 'touched', message: 'Das Spiel ist schon angefasst'}}}));
  await page.waitForSelector('.start-eisplan .eis-slot');
  const before = (await stateOf()).preset;
  await slot(page, 'Musterstadt').click();
  check(await page.waitForSelector('.toast', {timeout: 3000}).then(() => true, () => false), tag + 'a message shows');
  await page.waitForTimeout(700);
  check(presets.length === 0 && (await stateOf()).preset === before, tag + 'no mode is started, the game on the board stays');
  check(await page.evaluate(() => location.hash !== '#game'), tag + 'the Start page stays');
  await ctx.close();
}

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-start437-'));
  const srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests', 'start_adopt_437_serve.py'), String(port), data], {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  let log = ''; srv.stderr.on('data', d => { log = (log + d).slice(-4000); });
  base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    for (let i = 0; ; i++) { try { if ((await fetch(`${base}/api/session`)).status < 500) break; } catch { /* not yet */ } if (i > 100) throw new Error('server did not start\n' + log); await sleep(200); }
    await api('/api/admin/unlock', {pin: '0000'});
    await api('/api/eisplan/config', {url: 'https://calendar.example.invalid/ical/synthetic-id/private-x/basic.ics'});
    const day = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
    let n = 0;
    for (let i = 0; i < 50 && n < 3; i++) { n = ((await api('/api/eisplan?date=' + day)).entries || []).length; if (n < 3) await sleep(200); }
    if (n < 3) throw new Error('the Eisplan entries did not arrive\n' + log);
    await api('/api/config', {language: 'de'});
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of SIZES) {
      await untouched(browser, size);
      await warmupRuns(browser, size);
      await stored(browser, size);
      await asToday(browser, size);
      if (size.w === 1280) await refused(browser, size);
    }
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
    await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
