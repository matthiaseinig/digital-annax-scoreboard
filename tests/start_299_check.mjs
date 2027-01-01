// Issue #299 (Start page): AC-S1 Beenden in the "läuft gerade" banner, AC-S2 HUPE twice as wide in the top bar (8 px less from 701 to 900 px, #410), AC-S3 the Eisplan card's title row opens the Eisplan view.
//   node tests/start_299_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Real headless browser against `serve --mock` on a private port. Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const until = async (fn, ms = 5000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const SIZES = [[1280, 800], [1920, 1080], [800, 480], [390, 844]];

async function open(browser, base, w, h) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/disco', {active: false});
  await page.reload(); await page.waitForSelector('.page-start');
  return {ctx, page, errors};
}
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

async function run(browser, base) {
  // AC-S1
  {
    const {ctx, page, errors} = await open(browser, base, 1280, 800);
    check(await page.evaluate(() => !document.querySelector('.resume-running .resume-end') || document.querySelector('.resume-running').hidden), 'AC-S1: no banner and no Beenden key while nothing runs');
    await post(page, '/api/disco', {active: true, kind: 'free'});
    check(await until(() => page.evaluate(() => { const b = document.querySelector('.resume-running .resume-end'); return b && !b.hidden && b.offsetWidth > 0 && b.textContent.trim() === 'Beenden'; })), 'AC-S1: the "läuft gerade" banner has a Beenden key next to Öffnen');
    await shot(page, 'after-s1-banner-1280x800');
    await page.click('.resume-running .resume-end');
    await page.click('.dialog-small .dialog-actions .btn-danger');   // #307: Beenden asks first
    check(await until(() => page.evaluate(() => document.querySelector('.resume-running').hidden)), 'AC-S1: Beenden makes the banner disappear');
    check(await page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => !s.disco?.active)), 'AC-S1: the server mode is ended');
    check(await page.evaluate(() => location.hash === '#start'), 'AC-S1: the operator stays on the Start page');
    check(errors.length === 0, `AC-S1: no page errors (${errors.join('; ')})`);
    await ctx.close();
  }
  // AC-S2
  for (const [w, h] of SIZES) {
    const {ctx, page} = await open(browser, base, w, h);
    await post(page, '/api/disco', {active: true, kind: 'free'}); await page.waitForSelector('.resume-running:not([hidden])');
    const m = await page.evaluate(() => {
      const r = e => { const b = e.getBoundingClientRect(); return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height}; };
      const bar = [...document.querySelectorAll('#tabbar button, #tabbar .tab-clock')].filter(e => e.offsetWidth > 0);
      return {horn: r(document.querySelector('#tabbar .g-horn-top')), vol: r(document.querySelector('#tabbar .tb-play')), all: bar.map(r), vw: innerWidth, vh: innerHeight, sw: document.documentElement.scrollWidth};
    });
    const tag = `${w}x${h}`;
    const want = w <= 700 ? 1 : 2;   // #309: a phone keeps the normal key
    const trim = w > 700 && w <= 900 ? 8 : 0;   // #410: the 800x480 bar gives up 8 px of HUPE so the hall light key stays
    check(Math.abs(m.horn.w - (m.vol.w * want - trim)) < 1.5 && Math.abs(m.horn.h - m.vol.h) < 1, `AC-S2 ${tag}: HUPE is ${want === 1 ? 'as wide as the other keys' : trim ? 'twice as wide less 8 px' : 'twice as wide'} (${m.horn.w.toFixed(0)} vs ${m.vol.w.toFixed(0)}) and as tall as the other keys`);
    const inside = m.all.every(b => b.l >= -0.5 && b.r <= m.vw + 0.5 && b.t >= -0.5 && b.b <= m.vh + 0.5);
    let overlap = false;
    for (let i = 0; i < m.all.length; i++) for (let j = i + 1; j < m.all.length; j++) { const a = m.all[i], b = m.all[j]; if (a.l < b.r - 0.5 && b.l < a.r - 0.5 && a.t < b.b - 0.5 && b.t < a.b - 0.5) overlap = true; }
    check(inside && !overlap && m.sw <= m.vw, `AC-S2 ${tag}: no top bar key is pushed off, clipped or overlapped, the page has no horizontal overflow`);
    await shot(page, `after-s2-${tag}`);
    await ctx.close();
  }
  // AC-S3
  for (const [w, h] of SIZES) {
    const {ctx, page} = await open(browser, base, w, h);
    await page.waitForSelector('.start-eis-head');
    const box = await page.evaluate(() => { const b = document.querySelector('.start-eis-head').getBoundingClientRect(); return b.width > 0 && b.right <= innerWidth + 0.5; });
    await page.click('.start-eis-head .start-eis-title');
    check(box && await until(() => page.evaluate(() => location.hash === '#eisplan' && !!document.querySelector('.page-eisplan'))), `AC-S3 ${w}x${h}: tapping the Eisplan card's title row switches to the Eisplan view`);
    if (w === 1280) await shot(page, 'after-s3-eisplan-view');
    await ctx.close();
  }
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-start299-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser, base);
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
