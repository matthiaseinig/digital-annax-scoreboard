// #262: a tap on an empty penalty clock (row 1 or 2 of the Spiel page) opens the penalty entry for exactly that row; a tap on a
// busy clock opens its edit dialog (existing). A row taken meanwhile is refused (409) and the operator is offered the default
// seating. 10-min boxes keep their own tap. Real browser (headless) against `serve --mock` on a private port, at 390x844,
// 1280x800 and 800x480. Penalties via the API.
//   node tests/penalty_slot_262_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). $PYTHON.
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
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const settle = (page, ms = 700) => page.waitForTimeout(ms);
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const add = (page, team, number, minutes, misconduct = false) => post(page, '/api/penalty/add', {team, number, minutes, double: false, name: '', misconduct});
const texts = (page, sel) => page.evaluate(s => [...document.querySelectorAll(s)].map(e => e.textContent.replace(/\s+/g, ' ').trim()), sel);

const rowsOf = async page => (await page.evaluate(() => fetch('/api/state').then(r => r.json()))).home.penalties.map(p => (p.remaining > 0 ? p.number : null));
const queueOf = async page => (await page.evaluate(() => fetch('/api/state').then(r => r.json()))).home.queued_penalties.map(p => p.number);
const title = page => page.evaluate(() => document.querySelector('#dialog-root .dialog:last-child header h2, #dialog-root .scrim:last-child .dialog header h2')?.textContent || '');
const openDialogs = page => page.evaluate(() => document.querySelectorAll('#dialog-root .dialog').length);

async function freshGame(browser, base, width, height) {
  const ctx = await browser.newContext({viewport: {width, height}, colorScheme: 'dark'});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  await page.reload(); await page.waitForSelector('#app[data-role]'); await settle(page, 900);
  return {ctx, page};
}

async function scenario(browser, base, w, h) {
  const tag = `${w}x${h}`;
  const {ctx, page} = await freshGame(browser, base, w, h);
  const row = i => page.locator('.g-home .g-pen:not(.g-pen-reserve)').nth(i);
  // 1. an empty row 2 opens the entry for that row; the team is fixed, the 10 is off
  await row(1).click();
  await page.waitForSelector('.dialog-penalty');
  const ti = await title(page);
  check(/Strafuhr 2/.test(ti), `${tag}: tap on free clock 2 opens the entry for clock 2 (${ti})`);
  const lock = await page.evaluate(() => ({seg: [...document.querySelectorAll('.dialog-penalty .seg')].map(b => b.disabled), ten: document.querySelector('.dialog-penalty .pen-kind[data-kind="10"]').disabled, two: document.querySelector('.dialog-penalty .pen-kind[data-kind="2"]').disabled}));
  check(lock.seg.every(Boolean) && lock.ten && !lock.two, `${tag}: team fixed, 10 off, 2 on (${JSON.stringify(lock)})`);
  check(await page.locator('.dialog-penalty .kbd-hint').count() === 0, `${tag}: no H / G keyboard hint while the team is locked`);
  await shot(page, `slot-dialog-${tag}`);
  await page.click('.dialog-penalty .key >> text="7"');
  await page.click('.dialog-penalty .pen-kind[data-kind="2"]');
  check(await until(async () => (await rowsOf(page))[1] === 7), `${tag}: #7 sits on clock 2 and clock 1 stays free (${await rowsOf(page)})`);
  check(await until(async () => (await openDialogs(page)) === 0), `${tag}: the dialog closed`);
  await settle(page, 300);
  await shot(page, `slot-placed-${tag}`);
  // 2. a busy clock opens the edit dialog of that penalty
  await row(1).click();
  await page.waitForSelector('.dialog-pen-edit');
  const edit = await page.evaluate(() => document.querySelector('.dialog-pen-edit').textContent);
  check(/#7/.test(edit), `${tag}: tap on busy clock 2 opens its edit dialog (#7)`);
  await shot(page, `slot-edit-${tag}`);
  await page.keyboard.press('Escape'); await until(async () => (await openDialogs(page)) === 0);
  // 3. clock 1 taken while the dialog is open: refused, the operator may cancel or take the default seating
  await row(0).click();
  await page.waitForSelector('.dialog-penalty');
  await post(page, '/api/penalty/add', {team: 'home', number: 8, minutes: 2, double: false, name: ''});
  check(await until(async () => (await rowsOf(page))[0] === 8), `${tag}: #8 took clock 1 meanwhile`);
  await page.click('.dialog-penalty .key >> text="9"');
  await page.click('.dialog-penalty .pen-kind[data-kind="2"]');
  await page.waitForSelector('.dialog-small .dialog-text');
  const ask = await page.locator('.dialog-small .dialog-text').textContent();
  check(/Strafuhr 1/.test(ask) && /belegt/.test(ask), `${tag}: the taken clock is told clearly (${ask})`);
  await shot(page, `slot-taken-${tag}`);
  await page.click('.dialog-small .btn >> text="Abbrechen"');
  check(JSON.stringify(await queueOf(page)) === '[]' && (await rowsOf(page)).join() === '8,7', `${tag}: cancel changes nothing (${await rowsOf(page)} / ${await queueOf(page)})`);
  await page.click('.dialog-penalty .pen-kind[data-kind="2"]');
  await page.waitForSelector('.dialog-small .dialog-text');
  await page.click('.dialog-small .btn >> text="Normal einsetzen"');
  check(await until(async () => (await queueOf(page)).join() === '9'), `${tag}: the default seating puts #9 in the queue (${await queueOf(page)})`);
  check(await until(async () => (await openDialogs(page)) === 0), `${tag}: all dialogs closed`);
  await ctx.close();
}

async function tenTile(browser, base) {
  const {ctx, page} = await freshGame(browser, base, 1280, 800);
  await page.locator('.g-home .g-pens .m-tile').first().click();
  await page.waitForSelector('.dialog-penalty');
  const ti = await title(page);
  check(!/Strafuhr/.test(ti) && /Strafe eingeben/.test(ti), `a free 10-min box keeps the plain entry (${ti})`);
  const seg = await page.evaluate(() => [...document.querySelectorAll('.dialog-penalty .seg')].map(b => b.disabled));
  check(seg.every(x => !x), 'the plain entry still lets the team be chosen');
  await ctx.close();
}

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-slot262-data-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch();
    for (const [w, h] of [[390, 844], [1280, 800], [800, 480]]) await scenario(browser, base, w, h);
    await tenTile(browser, base);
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
