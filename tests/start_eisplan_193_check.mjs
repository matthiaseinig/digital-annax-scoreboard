// Start page of the panel (issue #193) in a real browser against `serve --mock` on a private port: two columns of mode tiles in the
// owner's order, Freundschaftsspiel under the Varianten of BEV Standard, the Eisplan as a third column with one-tap start by age group
// (the same confirmation as the mode tiles: nothing is replaced silently while a game is on the board), the Eisplan tab after Licht, and
// Mehr as an icon-only button that still fits the bar at 800x480. The Eisplan is a stub of today plus tomorrow (page.route), the
// server's own feed is not touched.
//
//   node tests/start_eisplan_193_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const setState = (page, patch) => page.evaluate(async patch => {
  const core = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  core.setState({...core.state, ...patch});
}, patch);

const ORDER = ['BEV Standard', 'Nachwuchs', 'Freier Lauf', 'Eisdisco', 'Eiskunstlauf', 'Hobby 2×30', 'Training', 'Training mit Wechselhupe', 'Eigener Modus'];
const berlin = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'});
const berlinIso = ms => {
  const d = new Date(ms);
  const wall = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin', dateStyle: 'short', timeStyle: 'medium'}).format(d).replace(' ', 'T');
  const off = new Intl.DateTimeFormat('en-US', {timeZone: 'Europe/Berlin', timeZoneName: 'longOffset'}).formatToParts(d).find(p => p.type === 'timeZoneName').value.replace('GMT', '') || '+00:00';
  return wall + off;
};
const entry = (title, from, to, extra = {}) => ({title, start: berlinIso(Date.now() + from * 60000), end: berlinIso(Date.now() + to * 60000), all_day: false, type: 'training',
  mode_kind: null, mode: null, highlight: false, age_class: null, home: null, away: null, home_text: null, away_text: null, teams: [], faceoff: null, ...extra});
const game = (title, from, to, cls, mode, home, away) => entry(title, from, to, {type: 'game', mode_kind: 'game', mode, highlight: true, age_class: cls, home, away});
const NIGHT = entry('Nachtlauf', -10, 120);      // overlaps midnight when it is late: the feed answers it for both days, the column lists it once
const tomorrowIso = berlin.format(new Date(Date.now() + 86400000));
const ALLDAY = {...entry('Hallenfest', 0, 0), all_day: true, start: `${tomorrowIso}T00:00:00+01:00`, end: `${tomorrowIso}T23:59:00+01:00`};
const TODAY = [
  entry('Training U9 (vorbei)', -180, -120, {age_class: 'U9'}),
  game('Spieltermin: U13 ESVT - EV Buchloe', -30, 60, 'U13', 'DEB_U13', 'ESV Türkheim', 'EV Buchloe'),
  entry('Training U11', 90, 150, {age_class: 'U11'}),
  game('Vorbereitungsspiel Senioren: ESVT - EV Fürstenfeldbruck', 180, 300, 'Senioren', 'FRIENDLY', 'ESV Türkheim', 'EV Fürstenfeldbruck'),
  entry('Publikumslauf', 330, 390, {type: 'public', mode_kind: 'free', highlight: true}),
  NIGHT,
];
const TOMORROW = [
  game('Spieltermin: U15 ESVT - TSV Peißenberg', 1500, 1600, 'U15', 'DEB_U15', 'ESV Türkheim', 'TSV Peißenberg'),
  entry('Hobbyeis Mitte', 1650, 1710),
  NIGHT,
  ALLDAY,
];
const day = (date, entries, over = {}) => ({date, configured: true, covered: true, stale: false, entries, ...over});

/** Stub the Eisplan: ``mode`` 'plan' (today plus tomorrow), 'none' (no feed), 'fail' (503). */
async function stubPlan(page, mode) {
  await page.route(/\/api\/eisplan\?date=/, async route => {
    const date = new URL(route.request().url()).searchParams.get('date');
    const isToday = date === berlin.format(new Date());
    if (mode === 'slow' && isToday) await new Promise(r => setTimeout(r, 900));      // the answer of the first day comes after the next press
    if (mode === 'tfail' && !isToday) return route.fulfill({status: 503, json: {detail: {code: 'down', message: 'down'}}});
    if (mode === 'fail') return route.fulfill({status: 503, json: {detail: {code: 'down', message: 'down'}}});
    if (mode === 'none') return route.fulfill({json: day(date, [], {configured: false, covered: false})});
    const today = berlin.format(new Date());
    return route.fulfill({json: day(date, date === today ? TODAY : TOMORROW)});
  });
}
async function open(browser, base, size, mode, hash = 'start') {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.routeWebSocket(/\/ws$/, ws => { const server = ws.connectToServer(); let first = true; server.onMessage(m => { if (first) { first = false; ws.send(m); } }); });
  await page.route('**/api/light/hall', r => r.abort());
  await stubPlan(page, mode);
  await page.goto(`${base}/panel#${hash}`);
  await page.waitForSelector('#tabbar .tab[data-tab=eisplan]');
  return {ctx, page};
}
const post = (base, p, body) => fetch(base + p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const stateOf = async base => (await fetch(base + '/api/state')).json();
const rect = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }, sel);

/** Layout at one size: tile order and columns, the Eisplan column, the bar. */
async function layout(browser, base, size) {
  const tag = `${size.w}x${size.h}: `;
  const {ctx, page} = await open(browser, base, size, 'plan');
  await page.waitForSelector('.start-eisplan .eis-slot');
  await page.waitForSelector('.tile-grid-start .tile-title');
  const tiles = await page.evaluate(() => [...document.querySelectorAll('.tile-grid-start .tile-title')].map(e => ({text: e.textContent, l: e.getBoundingClientRect().left, t: e.getBoundingClientRect().top})));
  check(JSON.stringify(tiles.map(x => x.text)) === JSON.stringify(ORDER), tag + `tile order (${tiles.map(x => x.text).join(' | ')})`);
  const phone = size.w <= 600;
  if (!phone) {
    const cols = tiles.map(x => Math.round(x.l));
    check(new Set(cols).size === 2, tag + `two columns of tiles (${[...new Set(cols)].join(', ')})`);
    check(tiles.every((x, i) => Math.round(x.l) === (i === 8 ? cols[0] : cols[i % 2])), tag + 'the tiles read row by row, Eigener Modus last on the left');
    const t = tiles.map(x => Math.round(x.t));
    check(t[0] === t[1] && t[2] === t[3] && t[4] === t[5] && t[6] === t[7] && t[0] < t[2] && t[2] < t[4] && t[4] < t[6] && t[6] < t[8], tag + 'rows: BEV|Nachwuchs, Freier Lauf|Eisdisco, Eiskunstlauf|Hobby, Training|Wechselhupe, Eigener Modus');
    const vis = tiles.filter(x => x.t < size.h).length;
    if (size.h >= 800) check(vis >= 6, tag + `the first screen shows at least 6 tiles (${vis})`);
    const rows = await page.evaluate(() => [...document.querySelectorAll('.tile-grid-start > *')].map(e => Math.round(e.getBoundingClientRect().height)));
    const col = await rect(page, '.start-eisplan'), docH = await page.evaluate(() => innerHeight);
    check(col.h <= docH - 70, tag + `the Eisplan column stays within the page height (${Math.round(col.h)} of ${docH})`);
    check(rows.slice(0, 2).every(h => h < 330), tag + `tile rows keep their own height (${rows.slice(0, 4).join(', ')})`);
    const eis = await rect(page, '.start-eisplan');
    check(eis && eis.l > Math.max(...tiles.map(x => x.l)) && eis.r <= size.w + 0.5, tag + 'the Eisplan is the third column, inside the window');
  } else {
    const eis = await rect(page, '.start-eisplan'), last = await rect(page, '.tile-grid-start .tile-add');
    check(eis && last && eis.t >= last.b - 1, tag + 'phone: the Eisplan follows the tiles');
  }
  const slots = await page.evaluate(() => [...document.querySelectorAll('.start-eisplan .eis-slot')].map(e => ({
    text: e.querySelector('.eis-title').textContent, time: e.querySelector('.eis-time').textContent, current: e.classList.contains('is-current'),
    start: e.querySelector('.eis-start') ? {label: e.querySelector('.eis-start').getAttribute('aria-label'), h: e.querySelector('.eis-start').getBoundingClientRect().height, w: e.querySelector('.eis-start').getBoundingClientRect().width} : null,
    age: e.querySelector('.eis-head .chip:nth-child(2)')?.textContent || '', visible: e.getClientRects().length > 0})));
  check(slots.length === 8 && !slots.some(s => s.text.includes('vorbei')), tag + `today's slots that are over are gone, the rest and tomorrow's are listed (${slots.length}: ${slots.map(s => s.text).join(' | ')})`);
  const firstTomorrow = slots.findIndex(s => s.time.startsWith('Morgen')), lastToday = slots.map(s => s.time.startsWith('Morgen')).lastIndexOf(false);
  check(firstTomorrow < 0 || firstTomorrow > lastToday, tag + `no tomorrow slot before a today slot (${slots.map(s => s.time).join(' | ')})`);
  check(slots.filter(s => s.text === 'Nachtlauf').length === 1, tag + 'an entry over midnight is listed once');
  check(slots.find(s => s.text === 'Hallenfest')?.time === 'Morgen, ganztägig', tag + 'an all-day entry tomorrow reads "Morgen, ganztägig"');
  check(slots[0].current && slots[0].text.includes('U13') && slots[0].age === 'U13', tag + 'the running slot is marked and shows its age group');
  check(slots.filter(s => s.start).length === 4, tag + 'four slots have a start button (U13, Senioren friendly, Publikumslauf, tomorrow U15)');
  check(slots.filter(s => !s.start).length === 4, tag + 'slots without a matching mode have no start button');
  check(slots.filter(s => s.start).every(s => s.start.h >= 70 && s.start.w >= 70), tag + 'start buttons are at least 70x70');
  check(slots.find(s => s.text.includes('U15'))?.time.startsWith('Morgen'), tag + 'tomorrow\'s slot says so');
  check(slots[0].start.label === 'U13 starten', tag + `the button names the mode (${slots[0].start.label})`);
  // the bar
  const bar = await page.evaluate(() => {
    const R = e => { const r = e.getBoundingClientRect(); return {l: r.left, r: r.right, w: r.width, h: r.height}; };
    const tabs = [...document.querySelectorAll('#tabbar .tab')];
    const more = document.querySelector('#tabbar .tab[data-tab=more]');
    const b = document.querySelector('#tabbar'), clock = document.querySelector('#st-clock');
    return {order: tabs.map(e => e.dataset.tab), more: {label: more.getAttribute('aria-label'), title: more.title, text: [...more.querySelectorAll('span:not(.icon)')].some(e => e.getClientRects().length), svg: !!more.querySelector('svg'), ...R(more)},
      tabs: tabs.map(e => R(e).w), overflow: b.scrollWidth > b.clientWidth + 1, clockR: R(clock).r, docW: document.documentElement.scrollWidth, winW: innerWidth};
  });
  check(bar.order.join() === 'start,game,sound,light,eisplan,mode,more', tag + `tab order (${bar.order.join()})`);
  check(bar.more.label === 'Mehr' && bar.more.title === 'Mehr' && !bar.more.text && bar.more.svg, tag + 'Mehr is icon only with an accessible label');
  check(bar.tabs.every(w => w >= 54.5), tag + `every tab is at least 55 px (${bar.tabs.map(Math.round).join(', ')})`);
  check(!bar.overflow && bar.clockR <= bar.winW + 0.5, tag + 'the bar fits (no overflow, the clock stays in the window)');
  check(bar.docW <= bar.winW + 1, tag + 'no sideways scroll on the page');
  if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `start-${size.w}x${size.h}.png`)}); }
  await ctx.close();
}

/** Variants of BEV Standard hold both friendlies, with their rules. */
async function variants(browser, base) {
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'plan');
  await page.waitForSelector('.tile-chip');
  await page.click('.tile-chip');
  await page.waitForSelector('.tile-grid-dialog .tile');
  const names = await page.evaluate(() => [...document.querySelectorAll('.tile-grid-dialog .tile-title')].map(e => e.textContent));
  check(names.includes('Freundschaftsspiel 3×20') && names.includes('Freundschaftsspiel kurz 3×15'), `Varianten hold both friendlies (${names.join(' | ')})`);
  check(!(await page.evaluate(() => /Freundschaftsspiel/.test([...document.querySelectorAll('.tile-grid-start .tile-title')].map(e => e.textContent).join()))), 'no Freundschaftsspiel tile on the start page');
  await ctx.close();
}

/** One tap starts the mode of the slot; a game on the board is never replaced without the confirmation. */
async function starting(browser, base) {
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'plan');
  await page.waitForSelector('.start-eisplan .eis-slot');
  await post(base, '/api/preset', {key: 'DEB_SENIOR'});
  await page.waitForTimeout(300);
  await page.locator('.eis-slot .eis-start').first().click();    // the running U13 slot
  check(await until(async () => (await stateOf(base)).preset === 'DEB_U13'), 'one tap on the U13 slot starts DEB_U13 (untouched game: no question)');
  check(await until(() => page.evaluate(() => location.hash === '#game')), 'and leads to the game page');
  // a game on the board (the panel's state says touched: a goal, a started clock; the websocket pushes are dropped, so the patch stays)
  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('.start-eisplan .eis-slot');
  await setState(page, {pristine: false, pregame: {active: false}});
  await page.locator('.eis-slot .eis-start').nth(1).click();                           // Senioren friendly
  const dlg = await page.waitForSelector('#dialog-root .scrim', {timeout: 3000}).then(() => true, () => false);
  check(dlg, 'a game on the board: the tap asks first');
  const before = (await stateOf(base)).preset;
  await page.click('#dialog-root .btn-large:not(.btn-danger):not(.btn-primary), #dialog-root .dialog-actions .btn:first-child');
  await page.waitForTimeout(400);
  check((await stateOf(base)).preset === before && before === 'DEB_U13', 'cancel keeps the game');
  await page.locator('.eis-slot .eis-start').nth(1).click();
  await page.waitForSelector('#dialog-root .scrim');
  await page.click('#dialog-root .btn-danger, #dialog-root .dialog-actions .btn:last-child');
  check(await until(async () => (await stateOf(base)).preset === 'FRIENDLY'), 'confirm replaces it by the friendly (the same Start path as the tiles)');
  check(await until(() => page.evaluate(() => location.hash === '#game')), 'and leads to the game page again');
  // a music mode slot (Publikumslauf): Freier Lauf, on a fresh game
  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('.start-eisplan .eis-slot');
  await post(base, '/api/preset', {key: 'DEB_SENIOR'});
  await setState(page, {pristine: true});
  await page.locator('.eis-slot .eis-start').nth(2).click();
  check(await until(async () => { const x = await stateOf(base); return x.disco?.active && x.disco.kind === 'free'; }), 'the Publikumslauf slot starts Freier Lauf');
  await post(base, '/api/disco', {active: false});
  await ctx.close();
}

async function noPlan(browser, base, mode) {
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, mode);
  await page.waitForSelector('.start-eisplan .eis-hint');
  const t = await page.textContent('.start-eisplan');
  if (mode === 'none') check(t.includes('Admin > System > Eisplan') && !(await page.locator('.eis-slot').count()), 'no Eisplan configured: a hint to Admin > System > Eisplan, no slots');
  else check(t.includes('nicht erreichbar') && !(await page.locator('.eis-slot').count()), 'a failed load says so');
  check((await page.locator('.tile-grid-start .tile').count()) === 9, `${mode}: the tiles are all there`);
  if (SHOTS && mode === 'none') await page.screenshot({path: path.join(SHOTS, 'start-no-eisplan-1280x800.png')});
  await ctx.close();
}

/** The Eisplan tab: after Licht, the full day view. */
async function tab(browser, base, size) {
  const tag = `${size.w}x${size.h} tab: `;
  const {ctx, page} = await open(browser, base, size, 'plan');
  await page.click('#tabbar .tab[data-tab=eisplan]');
  await page.waitForSelector('.page-eisplan .epl-row');
  check(await page.evaluate(() => location.hash === '#eisplan' && document.querySelector('#tabbar .tab[data-tab=eisplan]').classList.contains('active')), tag + 'the tab opens the Eisplan page and is active');
  const rows = await page.locator('.page-eisplan .epl-row').count();
  check(rows === TODAY.length, tag + `the full day of today is listed (${rows} rows, ${TODAY.length} stubbed)`);
  check(await page.locator('.page-eisplan .epl-nav').count() === 1, tag + 'with the day buttons');
  await page.click('.page-eisplan .epl-nav .btn[aria-label="Nächster Tag"]');
  check(await until(async () => (await page.locator('.page-eisplan .epl-row').count()) === TOMORROW.length), tag + 'next day shows tomorrow');
  if (SHOTS && size.w === 1280) await page.screenshot({path: path.join(SHOTS, 'eisplan-tab-1280x800.png')});
  await ctx.close();
}

/** The Eisplan tab: a slow answer of the first day never overwrites the day shown; no feed says where to set it up; tomorrow failing is a short hint. */
async function more(browser, base) {
  let {ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'slow', 'eisplan');
  await page.waitForSelector('#tabbar .tab[data-tab=eisplan]');
  await page.click('.page-eisplan .epl-nav .btn[aria-label="Nächster Tag"]');
  await page.waitForTimeout(1600);
  const got = await page.evaluate(() => ({rows: document.querySelectorAll('.page-eisplan .epl-row').length, label: document.querySelector('.epl-day').textContent}));
  const want = new Date(Date.now() + 86400000).toLocaleDateString('de-DE', {weekday: 'short', day: '2-digit', month: '2-digit', timeZone: 'Europe/Berlin'});
  check(got.rows === TOMORROW.length && got.label === want, `a late answer of the first day does not overwrite the next day (${got.rows} rows, "${got.label}")`);
  await ctx.close();
  ({ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'none', 'eisplan'));
  await page.waitForSelector('.page-eisplan .epl-note:not(:empty)');
  check((await page.textContent('.page-eisplan .epl-note')).includes('Admin > System > Eisplan'), 'the tab without a feed says where to set it up');
  await ctx.close();
  ({ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'tfail'));
  await page.waitForSelector('.start-eisplan .eis-slot');
  check((await page.textContent('.start-eisplan')).includes('Morgen konnte nicht geladen werden'), "tomorrow failing shows a short hint, today's slots stay");
  await ctx.close();
  // 1280x800 with one warning chip: the labels stay
  ({ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'plan'));
  await page.waitForSelector('.start-eisplan .eis-slot');
  await setState(page, {link: {...(await stateOf(base)).link, tx_enabled: false}});
  await page.waitForTimeout(800);
  check(await page.evaluate(() => !document.querySelector('#st-warn').hidden && [...document.querySelectorAll('#tabbar .tab[data-tab]:not([data-tab=more])')].every(e => e.querySelector('span:not(.icon)').getClientRects().length > 0)), '1280x800 with one chip: every tab keeps its label');
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, 'start-chip-1280x800.png')});
  await ctx.close();
  // 800x480 with one warning chip: play/pause stays in the bar
  ({ctx, page} = await open(browser, base, {w: 800, h: 480}, 'plan'));
  const st = await stateOf(base);
  await setState(page, {link: {...st.link, tx_enabled: false}});
  await page.waitForTimeout(800);
  check(await until(() => page.evaluate(() => !document.querySelector('#st-warn').hidden && !document.querySelector('#app').classList.contains('bar-tight') && !!document.querySelector('#tabbar .tb-play').getClientRects().length)), '800x480 with one chip: play/pause stays in the bar');
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-start193-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch(process.env.CHROME ? {executablePath: process.env.CHROME} : {});
  try {
    await post(base, '/api/config', {language: 'de'});
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) await layout(browser, base, size);
    await variants(browser, base);
    await noPlan(browser, base, 'none');
    await noPlan(browser, base, 'fail');
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) await tab(browser, base, size);
    await more(browser, base);
    await starting(browser, base);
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
