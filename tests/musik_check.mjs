// The Musik page (issue #109) in a real browser against `serve --mock` on a private port:
//   1280x800 and 800x480: two columns (controls left about one third, the playlist right two thirds); the controls (now playing, the five
//   transport keys, the volume key) are fully inside the window and the controls column does not scroll, also under MUSIK STOPP; the
//   playlist column scrolls inside its card, the page does not; the song that plays is highlighted and scrolled into view (and again when
//   the song changes); 390x844: the columns are stacked, controls first, and the playing song is in view inside its list.
//   Play/Pause still sends what it sent before: a pause while music is audible, a play with the selected playlist otherwise, an unlock under MUSIK STOPP.
// Nothing is played: the sound calls are answered by the test (the mock server has no audio player; the playing state is injected).
//
//   node tests/musik_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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

// The playlist picker is a sheet (issue #179): open it from its button and tap the row of the list.
const pickList = async (page, label, scope = '') => {
  await page.waitForFunction(sel => document.querySelector(sel)?.dataset.value, scope + ' .pl-picker');
  await page.click(scope + ' .pl-picker');
  await page.click(`.pl-sheet-row:has(.pl-sheet-name:text-is("${label}"))`);
};

const LIST = 'Musik109', BOUND = 'Tor Gast 109';
function wav() {
  const n = 4000, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22); b.writeUInt32LE(8000, 24); b.writeUInt32LE(16000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34);
  b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  return b;
}
/** A playlist of 16 tiny songs (more than fit the list at any size); returns {id, tiles: [tile ids]}. */
async function seed(base) {
  const un = await fetch(base + '/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})});
  const H = {Cookie: (un.headers.get('set-cookie') || '').split(';')[0]};
  const J = {...H, 'Content-Type': 'application/json'};
  const form = new FormData();
  for (let i = 1; i <= 16; i++) form.append('files', new Blob([wav()], {type: 'audio/wav'}), `Song ${String(i).padStart(2, '0')}.wav`);
  const up = await (await fetch(base + '/api/sound/library/upload', {method: 'POST', headers: H, body: form})).json();
  const pl = await (await fetch(base + '/api/sound/playlists', {method: 'POST', headers: J, body: JSON.stringify({name: LIST})})).json();
  const done = await (await fetch(base + '/api/sound/playlists/' + pl.id, {method: 'PUT', headers: J, body: JSON.stringify({add_sound_ids: up.added.map(x => x.id)})})).json();
  const bound = await (await fetch(base + '/api/sound/playlists', {method: 'POST', headers: J, body: JSON.stringify({name: BOUND})})).json();
  await fetch(base + '/api/sound/events/goal_guest', {method: 'PUT', headers: J, body: JSON.stringify({playlist_id: bound.id})});
  return {id: done.id, tiles: done.tracks.map(t => t.tile_id)};
}

const inject = (page, sound) => page.evaluate(async x => {
  const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  for (let i = 0; i < 100 && !c.state?.clock; i++) await new Promise(r => setTimeout(r, 50));      // the first websocket snapshot is in before the sound state is merged into it
  c.setState({...c.state, sound: {...c.state.sound, ...x}});
}, sound);
const playing = (list, tile) => ({available: true, locked: false, music: {playing: true, paused: false, held: false, user_paused: false, tile_id: tile, name: 'x', pos_ms: 4000, dur_ms: 60000},
  player: {source: 'playlist', playlist_id: list.id, volume: null, tile_id: tile, title: 'x', playing: true, paused: false}});
const idle = list => ({available: true, locked: false, music: {playing: false, paused: false, held: false, user_paused: false, tile_id: null, name: null, pos_ms: null, dur_ms: null},
  player: {source: null, playlist_id: null, volume: null, tile_id: null, title: null, playing: false, paused: false}});

async function run(browser, base, size, list) {
  const tag = `${size.w}x${size.h}: `;
  const phone = size.w < 760;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const calls = [];
  await page.routeWebSocket(/\/ws$/, ws => {      // the first snapshot only: the injected sound state is not overwritten
    const server = ws.connectToServer();
    let first = true;
    server.onMessage(m => { if (first) { first = false; ws.send(m); } });
  });
  for (const p of ['player/pause', 'player/play', 'lock', 'unlock']) {
    await page.route('**/api/sound/' + p, async route => { calls.push({path: p, body: route.request().postDataJSON()}); await route.fulfill({json: {}}); });
  }
  await page.goto(`${base}/panel#sound`);
  await page.waitForSelector('.music-cols .pl-picker');
  await pickList(page, LIST);
  await page.waitForSelector('.pl-row');
  check(await page.locator('.pl-row').count() === 16, tag + 'the playlist shows 16 songs');
  await page.click('.music-cols .pl-picker');
  check(await page.locator(`.pl-sheet-row:has(.pl-sheet-name:text-is("${BOUND}"))`).count() === 1, tag + 'the picker also lists a playlist bound to a game event (#179)');
  await page.click('.pl-sheet .dialog-x');
  const tile = n => list.tiles[n - 1];

  // ---- the columns
  const left = await rect(page, '.music-left'), right = await rect(page, '.player-panel');
  if (phone) {
    check(right.t >= left.b - 1 && Math.abs(left.l - right.l) < 2, tag + `stacked, controls first (left bottom ${Math.round(left.b)}, list top ${Math.round(right.t)})`);
  } else {
    const total = right.r - left.l, share = left.w / total;
    check(right.l >= left.r - 1 && Math.abs(left.t - right.t) < 2, tag + 'two columns side by side');
    check(share > 0.27 && share < 0.38 && right.w > 1.7 * left.w, tag + `controls one third, list two thirds (${Math.round(share * 100)} % / ${Math.round(right.w)} px vs ${Math.round(left.w)} px)`);
  }

  // ---- the controls are whole, also with MUSIK STOPP, and the controls column does not scroll
  const controls = async why => {
    for (const sel of ['.transport', '.tp-title', '.tp-bar', '.tp-btn:nth-child(1)', '.tp-play', '.tp-btn:nth-child(3)', '.tp-btn:nth-child(4)', '.tp-btn:nth-child(5)', '.vol-btn']) {
      const r = await rect(page, '.music-left ' + sel);
      const inside = r && r.l >= -0.5 && r.r <= size.w + 0.5 && r.t >= 0 && r.b <= size.h + 0.5;
      check(!!inside, tag + `${why}: ${sel} is inside the window${r ? '' : ' (missing)'}`);
    }
    const sc = await page.evaluate(() => { const l = document.querySelector('.music-left'); return {sh: l.scrollHeight, ch: l.clientHeight, doc: document.scrollingElement.scrollHeight - innerHeight}; });
    if (!phone) check(sc.sh <= sc.ch + 1, tag + `${why}: the controls column does not scroll (${sc.sh} of ${sc.ch})`);
    const ts = await page.evaluate(() => [...document.querySelectorAll('.music-left .tp-btn, .music-left .vol-btn')].map(e => { const r = e.getBoundingClientRect(); return Math.min(r.width, r.height); }));
    check(ts.every(v => v >= 55), tag + `${why}: every control is at least 55 px (${ts.map(Math.round).join(', ')})`);
  };
  await inject(page, playing(list, tile(12)));
  await controls('playing');
  await inject(page, {locked: true, music: {...playing(list, tile(12)).music, playing: false, held: true}});
  await page.waitForSelector('.sound-locked-banner:not([hidden])');
  await controls('MUSIK STOPP');
  await inject(page, {locked: false});
  await page.waitForSelector('.sound-locked-banner', {state: 'hidden'});

  // ---- the playlist column scrolls inside its card, the page does not
  const sc = await page.evaluate(() => { const s = document.querySelector('.pl-scroll'); return {sh: s.scrollHeight, ch: s.clientHeight, page: document.querySelector('.page-sound').scrollTop, doc: document.scrollingElement.scrollTop}; });
  check(sc.sh > sc.ch, tag + `the list scrolls inside its card (${sc.sh} > ${sc.ch})`);

  // ---- the current song is highlighted and in view
  const inView = n => page.evaluate(t => {
    const row = [...document.querySelectorAll('.pl-row')].find(r => r.dataset.tile === t), box = document.querySelector('.pl-scroll');
    if (!row) return null;
    const r = row.getBoundingClientRect(), b = box.getBoundingClientRect();
    return {playing: row.classList.contains('playing'), vis: r.top >= b.top - 1 && r.bottom <= b.bottom + 1, top: box.scrollTop, others: document.querySelectorAll('.pl-row.playing').length, doc: document.scrollingElement.scrollTop};
  }, tile(n));
  let v = await inView(12);
  check(v && v.playing && v.others === 1, tag + 'song 12 is the one highlighted row');
  check(v && v.vis && v.top > 0, tag + `song 12 is scrolled into view inside the list (scrollTop ${v && Math.round(v.top)})`);
  check(v && v.doc === 0, tag + 'only the list scrolled, not the page');
  await inject(page, playing(list, tile(2)));
  check(await until(async () => { const w = await inView(2); return w && w.playing && w.vis && w.others === 1; }), tag + 'song 2 takes over the highlight and is in view again');
  // a manual scroll stays while the same song plays
  await page.evaluate(() => { document.querySelector('.pl-scroll').scrollTop = 400; });
  await inject(page, playing(list, tile(2)));
  check((await page.evaluate(() => document.querySelector('.pl-scroll').scrollTop)) > 100, tag + 'a manual scroll is not undone while the same song plays');
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `musik-${size.w}x${size.h}.png`)});

  // ---- Play/Pause sends what it sent before
  await inject(page, playing(list, tile(5)));
  calls.length = 0;
  await page.locator('.tp-play').click();
  check(await until(() => calls.length === 1), tag + 'Play/Pause while music plays sends one request');
  check(calls[0]?.path === 'player/pause', tag + `... a pause (${calls[0]?.path})`);
  await inject(page, idle(list));
  calls.length = 0;
  await page.locator('.tp-play').click();
  check(await until(() => calls.length === 1), tag + 'Play/Pause with nothing audible sends one request');
  check(calls[0]?.path === 'player/play' && calls[0].body?.playlist_id === list.id, tag + `... a play of the selected playlist (${JSON.stringify(calls[0])})`);
  await inject(page, {locked: true, music: {...idle(list).music, held: true}});
  calls.length = 0;
  await page.locator('.tp-play').click();
  check(await until(() => calls.length === 1) && calls[0].path === 'unlock', tag + `Play/Pause under MUSIK STOPP unlocks (${calls[0]?.path})`);
  await ctx.close();
}

// ---- issue #109 review: the volume popover, the Bluetooth box and the header keys at every size
const BT_EXT = {controls: true, bluetooth: {available: true, name: 'Stadion', pairing: false, busy: null, connected: {name: 'Pixel 8', address: 'AA:01'},
  devices: [{name: 'Pixel 8', address: 'AA:01', connected: true, last_connected: 1700000000}, {name: 'iPhone Anna', address: 'AA:02', connected: false, last_connected: 1690000000},
    {name: 'Galaxy Tom', address: 'AA:03', connected: false, last_connected: 1680000000}, {name: 'Moto', address: 'AA:04', connected: false, last_connected: null}]}};
const insideWin = (r, size, m = 0) => r && r.l >= m - 0.5 && r.t >= m - 0.5 && r.r <= size.w - m + 0.5 && r.b <= size.h - m + 0.5;

async function popCheck(page, size, tag, btnSel, why) {
  await page.locator(btnSel).click();
  await page.waitForSelector('.vol-pop:not([hidden])');
  const pop = await page.evaluate(() => { const e = [...document.querySelectorAll('.vol-pop')].find(x => !x.hidden); const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; });
  check(insideWin(pop, size), tag + `${why}: the volume popover is fully inside the window (${Math.round(pop.l)},${Math.round(pop.t)} to ${Math.round(pop.r)},${Math.round(pop.b)})`);
  // the slider is reachable: the point in the middle of its track hits the popover, and a touch drag moves it
  const sl = await page.evaluate(() => { const e = [...document.querySelectorAll('.vol-pop')].find(x => !x.hidden).querySelector('.cres-track'); const r = e.getBoundingClientRect(); return {x: r.left, y: r.top + r.height / 2, w: r.width}; });
  const hit = await page.evaluate(([x, y]) => !!document.elementFromPoint(x, y)?.closest('.vol-pop'), [sl.x + sl.w / 2, sl.y]);
  check(hit, tag + `${why}: the slider is the topmost element at its middle`);
  const val = () => page.evaluate(() => Number([...document.querySelectorAll('.vol-pop')].find(x => !x.hidden).querySelector('[role=slider]').getAttribute('aria-valuenow')));
  const cdp = await page.context().newCDPSession(page);
  const touch = (type, x) => cdp.send('Input.dispatchTouchEvent', {type, touchPoints: type === 'touchEnd' ? [] : [{x, y: sl.y}]});
  await touch('touchStart', sl.x + sl.w * 0.9);
  await touch('touchMove', sl.x + sl.w * 0.2);
  await touch('touchEnd');
  const v = await val();
  check(v <= 30, tag + `${why}: a touch drag sets the volume (${v} %)`);
  await cdp.detach();
  await page.keyboard.press('Escape');
  await page.waitForSelector('.vol-pop', {state: 'hidden', timeout: 2000}).catch(() => {});
}

async function extras(browser, base, size, list) {
  const tag = `${size.w}x${size.h} extras: `;
  const phone = size.w < 760;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.route('**/api/sound/external', route => route.fulfill({json: BT_EXT}));
  await page.route('**/api/sound/usb', route => route.fulfill({json: {volumes: [{path: '/media/usb', label: 'STICK'}]}}));
  await page.route('**/api/sound/usb/files*', route => route.fulfill({json: {files: []}}));
  await page.goto(`${base}/panel#sound`);
  await page.waitForSelector('.music-cols .pl-picker');
  await page.waitForSelector('.src-tab[data-kind=usb]:not([hidden])');
  await pickList(page, LIST);
  await page.waitForSelector('.pl-row');

  // 1. the volume popover opens where it fits, from the Musik key and from the top bar's key
  await popCheck(page, size, tag, '.music-left .vol-btn', 'Musik volume key');
  await popCheck(page, size, tag, '#tabbar .vol-btn', 'top bar volume key');

  // 3. the header keys are one row, also with a USB stick, and the list keeps room
  const tops = await page.evaluate(() => ['.src-tab[data-kind=playlist]', '.pl-picker', '.src-tab[data-kind=usb]', '.src-connect'].map(s => { const e = document.querySelector('.music-cols ' + s); const r = e.getBoundingClientRect(); return {s, t: (r.top + r.bottom) / 2, b: r.bottom, w: r.width}; }));
  check(size.w > 1000 || phone ? true : tops.every(x => Math.abs(x.t - tops[0].t) < 8 && x.w > 0), tag + `the source keys are one row (${tops.map(x => Math.round(x.t)).join(', ')})`);
  const lh = await page.evaluate(() => document.querySelector('.music-cols .pl-scroll').clientHeight);
  check(phone || lh >= 150, tag + `the playlist keeps at least three rows with a USB stick (${lh} px)`);

  // 2. the Bluetooth box with a connected phone: its row and the Disconnect key are whole, the list scrolls inside
  await page.locator('.music-cols .src-connect').click();
  await page.waitForSelector('.bt-row.connected .bt-disconnect');
  const bt = await page.evaluate(() => {
    const q = s => { const r = document.querySelector(s).getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom}; };
    const sc = document.querySelector('.bt-scroll');
    return {box: q('.bt-scroll'), row: q('.bt-row.connected'), dis: q('.bt-row.connected .bt-disconnect'), sh: sc.scrollHeight, ch: sc.clientHeight, oy: getComputedStyle(sc).overflowY, leave: q('.ext-actions .btn')};
  });
  const within = (a, b) => a.t >= b.t - 1 && a.b <= b.b + 1;
  check(within(bt.row, bt.box) && within(bt.dis, bt.box), tag + `the connected phone's row and Disconnect key are whole inside the list (list ${Math.round(bt.box.t)}-${Math.round(bt.box.b)}, row ${Math.round(bt.row.t)}-${Math.round(bt.row.b)})`);
  check(phone || (insideWin(bt.dis, size) && insideWin(bt.leave, size)), tag + 'the Disconnect and the Back key are inside the window');
  check(bt.ch >= 72 && bt.oy === 'auto', tag + `the known devices scroll inside their list (${bt.sh} in ${bt.ch}, overflow ${bt.oy})`);
  await ctx.close();
}

// ---- issue #123: title, artist and length from the tags; the file name when untagged; album and track order in the library and USB views
const LONG = 'Ein sehr langer Titel der garantiert nicht in eine Zeile des Musik Fensters passt und deshalb gekuerzt werden muss';
const TL = 'Tags123';
// album and track number are out of order on purpose: a user playlist is a curated order and must never be sorted by them
const trk = (i, o) => ({tile_id: 'tg' + i, sound_id: 's' + i, name: o.name, title: o.title ?? '', artist: o.artist ?? '', album: o.album ?? '', track: o.track ?? null, duration_ms: o.dur ?? 185000, missing: false});
const TRACKS = [trk(1, {name: 'Thunderstruck', title: 'Thunderstruck', artist: 'AC/DC', dur: 292000, album: 'Zulu', track: 9}), trk(2, {name: 'dateiname_ohne_tags', dur: 61000, album: 'Alpha', track: 5}),
  trk(3, {name: 'lang', title: LONG, artist: 'Kapelle ' + LONG, dur: 95000, album: 'Alpha', track: 1}), trk(4, {name: 'Zebra', title: 'Zebra', artist: 'Band Z', album: 'Beta', track: 2})];
const LIB = [['b2', 'Beta 2', 'Beta', 2], ['a2', 'Alpha 2', 'Alpha', 2], ['b1', 'Beta 1', 'Beta', 1], ['a1', 'Alpha 1', 'Alpha', 1], ['x', 'Ohne Album', '', null]]
  .map(([id, t, album, track]) => ({id, name: t + '.mp3', ext: 'mp3', size: 1, duration_ms: 1000, title: t, artist: 'Art ' + id, album, track}));
const USB_TAGGED = [['z/b2.mp3', 'Beta 2', 'Beta', 2], ['z/a2.mp3', 'Alpha 2', 'Alpha', 2], ['z/b1.mp3', 'Beta 1', 'Beta', 1], ['z/a1.mp3', 'Alpha 1', 'Alpha', 1]]
  .map(([path, title, album, track]) => ({path, size: 1, title, artist: 'U', album, track}));
const USB_PLAIN = ['z/c.mp3', 'z/a.mp3', 'z/b.mp3'].map(path => ({path, size: 1, title: '', artist: '', album: '', track: null}));
const texts = (page, sel) => page.evaluate(s => [...document.querySelectorAll(s)].map(e => e.textContent), sel);

async function tagsCheck(browser, base, size) {
  const tag = `${size.w}x${size.h} tags: `;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.routeWebSocket(/\/ws$/, ws => {      // the first snapshot only: the injected sound state is not overwritten by a later one (the race of #208)
    const server = ws.connectToServer();
    let first = true;
    server.onMessage(m => { if (first) { first = false; ws.send(m); } });
  });
  let usb = USB_TAGGED;
  await page.route('**/api/sound/playlists', route => (route.request().method() === 'GET'
    ? route.fulfill({json: [{id: TL, name: TL, tracks: TRACKS, bound: [], shuffle: false, repeat: true}]}) : route.continue()));
  await page.route('**/api/sound/library', route => route.fulfill({json: {sounds: LIB}}));
  await page.route('**/api/sound/usb', route => route.fulfill({json: {volumes: [{path: '/media/usb', label: 'STICK'}]}}));
  await page.route('**/api/sound/usb/files*', route => route.fulfill({json: {files: usb}}));
  await page.goto(`${base}/panel#sound`);
  await page.waitForSelector('.music-cols .pl-picker');
  await pickList(page, TL);
  await page.waitForSelector('.pl-row');
  const rowsOf = sel => texts(page, '.player-panel .pl-box:not([hidden]) ' + sel);
  // the curated playlist keeps its order; tagged rows show title and artist, an untagged one its file name, the length as m:ss
  check((await rowsOf('.pl-title')).join('|') === ['Thunderstruck', 'dateiname_ohne_tags', LONG, 'Zebra'].join('|'), tag + 'playlist rows: titles in the playlist order, the file name when untagged');
  const arts = await rowsOf('.pl-artist');
  check(arts[0] === 'AC/DC' && arts[1] === '' && arts[3] === 'Band Z', tag + `playlist rows: the artist is the second line, empty when untagged (${JSON.stringify(arts)})`);
  check((await rowsOf('.pl-time')).slice(0, 3).join('|') === '4:52|1:01|1:35', tag + 'playlist rows: the length');
  const cut = await page.evaluate(() => {
    const r = document.querySelectorAll('.pl-box:not([hidden]) .pl-row')[2];
    const t = r.querySelector('.pl-title'), a = r.querySelector('.pl-artist'), b = r.getBoundingClientRect(), box = r.parentElement.getBoundingClientRect();
    const cutOff = e => e.scrollWidth > e.clientWidth && getComputedStyle(e).textOverflow === 'ellipsis';
    return {t: cutOff(t), a: cutOff(a), inside: b.right <= box.right + 1 && b.height < 80};
  });
  check(cut.t && cut.a && cut.inside, tag + `a long title and artist are cut with an ellipsis inside the row (${JSON.stringify(cut)})`);
  // now playing: title and artist of the playing tile; an untagged song shows its name; the snapshot's artist serves a song no list knows
  const np = (tile, name, artist) => inject(page, {available: true, locked: false, music: {playing: true, paused: false, held: false, user_paused: false, tile_id: tile, name, artist, pos_ms: 1000, dur_ms: 60000},
    player: {source: 'playlist', playlist_id: TL, volume: null, tile_id: tile, title: name, playing: true, paused: false}});
  const nowIs = async (ttl, art) => until(async () => (await page.locator('.music-left .tp-title').textContent()) === ttl && (await page.locator('.music-left .tp-artist').textContent()) === art);
  await np('tg1', 'Thunderstruck', 'AC/DC');
  check(await nowIs('Thunderstruck', 'AC/DC'), tag + 'now playing: title and artist');
  await np('tg2', 'dateiname_ohne_tags', '');
  check(await nowIs('dateiname_ohne_tags', ''), tag + 'now playing: an untagged song shows its file name and no artist');
  await np('unknown', 'Fremd', 'Von Draussen');
  check(await nowIs('Fremd', 'Von Draussen'), tag + 'now playing: the snapshot artist when no list knows the song');
  // the library picker: album, then track
  await page.locator('.pl-box:not([hidden]) .pl-head .btn').first().click();
  await page.waitForSelector('.pl-add-row');
  check((await texts(page, '.pl-add-row .pa-title')).join('|') === 'Alpha 1|Alpha 2|Beta 1|Beta 2|Ohne Album', tag + 'library picker: ordered by album, then track number, untagged last');
  check((await texts(page, '.pl-add-row .pa-artist'))[0] === 'Art a1', tag + 'library picker: the artist as the second line');
  await page.keyboard.press('Escape');
  await page.waitForSelector('.pl-add-row', {state: 'detached', timeout: 3000}).catch(() => {});
  // USB: album, then track; without track numbers the stick's own order
  await page.locator('.src-tab[data-kind=usb]').click();
  await page.waitForSelector('.pl-usb-row');
  check((await texts(page, '.pl-usb-row .pl-title')).join('|') === 'Alpha 1|Alpha 2|Beta 1|Beta 2', tag + 'USB list: ordered by album, then track number');
  usb = USB_PLAIN;
  await page.locator('.src-tab[data-kind=playlist]').click();
  await page.locator('.src-tab[data-kind=usb]').click();
  check(await until(async () => (await texts(page, '.pl-usb-row .pl-title')).join('|') === 'c.mp3|a.mp3|b.mp3'), tag + 'USB list without track numbers: the stick order, the file name as title');
  if (SHOTS && size.w === 1280) {
    await page.locator('.src-tab[data-kind=playlist]').click();
    await np('tg1', 'Thunderstruck', 'AC/DC');
    await page.waitForSelector('.pl-row');
    await page.screenshot({path: path.join(SHOTS, 'musik-tags-1280x800.png')});
  }
  await ctx.close();
}

// ---- issue #123, the other places: admin library and tile picker, the pregame artist line, the Spiel strip, the trainer page
async function tagsMore(browser, base, size) {
  const tag = `${size.w}x${size.h} tags: `;
  const mk = async () => {
    const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
    await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
    const page = await ctx.newPage();
    await page.routeWebSocket(/\/ws$/, ws => {      // the first snapshot only: the injected sound state is not overwritten
      const server = ws.connectToServer();
      let first = true;
      server.onMessage(m => { if (first) { first = false; ws.send(m); } });
    });
    return {ctx, page};
  };
  const libSounds = [...LIB.map(s => ({...s, used_by: []})), {id: 'u', name: 'nur_dateiname.mp3', ext: 'mp3', size: 1, duration_ms: 1000, title: '', artist: '', album: '', track: null, used_by: []}];
  const stateWith = (page, music) => inject(page, {available: true, locked: false, music: {playing: true, paused: false, held: false, user_paused: false, tile_id: 'x1', pos_ms: 1000, dur_ms: 60000, ...music},
    player: {source: 'playlist', playlist_id: TL, volume: null, tile_id: music.tile_id || 'x1', title: music.name, playing: true, paused: false}});

  // admin: library list and the tile dialog's sound picker show the tags, the file name when untagged
  {
    const {ctx, page} = await mk();
    await page.route('**/api/sound/library', route => (route.request().method() === 'GET' ? route.fulfill({json: {sounds: libSounds}}) : route.continue()));
    await page.goto(`${base}/panel#more`);
    await page.evaluate(() => fetch('/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})}));
    await page.evaluate(() => { location.hash = '#admin/sounds'; });
    await page.reload();                 // the unlock cookie is read on load
    await page.click('.sd-tabs [data-tab="library"]');
    await page.waitForSelector('.lib-row[data-sound]');
    const names = await texts(page, '.lib-row[data-sound] .lib-name strong'), subs = await texts(page, '.lib-row[data-sound] .lib-name small');
    check(names.join('|') === 'Beta 2|Alpha 2|Beta 1|Alpha 1|Ohne Album|nur_dateiname.mp3', tag + `admin library: title, the file name when untagged (${JSON.stringify(names)})`);
    check(subs[0] === 'Art b2 · MP3' && subs[5] === 'MP3', tag + `admin library: artist and type under the title (${JSON.stringify(subs)})`);
    await page.click('.sd-tabs [data-tab="tools"]');          // Weitere Werkzeuge: Kacheln
    await page.locator('.sa-tools-card .lib-actions .btn-blue').first().click();
    await page.waitForSelector('.dialog-tile select.text-input');
    const opts = await page.evaluate(() => [...document.querySelectorAll('.dialog-tile select.text-input')].flatMap(sel => [...sel.options]).map(o => o.textContent));
    check(opts.includes('Art b2 - Beta 2 (0:01)') && opts.includes('nur_dateiname.mp3 (0:01)'), tag + `tile dialog: the sound picker shows "Artist - Title", the file name when untagged (${JSON.stringify(opts.slice(0, 3))})`);
    await ctx.close();
  }
  // pregame: the artist line wraps (no ellipsis, nothing cut)
  {
    const {ctx, page} = await mk();
    await fetch(base + '/api/reset', {method: 'POST'});      // before the page loads: its first (and only) snapshot already is the pregame
    await page.goto(`${base}/panel#game`);
    await page.waitForSelector('.pg-now');
    let a = null;
    for (let attempt = 0; attempt < 3 && !(a && a.lines > 0); attempt++) {      // a websocket that reconnected would replace the injected state: inject again
      await stateWith(page, {name: 'Thunderstruck', artist: 'Kapelle ' + LONG});
      await until(async () => (await page.locator('.pg-now-artist').textContent()).startsWith('Kapelle'));
      a = await page.evaluate(() => {
        const e = document.querySelector('.pg-now-artist'), p = document.querySelector('.pg-now').getBoundingClientRect(), r = e.getBoundingClientRect(), lh = parseFloat(getComputedStyle(e).lineHeight) || 16;
        return {wrap: getComputedStyle(e).whiteSpace, cut: e.scrollWidth > e.clientWidth, lines: Math.round(r.height / lh), inside: r.right <= p.right + 1 && r.left >= p.left - 1};
      });
    }
    check(a.wrap === 'normal' && !a.cut && a.lines >= 2 && a.inside, tag + `pregame: a long artist wraps inside the card (${JSON.stringify(a)})`);
    await ctx.close();
  }
  // the Spiel strip: a labelled tile (no artist in the snapshot) shows only its label, a tagged song "Artist - Title"
  {
    const {ctx, page} = await mk();
    await fetch(base + '/api/reset', {method: 'POST'}); await fetch(base + '/api/pregame/begin', {method: 'POST'});      // before the page loads: its first (and only) snapshot already is the game
    await page.goto(`${base}/panel#game`);
    await page.waitForSelector('.sound-strip .ss-text');
    const strip = () => page.locator('.sound-strip .ss-text').first().textContent();
    await stateWith(page, {name: 'Torhorn', artist: ''});
    check(await until(async () => (await strip()).startsWith('Torhorn')), tag + `Spiel strip: a labelled tile shows only its label (${JSON.stringify(await strip())})`);
    await stateWith(page, {name: 'Song', artist: 'Band'});
    check(await until(async () => (await strip()).startsWith('Band - Song')), tag + `Spiel strip: "Artist - Title" for a tagged song (${JSON.stringify(await strip())})`);
    await ctx.close();
  }
  // trainer page: the editor lists the length per track (empty for a missing file); the snapshot artist serves a song no list knows
  {
    const {ctx, page} = await mk();
    const list = {id: TL, name: TL, tracks: [...TRACKS, {...trk(5, {name: 'weg.mp3'}), missing: true}], bound: [], shuffle: false, repeat: true};
    await page.route('**/api/sound/playlists', route => (route.request().method() === 'GET' ? route.fulfill({json: [list]}) : route.continue()));
    await page.goto(`${base}/trainer`);
    await page.waitForSelector('.tr-edit');
    await page.locator('.tr-edit').first().click();
    await page.waitForSelector('.tr-track');
    const times = await texts(page, '.tr-track .tr-track-time');
    check(times.join('|') === '4:52|1:01|1:35|3:05|', tag + `trainer editor: the length per track, empty when the file is missing (${JSON.stringify(times)})`);
    check((await texts(page, '.tr-track .tr-track-name > small'))[0] === 'AC/DC', tag + 'trainer editor: the artist under the title');
    await stateWith(page, {name: 'Fremd', artist: 'Von Draussen', tile_id: 'unknown'});
    check(await until(async () => (await page.locator('.tp-title').textContent()) === 'Fremd' && (await page.locator('.tp-artist').textContent()) === 'Von Draussen'), tag + 'trainer: the snapshot artist when no list knows the song');
    await ctx.close();
  }
}

async function discoIcons(browser, base, size) {
  const tag = `${size.w}x${size.h} Eisdisco: `;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.route('**/api/sound/usb', route => route.fulfill({json: {volumes: [{path: '/media/usb', label: 'STICK'}]}}));
  await page.route('**/api/sound/usb/files*', route => route.fulfill({json: {files: []}}));
  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('#tabbar');
  await page.evaluate(async () => { await fetch('/api/disco', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({active: true, kind: 'disco'})}); });
  await page.waitForFunction(async () => (await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href)).state?.disco?.active);   // the page's state has the mode before it is opened
  await page.goto(`${base}/panel#disco`);
  await page.waitForSelector('.disco-cols .pl-head .btn');
  const measure = () => page.evaluate(() => [...document.querySelectorAll('.disco-cols .pl-head > .btn, .disco-cols .src-connect')].filter(b => b.offsetParent).map(b => { const i = b.querySelector('.icon svg'); const r = i ? i.getBoundingClientRect() : {width: 0, height: 0}; return {label: b.getAttribute('aria-label') || b.textContent, w: r.width, h: r.height}; }));
  let boxes = await measure();
  for (let n = 0; n < 40 && boxes.length < 3; n++) { await page.waitForTimeout(100); boxes = await measure(); }      // the keys are laid out a moment after the list header appears
  const dbg = boxes.length >= 3 ? '' : JSON.stringify(await page.evaluate(() => ({hash: location.hash, cols: !!document.querySelector('.disco-cols'), btns: [...document.querySelectorAll('.disco-cols .pl-head > .btn, .disco-cols .src-connect')].map(b => [b.className, !!b.offsetParent, b.getBoundingClientRect().width])})));
  check(boxes.length >= 3 && boxes.every(b => b.w >= 16 && b.h >= 16), tag + `the list header and Bluetooth keys show their icons ${dbg} (${boxes.map(b => b.label + ':' + Math.round(b.w)).join(', ')})`);
  // leave the mode again
  await page.evaluate(async () => { await fetch('/api/disco', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({active: false})}); });
  await ctx.close();
}

// #202: a song with an artist and the music lock banner on: every key stays inside the window, the cover gives way (the column does not scroll)
async function lockedKeys(browser, base, size, list) {
  const tag = `${size.w}x${size.h} lock: `;
  const phone = size.w < 760;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: phone});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.routeWebSocket(/\/ws$/, ws => { const server = ws.connectToServer(); let first = true; server.onMessage(m => { if (first) { first = false; ws.send(m); } }); });
  await page.goto(`${base}/panel#sound`);
  await page.waitForSelector('.music-cols .pl-picker');
  const tile = list.tiles[1];
  const song = {...playing(list, tile).music, name: 'Ein Titel mit Kuenstlerin', artist: 'Die Kuenstlerin'};
  for (let attempt = 0; attempt < 5; attempt++) {      // a later snapshot of the sound state would replace the injected one: inject again until the banner stands
    await inject(page, {...playing(list, tile), music: song});
    await inject(page, {locked: true, music: {...song, playing: false, held: true}});
    if (await page.waitForSelector('.sound-locked-banner:not([hidden])', {timeout: 1500}).then(() => true, () => false)) break;
  }
  await page.waitForSelector('.sound-locked-banner:not([hidden])', {timeout: 3000});
  await page.waitForTimeout(300);
  for (const sel of ['.transport', '.tp-title', '.tp-artist', '.tp-bar', '.tp-btn:nth-child(1)', '.tp-play', '.tp-btn:nth-child(3)', '.tp-btn:nth-child(4)', '.tp-btn:nth-child(5)', '.vol-btn', '.sound-locked-banner']) {
    const r = await rect(page, '.music-left ' + sel);
    check(!!r && r.l >= -0.5 && r.r <= size.w + 0.5 && r.t >= 0 && r.b <= size.h + 0.5, tag + `${sel} is inside the window${r ? ` (${Math.round(r.t)}..${Math.round(r.b)} of ${size.h})` : ' (missing)'}`);
  }
  if (!phone) {
    const sc = await page.evaluate(() => { const l = document.querySelector('.music-left'); return {sh: l.scrollHeight, ch: l.clientHeight}; });
    check(sc.sh <= sc.ch + 1, tag + `the controls column does not scroll (${sc.sh} of ${sc.ch})`);
  }
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `musik-lock-${size.w}x${size.h}.png`)});
  const cv = await rect(page, '.music-left .cover-lg');
  check(!!cv && cv.w >= 0 && Math.abs(cv.w - cv.h) < 1, tag + `the cover is a square that gave way (${cv && Math.round(cv.w)} px)`);
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-musik109-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch();
  try {
    if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
    const list = await seed(base);
    if (!process.argv.includes('--only-lock')) for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) { await run(browser, base, size, list); await extras(browser, base, size, list); await tagsCheck(browser, base, size); await tagsMore(browser, base, size); if (size.w === 800) await discoIcons(browser, base, size); }
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 360, h: 740}, {w: 844, h: 390}, {w: 390, h: 844}]) await lockedKeys(browser, base, size, list);
  } catch (e) {
    failures.push(String(e && e.stack || e));
    console.error(e);
  } finally {
    await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('ok');
}
main();
