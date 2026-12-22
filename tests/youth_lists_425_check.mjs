// Issue #425: "Playlisten für Ereignisse" shows both lists of an event and lets the operator set or clear the youth list
// (real browser, headless, `serve --mock`, the owner's library size): one PUT for the youth list that leaves the normal list as it
// was, the choice survives a reload, "(wie oben)" clears it, no horizontal overflow at 1280x800 and 800x480.
//   node tests/youth_lists_425_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python of the server: $PYTHON.
import path from 'node:path';
import {createRequire} from 'node:module';
import {decorateLibrary, seedRealSize, startServer} from './sound_seed_real.mjs';

const require = createRequire(import.meta.url);
const args = process.argv.slice(2);
const SHOTS = args.indexOf('--shots') < 0 ? null : args[args.indexOf('--shots') + 1];
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright')]) { try { return require(p); } catch { /* next */ } }
  throw new Error('playwright not found (NODE_PATH)');
}
const {chromium} = loadPlaywright();
const srv = await startServer('su-youth425-');
let browser = null;
try {
  const base = srv.base;
  await seedRealSize(base);
  await fetch(base + '/api/admin/lock', {method: 'POST'});
  const board = async () => (await fetch(base + '/api/sound/board')).json();
  const lists = async () => (await fetch(base + '/api/sound/playlists')).json();
  browser = await chromium.launch({headless: true});
  for (const [tag, size] of [['1280x800', {w: 1280, h: 800}], ['800x480', {w: 800, h: 480}]]) {
    const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
    await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
    const page = await ctx.newPage();
    page.on('pageerror', e => { failures.push('pageerror: ' + e.message); console.error('pageerror', e.message); });
    await decorateLibrary(page);
    await page.goto(`${base}/panel#sound/events`);
    await page.waitForSelector('.page-ev-lists .ev-row');
    const row = ev => page.locator(`.page-ev-lists .ev-row[data-event="${ev}"]`);
    const was = (await board()).events.penalty_guest;
    check(!('youth_playlist_id' in was), `${tag}: no youth list before`);
    check((await row('penalty_guest').locator('.ev-youth').innerText()).includes('Nachwuchsspiele'), `${tag}: the row shows the "Nachwuchsspiele" picker`);
    check((await row('penalty_guest').locator('.ev-youth-picker').innerText()).includes('(wie oben)'), `${tag}: it reads "(wie oben)" without a youth list`);
    const target = (await lists()).find(p => p.name === 'Einlauf');
    const reqs = [];
    page.on('request', r => { if (r.method() === 'PUT') reqs.push({u: new URL(r.url()).pathname, body: JSON.parse(r.postData() || '{}')}); });
    await row('penalty_guest').locator('.ev-youth-picker').click();
    await page.waitForSelector('.pl-sheet');
    await page.locator(`.pl-sheet .pl-sheet-row[data-id="${target.id}"]`).click();
    check(await until(async () => (await board()).events.penalty_guest.youth_playlist_id === target.id), `${tag}: choosing a youth list binds it on the server`);
    const now = (await board()).events.penalty_guest;
    check(now.playlist_id === was.playlist_id, `${tag}: the normal list stays (${now.playlist_id})`);
    check(reqs.length === 1 && reqs[0].u === '/api/sound/events/penalty_guest' && reqs[0].body.youth_playlist_id === target.id && reqs[0].body.playlist_id === was.playlist_id,
      `${tag}: one PUT for that event (${JSON.stringify(reqs)})`);
    check(await until(async () => (await row('penalty_guest').locator('.ev-youth-picker').innerText()).includes('Einlauf')), `${tag}: the row shows the youth list`);
    await page.reload();
    await page.waitForSelector('.page-ev-lists .ev-row');
    check((await row('penalty_guest').locator('.ev-youth-picker').innerText()).includes('Einlauf'), `${tag}: it shows again after a reload`);
    check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${tag}: no horizontal overflow`);
    await row('penalty_guest').scrollIntoViewIfNeeded();
    if (SHOTS) await page.screenshot({path: path.join(SHOTS, `youth-sound-${tag}.png`)});
    await row('penalty_guest').locator('.ev-youth-picker').click();
    await page.waitForSelector('.pl-sheet');
    await page.locator('.pl-sheet .pl-sheet-row[data-id=""]').click();
    check(await until(async () => !('youth_playlist_id' in (await board()).events.penalty_guest)), `${tag}: "(wie oben)" clears the youth list`);
    check((await board()).events.penalty_guest.playlist_id === was.playlist_id, `${tag}: and leaves the normal list`);
    await ctx.close();
  }
} finally {
  if (browser) await browser.close();
  srv.stop();
}
if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
console.log('all ok');
