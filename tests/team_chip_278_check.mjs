// Issue #278 (second half): in the wide Spiel layout (Verlauf view, >= 1200x790) under the Uebung/Testspiel band the team slab is hidden; instead a small team name chip
//   (the name in the team colour, the timeouts left under it) sits in the score row of each side, beside the score. It opens the same team dialog as the slab. Without the band
//   (and in every other layout) there is no chip and the geometry is the one origin/main had (BEFORE below: [left, top, width, height] in px, 1 px tolerance).
//   node tests/team_chip_278_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {post} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const SHOTS = opt('--shots');
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
  throw new Error('server did not start');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

// no band, home column of a game with the same state: [left, top, width, height] of the score row and the Strafe key. Measured before #278; the Verlauf values here and in COLS
// are those of #300 (PR #306), which made the score keys smaller so that the Strafe key ends level with START (#591)
const BEFORE = {
  '1280x800 verlauf': {score: [22, 336, 342, 67], strafe: [22, 708, 342, 70]},
  '1920x1080 verlauf': {score: [26, 375, 523, 304], strafe: [26, 984, 523, 70]},
};

// the score row's grid columns in the layouts without a chip, as origin/main had them
const COLS = {
  '1280x800 spiel': '115.188px 108.156px 115.188px', '1280x800 spiel band': '84px 170.531px 84px', '1920x1080 spiel': '120px 280.938px 120px', '1920x1080 spiel band': '84px 352.938px 84px',
  '800x480 spiel': '70px 57.25px 70px', '800x480 spiel band': '70px 57.25px 70px', '390x844 spiel': '70px 89px', '390x844 spiel band': '70px 89px',
  '1280x720 verlauf': '108px minmax(0px, 1fr) 108px', '1280x720 verlauf band': '84px minmax(0px, 1fr) 84px',
  '1280x800 verlauf': '58px 213.703px 58px', '1920x1080 verlauf': '88.5469px 334.188px 88.5469px',
};
const sameCols = (a, b) => !!b && a.split(' ').length === b.split(' ').length && a.split(' ').every((v, i) => Math.abs(parseFloat(v) - parseFloat(b.split(' ')[i])) < 1 || v === b.split(' ')[i]);

async function open(browser, base, w, h, view = 'verlauf') {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(v => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', v); } catch { /* none */ } }, view);
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  return {ctx, page};
}
async function setup(page, band, names = ['Heim', 'Gast'], score = 0) {
  await post(page, '/api/reset'); await post(page, '/api/practice/stop').catch(() => {});
  await post(page, '/api/team/home', {color: '#c8102e', name: names[0]}); await post(page, '/api/team/guest', {color: '#f2c100', name: names[1]});
  if (band) await post(page, '/api/practice/start');
  await post(page, '/api/pregame/begin');
  for (let i = 0; i < score; i++) await post(page, '/api/score', {team: 'home', delta: 1});
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(800);
}
const measure = page => page.evaluate(() => {
  const R = e => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; };
  const side = k => {
    const col = document.querySelector('.g-' + k), row = col.querySelector('.g-score-row'), chip = col.querySelector('.g-chip');
    const kids = [...row.children].filter(e => e.getClientRects().length).map(e => ({c: e.className, r: e.getBoundingClientRect()}));
    const cr = chip.getBoundingClientRect(), rr = row.getBoundingClientRect(), nm = chip.querySelector('.g-chip-name');
    const overlap = kids.filter(o => o.r !== undefined && !o.c.includes('g-chip')).some(o => cr.left < o.r.right - 0.5 && cr.right > o.r.left + 0.5 && cr.top < o.r.bottom - 0.5 && cr.bottom > o.r.top + 0.5);
    return {shown: chip.getClientRects().length > 0, box: R(chip), row: R(row), strafe: R(col.querySelector('.g-penalty')), overlap, inside: cr.left >= rr.left - 0.5 && cr.right <= rr.right + 0.5 && cr.top >= rr.top - 0.5 && cr.bottom <= rr.bottom + 0.5,
      textIn: chip.scrollHeight <= chip.clientHeight + 1, name: nm.textContent, count: chip.querySelector('.g-chip-count').textContent, color: getComputedStyle(chip).backgroundImage.includes('rgb(200, 16, 46)') || getComputedStyle(chip).backgroundImage.includes('rgb(242, 193, 0)'),
      slab: getComputedStyle(col.querySelector('.g-slab')).display, scoreCols: getComputedStyle(row).gridTemplateColumns, label: chip.getAttribute('aria-label'),
      pg: (p => p.scrollHeight <= p.clientHeight + 1)(document.querySelector('.page-game')), doc: document.documentElement.scrollHeight <= innerHeight + 1, strafeIn: col.querySelector('.g-penalty').getBoundingClientRect().bottom <= innerHeight};
  };
  return {home: side('home'), guest: side('guest')};
});

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-chip278-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    // with the band, wide: a chip on both sides, inside the score row, clear of the score and the keys, the slab still hidden, nothing scrolls
    for (const [w, h] of [[1280, 800], [1920, 1080], [1366, 1024]]) {
      for (const [label, names, score] of [['short names', ['Heim', 'Gast'], 0], ['long names, score 10', ['Eisbären Regensburg Nachwuchs Team Süd 1b', 'Tölzer Löwen Nachwuchs Süd'], 10]]) {
        const tag = `${w}x${h} band, ${label}`;
        const {ctx, page} = await open(browser, base, w, h);
        await setup(page, true, names, score);
        const m = await measure(page);
        for (const k of ['home', 'guest']) {
          const s = m[k];
          check(s.shown && s.box[2] >= 60 && s.box[3] >= 40, `${tag}: the ${k} chip is shown (${s.box.join(' x ')})`);
          check(s.inside && !s.overlap && s.textIn, `${tag}: the ${k} chip is inside its score row, overlaps neither the score nor a key and does not clip its text`);
          check(s.slab === 'none' && s.name === names[k === 'home' ? 0 : 1] && /Auszeit/.test(s.count) && s.color, `${tag}: the ${k} chip carries the team name "${s.name.slice(0, 12)}", the timeouts ("${s.count}") and the team colour; the slab stays hidden`);
          check(s.pg && s.doc && s.strafeIn, `${tag}: the ${k} column does not scroll, the Strafe key is in view`);
        }
        if (w === 1280 && label === 'short names' && SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, 'chip-1280x800.png')}); }
        // a tap opens the team dialog (the one of the slab), on both sides
        if (label === 'short names') {
          for (const k of ['home', 'guest']) {
            await page.click(`.g-${k} .g-chip`);
            const dlg = await page.waitForSelector('.dialog-tedit', {timeout: 3000}).then(() => true).catch(() => false);
            const txt = dlg ? await page.evaluate(() => document.querySelector('.dialog-tedit').textContent.slice(0, 80)) : '';
            check(dlg, `${tag}: a tap on the ${k} chip opens the team dialog ("${txt.slice(0, 40)}")`);
            await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(500);
          }
        }
        await ctx.close();
      }
    }
    // without the band, wide: no chip, the score row and the Strafe key where origin/main had them
    for (const [w, h] of [[1280, 800], [1920, 1080]]) {
      const tag = `${w}x${h} verlauf`;
      const {ctx, page} = await open(browser, base, w, h);
      await setup(page, false);
      const m = await measure(page);
      const rect = m.home.row, st = m.home.strafe, b = BEFORE[tag];
      check(!m.home.shown && !m.guest.shown, `${tag} without the band: no chip`);
      check(sameCols(m.home.scoreCols, COLS[tag]), `${tag} without the band: the score row keeps its columns (${m.home.scoreCols})`);
      check(rect.every((v, i) => Math.abs(v - b.score[i]) <= 1) && st.every((v, i) => Math.abs(v - b.strafe[i]) <= 1), `${tag} without the band: the score row ${rect.join(',')} and the Strafe key ${st.join(',')} are as before`);
      await ctx.close();
    }
    // the other layouts (Zeitnehmer view of the tablet and of 1920x1080, 800x480, the phone), with and without the band: no chip
    for (const [w, h, view] of [[1280, 800, 'spiel'], [1920, 1080, 'spiel'], [800, 480, 'spiel'], [390, 844, 'spiel'], [1280, 720, 'verlauf']]) {
      for (const band of [false, true]) {
        const tag = `${w}x${h} ${view}${band ? ' band' : ''}`;
        const {ctx, page} = await open(browser, base, w, h, view);
        await setup(page, band);
        const m = await measure(page);
        check(!m.home.shown && !m.guest.shown && sameCols(m.home.scoreCols, COLS[tag]), `${tag}: no chip, the score row keeps its columns (${m.home.scoreCols})`);
        await ctx.close();
      }
    }
  } finally {
    if (browser) await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`\n${failures.length} check(s) failed`); process.exit(1); }
  console.log('\nall checks passed');
}
main().catch(e => { console.error(e); process.exit(1); });
