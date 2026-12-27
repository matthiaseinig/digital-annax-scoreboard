// Issue #550 (Celtics Cup, the U11 on 29 Dec): the Spiel page of a U11 slot with its fields, at 800x480 (the Pi panel) and 390x844
// (a phone). AC1 the field rows with both teams, a -/+ per side and the score, only the fields of the slot; AC3 no penalties, no
// timeout or goalie key, no "Ergebnisse" key; AC5 the period length under the running time of every cup game; AC6 a tap whose answer
// was lost goes once more with the same request id. The server side (AC2, AC4, AC6, the board) is tests/test_u11_fields_550.py.
//   node tests/u11_fields_550_check.mjs [--shots DIR]
// Real headless browser against the real app of tests/cup_results_476_serve.py on a private port: the second day of the cup, the
// public plan in process. NOTHING REACHES THE NETWORK. Exit code 1 on a failure. Needs playwright (NODE_PATH) and the venv's python
// (PYTHON).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import readline from 'node:readline';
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
const until = async (fn, ms = 6000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

let srv, lines, waiting = [], srvExit = null;
function startServer(port, data) {
  srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests', 'cup_results_476_serve.py'), String(port), data], {cwd: ROOT, stdio: ['pipe', 'pipe', 'inherit']});
  lines = readline.createInterface({input: srv.stdout});
  lines.on('line', l => { const w = waiting.shift(); if (w) w(l); });
  srv.once('exit', code => { srvExit = code ?? 'signal'; for (const w of waiting.splice(0)) w(`EXIT ${srvExit}`); });
  return new Promise(r => waiting.push(r));          // "READY"
}

const ho = cmd => new Promise((r, no) => {
  if (srvExit !== null) { no(new Error(`the server ended (${srvExit})`)); return; }
  waiting.push(l => (l.startsWith('EXIT ') ? no(new Error(`the server ended (${l})`)) : r(l)));
  srv.stdin.write(cmd + '\n');
});

async function open(browser, base, w, h, hash) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.clock.setFixedTime('2026-12-29T07:55:00+01:00');
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'warning' && /i18n: missing key (?!tab\.clock$)/.test(m.text())) errors.push(m.text()); });
  await page.goto(`${base}/panel${hash}`);
  await page.waitForSelector('#view .page:not([hidden])');
  return {ctx, page, errors};
}
const call = (page, p, body) => page.evaluate(([u, b]) => fetch(u, b === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)})
  .then(async r => ({status: r.status, json: await r.json().catch(() => null)})), [p, body]);
const state = async page => (await call(page, '/api/state')).json;
async function sure(page, p, body = {}) {
  const said = [];
  for (;;) {
    const r = await call(page, p, said.length ? {...body, confirm: said.join(',')} : body);
    if (r.status !== 409 || !r.json?.detail?.confirm || said.length > 2) return r;
    said.push(r.json.detail.confirm);
  }
}
const shot = async (page, name) => {
  if (!SHOTS) return null;
  fs.mkdirSync(SHOTS, {recursive: true});
  await until(() => page.evaluate(() => [...document.images].every(i => i.complete)), 3000);
  const file = path.join(SHOTS, name + '.png');
  await page.screenshot({path: file});
  console.log('shot:', file);
  return file;
};
const visible = (page, sel) => page.evaluate(q => [...document.querySelectorAll(q)].some(e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden'), sel);
/** The field rows as shown: field, the two short names, the two scores, whether each has its four keys and two crests, all inside. */
const rows = page => page.evaluate(() => [...document.querySelectorAll('.u11-field')].filter(e => e.getClientRects().length).map(e => {
  const r = e.getBoundingClientRect();
  const keys = [...e.querySelectorAll('.u11-step')].filter(b => b.getClientRects().length);
  return {game: e.dataset.game, field: e.querySelector('.u11-rink').textContent, names: [...e.querySelectorAll('.u11-name')].map(x => x.textContent),
    scores: [...e.querySelectorAll('.u11-n')].map(x => x.textContent), keys: keys.length, crests: e.querySelectorAll('.cup-crest').length,
    keysBig: keys.every(b => b.getBoundingClientRect().height >= 44 && b.getBoundingClientRect().width >= 44),
    apart: keys.every((b, i) => keys.every((c, j) => { if (i >= j) return true; const x = b.getBoundingClientRect(), y = c.getBoundingClientRect();
      return x.right <= y.left + 0.5 || y.right <= x.left + 0.5 || x.bottom <= y.top + 0.5 || y.bottom <= x.top + 0.5; })
      && b.getBoundingClientRect().left >= r.left - 0.5 && b.getBoundingClientRect().right <= r.right + 0.5),
    inside: r.top >= -0.5 && r.left >= -0.5 && r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5};
}));

async function load(page, slot) {
  const r = await sure(page, '/api/cup/load', {slot});
  check(r.status === 200, `the slot ${slot} is loaded (${r.status})`);
  await call(page, '/api/pregame/begin', {});
  await call(page, '/api/clock/start', {});
  await page.evaluate(() => { location.hash = '#game'; });
  await page.waitForSelector('.page-game:not([hidden])');
}

async function run(browser, base) {
  const {ctx, page, errors} = await open(browser, base, 800, 480, '#start');
  const plan = (await call(page, '/api/cup')).json.divisions.find(d => d.id === 'u11').slots;
  const full = plan[0], single = plan.find(s => s.start === '11:27');
  check(full.games.length === 3 && single?.games.length === 1, `the plan has a slot of three games and one of one at 11:27 (${single?.id})`);

  // ---- AC1: three fields ----
  await load(page, full.id);
  check(await until(async () => (await rows(page)).length === 3), 'AC1: the U11 game page shows three field rows');
  let got = await rows(page);
  const short = (g, s) => g[s].team.short;
  check(JSON.stringify(got.map(r => r.field)) === JSON.stringify(['Feld 1', 'Feld 2', 'Feld 3']), `AC1: the rows are Feld 1, Feld 2 and Feld 3 (${got.map(r => r.field)})`);
  check(got.every((r, i) => r.names[0] === short(full.games[i], 'home') && r.names[1] === short(full.games[i], 'away')), `AC1: each row has both teams by their short name (${got.map(r => r.names.join(':'))})`);
  check(got.every(r => r.crests === 2 && r.keys === 4 && r.keysBig && r.apart && r.inside), `AC1: each row has two logos, a -/+ per side, keys of at least 44 px apart from each other, all inside the window (${JSON.stringify(got.map(r => [r.crests, r.keys, r.keysBig, r.apart, r.inside]))})`);
  check(got.every(r => r.scores.join(':') === '0:0'), 'AC1: each row starts at 0:0');
  const sent = [];
  page.on('request', r => { if (r.method() === 'POST' && /\/api\/cup\/fields\//.test(r.url())) sent.push({url: new URL(r.url()).pathname, body: r.postDataJSON()}); });
  const plus = (i, side) => page.click(`.u11-field:nth-child(${i}) .u11-${side} .u11-plus`);
  await plus(2, 'away'); await page.waitForTimeout(150);
  await plus(2, 'away'); await page.waitForTimeout(150);
  await plus(1, 'home'); await page.waitForTimeout(150);
  check(await until(async () => (await rows(page)).map(r => r.scores.join(':')).join(' ') === '1:0 0:2 0:0'), `AC1: a tap on + counts on its field and side (${(await rows(page)).map(r => r.scores.join(':'))})`);
  await page.click('.u11-field:nth-child(2) .u11-away .u11-minus');
  check(await until(async () => (await rows(page))[1].scores.join(':') === '0:1'), 'AC1: a tap on - takes one back');
  check(await page.evaluate(() => document.querySelector('.u11-field:nth-child(3) .u11-home .u11-minus').disabled), 'AC1: - is off at 0');
  const ids = sent.map(x => x.body.request_id);
  check(sent.length >= 4 && sent.every(x => /^\/api\/cup\/fields\/[123]\/score$/.test(x.url) && x.body.game && /^[A-Za-z0-9_-]{8,64}$/.test(x.body.request_id)) && new Set(ids).size === ids.length,
    `AC6: each tap is one call per field and side with a request id of its own (${JSON.stringify(sent.map(x => [x.url, x.body.side, x.body.delta]))})`);
  // the score of the scorer phones at HockeyOnline (owner rule, 9.15 cup-live) replaces the panel's, and the row says "HO"
  await ho(`LIVE ${full.games[2].id} 2 1 4`);
  check(await until(async () => (await rows(page))[2].scores.join(':') === '2:1' && await page.evaluate(() => document.querySelector('.u11-field:nth-child(3)').dataset.source === 'ho')),
    'AC6: a score from HockeyOnline replaces the panel\'s on its row, marked HO');
  await ho(`LIVE ${full.games[2].id} 0 0 3`);
  await page.waitForTimeout(400);
  check((await rows(page))[2].scores.join(':') === '2:1', 'AC6: an older rev from HockeyOnline changes nothing');
  await page.click('.u11-field:nth-child(3) .u11-away .u11-minus');
  check(await until(async () => (await rows(page))[2].scores.join(':') === '2:0' && await page.evaluate(() => document.querySelector('.u11-field:nth-child(3)').dataset.source === 'panel')),
    'AC6: the panel goes on from it, marked as the panel\'s');
  await page.click('.u11-field:nth-child(3) .u11-away .u11-plus');
  const s = await state(page);
  check(await until(async () => JSON.stringify((await state(page)).cup.results.map(r => [r.home, r.away])) === '[[1,0],[0,1],[2,1]]') && s.home.score === 0 && s.guest.score === 0, 'AC2: the scores are per cup game (state.cup.results), none on the board');

  // ---- AC6: an answer lost on the way (the clock counted the tap, the panel never heard it): the same tap goes once more with the
  // same request id, it counts once and no error shows; when that one fails too, the error shows and nothing more is counted ----
  const FIELD_SCORE = '**/api/cup/fields/*/score';
  const toastText = () => page.evaluate(() => { const e = document.querySelector('#toast'); return e && !e.hidden ? e.textContent : ''; });
  const results = async () => JSON.stringify((await state(page)).cup.results.map(r => [r.home, r.away]));
  const routed = [];
  await page.route(FIELD_SCORE, async route => {
    routed.push(route.request().postDataJSON());
    if (routed.length === 1) { await route.fetch(); await route.abort('failed'); } else await route.continue();
  });
  await plus(1, 'away');
  check(await until(async () => routed.length === 2 && (await rows(page))[0].scores.join(':') === '1:1'), `AC6: after a lost answer the tap goes once more (${routed.length} calls)`);
  await page.waitForTimeout(600);
  check(routed.length === 2 && routed[0].request_id === routed[1].request_id && routed[0].side === 'away' && routed[1].delta === 1,
    `AC6: the second call carries the same request id (${JSON.stringify(routed.map(b => b.request_id))})`);
  check(await results() === '[[1,1],[0,1],[2,1]]' && (await toastText()) === '', `AC6: the tap counts once and no error shows (${await results()}, "${await toastText()}")`);
  await page.unroute(FIELD_SCORE);
  routed.length = 0;
  await page.route(FIELD_SCORE, route => { routed.push(route.request().postDataJSON()); return route.abort('failed'); });
  await plus(2, 'home');
  check(await until(async () => (await toastText()) === 'Keine Verbindung zur StadionUhr.'), `AC6: when the second call fails too, the error shows ("${await toastText()}")`);
  check(routed.length === 2 && routed[0].request_id === routed[1].request_id && await results() === '[[1,1],[0,1],[2,1]]',
    `AC6: two calls with one request id, nothing counted (${routed.length}, ${await results()})`);
  await page.unroute(FIELD_SCORE);

  // ---- AC3: no penalties, no timeout or goalie key, no "Ergebnisse" ----
  for (const [sel, what] of [['.page-game .g-pen', 'penalty rows'], ['.page-game .g-penalty', 'penalty key'], ['.page-game .g-timeout', 'timeout key'],
    ['.page-game .g-gk', 'goalie key'], ['.page-game .g-all-pens', '"Alle Strafen"'], ['.cup-res-key', '"Ergebnisse"'], ['.page-game .g-score-btn', 'the -/+ of home and guest']]) {
    check(!(await visible(page, sel)), `AC3: no ${what} on the U11 game page`);
  }
  // ---- AC5: the length under the running time ----
  const sub = () => page.evaluate(() => document.querySelector('.page-game .tk-sub')?.textContent || '');
  check(await until(async () => (await sub()) === 'Spielzeit 16:00'), `AC5: "Spielzeit 16:00" under the running time of a U11 group game ("${await sub()}")`);
  const start = await page.evaluate(() => { const r = document.querySelector('.page-game .startstop').getBoundingClientRect(); return [r.top, r.bottom, innerHeight]; });
  check(start[1] <= start[2] + 0.5 && start[1] - start[0] >= 60, `800x480: START is whole (${start.map(Math.round)})`);
  const shot3 = await shot(page, 'u11-game-3-fields-800x480');

  // ---- a phone: the rows stay whole ----
  await page.setViewportSize({width: 390, height: 844});
  await page.waitForTimeout(400);
  got = await rows(page);
  const sideways = await page.evaluate(() => document.querySelector('.page-game').scrollWidth > document.querySelector('.page-game').clientWidth + 1);
  check(got.length === 3 && got.every(r => r.keys === 4 && r.keysBig && r.apart) && !sideways, `390x844: the three rows with their keys apart, nothing runs out sideways (${JSON.stringify(got.map(r => [r.keys, r.keysBig, r.apart]))})`);
  await shot(page, 'u11-game-3-fields-390x844');
  await page.setViewportSize({width: 800, height: 480});

  // ---- the end of the slot: the rows stay, no tie and no overtime of the board's 0:0, "Nächstes Spiel" ----
  await call(page, '/api/clock', {display: '15:59'});
  check(await until(async () => (await state(page)).phase === 'final', 8000), 'the slot ends when its time runs out');
  check(await until(() => visible(page, '.cup-next')), 'the end shows "Nächstes Spiel"');
  check((await rows(page)).length === 3 && !(await visible(page, '.g-tied')) && !(await visible(page, '.g-ot')) && !(await visible(page, '.g-post-score')),
    'after the end the field rows stay; no "Unentschieden", no overtime and no 0:0 of the board');
  await shot(page, 'u11-game-3-fields-end-800x480');

  // ---- AC1: the slot of 11:27, one game ----
  await load(page, single.id);
  check(await until(async () => { const r = await rows(page); return r.length === 1 && r[0].game === single.games[0].id; }), 'AC1: the slot of 11:27 shows only its field');
  got = await rows(page);
  check(got[0]?.field === 'Feld 1' && got[0].keys === 4 && got[0].inside, `AC1: its row is Feld 1 with both teams and keys (${JSON.stringify(got[0])})`);
  const shot1 = await shot(page, 'u11-game-1-field-800x480');

  // ---- AC5: a U15 game too, with its home and guest ----
  await call(page, '/api/game/abort', {});
  const u15 = (await call(page, '/api/cup')).json.divisions.find(d => d.id === 'u15').slots[0];
  await load(page, u15.id);
  check(await until(async () => (await sub()) === 'Spielzeit 20:00'), `AC5: "Spielzeit 20:00" under the running time of a U15 game ("${await sub()}")`);
  check(await visible(page, '.page-game .g-home .g-penalty') && (await rows(page)).length === 0, 'a U15 game keeps home and guest with their keys, no field rows');
  await shot(page, 'u15-game-800x480');
  await call(page, '/api/game/abort', {});

  check(errors.length === 0, `no script error and no missing text (${errors.join(' | ')})`);
  await ctx.close();
  return {shot3, shot1};
}

const {chromium} = loadPlaywright();
const port = await freePort();
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'u11-fields-550-'));
let browser;
try {
  const ready = await startServer(port, data);
  if (ready !== 'READY') throw new Error(`the server did not start (${ready})`);
  browser = await chromium.launch({headless: true});
  await run(browser, `http://127.0.0.1:${port}`);
} catch (e) {
  failures.push(String(e?.stack || e));
  console.error(e);
} finally {
  await browser?.close();
  if (srv && srvExit === null) { srv.stdin.end(); await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill(); r(); }, 3000); }); }
  fs.rmSync(data, {recursive: true, force: true});
}
console.log(failures.length ? `${failures.length} FAILED` : 'all passed');
process.exit(failures.length ? 1 : 0);
