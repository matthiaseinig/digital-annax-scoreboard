// Issue #179 (music UI) in a real browser against `serve --mock` on a private port, at 1280x800 and 800x480:
//   1  normal mode: a row has no drag handle, no up/down and no delete key; a tap on a row plays that song of the list
//   2  edit mode ("Bearbeiten"): drag handle and delete key per row, Verwerfen and Speichern; nothing is sent before Speichern, Verwerfen
//      restores, Speichern sends one PUT with the new order (mouse drag and touch drag)
//   3  the numbers follow the order while dragging and after deleting and saving
//   4  at least 12 px between the number and the song text
//   5  the playlist picker is a sheet: rows of 70 px at least, the current list marked, song counts, group headings, manage reachable
//   6  the order of the picker: groups Spiel, Eisdisco, Weitere, Eigene; the stored rank inside a group, the rest alphabetical
//   7  Play (top bar, and the Musik page's own key) plays the stoppage list in play and the intermission list in a break, else the
//      selected list; the label names the list
//   9  the Spiel tab is highlighted on every page while a game is on (also with collapsed labels), and not in pregame, Eisdisco or after the end
// Nothing is played: the player/play and lock calls are answered by the test, the playing state is injected.
//
//   node tests/music_ui_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const SHOTS = opt('--shots');
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const rect = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }, sel);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const MAIN = 'Musik179', STOPP = 'Unterbrechung179', PAUSE = 'Pause179';
const SPIEL = 'Warmup179', DISCO = 'Disco179', WEITERE = 'Freier179', OWN_B = 'Beta179', OWN_A = 'Alpha179';
function wav(n) {
  const b = Buffer.alloc(44 + 4000 * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + 8000, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22); b.writeUInt32LE(8000, 24); b.writeUInt32LE(16000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34);
  b.write('data', 36); b.writeUInt32LE(8000, 40);
  for (let i = 0; i < 4000; i++) b.writeInt16LE(Math.round(3000 * Math.sin(i * (0.05 + n * 0.01))), 44 + i * 2);
  return b;
}
/** Six songs in the main list, the game lists bound to their events, a few lists with a stored rank and group; returns the ids. */
async function seed(base) {
  const un = await fetch(base + '/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})});
  const H = {Cookie: (un.headers.get('set-cookie') || '').split(';')[0]};
  const J = {...H, 'Content-Type': 'application/json'};
  const form = new FormData();
  for (let i = 1; i <= 7; i++) form.append('files', new Blob([wav(i)], {type: 'audio/wav'}), `Lied ${i}.wav`);
  const up = await (await fetch(base + '/api/sound/library/upload', {method: 'POST', headers: H, body: form})).json();
  const sounds = up.added.map(x => x.id);
  const ids = {};
  for (const name of [OWN_B, SPIEL, MAIN, STOPP, DISCO, OWN_A, PAUSE, WEITERE]) {
    const pl = await (await fetch(base + '/api/sound/playlists', {method: 'POST', headers: J, body: JSON.stringify({name})})).json();
    ids[name] = pl.id;
    await fetch(base + '/api/sound/playlists/' + pl.id, {method: 'PUT', headers: J, body: JSON.stringify({add_sound_ids: name === MAIN ? sounds.slice(0, 6) : sounds.slice(0, 2)})});
  }
  await fetch(base + '/api/sound/events/stoppage', {method: 'PUT', headers: J, body: JSON.stringify({playlist_id: ids[STOPP]})});
  await fetch(base + '/api/sound/events/intermission', {method: 'PUT', headers: J, body: JSON.stringify({playlist_id: ids[PAUSE]})});
  const board = await (await fetch(base + '/api/sound/board', {headers: H})).json();
  const order = {[SPIEL]: [0, 'spiel'], [DISCO]: [13, 'eisdisco'], [WEITERE]: [15, 'weitere']};
  board.playlists = board.playlists.map(p => (order[p.name] ? {...p, rank: order[p.name][0], group: order[p.name][1]} : p));
  const put = await fetch(base + '/api/sound/board', {method: 'PUT', headers: J, body: JSON.stringify(board)});
  if (!put.ok) throw new Error('board put ' + put.status + ' ' + await put.text());
  const view = await (await fetch(base + '/api/sound/playlists', {headers: H})).json();
  ids.tiles = view.find(p => p.id === ids[MAIN]).tracks.map(t => t.tile_id);
  ids.cookie = H.Cookie;
  ids.extra = sounds[6];
  return ids;
}

const patch = (page, obj) => page.evaluate(async obj => {
  const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  const s = c.state;
  const merged = {...s};
  for (const [k, v] of Object.entries(obj)) merged[k] = v && typeof v === 'object' && !Array.isArray(v) ? {...s[k], ...v} : v;
  c.setState(merged);
}, obj);
const QUIET = {playing: false, paused: false, held: false, user_paused: false, tile_id: null, name: null, pos_ms: null, dur_ms: null};
const SOUND = () => ({available: true, locked: false, music: QUIET, bluetooth: {available: true, connected: false, playing: false},
  player: {source: null, playlist_id: null, volume: null, tile_id: null, title: null, playing: false, paused: false}});
const GAME = {phase: 'game', pristine: false, pregame: {active: false}, disco: {active: false}, clock: {running: true, elapsed: 45, seconds: 1155, display: '19:15'}, intermission: {active: false}};
const STOPPED = {...GAME, clock: {running: false, elapsed: 45, seconds: 1155, display: '19:15'}};
const BREAK = {...GAME, phase: 'intermission', clock: {running: false, elapsed: 1200, seconds: 0, display: '00:00'}, intermission: {active: true, remaining: 600, display: '10:00'}};
const PRE = {phase: 'game', pristine: true, pregame: {active: true}, disco: {active: false}, clock: {running: false, elapsed: 0}, intermission: {active: false}};

async function open(browser, base, size, ids, hash) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(i => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.player.playlist', i); } catch { /* none */ } }, ids[MAIN]);
  const page = await ctx.newPage();
  const posts = [], puts = [];
  await page.routeWebSocket(/\/ws$/, ws => {      // the first snapshot only: the injected state is not overwritten
    const server = ws.connectToServer();
    let first = true;
    server.onMessage(m => { if (first) { first = false; ws.send(m); } });
  });
  for (const p of ['player/pause', 'player/play', 'lock', 'unlock']) {
    await page.route('**/api/sound/' + p, async route => { posts.push({path: p, body: route.request().postDataJSON()}); await route.fulfill({json: {}}); });
  }
  page.on('request', r => { if (r.method() === 'PUT' && /\/api\/sound\/playlists\//.test(r.url())) puts.push({url: r.url(), body: r.postDataJSON()}); });
  await page.goto(`${base}/panel#${hash}`);
  return {ctx, page, posts, puts};
}
const shot = async (page, name) => { if (SHOTS) await page.screenshot({path: path.join(SHOTS, name + '.png')}); };
const rowTiles = page => page.evaluate(() => [...document.querySelectorAll('.pl-box:not([hidden]) .pl-row')].map(r => r.dataset.tile));
const rowNums = page => page.evaluate(() => [...document.querySelectorAll('.pl-box:not([hidden]) .pl-row .pl-num')].map(e => e.textContent));
const seq = n => Array.from({length: n}, (_, i) => String(i + 1));
const pickList = async (page, label) => {
  await page.waitForFunction(() => document.querySelector('.music-cols .pl-picker')?.dataset.value);
  await page.click('.music-cols .pl-picker');
  await page.click(`.pl-sheet-row:has(.pl-sheet-name:text-is("${label}"))`);
};

async function musikPage(browser, base, size, ids) {
  const tag = `${size.w}x${size.h}: `;
  const {ctx, page, posts, puts} = await open(browser, base, size, ids, 'sound');
  await page.waitForSelector('.pl-row');
  await pickList(page, MAIN);
  await page.waitForFunction(n => document.querySelectorAll('.pl-box:not([hidden]) .pl-row').length === n, ids.tiles.length);
  const n = ids.tiles.length;

  // 1, 4: normal mode
  const normal = await page.evaluate(() => ({handles: document.querySelectorAll('.pl-handle').length, btns: document.querySelectorAll('.pl-btn').length, up: !!document.querySelector('[aria-label="Nach oben"]'),
    gap: (() => { const r = document.querySelector('.pl-row'); return r.querySelector('.pl-text').getBoundingClientRect().left - r.querySelector('.pl-num').getBoundingClientRect().right; })()}));
  check(normal.handles === 0 && normal.btns === 0 && !normal.up, tag + 'normal mode: no drag handle, no up or delete key');
  check(normal.gap >= 12, tag + `at least 12 px between the number and the song (${Math.round(normal.gap)} px)`);
  await shot(page, `musik-normal-${size.w}x${size.h}`);
  posts.length = 0;
  await page.locator('.pl-row').nth(2).click();
  await until(() => posts.length > 0);
  check(same(posts[0], {path: 'player/play', body: {playlist_id: ids[MAIN], tile_id: ids.tiles[2]}}), tag + `a tap on a row plays that song (${JSON.stringify(posts[0])})`);

  // 2, 3: edit mode
  await page.click('.pl-edit');
  await page.waitForSelector('.pl-row.editing');
  const ed = await page.evaluate(() => ({handles: document.querySelectorAll('.pl-row.editing .pl-handle').length, dels: document.querySelectorAll('.pl-row.editing .pl-del').length,
    save: !document.querySelector('.pl-save').hidden, discard: !document.querySelector('.pl-discard').hidden, edit: document.querySelector('.pl-edit').hidden, up: !!document.querySelector('[aria-label="Nach oben"]'),
    gap: (() => { const r = document.querySelector('.pl-row'); return r.querySelector('.pl-text').getBoundingClientRect().left - r.querySelector('.pl-num').getBoundingClientRect().right; })()}));
  check(ed.handles === n && ed.dels === n && ed.save && ed.discard && ed.edit && !ed.up, tag + `edit mode: a handle and a delete key per row, Verwerfen and Speichern (${JSON.stringify(ed)})`);
  check(ed.gap >= 12, tag + `edit mode: at least 12 px between the number and the song (${Math.round(ed.gap)} px)`);
  await shot(page, `musik-edit-${size.w}x${size.h}`);

  const handleAt = async i => { const loc = page.locator('.pl-row .pl-handle').nth(i); await loc.scrollIntoViewIfNeeded(); const b = await loc.boundingBox(); return {x: b.x + b.width / 2, y: b.y + b.height / 2}; };
  const rowMid = async i => { const loc = page.locator('.pl-row').nth(i); await loc.scrollIntoViewIfNeeded(); const b = await loc.boundingBox(); return b.y + b.height / 2; };
  // mouse drag of the first row below the third: live numbers and no request before Speichern
  puts.length = 0;
  const from = await handleAt(0);
  const target = await rowMid(2);
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x, (from.y + target) / 2, {steps: 6});
  await page.mouse.move(from.x, target + 20, {steps: 8});
  const mid = await rowNums(page);
  check(same(mid, seq(n)), tag + `while dragging the numbers follow the order (${mid.join(',')})`);
  await page.mouse.up();
  const dragged = [ids.tiles[1], ids.tiles[2], ids.tiles[0], ...ids.tiles.slice(3)];
  check(same(await rowTiles(page), dragged), tag + `mouse drag: the row moved to its new place (${(await rowTiles(page)).map(t => ids.tiles.indexOf(t)).join(',')})`);
  check(same(await rowNums(page), seq(n)), tag + 'after the drop the numbers follow the new order');
  check(puts.length === 0, tag + 'nothing is sent while editing');
  await page.click('.pl-discard');
  await page.waitForSelector('.pl-row:not(.editing)');
  check(same(await rowTiles(page), ids.tiles) && puts.length === 0, tag + 'Verwerfen restores the order and sends nothing');

  // touch drag (pointer events from real touch input), then Speichern: one PUT
  await page.click('.pl-edit');
  await page.waitForSelector('.pl-row.editing');
  const cdp = await ctx.newCDPSession(page);
  const touch = (type, x, y) => cdp.send('Input.dispatchTouchEvent', {type, touchPoints: type === 'touchEnd' ? [] : [{x, y}]});
  const f2 = await handleAt(0);
  const t2 = await rowMid(2);
  await touch('touchStart', f2.x, f2.y);
  for (let i = 1; i <= 12; i++) await touch('touchMove', f2.x, f2.y + ((t2 + 20 - f2.y) * i) / 12);
  const touchMid = await rowNums(page);
  await touch('touchEnd');
  check(same(touchMid, seq(n)), tag + 'touch drag: the numbers follow the order while dragging');
  check(same(await rowTiles(page), dragged), tag + 'touch drag: the row moved to its new place');
  await page.click('.pl-save');
  await until(() => puts.length > 0);
  await page.waitForSelector('.pl-row:not(.editing)');
  check(puts.length === 1 && same(puts[0].body, {tile_ids: dragged}), tag + `Speichern sends one PUT with the new order (${puts.length}: ${JSON.stringify(puts.map(p => p.body))})`);
  check(same(await rowTiles(page), dragged) && same(await rowNums(page), seq(n)), tag + 'after saving the list and its numbers show the saved order');
  await page.reload();
  await pickList(page, MAIN);
  await page.waitForFunction(k => document.querySelectorAll('.pl-box:not([hidden]) .pl-row').length === k, n);
  check(same(await rowTiles(page), dragged), tag + 'the saved order is on the device');

  // delete: renumbers at once, Verwerfen restores, Speichern sends once
  puts.length = 0;
  await page.click('.pl-edit');
  await page.waitForSelector('.pl-row.editing');
  await page.locator('.pl-row .pl-del').nth(1).click();
  check((await rowTiles(page)).length === n - 1 && same(await rowNums(page), seq(n - 1)), tag + 'a deleted row leaves the list and the numbers close up');
  await page.click('.pl-discard');
  await page.waitForSelector('.pl-row:not(.editing)');
  check(same(await rowTiles(page), dragged) && puts.length === 0, tag + 'Verwerfen brings the deleted row back');
  await page.click('.pl-edit');
  await page.waitForSelector('.pl-row.editing');
  await page.locator('.pl-row .pl-del').nth(1).click();
  await page.click('.pl-save');
  await until(() => puts.length > 0);
  await page.waitForSelector('.pl-row:not(.editing)');
  check(puts.length === 1 && same(puts[0].body, {tile_ids: dragged.filter((_, i) => i !== 1)}), tag + `deleting and saving sends one PUT (${JSON.stringify(puts.map(p => p.body))})`);

  // Speichern reads the list again and merges (issue #179): a song added elsewhere is appended, one removed elsewhere is dropped, a failed save keeps the edit open
  const J = {Cookie: ids.cookie, 'Content-Type': 'application/json'};
  const device = async () => (await (await fetch(`${base}/api/sound/playlists`, {headers: {Cookie: ids.cookie}})).json()).find(p => p.id === ids[MAIN]).tracks.map(t => t.tile_id);
  const dragFirstBelowThird = async () => {
    const hb = await page.locator('.pl-row .pl-handle').nth(0).boundingBox();
    const rb = await page.locator('.pl-row').nth(2).boundingBox();
    await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2);
    await page.mouse.down();
    await page.mouse.move(hb.x + hb.width / 2, rb.y + rb.height / 2 + 20, {steps: 12});
    await page.mouse.up();
  };
  const startEdit = async () => { await page.click('.pl-edit'); await page.waitForSelector('.pl-row.editing'); await page.locator('.pl-box:not([hidden]) .pl-scroll').evaluate(e => { e.scrollTop = 0; }); };
  // (a) a song added on another panel while editing
  await startEdit();
  await dragFirstBelowThird();
  const draftA = await rowTiles(page);
  const before = await device();
  await fetch(`${base}/api/sound/playlists/${ids[MAIN]}`, {method: 'PUT', headers: J, body: JSON.stringify({add_sound_ids: [ids.extra]})});
  const added = (await device()).find(id => !before.includes(id));
  puts.length = 0;
  await page.click('.pl-save');
  await until(() => puts.length > 0);
  await page.waitForSelector('.pl-row:not(.editing)');
  check(puts.length === 1 && same(puts[0].body, {tile_ids: [...draftA, added]}), tag + `a song added elsewhere is kept and appended (${JSON.stringify(puts.map(p => p.body.tile_ids.length))})`);
  check(same(await device(), [...draftA, added]) && same(await rowTiles(page), [...draftA, added]), tag + 'the device and the page show the merged list');
  // (b) a song removed on another panel while editing: the save does not fail and does not bring it back
  await startEdit();
  await dragFirstBelowThird();
  const draftB = await rowTiles(page);
  const gone = draftB[4];
  await fetch(`${base}/api/sound/playlists/${ids[MAIN]}`, {method: 'PUT', headers: J, body: JSON.stringify({tile_ids: (await device()).filter(id => id !== gone)})});
  puts.length = 0;
  await page.click('.pl-save');
  await until(() => puts.length > 0);
  await page.waitForSelector('.pl-row:not(.editing)');
  const wantB = draftB.filter(id => id !== gone);
  check(puts.length === 1 && same(puts[0].body, {tile_ids: wantB}) && same(await device(), wantB) && same(await rowTiles(page), wantB), tag + 'a song removed elsewhere is dropped, the save works and the page shows the device list');
  // (c) a failed save keeps the edit mode open with the draft
  await startEdit();
  await dragFirstBelowThird();
  const draftC = await rowTiles(page);
  await page.route('**/api/sound/playlists/*', route => (route.request().method() === 'PUT' ? route.fulfill({status: 500, json: {detail: 'boom'}}) : route.continue()));
  await page.click('.pl-save');
  await page.waitForTimeout(500);
  check((await page.locator('.pl-row.editing').count()) === draftC.length && same(await rowTiles(page), draftC) && !(await page.locator('.pl-save').isHidden()), tag + 'a failed save keeps the edit mode open with the draft');
  await page.unroute('**/api/sound/playlists/*');
  await page.click('.pl-save');
  await page.waitForSelector('.pl-row:not(.editing)');
  check(same(await device(), draftC), tag + 'saving again after the failure works');
  await ctx.close();
}

async function pickerSheet(browser, base, size, ids) {
  const tag = `${size.w}x${size.h}: `;
  const {ctx, page} = await open(browser, base, size, ids, 'sound');
  await pickList(page, MAIN);
  await page.click('.music-cols .pl-picker');
  await page.waitForSelector('.pl-sheet-row');
  await page.waitForTimeout(150);
  const sh = await page.evaluate(() => ({
    heights: [...document.querySelectorAll('.pl-sheet-row')].map(r => r.getBoundingClientRect().height),
    marked: [...document.querySelectorAll('.pl-sheet-row[aria-selected="true"] .pl-sheet-name')].map(e => e.textContent),
    names: [...document.querySelectorAll('.pl-sheet-name')].map(e => e.textContent),
    groups: [...document.querySelectorAll('.pl-sheet-group')].map(e => e.dataset.group),
    counts: Object.fromEntries([...document.querySelectorAll('.pl-sheet-row')].map(r => [r.querySelector('.pl-sheet-name').textContent, r.querySelector('.pl-sheet-count').textContent])),
    foot: !!document.querySelector('.pl-sheet-foot button'), rowText: document.querySelector('.pl-sheet-row').textContent,
    inside: (() => { const b = document.querySelector('.pl-sheet').getBoundingClientRect(); return b.left >= 0 && b.right <= innerWidth && b.top >= 0 && b.bottom <= innerHeight; })(),
    native: document.querySelectorAll('select.pl-picker').length}));
  check(sh.heights.length > 0 && sh.heights.every(h => h >= 70), tag + `every picker row is at least 70 px (${Math.min(...sh.heights)})`);
  check(same(sh.marked, [MAIN]), tag + 'the current list is marked');
  check(sh.counts[MAIN].includes('6 Titel'), tag + `the rows show the song count (${sh.counts[MAIN]})`);
  check(same(sh.groups, ['spiel', 'eisdisco', 'weitere', 'eigene']), tag + `group headings in order (${sh.groups.join(',')})`);
  const mineNames = sh.names.filter(n => n.endsWith('179'));
  check(same(mineNames, [SPIEL, STOPP, PAUSE, DISCO, WEITERE, OWN_A, OWN_B, MAIN]), tag + `stored order first, the lists bound to events included, own lists alphabetical (${mineNames.join(', ')})`);
  check(sh.foot && sh.inside && sh.native === 0, tag + 'manage is in the sheet, the sheet is inside the window, no native select');
  check(sh.rowText.includes('\u00b7'), tag + 'a visible separator sits between the name and the count');
  const keys = await page.evaluate(() => document.activeElement?.dataset?.id || null);
  check(keys === ids[MAIN], tag + 'the focus moves into the sheet, to the current list');
  await page.keyboard.press('ArrowDown');
  const after = await page.evaluate(() => document.activeElement?.dataset?.id || null);
  await page.keyboard.press('ArrowUp');
  const back = await page.evaluate(() => document.activeElement?.dataset?.id || null);
  check(after && after !== ids[MAIN] && back === ids[MAIN], tag + 'the arrow keys move between the rows');
  await shot(page, `picker-${size.w}x${size.h}`);
  await page.evaluate(() => { document.querySelector('.pl-sheet-list').scrollTop = 0; });
  await shot(page, `picker-top-${size.w}x${size.h}`);
  await page.keyboard.press('Escape');
  await page.waitForSelector('.pl-sheet', {state: 'detached'});
  check(await page.evaluate(() => document.activeElement?.classList.contains('plp-btn')), tag + 'closing the sheet returns the focus to the picker button');
  await page.click('.music-cols .pl-picker');
  await page.click('.pl-sheet-row:has(.pl-sheet-name:text-is("' + OWN_A + '"))');
  await page.waitForFunction(v => document.querySelector('.music-cols .pl-picker').dataset.value === v, ids[OWN_A]);
  check((await page.locator('.music-cols .pl-picker').textContent()).includes(OWN_A), tag + 'a tap on a row selects that list');
  // a list of the settings file (it has a rank) says in the edit mode that the next sync puts its order back; the owner's own list does not
  await pickList(page, SPIEL);
  await page.waitForSelector('.pl-box:not([hidden]) .pl-row');
  await page.click('.pl-edit');
  check(await page.locator('.pl-sync-hint').isVisible(), tag + 'a synced list shows the sync hint in the edit mode');
  await page.click('.pl-discard');
  await pickList(page, OWN_A);
  await page.waitForSelector('.pl-box:not([hidden]) .pl-row');
  await page.click('.pl-edit');
  check(await page.locator('.pl-sync-hint').isHidden(), tag + 'an own list shows no sync hint');
  await page.click('.pl-discard');
  await page.click('.music-cols .pl-picker');
  await page.click('.pl-sheet-foot button');
  await page.waitForSelector('.pm-row');
  check(true, tag + 'manage (create, rename, delete) opens from the picker');
  await ctx.close();
}

async function gamePlay(browser, base, size, ids) {
  const tag = `${size.w}x${size.h}: `;
  const {ctx, page, posts} = await open(browser, base, size, ids, 'sound');
  await pickList(page, MAIN);
  await page.waitForSelector('#tabbar .tb-play');
  const tap = async sel => { posts.length = 0; await page.click(sel); await until(() => posts.length > 0); await page.waitForTimeout(80); return posts.map(p => [p.path, p.body]); };
  const label = () => page.getAttribute('#tabbar .tb-play', 'aria-label');
  const want = id => [['player/play', {playlist_id: id}]];
  await patch(page, {...PRE, sound: SOUND()});
  await page.waitForTimeout(150);
  check(same(await tap('#tabbar .tb-play'), want(ids[MAIN])) && (await label()).includes(MAIN), tag + `pregame: the selected list plays and the label names it (${await label()})`);
  await patch(page, {...GAME, sound: SOUND()});
  await page.waitForFunction(l => document.querySelector('#tabbar .tb-play').getAttribute('aria-label').includes(l), STOPP);
  check(same(await tap('#tabbar .tb-play'), want(ids[STOPP])), tag + 'in play: the top bar plays the stoppage list, not the selected one');
  check(same(await tap('.tp-play'), want(ids[STOPP])), tag + "in play: the Musik page's own key plays the stoppage list too");
  await patch(page, {...STOPPED, sound: SOUND()});
  await page.waitForTimeout(100);
  check(same(await tap('#tabbar .tb-play'), want(ids[STOPP])), tag + 'clock stopped in play: the stoppage list');
  await patch(page, {...BREAK, sound: SOUND()});
  await page.waitForFunction(l => document.querySelector('#tabbar .tb-play').getAttribute('aria-label').includes(l), PAUSE);
  check(same(await tap('#tabbar .tb-play'), want(ids[PAUSE])), tag + 'in an intermission: the intermission list (full songs)');
  await patch(page, {...GAME, phase: 'final', sound: SOUND()});
  await page.waitForFunction(l => document.querySelector('#tabbar .tb-play').getAttribute('aria-label').includes(l), MAIN);
  check(same(await tap('#tabbar .tb-play'), want(ids[MAIN])), tag + 'after the game: the selected list');
  await patch(page, {...GAME, phase: 'shootout', sound: SOUND()});
  await page.waitForTimeout(100);
  check(same(await tap('#tabbar .tb-play'), want(ids[STOPP])), tag + 'penalty shootout counts as the game: the stoppage list');
  // a bound list without a playable song: the selected list plays and the label says so
  await page.route('**/api/sound/playlists', async route => {
    if (route.request().method() !== 'GET') return route.continue();
    const lists = await (await route.fetch()).json();
    await route.fulfill({json: lists.map(p => (p.id === ids[STOPP] ? {...p, tracks: p.tracks.map(t => ({...t, missing: true}))} : p))});
  });
  await patch(page, {...GAME, sound: SOUND()});
  await page.waitForTimeout(100);
  check(same(await tap('#tabbar .tb-play'), want(ids[MAIN])), tag + 'the stoppage list has no playable song: the selected list plays');
  await page.waitForFunction(l => document.querySelector('#tabbar .tb-play').getAttribute('aria-label').includes(l), MAIN);
  const fb = await label();
  check(fb.includes(MAIN) && fb.includes(STOPP), tag + `the label says why (${fb})`);
  await page.unroute('**/api/sound/playlists');
  await patch(page, {...GAME, disco: {active: true, kind: 'disco'}, sound: SOUND()});
  await page.waitForTimeout(100);
  check(same(await tap('#tabbar .tb-play'), want(ids[MAIN])), tag + 'Eisdisco: the selected list');
  await patch(page, {...GAME, sound: SOUND()});
  // another page: no player is mounted, the bound list still plays (read at the tap)
  await page.evaluate(() => { location.hash = '#more'; });
  await page.waitForSelector('.page-more, #view .page');
  await page.waitForTimeout(250);
  check(same(await tap('#tabbar .tb-play'), want(ids[STOPP])), tag + 'on another page in play: the stoppage list');
  await patch(page, {...PRE, sound: SOUND()});
  await page.waitForTimeout(150);
  check(same(await tap('#tabbar .tb-play'), [['player/play', {}]]), tag + 'on another page before the game: Play resumes the current source');
  await ctx.close();
}

async function spielTab(browser, base, size, ids) {
  const tag = `${size.w}x${size.h}: `;
  const {ctx, page} = await open(browser, base, size, ids, 'sound');
  await page.waitForSelector('#tabbar .tab[data-tab="game"]');
  const info = () => page.evaluate(() => {
    const t = document.querySelector('#tabbar .tab[data-tab="game"]'), o = document.querySelector('#tabbar .tab[data-tab="more"]');
    const r = t.getBoundingClientRect(), cs = getComputedStyle(t), after = getComputedStyle(t, '::after');
    return {live: t.classList.contains('live'), bg: cs.backgroundColor, otherBg: getComputedStyle(o).backgroundColor, dot: after.content !== 'none' && after.content !== 'normal',
      label: t.getAttribute('aria-label'), w: r.width, inside: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight,
      icon: !!t.querySelector('.icon') && t.querySelector('.icon').getBoundingClientRect().width > 0, labelShown: [...t.querySelectorAll('span:not(.icon)')].some(s => s.getBoundingClientRect().width > 0)};
  });
  await patch(page, {...PRE, sound: SOUND()});
  await page.waitForTimeout(150);
  check(!(await info()).live, tag + 'pregame: the Spiel tab is not highlighted');
  for (const hash of ['sound', 'more', 'light', 'mode', 'start']) {
    await page.evaluate(h => { location.hash = '#' + h; }, hash);
    await patch(page, {...GAME, sound: SOUND()});
    await page.waitForTimeout(200);
    const i = await info();
    check(i.live && i.bg !== i.otherBg && i.dot && /läuft/.test(i.label), tag + `#${hash} while a game is on: selected colour, running dot, label "${i.label}"`);
    check(i.w >= 55 && i.inside && i.icon,  tag + `#${hash}: the Spiel tab is reachable (${Math.round(i.w)} px wide, icon shown, label ${i.labelShown ? 'shown' : 'collapsed'})`);
  }
  await page.evaluate(() => { location.hash = '#sound'; });
  await patch(page, {...BREAK, sound: SOUND()});
  await page.waitForTimeout(150);
  check((await info()).live, tag + 'intermission: highlighted');
  await patch(page, {...GAME, phase: 'shootout', sound: SOUND()});
  await page.waitForTimeout(150);
  check((await info()).live, tag + 'penalty shootout: highlighted');
  await patch(page, {...GAME, phase: 'final', sound: SOUND()});
  await page.waitForTimeout(150);
  check(!(await info()).live, tag + 'after the game: not highlighted');
  await patch(page, {...GAME, disco: {active: true, kind: 'disco'}, sound: SOUND()});
  await page.waitForTimeout(150);
  check(!(await info()).live, tag + 'Eisdisco: not highlighted');
  await patch(page, {...GAME, sound: SOUND()});
  await page.waitForTimeout(150);
  await shot(page, `spiel-tab-${size.w}x${size.h}`);
  await ctx.close();
}

/** A list of 260 songs (the owner's Pause list has 254) where #123 plays: the playing marker fits the number column (3 digits plus the marker),
 * with at least 12 px to the text or cover, in normal and edit mode. */
async function bigList(browser, base, size, ids) {
  const tag = `${size.w}x${size.h}: `;
  const H = {Cookie: ids.cookie}, J = {...H, 'Content-Type': 'application/json'};
  const added = [];
  for (let k = 0; k < 6; k++) {                  // the upload takes 50 files per request
    const form = new FormData();
    for (let i = k * 50 + 1; i <= Math.min(260, k * 50 + 50); i++) form.append('files', new Blob([wav(100 + i)], {type: 'audio/wav'}), `Gross ${String(i).padStart(3, '0')}.wav`);
    added.push(...(await (await fetch(base + '/api/sound/library/upload', {method: 'POST', headers: H, body: form})).json()).added);
  }
  const pl = await (await fetch(base + '/api/sound/playlists', {method: 'POST', headers: J, body: JSON.stringify({name: 'Gross179'})})).json();
  const done = await (await fetch(base + '/api/sound/playlists/' + pl.id, {method: 'PUT', headers: J, body: JSON.stringify({add_sound_ids: added.map(x => x.id)})})).json();
  check(done.tracks.length === 260, tag + `the big list has 260 songs (${done.tracks.length})`);
  const {ctx, page} = await open(browser, base, size, {...ids, [MAIN]: pl.id}, 'sound');
  await pickList(page, 'Gross179');
  await page.waitForFunction(() => document.querySelectorAll('.pl-box:not([hidden]) .pl-row').length === 260);
  const tile = done.tracks[122].tile_id;
  await patch(page, {sound: {...SOUND(), music: {...QUIET, playing: true, tile_id: tile, name: 'x', pos_ms: 1000, dur_ms: 60000},
    player: {source: 'playlist', playlist_id: pl.id, volume: null, tile_id: tile, title: 'x', playing: true, paused: false}}});
  await page.waitForSelector('.pl-row.playing');
  const probe = () => page.evaluate(() => {
    const row = document.querySelector('.pl-row.playing'), num = row.querySelector('.pl-num');
    row.scrollIntoView({block: 'center'});
    const n = num.getBoundingClientRect(), next = num.nextElementSibling.getBoundingClientRect();
    const range = document.createRange(); range.selectNodeContents(num);
    return {text: num.textContent, fits: num.scrollWidth <= num.clientWidth + 0.5, gap: next.left - n.right, content: range.getBoundingClientRect().left >= n.left - 0.5};
  });
  // issue #237: the top bar's speaker fits its box at every level (the strokes of the outer arc used to reach past the edge)
  for (const pct of [100, 80, 50, 20, 0]) {
    await patch(page, {sound: {volume: {master: pct / 100, music: 1}}});
    await page.waitForFunction(p => document.querySelector('#tabbar .vol-btn-pct')?.textContent === p + '%', pct);
    const v = await page.evaluate(() => {
      const svg = document.querySelector('#tabbar .vol-btn-icon svg');
      let r = {l: 99, t: 99, r: -99, b: -99};
      for (const el of svg.querySelectorAll('path,circle')) {
        const bb = el.getBBox(), w = parseFloat(getComputedStyle(el).strokeWidth) / 2;
        r = {l: Math.min(r.l, bb.x - w), t: Math.min(r.t, bb.y - w), r: Math.max(r.r, bb.x + bb.width + w), b: Math.max(r.b, bb.y + bb.height + w)};
      }
      return r;
    });
    check(v.l >= 0 && v.t >= 0 && v.r <= 24 && v.b <= 24, tag + `top bar speaker at ${pct}% fits its 24 x 24 box (${JSON.stringify(v)})`);
    if (pct === 100) await page.locator('#tabbar .vol-wrap').screenshot({path: SHOTS ? path.join(SHOTS, `volume-100-${size.w}x${size.h}.png`) : undefined, scale: 'device'});
  }
  await patch(page, {sound: {volume: {master: 0.8, music: 1}}});
  for (const mode of ['normal', 'edit']) {
    if (mode === 'edit') { await page.click('.pl-edit'); await page.waitForSelector('.pl-row.editing'); }
    const r = await probe();
    check(r.text === '123' && r.fits && r.content, tag + `${mode}: the marker and #123 fit the number column`);
    check(r.gap >= 12, tag + `${mode}: at least 12 px between the number and the text or cover (${Math.round(r.gap)} px)`);
    await shot(page, `playing-row-${mode}-${size.w}x${size.h}`);
  }
  await ctx.close();
}

async function startServer() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-music179-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  return {base, stop: () => { srv.kill(); fs.rmSync(data, {recursive: true, force: true}); }};
}

async function main() {
  const {chromium} = loadPlaywright();
  const browser = await chromium.launch();
  try {
    if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) {       // a fresh server per size: the Musik checks edit the main list
      const url = opt('--url');
      const srv = url ? {base: url, stop: () => {}} : await startServer();
      try {
        const ids = await seed(srv.base);
        if (size.w >= 760) {
          await pickerSheet(browser, srv.base, size, ids);
          await gamePlay(browser, srv.base, size, ids);
          await spielTab(browser, srv.base, size, ids);
          await musikPage(browser, srv.base, size, ids);
        }
        await bigList(browser, srv.base, size, ids);
      } finally { srv.stop(); }
    }
  } catch (e) {
    failures.push(String((e && e.stack) || e));
    console.error(e);
  } finally {
    await browser.close();
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('all ok');
}
main();
