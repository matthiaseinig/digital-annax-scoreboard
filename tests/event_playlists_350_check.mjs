// Issue #350: "Playlisten für Ereignisse" on the Musik tab, in a real browser against `serve --mock` on a private port with the owner's
// real library size (sound_seed_real.mjs), at 800x480 (the device), 1280x800 and the phone width (390x844):
//   AC1  the Musik tab has a labelled button "Playlisten für Ereignisse" (its words visible, not an icon only); it opens #sound/events
//        for the operator without the admin PIN (no PIN pad); a viewer (guest, display) and a trainer session never get the page
//   AC2  one row per event the server knows, in the server's order (an event the server adds, such as #349's, gets a row with a
//        readable name; Sieg, Postgame, Pregame of #349 by name); a playlist or "Nichts" per event is one PUT for that event; shuffle and
//        repeat are one PUT for that playlist and show what the server stored (a list bound to background music shuffles and repeats)
//   AC3  a change shows again after a reload and after a restart of the server over the same data folder
//   no horizontal overflow at any size; Admin > Sounds > Ereignisse shows the same rows (with repeat)
//   node tests/event_playlists_350_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python of the server: $PYTHON.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {ROOT, decorateLibrary, seedRealSize} from './sound_seed_real.mjs';

const require = createRequire(import.meta.url);
const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const SHOTS = opt('--shots');
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const shot = (page, name) => SHOTS && page.screenshot({path: path.join(SHOTS, name + '.png')});

// ---- a server that can be restarted over the same data folder (AC3)
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-evlists350-'));
const port = await freePort();
const base = `http://127.0.0.1:${port}`;
let proc = null;
async function start() {
  proc = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  for (let i = 0; i < 150; i++) { try { if ((await fetch(base + '/api/state')).ok) return; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  throw new Error('server did not start');
}
async function stop() {
  if (!proc) return;
  const p = proc; proc = null;
  const gone = new Promise(r => p.once('exit', r));
  p.kill();
  await gone;
}

async function open(browser, size, {hash = '#sound', role = null, extraEvents = null} = {}) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.panel.soundAdminTab', '"events"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  page.on('pageerror', e => { failures.push('pageerror: ' + e.message); console.error('pageerror', e.message); });
  await decorateLibrary(page);
  if (role) {     // the panel as a viewer or trainer session sees it (the server's refusals are pinned in tests/test_event_playlists_350.py)
    await page.route('**/api/session', async route => { const j = await (await route.fetch()).json(); await route.fulfill({json: {...j, role, admin_until: null}}); });
  }
  if (extraEvents) {    // a newer server with more events (issue #349): the board names them
    await page.route('**/api/sound/board', async route => {
      if (route.request().method() !== 'GET') return route.continue();
      const j = await (await route.fetch()).json();
      for (const ev of extraEvents) j.events[ev] = {playlist_id: null, auto: true, lead_id: null, combo: 'after', gap_ms: 0};
      await route.fulfill({json: j});
    });
  }
  await page.goto(`${base}/panel${hash}`);
  await page.waitForTimeout(400);
  return {ctx, page};
}
const noOverflow = page => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
const rowEvents = page => page.$$eval('.page-ev-lists .ev-row', els => els.map(e => e.dataset.event));
const board = async () => (await fetch(base + '/api/sound/board')).json();
const lists = async () => (await fetch(base + '/api/sound/playlists')).json();

const {chromium} = loadPlaywright();
let browser = null;
try {
  await start();
  await seedRealSize(base);
  await fetch(base + '/api/admin/lock', {method: 'POST'});
  browser = await chromium.launch({headless: true});

  // ---- AC1: the entry on the Musik tab, at every size, for the operator without the PIN
  for (const [tag, size] of [['800x480', {w: 800, h: 480}], ['1280x800', {w: 1280, h: 800}], ['phone', {w: 390, h: 844}]]) {
    const {ctx, page} = await open(browser, size);
    await page.waitForSelector('.page-sound');
    const btn = page.locator('.page-sound .ev-lists-open');
    check(await btn.count() === 1, `${tag}: the Musik tab has the entry`);
    const text = (await btn.innerText()).replace(/\s+/g, ' ').trim();
    check(text === 'Playlisten für Ereignisse', `${tag}: the entry reads "Playlisten für Ereignisse" (${JSON.stringify(text)})`);
    const box = await btn.boundingBox();
    check(!!box && box.x >= 0 && box.x + box.width <= size.w + 1 && box.height >= 44, `${tag}: the entry is on screen and large enough to tap (${JSON.stringify(box)})`);
    const visible = await page.evaluate(() => { const s = document.querySelector('.ev-lists-open span:not(.icon)'); return !!s && getComputedStyle(s).display !== 'none' && s.getBoundingClientRect().width > 20; });
    check(visible, `${tag}: its words are shown, not an icon only`);
    check(await noOverflow(page), `${tag}: Musik tab without horizontal overflow`);
    await shot(page, `musik-${tag}`);
    await btn.click();
    check(await until(() => page.evaluate(() => location.hash === '#sound/events')), `${tag}: a tap opens #sound/events`);
    await page.waitForSelector('.page-ev-lists .ev-row', {timeout: 5000}).catch(() => {});
    check(await page.locator('.page-pin').count() === 0, `${tag}: no PIN pad for the operator`);
    check((await page.locator('.page-ev-lists h1').innerText()).trim() === 'Playlisten für Ereignisse', `${tag}: the page is titled "Playlisten für Ereignisse"`);
    const order = Object.keys((await board()).events);
    check(JSON.stringify(await rowEvents(page)) === JSON.stringify(order), `${tag}: one row per server event in the server's order (${order.length})`);
    check(await page.locator('.page-ev-lists .ev-delay').count() === 0 || await page.locator('.page-ev-lists .ev-delay').isHidden(), `${tag}: the admin-only stoppage delay is left out`);
    check(await noOverflow(page), `${tag}: the page without horizontal overflow`);
    await shot(page, `events-${tag}`);
    await page.locator('.page-ev-lists .page-head .btn').click();
    check(await until(() => page.evaluate(() => location.hash === '#sound')), `${tag}: back leads to the Musik tab`);
    await ctx.close();
  }

  // ---- AC1 roles: a viewer and a trainer session never get the page
  for (const role of ['viewer', 'trainer']) {
    const {ctx, page} = await open(browser, {w: 800, h: 480}, {hash: '#sound/events', role});
    await page.waitForTimeout(600);
    check(await page.locator('.page-ev-lists').count() === 0 && await page.locator('.ev-lists-open').count() === 0, `${role}: neither the page nor the entry`);
    await ctx.close();
  }

  // ---- AC2 and AC3: the calls, the reload, the restart
  {
    const {ctx, page} = await open(browser, {w: 800, h: 480}, {hash: '#sound/events'});
    await page.waitForSelector('.page-ev-lists .ev-row');
    const reqs = [];
    page.on('request', r => { if (r.method() === 'PUT') reqs.push({u: new URL(r.url()).pathname, body: r.postData()}); });
    const row = ev => page.locator(`.page-ev-lists .ev-row[data-event="${ev}"]`);
    // a playlist for Spielunterbrechung (stoppage) that it does not play yet
    const target = (await lists()).find(p => p.name === 'Einlauf');
    check(!!target && (await board()).events.stoppage.playlist_id !== target.id, 'the chosen list is not bound to the event before');
    await row('stoppage').locator('.ev-picker').first().click();
    await page.waitForSelector('.pl-sheet');
    await shot(page, 'events-picker-800x480');
    await page.locator(`.pl-sheet .pl-sheet-row[data-id="${target.id}"]`).click();
    check(await until(async () => (await board()).events.stoppage.playlist_id === target.id), 'choosing a playlist binds it on the server');
    check(reqs.length === 1 && reqs[0].u === '/api/sound/events/stoppage', `a choice is one PUT for that event (${JSON.stringify(reqs.map(r => r.u))})`);
    // the server gives a list bound to background music shuffle and repeat (issue #349): the row's switches show what it stored
    const bound = (await lists()).find(p => p.id === target.id);
    check(await until(async () => await row('stoppage').locator('.ev-shuffle input').isChecked() === bound.shuffle
      && await row('stoppage').locator('.ev-repeat input').isChecked() === bound.repeat), `after the choice the switches show the server's shuffle and repeat (${bound.shuffle}, ${bound.repeat})`);
    check(await until(async () => (await row('stoppage').innerText()).includes('„Einlauf“')), 'the row shows the chosen playlist at once');
    // shuffle and repeat of that playlist
    reqs.length = 0;
    const before = (await lists()).find(p => p.id === target.id);
    await row('stoppage').locator('.ev-shuffle').click();
    check(await until(async () => (await lists()).find(p => p.id === target.id).shuffle === !before.shuffle), 'the shuffle switch changes the playlist');
    await row('stoppage').locator('.ev-repeat').click();
    check(await until(async () => (await lists()).find(p => p.id === target.id).repeat === !before.repeat), 'the repeat switch changes the playlist');
    check(reqs.length === 2 && reqs.every(r => r.u === `/api/sound/playlists/${target.id}`) && JSON.parse(reqs[0].body).shuffle !== undefined && JSON.parse(reqs[1].body).repeat !== undefined,
      `shuffle and repeat are one PUT each for that playlist (${JSON.stringify(reqs)})`);
    // "Nichts" for Tor Gast
    reqs.length = 0;
    await row('goal_guest').locator('.ev-picker').first().click();
    await page.waitForSelector('.pl-sheet');
    await page.locator('.pl-sheet .pl-sheet-row[data-id=""]').click();
    check(await until(async () => (await board()).events.goal_guest.playlist_id === null), '"Nichts" unbinds the event on the server');
    check(reqs.length === 1 && reqs[0].u === '/api/sound/events/goal_guest' && JSON.parse(reqs[0].body).playlist_id === null, 'that is one PUT with playlist_id null');
    check((await row('goal_guest').innerText()).includes('spielt nichts'), 'the row says in words that nothing plays');
    await shot(page, 'events-changed-800x480');
    // AC3: a reload, then a restart over the same data folder
    const expect = {shuffle: !before.shuffle, repeat: !before.repeat};
    const shown = async () => ({
      list: (await row('stoppage').innerText()).includes('„Einlauf“'),
      none: (await row('goal_guest').innerText()).includes('spielt nichts'),
      shuffle: await row('stoppage').locator('.ev-shuffle input').isChecked(),
      repeat: await row('stoppage').locator('.ev-repeat input').isChecked(),
    });
    await page.reload();
    await page.waitForSelector('.page-ev-lists .ev-row');
    let s = await shown();
    check(s.list && s.none && s.shuffle === expect.shuffle && s.repeat === expect.repeat, `after a reload the page shows the choices (${JSON.stringify(s)})`);
    await stop();
    await start();
    await page.reload();
    await page.waitForSelector('.page-ev-lists .ev-row');
    s = await shown();
    check(s.list && s.none && s.shuffle === expect.shuffle && s.repeat === expect.repeat, `after a server restart the page shows the choices (${JSON.stringify(s)})`);
    await ctx.close();
  }

  // ---- AC2: Sieg, Postgame and Pregame (issue #349) have their rows and words; an event a later server adds gets a row too
  {
    const {ctx, page} = await open(browser, {w: 800, h: 480}, {hash: '#sound/events', extraEvents: ['future_event']});
    await page.waitForSelector('.page-ev-lists .ev-row');
    const evs = await rowEvents(page);
    const names = {};
    for (const ev of ['game_win', 'postgame', 'pregame', 'future_event']) names[ev] = evs.includes(ev) ? (await page.locator(`.page-ev-lists .ev-row[data-event="${ev}"] .ev-name strong`).innerText()).trim() : null;
    check(names.game_win === 'Sieg' && names.postgame === 'Postgame' && names.pregame === 'Pregame', `Sieg, Postgame and Pregame have rows with their names (${JSON.stringify(names)})`);
    check(names.future_event === 'Future event' && evs.indexOf('future_event') === evs.length - 1, `an event a later server adds gets a row with a readable name (${evs.join(',')})`);
    const text = await page.locator('.page-ev-lists').innerText();
    check(!/sound\.ev(Say|Hint)?\./.test(text), 'no raw translation key on the page');
    const win = await page.locator('.page-ev-lists .ev-row[data-event="game_win"]').innerText();
    check(win.includes('Spielende'), 'Sieg without a list says that a win then plays the Spielende list');
    await page.evaluate(() => document.querySelector('.page-ev-lists .ev-row[data-event="game_win"]').scrollIntoView({block: 'start'}));
    await page.waitForTimeout(200);
    await shot(page, 'events-349-800x480');
    await ctx.close();
  }

  // ---- phone width, the page with its rows
  {
    const {ctx, page} = await open(browser, {w: 390, h: 844}, {hash: '#sound/events'});
    await page.waitForSelector('.page-ev-lists .ev-row');
    check(await noOverflow(page), 'phone: the page without horizontal overflow');
    await shot(page, 'events-phone-rows');
    await ctx.close();
  }

  // ---- Admin > Sounds > Ereignisse: the same rows, with repeat
  {
    const {ctx, page} = await open(browser, {w: 800, h: 480}, {hash: '#more'});
    await page.evaluate(() => fetch('/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})}));
    await page.evaluate(() => { location.hash = '#admin/sounds'; });
    await page.reload();
    await page.waitForSelector('.sd-body .ev-row');
    check(JSON.stringify(await page.$$eval('.sd-body .ev-row', els => els.map(e => e.dataset.event))) === JSON.stringify(Object.keys((await board()).events)), 'admin: the same rows in the same order');
    check(await page.locator('.sd-body .ev-row .ev-repeat').count() > 0, 'admin: the rows have the repeat switch');
    check(await until(async () => !(await page.locator('.sd-body .ev-delay').isHidden())), 'admin: the stoppage delay is still there');
    await shot(page, 'admin-events-800x480');
    await ctx.close();
  }
} catch (e) {
  failures.push('crash: ' + (e.stack || e));
  console.error(e);
} finally {
  if (browser) await browser.close();
  await stop();
  fs.rmSync(data, {recursive: true, force: true});
}
console.log(failures.length ? `\n${failures.length} FAILED` : '\nall ok');
process.exit(failures.length ? 1 : 0);
