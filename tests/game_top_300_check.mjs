// Issue #300: the keys at the top of the Spiel page, the bottom key of the wide Verlauf view and the Uhr stellen dialog, in a real headless browser against
//   `serve --mock` on a private port.
//   AC-G1  the period/strength chip has the same air above (to the key row) and below (to the top of the digits), at least 8 px
//   AC-G2  Spiel abbrechen sits where the Verlauf key was (third key of the action row); Verlauf is under it and the key left of it, as wide as the two
//   AC-G3  the gap between the action row and the row under it (Uhr stellen, Verlauf, Licht) is small (10 px at most; it was 23 px)
//   AC-G4  Uhr stellen is centred under Drittel beenden, Licht under Spielmodus
//   AC-V1  wide Verlauf view: START/PAUSE has the top, bottom and corner radius of the two Strafe keys, a smaller text, and the play-by-play ends above it
//   AC-U1  Uhr stellen: the digit keys are big (100 x 72 px and up), nearly square (at most 1.4 wide per high), rounded, the dialog fits the window and the
//          time display is smaller than before
//   node tests/game_top_300_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

async function open(browser, base, size, view) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  await ctx.addInitScript(v => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', v); } catch { /* none */ } }, view);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  await post(page, '/api/score', {team: 'home', delta: 1});
  await post(page, '/api/penalty/add', {team: 'home', number: 7, minutes: 2, double: false, name: '', misconduct: false});
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(800);
  return {ctx, page, errors};
}

// the Zeitnehmer view: AC-G1 .. AC-G4
async function top(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const {ctx, page, errors} = await open(browser, base, size, 'spiel');
  const m = await page.evaluate(() => {
    const R = s => document.querySelector(s).getBoundingClientRect();
    const clock = document.querySelector('.tk-clock'), cs = getComputedStyle(clock), c = clock.getBoundingClientRect();
    const cv = document.createElement('canvas').getContext('2d'); cv.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
    const mt = cv.measureText('0'), lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.05;
    const glyph = c.top + (lh - (mt.fontBoundingBoxAscent + mt.fontBoundingBoxDescent)) / 2 + mt.fontBoundingBoxAscent - mt.actualBoundingBoxAscent;   // top of the digits
    const ctl = R('.tk-ctl'), chip = R('.tk-head .pp-versus'), pe = R('.g-period'), ap = R('.g-all-pens'), ab = R('.g-abort'), gm = R('.g-gamemode'), vl = R('.g-verlauf'), uh = R('.tk-setclock'), li = R('.light-quick-status');
    const row1 = [pe, ap, ab, gm], ce = r => (r.left + r.right) / 2;
    const pg = document.querySelector('.page-game');
    const out = [...pg.querySelectorAll('button')].filter(e => e.getClientRects().length).filter(e => { const r = e.getBoundingClientRect(); return r.left < -0.5 || r.right > innerWidth + 0.5 || r.top < -0.5 || r.bottom > innerHeight + 0.5; }).length;
    return {above: chip.top - ctl.bottom, below: glyph - chip.bottom, gap: ctl.top - Math.max(...row1.map(r => r.bottom)),
      order: [pe, ap, ab, gm].every((r, i, a) => i === 0 || a[i - 1].right <= r.left + 1) && Math.abs(pe.top - ab.top) < 1,
      vlSpan: [vl.left - ap.left, vl.right - ab.right, vl.top - ab.bottom], uhr: ce(uh) - ce(pe), licht: ce(li) - ce(gm), out, docH: document.documentElement.scrollHeight, vis: vl.width > 0 && ab.width > 0};
  });
  check(m.above >= 8 && m.below >= 8 && Math.abs(m.above - m.below) <= 3, `${tag} AC-G1: the chip has equal air above (${m.above.toFixed(1)} px) and below (${m.below.toFixed(1)} px)`);
  check(m.vis && m.order && Math.abs(m.vlSpan[0]) <= 1 && Math.abs(m.vlSpan[1]) <= 1 && m.vlSpan[2] > 0, `${tag} AC-G2: Abbrechen is the third key of the action row, Verlauf under Strafen and Abbrechen as wide as both (${m.vlSpan.map(x => x.toFixed(1)).join(', ')})`);
  check(m.gap >= 0 && m.gap <= 10, `${tag} AC-G3: the gap between the action row and the row under it is ${m.gap.toFixed(1)} px`);
  check(Math.abs(m.uhr) <= 1 && Math.abs(m.licht) <= 1, `${tag} AC-G4: Uhr stellen is centred under Drittel beenden (${m.uhr.toFixed(1)}) and Licht under Spielmodus (${m.licht.toFixed(1)})`);
  check(m.out === 0 && m.docH <= size.h, `${tag}: nothing leaves the window, no page scroll (${m.out} keys out, ${m.docH} of ${size.h})`);
  await page.click('.g-verlauf'); await page.waitForTimeout(400);
  check(await page.evaluate(() => localStorage.getItem('stadionuhr.game.view') === 'verlauf'), `${tag}: the Verlauf key in its new place still opens the Verlauf view`);
  check(errors.length === 0, `${tag}: no page errors (${errors.join('; ')})`);
  await shot(page, `top-${tag}`);
  await ctx.close();
}

// the wide Verlauf view: AC-V1
async function bottom(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const {ctx, page} = await open(browser, base, size, 'verlauf');
  const m = await page.evaluate(() => {
    const R = s => document.querySelector(s).getBoundingClientRect(), cs = s => getComputedStyle(document.querySelector(s));
    const st = R('.startstop'), sh = R('.g-home .g-penalty'), sg = R('.g-guest .g-penalty'), pb = R('.g-pbp');
    return {top: [st.top - sh.top, st.top - sg.top], bottom: [st.bottom - sh.bottom, st.bottom - sg.bottom], rad: [cs('.startstop').borderRadius, cs('.g-home .g-penalty').borderRadius], font: parseFloat(cs('.startstop').fontSize), pbp: pb.bottom - st.top};
  });
  check(m.top.every(d => Math.abs(d) <= 1) && m.bottom.every(d => Math.abs(d) <= 1), `${tag} AC-V1: START/PAUSE has the top and bottom of both Strafe keys (${m.top.map(x => x.toFixed(1))} / ${m.bottom.map(x => x.toFixed(1))})`);
  check(m.rad[0] === m.rad[1], `${tag} AC-V1: the same corner radius as the Strafe keys (${m.rad.join(' / ')})`);
  check(m.font <= 40, `${tag} AC-V1: the text is smaller (${m.font} px, it was 60 px and up)`);
  check(m.pbp <= 1, `${tag} AC-V1: the play-by-play ends above the key (${m.pbp.toFixed(1)})`);
  await shot(page, `bottom-${tag}`);
  await ctx.close();
}

// Uhr stellen: AC-U1
async function dialog(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const {ctx, page} = await open(browser, base, size, 'spiel');
  await page.click('.tk-setclock'); await page.waitForSelector('.dialog-clock .keypad'); await page.waitForTimeout(400);
  const m = await page.evaluate(() => {
    const keys = [...document.querySelectorAll('.dialog-clock .keypad .key')].map(e => e.getBoundingClientRect()), d = document.querySelector('.dialog-clock').getBoundingClientRect();
    const k = document.querySelector('.dialog-clock .keypad .key'), dg = document.querySelector('.dialog-clock .clock-digits');
    return {n: keys.length, w: Math.min(...keys.map(r => r.width)), h: Math.min(...keys.map(r => r.height)), ratio: Math.max(...keys.map(r => r.width / r.height)), rad: parseFloat(getComputedStyle(k).borderTopLeftRadius),
      fits: d.top >= 0 && d.bottom <= innerHeight && d.left >= 0 && d.right <= innerWidth, font: parseFloat(getComputedStyle(dg).fontSize), ok: !!document.querySelector('.dialog-clock .btn-blue'),
      okIn: (r => r.bottom <= innerHeight)(document.querySelector('.dialog-clock .btn-blue').getBoundingClientRect())};
  });
  check(m.n === 12 && m.w >= 100 && m.h >= 72, `${tag} AC-U1: the digit keys are big (${Math.round(m.w)} x ${Math.round(m.h)} px, they were 120 x 55)`);
  check(m.ratio <= 1.4 && m.rad >= 16, `${tag} AC-U1: nearly square (${m.ratio.toFixed(2)} wide per high) and rounded (${m.rad} px)`);
  check(m.fits && m.okIn, `${tag} AC-U1: the larger dialog fits the window with its Übernehmen key`);
  check(m.font <= 74, `${tag} AC-U1: the time display is smaller (${m.font} px, it was ${size.h >= 800 ? '83' : '96'} px)`);
  await page.click('.dialog-clock .keypad .key:nth-child(5)'); await page.click('.dialog-clock .keypad .key:nth-child(2)');
  check(await page.evaluate(() => [...document.querySelectorAll('.dialog-clock .clock-digits')].map(e => e.textContent).join(':') === '05:20' || [...document.querySelectorAll('.dialog-clock .clock-digits')].map(e => e.textContent).join(':') === '00:52'), `${tag}: the keys still type the time`);
  await shot(page, `uhr-${tag}`);
  await ctx.close();
}

// the compact sizes keep working: 800x480 (all keys inside, no scroll), the phone (no page error)
async function small(browser, base) {
  const {ctx, page, errors} = await open(browser, base, {w: 800, h: 480}, 'spiel');
  const m = await page.evaluate(() => {
    const pg = document.querySelector('.page-game');
    const out = [...pg.querySelectorAll('button')].filter(e => e.getClientRects().length).filter(e => { const r = e.getBoundingClientRect(); return r.left < -0.5 || r.right > innerWidth + 0.5 || r.top < -0.5 || r.bottom > innerHeight + 0.5; }).length;
    const ctl = document.querySelector('.tk-ctl').getBoundingClientRect(), ab = document.querySelector('.g-abort').getBoundingClientRect(), vl = document.querySelector('.g-verlauf').getBoundingClientRect();
    return {out, docH: document.documentElement.scrollHeight, rows: vl.top >= ab.bottom - 1 && ctl.top < vl.top + 1};
  });
  check(m.out === 0 && m.docH <= 480 && m.rows, `800x480: all keys inside the window, no scroll, Verlauf under Abbrechen (${JSON.stringify(m)})`);
  await shot(page, 'top-800x480');
  // #378: the clock dialog at the device size keeps Übernehmen fully visible without scrolling, keys at least 48 px
  await page.click('.tk-setclock'); await page.waitForSelector('.dialog-clock .keypad'); await page.waitForTimeout(300);
  const u = await page.evaluate(() => {
    const d = document.querySelector('.dialog-clock'), body = d.querySelector('.dialog-body'), r = d.querySelector('.dialog-actions .btn-blue').getBoundingClientRect();
    const hs = [...d.querySelectorAll('.keypad .key, .clock-col .btn, .dialog-actions .btn')].map(e => e.getBoundingClientRect().height);
    return {okIn: r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth, scroll: body.scrollHeight > body.clientHeight + 1, minKey: Math.round(Math.min(...hs))};
  });
  check(u.okIn && !u.scroll && u.minKey >= 48, `800x480: the Uhr stellen dialog shows Übernehmen without scrolling, keys at least 48 px (${JSON.stringify(u)})`);
  await shot(page, 'uhr-800x480');
  await page.click('.dialog-clock .dialog-actions .btn:not(.btn-blue)');
  await ctx.close();
  const p = await open(browser, base, {w: 390, h: 844}, 'spiel');
  const ph = await p.page.evaluate(() => { const r = s => document.querySelector(s).getBoundingClientRect(), vl = r('.g-verlauf'), uh = r('.tk-setclock'), li = r('.light-quick-status');
    return {row: Math.abs(vl.top - uh.top) < 12 && uh.right <= vl.left && vl.right <= li.left, inside: vl.left >= 0 && li.right <= innerWidth, abort: r('.g-abort').width > 0}; });
  check(ph.row && ph.inside && ph.abort && p.errors.length === 0, `390x844: Uhr stellen, Verlauf and Licht are one row, Abbrechen is in the action keys (${JSON.stringify(ph)})`);
  await shot(p.page, 'top-390x844');
  await p.ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-game300-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of [{w: 1280, h: 800}, {w: 1366, h: 1024}, {w: 1920, h: 1080}]) await top(browser, base, size);
    for (const size of [{w: 1200, h: 790}, {w: 1280, h: 800}, {w: 1366, h: 1024}, {w: 1920, h: 1080}]) await bottom(browser, base, size);
    for (const size of [{w: 1280, h: 800}, {w: 1920, h: 1080}]) await dialog(browser, base, size);
    await small(browser, base);
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  if (failures.length) { console.error(`\n${failures.length} failure(s)`); process.exit(1); }
  console.log('\nall checks passed');
}
main().catch(e => { console.error(e); process.exit(1); });
