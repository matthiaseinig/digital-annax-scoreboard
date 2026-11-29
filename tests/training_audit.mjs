// Training mit Wechselhupe (#110): the mode card ("1 Spielabschnitt", quick picks 20/30/45/60) and, on the running Spiel page,
// the "Dauer und Hupe" dialog (duration and horn interval) at 1280x800 and 800x480. Starts a mock server on TRAIN_PORT.
//   NODE_PATH=... PYTHON=... node tests/training_audit.mjs     Exit code 1 on any FAIL line or a thrown error.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
const require = createRequire(import.meta.url);
const {chromium} = require('playwright');
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const port = Number(process.env.TRAIN_PORT || 8841), base = `http://127.0.0.1:${port}`;
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'train110-'));
const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')], {cwd: ROOT, stdio: 'ignore'});
let fail = 0, browser = null;
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fail++; };
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch {} await new Promise(r => setTimeout(r, 500)); }
  browser = await chromium.launch();
  for (const [w, h] of [[1280, 800], [800, 480]]) {
    const page = await browser.newPage({viewport: {width: w, height: h}});
    await page.goto(base + '/panel#start'); await page.waitForSelector('.training-min'); await page.waitForTimeout(500);
    const tile = await page.locator('.training-cell .tile').innerText();
    ok(/1 Spielabschnitt/.test(tile) && !/Min/.test(tile.split('\n')[1] || ''), `${w}x${h} card wording: ${JSON.stringify(tile.split('\n').slice(0, 3))}`);
    const chips = await page.locator('.training-min').allInnerTexts();
    ok(chips.join('|') === '20 Min|30 Min|45 Min|60 Min', `${w}x${h} chips ${chips}`);
    const bb = await page.locator('.training-cell').boundingBox();
    ok(bb.width > 0 && bb.height > 0, `${w}x${h} cell rendered (the Start page scrolls on small windows)`);
    await page.locator('.training-min', {hasText: '30 Min'}).click();
    await page.waitForTimeout(600); await fetch(base + '/api/pregame/begin', {method: 'POST', headers: {'content-type': 'application/json'}, body: '{}'}); await page.waitForSelector('.g-training:not([hidden])');
    let st = await (await fetch(base + '/api/state')).json();
    ok(st.preset === 'TRAINING' && st.clock.period_length === 1800, `${w}x${h} 30 min started: ${st.clock.period_length}`);
    const b = await page.locator('.g-training').boundingBox();
    const sc = await page.locator('.tk-setclock').boundingBox();
    ok(b.y + b.height <= h && b.x >= 0 && b.x + b.width <= w, `${w}x${h} Dauer-Button inside window`);
    const ov = !(b.x + b.width <= sc.x || sc.x + sc.width <= b.x || b.y + b.height <= sc.y || sc.y + sc.height <= b.y);
    ok(!ov, `${w}x${h} no overlap with the clock button`);
    // the untouched game keeps "Zurück ins Pregame" next to the training button (both inside the window, not overlapping)
    const gmb = page.locator('.g-gamemode');
    ok(await gmb.isVisible() && /Zurück ins Pregame/.test(await gmb.innerText()), `${w}x${h} untouched training Spiel page shows Zurück ins Pregame`);
    const gb = await gmb.boundingBox();
    ok(gb.x >= 0 && gb.x + gb.width <= w && gb.y + gb.height <= h && (gb.x + gb.width <= b.x || b.x + b.width <= gb.x || gb.y + gb.height <= b.y || b.y + b.height <= gb.y), `${w}x${h} Zurück ins Pregame inside window, no overlap with Dauer und Hupe`);
    await page.locator('.g-training').click();
    await page.locator('.dialog-train .train-chips .seg', {hasText: '45 Min'}).click();
    await page.locator('.dialog-train .stepper', {hasText: 'Wechselhupe'}).locator('.stepper-btn').last().click();
    await page.waitForTimeout(900);
    st = await (await fetch(base + '/api/state')).json();
    ok(st.clock.period_length === 2700 && st.horns.shift_interval_s === 70, `${w}x${h} dialog: ${st.clock.period_length} s, horn ${st.horns.shift_interval_s}`);
    await page.locator('.dialog-train .btn-blue').click();
    await fetch(base + '/api/clock/toggle', {method: 'POST', headers: {'content-type': 'application/json'}, body: '{}'}); await page.waitForTimeout(1500);
    ok(!(await page.locator('.g-gamemode').isVisible()) && await page.locator('.g-training').isVisible(), `${w}x${h} played training: Dauer und Hupe replaces Spielmodus ändern`);
    await fetch(base + '/api/clock/toggle', {method: 'POST', headers: {'content-type': 'application/json'}, body: '{}'});
    // #114: a chip at or below the played time asks before it ends the training; a longer one needs no confirm
    const post = (u, b) => fetch(base + u, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(b)});
    await post('/api/clock', {display: '10:00'});         // 45 min length: 35 min played
    await page.waitForTimeout(600);
    await page.locator('.g-training').click();
    await page.locator('.dialog-train .train-chips .seg', {hasText: '20 Min'}).click();
    await page.locator('.dialog-small .btn-danger').waitFor({timeout: 3000});
    await page.locator('.dialog-small .btn-large').first().click();       // cancel
    await page.waitForTimeout(600);
    st = await (await fetch(base + '/api/state')).json();
    ok(st.phase === 'game' && st.clock.period_length === 2700, `${w}x${h} shrink below played, cancelled: ${st.phase} ${st.clock.period_length}`);
    // the cancel puts the chip and the stepper back to the previous length (trainingmode.js: minutes.set(back); mark(back))
    const sel = await page.locator('.dialog-train .train-chips .seg.selected').allInnerTexts();
    const stepTxt = await page.locator('.dialog-train .stepper', {hasText: 'Dauer'}).locator('.stepper-value').innerText();
    ok(sel.join('|') === '45 Min' && stepTxt === '45', `${w}x${h} cancelled shrink restores chip and stepper: chip ${JSON.stringify(sel)}, stepper ${stepTxt}`);
    await page.locator('.dialog-train .train-chips .seg', {hasText: '60 Min'}).click();
    await page.waitForTimeout(900);
    st = await (await fetch(base + '/api/state')).json();
    ok(await page.locator('.dialog-small').count() === 0 && st.clock.period_length === 3600, `${w}x${h} longer length: no confirm, ${st.clock.period_length}`);
    await page.locator('.dialog-train .train-chips .seg', {hasText: '20 Min'}).click();
    await page.locator('.dialog-small .btn-danger').click();               // confirm
    await page.waitForTimeout(600);
    st = await (await fetch(base + '/api/state')).json();
    ok(st.phase === 'final' && st.clock.period_length === 1200, `${w}x${h} shrink below played, confirmed: ${st.phase} ${st.clock.period_length}`);
    // a training overtime does not end at a short length (the server only changes the saved regular length): no question
    await page.locator('.dialog-train .btn-blue').click();   // Fertig
    await post('/api/game/overtime', {minutes: 10, sudden_death: false});
    await post('/api/clock', {display: '05:00'});          // 5 min of the 10 min overtime played
    await page.waitForTimeout(600);
    await page.locator('.g-training').click();
    await page.locator('.dialog-train .stepper', {hasText: 'Dauer'}).locator('.stepper-btn').first().click();   // 10 -> 5 min = the played time
    await page.waitForTimeout(900);
    st = await (await fetch(base + '/api/state')).json();
    ok(await page.locator('.dialog-small').count() === 0 && st.phase === 'game' && st.overtime.active, `${w}x${h} overtime: shrink to the played time asks nothing, ends nothing: ${st.phase}`);
    await page.close();
    await fetch(base + '/api/reset', {method: 'POST', headers: {'content-type': 'application/json'}, body: '{}'});
  }
  {   // a count-up clock never ends the period either: a chip at or below the played time asks nothing
    const page = await browser.newPage({viewport: {width: 1280, height: 800}});
    const post = (u, b) => fetch(base + u, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(b)});
    await page.goto(base + '/panel#start'); await page.waitForSelector('.training-min'); await page.waitForTimeout(500);
    await page.locator('.training-min', {hasText: '45 Min'}).click();
    await page.waitForTimeout(600); await post('/api/pregame/begin', {}); await page.waitForSelector('.g-training:not([hidden])');
    await post('/api/clock', {count_down: false}); await post('/api/clock', {display: '30:00'});
    await page.waitForTimeout(600);
    let st = await (await fetch(base + '/api/state')).json();
    ok(!st.clock.count_down && st.clock.elapsed >= 1799, `count-up clock, 30 min played: ${st.clock.count_down} ${st.clock.elapsed}`);
    await page.locator('.g-training').click();
    await page.locator('.dialog-train .train-chips .seg', {hasText: '20 Min'}).click();
    await page.waitForTimeout(900);
    st = await (await fetch(base + '/api/state')).json();
    ok(await page.locator('.dialog-small').count() === 0 && st.phase === 'game', `count-up: shrink below played asks nothing, ends nothing: ${st.phase}`);
    await page.close();
  }
  await browser.close(); browser = null;
} catch (e) { console.log('FAIL error: ' + (e && e.stack || e)); fail++; }
finally { if (browser) await browser.close().catch(() => {}); srv.kill('SIGTERM'); fs.rmSync(data, {recursive: true, force: true}); }
process.exit(fail ? 1 : 0);
