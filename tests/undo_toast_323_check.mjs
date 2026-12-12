// Issue #323: the undo notice after a game event (automatic penalty release, goalie change) is a small toast that hides itself, in a real
//   headless browser against `serve --mock` on a private port. The notice is found by behaviour: a visible [role=status] holding a "Rückgängig" key.
//   AC1  every undo notice (release, goalie change) is gone by itself after about 6 s; the same release does not come back after a page switch,
//        a new release shows again
//   AC2  the notice is a compact toast (at most 64 px high, 380 px wide) and covers neither the clock nor a key of the page
//   AC3  Rückgängig is a tap until it hides, and the tap really undoes the event
//   node tests/undo_toast_323_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };


const SIZES = [{w: 800, h: 480}, {w: 1280, h: 800}, {w: 390, h: 844}];
const TOAST = () => [...document.querySelectorAll('[role=status]')].find(e => e.getClientRects().length && [...e.querySelectorAll('button')].some(b => /Rückgängig|Undo/i.test(b.textContent)));
const box = page => page.evaluate(() => {
  const e = [...document.querySelectorAll('[role=status]')].find(x => x.getClientRects().length && [...x.querySelectorAll('button')].some(b => /Rückgängig|Undo/i.test(b.textContent)));
  if (!e) return null;
  const r = e.getBoundingClientRect(), tb = document.querySelector('.tabbar').getBoundingClientRect().bottom, hit = [...document.querySelectorAll('.tk-clock, .page-game button, .page-pen button')].filter(b => !e.contains(b) && b.getClientRects().length).filter(b => {
    const q = b.getBoundingClientRect(); return q.width > 0 && q.top >= tb - 1 && q.left < r.right && q.right > r.left && q.top < r.bottom && q.bottom > r.top; }).length;
  return {w: r.width, h: r.height, hit, inside: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight};
});
const lastRelease = page => page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => s.last_release));
async function release(page, number = 7) {   // a goal against home releases the 2 min penalty of home
  await post(page, '/api/penalty/add', {team: 'home', number, minutes: 2, double: false, name: '', misconduct: false});
  await post(page, '/api/score', {team: 'guest', delta: 1});
}

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(800);

  // the release notice
  await release(page);
  await page.waitForFunction(() => [...document.querySelectorAll('[role=status]')].some(e => e.getClientRects().length && /Rückgängig|Undo/i.test(e.textContent)), null, {timeout: 5000}).catch(() => {});
  const b = await box(page);
  check(!!b, `${tag} AC1: the release notice appears`);
  if (b) {
    check(b.h <= 64 && b.w <= 380 && b.inside, `${tag} AC2: the release notice is a compact toast inside the window (${b.w.toFixed(0)} x ${b.h.toFixed(0)} px)`);
    check(b.hit === 0, `${tag} AC2: the release notice covers neither the clock nor a key (${b.hit} overlaps)`);
  }
  await shot(page, `release-${tag}`);
  await page.waitForTimeout(4500);
  check(!!(await box(page)), `${tag} AC3: still there (Rückgängig tappable) after 4.5 s`);
  await page.waitForTimeout(2800);
  check(!(await box(page)), `${tag} AC1: the release notice hides itself after about 6 s`);
  await page.evaluate(() => { location.hash = '#pen'; }); await page.waitForTimeout(600);
  await page.evaluate(() => { location.hash = '#game'; }); await page.waitForTimeout(600);
  check(!(await box(page)), `${tag} AC1: the same release does not come back after a page switch`);

  // a new release shows again; the tap undoes it
  await release(page, 8);
  await page.waitForTimeout(700);
  check(!!(await box(page)), `${tag} AC1: a new release shows the notice again`);
  check(!!(await lastRelease(page)), `${tag}: there is a release to undo`);
  await page.evaluate(() => { const e = [...document.querySelectorAll('[role=status]')].find(x => [...x.querySelectorAll('button')].some(b => /Rückgängig|Undo/i.test(b.textContent))); [...e.querySelectorAll('button')].find(b => /Rückgängig|Undo/i.test(b.textContent)).click(); });
  await page.waitForTimeout(600);
  check(!(await lastRelease(page)), `${tag} AC3: the tap on Rückgängig undid the release`);
  check(!(await box(page)), `${tag} AC3: the notice is gone after the tap`);

  // the goalie change notice
  await page.click('.g-home .g-gk'); await page.waitForSelector('.gk-sheet .gk-change');
  await page.click('.gk-sheet .gk-change'); await page.waitForTimeout(600);
  const g = await box(page);
  check(!!g, `${tag} AC1: the goalie change notice appears`);
  if (g) check(g.h <= 64 && g.w <= 380 && g.hit === 0 && g.inside, `${tag} AC2: the goalie notice is compact and covers nothing (${g.w.toFixed(0)} x ${g.h.toFixed(0)} px, ${g.hit} overlaps)`);
  await shot(page, `goalie-${tag}`);
  await page.waitForTimeout(7000);
  check(!(await box(page)), `${tag} AC1: the goalie notice hides itself after about 6 s`);
  check(errors.length === 0, `${tag}: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-undo323-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of SIZES) await run(browser, base, size);
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  if (failures.length) { console.error(`\n${failures.length} failure(s)`); process.exit(1); }
  console.log('\nall checks passed');
}
main().catch(e => { console.error(e); process.exit(1); });
