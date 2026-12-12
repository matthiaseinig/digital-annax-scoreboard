// "Spiel beenden" (#331) in a real browser against `serve --mock` on a private port. A game ends by its last period (decided
// 3:1, then tied 2:2): before "Spiel beenden" the Spiel page offers overtime, shootout and "Drittelende rückgängig" and the
// Start page names the game; "Spiel beenden" (the question, OK) leads to Start, which shows no running-game bar and no
// "Spiel fortsetzen" card, and a mode tile starts a new game at once (no reset question). After a restart of the server on
// the same data folder the Start page offers nothing either.
//   node tests/end_game_331_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
// The python of the server: $PYTHON, else "python".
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
const getState = page => page.evaluate(() => fetch('/api/state').then(r => r.json()));
const getSaved = page => page.evaluate(() => fetch('/api/game/saved').then(r => r.json()));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

function server(port, data) {
  return spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
}
async function stop(srv) {
  srv.kill('SIGTERM');      // the lifespan's shutdown writes the autosave, as a restart from the panel does
  await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 5000); });
}

// a game whose last period ended by "Drittel beenden": final_reason "period_end", the exits still open
async function toTheFinal(page, home, guest) {
  await post(page, '/api/reset');
  await post(page, '/api/pregame/begin');
  await post(page, '/api/clock/start');
  await sleep(300);
  await post(page, '/api/clock/stop');
  await post(page, '/api/score', {team: 'home', value: home});
  await post(page, '/api/score', {team: 'guest', value: guest});
  const periods = (await getState(page)).periods;
  await post(page, '/api/period', {value: periods});
  await post(page, '/api/period/end');
  const s = await getState(page);
  return s.phase === 'final' && s.final_reason === 'period_end';
}

const bar = page => page.locator('.resume-running');
const resumeCard = page => page.locator('.resume-card:not(.resume-running):visible');

async function endOne(browser, base, tag, home, guest) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  await page.goto(`${base}/#game`);
  await page.waitForSelector('.page-game', {state: 'attached'});
  check(await toTheFinal(page, home, guest), `${tag}: the last period ended (period_end)`);

  // AC2: before "Spiel beenden" the exits are offered, and Start still names the game
  await page.locator('.g-end').waitFor({state: 'visible', timeout: 5000});
  for (const [sel, what] of [['.g-ot', 'the overtime card'], ['.g-so-start', 'the shootout key'], ['.g-undo-end', '"Drittelende rückgängig"']]) {
    check(await page.locator(sel).isVisible(), `${tag}: before "Spiel beenden" ${what} is offered`);
  }
  await page.goto(`${base}/#start`);
  await bar(page).waitFor({state: 'visible', timeout: 5000});
  check((await bar(page).innerText()).includes(`${home}:${guest}`), `${tag}: before "Spiel beenden" Start names the game with its score`);

  // AC1: "Spiel beenden" -> Start without the game
  await page.goto(`${base}/#game`);
  await page.locator('.g-end').click();
  const dlg = page.locator('.dialog-small');
  await dlg.waitFor({state: 'visible', timeout: 3000});
  await dlg.locator('.dialog-actions .btn-blue').click();
  await page.waitForFunction(() => location.hash === '#start', null, {timeout: 5000});
  await page.waitForSelector('.page-start', {state: 'attached'});
  await sleep(800);
  const s = await getState(page);
  check(s.phase === 'final' && s.final_reason === 'end_game' && s.home.score === home && s.guest.score === guest,
    `${tag}: the game is ended (end_game, ${home}:${guest} kept)`);
  check(await bar(page).isHidden(), `${tag}: after "Spiel beenden" Start shows no "Spiel läuft" bar`);
  check(!(await page.locator('.page-start').innerText()).includes('Spiel läuft'), `${tag}: no "Spiel läuft" anywhere on Start`);
  check(await resumeCard(page).count() === 0, `${tag}: no "Spiel fortsetzen" card`);
  await shot(page, `start-after-end-${tag}`);
  await page.reload();
  await page.goto(`${base}/#start`);
  await page.waitForSelector('.page-start', {state: 'attached'});
  await sleep(800);
  check(await bar(page).isHidden() && await resumeCard(page).count() === 0, `${tag}: a reloaded Start shows no game either`);

  // the Spiel page no longer offers the exits
  await page.goto(`${base}/#game`);
  await sleep(600);
  check(await page.locator('.g-end').isHidden() && await page.locator('.g-undo-end').isHidden() && await page.locator('.g-so-start').isHidden(),
    `${tag}: after "Spiel beenden" no overtime, shootout, "Drittelende rückgängig" or "Spiel beenden" keys`);
  await ctx.close();
}

// AC1 "sofort": a mode tile starts the new game without the reset question
async function newGameAtOnce(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  await page.goto(`${base}/#start`);
  await page.waitForSelector('.page-start', {state: 'attached'});
  await sleep(800);
  check((await getState(page)).final_reason === 'end_game', 'tile: an ended game is on the board');
  let asked = false;
  page.on('dialog', d => { asked = true; d.dismiss(); });
  const tile = page.locator('.tile-grid-start button.tile:not(.tile-disco):not(.tile-free):not(.tile-figure)').first();
  await tile.click();
  await sleep(1200);
  const dialogs = await page.locator('.dialog-small').count();
  if (dialogs) { asked = true; await page.keyboard.press('Escape'); }
  const s = await getState(page);
  check(!asked, 'tile: no reset question after "Spiel beenden"');
  check(s.phase === 'game' && s.final_reason === null && s.home.score === 0 && s.guest.score === 0, 'tile: a new game is on the board');
  await ctx.close();
}

async function afterRestart(browser, base, tag) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  await page.goto(`${base}/#start`);
  await page.waitForSelector('.page-start', {state: 'attached'});
  await sleep(1000);
  const s = await getState(page);
  check(s.phase === 'game' && s.final_reason === null, `${tag}: after the restart no ended game on the board`);
  check(await getSaved(page) === null, `${tag}: after the restart GET /api/game/saved offers nothing`);
  check(await bar(page).isHidden() && await resumeCard(page).count() === 0, `${tag}: after the restart Start shows no game and no "Spiel fortsetzen"`);
  await shot(page, `start-after-restart-${tag}`);
  await ctx.close();
}

async function main() {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-end331-data-'));
  let port = await freePort(), srv = server(port, data), base = `http://127.0.0.1:${port}`, browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch();
    await endOne(browser, base, 'decided', 3, 1);
    await newGameAtOnce(browser, base);
    await endOne(browser, base, 'tied', 2, 2);
    await stop(srv);
    port = await freePort(); srv = server(port, data); base = `http://127.0.0.1:${port}`;
    await waitUp(base);
    await afterRestart(browser, base, 'tied');
  } finally {
    if (browser) await browser.close();
    if (srv) await stop(srv);
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
