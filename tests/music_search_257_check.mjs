// The Musik search (issue #257) in a real browser against `serve --mock` on a private port, headless, mock songs only:
//   the search button sits next to the playlist picker and opens the full-screen keyboard with a live results area (also on a phone,
//   with the on-screen keyboard forced; without it a dialog with a native field); a song outside the playlist is found, accents and case
//   do not matter, every keystroke updates the hits, at most 30 hits, an empty query shows nothing, no hit says "Keine Treffer";
//   Play (labelled "Abspielen") sends {sound_id} once, also on a double tap (answered by the test, nothing is played), and closes the search;
//   a library that cannot be read shows an error with a retry, never "Keine Treffer"; "Zur Playlist hinzufügen" adds the song to the
//   selected playlist once; the other users of the keyboard (a plain field) get no results area and still write their value back.
//
//   node tests/music_search_257_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
// The python of the server: $PYTHON, else "python". Headless only.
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
const until = async (cond, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const rect = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }, sel);

const IN_LIST = ['Alpha Eins', 'Alpha Zwei'];
const OUTSIDE = 'Zürcher Gäste';          // not in the playlist; "zuercher" and "ZURCHER" must find it
function wav() {
  const n = 4000, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22); b.writeUInt32LE(8000, 24); b.writeUInt32LE(16000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34);
  b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  return b;
}
/** Mock songs only: two on the playlist, one outside it with umlauts, 35 more "Massen NN" for the hit cap. */
async function seed(base) {
  const un = await fetch(base + '/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})});
  const H = {Cookie: (un.headers.get('set-cookie') || '').split(';')[0]};
  const J = {...H, 'Content-Type': 'application/json'};
  const names = [...IN_LIST, OUTSIDE, ...Array.from({length: 35}, (_, i) => `Massen ${String(i + 1).padStart(2, '0')}`)];
  const form = new FormData();
  for (const n of names) form.append('files', new Blob([wav()], {type: 'audio/wav'}), `${n}.wav`);
  const up = await (await fetch(base + '/api/sound/library/upload', {method: 'POST', headers: H, body: form})).json();
  const byName = Object.fromEntries(up.added.map(x => [x.name.replace(/\.wav$/, ''), x.id]));
  return {J, inList: IN_LIST.map(n => byName[n]), outside: byName[OUTSIDE]};
}
/** A fresh playlist with the two songs for each run (a run adds a song to it). */
async function makeList(base, seeded, name) {
  const pl = await (await fetch(base + '/api/sound/playlists', {method: 'POST', headers: seeded.J, body: JSON.stringify({name})})).json();
  await fetch(base + '/api/sound/playlists/' + pl.id, {method: 'PUT', headers: seeded.J, body: JSON.stringify({add_sound_ids: seeded.inList})});
}

const hits = page => page.locator('.osk-results .ms-hit').count();
const titles = async page => (await page.locator('.osk-results .ms-hit .pa-title').allTextContents()).map(x => x.replace(/\.wav$/, ''));   // an untagged song is shown by its file name

async function run(browser, base, size, seeded, {osk}) {
  const tag = `${size.w}x${size.h} osk=${osk ? 'on' : 'off'}: `;
  const phone = size.w < 760;
  const LIST = `Suche257 ${size.w} ${osk ? 'osk' : 'native'}`;
  await makeList(base, seeded, LIST);
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: phone});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.lang', '"de"'); localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const plays = [];
  await page.route('**/api/sound/player/play', async route => { plays.push(route.request().postDataJSON()); await new Promise(r => setTimeout(r, 300)); await route.fulfill({json: {ok: true}}); });      // slow, so a double tap lands while it is in flight
  await page.goto(`${base}/panel${osk ? '?osk=1' : '?osk=0'}#sound`);
  await page.waitForSelector('.music-cols .pl-picker');
  await page.waitForFunction(sel => document.querySelector(sel)?.dataset.value, '.music-cols .pl-picker');
  await page.click('.music-cols .pl-picker');
  await page.click(`.pl-sheet-row:has(.pl-sheet-name:text-is("${LIST}"))`);
  await page.waitForFunction(n => document.querySelectorAll('.pl-row').length === n, IN_LIST.length);
  const inList = (await page.locator('.pl-row .pl-title').allTextContents()).map(x => x.replace(/\.wav$/, ''));
  check(IN_LIST.every(n => inList.includes(n)) && !inList.includes(OUTSIDE), tag + 'the playlist holds its two songs, not the one outside');

  // ---- the button: next to the picker, whole in the window, a touch size
  await page.locator('.music-cols .src-search').scrollIntoViewIfNeeded();      // a phone scrolls its page
  const btn = await rect(page, '.music-cols .src-search'), pick = await rect(page, '.music-cols .pl-picker');
  check(!!btn && btn.l >= 0 && btn.r <= size.w && btn.t >= 0 && btn.b <= size.h, tag + 'the search button is inside the window');
  check(!!btn && !!pick && (phone || Math.abs((btn.t + btn.b) / 2 - (pick.t + pick.b) / 2) < 40), tag + 'the search button is in the picker row (a phone wraps it under)');
  check(!!btn && btn.w >= 44 && btn.h >= 44, tag + `the search button is a touch size (${btn && Math.round(btn.w)}x${btn && Math.round(btn.h)})`);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `search-button-${size.w}x${size.h}.png`)});

  // ---- open: nothing shown for an empty query
  const open = async () => {
    await page.click('.music-cols .src-search');
    await page.waitForSelector(osk ? '.osk-full' : '.ms-dialog');
    await page.waitForSelector('.osk-results', {state: 'attached'});
  };
  await open();
  check(await page.locator(osk ? '.osk-full' : '.ms-dialog').count() === 1, tag + (osk ? 'the full-screen keyboard opens' : 'a search dialog opens (native keyboard)'));
  check(await hits(page) === 0 && await page.locator('.ms-none').count() === 0, tag + 'an empty query shows nothing');
  const field = osk ? '.osk-copy' : '.ms-dialog input';
  if (osk) {
    check(await page.locator('.osk-board .osk-key').count() > 20, tag + 'the keys are there');
    await page.locator('.osk-board .osk-key', {hasText: /^z$/}).click();      // a tap on a key edits the field and searches
    check(await page.inputValue(field) === 'z', tag + 'a key tap types into the search field');
    await page.fill(field, '');
    await page.locator(field).dispatchEvent('input');
  }

  // ---- live: every keystroke updates the hits; accents and case do not matter; the song outside the playlist is found
  await page.locator(field).focus();
  const seen = [];
  for (const ch of 'ZUERCHER') {
    await page.keyboard.type(ch);
    await page.waitForTimeout(260);
    seen.push((await titles(page)).join('|'));
  }
  check(new Set(seen).size > 1, tag + `the hits change while typing (${new Set(seen).size} different lists)`);
  check((await titles(page)).join('|') === OUTSIDE, tag + `"ZUERCHER" finds the song outside the playlist: ${await titles(page)}`);
  if (osk) {
    const r = await rect(page, '.osk-results'), b = await rect(page, '.osk-board');
    check(!!r && !!b && r.b <= b.t + 1 && r.t >= 0 && b.b <= size.h + 1, tag + 'the results sit between the field and the keys, all inside the window');
    check(b.h > 150, tag + `the keys keep room (${Math.round(b.h)} px)`);
  }
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `search-live-${size.w}x${size.h}-${osk ? 'osk' : 'dialog'}.png`)});

  await page.fill(field, 'qqqq');
  check(await until(async () => (await page.locator('.ms-none').textContent().catch(() => '')) === 'Keine Treffer'), tag + 'no hit says "Keine Treffer"');
  await page.fill(field, 'massen');
  check(await until(async () => (await hits(page)) === 30), tag + `at most 30 hits (${await hits(page)})`);
  await page.fill(field, 'massen 07');
  check(await until(async () => (await titles(page)).join('|') === 'Massen 07'), tag + 'a longer query narrows the hits');
  await page.fill(field, '');
  check(await until(async () => (await hits(page)) === 0 && await page.locator('.ms-none').count() === 0), tag + 'clearing the query clears the hits');

  // ---- add to the playlist, once
  await page.fill(field, 'zurcher');
  await page.waitForSelector('.ms-hit .ms-add');
  const addBox = await rect(page, '.ms-hit .ms-add');
  check(addBox.w >= 44 && addBox.h >= 44, tag + 'the add button is a touch size');
  await page.click('.ms-hit .ms-add');
  check(await until(async () => (await page.locator('.pl-row').count()) === IN_LIST.length + 1), tag + 'Zur Playlist hinzufügen puts the song on the playlist');
  check(await until(async () => /hinzugefügt/.test(await page.locator('#toast').textContent())), tag + 'a toast says it was added');
  check(plays.length === 0, tag + 'adding does not play');
  await page.keyboard.press('Escape');      // closes the search (Abbrechen)
  await page.waitForSelector(osk ? '.osk-full' : '.ms-dialog', {state: 'detached'});
  await open();
  await page.locator(field).focus();
  await page.keyboard.type('zuercher');
  await page.waitForSelector('.ms-hit .ms-add');
  await page.click('.ms-hit .ms-add');
  check(await until(async () => /schon in/.test(await page.locator('#toast').textContent())), tag + 'a song already on the playlist says so');
  check(await page.locator('.pl-row').count() === IN_LIST.length + 1, tag + 'and is not added twice');

  // ---- play: visible labels, sends the sound id once (a double tap too), closes the search
  check((await page.locator('.ms-hit .ms-play').innerText()).trim() === 'Abspielen' && (await page.locator('.ms-hit .ms-add').innerText()).trim() === 'Zur Playlist hinzufügen', tag + 'the keys say "Abspielen" and "Zur Playlist hinzufügen"');
  await page.dblclick('.ms-hit .ms-play');
  check(await until(async () => plays.length >= 1), tag + 'Play calls player/play');
  await page.waitForTimeout(500);
  check(plays.length === 1, tag + `a double tap sends one request (${plays.length})`);
  check(plays[0] && plays[0].sound_id === seeded.outside && Object.keys(plays[0]).length === 1, tag + `with the sound id only (${JSON.stringify(plays[0])})`);
  check(await until(async () => (await page.locator('.osk-full, .ms-dialog').count()) === 0), tag + 'and the search closes');
  check(await page.locator('.pl-row').count() === IN_LIST.length + 1, tag + 'playing changes no list');

  // ---- the other users of the keyboard are unaffected
  if (osk) {
    await page.click('.music-cols [aria-label="Aus der Bibliothek"]');
    await page.waitForSelector('.dialog .pl-search');
    await page.click('.dialog .pl-search');
    await page.waitForSelector('.osk-full');
    check(await page.locator('.osk-full .osk-results').count() === 0, tag + 'a plain field gets no results area');
    await page.keyboard.type('alpha');
    await page.locator('.osk-board .osk-done').click();
    const back = await page.inputValue('.dialog .pl-search');
    check(await page.locator('.osk-full').count() === 0 && back === 'alpha', tag + `Fertig still writes the value back into the field (${back})`);
    await page.click('.dialog-x');
  }
  await ctx.close();
}

/** The library cannot be read: the search says so and offers a retry, it never claims "Keine Treffer". */
async function failure(browser, base, seeded) {
  const tag = 'library failure: ';
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.lang', '"de"'); localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel?osk=1#sound`);
  await page.waitForSelector('.music-cols .src-search');
  let broken = true;
  await page.route('**/api/sound/library', route => (broken ? route.fulfill({status: 500, json: {detail: {code: 'boom', message: 'kaputt'}}}) : route.continue()));
  await page.click('.music-cols .src-search');
  await page.waitForSelector('.osk-full');
  await page.locator('.osk-copy').focus();
  await page.keyboard.type('zuercher');
  check(await until(async () => /Bibliothek konnte nicht geladen werden/.test(await page.locator('.osk-results .ms-error').textContent().catch(() => ''))), tag + 'an error is shown');
  check(await page.locator('.ms-none').count() === 0, tag + 'not "Keine Treffer"');
  broken = false;
  await page.click('.ms-retry');
  check(await until(async () => (await titles(page)).join('|') === OUTSIDE), tag + 'Erneut versuchen loads the library and shows the hit');
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, 'search-after-retry-1280x800.png')});
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-search257-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  let browser = null;
  try {
    browser = await chromium.launch({headless: true, executablePath: process.env.PW_CHROMIUM || undefined});      // $PW_CHROMIUM: a chromium of another playwright version
    if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
    const seeded = await seed(base);
    await run(browser, base, {w: 1280, h: 800}, seeded, {osk: true});
    await run(browser, base, {w: 390, h: 844}, seeded, {osk: true});
    await run(browser, base, {w: 390, h: 844}, seeded, {osk: false});
    await failure(browser, base, seeded);
  } catch (e) {
    failures.push(String(e && e.stack || e));
    console.error(e);
  } finally {
    if (browser) await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('ok');
}
main();
