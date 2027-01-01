// The Eisplan tab (issue #244) in a real browser against `serve --mock` on a private port, at 1280x800, 800x480 and 390x844 (headless):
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

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}: `, phone = size.w < 700;
  const {ctx, page} = await open(browser, base, size);
  const snap = async n => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `eisplan-${n}-${size.w}x${size.h}.png`)}); } };
  const rows = await page.$$eval('.page-eisplan .eis-slot', els => els.map(e => ({title: e.querySelector('.eis-title').textContent, btn: e.querySelector('.epl-start-text')?.textContent || null,
    current: e.classList.contains('is-current'), next: e.classList.contains('is-next') || !!e.querySelector('.epl-mark-next'),
    bar: getComputedStyle(e.querySelector('.eis-time')).borderRightColor, bg: getComputedStyle(e).backgroundColor})));
  check(rows.length === TODAY.length, tag + `all ${TODAY.length} entries are listed (${rows.length})`);
  for (const [i, [, want]] of TODAY.entries()) check(rows[i]?.btn === want, tag + `${rows[i]?.title}: button ${JSON.stringify(rows[i]?.btn)} (want ${JSON.stringify(want)})`);
  check(rows[1].current && rows[1].bg !== 'rgba(0, 0, 0, 0)', tag + `the running entry has the yellow ground (${rows[1].bg}) and bar (${rows[1].bar})`);
  check((await page.$$eval('.page-eisplan .eis-slot', e => e[1].textContent)).includes('Spielbeginn 18:00') && !(await page.textContent('.page-eisplan')).includes('T18:00'), tag + 'the faceoff shows as "Spielbeginn 18:00"');
  check(!rows.some(r => /Übernehmen/.test(r.btn || '')), tag + 'no button says Übernehmen');
  // pills: real pills (own background and border), inside the row, under the title
  const geo = await page.evaluate(() => [...document.querySelectorAll('.page-eisplan .eis-slot')].map(row => {
    const R = e => e.getBoundingClientRect(), r = R(row), t = R(row.querySelector('.eis-title'));
    const chips = [...row.querySelectorAll('.eis-head .chip')].map(c => ({r: R(c), bg: getComputedStyle(c).backgroundColor, bd: getComputedStyle(c).borderTopWidth, rad: parseFloat(getComputedStyle(c).borderTopLeftRadius)}));
    return {title: row.querySelector('.eis-title').textContent, ok: chips.length > 0 && chips.every(c => c.r.top >= t.bottom - 1 && c.r.left >= r.left && c.r.right <= r.right + 0.5 && c.r.bottom <= r.bottom + 0.5 && c.bd !== '0px' && c.rad > 8),
      chips: chips.length};
  }));
  check(geo.every(g => g.ok), tag + `pills inside their row, below the title, with border and round ends (${geo.filter(g => !g.ok).map(g => g.title).join(', ') || 'all'})`);
  check(await page.$$eval('.page-eisplan .epl-mark', e => e.some(x => x.textContent === 'Läuft jetzt')), tag + '"Läuft jetzt" pill');
  check(await page.$$eval('.page-eisplan .epl-mark-next', e => e.length === 1 && e[0].textContent === 'Als Nächstes'), tag + 'one "Als Nächstes" pill');
  // button inside its row
  check(await page.evaluate(() => [...document.querySelectorAll('.page-eisplan .eis-slot')].every(row => { const b = row.querySelector('.epl-start'); if (!b) return true; const r = row.getBoundingClientRect(), q = b.getBoundingClientRect(); return q.left >= r.left - 0.5 && q.right <= r.right + 0.5 && q.height >= 50; })), tag + 'start buttons inside their row and at least 50 px tall');
  // layout: calendar left (a third, 300 px at least) on a wide screen
  const side = await page.evaluate(() => { const r = e => document.querySelector(e)?.getBoundingClientRect(); const cal = document.querySelector('.cal'); return {side: r('.epl-side'), pane: r('.epl-pane'), calShown: cal && cal.getClientRects().length > 0, w: innerWidth}; });
  if (!phone) {
    check(side.calShown && side.side.width >= 299 && side.pane.left >= side.side.right - 1, tag + `calendar left, list right (${Math.round(side.side.width)} px, list from ${Math.round(side.pane.left)})`);
    check(side.side.width <= side.w * 0.4, tag + 'the left column is about a third');
  } else check(!side.calShown, tag + 'phone: no calendar until the date is tapped');
  await snap('day');
  // #600 AC1: the days of the month are keys of 55 px on the 1280x800 panel; where seven of them do not fit beside the list or in the
  // phone dialog, the calendar is the documented exception (docs/DESIGN-PANEL.md): 37 px at least
  if (phone) { await page.click('.epl-day'); await page.waitForSelector('.dialog .cal'); }
  const keys = await page.$$eval((phone ? '.dialog ' : '.epl-side ') + '.cal-day', els => els.map(e => { const r = e.getBoundingClientRect(); return Math.min(r.width, r.height); }));
  const least = size.w >= 1280 && size.h >= 800 ? 55 : 37;
  check(keys.length >= 28 && Math.min(...keys) >= least, tag + `600 AC1: calendar days at least ${least} px (smallest ${Math.min(...keys).toFixed(1)} of ${keys.length})`);
  if (phone) { await page.click('.dialog .dialog-x'); await page.waitForSelector('.dialog', {state: 'detached'}); }
  // the list scrolls on its own
  const sc = await page.evaluate(() => { const p = document.querySelector('.epl-pane'); const before = document.scrollingElement.scrollTop; p.scrollTop = 400; return {over: p.scrollHeight > p.clientHeight + 20, top: p.scrollTop, doc: document.scrollingElement.scrollTop - before, pageTop: document.querySelector('.page-eisplan').scrollTop}; });
  check(sc.over && sc.top > 0 && sc.doc === 0 && sc.pageTop === 0, tag + `the list scrolls on its own (${JSON.stringify(sc)})`);
  await snap('scrolled');
  await page.evaluate(() => { document.querySelector('.epl-pane').scrollTop = 0; });
  // pick another day
  const before = await titles(page), labelBefore = await page.textContent('.epl-day');
  if (phone) {
    await page.click('.epl-day');
    await page.waitForSelector('.dialog .cal');
    await snap('calendar');
  }
  const pick = await page.evaluate(() => { const c = [...document.querySelectorAll((document.querySelector('.dialog .cal') ? '.dialog ' : '.epl-side ') + '.cal-day:not(.is-out):not(.is-today)')]; const el = c[c.length - 1]; return el && el.dataset.date; });
  await page.click(`${phone ? '.dialog ' : '.epl-side '}.cal-day[data-date="${pick}"]`);
  check(await until(async () => (await titles(page)).join() === OTHER.map(x => x[0].title).join()), tag + `a tap on ${pick} lists that day (${(await titles(page)).length} entries, was ${before.length})`);
  check((await page.textContent('.epl-day')) !== labelBefore, tag + 'the date label follows');
  check(await page.$$eval('.page-eisplan .epl-start-text', e => e.length === 1 && e[0].textContent === 'Eisdisco starten'), tag + 'the other day has its own button label');
  if (phone) check(await page.$('.dialog') === null, tag + 'the phone calendar closes after a pick');
  else check(await page.$eval(`.epl-side .cal-day[data-date="${pick}"]`, e => e.classList.contains('is-sel') && e.getAttribute('aria-pressed') === 'true'), tag + 'the picked day is marked');
  await snap('other-day');
  // today
  await page.click('.page-eisplan .epl-nav .btn:last-child');
  check(await until(async () => (await titles(page)).length === TODAY.length), tag + '"Heute" is back at today');
  if (!phone) {
    check(await page.$eval('.epl-side .cal-day.is-today', e => e.classList.contains('is-sel')), tag + 'today is marked and selected');
    // the month arrows
    const m0 = await page.textContent('.cal-month'), d0 = await page.$$eval('.epl-side .cal-day:not(.is-out)', e => e.length);
    await page.click('.cal-arrow:last-child');
    const m1 = await page.textContent('.cal-month');
    check(m1 !== m0 && await page.$('.epl-side .cal-day.is-today:not(.is-out)') === null, tag + `the next month arrow: ${m0} -> ${m1}`);
    await page.click('.cal-arrow:first-child'); await page.click('.cal-arrow:first-child');
    const m2 = await page.textContent('.cal-month');
    check(m2 !== m1 && m2 !== m0, tag + `the previous month arrow twice: ${m2}`);
    await snap('month');
    await page.click('.cal-arrow:last-child');
    check(await page.textContent('.cal-month') === m0 && await page.$$eval('.epl-side .cal-day:not(.is-out)', e => e.length) === d0, tag + 'and back to the first month');
    // a day of another month picks it and shows that month
    await page.click('.cal-arrow:last-child');
    const next1 = await page.$eval('.epl-side .cal-day:not(.is-out)', e => e.dataset.date);
    await page.click(`.epl-side .cal-day[data-date="${next1}"]`);
    check(await until(async () => (await titles(page)).join() === OTHER.map(x => x[0].title).join()), tag + `a day of the next month (${next1}) lists that day`);
  }
  // nothing scrolls sideways
  const wide = await page.evaluate(() => ({doc: document.documentElement.scrollWidth - innerWidth, body: document.body.scrollWidth - innerWidth,
    boxes: ['.page-eisplan', '.epl-side', '.epl-pane', '.cal'].map(s => { const e = document.querySelector(s); return e ? [s, e.scrollWidth - e.clientWidth] : null; }).filter(x => x && x[1] > 0)}));
  check(wide.doc <= 0 && wide.body <= 0 && !wide.boxes.length, tag + `nothing scrolls sideways (${JSON.stringify(wide)})`);
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-eis244-'));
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
