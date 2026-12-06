// "Spiel abbrechen" (#207) in a real browser against `serve --mock` on a private port: the key on the Spiel page (beside the clock
// key) and in the red running-game bar on Start, both behind the question and the hold key. A short press or "Weiterspielen" changes
// nothing; holding the key ends the game as aborted: the state, the "Abgebrochen" label, the score kept, "Neues Spiel" offered,
// the Verlauf mark. The keys are 55 px or more and inside the window at 1280x800, 800x480 and a phone.
//   node tests/abort_game_207_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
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
  const key = page.locator('.tk-ctl .g-abort');
  check(await key.isHidden(), `${tag}: no "Spiel abbrechen" key before the faceoff`);
  await startGame(page);
  await key.waitFor({state: 'visible', timeout: 5000});
  const box = await key.boundingBox();
  check(box.height >= 55 - 0.5, `${tag}: the key is at least 55 px high (${Math.round(box.height)})`);
  check(box.x >= 0 && box.x + box.width <= size.w && box.y >= 0 && box.y + box.height <= size.h, `${tag}: the key is inside the window`);
  check((await key.innerText()).includes('Spiel abbrechen'), `${tag}: the key says "Spiel abbrechen"`);
  if (size.w === 1280) await shot(page, 'game-1280x800');

  // the question; "Weiterspielen" changes nothing
  await key.click();
  const dlg = page.locator('.dialog-abort');
  await dlg.waitFor({state: 'visible', timeout: 3000});
  check((await dlg.innerText()).includes('Das Spiel endet sofort als abgebrochen. Stand und Verlauf bleiben gespeichert.'), `${tag}: the dialog asks the question`);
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

  // the hold: aborted, score kept, "Abgebrochen", Neues Spiel
  await key.click();
  await dlg.waitFor({state: 'visible', timeout: 3000});
  await hold(page, dlg.locator('.g-abort-hold'), 1800);
  await dlg.waitFor({state: 'detached', timeout: 3000});
  const s = await getState(page);
  check(s.phase === 'final' && s.final_reason === 'aborted' && s.home.score === 2 && s.guest.score === 1 && !s.clock.running, `${tag}: the hold aborts the game, the score stays, the clock is stopped`);
  await page.waitForSelector('.g-post-label', {state: 'visible', timeout: 3000});
  check((await page.locator('.g-post-label').textContent()).trim() === 'Abgebrochen', `${tag}: the final screen says "Abgebrochen"`);
  check(await key.isHidden(), `${tag}: the key is gone after the abort`);
  check(await page.locator('.g-post-new').isVisible(), `${tag}: "Neues Spiel" is offered`);
  if (size.w === 1280) await shot(page, 'final-1280x800');

  // the Verlauf mark (the local journal row of the game end)
  const rows = await page.evaluate(() => fetch('/api/history').then(r => r.json()));
  check(rows.rows.some(r => r.kind === 'end' && r.reason === 'aborted'), `${tag}: the Verlauf has the aborted game end`);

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
  check((await getState(page)).final_reason === 'aborted', `${tag}: the bar's hold aborts the game`);
  await page.waitForFunction(() => document.querySelector('.resume-running strong')?.textContent === 'Abgebrochen', null, {timeout: 3000})
    .then(() => check(true, `${tag}: the bar names the game "Abgebrochen" and offers no abort`), () => check(false, `${tag}: the bar names the game "Abgebrochen"`));
  check(await page.locator('.resume-running .g-abort-bar').isHidden(), `${tag}: no abort key on an aborted game`);
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-abort207-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch();
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) await run(browser, base, size);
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
