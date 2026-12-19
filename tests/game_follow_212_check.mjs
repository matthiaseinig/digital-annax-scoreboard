// Issue #212: the Spiel page follow-ups. AC1 a mode without timeouts says so on the disabled key, AC2 at 800x480 "Auszeit" and "Tor leer" keep air to the key's border or
// fall back to the icon, AC3 the goalie key without a number has an aria-label that reads as a sentence (de and en). AC4 (the clock key's 55 px) is pinned by tests/touch_audit.mjs.
//   node tests/game_follow_212_check.mjs [--url http://127.0.0.1:PORT]     Real headless browser against `serve --mock` on a private port. Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
  throw new Error('server did not start');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const post = (base, p, body = {}) => fetch(base + p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}).then(r => r.status);

async function open(browser, base, w, h) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('.page-game:not([hidden]) .g-timeout');
  return {ctx, page, errors};
}
// what the key shows, for a key whose label is a span after an icon: the visible text, and the air between its content and its border
const keyView = (page, sel) => page.evaluate(s => {
  const b = document.querySelector(`.page-game:not([hidden]) ${s}`), cs = getComputedStyle(b), r = b.getBoundingClientRect();
  const parts = [...b.children].filter(e => e.getClientRects().length > 0);
  const l = Math.min(...parts.map(e => e.getBoundingClientRect().left)), rt = Math.max(...parts.map(e => e.getBoundingClientRect().right));
  const label = [...b.children].find(e => e.tagName === 'SPAN' && !e.classList.contains('icon'));
  return {text: label && label.getClientRects().length ? label.textContent : '', aria: b.getAttribute('aria-label'), left: l - r.left, right: r.right - rt, padL: parseFloat(cs.paddingLeft), padR: parseFloat(cs.paddingRight)};
}, sel);

async function run(browser, base) {
  // AC1: a mode without timeouts (U11 Kleinfeld), wide key
  await post(base, '/api/reset'); await post(base, '/api/preset', {key: 'DEB_U11_A'}); await post(base, '/api/pregame/begin');
  {
    const {ctx, page, errors} = await open(browser, base, 1280, 800);
    const v = await keyView(page, '.g-home .g-timeout');
    check(/^Keine Auszeit$/.test(v.text), `AC1 1280x800: the disabled timeout key says there is no timeout (${JSON.stringify(v.text)})`);
    check(/Keine Auszeit/.test(v.aria), `AC1 1280x800: the key's aria-label says there is no timeout (${v.aria})`);
    check(errors.length === 0, 'AC1: no page errors');
    await ctx.close();
  }
  // AC2: 800x480, a mode with timeouts and an empty net
  await post(base, '/api/reset'); await post(base, '/api/preset', {key: 'DEB_SENIOR'}); await post(base, '/api/pregame/begin');
  await post(base, '/api/goalie', {team: 'home', action: 'empty', elapsed: 5});
  {
    const {ctx, page} = await open(browser, base, 800, 480);
    for (const sel of ['.g-home .g-timeout', '.g-home .g-gk']) {
      const v = await keyView(page, sel);
      check(v.padL >= 4 && v.padR >= 4, `AC2 800x480 ${sel}: the key has padding (${v.padL} / ${v.padR} px)`);
      check(v.text === '' || (v.left >= 3.5 && v.right >= 3.5), `AC2 800x480 ${sel}: a shown label keeps air to the border (${JSON.stringify(v.text)}, ${Math.round(v.left * 10) / 10} / ${Math.round(v.right * 10) / 10} px)`);
    }
    await ctx.close();
  }
  // AC3: the goalie key without a number reads as a sentence, in both languages
  await post(base, '/api/reset'); await post(base, '/api/pregame/begin');
  const lang0 = (await (await fetch(base + '/api/session')).json()).language || 'de';
  for (const [language, want] of [['de', /^Torhüter Heim ist im Tor, Nummer unbekannt$/], ['en', /^Home goalie is in net, number unknown$/]]) {
    await fetch(base + '/api/config', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({language})});
    const {ctx, page} = await open(browser, base, 1280, 800);
    const aria = (await keyView(page, '.g-home .g-gk')).aria;
    check(want.test(aria), `AC3 ${language}: the goalie key's aria-label is a sentence (${aria})`);
    await ctx.close();
  }
  await fetch(base + '/api/config', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({language: lang0})});
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-follow212-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch();
    await run(browser, base);
  } finally {
    if (browser) await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`\n${failures.length} failure(s)`); process.exit(1); }
  console.log('all ok');
}
main().catch(e => { console.error(e); process.exit(1); });
