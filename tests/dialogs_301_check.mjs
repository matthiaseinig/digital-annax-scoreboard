// Issue #301: the edit sheets of the Verlauf stage their changes (AC-D1), "Nummer (optional)" has room (AC-D2), a timeout has no number field (AC-D3),
//   a goalie change shows what happened (AC-D4), the goalie key needs no number: Wechsel, Leeres Tor, Zurück ins Tor (AC-T1) and shows no stray 0 (AC-T2).
//   Real headless browser against `serve --mock` on a private port; sizes 1280x800 (the wide Verlauf), 1920x1080, 800x480 and 390x844 (the Verlauf page).
//   node tests/dialogs_301_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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



const rowsOf = page => page.evaluate(() => fetch('/api/history').then(r => r.json()).then(d => d.rows.filter(r => r.source === 'local' && ['goal', 'penalty', 'goalie', 'timeout'].includes(r.kind)).map(r => ({id: r.id, kind: r.kind, side: r.side, n: r.n, gs: r.gs, action: r.action, back: r.back}))));
const SIZES = [{w: 1280, h: 800, wide: true}, {w: 1920, h: 1080, wide: true}, {w: 800, h: 480, wide: false}, {w: 390, h: 844, wide: false}];
const fits = (page, sel) => page.evaluate(q => {
  const d = document.querySelector(q), r = d.getBoundingClientRect();
  const inside = r.left >= 0 && r.top >= 0 && r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5;
  const wide = [...d.querySelectorAll('*')].filter(e => e.getClientRects().length > 0 && (e.getBoundingClientRect().right > r.right + 0.5 || e.getBoundingClientRect().left < r.left - 0.5));
  return {inside, noSideOverflow: wide.length === 0, scrolls: d.scrollHeight > d.clientHeight + 1 || [...d.querySelectorAll('.dialog-body')].some(b => b.scrollHeight > b.clientHeight + 1)};
}, sel);

async function seed(page) {
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/practice/stop').catch(() => {});
  await post(page, '/api/pregame/begin');
  await post(page, '/api/clock/toggle'); await new Promise(r => setTimeout(r, 1500)); await post(page, '/api/clock/toggle');
  await post(page, '/api/score', {team: 'home', delta: 1});
  await post(page, '/api/penalty/add', {team: 'home', number: 7, minutes: 2, double: false, name: '', misconduct: false});
  await post(page, '/api/timeout', {team: 'guest'}); await post(page, '/api/timeout/cancel');
}
// open the sheet of the first local row of a kind (wide view: tile, then Edit; the Verlauf page: the tile opens it)
async function openSheet(page, kind) {
  await page.click(`button.pbp-ev:visible:has(.pbp-${kind})`);
  if (await until(() => page.evaluate(() => !!document.querySelector('.pbp-actions .pbp-edit')), 600)) await page.click('.pbp-actions .pbp-edit');
  await page.waitForSelector('.vl-sheet');
}
const title = page => page.evaluate(() => document.querySelector('.vl-sheet h2').textContent);

async function run(browser, base, size, shotName) {
  const tag = `${size.w}x${size.h}`;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await seed(page);
  await page.reload(); await page.waitForSelector('#app[data-role]');
  check(await until(() => page.evaluate(() => document.querySelectorAll('button.pbp-ev, .pbp-ev').length >= 3)), `${tag}: the seeded rows are listed`);

  // ---- AC-D1 and AC-D2: the penalty sheet stages its changes ----
  await openSheet(page, 'penalty');
  const pen = (await rowsOf(page)).find(r => r.kind === 'penalty');
  const t0 = await title(page);
  await page.click('.vl-sheet .vl-steps button:nth-child(4)');
  check(await page.evaluate(() => !!document.querySelector('.vl-sheet')), `${tag} AC-D1: +10 s keeps the sheet open`);
  check((await rowsOf(page)).find(r => r.id === pen.id).gs === pen.gs, `${tag} AC-D1: +10 s changes nothing until Speichern`);
  const t1 = await title(page);
  check(t1 !== t0 && /00:1[0-9]$/.test(t1), `${tag} AC-D1: the header shows the resulting time ("${t0}" -> "${t1}")`);
  await page.click('.vl-sheet .vl-swap');
  check((await rowsOf(page)).find(r => r.id === pen.id).side === 'home' && /Gast/.test(await title(page)), `${tag} AC-D1: Team tauschen is staged and the header shows the new team`);
  await page.fill('.vl-sheet .vl-num', '12');
  check(/#12/.test(await title(page)), `${tag} AC-D1: the header shows the new number`);
  check(await page.evaluate(() => { const a = document.querySelector('.vl-swap').getBoundingClientRect(), b = document.querySelector('.vl-numrow').getBoundingClientRect(); return b.top - a.bottom >= 6; }), `${tag} AC-D2: "Nummer (optional)" has room below Team tauschen`);
  await shot(page, `${shotName}-penalty`);
  check(Object.values(await fits(page, '.vl-sheet')).slice(0, 2).every(Boolean), `${tag}: the penalty sheet fits the screen without sideways overflow`);
  await page.click('.vl-sheet >> text=Abbrechen');
  check(await until(() => page.evaluate(() => !document.querySelector('.vl-sheet'))), `${tag} AC-D1: Abbrechen closes the sheet`);
  const after = (await rowsOf(page)).find(r => r.id === pen.id);
  check(after.gs === pen.gs && after.side === pen.side && after.n === pen.n, `${tag} AC-D1: Abbrechen discards every staged change`);
  await openSheet(page, 'penalty');
  await page.click('.vl-sheet .vl-steps button:nth-child(4)'); await page.click('.vl-sheet .vl-swap'); await page.fill('.vl-sheet .vl-num', '12');
  await page.click('.vl-sheet .vl-save');
  check(await until(async () => { const r = (await rowsOf(page)).find(x => x.id === pen.id); return r.gs === pen.gs + 10 && r.side === 'guest' && r.n === 12; }), `${tag} AC-D1: Speichern applies time, team and number together`);

  // ---- AC-D1 for goals ----
  await openSheet(page, 'goal');
  const goal = (await rowsOf(page)).find(r => r.kind === 'goal');
  await page.click('.vl-sheet .vl-swap'); await page.click('.vl-sheet .vl-steps button:nth-child(3)');
  check((await rowsOf(page)).find(r => r.id === goal.id).side === goal.side, `${tag} AC-D1: a goal's Team tauschen waits for Speichern`);
  await page.click('.vl-sheet .vl-save');
  check(await until(async () => (await rowsOf(page)).find(r => r.id === goal.id).side !== goal.side), `${tag} AC-D1: Speichern moves the goal`);

  // ---- AC-D3: a timeout has no player ----
  await openSheet(page, 'timeout');
  check(await page.evaluate(() => !document.querySelector('.vl-sheet .vl-num, .vl-sheet .vl-numrow')), `${tag} AC-D3: the timeout sheet has no number field`);
  await shot(page, `${shotName}-timeout`);
  await page.click('.vl-sheet >> text=Abbrechen');

  // ---- AC-T1 and AC-T2: the goalie key without a number ----
  const gkBtn = '.gk-btn:visible';
  await page.click(gkBtn); await page.waitForSelector('.gk-sheet');
  const names = await page.evaluate(() => [...document.querySelectorAll('.gk-sheet .btn-large')].map(b => b.textContent.trim()));
  check(JSON.stringify(names) === JSON.stringify(['Wechsel', 'Leeres Tor', 'Schließen']), `${tag} AC-T1: the goalie sheet offers Wechsel and Leeres Tor (${names})`);
  check(await page.evaluate(() => !document.querySelector('.gk-sheet input')), `${tag} AC-T1: no number field in the goalie sheet`);
  check(await page.evaluate(() => !/(^|[^0-9:])0([^0-9:]|$)|null|undefined|NaN/.test(document.querySelector('.gk-sheet .dialog-body').textContent.replace(/\d+\. Drittel \d\d:\d\d/, ''))), `${tag} AC-T2: no stray 0 (or null) in the goalie sheet`);
  await shot(page, `${shotName}-goalie`);
  await page.click('.gk-sheet .gk-change');
  check(await until(async () => (await rowsOf(page)).some(r => r.kind === 'goalie' && r.action === 'in' && r.n == null && r.back === false)), `${tag} AC-T1: Wechsel is logged without a number`);
  await page.click(gkBtn); await page.waitForSelector('.gk-sheet'); await page.click('.gk-sheet .gk-empty');
  check(await until(async () => (await rowsOf(page)).some(r => r.kind === 'goalie' && r.action === 'empty')), `${tag} AC-T1: Leeres Tor is logged`);
  check(await until(() => page.evaluate(() => /Tor leer/.test(document.querySelector('.gk-btn:not([hidden])')?.textContent || '') || [...document.querySelectorAll('.gk-btn')].some(b => /Tor leer/.test(b.textContent)))), `${tag} AC-T1: the key reads Tor leer while the net is empty`);
  await page.click(gkBtn); await page.waitForSelector('.gk-sheet');
  const names2 = await page.evaluate(() => [...document.querySelectorAll('.gk-sheet .btn-large')].map(b => b.textContent.trim()));
  check(JSON.stringify(names2) === JSON.stringify(['Zurück ins Tor', 'Schließen']), `${tag} AC-T1: while the net is empty the key is Zurück ins Tor (${names2})`);
  check(await page.evaluate(() => !/(^|[^0-9:])0([^0-9:]|$)|null|undefined|NaN/.test(document.querySelector('.gk-sheet .dialog-body').textContent.replace(/\d+\. Drittel \d\d:\d\d/, ''))), `${tag} AC-T2: no stray 0 (or null) while the net is empty`);
  await shot(page, `${shotName}-goalie-empty`);
  await page.click('.gk-sheet .gk-refill');
  check(await until(async () => (await rowsOf(page)).some(r => r.kind === 'goalie' && r.action === 'in' && r.back === true)), `${tag} AC-T1: Zurück ins Tor is logged as such`);
  check(await until(() => page.evaluate(() => [...document.querySelectorAll('.pbp-main')].some(e => e.textContent === 'Zurück ins Tor') && [...document.querySelectorAll('.pbp-main')].some(e => e.textContent === 'Torhüterwechsel'))), `${tag} AC-T1: the Verlauf says Torhüterwechsel and Zurück ins Tor`);

  // ---- AC-D4: a goalie change shows what happened ----
  await openSheet(page, 'goalie');
  const info = await page.evaluate(() => document.querySelector('.vl-sheet .vl-info')?.textContent || '');
  check(/Torhüterwechsel|Tor leer|Zurück ins Tor/.test(info) && /Heim|Gast/.test(info), `${tag} AC-D4: the goalie change sheet says what happened and for which team ("${info}")`);
  check(await page.evaluate(() => !document.querySelector('.vl-sheet .vl-num, .vl-sheet .vl-numrow')) && /\d\d:\d\d$/.test(await title(page)), `${tag} AC-D4: no player fields, the time is in the header`);
  await shot(page, `${shotName}-goalie-edit`);
  check(Object.values(await fits(page, '.vl-sheet')).slice(0, 2).every(Boolean), `${tag}: the goalie change sheet fits the screen without sideways overflow`);
  await page.click('.vl-sheet >> text=Abbrechen');
  check(errors.length === 0, `${tag}: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-dlg301-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of SIZES) await run(browser, base, size, `after-${size.w}x${size.h}`);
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
