// Issue #394 (Celtics Cup 2026): the touch panel part, AC1 to AC5, AC7 to AC10 and AC20, and the strips of AC8, AC17, AC21 and AC22 together
// (the server side, AC6 and AC19 are tests/test_cup_394.py).
//   node tests/cup_394_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     (with --url the restart cases are left out)
// Real headless browser against `serve --mock` on a private port. Exit code 1 on a failure. Needs playwright (NODE_PATH).
//
// NO REQUEST MAY REACH THE NETWORK. The server would really read the two public files on POST /api/cup/refresh, so
//  1. the server is started through a few lines of Python that replace the cup transport by one that is always offline, and
//  2. open() is the only way to get a page: it routes POST /api/cup/refresh to the answer of GET /api/cup (so no refresh ever reaches
//     the server), and the end of the run asks the server whether one did (feed.failed and feed.checked_at stay null).
// The server clock decides "today" and "next"; the check does not depend on it: open() answers GET /api/cup with `show`, `today` and
// `next` set by the check (the first slot, or the one after the game on the board).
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
const until = async (fn, ms = 6000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

// the server, with the cup transport replaced by one that is always offline (see the head of this file)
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

const SIZES = [[800, 480], [1280, 800], [1024, 768], [390, 844], [360, 640]];
const net_ = {refreshSeen: 0, refreshRouted: 0, getCup: 0};      // every /api/cup/refresh a page sent, and how many the route answered

const rawView = base => fetch(base + '/api/cup').then(r => r.json());
/** What the pages get for GET /api/cup and POST /api/cup/refresh: the server's answer with `show`, `today` and `next` set here. */
function shaped(v, over) {
  const out = structuredClone(v);
  out.show = over.show ?? true;
  for (const d of out.divisions) {
    d.today = over.today ? over.today.includes(d.id) : ['u13', 'u20'].includes(d.id);
    const i = d.slots.findIndex(s => s.id === out.on_board);
    d.next = i < 0 ? d.slots[0].id : (d.slots[i + 1]?.id ?? null);
  }
  for (const day of out.days || []) day.today = day.divisions.some(id => out.divisions.find(d => d.id === id)?.today);      // #549: the day keys
  if (over.mod) over.mod(out);
  return out;
}

/** The only way to get a page. ``over``: {show, today, mod(view), lang, now: the time in the browser (an ordinary day when not given), eisplan(day)}. Returns {ctx, page, errors, warnings, over}. */
async function open(browser, base, w, h, over = {}, hash = '#start') {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.clock.setFixedTime(over.now || '2026-12-21T12:00:00+01:00');      // the day the Eisplan is asked for: the games of the cup are on two days only
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  // POST /api/cup/refresh is ALWAYS answered here (never by the server); GET /api/cup is too unless the check wants the server's own answer
  const handle = async r => {
    const u = new URL(r.request().url());
    if (u.pathname === '/api/cup/refresh') net_.refreshRouted += 1;
    if (over.abortGet && u.pathname === '/api/cup') return r.abort();
    const raw = await rawView(base);
    await r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(over.passthrough ? raw : shaped(raw, over))});
  };
  await ctx.route(u => new URL(u).pathname === '/api/cup/refresh' || (new URL(u).pathname === '/api/cup' && !over.passthrough), handle);
  ctx.on('request', r => { const p = new URL(r.url()).pathname; if (p === '/api/cup/refresh') net_.refreshSeen += 1; if (p === '/api/cup' && r.method() === 'GET') net_.getCup += 1; });
  if (over.lang && over.lang !== 'de') {
    await ctx.route('**/api/session', async r => { const res = await r.fetch(); r.fulfill({response: res, json: {...(await res.json()), language: over.lang}}); });
  }
  const page = await ctx.newPage();
  const errors = [], warnings = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'warning' && /i18n: missing key (?!tab\.clock$)/.test(m.text())) warnings.push(m.text()); });
  await page.goto(`${base}/panel#start`); await page.waitForSelector('.page-start');
  await call(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  if (!over.keepBoard) { await sure(page, '/api/reset'); await call(page, '/api/disco', {active: false}); }
  await page.evaluate(x => { location.hash = x; }, hash);
  await page.reload();                                  // the session now knows the admin unlock; the page is mounted fresh
  await page.waitForSelector('#view .page:not([hidden])');
  if (hash === '#start') await page.waitForFunction(() => document.querySelectorAll('.tile-grid-start > *').length > 3);
  return {ctx, page, errors, warnings, over};
}
const call = (page, p, body) => page.evaluate(([u, b]) => fetch(u, b === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)})
  .then(async r => ({status: r.status, json: await r.json().catch(() => null)})), [p, body]);
const state = async page => (await call(page, '/api/state')).json;
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await until(() => page.evaluate(() => [...document.images].every(i => i.complete)), 3000); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const dialog = page => page.locator('#dialog-root .dialog');
const goto = async (page, hash) => { await page.evaluate(x => { location.hash = x; }, hash); };
const texts = (page, sel) => page.evaluate(s => [...document.querySelectorAll(s)].map(e => e.textContent.trim()), sel);

const box = (page, sel) => page.evaluate(q => [...document.querySelectorAll(q)].filter(e => e.getClientRects().length).map(e => { const r = e.getBoundingClientRect(); return {t: r.top, b: r.bottom, l: r.left, r: r.right, text: e.textContent.trim(), cut: e.scrollWidth > e.clientWidth + 1 || (getComputedStyle(e).overflowY !== 'visible' && e.scrollHeight > e.clientHeight + 1)}; }), sel);
const inside = (x, w, h) => !!x && x.l >= -0.5 && x.r <= w + 0.5 && x.t >= -0.5 && x.b <= h + 0.5 && !x.cut;

/** A request that may be asked about (a waiting warm-up, a game on the board, a stored one): each question is answered with its token. */
async function sure(page, path, body = {}) {
  const said = [];
  for (;;) {
    const r = await call(page, path, said.length ? {...body, confirm: said.join(',')} : body);
    if (r.status !== 409 || !r.json?.detail?.confirm || said.length > 2) return r;
    said.push(r.json.detail.confirm);
  }
}
const loadApi = (page, slot, extra = {}) => sure(page, '/api/cup/load', {slot, ...extra});
/** The question before a game is replaced may or may not come (it depends on the board): answer it when it does. */
async function confirmIfAsked(page) {
  if (await until(() => page.evaluate(() => !!document.querySelector('.dialog-small .btn-danger')), 1200)) await page.click('.dialog-small .dialog-actions .btn-danger');
}

/** A cup game on the board, begun, with `left` seconds of the period left and the clock started. */
async function playing(page, slot, left, pick = {}) {
  const r = await loadApi(page, slot, pick);
  if (r.status !== 200) throw new Error(`load ${slot}: ${r.status} ${JSON.stringify(r.json)}`);
  await call(page, '/api/pregame/begin', {});
  const s = await state(page);
  await call(page, '/api/clock', {display: fmt(s.clock.count_down ? left : s.clock.period_length - left)});
  await call(page, '/api/clock/start', {});
  return s;
}
const fmt = sec => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(Math.round(sec % 60)).padStart(2, '0')}`;
const TEAMS = {u13: ['u13-1', 'u13-2'], u20: ['u20-a1', 'u20-a2'], u15: ['u15-a1', 'u15-a2']};
const picks = d => ({home: TEAMS[d][0], away: TEAMS[d][1]});

async function setClock(page, div, clock) {
  await goto(page, '#cup/' + div);
  await page.waitForSelector(`.page-cup-day .cup-setting[data-division="${div}"] .cup-seg`);
  await page.click(`.cup-setting[data-division="${div}"] .cup-seg [data-clock="${clock}"]`);
  await until(async () => (await call(page, '/api/cup')).json.divisions.find(d => d.id === div).clock === clock);
}

async function run(browser, base, restart) {
  // ---- AC1: the tile after Young Celtics, the plan of today with the two days (#549 AC4), hidden when show is false, the switch in Admin ----
  {
    const {ctx, page, errors, warnings} = await open(browser, base, 1280, 800);
    const grid = () => page.evaluate(() => [...document.querySelectorAll('.tile-grid-start > *')].map(e => e.querySelector('.tile-title')?.textContent.trim() || e.className));
    const before = await grid();
    check(before.findIndex(x => /tile-cup/.test(x)) === 2 && /^Young Celtics/.test(before[1]), `AC1: the cup tile is the third one, after Celtics and Young Celtics (${before.slice(0, 4).join(' | ')})`);
    check(await until(() => page.evaluate(() => { const i = document.querySelector('.tile-cup img'); return i.complete && i.naturalWidth > 0 && /celticscup-tile\.png$/.test(i.src); })), 'AC1: the tile shows the cup logo (the panel asset loads)');
    check(await page.getByRole('button', {name: 'Celtics Cup 2026, 28. und 29.12.', exact: true}).count() === 1, 'AC1: a screen reader hears the name of the cup and the dates, once');
    await page.click('.tile-cup');
    check(await until(() => page.evaluate(() => location.hash === '#cup' && document.querySelectorAll('.cup-day').length === 2)), 'AC1: the tile opens the plan with the two days');
    check(JSON.stringify(await texts(page, '.cup-day-name')) === '["Mo., 28.12.","Di., 29.12."]' && JSON.stringify(await texts(page, '.cup-day-classes')) === '["U13, U20","U11, U15"]', 'AC1: U13 and U20 on Monday 28.12., U11 and U15 on Tuesday 29.12.');
    check(await page.evaluate(() => [...document.querySelectorAll('.cup-row[data-slot]')].map(r => r.dataset.division).filter((x, i, a) => a.indexOf(x) === i).sort().join() === 'u13,u20'), 'AC1: the plan of today has the games of U13 and U20');
    check(JSON.stringify(await texts(page, '.cup-today')) === '["Heute"]' && await page.evaluate(() => document.querySelector('.cup-day.selected').dataset.date === '2026-12-28' && !!document.querySelector('.cup-day.selected .cup-today')), 'AC1: today is open and marked with the text "Heute"');
    check(await page.evaluate(() => { const k = document.querySelector('.page-cup .cup-back'); return !!k; }), 'AC1: the cup page has a back key');
    await page.click('.cup-back');
    check(await until(() => page.evaluate(() => location.hash === '#start')), 'AC1: the back key leads to the Start page');
    check(errors.length === 0 && warnings.length === 0, `AC1: no page errors, no missing text keys (${errors.concat(warnings).join('; ')})`);
    await ctx.close();
    // hidden (show false) and a failing GET: no tile, the grid is what it was
    for (const how of ['show false', 'GET fails']) {
      const o = await open(browser, base, 1280, 800, how === 'show false' ? {show: false} : {abortGet: true});
      await until(() => o.page.evaluate(() => document.querySelectorAll('.tile-grid-start > *').length > 3));
      const g = await o.page.evaluate(() => [...document.querySelectorAll('.tile-grid-start > *')].map(e => e.querySelector('.tile-title')?.textContent.trim() || e.className));
      check(!g.some(x => /cup/i.test(x)) && JSON.stringify(g) === JSON.stringify(before.filter(x => !/tile-cup/.test(x))), `AC1: ${how}: no cup tile and the grid is the same as without it`);
      await o.ctx.close();
    }
    // the switch in Admin (the real server answer, not the shaped one)
    const o = await open(browser, base, 1280, 800, {passthrough: true}, '#admin/system');
    await o.page.waitForSelector('.cup-settings .switch-input:not([disabled])', {state: 'attached'});
    check(await o.page.evaluate(() => document.querySelector('.cup-settings .switch-input').checked === true && document.querySelector('.cup-settings').textContent.includes('Celtics Cup auf der Startseite zeigen')), 'AC1: Admin has the switch "Celtics Cup auf der Startseite zeigen", on');
    await o.page.click('.cup-settings .switch-row');
    check(await until(async () => (await rawView(base)).hidden === true && (await rawView(base)).show === false), 'AC1: the switch hides the tile (POST /api/cup/settings)');
    await o.page.evaluate(() => { location.hash = '#start'; });
    await o.page.waitForSelector('.page-start');
    await until(() => o.page.evaluate(() => document.querySelectorAll('.tile-grid-start > *').length > 3));
    check(await o.page.evaluate(() => !document.querySelector('.tile-cup')), 'AC1: with the switch off the Start page has no cup tile');
    await call(o.page, '/api/cup/settings', {hidden: false});
    check((await rawView(base)).show === true, 'AC1: the switch is back on (check cleanup)');
    await o.ctx.close();
  }

  // ---- AC2: rows per class ----
  {
    const {ctx, page, errors, warnings} = await open(browser, base, 1280, 800, {}, '#cup/u13');
    const want = {u13: [12, 12], u20: [8, 8], u15: [11, 11], u11: [12, 32]};
    for (const [d, [rows, games]] of Object.entries(want)) {
      await goto(page, '#cup/' + d);
      await page.waitForSelector(`.page-cup-day .cup-row[data-division="${d}"]`);
      await until(() => page.evaluate(() => [...document.querySelectorAll('.cup-crest img')].every(i => i.complete && i.naturalWidth > 0)));
      const m = await page.evaluate(d => ({rows: document.querySelectorAll(`.cup-row[data-division="${d}"]`).length, games: document.querySelectorAll(`.cup-row[data-division="${d}"] .cup-game`).length,
        times: [...document.querySelectorAll('.cup-row .cup-time')].every(e => /^\d\d:\d\d bis \d\d:\d\d$/.test(e.textContent)),
        sorted: (a => a.every((x, i) => !i || a[i - 1] <= x))([...document.querySelectorAll('.cup-row .cup-start')].map(e => e.textContent)),
        names: [...document.querySelectorAll('.cup-game')].every(g => g.querySelectorAll('.cup-name').length === 2 && [...g.querySelectorAll('.cup-name')].every(n => n.textContent.trim())),
        crests: [...document.querySelectorAll('.cup-crest img')].every(i => i.complete && i.naturalWidth > 0)}), d);
      check(m.rows === rows && m.games === games, `AC2 ${d}: ${rows} rows with ${games} games (${m.rows} rows, ${m.games} games)`);
      check(m.times && m.sorted && m.names && m.crests, `AC2 ${d}: every row of the day has start and end (#549 AC3) in order, two team names or source texts and crests that load`);
    }
    await goto(page, '#cup/u13');
    await page.waitForSelector('.cup-row');
    check(await page.evaluate(() => { const r = document.querySelector('.cup-row[data-division="u13"]'); return r.querySelector('.cup-start').textContent === '08:00' && r.querySelector('.cup-home .cup-name').textContent === 'ESV Türkheim' && r.querySelector('.cup-away .cup-name').textContent === 'EV Pfronten' && r.querySelectorAll('.cup-crest img').length === 2; }), 'AC2 u13: the first row is 08:00 ESV Türkheim against EV Pfronten with both crests');
    await goto(page, '#cup/u11');
    await page.waitForSelector('.page-cup-day .cup-row[data-division="u11"]');
    check(await page.evaluate(() => { const r = document.querySelector('.cup-row[data-division="u11"]'); return [...r.querySelectorAll('.cup-rink')].map(e => e.textContent).join() === 'Feld 1,Feld 2,Feld 3'; }), 'AC2 u11: a slot shows its games on Feld 1 to 3');
    check(errors.length === 0 && warnings.length === 0, `AC2: no page errors, no missing text keys (${errors.concat(warnings).join('; ')})`);
    await ctx.close();
  }
  // the highlight and the scroll: the "next" slot is marked and in view; on_board is marked
  {
    const {ctx, page} = await open(browser, base, 800, 480, {mod: v => { v.divisions[0].next = 'u13-g9'; v.on_board = 'u13-g3'; }}, '#cup/u13');
    await page.waitForSelector('.cup-row.is-next');
    check(await until(() => page.evaluate(() => { const r = document.querySelector('.cup-row.is-next').getBoundingClientRect(); return document.querySelector('.cup-row.is-next').dataset.slot === 'u13-g9' && r.top >= 0 && r.bottom <= innerHeight; })), 'AC2: the next slot is highlighted and scrolled into view');
    check(await page.evaluate(() => document.querySelector('.cup-row.is-board').dataset.slot === 'u13-g3' && document.querySelector('.cup-row.is-board').textContent.includes('Auf der Uhr')), 'AC2: the slot on the board is marked "Auf der Uhr"');
    await ctx.close();
  }

  // ---- AC3: a tap loads, a running game asks first ----
  {
    const {ctx, page, errors} = await open(browser, base, 1280, 800, {}, '#cup/u13');
    await page.waitForSelector('.cup-row');
    await page.click('.cup-row[data-slot="u13-g1"] .cup-row-main');
    check(await until(() => page.evaluate(() => location.hash === '#game')), 'AC3: a tap on a row opens the game page');
    let s = await state(page);
    check(s.cup?.slot === 'u13-g1' && s.home.name === 'ESV Türkheim' && s.guest.name === 'EV Pfronten' && s.periods === 1 && s.clock.period_length === 1200 && !!s.pregame?.active, 'AC3: the game is loaded in one step: mode 1x20, both teams, the pregame open');
    check(await page.evaluate(() => !!document.querySelector('.page-pregame, .page-game')) && !(await page.evaluate(() => document.querySelector('.dialog'))), 'AC3: no pairing offer dialog opens after the load (the cup pairs by code)');
    // a running game
    await call(page, '/api/pregame/begin', {}); await call(page, '/api/score', {team: 'home', delta: 1}); await call(page, '/api/clock/start', {});
    await goto(page, '#cup/u13'); await page.waitForSelector('.cup-row');
    await page.click('.cup-row[data-slot="u13-g2"] .cup-row-main');
    await dialog(page).waitFor();
    check(await page.evaluate(() => document.querySelector('.dialog-small .dialog-text').textContent.includes('Auf der Tafel steht schon ein Spiel: ESV Türkheim 1:0 EV Pfronten') && !!document.querySelector('.dialog-small .btn-danger')), 'AC3: a running game asks first, the question of every route (danger key, it names the game)');
    await page.click('.dialog-small .dialog-actions .btn:not(.btn-danger)');
    await until(async () => !(await page.evaluate(() => document.querySelector('.dialog'))));
    s = await state(page);
    check(s.cup?.slot === 'u13-g1' && s.home.score === 1 && s.clock.running, 'AC3: Abbrechen changes nothing (game, score and clock are kept)');
    await page.click('.cup-row[data-slot="u13-g2"] .cup-row-main');
    await dialog(page).waitFor();
    await page.click('.dialog-small .dialog-actions .btn-danger');
    check(await until(async () => { const x = await state(page); return x.cup?.slot === 'u13-g2' && x.home.score === 0 && !x.clock.running; }), 'AC3: after the confirmation the new game is loaded');
    check(await until(() => page.evaluate(() => location.hash === '#game')), 'AC3: and the game page opens');
    check(errors.length === 0, `AC3: no page errors (${errors.join('; ')})`);
    await ctx.close();
  }

  // ---- the question before a load names the game that waits with its warm-up (the server side is tests/test_cup_warmup_394.py) ----
  for (const [lang, want] of [['de', 'Auf der Uhr wartet ESV Türkheim gegen Musterstadt, Beginn 19:30. Das Spiel und seine Aufwärmzeit gehen verloren'],
    ['en', 'ESV Türkheim vs Musterstadt, start 19:30, is waiting on the clock. That game and its warm-up are lost']]) {
    for (const [w, h] of SIZES) {
      const {ctx, page, warnings} = await open(browser, base, w, h, {lang}, '#cup/u13');
      await page.waitForSelector('.cup-row');
      const sent = [], game = {home: 'ESV Türkheim', guest: 'Musterstadt', start: Date.parse('2026-12-28T18:30:00Z')};
      await page.route(u => new URL(u).pathname === '/api/cup/load', async r => {
        sent.push(r.request().postDataJSON());
        await r.fulfill({status: 409, contentType: 'application/json', body: JSON.stringify({detail: {code: 'confirm_needed', message: 'x', game, confirm: 'warmup:1'}})});
      });
      await page.click('.cup-row[data-slot="u13-g1"] .cup-row-main');
      await dialog(page).waitFor();
      await new Promise(r => setTimeout(r, 300));
      const text = await dialog(page).locator('.dialog-text').innerText(), keys = await box(page, '.dialog .btn');
      check(text.includes(want), `AC3 ${w}x${h} ${lang}: the question names the waiting game (${text})`);
      check(keys.length >= 2 && keys.every(k => inside(k, w, h)) && inside((await box(page, '.dialog'))[0], w, h), `AC3 ${w}x${h} ${lang}: the question and its keys are whole`);
      await shot(page, `cup-frage-${w}x${h}-${lang}`);
      await page.click('.dialog-small .dialog-actions .btn:not(.btn-danger)');
      await new Promise(r => setTimeout(r, 200));
      check(sent.length === 1 && await page.evaluate(() => location.hash === '#cup/u13') && warnings.length === 0, `AC3 ${w}x${h} ${lang}: Abbrechen sends nothing more and stays`);
      await ctx.close();
    }
  }

  // ---- the class and the game before and during a game, the hint for penalties: at every size, in both languages ----
  for (const lang of ['de', 'en']) {
    const de = lang === 'de', vs = de ? 'gegen' : 'vs', one = n => de ? `Spiel ${n}` : `game ${n}`;
    const {ctx, page, errors, warnings} = await open(browser, base, 800, 480, {lang}, '#game');
    const sizes = async fn => { for (const [w, h] of SIZES) { await page.setViewportSize({width: w, height: h}); await new Promise(r => setTimeout(r, 350)); await fn(w, h, `${w}x${h} ${lang}`); } };
    const shorts = (await call(page, '/api/cup')).json.divisions.flatMap(d => d.teams.map(x => x.short));
    for (const [slot, pick, name, pair] of [['u13-g1', {}, `U13, ${one(1)}`, `ESV Türkheim ${vs} EV Pfronten`], ['u15-g1', {}, `U15, ${one(1)}`, `ESV Türkheim ${vs} EV Pfronten`],
      ['u13-g12', {home: 'u13-4', away: 'u13-2'}, `U13, ${one(12)}, ${de ? 'Finale' : 'Final'}`, `ESC River Rats Geretsried ${vs} EHC Klostersee`], ['u11-g1', {}, de ? 'U11, Spiele 1, 2, 3' : 'U11, games 1, 2, 3', '']]) {
      await loadApi(page, slot, pick);
      await page.waitForSelector('.cup-title');
      await sizes(async (w, h, tag) => {
        const line = (await box(page, '.cup-title'))[0], over = await page.evaluate(() => { const b = document.querySelector('.cup-title').getBoundingClientRect().bottom; return [...document.querySelectorAll('.page-pregame button')].filter(e => e.getClientRects().length && e.getBoundingClientRect().top < b - 0.5).length; });
        check(line?.text === (pair ? `${name}: ${pair}` : name) && inside(line, w, h) && !over, `${slot} ${tag}: before the game the line names it, whole, over no key ("${line?.text}")`);
        if (slot === 'u13-g1') {
          const cut = await page.evaluate(list => { const e = document.querySelector('.pg-team-home .pg-team-name'), was = e.textContent; const bad = list.filter(x => { e.textContent = x; return e.scrollWidth > e.clientWidth; }); e.textContent = was; return bad; }, shorts);
          check(shorts.length > 20 && cut.length === 0, `${slot} ${tag}: every short name of the cup is whole in its key (${cut})`);
          if (h === 480) {
            const low = await page.evaluate(() => { const end = document.querySelector('.pg-mid').getBoundingClientRect().bottom; return [...document.querySelectorAll('.pg-seg')].map(e => Math.round(end - e.getBoundingClientRect().bottom)); });
            check(low.length === 2 && low.every(x => x >= 0), `${slot} ${tag}: the keys Uhrzeit and Countdown stay whole (${low} px of room)`);
          }
        }
        await shot(page, `cup-vor-${slot}-${w}x${h}-${lang}`);
      });
      await call(page, '/api/pregame/begin', {}); await call(page, '/api/clock/start', {});
      await page.waitForSelector('.page-game:not([hidden]) .tk-phase');
      await sizes(async (w, h, tag) => {
        const head = (await box(page, '.page-game .tk-phase'))[0], teams = (await box(page, '.page-game .tk-cup-teams'))[0];
        check(head?.text === name && inside(head, w, h), `${slot} ${tag}: during the game the line over the clock names it ("${head?.text}")`);
        check(w > 600 ? !teams : teams?.text === pair && (!pair || inside(teams, w, h)), `${slot} ${tag}: a phone shows the full team names too (${teams?.text})`);
        check((await box(page, '.cup-title')).length === 0, `${slot} ${tag}: the line of before the game is gone`);
        await shot(page, `cup-spiel-${slot}-${w}x${h}-${lang}`);
      });
      // a penalty is entered while the clock runs: one hint, not for the U11 (it has no penalties)
      const hint = de ? 'Uhr bei Strafen anhalten' : 'Stop the clock for penalties';
      const stop = async on => { await call(page, on ? '/api/clock/start' : '/api/clock/stop', {}); await new Promise(r => setTimeout(r, 400)); };
      if (slot === 'u11-g1') {      // time only: the games on the fields, no goal, no penalty (AC4)
        await sizes(async (w, h, tag) => {
          // #550: during the game the fields are rows of the page (cup-game.js fieldScores), the strip has gone
          const rows = await texts(page, '.u11-field'), field = (await box(page, '.u11-fields'))[0];
          check(inside(field, w, h + 2000) && rows.length === 3 && /ESVT/.test(rows[0]) && /EHCK/.test(rows[0]) && (await box(page, '.cup-u11')).length === 0, `AC4 ${tag}: the page names the games on the three fields in its rows (${rows[0]})`);
          // (the offer of the Eismeister page on a narrow window is one banner the operator closes once: its height is not the strip's)
          const start = (await box(page, '.page-game .startstop'))[0], banner = await page.evaluate(() => { const b = document.querySelector('.update-banner:not([hidden])'); return b ? b.getBoundingClientRect().height : 0; });
          if (w > h) check(start.b <= h + banner && start.b - start.t >= 60, `AC4 ${tag}: START is whole in the window (${JSON.stringify(start)}, banner ${banner})`);
        });
        await page.setViewportSize({width: 800, height: 480});
        for (const key of ['.g-home .g-penalty', '.g-home .g-score-btn']) {
          await page.evaluate(k => document.querySelector(k).click(), key);
          check(await until(() => page.evaluate(x => document.body.innerText.includes(x), de ? 'Die U11 läuft nur mit der Zeit: keine Tore und Strafen auf der Uhr' : 'The U11 runs with the time only')) && !(await page.evaluate(() => document.querySelector('.dialog'))), `AC4 ${lang}: ${key} opens nothing and says why`);
        }
        const now = await state(page);
        check(now.home.score === 0 && !now.home.penalties.some(p => p?.number) && now.time_only === true, `AC4 ${lang}: no goal and no penalty went on the board`);
      }
      for (const aimed of slot === 'u11-g1' ? [] : [false, true]) {
        await page.setViewportSize({width: 800, height: 480});
        await page.evaluate(a => document.querySelector(a ? '.g-home .g-pen' : '.g-home .g-penalty').click(), aimed);
        await dialog(page).waitFor();
        await sizes(async (w, h, tag) => {
          const x = (await box(page, '.cup-pen-hint'))[0], near = await page.evaluate(() => { const a = document.querySelector('.cup-pen-hint').getBoundingClientRect(); return [...document.querySelectorAll('.dialog button, .dialog h2, .dialog .pen-num')].filter(e => { const b = e.getBoundingClientRect(); return b.left < a.right && b.right > a.left && b.top < a.bottom && b.bottom > a.top; }).map(e => e.className || e.tagName); });
          const title = (await box(page, '.dialog h2'))[0];
          check(x?.text === hint && inside(x, w, h) && near.length === 0 && inside(title, w, h), `${slot} ${tag}${aimed ? ' (row)' : ''}: the penalty dialog says "${x?.text}", whole, over nothing (${near})`);
          await shot(page, `cup-strafe-${slot}${aimed ? '-zeile' : ''}-${w}x${h}-${lang}`);
        });
        if (slot === 'u13-g1') {
          await stop(false);
          check((await box(page, '.cup-pen-hint')).length === 0, `${slot} ${lang}: no hint while the clock stands`);
          await stop(true);
          check((await box(page, '.cup-pen-hint')).length === 1, `${slot} ${lang}: and back once it runs`);
        }
        await page.evaluate(() => { window.oldHint = document.querySelector('.cup-pen-hint'); });
        await page.keyboard.press('Escape');
        await page.evaluate(() => document.querySelector('.dialog-x')?.click());
        await until(() => page.evaluate(() => !document.querySelector('.dialog')));
        if (slot === 'u13-g1') {
          await stop(false);
          check(await page.evaluate(() => window.oldHint.hidden === false), `${slot} ${lang}: the hint of a closed dialog no longer follows the clock`);
          await stop(true);
        }
      }
      check((await state(page)).clock.running, `${slot} ${lang}: the hint never touched the clock`);
    }
    check(errors.length === 0 && warnings.length === 0, `${lang}: no page errors, no missing text keys (${errors.concat(warnings).join('; ')})`);
    await ctx.close();
    const o = await open(browser, base, 800, 480, {lang}, '#game');      // an ordinary game has none of it
    await sure(o.page, '/api/preset', {key: 'DEB_U15'});
    check((await box(o.page, '.cup-title')).length === 0, `AC10 ${lang}: no line before an ordinary game`);
    await call(o.page, '/api/pregame/begin', {}); await call(o.page, '/api/clock/start', {});
    await o.page.waitForSelector('.page-game:not([hidden]) .g-penalty');
    await o.page.click('.g-home .g-penalty');
    await dialog(o.page).waitFor();
    check((await box(o.page, '.cup-pen-hint, .tk-cup-teams')).length === 0 && !(await box(o.page, '.page-game .tk-phase'))[0]?.text.includes('U1'), `AC10 ${lang}: no hint for penalties and no cup name in an ordinary game`);
    await call(o.page, '/api/game/abort', {});      // nothing stored is left for the next part
    await o.ctx.close();
  }

  // ---- AC5: Nächstes Spiel ----
  {
    const {ctx, page} = await open(browser, base, 800, 480, {}, '#cup/u13');
    await page.waitForSelector('.cup-row');
    check(await page.evaluate(() => !document.querySelector('.cup-next:not([hidden])')), 'AC5: no "Nächstes Spiel" key before a game has ended');
    await loadApi(page, 'u13-g1');
    await call(page, '/api/pregame/begin', {}); await call(page, '/api/period/end', {});
    await goto(page, '#game');
    await page.waitForSelector('.cup-next', {state: 'visible'});
    check(await page.evaluate(() => document.querySelector('.cup-next').textContent === 'Nächstes Spiel' && document.querySelector('.cup-next').classList.contains('btn-primary')), 'AC5: at the end of a game the primary key "Nächstes Spiel" shows');
    const g0 = net_.getCup;
    await page.click('.cup-next');
    await confirmIfAsked(page);
    check(await until(async () => (await state(page)).cup?.slot === 'u13-g2'), 'AC5: it loads the next game of the class');
    check(net_.getCup - g0 === 1, `AC5: with exactly one GET /api/cup (${net_.getCup - g0})`);
    check(await page.evaluate(() => location.hash === '#game'), 'AC5: and stays on the game page');
    // a double tap loads one game, never the one after it: the key is locked while the load runs, and the request names the slot it wants
    await call(page, '/api/pregame/begin', {}); await call(page, '/api/period/end', {});
    await page.waitForSelector('.cup-next', {state: 'visible'});
    const loads = [];
    let loaded = 0, views = 0;
    await page.route(u => new URL(u).pathname === '/api/cup/load', async r => { loads.push(r.request().postDataJSON().slot); const response = await r.fetch(); loaded += 1; await r.fulfill({response}); });
    // the second tap reads the plan only after the first one has loaded its game: "next" is then already the game after it
    await page.route(u => new URL(u).pathname === '/api/cup', async r => { if ((views += 1) > 1) await until(() => loaded > 0); await r.fallback(); });
    const locked = await page.evaluate(() => { const b = document.querySelector('.cup-next'); b.click(); const was = b.disabled; b.disabled = false; b.click(); b.disabled = was; return was; });
    check(locked, 'AC5: the key is locked while the game loads');
    await until(() => loaded > 0);
    await new Promise(r => setTimeout(r, 1500));
    check((await state(page)).cup?.slot === 'u13-g3' && loads.every(x => x === 'u13-g3'), `AC5: a second tap that gets past the lock skips no game (${loads})`);
    check(await page.evaluate(() => !document.querySelector('.cup-next')?.disabled), 'AC5: the key is free again afterwards');
    await page.unrouteAll({behavior: 'ignoreErrors'});
    // none left: the cup page
    await loadApi(page, 'u13-g12', picks('u13'));
    await call(page, '/api/pregame/begin', {}); await call(page, '/api/period/end', {});
    await page.waitForSelector('.cup-next', {state: 'visible'});
    await page.click('.cup-next');
    check(await until(() => page.evaluate(() => location.hash === '#cup')), 'AC5: after the last game of the class "Nächstes Spiel" opens the cup page');
    await ctx.close();
  }

  // ---- AC3: the mode by its name, and a restart between loading and the faceoff ----
  {
    const {ctx, page, warnings} = await open(browser, base, 800, 480, {}, '#start');
    const clocks = (await call(page, '/api/cup')).json.divisions.map(d => d.id + ':' + d.clock).join();
    check(clocks === 'u13:running,u20:running,u11:running,u15:running', `AC11: every class runs through by default (${clocks})`);
    await goto(page, '#cup/u13'); await page.waitForSelector('.cup-setting[data-division="u13"] .cup-seg');
    check(await page.evaluate(() => { const s = [...document.querySelectorAll('.cup-setting[data-division="u13"] .cup-seg .seg')]; return s.length === 2 && s.filter(b => b.classList.contains('selected')).map(b => b.textContent).join() === 'Durchlaufend'; }), 'AC11: the class page shows Durchlaufend, with the switch to Stoppzeit');
    await setClock(page, 'u13', 'stop');
    await loadApi(page, 'u13-g1');
    await goto(page, '#mode');
    check(await until(() => page.evaluate(() => document.querySelector('#view').innerText.includes('Cup 1×20 Stoppzeit'))), 'AC3: the page Modus names the cup mode');
    check(await page.evaluate(() => !document.querySelector('#view').innerText.includes('CUP_')), 'AC3: and shows no raw key');
    await goto(page, '#game');
    await page.waitForSelector('.pg-setup');
    await page.click('.pg-ho');
    await page.waitForSelector('.pg-sheet-mode');
    await new Promise(r => setTimeout(r, 500));
    const sheet = await page.evaluate(() => document.querySelector('.pg-sheet-mode').innerText);
    check(sheet.includes('Cup 1×20 Stoppzeit') && !sheet.includes('CUP_'), `AC3: "Mannschaften und Spielmodus" names the cup mode (${sheet.split('\n')[0]})`);
    await page.click('.pg-sheet-mode .btn');
    await page.waitForSelector('.pg-sheet-mode-btn');
    check(!(await texts(page, '.pg-sheet-mode-btn')).some(x => /cup/i.test(x)), 'AC3: the mode list does not offer the cup modes');
    check(warnings.length === 0, `AC3: no missing text keys (${warnings.join('; ')})`);
    await ctx.close();
  }
  if (restart) {
    let o = await open(browser, base, 800, 480, {}, '#start');
    await loadApi(o.page, 'u13-g1');
    const before = await state(o.page);
    await o.ctx.close();
    await restart();
    o = await open(browser, base, 800, 480, {keepBoard: true, passthrough: true}, '#game');
    await o.page.waitForSelector('.pg-begin');
    await new Promise(r => setTimeout(r, 600));
    const s = await state(o.page);
    check(s.preset === 'CUP_1X20_STOP' && s.clock.period_length === 1200 && JSON.stringify(s.cup) === JSON.stringify(before.cup) && s.home.name === 'ESV Türkheim' && s.home.color === before.home.color, 'AC3: after a restart the loaded game is on the board again: mode, teams, colours');
    await shot(o.page, 'cup-restart-spiel-800x480');
    await goto(o.page, '#cup/u13'); await o.page.waitForSelector('.cup-row.is-board');
    check(await o.page.evaluate(() => document.querySelector('.cup-row.is-board').dataset.slot === 'u13-g1' && document.querySelectorAll('.cup-row.is-board').length === 1), 'AC3: and the class page marks it "Auf der Uhr"');
    await shot(o.page, 'cup-restart-klasse-800x480');
    // played to its end, then a restart: it stands there at its start, never another mode under its teams; the one after it is the next one
    await call(o.page, '/api/pregame/begin', {}); await call(o.page, '/api/clock/start', {}); await call(o.page, '/api/game/end', {});
    await o.ctx.close();
    await restart();
    o = await open(browser, base, 800, 480, {keepBoard: true, passthrough: true}, '#cup/u13');
    await o.page.waitForSelector('.cup-row.is-next');
    const over = await state(o.page);
    check(over.preset === 'CUP_1X20_STOP' && over.pregame.active && await o.page.evaluate(() => document.querySelector('.cup-row.is-next').dataset.slot === 'u13-g2'), 'AC3: after a finished game and a restart its successor is "Als Nächstes"');
    await shot(o.page, 'cup-restart-beendet-800x480');
    // loaded, then Eisdisco, then a restart: still the loaded game, never another mode under its teams
    await loadApi(o.page, 'u13-g2');
    await call(o.page, '/api/disco', {active: true, kind: 'disco'}); await call(o.page, '/api/disco', {active: false});
    await o.ctx.close();
    await restart();
    o = await open(browser, base, 800, 480, {keepBoard: true, passthrough: true}, '#game');
    await o.page.waitForSelector('.pg-begin');
    const s2 = await state(o.page);
    check(s2.preset === 'CUP_1X20_STOP' && s2.cup?.slot === 'u13-g2', `AC3: after Eisdisco and a restart the loaded game is on the board again (${s2.preset})`);
    // played, a restart, "Verwerfen", another restart: nothing of it comes back, and "Spiel beginnen" begins the loaded game in its mode
    await call(o.page, '/api/pregame/begin', {}); await call(o.page, '/api/score', {team: 'home', delta: 1}); await call(o.page, '/api/clock/start', {}); await call(o.page, '/api/clock/stop', {});
    await o.ctx.close();
    await restart();
    o = await open(browser, base, 800, 480, {keepBoard: true, passthrough: true}, '#game');
    const saved = (await call(o.page, '/api/game/saved')).json;
    const gone = await o.page.evaluate(id => fetch('/api/game/saved', {method: 'DELETE', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({live: false, id})}).then(x => x.status), saved.id);
    await o.ctx.close();
    await restart();
    o = await open(browser, base, 800, 480, {keepBoard: true, passthrough: true}, '#game');
    await o.page.waitForSelector('.pg-begin');
    const s3 = await state(o.page);
    const left = (await call(o.page, '/api/game/saved')).json;      // an older game that was replaced may still be offered, asked about before
    check(gone === 200 && s3.home.score === 0 && s3.preset === 'CUP_1X20_STOP' && left?.id !== saved.id && !left?.confirm, `AC3: a discarded cup game is not offered again (${left?.preset})`);
    await o.page.click('.pg-begin');
    check(await until(async () => { const x = await state(o.page); return !x.pregame?.active && x.preset === 'CUP_1X20_STOP' && x.cup?.slot === 'u13-g2'; }), 'AC3: and "Spiel beginnen" begins it in its own mode, without a question');
    await call(o.page, '/api/game/abort', {});
    await o.ctx.close();
  }

  // ---- AC7: source text and the team picker ----
  {
    const {ctx, page} = await open(browser, base, 1280, 800, {}, '#cup/u13');
    await page.waitForSelector('.cup-row');
    check(await page.evaluate(() => { const r = document.querySelector('.cup-row[data-slot="u13-g12"]'); return r.querySelector('.cup-home .cup-name').textContent === '1. der Tabelle' && r.querySelector('.cup-away .cup-name').textContent === '2. der Tabelle' && r.querySelectorAll('.cup-crest').length === 0; }), 'AC7: a side without team shows its source text');
    check(await page.evaluate(() => [...document.querySelectorAll('.cup-row')].every(r => { const one = r.querySelectorAll('.cup-game').length === 1; const knockout = !!r.querySelector('.cup-label'); return !!r.querySelector('.cup-pick') === (one && knockout); })), 'AC7: "Teams wählen" is on every row with one game that is not a group game, and on no other');
    await page.click('.cup-row[data-slot="u13-g12"] .cup-row-main');
    await dialog(page).waitFor();
    check(await page.evaluate(() => document.querySelector('.cup-pick-dialog .btn-blue').disabled === true && document.querySelectorAll('.cup-pick-col[data-side="home"] .cup-team').length === 5 && document.querySelectorAll('.cup-pick-col[data-side="away"] .cup-team').length === 5), 'AC7: an open game (teams_open) opens the picker with the five teams of the class on both sides and Spiel laden disabled');
    await page.click('.cup-pick-col[data-side="home"] [data-team="u13-2"]');
    await page.click('.cup-pick-col[data-side="away"] [data-team="u13-2"]');
    check(await page.evaluate(() => document.querySelector('.cup-pick-dialog .btn-blue').disabled === true && !document.querySelector('.cup-pick-col[data-side="home"] .selected')), 'AC7: the same team on both sides is not possible (the other side is emptied, loading stays off)');
    await page.click('.cup-pick-col[data-side="home"] [data-team="u13-2"]');
    await page.click('.cup-pick-col[data-side="away"] [data-team="u13-3"]');
    await page.click('.cup-pick-dialog .btn-blue');
    await confirmIfAsked(page);
    check(await until(async () => { const s = await state(page); return s.cup?.slot === 'u13-g12' && s.home.name === 'EHC Klostersee' && s.guest.name === 'EHC Nürnberg'; }), 'AC7: the picked teams are loaded, home first');
    // by hand over a known pair: the key on a row
    await goto(page, '#cup/u13'); await page.waitForSelector('.cup-row');
    await page.click('.cup-row[data-slot="u13-g11"] .cup-pick');
    await dialog(page).waitFor();
    check(await page.evaluate(() => !!document.querySelector('.cup-pick-dialog') && document.querySelectorAll('.cup-pick-col .cup-team').length === 10), 'AC7: the key on a row opens the picker');
    await page.click('.cup-pick-col[data-side="home"] [data-team="u13-4"]');
    await page.click('.cup-pick-col[data-side="away"] [data-team="u13-5"]');
    await page.click('.cup-pick-dialog .btn-blue');
    await confirmIfAsked(page);     // the game from above is on the board: the question may come first
    check(await until(async () => { const s = await state(page); return s.cup?.slot === 'u13-g11' && s.home.name === 'ESC River Rats Geretsried' && s.guest.name === 'EV Pfronten'; }), 'AC7: Teams wählen loads the game with the teams picked by hand');
    await ctx.close();
  }
  {
    const {ctx, page} = await open(browser, base, 1280, 800, {lang: 'en'}, '#cup/u13');
    await page.waitForSelector('.cup-row');
    check(await page.evaluate(() => document.querySelector('.cup-row[data-slot="u13-g12"] .cup-home .cup-name').textContent === 'No. 1 of the table'), 'AC7: the source text is in the panel language (English)');
    await ctx.close();
  }

  // ---- AC8: the reminder, the shootout key, the hint of the U11 ----
  {
    const {ctx, page} = await open(browser, base, 800, 480, {}, '#cup/u13');
    await page.waitForSelector('.cup-setting[data-division="u13"] .cup-seg');
    check(await page.evaluate(() => document.querySelector('.cup-setting[data-division="u13"] .cup-seg .selected').dataset.clock === 'stop' && document.querySelector('.cup-hint').textContent.includes('nächsten geladenen Spiel')), 'AC8: the class setting reads Stoppzeit and says it applies from the next loaded game');
    await page.click('.cup-setting[data-division="u13"] .cup-seg [data-clock="running"]');
    check(await until(async () => (await call(page, '/api/cup')).json.divisions[0].clock === 'running'), 'AC8: the switch sets Durchlaufend (POST /api/cup/clock)');
    await playing(page, 'u13-g12', 130, picks('u13'));
    await goto(page, '#game');
    await page.waitForSelector('.page-game');
    check((await state(page)).cup.effective_end === true, 'AC8: the final with running time has effective_end');
    check(await page.evaluate(() => !document.querySelector('.cup-reminder:not([hidden])')), 'AC8: no reminder with 2:10 left');
    await call(page, '/api/clock/stop', {});
    await call(page, '/api/clock', {display: fmt((await state(page)).clock.count_down ? 115 : 1200 - 115)});
    await call(page, '/api/clock/start', {});
    check(await until(() => page.evaluate(() => !!document.querySelector('.cup-reminder:not([hidden])'))), 'AC8: the reminder shows with 2:00 or less left, clock started');
    check(await page.evaluate(() => document.querySelector('.cup-reminder').textContent.includes('Letzte 2 Minuten: effektive Spielzeit, Uhr bei jedem Pfiff anhalten')), 'AC8: the text says: effective time, stop at every whistle');
    check((await state(page)).clock.running, 'AC8: the reminder does not stop the clock');
    const run = await page.evaluate(() => { const r = document.querySelector('.startstop').getBoundingClientRect(); return {bottom: r.bottom, h: r.height, win: innerHeight}; });
    check(run.bottom <= run.win - 2 && run.h >= 55, `AC8: with the reminder the clock key is whole inside the window at 800x480 (${JSON.stringify(run)})`);
    const under = await page.evaluate(() => { const r = document.querySelector('.cup-reminder').getBoundingClientRect(); return [...document.querySelectorAll('#view .page button')].filter(b => b.offsetParent).filter(b => { const x = b.getBoundingClientRect(); return x.width > 0 && x.top < r.bottom - 0.5 && x.bottom > r.top + 0.5; }).map(b => b.className + ' ' + Math.round(b.getBoundingClientRect().top) + '/' + Math.round(r.bottom)); });
    check(under.length === 0 && await page.evaluate(() => document.querySelector('.cup-reminder').getBoundingClientRect().bottom <= innerHeight), `AC8: the reminder is in the flow: no key of the page is under it (${under.join('; ')})`);
    for (const [team, number] of [['home', 7], ['home', 12], ['guest', 9], ['guest', 44]]) await call(page, '/api/penalty/add', {team, minutes: 2, number});
    await until(() => page.evaluate(() => document.querySelectorAll('.page-game .g-pen.on').length === 4));
    const pens = await page.evaluate(() => [...document.querySelectorAll('.page-game .g-pen.on')].map(e => { const r = e.getBoundingClientRect(), p = e.closest('.g-pens').getBoundingClientRect(), a = e.closest('.g-team').querySelector('.g-actions').getBoundingClientRect(); return {h: Math.round(r.height), room: Math.round(Math.min(p.bottom, a.top) - r.bottom), hit: e.contains(document.elementFromPoint(r.x + r.width / 2, r.bottom - 4)), cut: e.querySelector('.g-pen-time').getBoundingClientRect().bottom > r.bottom}; }));
    check(pens.length === 4 && pens.every(p => p.h >= 55 && p.room >= 0 && p.hit && !p.cut), `AC8: with the reminder both penalty rows of both teams are whole at 800x480 (${JSON.stringify(pens)})`);
    const keys8 = await page.evaluate(() => [...document.querySelectorAll('.page-game .g-score-btn, .page-game .g-penalty, .page-game .g-timeout, .page-game .g-gk')].map(e => { const r = e.getBoundingClientRect(); return {h: Math.round(r.height), ok: r.bottom <= innerHeight && e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))}; }));
    check(keys8.length === 10 && keys8.every(k => k.h >= 54 && k.ok), `AC8: and the keys for goals, penalties, time-out and goalie stay in reach (${JSON.stringify(keys8)})`);
    const over8 = await page.evaluate(() => { const ks = [...document.querySelectorAll('.page-game button')].filter(e => e.getClientRects().length && !e.closest('[hidden]')).map(e => [e.className, e.getBoundingClientRect()]); return ks.flatMap(([a, x], i) => ks.slice(i + 1).filter(([, y]) => Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 && Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1).map(([b]) => a + ' / ' + b)); });
    const wide8 = await page.evaluate(() => [...document.querySelectorAll('.page-game .g-score-row')].filter(e => e.scrollWidth > e.clientWidth).length);
    check(over8.length === 0 && wide8 === 0, `AC8: and no key lies on another or leaves its column (${over8.join('; ')}, ${wide8})`);
    await shot(page, 'cup-reminder-800x480');
    await page.setViewportSize({width: 390, height: 844});
    const rows = await page.evaluate(() => [...document.querySelectorAll('.g-team .g-pens')].map(e => Math.round(e.getBoundingClientRect().height)));
    check(rows.length === 2 && rows.every(x => x > 150), `AC8: on a phone the penalty rows stay under the reminder (${rows.join(', ')} px high)`);
    await shot(page, 'cup-reminder-390x844');
    for (const [w, h] of [[1280, 800], [1024, 768], [360, 640]]) {
      await page.setViewportSize({width: w, height: h});
      await new Promise(r => setTimeout(r, 300));
      const m = await page.evaluate(() => {
        const e = document.querySelector('.cup-reminder'), r = e.getBoundingClientRect(), k = document.querySelector('.startstop').getBoundingClientRect();
        const pens = [...document.querySelectorAll('.g-team .g-pens')].map(x => Math.round(x.getBoundingClientRect().height));
        const hit = [...document.querySelectorAll('#view .page button')].filter(b => b.offsetParent).some(b => { const x = b.getBoundingClientRect(); return x.width > 0 && x.top < r.bottom - 0.5 && x.bottom > r.top + 0.5; });
        return {whole: r.left >= -0.5 && r.right <= innerWidth + 0.5 && r.top >= 0 && r.bottom <= innerHeight && e.scrollWidth <= e.clientWidth + 1, hit, key: Math.round(k.height), pens, over: document.documentElement.scrollWidth > innerWidth + 0.5};
      });
      check(m.whole && !m.hit && m.key >= 55 && m.pens.every(x => x > 60) && !m.over, `AC12 ${w}x${h}: the reminder is whole, nothing is under it, the penalty rows stay (${JSON.stringify(m)})`);
      await shot(page, `cup-reminder-${w}x${h}`);
    }
    await page.setViewportSize({width: 800, height: 480});
    await page.click('.cup-dismiss');
    check(await until(() => page.evaluate(() => !document.querySelector('.cup-reminder:not([hidden])'))), 'AC8: the key hides the reminder for this game');
    await ctx.close();
  }
  {
    const {ctx, page} = await open(browser, base, 800, 480, {}, '#cup/u13');
    await setClock(page, 'u13', 'stop');
    await playing(page, 'u13-g12', 115, picks('u13'));
    await goto(page, '#game'); await page.waitForSelector('.page-game');
    const s = await state(page);
    await new Promise(r => setTimeout(r, 600));
    check(s.cup.effective_end === false && s.clock.period_length - s.clock.elapsed <= 120 && await page.evaluate(() => !document.querySelector('.cup-reminder:not([hidden])')), 'AC8: with Stoppzeit there is no reminder at 1:55 (effective_end is false)');
    await setClock(page, 'u13', 'running');
    await ctx.close();
  }
  {
    const {ctx, page} = await open(browser, base, 800, 480, {});
    await loadApi(page, 'u13-g11', picks('u13'));
    await call(page, '/api/pregame/begin', {}); await call(page, '/api/score', {team: 'home', delta: 1}); await call(page, '/api/score', {team: 'guest', delta: 1});
    await call(page, '/api/period/end', {});
    await goto(page, '#game');
    await page.waitForSelector('.cup-tie', {state: 'visible'});
    check(await page.evaluate(() => document.querySelector('.cup-tie').textContent === 'Unentschieden: Penaltyschießen' && document.querySelector('.cup-tie').classList.contains('btn-primary') && !document.querySelector('.cup-next').classList.contains('btn-primary') && document.querySelector('.cup-sheet-hint').hidden), 'AC8: tied at the end of a knockout game of U13: "Unentschieden: Penaltyschießen" is the primary key, no hint');
    await shot(page, 'cup-final-tie-800x480');
    check(await page.evaluate(() => { const r = document.querySelector('.cup-final').getBoundingClientRect(); return r.bottom <= innerHeight + 0.5 && [...document.querySelectorAll('.cup-final .btn')].every(b => b.getBoundingClientRect().height >= 54.5); }), 'AC8: the keys of the end strip are inside the window and at least 55 px high');
    const keys = await page.evaluate(() => ['.g-undo-end', '.g-end', '.g-ot', '.g-so-start'].map(q => { const e = document.querySelector('.page-game:not(.page-shootout) ' + q), r = e.getBoundingClientRect(); return r.height === 0 ? 'none' : r.height >= 43.5 && r.bottom <= innerHeight + 0.5 && e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)) ? 'ok' : 'cut'; }));
    check(keys.join() === 'ok,ok,none,none', `AC8: "Uhr korrigieren" and "Spiel beenden" are in reach at 800x480, no overtime and no second shootout key after a cup game (${keys})`);
    // leaving the tied knockout game without its shootout asks first; Abbrechen keeps it
    await goto(page, '#cup/u13');
    await page.click('.cup-row[data-slot="u13-g1"] .cup-row-main');
    await dialog(page).waitFor();
    check(await page.evaluate(() => document.querySelector('.dialog-text').textContent.includes('ESV Türkheim gegen EHC Klostersee steht 1:1 ohne Penaltyschießen')), `AC8: another game after a tied knockout game without its shootout asks first (${await page.evaluate(() => document.querySelector('.dialog-text')?.textContent)})`);
    await page.click('.dialog-small .dialog-actions .btn:not(.btn-danger)');
    await new Promise(r => setTimeout(r, 300));
    check((await state(page)).cup.slot === 'u13-g11' && (await state(page)).phase === 'final', 'AC8: Abbrechen keeps the tied game on the board');
    await goto(page, '#game');
    await page.waitForSelector('.cup-tie', {state: 'visible'});
    await page.click('.cup-tie');
    await dialog(page).waitFor();
    await page.click('.dialog-small .dialog-actions .btn-blue');
    check(await until(async () => (await state(page)).phase === 'shootout'), 'AC8: the key starts the shootout after the confirmation (the existing shootout page then shows)');
    check(await until(() => page.evaluate(() => !!document.querySelector('.page-shootout:not([hidden])'))), 'AC8: the shootout page is shown');
    await ctx.close();
  }
  {
    const {ctx, page} = await open(browser, base, 800, 480, {});
    const endGame = async slot => { await loadApi(page, slot); await call(page, '/api/pregame/begin', {}); await call(page, '/api/period/end', {}); await goto(page, '#game'); await page.waitForSelector('.cup-next', {state: 'visible'}); };
    await endGame('u11-g31');
    check(await page.evaluate(() => { const h = document.querySelector('.cup-sheet-hint'); return !h.hidden && h.textContent === 'Penaltyschießen bei Unentschieden: am Spielbericht erfassen' && document.querySelector('.cup-tie').hidden; }), 'AC8: U11 at the end of a knockout game: one hint line, no shootout key');
    await sure(page, '/api/reset');
    await endGame('u11-g1');
    check(await until(() => page.evaluate(() => document.querySelector('.cup-sheet-hint').hidden && document.querySelector('.cup-tie').hidden)), 'AC8: a U11 group game has neither hint nor key');
    await sure(page, '/api/reset');
    // "Neues Spiel" after a U11 slot stays time only: the panel says so
    await until(() => page.evaluate(() => document.querySelector('.cup-final')?.hidden !== false));      // the page has the new game
    check((await state(page)).time_only === true && await until(() => page.evaluate(() => { const e = document.querySelector('.cup-u11'); return !!e && !e.hidden && e.getClientRects().length > 0 && e.textContent.includes('Nur Zeit, kein Spielbericht'); })), 'AC4: after "Neues Spiel" from a U11 slot the game page still says "Nur Zeit, kein Spielbericht"');
    await sure(page, '/api/reset');
    await endGame('u13-g1');
    check(await page.evaluate(() => document.querySelector('.cup-sheet-hint').hidden && document.querySelector('.cup-tie').hidden), 'AC8: the hint is only for the U11 (a U13 group game has none)');
    await ctx.close();
  }

  // ---- AC8: "Spiel zurücksetzen" after "Spiel beenden" on a tied knockout game asks about the shootout (409 shootout_open) ----
  for (const lang of ['de', 'en']) {
    const {ctx, page} = await open(browser, base, 800, 480, {lang}, '#mode');
    await loadApi(page, 'u13-g11', picks('u13'));
    await call(page, '/api/pregame/begin', {}); await call(page, '/api/score', {team: 'home', delta: 1}); await call(page, '/api/score', {team: 'guest', delta: 1});
    await call(page, '/api/game/end', {});
    await page.waitForSelector('.page-mode');
    await page.locator('.card-actions .btn-danger', {hasText: lang === 'de' ? 'Spiel zurücksetzen' : 'Reset game'}).click();
    await page.click('.dialog-small .dialog-actions .btn-danger');                      // the panel's own question
    const asked = await until(() => page.evaluate(() => /Penaltyschießen|shootout/.test(document.querySelector('.dialog-small .dialog-text')?.textContent || '')));
    const text = await page.evaluate(() => document.querySelector('.dialog-small .dialog-text')?.textContent || '');
    check(asked && text.includes(lang === 'de' ? 'ohne Penaltyschießen' : 'without a shootout') && text.includes('1:1'), `AC8 ${lang}: after "Spiel beenden" on a tie, resetting asks about the shootout (${text})`);
    await shot(page, `cup-reset-tie-800x480-${lang}`);
    await page.click('.dialog-small .dialog-actions .btn:not(.btn-danger)');
    await new Promise(r => setTimeout(r, 400));
    const s = await state(page);
    check(s.phase === 'final' && s.cup?.slot === 'u13-g11' && s.home.score === 1 && s.guest.score === 1, `AC8 ${lang}: "Abbrechen" keeps the tied game (${s.phase})`);
    await ctx.close();
  }

  // ---- AC9: the pages fit, in German and English ----
  const fit = page => page.evaluate(() => {
    const vis = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
    const scope = [...document.querySelectorAll('#view .tile-cup .cup-tile-date, #view .cup-day, #view .cup-row-main, #view .cup-pick, #view .cup-back, #view .cup-seg .seg, #view .cup-fixed')].filter(vis);
    const clipped = scope.filter(e => e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1).map(e => e.className);
    const small = [...document.querySelectorAll('#view .tile-cup, #view .page-cup button')].filter(vis).filter(e => { const r = e.getBoundingClientRect(); return r.width < 44 || r.height < 44; }).map(e => e.className + ' ' + Math.round(e.getBoundingClientRect().width) + 'x' + Math.round(e.getBoundingClientRect().height));
    const rects = [...document.querySelectorAll('#view .tile-cup, #view .page-cup button, #view .page-cup .cup-name')].filter(vis);
    const outside = rects.filter(e => { const r = e.getBoundingClientRect(); return r.left < -0.5 || r.right > innerWidth + 0.5; }).map(e => e.className);
    const raw = (document.querySelector('#view').innerText.match(/\b(cup|common|game|start|tab)\.[a-zA-Z]+/g) || []);
    const page = document.querySelector('#view .page-cup');
    return {scope: scope.length, clipped, small, outside, raw, over: document.documentElement.scrollWidth > innerWidth + 0.5 || (page && page.scrollWidth > page.clientWidth + 1)};
  });
  for (const lang of ['de', 'en']) {
    for (const [w, h] of SIZES) {
      for (const [name, hash] of [['start', '#start'], ['cup', '#cup'], ['u13', '#cup/u13'], ['u11', '#cup/u11']]) {
        const {ctx, page, warnings, errors} = await open(browser, base, w, h, {lang}, hash);
        await page.waitForSelector(name === 'start' ? '.tile-cup' : name === 'cup' ? '.cup-day' : `.cup-row`);
        await new Promise(r => setTimeout(r, 400));
        const m = await fit(page);
        const tag = `${name} ${w}x${h} ${lang}`;
        check(m.scope > 0 && m.clipped.length === 0, `AC9 ${tag}: no clipped text in the keys (${m.scope} checked${m.clipped.length ? '; clipped: ' + m.clipped.join(', ') : ''})`);
        check(!m.over && m.outside.length === 0, `AC9 ${tag}: no horizontal overflow${m.outside.length ? ' (outside: ' + m.outside.join(', ') + ')' : ''}`);
        check(m.small.length === 0, `AC9 ${tag}: touch targets at least 44 px${m.small.length ? ' (' + m.small.join('; ') + ')' : ''}`);
        check(m.raw.length === 0 && warnings.length === 0 && errors.length === 0, `AC9 ${tag}: no raw text keys, no page errors (${m.raw.concat(warnings, errors).join('; ')})`);
        if (lang === 'de' && w !== 1280) await shot(page, `${name}-${w}x${h}`);
        await ctx.close();
      }
    }
  }
  // the tile: after Young Celtics at every size, its dates whole and readable on the logo, the focus ring seen above the picture
  for (const lang of ['de', 'en']) {
    for (const [w, h] of SIZES) {
      const {ctx, page} = await open(browser, base, w, h, {lang});
      await page.keyboard.press('Tab');
      await page.focus('.tile-cup');
      const m = await page.evaluate(() => {
        const e = document.querySelector('.tile-cup'), d = e.querySelector('.cup-tile-date'), r = e.getBoundingClientRect(), q = d.getBoundingClientRect(), css = getComputedStyle(e), ink = getComputedStyle(d);
        const lum = c => c.map(v => { const x = v / 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }).reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0);
        const [br, bg, bb, a] = ink.backgroundColor.match(/[\d.]+/g).map(Number), worst = [br, bg, bb].map(v => v * a + 255 * (1 - a));      // over the whitest spot of the logo
        const [x, y] = [lum(ink.color.match(/[\d.]+/g).slice(0, 3).map(Number)), lum(worst)].sort((p, n) => n - p);
        const young = e.previousElementSibling.getBoundingClientRect();
        return {contrast: Math.round((x + 0.05) / (y + 0.05) * 10) / 10, date: d.textContent, whole: q.left >= r.left && q.right <= r.right && q.top >= r.top && q.bottom <= r.bottom && d.scrollWidth <= d.clientWidth + 1,
          ring: `${css.outlineStyle} ${css.outlineWidth} ${css.outlineOffset}`, h: Math.round(r.height), young: Math.round(young.height), img: (i => Math.round(i.height))(e.querySelector('img').getBoundingClientRect())};
      });
      check(m.whole && m.contrast >= 4.5 && m.date === (lang === 'de' ? '28. und 29.12.' : '28 and 29 Dec'), `AC1 tile ${w}x${h} ${lang}: the dates are whole and readable also on white (${JSON.stringify(m)})`);
      check(/^(solid|auto) [2-9]/.test(m.ring) && !/ -/.test(m.ring), `AC1 tile ${w}x${h} ${lang}: the focus ring lies outside the picture (${m.ring})`);
      if (lang === 'de') await shot(page, `kachel-${w}x${h}`);
      await ctx.close();
    }
  }

  // ---- AC20: the Eisplan of the two days ----
  for (const lang of ['de', 'en']) {
    const de = lang === 'de', one = n => de ? `Spiel ${n}` : `game ${n}`;
    for (const [w, h] of SIZES) {
      for (const [d, now, n] of [[28, '2026-12-28T07:30:00+01:00', 20], [29, '2026-12-29T07:30:00+01:00', 23]]) {
        const {ctx, page, errors, warnings} = await open(browser, base, w, h, {lang, now}, '#eisplan');
        const tag = `AC20 ${d}.12. ${w}x${h} ${lang}`;
        check(await until(() => page.evaluate(x => document.querySelectorAll('.epl-pane .eis-slot').length === x, n)), `${tag}: the Eisplan page has the ${n} rows of the day, without a feed`);
        const m = await page.evaluate(() => {
          const rows = [...document.querySelectorAll('.epl-pane .eis-slot')], first = rows[0];
          return {time: first.querySelector('.eis-time b').textContent, title: first.querySelector('.eis-title').textContent, teams: [...first.querySelectorAll('.eis-teams')].map(e => e.textContent), note: document.querySelector('.epl-note').textContent,
            cut: rows.flatMap(r => [...r.querySelectorAll('.eis-title, .eis-teams, .btn, .epl-start-text')]).filter(e => e.getClientRects().length && e.scrollWidth > e.clientWidth + 1).map(e => e.textContent), out: rows.filter(r => r.getBoundingClientRect().right > innerWidth + 0.5).length,
            off: rows.filter(r => r.querySelector('.epl-start').disabled).length, last: rows.at(-1).querySelector('.eis-title').textContent, lastTeams: rows.at(-1).querySelector('.eis-teams').textContent};
        });
        check(d === 28 ? m.time === '08:00' && m.title === `U13, ${one(1)}` && m.teams.join() === 'ESV Türkheim - EV Pfronten' : m.time === '07:50' && m.title === (de ? 'U11, Spiele 1, 2, 3' : 'U11, games 1, 2, 3') && m.teams.join('|') === (de ? 'Feld 1: ESVT - EHCK|Feld 2: EVBW - ERCI|Feld 3: ESVK - EVP' : 'Field 1: ESVT - EHCK|Field 2: EVBW - ERCI|Field 3: ESVK - EVP'), `${tag}: start, class, number and teams; the U11 games that start together are one row (${m.time} ${m.title} ${m.teams})`);
        check(m.last === (d === 28 ? `U20, ${one(8)}, ` : `U15, ${one(11)}, `) + (de ? 'Finale' : 'Final') && m.lastTeams === (d === 28 ? (de ? '1. der Tabelle - 2. der Tabelle' : 'No. 1 of the table - No. 2 of the table') : (de ? 'Sieger Halbfinale 1 - Sieger Halbfinale 2' : 'Winner Semifinal 1 - Winner Semifinal 2')), `${tag}: the final says where its teams come from (${m.last}: ${m.lastTeams})`);
        check(m.note === '' && m.cut.length === 0 && m.out === 0 && m.off === 0 && errors.length === 0 && warnings.length === 0, `${tag}: whole, every game has its key, no note, no page errors (${JSON.stringify([m.note, m.cut, m.out, m.off, errors, warnings])})`);
        if (de && (w === 1280 || w === 390)) await shot(page, `eisplan-${d}-12-${w}x${h}`);
        await goto(page, '#start');
        check(await until(() => page.evaluate(() => document.querySelectorAll('.start-eisplan .eis-slot').length === 8)) && await page.evaluate(() => !document.querySelector('.start-eisplan .eis-none') && [...document.querySelectorAll('.start-eisplan .eis-slot')].every(r => r.querySelector('.eis-start') && r.scrollWidth <= r.clientWidth + 1)), `${tag}: the column of the Start page shows the next eight games, each with its key`);
        if (de && (w === 1280 || w === 390)) await shot(page, `start-${d}-12-${w}x${h}`);
        await ctx.close();
      }
    }
  }
  {
    // the evening before: tomorrow's games are in the column, also without a feed
    const o = await open(browser, base, 1280, 800, {now: '2026-12-27T20:00:00+01:00'});
    check(await until(() => o.page.evaluate(() => document.querySelector('.start-eisplan .eis-day')?.textContent === 'Morgen' && document.querySelectorAll('.start-eisplan .eis-slot').length === 8)), 'AC20: on 27 December the column shows the games of tomorrow');
    await o.ctx.close();
    // a tap is the load of the cup page, from the column and from the page; its questions come, and nothing of an ordinary entry happens
    const {ctx, page, errors} = await open(browser, base, 1280, 800, {now: '2026-12-28T07:30:00+01:00'});
    const posts = [];
    page.on('request', r => { if (r.method() === 'POST') posts.push(new URL(r.url()).pathname + (/offer\/check$/.test(r.url()) ? ':' + r.postDataJSON().trigger : '')); });
    const tap = async (where, name) => { await page.waitForSelector(where); posts.length = 0; await page.getByRole('button', {name: `Spiel starten: ${name}`, exact: true}).click(); };
    const loads = () => posts.filter(p => p === '/api/cup/load').length, others = () => posts.filter(p => /^\/api\/(preset|eisplan)|:(eisplan|mode)$/.test(p));
    await tap('.start-eisplan .eis-start', 'U13, Spiel 1');
    check(await until(async () => (await state(page)).cup?.slot === 'u13-g1' && page.url().endsWith('#game')), 'AC20: a tap in the column loads the game of the cup and opens the game page');
    let s = await state(page);
    check(s.preset === 'CUP_1X20_RUN' && s.home.name === 'ESV Türkheim' && !s.pregame.auto && loads() === 1 && others().length === 0, `AC20: its own mode and teams, no warm-up by itself, no other way to the board (${posts})`);
    await call(page, '/api/pregame/begin', {}); await call(page, '/api/score', {team: 'home', delta: 1}); await call(page, '/api/clock/start', {});
    await goto(page, '#eisplan');
    await tap('.epl-pane .epl-start', 'U13, Spiel 2');
    await dialog(page).waitFor();
    check(await page.evaluate(() => document.querySelector('.dialog-text').textContent.includes('Auf der Tafel steht schon ein Spiel: ESV Türkheim 1:0 EV Pfronten')), 'AC20: on the Eisplan page a running game is asked about, as on the cup page');
    await page.click('.dialog-small .dialog-actions .btn:not(.btn-danger)');
    await new Promise(r => setTimeout(r, 300));
    s = await state(page);
    check(s.cup.slot === 'u13-g1' && s.home.score === 1 && s.clock.running && page.url().endsWith('#eisplan'), 'AC20: Abbrechen changes nothing');
    await tap('.epl-pane .epl-start', 'U13, Spiel 12, Finale');
    await page.waitForSelector('.cup-pick-dialog');
    check(others().length === 0, 'AC20: a final without teams opens the team picker');
    await page.keyboard.press('Escape');
    await until(() => page.evaluate(() => !document.querySelector('.dialog')));
    // the results are read while the Eisplan of the day is open; the final then names its teams
    await page.route(u => new URL(u).pathname === '/api/eisplan', async r => {
      const res = await r.fetch(), v = await res.json();
      const f = v.entries.find(e => e.cup?.slot === 'u13-g12');
      if (f && net_.refreshSeen > seen0) f.cup.games[0].home.team = {id: 'u13-1', name: 'ESV Türkheim', short: 'ESVT', logo: null};
      await r.fulfill({response: res, json: v});
    });
    const seen0 = net_.refreshSeen;
    await goto(page, '#start'); await page.waitForSelector('.page-start'); await goto(page, '#eisplan');
    check(await until(() => page.evaluate(() => [...document.querySelectorAll('.epl-pane .eis-slot')].some(r => r.textContent.includes('U13, Spiel 12, Finale') && r.textContent.includes('ESV Türkheim - 2. der Tabelle')))), 'AC20: the Eisplan reads the results on a day of the cup and names the teams of the final once they are known');
    check(errors.length === 0, `AC20: no page errors (${errors.join('; ')})`);
    await call(page, '/api/game/abort', {});
    await ctx.close();
  }

  // the dialogs fit too: the picker and the question
  for (const lang of ['de', 'en']) {
    for (const [w, h] of SIZES) {
      const {ctx, page} = await open(browser, base, w, h, {lang}, '#cup/u13');
      await page.waitForSelector('.cup-row');
      await page.click('.cup-row[data-slot="u13-g12"] .cup-pick');
      await dialog(page).waitFor();
      await new Promise(r => setTimeout(r, 300));
      const m = await page.evaluate(() => {
        const d = document.querySelector('.cup-pick-dialog').getBoundingClientRect();
        const keys = [...document.querySelectorAll('.cup-pick-dialog button')];
        const clipped = keys.filter(e => e.scrollWidth > e.clientWidth + 1).length;
        const small = keys.filter(e => { const r = e.getBoundingClientRect(); return r.height < 44 || r.width < 44; }).length;
        return {inside: d.left >= -0.5 && d.right <= innerWidth + 0.5 && d.bottom <= innerHeight + 0.5, clipped, small, over: document.querySelector('.cup-pick-dialog .dialog-body').scrollWidth > document.querySelector('.cup-pick-dialog .dialog-body').clientWidth + 1};
      });
      check(m.inside && m.clipped === 0 && m.small === 0 && !m.over, `AC9 picker ${w}x${h} ${lang}: inside the window, keys whole and at least 44 px (${JSON.stringify(m)})`);
      await ctx.close();
    }
  }

  // ---- the strips together (AC8, AC17, AC21, AC22): every combination at every size, in both languages ----
  // The server's own state of five stages (before and during a U13 and a U11 game, the end of a U13 game); the flags of the strips
  // (the console's question, the red strip, the last 2 minutes, the archive's error, the shootout key, the U11's hint) are put into
  // it, and the page gets it from setState with the live socket held. Every key is whole in the window, on none lies another and no
  // strip covers it (on a phone, whose page scrolls, START, the horn, the clock and the strips' keys), the keys of the strips are
  // 44 px high, the question and the reminder keep words, and with several strips START, the horn, the score keys and the clock are as
  // large as under the smallest single strip.
  {
    const CALL = {id: 'c'.repeat(22), division: 'u13', division_name: 'U13', slot: 'u13-g3', nos: [3], games: [], pick: {}, time_only: false,
      teams: {home: {name: 'ESV Türkheim'}, away: {name: 'EV Pfronten'}}};
    const FLAGS = {pre_u13: ['call', 'err'], run_u13: ['call', 'warn', 'rem', 'err'], final_u13: ['call', 'err', 'tie', 'sheet'],
      pre_u11: ['call', 'err'], run_u11: ['call', 'rem', 'err']};
    const combos = list => list.reduce((all, f) => all.concat(all.map(c => [...c, f])), [[]]);
    const variant = (base, on) => {
      const st = structuredClone(base), c = st.cup;
      if (on.includes('call')) st.cup_call = CALL; else delete st.cup_call;
      st.cup_archive = {...(st.cup_archive || {}), error: on.includes('err') ? 'write' : null};
      if (c.link) c.link = {...c.link, warn: on.includes('warn')};
      if (on.includes('rem')) { c.effective_end = true; st.clock.elapsed = st.clock.period_length - 100; st.clock.running = false; }
      if (on.includes('tie')) { st.tied = true; st.final_reason = 'period_end'; c.shootout = 'panel'; } else if (on.includes('sheet')) c.shootout = 'sheet';
      return st;
    };
    const measure = () => {
      const W = innerWidth, H = innerHeight, phone = W <= 600, vis = e => e && e.getClientRects().length && !e.closest('[hidden]') && getComputedStyle(e).visibility !== 'hidden';
      const R = e => { const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; };
      const name = e => String(e.className || e.tagName).split(' ').slice(0, 2).join('.') + '[' + (e.textContent || '').trim().slice(0, 18) + ']';
      const pre = !!document.querySelector('.page-pregame:not([hidden])');
      const MAIN = pre ? '.pg-begin, .cup-strips button' : '.page-game .startstop, .page-game .g-horn, .page-game .tk-clock, .cup-strips button';
      const ALL = pre ? '.pg-begin, .pg-team, .pg-seg, .ho-btn, .cup-strips button' : '#view button, #view .tk-clock';
      const keys = [...document.querySelectorAll(phone ? MAIN : ALL)].filter(vis).filter(e => !e.closest('.g-pens') && R(e).w >= 1);
      const bad = [];
      for (const e of keys) {
        const r = R(e);
        if (r.l < -0.5 || r.t < -0.5 || r.r > W + 0.5 || r.b > H + 0.5) { bad.push('out ' + name(e) + ' ' + [r.l, r.t, r.r, r.b].map(Math.round)); continue; }
        for (const y of [r.t + 3, r.t + r.h / 2, r.b - 3]) {
          const hit = document.elementFromPoint(r.l + r.w / 2, y);
          if (!hit || !(e.contains(hit) || hit.contains(e) || (e.classList.contains('tk-clock') && hit.closest('.tk-clock-card')))) { bad.push('covered ' + name(e) + ' by ' + (hit ? name(hit) : 'null')); break; }
        }
        if (e.closest('.cup-strips') && r.h < 43.5) bad.push('low ' + name(e) + ' ' + Math.round(r.h));
        if (e.tagName === 'BUTTON' && e.scrollWidth > e.clientWidth + 1) bad.push('cut ' + name(e));
      }
      const bs = keys.filter(e => e.tagName === 'BUTTON').map(e => [e, R(e)]);
      bs.forEach(([a, x], i) => bs.slice(i + 1).forEach(([b, y]) => { if (!a.contains(b) && !b.contains(a) && Math.min(x.r, y.r) - Math.max(x.l, y.l) > 1 && Math.min(x.b, y.b) - Math.max(x.t, y.t) > 1) bad.push('overlap ' + name(a) + ' / ' + name(b)); }));
      const strips = document.querySelector('.cup-strips');
      if (strips?.isConnected && (R(strips).r > W + 0.5 || strips.scrollWidth > strips.clientWidth + 1)) bad.push('strips wider than the window');
      for (const t of document.querySelectorAll('.cup-strips .cup-call-words, .cup-strips .cup-reminder-text, .cup-strips > .cup-arch-error')) if (vis(t) && R(t).w < 80) bad.push('narrow text ' + name(t) + ' ' + Math.round(R(t).w));
      if (pre) { const mid = document.querySelector('.page-pregame .pg-mid'); for (const g of document.querySelectorAll('.page-pregame .pg-seg, .page-pregame .pg-team')) if (vis(g) && R(g).b > R(mid).b + 0.5 && R(g).t < R(mid).b) bad.push('clipped ' + name(g)); }
      else if (!phone) for (const g of document.querySelectorAll('.page-game .g-pens')) if (vis(g) && (R(g).h < 55 || R(g).b > H)) bad.push('penalty rows ' + Math.round(R(g).h) + ' px');
      const sz = q => { const e = [...document.querySelectorAll(q)].find(vis); return e ? Math.round(R(e).h) : null; };
      const font = q => { const e = [...document.querySelectorAll(q)].find(vis); return e ? Math.round(parseFloat(getComputedStyle(e).fontSize)) : null; };
      return {bad, start: sz('.page-game .startstop'), horn: sz('.page-game .g-horn'), score: sz('.g-score-btn'), clock: font('.page-game .tk-clock')};
    };
    const stage = async (page, name) => {
      if (name === 'pre_u13') { await sure(page, '/api/reset'); await loadApi(page, 'u13-g1'); }
      else if (name === 'pre_u11') { await sure(page, '/api/reset'); await loadApi(page, 'u11-g1'); }
      else if (name === 'run_u13' || name === 'run_u11') {
        await call(page, '/api/pregame/begin', {});
        await call(page, '/api/clock', {display: '00:10'}); await call(page, '/api/clock/start', {}); await call(page, '/api/clock/stop', {});
      } else if (name === 'final_u13') await call(page, '/api/period/end', {});
      return fetch(base + '/api/state').then(r => r.json());
    };
    for (const lang of ['de', 'en']) {
      const {ctx, page} = await open(browser, base, 800, 480, {lang}, '#game');
      let given = null;
      await page.routeWebSocket(/\/ws$/, () => {});       // the page shows the states given here, nothing else
      await page.route(u => new URL(u).pathname === '/api/state', r => given ? r.fulfill({json: given}) : r.continue());
      await page.evaluate(() => localStorage.setItem('su.eis-offer-dismissed', '1'));      // the Eismeister offer of a phone is not a strip
      for (const [name, flags] of Object.entries(FLAGS)) {
        given = null;
        const base_ = await stage(page, name);
        if (!base_.cup) { check(false, `strips ${lang} ${name}: a cup game on the board (${JSON.stringify(base_.cup)})`); continue; }
        given = variant(base_, []);
        await page.reload(); await page.waitForSelector('#view .page:not([hidden])'); await new Promise(r => setTimeout(r, 500));
        const bad = [], seen = {};
        let views = 0;
        for (const on of combos(flags).sort((a, b) => a.length - b.length)) {
          given = variant(base_, on);
          await page.evaluate(async st => (await import(document.querySelector('script[type=module]').src.replace(/app\.js$/, 'core.js'))).setState(st), given);
          for (const [w, h] of SIZES) {
            await page.setViewportSize({width: w, height: h}); await new Promise(r => setTimeout(r, 120));
            const m = await page.evaluate(measure);
            views += 1;
            const tag = `${w}x${h} [${on.join('+') || '-'}]`;
            if (on.length === 1) (seen[`${w}x${h}`] ||= []).push(m);
            const ones = seen[`${w}x${h}`] || [];
            const small = on.length > 1 ? ['start', 'horn', 'score', 'clock'].filter(k => m[k] && ones.length && ones.every(o => o[k]) && m[k] < Math.min(...ones.map(o => o[k])) - 1) : [];
            for (const b of [...m.bad, ...small.map(k => `${k} smaller than under one strip (${m[k]})`)]) bad.push(`${tag}: ${b}`);
            if (on.length === flags.length && (w === 800 || w === 360)) await shot(page, `cup-strips-${name}-${w}x${h}-${lang}`);
          }
        }
        check(bad.length === 0, `strips ${lang} ${name}: ${views} views (${combos(flags).length} combinations of ${flags.join(', ')} at 5 sizes): every key whole in the window and free, the strips' keys 44 px, words in the question and the reminder, nothing smaller than under one strip (${bad.slice(0, 6).join('; ')})`);
      }
      await ctx.close();
    }
    await fetch(base + '/api/reset', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
  }

  // ---- AC17: the HockeyOnline key of the pregame says whether the scoresheet is connected (status text and dot), 800x480 ----
  {
    const {ctx, page} = await open(browser, base, 800, 480, {}, '#game');
    let given = null;
    await page.routeWebSocket(/\/ws$/, () => {});         // the page shows the states given here, nothing else
    await page.route(u => new URL(u).pathname === '/api/state', r => given ? r.fulfill({json: given}) : r.continue());
    await sure(page, '/api/reset'); await loadApi(page, 'u13-g1');
    const base_ = await state(page);
    await page.reload(); await page.waitForSelector('.page-pregame:not([hidden]) .ho-btn');
    const CASES = [['connected', null, 'Spielbericht verbunden', 'ok'], ['code', null, 'Spielbericht verbunden', 'ok'],
      ['offered', null, 'Verbindet mit dem Spielbericht', 'warn'], ['connecting', 'offline', 'Verbindet mit dem Spielbericht (kein Netz)', 'warn']];
    for (const [phase, note, text, dot] of CASES) {
      given = structuredClone(base_);
      given.ho = {...(given.ho || {}), linked: false};
      given.cup = {...given.cup, link: {fixture: given.cup.fixture_id ?? 'u13-g1', phase, note, warn: false}};
      await page.evaluate(async st => (await import(document.querySelector('script[type=module]').src.replace(/app\.js$/, 'core.js'))).setState(st), given);
      const ok = await until(() => page.evaluate(([x, d]) => { const b = [...document.querySelectorAll('.page-pregame .ho-btn')].find(e => e.getClientRects().length);
        return !!b && b.querySelector('.ho-text').textContent === x && b.querySelector('.ho-dot').classList.contains(d); }, [text, dot]));
      const seen = await page.evaluate(() => { const b = document.querySelector('.page-pregame .ho-btn'); return b && [b.querySelector('.ho-text').textContent, b.querySelector('.ho-dot').className]; });
      check(ok, `AC17: link ${phase}${note ? ' (' + note + ')' : ''} shows "${text}" with a ${dot} dot at 800x480 (${JSON.stringify(seen)})`);
    }
    await ctx.close();
  }

  // ---- AC10: without the cup pages nothing changes ----
  {
    const before = net_.refreshSeen;
    const {ctx, page} = await open(browser, base, 1280, 800, {show: false});
    for (const hash of ['#start', '#game', '#sound', '#eisplan', '#more', '#admin/system']) { await goto(page, hash); await new Promise(r => setTimeout(r, 500)); }
    await goto(page, '#start'); await page.waitForSelector('.page-start');
    check(net_.refreshSeen === before, `AC10: no /api/cup/refresh request while no cup page is open, on any other day than the two of the cup (${net_.refreshSeen - before})`);
    check(await page.evaluate(() => !document.querySelector('.tile-cup') && ![...document.querySelectorAll('.cup-reminder, .cup-final')].some(e => !e.hidden)), 'AC10: no tile and no visible cup element');
    await sure(page, '/api/preset', {key: 'FRIENDLY'}); await call(page, '/api/pregame/begin', {}); await call(page, '/api/period/end', {});
    await goto(page, '#game'); await new Promise(r => setTimeout(r, 600));
    check(await page.evaluate(() => [...document.querySelectorAll('.cup-reminder, .cup-final')].every(e => e.hidden)), 'AC10: the end of an ordinary game shows nothing of the cup');
    check((await state(page)).cup === undefined, 'AC10: the game state has no cup entry');
    await ctx.close();
    const o = await open(browser, base, 1280, 800, {}, '#cup');
    await o.page.waitForSelector('.cup-day');
    check(net_.refreshSeen > before, 'AC10: a cup page does ask for the refresh (the check would otherwise prove nothing)');
    const seen = net_.refreshSeen;
    await goto(o.page, '#start'); await o.page.waitForSelector('.page-start');
    await new Promise(r => setTimeout(r, 800));
    check(net_.refreshSeen === seen, 'AC10: and stops asking when the page is left');
    await o.ctx.close();
  }
  // nothing reached the network: every refresh was answered by the route, so the server never read the public files
  const v = await rawView(base);
  check(net_.refreshSeen === net_.refreshRouted && v.feed.checked_at === null && v.feed.failed === null, `no request reached the network: ${net_.refreshSeen} refresh requests, all answered by the route; the server's feed was never asked (${JSON.stringify(v.feed)})`);
}

async function main() {
  let base = opt('--url'), srv = null, data = null, start = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-cup394-data-'));
    base = `http://127.0.0.1:${port}`;
    start = () => { srv = spawn(process.env.PYTHON || 'python', ['-c', SERVER, String(port), data], {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'ignore']}); };
    start();
  }
  const stop = () => new Promise(r => {
    const one = srv, late = setTimeout(() => one.kill('SIGKILL'), 10000);
    one.once('exit', () => { clearTimeout(late); r(); });
    one.kill('SIGTERM');
  });
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser, base, start && (async () => { await stop(); start(); await waitUp(base); }));
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      await stop();
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
