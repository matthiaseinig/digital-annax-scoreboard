// Issue #394 AC22 (the cup games kept on the clock): the panel part. The server side is tests/test_cup_archive_394.py.
//   node tests/cup_archive_394_check.mjs [--shots DIR]
// Real headless browser against `serve --mock` on a private port and a fresh data folder. Exit code 1 on a failure. Needs playwright (NODE_PATH).
// No request reaches the network: the cup transport is replaced by one that is always offline (as in tests/cup_394_check.mjs), and no
// page here asks for POST /api/cup/refresh without the route below answering it.
//  - the cup page lists the games played per class with score and status, at 800x480 and 390x844, in German and English;
//  - one tap opens a game's goals, penalties and period marks in order (the cup's modes have no time-outs), with the numbers as entered and the corrections applied;
//  - no download buttons or links on the clock (#549 AC6); the API keeps CSV and JSON per game and for the whole tournament;
//  - deleting only in the Admin area, after a question; the cup page has no key for it (its reset, #549 AC7, is tests/cup_ops_549_check.mjs);
//  - a failed write (the archive folder made read only) is shown on the Spiel page while the clock runs on, and goes when writing works again.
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
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
  throw new Error('server did not start');
}
const until = async (fn, ms = 8000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

const SERVER = `
import sys
from stadionuhr import cup
from stadionuhr.ho.client import HoError
def offline(host):
    def get(url, headers, max_bytes):
        raise HoError('offline', 'no network in this check')
    return get
cup.HoHttp = offline
from stadionuhr.cli import main
main(['serve', '--mock', '--host', '127.0.0.1', '--http-port', sys.argv[1], '--data', sys.argv[2], '--captures', sys.argv[2] + '/cap'])
`;

const call = (page, p, body, method) => page.evaluate(([u, b, m]) => fetch(u, b === undefined && !m ? {} : {method: m || 'POST', headers: {'Content-Type': 'application/json'}, body: b === undefined ? undefined : JSON.stringify(b)})
  .then(async r => ({status: r.status, type: r.headers.get('content-type'), text: await r.text()})).then(r => ({...r, json: (() => { try { return JSON.parse(r.text); } catch { return null; } })()})), [p, body, method]);
async function sure(page, p, body = {}) {
  const said = [];
  for (;;) {
    const r = await call(page, p, said.length ? {...body, confirm: said.join(',')} : body);
    if (r.status !== 409 || !r.json?.detail?.confirm || said.length > 3) return r;
    said.push(r.json.detail.confirm);
  }
}
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

async function open(browser, base, w, h, lang, hash, {admin = true} = {}) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  // the cup page asks for the plan every 60 s: answered here from the server's GET /api/cup, never by the server (no network)
  await ctx.route(u => new URL(u).pathname === '/api/cup/refresh', async r => {
    const v = await (await fetch(new URL('/api/cup', r.request().url()))).json();
    await r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(v)});
  });
  if (lang !== 'de') await ctx.route('**/api/session', async r => { const res = await r.fetch(); r.fulfill({response: res, json: {...(await res.json()), language: lang}}); });
  const page = await ctx.newPage();
  const errors = [], warnings = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'warning' && /i18n: missing key (?!tab\.clock$)/.test(m.text())) warnings.push(m.text()); });
  await page.goto(`${base}/panel#start`); await page.waitForSelector('.page-start');
  if (admin) await call(page, '/api/admin/unlock', {pin: '0000'});
  await page.evaluate(x => { location.hash = x; }, hash);
  await page.reload();
  await page.waitForSelector('#view .page:not([hidden])');
  return {ctx, page, errors, warnings};
}

const archive = async page => (await call(page, '/api/cup/archive')).json;

/** The page fits: nothing clipped or outside the window, keys at least 44 px, no raw text keys. */
const fit = (page, scopeSel) => page.evaluate(sel => {
  const vis = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const all = [...document.querySelectorAll(sel)].filter(vis);
  const clipped = all.filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.className + ': ' + e.textContent.trim().slice(0, 40));
  const outside = all.filter(e => { const r = e.getBoundingClientRect(); return r.left < -0.5 || r.right > innerWidth + 0.5; }).map(e => e.className);
  const small = all.filter(e => e.matches('button, a.btn')).filter(e => { const r = e.getBoundingClientRect(); return r.width < 44 || r.height < 44; }).map(e => e.className + ' ' + Math.round(e.getBoundingClientRect().width) + 'x' + Math.round(e.getBoundingClientRect().height));
  const raw = document.body.innerText.match(/\bcup\.archive\.[a-zA-Z.]+/g) || [];
  return {n: all.length, clipped, outside, small, raw, over: document.documentElement.scrollWidth > innerWidth + 0.5};
}, scopeSel);

/** No download button or link under ``sel``: no download attribute, no link to the archive API, no key labelled CSV or JSON. */
const noDownloads = (page, sel) => page.evaluate(s => !!document.querySelector(s) && ![...document.querySelectorAll(`${s} a, ${s} button`)]
  .some(e => e.matches('[download], .cup-arch-dl, [href*="/api/cup/archive"]') || /\b(CSV|JSON)\b/.test(e.textContent)), sel);

async function run(browser, base, data) {
  // ---- the games: a U13 game with goals, a penalty with its number and a corrected number, ended; a U11 slot (time only) ----
  {
    const {ctx, page} = await open(browser, base, 800, 480, 'de', '#start');
    await sure(page, '/api/reset');
    check((await sure(page, '/api/cup/load', {slot: 'u13-g1'})).status === 200, 'setup: U13 game 1 loaded from the cup');
    await call(page, '/api/pregame/begin', {}); await call(page, '/api/clock/start', {});
    await call(page, '/api/score', {team: 'home', delta: 1});
    await call(page, '/api/penalty/add', {team: 'guest', minutes: 2, number: 17});
    await call(page, '/api/clock/start', {});
    await call(page, '/api/score', {team: 'guest', delta: 1});
    const goal = (await call(page, '/api/history')).json.rows.find(r => r.kind === 'goal' && r.side === 'guest');
    await call(page, `/api/history/${goal.id}/correct`, {number: 9});
    await call(page, '/api/score', {team: 'home', delta: 1});
    await call(page, '/api/period/end', {});
    check(await until(async () => (await archive(page)).games.some(g => g.slot === 'u13-g1' && g.status === 'finished')), 'AC22: the U13 game is kept, finished, within a few seconds');
    check((await sure(page, '/api/cup/load', {slot: 'u11-g1'})).status === 200, 'setup: the U11 slot 1 loaded (time only)');
    await call(page, '/api/pregame/begin', {}); await call(page, '/api/clock/start', {}); await call(page, '/api/clock/stop', {});
    check(await until(async () => (await archive(page)).games.some(g => g.slot === 'u11-g1')), 'AC22: the U11 slot is kept too');
    await sure(page, '/api/reset');
    await ctx.close();
  }

  // ---- the list, a game's rows, no downloads: 800x480 and 390x844, German and English ----
  for (const lang of ['de', 'en']) {
    for (const [w, h] of [[800, 480], [390, 844]]) {
      const tag = `${w}x${h} ${lang}`;
      const {ctx, page, errors, warnings} = await open(browser, base, w, h, lang, '#cup');
      await page.waitForSelector('.cup-arch-row');
      const list = await page.evaluate(() => [...document.querySelectorAll('.cup-arch-class')].map(c => ({div: c.dataset.division, rows: [...c.querySelectorAll('.cup-arch-row')].map(r => r.textContent)})));
      const u13 = list.find(c => c.div === 'u13'), u11 = list.find(c => c.div === 'u11');
      const fin = lang === 'de' ? 'beendet' : 'finished', only = lang === 'de' ? 'Nur Zeit' : 'Time only';
      check(u13?.rows.length === 1 && /ESVT 2:1 EVP/.test(u13.rows[0]) && u13.rows[0].includes(fin) && u11?.rows.length === 1 && u11.rows[0].includes(only),
        `AC22 ${tag}: the cup page lists the games per class with score and status (${JSON.stringify(list)})`);
      check(await page.evaluate(() => [...document.querySelectorAll('.page-cup .btn-danger')].every(e => e.matches('.cup-reset-all'))),
        `AC22 ${tag}: no key on the cup page deletes a saved game (only the reset of #549 AC7)`);
      check(await noDownloads(page, '.page-cup'), `#549 AC6 ${tag}: no download button or link on the cup page`);
      await page.locator('.cup-arch').scrollIntoViewIfNeeded();
      const m = await fit(page, '.cup-arch, .cup-arch *');
      check(m.n > 0 && !m.clipped.length && !m.outside.length && !m.over && !m.small.length && !m.raw.length && !errors.length && !warnings.length,
        `AC22 ${tag}: the list fits, no clipped text, keys at least 44 px, no raw keys or page errors (${JSON.stringify({...m, errors, warnings})})`);
      await shot(page, `archiv-liste-${w}x${h}-${lang}`);
      await page.click('.cup-arch-class[data-division="u13"] .cup-arch-row');
      await page.waitForSelector('.cup-arch-dialog .cup-arch-line');
      const lines = await page.evaluate(() => [...document.querySelectorAll('.cup-arch-dialog .cup-arch-line')].map(l => [...l.children].map(c => c.textContent.trim()).filter(Boolean).join(' ')));
      const want = lang === 'de'
        ? [/Spielbeginn/, /Beginn Abschnitt 1/, /Tor ESV Türkheim/, /Strafe 2 Min\. EV Pfronten #17/, /Tor EV Pfronten #9/, /Tor ESV Türkheim/, /Ende Abschnitt 1/, /Spielende/]
        : [/Game start/, /Start of period 1/, /Goal ESV Türkheim/, /Penalty 2 min EV Pfronten #17/, /Goal EV Pfronten #9/, /Goal ESV Türkheim/, /End of period 1/, /End of game/];
      check(lines.length === want.length && want.every((re, i) => re.test(lines[i])), `AC22 ${tag}: one tap shows the game's entries in order, numbers as entered, the correction applied (${JSON.stringify(lines)})`);
      const dm = await fit(page, '.cup-arch-dialog, .cup-arch-dialog *');
      const whole = await page.evaluate(() => { const r = document.querySelector('.cup-arch-dialog').getBoundingClientRect(); return r.left >= -0.5 && r.right <= innerWidth + 0.5; });
      check(whole && !dm.clipped.length && !dm.outside.length && !dm.small.length && !dm.raw.length, `AC22 ${tag}: the game dialog fits (${JSON.stringify(dm)})`);
      await shot(page, `archiv-spiel-${w}x${h}-${lang}`);
      check(await noDownloads(page, '.cup-arch-dialog'), `#549 AC6 ${tag}: no download button or link in the game dialog`);
      const key = (await archive(page)).games.find(g => g.slot === 'u13-g1').key;
      const hrefs = ['csv', 'json'].map(x => `/api/cup/archive/${encodeURIComponent(key)}.${x}`);
      const got = await Promise.all(hrefs.map(u => call(page, u)));
      check(got[0].status === 200 && /text\/csv/.test(got[0].type) && got[0].text.includes('penalty.start') && got[0].text.includes(';17;')
        && got[1].status === 200 && got[1].json?.slot === 'u13-g1' && got[1].json.rows.length === 8, `AC22 ${tag}: the game as CSV and JSON (${hrefs.join(', ')}: ${got.map(g => g.status).join(', ')})`);
      await ctx.close();
    }
  }
  {
    const {ctx, page} = await open(browser, base, 800, 480, 'de', '#start');
    const all = await Promise.all(['/api/cup/archive/all.csv', '/api/cup/archive/all.json'].map(u => call(page, u)));
    check(all[0].status === 200 && all[0].text.includes('u13-g1-') && all[0].text.includes('u11-g1-') && all[1].json?.games?.length === 2, 'AC22: the whole tournament as CSV and JSON holds both games');
    await ctx.close();
  }

  // ---- deleting: Admin only, after a question ----
  {
    const op = await open(browser, base, 800, 480, 'de', '#start', {admin: false});
    const key = (await archive(op.page)).games[0].key;
    const r = await call(op.page, `/api/cup/archive/${key}`, undefined, 'DELETE');
    check([401, 403].includes(r.status) && (await archive(op.page)).games.length === 2, `AC22: the operator cannot delete a game (${r.status})`);
    await op.ctx.close();
    for (const [w, h] of [[800, 480], [390, 844]]) {
      for (const lang of ['de', 'en']) {
        const {ctx, page, errors} = await open(browser, base, w, h, lang, '#admin/system');
        await page.waitForSelector('.cup-arch-admin-row .btn-danger:not([disabled])');
        await page.locator('.cup-arch-admin').scrollIntoViewIfNeeded();
        const m = await fit(page, '.cup-arch-admin, .cup-arch-admin *');
        check(!m.clipped.length && !m.outside.length && !m.small.length && !m.raw.length && !errors.length, `AC22 Admin ${w}x${h} ${lang}: the saved games fit (${JSON.stringify(m)})`);
        check(await noDownloads(page, '.cup-arch-admin'), `#549 AC6 Admin ${w}x${h} ${lang}: no download button or link on the saved games`);
        await shot(page, `archiv-admin-${w}x${h}-${lang}`);
        await page.click('.cup-arch-admin-row .cup-arch-open');      // from 31.12. there is no tile: the games open here too
        check(await until(() => page.evaluate(() => document.querySelectorAll('.cup-arch-dialog .cup-arch-line').length > 0)), `AC22 Admin ${w}x${h} ${lang}: a game opens from the Admin list`);
        await ctx.close();
      }
    }
    const {ctx, page} = await open(browser, base, 800, 480, 'de', '#admin/system');
    await page.waitForSelector('.cup-arch-admin-row .btn-danger:not([disabled])');
    await page.click('.cup-arch-admin-row .btn-danger');
    await page.waitForSelector('.dialog-small .btn-danger');
    check(await page.evaluate(() => /lässt sich nicht rückgängig machen/.test(document.querySelector('.dialog-small').textContent)), 'AC22: deleting asks first, it is never one tap');
    await shot(page, 'archiv-loeschen-frage-800x480-de');
    await page.click('.dialog-small .dialog-actions .btn:not(.btn-danger)');
    await new Promise(r => setTimeout(r, 400));
    check((await archive(page)).games.length === 2, 'AC22: "Abbrechen" keeps the game');
    await page.click('.cup-arch-admin-row .btn-danger');
    await page.click('.dialog-small .dialog-actions .btn-danger');
    check(await until(async () => (await archive(page)).games.length === 1 && await page.evaluate(() => document.querySelectorAll('.cup-arch-admin-row').length === 1)), 'AC22: after "Löschen" the game is gone from the archive and from the list');
    await ctx.close();
  }

  // ---- a failed write is shown, the game goes on; it goes when writing works again ----
  const folder = path.join(data, 'cup-archive');
  for (const lang of ['de', 'en']) {
    for (const [w, h] of [[800, 480], [390, 844]]) {
      const {ctx, page} = await open(browser, base, w, h, lang, '#game');
      await sure(page, '/api/cup/load', {slot: 'u13-g2'});
      await call(page, '/api/pregame/begin', {}); await call(page, '/api/clock/start', {});
      await until(async () => (await archive(page)).games.some(g => g.slot === 'u13-g2' && g.status === 'open'));
      fs.chmodSync(folder, 0o500);
      try {
        await call(page, '/api/score', {team: 'home', delta: 1});
        const shown = await until(() => page.evaluate(() => !!document.querySelector('.cup-strips .cup-arch-error:not([hidden])')));
        const txt = await page.evaluate(() => document.querySelector('.cup-arch-error')?.textContent || '');
        const s = (await call(page, '/api/state')).json;
        const keyBox = await page.evaluate(() => { const r = document.querySelector('.startstop').getBoundingClientRect(); return {h: Math.round(r.height), bottom: Math.round(r.bottom), right: Math.round(r.right), win: [innerWidth, innerHeight]}; });
        const key = keyBox.h >= 55 && keyBox.bottom <= keyBox.win[1] + 0.5 && keyBox.right <= keyBox.win[0] + 0.5;
        check(shown && txt.includes(lang === 'de' ? 'Speichern fehlgeschlagen' : 'saving failed') && s.clock.running && s.home.score === 1 && (w === 390 || key),
          `AC22 ${w}x${h} ${lang}: a failed write is shown on the Spiel page; the clock runs on, the goal counts (${txt}; running ${s.clock.running}; score ${s.home.score}; key ${JSON.stringify(keyBox)})`);
        await shot(page, `archiv-fehler-${w}x${h}-${lang}`);
      } finally {
        fs.chmodSync(folder, 0o700);
      }
      check(await until(() => page.evaluate(() => !document.querySelector('.cup-strips .cup-arch-error:not([hidden])'))), `AC22 ${w}x${h} ${lang}: the line goes when writing works again`);
      await sure(page, '/api/reset');
      await ctx.close();
    }
  }
}

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-cuparch-data-'));
  const base = `http://127.0.0.1:${port}`;
  const srv = spawn(process.env.PYTHON || 'python', ['-c', SERVER, String(port), data], {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'ignore']});
  const stop = () => new Promise(r => {
    const late = setTimeout(() => srv.kill('SIGKILL'), 10000);
    srv.once('exit', () => { clearTimeout(late); r(); });
    srv.kill('SIGTERM');
  });
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser, base, data);
  } finally {
    if (browser) await browser.close();
    await stop();
    try { fs.chmodSync(path.join(data, 'cup-archive'), 0o700); } catch { /* none */ }
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
