// Issue #554 AC4 (Celtics Cup, the U11 on 29 Dec): the Spiel page of a U11 slot says where each field's score comes from, "Handy" (the
// scorer phone at HockeyOnline, tk-relay-protocol 9.15 cup-live) or "Panel" (by hand), and whether the phone scores come in: live,
// switched off at the console, HockeyOnline out of reach. At 800x480 (the Pi panel) and 390x844 (a phone).
//   node tests/u11_live_554_check.mjs [--shots DIR]
// Real headless browser against the real app of tests/cup_results_476_serve.py (U11_LIVE=1: the fake HockeyOnline has cup-live with
// pollS 1) on a private port. NOTHING REACHES THE NETWORK. Exit code 1 on a failure. Needs playwright (NODE_PATH) and the venv's
// python (PYTHON). The poller, the store and the state are tests/test_cup_live_554.py.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import readline from 'node:readline';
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
const until = async (fn, ms = 8000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

let srv, waiting = [], srvExit = null;
function startServer(port, data) {
  srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests', 'cup_results_476_serve.py'), String(port), data],
    {cwd: ROOT, stdio: ['pipe', 'pipe', 'inherit'], env: {...process.env, U11_LIVE: '1'}});
  readline.createInterface({input: srv.stdout}).on('line', l => { const w = waiting.shift(); if (w) w(l); });
  srv.once('exit', code => { srvExit = code ?? 'signal'; for (const w of waiting.splice(0)) w(`EXIT ${srvExit}`); });
  return new Promise(r => waiting.push(r));          // "READY"
}
const ho = cmd => new Promise((r, no) => {
  if (srvExit !== null) { no(new Error(`the server ended (${srvExit})`)); return; }
  waiting.push(l => (l.startsWith('EXIT ') ? no(new Error(`the server ended (${l})`)) : r(l)));
  srv.stdin.write(cmd + '\n');
});
const call = (page, p, body) => page.evaluate(([u, b]) => fetch(u, b === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)})
  .then(async r => ({status: r.status, json: await r.json().catch(() => null)})), [p, body]);
async function sure(page, p, body = {}) {
  const said = [];
  for (;;) {
    const r = await call(page, p, said.length ? {...body, confirm: said.join(',')} : body);
    if (r.status !== 409 || !r.json?.detail?.confirm || said.length > 2) return r;
    said.push(r.json.detail.confirm);
  }
}
const shot = async (page, name) => {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, {recursive: true});
  const file = path.join(SHOTS, name + '.png');
  await page.screenshot({path: file});
  console.log('shot:', file);
};
/** The live line and each row's source badge as shown, with whether they are inside the window and clear of the row's keys. */
const view = page => page.evaluate(() => {
  const shown = e => !!e && e.getClientRects().length > 0 && !e.hidden;
  const inside = e => { const r = e.getBoundingClientRect(); return r.top >= -0.5 && r.left >= -0.5 && r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5; };
  const meet = (a, b) => { const x = a.getBoundingClientRect(), y = b.getBoundingClientRect(); return !(x.right <= y.left || y.right <= x.left || x.bottom <= y.top || y.bottom <= x.top); };
  const line = document.querySelector('.u11-live');
  return {line: shown(line) ? line.textContent : null, lineInside: shown(line) && inside(line),
    rows: [...document.querySelectorAll('.u11-field')].filter(shown).map(e => {
      const src = e.querySelector('.u11-src');
      const keys = [...e.querySelectorAll('.u11-step, .u11-n')].filter(shown);
      return {score: [...e.querySelectorAll('.u11-n')].map(x => x.textContent).join(':'), src: shown(src) ? src.textContent : null,
        clear: !shown(src) || (inside(src) && keys.every(k => !meet(src, k))),
        keysBig: [...e.querySelectorAll('.u11-step')].filter(shown).every(b => b.getBoundingClientRect().height >= 44)};
    })};
});

async function run(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 800, height: 480}, hasTouch: true});
  await ctx.clock.setFixedTime('2026-12-29T07:55:00+01:00');
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'warning' && /i18n: missing key (?!tab\.clock$)/.test(m.text())) errors.push(m.text()); });
  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('#view .page:not([hidden])');
  const slot = (await call(page, '/api/cup')).json.divisions.find(d => d.id === 'u11').slots[0];
  const [g1, g2] = slot.games.map(g => g.id);
  check((await sure(page, '/api/cup/load', {slot: slot.id})).status === 200, `the slot ${slot.id} is loaded`);
  await call(page, '/api/pregame/begin', {});
  await call(page, '/api/clock/start', {});
  await page.evaluate(() => { location.hash = '#game'; });
  await page.waitForSelector('.page-game:not([hidden])');

  check(await until(async () => (await view(page)).line === 'Ergebnisse vom Handy (HockeyOnline)'), `AC4: the line says the phone scores come in ("${(await view(page)).line}")`);
  check((await view(page)).rows.every(r => r.src === null), 'AC4: no source on a row before its first goal');
  await ho(`PHONE ${g1} 3 1 5`);
  check(await until(async () => { const v = await view(page); return v.rows[0].score === '3:1' && v.rows[0].src === 'Handy'; }),
    `AC4: field 1 shows the phone's 3:1, marked "Handy" (${JSON.stringify((await view(page)).rows[0])})`);
  await page.click('.u11-field:nth-child(2) .u11-home .u11-plus');
  check(await until(async () => { const v = await view(page); return v.rows[1].score === '1:0' && v.rows[1].src === 'Panel'; }),
    `AC4: field 2 counted by hand, marked "Panel" (${JSON.stringify((await view(page)).rows[1])})`);
  let v = await view(page);
  check(v.rows[2].src === null && v.lineInside && v.rows.every(r => r.clear && r.keysBig),
    `800x480: the line inside the window, each badge clear of the keys, the keys whole (${JSON.stringify(v)})`);
  await shot(page, 'u11-live-800x480');

  await ho('SWITCH OFF');
  check(await until(async () => (await view(page)).line === 'Handy-Ergebnisse aus: hier von Hand zählen'), `AC4: switched off at the console, the line says so ("${(await view(page)).line}")`);
  check((await view(page)).rows[0].score === '3:1', 'AC3: the last score stays');
  await ho('SWITCH ON');
  check(await until(async () => (await view(page)).line === 'Ergebnisse vom Handy (HockeyOnline)'), 'AC4: switched on again');
  await ho('OFFLINE');
  check(await until(async () => (await view(page)).line === 'HockeyOnline nicht erreichbar: hier von Hand zählen'), `AC4: HockeyOnline out of reach, the line says so ("${(await view(page)).line}")`);
  check(await page.evaluate(() => getComputedStyle(document.querySelector('.u11-live')).color) !== await page.evaluate(() => getComputedStyle(document.querySelector('.u11-rink')).color),
    'AC4: out of reach stands out from the line of a working link');
  await page.click('.u11-field:nth-child(1) .u11-away .u11-plus');
  check(await until(async () => { const r = (await view(page)).rows[0]; return r.score === '3:2' && r.src === 'Panel'; }), 'AC3: the operator goes on by hand from the last score');
  await shot(page, 'u11-live-offline-800x480');

  await page.setViewportSize({width: 390, height: 844});
  await page.waitForTimeout(400);
  v = await view(page);
  const sideways = await page.evaluate(() => document.querySelector('.page-game').scrollWidth > document.querySelector('.page-game').clientWidth + 1);
  check(v.line && v.rows.length === 3 && v.rows.every(r => r.clear && r.keysBig) && !sideways, `390x844: the line and the badges, nothing over a key, nothing sideways (${JSON.stringify(v)})`);
  await shot(page, 'u11-live-offline-390x844');
  await ho('ONLINE');
  check(errors.length === 0, `no page error, no missing text (${errors.join(' | ')})`);
  await ctx.close();
}

const port = await freePort();
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'u11-live-554-'));
let code = 0;
try {
  const ready = await startServer(port, data);
  if (ready !== 'READY') throw new Error(`server: ${ready}`);
  const {chromium} = loadPlaywright();
  const browser = await chromium.launch({headless: true});
  try { await run(browser, `http://127.0.0.1:${port}`); } finally { await browser.close(); }
} catch (e) {
  failures.push(String(e?.stack || e));
  console.error(e);
} finally {
  if (srv && srvExit === null) { srv.stdin.end(); await new Promise(r => { const t = setTimeout(() => { srv.kill(); r(); }, 3000); srv.once('exit', () => { clearTimeout(t); r(); }); }); }
  fs.rmSync(data, {recursive: true, force: true});
}
if (failures.length) { console.error(`${failures.length} FAILED`); code = 1; } else console.log('all ok');
process.exit(code);
