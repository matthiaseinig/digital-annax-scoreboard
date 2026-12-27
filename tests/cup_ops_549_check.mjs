// Issue #549 (Celtics Cup 2026, owner 2026-12-26): the panel part. AC2 "Mit Spielbericht verbinden" with its list of cup games, AC3 start
// and end on every row and the breaks, AC4 a page per day with today's first, AC5 the music strip on the plan, AC6 no downloads, AC7 the
// reset of a played game and "Testlauf zurücksetzen" with the admin PIN. (The server side and AC1 are tests/test_cup_ops_549.py.)
//   node tests/cup_ops_549_check.mjs [--shots DIR]     Real headless browser against `serve --mock` on a private port. Exit code 1 on a
// failure. Needs playwright (NODE_PATH) and the venv's python (PYTHON).
//
// NO REQUEST MAY REACH THE NETWORK: the server's cup transport is replaced by one that is always offline, POST /api/cup/refresh is answered
// in the browser with the server's GET /api/cup, and the device is not enrolled, so the scoresheet offer of AC2 never leaves the clock.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {postIn} from './guard_answer.mjs';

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
const net_ = {refreshSeen: 0, refreshRouted: 0, offerHost: 0};
const rawView = base => fetch(base + '/api/cup').then(r => r.json());

/** ``over.today``: the day the plan calls today (the server's clock is not the cup's). */
async function open(browser, base, w, h, over = {}, hash = '#cup') {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  await ctx.route(u => ['/api/cup', '/api/cup/refresh'].includes(new URL(u).pathname), async r => {
    if (new URL(r.request().url()).pathname === '/api/cup/refresh') net_.refreshRouted += 1;
    const v = await rawView(base);
    if (over.today !== undefined) for (const d of v.days) d.today = d.date === over.today;
    if (over.mod) over.mod(v);
    await r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(v)});
  });
  ctx.on('request', r => {
    const u = new URL(r.url());
    if (u.pathname === '/api/cup/refresh') net_.refreshSeen += 1;
    if (!['127.0.0.1', 'localhost'].includes(u.hostname)) net_.offerHost += 1;
  });
  const page = await ctx.newPage();
  const errors = [], warnings = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'warning' && /i18n: missing key (?!tab\.clock$)/.test(m.text())) warnings.push(m.text()); });
  await page.goto(`${base}/panel#start`); await page.waitForSelector('.page-start');
  if (!over.keepBoard) await postIn(page, '/api/reset');
  await page.evaluate(x => { location.hash = x; }, hash);
  await page.reload();
  await page.waitForSelector('#view .page:not([hidden])');
  return {ctx, page, errors, warnings};
}
const call = (page, p, body) => page.evaluate(([u, b]) => fetch(u, b === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)})
  .then(async r => ({status: r.status, json: await r.json().catch(() => null)})), [p, body]);
const state = async page => (await call(page, '/api/state')).json;
const shot = async (page, name) => {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, {recursive: true});
  await until(() => page.evaluate(() => [...document.images].every(i => i.complete)), 3000);
  await page.screenshot({path: path.join(SHOTS, name + '.png')});
};
const texts = (page, sel) => page.evaluate(s => [...document.querySelectorAll(s)].map(e => e.textContent.trim()), sel);
const load = (page, slot) => postIn(page, '/api/cup/load', {slot});

async function run(browser, base) {
  // ---- AC3, AC4, AC5: the plan per day, start and end, the breaks, the music ----
  {
    const {ctx, page, errors, warnings} = await open(browser, base, 800, 480, {today: '2026-12-29'});
    await page.waitForSelector('.page-cup-day .cup-row');
    check(await page.evaluate(() => document.querySelector('.page-cup-day').dataset.date === '2026-12-29'), 'AC4: today\'s page opens by default (29.12.)');
    check(JSON.stringify(await texts(page, '.cup-day-name')) === '["Mo., 28.12.","Di., 29.12."]', 'AC4: two day keys, 28.12. and 29.12.');
    const first = await page.evaluate(() => { const r = document.querySelector('.cup-row[data-slot="u11-g1"]'); return r && r.querySelector('.cup-time').textContent; });
    check(first === '07:50 bis 08:06', `AC3: a row shows start and end (${first})`);
    const day2 = await page.evaluate(() => [...document.querySelectorAll('.cup-rows > .cup-row')].map(r => r.dataset.slot ? 'g:' + r.dataset.division : 'b:' + r.dataset.break));
    check(day2.every(x => /^(g:u11|g:u15|b:)/.test(x)) && day2.includes('g:u15') && day2.includes('b:cabins-day2'), 'AC4: the page of 29.12. holds the U11, the U15 and the breaks of that day only');
    const times = await page.evaluate(() => [...document.querySelectorAll('.cup-rows > .cup-row .cup-start')].map(e => e.textContent));
    check(times.every((x, i) => !i || times[i - 1] <= x), 'AC3: games and breaks are in the order of the day');
    const ice = await page.evaluate(() => { const b = document.querySelector('.cup-break[data-break="u11-ice1"]'); return b && b.textContent; });
    check(ice === '08:50 bis 09:08Eisbereitung', `AC3: a break shows as a row with its times (${ice})`);
    check(await page.evaluate(() => ['u11-awards', 'cabins-day2', 'u15-awards'].every(id => !!document.querySelector(`.cup-break[data-break="${id}"]`)) && document.querySelector('.cup-break[data-break="u11-awards"]').textContent.includes('Siegerehrung U11')),
      'AC3: Siegerehrung and Kabinenwechsel are rows too');
    check(await page.evaluate(() => { const s = document.querySelector('.page-cup-day .cup-music .sound-strip'); return !!s && document.querySelector('.cup-music').textContent.includes('Läuft gerade') && !!s.querySelector('.play-pause'); }),
      'AC5: the plan page shows the music strip with "Läuft gerade" and Play/Pause');
    check(await page.evaluate(() => { const m = document.querySelector('.cup-music').getBoundingClientRect(); return m.top >= 0 && m.bottom <= innerHeight && m.right <= innerWidth; }), 'AC5: the strip is whole in the window at 800x480');
    await shot(page, 'plan-29-12-800x480');
    await page.click('.cup-day[data-date="2026-12-28"]');
    await until(() => page.evaluate(() => document.querySelector('.page-cup-day').dataset.date === '2026-12-28'));
    const day1 = await page.evaluate(() => [...document.querySelectorAll('.cup-rows > .cup-row')].map(r => r.dataset.slot ? 'g:' + r.dataset.division : 'b:' + r.dataset.break));
    check(day1.every(x => /^(g:u13|g:u20|b:)/.test(x)) && day1.includes('b:u20-skills') && day1.filter(x => x.startsWith('b:')).length === 13, `AC4: the key 28.12. shows the U13, the U20 and their 13 breaks (${day1.filter(x => x.startsWith('b:')).length})`);
    await page.evaluate(() => document.querySelector('.page-cup').scrollTo(0, 0));
    await shot(page, 'plan-28-12-800x480');
    await page.evaluate(() => document.querySelector('.cup-music').scrollIntoView({block: 'center'}));
    await shot(page, 'music-strip-800x480');
    check(errors.length === 0 && warnings.length === 0, `AC3 to AC5: no page errors, no missing text keys (${errors.concat(warnings).join('; ')})`);
    await ctx.close();
  }
  // ---- with #550: a U11 game counted on the clock shows its score in the plan row (the store's ``counted``) ----
  {
    const counted = v => {
      const g = v.divisions.find(d => d.id === 'u11').slots[0].games;
      g[0].counted = {home: 2, away: 1, source: 'panel'};
      g[1].counted = {home: 0, away: 3, source: 'ho'};
    };
    const {ctx, page, errors, warnings} = await open(browser, base, 800, 480, {today: '2026-12-29', mod: counted});
    await page.waitForSelector('.cup-row[data-division="u11"] .cup-score');
    const m = await page.evaluate(() => [...document.querySelectorAll('.cup-row[data-division="u11"]')[0].querySelectorAll('.cup-score')]
      .map(e => [e.textContent, e.classList.contains('is-counted'), e.dataset.source || '', e.getAttribute('aria-label') || '']));
    check(m[0][0] === '2:1' && m[0][1] && m[0][2] === 'panel' && /Auf dem Panel gezählt/.test(m[0][3]), `#550: a U11 row shows the score counted on the panel, marked (${JSON.stringify(m[0])})`);
    check(m[1][0] === '0:3' && m[1][2] === 'ho' && /HockeyOnline/.test(m[1][3]), `#550: a score of the scorers at HockeyOnline says so (${JSON.stringify(m[1])})`);
    check(m.slice(2).every(x => !x[1]), 'a game nobody counted shows no counted score');
    check(errors.length === 0 && warnings.length === 0, `#550 counted: no page errors, no missing text keys (${errors.concat(warnings).join('; ')})`);
    await ctx.close();
  }
  {
    const {ctx, page} = await open(browser, base, 1280, 800, {today: '2026-12-28'}, '#cup/u15');
    await page.waitForSelector('.page-cup-day .cup-row');
    check(await page.evaluate(() => document.querySelector('.page-cup-day').dataset.date === '2026-12-29'), 'AC4: #cup/u15 opens the page of its day');
    await ctx.close();
    const o = await open(browser, base, 1280, 800, {today: '2026-12-28'});
    await o.page.waitForSelector('.page-cup-day .cup-row');
    check(await o.page.evaluate(() => document.querySelector('.page-cup-day').dataset.date === '2026-12-28' && document.querySelector('.cup-day.selected .cup-today')?.textContent === 'Heute'), 'AC4: on 28.12. that page opens, marked Heute');
    await o.ctx.close();
    for (const [w, h] of [[390, 844], [360, 640]]) {
      const p = await open(browser, base, w, h, {today: '2026-12-28'});
      await p.page.waitForSelector('.page-cup-day .cup-row');
      const wide = await p.page.evaluate(() => document.querySelector('.page-cup').scrollWidth <= document.querySelector('.page-cup').clientWidth + 1);
      check(wide, `AC3 ${w}x${h}: nothing sticks out sideways`);
      await p.ctx.close();
    }
  }

  // ---- AC2: "Mit Spielbericht verbinden" and its list ----
  {
    const {ctx, page, errors} = await open(browser, base, 800, 480, {today: '2026-12-28'}, '#start');
    check((await load(page, 'u13-g3')).status === 200, 'AC2: a U13 game is loaded');
    await page.evaluate(() => { location.hash = '#game'; });
    await page.waitForSelector('.ho-btn');
    check(await until(() => page.evaluate(() => document.querySelector('.ho-btn .ho-text').textContent === 'Mit Spielbericht verbinden')), 'AC2: the HockeyOnline key of the cup game reads "Mit Spielbericht verbinden"');
    check((await state(page)).cup.link.phase === 'idle', 'AC1: nothing is offered by itself (phase idle)');
    await page.click('.ho-btn');
    await page.waitForSelector('.cup-connect-dialog .cup-connect-game');
    const listed = await page.evaluate(() => [...document.querySelectorAll('.cup-connect-game')].map(b => b.dataset.slot));
    check(JSON.stringify(listed) === '["u13-g3","u13-g4","u13-g5","u13-g6"]', `AC2: by default the game on the board and the next ones (${listed})`);
    check(await page.evaluate(() => document.querySelector('.cup-connect-game[data-slot="u13-g3"]').textContent.includes('Auf der Uhr')), 'AC2: the game on the board is marked');
    await shot(page, 'connect-list-800x480');
    await page.click('.cup-connect-all');
    const all = await page.evaluate(() => [...document.querySelectorAll('.cup-connect-game')].map(b => b.dataset.slot));
    check(all.length === 31 && !all.some(x => x.startsWith('u11')), `AC2: "Alle Spiele" lists every game of U13, U20 and U15, never the U11 (${all.length})`);
    await page.click('.cup-connect-all');
    await page.click('.cup-connect-game[data-slot="u13-g3"]');
    check(await until(async () => (await state(page)).cup.link.wanted === 'u13-g3'), 'AC2: the tap offers the chosen game (POST /api/cup/connect)');
    check(await until(() => page.evaluate(() => !document.querySelector('.cup-connect-dialog'))), 'AC2: and the list closes');
    const l = (await state(page)).cup.link;
    check(l.phase === 'off' && l.note === 'not_enrolled', `AC2: the existing offer path says why it cannot offer here (${l.phase}/${l.note})`);
    await page.click('.ho-btn');                                  // no longer idle: the sheet, with the choice on top
    await page.waitForSelector('.ho-sheet .ho-cup:not([hidden])');
    check(await page.evaluate(() => document.querySelector('.ho-cup .cup-connect').textContent === 'Anderes Spiel verbinden'), 'AC2: the sheet has the choice on top ("Anderes Spiel verbinden")');
    await page.click('.ho-cup .cup-connect');
    await page.waitForSelector('.cup-connect-dialog .cup-connect-cancel:not([hidden])');
    await page.click('.cup-connect-cancel');
    check(await until(async () => (await state(page)).cup.link.wanted === null), 'AC2: "Nicht verbinden" takes the choice back');
    check(!(await page.$('.dialog-small')), 'AC2: without a live link "Nicht verbinden" asks nothing');
    // verifier finding 2: "Nicht verbinden" while the chosen game is connected asks first, as the switch to another game does. The device
    // is not enrolled here, so the live link is put into the page's state; the tap reads it in the same task.
    check((await postIn(page, '/api/cup/connect', {slot: 'u13-g3'})).status === 200, 'AC2: the game on the board is chosen again');
    const liveCancel = () => page.evaluate(async () => {
      const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
      c.setState({...c.state, cup: {...c.state.cup, link: {...c.state.cup.link, fixture: 'u13-g3', wanted: 'u13-g3', phase: 'connected', note: null}}});
      document.querySelector('.cup-connect-cancel').click();
    });
    await page.waitForFunction(() => !document.querySelector('.dialog'));          // the list has closed
    await new Promise(r => setTimeout(r, 1000));                                       // the answers of the taps before are in
    await page.evaluate(async () => {                                                  // the list, painted with the state of now
      const src = document.querySelector('script[type=module][src]').src;
      const c = await import(new URL('core.js', src).href);
      c.setState(await (await fetch('/api/state')).json());
      (await import(new URL('ho.js', src).href)).cupConnectDialog();
    });
    await page.waitForSelector('.cup-connect-dialog .cup-connect-cancel:not([hidden])');
    await liveCancel();
    check(await until(() => page.evaluate(() => document.querySelector('.dialog-small .dialog-text')?.textContent.includes('endet jetzt'))),
      'AC2: "Nicht verbinden" with a live link asks first');
    await page.click('.dialog-small .dialog-actions .btn:not(.btn-blue)');
    await new Promise(r => setTimeout(r, 400));
    check((await state(page)).cup.link.wanted === 'u13-g3' && !!(await page.$('.cup-connect-dialog')), 'AC2: Abbrechen keeps the choice and its link');
    await liveCancel();
    await page.waitForSelector('.dialog-small .btn-blue');
    await page.click('.dialog-small .btn-blue');
    check(await until(async () => (await state(page)).cup.link.wanted === null), 'AC2: confirmed, "Nicht verbinden" takes the choice back');
    check(errors.length === 0, `AC2: no page errors (${errors.join('; ')})`);
    await ctx.close();
  }

  // ---- AC6 and AC7: no downloads; reset one game; Testlauf zurücksetzen with the PIN ----
  {
    const {ctx, page, errors, warnings} = await open(browser, base, 1280, 800, {today: '2026-12-28'}, '#start');
    check((await load(page, 'u13-g1')).status === 200, 'AC7: a game is played');
    await postIn(page, '/api/pregame/begin'); await postIn(page, '/api/score', {team: 'home', delta: 1}); await postIn(page, '/api/period/end');
    await postIn(page, '/api/reset');                            // "Neues Spiel"
    await until(async () => (await call(page, '/api/cup/archive')).json.games.some(g => g.slot === 'u13-g1'), 5000);
    await page.evaluate(() => { location.hash = '#cup'; });
    await page.waitForSelector('.cup-row[data-slot="u13-g1"] .cup-reset');
    check(await page.evaluate(() => document.querySelector('.cup-row[data-slot="u13-g1"]').textContent.includes('Gespielt') && !document.querySelector('.cup-row[data-slot="u13-g2"] .cup-reset')), 'AC7: a played game is marked and has "Zurücksetzen", the others have not');
    check(await page.evaluate(() => !document.querySelector('a[download], .cup-arch-dl') && !document.body.innerText.includes('CSV')), 'AC6: the cup page has no CSV or JSON download');
    await page.click('.cup-arch-row');
    await page.waitForSelector('.cup-arch-dialog');
    check(await page.evaluate(() => !document.querySelector('.cup-arch-dialog a[download]') && !document.querySelector('.cup-arch-dialog').innerText.includes('CSV')), 'AC6: the dialog of a game has no download');
    await page.keyboard.press('Escape');
    await page.click('.cup-row[data-slot="u13-g1"] .cup-reset');
    await page.waitForSelector('.dialog-small .btn-danger');
    check(await page.evaluate(() => document.querySelector('.dialog-small .dialog-text').textContent.includes('U13, Spiel 1 zurücksetzen?')), 'AC7: it asks first, naming the game');
    await page.click('.dialog-small .dialog-actions .btn:not(.btn-danger)');
    await new Promise(r => setTimeout(r, 400));
    const of1 = async () => (await call(page, '/api/cup/archive')).json.games.filter(g => g.slot === 'u13-g1').length;
    check(await of1() > 0, 'AC7: Abbrechen resets nothing');
    await page.click('.cup-row[data-slot="u13-g1"] .cup-reset');
    await page.click('.dialog-small .btn-danger');
    check(await until(async () => await of1() === 0), 'AC7: after the confirmation its saved game is gone');
    check(await until(() => page.evaluate(() => !document.querySelector('.cup-row[data-slot="u13-g1"] .cup-reset'))), 'AC7: and the row is a plain game again');
    // Testlauf zurücksetzen
    await load(page, 'u13-g2'); await postIn(page, '/api/pregame/begin'); await postIn(page, '/api/period/end'); await postIn(page, '/api/reset');
    await until(async () => (await call(page, '/api/cup/archive')).json.games.some(g => g.slot === 'u13-g2'), 5000);
    await page.evaluate(() => { location.hash = '#cup/2026-12-28'; }); await page.reload();
    await page.waitForSelector('.cup-reset-all');
    await page.evaluate(() => document.querySelector('.cup-reset-all').scrollIntoView());
    await page.click('.cup-reset-all');
    await page.waitForSelector('.dialog-small .btn-danger');
    await page.click('.dialog-small .btn-danger');
    await page.waitForSelector('.cup-reset-pin .pin-pad');
    // the keypad's keys in order: 1 to 9, back, 0, ok (dialogs.js keypad)
    const pad = async pin => { for (const k of pin) await page.click(`.cup-reset-pin .keypad .key:nth-child(${k === '0' ? 11 : Number(k)})`); await page.click('.cup-reset-pin .keypad .key:nth-child(12)'); };
    await pad('9999');
    check(await until(() => page.evaluate(() => document.querySelector('.cup-reset-pin .pin-msg')?.textContent.length > 0)), 'AC7: a wrong PIN is refused on the pad');
    check((await call(page, '/api/cup/archive')).json.games.length > 0, 'AC7: and nothing is reset');
    await pad('0000');
    check(await until(async () => (await call(page, '/api/cup/archive')).json.games.length === 0), 'AC7: with the admin PIN every cup result is cleared');
    check(await until(() => page.evaluate(() => !document.querySelector('.cup-reset-pin'))), 'AC7: and the PIN pad closes');
    check(errors.length === 0 && warnings.length === 0, `AC6, AC7: no page errors, no missing text keys (${errors.concat(warnings).join('; ')})`);
    await ctx.close();
  }
  {
    const {ctx, page} = await open(browser, base, 1280, 800, {}, '#start');
    await postIn(page, '/api/admin/unlock', {pin: '0000'});
    await page.evaluate(() => { location.hash = '#admin/system'; }); await page.reload();
    check(await until(() => page.evaluate(() => !!document.querySelector('.cup-settings .cup-arch-admin'))), 'AC6: the Admin card of the cup is there');
    check(await page.evaluate(() => !document.querySelector('.cup-settings a[download], .cup-settings .cup-arch-dl')), 'AC6: and has no download');
    await ctx.close();
  }
  const v = await rawView(base);
  check(net_.refreshSeen === net_.refreshRouted && v.feed.checked_at === null && net_.offerHost === 0, `no request reached the network (${net_.refreshSeen} refreshes all routed, feed ${JSON.stringify(v.feed)}, ${net_.offerHost} outside requests)`);
}

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-cup549-data-'));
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
    await run(browser, base);
  } finally {
    if (browser) await browser.close();
    await stop();
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
