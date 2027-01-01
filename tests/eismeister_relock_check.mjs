// "Gerät koppeln" > Eismeister asks for the PIN and locks the admin session again when the code closes (issue #66). Starts
// `python -m stadionuhr serve --mock` on a private port (or uses --url) and drives it in a real browser at 1280x800:
// unlock through the dialog, then close the code with the X, the backdrop and "Schliessen": /api/session is operator each time;
// an admin who was unlocked before stays unlocked.
//
//   node tests/eismeister_relock_check.mjs [--url http://127.0.0.1:PORT]
// Exit code 1 on a finding. Needs playwright (NODE_PATH) and its chromium. The python of the server: $PYTHON, else "python".
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {drainPipes} from './drain_pipes.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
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

async function main() {
  const {chromium} = loadPlaywright();
  let base = opt('--url'), srv = null, browser = null;
  const bad = [];
  try {
    if (!base) {
      const port = await freePort();
      const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-relock-data-'));
      srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
        {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
      drainPipes(srv);
      base = `http://127.0.0.1:${port}`;
    }
    for (let i = 0; i < 100; i++) { try { await fetch(base + '/api/session'); break; } catch { await new Promise(r => setTimeout(r, 200)); } }
    browser = await chromium.launch();
    const role = page => page.evaluate(() => fetch('/api/session').then(r => r.json()).then(s => s.role));
    const openCode = async (page, pin) => {
      await page.click('.device-pair-btn');
      await page.click('.pair-eismeister');
      if (pin) {
        await page.waitForSelector('.pin-pad');
        for (const d of '0000') await page.click(`.keypad .key:text-is("${d}")`);
        await page.click('.keypad .btn-blue');
      }
      await page.waitForSelector('.dialog-trainer-pair .tpair-qr svg', {timeout: 5000});
    };
    for (const how of ['x', 'backdrop', 'close']) {
      const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, colorScheme: 'dark'});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      await page.goto(`${base}/panel#eismeister`);
      await page.waitForSelector('.device-pair-btn');
      if (await role(page) !== 'operator') bad.push(`${how}: not operator at the start`);
      await openCode(page, true);
      if (await role(page) !== 'admin') bad.push(`${how}: not admin while the code is shown`);
      if (how === 'x') await page.click('.dialog-trainer-pair .dialog-x');
      else if (how === 'backdrop') await page.mouse.click(3, 3);
      else await page.click('.dialog-trainer-pair .tpair-actions .btn:last-child');
      await page.waitForSelector('.dialog-trainer-pair', {state: 'detached'});
      await page.waitForTimeout(500);
      const after = await role(page);
      if (after !== 'operator') bad.push(`${how}: session is ${after} after closing, expected operator`);
      console.log(`${after === 'operator' ? 'ok  ' : 'FAIL'} relock after ${how}`);
      await ctx.close();
    }
    // an admin unlocked before stays unlocked
    const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, colorScheme: 'dark'});
    await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
    const page = await ctx.newPage();
    await page.goto(`${base}/panel#eismeister`);
    await page.waitForSelector('.device-pair-btn');
    await page.evaluate(() => fetch('/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})}));
    await page.reload();
    await page.waitForSelector('.device-pair-btn');
    await openCode(page, false);
    await page.click('.dialog-trainer-pair .dialog-x');
    await page.waitForSelector('.dialog-trainer-pair', {state: 'detached'});
    await page.waitForTimeout(500);
    const kept = await role(page);
    if (kept !== 'admin') bad.push(`an admin unlocked before is ${kept} after closing the code`);
    console.log(`${kept === 'admin' ? 'ok  ' : 'FAIL'} an admin unlocked before stays admin`);
    await ctx.close();
  } finally {
    if (browser) await browser.close();
    if (srv) srv.kill('SIGTERM');
  }
  if (bad.length) { console.log(bad.join('\n')); process.exit(1); }
}
main().catch(e => { console.error(e); process.exit(1); });
