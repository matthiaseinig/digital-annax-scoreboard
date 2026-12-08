// Start page (issue #241), headless, `serve --mock` on a private port with live state (the websocket is not frozen), the red "Training laeuft"
// bar shown, the Eisplan stubbed with enough entries to overflow.
//  - Two columns (1280x800, 800x480): the mode tiles and the Eisplan card each scroll on their own. A wheel or touch swipe inside one moves
//    only that one, the other keeps its scrollTop, the page does not scroll.
//  - Phones (390x844, 360x740 portrait, 844x390 landscape): one page scroll as before; every tile and every Eisplan entry can be brought fully
//    on screen (and below the card's sticky header) by scrolling.
//  - Everywhere: no sideways scroll.
//
//   node tests/start_scroll_241_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python of the server: $PYTHON, else "python3".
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
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), path.join(process.env.NODE_PATH || '', 'playwright-core'), '/opt/node22/lib/node_modules/playwright', '/opt/homebrew/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
const SHOTS = opt('--shots');
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const berlin = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'});
const berlinIso = ms => {
  const d = new Date(ms);
  const wall = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin', dateStyle: 'short', timeStyle: 'medium'}).format(d).replace(' ', 'T');
  const off = new Intl.DateTimeFormat('en-US', {timeZone: 'Europe/Berlin', timeZoneName: 'longOffset'}).formatToParts(d).find(p => p.type === 'timeZoneName').value.replace('GMT', '') || '+00:00';
  return wall + off;
};
// a game row (teams, age group, mode line) is as tall as the rows of a real plan; the column lists eight slots at most
const entry = (i, from) => ({title: `Spieltermin: U13 ESVT - EV Buchloe Nr. ${i}`, start: berlinIso(Date.now() + from * 60000), end: berlinIso(Date.now() + (from + 20) * 60000), all_day: false, type: 'game',
  mode_kind: 'game', mode: 'DEB_U13', highlight: true, age_class: 'U13', home: 'ESV Türkheim', away: 'EV Buchloe', home_text: null, away_text: null, teams: [], faceoff: null});
// slots for today (every 25 min from now) and 24 for tomorrow (from 00:30 Berlin): overflows at every size, whatever time it is now
const [hh, mm] = new Intl.DateTimeFormat('en-GB', {timeZone: 'Europe/Berlin', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).format(new Date()).split(':').map(Number);
const toMidnight = 1440 - (hh * 60 + mm);
const TODAY = Array.from({length: 20}, (_, i) => entry(i + 1, 5 + i * 25)).filter(e => new Date(e.start).getTime() - Date.now() < (toMidnight - 30) * 60000);
const TOMORROW = Array.from({length: 24}, (_, i) => entry(i + 21, toMidnight + 30 + i * 25));
const scrollTop = (page, sel) => page.evaluate(s => document.querySelector(s).scrollTop, sel);
const rectOf = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); if (!e || e.hidden) return null; const r = e.getBoundingClientRect(); return {t: r.top, b: r.bottom}; }, sel);
const dims = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); return {st: e.scrollTop, sh: e.scrollHeight, ch: e.clientHeight, oy: getComputedStyle(e).overflowY}; }, sel);

/** One swipe (touch, via CDP) or wheel over the centre of ``sel``: finger moves up by ``dy`` px, the content scrolls down. */
async function swipe(page, cdp, sel, dy) {
  const r = await page.evaluate(s => { const b = document.querySelector(s).getBoundingClientRect(); return {x: b.left + b.width / 2, y: b.top + b.height / 2, h: b.height}; }, sel);
  dy = Math.min(dy, r.h * 0.6);   // the whole swipe stays inside the box
  const y0 = r.y + dy / 2, steps = 8;
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: r.x, y: y0}]});
  for (let i = 1; i <= steps; i++) await cdp.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: [{x: r.x, y: y0 - dy * i / steps}]});
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  await page.waitForTimeout(600);
}
async function wheel(page, sel, dy) {
  const r = await page.evaluate(s => { const b = document.querySelector(s).getBoundingClientRect(); return {x: b.left + b.width / 2, y: b.top + b.height / 2}; }, sel);
  await page.mouse.move(r.x, r.y);
  await page.mouse.wheel(0, dy);
  await page.waitForTimeout(400);
}

const BOTH = [[1280, 800], [800, 480]], PHONES = [[390, 844], [360, 740], [844, 390]];
const post = (base, p, body) => fetch(base + p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});

async function size(browser, base, w, h, split) {
  const tag = `${w}x${h}: `;
  const ctx = await browser.newContext({viewport: {width: w, height: h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.route('**/api/light/hall', r => r.abort());
  await page.route(/\/api\/eisplan\?date=/, route => {
    const date = new URL(route.request().url()).searchParams.get('date');
    const today = berlin.format(new Date());
    route.fulfill({json: {date, configured: true, covered: true, stale: false, entries: date === today ? TODAY : TOMORROW}});
  });
  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('.start-eisplan .eis-slot');
  await page.waitForSelector('.tile-grid-start .tile-title');
  await page.waitForSelector('.resume-running:not([hidden])');
  await page.waitForTimeout(900);
  const cdp = await ctx.newCDPSession(page);
  const T = '.tile-grid-start', E = '.start-eisplan', P = '.page-start';
  if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `start-241-${w}x${h}.png`)}); }
  const x = await page.evaluate(() => ({doc: document.documentElement.scrollWidth, body: document.body.scrollWidth, win: innerWidth, page: document.querySelector('.page-start').scrollWidth, pageC: document.querySelector('.page-start').clientWidth}));
  check(x.doc <= x.win && x.body <= x.win && x.page <= x.pageC, tag + `no sideways scroll (document ${x.doc}, body ${x.body}, window ${x.win}, page ${x.page}/${x.pageC})`);
  const bar = await rectOf(page, '.resume-running'), body = await rectOf(page, '.start-body');
  check(bar && body.t >= bar.b - 1, tag + `the running bar shows above the tiles and the Eisplan (bar bottom ${bar && Math.round(bar.b)}, body top ${Math.round(body.t)})`);
  const hs = await page.evaluate(() => [...document.querySelectorAll('.tile-grid-start > .tile')].map(t => Math.round(t.getBoundingClientRect().height)));
  check(Math.min(...hs) >= 140, tag + `no tile is squashed (heights ${hs.join(', ')})`);

  if (split) {
    const dt = await dims(page, T), de = await dims(page, E), pg = await dims(page, P);
    check(dt.sh > dt.ch + 20 && /auto|scroll/.test(dt.oy), tag + `the tile grid overflows and scrolls itself (scrollHeight ${dt.sh}, clientHeight ${dt.ch}, overflow-y ${dt.oy})`);
    check(de.sh > de.ch + 20 && /auto|scroll/.test(de.oy), tag + `the Eisplan overflows and scrolls itself (scrollHeight ${de.sh}, clientHeight ${de.ch}, overflow-y ${de.oy})`);
    check(pg.sh <= pg.ch + 1, tag + `the page itself does not scroll (scrollHeight ${pg.sh}, clientHeight ${pg.ch})`);
    for (const how of ['touch', 'wheel']) {
      const act = (sel, dy) => (how === 'touch' ? swipe(page, cdp, sel, dy) : wheel(page, sel, dy));
      let t0 = await scrollTop(page, T), e0 = await scrollTop(page, E), p0 = await scrollTop(page, P);
      await act(E, 220);
      let t1 = await scrollTop(page, T), e1 = await scrollTop(page, E), p1 = await scrollTop(page, P);
      check(e1 > e0, tag + `${how} in the Eisplan: its scrollTop changes (${e0} -> ${e1})`);
      check(t1 === t0 && p1 === p0, tag + `${how} in the Eisplan: the tiles stay put (${t0} -> ${t1}), the page too (${p0} -> ${p1})`);
      t0 = t1; e0 = e1; p0 = p1;
      await act(T, 160);
      t1 = await scrollTop(page, T); e1 = await scrollTop(page, E); p1 = await scrollTop(page, P);
      check(t1 > t0, tag + `${how} on the tiles: their scrollTop changes (${t0} -> ${t1})`);
      check(e1 === e0 && p1 === p0, tag + `${how} on the tiles: the Eisplan stays put (${e0} -> ${e1}), the page too (${p0} -> ${p1})`);
      await page.evaluate(s => { const e = document.querySelector(s); e.scrollTop = e.scrollHeight; }, E);
      t0 = await scrollTop(page, T);
      await act(E, 220);
      t1 = await scrollTop(page, T);
      check(t1 === t0, tag + `${how} at the end of the Eisplan: the tiles do not follow (${t0} -> ${t1})`);
      await page.evaluate(s => { document.querySelector(s).scrollTop = 0; }, E);
      await page.evaluate(s => { document.querySelector(s).scrollTop = 0; }, T);
    }
  }
  // every tile and every entry can be brought fully on screen (below the sticky header of the card) by scrolling; two columns and phones alike
  const reach = await page.evaluate(() => {
    const view = document.querySelector('#view').getBoundingClientRect(), lo = Math.max(view.top, 0), hi = Math.min(view.bottom, innerHeight);
    const head = document.querySelector('.start-eis-head');
    const bad = [];
    const test = (el, name, below) => {
      el.scrollIntoView({block: 'nearest'});
      const r = el.getBoundingClientRect(), floor = Math.max(lo, below ? below.getBoundingClientRect().bottom : lo);
      if (r.top < floor - 1 || r.bottom > hi + 1) bad.push(`${name} ${Math.round(r.top)}..${Math.round(r.bottom)} (visible ${Math.round(floor)}..${Math.round(hi)})`);
    };
    document.querySelectorAll('.tile-grid-start > *').forEach((t, i) => test(t, 'tile ' + i, null));
    document.querySelectorAll('.start-eisplan .eis-slot').forEach((t, i) => test(t, 'entry ' + i, head));
    return {bad, n: [document.querySelectorAll('.tile-grid-start > *').length, document.querySelectorAll('.start-eisplan .eis-slot').length]};
  });
  check(reach.bad.length === 0, tag + `all ${reach.n[0]} tiles and ${reach.n[1]} entries can be fully on screen, entries below the card header (${reach.bad.slice(0, 4).join('; ')})`);
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-start241-'));
  const srv = spawn(process.env.PYTHON || 'python3', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  const base = `http://127.0.0.1:${port}`;
  let browser = null;
  try {
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
    await post(base, '/api/config', {language: 'de'});
    await post(base, '/api/reset', {});
    const r = await post(base, '/api/disco', {active: true, kind: 'training'});   // the red "Training laeuft gerade" bar
    if (!r.ok) throw new Error('training did not start: ' + r.status);
    browser = await chromium.launch({headless: true, ...(process.env.CHROME ? {executablePath: process.env.CHROME} : {})});
    for (const [w, h] of BOTH) await size(browser, base, w, h, true);
    for (const [w, h] of PHONES) await size(browser, base, w, h, false);
  } catch (e) {
    failures.push(String(e && e.stack || e));
    console.error(e);
  } finally {
    if (browser) await browser.close();
    srv.kill();
    fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('ok');
}
main();
