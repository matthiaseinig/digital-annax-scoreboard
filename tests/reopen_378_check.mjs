// Issue #378: a missed whistle let the clock run to the end of the last period. On the Spiel page at 800x480:
//   AC2: after the period end "Uhr korrigieren" (the final row) and the Uhr stellen key open the clock dialog at once, no question
//        before it; its title says the time left as it changes (0:05 while counting up shows 19:55); Übernehmen reopens the period
//        with that time in one step and START plays on. Also from the break after a middle period. Abbrechen changes nothing.
//   AC4: the "Spiel beenden" question says that the clock can no longer be corrected; after it no key corrects the clock.
//   Fit: in the clock dialog (Uhr stellen and Uhr korrigieren) Übernehmen is fully visible without scrolling at 800x480 and 1280x800,
//        every key at least 48 px; on the phone (390x844) it fits and works too.
//   node tests/reopen_378_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Real headless browser against `serve --mock`
//   on a private port. Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const until = async (fn, ms = 5000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const st = page => page.evaluate(() => fetch('/api/state').then(r => r.json()));
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

async function open(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 800, height: 480}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/disco', {active: false});
  return {ctx, page, errors};
}

// the period runs out by the clock (the missed whistle): 0:01 left, start, wait for the end
async function runOut(page, phase) {
  const s = await st(page);
  await post(page, '/api/clock', {seconds: s.clock.count_down ? 1 : s.clock.period_length - 1});
  await post(page, '/api/clock/start');
  return until(async () => (await st(page)).phase === phase, 6000);
}

const dialogs = page => page.evaluate(() => [...document.querySelectorAll('.dialog')].map(d => d.className));
const title = page => page.locator('.dialog-clock .dialog-header h2').innerText();

async function correct(page, tag) {
  // 5 x seconds down: 0:05 left (counting up the dialog shows 19:55)
  const down = page.locator('.dialog-clock .clock-col').nth(1).locator('.step-down');
  for (let i = 0; i < 5; i++) await down.click();
  const t = await title(page);
  check(/0:05/.test(t), `AC2 ${tag}: the title says the time left as it changes ("${t}")`);
  await shot(page, `reopen-${tag}-2-dialog`);
  await page.locator('.dialog-clock .dialog-actions .btn-blue').click();
  await page.waitForTimeout(300);
}

async function lastPeriod(browser, base, tied) {
  const tag = tied ? 'tied' : 'decided';
  const {ctx, page, errors} = await open(browser, base);
  await post(page, '/api/pregame/begin');
  if (!tied) await post(page, '/api/score', {team: 'home', delta: 1});
  for (const p of ['end', 'next', 'end', 'next']) await post(page, '/api/period/' + p);
  check(await runOut(page, 'final'), `${tag}: the last period ran out by the clock`);
  await page.goto(`${base}/panel#game`); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(500);
  await shot(page, `reopen-${tag}-1-final`);
  const key = page.locator('.g-undo-end');
  check(await key.isVisible() && (await key.innerText()).includes('Uhr korrigieren'), `AC2 ${tag}: the final row offers "Uhr korrigieren"`);
  // Abbrechen changes nothing
  await key.click(); await page.waitForTimeout(200);
  check(JSON.stringify(await dialogs(page)) === JSON.stringify(['dialog dialog-clock dialog-reopen']), `AC2 ${tag}: one tap opens the clock dialog, no question before it (${await dialogs(page)})`);
  await page.locator('.dialog-clock .dialog-actions .btn:not(.btn-blue)').click(); await page.waitForTimeout(200);
  let s = await st(page);
  check(s.phase === 'final' && s.final_reason === 'period_end', `AC2 ${tag}: Abbrechen leaves the final as it was`);
  // the Uhr stellen key opens the same correction
  await page.locator('.tk-setclock').click(); await page.waitForTimeout(200);
  check((await dialogs(page)).join() === 'dialog dialog-clock dialog-reopen', `AC2 ${tag}: the Uhr stellen key opens the correction too`);
  await correct(page, tag);
  s = await st(page);
  check(s.phase === 'game' && s.final_reason === null && Math.abs(s.clock.elapsed - (s.clock.period_length - 5)) < 0.05 && !s.clock.running,
    `AC2 ${tag}: Übernehmen reopened the last period at 0:05 left in one step (phase ${s.phase}, elapsed ${s.clock.elapsed})`);
  check((await dialogs(page)).length === 0, `AC2 ${tag}: no dialog is left open`);
  await shot(page, `reopen-${tag}-3-reopened`);
  await page.locator('.page-game .startstop:not(.vl-run)').click();
  check(await until(async () => (await st(page)).phase === 'final', 8000), `AC2 ${tag}: START plays the 5 s and the period ends again`);
  check(errors.length === 0, `${tag}: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

async function middlePeriod(browser, base) {
  const {ctx, page, errors} = await open(browser, base);
  await post(page, '/api/pregame/begin');
  check(await runOut(page, 'intermission'), 'middle: period 1 ran out by the clock');
  await page.goto(`${base}/panel#game`); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(500);
  await page.locator('.tk-setclock').click(); await page.waitForTimeout(200);
  check((await dialogs(page)).join() === 'dialog dialog-clock dialog-reopen', 'AC2 middle: in the break the Uhr stellen key opens the correction');
  await correct(page, 'middle');
  const s = await st(page);
  check(s.phase === 'game' && s.period === 1 && !s.intermission.active && Math.abs(s.clock.elapsed - (s.clock.period_length - 5)) < 0.05,
    `AC2 middle: period 1 is on again at 0:05 left (phase ${s.phase}, period ${s.period})`);
  await shot(page, 'reopen-middle-3-reopened');
  check(errors.length === 0, `middle: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

async function endGame(browser, base) {
  const {ctx, page, errors} = await open(browser, base);
  await post(page, '/api/pregame/begin');
  await post(page, '/api/score', {team: 'home', delta: 1});
  for (const p of ['end', 'next', 'end', 'next', 'end']) await post(page, '/api/period/' + p);
  await page.goto(`${base}/panel#game`); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(500);
  await page.locator('.g-end').click(); await page.waitForTimeout(200);
  const q = await page.locator('.dialog .dialog-text').innerText();
  check(/nicht mehr korrigieren/.test(q), `AC4: the "Spiel beenden" question says the clock can no longer be corrected ("${q}")`);
  await shot(page, 'reopen-endgame-1-question');
  await page.locator('.dialog .dialog-actions .btn').last().click(); await page.waitForTimeout(400);
  await page.goto(`${base}/panel#game`); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(400);
  check(await page.locator('.g-undo-end').isHidden(), 'AC4: after "Spiel beenden" no "Uhr korrigieren"');
  await page.locator('.tk-setclock').click(); await page.waitForTimeout(200);
  check((await dialogs(page)).length === 0, 'AC4: after "Spiel beenden" the Uhr stellen key opens nothing');
  const s = await st(page);
  check(s.phase === 'final' && s.final_reason === 'end_game', 'AC4: the game stays ended');
  await shot(page, 'reopen-endgame-2-ended');
  check(errors.length === 0, `endgame: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

// Übernehmen without scrolling (#378, coordinator 2026-12-14): the clock dialog, plain Uhr stellen and Uhr korrigieren, at the device
// size, a laptop size and the phone. The Übernehmen key lies fully inside the window and the dialog does not scroll before any tap;
// every key of the dialog stays at least 48 px high; Übernehmen then does its work.
const fit = page => page.evaluate(() => {
  const d = document.querySelector('.dialog-clock'), body = d.querySelector('.dialog-body'), ok = d.querySelector('.dialog-actions .btn-blue');
  const r = ok.getBoundingClientRect(), dr = d.getBoundingClientRect();
  const keys = [...d.querySelectorAll('.keypad .key, .clock-col .btn, .dialog-actions .btn')].map(e => e.getBoundingClientRect().height);
  return {okIn: r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth, dlgIn: dr.top >= 0 && dr.bottom <= innerHeight,
    scroll: body.scrollHeight > body.clientHeight + 1 || body.scrollTop > 0 || document.documentElement.scrollHeight > innerHeight + 1,
    minKey: Math.round(Math.min(...keys)), n: keys.length, okBottom: Math.round(r.bottom), ih: innerHeight};
});

async function dialogFit(browser, base, size, mode) {
  const tag = `${size.w}x${size.h} ${mode}`;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/disco', {active: false});
  await post(page, '/api/pregame/begin');
  if (mode === 'korrigieren') { await post(page, '/api/score', {team: 'home', delta: 1}); for (const p of ['end', 'next', 'end', 'next', 'end']) await post(page, '/api/period/' + p); }
  else await post(page, '/api/clock', {display: '10:00'});
  await page.goto(`${base}/panel#game`); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(400);
  if (mode === 'korrigieren' && size.w > 600) await page.locator('.g-undo-end').click();
  else { await page.locator('.tk-setclock').scrollIntoViewIfNeeded(); await page.locator('.tk-setclock').click(); }
  await page.waitForSelector('.dialog-clock .keypad'); await page.waitForTimeout(300);
  const m = await fit(page);
  check(m.okIn && m.dlgIn && !m.scroll, `fit ${tag}: Übernehmen is fully inside the window without scrolling (${JSON.stringify(m)})`);
  check(m.minKey >= 48, `fit ${tag}: every key of the dialog is at least 48 px high (lowest ${m.minKey} px of ${m.n})`);
  await shot(page, `fit-${size.w}x${size.h}-${mode}`);
  // type 0:05 (counting up: the time played 0:05 as typed; the point is the keys type and Übernehmen applies)
  await page.locator('.dialog-clock .keypad .key', {hasText: /^5$/}).click();
  const typed = await page.evaluate(() => [...document.querySelectorAll('.dialog-clock .clock-digits')].map(e => e.textContent).join(':'));
  await page.locator('.dialog-clock .dialog-actions .btn-blue').click(); await page.waitForTimeout(300);
  const s = await st(page);
  check(typed === '00:05' && (await dialogs(page)).length === 0 && Math.abs(s.clock.seconds - 5) < 0.05 && (mode !== 'korrigieren' || s.phase === 'game'),
    `fit ${tag}: the keys type (${typed}) and Übernehmen applies (phase ${s.phase}, ${s.clock.seconds} s shown)`);
  check(errors.length === 0, `fit ${tag}: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-reopen378-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await lastPeriod(browser, base, false);
    await lastPeriod(browser, base, true);
    await middlePeriod(browser, base);
    await endGame(browser, base);
    for (const size of [{w: 800, h: 480}, {w: 960, h: 540}, {w: 1024, h: 600}, {w: 1280, h: 800}, {w: 390, h: 844}]) {
      for (const mode of ['stellen', 'korrigieren']) await dialogFit(browser, base, size, mode);
    }
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
