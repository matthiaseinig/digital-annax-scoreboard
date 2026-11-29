// Panel cleanups (issue #106) in a real browser against `serve --mock` on a private port, at 1280x800 and 800x480:
// the close X of a modal dialog is a full touch target (>= 48 px) with a visible frame; Home has no "Modus" headline and no
// now-playing card; Licht and Mehr have no page heading while an Admin sub view keeps its heading; the Licht page has its own hall
// light button that asks before switching OFF (and never before switching on); "Daslight nicht erreichbar" and the Shelly
// status are small icons inside the rink picture (top right) and the "attacks" arrow sits in the upper half of the ice;
// the colour picker has "Abbrechen", which closes it and puts back the colour it opened with.
// Nothing is powered off and no sound is played: the hall light calls are answered by the test.
//
//   node tests/cleanups_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const SHOTS = opt('--shots');
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const rect = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }, sel);
const count = (page, sel) => page.evaluate(s => document.querySelectorAll(s).length, sel);
// the panel's modules, loaded once per page as window.__m (core.js) and window.__tc (teamcolor.js)
const modules = page => page.evaluate(async () => {
  const dir = document.querySelector('script[type=module][src]').src;
  window.__m = await import(new URL('core.js', dir).href);
  window.__tc = await import(new URL('teamcolor.js', dir).href);
});
const go = async (page, hash) => {
  await page.evaluate(h => { if (location.hash === h) location.hash = '#more'; }, hash);
  await page.waitForTimeout(80);
  await page.evaluate(h => { location.hash = h; }, hash);
  await page.waitForTimeout(400);
};
const shot = async (page, name, size) => { if (SHOTS) await page.screenshot({path: path.join(SHOTS, `${name}-${size.w}x${size.h}.png`)}); };

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}: `;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const posts = [];
  let hall = {configured: true, state: 'on', live: true};
  let daslightDown = false;
  await page.routeWebSocket(/\/ws$/, ws => {
    const server = ws.connectToServer();
    let first = true;
    server.onMessage(m => { if (first) { first = false; ws.send(m); } });
  });
  await page.route('**/api/light/hall', async route => {
    const req = route.request();
    if (req.method() !== 'POST') { await route.abort(); return; }
    posts.push(req.postDataJSON()); hall = {...hall, state: req.postDataJSON().on ? 'on' : 'off'};
    await route.fulfill({json: hall});
  });
  await page.route('**/api/light/status', async route => {
    const real = await (await route.fetch()).json();
    await route.fulfill({json: {...real, connection: daslightDown ? 'offline' : 'online', shelly: hall}});
  });
  await page.goto(`${base}/panel#start`);
  await page.request.post(`${base}/api/admin/unlock`, {data: {pin: '0000'}});
  await page.reload();
  await page.waitForSelector('#tabbar');
  await modules(page);
  await go(page, '#start');

  // 1. dialog X: a full touch target, clearly visible
  await page.evaluate(() => { window.__m.openDialog({title: 'Test', body: el => { el.textContent = 'x'; }}); });
  await page.waitForSelector('.dialog-x');
  const x = await rect(page, '.dialog-x');
  check(x.w >= 48 && x.h >= 48, tag + `dialog X is ${Math.round(x.w)}x${Math.round(x.h)} px (>= 48)`);
  const look = await page.evaluate(() => { const s = getComputedStyle(document.querySelector('.dialog-x')); return {fs: parseFloat(s.fontSize), bw: parseFloat(s.borderTopWidth), bc: s.borderTopColor}; });
  check(look.fs >= 24 && look.bw >= 2 && !/rgba\(0, 0, 0, 0\)|transparent/.test(look.bc), tag + `dialog X glyph ${look.fs}px with a ${look.bw}px frame`);
  await shot(page, 'dialog', size);
  await page.click('.dialog-x');
  check(await until(async () => (await count(page, '.dialog')) === 0), tag + 'the X closes the dialog');

  // 2. Home: no "Modus" headline, no now-playing card
  await go(page, '#start');
  check((await count(page, '.page-start h1')) === 0 && (await count(page, '.page-start .start-sound, .page-start .sound-strip')) === 0, tag + 'Home: no headline, no now-playing card');
  await shot(page, 'home', size);

  // 3. Licht and Mehr have no heading, an Admin sub view keeps its own
  await go(page, '#light');
  check((await count(page, '.page-light h1, .page-light .page-head')) === 0, tag + 'Licht: no page heading');
  await go(page, '#more');
  check((await count(page, '.page-more h1, .page-more .page-head')) === 0, tag + 'Mehr: no page heading');
  await shot(page, 'more', size);
  await go(page, '#admin/light');
  check((await count(page, '.page-head h1')) >= 1, tag + 'Admin sub view keeps its heading');

  // 4. Licht page: the hall light button asks before OFF, never before ON
  await go(page, '#light');
  await page.waitForSelector('.page-light .hall-btn:not([hidden])');
  const hb = await rect(page, '.page-light .hall-btn');
  check(hb.h >= 70, tag + `hall button on the Licht page is ${Math.round(hb.h)} px high`);
  await page.click('.page-light .hall-btn');
  check(await until(async () => (await count(page, '#dialog-root .btn-danger')) === 1), tag + 'switching the hall light off opens the confirm dialog');
  check(posts.length === 0, tag + 'switching the hall light off asks first (nothing sent yet)');
  await page.click('#dialog-root .dialog-actions .btn:not(.btn-danger)');
  await page.waitForTimeout(150);
  check(posts.length === 0, tag + 'cancelling sends nothing');
  await page.click('.page-light .hall-btn');
  check(await until(async () => (await count(page, '#dialog-root .btn-danger')) === 1), tag + 'the second off tap asks again');
  await page.click('#dialog-root .btn-danger');
  check(await until(() => posts.length === 1 && posts[0].on === false), tag + 'confirming switches the hall light off');
  await page.waitForTimeout(300);
  await page.click('.page-light .hall-btn');
  check(await until(() => posts.length === 2 && posts[1].on === true) && (await count(page, '#dialog-root .btn-danger')) === 0, tag + 'switching on never asks');

  // 5. status icons inside the rink picture, the arrow in its upper half
  check((await count(page, '.rink-flag')) === 0, tag + 'no status icon while Daslight is connected and the Shelly answers');
  daslightDown = true; hall = {...hall, state: 'unreachable'};
  check(await until(async () => (await count(page, '.light-rink-wrap .rink-flag')) === 2, 6000), tag + 'Daslight and Shelly show as two status icons in the rink picture');
  const wrap = await rect(page, '.light-rink-wrap');
  const fl = await page.evaluate(() => [...document.querySelectorAll('.rink-flag')].map(e => { const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, text: e.textContent, label: e.getAttribute('aria-label'), icon: !!e.querySelector('svg')}; }));
  if (size.w >= 500) {
    check(fl.every(f => f.l >= wrap.l && f.r <= wrap.r + 0.5 && f.t >= wrap.t && f.b <= wrap.t + wrap.h * 0.4), tag + 'the icons sit in the top right corner of the picture');
    check(fl.every(f => f.l > wrap.l + wrap.w * 0.6), tag + 'in the right part of the picture');
  } else {
    // a phone: the icons sit below the picture, so they cover neither the goal labels nor the ice
    const rk = await rect(page, '.light-rink .rink');
    check(fl.every(f => f.t >= rk.b - 0.5), tag + 'phone: the icons sit below the rink picture');
    const hit = await page.evaluate(() => {
      const f = [...document.querySelectorAll('.rink-flag')].map(e => e.getBoundingClientRect());
      return [...document.querySelectorAll('.rink text, .rink .rk-goal')].filter(e => { const r = e.getBoundingClientRect(); return f.some(q => r.left < q.right && r.right > q.left && r.top < q.bottom && r.bottom > q.top); }).length;
    });
    check(hit === 0, tag + `phone: the status icons overlap no goal label or goal (${hit})`);
  }
  check(fl.some(f => f.text === 'Daslight' && f.icon && /nicht erreichbar/.test(f.label)) && fl.some(f => f.text === 'Shelly' && f.icon), tag + 'labelled Daslight and Shelly, with the reason as the tooltip');
  const arrow = await rect(page, '.rk-arrow-bg'), lamp = await rect(page, '.rk-lamp[data-lamp=center] .rk-lamp-ring');
  check(arrow.b < lamp.t, tag + 'the "attacks" arrow sits above the centre light');
  await page.evaluate(() => { document.querySelector('.page-light').scrollTop = 0; });
  await shot(page, 'light', size);
  daslightDown = false; hall = {...hall, state: 'on'};

  // 6. colour picker: Abbrechen closes it and puts the opening colour back
  await go(page, '#game');
  const before = await page.evaluate(() => window.__m.state.home.color);
  await page.evaluate(() => { window.__tc.colorDialog('home'); });
  await page.waitForSelector('.dialog-color .dialog-cancel');
  check((await page.textContent('.dialog-color .dialog-cancel')) === 'Abbrechen', tag + 'the colour picker has an Abbrechen button');
  await shot(page, 'color', size);
  await page.click('.dialog-color .color-custom-bar .btn');
  await page.evaluate(() => { const r = document.querySelector('.cr-hue'); r.value = (+r.value + 120) % 360; r.dispatchEvent(new Event('input', {bubbles: true})); r.dispatchEvent(new Event('change', {bubbles: true})); });
  check(await until(async () => (await page.evaluate(() => window.__m.state.home.color)) !== before), tag + 'a slider change is saved at once (the board shows it live)');
  await page.click('.dialog-color .dialog-cancel');
  check(await until(async () => (await count(page, '.dialog-color')) === 0), tag + 'Abbrechen closes the colour picker');
  check(await until(async () => (await page.evaluate(() => window.__m.state.home.color)) === before), tag + 'and the colour is the one it opened with');

  // 7. Abbrechen on a library team (jersey home): the jersey alone goes back, no 422, no error toast
  const col = () => page.evaluate(() => { const s = window.__m.state.home; return {color: s.color, jersey: s.jersey}; });
  await page.request.post(`${base}/api/team/home`, {data: {name: 'Cleanups Club', color: '#c8102e'}});
  await page.request.post(`${base}/api/team/home`, {data: {jersey: 'home'}});
  await page.reload(); await page.waitForSelector('#tabbar'); await modules(page); await go(page, '#game');
  const lib = await col();
  check(lib.jersey === 'home', tag + `the library team wears its home jersey (${lib.jersey})`);
  const errs = [];
  page.on('response', r => { if (r.url().includes('/api/team/') && r.status() >= 400) errs.push(r.status()); });
  const toasts = () => count(page, '#toast.toast-bad:not([hidden])');
  await page.evaluate(() => { window.__tc.colorDialog('home'); });
  await page.waitForSelector('.dialog-color .dialog-cancel');
  await page.click('.dialog-color .color-custom-bar .btn');
  await page.evaluate(() => { const r = document.querySelector('.cr-hue'); r.value = (+r.value + 120) % 360; r.dispatchEvent(new Event('input', {bubbles: true})); r.dispatchEvent(new Event('change', {bubbles: true})); });
  check(await until(async () => (await col()).color !== lib.color), tag + 'library team: the slider change is saved');
  await page.click('.dialog-color .dialog-cancel');
  check(await until(async () => { const c = await col(); return c.color === lib.color && c.jersey === lib.jersey; }), tag + 'library team: Abbrechen puts back colour and jersey home');
  check(errs.length === 0 && (await toasts()) === 0, tag + `library team: no 4xx answer and no error toast (${errs.join(',')})`);

  // 8. a slider release immediately followed by Abbrechen: Abbrechen waits for the save and ends at the original colour
  await page.route('**/api/team/home', async route => { await new Promise(r => setTimeout(r, 400)); await route.continue(); });
  await page.evaluate(() => { window.__tc.colorDialog('home'); });
  await page.waitForSelector('.dialog-color .dialog-cancel');
  await page.click('.dialog-color .color-custom-bar .btn');
  await page.evaluate(() => { const r = document.querySelector('.cr-hue'); r.value = (+r.value + 90) % 360; r.dispatchEvent(new Event('input', {bubbles: true})); r.dispatchEvent(new Event('change', {bubbles: true})); document.querySelector('.dialog-color .dialog-cancel').click(); });
  check(await until(async () => (await count(page, '.dialog-color')) === 0, 6000), tag + 'race: the dialog closes');
  await page.waitForTimeout(1500);
  const end = await col();
  check(end.color === lib.color && end.jersey === lib.jersey, tag + `race: ends at the original colour (${end.color}, ${end.jersey})`);
  await page.unroute('**/api/team/home');
  const srv = await (await page.request.get(`${base}/api/state`)).json();
  check(srv.home.color === lib.color && srv.home.jersey === lib.jersey, tag + 'race: the server has the original colour too');
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-cleanups106-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch();
  try {
    if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) await run(browser, base, size);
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
