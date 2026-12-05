// The owner gaps of issue #168 in a real browser against `serve --mock` on a private port:
//   1 play is green and pause red (the panel's --ok and --goal-red) on Musik, the music modes, Eismeister, the trainer phone and
//     the pregame, in both themes;  4 every round transport play key is as wide as it is high, at every size;
//   2 the hall light button of the Licht page is whole inside the window at 1280x800 and 800x480 (no scrolling);
//   3 the hall light icon is an LED strip at the top with light below it, centred in its top bar button, and the strip lights up;
//   5 the Eismeister page has a back button to Start;  6 the "Eismeister-Seite öffnen?" banner is not on that page;
//   7 the Anzeige page shows no strength chip in the break;  8 no dead "hockey-online verbinden" button in Admin > System;
//   9 Admin > System shows the kiosk and splash setup notice with the exact command (the health answer is stubbed).
//
//   node tests/owner_gaps_168_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
// The python of the server: $PYTHON, else "python". The sound state is injected after the first snapshot (the mock has no player).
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
const post = (base, p, body = {}) => fetch(base + p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});

const SOUND = {
  playing: {available: true, locked: false, music: {playing: true, paused: false, held: false, user_paused: false, tile_id: 't', name: 'x', pos_ms: 4000, dur_ms: 60000},
    player: {source: 'playlist', playlist_id: 'p', volume: null, tile_id: 't', title: 'x', playing: true, paused: false}},
  idle: {available: true, locked: false, music: {playing: false, paused: false, held: false, user_paused: false, tile_id: null, name: null, pos_ms: null, dur_ms: null},
    player: {source: null, playlist_id: null, volume: null, tile_id: null, title: null, playing: false, paused: false}},
};
const setState = (page, patch) => page.evaluate(async x => {
  const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  c.setState({...c.state, ...x, sound: {...c.state.sound, ...(x.sound || {})}});
}, patch);

/** A page that keeps the first state snapshot only, so injected states are not overwritten by the server's pushes. */
async function open(browser, base, {w, h, scheme = 'dark', hash = '', operatorPhone = false}) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, colorScheme: scheme, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.routeWebSocket(/\/ws$/, ws => { const s = ws.connectToServer(); let first = true; s.onMessage(m => { if (first) { first = false; ws.send(m); } }); });
  await page.goto(base + '/panel' + hash);
  await page.waitForSelector('#tabbar', {state: 'attached'});
  await page.evaluate(th => document.documentElement.setAttribute('data-theme', th), scheme);
  await page.waitForTimeout(500);
  return {ctx, page};
}

const colors = page => page.evaluate(() => {
  const probe = v => { const e = document.createElement('i'); e.style.color = `var(${v})`; document.body.append(e); const c = getComputedStyle(e).color; e.remove(); return c; };
  return {ok: probe('--ok'), on_ok: probe('--on-ok'), red: probe('--goal-red'), on_red: probe('--on-goal-red')};
});
const playKeys = page => page.evaluate(() => [...document.querySelectorAll('.tp-play, .pg-play, .tb-play')].filter(e => e.offsetParent).map(e => {
  const c = getComputedStyle(e), r = e.getBoundingClientRect();
  return {cls: e.className.split(' ').filter(x => /play|pause/.test(x)).join('.'), bg: c.backgroundColor, fg: c.color, pause: e.classList.contains('is-pause'), disabled: e.disabled, w: r.width, h: r.height};
}));

async function colourRules(browser, base) {
  const pages = [['Musik', '#sound', 1280, 800], ['Musik 800', '#sound', 800, 480], ['Eisdisco', '#disco', 1280, 800], ['Eismeister phone', '#eismeister', 390, 844], ['Pregame', '#game', 1280, 800]];
  for (const scheme of ['light', 'dark']) for (const [name, hash, w, h] of pages) for (const mode of ['idle', 'playing']) {
    await post(base, '/api/disco', {active: false}); await post(base, '/api/reset');
    if (name === 'Eisdisco') await post(base, '/api/disco', {active: true, kind: 'disco'});
    const {ctx, page} = await open(browser, base, {w, h, scheme, hash});
    await setState(page, {sound: SOUND[mode]});
    await page.waitForTimeout(300);
    const tok = await colors(page), keys = await playKeys(page);
    check(keys.length > 0, `${scheme} ${name} ${mode}: a play key is on the page`);
    for (const k of keys) {
      if (k.disabled) continue;
      const want = k.pause ? [tok.red, tok.on_red] : [tok.ok, tok.on_ok];
      check(k.bg === want[0] && k.fg === want[1], `${scheme} ${name} ${mode}: ${k.cls} is ${k.pause ? 'red' : 'green'} with its on-colour (${k.bg} on ${k.fg})`);
      check(k.pause === (mode === 'playing'), `${scheme} ${name} ${mode}: ${k.cls} shows ${mode === 'playing' ? 'pause' : 'play'}`);
    }
    await ctx.close();
  }
  await post(base, '/api/disco', {active: false});
}

async function roundKeys(browser, base) {
  const routes = ['/panel#sound', '/panel#eismeister', '/panel#disco', '/panel#free', '/panel#figure', '/panel#training', '/trainer'];
  const sizes = [[1280, 800], [1024, 600], [960, 540], [800, 480], [901, 600], [600, 900], [599, 900], [414, 896], [390, 844], [360, 740], [844, 390], [667, 375], [740, 360]];
  await post(base, '/api/disco', {active: false}); await post(base, '/api/reset');
  const ctx = await browser.newContext({hasTouch: true});
  let seen = 0;
  const kind = {'#disco': 'disco', '#free': 'free', '#figure': 'figure', '#training': 'training'};
  for (const r of routes) for (const [w, h] of sizes) {
    const k = kind[r.slice(r.indexOf('#'))];
    await post(base, '/api/disco', k ? {active: true, kind: k} : {active: false});
    const page = await ctx.newPage();
    await page.setViewportSize({width: w, height: h});
    await page.goto(base + r); await page.waitForTimeout(500);
    const oval = (await playKeys(page)).filter(k => k.cls.includes('tp-play') && k.w > 0).map(k => { seen++; return k; }).filter(k => Math.abs(k.w - k.h) > 0.6);
    check(!oval.length, `round transport play key at ${r} ${w}x${h}${oval.length ? ' (' + oval.map(k => `${k.w}x${k.h}`) + ')' : ''}`);
    await page.close();
  }
  check(seen >= 80, `${seen} play keys measured`);
  await post(base, '/api/disco', {active: false});
  await ctx.close();
}

async function licht(browser, base) {
  for (const [w, h] of [[1280, 800], [800, 480]]) {
    const {ctx, page} = await open(browser, base, {w, h, hash: '#light'});
    await page.waitForSelector('.light-hallcard .hall-btn', {state: 'visible'});
    const r = await page.evaluate(() => { const b = document.querySelector('.light-hallcard .hall-btn').getBoundingClientRect(); return {t: b.top, b: b.bottom, h: b.height, l: b.left, r: b.right, vh: innerHeight, vw: innerWidth, sy: document.querySelector('.page-light').scrollTop}; });
    check(r.t >= 78 && r.b <= r.vh && r.l >= 0 && r.r <= r.vw && r.sy === 0 && r.h >= 70, `Licht ${w}x${h}: the hall light button is whole in the first screen (${Math.round(r.t)}..${Math.round(r.b)} of ${r.vh}, ${Math.round(r.h)} px high)`);
    await ctx.close();
  }
}

async function hallIcon(browser, base) {
  for (const [w, h] of [[1280, 800], [800, 480]]) for (const state of ['off', 'on']) {
    const {ctx, page} = await open(browser, base, {w, h, hash: '#light'});
    // the Licht page feeds the top bar's hall light button from its status read (no Shelly in the mock: stub the Shelly part)
    await page.route('**/api/light/status', async r => r.fulfill({json: {...(await (await r.fetch()).json()), shelly: {configured: true, state, live: false}}}));
    await page.reload(); await page.waitForSelector('#tabbar .hall-btn:not([disabled])'); await page.waitForTimeout(400);
    const g = await page.evaluate(() => {
      const btn = document.querySelector('#tabbar .hall-btn'), svg = btn.querySelector('svg'), strip = svg.querySelector('.hall-strip');
      const b = btn.getBoundingClientRect(), s = svg.getBoundingClientRect(), t = strip.getBoundingClientRect(), p = svg.querySelector('path').getBoundingClientRect();
      return {dx: (s.left + s.width / 2) - (b.left + b.width / 2), dy: (s.top + s.height / 2) - (b.top + b.height / 2), stripTop: t.top - s.top, stripBottom: t.bottom - s.top, raysTop: p.top - s.top, raysBottom: p.bottom - s.top, size: s.width,
        on: btn.classList.contains('is-on'), fill: getComputedStyle(strip).fill, after: getComputedStyle(btn, '::after').content};
    });
    check(Math.abs(g.dx) <= 1 && Math.abs(g.dy) <= 1, `hall icon ${state} ${w}x${h}: centred in the button (${g.dx.toFixed(1)}, ${g.dy.toFixed(1)})`);
    check(g.stripBottom < g.size * 0.5 && g.raysTop >= g.stripBottom && g.raysBottom > g.stripBottom + 8 && g.size >= 28, `hall icon ${state} ${w}x${h}: the LED strip at the top, the light shining down below it (${g.size} px)`);
    check(g.on === (state === 'on') && (state === 'on' ? g.fill === 'rgb(255, 251, 230)' : g.fill !== 'rgb(255, 251, 230)') && (g.after === 'none' || g.after === 'normal'), `hall icon ${state} ${w}x${h}: strip ${state === 'on' ? 'lit' : 'dim'}, no second strip under the lamp`);
    if (SHOTS) await page.locator('#tabbar .hall-btn').screenshot({path: path.join(SHOTS, `hall-icon-${state}-${w}x${h}.png`)});
    await ctx.close();
  }
}

async function eismeister(browser, base) {
  await post(base, '/api/reset');
  const {ctx, page} = await open(browser, base, {w: 390, h: 844, hash: '#start'});
  check(!(await page.locator('.update-banner').isHidden()) && /Eismeister/.test(await page.locator('.update-banner').innerText()), 'phone, Start: the Eismeister banner is offered');
  await page.evaluate(() => { location.hash = '#eismeister'; });
  await page.waitForSelector('.page-eis');
  check(await page.locator('.update-banner').isHidden(), 'phone, Eismeister page: the banner is not shown');
  check((await page.locator('#app').getAttribute('data-banner')) === 'false', 'phone, Eismeister page: no banner row in the layout');
  const back = page.locator('.page-eis .page-head .eis-back');
  check(await back.count() === 1 && await back.isVisible(), 'Eismeister page: a back button in the page head');
  const bb = await back.boundingBox();
  check(bb && bb.width >= 55 && bb.height >= 55, `Eismeister page: the back button is a touch target (${bb && Math.round(bb.width)}x${bb && Math.round(bb.height)})`);
  await back.click();
  await page.waitForFunction(() => location.hash === '#start');
  check(true, 'Eismeister page: back goes to Start');
  await page.evaluate(() => { location.hash = '#game'; }); await page.evaluate(() => { location.hash = '#eismeister'; });
  check(await page.locator('.update-banner').isHidden(), 'phone, Eismeister page again: still no banner');
  await ctx.close();
  for (const [w, h] of [[1280, 800], [800, 480]]) {
    const o = await open(browser, base, {w, h, hash: '#eismeister'});
    await o.page.waitForSelector('.page-eis .eis-back', {state: 'visible'});
    const r = await o.page.evaluate(() => { const b = document.querySelector('.eis-back').getBoundingClientRect(); return [b.top, b.bottom, innerHeight]; });
    check(r[0] >= 78 && r[1] <= r[2], `Eismeister ${w}x${h}: the back button is in the window`);
    if (SHOTS) await o.page.screenshot({path: path.join(SHOTS, `eismeister-${w}x${h}.png`)});
    await o.ctx.close();
  }
}

async function board(browser, base) {
  await post(base, '/api/reset');
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800, hash: '#board'});
  await page.waitForSelector('.board-view');
  const pp = () => page.evaluate(() => { const e = document.querySelector('.bv-pp'); return !!e && !e.hidden; });
  await setState(page, {phase: 'game', powerplay: {home_skaters: 5, guest_skaters: 5, advantage: null}});
  check(await pp(), 'Anzeige in play: the strength chip shows');
  await setState(page, {phase: 'intermission', timeout: {active: false}, intermission: {active: true, display: '15:00'}});
  check(!(await pp()), 'Anzeige in the break: no strength chip');
  check(/Pause/.test(await page.locator('.bv-phase').innerText()), 'Anzeige in the break: the label says Pause');
  await setState(page, {phase: 'game'});
  check(await pp(), 'Anzeige after the break: the chip is back');
  await ctx.close();
}

async function admin(browser, base) {
  const {ctx, page} = await open(browser, base, {w: 1280, h: 800, hash: '#start'});
  await page.evaluate(() => fetch('/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})}));
  const items = [{name: 'kiosk', installed: 0, required: 2, outdated: true, command: 'cd /home/pi/StadionUhr && ./deploy/kiosk.sh'},
    {name: 'splash', installed: 1, required: 1, outdated: false, command: 'cd /home/pi/StadionUhr && sudo ./deploy/splash.sh'}];
  await page.route('**/api/system/health', async r => r.fulfill({json: {...(await (await r.fetch()).json()), setup: {outdated: true, items}}}));
  await page.evaluate(() => { location.hash = '#admin/system'; });
  await page.waitForSelector('.health-card');
  check(!/Phase 2|hockey-online verbinden|Link hockey-online/.test(await page.locator('#view').innerText()), 'Admin > System: no dead hockey-online button');
  await page.waitForSelector('.health-setup code');
  const cmds = await page.locator('.health-setup code').allInnerTexts();
  check(cmds.length === 1 && cmds[0] === items[0].command, `Admin > System: one notice, with the exact command (${cmds.join(' | ')})`);
  check(/Kiosk/.test(await page.locator('.health-setup span').first().innerText()), 'Admin > System: the notice names the part');
  if (SHOTS) await page.locator('.health-card').screenshot({path: path.join(SHOTS, 'admin-system-setup-notice.png')});
  await page.unroute('**/api/system/health');
  await page.route('**/api/system/health', async r => r.fulfill({json: {...(await (await r.fetch()).json()), setup: {outdated: false, items: []}}}));
  await page.evaluate(() => { location.hash = '#admin'; }); await page.evaluate(() => { location.hash = '#admin/system'; });
  await page.waitForSelector('.health-card'); await page.waitForTimeout(600);
  check(await page.locator('.health-setup').count() === 0, 'Admin > System: no notice when the setup is current');
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-gaps168-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/session')).ok) break; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 100)); }
  }
  if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
  const browser = await chromium.launch();
  try {
    await colourRules(browser, base);
    await roundKeys(browser, base);
    await licht(browser, base);
    await hallIcon(browser, base);
    await eismeister(browser, base);
    await board(browser, base);
    await admin(browser, base);
  } finally {
    await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failed` : 'all passed');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(1); });
