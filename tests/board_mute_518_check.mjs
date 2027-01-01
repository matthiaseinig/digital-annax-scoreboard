// Issue #518 (owner decision D21 point 2): whenever "Tafel nicht ansteuern" is on, the panel shows it and offers to drive the board
// again, linked to HockeyOnline or not. A real headless browser against `serve --mock` on a private port, no link and no test game:
// the warning chip in the tab bar, its dialog and the button (POST /api/ho/board-mute {on: false}), at 1280x800, 800x480 and 390x844.
//   node tests/board_mute_518_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH), PYTHON.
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
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 15000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await sleep(50); } return false; };

let base = '', jar = '';
async function api(p, body) {
  const r = await fetch(base + p, {method: body === undefined ? 'GET' : 'POST', headers: {'Content-Type': 'application/json', Cookie: jar}, body: body === undefined ? undefined : JSON.stringify(body)});
  const c = r.headers.get('set-cookie'); if (c) jar = c.split(';')[0];
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}
const stateOf = () => api('/api/state');

/** The warning chip: what it says (its name) or null while hidden. */
const chip = page => page.evaluate(() => { const e = document.querySelector('#st-warn'); return !e.hidden && e.getClientRects().length ? e.getAttribute('aria-label') : null; });
const dialogs = page => page.locator('#dialog-root .scrim').count();
const dialogText = page => page.locator('#dialog-root .dialog-body').innerText();
/** The bar: no control lies on another one or sticks out of the window. */
const barFits = page => page.evaluate(() => {
  const bar = document.querySelector('#tabbar');
  const keys = [...bar.querySelectorAll('button, #st-clock')].filter(e => e.getClientRects().length).map(e => e.getBoundingClientRect());
  const over = keys.some((a, i) => keys.some((b, j) => j > i && Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5));
  return !over && bar.scrollWidth <= bar.clientWidth + 1 && keys.every(r => r.left >= -0.5 && r.right <= innerWidth + 0.5);
});
/** The dialog: whole in the window, nothing cut off sideways, the button whole and a touch key. */
const dialogFits = page => page.evaluate(() => {
  const inside = e => { const r = e.getBoundingClientRect(); return r.left >= -0.5 && r.right <= innerWidth + 0.5 && r.top >= -0.5 && r.bottom <= innerHeight + 0.5; };
  const box = document.querySelector('#dialog-root .dialog'), body = box.querySelector('.dialog-body'), key = box.querySelector('.st-unmute');
  return inside(box) && body.scrollWidth <= body.clientWidth + 1 && body.scrollHeight <= body.clientHeight + 1 && !!key && inside(key) && key.getBoundingClientRect().height >= 44
    && [...body.querySelectorAll('.st-row span, button')].every(e => inside(e) && e.scrollWidth <= e.clientWidth + 1);
});
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

async function open(browser, size, hash = 'game', before = null) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true, isMobile: size.w < 500, colorScheme: 'dark'});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  if (before) await before(page);
  const errors = [], posts = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('request', r => { if (r.method() === 'POST') posts.push([new URL(r.url()).pathname, JSON.parse(r.postData() || '{}')]); });
  await page.goto(`${base}/panel#${hash}`);
  await page.waitForSelector('#app[data-role]:not([data-role="loading"])');
  await page.waitForFunction(async () => !!(await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href)).state, null, {timeout: 15000});
  return {ctx, page, errors, posts};
}

const TEXT = {de: {chip: 'Tafel aus', row: 'Tafel nicht ansteuern ist an: die Tafel bekommt nichts.', key: 'Tafel wieder ansteuern', tx: 'TX aus'},
  en: {chip: 'Board off', row: 'Do not drive the board is on: the board gets nothing.', key: 'Drive the board again', tx: 'TX off'}};

async function run(browser, size, lang) {
  const tag = `${size.w}x${size.h} ${lang}: `, want = TEXT[lang];
  await api('/api/config', {language: lang, tx_enabled: true});
  await api('/api/ho/board-mute', {on: false});
  const {ctx, page, errors, posts} = await open(browser, size);
  check(await until(async () => await chip(page) === null), tag + 'board driven: no chip');     // a "Keine Verbindung" chip before the socket is up goes again

  await api('/api/ho/board-mute', {on: true});
  const s = await stateOf();
  check(s.board_mute === true && !s.journal?.test && !s.ho?.linked, tag + 'muted, with no HockeyOnline link and no test game');
  check(await until(async () => await chip(page) === want.chip), tag + `the chip comes with the mute (${await chip(page)})`);
  await page.reload();
  check(await until(async () => await chip(page) === want.chip), tag + `a panel opened on a muted board shows the chip (${await chip(page)})`);
  if (size.w > 900) check(await page.locator('#st-warn span:not(.icon):visible').innerText().catch(() => '') === want.chip, tag + 'the chip says it in words');
  check(await barFits(page), tag + 'the bar with the chip: nothing overlaps, nothing is cut off');
  await shot(page, `chip-${size.w}x${size.h}-${lang}`);

  if (await chip(page)) {
    await page.locator('#st-warn').click();
    const text = await dialogText(page);
    check(text.includes(want.row), tag + `the dialog says the board gets nothing (${JSON.stringify(text)})`);
    check(await page.locator('#dialog-root .st-row.ok').count() === 1, tag + 'only the connection is fine: no row says the board is sent to');
    const key = page.locator('#dialog-root .st-unmute');
    check(await key.count() === 1 && await key.innerText() === want.key, tag + 'the dialog offers to drive the board again');
    if (await key.count()) {
      check(await dialogFits(page), tag + 'the dialog fits, nothing is cut off');
      await shot(page, `dialog-${size.w}x${size.h}-${lang}`);
      posts.length = 0;
      await key.click();
      check(await until(async () => (await stateOf()).board_mute === false), tag + 'one tap: the board is driven again');
      check(JSON.stringify(posts) === JSON.stringify([['/api/ho/board-mute', {on: false}]]), tag + `the tap sends only the unmute (${JSON.stringify(posts)})`);
      check(await until(async () => await chip(page) === null && await dialogs(page) === 0), tag + 'the chip and the dialog are gone');
    }
  }

  // TX off and muted: TX off leads in the chip, the dialog has both
  await api('/api/ho/board-mute', {on: true});
  await api('/api/config', {tx_enabled: false});
  await page.reload();
  check(await until(async () => await chip(page) === want.tx), tag + `TX off goes before the mute in the chip (${await chip(page)})`);
  await page.locator('#st-warn').click();
  const both = page.locator('#dialog-root .st-unmute');
  check((await dialogText(page)).includes(want.row) && await both.count() === 1, tag + 'TX off and muted: the dialog shows the mute and its button too');
  if (await both.count()) {
    check(await dialogFits(page), tag + 'TX off and muted: the dialog fits');
    await shot(page, `dialog-txoff-${size.w}x${size.h}-${lang}`);
    await both.click();
    check(await until(async () => (await stateOf()).board_mute === false && await dialogs(page) === 0), tag + 'TX off: the board is unmuted and the dialog closes');
    await page.locator('#st-warn').click();
  }
  check(!(await dialogText(page)).includes(want.row) && await both.count() === 0, tag + 'board not muted: the dialog says nothing about it');
  await api('/api/config', {tx_enabled: true});
  check(errors.length === 0, tag + `no page errors (${errors.join(' | ')})`);
  await ctx.close();
}

/** A viewer may not switch (the route is the operator's): the mute is shown, without the button. Only the session's role is faked:
 * the state is the server's. */
async function viewer(browser) {
  await api('/api/ho/board-mute', {on: true});
  const session = await api('/api/session');
  const {ctx, page} = await open(browser, {w: 800, h: 480}, 'board', p => p.route('**/api/session', r => r.fulfill({json: {...session, role: 'viewer', admin_until: null}})));
  await page.waitForSelector('#app[data-role="viewer"]');
  const shown = await until(async () => await chip(page) === TEXT.de.chip);
  check(shown, 'viewer: the chip shows the mute');
  if (shown) {
    await page.locator('#st-warn').click();
    check((await dialogText(page)).includes(TEXT.de.row) && await page.locator('#dialog-root .st-unmute').count() === 0, 'viewer: the dialog says it and offers no button');
    await shot(page, 'dialog-viewer-800x480-de');
  }
  await ctx.close();
}

let srv = null, data = '', log = '', browser = null;
try {
  data = fs.mkdtempSync(path.join(os.tmpdir(), 'board-mute-518-'));
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  srv.stderr.on('data', d => { log = (log + d).slice(-4000); });
  for (let i = 0; ; i++) { try { if ((await fetch(`${base}/api/session`)).status < 500) break; } catch { /* not yet */ } if (i > 300) throw new Error('server did not start\n' + log); await sleep(200); }
  await api('/api/admin/unlock', {pin: '0000'});           // the TX switch is an admin call
  browser = await loadPlaywright().chromium.launch({headless: true});
  for (const [size, lang] of [[{w: 1280, h: 800}, 'de'], [{w: 800, h: 480}, 'de'], [{w: 390, h: 844}, 'de'], [{w: 800, h: 480}, 'en']]) await run(browser, size, lang);
  await api('/api/config', {language: 'de'});
  await viewer(browser);
} catch (e) {
  check(false, `the check did not finish: ${e.stack || e}`);
} finally {
  if (browser) await browser.close();
  if (srv) {
    const gone = new Promise(r => srv.once('exit', r)), late = setTimeout(() => srv.kill('SIGKILL'), 3000);
    srv.kill('SIGTERM'); await gone; clearTimeout(late);
  }
  if (data) fs.rmSync(data, {recursive: true, force: true});
}
console.log(failures.length ? `${failures.length} failure(s)` : 'all checks passed');
process.exit(failures.length ? 1 : 0);
