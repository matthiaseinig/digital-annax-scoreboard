// #442 g2: a resumed game whose scoresheet holds another game is not linked (HoRelay.resumed, status "apart"). The relay chip
// in the tab bar says so, in amber, in German and English, at 1280x800 and 800x480; the bar still fits. Headless, against
// `serve --mock` on a private port; the relay status is answered by the test.
//
//   node tests/relay_apart_442_check.mjs [--url http://127.0.0.1:PORT]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
// The python of the server: $PYTHON, else "python".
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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const text = lang => JSON.parse(fs.readFileSync(path.join(ROOT, 'stadionuhr/web/i18n', `${lang}.json`), 'utf-8'))['horelay.apart'];
const RELAY = {paired: true, state: 'online', link: 'AbCd', since: null, peer: true, peer_offline: false, mode: 'preparation', error: null,
  retry_in_s: null, ended: null, clock_sync: 'ok', rtt_ms: 40, anchor_rev: 3, pending: 0, entries: []};

async function chip(browser, base, size, language, apart) {
  await fetch(base + '/api/config', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({language})});
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, deviceScaleFactor: 1, colorScheme: 'dark'});
  const page = await ctx.newPage();
  await page.route('**/api/light/hall', r => r.abort());
  await page.route('**/api/ho/relay/status', r => r.fulfill({json: {...RELAY, apart}}));
  await page.goto(`${base}/panel#start`);
  await page.waitForFunction(() => { const e = document.querySelector('.horelay-status'); return e && !e.hidden && e.title; }, null, {timeout: 15000});
  const m = await page.evaluate(() => {
    const e = document.querySelector('.horelay-status'), b = document.querySelector('#tabbar');
    return {label: e.getAttribute('aria-label'), tone: e.dataset.tone, overflow: b.scrollWidth > b.clientWidth + 1};
  });
  await ctx.close();
  return m;
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-apart442-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch();
  try {
    for (const language of ['de', 'en']) for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) {
      const tag = `${size.w}x${size.h} ${language}: `;
      const on = await chip(browser, base, size, language, true);
      check(on.label.includes(text(language)), tag + `the chip says the resumed game is not linked (${on.label})`);
      check(on.tone === 'warn', tag + `amber (${on.tone})`);
      check(!on.overflow, tag + 'the bar fits');
      const off = await chip(browser, base, size, language, false);
      check(!off.label.includes(text(language)) && off.tone === 'ok', tag + 'a linked game: no such line, green');
    }
  } catch (e) {
    failures.push(String(e && e.stack || e));
    console.error(e);
  } finally {
    await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('ok');
}
main();
