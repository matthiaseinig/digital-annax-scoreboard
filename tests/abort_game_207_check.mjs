// "Spiel abbrechen" (#207, #233) in a real browser against `serve --mock` on a private port: the key on the Spiel page (beside the
// clock key) and in the red running-game bar on Start, both behind the question and the hold key. A short press or "Weiterspielen"
// changes nothing; holding the key ends the game and removes it (#233): the state is a fresh game with the idle clock, the panel is on
// Start without the red bar and without a "Spiel fortsetzen" card, the aborted game's journal is kept on the card (the Verlauf of the
// new game is empty). The keys are 55 px or more and inside the window at 1280x800
// and 800x480; on a phone the Spiel page scrolls and the key sits under the team columns (#300), so there it is scrolled to first. "Verwerfen" on Start
// (#233, the saved game mocked): the card only without a game on the board, the request {id, live: false}, warnings, 409.
//   node tests/abort_game_207_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
// The python of the server: $PYTHON, else "python".
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {post, postTo} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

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
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not start');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const getState = page => page.evaluate(() => fetch('/api/state').then(r => r.json()));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

// a running game with a score
async function startGame(page) {
  await post(page, '/api/reset');
  await post(page, '/api/clock/start');
  await post(page, '/api/score', {team: 'home', value: 2});
  await post(page, '/api/score', {team: 'guest', value: 1});
}
// after an abort (#233): GET state has no game, the panel is on Start, no red bar, no "Spiel fortsetzen", the stored game is gone
async function noGame(page, tag, how) {
  const s = await getState(page);
  check(s.phase === 'game' && s.final_reason === null && s.pregame.active && s.home.score === 0 && s.guest.score === 0 && !s.clock.running,
    `${tag}: ${how}: the game is gone, a fresh game is on the board`);
  check(s.idle_clock.active || !s.idle_clock.synced, `${tag}: ${how}: the board shows the idle clock (when the clock is synchronised)`);
  await page.waitForFunction(() => location.hash === '#start', null, {timeout: 3000})
    .then(() => check(true, `${tag}: ${how}: the panel is on Start`), () => check(false, `${tag}: ${how}: the panel is on Start (${page.url()})`));
  await page.waitForSelector('.page-start', {state: 'attached', timeout: 3000});
  await sleep(500);
  check(await page.locator('.resume-running').isHidden(), `${tag}: ${how}: no game bar on Start`);
  check(await page.locator('.resume-card:not(.resume-running):visible').count() === 0, `${tag}: ${how}: no "Spiel fortsetzen" card`);
  const saved = await page.evaluate(() => fetch('/api/game/saved').then(r => r.json()));
  check(saved === null, `${tag}: ${how}: no saved game is offered`);
}

async function hold(page, loc, ms) {
  const b = await loc.boundingBox();
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
  await page.mouse.down();
  await sleep(ms);
  await page.mouse.up();
}

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}});
  const page = await ctx.newPage();
  await page.goto(`${base}/#game`);
  await page.waitForSelector('.page-game', {state: 'attached'});
  await post(page, '/api/reset');
  await sleep(500);
  const key = page.locator('.page-game .g-abort');
  check(await key.isHidden(), `${tag}: no "Spiel abbrechen" key before the faceoff`);
  await startGame(page);
  await key.waitFor({state: 'visible', timeout: 5000});
  if (size.w <= 700) await key.scrollIntoViewIfNeeded();   // #429: a phone scrolls to it; larger screens show it at once
  const box = await key.boundingBox();
  check(box.height >= 55 - 0.5, `${tag}: the key is at least 55 px high (${Math.round(box.height)})`);
  check(box.x >= 0 && box.x + box.width <= size.w && box.y >= 0 && box.y + box.height <= size.h, `${tag}: the key is inside the window`);
  check(await key.evaluate(e => { const r = e.getBoundingClientRect(); return [0.15, 0.5, 0.85].every(f => e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height * f))); }),
    `${tag}: nothing lies on the key`);
  check((await key.innerText()).includes('Spiel abbrechen'), `${tag}: the key says "Spiel abbrechen"`);
  if (size.w === 1280) await shot(page, 'game-1280x800');

  // the question; "Weiterspielen" changes nothing
  await key.click();
  const dlg = page.locator('.dialog-abort');
  await dlg.waitFor({state: 'visible', timeout: 3000});
  check((await dlg.innerText()).includes('Das Spiel wird sofort beendet und entfernt'), `${tag}: the dialog says the game will be removed`);
  if (size.w === 1280) await shot(page, 'confirm-1280x800');
  const holdBtn = dlg.locator('.g-abort-hold');
  const hb = await holdBtn.boundingBox();
  check(hb.height >= 55 - 0.5, `${tag}: the hold key is at least 55 px high (${Math.round(hb.height)})`);
  // a short press and a release before the end change nothing
  await hold(page, holdBtn, 300);
  await sleep(300);
  check((await getState(page)).phase !== 'final', `${tag}: a short press does not abort`);
  await hold(page, holdBtn, 900);
  await sleep(900);
  check((await getState(page)).phase !== 'final', `${tag}: releasing before the hold time does not abort`);
  await dlg.locator('.g-abort-cancel').click();
  await dlg.waitFor({state: 'detached', timeout: 3000});
  check((await getState(page)).phase !== 'final', `${tag}: "Weiterspielen" keeps the game`);

  // dismissing the dialog during a hold never completes it: Escape, the cross, the scrim, "Weiterspielen"
  for (const how of ['Escape', 'cross', 'scrim', 'keep']) {
    await key.click();
    await dlg.waitFor({state: 'visible', timeout: 3000});
    const hbtn = dlg.locator('.g-abort-hold');
    const r = await hbtn.boundingBox();
    await page.mouse.move(r.x + r.width / 2, r.y + r.height / 2);
    await page.mouse.down();
    await sleep(400);
    if (how === 'Escape') await page.keyboard.press('Escape');
    else if (how === 'cross') await dlg.locator('.dialog-x').dispatchEvent('click');
    else if (how === 'scrim') await page.evaluate(() => document.querySelector('.scrim').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})));
    else await dlg.locator('.g-abort-cancel').dispatchEvent('click');
    await dlg.waitFor({state: 'detached', timeout: 3000});
    await sleep(1800);
    await page.mouse.up();
    check((await getState(page)).phase !== 'final', `${tag}: closing the dialog by ${how} during the hold never aborts`);
  }
  // the shutdown and restart dialogs share the hold key: dismissed during a hold, nothing is sent (the requests are stopped here)
  if (size.w === 1280) {
    const sent = [];
    await page.route(/\/api\/system\/(shutdown|restart)$/, r => { if (r.request().method() === 'POST') { sent.push(r.request().url()); r.fulfill({status: 500, body: '{}', contentType: 'application/json'}); } else r.continue(); });
    for (const how of ['Escape', 'cross', 'scrim', 'cancel']) {
      await page.locator('#tabbar .shutdown-btn').click();
      const sd = page.locator('.dialog-shutdown');
      await sd.waitFor({state: 'visible', timeout: 3000});
      const busy = await sd.locator('.hold-btn').first().isDisabled();
      if (busy) await sd.locator('input[type=checkbox]').evaluate(e => e.click()).catch(() => {});
      for (const idx of [0, 1]) {
        if (idx === 1) { await page.locator('#tabbar .shutdown-btn').click(); await sd.waitFor({state: 'visible', timeout: 3000}); if (busy) await sd.locator('input[type=checkbox]').evaluate(e => e.click()).catch(() => {}); }
        const r = await sd.locator('.hold-btn').nth(idx).boundingBox();
        await page.mouse.move(r.x + r.width / 2, r.y + r.height / 2);
        await page.mouse.down();
        await sleep(300);
        if (how === 'Escape') await page.keyboard.press('Escape');
        else if (how === 'cross') await sd.locator('.dialog-x').dispatchEvent('click');
        else if (how === 'scrim') await page.evaluate(() => document.querySelector('.scrim').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})));
        else await sd.locator('.dialog-actions .btn').dispatchEvent('click');
        await sd.waitFor({state: 'detached', timeout: 3000});
        await sleep(1800);
        await page.mouse.up();
      }
    }
    check(sent.length === 0, `${tag}: dismissing the shutdown or restart dialog during a hold sends nothing (${sent.length})`);
    await page.unroute(/\/api\/system\/(shutdown|restart)$/);
  }

  // the hold: the game is aborted and removed (#233), the panel is on Start without a game
  const epoch = (await page.evaluate(() => fetch('/api/journal').then(r => r.json()))).head.epoch;
  await key.click();
  await dlg.waitFor({state: 'visible', timeout: 3000});
  await hold(page, dlg.locator('.g-abort-hold'), 1800);
  await dlg.waitFor({state: 'detached', timeout: 3000});
  await noGame(page, tag, 'the Spiel key');
  if (size.w === 1280) await shot(page, 'aborted-1280x800');
  const j = await page.evaluate(() => fetch('/api/journal').then(r => r.json()));
  check(j.head.epoch > epoch && j.entries.length === 0, `${tag}: the next game has its own, empty journal (the aborted one stays on the card)`);
  const rows = await page.evaluate(() => fetch('/api/history').then(r => r.json()));
  check(!rows.rows.some(r => r.source === 'local'), `${tag}: the Verlauf of the fresh game is empty`);

  // the red bar on Start
  await startGame(page);
  await page.goto(`${base}/#start`);
  const bar = page.locator('.resume-running .g-abort-bar');
  await bar.waitFor({state: 'visible', timeout: 5000});
  const bb = await bar.boundingBox();
  check(bb.height >= 55 - 0.5 && bb.x >= 0 && bb.x + bb.width <= size.w, `${tag}: the bar key is 55 px high and inside the window (${Math.round(bb.height)})`);
  if (size.w === 1280) await shot(page, 'start-bar-1280x800');
  await bar.click();
  const dlg2 = page.locator('.dialog-abort');
  await dlg2.waitFor({state: 'visible', timeout: 3000});
  await dlg2.locator('.g-abort-cancel').click();
  await dlg2.waitFor({state: 'detached', timeout: 3000});
  check((await getState(page)).phase !== 'final', `${tag}: the bar's question can be declined`);
  await bar.click();
  await dlg2.waitFor({state: 'visible', timeout: 3000});
  await hold(page, dlg2.locator('.g-abort-hold'), 1800);
  await dlg2.waitFor({state: 'detached', timeout: 3000});
  await noGame(page, tag, 'the bar key');
  // a fresh Start page after the abort: still nothing to resume
  await page.goto(`${base}/#start`);
  await sleep(800);
  check(await page.locator('.resume-running').isHidden(), `${tag}: a reloaded Start page has no game bar`);
  check(await page.locator('.resume-card:not(.resume-running)').count() === 0, `${tag}: a reloaded Start page offers no saved game`);
  await ctx.close();
}

// "Verwerfen" on Start (#233), the panel side, with the saved game mocked: the card shows only while no game is on the board
// (a live game is removed with "Spiel abbrechen"), the question says the board then shows only the time of day, the request
// states what the question showed ({id, live: false}), warnings of the answer are shown as after the abort, and a 409
// "changed" (a game went live or the save changed since) shows its message and loads the card again.
async function verwerfen(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  await page.goto(`${base}/#game`);
  await post(page, '/api/reset');
  const summary = id => ({id, on_board: false, saved_at: Math.floor(Date.now() / 1000) - 600, preset: 'DEB_SENIOR', preset_label: 'DEB', period: 2,
    periods: 3, phase: 'game', clock: '07:30', home: 2, guest: 1, home_name: 'Heim', guest_name: 'Gast'});
  let offer = {...summary('save-1'), on_board: true}, gets = 0, answer = null;
  const bodies = [];
  await page.route('**/api/game/saved', r => {
    if (r.request().method() === 'GET') { gets++; return r.fulfill(offer ? {json: offer} : {json: null}); }
    bodies.push(JSON.parse(r.request().postData() || 'null'));
    if (answer.json.discarded) offer = null;
    return r.fulfill(answer);
  });
  const card = page.locator('.resume-card:not(.resume-running)');
  const open = async () => { gets = 0; await page.goto(`${base}/#start`); await page.waitForSelector('.page-start', {state: 'attached'}); await sleep(600); };
  await open();
  check(await card.count() === 0 || await card.first().isHidden(), 'Verwerfen: no card for a saved game that is on the board (abort is the way there)');

  offer = summary('save-1');
  answer = {json: {discarded: true, cleared: false, warnings: [{code: 'abort_incomplete', message: 'Nicht alles wurde zurückgesetzt.'}]}};
  await open();
  await card.locator('.resume-discard').waitFor({state: 'visible', timeout: 3000});
  await card.locator('.resume-discard').click();
  const q = page.locator('.dialog-small');
  await q.waitFor({state: 'visible', timeout: 3000});
  const text = await q.innerText();
  check(text.includes('die Tafel zeigt nur noch die Uhrzeit') && !text.includes('Es ist das Spiel auf der Tafel'), `Verwerfen: the question says only the time of day remains (${text.replace(/\s+/g, ' ').slice(0, 120)})`);
  await shot(page, 'verwerfen-question-1280x800');
  await q.locator('.btn-danger').click();
  await sleep(500);
  check(JSON.stringify(bodies[0]) === JSON.stringify({id: 'save-1', live: false}), `Verwerfen: the request states the save's id and live: false (${JSON.stringify(bodies[0])})`);
  check((await page.locator('#toast').innerText()).includes('Nicht alles wurde zurückgesetzt.'), 'Verwerfen: a warning of the answer is shown');
  check(await card.count() === 0, 'Verwerfen: the card is gone');

  offer = summary('save-1');
  answer = {status: 409, json: {detail: {code: 'changed', reason: 'live', message: 'SERVER TEXT'}}};
  await open();
  await card.locator('.resume-discard').click();
  await q.waitFor({state: 'visible', timeout: 3000});
  offer = summary('save-2');           // what the server offers now
  const before = gets;
  await q.locator('.btn-danger').click();
  await sleep(700);
  const toastText = await page.locator('#toast').innerText();
  check(toastText.includes('Inzwischen läuft ein Spiel. Bitte neu laden.') && !toastText.includes('SERVER TEXT'), `Verwerfen: 409 changed shows the panel's own text for its reason (${toastText})`);
  check(gets > before && await card.count() === 1, `Verwerfen: after 409 the card is loaded again (${gets - before} GET, ${await card.count()} card)`);
  await shot(page, 'verwerfen-changed-1280x800');
  await card.locator('.resume-discard').click();
  await q.waitFor({state: 'visible', timeout: 3000});
  answer = {json: {discarded: true, cleared: false}};
  await q.locator('.btn-danger').click();
  await sleep(500);
  check(bodies.at(-1)?.id === 'save-2', `Verwerfen: the next request names the reloaded save (${JSON.stringify(bodies.at(-1))})`);
  await ctx.close();

  // an English panel shows its own text, not the German message meant for API clients
  const ctxEn = await browser.newContext({viewport: {width: 1280, height: 800}});
  const en = await ctxEn.newPage();
  await en.route('**/api/session', async r => { const res = await r.fetch(); r.fulfill({response: res, json: {...(await res.json()), language: 'en'}}); });
  await en.route('**/api/game/saved', r => (r.request().method() === 'GET' ? r.fulfill({json: summary('save-3')})
    : r.fulfill({status: 409, json: {detail: {code: 'changed', reason: 'unsaved', message: 'Auf der Tafel ist nicht das gespeicherte Spiel.'}}})));
  await en.goto(`${base}/#start`);
  const enCard = en.locator('.resume-card:not(.resume-running)');
  await enCard.locator('.resume-discard').waitFor({state: 'visible', timeout: 5000});
  await enCard.locator('.resume-discard').click();
  const qEn = en.locator('.dialog-small');
  await qEn.waitFor({state: 'visible', timeout: 3000});
  await qEn.locator('.btn-danger').click();
  await sleep(600);
  const enToast = await en.locator('#toast').innerText();
  check(enToast.includes('The game on the board is not the saved game. Please reload.'), `Verwerfen: an English panel shows its own text for 409 (${enToast})`);
  // the same for the warning about a test game whose journal could not end (#229), here and after "Abort game"
  const journalError = {code: 'journal_error', message: 'SERVER TEXT'}, advice = 'only while no game is on the board';
  await en.unroute('**/api/game/saved');
  await en.route('**/api/game/saved', r => r.fulfill({json: r.request().method() === 'GET' ? summary('save-4') : {discarded: true, cleared: false, warnings: [journalError]}}));
  await en.reload();
  await enCard.locator('.resume-discard').waitFor({state: 'visible', timeout: 5000});
  await enCard.locator('.resume-discard').click();
  await qEn.locator('.btn-danger').click();
  await sleep(600);
  const enWarn = await en.locator('#toast').innerText();
  check(enWarn.includes(advice) && !enWarn.includes('SERVER TEXT'), `Verwerfen: an English panel shows its own text for journal_error (${enWarn})`);
  await en.route('**/api/game/abort', async r => { const res = await r.fetch(); r.fulfill({response: res, json: {...(await res.json()), warnings: [journalError]}}); });
  await en.goto(`${base}/#game`);
  await startGame(en);
  await en.locator('.page-game .g-abort').click();
  const holdEn = en.locator('.dialog-abort .g-abort-hold');
  await holdEn.waitFor({state: 'visible', timeout: 3000});
  await hold(en, holdEn, 1800);
  await sleep(600);
  const enAbort = await en.locator('#toast').innerText();
  check(enAbort.includes(advice) && !enAbort.includes('SERVER TEXT'), `abort: an English panel shows its own text for journal_error (${enAbort})`);
  await ctxEn.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-abort207-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch();
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) await run(browser, base, size);
    await verwerfen(browser, base);
    await postTo(base, '/api/reset').catch(() => {});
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
