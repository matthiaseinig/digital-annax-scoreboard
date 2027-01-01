// On-screen keyboard in the kiosk (issue #100): Chromium on the Pi (labwc) does not always report its touchscreen as a coarse
// pointer, so the OSK in mode "auto" must follow ?kiosk=1, not only the pointer media query. A forced "off" still wins.
//
//   node tests/osk_kiosk_check.mjs [--url http://127.0.0.1:PORT]
// Exit code 1 on a finding. Needs playwright (NODE_PATH) and its chromium. Starts `python -m stadionuhr serve --mock` on a
// private port (or uses --url). The python of the server: $PYTHON, else "python".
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
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not come up');
}


const findings = [];
const check = (ok, msg) => { if (!ok) findings.push(msg); };

async function oskState(browser, base, query, mode) {
  // a mouse-only context: the pointer media query says "fine", like the Pi's Chromium may
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, hasTouch: false});
  const page = await ctx.newPage();
  if (mode) await page.addInitScript(m => localStorage.setItem('stadionuhr.panel.osk', JSON.stringify(m)), mode);
  await page.goto(`${base}/panel${query}#home`);
  await page.waitForSelector('#boot', {state: 'detached', timeout: 20000});
  const coarse = await page.evaluate(() => matchMedia('(any-pointer: coarse)').matches);
  // the osk module next to the page's own module script (versioned URL, the same instance the app uses)
  const on = await page.evaluate(async () => {
    const src = document.querySelector('script[type=module][src*="app.js"]').src;
    return (await import(new URL('osk.js', src).href)).oskEnabled();
  });
  await ctx.close();
  return {coarse, on};
}

async function main() {
  const {chromium} = loadPlaywright();
  let base = opt('--url'), srv = null, data = null, browser = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-osk-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  try {
    await waitUp(base);
    browser = await chromium.launch();
    const kiosk = await oskState(browser, base, '?kiosk=1', null);
    check(!kiosk.coarse, 'test setup: the context should report no coarse pointer');
    check(kiosk.on, 'kiosk with a fine pointer: the OSK is off in mode auto (issue #100)');
    const off = await oskState(browser, base, '?kiosk=1', 'off');
    check(!off.on, 'kiosk with the OSK forced off: it is still on');
    const desk = await oskState(browser, base, '', null);
    check(!desk.on, 'desktop browser with a mouse: the OSK is on in mode auto');
  } finally {
    if (browser) await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (findings.length) { for (const f of findings) console.log('FINDING: ' + f); process.exit(1); }
  console.log('osk kiosk: ok');
}
main().catch(e => { console.error(e); process.exit(1); });
