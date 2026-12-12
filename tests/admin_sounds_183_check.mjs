// Issue #183: Admin > Sounds with the owner's real library size (320 generated tones, 730 tiles, 16 playlists of 10 to 250 entries,
// events bound like the owner's) in a real browser against `serve --mock` on a private port, at 1280x800 and 800x480 (and the phone width for overflow):
//   * tab order Playlists, Ereignisse, Ausgabe, Bibliothek, Weitere Werkzeuge; every tab interactive within 300 ms, none over 3000 elements
//   * Playlists: the list of playlists (name, number of songs, events), one opened playlist as rows (title, artist, start, length), virtualised;
//     the edit mode (Bearbeiten, drag handles, delete, Verwerfen or Speichern) and add are small calls for that playlist (never the whole board) and repaint only what changed
//   * Ereignisse: a sentence per event, "nichts" in clear words, the Pause explanation; a change is one call for that event
//   * Bibliothek: USB stick as the main button, upload and music sync explained, search, virtualised, drag and drop only off the panel
//   * Weitere Werkzeuge: tiles, backups, the hockey-online import only when connected
//   * the update card lives on System; #admin/network/update and #admin/system/update land on it; the tile reads "WLAN"
//   node tests/admin_sounds_183_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python of the server: $PYTHON.
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {decorateLibrary, seedRealSize, startServer} from './sound_seed_real.mjs';
import * as M from '../stadionuhr/web/panel/admin-sound-math.js';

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

// ---- the pure helpers
{
  check(JSON.stringify(M.windowRange({scrollTop: 0, viewH: 300, rowH: 60, count: 250})) === '{"from":0,"to":9}', 'windowRange at the top');
  const w = M.windowRange({scrollTop: 60 * 248, viewH: 300, rowH: 60, count: 250});
  check(w.to === 250 && w.from === 244, `windowRange at the end clamps (${JSON.stringify(w)})`);
  check(M.windowRange({scrollTop: 0, viewH: 300, rowH: 60, count: 0}).to === 0, 'windowRange of an empty list');
  const e = M.entryOf({label: '', start_ms: 30000, end_ms: null, kind: 'song', sound_id: 's'}, {title: 'T', artist: 'A', duration_ms: 100000});
  check(e.title === 'T' && e.artist === 'A' && e.start === 30000 && e.length === 70000, 'entryOf: start and length of the played part');
  check(M.entryOf({label: 'Sirene', kind: 'effect', start_ms: 0, end_ms: 2000}, {title: 'x', artist: 'y', duration_ms: 9000}).length === 2000, 'entryOf: end_ms cuts the length');
  check(M.entryOf({label: '', sound_id: 'gone', kind: 'song'}, null).missing === true, 'entryOf: a tile whose sound is gone is missing');
  check(M.moved(['a', 'b', 'c'], 0, 2).join('') === 'bca', 'moved puts an entry at a new place');
  check(M.importConfigured({paired: true, state: 'online'}) && !M.importConfigured({paired: false, state: 'unpaired'}) && !M.importConfigured(null), 'importConfigured only when paired');
  check(M.filterBy([{n: 'Ärzte'}, {n: 'Beta'}], 'arzte', x => [x.n]).length === 1, 'filterBy folds umlauts');
}

const inPage = (page, fn, arg) => page.evaluate(fn, arg);
const count = page => page.evaluate(() => document.querySelectorAll('.sd-body *').length);
/** Click a tab and time it until the body was replaced and two frames were painted. */
async function timeTab(page, from, to) {
  await page.click(`.sd-tabs [data-tab="${from}"]`);
  await page.waitForTimeout(250);
  return page.evaluate(async k => {
    const body = document.querySelector('.sd-body'), el = document.querySelector(`.sd-tabs [data-tab="${k}"]`);
    const t0 = performance.now();
    const done = new Promise(res => { const mo = new MutationObserver(() => { mo.disconnect(); res(); }); mo.observe(body, {childList: true}); });
    el.click();
    await done;
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    return performance.now() - t0;
  }, to);
}
const unlock = page => page.evaluate(() => fetch('/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})}));
async function open(browser, base, size, {notPanel = false, route = null, tab = null} = {}) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(([np, tb]) => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); if (tb) localStorage.setItem('stadionuhr.panel.soundAdminTab', JSON.stringify(tb)); } catch { /* none */ } if (np) window.__panelMock = {notPanel: true}; }, [notPanel, tab]);
  const page = await ctx.newPage();
  page.on('pageerror', e => { failures.push('pageerror: ' + e.message); console.error('pageerror', e.message); });
  await decorateLibrary(page);
  if (route) await route(page);
  await page.goto(`${base}/panel#more`);
  await unlock(page);
  await page.evaluate(() => { location.hash = '#admin/sounds'; });
  await page.reload();
  await page.waitForSelector('.sd-tabs [data-tab]');
  await page.waitForSelector('.sd-body > *');
  return {ctx, page};
}
const bodyText = page => page.locator('.sd-body').innerText();
const shot = (page, name) => SHOTS && page.screenshot({path: path.join(SHOTS, name + '.png')});

async function run(browser, base, size, first) {
  const tag = `${size.w}x${size.h}: `;
  const {ctx, page} = await open(browser, base, size);
  const tabs = await page.locator('.sd-tabs .seg').allTextContents();
  check(tabs.join('|') === 'Playlists|Ereignisse|Ausgabe|Bibliothek|Weitere Werkzeuge', tag + `tab order (${tabs.join('|')})`);
  check((await page.locator('.sd-tabs .seg.selected').getAttribute('data-tab')) === 'playlists', tag + 'the Playlists tab opens first');

  // speed and size per tab
  for (const [k, from] of [['playlists', 'events'], ['events', 'playlists'], ['output', 'events'], ['library', 'events'], ['tools', 'events']]) {
    const best = Math.min(...[await timeTab(page, from, k), await timeTab(page, from, k), await timeTab(page, from, k)]);
    await page.waitForTimeout(300);
    const n = await count(page);
    check(best < 300, tag + `${k}: interactive in ${Math.round(best)} ms (best of 3, limit 300)`);
    check(n < 3000, tag + `${k}: ${n} elements (limit 3000)`);
    await shot(page, `${k}-${size.w}x${size.h}`);
  }

  // playlists: list, detail, virtual rows
  await page.click('.sd-tabs [data-tab="playlists"]');
  await page.waitForSelector('.sa-pl-item');
  const items = await page.locator('.sa-pl-item').allInnerTexts();
  check(items.length === (first ? 16 : 17), tag + `${first ? 16 : 17} playlists on the left (${items.length})`);
  check(items.every(x => /\d+ Songs/.test(x)), tag + 'every playlist shows its number of songs');
  const heim = items.find(x => x.startsWith('Tor Heim')), nowhere = items.find(x => x.startsWith('Reserve'));
  check(/Spielt bei: .*Tor Heim/.test(heim || ''), tag + `the event shows at its playlist (${JSON.stringify(heim)})`);
  check(/keinem Ereignis/.test(nowhere || ''), tag + 'a playlist without an event says so');
  await page.click('.sa-pl-item[data-playlist="pl1"]');
  await page.waitForSelector('.sa-row');
  const rows = await page.locator('.sa-row').count();
  check(rows > 3 && rows < 60, tag + `250 entries render ${rows} rows`);
  const r0 = await page.locator('.sa-row').first().innerText();
  check(/Song 001/.test(r0) && /Band 01/.test(r0) && /\d:\d\d/.test(r0), tag + `a row shows title, artist, start and length (${JSON.stringify(r0.replace(/\n/g, ' | '))})`);
  await page.evaluate(() => { const el = document.querySelector('.sa-pl-rows'); el.scrollTop = el.scrollHeight; });
  check(await until(async () => (await page.locator('.sa-row').last().innerText()).includes('Song 250')), tag + 'scrolling to the end shows entry 250');
  check((await page.locator('.sa-row').count()) < 60, tag + 'still few rows at the end');
  check((await count(page)) < 3000, tag + 'the opened long playlist stays below 3000 elements');

  if (first) {
    // saves: one small call for that playlist, the rest of the page stays
    const reqs = [];
    page.on('request', r => { if (r.url().includes('/api/sound') && r.method() !== 'GET') reqs.push({m: r.method(), u: new URL(r.url()).pathname, b: (r.postData() || '').length, body: r.postData()}); });
    await page.evaluate(() => { window.__keep = document.querySelector('.sa-pl-item[data-playlist="pl2"]'); });
    await page.evaluate(() => { const el = document.querySelector('.sa-pl-rows'); el.scrollTop = 0; });
    await until(async () => (await page.locator('.sa-row').first().innerText()).includes('Song 001'));
    const second = (await page.locator('.sa-row').nth(1).innerText()).split('\n').find(x => x.startsWith('Song'));
    check((await page.locator('.sa-row button.btn').count()) === 0, tag + 'no up or down arrow buttons in the playlist rows');
    // edit mode (as the music player's): Bearbeiten, drag handles, Speichern; nothing is sent before Speichern
    await page.click('.pl-edit');
    await page.waitForSelector('.sa-row.editing .pl-handle');
    check((await page.locator('.pl-discard').count()) === 1 && (await page.locator('.pl-save').count()) === 1, tag + 'Verwerfen and Speichern show in the edit mode');
    const h0 = await page.locator('.sa-row').first().locator('.pl-handle').boundingBox();
    await page.mouse.move(h0.x + h0.width / 2, h0.y + h0.height / 2);
    await page.mouse.down();
    await page.mouse.move(h0.x + h0.width / 2, h0.y + h0.height / 2 + 30, {steps: 4});
    await page.mouse.move(h0.x + h0.width / 2, h0.y + h0.height / 2 + 80, {steps: 6});
    await page.mouse.up();
    check(await until(async () => (await page.locator('.sa-row').first().innerText()).includes(second)), tag + 'dragging the first row down puts the second one first');
    check(/^1\b/.test(await page.locator('.sa-row').first().innerText()) && /^2\b/.test(await page.locator('.sa-row').nth(1).innerText()), tag + 'the numbers follow the rows');
    check(reqs.filter(r => r.m === 'PUT').length === 0, tag + 'nothing is sent while editing');
    await page.click('.pl-save');
    check(await until(async () => reqs.some(r => r.m === 'PUT')), tag + 'Speichern sends the list');
    const mv = reqs.filter(r => r.m === 'PUT');
    check(mv.length === 1 && mv[0].u === '/api/sound/playlists/pl1' && mv[0].b < 8000 && JSON.parse(mv[0].body).tile_ids.length === 250, tag + `reorder is one small PUT of that playlist (${JSON.stringify(mv.map(r => [r.u, r.b]))})`);
    check(!reqs.some(r => r.u === '/api/sound/board'), tag + 'no whole-board PUT for a reorder');
    check((await page.locator('.pl-save').count()) === 0 && (await page.locator('.pl-edit').count()) === 1, tag + 'the edit mode ended after Speichern');
    check(await page.evaluate(() => window.__keep === document.querySelector('.sa-pl-item[data-playlist="pl2"]')), tag + 'the other playlists on the left were not rebuilt');
    // Verwerfen drops the changes
    reqs.length = 0;
    await page.click('.pl-edit');
    await page.locator('.sa-row').first().locator('.sa-del').click();
    check(await until(async () => (await page.locator('.sa-row').count()) > 0), tag + 'delete in the edit mode removes the row from the draft');
    await page.click('.pl-discard');
    check(reqs.length === 0 && /250 Songs/.test(await page.locator('.sa-pl-sum').innerText()), tag + 'Verwerfen sends nothing and keeps 250 songs');
    // remove
    await page.click('.pl-edit');
    await page.locator('.sa-row').first().locator('.sa-del').click();
    await page.click('.pl-save');
    check(await until(async () => reqs.some(r => r.m === 'PUT')), tag + 'remove sends a PUT');
    check(reqs.length === 1 && JSON.parse(reqs[0].body).tile_ids.length === 249, tag + 'remove: one PUT with 249 entries');
    check(await until(async () => /249 Songs/.test(await page.locator('.sa-pl-sum').innerText())), tag + 'the summary shows 249 songs');
    // add songs from the search sheet (Reserve: 10 entries)
    await page.click('.sa-pl-item[data-playlist="pl16"]');
    await page.waitForSelector('.sa-pl-sum:has-text("10 Songs")');
    reqs.length = 0;
    await page.click('.sa-pl-tools .btn-blue');
    await page.waitForSelector('.dialog-sa-add .sa-add-row');
    check((await page.locator('.dialog-sa-add .sa-add-row').count()) < 40, tag + 'the add sheet renders only its visible rows');
    await page.fill('.dialog-sa-add .sa-search', 'Song 001');
    await page.waitForSelector('.dialog-sa-add .sa-add-row:has-text("Song 001")');
    check((await page.locator('.dialog-sa-add .sa-add-row').count()) === 1, tag + 'the search narrows the sheet to one song');
    await page.locator('.dialog-sa-add .sa-add-row input').check();
    await page.locator('.dialog-sa-add .dialog-actions .btn-blue').click();
    check(await until(async () => /11 Songs/.test(await page.locator('.sa-pl-sum').innerText())), tag + 'the added song is in the playlist (11 songs)');
    const add = reqs.filter(r => r.m === 'PUT');
    check(add.length === 1 && add[0].u === '/api/sound/playlists/pl16' && JSON.parse(add[0].body).add_sound_ids.length === 1, tag + 'adding is one PUT with add_sound_ids');
    // a row opens the tile editor (start point); saving it is the one whole-board PUT, the row shows the new start
    reqs.length = 0;
    await page.click('.sa-pl-item[data-playlist="pl15"]');
    await page.waitForSelector('.sa-row');
    await page.locator('.sa-row .sa-row-main').first().click();
    await page.waitForSelector('.dialog-tile input[type=number]');
    await page.locator('.dialog-tile input[type=number]').first().fill('1.5');
    await page.locator('.dialog-tile .dialog-actions .btn-blue').click();
    check(await until(async () => /0:01/.test(await page.locator('.sa-row .sa-start').first().innerText())), tag + 'the tile editor changes the start point shown in the row');
    check(reqs.filter(r => r.m === 'PUT' && r.u === '/api/sound/board').length === 1, tag + 'the tile editor saves the board once');
    // existing tiles can be added too (the other source of the sheet)
    reqs.length = 0;
    await page.click('.sa-pl-tools .btn-blue');
    await page.waitForSelector('.dialog-sa-add .sa-add-row');
    await page.locator('.dialog-sa-add .seg').nth(1).click();
    await page.fill('.dialog-sa-add .sa-search', 'Frei 700');
    await page.waitForSelector('.dialog-sa-add .sa-add-row:has-text("Frei 700")');
    await page.locator('.dialog-sa-add .sa-add-row input').first().check();
    await page.locator('.dialog-sa-add .dialog-actions .btn-blue').click();
    check(await until(async () => /11 Songs/.test(await page.locator('.sa-pl-sum').innerText())), tag + 'an existing tile can be added');
    // new playlist, rename
    reqs.length = 0;
    await page.click('.sa-pl-side > .btn-blue');
    await page.fill('.dialog-small input', 'Neu183');
    await page.click('.dialog-small .btn-blue');
    check(await until(async () => (await page.locator('.sa-pl-item', {hasText: 'Neu183'}).count()) === 1), tag + 'a new playlist shows on the left');
    check(reqs.length === 1 && reqs[0].m === 'POST' && reqs[0].u === '/api/sound/playlists', tag + 'create is one POST');
    check(/Diese Playlist ist leer/.test(await page.locator('.sa-pl-detail').innerText()), tag + 'an empty playlist says so');
  }

  // events
  await page.click('.sd-tabs [data-tab="events"]');
  await page.waitForSelector('.ev-row');
  // one row per event the server knows, in its order (issue #350: the list is the server's, so #349's Sieg, Postgame, Pregame are there too)
  const serverEvents = await page.evaluate(async () => Object.keys((await (await fetch('/api/sound/board')).json()).events));
  const rowEvents = await page.$$eval('.ev-row', els => els.map(e => e.dataset.event));
  check(serverEvents.length >= 14 && JSON.stringify(rowEvents) === JSON.stringify(serverEvents), tag + `one event row per server event, in its order (${rowEvents.length})`);
  const intro = await page.locator('.ev-intro').innerText();
  check(/Pause/.test(intro) && /Drittelende/.test(intro) && /Spielende/.test(intro) && /nichts/.test(intro), tag + 'the intro explains Pause, Drittelende and Spielende');
  const say = ev => page.locator(`.ev-row[data-event="${ev}"] .ev-say`).innerText();
  check(/Wenn Heim ein Tor schießt, spielt die Playlist „Tor Heim“/.test(await say('goal_home')), tag + `goal_home sentence (${await say('goal_home')})`);
  check(/spielt nichts/.test(await say('period_end')) && (await page.locator('.ev-row[data-event="period_end"] .ev-note').count()) === 1, tag + 'Drittelende: "spielt nichts" and the note');
  check(/Pause/.test(await say('intermission')) && /Pausenmusik/.test(await say('intermission')), tag + 'the intermission is the music between periods');
  {   // every event card has the same layout: the two switches in one row, the shared-playlist hint below that row
    const geo = await page.evaluate(() => [...document.querySelectorAll('.ev-row')].map(r => {
      const a = r.querySelector('.ev-switches .switch-row:nth-child(1), .ev-sw-row > :nth-child(1)').getBoundingClientRect(), z = r.querySelector('.ev-sw-row > :nth-child(2)').getBoundingClientRect();
      const hint = r.querySelector('.ev-hint')?.getBoundingClientRect();
      return {ev: r.dataset.event, sameRow: Math.abs(a.top - z.top) < 6, hintBelow: hint ? hint.top >= Math.max(a.bottom, z.bottom) - 2 : true};
    }));
    check(geo.every(g => g.sameRow), tag + `Automatisch and Zufall share one row on every card (${geo.filter(g => !g.sameRow).map(g => g.ev)})`);
    check(geo.every(g => g.hintBelow), tag + 'the shared-playlist hint sits below the switch row');
    if (size.w === 1280) {
      const cols = await page.evaluate(() => [...document.querySelectorAll('.ev-row')].map(r => Math.round(r.querySelector('.ev-switches').getBoundingClientRect().left)));
      check(new Set(cols).size === 1, tag + `the switches start at the same x on every card (${[...new Set(cols)]})`);
    }
  }
  if (first) {
    const reqs = [];
    page.on('request', r => { if (r.url().includes('/api/sound') && r.method() !== 'GET') reqs.push({m: r.method(), u: new URL(r.url()).pathname, body: r.postData()}); });
    const picker = ev => page.locator(`.ev-row[data-event="${ev}"] .ev-picker`).first();
    check((await page.locator('.ev-row select').count()) === 0, tag + 'no native dropdowns in the event rows');
    await picker('goal_guest').click();
    await page.waitForSelector('.pl-sheet .pl-sheet-row');
    await page.locator('.pl-sheet .pl-sheet-row[data-id=""]').click();
    check(await until(async () => /spielt nichts/.test(await say('goal_guest'))), tag + 'unbinding shows "spielt nichts"');
    check(reqs.length === 1 && reqs[0].u === '/api/sound/events/goal_guest' && JSON.parse(reqs[0].body).playlist_id === null, tag + `an event change is one PUT for that event (${JSON.stringify(reqs.map(r => r.u))})`);
    await picker('goal_guest').click();
    await page.locator('.pl-sheet .pl-sheet-row[data-id="pl2"]').click();
    await until(async () => /Tor Gast/.test(await say('goal_guest')));
    // the lead-in sound is a picker sheet too (the effect tiles)
    reqs.length = 0;
    await page.locator('.ev-row[data-event="goal_home"] .ev-lead-picker').click();
    await page.waitForSelector('.pl-sheet .pl-sheet-row');
    await page.locator('.pl-sheet .pl-sheet-row:not([data-id=""])').first().click();
    check(await until(async () => reqs.some(r => r.u === '/api/sound/events/goal_home' && JSON.parse(r.body).lead_id)), tag + 'choosing a lead-in sound is one PUT for that event');
    await page.locator('.ev-row[data-event="goal_home"] .ev-lead-picker').click();
    await page.locator('.pl-sheet .pl-sheet-row[data-id=""]').click();
    await until(async () => reqs.some(r => r.u === '/api/sound/events/goal_home' && JSON.parse(r.body).lead_id === null));
  }

  // library
  await page.click('.sd-tabs [data-tab="library"]');
  await page.waitForSelector('.lib-row[data-sound]');
  const lib = await bodyText(page);
  check((await page.locator('.usb-find.btn-blue').count()) === 1, tag + 'the USB stick button is the main (blue) button');
  check(/USB-Stick/.test(lib) && /Handy/.test(lib) && /Laptop/.test(lib) && /Musik-Sync/.test(lib), tag + 'the page says where songs come from');
  check((await page.locator('.dropzone').count()) === 0, tag + 'no drag and drop box on the touch panel');
  check((await page.locator('.lib-row[data-sound]').count()) < 40, tag + 'the library list renders only visible rows');
  await page.fill('.lib-card .sa-search', 'Song 123');
  check(await until(async () => (await page.locator('.lib-row[data-sound]').count()) === 1), tag + 'library search finds one song');
  check(/1 von 320/.test(await page.locator('.lib-count').innerText()), tag + 'the count follows the search');

  // tools
  await page.click('.sd-tabs [data-tab="tools"]');
  await page.waitForSelector('[data-tool="backups"]');
  check(/Weitere Werkzeuge/.test(await page.locator('.sa-tools-head').innerText()), tag + 'the tools sit under the heading Weitere Werkzeuge');
  check((await page.locator('[data-tool="import"]').count()) === 0, tag + 'no hockey-online import while not connected');
  check((await page.locator('.sa-tile-row').count()) > 3 && (await page.locator('.sa-tile-row').count()) < 40, tag + 'the tiles list renders only visible rows');
  await ctx.close();

  // overflow at the phone width, the import when connected, desktop drag and drop
  if (size.w === 1280) {
    const ph = await open(browser, base, {w: 390, h: 844});
    for (const k of ['playlists', 'events', 'output', 'library', 'tools']) {
      await ph.page.click(`.sd-tabs [data-tab="${k}"]`);
      await ph.page.waitForTimeout(350);
      const over = await ph.page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      check(over <= 1, `390x844 ${k}: no horizontal overflow (${over})`);
      await shot(ph.page, `${k}-390x844`);
    }
    await ph.ctx.close();
    const conn = await open(browser, base, size, {tab: 'tools', route: p => p.route('**/api/ho/relay/status', r => r.fulfill({json: {paired: true, state: 'online', entries: []}}))});
    check(await until(async () => (await conn.page.locator('[data-tool="import"]').count()) === 1), 'the hockey-online import shows when connected');
    await conn.ctx.close();
    const desk = await open(browser, base, size, {notPanel: true, tab: 'library'});
    check((await desk.page.locator('.dropzone').count()) === 1, 'a desktop browser keeps the drag and drop box');
    await desk.ctx.close();
  }
}


/** Two panels: another device changes the board while this page is open (a music sync, a second panel). One edit here must not undo it. */
async function twoPanels(browser, base, seed) {
  const H = {Cookie: seed.cookie, 'Content-Type': 'application/json'};
  const get = async path => (await fetch(base + path, {headers: H})).json();
  const put = (path, body) => fetch(base + path, {method: 'PUT', headers: H, body: JSON.stringify(body)});
  const sid = i => seed.sounds[i].id;
  // 1: a tile added elsewhere survives a tile edit here (the board is read again right before the whole-board PUT)
  {
    const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, {tab: 'tools'});
    await page.waitForSelector('.sa-tile-row');
    const before = (await get('/api/sound/board')).tiles.length;
    const listBefore = (await get('/api/sound/board')).playlists.find(p => p.id === 'pl16').tile_ids.length;
    await put('/api/sound/playlists/pl16', {add_sound_ids: [sid(300)]});
    check((await get('/api/sound/board')).tiles.length === before + 1, '2 panels: the other device added a tile');
    await page.locator('.sa-tile-row').first().click();
    await page.waitForSelector('.dialog-tile input[type=number]');
    await page.locator('.dialog-tile input[type=number]').first().fill('0.5');
    await page.locator('.dialog-tile .dialog-actions .btn-blue').click();
    await until(async () => (await page.locator('.dialog-tile').count()) === 0);
    const after = await get('/api/sound/board');
    check(after.tiles.length === before + 1, `2 panels: a tile edit here keeps the tile the other device added (${after.tiles.length} of ${before + 1})`);
    check(after.playlists.find(p => p.id === 'pl16').tile_ids.length === listBefore + 1, '2 panels: and the playlist it joined keeps the new entry');
    await ctx.close();
  }
  // 2: an event binding changed elsewhere survives toggling Automatisch here
  {
    for (const id of ['eisdisco', 'training', 'freierlauf', 'eiskunstlauf']) await put('/api/sound/playlists/' + id, {add_sound_ids: [sid(5)]});
    const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, {tab: 'events'});
    await page.waitForSelector('.ev-row');
    await page.locator('.ev-row[data-event="goal_home"] .ev-picker').first().click();
    await page.waitForSelector('.pl-sheet .pl-sheet-row');
    const ids = await page.locator('.pl-sheet .pl-sheet-row').evaluateAll(els => els.map(e => e.dataset.id));
    check(!ids.some(i => ['eisdisco', 'training', 'freierlauf', 'eiskunstlauf'].includes(i)) && ids.includes('pl1'), `the event picker does not offer the mode pages' own lists (${ids.length} rows)`);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(200);
    await put('/api/sound/events/penalty_home', {playlist_id: 'pl2'});
    await page.locator('.ev-row[data-event="penalty_home"] .switch-row input, .ev-row[data-event="penalty_home"] input[type=checkbox]').first().evaluate(el => el.click());
    await until(async () => true);
    await page.waitForTimeout(500);
    const ev = (await get('/api/sound/board')).events.penalty_home;
    check(ev.playlist_id === 'pl2', `2 panels: toggling Automatisch keeps the playlist another panel chose (${ev.playlist_id})`);
    check(ev.auto === false, '2 panels: and the toggle itself arrived');
    await ctx.close();
  }
  // 3: a song added elsewhere during the edit mode shows after Speichern (rows and count agree)
  {
    const {ctx, page} = await open(browser, base, {w: 1280, h: 800});
    await page.click('.sa-pl-item[data-playlist="pl15"]');
    await page.waitForSelector('.sa-row');
    await page.click('.pl-edit');
    await page.waitForSelector('.sa-row.editing');
    const before = (await get('/api/sound/playlists')).find(p => p.id === 'pl15').tracks.length;
    await put('/api/sound/playlists/pl15', {add_sound_ids: [sid(301)]});
    await page.locator('.sa-row').first().locator('.sa-del').click();
    await page.click('.pl-save');
    await until(async () => (await page.locator('.pl-save').count()) === 0);
    await page.waitForTimeout(300);
    const server = (await get('/api/sound/playlists')).find(p => p.id === 'pl15').tracks.length;
    const rows = await page.locator('.sa-row').count();
    const sum = await page.locator('.sa-pl-sum').innerText();
    check(server === before && rows === server && sum.startsWith(server + ' Songs'), `2 panels: after the merge rows (${rows}), count ("${sum.slice(0, 12)}") and the server (${server}) agree`);
    const last = (await page.locator('.sa-row').last().innerText()).replace(/\n/g, ' ');
    check(/Song 302/.test(last) || /Song 302/.test(await page.locator('.sd-body').innerText()), `2 panels: the song added elsewhere shows with its title (${last.slice(0, 40)})`);
    await ctx.close();
  }
}

async function updateCard(browser, base) {
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800});
  await page.evaluate(() => { location.hash = '#admin'; });
  await page.waitForSelector('.tile-admin');
  const tiles = await page.locator('.tile-admin .tile-title').allTextContents();
  check(tiles.includes('WLAN') && !tiles.some(x => /Update/.test(x)), `the admin tile reads WLAN (${tiles.join(', ')})`);
  await page.evaluate(() => { location.hash = '#admin/network'; });
  await page.waitForSelector('.wlan-card');
  check((await page.locator('.update-card').count()) === 0, 'the Wi-Fi page has no update card any more');
  await page.evaluate(() => { location.hash = '#admin/system'; });
  await page.waitForSelector('.update-card');
  check(true, 'the System page has the update card');
  await page.evaluate(() => { location.hash = '#admin/network/update'; });
  await page.waitForSelector('.update-card');
  check(await page.evaluate(() => location.hash) === '#admin/system/update', 'the old place #admin/network/update goes on to System');
  check(await until(async () => page.evaluate(() => { const r = document.querySelector('.update-card').getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight; })), 'the deep link lands on the card (in view)');
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
  const srv = await startServer();
  const browser = await chromium.launch(process.env.CHROME ? {executablePath: process.env.CHROME} : {});
  try {
    const seed = await seedRealSize(srv.base);
    let first = true;
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) { await run(browser, srv.base, size, first); first = false; }
    await updateCard(browser, srv.base);
    await twoPanels(browser, srv.base, seed);
  } catch (e) {
    failures.push(String((e && e.stack) || e));
    console.error(e);
  } finally {
    await browser.close();
    srv.stop();
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('all ok');
}
await main();
