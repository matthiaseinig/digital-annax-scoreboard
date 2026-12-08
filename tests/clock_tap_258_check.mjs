// #258 "Tipp auf die Uhr zeigt die Uhrzeit auf der geleerten Tafel" in a real browser against `serve --mock` on a private port.
// The clock of the Spiel-Beginn page (and the "Uhrzeit auf der Tafel" key after a final) is a key only while the board is cleared
// and no game is in progress: dashed outline and the hint "Tippen: Uhrzeit auf der Tafel"; a tap puts the time of day back
// (state.idle_clock.dark false). During a game there is no such key and POST /api/board/time answers 409 game_on.
// The server runs with the system clock reported as synchronised (a dev machine has no timesyncd flag).
//   node tests/clock_tap_258_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). Headless only.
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
const SHOTS = opt('--shots');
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
  throw new Error('server did not start');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(async r => ({status: r.status, body: await r.json().catch(() => null)})), [p, body]);
const getState = page => page.evaluate(() => fetch('/api/state').then(r => r.json()));
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const dark = async page => (await getState(page)).idle_clock.dark;
const until = async (fn, ms = 6000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await sleep(150); } return false; };

const PY_LAUNCH = `import sys, stadionuhr.wallclock as w
w.flag_synced = lambda now, flag=None: True
w.flag_known = lambda flag=None: True
from stadionuhr.cli import main
main(sys.argv[1:])`;

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}});
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/#game`);
  await page.waitForSelector('.page-game', {state: 'attached'});
  await post(page, '/api/reset');
  const key = page.locator('.pg-clock-key');
  await key.waitFor({state: 'visible', timeout: 8000});
  check(await until(async () => (await getState(page)).idle_clock.active), `${tag}: the idle clock is active (time of day on the board)`);

  // the board shows the time: the clock is no key
  check(await key.isDisabled() && !(await key.evaluate(e => e.classList.contains('tap'))), `${tag}: board lit: the clock is not a key`);
  const r0 = await post(page, '/api/board/time');
  check(r0.status === 200, `${tag}: POST /api/board/time on a lit idle board is a harmless 200`);

  // Tafel leeren: the clock becomes a key
  check((await post(page, '/api/board/clear')).status === 200, `${tag}: Tafel leeren answers 200`);
  check(await until(async () => await dark(page)), `${tag}: the board is dark`);
  check(await until(async () => key.evaluate(e => e.classList.contains('tap') && !e.disabled)), `${tag}: the clock is a key with the dashed outline`);
  const txt = await key.innerText();
  check(txt.toLowerCase().includes('tippen: uhrzeit auf der tafel'), `${tag}: hint text "Tippen: Uhrzeit auf der Tafel" (${JSON.stringify(txt)})`);
  check((await page.locator('.pg-hint').innerText()).includes('Die Tafel ist leer'), `${tag}: the hint under the card says the board is blank`);
  const box = await key.boundingBox();
  check(box.height >= 55 && box.x >= 0 && box.x + box.width <= size.w && box.y >= 0 && box.y + box.height <= size.h, `${tag}: the key is at least 55 px high and inside the window (${Math.round(box.height)} px)`);
  await shot(page, `cleared-key-${tag}`);

  // tap: the time of day is back
  await key.click();
  check(await until(async () => !(await dark(page))), `${tag}: a tap puts the time of day back (not dark)`);
  check(await until(async () => key.evaluate(e => !e.classList.contains('tap') && e.disabled)), `${tag}: the clock is no key again`);
  await shot(page, `lit-again-${tag}`);

  // during a game: no key, the endpoint refuses
  await post(page, '/api/board/clear');
  check(await until(async () => await dark(page)), `${tag}: cleared again`);
  await post(page, '/api/pregame/begin');
  await post(page, '/api/clock/start');
  await sleep(800);
  check((await page.locator('.page-pregame:not([hidden]) .pg-clock-key.tap').count()) === 0 && (await page.locator('.pg-clock-key.tap:not([disabled])').count()) === 0, `${tag}: a running game has no clock key (the hidden card is off too)`);
  const g1 = await post(page, '/api/board/time');
  check(g1.status === 409 && g1.body?.detail?.code === 'game_on', `${tag}: running: 409 game_on (${g1.status})`);
  await post(page, '/api/clock/stop');
  const g2 = await post(page, '/api/board/time');
  check(g2.status === 409 && g2.body?.detail?.code === 'game_on', `${tag}: stopped mid-game: 409 game_on (${g2.status})`);

  // after the final: the "Uhrzeit auf der Tafel" key of the postgame panel becomes the same tap
  await post(page, '/api/game/end');
  await post(page, '/api/postgame/clock');
  const pk = page.locator('.g-post-clock');
  await pk.waitFor({state: 'visible', timeout: 8000});
  check(await until(async () => (await getState(page)).postgame.board), `${tag}: postgame board shows the time of day`);
  check(await until(async () => pk.isDisabled()), `${tag}: postgame, board lit: the key is off`);
  await post(page, '/api/board/clear');
  check(await until(async () => await dark(page)), `${tag}: postgame board cleared`);
  check(await until(async () => pk.evaluate(e => e.classList.contains('tap') && !e.disabled)), `${tag}: postgame: the key is on after the clear`);
  check((await page.locator('.g-post-status').innerText()).toLowerCase().includes('tippen: uhrzeit auf der tafel'), `${tag}: the postgame status line shows the hint`);
  await shot(page, `postgame-key-${tag}`);
  const pb = await pk.boundingBox();
  check(size.w >= 800 || await page.locator('.tk-clock-card.tap').first().evaluate(e => e.getBoundingClientRect().bottom <= innerHeight), `${tag}: the big clock key is visible without scrolling`);
  check(size.w < 800 || (pb.y >= 0 && pb.y + pb.height <= size.h), `${tag}: the postgame key is inside the window without scrolling (phone: the big card is the visible key) (y ${Math.round(pb.y)}, ${Math.round(pb.height)} px)`);
  const big = page.locator('.page-game:not([hidden]) .tk-clock-card.tap .tk-clock-btn');
  check(await big.count() === 1, `${tag}: the big clock card is a key too`);
  const bigCard = page.locator('.page-game:not([hidden]) .tk-clock-card.tap');
  check((await page.locator('.page-game:not([hidden]) .tk-clock-btn').getAttribute('aria-label')) === 'Uhrzeit auf der Tafel', `${tag}: the clock key is labelled by what it does`);
  const sb = await bigCard.locator('.tk-sub').boundingBox();       // a tap on the caption below the digits works too
  await page.mouse.click(sb.x + sb.width / 2, sb.y + sb.height / 2);
  check(await until(async () => !(await dark(page))), `${tag}: a tap on the card caption puts the time of day back`);
  await post(page, '/api/board/clear');
  check(await until(async () => await dark(page)), `${tag}: cleared for the label tap`);
  const lb = await bigCard.locator('.tk-head').boundingBox();      // and on the phase label row
  await page.mouse.click(lb.x + 4, lb.y + lb.height / 2);
  check(await until(async () => !(await dark(page))), `${tag}: a tap on the label row puts the time of day back`);
  await post(page, '/api/board/clear');
  check(await until(async () => await dark(page)), `${tag}: cleared for the key tap`);
  await big.click();
  check(await until(async () => !(await dark(page))), `${tag}: a tap on the big clock card puts the time of day back`);
  check(await until(async () => pk.isDisabled()), `${tag}: the postgame key is off again`);
  await post(page, '/api/board/clear');
  check(await until(async () => await dark(page)), `${tag}: cleared once more`);
  await pk.click();
  check(await until(async () => !(await dark(page))), `${tag}: postgame tap puts the time of day back`);

  check(errors.length === 0, `${tag}: no page errors ${errors.join('|')}`);
  await post(page, '/api/reset');
  await ctx.close();
}

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-clock258-data-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-c', PY_LAUNCH, 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of [{w: 1280, h: 800}, {w: 390, h: 844}]) await run(browser, base, size);
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
    await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
