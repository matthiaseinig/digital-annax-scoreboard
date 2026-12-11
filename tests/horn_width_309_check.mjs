// Issue #309: HUPE (.g-horn) is double width where the top bar has room (1280x800) and normal width on a phone (360x740).
//   node tests/horn_width_309_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Real headless browser against `serve --mock` on a private port. Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
  for (const [w, h, double, tx] of [[1280, 800, true, true], [1280, 800, false, false], [360, 740, false, true], [390, 844, false, true]]) {
    const {ctx, page, errors} = await open(browser, base, w, h);
    if (!tx) { await post(page, '/api/config', {tx_enabled: false}); await page.reload(); await page.waitForSelector('#tabbar .g-horn-top'); await page.waitForSelector('#tabbar .chip-warn:not([hidden])'); }
    const m = await page.evaluate(() => { const r = e => e.getBoundingClientRect(); return {horn: r(document.querySelector('#tabbar .g-horn-top')).width, play: [...document.querySelectorAll('#tabbar .tb-play, #tabbar .vol-btn, #tabbar .shutdown-btn')].map(e => r(e).width).find(x => x > 0)}; });
    const ratio = m.horn / m.play;
    check(double ? Math.abs(ratio - 2) < 0.1 : Math.abs(ratio - 1) < 0.1, `AC2 ${w}x${h}${tx ? '' : ' TX aus'}: .g-horn is ${double ? 'double' : 'normal'} width (${m.horn.toFixed(0)} vs ${m.play.toFixed(0)})`);
    if (!tx) check(await page.evaluate(() => [...document.querySelectorAll('#tabbar .chip-warn span:not(.icon)')].some(e => e.offsetWidth > 0)), `AC2 ${w}x${h} TX aus: the warning text shows`);
    check(errors.length === 0, `AC2 ${w}x${h}: no page errors`);
    await shot(page, `horn-${w}x${h}${tx ? '' : '-txaus'}`);
    await ctx.close();
  }
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-horn309-data-'));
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
