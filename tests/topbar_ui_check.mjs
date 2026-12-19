// Top bar of the panel (issue #105) in a real browser against `serve --mock` on a private port: the page entries are flat tabs (no
// corners, no box, the active one underlined, Home as wide as the others); the horn inverts its colours while held (mouse, touch,
// and when the press ends outside the button) and is back on release; switching the hall light OFF asks first (danger dialog),
// switching it on does not; the play/pause button (icon only) toggles through the music API; the shutdown button sits right of the
// clock; the buttons keep air above and below, the tabs are equally wide with every chip and the hall light icon is centred (#163). Nothing is powered off and no sound is played: the calls are answered by the test.
// (The node-only harness for the controls' mounting is tests/topbar_check.mjs.)
//
//   node tests/topbar_ui_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const SHOTS = opt('--shots');   // a folder: also save screenshots of the bar
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

// The test is the only writer of the state: run() lets the live websocket deliver its first message and then drops the rest, and
// answers the hall poll with an abort, so nothing overwrites a patch.
const setState = (page, patch) => page.evaluate(async patch => {
  const core = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  core.setState({...core.state, ...patch});
}, patch);
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const rect = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }, sel);
const bg = (page, sel) => page.evaluate(s => getComputedStyle(document.querySelector(s)).backgroundColor, sel);
const center = r => ({x: r.l + r.w / 2, y: r.t + r.h / 2});

const AIR = 8;      // px between a button of the bar and the bar's upper and lower edge (#163)

/** Where the hall light icon (the LED strip at the top and the light shining down, #168) really is in its button, from the pixels: the distance of its centre from the
 * button's centre (x, y), in CSS px. Only the colours are changed for the shot (black on white), the geometry is the panel's. */
async function hallInk(page) {
  const style = await page.addStyleTag({content: `#tabbar .hall-btn, #tabbar .hall-btn.is-on { background: #fff !important; border-color: #fff !important; box-shadow: none !important; transition: none !important; }
    #tabbar .hall-btn .icon { color: #000 !important; opacity: 1 !important; filter: none !important; }
    #tabbar .hall-btn .hall-strip { fill: #000 !important; stroke: #000 !important; filter: none !important; }`});
  const r = await rect(page, '#tabbar .hall-btn');
  const at = {x: Math.floor(r.l), y: Math.floor(r.t)};       // a clip is cut at whole pixels: the button's own offset in it is taken out below
  const png = (await page.screenshot({clip: {...at, width: Math.ceil(r.w) + 1, height: Math.ceil(r.h) + 1}, scale: 'device'})).toString('base64');
  await style.evaluate(e => e.remove());
  return page.evaluate(async ({png, w, h, ox, oy}) => {
    const img = new Image();
    img.src = 'data:image/png;base64,' + png;
    await img.decode();
    const c = document.createElement('canvas');
    c.width = img.width; c.height = img.height;
    const g = c.getContext('2d');
    g.drawImage(img, 0, 0);
    const d = g.getImageData(0, 0, c.width, c.height).data, k = devicePixelRatio, edge = Math.ceil(4 * k);
    let x0 = Infinity, x1 = -1, y0 = Infinity, y1 = -1;
    for (let y = edge; y < (oy + h) * k - edge; y++) for (let x = edge; x < (ox + w) * k - edge; x++) {
      if (d[(y * c.width + x) * 4] < 128) { x0 = Math.min(x0, x); x1 = Math.max(x1, x + 1); y0 = Math.min(y0, y); y1 = Math.max(y1, y + 1); }
    }
    const px = v => Math.round(v * 100) / 100, l = x0 / k - ox, rt = x1 / k - ox, t = y0 / k - oy, b = y1 / k - oy;
    return {dx: px((l + rt) / 2 - w / 2), dy: px((t + b) / 2 - h / 2), top: px(t), bottom: px(h - b), left: px(l), right: px(w - rt)};
  }, {png, w: r.w, h: r.h, ox: r.l - at.x, oy: r.t - at.y});
}

/** Waits for the bar to be settled, not for a fixed time: the wanted chips and hall light state are on screen (a check below reports it if they never are), then
 * the bar's layout (app classes, every bar child's box, tab labels, chip text) stays the same for 8 samples 100 ms apart, so a late snapshot or a refit under load cannot change what is measured. */
async function settled(page, want) {
  await page.waitForFunction(w => {
    const vis = s => { const e = document.querySelector(s); return !!e && !e.hidden && e.getClientRects().length > 0; };
    return vis('#st-warn') === w.warn && vis('.horelay-status') === w.relay && document.querySelector('#tabbar .hall-btn')?.classList.contains('is-on') === w.hall;
  }, want, {timeout: 15000}).catch(() => {});
  await page.waitForFunction(() => {
    const sig = JSON.stringify([document.querySelector('#app').className, document.querySelector('#tabbar').scrollWidth,
      [...document.querySelectorAll('#tabbar *')].filter(e => e.getClientRects().length).map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; }),
      [...document.querySelectorAll('#tabbar .tab[data-tab] span:not(.icon), .horelay-status')].map(e => e.textContent + e.getClientRects().length)]);
    const w = window.__barSig ||= {s: '', n: 0};
    if (w.s === sig) w.n++; else { w.s = sig; w.n = 0; }
    return w.n >= 8;
  }, null, {polling: 100, timeout: 20000});
}

/** The bar in every state of its chips (#163): the six labelled tabs are equally wide (Mehr is an icon of its own width, #193), no label is cut, the buttons keep their air, the icon is
 * centred, and the shutdown button stays right of the clock at 1280x800, also with the hall light, a warning and the relay chip. */
async function states(browser, base) {
  const RELAY = {paired: true, state: 'online', link: 'AbCd', since: null, peer: true, peer_offline: false, mode: 'live', error: null, retry_in_s: null, ended: null, clock_sync: 'ok', rtt_ms: 40, anchor_rev: 3, pending: 0, entries: []};
  const lang0 = (await (await fetch(base + '/api/session')).json()).language || 'de';
  for (const language of ['de', 'en']) {
    await fetch(base + '/api/config', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({language})});
    for (const name of ['plain', 'hall', 'hall+warn', 'hall+relay', 'hall+warn+relay']) {
      const tag = `1280x800 ${language} ${name}: `;
      const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, deviceScaleFactor: 2, colorScheme: 'dark'});
      const page = await ctx.newPage();
      let seen = false;
      await page.routeWebSocket(/\/ws$/, ws => { const server = ws.connectToServer(); let first = true; server.onMessage(m => { if (first) { first = false; ws.send(m); seen = true; } }); });
      await page.route('**/api/light/hall', r => r.abort());
      await page.route('**/api/ho/relay/status', r => r.fulfill({json: name.includes('relay') ? RELAY : {state: 'unpaired'}}));
      await page.goto(`${base}/panel#start`);
      await page.waitForSelector('#tabbar .shutdown-btn:not([hidden])');
      await until(() => seen, 15000);   // the first snapshot is in the panel: it would overwrite the patch below if it came later
      const st = await (await page.request.get(`${base}/api/state`)).json();
      await setState(page, {hall_light: {configured: true, state: name === 'plain' ? 'off' : 'on', live: true}, ...(name.includes('warn') ? {link: {...st.link, tx_enabled: false}} : {})});
      await settled(page, {warn: name.includes('warn'), relay: name.includes('relay'), hall: name !== 'plain'});
      const m = await page.evaluate(() => {
        const R = e => { const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width}; };
        const vis = s => { const e = document.querySelector(s); return !!e && !e.hidden && e.getClientRects().length > 0; };
        return {warn: vis('#st-warn'), relay: vis('.horelay-status'), on: document.querySelector('#tabbar .hall-btn').classList.contains('is-on'),
          tabs: [...document.querySelectorAll('#tabbar .tab:not([data-tab=more])')].map(e => ({w: R(e).w, cut: e.scrollWidth > e.clientWidth + 1, label: !!e.querySelector('span:not(.icon)').getClientRects().length})),
          bar: R(document.querySelector('#tabbar')), clock: R(document.querySelector('#st-clock')), off: vis('#tabbar .shutdown-btn') && R(document.querySelector('#tabbar .shutdown-btn')),
          buttons: [...document.querySelectorAll('#tabbar .tab-status button')].filter(e => e.id !== 'st-warn' && e.getClientRects().length).map(R)};
      });
      check(m.warn === name.includes('warn') && m.relay === name.includes('relay') && m.on === name.includes('hall'), tag + 'the state is the one to measure');
      const w = m.tabs.map(x => Math.round(x.w * 10) / 10);
      check(Math.max(...w) - Math.min(...w) <= 1, tag + `the tabs are equally wide (${w.join(', ')})`);
      // seven tabs (#193): with one chip (a warning, or the relay chip) every tab keeps its whole label, as before; with two chips (warning and relay)
      // the labels may give way to the icons (the bar's own fallback, app.js fitBar "tabs-short"), every tab then keeping 55 px and its aria-label
      const two = name.includes('warn') && name.includes('relay');
      const named = await page.evaluate(() => [...document.querySelectorAll('#tabbar .tab[data-tab]:not(.tab-home)')].every(e => !!e.getAttribute('aria-label')));
      check(m.tabs.every(x => !x.cut && (x.label || (two && x.w >= 54.5))) && (named || !two), tag + (two ? 'every tab shows its label, or only its icon and keeps its name' : 'every tab shows its whole label'));
      if (!two) check(await page.evaluate(() => !document.querySelector('#app').classList.contains('relay-short')), tag + 'the relay chip keeps its full text');
      check(!!m.off && m.off.l >= m.clock.r && m.off.r <= 1280, tag + 'the shutdown button is in the bar, right of the clock');
      const air = Math.min(...m.buttons.flatMap(b => [b.t - m.bar.t, m.bar.b - 2 - b.b]));
      check(m.buttons.length >= 4 && air >= AIR, tag + `at least ${AIR} px of air above and below the buttons (${Math.round(air * 10) / 10})`);
      const ink = await hallInk(page);
      check(Math.abs(ink.dx) <= 0.75 && Math.abs(ink.dy) <= 0.75, tag + `the hall light icon is centred in the button (${ink.dx} / ${ink.dy} px off; air ${ink.left} ${ink.top} ${ink.right} ${ink.bottom})`);
      if (SHOTS) await page.screenshot({path: path.join(SHOTS, `state-${language}-${name}.png`), clip: {x: 0, y: 0, width: 1280, height: 90}});
      await ctx.close();
    }
  }
  await fetch(base + '/api/config', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({language: lang0})});
}

/** Every single chip kind (Keine Verbindung, TX aus, the relay chip) with the hall light on and off, de and en, at 1280x800 and 800x480 (issue #193, the order of the
 * fit: the chips compress first, then the tab labels go to icons, then controls leave): at 1280 every tab keeps its label, at both sizes play/pause stays
 * in the bar, the bar does not overflow and the clock lies in the window. */
async function singleChips(browser, base) {
  const RELAY = {paired: true, state: 'online', link: 'AbCd', since: null, peer: true, peer_offline: false, mode: 'live', error: null, retry_in_s: null, ended: null, clock_sync: 'weak', rtt_ms: 900, anchor_rev: 3, pending: 2, entries: []};
  const lang0 = (await (await fetch(base + '/api/session')).json()).language || 'de';
  for (const language of ['de', 'en']) {
    await fetch(base + '/api/config', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({language})});
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) for (const kind of ['offline', 'tx', 'relay']) for (const hall of [true, false]) {
      const tag = `${size.w}x${size.h} ${language} chip ${kind}, hall light ${hall ? 'on' : 'off'}: `;
      const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, deviceScaleFactor: 1, colorScheme: 'dark'});
      const page = await ctx.newPage();
      let seen = false;
      await page.routeWebSocket(/\/ws$/, ws => { const server = ws.connectToServer(); let first = true; server.onMessage(m => { if (first) { first = false; ws.send(m); seen = true; if (kind === 'offline') setTimeout(() => ws.close(), 400); } }); });
      await page.route('**/api/light/hall', r => r.abort());
      await page.route('**/api/ho/relay/status', r => r.fulfill({json: kind === 'relay' ? RELAY : {state: 'unpaired'}}));
      await page.goto(`${base}/panel#start`);
      await page.waitForSelector('#tabbar .vol-btn');
      await until(() => seen, 15000);   // the first snapshot is in the panel: it would overwrite the patch below if it came later
      const st = await (await page.request.get(`${base}/api/state`)).json();
      await setState(page, {hall_light: {configured: true, state: hall ? 'on' : 'off', live: true}, ...(kind === 'tx' ? {link: {...st.link, tx_enabled: false}} : {})});
      await settled(page, {warn: kind !== 'relay', relay: kind === 'relay', hall});
      const m = await page.evaluate(() => {
        const vis = e => !!e && !e.hidden && e.getClientRects().length > 0;
        const b = document.querySelector('#tabbar');
        return {warn: vis(document.querySelector('#st-warn')), relay: vis(document.querySelector('.horelay-status')), play: vis(document.querySelector('#tabbar .tb-play')),
          labels: [...document.querySelectorAll('#tabbar .tab[data-tab]:not([data-tab=more])')].map(e => !!e.querySelector('span:not(.icon)').getClientRects().length),
          overflow: b.scrollWidth > b.clientWidth + 1, hornW: document.querySelector('#tabbar .g-horn').getBoundingClientRect().width, volW: document.querySelector('#tabbar .vol-btn').getBoundingClientRect().width, clockR: document.querySelector('#st-clock').getBoundingClientRect().right, cls: document.querySelector('#app').className};
      });
      check(kind === 'relay' ? m.relay : m.warn, tag + 'the chip is shown');
      if (size.w === 1280) check(m.labels.every(Boolean), tag + `every tab keeps its label (${m.cls})`);
      check(m.play, tag + `play/pause stays in the bar (${m.cls})`);
      if (kind !== 'offline') check(Math.abs(m.hornW - m.volW) <= 0.5, tag + `HUPE is normal width next to the chip (${Math.round(m.hornW)} / ${Math.round(m.volW)})`);
      check(!m.overflow && m.clockR <= size.w + 0.5, tag + 'the bar fits, the clock is in the window');
      if (SHOTS && size.w === 1280 && language === 'de' && hall && kind === 'offline') await page.screenshot({path: path.join(SHOTS, 'bar-offline-hall-1280x800.png')});
      await ctx.close();
    }
  }
  await fetch(base + '/api/config', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({language: lang0})});
}

/** #410: no key leaves the bar because the time has wide digits: every minute of a day at 800x480, the keys and the clock keep their place. */
async function everyMinute(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 800, height: 480}, colorScheme: 'dark'});
  const page = await ctx.newPage();
  await page.route('**/api/light/hall', r => r.fulfill({json: {configured: true, state: 'on', live: true}}));
  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('#tabbar .hall-btn');
  await settled(page, {warn: false, relay: false, hall: true});
  const bars = await page.evaluate(async () => {
    const seen = {}, clock = document.querySelector('#st-clock'), frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    for (let i = 0; i < 1440; i++) {
      const t = [i / 60 | 0, i % 60].map(n => String(n).padStart(2, '0')).join(':');
      clock.textContent = t;
      await frame();
      const shown = [...document.querySelectorAll('#tabbar button, #st-clock')].filter(e => e.getClientRects().length).map(e => Math.round(e.getBoundingClientRect().left)).join(' ');
      const hall = document.querySelector('#tabbar .hall-btn').getClientRects().length > 0;
      (seen[`${hall ? 'hall light key' : 'NO hall light key'}: ${shown}`] ||= []).push(t);
    }
    return Object.entries(seen).map(([k, v]) => `${k} (${v.length} minutes, first ${v[0]})`);
  });
  check(bars.length === 1 && bars[0].startsWith('hall'), `800x480: the bar is the same at every minute of the day, with the hall light key: ${bars.join(' / ')}`);
  await ctx.close();
}

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}: `;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const posts = [];
  let hall = {configured: true, state: 'on', live: true}, shutdownAllowed = true;
  await page.routeWebSocket(/\/ws$/, ws => {
    const server = ws.connectToServer();
    let first = true;
    server.onMessage(m => { if (first) { first = false; ws.send(m); } });   // the first message is the full state, later pushes would overwrite the test's patches
  });
  await page.route('**/api/light/hall', async route => {
    const req = route.request();
    if (req.method() !== 'POST') { await route.abort(); return; }   // no poll: the state comes from the test
    posts.push(['hall', req.postDataJSON()]); hall = {...hall, state: req.postDataJSON().on ? 'on' : 'off'};
    await route.fulfill({json: hall});
  });
  await page.route('**/api/sound/lock', async route => { posts.push(['/api/sound/lock', null]); await route.fulfill({json: {}}); });
  await page.route('**/api/sound/player/*', async route => { posts.push([new URL(route.request().url()).pathname, route.request().postDataJSON()]); await route.fulfill({json: {}}); });
  const phone = {source: 'bluetooth', controls: true, playing: false, bluetooth: {available: true, connected: {name: 'Phone'}}};
  await page.route(/\/api\/sound\/external(\/.*)?$/, async route => {
    const req = route.request();
    if (req.method() === 'GET') await route.fulfill({json: phone});
    else { posts.push([new URL(req.url()).pathname, req.postDataJSON()]); await route.fulfill({json: {}}); }
  });
  await page.route('**/api/sound/unlock', async route => { posts.push(['/api/sound/unlock', null]); await route.fulfill({json: {}}); });
  await page.route('**/api/system/shutdown', async route => {
    if (route.request().method() === 'GET') await route.fulfill({json: {allowed: shutdownAllowed, game_on_board: false, clock_running: false}});
    else await route.abort();
  });
  await page.route('**/api/horn/hold', async route => { await route.fulfill({json: {active: true}}); });
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#tabbar .tab');
  await page.request.post(`${base}/api/admin/unlock`, {data: {pin: '0000'}});
  await page.reload();
  await page.waitForSelector('#tabbar .g-horn');
  await page.waitForTimeout(800);

  // 1. flat tabs, underline on the active one, Home as wide as the others
  const tabs = await page.evaluate(() => [...document.querySelectorAll('#tabbar .tab')].map(e => {
    const c = getComputedStyle(e);
    return {tab: e.dataset.tab, active: e.classList.contains('active'), radius: c.borderRadius, border: c.borderTopWidth + '/' + c.borderBottomWidth, bg: c.backgroundColor, shadow: c.boxShadow, w: e.getBoundingClientRect().width};
  }));
  check(tabs.length === 7, tag + 'seven tabs (Home, five and the icon-only Mehr)');
  check(tabs.every(x => x.radius === '0px' && x.border === '0px/0px' && x.bg === 'rgba(0, 0, 0, 0)'), tag + 'tabs have no corners, no border, no box');
  const act = tabs.filter(x => x.active);
  check(act.length === 1 && /inset/.test(act[0].shadow) && !/rgba\(0, 0, 0, 0\)/.test(act[0].shadow), tag + 'the active tab has a bottom line');
  check(tabs.filter(x => !x.active).every(x => /rgba\(0, 0, 0, 0\)/.test(x.shadow)), tag + 'the other tabs have none');
  const home = tabs.find(x => x.tab === 'start'), game = tabs.find(x => x.tab === 'game');
  check(Math.abs(home.w - game.w) <= 1, tag + `Home is as wide as the other tabs (${Math.round(home.w)} / ${Math.round(game.w)})`);

  // 2. air above and below the buttons, shutdown right of the clock
  const bar = await rect(page, '#tabbar');
  for (const sel of ['#tabbar .tb-play', '#tabbar .vol-btn', '#tabbar .hall-btn', '#tabbar .g-horn'].concat(size.w > 900 ? ['#tabbar .shutdown-btn'] : [])) {
    const r = await rect(page, sel);
    check(!!r && r.t - bar.t >= AIR && bar.b - 2 - r.b >= AIR, tag + `${sel} has at least ${AIR} px above and below (${r && Math.round(r.t - bar.t)} / ${r && Math.round(bar.b - 2 - r.b)})`);
  }
  if (size.w > 900) {   // up to 900 px the bar has no room for it: the Start header carries it (panel.css)
    const clock = await rect(page, '#st-clock'), off = await rect(page, '#tabbar .shutdown-btn');
    check(off && clock && off.l >= clock.r, tag + 'the shutdown button is right of the clock');
  }
  const hornBox = await rect(page, '#tabbar .g-horn');
  // #299 and #309: HUPE is double width where the bar has room (no chip showing, wider than 700 px), the same height as the other keys
  const volBox = await rect(page, '#tabbar .vol-btn');
  const hornW = 2 * volBox.w - (size.w <= 900 ? 8 : 0);   // #410: 8 px less from 701 to 900 px
  check(Math.abs(hornBox.w - hornW) <= 1 && Math.abs(hornBox.h - volBox.h) <= 0.5, tag + `HUPE is about double the width of the volume button and as high (${Math.round(hornBox.w)}x${Math.round(hornBox.h)} / ${Math.round(volBox.w)}x${Math.round(volBox.h)})`);
  check(hornBox.w >= 54.5 && hornBox.h >= 54.5, tag + 'HUPE is at least 55 px');
  if (size.w > 900) check(hornBox.w >= 59.5 && hornBox.h >= 59.5, tag + 'on the wide bar the buttons are 60 px (#163: 70 px left 3 px of air)');
  check(bar.b - bar.t <= 78.5, tag + `the bar did not grow (${Math.round(bar.b - bar.t)} px)`);

  // 3. horn: inverted while held; mouse, press ending outside, touch
  const before = await bg(page, '#tabbar .g-horn');
  const c = center(hornBox);
  await page.mouse.move(c.x, c.y); await page.mouse.down();
  await page.waitForTimeout(100);
  const held = await bg(page, '#tabbar .g-horn');
  check(await page.evaluate(() => document.querySelector('#tabbar .g-horn').classList.contains('pressed')) && held !== before, tag + 'HUPE is inverted while the mouse holds it');
  await page.mouse.move(c.x, size.h - 5); await page.waitForTimeout(100);
  await page.mouse.up(); await page.waitForTimeout(300);
  check(!(await page.evaluate(() => document.querySelector('#tabbar .g-horn').classList.contains('pressed'))) && await bg(page, '#tabbar .g-horn') === before, tag + 'HUPE is back to normal after a press that ends outside');
  const touch = type => page.evaluate(t => {
    const e = document.querySelector('#tabbar .g-horn'), r = e.getBoundingClientRect();
    const o = {pointerId: 7, pointerType: 'touch', isPrimary: true, bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, button: 0};
    e.dispatchEvent(new PointerEvent(t, o));
  }, type);
  await touch('pointerdown'); await page.waitForTimeout(100);
  check(await page.evaluate(() => document.querySelector('#tabbar .g-horn').classList.contains('pressed')), tag + 'HUPE is inverted while a finger holds it');
  await touch('pointerup'); await page.waitForTimeout(300);
  check(!(await page.evaluate(() => document.querySelector('#tabbar .g-horn').classList.contains('pressed'))), tag + 'HUPE is back to normal when the finger lifts');
  await touch('pointerdown'); await touch('pointerleave'); await page.waitForTimeout(300);
  check(!(await page.evaluate(() => document.querySelector('#tabbar .g-horn').classList.contains('pressed'))), tag + 'HUPE is back to normal when the finger slides off');

  // 4. hall light: off asks first (danger style), on does not
  await setState(page, {hall_light: {configured: true, state: 'on', live: true}});
  await page.waitForTimeout(60);
  check(await page.evaluate(() => document.querySelector('#tabbar .hall-btn').classList.contains('is-on')), tag + 'the hall light shows on');
  const hallOn = await bg(page, '#tabbar .hall-btn');
  posts.length = 0;
  await page.click('#tabbar .hall-btn');
  await page.waitForSelector('#dialog-root .btn-danger');
  check(posts.length === 0, tag + 'tapping the lit hall light only asks');
  await page.click('#dialog-root .dialog-actions .btn:not(.btn-danger)');
  await page.waitForTimeout(200);
  check(posts.length === 0 && await page.evaluate(() => document.querySelector('#tabbar .hall-btn').classList.contains('is-on')), tag + 'cancel leaves the light on and sends nothing');
  await page.click('#tabbar .hall-btn');
  await page.click('#dialog-root .btn-danger');
  await page.waitForTimeout(300);
  check(posts.length === 1 && posts[0][1].on === false, tag + 'confirming switches it off');
  await setState(page, {hall_light: {configured: true, state: 'off', live: true}});   // the server's push after the call
  await page.waitForTimeout(300);
  const hallOff = await bg(page, '#tabbar .hall-btn');
  check(hallOff !== hallOn && !(await page.evaluate(() => document.querySelector('#tabbar .hall-btn').classList.contains('is-on'))), tag + 'on and off look different');
  posts.length = 0;
  await page.click('#tabbar .hall-btn');
  await page.waitForTimeout(300);
  check(posts.length === 1 && posts[0][1].on === true && !(await page.evaluate(() => !!document.querySelector('#dialog-root .btn-danger'))), tag + 'switching on needs no confirmation');

  // 4b. the confirmed "off" never turns into "on": Enter twice opens one dialog and sends one request; a light that went off while the dialog was open gets nothing
  await setState(page, {hall_light: {configured: true, state: 'on', live: true}});
  hall = {...hall, state: 'on'};
  await page.waitForFunction(() => document.querySelector('#tabbar .hall-btn').classList.contains('is-on'));
  posts.length = 0;
  await page.focus('#tabbar .hall-btn');
  await page.keyboard.press('Enter'); await page.keyboard.press('Enter');
  await page.waitForSelector('#dialog-root .btn-danger');
  await page.waitForTimeout(200);
  check(await page.evaluate(() => document.querySelectorAll('#dialog-root .btn-danger').length) === 1, tag + 'Enter twice on the lit hall light opens one dialog');
  await page.click('#dialog-root .btn-danger');
  await until(() => posts.length > 0); await page.waitForTimeout(200);
  check(posts.length === 1 && posts[0][1].on === false, tag + 'Enter twice sends one request, off');
  await setState(page, {hall_light: {configured: true, state: 'on', live: true}});
  hall = {...hall, state: 'on'};
  await page.waitForFunction(() => document.querySelector('#tabbar .hall-btn').classList.contains('is-on'));
  posts.length = 0;
  await page.click('#tabbar .hall-btn');
  await page.waitForSelector('#dialog-root .btn-danger');
  await setState(page, {hall_light: {configured: true, state: 'off', live: true}});   // it went off while the dialog was open
  await page.waitForTimeout(100);
  await page.click('#dialog-root .btn-danger');
  await page.waitForTimeout(400);
  check(posts.length === 0, tag + 'a light that went off while the dialog was open gets no request, never "on"');

  // 4c. the shutdown button follows the session without a reload (unlock, expiry): the bar is built again when the role key changes
  const shutHidden = sel => page.evaluate(s => document.querySelector(s).hidden, sel);
  const keyChange = async (key, hash) => page.evaluate(async ([key, hash]) => {
    const core = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
    core.session.admin_until = key;     // what refreshSession reads from the server after an unlock or an expiry
    location.hash = hash;
  }, [key, hash]);
  check(await until(async () => !(await shutHidden('#tabbar .shutdown-btn'))), tag + 'the shutdown button shows while it is allowed');
  shutdownAllowed = false; await keyChange(null, '#light');
  check(await until(async () => await shutHidden('#tabbar .shutdown-btn')), tag + 'after the unlock expired the shutdown button is gone without a reload');
  shutdownAllowed = true; await keyChange('unlocked', '#start');
  check(await until(async () => !(await shutHidden('#tabbar .shutdown-btn')) && !(await shutHidden('.page-head .shutdown-btn'))), tag + 'after a PIN unlock the bar and the Start header show it again');
  shutdownAllowed = false; await keyChange(null, '#light'); await page.waitForTimeout(300); await page.evaluate(() => { location.hash = '#start'; });
  check(await until(async () => await shutHidden('#tabbar .shutdown-btn') && await shutHidden('.page-head .shutdown-btn')), tag + 'the Start header follows the same rule');
  shutdownAllowed = true; await keyChange('unlocked2', '#game');
  await until(async () => !(await shutHidden('#tabbar .shutdown-btn')));
  // the expiry moving on an admin write (still unlocked) does not build the bar again (the hall poll, an open volume slider)
  await page.evaluate(() => { document.querySelector('#tabbar .tb-play').dataset.keep = '1'; });
  await keyChange('unlocked3', '#light'); await page.waitForTimeout(300);
  check(await page.evaluate(() => !!document.querySelector('#tabbar .tb-play[data-keep]')), tag + 'a moved admin expiry keeps the bar (no rebuild)');
  await keyChange('unlocked2', '#game');

  // 5. play/pause through the music API
  const music = patch => setState(page, {sound: {...patch.base, music: patch.music}});
  const base0 = {...(await (await page.request.get(`${base}/api/state`)).json()).sound, available: true};   // the mock has no audio device
  await music({base: {...base0, locked: false}, music: {...base0.music, playing: true, paused: false, held: false, user_paused: false}});
  await page.waitForTimeout(60);
  const pp = '#tabbar .tb-play';
  check(await page.evaluate(s => { const e = document.querySelector(s); return !e.hidden && e.textContent.trim() === '' && !!e.querySelector('svg') && !!e.getAttribute('aria-label'); }, pp), tag + 'the play/pause button is icon only with an aria-label');
  const ppr = await rect(page, pp), vr = await rect(page, '#tabbar .vol-btn');
  check(ppr.r <= vr.l, tag + 'play/pause is left of the volume button');
  const label1 = await page.getAttribute(pp, 'aria-label');
  posts.length = 0;
  await page.click(pp); await until(() => posts.length > 0);
  check(posts.some(p => p[0] === '/api/sound/player/pause'), tag + 'a tap while music plays pauses it');
  await music({base: {...base0, locked: false}, music: {...base0.music, playing: true, paused: true, held: false, user_paused: true}});
  await page.waitForTimeout(60);
  check(await page.getAttribute(pp, 'aria-label') !== label1, tag + 'the icon and label change when paused');
  posts.length = 0;
  await page.click(pp); await until(() => posts.length > 0);
  check(posts.some(p => p[0] === '/api/sound/player/play'), tag + 'a tap while paused plays');

  // 5b. the Musik tab's button in a running game (issue #372: no MUSIK STOPP / START): while music plays it pauses; an old server's
  // lock is never unlocked, the green button plays
  const st0 = await (await page.request.get(`${base}/api/state`)).json();
  const inPlay = {phase: 'game', period: 2, home: {...st0.home, score: 1}, pregame: {active: false}, intermission: {active: false}, disco: {active: false}};
  await setState(page, inPlay);
  await music({base: {...base0, locked: true}, music: {...base0.music, playing: true, paused: true, held: true, user_paused: false}});
  await page.waitForFunction(s => !document.querySelector(s).classList.contains('is-pause'), pp);
  posts.length = 0;
  await page.click(pp); await until(() => posts.length > 0);
  check(posts.length === 1 && posts[0][0] === '/api/sound/player/play', tag + `under an old server's lock the green button plays, never unlocks (${JSON.stringify(posts)})`);
  await music({base: {...base0, locked: false}, music: {...base0.music, playing: true, paused: false, held: false, user_paused: false}});
  await page.waitForFunction(s => document.querySelector(s).classList.contains('is-pause'), pp);
  posts.length = 0;
  await page.click(pp); await until(() => posts.length > 0);
  check(posts.length === 1 && posts[0][0] === '/api/sound/player/pause', tag + `while music plays in a running game the red button only pauses (issue #372) (${JSON.stringify(posts)})`);
  await setState(page, {phase: st0.phase, period: st0.period, home: st0.home, pregame: st0.pregame, intermission: st0.intermission, disco: st0.disco});

  // 5c. one decision (player.js playerToggle / playerButton) behind the Musik tab's button and the top bar's. The Musik tab's selection
  // counts only while that tab is shown; anywhere else the live snapshot decides: a connected phone, then the
  // player (Play {} resumes the server's current source)
  // the playlist picker is a sheet (issue #179): select its last row, returns that list's id
  const pickLast = async btn => {
    await page.waitForFunction(b => document.querySelector(b)?.dataset.value, btn);
    await page.click(btn);
    await page.waitForSelector('.pl-sheet-row');
    const row = page.locator('.pl-sheet-row').last();
    const id = await row.getAttribute('data-id');
    await row.click();
    return id;
  };
  const tabBtn = '.tp-play';
  const goto = async (name, sel) => { await page.click(`#tabbar .tab[data-tab="${name}"]`); await page.waitForSelector(sel); await page.waitForTimeout(150); };
  const tap = async sel => { posts.length = 0; await page.click(sel); await until(() => posts.length > 0); await page.waitForTimeout(100); return JSON.stringify(posts); };
  const idle = {...base0, available: true, locked: false};
  const quiet = {...base0.music, playing: false, paused: false, held: false, user_paused: false};
  const audible = {...base0.music, playing: true, paused: false, held: false, user_paused: false};
  const noPhone = {...base0.bluetooth, available: true, connected: false, playing: false};
  const phoneOn = playing => ({...base0.bluetooth, available: true, connected: true, playing});
  await music({base: {...idle, bluetooth: noPhone}, music: quiet});
  await goto('sound', tabBtn);
  const lastList = await pickLast('.pl-picker');
  check(!!lastList, tag + 'the Musik tab offers a playlist to select');
  const want = JSON.stringify([['/api/sound/player/play', {playlist_id: lastList}]]);
  let got = await tap(tabBtn);
  check(got === want, tag + `(a) the Musik tab plays the selected playlist (${got})`);
  got = await tap(pp);
  check(got === want, tag + `(a) on the Musik tab the top bar sends exactly the tab's play call (${got})`);
  await goto('game', '#tabbar .tb-play');
  got = await tap(pp);
  check(got === JSON.stringify([['/api/sound/player/play', {}]]), tag + `(a) off the Musik tab the top bar's Play resumes the current source, no remembered playlist (${got})`);
  await music({base: {...idle, bluetooth: noPhone, player: {...base0.player, source: 'playlist', playlist_id: 'elsewhere'}}, music: {...base0.music, playing: true, paused: true, held: false, user_paused: true}});
  await page.waitForFunction(s => !document.querySelector(s).classList.contains('is-pause'), pp);
  got = await tap(pp);
  check(got === JSON.stringify([['/api/sound/player/play', {}]]), tag + `(a) music paused from another source: the top bar's Play sends player/play {} (resume, no source switch) (${got})`);

  // Bluetooth chosen on the Musik tab
  await music({base: {...idle, bluetooth: noPhone}, music: quiet});
  await goto('sound', tabBtn);
  await page.click('.src-connect');
  await page.waitForTimeout(150);
  check(await page.evaluate(s => document.querySelector(s).disabled, tabBtn), tag + '(b) the chosen phone not connected: the Musik tab button is disabled');
  await music({base: {...idle, bluetooth: phoneOn(false)}, music: quiet});
  await page.waitForFunction(s => !document.querySelector(s).disabled, tabBtn);
  got = await tap(tabBtn);
  check(got === JSON.stringify([['/api/sound/external/playpause', {}]]), tag + `(b) on the Musik tab the connected phone gets AVRCP play/pause (${got})`);
  got = await tap(pp);
  check(got === JSON.stringify([['/api/sound/external/playpause', {}]]), tag + `(b) on the Musik tab the top bar sends the same AVRCP call (${got})`);
  // left the tab, a running game with own music audible: a plain pause (red, /api/sound/player/pause; issue #372), never AVRCP
  await goto('game', '#tabbar .tb-play');
  await setState(page, inPlay);
  await music({base: {...idle, bluetooth: phoneOn(false)}, music: audible});
  check(await until(() => page.evaluate(s => document.querySelector(s).classList.contains('is-pause'), pp)), tag + '(b) Bluetooth chosen, tab left, game running with music: the top bar is red');
  got = await tap(pp);
  check(got === JSON.stringify([['/api/sound/player/pause', {}]]), tag + `(b) and its tap only pauses the player (${got})`);
  await setState(page, {phase: st0.phase, period: st0.period, home: st0.home, pregame: st0.pregame, intermission: st0.intermission, disco: st0.disco});
  // off the tab the snapshot's phone: playing shows red and gets AVRCP
  await music({base: {...idle, bluetooth: phoneOn(true)}, music: quiet});
  check(await until(() => page.evaluate(s => document.querySelector(s).classList.contains('is-pause'), pp)), tag + '(b) off the tab a playing connected phone shows the red pause button');
  got = await tap(pp);
  check(got === JSON.stringify([['/api/sound/external/playpause', {}]]), tag + `(b) and its tap is AVRCP play/pause (${got})`);
  // the phone disconnected after the tab was left: no AVRCP, the player plays
  await music({base: {...idle, bluetooth: noPhone}, music: quiet});
  check(await until(() => page.evaluate(s => { const e = document.querySelector(s); return !e.disabled && !e.classList.contains('is-pause'); }, pp)), tag + '(b) the phone gone: the top bar is a green, enabled Play');
  got = await tap(pp);
  check(got === JSON.stringify([['/api/sound/player/play', {}]]), tag + `(b) the phone gone: no AVRCP call, Play resumes the player (${got})`);

  await goto('sound', tabBtn);
  await page.click('.src-tab[data-kind="playlist"]');
  await music({base: {...idle, available: false}, music: quiet});
  await page.waitForTimeout(100);
  check(await page.evaluate(s => document.querySelector(s).disabled, tabBtn), tag + '(c) without sound the Musik tab button is disabled');
  check(await page.evaluate(s => document.querySelector(s).disabled, pp), tag + '(c) without sound the top bar button is disabled too');
  await music({base: idle, music: quiet});
  await page.waitForFunction(s => !document.querySelector(s).disabled, pp);

  // (d) issue #372: an old server's lock counts for nothing: with a connected, playing phone (Bluetooth selected) both buttons are the
  // phone's red pause and send AVRCP, never an unlock
  await page.click('.src-connect');
  await music({base: {...idle, bluetooth: phoneOn(true)}, music: quiet});
  await page.waitForFunction(s => !document.querySelector(s).disabled, tabBtn);
  await music({base: {...idle, locked: true, bluetooth: phoneOn(true)}, music: {...base0.music, playing: true, paused: true, held: true, user_paused: false}});
  check(await until(() => page.evaluate(s => document.querySelector(s).classList.contains('is-pause') && document.querySelector('.tp-play').classList.contains('is-pause'), pp)), tag + '(d) an old lock with a playing phone: the Musik tab button and the top bar are the red pause');
  got = await tap(tabBtn);
  check(got === JSON.stringify([['/api/sound/external/playpause', {}]]), tag + `(d) an old lock with a playing phone: the Musik tab button sends AVRCP, no unlock (${got})`);
  got = await tap(pp);
  check(got === JSON.stringify([['/api/sound/external/playpause', {}]]), tag + `(d) an old lock with a playing phone: the top bar sends AVRCP, no unlock (${got})`);

  // (e) own music audible outside a running game beats the phone: Play/Pause pauses the player (player/pause), never AVRCP
  await music({base: {...idle, bluetooth: phoneOn(false)}, music: audible});
  check(await until(() => page.evaluate(s => document.querySelector(s).classList.contains('is-pause') && document.querySelector('.tp-play').classList.contains('is-pause'), pp)), tag + '(e) own music audible, phone connected: the Musik tab button and the top bar show Pause');
  got = await tap(tabBtn);
  check(got === JSON.stringify([['/api/sound/player/pause', {}]]), tag + `(e) own music audible, Bluetooth selected: the Musik tab button pauses the player, not the phone (${got})`);
  got = await tap(pp);
  check(got === JSON.stringify([['/api/sound/player/pause', {}]]), tag + `(e) own music audible, Bluetooth selected: the top bar pauses the player, not the phone (${got})`);
  await page.click('.src-tab[data-kind="playlist"]');
  await music({base: idle, music: quiet});
  await goto('game', '#tabbar .tb-play');

  // (f) the top bar follows the page's own player on the Eismeister page too: a playlist selected, the phone connected and idle:
  // the page's Play and the bar's Play send the same request (the playlist), not AVRCP; left again, the snapshot rules (AVRCP)
  await music({base: {...idle, bluetooth: phoneOn(false)}, music: quiet});
  await page.evaluate(() => { location.hash = '#eismeister'; });
  await page.waitForSelector('.page-eis .tp-play');
  await page.waitForTimeout(250);
  const eisList = await pickLast('.page-eis .pl-picker');
  check(!!eisList, tag + '(f) the Eismeister page offers a playlist to select');
  await music({base: {...idle, bluetooth: phoneOn(false)}, music: quiet});
  await page.waitForTimeout(150);
  const eisWant = JSON.stringify([['/api/sound/player/play', {playlist_id: eisList}]]);
  got = await tap('.page-eis .tp-play');
  check(got === eisWant, tag + `(f) the Eismeister page's Play plays the selected playlist (${got})`);
  got = await tap(pp);
  check(got === eisWant, tag + `(f) on the Eismeister page the top bar sends the same request as the page's Play (${got})`);
  await goto('game', '#tabbar .tb-play');
  got = await tap(pp);
  check(got === JSON.stringify([['/api/sound/external/playpause', {}]]), tag + `(f) off the Eismeister page the snapshot rules again: the idle phone gets AVRCP (${got})`);
  await music({base: idle, music: quiet});

  // 6. volume icon: the more volume, the more arcs (0 = muted with an X, 1-33 one, 34-66 two, 67-100 three); live
  const arcs = () => page.evaluate(() => ({arcs: document.querySelectorAll('#tabbar .vol-btn .arc').length, x: document.querySelectorAll('#tabbar .vol-btn .mute-x').length, pct: document.querySelector('#tabbar .vol-btn-pct').textContent}));
  for (const [v, want, x] of [[0, 0, 1], [0.2, 1, 0], [0.3, 1, 0], [0.35, 2, 0], [0.5, 2, 0], [0.65, 2, 0], [0.7, 3, 0], [0.9, 3, 0], [1, 3, 0]]) {
    await setState(page, {sound: {...base0, locked: false, volume: {...base0.volume, master: v}}});
    await page.waitForFunction(pct => document.querySelector('#tabbar .vol-btn-pct').textContent === pct + '%', Math.round(v * 100), {timeout: 3000}).catch(() => {});   // the state push may lag the live websocket
    const a = await arcs();
    check(a.arcs === want && a.x === x, tag + `volume ${Math.round(v * 100)} % shows ${want} arc(s)${x ? ' and the X' : ''} (${a.arcs} arcs, ${a.x} X, label ${a.pct})`);
    if (SHOTS && size.w === 1280 && [0, 0.2, 0.5, 0.9].includes(v)) await page.screenshot({path: path.join(SHOTS, `volume-${Math.round(v * 100)}-${size.w}x${size.h}.png`), clip: {x: 0, y: 0, width: size.w, height: 80}});
  }

  await page.addStyleTag({content: '#tabbar *, #tabbar { transition: none !important; }'});   // read the colours, not a point of their fade
  // 7. play is green, pause is red (the panel's ok and goal-red tokens), the icon readable on it
  const token = n => page.evaluate(n => { const e = document.createElement('i'); e.style.color = `var(${n})`; document.body.append(e); const c = getComputedStyle(e).color; e.remove(); return c; }, n);
  // class and colours in one sample (the live websocket may flip the state between two reads); retried until the wanted state shows
  const col = async (s, wantPause) => {
    let r;
    for (let i = 0; i < 40; i++) {
      r = await page.evaluate(s => { const e = document.querySelector(s), c = getComputedStyle(e); return {pause: e.classList.contains('is-pause'), bg: c.backgroundColor, fg: c.color}; }, s);
      if (r.pause === wantPause) break;
      await page.waitForTimeout(100);
    }
    return r;
  };
  const lum = c => { const [r, g, b] = c.match(/\d+/g).slice(0, 3).map(Number).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  await music({base: {...base0, locked: false}, music: {...base0.music, playing: false, paused: true, held: false, user_paused: true}});
  const green = await col(pp, false);
  check(!green.pause && green.bg === await token('--ok') && green.fg === await token('--on-ok'), tag + `the play button (it would play) is green (${green.bg})`);
  check(ratio(green.bg, green.fg) >= 4.5, tag + `play icon contrast ${ratio(green.bg, green.fg).toFixed(1)}:1`);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `play-${size.w}x${size.h}.png`), clip: {x: 0, y: 0, width: size.w, height: Math.min(size.h, 90)}});
  await music({base: {...base0, locked: false}, music: {...base0.music, playing: true, paused: false, held: false, user_paused: false}});
  const red = await col(pp, true);
  check(red.pause && red.bg === await token('--goal-red') && red.fg === await token('--on-goal-red'), tag + `the pause button (it would stop) is red (${red.bg})`);
  check(ratio(red.bg, red.fg) >= 4.5, tag + `pause icon contrast ${ratio(red.bg, red.fg).toFixed(1)}:1`);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `pause-${size.w}x${size.h}.png`), clip: {x: 0, y: 0, width: size.w, height: Math.min(size.h, 90)}});
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `bar-${size.w}x${size.h}.png`)});
  await ctx.close();
}

// screenshots only (--shots): the bar on a phone, with the volume at 0, 20, 50 and 90 % and the play and pause states
async function phoneShots(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 390, height: 844}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.route('**/api/light/hall', route => route.fulfill({json: {configured: true, state: 'on', live: true}}));
  await page.goto(`${base}/panel#game`);
  await page.request.post(`${base}/api/admin/unlock`, {data: {pin: '0000'}});
  await page.reload();
  await page.waitForSelector('#tabbar .g-horn');
  const base0 = (await (await page.request.get(`${base}/api/state`)).json()).sound;
  const bar = await rect(page, '#tabbar');
  const shot = async name => { await page.waitForTimeout(500); await page.screenshot({path: path.join(SHOTS, `${name}-390x844.png`), clip: {x: 0, y: 0, width: 390, height: Math.ceil(bar.b) + 4}}); };
  for (const v of [0, 0.2, 0.5, 0.9]) { await setState(page, {sound: {...base0, locked: false, volume: {...base0.volume, master: v}}}); await shot(`volume-${Math.round(v * 100)}`); }
  const vb = await rect(page, '#tabbar .vol-btn'), hb = await rect(page, '#tabbar .g-horn');
  check(Math.abs(vb.w - hb.w) <= 0.5 && Math.abs(vb.h - hb.h) <= 0.5, `390x844: HUPE is as big as the volume button (${Math.round(hb.w)}x${Math.round(hb.h)} / ${Math.round(vb.w)}x${Math.round(vb.h)})`);
  await setState(page, {sound: {...base0, locked: false, music: {...base0.music, playing: false, paused: true, held: false, user_paused: true}}}); await shot('play');
  await setState(page, {sound: {...base0, locked: false, music: {...base0.music, playing: true, paused: false, held: false, user_paused: false}}}); await shot('pause');
  await page.screenshot({path: path.join(SHOTS, 'bar-390x844.png')});
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-topbar105-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch();
  try {
    if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) await run(browser, base, size);
    await everyMinute(browser, base);
    await states(browser, base);
    await singleChips(browser, base);
    if (SHOTS) await phoneShots(browser, base);
  } catch (e) {
    failures.push(String(e && e.stack || e));
    console.error(e);
  } finally {
    await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('ok');
}
main();
