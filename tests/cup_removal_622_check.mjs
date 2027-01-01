// #622: no cup tile on the Start page and #cup leads there (AC1), no cup card in the settings (AC2), the tournament modes are in the
// mode chooser with general names, and their two hints (AC4: "Uhr bei Strafen anhalten" in the penalty dialog, the reminder in the
// last 2 minutes of a running-time game) leave every key of the Spiel page whole at 1280x800 and 800x480.
//
//   node tests/cup_removal_622_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python of the server: $PYTHON, else "python".
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {postTo as post} from './guard_answer.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const SHOTS = args.indexOf('--shots') < 0 ? null : args[args.indexOf('--shots') + 1];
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
const shot = async (page, name) => { if (SHOTS) await page.screenshot({path: path.join(SHOTS, name + '.png')}); };
const CUP = /cup|celtics cup/i;

/** Keys of the page that are cut, off the window or covered by another element. */
const broken = page => page.evaluate(() => [...document.querySelectorAll('#view .page-game .startstop, #view .page-game .g-score-btn, .tn-reminder button, #tabbar .tab')]
  .filter(b => b.getClientRects().length).filter(b => {
    const r = b.getBoundingClientRect(), at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return r.bottom > innerHeight + 1 || r.height < 44 || !(at === b || b.contains(at));
  }).map(b => b.className));

async function run(browser, base, w, h) {
  const tag = `${w}x${h}: `;
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [], asked = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => asked.push(new URL(r.url()).pathname));
  await post(base, '/api/reset', {});
  await page.request.post(`${base}/api/admin/unlock`, {data: {pin: '0000'}});

  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('.tile-grid-start .tile-title');
  const titles = await page.locator('.tile-grid-start .tile-title').allInnerTexts();
  check(await page.locator('.tile-cup, .tile-cup-saved').count() === 0 && !titles.some(t => CUP.test(t)), tag + `AC1: no cup tile (${titles.join(', ')})`);
  for (const hash of ['#cup', '#cup/u13', '#cup/results']) {
    await page.goto(`${base}/panel#game`);
    await page.waitForSelector('.page-game', {state: 'attached'});
    await page.evaluate(x => { location.hash = x; }, hash);
    check(await page.waitForSelector('.tile-grid-start .tile-title', {timeout: 4000}).then(() => true, () => false), tag + `AC1: ${hash} leads to the Start page`);
  }
  await page.goto(`${base}/panel#start`);
  await page.locator('.tile-grid-start button.tile', {hasText: 'Young Celtics'}).click();
  const names = await page.locator('.dialog button strong, .dialog button .tile-title, .dialog button').allInnerTexts();
  const want = ['Turnier 1×20 Stoppzeit', 'Turnier 1×20 durchlaufend', 'U20 Turnier 1×20 Stoppzeit', 'U20 Turnier 1×20 durchlaufend', 'U11 Turnier Gruppe', 'U11 Turnier Platzierung'];
  check(want.every(n => names.some(x => x.includes(n))) && !names.some(x => CUP.test(x)), tag + 'AC4: the chooser offers the tournament modes by general names');
  await shot(page, `622-chooser-${w}x${h}`);
  const cut = await page.$$eval('.tile-grid-dialog .tile', els => els.filter(e => e.scrollHeight > e.clientHeight + 1).map(e => e.querySelector('.tile-title').textContent));
  check(cut.length === 0, tag + `every mode of the chooser is shown whole (${cut.join(', ')})`);

  await page.goto(`${base}/panel#admin/system`);
  await page.waitForSelector('.page-system section.card');
  await page.waitForTimeout(500);
  const heads = await page.locator('section.card h2').allInnerTexts();
  check(heads.length > 3 && !heads.some(t => CUP.test(t)), tag + 'AC2: no cup card in the settings');

  await post(base, '/api/preset', {key: 'CUP_1X20_RUN'});
  await post(base, '/api/pregame/begin', {});
  await post(base, '/api/clock', {display: '10:00'});
  await post(base, '/api/clock/start', {});
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('.page-game .startstop');
  await page.waitForTimeout(400);
  check(await page.locator('.tn-reminder').count() === 0, tag + 'AC4: no reminder before the last 2 minutes');
  await post(base, '/api/clock/stop', {});
  await post(base, '/api/clock', {display: '19:00'});       // a counting-up clock: 1:00 left
  await post(base, '/api/clock/start', {});
  check(await page.waitForSelector('.tn-reminder', {timeout: 4000}).then(() => true, () => false), tag + 'AC4: the reminder in the last 2 minutes');
  await page.waitForTimeout(400);
  const bad = await broken(page);
  check(bad.length === 0, tag + `every key stays whole under the reminder (${bad.join(' | ')})`);
  await shot(page, `622-reminder-${w}x${h}`);
  await page.locator('.page-game .g-pens button').first().click();
  check(await page.waitForSelector('.tn-pen-hint:not([hidden])', {timeout: 4000}).then(() => true, () => false), tag + 'AC4: "Uhr bei Strafen anhalten" in the penalty dialog');
  await shot(page, `622-penalty-${w}x${h}`);
  await page.keyboard.press('Escape');
  await page.locator('.tn-dismiss').click({force: true});
  check(await page.locator('.tn-reminder').count() === 0, tag + 'the reminder can be hidden');

  check(!asked.some(p => p.startsWith('/api/cup')), tag + 'AC2: the panel asks no cup route');
  check(errors.length === 0, tag + `no page error (${errors.join(' | ')})`);
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-622-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  const browser = await chromium.launch(process.env.CHROME ? {executablePath: process.env.CHROME} : {});
  try {
    await post(base, '/api/config', {language: 'de'});
    for (const [w, h] of [[1280, 800], [800, 480]]) await run(browser, base, w, h);
  } finally {
    await browser.close();
    srv.kill();
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failed` : 'all checks passed');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(1); });
