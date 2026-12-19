// The pregame page polls /api/light/status while it shows (3 s). Leaving the Spiel page must stop it, also after several visits.
// Prints JSON {onGame, afterLeave, afterVisits, errors}; exit 1 when the poll leaks. Needs playwright (global) and chromium.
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
  throw new Error('playwright not found');
}
const {chromium} = loadPlaywright();
const freePort = () => new Promise(res => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const port = await freePort();
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-poll-'));
const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
  {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'ignore']});
let browser, out = {}, bad = true;
try {
  for (let i = 0; i < 100; i++) { try { await fetch(`http://127.0.0.1:${port}/api/state`); break; } catch { await sleep(200); } }
  browser = await chromium.launch();
  const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
  let n = 0;
  const errors = [];
  page.on('request', r => { if (r.url().includes('/api/light/status')) n++; });
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`http://127.0.0.1:${port}/panel#game`);
  await sleep(1500);
  n = 0; await sleep(7000); const onGame = n;
  await page.evaluate(() => { location.hash = '#sound'; });
  await sleep(1000); n = 0; await sleep(7000); const afterLeave = n;
  for (let i = 0; i < 4; i++) { await page.evaluate(() => { location.hash = '#game'; }); await sleep(300); await page.evaluate(() => { location.hash = '#more'; }); await sleep(300); }
  await sleep(1000); n = 0; await sleep(7000); const afterVisits = n;
  out = {onGame, afterLeave, afterVisits, errors};
  bad = !(onGame >= 1 && afterLeave === 0 && afterVisits === 0) || errors.length > 0;
} finally {
  if (browser) await browser.close();
  srv.kill('SIGTERM');
  await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
  fs.rmSync(data, {recursive: true, force: true});
}
console.log(JSON.stringify(out));
process.exit(bad ? 1 : 0);
