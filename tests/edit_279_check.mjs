// Issue #279 AC6: edit and delete of goals and penalties in the Verlauf view (the wide play-by-play), hockey-online's flow: a tap on a tile shows Edit and
//   Delete over the row; Edit opens the row's sheet (goal: scorer and assists pad, time, team; penalty: number, time, team); Delete asks first and removes the row;
//   a second tap, a tap elsewhere and Escape close the keys. Real headless browser against `serve --mock` on a private port, 1280x800 dark.
//   Fields hockey-online offers that StadionUhr has no endpoint for (goal: strength, EN/PS/AG, own goal, ends penalty; penalty: kind, offence, served by) are not here.
//   node tests/edit_279_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const until = async (cond, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 50)); } return false; };
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };


const rowsOf = page => page.evaluate(() => fetch('/api/history').then(r => r.json()).then(d => d.rows.filter(r => r.source === 'local' && (r.kind === 'goal' || r.kind === 'penalty')).map(r => ({id: r.id, kind: r.kind, side: r.side, n: r.n, gs: r.gs, assists: (r.assists || []).map(a => a.n)}))));
const tileBtn = (kind, side) => `.g-pbp button.pbp-ev.pbp-${side}:has(.pbp-${kind})`;
const openActions = async (page, kind, side) => {
  await page.click(tileBtn(kind, side));
  return until(() => page.evaluate(() => !!document.querySelector('.g-pbp .pbp-actions')));
};

async function run(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/practice/stop').catch(() => {});
  await post(page, '/api/team/home', {color: '#c8102e'}); await post(page, '/api/team/guest', {color: '#f2c100'});
  await post(page, '/api/pregame/begin');
  await post(page, '/api/score', {team: 'home', delta: 1});
  await post(page, '/api/score', {team: 'guest', delta: 1});
  await post(page, '/api/penalty/add', {team: 'home', number: 7, minutes: 2, double: false, name: '', misconduct: false});
  await post(page, '/api/penalty/add', {team: 'guest', number: 23, minutes: 2, double: false, name: '', misconduct: false});
  await page.reload(); await page.waitForSelector('#app[data-role]');
  check(await until(() => page.evaluate(() => document.querySelectorAll('.g-pbp .pbp-ev').length >= 4)), 'the Verlauf view lists two goals and two penalties');
  await shot(page, 'edit-before');

  // ---- goal: tap, Edit, scorer and assists through the pad ----
  check(await openActions(page, 'goal', 'home'), 'goal: a tap on the tile shows Edit and Delete over the row');
  await shot(page, 'edit-actions');
  check(await page.evaluate(() => { const a = document.querySelector('.pbp-actions').getBoundingClientRect(), r = document.querySelector('.pbp-actions').parentElement.getBoundingClientRect(); return Math.abs(a.top - r.top) < 2 && Math.abs(a.height - r.height) < 2 && document.querySelectorAll('.pbp-actions button').length === 2; }), 'goal: the two keys lie over the row and take no room');
  await page.click(tileBtn('goal', 'home'), {position: {x: 4, y: 4}});
  check(await until(() => page.evaluate(() => !document.querySelector('.g-pbp .pbp-actions'))), 'goal: a second tap on the row closes the keys');
  await openActions(page, 'goal', 'home'); await page.keyboard.press('Escape');
  check(await until(() => page.evaluate(() => !document.querySelector('.g-pbp .pbp-actions'))), 'goal: Escape closes the keys');
  await openActions(page, 'goal', 'home'); await page.mouse.click(...await page.evaluate(() => { for (let x = 1; x < innerWidth; x += 2) if (document.elementFromPoint(x, 30) === document.querySelector('#tabbar')) return [x, 30]; return [3, 3]; }));   // a point of the top bar's own background (#299: HUPE is wider, so the old fixed x hit it)
  check(await until(() => page.evaluate(() => !document.querySelector('.g-pbp .pbp-actions'))), 'goal: a tap elsewhere closes the keys');
  await openActions(page, 'goal', 'home');
  await page.click('.pbp-actions .pbp-edit');
  await page.waitForSelector('.vl-sheet');
  await page.click('.vl-sheet >> text=Torschütze und Vorlagen eintragen'); await page.waitForSelector('.sc-sheet .sc-pad');
  await page.click('.sc-sheet .sc-key >> text="1"'); await page.click('.sc-sheet .sc-key >> text="9"');
  await page.click('.sc-sheet .sc-field:nth-child(2)'); await page.click('.sc-sheet .sc-key >> text="7"');
  await page.click('.sc-sheet .sc-save');
  check(await until(async () => { const g = (await rowsOf(page)).find(r => r.kind === 'goal' && r.side === 'home'); return g && g.n === 19 && g.assists[0] === 7; }), 'goal: scorer #19 and assist #7 are saved (POST /api/goal/scorer)');
  check(await until(() => page.evaluate(() => /#19/.test(document.querySelector('.g-pbp').textContent))), 'goal: the row shows the scorer');

  // ---- goal: swap the team and set a number through the sheet ----
  await openActions(page, 'goal', 'home'); await page.click('.pbp-actions .pbp-edit'); await page.waitForSelector('.vl-sheet');
  await page.click('.vl-sheet >> text=Team tauschen'); await page.click('.vl-sheet .vl-save');   // staged until Speichern (#301)
  check(await until(async () => (await rowsOf(page)).filter(r => r.kind === 'goal' && r.side === 'guest').length === 2), 'goal: "Team tauschen" moves the goal to the other team');
  check(await until(() => page.evaluate(() => { const e = document.querySelector('.g-pbp .vl-hint'); return !!e && !e.hidden && /Tafel zeigt 1:1, Verlauf ergibt /.test(e.textContent); })), 'goal: after the swap the wide view shows the score hint (#271)');

  // ---- penalty: number and time ----
  check(await openActions(page, 'penalty', 'home'), 'penalty: a tap on the tile shows Edit and Delete');
  await page.click('.pbp-actions .pbp-edit'); await page.waitForSelector('.vl-sheet');
  const before = (await rowsOf(page)).find(r => r.kind === 'penalty' && r.side === 'home');
  await page.fill('.vl-sheet .vl-num', '12'); await page.click('.vl-sheet .vl-save');
  check(await until(async () => (await rowsOf(page)).find(r => r.id === before.id)?.n === 12), 'penalty: the player number is changed');
  await openActions(page, 'penalty', 'home'); await page.click('.pbp-actions .pbp-edit'); await page.waitForSelector('.vl-sheet');
  await page.click('.vl-sheet .vl-steps button:nth-child(4)'); await page.click('.vl-sheet .vl-save');
  check(await until(async () => (await rowsOf(page)).find(r => r.id === before.id)?.gs === before.gs + 10), 'penalty: the time is moved by +10 s');

  // ---- delete with confirmation, for both kinds ----
  for (const [kind, side] of [['penalty', 'home'], ['goal', 'guest']]) {
    const n0 = (await rowsOf(page)).length;
    await openActions(page, kind, side); await page.click('.pbp-actions .pbp-delete');
    await page.waitForSelector('.dialog-actions .btn-danger');
    check((await rowsOf(page)).length === n0, `${kind}: Delete asks first, nothing is deleted yet`);
    await page.click('.dialog-actions .btn >> text=Abbrechen');
    await page.waitForTimeout(300);
    check((await rowsOf(page)).length === n0, `${kind}: cancelling the question keeps the row`);
    await openActions(page, kind, side); await page.click('.pbp-actions .pbp-delete');
    await page.waitForSelector('.dialog-actions .btn-danger'); await page.click('.dialog-actions .btn-danger');
    check(await until(async () => (await rowsOf(page)).length === n0 - 1), `${kind}: confirming deletes the row (POST /api/history/{id}/delete)`);
    check(await until(() => page.evaluate(n => document.querySelectorAll('.g-pbp .pbp-ev').length <= n, n0 + 6)), `${kind}: the list repaints without it`);
  }
  await shot(page, 'edit-after');

  // ---- the score hint in the wide view (#271): two home goals, the 2:0 tile deleted ----
  await post(page, '/api/reset'); await post(page, '/api/team/home', {color: '#c8102e'}); await post(page, '/api/pregame/begin');
  await post(page, '/api/score', {team: 'home', delta: 1}); await post(page, '/api/score', {team: 'home', delta: 1});
  await page.reload(); await page.waitForSelector('#app[data-role]');
  check(await until(() => page.evaluate(() => document.querySelectorAll('.g-pbp .pbp-ev:has(.pbp-goal)').length === 2)), 'hint: two home goals are listed');
  check(await page.evaluate(() => document.querySelector('.g-pbp .vl-hint').hidden), 'hint: none while board and list agree');
  await openActions(page, 'goal', 'home');
  await page.click('.pbp-actions .pbp-delete'); await page.waitForSelector('.dialog-actions .btn-danger'); await page.click('.dialog-actions .btn-danger');
  check(await until(() => page.evaluate(() => { const e = document.querySelector('.g-pbp .vl-hint'); return !e.hidden && e.textContent === 'Tafel zeigt 2:0, Verlauf ergibt 1:0'; })), 'hint: "Tafel zeigt 2:0, Verlauf ergibt 1:0" is visible in the wide view');
  check(await page.evaluate(() => document.documentElement.scrollHeight <= innerHeight && document.body.scrollHeight <= innerHeight), 'hint: the page does not scroll with the hint shown');
  await shot(page, 'hint-wide');
  check(errors.length === 0, `no page errors (${errors.join('; ')})`);
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-edit279-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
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
