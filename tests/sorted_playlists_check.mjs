// Issue #164: every playlist picker lists the playlists sorted (German collation, case-insensitive, numbers natural), in a real
// browser against `serve --mock` on a private port, with playlists created in unsorted order (umlauts, numbers, mixed case):
//   the Musik page picker and its "Playlists verwalten" list, the pregame picker, the trainer picker, the admin Sounds playlists tab
//   and its event selects. The remembered playlist stays selected.
//   node tests/sorted_playlists_check.mjs [--url http://127.0.0.1:PORT]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

// created in this (unsorted) order; Pause 10 before Pause 2, lower case "apfel", umlauts
const CREATED = ['Zebra164', 'apfel164', 'Ärzte164', 'Pause 10 164', 'Österreich164', 'Pause 2 164', 'Oma164', 'ski164', 'Tor Gast 164'];     // Tor Gast 164 is bound to a game event: the pickers list it too (#179)
// the list bound to an event is a game list (group Spiel) and comes first, without a stored rank; the others follow alphabetically (#179)
const SORTED = ['Tor Gast 164', 'apfel164', 'Ärzte164', 'Oma164', 'Österreich164', 'Pause 2 164', 'Pause 10 164', 'ski164', 'Zebra164'];
const mine = names => names.filter(n => CREATED.includes(n));
const same = (a, b) => a.join('|') === b.join('|');

async function seed(base) {
  const un = await fetch(base + '/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})});
  const cookie = (un.headers.get('set-cookie') || '').split(';')[0];
  const J = {Cookie: cookie, 'Content-Type': 'application/json'};
  const ids = {};
  for (const name of CREATED) ids[name] = (await (await fetch(base + '/api/sound/playlists', {method: 'POST', headers: J, body: JSON.stringify({name})})).json()).id;
  await fetch(base + '/api/sound/events/goal_guest', {method: 'PUT', headers: J, body: JSON.stringify({playlist_id: ids['Tor Gast 164']})});
  return ids;
}
// the playlist pickers are sheets since #179: open one from its button, read the rows (and which is marked), close it again
const sheetNames = async (page, btn) => {
  await page.waitForFunction(b => document.querySelector(b)?.dataset.value, btn);
  await page.click(btn);
  await page.waitForSelector('.pl-sheet-row');
  const out = {names: await page.locator('.pl-sheet-name').allTextContents(), marked: await page.locator('.pl-sheet-row[aria-selected="true"] .pl-sheet-name').allTextContents()};
  await page.click('.pl-sheet .dialog-x');
  return out;
};
const mk = async (browser, w, h, init) => {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(i => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); if (i) localStorage.setItem('stadionuhr.player.playlist', i); } catch { /* none */ } }, init || null);
  return {ctx, page: await ctx.newPage()};
};

async function run(browser, base, ids) {
  // Musik page: picker sorted, the remembered list (Zebra, the last in order) stays selected, the manage dialog is sorted too
  {
    const {ctx, page} = await mk(browser, 1280, 800, ids['Zebra164']);
    await page.goto(`${base}/panel#sound`);
    const sh = await sheetNames(page, '.music-cols .pl-picker');
    const opts = mine(sh.names);
    check(same(opts, SORTED), `Musik picker sorted (${JSON.stringify(opts)})`);
    check(same(sh.marked, ['Zebra164']), 'Musik picker keeps the remembered playlist selected');
    check((await page.locator('.music-cols .pl-picker').textContent()).includes('Zebra164'), 'Musik picker button shows the selected playlist');
    await page.click('.music-cols .pl-picker');
    await page.click('.pl-sheet-foot button');                   // "Playlists verwalten" is reached from the picker
    await page.waitForSelector('.pm-row');
    const rowNames = mine(await page.locator('.pm-row .pm-name').evaluateAll(els => els.map(e => e.value)));
    check(same(rowNames, SORTED), `Playlists verwalten list sorted (${JSON.stringify(rowNames)})`);
    await ctx.close();
  }
  // pregame
  {
    const {ctx, page} = await mk(browser, 1280, 800, ids['Zebra164']);
    await page.goto(`${base}/panel#game`);
    await page.evaluate(async () => { await fetch('/api/reset', {method: 'POST'}); });
    const sh = await sheetNames(page, '.pg-picker');
    const opts = mine(sh.names);
    check(same(opts, SORTED), `pregame picker sorted (${JSON.stringify(opts)})`);
    check(same(sh.marked, ['Zebra164']), 'pregame picker keeps the remembered playlist selected');
    await ctx.close();
  }
  // trainer
  {
    const {ctx, page} = await mk(browser, 390, 844);
    await page.goto(`${base}/trainer`);
    const opts = mine((await sheetNames(page, '.tr-picker')).names.map(s => s.replace(/ \(.*\)$/, '')));
    check(same(opts, SORTED), `trainer picker sorted (${JSON.stringify(opts)})`);
    await ctx.close();
  }
  // admin Sounds: the playlists tab cards and the event selects (the board is patched to hold the playlists in unsorted order)
  {
    const {ctx, page} = await mk(browser, 1280, 800);
    const BOARD = ['Zebra164', 'apfel164', 'Ärzte164', 'Pause 10 164', 'Pause 2 164'];
    const BOARD_SORTED = ['apfel164', 'Ärzte164', 'Pause 2 164', 'Pause 10 164', 'Zebra164'];
    await page.route('**/api/sound/board', async route => {
      if (route.request().method() !== 'GET') return route.continue();
      const board = await (await route.fetch()).json();
      await route.fulfill({json: {...board, playlists: BOARD.map(name => ({id: 'b' + name.length + name.charCodeAt(0), name, tile_ids: [], mode: 'cycle'}))}});
    });
    await page.goto(`${base}/panel#more`);
    await page.evaluate(() => fetch('/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})}));
    await page.evaluate(() => { location.hash = '#admin/sounds'; });
    await page.reload();
    await page.waitForSelector('.sd-tabs [data-tab]');
    await page.locator('.sd-tabs [data-tab="playlists"]').click();
    await page.waitForSelector('.sa-pl-name');
    const cards = await page.locator('.sa-pl-name').allTextContents();
    check(same(cards, BOARD_SORTED), `admin playlists tab sorted (${JSON.stringify(cards)})`);
    await page.locator('.sd-tabs [data-tab="events"]').click();
    await page.waitForSelector('.ev-row .ev-picker');
    await page.locator('.ev-row .ev-picker').first().click();          // the picker sheet (no native select any more)
    await page.waitForSelector('.pl-sheet .pl-sheet-name');
    const evOpts = (await page.locator('.pl-sheet .pl-sheet-name').allTextContents()).filter(n => BOARD.includes(n));
    check(same(evOpts, BOARD_SORTED), `admin event playlist picker sorted (${JSON.stringify(evOpts)})`);
    await ctx.close();
  }
}

async function main() {
  const {chromium} = loadPlaywright();
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-sorted164-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch();
  try {
    await run(browser, base, await seed(base));
  } catch (e) {
    failures.push(String((e && e.stack) || e));
    console.error(e);
  } finally {
    await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('all ok');
}
await main();
