// The pairing code field of Admin > System > Bildschirme takes a code typed with a separator (issue #460 AC2),
// web/panel/admin-signage.js.
//   node tests/signage_code_460_check.mjs
// Real headless browser against the real app on a private port with a fake screen on 127.0.0.1 (signage_code_460_serve.py).
// Types ABCD-2345 and abcd 2345 into the code field: the field holds all of it (no cut at 8 characters) and "Koppeln" sends
// a code that the screen accepts (the server drops the separator). Exit code 1 on a finding.
// Needs playwright (NODE_PATH); python: $PYTHON.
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
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
const sleep = ms => new Promise(r => setTimeout(r, ms));
let bad = 0;
const check = (ok, what) => { console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`); if (!ok) bad++; };

const data = fs.mkdtempSync(path.join(os.tmpdir(), 'signage-code-460-'));
const port = await freePort();
const srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests', 'signage_code_460_serve.py'), String(port), data],
  {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['pipe', 'pipe', 'inherit']});
let out = '';
srv.stdout.on('data', d => { out += d; });
const base = `http://127.0.0.1:${port}`;
let browser;
try {
  const t0 = Date.now();
  while (!out.includes('READY')) { if (Date.now() - t0 > 30000) throw new Error('server not ready'); await sleep(100); }
  browser = await loadPlaywright().chromium.launch({headless: true});
  const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
  await page.goto(`${base}/`);
  await page.request.post(`${base}/api/admin/unlock`, {data: {pin: '0000'}});
  await page.goto(`${base}/#admin/system`);
  await page.reload();
  await page.waitForSelector('#signage-card', {timeout: 10000});
  const inputs = page.locator('#signage-card input');
  for (const typed of ['ABCD-2345', 'abcd 2345']) {
    await inputs.nth(0).fill('10.0.0.9');
    await inputs.nth(2).fill('Eingang');
    await inputs.nth(1).click();
    await inputs.nth(1).fill('');
    await page.keyboard.type(typed);
    const held = await inputs.nth(1).inputValue();
    check(held === typed, `the code field holds "${typed}" (got "${held}")`);
    if (typed === 'ABCD-2345') {
      await page.locator('#signage-card button', {hasText: 'Koppeln'}).click();
      for (let i = 0; i < 30 && !(await page.locator('#signage-card .device-row').count()); i++) await sleep(100);
      check((await page.locator('#signage-card .device-row').count()) === 1, 'the screen is paired with the typed separator');
      srv.stdin.write('DUMP\n');
      for (let i = 0; i < 30 && !out.includes('CODES'); i++) await sleep(100);
      check(out.includes('CODES ["ABCD2345"]'), 'the screen received the code without the separator');
    }
  }
} finally {
  if (browser) await browser.close();
  srv.stdin.end();
  await Promise.race([new Promise(r => srv.on('exit', r)), sleep(5000)]);
  srv.kill();
  fs.rmSync(data, {recursive: true, force: true});
}
process.exit(bad ? 1 : 0);
