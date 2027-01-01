// Issue #407: in a laptop window (1366x768, 1366x650) no key is cut off.
//   AC1: every dialog with a confirm row (Uhr stellen, Strafe, Team, Spielmodus, a question) shows that row completely, also with the on-screen keyboard.
//   AC2: on Spiel (running, stopped, tied at the end) and Vor dem Spiel every key is completely inside the window and no key overlaps another.
//   German and English. Real headless browser against `serve --mock` on a private port.
//   node tests/laptop_fit_407_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {post, postTo} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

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
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const SIZES = [[1366, 768], [1366, 650]];

async function open(browser, base, w, h, lang, osk) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}});
  await ctx.addInitScript(o => { try { localStorage.setItem('stadionuhr.panel.osk', JSON.stringify(o)); } catch { /* none */ } }, osk);
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/disco', {active: false});
  await post(page, '/api/config', {language: lang});   // the panel's language is the server's, not the browser's
  return {ctx, page, errors};
}
async function toGame(page, st) {
  await post(page, '/api/reset');
  if (st !== 'pregame') await post(page, '/api/pregame/begin');
  if (st === 'ready') { await page.goto(`${base0}/panel#game`); await page.reload(); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(700); return; }   // faceoff not yet: the clock dialog also asks what the board shows until the start
  if (st === 'pregame') { await page.goto(`${base0}/panel#game`); await page.reload(); await page.waitForSelector('.page-pregame:not([hidden])'); await page.waitForTimeout(500); return; }
  await post(page, '/api/clock/start'); await page.waitForTimeout(1200);
  if (st === 'stopped') await post(page, '/api/clock/stop');
  if (st === 'tied') { await post(page, '/api/clock/stop'); for (const p of ['end', 'next', 'end', 'next', 'end']) await post(page, '/api/period/' + p); }
  await page.goto(`${base0}/panel#game`); await page.reload(); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(700);
}
let base0 = '';

// the confirm row of the top dialog: whole inside the window, and not hidden behind the edge of the dialog's own scroll area
const confirmRow = (page, rowSel) => page.evaluate(rowSel => {
  const dlg = [...document.querySelectorAll('#dialog-root .dialog')].pop();
  if (!dlg) return {none: true};
  const row = [...dlg.querySelectorAll(rowSel)].filter(e => e.getClientRects().length > 0).pop();
  if (!row) return {noRow: true};
  const body = dlg.querySelector('.dialog-body'), br = body.getBoundingClientRect();
  const btns = [...row.querySelectorAll('button')].filter(b => b.getClientRects().length > 0);
  const bad = btns.map(b => ({t: b.textContent.trim().slice(0, 20), r: b.getBoundingClientRect()}))
    .filter(x => x.r.top < br.top - 0.5 || x.r.bottom > br.bottom + 0.5 || x.r.bottom > innerHeight + 0.5 || x.r.top < -0.5 || x.r.right > innerWidth + 0.5 || x.r.left < -0.5);
  const d = dlg.getBoundingClientRect();
  return {n: btns.length, bad: bad.map(x => `${x.t} ${Math.round(x.r.top)}..${Math.round(x.r.bottom)}`), dlgInside: d.top >= -0.5 && d.bottom <= innerHeight + 0.5, ih: innerHeight, scrolls: body.scrollHeight > body.clientHeight + 1};
}, rowSel);
// every visible key of the page: completely inside the window, no two overlap
const keysOf = (page, root) => page.evaluate(sel => {
  const vis = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden' && !e.closest('[hidden]');
  const r = [...document.querySelectorAll(sel)].find(vis);
  const keys = [...r.querySelectorAll('button')].filter(b => vis(b) && !b.disabled === !b.disabled).map(b => ({t: (b.getAttribute('aria-label') || b.textContent).trim().slice(0, 20) || b.className, r: b.getBoundingClientRect()}))
    .filter(k => k.r.width > 0 && k.r.height > 0);
  const out = keys.filter(k => k.r.top < -0.5 || k.r.left < -0.5 || k.r.bottom > innerHeight + 0.5 || k.r.right > innerWidth + 0.5).map(k => `${k.t} ${Math.round(k.r.top)}..${Math.round(k.r.bottom)}`);
  const over = [];
  for (let i = 0; i < keys.length; i++) for (let j = i + 1; j < keys.length; j++) {
    const a = keys[i].r, b = keys[j].r;
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) over.push(`${keys[i].t} x ${keys[j].t}`);
  }
  return {n: keys.length, out, over, ih: innerHeight};
}, root);

const ACT = '.dialog-actions';
const DIALOGS = [   // name, opening key, game state, row that confirms (the penalty dialog confirms with its length keys)
  ['clock-ready', '.tk-setclock', 'ready', ACT],
  ['clock', '.tk-setclock', 'running', ACT],
  ['penalty', '.g-penalty', 'running', '.pen-kinds'],
  ['team', '.g-slab', 'running', ACT],
  ['mode', '.g-gamemode', 'running', ACT],
  ['question', '.g-period', 'running', ACT],
];

async function run(browser) {
  for (const lang of ['de', 'en']) for (const [w, h] of SIZES) {
    const tag0 = `${lang} ${w}x${h}`;
    for (const [name, sel, st, rowSel] of DIALOGS) for (const osk of ['off', 'on']) {
      if (osk === 'on' && !['team', 'clock'].includes(name)) continue;
      const {ctx, page, errors} = await open(browser, base0, w, h, lang, osk);
      const tag = `${tag0} ${name}${osk === 'on' ? ' with the on-screen keyboard' : ''}`;
      await toGame(page, st);
      check(await page.evaluate(() => document.documentElement.lang) === lang, `${tag}: the panel speaks ${lang}`);
      await page.locator(sel).first().click();
      await page.waitForSelector('#dialog-root .dialog'); await page.waitForTimeout(600);
      if (osk === 'on') { const inp = page.locator('#dialog-root .dialog input').first(); if (await inp.count()) { await inp.focus(); await page.waitForTimeout(400); } }
      const c = await confirmRow(page, rowSel);
      check(!c.none && !c.noRow && c.n > 0 && c.bad.length === 0, `AC1 ${tag}: the confirm row is completely visible (${JSON.stringify(c)})`);
      await shot(page, `dlg-${name}${osk === 'on' ? '-osk' : ''}-${lang}-${w}x${h}`);
      check(errors.length === 0, `${tag}: no page errors ${errors.join('|')}`);
      await ctx.close();
    }
    for (const st of ['running', 'stopped', 'tied', 'pregame']) {
      const {ctx, page, errors} = await open(browser, base0, w, h, lang, 'off');
      await toGame(page, st);
      check(await page.evaluate(() => document.documentElement.lang) === lang, `${tag0} ${st}: the panel speaks ${lang}`);
      const k = await keysOf(page, st === 'pregame' ? '.page-pregame' : '.page-game');
      const tag = `${tag0} ${st}`;
      check(k.n > 0 && k.out.length === 0, `AC2 ${tag}: every key is completely inside the window (${k.n} keys, out: ${k.out.join(', ')})`);
      check(k.over.length === 0, `AC2 ${tag}: no key overlaps another (${k.over.join(', ')})`);
      await shot(page, `page-${st}-${lang}-${w}x${h}`);
      check(errors.length === 0, `${tag}: no page errors ${errors.join('|')}`);
      await ctx.close();
    }
  }
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-fit407-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  base0 = base;
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser);
    await postTo(base, '/api/reset').catch(() => {});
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
