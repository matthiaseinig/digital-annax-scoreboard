// Issue #268: the Verlauf as hockey-online's play-by-play (stadionuhr/web/panel/pbp.js + pbp.css), in a real headless browser
// against `serve --mock` on a private port, at 1280x800, 800x480 and 390x844, dark and light:
//   events of both teams (goal, 2 and 10 min penalty, timeout, goalie change) as square tiles with readable text, coloured as in
//   hockey-online (#279, #283): goals goal-red whatever the team colour, penalties boards-yellow, goalie changes blue-line, timeouts the ok green, no foot stripes;
//   game start, period start / end and game end as bands with their time, in order (AC10); a centre axis, period separators, nothing wider than its container; the row sheet (edit, delete) and the filters still
//   work; the component also fits a 440 px wide container in compact mode (read-only, no row buttons).
//   node tests/pbp_268_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

async function game(page) {
  await post(page, '/api/reset'); await post(page, '/api/practice/stop').catch(() => {});
  await post(page, '/api/team/home', {color: '#c8102e'}); await post(page, '/api/team/guest', {color: '#f2c100'});
  await post(page, '/api/pregame/begin');
  await post(page, '/api/score', {team: 'home', delta: 1});
  await post(page, '/api/score', {team: 'guest', delta: 1});
  await post(page, '/api/penalty/add', {team: 'home', number: 7, minutes: 2, double: true, name: '', misconduct: false});        // kind 2+2
  await post(page, '/api/penalty/add', {team: 'guest', number: 23, minutes: 10, double: false, name: '', misconduct: false});     // kind 10
  await post(page, '/api/penalty/add', {team: 'guest', number: 9, minutes: 2, double: false, name: '', misconduct: true});        // kind 2+10
  await post(page, '/api/timeout', {team: 'guest'}); await post(page, '/api/timeout/cancel');
  await post(page, '/api/goalie', {team: 'home', action: 'empty', elapsed: 10});
  await post(page, '/api/period/end');
}
const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const rgbOf = s => (s.match(/[\d.]+/g) || []).slice(0, 3).map(Number);

async function run(browser, base, size, scheme) {
  const tag = `${size.w}x${size.h} ${scheme}`;
  const wide = size.w >= 1200 && size.h >= 790;   // the Verlauf choice is the wide play-by-play view there
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: scheme, hasTouch: true, isMobile: size.w < 800});
  if (scheme === 'light') await ctx.addInitScript(() => {   // light from the first paint: panel.html says dark, so keep the attribute light
    const set = () => { const r = document.documentElement; if (r && r.getAttribute('data-theme') !== 'light') r.setAttribute('data-theme', 'light'); };
    const mo = new MutationObserver(set); mo.observe(document, {subtree: true, attributes: true, attributeFilter: ['data-theme'], childList: true}); set();
  });
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await game(page);
  await page.reload(); await page.waitForSelector('#app[data-role]');
  const ok = await until(() => page.evaluate(() => document.querySelectorAll('.pbp .pbp-ev').length >= 7));
  check(ok, `${tag}: the Verlauf lists its events as play-by-play rows`);
  const f = await page.evaluate(() => {
    const list = document.querySelector('.pbp'), lr = list.getBoundingClientRect();
    const tiles = [...list.querySelectorAll('.pbp-tile')].map(e => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e); return {w: r.width, h: r.height, bg: cs.backgroundColor, fg: cs.color, side: e.closest('.pbp-ev').classList.contains('pbp-home') ? 'home' : 'guest', cx: r.left + r.width / 2, kind: e.className, after: getComputedStyle(e, '::after').content}; });
    const inView = lr.left >= -0.5 && lr.right <= innerWidth + 0.5;
    const times = [...list.querySelectorAll('.pbp-time')].map(e => { const r = e.getBoundingClientRect(); return r.left + r.width / 2; });
    const bar = getComputedStyle(list, '::before');
    return {inView, tiles, times, mid: lr.left + lr.width / 2, listW: lr.width, over: list.scrollWidth > list.clientWidth + 1, axis: bar.content, axisW: bar.width,
      periods: list.querySelectorAll('.pbp-per').length, docOver: document.documentElement.scrollWidth > innerWidth + 1, ev: list.querySelector('.pbp-ev').tagName,
      filters: document.querySelectorAll('.vl-filter').length};
  });
  check(f.tiles.length >= 7 && f.tiles.every(t => Math.abs(t.w - t.h) < 1 && t.w >= 36), `${tag}: every tile is square and at least 36 px (${f.tiles.map(t => Math.round(t.w) + 'x' + Math.round(t.h)).join(',')})`);
  const homeT = f.tiles.filter(t => t.side === 'home'), guestT = f.tiles.filter(t => t.side === 'guest');
  check(homeT.length >= 3 && guestT.length >= 3 && homeT.every(t => t.cx < f.mid) && guestT.every(t => t.cx > f.mid), `${tag}: home tiles left, guest tiles right of the centre`);
  check(f.times.every(c => Math.abs(c - f.mid) < 2), `${tag}: the time chips sit on the centre axis`);
  check(f.axis === '""' && parseFloat(f.axisW) === 2, `${tag}: the centre line is drawn`);
  const HO = scheme === 'dark' ? {penalty: 'rgb(255, 180, 42)', goalie: 'rgb(91, 149, 255)', timeout: 'rgb(79, 208, 138)'} : {penalty: 'rgb(242, 165, 22)', goalie: 'rgb(29, 91, 214)', timeout: 'rgb(17, 122, 68)'};   // hockey-online index.css: --boards-yellow, --blue-line, --ok
  const of = k => f.tiles.filter(t => t.kind.split(' ').includes('pbp-' + k));
  check(of('goal').length === 2 && of('goal').every(t => t.bg === 'rgb(196, 36, 28)' && t.fg === 'rgb(255, 255, 255)'), `${tag} #283: goal tiles are hockey-online's goal-red with white text whatever the team colour (${of('goal').map(t => t.bg + '/' + t.fg).join(' / ')})`);
  check(['penalty', 'goalie', 'timeout'].every(k => of(k).length >= 1 && of(k).every(t => t.bg === HO[k])), `${tag} AC1: penalty, goalie and timeout tiles have hockey-online's colours whatever the team (${['penalty', 'goalie', 'timeout'].map(k => of(k)[0] && of(k)[0].bg).join(' / ')})`);
  check(f.tiles.every(t => t.after === 'none' || t.after === 'normal'), `${tag} AC1: no tile has a coloured foot stripe`);
  check(f.tiles.every(t => { const L = [lum(rgbOf(t.bg)), lum(rgbOf(t.fg))].sort((a, b) => b - a); return (L[0] + 0.05) / (L[1] + 0.05) >= 4.5; }), `${tag}: tile text has AA contrast on every team colour`);
  check(f.periods >= 1, `${tag}: period separators are drawn (${f.periods})`);
  check(f.inView, `${tag}: the list lies inside the window`);
  check(!f.over && !f.docOver, `${tag}: no horizontal overflow`);
  check(f.filters === 5 || wide, `${tag}: the filters are still there`);
  await shot(page, `after-${tag.replace(' ', '-')}`);

  // what the rows say: kinds (2+2, 10, 2+10), the running score, the misconduct foot, spoken labels inside list items
  const c = await page.evaluate(() => {
    const items = [...document.querySelectorAll('.pbp > .pbp-item')];
    return {
      pen: [...document.querySelectorAll('.pbp .pbp-penalty')].map(e => e.textContent.trim()),
      goals: [...document.querySelectorAll('.pbp .pbp-goal')].map(e => e.textContent.trim()),
      misc: document.querySelectorAll('.pbp .pbp-misc').length,
      itemsOk: items.length >= 7 && items.every(i => i.getAttribute('role') === 'listitem' && !i.matches('button') && i.querySelector('.pbp-ev')),
      labels: [...document.querySelectorAll('.pbp .pbp-ev')].map(e => e.getAttribute('aria-label')),
      roleOnButton: !!document.querySelector('.pbp button[role]'),
    };
  });
  check(['2+2\'', '10\'', '2+10\''].every(k => c.pen.includes(k)), `${tag}: penalty tiles show the engine kinds (${c.pen.join(' ')})`);
  check(c.misc === 0, `${tag} AC1: no misconduct foot (${c.misc})`);
  check(c.goals.length === 2 && c.goals.includes('1:0') && c.goals.includes('1:1'), `${tag}: goal tiles show the running score (${c.goals.join(' ')})`);
  check(c.itemsOk && !c.roleOnButton, `${tag}: list items wrap the rows, the buttons keep their own role`);
  check(c.labels.every(l => /^(Heim|Gast|Home|Guest)[^:]*: (Tor|Strafe|Auszeit|Torh)/.test(l)) && c.labels.some(l => /Strafe 2\+2/.test(l)), `${tag}: spoken labels name the kind (${c.labels[0]})`);
  // an edit of assists alone repaints an open list
  const gid = await page.evaluate(() => fetch('/api/history').then(r => r.json()).then(d => d.rows.find(x => x.kind === 'goal' && x.source === 'local').id));
  await post(page, '/api/goal/scorer', {goal_id: gid, scorer: 19, assists: [7, 8]});
  check(await until(() => page.evaluate(() => [...document.querySelectorAll('.pbp .pbp-ev')].some(e => /#7/.test(e.getAttribute('aria-label')) && /#8/.test(e.getAttribute('aria-label'))))), `${tag} #282: an assists-only edit repaints the goal tile (its spoken label names #7 and #8, at every width)`);

  if (scheme === 'dark' && !wide) {   // the wide view has no filters, order key or row sheet in this form: edit_279_check.mjs covers its edit and delete
    // filter: Tore keeps goals (and the separators)
    await page.click('.vl-filter:nth-child(2)');
    check(await until(() => page.evaluate(() => document.querySelectorAll('.pbp .pbp-ev').length === 2)), `${tag}: filter "Tore" shows the two goals`);
    await page.click('.vl-filter:nth-child(1)');
    // order: oldest first reverses the rows and jumps to the newest event, which is now at the bottom
    const labels = () => page.evaluate(() => [...document.querySelectorAll('.pbp .pbp-ev')].map(e => e.getAttribute('aria-label') + '|' + e.className));
    const l1 = await labels(); await page.click('.vl-order'); await page.waitForTimeout(200);
    const l2 = await labels();
    check(l1.length === l2.length && l1.length > 1 && JSON.stringify(l1.slice().reverse()) === JSON.stringify(l2), `${tag}: the order button reverses the rows`);
    check(await page.evaluate(() => { const e = document.querySelector('.pbp'); return e.scrollHeight <= e.clientHeight + 1 || e.scrollHeight - e.scrollTop - e.clientHeight <= 8; }), `${tag}: after the order change the newest event (bottom) is in view`);
    await page.click('.vl-order'); await page.waitForTimeout(200);
    check(JSON.stringify(await labels()) === JSON.stringify(l1), `${tag}: a second press restores the order`);
    // interactions: a local row opens its sheet, delete removes it
    const before = await page.evaluate(() => document.querySelectorAll('.pbp .pbp-ev').length);
    await page.click('.pbp button.pbp-ev.pbp-home'); 
    check(await until(() => page.evaluate(() => !!document.querySelector('.vl-sheet'))), `${tag}: a row opens its edit sheet`);
    await page.click('.vl-sheet .btn-danger');
    await page.waitForSelector('#dialog-root .btn-danger:not(.vl-sheet .btn-danger), .dialog .btn-danger >> nth=-1', {timeout: 2000}).catch(() => {});
    const confirm = page.locator('.dialog:not(.vl-sheet) .btn-danger, .confirm .btn-danger').last();
    if (await confirm.count()) await confirm.click();
    check(await until(() => page.evaluate(n => document.querySelectorAll('.pbp .pbp-ev').length === n - 1, before), 4000), `${tag}: deleting a row removes it (${before} -> ?)`);
  }
  if (scheme === 'dark') {
    // a deleted goal row: the list's running score differs from the board's, the hint says so
    const hintSel = wide ? '.g-pbp .vl-hint' : '.page-verlauf .vl-hint';   // the wide view and the sub view each have their own
    check(await page.evaluate(q => document.querySelector(q).hidden, hintSel), `${tag}: no score hint while board and list agree`);
    const gid2 = await page.evaluate(() => fetch('/api/history').then(r => r.json()).then(d => d.rows.find(x => x.kind === 'goal' && x.source === 'local').id));
    await post(page, `/api/history/${gid2}/delete`);
    check(await until(() => page.evaluate(([q, w]) => { const e = document.querySelector(q); return !e.hidden && (w ? /Tafel zeigt 1:1, Verlauf ergibt \d:\d/ : /Tafel zeigt 1:1, Verlauf ergibt 0:1/).test(e.textContent); }, [hintSel, wide]), 5000), `${tag}: a deleted goal row shows the hint "Tafel zeigt ..., Verlauf ergibt ..."`);
  }
  check(errors.length === 0, `${tag}: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

// the component in a 440 px wide container, compact mode, as it will sit in the Spiel page centre column
async function compact(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, colorScheme: 'dark'});
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  const r = await page.evaluate(async () => {
    const mod = await import(new URL('./pbp.js', [...document.scripts].find(s => /panel\/.*app\.js/.test(s.src)).src).href);
    const host = document.createElement('div');
    host.style.cssText = 'position:fixed;left:20px;top:20px;width:440px;height:360px;display:flex;flex-direction:column';
    document.body.append(host);
    const p = mod.pbpList({compact: true, newestFirst: false, onRow: () => {}});
    host.append(p.el);
    const kinds = ['goal', 'penalty', 'timeout', 'goalie'];
    const rows = Array.from({length: 30}, (_, i) => ({id: 'r' + i, kind: kinds[i % 4], type: 'x', side: i % 2 ? 'guest' : 'home', period: i > 26 ? 'OT' : 1, clock: '10:' + String(i).padStart(2, '0'), gs: i, n: i + 1, name: 'Mustermann', minutes: i % 8 === 1 ? 10 : 2,
      pen_kind: i % 8 === 1 ? '10' : '2+2', reason: 'Haken', offence: 'Beinstellen', action: 'empty', score: `${i}:0`, source: i % 5 ? 'local' : 'ho', assists: [{n: 4, name: 'Beispiel'}], status: 'local'}));
    p.set(rows, {home: {color: '#0b2a5b', short: 'A'}, guest: {color: '#eef4f9', short: 'B'}});
    const el = p.el, near = el.scrollHeight - el.scrollTop - el.clientHeight <= 8;
    const chips = [...el.querySelectorAll('.pbp-time small')].map(e => e.textContent);       // compact has none: check the full mode below
    // filled while hidden, shown later: the newest event is in view; a new row is followed
    const host2 = document.createElement('div');
    host2.style.cssText = 'position:fixed;left:500px;top:20px;width:440px;height:300px;display:none;flex-direction:column';
    document.body.append(host2);
    const q = mod.pbpList({compact: false, newestFirst: false});
    host2.append(q.el);
    q.set(rows, {home: {color: '#0b2a5b'}, guest: {color: '#eef4f9'}});
    host2.style.display = 'flex';
    await new Promise(res => setTimeout(res, 300));
    const shownNewest = q.el.scrollHeight - q.el.scrollTop - q.el.clientHeight <= 8 && q.el.scrollHeight > q.el.clientHeight;
    q.set([...rows, {...rows[0], id: 'new', clock: '11:11'}], {home: {color: '#0b2a5b'}, guest: {color: '#eef4f9'}});
    const follows = q.el.scrollHeight - q.el.scrollTop - q.el.clientHeight <= 8 && /11:11/.test(q.el.lastElementChild.textContent);
    const periodChips = [...q.el.querySelectorAll('.pbp-time small')].map(e => e.textContent), labels = [...q.el.querySelectorAll('.pbp-ev')].map(e => e.getAttribute('aria-label'));
    const penCut = [...q.el.querySelectorAll('.pbp-penalty span')].filter(e => e.scrollWidth > e.parentElement.clientWidth).length;
    const sub = q.el.querySelector('.pbp-penalty')?.closest('.pbp-ev').querySelector('.pbp-sub')?.textContent;
    return {shownNewest, follows, periodChips, labels, penCut, sub, chips, near, over: el.scrollWidth > el.clientWidth + 1, buttons: el.querySelectorAll('button').length, subs: el.querySelectorAll('.pbp-sub').length, tile: el.querySelector('.pbp-tile').getBoundingClientRect().width, scrolls: el.scrollHeight > el.clientHeight};
  });
  check(r.near && r.scrolls, `compact 440: the newest event (bottom) is in view after the first fill`);
  check(r.shownNewest && r.follows, `full mode: filled while hidden, it shows the newest event once visible and follows a new row (${r.shownNewest}/${r.follows})`);
  check(r.periodChips.includes('P1') && r.periodChips.includes('OT') && !r.periodChips.some(c => /POT|PSO/.test(c)), `period chips: P1 and OT (${[...new Set(r.periodChips)].join(' ')})`);
  check(r.labels.some(l => /Verl|Overtime/.test(l)), 'the spoken label says Verlängerung for OT');
  check(r.penCut === 0 && /Beinstellen/.test(r.sub || ''), `penalty tile text fits (${r.penCut} cut) and the offence is shown ("${r.sub}")`);
  check(!r.over, 'compact 440: nothing wider than the container');
  check(r.buttons === 0 && r.subs === 0, `compact 440: read-only (no row buttons: ${r.buttons}) and main lines only (${r.subs} sub lines)`);
  check(r.tile === 40, `compact 440: tiles shrink to 40 px in a narrow container (${r.tile})`);
  await shot(page, 'compact-440');
  await ctx.close();
}

// AC10 (#279): game start, period start and end and game end as hockey-online's real-time rows: bands with the clock badge, the label and the time, in order
async function marks(browser, base, size) {
  const tag = `${size.w}x${size.h} marks`;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/practice/stop').catch(() => {});
  await post(page, '/api/pregame/begin'); await post(page, '/api/clock/start'); await post(page, '/api/clock/stop');
  await post(page, '/api/score', {team: 'home', delta: 1});
  await post(page, '/api/period/end'); await post(page, '/api/period/next'); await post(page, '/api/clock/start'); await post(page, '/api/clock/stop');
  await post(page, '/api/period/end');
  await page.reload(); await page.waitForSelector('#app[data-role]');
  // finished game: the Verlauf choice shows the sub view (also at wide sizes, where postgame has no wide layout): read the rows the list component paints
  const rows = await until(() => page.evaluate(() => !!document.querySelector('.pbp .pbp-per')), 4000);
  check(rows, `${tag}: the marks are in the list`);
  const got = await page.evaluate(async () => {
    const mod = await import(new URL('./pbp.js', [...document.scripts].find(s => /panel\/.*app\.js/.test(s.src)).src).href);
    const d = await fetch('/api/history').then(r => r.json());
    const host = document.createElement('div'); host.style.cssText = 'position:fixed;left:0;top:0;width:520px;height:700px;display:flex;flex-direction:column;background:var(--surface)';
    document.body.append(host);
    const p = mod.pbpList({newestFirst: false}); host.append(p.el); p.set(d.rows, {home: {color: '#c8102e'}, guest: {color: '#f2c100'}});
    return [...p.el.querySelectorAll('.pbp-per')].map(e => ({label: e.querySelector('.pbp-per-label').textContent, time: e.querySelector('.pbp-per-clock').textContent, badge: !!e.querySelector('.pbp-per-badge svg'), bg: getComputedStyle(e).backgroundColor, w: e.getBoundingClientRect().width, listW: p.el.getBoundingClientRect().width}));
  });
  check(JSON.stringify(got.map(x => x.label)) === JSON.stringify(['Spielbeginn', 'Start 1. Drittel', 'Ende 1. Drittel', 'Start 2. Drittel', 'Ende 2. Drittel']), `${tag} AC10: game start, period starts and ends in game order (${got.map(x => x.label).join(' | ')})`);
  check(got.every(x => /^(P\d )?\d\d:\d\d$/.test(x.time) && x.badge), `${tag} AC10: each mark has the clock badge and its time or, on the mock's unsynchronised clock, period and game clock (${got.map(x => x.time).join(' ')})`);
  check(got.every(x => x.w >= x.listW - 20 && x.bg !== 'rgba(0, 0, 0, 0)'), `${tag} AC10: the marks are solid bands across the list`);
  // #281: without a synchronised clock (no tod) a mark shows the period chip and the game clock, never a bare 00:00 that reads like midnight
  const nowall = await page.evaluate(async () => {
    const mod = await import(new URL('./pbp.js', [...document.scripts].find(s => /panel\/.*app\.js/.test(s.src)).src).href);
    const host = document.createElement('div'); host.style.cssText = 'position:fixed;left:0;top:0;width:520px;height:300px;display:flex;flex-direction:column';
    document.body.append(host);
    const p = mod.pbpList({newestFirst: false}); host.append(p.el);
    const mark = (id, type, period, clock, tod) => ({id, source: 'local', kind: type === 'game.end' ? 'end' : 'period', type, period, clock, tod, gs: 0, elapsed: 0});
    p.set([mark('a', 'game.start', 1, '00:00', null), mark('b', 'period.end', 2, '20:00', null), mark('c', 'period.start', 1, '00:00', '18:30')], {home: {}, guest: {}});
    const out = [...p.el.querySelectorAll('.pbp-per-clock')].map(e => ({t: e.textContent, fits: e.scrollWidth <= e.clientWidth + 1}));
    host.remove(); p.destroy();
    return out;
  });
  check(JSON.stringify(nowall.map(x => x.t)) === JSON.stringify(['P1 00:00', 'P2 20:00', '18:30']) && nowall.every(x => x.fits), `${tag} #281: a mark without a time of day shows period and game clock, with one it shows the time (${nowall.map(x => x.t).join(' | ')})`);
  await post(page, '/api/game/end');
  const end = await page.evaluate(async () => { const d = await fetch('/api/history').then(r => r.json()); return d.rows.map(r => r.type || r.kind); });
  check(end[0] === 'game.start' && end.at(-1) === 'game.end', `${tag} AC10: the journal rows run from the game start to the game end (${end.join(' ')})`);
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(800);
  const endLabel = await until(() => page.evaluate(() => [...document.querySelectorAll('.pbp-per .pbp-per-label')].some(e => e.textContent === 'Spielende')), 4000);
  check(endLabel, `${tag} AC10: "Spielende" is in the list`);
  await shot(page, `marks-${size.w}x${size.h}`);
  await ctx.close();
}

// #273 / #282: the score hint of the Verlauf, and the board's minus key after a goal row was deleted
async function hint273(browser, base, size) {
  const wide = size.w >= 1200 && size.h >= 790;
  const tag = `${size.w}x${size.h} hint`;
  const hintSel = wide ? '.g-pbp .vl-hint' : '.page-verlauf .vl-hint';
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  const goals = () => page.evaluate(() => fetch('/api/history').then(r => r.json()).then(d => d.rows.filter(x => x.source === 'local' && x.kind === 'goal')));
  // #273 item 1: board 2:0 and an empty list (the component's seam; the mock always writes goal rows): the hint says so; board 0:0 and no goals: no hint
  const empty = await page.evaluate(async () => {
    const mod = await import(new URL('./verlauf.js', [...document.scripts].find(s => /panel\/.*app\.js/.test(s.src)).src).href);
    const n = mod.listNotes(), st = (a, b) => ({home: {score: a}, guest: {score: b}, journal: {epoch: 1, seq: 1}});
    n.update(st(2, 0), [], mod.journalKey(st(2, 0)));
    const shown = {hidden: n.els[1].hidden, text: n.els[1].textContent};
    n.update(st(0, 0), [], mod.journalKey(st(0, 0)));
    return {shown, hiddenAtZero: n.els[1].hidden};
  });
  check(!empty.shown.hidden && /Tafel zeigt 2:0, Verlauf ergibt 0:0/.test(empty.shown.text) && empty.hiddenAtZero, `${tag} #273: a board that is not 0:0 with an empty list shows the hint, 0:0 hides it (${empty.shown.text})`);
  await post(page, '/api/reset'); await post(page, '/api/practice/stop').catch(() => {});
  await page.reload(); await page.waitForSelector('#app[data-role]');
  // item 3: the hint is a status region
  check(await page.evaluate(q => document.querySelector(q).getAttribute('role') === 'status', hintSel), `${tag} #273: the hint has role=status`);
  // item 2: a goal from another device: the hint never flashes a score computed with the old rows
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin'); await post(page, '/api/clock/start'); await post(page, '/api/clock/stop');
  await post(page, '/api/score', {team: 'home', delta: 1});
  await page.reload(); await page.waitForSelector('#app[data-role]');
  check(await until(async () => (await goals()).length === 1 && await page.evaluate(q => document.querySelector(q).hidden, hintSel)), `${tag} #273: board and list agree before the goal`);
  await page.evaluate(q => { window.__hints = []; new MutationObserver(() => { const e = document.querySelector(q); if (!e.hidden) window.__hints.push(e.textContent); }).observe(document.querySelector(q), {attributes: true, childList: true, characterData: true, subtree: true}); }, hintSel);
  await post(page, '/api/score', {team: 'home', delta: 1});   // the other device
  await page.waitForTimeout(1200);
  const seen = await page.evaluate(() => window.__hints);
  check(seen.length === 0 && await page.evaluate(q => document.querySelector(q).hidden, hintSel), `${tag} #273: no hint flashes after a goal from another device (${seen.join(' / ')})`);
  // #282: delete the 2:0 tile, then the board's minus key: the 1:0 goal stays in the list
  const second = (await goals()).find(x => x.score === '2:0');
  await post(page, `/api/history/${second.id}/delete`);
  await post(page, '/api/score', {team: 'home', delta: -1});
  check(await until(async () => (await goals()).map(x => x.score).join() === '1:0'), `${tag} #282: after deleting the 2:0 goal the minus key leaves the 1:0 goal in the list (${(await goals()).map(x => x.score).join()})`);
  check(await until(() => page.evaluate(q => document.querySelector(q).hidden && [...document.querySelectorAll('.pbp .pbp-goal')].some(e => e.textContent.trim() === '1:0'), hintSel)), `${tag} #282: the 1:0 tile is on screen and the hint is hidden (board 1:0)`);
  check(errors.length === 0, `${tag}: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-pbp268-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) for (const scheme of ['dark', 'light']) await run(browser, base, size, scheme);
    await compact(browser, base);
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) await hint273(browser, base, size);
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) await marks(browser, base, size);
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
