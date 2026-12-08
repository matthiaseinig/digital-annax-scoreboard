// #249: the panel keeps the 10-min boxes beside the penalty rows and gets a third box per team beside the reserve row: the
// first 10 of the reserve list, "ohne Punkt" while it counts without a lamp, "wartet" while its 2 runs, "+n" for more.
// The reserve row shows only minors and majors. The tile lamps and the board view (#board) mirror the XD lamp ("lit").
// Real browser (headless) against `serve --mock` on a private port, 1280x800 and the Strafen page. Penalties via the API.
// The other sizes (verifier of PR #265): at 1280x800 "ohne Punkt" keeps clear of the box's border; at 800x480 the reserve
// row (and the third box) is hidden, so a chip on the Strafe key shows the third 10's number and state; at 390x844 the
// third box scrolls into view above the sticky START key.
//   node tests/misconduct_249_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). $PYTHON.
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

const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const settle = (page, ms = 700) => page.waitForTimeout(ms);
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const add = (page, team, number, minutes, misconduct = false) => post(page, '/api/penalty/add', {team, number, minutes, double: false, name: '', misconduct});
const texts = (page, sel) => page.evaluate(s => [...document.querySelectorAll(s)].map(e => e.textContent.replace(/\s+/g, ' ').trim()), sel);

async function run(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, colorScheme: 'dark'});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  await page.reload(); await page.waitForSelector('#app[data-role]'); await settle(page, 900);
  const tiles = side => texts(page, `.g-${side} .g-pens .m-tile`);
  const n = await page.evaluate(() => ['home', 'guest'].map(s => document.querySelectorAll(`.g-${s} .g-pens .m-tile`).length));
  check(n[0] === 3 && n[1] === 3, `three 10-min boxes per team (${n})`);
  const inReserve = await page.evaluate(() => ['home', 'guest'].map(s => !!document.querySelector(`.g-${s} .g-pen-row-reserve .m-tile`)));
  check(inReserve.every(Boolean), 'the third box sits beside the reserve row');
  check((await tiles('home')).every(x => /frei/.test(x)), `all boxes free at first (${await tiles('home')})`);
  // three 10s and a waiting minor
  await add(page, 'home', 5, 10); await add(page, 'home', 6, 10); await add(page, 'home', 7, 10);
  await add(page, 'home', 11, 2); await add(page, 'home', 12, 2); await add(page, 'home', 13, 2);
  check(await until(async () => /#7/.test((await tiles('home'))[2] || '')), `third 10 in the third box (${(await tiles('home'))[2]})`);
  const t3 = (await tiles('home'))[2];
  check(/ohne Punkt/.test(t3) && /\d+:\d\d/.test(t3), `third box: number, time, "ohne Punkt" (${t3})`);
  check(/#5/.test((await tiles('home'))[0]) && /#6/.test((await tiles('home'))[1]), `lamps 1 and 2 keep #5 and #6 (${await tiles('home')})`);
  await until(async () => /#13/.test((await texts(page, '.g-home .g-pen-reserve'))[0]));
  const res = (await texts(page, '.g-home .g-pen-reserve'))[0];
  check(/#13/.test(res) && !/#7/.test(res), `the reserve row shows the waiting minor, not the 10 (${res})`);
  const unlit = await page.evaluate(() => document.querySelector('.g-home .g-pen-row-reserve .m-tile').classList.contains('unlit'));
  check(unlit, 'third box marked unlit');
  await add(page, 'home', 8, 10);
  check(await until(async () => /\+1/.test((await tiles('home'))[2] || '')), `a fourth 10: "+1" in the third box (${(await tiles('home'))[2]})`);
  // a 2+10 for the guest with two 10s on the lamps: the 10 waits for its 2 in the third box
  await add(page, 'guest', 3, 10); await add(page, 'guest', 4, 10); await add(page, 'guest', 9, 2, true);
  check(await until(async () => /#9/.test((await tiles('guest'))[2] || '')), `guest 2+10 in the third box (${(await tiles('guest'))[2]})`);
  const g3 = (await tiles('guest'))[2];
  check(/wartet/.test(g3) && !/ohne Punkt/.test(g3), `a 2+10 that waits for its 2 reads "wartet" (${g3})`);
  await shot(page, 'spiel-third-box-1280x800');
  // the tile lamps mirror the snapshot's lit (blink): lamp 1 with 5 s left blinks while the clock runs
  await post(page, '/api/misconduct/edit', {team: 'home', row: 0, remaining: 6});
  await post(page, '/api/clock/start');
  const seen = new Set();
  const end = Date.now() + 2600;
  while (Date.now() < end) {
    const [lit, on] = await page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => [s.home.misconduct_rows[0].lit, document.querySelector('.g-home .g-pens .m-tile .lamp').classList.contains('on')]));
    seen.add(`${lit}/${on}`);
    await new Promise(r => setTimeout(r, 90));
  }
  check(seen.has('false/false') || seen.has('true/false'), `the tile lamp goes dark in the blink (${[...seen]})`);
  check(seen.has('true/true'), `the tile lamp is lit in the blink's first half (${[...seen]})`);
  // the Strafen page: the same three boxes
  await page.goto(`${base}/panel#penalties`); await settle(page, 900);
  const pn = await page.evaluate(() => ['home', 'guest'].map(s => document.querySelectorAll(`.p-${s} .p-slot-row .m-tile`).length));
  check(pn[0] === 3 && pn[1] === 3, `Strafen page: three boxes per team (${pn})`);
  const p3 = (await texts(page, '.p-home .p-slot-row-reserve .m-tile'))[0] || '';
  check(/#7/.test(p3) && /\+1/.test(p3), `Strafen page: third box (${p3})`);
  await shot(page, 'strafen-third-box-1280x800');
  // the board view: two lamps per side, as the XD (the third has no lamp); the lamp follows lit
  await page.goto(`${base}/panel#board`); await settle(page, 900);
  const bl = await page.evaluate(() => document.querySelectorAll('.bv-home .bv-lamp').length);
  check(bl === 2, `board view: two lamps per side (${bl})`);
  const bseen = new Set();
  const bend = Date.now() + 2000;
  while (Date.now() < bend) {
    bseen.add(await page.evaluate(() => document.querySelector('.bv-home .bv-lamp').classList.contains('on')));
    await new Promise(r => setTimeout(r, 90));
  }
  const st = await page.evaluate(() => fetch('/api/state').then(r => r.json()));
  check(bseen.has(false) || st.home.misconduct_rows[0].gap > 0, `board view lamp 1 blinks or is in its gap (${[...bseen]}, gap ${st.home.misconduct_rows[0].gap})`);
  await post(page, '/api/clock/stop');
  await ctx.close();
}

async function freshGame(browser, base, width, height) {
  const ctx = await browser.newContext({viewport: {width, height}, colorScheme: 'dark'});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  await add(page, 'home', 5, 10); await add(page, 'home', 6, 10); await add(page, 'home', 7, 10);
  await add(page, 'guest', 3, 10); await add(page, 'guest', 4, 10); await add(page, 'guest', 9, 2, true);
  await page.reload(); await page.waitForSelector('#app[data-role]'); await settle(page, 900);
  return {ctx, page};
}

async function sizes(browser, base) {
  // 1280x800: the "ohne Punkt" label sits inside the third box with room to its border (2 px) on both sides
  {
    const {ctx, page} = await freshGame(browser, base, 1280, 800);
    const gap = await page.evaluate(() => {
      const tile = document.querySelector('.g-home .g-pen-row-reserve .m-tile'), lamp = tile.querySelector('.lamp');
      const a = tile.getBoundingClientRect(), b = lamp.getBoundingClientRect();
      return {text: lamp.textContent, left: b.left - a.left - tile.clientLeft, right: a.right - b.right - tile.clientLeft};
    });
    check(/ohne Punkt/i.test(gap.text) && gap.left >= 2 && gap.right >= 2,
      `1280x800: "ohne Punkt" keeps clear of the box border (${gap.text}: ${gap.left.toFixed(1)} / ${gap.right.toFixed(1)} px)`);
    await shot(page, 'game-third-box-1280x800');
    await ctx.close();
  }
  // 800x480: the reserve row is hidden; the Strafe key carries the third 10 as a chip (number and state), the badge counts
  // the waiting minors and majors only
  {
    const {ctx, page} = await freshGame(browser, base, 800, 480);
    const chip = side => page.evaluate(sd => {
      const c = document.querySelector(`.g-${sd} .g-penalty .g-ten-chip`), key = document.querySelector(`.g-${sd} .g-penalty`);
      if (!c || c.hidden || getComputedStyle(c).display === 'none') return null;
      const a = key.getBoundingClientRect(), b = c.getBoundingClientRect();
      const label = key.querySelector(':scope > span:not(.g-pen-badge):not(.g-ten-chip)').getBoundingClientRect();
      return {text: c.textContent.replace(/\s+/g, ' ').trim(), inside: b.left >= a.left && b.right <= a.right && b.top >= a.top && b.bottom <= a.bottom,
        clear: label.bottom <= b.top + 1, fits: c.scrollWidth <= c.clientWidth + 1};
    }, side);
    const hidden = await page.evaluate(() => getComputedStyle(document.querySelector('.g-home .g-pen-row-reserve')).display === 'none');
    check(hidden, '800x480: the reserve row and the third box are hidden');
    const h1 = await chip('home'), g1 = await chip('guest');
    check(!!h1 && /#7/.test(h1.text) && /ohne Punkt/i.test(h1.text), `800x480: the Strafe key shows the third 10 and "ohne Punkt" (${h1 && h1.text})`);
    check(!!g1 && /#9/.test(g1.text) && /wartet/i.test(g1.text), `800x480: a waiting 2+10 reads "wartet" on the chip (${g1 && g1.text})`);
    check(!!h1 && h1.inside && h1.clear && h1.fits && !!g1 && g1.inside && g1.clear && g1.fits, `800x480: the chip fits the Strafe key below its label (${JSON.stringify([h1, g1])})`);
    const badge = () => page.evaluate(() => { const b = document.querySelector('.g-home .g-pen-badge'); return b && !b.hidden && getComputedStyle(b).display !== 'none' ? b.textContent : null; });
    check(await badge() === null, `800x480: no "+n" badge for 10s alone (${await badge()})`);
    await add(page, 'home', 11, 2); await add(page, 'home', 12, 2); await add(page, 'home', 13, 2); await add(page, 'home', 8, 10);
    check(await until(async () => (await badge()) === '+1'), `800x480: the badge counts the waiting minor only (${await badge()})`);
    const apart = await page.evaluate(() => {
      const key = document.querySelector('.g-home .g-penalty'), b = key.querySelector('.g-pen-badge').getBoundingClientRect();
      const l = key.querySelector(':scope > span:not(.g-pen-badge):not(.g-ten-chip)').getBoundingClientRect();
      return b.bottom <= l.top + 1 || b.left >= l.right - 1;
    });
    check(apart, '800x480: the badge does not cover the Strafe label');
    check(await until(async () => /#7 \+1/.test(((await chip('home')) || {}).text || '')), `800x480: a fourth 10 adds "+1" on the chip (${((await chip('home')) || {}).text})`);
    await shot(page, 'game-chip-800x480');
    await ctx.close();
  }
  // 390x844: the page scrolls; at its end the third box is in full view above the sticky START key
  {
    const {ctx, page} = await freshGame(browser, base, 390, 844);
    const view = await page.evaluate(async () => {
      const tile = document.querySelector('.g-home .g-pen-row-reserve .m-tile');
      let sc = tile.parentElement;
      while (sc && !(sc.scrollHeight > sc.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
      (sc || document.scrollingElement).scrollTop = 1e6;
      await new Promise(r => setTimeout(r, 300));
      const a = tile.getBoundingClientRect(), start = document.querySelector('.page-game .startstop').getBoundingClientRect();
      const pts = [[a.left + 4, a.top + 4], [a.right - 4, a.top + 4], [a.left + 4, a.bottom - 4], [a.right - 4, a.bottom - 4], [a.left + a.width / 2, a.top + a.height / 2]];
      return {above: a.bottom <= start.top, onTop: pts.every(([x, y]) => tile.contains(document.elementFromPoint(x, y))), tile: Math.round(a.bottom), start: Math.round(start.top)};
    });
    check(view.above && view.onTop, `390x844: the third box scrolls into full view above START (box bottom ${view.tile}, START top ${view.start})`);
    await shot(page, 'game-third-box-390x844');
    await ctx.close();
  }
}

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-mis249-data-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch();
    await run(browser, base);
    await sizes(browser, base);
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
