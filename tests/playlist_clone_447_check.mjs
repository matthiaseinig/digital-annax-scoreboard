// Issue #447: "Duplizieren" in a real browser against `serve --mock` with the owner's real library size (sound_seed_real.mjs):
//   AC1  the Musik tab, Admin > Sounds > Playlists and the trainer page (operator preview) offer "Duplizieren" with its words visible;
//        a tap copies the list on the server ("<name> (Kopie)", same entries in the same order), opens the copy and offers its name
//   AC2  the copy is independent: removing a song of the copy leaves the original unchanged
//   AC3  the copy is bound to no event
//   AC7  800x480 and 390x844: the keys are on screen, at least 44 px high, no horizontal overflow
//   node tests/playlist_clone_447_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python of the server: $PYTHON.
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
const until = async (cond, ms = 5000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 50)); } return false; };
const shot = (page, name) => SHOTS && page.screenshot({path: path.join(SHOTS, name + '.png')});

const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-clone447-'));
const port = await freePort();
const base = `http://127.0.0.1:${port}`;
const proc = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
  {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
async function stop() { const gone = new Promise(r => proc.once('exit', r)); proc.kill(); await gone; }

const lists = async () => (await fetch(base + '/api/sound/playlists')).json();
const board = async () => (await fetch(base + '/api/sound/board')).json();
const noOverflow = page => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
async function open(browser, size, url, setup = null) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.player.playlist', 'pl6'); } catch { /* none */ } });
  const page = await ctx.newPage();
  page.on('pageerror', e => { failures.push('pageerror: ' + e.message); console.error('pageerror', e.message); });
  await decorateLibrary(page);
  await page.goto(base + url);
  if (setup) await setup(page);
  return {ctx, page};
}
async function keyOk(page, sel, tag) {
  const btn = page.locator(sel).first();
  await btn.waitFor({timeout: 8000});
  await btn.scrollIntoViewIfNeeded();
  const box = await btn.boundingBox();
  const size = await page.evaluate(() => ({w: innerWidth, h: innerHeight}));
  check(!!box && box.x >= 0 && box.x + box.width <= size.w + 1 && box.height >= 44, `${tag}: the key is on screen and tall enough (${JSON.stringify(box)})`);
  // the Musik tab's list header at 800x480 shows icon keys only (like "Songs hinzufügen" and "Bearbeiten" beside it): the name is the aria-label and title
  const named = await btn.evaluate(b => {
    const shown = [...b.querySelectorAll('span')].some(s => s.textContent.trim() === 'Duplizieren' && getComputedStyle(s).display !== 'none' && s.getBoundingClientRect().width > 20);
    return {shown, label: b.getAttribute('aria-label'), title: b.getAttribute('title')};
  });
  check(named.shown || (named.label === 'Duplizieren' && named.title === 'Duplizieren'), `${tag}: the key is named "Duplizieren" (${JSON.stringify(named)})`);
  check(await noOverflow(page), `${tag}: no horizontal overflow`);
}
async function copyThrough(page, tag, selKey, orig) {
  await page.locator(selKey).first().click();
  await page.waitForSelector('.pl-clone-name', {timeout: 5000});
  check(await page.locator('.pl-clone-name').inputValue() === `${orig.name} (Kopie)`, `${tag}: the name dialog offers "<name> (Kopie)"`);
  check(await page.evaluate(() => document.activeElement?.classList.contains('pl-clone-name')), `${tag}: the name is ready to change (focus in the field)`);
  await shot(page, `${tag}-name`);
  await page.locator('.pl-clone-name').fill(`${orig.name} Nachwuchs ${tag}`);
  await page.locator('.pl-clone-save').click();
  const name = `${orig.name} Nachwuchs ${tag}`;
  check(await until(async () => (await lists()).some(p => p.name === name)), `${tag}: the copy exists on the server under the new name`);
  const copy = (await lists()).find(p => p.name === name);
  check(JSON.stringify(copy.tracks.map(x => x.sound_id)) === JSON.stringify(orig.tracks.map(x => x.sound_id)), `${tag}: same songs in the same order`);
  check(copy.bound.length === 0, `${tag}: the copy is bound to no event`);
  return copy;
}

const {chromium} = loadPlaywright();
let browser = null;
try {
  for (let i = 0; i < 150; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  await seedRealSize(base);
  await fetch(base + '/api/admin/lock', {method: 'POST'});
  browser = await chromium.launch({headless: true});
  const orig0 = (await lists()).find(p => p.id === 'pl6');     // "Einlauf": 10 entries, bound to no event

  for (const [tag, size] of [['800x480', {w: 800, h: 480}], ['390x844', {w: 390, h: 844}]]) {
    // the Musik tab
    {
      const {ctx, page} = await open(browser, size, '/panel#sound');
      await page.waitForSelector('.page-sound .pl-row');
      await keyOk(page, '.page-sound .pl-clone', `${tag} Musik`);
      await shot(page, `musik-${tag}`);
      const copy = await copyThrough(page, `${tag}-musik`, '.page-sound .pl-clone', orig0);
      check(await until(() => page.locator('.page-sound .pl-picker').first().innerText().then(x => x.includes('Nachwuchs'))), `${tag} Musik: the copy is the picked list`);
      check(await until(async () => (await page.locator('.page-sound .pl-row').count()) === orig0.tracks.length), `${tag} Musik: the copy's rows are shown`);
      await shot(page, `musik-${tag}-after`);
      // AC2: removing a song in the copy leaves the original alone
      const put = await fetch(base + '/api/sound/playlists/' + copy.id, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({tile_ids: copy.tracks.slice(1).map(x => x.tile_id)})});
      check(put.ok, `${tag}: a song of the copy is removed`);
      const now = await lists();
      check(now.find(p => p.id === 'pl6').tracks.length === orig0.tracks.length && now.find(p => p.id === copy.id).tracks.length === orig0.tracks.length - 1, `${tag}: the original keeps all its songs`);
      await ctx.close();
    }
    // Admin > Sounds > Playlists
    {
      const {ctx, page} = await open(browser, size, '/panel#more', async p => {
        await p.evaluate(() => fetch('/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})}));
        await p.evaluate(() => { location.hash = '#admin/sounds'; });
        await p.reload();
      });
      await page.waitForSelector('.sa-pl-item');
      await page.click('.sa-pl-item[data-playlist="pl6"]');
      await keyOk(page, '.sa-pl-head .pl-clone', `${tag} Admin`);
      await shot(page, `admin-${tag}`);
      const cut = await page.$$eval('.sa-pl-head button', bs => bs.filter(b => { const r = b.getBoundingClientRect(); return r.width && (r.left < 0 || r.right > window.innerWidth); }).map(b => b.textContent || b.getAttribute('aria-label')));
      check(cut.length === 0, `${tag} admin: every key of the list's header is inside the window ${cut.join(', ')}`);
      const copy = await copyThrough(page, `${tag}-admin`, '.sa-pl-head .pl-clone', orig0);
      check(await until(() => page.locator('.sa-pl-title h2').innerText().then(x => x === copy.name)), `${tag} Admin: the copy is opened`);
      await shot(page, `admin-${tag}-after`);
      await ctx.close();
    }
    // the trainer page (an operator previews it: every list but the modes' own ones is "mine")
    {
      const {ctx, page} = await open(browser, size, '/trainer');
      await page.waitForSelector('.tr-mine');
      await page.locator('.tr-list[data-id="pl6"] .tr-edit').click();
      await keyOk(page, '.tr-list[data-id="pl6"] .tr-clone', `${tag} Trainer`);
      await shot(page, `trainer-${tag}`);
      await copyThrough(page, `${tag}-trainer`, '.tr-list[data-id="pl6"] .tr-clone', orig0);
      await shot(page, `trainer-${tag}-after`);
      await ctx.close();
    }
  }
  check((await board()).events.goal_home.playlist_id === 'pl1', 'no event binding changed');
} catch (e) {
  failures.push('exception: ' + e.message);
  console.error(e);
} finally {
  if (browser) await browser.close();
  await stop();
  fs.rmSync(data, {recursive: true, force: true});
}
if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
console.log('all checks passed');
