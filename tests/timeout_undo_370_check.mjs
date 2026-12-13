// #370 "Auszeit zurücknehmen" in a real browser against `serve --mock` on a private port: holding a team's Auszeit key for
// 2.5 s takes its last timeout back (no question), a bar fills the key while it is held, then the toast "Auszeit
// zurückgenommen". A short tap does what it did before (call, end a running one; nothing on a spent key), a press let go
// early takes nothing back, and on the phone a swipe that starts on the key scrolls the page and takes nothing back.
// Spiel page at 800x480 (the Pi panel), 1280x800 and a phone (390x844, touch); the Verlauf key at 800x480. Everything
// runs right after "Spiel beginnen", before the first faceoff (AC5): the game is untouched again afterwards.
//   node tests/timeout_undo_370_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). Headless only.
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
const until = async (fn, ms = 6000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await sleep(100); } return false; };
const used = async (page, side = 'home') => (await getState(page))[side].timeouts_used;
const toastText = page => page.evaluate(() => { const t = document.querySelector('#toast'); return t && !t.hidden ? t.textContent : ''; });
const fillWidth = (page, sel) => page.evaluate(s => {
  const k = document.querySelector(s);   // the bar is the key's ::before
  return k ? {fill: parseFloat(getComputedStyle(k, '::before').width) || 0, key: k.getBoundingClientRect().width, holding: k.classList.contains('to-holding')} : null;
}, sel);

async function mouseHold(page, sel, ms) {
  const box = await page.locator(sel).boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await sleep(ms);
  await page.mouse.up();
}

async function fresh(page) {
  await post(page, '/api/reset');
  await post(page, '/api/pregame/begin');       // "Spiel beginnen": before the first faceoff (AC5)
  await until(async () => (await getState(page)).pregame?.active === false);
  await sleep(300);
}

async function spiel(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await fresh(page);
  const KEY = '.page-game:not([hidden]) .g-home .g-timeout';
  const key = page.locator(KEY);
  await key.waitFor({state: 'visible', timeout: 8000});
  const before = await key.boundingBox();

  // AC1: a short tap calls the timeout and a second one ends it, as before
  await key.click();
  check(await until(async () => (await getState(page)).timeout.active), `${tag}: a short tap calls the timeout`);
  await key.click();
  check(await until(async () => !(await getState(page)).timeout.active), `${tag}: a short tap on the running one ends it`);
  check(await used(page) === 1, `${tag}: one timeout used`);
  check(await until(async () => key.evaluate(e => !e.disabled && e.classList.contains('to-off'))), `${tag}: the spent key looks off but can be held (enabled, to-off)`);
  const off = await page.evaluate(s => getComputedStyle(document.querySelector(s)).borderStyle, KEY);
  check(off === 'dashed', `${tag}: the spent key keeps the switched-off look (dashed border: ${off})`);
  await key.click();
  await sleep(500);
  const s1 = await getState(page);
  check(!s1.timeout.active && s1.home.timeouts_used === 1 && !(await toastText(page)), `${tag}: a tap on the spent key does nothing (no call, no error toast)`);

  // AC1: a press let go early takes nothing back
  await mouseHold(page, KEY, 1200);
  await sleep(1800);
  check(await used(page) === 1, `${tag}: a press of 1.2 s takes nothing back`);

  // AC2: the bar fills while held; AC1: at 2.5 s the timeout is back, no question; the toast says so
  const box = await key.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await sleep(1300);
  const mid = await fillWidth(page, KEY);
  check(mid && mid.holding && mid.fill > mid.key * 0.25 && mid.fill < mid.key * 0.8, `${tag}: AC2 the bar fills while held (${mid && Math.round(mid.fill)} of ${mid && Math.round(mid.key)} px at 1.3 s)`);
  await shot(page, `hold-${tag}`);
  await sleep(1400);
  check(await until(async () => await used(page) === 0, 2000), `${tag}: AC1 held 2.5 s: the timeout is taken back`);
  check(await page.locator('.dialog, dialog[open]').count() === 0, `${tag}: AC1 no question asked`);
  check(await until(async () => (await toastText(page)).includes('Auszeit zurückgenommen'), 2000), `${tag}: AC2 the toast says "Auszeit zurückgenommen"`);
  await shot(page, `toast-${tag}`);
  await page.mouse.up();
  await sleep(500);
  const s2 = await getState(page);
  check(!s2.timeout.active && s2.home.timeouts_used === 0, `${tag}: letting go after the undo calls no new timeout (the click is swallowed)`);
  check(s2.pristine === true, `${tag}: AC5 before the first faceoff the game is untouched again (no restart needed)`);
  const fillAfter = await fillWidth(page, KEY);
  check(fillAfter && !fillAfter.holding, `${tag}: the bar is gone after the hold`);

  // AC1: a running timeout ends when held; the next tap works as before
  await key.click();
  check(await until(async () => (await getState(page)).timeout.active), `${tag}: tap: a new timeout runs`);
  await mouseHold(page, KEY, 2800);
  check(await until(async () => { const s = await getState(page); return !s.timeout.active && s.home.timeouts_used === 0; }), `${tag}: AC1 holding the running timeout's key ends it and gives it back`);
  const after = await key.boundingBox();
  check(Math.abs(after.x - before.x) < 1 && Math.abs(after.y - before.y) < 1 && Math.abs(after.width - before.width) < 1 && Math.abs(after.height - before.height) < 1,
    `${tag}: the key stays where it was and as big (${JSON.stringify(before)} / ${JSON.stringify(after)})`);
  check(errors.length === 0, `${tag}: no page errors ${errors.join('|')}`);
  await ctx.close();
}

async function phone(browser, base) {
  const size = {w: 390, h: 844}, tag = 'phone 390x844';
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true, isMobile: true, deviceScaleFactor: 2});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await fresh(page);
  const KEY = '.page-game:not([hidden]) .g-guest .g-timeout';
  const key = page.locator(KEY);
  await key.waitFor({state: 'attached', timeout: 8000});
  await key.scrollIntoViewIfNeeded();
  await key.tap();
  check(await until(async () => (await getState(page)).timeout.active), `${tag}: a tap calls the timeout`);
  await key.tap();
  check(await until(async () => !(await getState(page)).timeout.active && await used(page, 'guest') === 1), `${tag}: a second tap ends it`);
  const cdp = await ctx.newCDPSession(page);
  const touch = (type, x, y) => cdp.send('Input.dispatchTouchEvent', {type, touchPoints: type === 'touchEnd' ? [] : [{x, y}]});
  const scrollTop = () => page.evaluate(() => document.querySelector('.page-game:not([hidden])').scrollTop);   // the phone's Spiel page scrolls as one column

  // a swipe that starts on the key scrolls and takes nothing back
  let b = await key.boundingBox();
  const s0 = await scrollTop();
  await touch('touchStart', b.x + b.width / 2, b.y + b.height / 2);
  for (let i = 1; i <= 10; i++) { await touch('touchMove', b.x + b.width / 2, b.y + b.height / 2 + i * 25); await sleep(16); }   // the finger moves down: the page scrolls up
  await sleep(2800);
  await touch('touchEnd');
  await sleep(500);
  const s1 = await scrollTop();
  check(s1 !== s0, `${tag}: a swipe that starts on the key scrolls the page (${s0} -> ${s1})`);
  check(await used(page, 'guest') === 1, `${tag}: and takes nothing back`);

  // a touch held 2.5 s takes it back
  await key.scrollIntoViewIfNeeded();
  b = await key.boundingBox();
  await touch('touchStart', b.x + b.width / 2, b.y + b.height / 2);
  await sleep(1300);
  const mid = await fillWidth(page, KEY);
  check(mid && mid.holding && mid.fill > 0, `${tag}: AC2 the bar fills under the finger`);
  await sleep(1500);
  check(await until(async () => (await toastText(page)).includes('Auszeit zurückgenommen'), 2000), `${tag}: AC2 the toast`);
  check(await until(async () => await used(page, 'guest') === 0), `${tag}: AC1 a touch held 2.5 s takes the timeout back`);
  await touch('touchEnd');
  await sleep(500);
  check(!(await getState(page)).timeout.active, `${tag}: no new timeout after letting go`);
  await shot(page, `phone-${tag.replace(/ /g, '-')}`);
  check(errors.length === 0, `${tag}: no page errors ${errors.join('|')}`);
  await ctx.close();
}

async function verlauf(browser, base) {
  const tag = 'verlauf 800x480';   // the Pi panel (a wide screen shows the play-by-play beside the Spiel page instead)
  const ctx = await browser.newContext({viewport: {width: 800, height: 480}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await fresh(page);
  const KEY = '.vl-actions-team:first-of-type .btn-timeout';
  const key = page.locator(KEY);
  await key.waitFor({state: 'visible', timeout: 8000});
  await key.click();
  check(await until(async () => (await getState(page)).timeout.active), `${tag}: a tap calls the timeout as before`);
  const rows = () => page.evaluate(() => fetch('/api/history').then(r => r.json()).then(j => j.rows.filter(r => r.kind === 'timeout').length));
  check(await rows() === 1, `${tag}: the Verlauf has the timeout`);
  const box = await key.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await sleep(1300);
  const mid = await fillWidth(page, KEY);
  check(mid && mid.holding && mid.fill > 0 && mid.fill < mid.key, `${tag}: AC2 the bar fills while held`);
  await shot(page, `verlauf-hold-${tag.replace(/ /g, '-')}`);
  await sleep(1500);
  await page.mouse.up();
  check(await until(async () => { const s = await getState(page); return !s.timeout.active && s.home.timeouts_used === 0; }), `${tag}: AC1 held 2.5 s: the running timeout ends and is given back`);
  check(await until(async () => (await toastText(page)).includes('Auszeit zurückgenommen'), 2000), `${tag}: AC2 the toast`);
  check(await rows() === 0, `${tag}: AC3 the Verlauf no longer shows the timeout`);
  check(await until(async () => (await page.locator('.page-verlauf:not([hidden]) .vl-list').innerText()).search(/Auszeit/i) < 0), `${tag}: AC3 the list on screen drops it too`);
  check(errors.length === 0, `${tag}: no page errors ${errors.join('|')}`);
  await ctx.close();
}

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-to370-data-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of [{w: 800, h: 480}, {w: 1280, h: 800}]) await spiel(browser, base, size);
    await phone(browser, base);
    await verlauf(browser, base);
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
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
