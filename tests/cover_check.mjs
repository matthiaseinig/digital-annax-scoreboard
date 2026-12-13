// Song covers (issues #165 point 2 and #179 points 8 and 10) in a real browser against `serve --mock` on a private port:
//   the Musik page shows the cover of the song that plays large on the left of the player and a small one in every list row (a song without
//   a picture shows the music note); the picture arrives without moving anything (the square has its size before it loads); the strip on
//   the Spiel page at 1280x800 and 800x480 has the cover on the left, a title that wraps to at most two lines and is never cut at its start,
//   the time right-aligned at a fixed place with tabular digits, Play/Pause (where MUSIK STOPP was until issue #372) at 70 px, and nothing scrolls.
// Songs are made here: a tiny MP3 with an ID3 tag and an embedded PNG (never anyone's music). The sound calls are not made; the playing state is injected.
//
//   node tests/cover_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
// The python of the server: $PYTHON, else "python" (it needs Pillow to scale the covers, else big pictures are dropped).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import zlib from 'node:zlib';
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
const until = async (cond, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const rect = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }, sel);
const shot = async (page, name) => { if (SHOTS) await page.screenshot({path: path.join(SHOTS, name)}); };

const LONG = 'Ein sehr langer Titel mit vielen Woertern der umbrechen muss und niemals am Anfang abgeschnitten werden darf';
const crc = (() => { const t = []; for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return b => { let c = 0xFFFFFFFF; for (const x of b) c = t[(c ^ x) & 255] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; }; })();
function png(size, rgb) {
  const chunk = (k, d) => { const b = Buffer.concat([Buffer.from(k), d]); const o = Buffer.alloc(4); o.writeUInt32BE(crc(b)); const l = Buffer.alloc(4); l.writeUInt32BE(d.length); return Buffer.concat([l, b, o]); };
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(size, 0); ihdr.writeUInt32BE(size, 4); ihdr[8] = 8; ihdr[9] = 2;
  const raw = Buffer.alloc((size * 3 + 1) * size);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) { const o = y * (size * 3 + 1) + 1 + x * 3; raw[o] = (rgb[0] + x / 4) & 255; raw[o + 1] = (rgb[1] + y / 4) & 255; raw[o + 2] = rgb[2] ^ ((x ^ y) & 255); }
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
function mp3(title, artist, cover) {
  const frame = (id, body) => { const h = Buffer.alloc(10); h.write(id); h.writeUInt32BE(body.length, 4); return Buffer.concat([h, body]); };
  const text = s => Buffer.concat([Buffer.from([3]), Buffer.from(s, 'utf8')]);
  const frames = [frame('TIT2', text(title)), frame('TPE1', text(artist))];
  if (cover) frames.push(frame('APIC', Buffer.concat([Buffer.from([0]), Buffer.from('image/png\0'), Buffer.from([3, 0]), cover])));
  const body = Buffer.concat([...frames, Buffer.alloc(16)]);
  const ss = n => Buffer.from([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127]);
  const audio = Buffer.concat(Array.from({length: 40}, () => Buffer.concat([Buffer.from([0xFF, 0xFB, 0x90, 0x00]), Buffer.alloc(413)])));
  return Buffer.concat([Buffer.from('ID3'), Buffer.from([3, 0, 0]), ss(body.length), body, audio]);
}
async function seed(base) {
  const un = await fetch(base + '/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})});
  const H = {Cookie: (un.headers.get('set-cookie') || '').split(';')[0]};
  const J = {...H, 'Content-Type': 'application/json'};
  const songs = [['Kurzer Titel', 'Die Band', png(700, [200, 60, 40])], [LONG, 'Eine Kuenstlerin', png(900, [40, 120, 220])], ['Ohne Bild', 'Niemand', null]];
  const form = new FormData();
  songs.forEach(([t, a, c], i) => form.append('files', new Blob([mp3(t, a, c)], {type: 'audio/mpeg'}), `song${i + 1}.mp3`));
  const up = await (await fetch(base + '/api/sound/upload'.replace('upload', 'library/upload'), {method: 'POST', headers: H, body: form})).json();
  const pl = await (await fetch(base + '/api/sound/playlists', {method: 'POST', headers: J, body: JSON.stringify({name: 'Cover165'})})).json();
  const done = await (await fetch(base + '/api/sound/playlists/' + pl.id, {method: 'PUT', headers: J, body: JSON.stringify({add_sound_ids: up.added.map(x => x.id)})})).json();
  return {id: done.id, songs: done.tracks.map(t => ({tile: t.tile_id, sound: t.sound_id, cover: t.cover})), added: up.added};
}
const inject = (page, sound) => page.evaluate(async x => {
  const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  c.setState({...c.state, sound: {...c.state.sound, ...x}});
}, sound);
const playing = (list, i, name, pos = 4000) => ({available: true, locked: false,
  music: {playing: true, paused: false, held: false, user_paused: false, tile_id: list.songs[i].tile, sound_id: list.songs[i].sound, cover: !!list.songs[i].cover, name, artist: 'Kuenstlerin', pos_ms: pos, dur_ms: 215000},
  player: {source: 'playlist', playlist_id: list.id, volume: null, tile_id: list.songs[i].tile, title: name, playing: true, paused: false}});

async function newPage(browser, size) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.routeWebSocket(/\/ws$/, ws => {      // the first snapshot only: the injected sound state is not overwritten
    const server = ws.connectToServer();
    let first = true;
    server.onMessage(m => { if (first) { first = false; ws.send(m); } });
  });
  return {ctx, page};
}

async function musik(browser, base, size, list) {
  const tag = `${size.w}x${size.h} Musik: `;
  const {ctx, page} = await newPage(browser, size);
  let delay = 700;
  await page.route('**/api/sound/library/*/cover', async route => { await new Promise(r => setTimeout(r, delay)); const r = await route.fetch(); await route.fulfill({response: r, headers: {...r.headers(), 'cache-control': 'no-store'}}); });   // no cache: every square asks itself
  await page.goto(`${base}/panel#sound`);
  await page.waitForSelector('.music-cols .pl-picker');
  await page.waitForFunction(() => document.querySelector('.music-cols .pl-picker')?.dataset.value);     // the picker is a sheet (#179)
  await page.click('.music-cols .pl-picker');
  await page.click('.pl-sheet-row:has(.pl-sheet-name:text-is("Cover165"))');
  await page.waitForSelector('.pl-row');
  check(await page.locator('.pl-row .cover-sm').count() === 3, tag + 'every list row has a small cover square');
  check(await until(() => page.locator('.pl-row .cover-sm.has img').count().then(n => n === 2)), tag + 'the two songs with a picture show it, the third keeps the note');
  check(await page.locator('.pl-row:nth-child(3) .cover-sm:not(.has) svg').count() === 1, tag + 'a song without a picture shows the music note');
  const sm = await rect(page, '.pl-row .cover-sm');
  check(Math.abs(sm.w - sm.h) < 1 && sm.w >= 30, tag + `the row cover is a square (${Math.round(sm.w)} px)`);
  // the picture arrives without moving anything (a layout shift observer, and the same boxes with and without the loaded picture)
  await page.evaluate(() => { window.__cls = 0; new PerformanceObserver(l => { for (const e of l.getEntries()) window.__cls += e.value; }).observe({type: 'layout-shift', buffered: false}); });
  await inject(page, playing(list, 0, 'Kurzer Titel'));
  await page.waitForTimeout(150);                       // the title is in; the picture is still on its way (the route holds it back)
  await page.evaluate(() => { window.__cls = 0; });
  check(await until(() => page.locator('.tp-now .cover-lg.has img').evaluate(i => i.complete && i.naturalWidth > 0).catch(() => false), 6000), tag + 'the big cover loads');
  await page.waitForTimeout(300);
  const boxes = async () => ({c: await rect(page, '.tp-now .cover-lg'), t: await rect(page, '.tp-title'), p: await rect(page, '.tp-bar')});
  const after = await boxes();
  await page.evaluate(() => document.querySelector('.tp-now .cover-lg').classList.remove('has'));
  const bare = await boxes();
  await page.evaluate(() => document.querySelector('.tp-now .cover-lg').classList.add('has'));
  check(JSON.stringify(bare) === JSON.stringify(after), tag + 'the boxes are the same with the note and with the picture');
  check((await page.evaluate(() => window.__cls)) === 0, tag + 'no layout shift while the picture loads');
  // #202: much larger than the 136 px / 82 px of before, title and artist below it
  check(after.c.w >= (size.h < 600 ? 110 : 250) && Math.abs(after.c.w - after.c.h) < 1, tag + `the big cover is a square, much larger (${Math.round(after.c.w)} px)`);
  const art = await rect(page, '.tp-now .tp-artist'), col = await rect(page, '.music-left');
  check(after.c.b <= after.t.t + 1 && after.t.b <= art.t + 1 && art.b <= after.p.t + 1, tag + 'the title and the artist are below the cover, then the bar');
  check(after.c.l >= col.l && after.c.r <= col.r, tag + 'the cover is inside its column');
  const imgSize = await page.evaluate(() => { const i = document.querySelector('.tp-now .cover-lg img'); return Math.max(i.naturalWidth, i.naturalHeight); });
  check(imgSize <= 512, tag + `the stored picture is at most 512 px (${imgSize})`);
  const sc = await page.evaluate(() => { const l = document.querySelector('.music-left'); return {sh: l.scrollHeight, ch: l.clientHeight}; });
  check(sc.sh <= sc.ch + 1, tag + `the controls column does not scroll with the cover (${sc.sh} of ${sc.ch})`);
  await inject(page, playing(list, 1, LONG));       // a long title wraps to two lines below the cover: the column still does not scroll
  await page.waitForTimeout(200);
  const scLong = await page.evaluate(() => { const l = document.querySelector('.music-left'); return {sh: l.scrollHeight, ch: l.clientHeight}; });
  check(scLong.sh <= scLong.ch + 1, tag + `the controls column does not scroll with a long title (${scLong.sh} of ${scLong.ch})`);
  delay = 0;
  await inject(page, playing(list, 2, 'Ohne Bild'));
  check(await until(() => page.locator('.tp-now .cover-lg:not(.has) svg').count().then(n => n === 1)), tag + 'the song without a picture shows the note again');
  await inject(page, playing(list, 1, LONG));
  check(await until(() => page.locator('.tp-now .cover-lg.has img').count().then(n => n === 1)), tag + 'the next song with a picture shows its own');
  await inject(page, playing(list, 0, 'Kurzer Titel'));
  check(await until(() => page.locator('.tp-now .cover-lg.has img').evaluate(i => i.complete && i.naturalWidth > 0).catch(() => false)), tag + 'the player shows the cover');
  await shot(page, `musik-cover-${size.w}x${size.h}.png`);
  await ctx.close();
}

async function strip(browser, base, size, list) {
  const tag = `${size.w}x${size.h} Spiel: `;
  for (const p of ['/api/reset', '/api/pregame/begin']) await fetch(base + p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});   // out of the pregame: the Spiel page has its strip
  const {ctx, page} = await newPage(browser, size);
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('.sound-strip', {state: 'attached'});
  await inject(page, playing(list, 1, LONG, 4000));
  await page.waitForSelector('.sound-strip .ss-status:not([hidden]) .cover.has img', {timeout: 6000}).catch(() => {});
  check(await page.locator('.sound-strip .ss-status .cover-md').count() === 1, tag + 'the strip has a cover square');
  check(await until(() => page.locator('.sound-strip .cover.has img').evaluate(i => i.complete && i.naturalWidth > 0).catch(() => false), 6000), tag + 'the strip shows the picture of the song');
  const g = async () => ({st: await rect(page, '.sound-strip .ss-status'), c: await rect(page, '.sound-strip .cover'), tx: await rect(page, '.sound-strip .ss-text'),
    tm: await rect(page, '.sound-strip .ss-time'), ms: await rect(page, '.sound-strip .musik-stopp:not([hidden])')});
  const a = await g();
  check(a.c.r <= a.tx.l + 1 && (a.tx.r <= a.tm.l + 1 || a.tm.t >= a.tx.b - 1) && a.tm.r <= a.st.r + 0.5 && a.st.r <= a.ms.l + 12, tag + 'cover, title, time (right of it, or under it in a narrow strip), then Play/Pause');
  check(Math.abs(a.c.w - a.c.h) < 1 && a.c.h <= a.st.h - 4, tag + `the cover is a square inside the field (${Math.round(a.c.w)} px)`);
  const lines = await page.evaluate(() => { const e = document.querySelector('.sound-strip .ss-text'); const lh = parseFloat(getComputedStyle(e).lineHeight) || 18; return {n: Math.round(e.getBoundingClientRect().height / lh), sh: e.scrollHeight, ch: e.clientHeight, sl: e.scrollLeft, ta: getComputedStyle(e).textAlign}; });
  check(lines.n <= 2 && lines.sl === 0 && lines.ta === 'left', tag + `the title wraps to at most two lines, from its start (${lines.n} lines)`);
  const tab = await page.evaluate(() => getComputedStyle(document.querySelector('.sound-strip .ss-time')).fontVariantNumeric);
  check(/tabular/.test(tab), tag + 'the time has tabular digits');
  await inject(page, playing(list, 1, LONG, 125000));
  await page.waitForTimeout(150);
  const b = await g();
  check(Math.abs(a.tm.r - b.tm.r) < 0.5 && Math.abs(a.tm.l - b.tm.l) < 0.5 && Math.abs(a.tx.r - b.tx.r) < 0.5, tag + 'the time stays at its place when the digits change');
  await inject(page, playing(list, 0, 'Kurz', 600000));
  await page.waitForTimeout(150);
  const c = await g();
  check(Math.abs(a.tm.r - c.tm.r) < 0.5, tag + 'the time stays at its right edge for a short title too');
  check(c.ms.w >= 69.5 && c.ms.h >= 69.5, tag + `Play/Pause stays 70 px (${Math.round(c.ms.w)} x ${Math.round(c.ms.h)})`);
  const sc = await page.evaluate(() => ({doc: document.scrollingElement.scrollHeight - innerHeight, view: [...document.querySelectorAll('.view, .page-game')].map(e => e.scrollHeight - e.clientHeight).filter(n => n > 1)}));
  check(sc.doc <= 0 && sc.view.length === 0, tag + 'nothing scrolls on the Spiel page');
  const inside = await page.evaluate(() => { const r = document.querySelector('.sound-strip').getBoundingClientRect(); return r.bottom <= innerHeight + 0.5 && r.right <= innerWidth + 0.5 && r.left >= 0; });
  check(inside, tag + 'the strip is inside the window');
  await inject(page, playing(list, 1, LONG, 4000));
  await page.waitForTimeout(400);
  await shot(page, `spiel-strip-${size.w}x${size.h}.png`);
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-cover165-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch();
  try {
    if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
    const list = await seed(base);
    check(list.songs.map(s => !!s.cover).join() === 'true,true,false', `the library derived the covers on upload (${list.songs.map(s => s.cover).join(', ')})`);
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) { await musik(browser, base, size, list); await strip(browser, base, size, list); }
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
