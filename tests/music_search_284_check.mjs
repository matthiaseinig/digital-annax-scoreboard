// The Musik search on a phone (issue #284) in a real browser against `serve --mock` on a private port, headless, mock songs only:
//   with the full-screen keyboard open a phone shows clearly more hits (>= 5 at 390x844, >= 4 at 360x740 and 412x915), each hit is a
//   compact row whose Play and add keys are >= 48 px, the title stays readable, the keys of the keyboard keep their touch size,
//   both actions still work (play once outside every playlist, add to the selected playlist), and the tablet (1280x800) and the
//   800x480 panel keep their own layout (the hit rows are the ones of #257: labelled keys, wrapped).
//
//   node tests/music_search_284_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR] [--probe]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
// The python of the server: $PYTHON, else "python". Headless only. --probe only prints the numbers.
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
const PROBE = args.includes('--probe');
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

function wav() {
  const n = 4000, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22); b.writeUInt32LE(8000, 24); b.writeUInt32LE(16000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34);
  b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  return b;
}
/** Mock songs only: 12 "Treffer NN" songs (all found by "treffer") and a playlist with one of them. */
async function seed(base) {
  const un = await fetch(base + '/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})});
  const H = {Cookie: (un.headers.get('set-cookie') || '').split(';')[0]};
  const J = {...H, 'Content-Type': 'application/json'};
  const names = Array.from({length: 12}, (_, i) => `Treffer ${String(i + 1).padStart(2, '0')}`);
  const form = new FormData();
  for (const n of names) form.append('files', new Blob([wav()], {type: 'audio/wav'}), `${n}.wav`);
  const up = await (await fetch(base + '/api/sound/library/upload', {method: 'POST', headers: H, body: form})).json();
  const ids = Object.fromEntries(up.added.map(x => [x.name.replace(/\.wav$/, ''), x.id]));
  return {J, ids};
}
async function makeList(base, seeded, name) {
  const pl = await (await fetch(base + '/api/sound/playlists', {method: 'POST', headers: seeded.J, body: JSON.stringify({name})})).json();
  await fetch(base + '/api/sound/playlists/' + pl.id, {method: 'PUT', headers: seeded.J, body: JSON.stringify({add_sound_ids: [seeded.ids['Treffer 01']]})});
}

/** Numbers of the open search: hits fully inside the results area, the target sizes, the key sizes. */
const measure = page => page.evaluate(() => {
  const box = document.querySelector('.osk-results').getBoundingClientRect();
  const all = [...document.querySelectorAll('.osk-results .ms-hit')];
  const inside = all.filter(e => { const r = e.getBoundingClientRect(); return r.top >= box.top - 1 && r.bottom <= box.bottom + 1; });
  const sz = e => { const r = e.getBoundingClientRect(); return {w: Math.round(r.width), h: Math.round(r.height)}; };
  const first = all[0];
  const title = first.querySelector('.pa-title');
  const keys = [...document.querySelectorAll('.osk-board .osk-key')].map(e => e.getBoundingClientRect());
  return {
    visible: inside.length, total: all.length, box: {t: Math.round(box.top), h: Math.round(box.height)},
    hitH: Math.round(first.getBoundingClientRect().height), play: sz(first.querySelector('.ms-play')), add: sz(first.querySelector('.ms-add')),
    titleW: Math.round(title.getBoundingClientRect().width), titleFont: parseFloat(getComputedStyle(title).fontSize),
    keyH: Math.round(Math.min(...keys.map(r => r.height))), keyW: Math.round(Math.min(...keys.map(r => r.width))), board: Math.round(document.querySelector('.osk-board').getBoundingClientRect().height),
    icons: ['.ms-play', '.ms-add'].map(k => {
      const b = first.querySelector(k), i = b.querySelector('.icon svg'), c = getComputedStyle(b);
      const rgb = v => (v.match(/[\d.]+/g) || []).map(Number);
      const lum = ([r, g, bl]) => { const f = x => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(bl); };
      const solid = e => { const x = document.createElement('i'); x.style.color = 'var(--blue-line)'; document.body.append(x); const v = getComputedStyle(x).color; x.remove(); return v; };
      const fg = rgb(c.color), bg = rgb(c.backgroundColor.startsWith('rgba(0, 0, 0, 0)') && b.classList.contains('btn-blue') ? solid() : c.backgroundColor);   // the blue key is a gradient of --blue-line
      const ir = i && i.getBoundingClientRect(), cs = i && getComputedStyle(i);
      const l1 = lum(fg), l2 = lum(bg);
      return {w: ir ? Math.round(ir.width) : 0, h: ir ? Math.round(ir.height) : 0, visible: !!i && cs.visibility === 'visible' && cs.display !== 'none', alpha: fg.length > 3 ? fg[3] : 1, contrast: Math.round((Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05) * 10) / 10};
    }),
    gap: Math.round(first.querySelector('.ms-add').getBoundingClientRect().left - first.querySelector('.ms-play').getBoundingClientRect().right),
    labels: [first.querySelector('.ms-play').innerText.trim(), first.querySelector('.ms-add').innerText.trim()],
  };
});

async function open(browser, base, size, seeded, {phone, tag}) {
  const LIST = `Suche284 ${size.w}x${size.h}`;
  await makeList(base, seeded, LIST);
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: phone});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.lang', '"de"'); localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const plays = [];
  await page.route('**/api/sound/player/play', async route => { plays.push(route.request().postDataJSON()); await route.fulfill({json: {ok: true}}); });
  await page.goto(`${base}/panel?osk=1#sound`);
  await page.waitForSelector('.music-cols .pl-picker');
  await page.waitForFunction(sel => document.querySelector(sel)?.dataset.value, '.music-cols .pl-picker');
  await page.click('.music-cols .pl-picker');
  await page.click(`.pl-sheet-row:has(.pl-sheet-name:text-is("${LIST}"))`);
  await page.waitForFunction(() => document.querySelectorAll('.pl-row').length === 1);
  await page.locator('.music-cols .src-search').scrollIntoViewIfNeeded();
  await page.click('.music-cols .src-search');
  await page.waitForSelector('.osk-full');
  await page.locator('.osk-copy').focus();
  await page.keyboard.type('treffer');
  await page.waitForFunction(() => document.querySelectorAll('.osk-results .ms-hit').length >= 8);
  return {ctx, page, plays, tag};
}

const PHONES = [{w: 390, h: 844, min: 5}, {w: 360, h: 740, min: 4}, {w: 412, h: 915, min: 5}];

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-search284-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  let browser = null;
  try {
    browser = await chromium.launch({headless: true, executablePath: process.env.PW_CHROMIUM || undefined});
    if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
    const seeded = await seed(base);

    // ---- AC1-AC3 phone sizes: hit count, target sizes, readable title, keys
    for (const s of PHONES) {
      const tag = `${s.w}x${s.h}: `;
      const {ctx, page, plays} = await open(browser, base, s, seeded, {phone: true, tag});
      const m = await measure(page);
      console.log(tag, JSON.stringify(m));
      if (SHOTS) await page.screenshot({path: path.join(SHOTS, `search-${s.w}x${s.h}.png`)});
      if (!PROBE) {
        check(m.visible >= s.min, tag + `AC1 at least ${s.min} hits fully visible with the keyboard open (${m.visible})`);
        check(m.play.w >= 48 && m.play.h >= 48 && m.add.w >= 48 && m.add.h >= 48, tag + `AC2 Play and add keys are >= 48 px (${JSON.stringify(m.play)}, ${JSON.stringify(m.add)})`);
        check(m.titleW >= 90 && m.titleFont >= 15, tag + `AC3 the title is readable (${m.titleW} px wide, ${m.titleFont} px)`);
        check(m.keyH >= 53 && m.keyW >= 20, tag + `AC4 the keyboard keys keep their size (${m.keyW}x${m.keyH})`);
        check(m.labels[0] === 'Abspielen' && m.labels[1] === 'Zur Playlist hinzufügen', tag + `AC5 the keys keep their names for screen readers (${m.labels})`);
        check(m.icons.every(i => i.w >= 20 && i.h >= 20 && i.visible && i.alpha > 0 && i.contrast >= 3), tag + `AC2 each key shows a visible icon, >= 20 px, AA contrast (${JSON.stringify(m.icons)})`);
        check(m.gap >= 8, tag + `AC2 the two keys are >= 8 px apart (${m.gap})`);
        // ---- AC6 both actions work
        await page.locator('.osk-results .ms-hit').nth(1).locator('.ms-add').click();
        check(await until(async () => (await page.locator('.pl-row').count()) === 2), tag + 'AC6 the add key puts the song on the playlist');
        await page.locator('.osk-results .ms-hit').nth(2).locator('.ms-play').click();
        check(await until(async () => plays.length === 1), tag + `AC6 the play key plays once (${plays.length})`);
        check(plays[0] && plays[0].sound_id === seeded.ids['Treffer 03'], tag + 'AC6 with the id of its song');
        check(await until(async () => (await page.locator('.osk-full').count()) === 0), tag + 'AC6 and the search closes');
      }
      await ctx.close();
    }

    // ---- AC7 tablet and 800x480 keep the #257 rows: labelled keys, wrapped
    for (const s of [{w: 1280, h: 800}, {w: 800, h: 480}]) {
      const tag = `${s.w}x${s.h}: `;
      const {ctx, page} = await open(browser, base, s, seeded, {phone: false, tag});
      const m = await measure(page);
      console.log(tag, JSON.stringify(m));
      if (SHOTS) await page.screenshot({path: path.join(SHOTS, `search-${s.w}x${s.h}.png`)});
      if (!PROBE) {
        const css = await page.evaluate(() => { const e = document.querySelector('.ms-play'); const c = getComputedStyle(e); const sp = getComputedStyle(e.querySelector('span')); return {minH: c.minHeight, padL: c.paddingLeft, spanPos: sp.position, results: getComputedStyle(document.querySelector('.osk-results')).flexBasis}; });
        check(css.minH === '56px' && css.padL === '16px' && css.spanPos === 'static', tag + `AC7 the Play key keeps its labelled 56 px form (${JSON.stringify(css)})`);
      }
      await ctx.close();
    }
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
