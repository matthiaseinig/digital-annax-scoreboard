// Issue #371: the open update is a clear hint on the Start page and the pregame. AC1 hint text, AC2 one tap to the install (blocked: says why), AC3 no hint with a running game or on the game page, AC4 none when current or unknown.
//   node tests/update_hint_371_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Real headless browser against `serve --mock` on a private port. Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const SIZES = [[1280, 800], [800, 480], [390, 844]];
const NEWER = {available: true, current: {version: 'v1.9.2'}, latest: {ref: 'v1.9.4', sha: 'abc123', notes: ''}, checked_at: 1, error: null, game_on_board: false};


async function open(browser, base, w, h, answer, hash = '#start') {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  await ctx.route('**/api/system/update', r => (r.request().method() === 'GET' ? (answer ? r.fulfill({json: answer}) : r.fulfill({status: 500, body: 'x'})) : r.continue()));
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset');
  await page.goto(`${base}/panel${hash}`); await page.reload(); await page.waitForSelector('#app[data-role]');
  return {ctx, page, errors};
}
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const hint = page => page.evaluate(() => { const b = document.querySelector('.update-banner.update-hint'); return b && !b.hidden && b.offsetWidth > 0 ? b.textContent.replace(/\s+/g, ' ').trim() : null; });
const READY = 'Update v1.9.4 bereit, jetzt installieren (dauert etwa 3 Minuten)';

async function run(browser, base) {
  for (const [w, h] of SIZES) {
    const tag = `${w}x${h}`;
    // AC1 + AC2 (ready): Start page
    {
      const {ctx, page, errors} = await open(browser, base, w, h, NEWER);
      check(await until(async () => (await hint(page) || '').startsWith(READY)), `AC1 ${tag}: the Start page shows "${READY}"`);
      await shot(page, `start-ready-${tag}`);
      check(await page.evaluate(() => { const b = document.querySelector('.update-hint button'); const r = b.getBoundingClientRect(); return r.height >= 40 && r.right <= innerWidth; }), `AC2 ${tag}: the install key is a full-size tap target inside the screen`);
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `AC1 ${tag}: no sideways overflow`);
      await page.click('.update-hint button');
      check(await until(() => page.evaluate(() => location.hash === '#admin/system/update')), `AC2 ${tag}: one tap leads to the update install (PIN pad or card)`);
      check(errors.length === 0, `${tag}: no page errors (${errors.join('; ')})`);
      await ctx.close();
    }
    // AC1: pregame (fresh board of a picked mode)
    {
      const {ctx, page} = await open(browser, base, w, h, NEWER, '#game');
      await page.waitForSelector('.page-pregame:not([hidden])').catch(() => {});
      check(await until(async () => (await hint(page) || '').startsWith(READY)), `AC1 ${tag}: the pregame shows the hint`);
      await shot(page, `pregame-ready-${tag}`);
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `AC1 ${tag}: pregame without sideways overflow`);
      await ctx.close();
    }
    // AC2 (blocked): a game on the board, clock stopped
    {
      const {ctx, page} = await open(browser, base, w, h, NEWER);
      await post(page, '/api/pregame/begin'); await post(page, '/api/clock/start'); await post(page, '/api/clock/stop');   // not pristine: a game on the board
      check(await until(async () => /Neues Spiel/.test(await hint(page) || '') && /Spiel beenden/.test(await hint(page) || '')), `AC2 ${tag}: a game on the board says why and names Neues Spiel / Spiel beenden`);
      check(await page.evaluate(() => !document.querySelector('.update-hint button') && !/null/.test(document.querySelector('.update-hint').textContent)), `AC2 ${tag}: no install key while blocked`);
      await shot(page, `start-blocked-${tag}`);
      // AC3: the running game: no hint on Start, none on the game page
      await post(page, '/api/clock/start');
      check(await until(async () => (await hint(page)) === null), `AC3 ${tag}: no hint on Start while the clock runs`);
      await page.goto(`${base}/panel#game`); await page.reload(); await page.waitForSelector('#app[data-role]');
      await new Promise(r => setTimeout(r, 400));
      check((await hint(page)) === null, `AC3 ${tag}: no hint on the live game page`);
      await post(page, '/api/clock/stop');
      await new Promise(r => setTimeout(r, 600));
      check((await hint(page)) === null, `AC3 ${tag}: no hint on the game page with a game on the board`);
      await ctx.close();
    }
  }
  // AC4: current, unknown (no answer), no newer release
  for (const [name, answer] of [['current', {...NEWER, available: false, latest: {ref: 'v1.9.2', sha: 'x'}}], ['unknown', null], ['never checked', {available: false, latest: null, checked_at: null, error: 'offline'}]]) {
    const {ctx, page} = await open(browser, base, 1280, 800, answer);
    await new Promise(r => setTimeout(r, 800));
    check((await hint(page)) === null, `AC4: no hint when ${name}`);
    await ctx.close();
  }
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-hint371-data-'));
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
