// Eisplan look (issue #298), AC-E1 to AC-E4 plus no overflow at 1280x800, 800x480 and 390x844 (headless, `serve --mock`, plan stubbed):
//   AC-E1 calendar days are squares with rounded corners; AC-E2 every start key has one width, the play icon on its right, the label in front of it;
//   AC-E3 the tags of Eisdisco, Freier Lauf, Training and Spiel have distinct colours, those of the Start tiles; AC-E4 Celtics yellow, Young Celtics blue.
//   node tests/eisplan_look_298_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]
// (the harness below is the one of eisplan_page_244_check.mjs) The Eisplan tab (issue #244) in a real browser against `serve --mock` on a private port, at 1280x800, 800x480 and 390x844 (headless):
// the month calendar picks a day and the list changes, the month arrows work, each start button says what it starts, the pills sit inside
// their row under the title, the list scrolls on its own and nothing scrolls sideways. The plan is a stub (page.route).
//
//   node tests/eisplan_page_244_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const SHOTS = opt('--shots');
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };

const berlin = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'});
const berlinIso = ms => {
  const d = new Date(ms);
  const wall = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin', dateStyle: 'short', timeStyle: 'medium'}).format(d).replace(' ', 'T');
  const off = new Intl.DateTimeFormat('en-US', {timeZone: 'Europe/Berlin', timeZoneName: 'longOffset'}).formatToParts(d).find(p => p.type === 'timeZoneName').value.replace('GMT', '') || '+00:00';
  return wall + off;
};
const entry = (title, from, to, extra = {}) => ({title, start: berlinIso(Date.now() + from * 60000), end: berlinIso(Date.now() + to * 60000), all_day: false, type: 'training',
  mode_kind: null, mode: null, highlight: false, age_class: null, home: null, away: null, home_text: null, away_text: null, teams: [], faceoff: null, ...extra});
const game = (title, from, to, cls, mode, home, away, faceoff = null) => entry(title, from, to, {type: 'game', mode_kind: 'game', mode, highlight: true, age_class: cls, home, away, faceoff});
// [entry, what its start button must say (null: no button)]
const TODAY = [
  [entry('Training U9 (vorbei)', -180, -120, {age_class: 'U9', mode_kind: 'training', highlight: true}), 'Training starten'],
  [game('Spieltermin: U13 ESVT - EV Buchloe', -30, 60, 'U13', 'DEB_U13', 'ESV Türkheim', 'EV Buchloe', `${berlin.format(new Date())}T18:00:00+01:00`), 'Young-Celtics-Spiel starten'],
  [entry('Training U11', 90, 150, {age_class: 'U11', mode_kind: 'training', highlight: true}), 'Training starten'],
  [game('Vorbereitungsspiel Senioren: ESVT - EV Fürstenfeldbruck', 180, 300, 'Senioren', 'FRIENDLY', 'ESV Türkheim', 'EV Fürstenfeldbruck'), 'Celtics-Spiel starten'],
  [entry('Publikumslauf', 330, 390, {type: 'public', mode_kind: 'free', highlight: true}), 'Freier Lauf starten'],
  [entry('Eisdisco', 400, 460, {type: 'party', mode_kind: 'disco', highlight: true}), 'Eisdisco starten'],
  [entry('Eiskunstlauf Kinder', 470, 520, {mode_kind: 'figure', highlight: true, age_class: 'U9'}), 'Eiskunstlauf starten'],
  ...Array.from({length: 10}, (_, i) => [entry('Training Gruppe ' + (i + 1), 530 + i * 60, 585 + i * 60), null]),
];
const OTHER = [[entry('Eisdisco Sonntag', 60, 120, {type: 'party', mode_kind: 'disco', highlight: true}), 'Eisdisco starten']];
const day = (date, entries) => ({date, configured: true, covered: true, stale: false, entries});

async function open(browser, base, size) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.routeWebSocket(/\/ws$/, ws => { const server = ws.connectToServer(); let first = true; server.onMessage(m => { if (first) { first = false; ws.send(m); } }); });
  await page.route('**/api/light/hall', r => r.abort());
  await page.route(/\/api\/eisplan\?date=/, route => {
    const date = new URL(route.request().url()).searchParams.get('date');
    route.fulfill({json: day(date, (date === berlin.format(new Date()) ? TODAY : OTHER).map(x => x[0]))});
  });
  await page.goto(`${base}/panel#eisplan`);
  await page.waitForSelector('.page-eisplan .eis-slot');
  return {ctx, page};
}
const titles = page => page.$$eval('.page-eisplan .eis-title', els => els.map(e => e.textContent));


const rgb = s => (s.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
const tagBg = (page, sel) => page.$eval(sel, e => getComputedStyle(e).backgroundColor);

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}: `, phone = size.w < 700;
  const {ctx, page} = await open(browser, base, size);
  // the Start tiles' own colours, read from the real tiles
  const tiles = {};
  await page.evaluate(() => { location.hash = '#start'; });
  await page.waitForSelector('.tile-disco');
  for (const k of ['disco', 'free', 'training']) tiles[k] = await tagBg(page, '.tile-' + k);
  await page.evaluate(() => { location.hash = '#eisplan'; });
  await page.waitForSelector('.page-eisplan .eis-slot');

  // AC-E1: squares with rounded corners (the phone's calendar is the dialog)
  if (phone) { await page.click('.epl-day'); await page.waitForSelector('.dialog .cal'); }
  const days = await page.$$eval((phone ? '.dialog ' : '.epl-side ') + '.cal-day', els => els.map(e => { const r = e.getBoundingClientRect(); return {w: r.width, h: r.height, rad: parseFloat(getComputedStyle(e).borderTopLeftRadius)}; }));
  check(days.length >= 28 && days.every(d => Math.abs(d.w - d.h) <= 1 && d.w >= 28), tag + `AC-E1 calendar days are squares (${days.length} days, ${Math.round(days[0].w)}x${Math.round(days[0].h)})`);
  check(days.every(d => d.rad >= 8), tag + `AC-E1 calendar days have rounded corners (${days[0].rad} px)`);
  if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `look-cal-${size.w}x${size.h}.png`)}); }
  if (phone) { await page.keyboard.press('Escape'); await until(async () => !(await page.$('.dialog'))); }

  // AC-E2: one key width, the icon at the key's right, the label in front of the key and marked
  const keys = await page.$$eval('.page-eisplan .eis-slot', els => els.filter(e => e.querySelector('.epl-start')).map(e => {
    const R = x => x.getBoundingClientRect(), k = e.querySelector('.epl-start'), i = k.querySelector('svg'), l = e.querySelector('.epl-start-text');
    return {kw: R(k).width, icon: R(i), key: R(k), label: R(l), bar: getComputedStyle(l).borderLeftWidth, text: l.textContent, inKey: k.contains(l)};
  }));
  check(keys.length === 7 && keys.every(k => Math.abs(k.kw - keys[0].kw) < 0.5), tag + `AC-E2 all ${keys.length} start keys have the same width (${keys.map(k => Math.round(k.kw)).join(',')})`);
  check(keys.every(k => k.icon.right <= k.key.right && k.icon.left >= k.key.left && k.icon.left + k.icon.width / 2 > k.key.left + k.key.width / 2), tag + 'AC-E2 the play icon sits inside the key, on its right half');
  check(keys.every(k => !k.inKey && k.label.right <= k.key.left + 0.5 || (k.label.bottom <= k.key.top + 0.5)) && keys.every(k => k.bar !== '0px'), tag + 'AC-E2 the label stands in front of the key (outside it), marked by a bar');

  // AC-E3: distinct tag colours, the colours of the Start tiles
  const bg = {};
  for (const [k, sel] of [['disco', '.epl-k-disco'], ['free', '.epl-k-free'], ['training', '.epl-k-training'], ['celtics', '.epl-club-celtics .epl-k-game'], ['young', '.epl-club-young .epl-k-game']]) bg[k] = await tagBg(page, '.page-eisplan ' + sel);
  check(new Set(Object.values(bg)).size === 5, tag + `AC-E3 the five tag colours are distinct (${JSON.stringify(bg)})`);
  check(['disco', 'free', 'training'].every(k => bg[k] === tiles[k]), tag + `AC-E3 Eisdisco, Freier Lauf and Training tags use their Start tile colours (${JSON.stringify(tiles)})`);

  // AC-E4: Celtics yellow, Young Celtics blue (tag and the dot before the team line)
  const [cr, cg, cb] = rgb(bg.celtics), [yr, yg, yb] = rgb(bg.young);
  check(cr > 200 && cg > 170 && cb < 80, tag + `AC-E4 the Celtics tag is yellow (${bg.celtics})`);
  check(yb > 150 && yr < 80 && yg < 140, tag + `AC-E4 the Young Celtics tag is blue (${bg.young})`);
  const dots = await page.$$eval('.page-eisplan .epl-club-celtics .eis-teams, .page-eisplan .epl-club-young .eis-teams', els => els.map(e => [e.closest('.eis-slot').classList.contains('epl-club-young'), getComputedStyle(e, '::before').backgroundColor]));
  check(dots.length === 2 && dots.every(([young, c]) => c === (young ? bg.young : bg.celtics)), tag + `AC-E4 the team line dots follow the club (${JSON.stringify(dots)})`);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `look-day-${size.w}x${size.h}.png`)});

  // nothing overflows or scrolls sideways
  const wide = await page.evaluate(() => ({doc: document.documentElement.scrollWidth - innerWidth,
    boxes: ['.page-eisplan', '.epl-side', '.epl-pane', '.cal'].map(s => { const e = document.querySelector(s); return e ? [s, e.scrollWidth - e.clientWidth] : null; }).filter(x => x && x[1] > 0),
    rows: [...document.querySelectorAll('.eis-slot')].filter(r => r.scrollWidth > r.clientWidth + 1).length}));
  check(wide.doc <= 0 && !wide.boxes.length && wide.rows === 0, tag + `nothing overflows (${JSON.stringify(wide)})`);
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-eis298-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch({headless: true});
  try {
    await fetch(base + '/api/config', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({language: 'de'})});
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) await run(browser, base, size);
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
