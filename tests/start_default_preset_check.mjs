// Celtics tile (start page): the key "Als Standard" in the Varianten chooser sets config default_preset (admin only), the tile starts that
// preset when it is one of its variants, and falls back to the Bayernliga / DEB preset when default_preset is a youth preset or missing.
// Also: the tile rows hint at scrolling (a clearly cut-off row follows the last whole row) at 1280x800 and 800x480, no tile under 55 px touch height.
//
//   node tests/start_default_preset_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python of the server: $PYTHON, else "python".
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {postTo as post} from './guard_answer.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const SHOTS = args.indexOf('--shots') < 0 ? null : args[args.indexOf('--shots') + 1];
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
const until = async (cond, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const stateOf = async base => (await fetch(base + '/api/state')).json();
const configOf = async base => (await fetch(base + '/api/config')).json();

async function open(browser, base, size, admin) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.route('**/api/game/saved', r => r.fulfill({status: 404, json: {detail: {code: 'none', message: 'none'}}}));
  await page.route('**/api/light/hall', r => r.abort());
  if (admin) await page.request.post(`${base}/api/admin/unlock`, {data: {pin: '0000'}});
  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('.tile-grid-start .tile-title');
  await page.waitForSelector('.tile-chip');
  return {ctx, page};
}
const celtics = page => page.locator('.tile-grid-start .tile-main');
const tileText = page => celtics(page).innerText();

/** The rows: the last whole row is followed by a clearly cut-off one; every tile stays whole inside its own box; no tile under 55 px. */
async function scrollHint(browser, base, size) {
  const tag = `${size.w}x${size.h}: `;
  const {ctx, page} = await open(browser, base, size, false);
  await page.waitForTimeout(600);
  const m = await page.evaluate(() => {
    const sc = document.querySelector('.page-start'), sr = sc.getBoundingClientRect();
    const cells = [...document.querySelectorAll('.tile-grid-start > *')].map(e => { const r = e.getBoundingClientRect(); return {top: r.top, h: r.height, bottom: r.bottom}; });
    const first = cells[0], whole = cells.filter(c => c.bottom <= sr.bottom + 0.5).length;
    const next = cells.find(c => c.bottom > sr.bottom + 0.5);
    const tiles = [...document.querySelectorAll('.tile-grid-start .tile')];
    return {more: cells.length > whole, whole, rowH: first.h, shown: next ? (sr.bottom - next.top) / next.h : null,
      clipped: tiles.filter(e => !e.classList.contains('tile-disco') && e.scrollHeight > e.clientHeight + 1).length,
      small: [...document.querySelectorAll('.tile-grid-start button')].filter(b => b.getBoundingClientRect().height < 55 && b.getClientRects().length).length};
  });
  check(m.more && m.shown !== null && m.shown >= 0.25 && m.shown <= 0.55, tag + `a cut-off row follows the ${m.whole} whole tiles (${m.shown === null ? 'none' : Math.round(m.shown * 100)} percent of a tile visible, row ${Math.round(m.rowH)} px)`);
  check(m.clipped === 0, tag + 'no tile content is cut inside its box');
  check(m.small === 0, tag + 'no touch target under 55 px on the tiles');
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `start-scroll-hint-${size.w}x${size.h}.png`)});
  await ctx.close();
}

async function startsPreset(browser, base, admin, expect, why) {
  await post(base, '/api/reset', {});
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, admin);
  await celtics(page).click();
  check(await until(async () => (await stateOf(base)).preset === expect), `${why}: the Celtics tile starts ${expect}`);
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-startdef-'));
  fs.writeFileSync(path.join(data, 'cup.json'), '{"hidden": true}');      // no Celtics Cup tile (#394): the plain grid is checked here
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  const browser = await chromium.launch(process.env.CHROME ? {executablePath: process.env.CHROME} : {});
  try {
    await post(base, '/api/config', {language: 'de'});
    const presets = await (await fetch(base + '/api/presets')).json();
    const keys = (Array.isArray(presets) ? presets : presets.presets || []).map(p => p.key);
    const senior = keys.includes('DEB_SENIOR') ? 'DEB_SENIOR' : 'BEV_BAYERNLIGA';     // the Celtics default since #253
    const other = senior === 'DEB_SENIOR' ? 'BEV_BAYERNLIGA' : 'DEB_SENIOR';
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) await scrollHint(browser, base, size);

    // not admin: the chooser has no default keys, the tile starts the Bayernliga / DEB preset
    {
      const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, false);
      await page.click('.tile-chip');
      await page.waitForSelector('.tile-grid-dialog .tile');
      check((await page.locator('.tile-default').count()) === 0, 'operator: no "Als Standard" keys (setting the default needs the admin area)');
      check((await page.textContent('#dialog-root .dialog-title, #dialog-root h2')).includes('Celtics: Varianten'), 'the chooser is titled "Celtics: Varianten"');
      const vnames = (await page.locator('.tile-grid-dialog .tile-title').allTextContents()).join(' | ');
      check(!/U11 Turnier/.test(vnames), `the U11 tournament presets are not in the Celtics variants (${vnames})`);
      await page.keyboard.press('Escape');
      await page.locator('.tile-grid-start .tile', {hasText: 'Young Celtics'}).click();
      await page.waitForSelector('.tile-grid-dialog .tile');
      const ynames = (await page.locator('.tile-grid-dialog .tile-title').allTextContents()).join(' | ');
      check(/U11 Turnier Gruppe/.test(ynames) && /U11 Turnier Platzierung/.test(ynames), `Young Celtics lists both U11 tournament presets (${ynames})`);
      await ctx.close();
    }
    await startsPreset(browser, base, false, senior, 'no default_preset');

    // admin: the current default is marked, choosing another marks it, saves default_preset and the tile follows it
    {
      const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, true);
      const before = await tileText(page);
      await page.click('.tile-chip');
      await page.waitForSelector('.tile-default');
      const marked = () => page.evaluate(() => [...document.querySelectorAll('.tile-grid-dialog .tile-cell .tile-title')].map(e => [e.textContent, e.closest('.tile-cell').querySelector('.tile-default').getAttribute('aria-pressed')]).filter(x => x[1] === 'true').map(x => x[0]));
      check((await marked()).length === 1, `admin: exactly one variant is marked as the default (${(await marked()).join(', ')})`);
      const cell = page.locator('.tile-grid-dialog .tile-cell', {hasText: other === 'DEB_SENIOR' ? 'DEB Senioren' : 'BEV Standard'}).first();
      await cell.locator('.tile-default').click();
      check(await until(async () => (await configOf(base)).default_preset === other), `choosing a variant saves default_preset ${other}`);
      check(await until(async () => (await cell.locator('.tile-default').getAttribute('aria-pressed')) === 'true' && (await marked()).length === 1), 'the new default is marked, the old mark is gone');
      if (SHOTS) await page.screenshot({path: path.join(SHOTS, 'start-variants-default-1280x800.png')});
      await page.keyboard.press('Escape');
      await page.waitForTimeout(300);
      check(await until(async () => (await tileText(page)) !== before), 'the tile lines follow the chosen preset');
      await ctx.close();
    }
    await startsPreset(browser, base, false, other, 'default_preset is a variant');

    // default_preset is a youth preset: not a variant of the tile, so the Bayernliga / DEB preset is used
    await post(base, '/api/config', {default_preset: 'DEB_U13'});     // the server accepts any known preset; the first call carries no admin cookie
    if ((await configOf(base)).default_preset !== 'DEB_U13') {
      const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, true);
      await page.request.post(`${base}/api/config`, {data: {default_preset: 'DEB_U13'}});
      await ctx.close();
    }
    check((await configOf(base)).default_preset === 'DEB_U13', 'default_preset is now a youth preset');
    await startsPreset(browser, base, false, senior, 'default_preset is a youth preset');
  } finally {
    await browser.close();
    srv.kill('SIGTERM');
    fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`\n${failures.length} failure(s)`); process.exit(1); }
  console.log('\nall checks passed');
}
main().catch(e => { console.error(e); process.exit(1); });
