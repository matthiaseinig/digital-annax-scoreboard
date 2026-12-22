// Start page of the panel (issue #193) in a real browser against `serve --mock` on a private port: two columns of mode tiles in the
// owner's order, Freundschaftsspiel under the Varianten of Celtics, the Eisplan as a third column with one-tap start by age group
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
import {postTo as post} from './guard_answer.mjs';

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

const ORDER = ['Celtics', 'Young Celtics', 'Freier Lauf', 'Eisdisco', 'Eiskunstlauf', 'Hobby 2×30', 'Training', 'Training mit Wechselhupe', 'Eigener Modus'];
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
async function open(browser, base, size, mode, hash = 'start', pre = null) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.routeWebSocket(/\/ws$/, ws => { const server = ws.connectToServer(); let first = true; server.onMessage(m => { if (first) { first = false; ws.send(m); } }); });
  await page.route('**/api/light/hall', r => r.abort());
  await stubPlan(page, mode);
  if (pre) await pre(page);
  await page.goto(`${base}/panel#${hash}`);
  await page.waitForSelector('#tabbar .tab[data-tab=eisplan]');
  return {ctx, page};
}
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
    check(t[0] === t[1] && t[2] === t[3] && t[4] === t[5] && t[6] === t[7] && t[0] < t[2] && t[2] < t[4] && t[4] < t[6] && t[6] < t[8], tag + 'rows: Celtics|Young Celtics, Freier Lauf|Eisdisco, Eiskunstlauf|Hobby, Training|Wechselhupe, Eigener Modus');
    const vis = tiles.filter(x => x.t < size.h).length;
    if (size.h >= 800) check(vis >= 6, tag + `the first screen shows at least 6 tiles (${vis})`);
    if (size.h >= 800) check(await page.evaluate(h => [...document.querySelectorAll('.tile-grid-start > *')].filter(e => e.getBoundingClientRect().bottom <= h).length, size.h) >= 6, tag + 'six whole tiles fit the first screen');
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
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `start-eisplan-${size.w}x${size.h}.png`)});
  // #202: every cell of the grid is as tall as the tallest, and the tile card in it fills the cell (the training cell keeps its minute keys below the card)
  const cells = await page.evaluate(() => [...document.querySelectorAll('.tile-grid-start > *')].map(e => ({h: e.getBoundingClientRect().height, card: e.matches('.tile') ? e.getBoundingClientRect().height : e.querySelector(':scope > .tile').getBoundingClientRect().height, tile: e.matches('.tile') || !!e.querySelector(':scope > .tile')})));
  check(cells.length === 9 && Math.max(...cells.map(c => c.h)) - Math.min(...cells.map(c => c.h)) <= 1, tag + `all nine tiles are equally tall (${cells.map(c => Math.round(c.h)).join(', ')})`);
  if (!phone) console.log(tag + `first screen: ${(await page.evaluate(h => [...document.querySelectorAll('.tile-grid-start > *')].filter(e => e.getBoundingClientRect().bottom <= h).length, size.h))} whole tiles, tile height ${Math.round(cells[0].h)} px`);
  const slots = await page.evaluate(() => { let day = ''; return [...document.querySelectorAll('.start-eisplan .eis-list > li')].flatMap(e => {
    if (e.classList.contains('eis-day')) { day = e.textContent; return []; }
    const st = e.querySelector('.eis-start'), R = x => x.getBoundingClientRect();
    return [{text: e.querySelector('.eis-title').textContent, day, time: [...e.querySelectorAll('.eis-time b, .eis-time small')].map(x => x.textContent).join('|'), current: e.classList.contains('is-current'),
      start: st ? {label: st.getAttribute('aria-label'), h: R(st).height, w: R(st).width, bottom: R(st).bottom, top: R(st).top} : null,
      age: e.querySelector('.eis-head .chip:nth-child(2)')?.textContent || '', visible: e.getClientRects().length > 0}];
  }); });
  check(slots.length === 8 && !slots.some(s => s.text.includes('vorbei')), tag + `today's slots that are over are gone, the rest and tomorrow's are listed (${slots.length}: ${slots.map(s => s.text).join(' | ')})`);
  const firstTomorrow = slots.findIndex(s => s.day === 'Morgen'), lastToday = slots.map(s => s.day === 'Morgen').lastIndexOf(false);
  check(firstTomorrow < 0 || firstTomorrow > lastToday, tag + `no tomorrow slot before a today slot (${slots.map(s => s.day).join(' | ')})`);
  check(slots[0].day === 'Heute' && (await page.locator('.eis-day').allTextContents()).join() === 'Heute,Morgen', tag + 'a "Heute" and a "Morgen" heading group the rows');
  check(slots.filter(s => s.text === 'Nachtlauf').length === 1, tag + 'an entry over midnight is listed once');
  check(slots.find(s => s.text === 'Hallenfest')?.day === 'Morgen' && slots.find(s => s.text === 'Hallenfest')?.time === 'ganztägig', tag + 'an all-day entry tomorrow reads "Morgen" and "ganztägig"');
  check(/^\d\d:\d\d\|\d\d:\d\d$/.test(slots[0].time), tag + `a row has a time rail with start and end (${slots[0].time})`);
  check(slots[0].current && slots[0].text.includes('U13') && slots[0].age === 'U13', tag + 'the running slot is marked and shows its age group');
  check(slots.filter(s => s.start).length === 4, tag + 'four slots have a start button (U13, Senioren friendly, Publikumslauf, tomorrow U15)');
  check(slots.filter(s => !s.start).length === 4, tag + 'slots without a matching mode have no start button');
  check(slots.filter(s => s.start).every(s => s.start.h >= 55 && s.start.w >= 55 && s.start.h < 70), tag + `start buttons are 55 px touch targets, compact (${slots.filter(s => s.start).map(s => Math.round(s.start.w) + 'x' + Math.round(s.start.h)).join(', ')})`);
  const starts = slots.filter(s => s.start);
  check(starts.slice(1).every((s, i) => s.start.top - starts[i].start.bottom >= 8 || s.start.top < starts[i].start.top), tag + 'at least 8 px between two start buttons');
  check(slots.find(s => s.text.includes('U15'))?.day === 'Morgen', tag + 'tomorrow\'s slot says so');
  check(slots[0].start.label === 'Young-Celtics-Spiel starten', tag + `the button names the mode (${slots[0].start.label})`);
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

/** Variants of Celtics hold both friendlies, with their rules. */
/** #202, #208: the start page shows the mode tiles and the Eisplan only: no "Zurück zum Spiel" key, no light switch. A game on the board or a running music
 * mode shows the red bar whose key only opens that page (no reload from the autosave: a goal entered just before the tap stays). The saved-game card
 * with Fortsetzen and Verwerfen is for a saved game that is not on the board. */
async function bare(browser, base) {
  const saved = onBoard => ({home_name: 'Heim', guest_name: 'Gast', home: 1, guest: 0, period: 1, clock: '19:00', preset_label: 'DEB Standard 3x20', saved_at: Date.now() / 1000, on_board: onBoard});
  const cases = [
    {name: 'without a game, a saved game off the board', setup: async () => { await post(base, '/api/reset', {}); }, saved: saved(false), bar: false, card: true},
    {name: 'with a game on the board', setup: async () => { await post(base, '/api/reset', {}); await post(base, '/api/pregame/begin', {}); await post(base, '/api/score', {team: 'home', delta: 1}); await post(base, '/api/clock/toggle', {}); }, saved: saved(true), bar: true, card: false, goal: true},
    {name: 'with Freier Lauf running', setup: async () => { await post(base, '/api/reset', {}); await post(base, '/api/disco', {active: true, kind: 'free'}); }, saved: null, bar: true, card: false, hash: '#free', title: 'Freier Lauf'},
  ];
  for (const c of cases) {
    await c.setup();
    const restores = [];
    const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'plan', 'start', async pg => {
      await pg.route('**/api/game/saved', r => (r.request().method() === 'GET' ? r.fulfill(c.saved ? {json: c.saved} : {status: 404, json: {detail: {code: 'none', message: 'none'}}}) : r.fallback()));
      await pg.route('**/api/game/restore', r => { restores.push(1); return r.fallback(); });
    });
    await page.waitForSelector('.tile-grid-start .tile-title');
    await page.waitForTimeout(700);
    const tag = `1280x800 ${c.name}: `;
    const seen = await page.evaluate(() => ({back: [...document.querySelectorAll('.page-start button')].some(b => /Zurück zu/.test(b.textContent) && b.getClientRects().length > 0), light: !!document.querySelector('.page-start .start-light, .page-start .master-switch'),
      head: document.querySelector('.page-start .page-head').getBoundingClientRect().height, bar: !!document.querySelector('.page-start .resume-running:not([hidden])'),
      card: [...document.querySelectorAll('.page-start .resume-card:not(.resume-running)')].some(e => !e.hidden && e.getClientRects().length > 0), title: document.querySelector('.resume-running strong')?.textContent}));
    check(!seen.back && !seen.light, tag + 'no "Zurück zum Spiel" key and no light switch on the start page');
    check(seen.head === 0, tag + `the header row takes no room (${seen.head} px)`);
    check(seen.bar === c.bar && seen.card === c.card, tag + `red bar ${c.bar ? 'shown' : 'hidden'}, saved-game card ${c.card ? 'shown' : 'hidden'} (${JSON.stringify(seen)})`);
    if (c.title) check(seen.title === c.title, tag + `the bar names the mode (${seen.title})`);
    if (SHOTS) await page.screenshot({path: path.join(SHOTS, `start-${c.bar ? (c.goal ? 'running' : 'mode') : 'idle'}-1280x800.png`)});
    if (c.bar) {
      if (c.goal) { await post(base, '/api/score', {team: 'home', delta: 1}); await page.waitForTimeout(1000); }      // a goal 1 s before the tap
      await page.click('.resume-running .btn-primary');
      check(await until(() => page.evaluate(h => location.hash === h, c.hash || '#game')), tag + `the bar's key opens ${c.hash || '#game'}`);
      check(restores.length === 0, tag + 'the key reloads nothing from the autosave');
      if (c.goal) check((await stateOf(base)).home.score === 2, tag + 'the goal entered 1 s before the tap is not rolled back');
    }
    await ctx.close();
  }
  await post(base, '/api/reset', {});
}

/** #208: after a mode is picked on the Start page, its pregame is open until the game starts: the Start page shows the red bar ("Spielvorbereitung") and the Spiel tab is lit. A fresh board shows neither. */
async function pregameBar(browser, base) {
  await post(base, '/api/reset', {});
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'plan', 'start', pg => pg.route('**/api/game/saved', r => r.fulfill({status: 404, json: {detail: {code: 'none', message: 'none'}}})));
  await page.waitForSelector('.tile-grid-start .tile-title');
  await page.waitForTimeout(500);
  const view = () => page.evaluate(() => ({bar: document.querySelector('.page-start .resume-running:not([hidden])')?.querySelector('strong')?.textContent || '', key: document.querySelector('.resume-running .btn-primary')?.textContent || '',
    live: document.querySelector('#tabbar .tab[data-tab="game"]').classList.contains('live'), hash: location.hash}));
  const tag = '1280x800 pregame: ';
  const fresh = await view();
  check(fresh.bar === '' && !fresh.live, tag + `a fresh board shows no bar and no lit Spiel tab (${JSON.stringify(fresh)})`);
  await page.locator('.tile-grid-start .tile', {hasText: 'Celtics'}).first().click();       // picks the mode: the pregame page opens
  check(await until(() => page.evaluate(() => location.hash === '#game')), tag + 'picking a mode opens the Spiel page (its pregame)');
  await page.evaluate(() => { location.hash = '#start'; });
  await page.waitForSelector('.tile-grid-start .tile-title');
  const prep = await until(async () => (await view()).bar === 'Spielvorbereitung');
  const v = await view();
  check(prep && /Zum Spiel/.test(v.key), tag + `the Start page shows the red bar "Spielvorbereitung" with its key (${JSON.stringify(v)})`);
  check(v.live, tag + 'the Spiel tab is lit like for a running game');
  await page.click('.resume-running .btn-primary');
  check(await until(() => page.evaluate(() => location.hash === '#game')), tag + 'the key opens the Spiel page');
  await post(base, '/api/pregame/begin', {});      // the first faceoff ends the pregame: no pregame bar left behind
  await post(base, '/api/reset', {});
  await page.evaluate(() => { location.hash = '#start'; });
  await page.waitForTimeout(600);
  await ctx.close();
  await post(base, '/api/reset', {});
}

/** #208: own modes never make the rows taller (label cut after two lines, facts after four), 6 whole tiles stay in the first screen; a phone in landscape shows a whole tile. */
async function ownMode(browser, base) {
  const own = {key: 'OWN_LONG', label: 'Mein eigener Modus Nr 1 mit langem Titel', custom: true, periods: 3, period_minutes: 17, intermission_minutes: 9, running_time: false, timeouts_per_team: 2, timeout_seconds: 45,
    shift_horn: true, shift_interval_s: 40, count_down: true, overtime_minutes: 5, overtime_periods: 1};
  check(own.label.length === 40, 'own mode label has 40 characters');
  const stub = async pg => {
    await pg.route('**/api/presets/custom', r => r.fulfill({json: [own, {...own, key: 'OWN_2', label: '1234567890123456789012345678901234567890'}]}));
    await pg.route('**/api/game/saved', r => r.fulfill({status: 404, json: {detail: {code: 'none', message: 'none'}}}));      // no saved-game card above the tiles
  };
  for (const size of [{w: 1280, h: 800}, {w: 844, h: 390}]) {
    const {ctx, page} = await open(browser, base, size, 'plan', 'start', stub);
    await page.waitForSelector('.tile-grid-start .tile-title');
    await page.waitForTimeout(500);
    const tag = `${size.w}x${size.h} own modes: `;
    const m = await page.evaluate(h => { const cells = [...document.querySelectorAll('.tile-grid-start > *')]; return {n: cells.length, hs: cells.map(e => Math.round(e.getBoundingClientRect().height)), whole: cells.filter(e => e.getBoundingClientRect().bottom <= h).length,
      lines: [...document.querySelectorAll('.tile-custom .tile-desc li')].length, clipped: [...document.querySelectorAll('.tile-custom')].map(e => e.scrollHeight <= e.clientHeight + 1)}; }, size.h);
    check(m.n === 11 && Math.max(...m.hs) - Math.min(...m.hs) <= 1, tag + `all ${m.n} tiles are equally tall (${m.hs.join(', ')})`);
    check(m.hs[0] <= 235, tag + `the rows are the height of the tallest built-in tile (${m.hs[0]} px)`);
    check(m.lines >= 7, tag + `the own mode has its 7 fact lines (${m.lines} lines for two tiles)`);
    check(m.clipped.every(Boolean), tag + 'an own tile clips nothing outside its box');
    if (size.w === 1280) {
      check(m.whole >= 6, tag + `6 whole tiles in the first screen (${m.whole})`);
      if (SHOTS) { await page.evaluate(() => document.querySelector('.tile-custom').scrollIntoView({block: 'center'})); await page.screenshot({path: path.join(SHOTS, 'start-own-1280x800.png')}); }
    } else check(m.whole >= 1, tag + `at least one whole tile is in the window (${m.whole})`);
    await ctx.close();
  }
}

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
  // no stored game is offered here: a game of today on an untouched board is taken over by the tap alone (#437); with one stored the question comes first
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'plan', 'start', pg => pg.route('**/api/game/saved', r => r.fulfill({status: 404, json: {detail: {code: 'none', message: 'none'}}})));
  // a game of today on an untouched board is taken over (#437, tests/start_adopt_437_check.mjs); the server knows no stubbed entry, so its answer is stubbed too
  await page.route('**/api/eisplan/adopt', async route => {
    const e = TODAY.find(x => x.title === route.request().postDataJSON().title);
    await post(base, '/api/preset', {key: e.mode});
    await route.fulfill({json: await stateOf(base)});
  });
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
  await page.waitForSelector('.page-eisplan .eis-slot');
  check(await page.evaluate(() => location.hash === '#eisplan' && document.querySelector('#tabbar .tab[data-tab=eisplan]').classList.contains('active')), tag + 'the tab opens the Eisplan page and is active');
  const rows = await page.locator('.page-eisplan .eis-slot').count();
  check(rows === TODAY.length, tag + `the full day of today is listed (${rows} rows, ${TODAY.length} stubbed)`);
  check(await page.locator('.page-eisplan .epl-nav').count() === 1, tag + 'with the day buttons');
  await page.click('.page-eisplan .epl-nav .btn[aria-label="Nächster Tag"]');
  check(await until(async () => (await page.locator('.page-eisplan .eis-slot').count()) === TOMORROW.length), tag + 'next day shows tomorrow');
  if (SHOTS && size.w === 1280) await page.screenshot({path: path.join(SHOTS, 'eisplan-tab-1280x800.png')});
  await ctx.close();
}

/** The Eisplan tab: a slow answer of the first day never overwrites the day shown; no feed says where to set it up; tomorrow failing is a short hint. */
async function more(browser, base) {
  let {ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'slow', 'eisplan');
  await page.waitForSelector('#tabbar .tab[data-tab=eisplan]');
  await page.click('.page-eisplan .epl-nav .btn[aria-label="Nächster Tag"]');
  await page.waitForTimeout(1600);
  const got = await page.evaluate(() => ({rows: document.querySelectorAll('.page-eisplan .eis-slot').length, label: document.querySelector('.epl-day').textContent}));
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
    fs.writeFileSync(path.join(data, 'cup.json'), '{"hidden": true}');      // no Celtics Cup tile (#394): the plain grid is checked here
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch(process.env.CHROME ? {executablePath: process.env.CHROME} : {});
  try {
    await post(base, '/api/config', {language: 'de'});
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) await layout(browser, base, size);
    await bare(browser, base);
    await ownMode(browser, base);
    await pregameBar(browser, base);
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
