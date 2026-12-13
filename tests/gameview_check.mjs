// The Spiel view redesign (issue #112), point by point, in a real browser against `serve --mock` on a private port, at 1280x800,
// 800x480 and on the phones (390x844 portrait, 844x390 landscape):
//   1  "Verlauf" is a fixed button in the action row next to "Alle Strafen" (no Spiel/Verlauf switch); it opens its own sub view with a
//      back bar at the TOP; nothing in the action row shifts when it is pressed or the game runs, stops or breaks
//   2  a clock button on the left of the row above the digits opens the manual clock set (the old "Uhr stellen" key is gone)
//   3  no "Licht aus" in the game view; the light bulb (Daslight scenes) is on the right
//   4  the strip's key (Play/Pause; MUSIK STOPP until issue #372) is an icon only, narrower; the now-playing field is wider than the key
//   5  "Alle Strafen" is in the top action row, with Drittel beenden and Spielmodus
//   6  during an intermission the centre says "Pause", not the strength ("3:3")
//   7  10-min misconducts are square tiles at the right end of penalty rows 1 and 2, home and guest alike
//   8  three penalty rows per team; the third (reserve, #121) is the first waiting penalty in the SAME row component as rows 1 and 2
//      (number, its full time, "wartet", "+n weitere" when more wait), with the same taps: the edit dialog (number, time, release)
//      by its pid. At 800x480 three rows do not fit: the count stays a "+n" badge on the Strafe key
//   9  Alle Strafen: rows labelled Slot 1, Slot 2, Reserve, the reserve the same card as the slots (keys and actions); the bar with
//      the back button at the top, without a frame
// and the #111 review items: a running 10-min penalty never cuts its number on a landscape phone, the action keys' text fits.
// The penalties are made and edited through the panel and the public API.
//
//   node tests/gameview_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const SHOTS = opt('--shots');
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
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not start');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const pen = (page, team, number, minutes) => post(page, '/api/penalty/add', {team, number, minutes, double: false, name: '', misconduct: false});
// two running minors, one waiting, and two 10-min misconducts per team
async function fullGame(page) {
  await post(page, '/api/reset'); await post(page, '/api/practice/stop').catch(() => {});
  await post(page, '/api/pregame/begin'); await post(page, '/api/score', {team: 'home', delta: 1});
  for (const [team, n, m] of [['home', 12, 2], ['home', 7, 2], ['home', 9, 2], ['home', 23, 10], ['home', 5, 10],
    ['guest', 12, 2], ['guest', 4, 5], ['guest', 21, 2], ['guest', 8, 10], ['guest', 15, 10]]) await pen(page, team, n, m);
}
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const rect = (page, sel, nth = 0) => page.evaluate(([s, n]) => { const e = document.querySelectorAll(s)[n]; if (!e || !e.getClientRects().length) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }, [sel, nth]);
// #269: from 1200x760 the running game has START in the top band over the columns (tests/game_pbp_269_check.mjs); the bottom-edge line is the old layout's
const wideLayout = page => page.evaluate(() => !!document.querySelector('.g-pbp') && document.querySelector('.g-pbp').getClientRects().length > 0);
const rects = (page, sel) => page.evaluate(s => [...document.querySelectorAll(s)].filter(e => e.getClientRects().length && !e.closest('[hidden]')).map(e => { const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height, text: (e.textContent || '').trim().replace(/\s+/g, ' ')}; }), sel);
// the keys of the action row relative to the row itself (a phone's page scrolls, the row's place in the window does not matter)
const relRects = (page, row) => page.evaluate(sel => { const c = document.querySelector(sel).getBoundingClientRect(); return [...document.querySelectorAll(sel + ' .btn:not(.g-period)')].filter(e => e.getClientRects().length).map(e => { const r = e.getBoundingClientRect(); return {l: r.left - c.left, t: r.top - c.top, w: r.width, h: r.height}; }); }, row);
// every child of the action row, hidden slots included (a key that is hidden keeps its place: visibility, not display)
const slotRects = (page, row) => page.evaluate(sel => { const c = document.querySelector(sel).getBoundingClientRect(); return [...document.querySelector(sel).children].filter(e => e.matches('.btn') && e.getClientRects().length).map(e => { const r = e.getBoundingClientRect(); return {l: r.left - c.left, t: r.top - c.top, w: r.width, h: r.height}; }); }, row);
const near = (a, b, d = 1) => Math.abs(a - b) <= d;
const goView = async (page, v) => { await page.evaluate(x => { try { localStorage.setItem('stadionuhr.game.view', x); } catch { /* none */ } }, v); };
const settle = (page, ms = 700) => page.waitForTimeout(ms);
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const openGame = async page => { await page.evaluate(() => { location.hash = '#more'; }); await page.waitForTimeout(80); await page.evaluate(() => { location.hash = '#game'; }); await settle(page); };

// text of every named box fits (scrollWidth within the box)
const FIT = page => page.evaluate(sels => {
  const bad = [];
  for (const sel of sels) for (const e of document.querySelectorAll(sel)) {
    if (!e.getClientRects().length || e.closest('[hidden]')) continue;
    if (e.scrollWidth > e.clientWidth + 1 || (sel === '.g-center-actions .btn' && e.scrollHeight > e.clientHeight + 1)) bad.push(`${sel} "${(e.textContent || '').trim().slice(0, 20)}" ${e.scrollWidth}x${e.scrollHeight} in ${e.clientWidth}x${e.clientHeight}`);
  }
  return bad;
}, ['.g-center-actions .btn', '.g-pen', '.g-pen-reserve', '.m-tile', '.m-num', '.m-time', '.g-pen-num', '.g-pen-time', '.sound-strip .ss-status']);

// ---- #204: the Auszeit and goalie keys on the Spiel page, in every state, de and en ----------------------------------------------
const KEYS = '.page-game .g-actions .g-timeout, .page-game .g-actions .g-gk';
const keyFacts = page => page.evaluate(sel => {
  const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const rgb = str => { const m = str.trim(); if (m.startsWith('#')) { const h = m.length === 4 ? m.slice(1).replace(/./g, x => x + x) : m.slice(1); return [0, 2, 4].map(k => parseInt(h.slice(k, k + 2), 16)); } return (m.match(/[\d.]+/g) || []).slice(0, 3).map(Number); };
  const blueLine = getComputedStyle(document.documentElement).getPropertyValue('--blue-line');
  return [...document.querySelectorAll(sel)].filter(e => e.getClientRects().length).map(e => {
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    const spans = [...e.querySelectorAll(':scope > span:not(.icon)')].filter(x => x.getClientRects().length && getComputedStyle(x).display !== 'none');
    const cut = spans.some(x => { const sr = x.getBoundingClientRect(); return x.scrollWidth > x.clientWidth + 1 || sr.left < r.left - 0.5 || sr.right > r.right + 0.5 || (getComputedStyle(x).textOverflow === 'ellipsis' && x.scrollWidth > x.clientWidth); });
    const mid = spans.some(x => x.getBoundingClientRect().height > parseFloat(getComputedStyle(x).lineHeight === 'normal' ? parseFloat(cs.fontSize) * 1.4 : getComputedStyle(x).lineHeight) * 1.5);
    const fg = rgb(cs.color), bg = rgb(blueLine), L = [lum(fg), lum(bg)].sort((p, q) => q - p);
    const pen = e.closest('.g-actions').querySelector('.g-penalty').getBoundingClientRect();
    return {rel: pen.top - r.top, cls: e.classList.contains('g-timeout') ? 'timeout' : 'goalie', l: r.left, t: r.top, w: r.width, h: r.height, b: r.bottom, text: spans.map(x => x.textContent).join('|'), cut, mid, aria: e.getAttribute('aria-label') || '', blue: e.classList.contains('btn-blue'), dis: e.disabled, contrast: (L[0] + 0.05) / (L[1] + 0.05)};
  });
}, KEYS);
async function keyChecks(page, tag, phone, states) {
  const entries = [];
  let base = null;
  for (const lang of ['de', 'en']) {
    if (states.length > 1) await fullGame(page);
    await post(page, '/api/config', {language: lang});
    await page.reload(); await page.waitForSelector('#app[data-role]'); await settle(page, 700);
    for (const state of states) {
      const name = `${lang} ${tag} 204 ${state}`;
      if (state === 'timeout') { await post(page, '/api/timeout', {team: 'guest'}); await settle(page, 700); }
      if (state === 'used') { await post(page, '/api/timeout/cancel'); await settle(page, 500); }
      if (state === 'empty') { const r = await page.evaluate(() => fetch('/api/goalie', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({team: 'home', action: 'empty', elapsed: 10})}).then(x => x.json())); entries.push(r.entry_id); await settle(page, 500); }
      if (state === 'number') { const r = await page.evaluate(() => fetch('/api/goalie', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({team: 'home', action: 'in', number: 30, elapsed: 20})}).then(x => x.json())); entries.push(r.entry_id); await settle(page, 500); }
      if (state === 'intermission') { await post(page, '/api/period/end'); await settle(page, 700); }
      const ks = await keyFacts(page);
      check(ks.length === 4, `${name}: two timeout and two goalie keys (${ks.length})`);
      check(ks.every(k => k.w >= 54.5 && k.h >= 54.5), `${name}: every key is at least 55x55 (${ks.map(k => Math.round(k.w) + 'x' + Math.round(k.h)).join(', ')})`);
      check(ks.every(k => Math.abs(k.h - 55) <= 1), `${name}: the keys have the fixed 55 px height (${ks.map(k => Math.round(k.h)).join(', ')})`);
      check(ks.every(k => !k.cut && !k.mid), `${name}: no label is cut or broken (${ks.filter(k => k.cut || k.mid).map(k => `${k.cls} "${k.text}"`).join('; ')})`);
      check(ks.every(k => k.aria.length > 2), `${name}: every key has an aria-label (${ks.map(k => k.aria).join(' / ')})`);
      const to = ks.filter(k => k.cls === 'timeout'), gk = ks.filter(k => k.cls === 'goalie');
      check(to.length === 2 && gk.length === 2 && to.every((k, i) => Math.abs(k.t - gk[i].t) <= 1 && gk[i].l >= k.l + k.w + 7.5), `${name}: timeout and goalie are in one row with an 8 px gap`);
      if (state === 'normal') base = ks;
      else if (base) check(ks.every((k, i) => Math.abs(k.rel - base[i].rel) <= 1 && Math.abs(k.h - base[i].h) <= 0.5), `${name}: no key changes height or its place against the Strafe key (${ks.map((k, i) => `${Math.round(k.rel - base[i].rel)}/${Math.round(k.h - base[i].h)}`).join(', ')})`);
      if (state === 'timeout') check(to[1].blue && to[1].contrast >= 4.5 && (/^\d+:\d\d$/.test(to[1].text) || to[1].text === ''), `${name}: the running (guest) timeout key is blue, high contrast (${to[1].contrast.toFixed(1)}), shows its countdown ("${to[1].text}"; ${to.map(k => k.blue + ':' + k.text + ':' + k.dis).join(' ')})`);
      if (state === 'empty') check(gk[0].blue && gk[0].contrast >= 4.5 && !gk[1].blue && (gk[0].text === '' || /Tor leer|Empty net/.test(gk[0].text)), `${name}: the home goalie key is blue "${gk[0].text}", the guest key is not`);
      if (state === 'number') check(gk[0].text === '' || gk[0].text === '#30', `${name}: a known goalie number shows "#30" ("${gk[0].text}")`);
      if (state === 'used') check(to[0].text === '' || /Auszeit|Timeout/.test(to[0].text), `${name}: idle timeout label is short ("${to[0].text}")`);
      if (state === 'intermission') check(gk.every(k => k.dis), `${name}: the goalie keys are disabled outside the game phase`);
      if (!phone && state !== 'intermission') {
        const pens = await rects(page, '.page-game .g-actions .g-penalty'), ss = await rects(page, '.page-game .startstop');
        const bs = pens.concat(ss).map(b => b.b);
        check(bs.length >= 3 && (await wideLayout(page) ? pens.every(p => p.t >= ss[0].b) : Math.max(...bs) - Math.min(...bs) <= 1), `${name}: the bottom edges stay aligned with START/STOP, in the wide layout START is above the Strafe keys (${bs.map(Math.round).join(', ')})`);
        check(to.every((k, i) => k.b <= pens[i].b + 1), `${name}: timeout and goalie keys end on or above the Strafe line`);
      }
      if (lang === 'de' && (state === 'empty' || state === 'timeout') && phone) { await page.evaluate(() => document.querySelector('.page-game .g-actions .g-tg').scrollIntoView({block: 'center'})); await settle(page, 200); }
      if (lang === 'de' && state === 'empty') await shot(page, `spiel-leer-${tag}`);
      if (lang === 'de' && state === 'timeout') await shot(page, `spiel-timeout-leer-${tag}`);
    }
    for (const id of entries.splice(0)) await page.evaluate(i => fetch(`/api/history/${encodeURIComponent(i)}/delete`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}), id);
    if (states.includes('timeout')) await post(page, '/api/timeout/cancel');
  }
  await post(page, '/api/config', {language: 'de'});
  if (!states.includes('intermission')) { await page.reload(); await page.waitForSelector('#app[data-role]'); await settle(page, 700); }
}

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}`;
  const phone = size.w < 800 || size.h < 430;
  const kiosk800 = !phone && size.h <= 560;   // 800x480: the reserve is a badge on the Strafe key, not a row (three 70 px rows do not fit with the score and Auszeit)
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: phone});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await goView(page, 'spiel');
  await fullGame(page);
  await page.reload(); await page.waitForSelector('#app[data-role]'); await settle(page, 900);

  // ---- 5 and 1: the action row ----------------------------------------------------------------------------------------------
  const row = '.page-game .g-center-actions';
  const acts = await rects(page, `${row} .btn`);
  const txt = acts.map(a => a.text).join(' | ');
  check(acts.some(a => /Alle Strafen/.test(a.text)), `${tag} 5: "Alle Strafen" is in the top action row (${txt})`);
  check(acts.some(a => /Drittel beenden/.test(a.text)) && acts.some(a => /Spielmodus/.test(a.text)), `${tag} 5: Drittel beenden and Spielmodus share the row`);
  check((await rects(page, '.page-game .tk-ctl .btn')).some(a => /^Verlauf$/.test(a.text)), `${tag} 1 (#300): "Verlauf" is a fixed button in the row under the action keys`);
  check(!acts.some(a => /Uhr stellen/.test(a.text)), `${tag} 2: no "Uhr stellen" key in the action row`);
  check(await page.evaluate(() => !document.querySelector('.vl-switch, .vl-seg')) , `${tag} 1: no Spiel/Verlauf switch`);
  check(await page.evaluate(() => !document.querySelector('.g-pen-extra')), `${tag} 5: the "Alle Strafen" link is gone from the team columns`);
  if (!phone) {
    const tops = new Set(acts.map(a => Math.round(a.t)));
    check(tops.size === 1, `${tag} 5: the action keys are in one row (tops ${[...tops]})`);
    // #202: START/STOP and the penalty keys (Strafe, Auszeit, both teams) end on one line, and nothing is below a 55 px target
    const bottoms = [...await rects(page, '.page-game .startstop'), ...await rects(page, '.page-game .g-actions .g-penalty')];
    const wide = await wideLayout(page);
    if (wide) { const st = (await rects(page, '.page-game .startstop'))[0], pn = await rects(page, '.page-game .g-actions .g-penalty'); check(st && pn.length === 2 && pn.every(p => st.b <= p.t), `${tag} 202: wide layout: START/STOP is in the top band, above the Strafe keys`); }
    else check(bottoms.length >= 3 && Math.max(...bottoms.map(b => b.b)) - Math.min(...bottoms.map(b => b.b)) <= 1, `${tag} 202: START/STOP and the Strafe keys have the same bottom edge (${bottoms.map(b => Math.round(b.b)).join(', ')})`);
    check(bottoms.every(b => b.h >= 55), `${tag} 202: START/STOP and the keys beside it keep 55 px (${bottoms.map(b => Math.round(b.h)).join(', ')})`);
    // the same during a timeout: AUSZEIT BEENDEN ends on the line of the Strafe keys (#208)
    await post(page, '/api/timeout', {team: 'home'}); await settle(page, 600);
    const tb = [...await rects(page, '.page-game .startstop.timeout'), ...await rects(page, '.page-game .g-actions .g-penalty')];
    check(tb.length >= 3 && tb.every(b => b.h >= 55), `${tag} 208: during a timeout AUSZEIT BEENDEN and the Strafe keys are there and keep 55 px (${tb.map(b => Math.round(b.h)).join(', ')})`);
    if (wide) check(tb[0].b <= tb[1].t, `${tag} 208: wide layout: AUSZEIT BEENDEN is in the top band, above the Strafe keys`);
    else check(Math.max(...tb.map(b => b.b)) - Math.min(...tb.map(b => b.b)) <= 1, `${tag} 208: during a timeout AUSZEIT BEENDEN and the Strafe keys have the same bottom edge (${tb.map(b => Math.round(b.b)).join(', ')})`);
    await post(page, '/api/timeout/cancel'); await settle(page, 300);
  }
  await keyChecks(page, tag, phone, ['normal', 'empty', 'timeout', 'used', 'number']);
  check((await FIT(page)).length === 0, `${tag} 1/5: no text of the action keys, penalty rows and tiles is cut (${(await FIT(page)).join('; ')})`);
  const before = await relRects(page, row);

  // ---- 2 and 3: the control row above the digits -----------------------------------------------------------------------------
  const clock = await rect(page, '.page-game .tk-setclock'), bulb = await rect(page, '.page-game .light-quick-status');
  check(!!clock, `${tag} 2: the clock button is there`);
  check(!!bulb && !!clock && clock.l < bulb.l, `${tag} 2/3: the clock button is on the left, the light bulb on the right of it (${clock && Math.round(clock.l)} < ${bulb && Math.round(bulb.l)})`);
  if (clock && bulb) {
    const card = await rect(page, '.page-game .tk-clock-card');
    if (await wideLayout(page)) {     // #269: the keys sit in the top band's key group, left of the clock card
      check(clock.r <= card.l && bulb.r <= card.l, `${tag} 2/3: wide layout: the clock and light keys are in the key group left of the clock card`);
    } else {
    check(near(clock.l, card.l + (clock.l - card.l), 100) && clock.l - card.l < card.w / 3, `${tag} 2: the clock button is at the left end`);
    check(card.r - bulb.r < card.w / 3, `${tag} 3: the light bulb is at the right end`);
    }
  }
  check(await page.evaluate(() => !document.querySelector('.page-game .light-quick-off')) && !(await page.evaluate(() => /Licht aus/.test(document.querySelector('.page-game').textContent))), `${tag} 3: no "Licht aus" in the game view`);
  await page.click('.page-game .tk-setclock');
  check(await until(() => page.evaluate(() => !!document.querySelector('#dialog-root .dialog'))), `${tag} 2: the clock button opens the manual clock set`);
  await page.keyboard.press('Escape'); await settle(page, 300);
  for (let i = 0; i < 4 && await page.$('#dialog-root .scrim'); i++) { await page.keyboard.press('Escape'); await settle(page, 150); }

  // ---- 4: Play/Pause is an icon ------------------------------------------------------------------------------------------------
  const ms = await rect(page, '.page-game .sound-strip .musik-stopp'), st = await rect(page, '.page-game .sound-strip .ss-status');
  check(!!ms && ms.w <= 80 && ms.w >= 55, `${tag} 4: Play/Pause is narrow (${ms && Math.round(ms.w)} px)`);
  check(!!ms && !!st && st.w > ms.w * 2.5, `${tag} 4: the now-playing field is wider (${st && Math.round(st.w)} vs ${ms && Math.round(ms.w)} px)`);
  check(await page.evaluate(() => { const b = document.querySelector('.page-game .sound-strip .musik-stopp'); const t = b.querySelector('.ms-text').getBoundingClientRect(); return !!b.querySelector('svg') && t.width <= 1 && t.height <= 1 && !!b.getAttribute('aria-label'); }), `${tag} 4: Play/Pause shows the icon only (the text stays as its aria-label)`);

  // ---- 7 and 8: penalty rows and tiles ---------------------------------------------------------------------------------------
  for (const side of ['home', 'guest']) {
    const rows = await rects(page, `.page-game .g-${side} .g-pen-row:not(.g-pen-row-reserve)`);
    const reserve = await rects(page, `.page-game .g-${side} .g-pen-reserve`);
    if (kiosk800) {
      const badge = await rects(page, `.page-game .g-${side} .g-pen-badge`);
      check(rows.length === 2 && reserve.length === 0 && badge.length === 1 && badge[0].text === '+1', `${tag} 8: ${side} shows its waiting penalty as "+1" on the Strafe key (${badge.map(b => b.text)})`);
    } else {
      check(rows.length === 2 && reserve.length === 1, `${tag} 8: ${side} has three penalty rows (${rows.length} running rows + ${reserve.length} reserve row)`);
      check(reserve.length === 1 && reserve[0].text.includes(side === 'home' ? '#9' : '#21') && reserve[0].text.includes('2:00') && /wartet/i.test(reserve[0].text) && !/weitere/.test(reserve[0].text), `${tag} 8: ${side} reserve row shows the waiting penalty's number and full time ("${reserve[0] && reserve[0].text}")`);
      // the same component as row 1: the same element tree (tags and classes), the same size, in the same grid
      const same = await page.evaluate(sd => {
        const shape = e => e.tagName + '.' + [...e.classList].filter(c => c !== 'g-pen-reserve' && c !== 'on' && c !== 'held').sort().join('.') + '(' + [...e.children].map(shape).join(',') + ')';
        const one = document.querySelector(`.page-game .g-${sd} .g-pen-row .g-pen`), res = document.querySelector(`.page-game .g-${sd} .g-pen-reserve`);
        const a = one.getBoundingClientRect(), b = res.getBoundingClientRect(), ca = getComputedStyle(one), cb = getComputedStyle(res);
        return {shape: shape(one) === shape(res), size: Math.abs(a.width - b.width) < 0.6 && Math.abs(a.height - b.height) < 0.6 && Math.abs(a.left - b.left) < 0.6,
          look: ca.backgroundColor === cb.backgroundColor && ca.borderStyle === cb.borderStyle && ca.color === cb.color, inRow: res.parentElement.classList.contains('g-pen-row')};
      }, side);
      check(same.shape && same.size && same.look && same.inRow, `${tag} 8: ${side} reserve row is the same component as row 1 (${JSON.stringify(same)})`);
    }
    const col = await rect(page, `.page-game .g-${side} .g-pens`);
    for (let i = 0; i < 2; i++) {
      const tile = await rect(page, `.page-game .g-${side} .g-pen-row:nth-child(${i + 1}) .m-tile`), pr = await rect(page, `.page-game .g-${side} .g-pen-row:nth-child(${i + 1}) .g-pen`);
      check(!!tile && near(tile.w, tile.h, 1.5), `${tag} 7: ${side} 10-min tile ${i + 1} is square (${tile && Math.round(tile.w)}x${tile && Math.round(tile.h)})`);
      check(!!tile && !!pr && near(tile.r, col.r, 1.5) && tile.l >= pr.r - 0.5 && near(tile.t, pr.t, 1.5), `${tag} 7: ${side} tile ${i + 1} is at the right end of penalty row ${i + 1}`);
    }
    const nums = await page.evaluate(s => [...document.querySelectorAll(s + ' .m-tile .m-num')].map(e => e.textContent), `.page-game .g-${side}`);
    check(nums.join() === (side === 'home' ? '#23,#5,' : '#8,#15,'), `${tag} 7: ${side} misconducts fill the tiles in order, the third box (#249) free (${nums})`);
    const third = await rect(page, `.page-game .g-${side} .g-pen-row-reserve .m-tile`), rr = await rect(page, `.page-game .g-${side} .g-pen-reserve`);
    if (third && third.w > 0) check(near(third.w, third.h, 1.5) && near(third.r, col.r, 1.5) && !!rr && third.l >= rr.r - 0.5 && near(third.t, rr.t, 1.5), `${tag} 7: ${side} the third 10-min box is square at the right end of the reserve row (#249)`);
    const rowH = (await rect(page, `.page-game .g-${side} .g-pen-row:nth-child(1) .g-pen`) || {h: 0}).h;
    check(rowH >= (size.w >= 800 ? 69.5 : 55), `${tag} 7/8: the penalty rows keep their height (${Math.round(rowH)} px, ${size.w >= 800 ? 70 : 55} needed)`);
  }
  // a misconduct number is never cut (the #111 review: the box was 10 px / 0 px on a landscape phone)
  const cut = await page.evaluate(() => [...document.querySelectorAll('.page-game .m-tile .m-num, .page-game .m-tile .m-time, .page-game .g-pen-num')].filter(e => e.getClientRects().length).map(e => { const r = e.getBoundingClientRect(); return {t: e.textContent, w: r.width, h: r.height, sw: e.scrollWidth, cw: e.clientWidth}; }).filter(x => x.t && (x.h < 8 || x.w < 8 || x.sw > x.cw + 1)));
  check(cut.length === 0, `${tag} 7: no running penalty or 10-min number is cut off (${JSON.stringify(cut)})`);
  await shot(page, `spiel-${tag}`);

  // ---- 6: the intermission says Pause ---------------------------------------------------------------------------------------
  const strength = await page.evaluate(() => { const p = document.querySelector('.page-game .tk-head .pp-versus'); return p && p.getClientRects().length ? p.textContent.trim() : null; });
  check(/\d:\d/.test(strength || ''), `${tag} 6: during play the strength shows (${strength})`);
  await post(page, '/api/period/end'); await settle(page);
  const pause = await page.evaluate(() => ({label: document.querySelector('.page-game .tk-head .tk-phase').textContent.trim(), pp: (() => { const p = document.querySelector('.page-game .tk-head .pp-versus'); return p && p.getClientRects().length ? p.textContent.trim() : null; })()}));
  check(pause.label === 'Pause' && pause.pp === null, `${tag} 6: the intermission shows "Pause" and no strength (label "${pause.label}", chip ${pause.pp})`);
  await shot(page, `pause-${tag}`);
  const after = await relRects(page, row);
  const fmt = a => a.map(b => `${Math.round(b.l)},${Math.round(b.t)} ${Math.round(b.w)}x${Math.round(b.h)}`).join(' | ');
  check(before.length === after.length && before.every((b, i) => near(b.l, after[i].l) && near(b.t, after[i].t) && near(b.w, after[i].w) && near(b.h, after[i].h)), `${tag} 1: the action keys do not move between play and intermission (${fmt(before)} -> ${fmt(after)})`);
  await post(page, '/api/period/next'); await settle(page, 400);

  // ---- 1: fixed places in every phase: play, period-end intermission, manual mid-period break (Drittel beenden is hidden there) ----
  const slotsPlay = await slotRects(page, row);
  await post(page, '/api/period/end'); await settle(page, 400);
  const slotsEnd = await slotRects(page, row);
  await post(page, '/api/period/next'); await settle(page, 400);
  const brk = await post(page, '/api/intermission', {minutes: 5}); await settle(page, 500);
  const slotsBreak = await slotRects(page, row);
  const breakOn = await page.evaluate(() => /Unterbrechung|Weiter/i.test(document.querySelector('.page-game').textContent));
  const sameSlots = (a, b) => a.length === b.length && a.every((x, i) => near(x.l, b[i].l) && near(x.t, b[i].t) && near(x.w, b[i].w) && near(x.h, b[i].h));
  check(brk === 200 && breakOn, `${tag} 1: the manual mid-period break is on (status ${brk})`);
  check(sameSlots(slotsPlay, slotsEnd), `${tag} 1: no action key moves between play and the period-end intermission (${fmt(slotsPlay)} -> ${fmt(slotsEnd)})`);
  check(sameSlots(slotsPlay, slotsBreak), `${tag} 1: no action key moves between play and the manual mid-period break (${fmt(slotsPlay)} -> ${fmt(slotsBreak)})`);
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin'); await settle(page, 300);
  await fullGame(page); await page.reload(); await page.waitForSelector('#app[data-role]'); await settle(page, 900);

  // ---- 1: the Verlauf sub view -----------------------------------------------------------------------------------------------
  const vb = await rect(page, '.tk-ctl .g-verlauf'), ap = await rect(page, `${row} .g-all-pens`), abx = await rect(page, `${row} .g-abort`);
  check(!!vb && !!ap && !!abx && (size.w <= 600 ? vb.w > 0 : vb.t >= ap.b && near(vb.l, ap.l, 1) && near(vb.r, abx.r, 1)), `${tag} 1 (#300): Verlauf sits under Alle Strafen and Spiel abbrechen, as wide as both (Verlauf ${vb && Math.round(vb.l)}..${vb && Math.round(vb.r)}; keys above ${ap && Math.round(ap.l)}..${abx && Math.round(abx.r)})`);
  await page.click('.tk-ctl .g-verlauf'); await settle(page);
  if (size.w >= 1200 && size.h >= 790) {   // #279: on the wide layout the Verlauf key opens the wide play-by-play view, its top left key goes back
    check(await page.evaluate(() => { const v = document.querySelector('.page-verlauf'); return !!v && v.hidden && !document.querySelector('.page-game').hidden && document.querySelector('.g-pbp').getClientRects().length > 0 && document.querySelector('.g-verlauf').getClientRects().length === 0; }), `${tag} 1: Verlauf opens the wide play-by-play view (no sub view, no Verlauf key in it)`);
    await shot(page, `verlauf-${tag}`);
    await page.click('.g-zeit'); await settle(page);
    check(await page.evaluate(() => !document.querySelector('.page-game').hidden && document.querySelector('.g-pbp').getClientRects().length === 0), `${tag} 1: the Zeitnehmer key returns to the classic Spiel page`);
  } else {
    check(await page.evaluate(() => { const v = document.querySelector('.page-verlauf'); return !!v && !v.hidden && document.querySelector('.page-game').hidden; }), `${tag} 1: Verlauf opens its own sub view`);
    const bar = await rect(page, '.page-verlauf .vl-bar'), back = await rect(page, '.page-verlauf .vl-back'), colv = await rect(page, '.page-verlauf .vl-col'), list = await rect(page, '.page-verlauf .vl-list');
    check(!!bar && !!back && !!colv && !!list && bar.t <= colv.t && bar.t <= list.t && back.t < colv.t && back.b <= colv.t + 1, `${tag} 1: the back bar is at the TOP of the sub view (bar ${bar && Math.round(bar.t)}, content ${colv && Math.round(colv.t)})`);
    check(await page.evaluate(() => getComputedStyle(document.querySelector('.page-verlauf .vl-back')).borderTopWidth === '0px'), `${tag} 1: the back button has no tile border`);
    check(await page.evaluate(() => !document.querySelector('.page-verlauf .vl-seg, .page-verlauf .vl-switch')), `${tag} 1: the sub view has no Spiel/Verlauf switch`);
    await shot(page, `verlauf-${tag}`);
    await page.click('.page-verlauf .vl-back'); await settle(page);
    check(await page.evaluate(() => !document.querySelector('.page-game').hidden && document.querySelector('.page-verlauf').hidden), `${tag} 1: the back button returns to the Spiel page`);
  }
  const back2 = await relRects(page, row);
  check(before.every((b, i) => near(b.l, back2[i].l) && near(b.t, back2[i].t) && near(b.w, back2[i].w)), `${tag} 1: the action keys did not move after the round trip (${fmt(before)} -> ${fmt(back2)})`);

  // ---- 9: Alle Strafen -------------------------------------------------------------------------------------------------------------
  await page.click(`${row} .g-all-pens`); await settle(page);
  check(await page.evaluate(() => location.hash === '#penalties'), `${tag} 9: "Alle Strafen" opens the Strafen page`);
  const labels = await page.evaluate(() => [...document.querySelectorAll('.page-pen .p-home .p-slot-label')].filter(e => e.getClientRects().length).map(e => e.textContent.trim()));
  check(labels.join() === 'Slot 1,Slot 2,Reserve', `${tag} 9: rows are labelled Slot 1, Slot 2, Reserve (${labels})`);
  const foot = await rect(page, '.page-pen .p-foot'), team = await rect(page, '.page-pen .p-home'), pb = await rect(page, '.page-pen .p-back');
  check(!!foot && !!team && !!pb && foot.t < team.t && foot.b <= team.t + 1, `${tag} 9: the bar with the back button is at the top (${foot && Math.round(foot.t)} above ${team && Math.round(team.t)})`);
  check(await page.evaluate(() => { const b = getComputedStyle(document.querySelector('.page-pen .p-back')), f = getComputedStyle(document.querySelector('.page-pen .p-foot')); return b.borderTopWidth === '0px' && f.borderTopWidth === '0px'; }), `${tag} 9: no tile border around the back button`);
  for (const side of ['home', 'guest']) for (let i = 0; i < 2; i++) {
    const r = await rect(page, `.page-pen .p-${side} .p-slot-row .p-slot`, i), tl = await rect(page, `.page-pen .p-${side} .p-slot-row .m-tile`, i);
    // beside its slot; on a phone (the keys keep their 70 px) directly under it
    const next = phone ? tl && r && tl.t >= r.b - 0.5 && tl.t - r.b < 20 && tl.l < r.r && tl.r > r.l : tl && r && tl.l >= r.r - 0.5 && tl.t < r.b && tl.b > r.t;
    check(!!next, `${tag} 9: ${side} 10-min tile ${i + 1} is next to its Slot ${i + 1}`);
  }
  await page.evaluate(() => { document.querySelector('.view').scrollTo?.(0, 0); document.querySelector('.page-pen').scrollTo?.(0, 0); });
  await shot(page, `allepenalties-${tag}`);
  await page.click('.page-pen .p-back'); await settle(page, 500);
  check(await page.evaluate(() => location.hash === '#game'), `${tag} 9: the back button returns to the game`);

  // ---- 8: three waiting penalties: the first one plus "+2" (#121), in the game view and in Alle Strafen; the badge keeps the count --------
  await pen(page, 'home', 30, 2); await pen(page, 'home', 31, 2); await settle(page, 600);
  const three = await rects(page, '.page-game .g-home .g-pen-reserve');
  const queued = () => page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => s.home.queued_penalties.map(p => [p.number, p.remaining])));
  const slotsNow = () => page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => s.home.penalties.map(p => p.number)));
  const slots0 = await slotsNow();
  if (kiosk800) {
    const badge3 = await rects(page, '.page-game .g-home .g-pen-badge');
    check(three.length === 0 && badge3.length === 1 && badge3[0].text === '+3', `${tag} 8: 3 waiting: the 800x480 badge stays a count ("${badge3[0] && badge3[0].text}")`);
  } else {
    check(three.length === 1 && /#9/.test(three[0].text) && /\+2 weitere/.test(three[0].text), `${tag} 8: 3 waiting: the reserve row shows the first plus "+2 weitere" ("${three[0] && three[0].text}")`);
    // ---- 8: the reserve row's taps: the edit dialog of THAT penalty (by pid): number, then release -----------------------
    await page.click('.page-game .g-home .g-pen-reserve'); await settle(page, 400);
    const title = await page.evaluate(() => { const d = document.querySelector('#dialog-root .dialog-pen-edit'); return d ? d.textContent : null; });
    check(!!title && /Zeile 3/.test(title) && /#9/.test(title), `${tag} 8: a tap on the reserve row opens its edit dialog ("${(title || '').slice(0, 40)}")`);
    await page.click('#dialog-root .dialog-pen-edit .pe-acts .btn:nth-child(2)'); await settle(page, 300);   // Nummer ändern
    await page.keyboard.press('Delete'); await page.keyboard.type('44'); await page.keyboard.press('Enter');
    check(await until(async () => JSON.stringify(await queued()) === JSON.stringify([[44, 120], [30, 120], [31, 120]])), `${tag} 8: the number edit reached the waiting penalty (${JSON.stringify(await queued())})`);
    check(await until(async () => /#44/.test((await rects(page, '.page-game .g-home .g-pen-reserve'))[0].text)), `${tag} 8: the reserve row shows the edited number`);
    check(await page.evaluate(() => !!document.querySelector('#dialog-root .dialog-pen-edit')), `${tag} 8: the edit dialog stays open on the edited penalty`);
    await page.click('#dialog-root .dialog-pen-edit .pe-acts .btn-danger'); await settle(page, 300);           // Freigeben
    await page.click('#dialog-root .dialog-actions .btn:last-child'); await settle(page, 500);
    check(await until(async () => JSON.stringify(await queued()) === JSON.stringify([[30, 120], [31, 120]])), `${tag} 8: release on the reserve row deletes that waiting penalty (${JSON.stringify(await queued())})`);
    check(JSON.stringify(await slotsNow()) === JSON.stringify(slots0), `${tag} 8: the running rows are untouched (${await slotsNow()})`);
    for (let i = 0; i < 4 && await page.$('#dialog-root .scrim'); i++) { await page.keyboard.press('Escape'); await settle(page, 150); }
    await pen(page, 'home', 32, 2); await settle(page, 400);
  }
  await page.evaluate(() => { location.hash = '#penalties'; }); await settle(page, 600);
  const card = await page.evaluate(() => {
    const keys = e => [...e.querySelectorAll('button')].map(b => [...b.classList].filter(c => c.startsWith('p-')).join('.')).join(',');
    const slot1 = document.querySelector('.page-pen .p-home .p-slot-row .p-slot'), res = document.querySelector('.page-pen .p-home .p-slot-reserve');
    return res && {text: res.textContent.replace(/\s+/g, ' '), same: keys(slot1) === keys(res), inRow: res.parentElement.classList.contains('p-slot-row')};
  });
  const first = kiosk800 ? '#9' : '#30';
  check(!!card && card.same && card.inRow && card.text.includes(first) && /\+2 weitere/.test(card.text), `${tag} 9: the Alle Strafen reserve is the same card as Slot 1 with the first waiting penalty and "+2 weitere" (${JSON.stringify(card)})`);
  await page.evaluate(() => { const b = [...document.querySelectorAll('.page-pen .p-home .p-slot-reserve .p-adj')].find(x => /\+1:00/.test(x.textContent)); b.scrollIntoView(); });
  await page.click('.page-pen .p-home .p-slot-reserve .p-adj:nth-child(4)'); await settle(page, 400);              // +1:00
  check(await until(async () => (await queued())[0][1] === 180), `${tag} 9: +1:00 on the reserve card makes the waiting penalty 3:00 (${JSON.stringify(await queued())})`);
  check(await until(() => page.evaluate(() => /3:00/.test(document.querySelector('.page-pen .p-home .p-slot-reserve .p-time').textContent))), `${tag} 9: the reserve card shows 3:00`);
  const resCut = await page.evaluate(() => [...document.querySelectorAll('.page-pen .p-slot-reserve .p-time, .page-pen .p-slot-reserve .p-num, .page-game .g-pen-reserve .g-pen-time, .page-game .g-pen-reserve .g-pen-num')].filter(e => e.getClientRects().length && e.textContent).filter(e => e.scrollWidth > e.clientWidth + 1).length);
  check(resCut === 0, `${tag} 8: the reserve texts stay inside their boxes (${resCut} cut)`);
  await page.evaluate(() => { location.hash = '#game'; }); await settle(page, 400);

  // ---- 8: an empty reserve row ------------------------------------------------------------------------------------------------
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin'); await settle(page, 600);
  const free = await rects(page, '.page-game .g-home .g-pen-reserve');
  if (kiosk800) check(free.length === 0 && (await rects(page, '.page-game .g-pen-badge')).length === 0, `${tag} 8: without a waiting penalty there is no badge on the Strafe key`);
  else check(free.length === 1 && free[0].text === '-' && !/wartet/.test(free[0].text), `${tag} 8: without a waiting penalty the reserve row is a free row like row 1 ("${free[0] && free[0].text}")`);

  // ---- 10: the docked scorer pad after a goal: every key stays whole inside the window (and the Strafe key inside its team column) ----
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin'); await goView(page, 'spiel');
  await page.reload(); await page.waitForSelector('#app[data-role]'); await settle(page, 900);
  await page.click('.g-home .g-score-plus'); await page.waitForSelector('.sc-dock', {timeout: 3000}); await settle(page, 400);
  const pad = await page.evaluate(() => {
    const out = [], W = innerWidth, H = innerHeight, col = document.querySelector('.page-game .g-home').getBoundingClientRect();
    for (const b of document.querySelectorAll('.page-game button, .page-game .btn')) {
      if (!b.getClientRects().length || b.closest('[hidden]') || getComputedStyle(b).visibility === 'hidden') continue;
      const r = b.getBoundingClientRect();
      if (r.bottom > H + 0.5 || r.right > W + 0.5 || r.top < -0.5 || r.left < -0.5) out.push(`${(b.textContent || b.className).trim().replace(/\s+/g, ' ').slice(0, 20)} ${Math.round(r.top)}..${Math.round(r.bottom)} in ${W}x${H}`);
    }
    const st = document.querySelector('.page-game .g-home .btn-penalty'), dock = document.querySelector('.sc-dock');
    const sr = st && st.getBoundingClientRect(), dr = dock && dock.getBoundingClientRect();
    return {out, strafeInCol: !!sr && sr.bottom <= col.bottom + 0.5 && sr.top >= col.top - 0.5, strafeUnderPad: !sr || !dr || sr.top >= dr.bottom - 0.5 || sr.bottom <= dr.top + 0.5, padH: dr && Math.round(dr.height)};
  });
  if (!phone) {
    check(pad.out.length === 0, `${tag} 10: with the scorer pad open every key of the game page is whole inside the window (${pad.out.join('; ')}; pad ${pad.padH} px)`);
    check(pad.strafeInCol && pad.strafeUnderPad, `${tag} 10: the Strafe key stays inside its team column and clear of the pad`);
  }
  await shot(page, `pad-${tag}`);
  await keyChecks(page, tag, phone, ['intermission']);
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-gameview-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch();
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}, {w: 844, h: 390}, {w: 740, h: 360}]) await run(browser, base, size);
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
main().catch(e => { console.error(e); process.exit(2); });
