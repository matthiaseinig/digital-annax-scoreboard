// Issue #476 (Celtics Cup, U11 results): the panel part, AC1 to AC6, at 800x480 (the Pi panel) and 390x844 (a phone). The server side
// is tests/test_cup_results_476.py and tests/test_cup_results_app_476.py. At the end issue #477: from 31.12. the start page leads to the
// games saved on the clock, read-only (server side: tests/test_cup_saved_477.py).
//   node tests/cup_results_476_check.mjs [--shots DIR]
// Real headless browser against the real app of tests/cup_results_476_serve.py on a private port: the second day of the cup, enrolled
// at the fake HockeyOnline of protocol 9.14, the public plan in process. NOTHING REACHES THE NETWORK. Exit code 1 on a failure.
// Needs playwright (NODE_PATH) and the venv's python (PYTHON).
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

// ---- the server and its commands (see the head of tests/cup_results_476_serve.py) ----
let srv, lines, waiting = [], srvExit = null;
function startServer(port, data) {
  srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests', 'cup_results_476_serve.py'), String(port), data], {cwd: ROOT, stdio: ['pipe', 'pipe', 'inherit']});
  lines = readline.createInterface({input: srv.stdout});
  lines.on('line', l => { const w = waiting.shift(); if (w) w(l); });
  // a server that ends (it did not start: a module missing, a port taken) answers every open question with EXIT, so nothing waits
  // for a line that never comes and the run fails instead of draining to exit code 0
  srv.once('exit', code => { srvExit = code ?? 'signal'; for (const w of waiting.splice(0)) w(`EXIT ${srvExit}`); });
  return new Promise(r => waiting.push(r));          // "READY"
}
const ho = cmd => new Promise((r, no) => {
  if (srvExit !== null) { no(new Error(`the server ended (${srvExit})`)); return; }
  waiting.push(l => (l.startsWith('EXIT ') ? no(new Error(`the server ended (${l})`)) : r(l)));
  srv.stdin.write(cmd + '\n');
});
const posts = async () => JSON.parse(await ho('POSTS'));

async function open(browser, base, w, h, hash, now = '2026-12-29T07:55:00+01:00') {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.clock.setFixedTime(now);      // the browser's day is the one its Eisplan column asks for
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [], warnings = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'warning' && /i18n: missing key (?!tab\.clock$)/.test(m.text())) warnings.push(m.text()); });
  await page.goto(`${base}/panel${hash}`);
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
async function sure(page, p, body = {}) {
  const said = [];
  for (;;) {
    const r = await call(page, p, said.length ? {...body, confirm: said.join(',')} : body);
    if (r.status !== 409 || !r.json?.detail?.confirm || said.length > 2) return r;
    said.push(r.json.detail.confirm);
  }
}
const row = gid => `.cup-res[data-game="${gid}"]`;
const visible = (page, sel) => page.evaluate(q => { const e = document.querySelector(q); return !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden'; }, sel);
const tap = async (page, sel, n = 1) => { for (let i = 0; i < n; i++) { await page.click(sel); await page.waitForTimeout(120); } };
const scoreOf = (page, gid) => page.evaluate(q => [...document.querySelectorAll(q + ' .cup-res-main .cup-res-n')].map(e => e.textContent).join(':'), row(gid));
const phaseOf = (page, gid) => page.evaluate(q => document.querySelector(q)?.dataset.phase, row(gid));
const statusOf = (page, gid) => page.evaluate(q => document.querySelector(q + ' .cup-res-status')?.textContent || '', row(gid));
/** Every key on the page is inside the window and at least 44 px high; nothing runs out sideways. */
const layout = (page, w, h, scope) => page.evaluate(([W, H, s]) => {
  const bad = [];
  for (const e of document.querySelectorAll(s + ' .btn')) {
    if (!e.getClientRects().length || getComputedStyle(e).visibility === 'hidden') continue;
    const r = e.getBoundingClientRect();
    if (r.height < 43.5 || r.left < -0.5 || r.right > W + 0.5) bad.push(`${e.className} ${Math.round(r.width)}x${Math.round(r.height)}@${Math.round(r.left)}`);
  }
  const sc = document.querySelector(s);
  if (sc && sc.scrollWidth > sc.clientWidth + 1) bad.push('the page runs out sideways');
  return bad;
}, [w, h, scope]);

async function run(browser, base) {
  // ---- the U11 slot of 07:50 on the board, its clock running ----
  const {ctx, page, errors, warnings} = await open(browser, base, 800, 480, '#start');
  const v = (await call(page, '/api/cup')).json;
  const u11 = v.divisions.find(d => d.id === 'u11'), slot = u11.slots[0];
  const [g1, g2, g3] = slot.games.map(g => g.id);
  const team = (g, s) => g[s].team.name;
  const load = await sure(page, '/api/cup/load', {slot: slot.id});
  check(load.status === 200, `the U11 slot ${slot.id} is loaded (${load.status})`);
  await call(page, '/api/pregame/begin', {});
  await call(page, '/api/clock', {display: '00:10'});
  await call(page, '/api/clock/start', {});
  await page.evaluate(() => { location.hash = '#game'; });
  // #550 AC1, AC3: the Spiel page of a U11 slot has its field rows and no key "Ergebnisse"; the results page is opened from the cup page
  check(await until(() => visible(page, '.u11-field')) && !(await visible(page, '.cup-res-key')), '#550: the U11 Spiel page shows its fields and no key "Ergebnisse"');
  // measured once the layout holds still (the strip, its key and the page settle over a few frames): the same box 5 times in a row
  const startBox = () => page.evaluate(() => { const r = document.querySelector('.page-game .startstop')?.getBoundingClientRect(); return r ? [Math.round(r.top), Math.round(r.bottom), innerHeight] : null; });
  let last = null, same = 0;
  await until(async () => { const b = JSON.stringify(await startBox()); same = b === last ? same + 1 : 0; last = b; return same >= 4; }, 8000);
  const [top, bottom, win] = JSON.parse(last);
  check(same >= 4 && bottom <= win && bottom - top >= 60, `AC6/800x480: START stays whole beside the U11 fields (${top} to ${bottom} of ${win}, steady)`);
  await shot(page, '800x480-1-game-strip');
  check(await page.evaluate(() => !document.querySelector('.cup-code-dialog')), 'AC4: no code shows by itself on the Spiel page');

  // ---- AC1: the scores during the game, nothing sent, nothing on the board ----
  await page.evaluate(() => { location.hash = '#cup/u11'; });
  await page.click('.page-head .cup-res-key');
  check(await until(() => page.evaluate(() => location.hash === '#cup/results')), 'AC1: the key of the U11 cup page opens the results page');
  await page.waitForSelector(row(g3));
  const shown = await page.evaluate(q => [...document.querySelectorAll(q)].map(e => e.dataset.game), `.cup-res-slot[data-slot="${slot.id}"] .cup-res`);
  check(JSON.stringify(shown) === JSON.stringify([g1, g2, g3]), `AC1: the slot on the board shows its three games first (${shown})`);
  check(await page.evaluate(() => /läuft/.test(document.querySelector('.cup-res-slot .cup-res-note').textContent)), 'AC1: the page says the game runs and nothing is sent');
  await tap(page, `${row(g1)} .cup-res-count[data-side="home"] .cup-res-step:last-child`, 3);
  await tap(page, `${row(g1)} .cup-res-count[data-side="away"] .cup-res-step:last-child`, 2);
  await tap(page, `${row(g2)} .cup-res-count[data-side="home"] .cup-res-step:last-child`, 2);
  await tap(page, `${row(g3)} .cup-res-count[data-side="away"] .cup-res-step:last-child`, 1);
  await tap(page, `${row(g3)} .cup-res-count[data-side="away"] .cup-res-step:last-child`, 1);
  await tap(page, `${row(g3)} .cup-res-count[data-side="away"] .cup-res-step:first-child`, 1);
  check(await until(async () => await scoreOf(page, g1) === '3:2' && await scoreOf(page, g2) === '2:0' && await scoreOf(page, g3) === '0:1'),
    `AC1: the three scores are counted during the game (${await scoreOf(page, g1)}, ${await scoreOf(page, g2)}, ${await scoreOf(page, g3)})`);
  check(await page.evaluate(() => [...document.querySelectorAll('.cup-res-send')].every(b => b.hidden)), 'AC1: while the game runs there is no send key');
  const st = await state(page);
  check(st.home.score === 0 && st.guest.score === 0 && st.clock.running, 'AC1: the board shows no score and the clock runs on');
  check((await posts()).length === 0, 'AC1: during the game nothing is sent to HockeyOnline');
  check((await layout(page, 800, 480, '.page-cup-results')).length === 0, `800x480: every key whole and at least 44 px (${await layout(page, 800, 480, '.page-cup-results')})`);
  const three = await page.evaluate(q => { const r = document.querySelector(q).getBoundingClientRect(); return r.bottom <= innerHeight + 0.5; }, row(g3));
  check(three, '800x480: the three games of the slot on the board stand whole on the page');
  await shot(page, '800x480-2-results-running');

  // ---- the game ends; AC2: one send per game, after a question that names both teams ----
  await call(page, '/api/clock', {display: '15:59'});
  check(await until(async () => (await state(page)).phase === 'final', 8000), 'the game ends when its clock runs out');
  check(await until(() => visible(page, `${row(g1)} .cup-res-send`)), 'AC2: after the game each result has its send key');
  await page.click(`${row(g1)} .cup-res-send`);
  await page.waitForSelector('.dialog-small .dialog-text');
  const ask = await page.textContent('.dialog-small .dialog-text');
  const G1 = slot.games[0];
  check(ask.includes(team(G1, 'home')) && ask.includes(team(G1, 'away')) && ask.includes('3:2'), `AC2: the question names both teams and the result ("${ask}")`);
  check((await posts()).length === 0, 'AC2: the question alone sends nothing');
  await shot(page, '800x480-3-confirm');
  await page.click('.dialog-small .dialog-actions .btn-blue');
  check(await until(async () => await phaseOf(page, g1) === 'sent'), `AC2: the result is saved at HockeyOnline (${await statusOf(page, g1)})`);
  let p = await posts();
  check(p.length === 1 && p[0].score.home === 3 && p[0].score.away === 2 && p[0].teams.home === G1.home.team.id && p[0].teams.away === G1.away.team.id && !('replaces' in p[0]),
    `AC2: exactly one body went out, the confirmed result with the teams shown (${JSON.stringify(p)})`);
  check(/gespeichert/.test(await statusOf(page, g1)) && await page.evaluate(q => document.querySelector(q + ' .cup-res-send').hidden, row(g1)), 'AC2: "gespeichert" and no second send key');

  // ---- AC3: the clock's own result is corrected; one of somebody else stays ----
  await page.click(`${row(g1)} .cup-res-fix`);
  await tap(page, `${row(g1)} .cup-res-count[data-side="away"] .cup-res-step:last-child`, 1);
  check(await until(() => visible(page, `${row(g1)} .cup-res-send`)), 'AC3: a changed result of this clock has the key "Korrektur senden"');
  await page.click(`${row(g1)} .cup-res-send`);
  await page.waitForSelector('.dialog-small .dialog-text');
  const fixAsk = await page.textContent('.dialog-small .dialog-text');
  check(fixAsk.includes('3:3') && fixAsk.includes('3:2') && fixAsk.includes(team(G1, 'home')), `AC3: the question names the correction and what it replaces ("${fixAsk}")`);
  await page.click('.dialog-small .dialog-actions .btn-blue');
  check(await until(async () => await phaseOf(page, g1) === 'sent' && /3:3/.test(await statusOf(page, g1))), 'AC3: the correction is saved');
  p = await posts();
  check(p.length === 2 && p[1].replaces === 1 && p[1].score.away === 3, `AC3: the correction names the rev of its own result (${JSON.stringify(p[1])})`);
  await ho(`QR ${g2} 1 1`);                                // a helper entered game 2 by its code meanwhile
  await page.click(`${row(g2)} .cup-res-send`);
  await page.click('.dialog-small .dialog-actions .btn-blue');
  check(await until(async () => await phaseOf(page, g2) === 'other'), `AC3: a result by QR code is shown (${await statusOf(page, g2)})`);
  check(await scoreOf(page, g2) === '1:1' && /QR-Code/.test(await statusOf(page, g2)), `AC3: the stored 1:1 stands, with where it came from (${await scoreOf(page, g2)})`);
  check(await page.evaluate(q => [...document.querySelectorAll(q + ' .cup-res-step, ' + q + ' .cup-res-send, ' + q + ' .cup-res-fix')].every(b => b.hidden), row(g2)), 'AC3: it has no counter, no send and no correction key');
  p = await posts();
  check(p.filter(b => b.cup.fixtureId === g2).length === 1, 'AC3: it was asked once and is never replaced');

  // ---- AC4: the code of a game on demand, with field, teams and time; never in the state or on the card ----
  await page.click(`${row(g3)} .cup-res-code`);
  check(await until(() => page.evaluate(() => !!document.querySelector('.cup-code-dialog .cup-code-qr svg path'))), 'AC4: a tap shows the QR code of the game');
  const text = await page.textContent('.cup-code-dialog');
  const G3 = slot.games[2];
  check(text.includes(team(G3, 'home')) && text.includes(team(G3, 'away')) && /Feld \d/.test(text) && /\d\d:\d\d bis \d\d:\d\d/.test(text), `AC4: field, teams and time beside it ("${text.slice(0, 160)}")`);
  check(!/ergebnis\//.test(await page.evaluate(() => document.body.innerText + JSON.stringify(localStorage) + JSON.stringify(sessionStorage))), 'AC4: the address is drawn, never written as text or stored in the browser');
  check(!JSON.parse(await ho('ADDR')).address, 'AC4: no address in the state of the clock or on its card');
  await shot(page, '800x480-4-code');
  await page.click('.cup-code-dialog .dialog-actions .btn');
  check(await until(() => page.evaluate(() => !document.querySelector('.cup-code-dialog'))), 'AC4: the code closes with its key');

  // ---- AC5: a HockeyOnline without the routes, and no network: said plainly, the clock as before ----
  await ho('OLD');
  await page.click(`${row(g3)} .cup-res-send`);
  await page.click('.dialog-small .dialog-actions .btn-blue');
  check(await until(async () => /Nicht gesendet/.test(await statusOf(page, g3))), `AC5: an older HockeyOnline (404): "not sent" in words (${await statusOf(page, g3)})`);
  check(await phaseOf(page, g3) === 'open' && await visible(page, `${row(g3)} .cup-res-send`), 'AC5: the score stays and can be sent again later');
  await shot(page, '800x480-5-old-server');
  await ho('NEW'); await ho('OFFLINE');
  await page.click(`${row(g3)} .cup-res-send`);
  await page.click('.dialog-small .dialog-actions .btn-blue');
  check(await until(async () => /Kein Netz/.test(await statusOf(page, g3)) && /Noch nicht gesendet/.test(await statusOf(page, g3)), 8000), `AC5: no network: "not sent yet", the clock keeps trying (${await statusOf(page, g3)})`);
  check(await until(() => visible(page, `${row(g3)} .cup-res-cancel`)), 'AC5: a result that never left can be taken back');
  await shot(page, '800x480-6-offline');
  const t0 = Date.now(), s5 = await state(page);
  check(s5.phase === 'final' && Date.now() - t0 < 1000, 'AC5: the clock answers at once while the result waits');
  await ho('ONLINE');
  // the next try comes with the backoff of 4.8 (at most 30 s) inside the clock's own limit of 6 requests a minute (cup_results.py RATE_MAX)
  check(await until(async () => await phaseOf(page, g3) === 'sent', 100000), `AC5: back online, the waiting result goes out by itself (${await statusOf(page, g3)}; ${JSON.stringify((await posts()).map(b => b.cup.fixtureId))})`);
  check(errors.length === 0 && warnings.length === 0, `800x480: no page errors, no missing text keys (${errors.concat(warnings).join('; ')})`);
  await ctx.close();

  // ---- a phone ----
  {
    const o = await open(browser, base, 390, 844, '#cup/results');
    await o.page.waitForSelector(row(g3));
    check((await layout(o.page, 390, 844, '.page-cup-results')).length === 0, `390x844: every key whole and at least 44 px, nothing runs out sideways (${await layout(o.page, 390, 844, '.page-cup-results')})`);
    await shot(o.page, '390x844-1-results');
    await o.page.click(`${row(g1)} .cup-res-code`);
    await until(() => o.page.evaluate(() => !!document.querySelector('.cup-code-dialog .cup-code-qr svg')));
    const fits = await o.page.evaluate(() => { const r = document.querySelector('.cup-code-qr').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && r.width >= 200; });
    check(fits, '390x844: the code is at least 200 px and inside the screen');
    await shot(o.page, '390x844-2-code');
    check(o.errors.length === 0 && o.warnings.length === 0, `390x844: no page errors, no missing text keys (${o.errors.concat(o.warnings).join('; ')})`);
    await o.ctx.close();
  }

  // ---- AC6: a U15 game has no key and no results ----
  {
    const o = await open(browser, base, 800, 480, '#start');
    const u15 = (await call(o.page, '/api/cup')).json.divisions.find(d => d.id === 'u15').slots[0];
    const r = await sure(o.page, '/api/cup/load', {slot: u15.id});
    check(r.status === 200, `AC6: a U15 game loads (${r.status})`);
    await o.page.evaluate(() => { location.hash = '#game'; });
    await o.page.waitForSelector('#view .page:not([hidden])');
    await o.page.waitForTimeout(500);
    const s = await state(o.page);
    check(!(await visible(o.page, '.cup-res-key')) && !s.cup?.results, 'AC6: the U15 game shows no results key and its state has no scores');
    await o.ctx.close();
  }

  // ---- #477: after the cup the start page leads to the saved games, read-only ----
  {
    const tiles = async page => { await page.waitForFunction(() => document.querySelectorAll('.tile-grid-start > *').length > 3);
      return page.evaluate(() => ({cup: !!document.querySelector('.tile-cup:not(.tile-cup-saved)'), saved: !!document.querySelector('.tile-cup-saved')})); };
    let o = await open(browser, base, 800, 480, '#start');
    let t = await tiles(o.page);
    check(t.cup && !t.saved, `#477 AC5: on 29.12. the start page shows the cup tile as before (${JSON.stringify(t)})`);
    await o.ctx.close();
    await ho('DAY 2026-12-31T10:00');
    o = await open(browser, base, 800, 480, '#start', '2026-12-31T10:00:00+01:00');
    t = await tiles(o.page);
    check(!t.cup && t.saved, `#477 AC1: from 31.12. the start page has the tile of the saved games instead (${JSON.stringify(t)})`);
    const sent = [];
    o.page.on('request', r => { if (r.method() !== 'GET') sent.push(new URL(r.url()).pathname); });
    const board = JSON.stringify(((s) => [s.phase, s.cup?.slot, s.clock.running])(await state(o.page)));
    await o.page.click('.tile-cup-saved');
    check(await until(() => o.page.evaluate(() => location.hash === '#cup/saved' && document.querySelectorAll('.cup-arch-row').length > 0)), '#477 AC1: the tile opens the list of the games played');
    check(await o.page.evaluate(() => !document.querySelector('.cup-class, .cup-day, .cup-reset, .cup-reset-all, .cup-row-main, .cup-pick, .page-cup-saved .btn-danger')), '#477 AC2/AC3: the page has no class, no game to load and no delete key');
    check(await o.page.evaluate(() => !document.querySelector('a[href^="/api/cup/archive/"], a[download]')), '#549 AC6: the page has no download of the tournament (the API keeps it)');
    await shot(o.page, '800x480-7-saved-games');
    await o.page.click('.cup-arch-row');
    check(await until(() => o.page.evaluate(() => !!document.querySelector('.cup-arch-dialog') && !document.querySelector('.cup-arch-dialog a[href^="/api/cup/archive/"], .cup-arch-dialog a[download]'))), '#477 AC1, #549 AC6: a game opens with its entries and no download');
    await o.page.click('.cup-arch-dialog .dialog-x');
    await o.page.waitForTimeout(300);
    check(sent.length === 0 && JSON.stringify(((s) => [s.phase, s.cup?.slot, s.clock.running])(await state(o.page))) === board, `#477 AC2: nothing was posted and the board is as it was (${sent.join()})`);
    check(o.errors.length === 0 && o.warnings.length === 0, `#477: no page errors, no missing text keys (${o.errors.concat(o.warnings).join('; ')})`);
    // AC4: the Admin switch hides it, as it hides the tile
    await call(o.page, '/api/admin/unlock', {pin: '0000'});
    await call(o.page, '/api/cup/settings', {hidden: true});
    await o.page.evaluate(() => { location.hash = '#start'; });
    t = await tiles(o.page);
    check(!t.cup && !t.saved, `#477 AC4: with the switch off the start page has no cup tile (${JSON.stringify(t)})`);
    await call(o.page, '/api/cup/settings', {hidden: false});
    await o.ctx.close();
    const ph = await open(browser, base, 390, 844, '#cup/saved', '2026-12-31T10:00:00+01:00');
    await until(() => ph.page.evaluate(() => document.querySelectorAll('.cup-arch-row').length > 0));
    check((await layout(ph.page, 390, 844, '.page-cup-saved')).length === 0, '#477 390x844: the list fits a phone');
    await shot(ph.page, '390x844-3-saved-games');
    await ph.ctx.close();
    await ho('DAY 2026-12-29T07:55');
  }
}

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-cup476-data-'));
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    const ready = await startServer(port, data);
    if (ready !== 'READY') throw new Error('server: ' + ready);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser, base);
  } finally {
    if (browser) await browser.close();
    if (srv && srvExit === null) {
      const one = srv, late = setTimeout(() => one.kill('SIGKILL'), 10000);
      await new Promise(r => { one.once('exit', () => { clearTimeout(late); r(); }); one.stdin.end(); });
    }
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
process.exitCode = 2;      // set until main() decides: a run that drains without its end never passes
main().catch(e => { console.error(e); process.exit(2); });
