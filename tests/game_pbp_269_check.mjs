// Issues #269 and #279: the Verlauf view of the Spiel page on wide screens (1280x800 and 1920x1080; the Verlauf key of the Zeitnehmer view, localStorage
//   stadionuhr.game.view) in a real headless browser against `serve --mock` on a private port:
//   the clock centred on the page (4 px) in the top band, the game-control keys left of it (back button to the Zeitnehmer view top left, no Verlauf key,
//   short labels Strafen / Modus / Abbrechen), Uhr stellen, light and music right; below them three columns, the home keys left, the
//   play-by-play (pbp.js, compact) in the middle with START under it (as tall as the Strafe key), the guest keys right;
//   the play-by-play scrolls by touch and wheel with 60 events (the page does not) and follows the newest event only while the reader is at the top;
//   a tap on a tile opens Edit and Delete (hockey-online's flow); the Zeitnehmer view is the classic layout (no play-by-play column); nothing overflows and the page does not scroll; the
//   play-by-play follows a goal, a penalty and a timeout live; a tap on one of its tiles opens the Verlauf's edit sheet; every key
//   keeps its touch size; the clock stays the biggest thing (110 px and up, bigger than the score) and keeps its width in a timeout with long
//   team names (de, en); under the Uebung band all three penalty rows stay and the scorer pad is usable; the layout starts at 790 px height.
//   800x480 keeps the old layout (no play-by-play column).
//   node tests/game_pbp_269_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const until = async (cond, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 50)); } return false; };
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

async function game(page) {
  await post(page, '/api/reset'); await post(page, '/api/practice/stop').catch(() => {});
  await post(page, '/api/team/home', {color: '#c8102e'}); await post(page, '/api/team/guest', {color: '#f2c100'});
  await post(page, '/api/pregame/begin');
  await post(page, '/api/score', {team: 'home', delta: 1});
  await post(page, '/api/score', {team: 'guest', delta: 1});
  await post(page, '/api/penalty/add', {team: 'home', number: 7, minutes: 2, double: false, name: '', misconduct: false});
  await post(page, '/api/penalty/add', {team: 'guest', number: 23, minutes: 2, double: false, name: '', misconduct: false});
}
const events = page => page.evaluate(() => document.querySelectorAll('.g-pbp .pbp-ev').length);

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await game(page);
  await page.reload(); await page.waitForSelector('#app[data-role]');
  check(await until(async () => (await events(page)) >= 2), `${tag}: the centre column lists the game's events as play-by-play rows`);

  const g = await page.evaluate(() => {
    const R = s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height, vis: e.getClientRects().length > 0}; };
    const pg = document.querySelector('.page-game');
    const small = [...pg.querySelectorAll('button, [role="button"]')].filter(e => e.getClientRects().length && !e.closest('[hidden]'))
      .map(e => { const r = e.getBoundingClientRect(); return {w: Math.round(r.width), h: Math.round(r.height), c: e.className.toString().slice(0, 30), label: (e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 20)}; })
      .filter(x => Math.min(x.w, x.h) < 55);
    const outside = [...pg.querySelectorAll('button, [role="button"]')].filter(e => e.getClientRects().length).filter(e => { const r = e.getBoundingClientRect(); return r.left < -0.5 || r.right > innerWidth + 0.5 || r.top < -0.5 || r.bottom > innerHeight + 0.5; }).map(e => e.className.toString().slice(0, 30));
    const cols = ['.g-home', '.g-pbp', '.g-guest'].map(s => { const e = document.querySelector(s); return e.scrollHeight <= e.clientHeight + 1 && e.scrollWidth <= e.clientWidth + 1; });
    return {home: R('.g-home'), pbp: R('.g-pbp'), guest: R('.g-guest'), card: R('.tk-clock-card'), clock: R('.tk-clock'), start: R('.startstop'), strafe: R('.g-home .g-penalty'), clockBtn: R('.tk-clock-btn'), page: R('.page-game'),
      zeit: R('.g-zeit'), verlauf: R('.g-verlauf'), period: R('.g-period'), allPens: R('.g-all-pens'), abort: R('.g-abort'), setClock: R('.tk-setclock'), strip: R('.sound-strip'), light: R('.light-quick .btn, .light-quick-status'),
      leftKeys: [...document.querySelectorAll('.g-center-actions button')].filter(e => e.getClientRects().length).map(e => e.getBoundingClientRect().left),
      short: Object.fromEntries(['.g-all-pens', '.g-abort', '.g-gamemode'].map(c => { const b = document.querySelector(c), sp = b && b.querySelector(':scope > span:not(.icon)'); return [c, sp ? {after: getComputedStyle(sp, '::after').content, aria: b.getAttribute('aria-label'), title: b.title} : null]; })),
      list: document.querySelector('.g-pbp .pbp').classList.contains('pbp-compact'), colsFit: cols, small, outside, docH: document.documentElement.scrollHeight, docW: document.documentElement.scrollWidth,
      pageFit: pg.scrollHeight <= pg.clientHeight + 1, keys: ['.g-score-plus', '.g-penalty', '.g-timeout', '.g-gk', '.g-pen', '.g-period', '.g-all-pens', '.g-zeit', '.g-abort', '.tk-setclock'].filter(s => !document.querySelector(s) || !document.querySelector(s).getClientRects().length)};
  });
  check(g.pbp.vis && g.list, `${tag}: the play-by-play (compact) is in the Spiel page`);
  check(g.home.r <= g.pbp.l + 1 && g.pbp.r <= g.guest.l + 1 && g.home.l < g.pbp.l && g.pbp.l < g.guest.l, `${tag}: three columns: home keys left, play-by-play in the middle, guest keys right`);
  check(Math.abs((g.pbp.l + g.pbp.r) / 2 - size.w / 2) < 6, `${tag}: the play-by-play is centred (${Math.round((g.pbp.l + g.pbp.r) / 2)} of ${size.w / 2})`);
  check(Math.abs(g.home.t - g.pbp.t) < 2 && Math.abs(g.guest.t - g.pbp.t) < 2 && Math.abs(g.strafe.b - g.start.b) < 2 && g.start.b <= g.home.b && g.home.b - g.start.b < 14 && Math.abs(g.home.b - g.guest.b) < 2 && g.pbp.b <= g.start.t + 1, `${tag}: the three columns share their top, START ends with the Strafe key (#300) inside the side columns' bottom edge`);
  check(g.card.b <= g.home.t + 1 && g.period.b <= g.home.t + 1 && g.setClock.b <= g.home.t + 1, `${tag}: the clock and the keys of the band are above the columns`);
  check(Math.abs((g.clock.l + g.clock.r) / 2 - size.w / 2) <= 4, `${tag} AC2: the clock is centred on the page (${Math.round((g.clock.l + g.clock.r) / 2)} of ${size.w / 2})`);
  check(g.card.b - g.card.t < 200, `${tag}: the clock card is compact (${Math.round(g.card.b - g.card.t)} px high)`);
  check(g.start.vis && Math.abs(g.start.l - g.pbp.l) <= 2 && Math.abs(g.start.r - g.pbp.r) <= 2 && g.start.t >= g.pbp.b - 1, `${tag} AC5: START sits under the play-by-play in its column`);
  check(Math.abs(g.start.h - g.strafe.h) <= 2, `${tag} AC5: START is as tall as the Strafe key (${Math.round(g.start.h)} / ${Math.round(g.strafe.h)} px)`);
  check(g.zeit.vis && !g.verlauf.vis, `${tag} AC3: no Verlauf key in the view, the Zeitnehmer key is there`);
  check(g.zeit.l <= g.home.l + 2 && g.zeit.t <= g.card.t + 2 && g.zeit.l === Math.min(...g.leftKeys) && g.zeit.t <= g.period.t + 1, `${tag} AC3: the back button is the top left key`);
  check(g.period.r <= g.card.l && g.allPens.r <= g.card.l && g.abort.r <= g.card.l, `${tag} AC4: Drittel beenden, Strafen and Abbrechen are left of the clock`);
  check(g.setClock.l >= g.card.r && g.strip.l >= g.card.r && g.light.l >= g.card.r, `${tag} AC4: Uhr stellen, music and light are right of the clock`);
  check(g.short['.g-all-pens'].after === '"Strafen"' && g.short['.g-abort'].after === '"Abbrechen"' && g.short['.g-gamemode'].after === '"Modus"' && /Alle Strafen/.test(g.short['.g-all-pens'].aria) && /Spiel abbrechen/.test(g.short['.g-abort'].title) && /Spielmodus/.test(g.short['.g-gamemode'].aria), `${tag} AC8: short labels with the full text as name and title (${JSON.stringify(g.short)})`);
  check(g.keys.length === 0, `${tag}: every key of the page is still there (${g.keys.join(' ') || 'all'})`);
  check(g.docH <= size.h && g.docW <= size.w && g.pageFit, `${tag}: no page scroll (${g.docH} of ${size.h}) and no horizontal overflow`);
  check(g.colsFit.every(Boolean) && g.outside.length === 0, `${tag}: no column overflows and every key lies inside the window (${g.outside.join(' ')})`);
  check(g.small.length === 0, `${tag}: every key is at least 55 px (${g.small.map(x => `${x.c} ${x.w}x${x.h}`).join(', ')})`);
  const fonts = await page.evaluate(() => ({clock: parseFloat(getComputedStyle(document.querySelector('.tk-clock')).fontSize), score: parseFloat(getComputedStyle(document.querySelector('.g-score')).fontSize), cw: document.querySelector('.tk-clock').getBoundingClientRect().width}));
  check(fonts.clock >= 110 && fonts.clock > fonts.score * 1.3 && fonts.cw >= 300, `${tag}: the clock stays dominant (${fonts.clock} px font, score ${fonts.score} px, ${Math.round(fonts.cw)} px wide)`);
  await shot(page, `game-${tag}`);

  // live: a goal, a penalty and a timeout appear without a reload
  const n0 = await events(page);
  await page.click('.g-home .g-score-plus');
  check(await until(async () => (await events(page)) === n0 + 1), `${tag}: a goal appears in the play-by-play`);
  await page.keyboard.press('Escape'); await post(page, '/api/goal/scorer', {goal_id: await page.evaluate(() => fetch('/api/history').then(r => r.json()).then(d => d.rows.filter(x => x.kind === 'goal').pop().id)), scorer: 19, assists: []});
  check(await until(() => page.evaluate(() => /#19/.test(document.querySelector('.g-pbp').textContent))), `${tag}: the scorer entered later shows in the row`);
  const n1 = await events(page);
  await post(page, '/api/penalty/add', {team: 'guest', number: 9, minutes: 2, double: false, name: '', misconduct: true});
  check(await until(async () => (await events(page)) === n1 + 1), `${tag}: a penalty appears in the play-by-play`);
  const n2 = await events(page);
  await post(page, '/api/timeout', {team: 'home'}); await post(page, '/api/timeout/cancel');
  check(await until(async () => (await events(page)) === n2 + 1), `${tag}: a timeout appears in the play-by-play`);
  check(await page.evaluate(() => { const e = document.querySelector('.g-pbp .pbp'); return e.scrollTop <= 8 && e.querySelector('.pbp-ev').getBoundingClientRect().top >= e.getBoundingClientRect().top - 1; }), `${tag}: the newest event is in view (the list follows it)`);

  // AC6: a tap on a tile opens Edit and Delete over it (hockey-online's flow); Edit is the row's sheet (time steps, no delete in it), a second tap closes them
  await page.click('.g-pbp button.pbp-ev.pbp-home');
  check(await until(() => page.evaluate(() => !!document.querySelector('.g-pbp .pbp-actions .pbp-edit') && !!document.querySelector('.g-pbp .pbp-actions .pbp-delete'))), `${tag} AC6: a tap on a tile shows Edit and Delete over the row`);
  await page.click('.g-pbp .pbp-actions .pbp-edit');
  check(await until(() => page.evaluate(() => !!document.querySelector('.vl-sheet'))), `${tag} AC6: Edit opens the edit sheet`);
  check(await page.evaluate(() => document.querySelectorAll('.vl-sheet .vl-steps button').length === 4 && !document.querySelector('.vl-sheet .btn-danger')), `${tag} AC6: the sheet has the time steps (delete is on the row)`);
  await page.click('.vl-sheet .vl-steps button:nth-child(4)');   // +10 s is staged (#301); Speichern applies it, closes the sheet and the list repaints
  await page.click('.vl-sheet .vl-save');
  check(await until(() => page.evaluate(() => !document.querySelector('.vl-sheet'))), `${tag}: Speichern closes the sheet`);
  check(errors.length === 0, `${tag}: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

const open = async (browser, base, size, lang = 'de', view = 'verlauf') => {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  await ctx.addInitScript(v => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', v); } catch { /* none */ } }, view);
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/config', {language: lang});
  return {ctx, page};
};
const reload = async page => { await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(700); };

// a timeout with long team names (the phase label and the strength chip are in the line above the clock and ellipsize)
async function timeouts(browser, base) {
  const size = {w: 1280, h: 800};
  for (const lang of ['de', 'en']) {
    const {ctx, page} = await open(browser, base, size, lang);
    for (const name of ['Ab', 'Tölzer Löwen', 'Eisbären Berlin 2', 'Eisbären Regensburg Nachwuchs Team Süd 1b']) {
      for (const side of ['home', 'guest']) {
        await game(page);
        await post(page, `/api/team/${side}`, {name});
        await post(page, '/api/timeout', {team: side});
        await reload(page);
        const m = await page.evaluate(() => {
          const c = document.querySelector('.tk-clock').getBoundingClientRect(), pg = document.querySelector('.page-game'), pen = [...document.querySelectorAll('.g-penalty')].map(e => e.getBoundingClientRect().bottom);
          return {cw: c.width, font: parseFloat(getComputedStyle(document.querySelector('.tk-clock')).fontSize), docH: document.documentElement.scrollHeight, pageFit: pg.scrollHeight <= pg.clientHeight + 1, pen: Math.max(...pen), head: document.querySelector('.tk-head').getBoundingClientRect().right <= document.querySelector('.tk-clock-card').getBoundingClientRect().right + 1};
        });
        check(m.cw >= 300 && m.font >= 110 && m.docH <= size.h && m.pageFit && m.pen <= size.h && m.head, `${lang} timeout ${side} "${name.slice(0, 14)}" (${name.length}): the clock keeps ${Math.round(m.cw)} px and ${m.font} px font, nothing grows or leaves the window`);
        await post(page, '/api/timeout/cancel');
      }
    }
    if (lang === 'de') await shot(page, 'timeout-long-name-1280x800');
    await ctx.close();
  }
}

// the Uebung band takes about 80 px: all three penalty rows stay, the scorer pad is usable, nothing scrolls
async function band(browser, base) {
  for (const size of [{w: 1280, h: 800}, {w: 1920, h: 1080}, {w: 1366, h: 1024}]) {
    const tag = `${size.w}x${size.h} band`;
    const {ctx, page} = await open(browser, base, size);
    await post(page, '/api/reset'); await post(page, '/api/practice/start');
    await post(page, '/api/pregame/begin'); await post(page, '/api/score', {team: 'home', delta: 1});
    await post(page, '/api/penalty/add', {team: 'home', number: 7, minutes: 2, double: false, name: '', misconduct: false});
    await reload(page);
    const vis = () => page.evaluate(sz => {
      const rows = [...document.querySelectorAll('.g-home .g-pen-row')].map(e => e.getBoundingClientRect()), pg = document.querySelector('.page-game');
      return {rows: rows.length, inside: rows.every(r => r.top >= 0 && r.bottom <= sz.h), strafe: document.querySelector('.g-home .g-penalty').getBoundingClientRect().bottom <= sz.h, pageFit: pg.scrollHeight <= pg.clientHeight + 1, doc: document.documentElement.scrollHeight <= sz.h, wide: document.querySelector('.g-pbp').getClientRects().length > 0};
    }, size);
    let v = await vis();
    check(v.wide && v.rows === 3 && v.inside && v.strafe && v.pageFit && v.doc, `${tag}: under the band all three penalty rows and the Strafe key are in view, no scroll (${JSON.stringify(v)})`);
    await page.click('.g-home .g-score-plus'); await page.waitForSelector('.sc-dock', {timeout: 3000}); await page.waitForTimeout(400);
    const pad = await page.evaluate(sz => {
      const d = document.querySelector('.sc-dock').getBoundingClientRect(), ks = [...document.querySelectorAll('.sc-dock button')].filter(e => e.getClientRects().length).map(e => { const r = e.getBoundingClientRect(); return {w: r.width, h: r.height, in: r.top >= d.top - 1 && r.bottom <= d.bottom + 1 && r.bottom <= sz.h}; });
      const pg = document.querySelector('.page-game');
      return {h: d.height, n: ks.length, small: ks.filter(k => Math.min(k.w, k.h) < 55 || !k.in).length, strafe: document.querySelector('.g-home .g-penalty').getBoundingClientRect().bottom <= sz.h, pageFit: pg.scrollHeight <= pg.clientHeight + 1, doc: document.documentElement.scrollHeight <= sz.h};
    }, size);
    check(pad.h >= 290 && pad.n >= 12 && pad.small === 0 && pad.strafe && pad.pageFit && pad.doc, `${tag}: the scorer pad is whole (${Math.round(pad.h)} px, ${pad.n} keys, ${pad.small} below 55 px or cut) and the Strafe key stays in view`);
    if (size.w === 1280) await shot(page, 'band-pad-1280x800');
    await post(page, '/api/practice/stop').catch(() => {});
    await ctx.close();
  }
  // without the band, the pad: the team name gives its room (the :has() rule of game-pbp.css)
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800});
  await game(page); await reload(page);
  await page.click('.g-home .g-score-plus'); await page.waitForSelector('.sc-dock', {timeout: 3000}); await page.waitForTimeout(400);
  const p2 = await page.evaluate(() => ({slab: getComputedStyle(document.querySelector('.g-home .g-slab')).display, strafe: document.querySelector('.g-home .g-penalty').getBoundingClientRect().bottom, h: document.querySelector('.sc-dock').getBoundingClientRect().height, out: [...document.querySelectorAll('.sc-dock button')].filter(e => e.getBoundingClientRect().bottom > innerHeight || Math.min(e.getBoundingClientRect().width, e.getBoundingClientRect().height) < 55).length}));
  check(p2.slab === 'none' && p2.strafe <= 800 && p2.h >= 290 && p2.out === 0, `1280x800: with the scorer pad open the team name slab is hidden, the pad is ${Math.round(p2.h)} px and the Strafe key ends at ${Math.round(p2.strafe)}`);
  await ctx.close();
}

// below 790 px height the columns do not fit: the old layout stays, and it keeps every key inside the window
async function threshold(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const {ctx, page} = await open(browser, base, size, 'de', 'spiel');
  await game(page); await reload(page);
  const r = await page.evaluate(() => ({wide: document.querySelector('.g-pbp').getClientRects().length > 0, rows: document.querySelectorAll('.g-pbp .pbp-ev').length,
    out: [...document.querySelectorAll('.page-game .g-penalty, .page-game .startstop, .page-game .g-score-plus')].filter(e => e.getBoundingClientRect().bottom > innerHeight + 0.5).length}));
  check(!r.wide && r.rows === 0 && r.out === 0, `${tag}: below 790 px height the old layout stays and no key lies below the window (wide ${r.wide}, ${r.out} cut)`);
  await page.click('.g-home .g-score-plus'); await page.waitForSelector('.sc-dock', {timeout: 3000}); await page.waitForTimeout(400);
  const k = await page.evaluate(() => [...document.querySelectorAll('.sc-dock button')].filter(e => e.getClientRects().length).filter(e => { const r = e.getBoundingClientRect(); return Math.min(r.width, r.height) < 55 || r.bottom > innerHeight + 0.5; }).length);
  check(k === 0, `${tag}: the scorer pad keys are 55 px and inside the window (${k} not)`);
  await ctx.close();
}

async function small(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 800, height: 480}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await game(page);
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(800);
  const r = await page.evaluate(() => ({pbp: document.querySelector('.g-pbp').getClientRects().length, rows: document.querySelectorAll('.g-pbp .pbp-ev').length, plus: !!document.querySelector('.g-score-plus')}));
  check(r.pbp === 0 && r.rows === 0 && r.plus, `800x480: the old layout stays (no play-by-play column, nothing fetched: ${r.rows} rows)`);
  await ctx.close();
}

// leaving and reopening the Spiel view must not pile up window resize listeners (each would hold the old view)
async function remount(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(500);
  const cdp = await ctx.newCDPSession(page);
  const count = async () => {
    const {result} = await cdp.send('Runtime.evaluate', {expression: 'window'});
    const {listeners} = await cdp.send('DOMDebugger.getEventListeners', {objectId: result.objectId});
    return listeners.filter(l => l.type === 'resize').length;
  };
  const first = await count();
  for (let i = 0; i < 4; i++) {
    await page.evaluate(() => { location.hash = '#music'; }); await page.waitForTimeout(300);
    await page.evaluate(() => { location.hash = '#game'; }); await page.waitForTimeout(300);
  }
  const after = await count();
  check(after <= first, `Spiel view remounts keep the window resize listeners at ${first} (now ${after})`);
  await ctx.close();
}

// AC9 (#279): 60 events: the centre list scrolls by touch and wheel inside its column, the oldest event is reachable, the page does not scroll;
// it follows the newest event only while the reader is at the top (a reader who scrolled away stays where he is)
async function scrolling(browser, base) {
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  for (let i = 0; i < 60; i++) await post(page, '/api/score', {team: i % 3 ? 'home' : 'guest', delta: 1});
  await reload(page);
  const st = () => page.evaluate(() => { const e = document.querySelector('.g-pbp .pbp'); return {top: e.scrollTop, max: e.scrollHeight - e.clientHeight, n: e.querySelectorAll('.pbp-ev').length, doc: document.documentElement.scrollHeight, pg: document.querySelector('.page-game').scrollHeight - document.querySelector('.page-game').clientHeight, h: innerHeight}; });
  let m = await st();
  check(m.n >= 60 && m.max > 200 && m.top <= 8, `AC9: 60 events fill the list (${m.n} rows), it starts at the newest on top`);
  check(m.doc === m.h && m.pg <= 1, `AC9: the page does not scroll (${m.doc} of ${m.h})`);
  const box = await page.evaluate(() => { const r = document.querySelector('.g-pbp .pbp').getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; });
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('Input.synthesizeScrollGesture', {x: box.x, y: box.y, yDistance: -250, gestureSourceType: 'touch', speed: 800});
  m = await st();
  check(m.top > 100, `AC9: a touch swipe scrolls the list (scrollTop ${Math.round(m.top)})`);
  await page.mouse.move(box.x, box.y); await page.mouse.wheel(0, 300); await page.waitForTimeout(300);
  const m2 = await st();
  check(m2.top > m.top, `AC9: the wheel scrolls it too (${Math.round(m.top)} -> ${Math.round(m2.top)})`);
  check((await st()).doc === m.h, `AC9: the page still does not scroll`);
  // a new goal while the reader is away: no jump to the newest
  const away = (await st()).top;
  await post(page, '/api/score', {team: 'home', delta: 1}); await page.waitForTimeout(1500);
  const m3 = await st();
  check(m3.top > 50 && m3.n === m.n + 1, `AC9: a new event does not pull the reader back (scrollTop ${Math.round(away)} -> ${Math.round(m3.top)})`);
  await page.mouse.wheel(0, 100000); await page.waitForTimeout(400);
  const end = await page.evaluate(() => { const e = document.querySelector('.g-pbp .pbp'), last = [...e.querySelectorAll('.pbp-item')].pop(), a = last.getBoundingClientRect(), b = e.getBoundingClientRect(); return {inView: a.top >= b.top - 1 && a.bottom <= b.bottom + 1, txt: last.textContent}; });
  check(end.inView, `AC9: the oldest event is reachable (${end.txt.trim().slice(0, 30)})`);
  await page.mouse.wheel(0, -100000); await page.waitForTimeout(300);
  await post(page, '/api/score', {team: 'home', delta: 1}); await page.waitForTimeout(1500);
  check((await st()).top <= 8, 'AC9: back at the top the list follows the newest event again');
  await post(page, '/api/reset');
  await ctx.close();
}

// the short labels in English, and the Zeitnehmer view is the classic layout at 1280x800 (no play-by-play, the Verlauf key is there, the back key is not)
async function labelsAndClassic(browser, base) {
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800}, 'en');
  await game(page); await reload(page);
  const en = await page.evaluate(() => Object.fromEntries(['.g-all-pens', '.g-abort', '.g-gamemode'].map(c => [c, getComputedStyle(document.querySelector(c + ' > span:not(.icon)'), '::after').content])));
  check(en['.g-all-pens'] === '"Penalties"' && en['.g-abort'] === '"Abort"' && en['.g-gamemode'] === '"Mode"', `AC8: English short labels (${JSON.stringify(en)})`);
  await page.click('.g-zeit');
  await page.waitForTimeout(500);
  const z = await page.evaluate(() => ({view: localStorage.getItem('stadionuhr.game.view'), pbp: document.querySelector('.g-pbp').getClientRects().length, verlauf: document.querySelector('.g-verlauf').getClientRects().length, zeit: document.querySelector('.g-zeit').getClientRects().length,
    full: document.querySelector('.g-all-pens').textContent.trim(), sub: !!document.querySelector('.page-verlauf:not([hidden])')}));
  check(z.view === 'spiel' && !z.pbp && z.verlauf > 0 && !z.zeit && !z.sub && /All penalties|Penalties/.test(z.full), `AC3/AC7: the back button switches to the Zeitnehmer view and remembers it (${JSON.stringify(z)})`);
  await page.click('.g-verlauf'); await page.waitForTimeout(500);
  check(await page.evaluate(() => document.querySelector('.g-pbp').getClientRects().length > 0 && !document.querySelector('.page-verlauf:not([hidden])')), 'AC3: the Verlauf key opens the wide Verlauf view');
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-game269-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of [{w: 1280, h: 800}, {w: 1366, h: 1024}, {w: 1920, h: 1080}]) await run(browser, base, size);
    await timeouts(browser, base);
    await band(browser, base);
    for (const size of [{w: 1280, h: 768}, {w: 1366, h: 768}, {w: 1200, h: 760}]) await threshold(browser, base, size);
    await small(browser, base);
    await scrolling(browser, base);
    await labelsAndClassic(browser, base);
    await remount(browser, base);
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(1); });
