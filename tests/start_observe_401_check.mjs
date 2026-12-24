// Issue #401: the Start page is left while it still loads, so its elements are gone when the load ends: ResizeObserver.observe must not get
// one of them (AC1), and after the page is opened again the tile rows still follow a size change (AC2). Real headless browser, mock server.
//   node tests/start_observe_401_check.mjs     prints one JSON object. Needs playwright (NODE_PATH), PYTHON.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });

const port = await freePort();
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'start401-'));
const srv = spawn(process.env.PYTHON || 'python3', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
  {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
const base = `http://127.0.0.1:${port}`;
let browser = null;
try {
  for (let i = 0; ; i++) { try { await fetch(base + '/api/state'); break; } catch (e) { if (i > 200) throw e; await new Promise(r => setTimeout(r, 100)); } }
  browser = await loadPlaywright().chromium.launch();
  const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  let release, asked;
  const held = new Promise(r => { release = r; }), waiting = new Promise(r => { asked = r; });
  await page.route('**/api/presets', async route => { asked(); await held; await route.continue(); });
  await page.goto(`${base}/panel#start`);
  await waiting;
  await page.evaluate(() => { location.hash = '#game'; });
  await page.waitForSelector('.page-start', {state: 'detached'});
  const answered = page.waitForResponse('**/api/presets');
  release();
  await answered;
  await page.waitForTimeout(500);
  await page.unroute('**/api/presets');
  await page.evaluate(() => { location.hash = '#start'; });
  await page.waitForSelector('.tile-grid-start .tile');
  const rows = () => page.evaluate(() => document.querySelector('.tile-grid-start').style.getPropertyValue('--tile-row'));
  await page.waitForTimeout(300);
  const before = await rows();
  await page.setViewportSize({width: 1280, height: 620});
  await page.waitForTimeout(300);
  console.log(JSON.stringify({errors, before, after: await rows()}));
} finally {
  if (browser) await browser.close();
  srv.kill('SIGTERM');
  await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
  fs.rmSync(data, {recursive: true, force: true});
}
