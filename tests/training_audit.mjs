// Training mit Wechselhupe (#110): the mode card ("1 Spielabschnitt", quick picks 20/30/45/60) and, on the running Spiel page,
// the "Dauer und Hupe" dialog (duration and horn interval) at 1280x800 and 800x480. Also the card's own time (#163): any duration in
// 1 minute steps and the horn interval, nothing before "Training starten". Starts a mock server on TRAIN_PORT. --shots DIR: screenshots.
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
const SHOTS = process.argv.includes('--shots') ? process.argv[process.argv.indexOf('--shots') + 1] : null;
if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fail++; };
/** The fifth button of the card: "Eigene Zeit wählen" (#163). Leaves the board reset and the page on Start. */
async function ownTime(page, w, h) {
  const tag = `${w}x${h} own time: `, get = async () => (await fetch(base + '/api/state')).json();
  const posts = [];
  const seen = r => { if (r.method() !== 'GET') posts.push(new URL(r.url()).pathname); };
  page.on('request', seen);
  const dlg = page.locator('.dialog-train-own'), row = label => dlg.locator('.stepper', {hasText: label});
  const press = async (label, text, n) => { for (let i = 0; i < n; i++) await row(label).locator('.stepper-btn', {hasText: new RegExp('^' + text.replace('+', '\\+') + '$')}).click(); };
  const shown = async () => [await row('Dauer').locator('.stepper-value').innerText(), await row('Wechselhupe').locator('.stepper-value').innerText()].join('|');
  const own = page.locator('.training-minutes .training-own');
  await own.scrollIntoViewIfNeeded();
  ok(await own.innerText() === '' && await own.locator('svg').count() === 1 && await own.getAttribute('aria-label') === 'Eigene Zeit wählen', tag + 'an icon with a name');
  const boxes = await page.evaluate(() => [...document.querySelectorAll('.training-minutes .btn')].map(e => { const r = e.getBoundingClientRect(); return {l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height, cut: e.scrollWidth > e.clientWidth + 1}; }));
  // the rectangles of the card's text (title and lines), line by line: the own-time button must not cover any of them
  const texts = await page.evaluate(() => { const out = [], tile = document.querySelector('.training-cell .tile'), walk = document.createTreeWalker(tile, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) { if (!n.textContent.trim()) continue; const rg = document.createRange(); rg.selectNodeContents(n); for (const r of rg.getClientRects()) out.push({l: r.left, r: r.right, t: r.top, b: r.bottom}); } return out; });
  const apart = (a, b) => a.r <= b.l + 0.5 || b.r <= a.l + 0.5 || a.b <= b.t + 0.5 || b.b <= a.t + 0.5;
  const small = w <= 900 && h <= 560;     // 800x480: the card is too narrow for five buttons in a row, the own time sits in the tile (55x55, beside its lines)
  ok(boxes.length === 5 && boxes.every(b => b.w >= 54.5 && !b.cut) && boxes.every((b, i) => b.h >= (small && i === 4 ? 54.5 : 69.5)),
    tag + `five buttons, at least 55 px wide, 70 px high (the own time 55 px at 800x480 only) (${boxes.map(b => Math.round(b.w) + 'x' + Math.round(b.h) + (b.cut ? '!' : '')).join(', ')})`);
  ok(boxes.every((b, i) => boxes.every((c, j) => j <= i || apart(b, c))) && boxes.slice(0, 4).every((b, i) => !i || b.t > boxes[i - 1].t + 1 || b.l - boxes[i - 1].r >= 7.5),
    tag + 'no button over another, 8 px apart');
  ok(texts.length > 0 && texts.every(tx => boxes.every(b => apart(tx, b))), tag + `no button covers the card's text (${texts.length} text boxes)`);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `start-${w}x${h}.png`)});
  const before = await get();
  posts.length = 0;

  // cancel, ✕ and a tap beside the dialog start nothing
  for (const leave of [() => dlg.locator('.btn-large', {hasText: 'Abbrechen'}).click(), () => dlg.locator('.dialog-x').click(), () => page.mouse.click(4, h - 4)]) {
    await own.click();
    await press('Dauer', '−5', 2); await press('Wechselhupe', '+', 2);
    await leave();
    await dlg.waitFor({state: 'detached'});
  }
  await page.waitForTimeout(500);
  const after = await get();
  ok(posts.length === 0 && after.preset === before.preset && after.clock.period_length === before.clock.period_length && after.horns.shift_interval_s === before.horns.shift_interval_s
    && page.url().endsWith('#start'), tag + `cancelled three times: nothing sent, nothing changed (${posts.join(' ')})`);

  // the whole range of the server in steps of one minute, and of the horn interval
  await own.click();
  ok(await shown() === '60|60 s', tag + `opens with the mode's own values again (${await shown()})`);
  await press('Dauer', '−5', 13); ok((await shown()).startsWith('1|'), tag + `down to 1 minute (${await shown()})`);
  await press('Dauer', '+', 1); ok((await shown()).startsWith('2|'), tag + 'up by 1 minute');
  await press('Dauer', '+5', 18); ok((await shown()).startsWith('90|'), tag + `up to 90 minutes (${await shown()})`);
  await press('Wechselhupe', '−', 6); ok((await shown()).endsWith('|10 s'), tag + `horn down to 10 s (${await shown()})`);
  await dlg.locator('.train-chips .seg', {hasText: '45 Min'}).click();
  ok((await shown()).startsWith('45|') && (await dlg.locator('.seg.selected').allInnerTexts()).join() === '45 Min', tag + 'a typical duration is one tap');
  await press('Dauer', '−5', 1); await press('Dauer', '−', 3); await press('Wechselhupe', '+', 8);
  ok(await shown() === '37|90 s' && await dlg.locator('.seg.selected').count() === 0, tag + `37 min, every 90 s (${await shown()})`);
  const fit = await dlg.evaluate(e => { const b = e.querySelector('.dialog-body'), r = e.getBoundingClientRect(); return {scroll: b.scrollHeight - b.clientHeight, side: b.scrollWidth - b.clientWidth, top: r.top, bottom: innerHeight - r.bottom, small: [...e.querySelectorAll('button')].map(x => x.getBoundingClientRect()).filter(x => x.width < 54.5 || x.height < 54.5).length}; });
  ok(fit.scroll <= 1 && fit.side <= 1 && fit.top >= 0 && fit.bottom >= 0 && fit.small === 0, tag + `the dialog is whole, no scrolling, every button at least 55 px (${JSON.stringify(fit)})`);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `training-dialog-${w}x${h}.png`)});
  posts.length = 0;
  await dlg.locator('.btn-primary', {hasText: 'Training starten'}).click();
  await page.waitForFunction(() => location.hash === '#game' && !document.querySelector('.dialog-train-own'));
  await page.waitForTimeout(600);
  let st = await get();
  ok(st.preset === 'TRAINING' && st.clock.period_length === 37 * 60 && st.horns.shift_interval_s === 90 && st.horns.shift_enabled, tag + `started: ${st.preset}, ${st.clock.period_length} s, horn every ${st.horns.shift_interval_s} s`);
  ok(posts.filter(p => p === '/api/preset').length === 1, tag + 'started once');
  await post('/api/pregame/begin', {}); await post('/api/clock/toggle', {}); await page.waitForTimeout(400);
  st = await get();
  ok(st.clock.running && st.clock.period_length === 37 * 60 && st.horns.shift_interval_s === 90, tag + 'both values are still there when the clock runs');
  await page.waitForTimeout(1000); await post('/api/clock/toggle', {});

  // over a played game it asks first; "no" keeps the game and the dialog
  await page.evaluate(() => { location.hash = '#start'; });
  await own.click(); await press('Dauer', '−5', 1);
  await dlg.locator('.btn-primary').click();
  await page.locator('.dialog-small .btn-large', {hasText: 'Abbrechen'}).click();
  st = await get();
  ok(await dlg.count() === 1 && (await shown()).startsWith('55|') && st.clock.period_length === 37 * 60 && await dlg.locator('.btn-primary').isEnabled(), tag + 'a game on the board: asked, refused, nothing started, the dialog keeps its values');
  await dlg.locator('.dialog-x').click();
  await post('/api/reset', {});

  // the server does not take a value: the training runs, the panel says what is missing; a mode that cannot start is no start
  const toastText = () => page.evaluate(() => { const e = document.querySelector('#toast'); return e.hidden ? '' : e.textContent; });
  const broken = u => page.route('**' + u, r => r.fulfill({status: 500, json: {detail: 'x'}}));
  await broken('/api/horns'); await broken('/api/settings');
  await page.evaluate(() => { location.hash = '#start'; });
  await own.click(); await press('Dauer', '−5', 1); await press('Wechselhupe', '+', 1); await dlg.locator('.btn-primary').click();
  await page.waitForFunction(() => location.hash === '#game' && !document.querySelector('#toast').hidden);
  ok(/55 Min/.test(await toastText()) && /70 s/.test(await toastText()), tag + `both refused values are named (${await toastText()})`);
  await page.unroute('**/api/horns'); await page.unroute('**/api/settings');
  await broken('/api/preset');
  await page.evaluate(() => { location.hash = '#start'; });
  await own.click(); await dlg.locator('.btn-primary').click(); await page.waitForTimeout(500);
  ok(await dlg.count() === 1 && page.url().endsWith('#start') && await toastText() !== '', tag + `the mode itself failed: said so, the dialog stays (${await toastText()})`);
  await page.unroute('**/api/preset');
  await dlg.locator('.dialog-x').click();
  await post('/api/reset', {});
  page.off('request', seen);
  await page.evaluate(() => { location.hash = '#start'; });
  await page.waitForTimeout(300);
}
const post = (u, b) => fetch(base + u, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(b)});
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch {} await new Promise(r => setTimeout(r, 500)); }
  browser = await chromium.launch();
  for (const [w, h] of [[1280, 800], [800, 480]]) {
    const page = await browser.newPage({viewport: {width: w, height: h}});
    await page.goto(base + '/panel#start'); await page.waitForSelector('.training-min'); await page.waitForTimeout(500);
    const tile = await page.locator('.training-cell .tile').innerText();
    ok(/1 Spielabschnitt/.test(tile) && !/Min/.test(tile.split('\n')[1] || ''), `${w}x${h} card wording: ${JSON.stringify(tile.split('\n').slice(0, 3))}`);
    const chips = await page.locator('.training-min').allInnerTexts();
    ok(chips.join('|') === '20 Min|27 Min|30 Min|45 Min', `${w}x${h} chips ${chips}`);
    const bb = await page.locator('.training-cell').boundingBox();
    ok(bb.width > 0 && bb.height > 0, `${w}x${h} cell rendered (the Start page scrolls on small windows)`);
    await ownTime(page, w, h);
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
    await page.locator('.dialog-train .stepper', {hasText: 'Dauer'}).locator('button', {hasText: '+5'}).click();   // 45 -> 50: longer, no chip for it
    await page.waitForTimeout(900);
    st = await (await fetch(base + '/api/state')).json();
    ok(await page.locator('.dialog-small').count() === 0 && st.clock.period_length === 3000, `${w}x${h} longer length: no confirm, ${st.clock.period_length}`);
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
