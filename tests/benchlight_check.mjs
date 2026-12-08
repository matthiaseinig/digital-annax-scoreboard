// The home penalty bench light (issue #107), in a real browser against `serve --mock` on a private port, at 1280x800, 800x480 and 390x844:
//   1  mapped (Daslight online): the lamp is drawn at the near rink edge halfway between the left blue line and the centre line, left of
//      the centre line, and clear of the "attacks" text and the period text
//   2  a tap on it sends the press for the mapped Touch button (on), and a second tap switches it off; the lamp shows the state
//   3  unmapped or Daslight offline: the lamp is still drawn (dimmed / grey) and a tap shows the hint (#245)
// The Licht status and config answers are faked by route (the mock's show has no "Strafbank Heim" button); presses are recorded, not sent.
//
//   node tests/benchlight_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const BENCH_UUID = 'b3a1c0de-0000-4000-8000-0000000000b1';
const overlap = (a, b) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;
const box = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }, sel);

// a page with the Licht answers faked: ``world`` is read on every request (mapped, online, on) and the presses are recorded
async function lightPage(browser, base, size, world, presses) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.routeWebSocket(/\/ws$/, ws => {
    const server = ws.connectToServer();
    let first = true;
    server.onMessage(m => { if (first) { first = false; ws.send(m); } });
  });
  await page.route('**/api/light/status', async route => {
    const real = await (await route.fetch()).json();
    const btn = {uuid: BENCH_UUID, label: 'Strafbank Heim', page: 'Seite 2', x: 0, y: 0, w: 1, h: 1, on: world.on};
    await route.fulfill({json: {...real, configured: true, connection: world.online ? 'online' : 'offline', buttons: world.online ? [...(real.buttons || []), ...(world.has === false ? [] : [btn])] : []}});
  });
  await page.route('**/api/light/config', async route => {
    if (route.request().method() !== 'GET') { await route.continue(); return; }
    const real = await (await route.fetch()).json();
    await route.fulfill({json: {...real, mapping: world.mapped ? {...real.mapping, bench_home: {uuid: BENCH_UUID, label: 'Strafbank Heim'}} : real.mapping}});
  });
  await page.route('**/api/light/press', async route => {
    const b = route.request().postDataJSON();
    presses.push(b);
    if (b.uuid === BENCH_UUID) world.on = !!b.on;
    await route.fulfill({json: {result: 'confirmed'}});
  });
  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('#tabbar');
  await page.evaluate(() => { location.hash = '#light'; });
  await page.waitForSelector('.light-rink .rink');
  return {ctx, page};
}

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}: `;
  const presses = [];
  const world = {mapped: true, online: true, on: false};
  const {ctx, page} = await lightPage(browser, base, size, world, presses);
  await page.waitForSelector('.rink-bench');

  // 1. place
  const svgBox = await box(page, '.light-rink .rink');
  const lamp = await box(page, '.rink .rk-lamp[data-lamp="bench"]');
  const blue = await page.evaluate(() => { const r = document.querySelector('.rink .rk-blue').getBoundingClientRect(); return r.left + r.width / 2; });
  const red = await page.evaluate(() => { const r = document.querySelector('.rink .rk-red').getBoundingClientRect(); return r.left + r.width / 2; });
  const ice = await box(page, '.rink .rk-ice');
  const cx = (lamp.l + lamp.r) / 2, cy = (lamp.t + lamp.b) / 2;
  const mid = (blue + red) / 2;
  check(Math.abs(cx - mid) <= 3, tag + `lamp is halfway between the left blue line and the centre line (${cx.toFixed(1)} vs ${mid.toFixed(1)})`);
  check(cx < red && cx > blue, tag + 'lamp is left of the centre line');
  check(Math.abs(cy - ice.b) <= 3, tag + `lamp sits on the near rink edge (${cy.toFixed(1)} vs ${ice.b.toFixed(1)})`);
  const arrow = await box(page, '.rink .rk-arrow'), period = await box(page, '.rink .rk-period'), name = await box(page, '.rink .rk-bench-name');
  check(!overlap(lamp, arrow) && !overlap(name, arrow), tag + 'lamp and name keep clear of the "attacks" text');
  check(!overlap(name, period) && !overlap(lamp, period), tag + 'lamp and name keep clear of the period text ' + JSON.stringify([lamp, name, period]));
  check(name.l >= svgBox.l && name.r <= svgBox.r && name.b <= svgBox.b + 1, tag + 'the bench name stays inside the picture');
  const tap = await box(page, '.rink-bench');
  check(tap.w >= 48 && tap.h >= 48 && Math.abs((tap.l + tap.r) / 2 - cx) <= 3 && cx > tap.l && cx < tap.r && cy > tap.t && cy < tap.b, tag + `tap target is ${Math.round(tap.w)}x${Math.round(tap.h)} px on the lamp`);
  const pic = await box(page, '.light-rink-pic'), legend = await box(page, '.rink-legend');
  check(tap.b <= pic.b + 0.5 && tap.t >= pic.t - 0.5, tag + `tap target stays inside the rink picture (bottom ${tap.b.toFixed(1)} vs ${pic.b.toFixed(1)})`);
  check(legend !== null && !overlap(tap, legend), tag + `tap target does not reach into the legend (${tap.b.toFixed(1)} vs ${legend && legend.t.toFixed(1)})`);
  if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `licht-off-${size.w}x${size.h}.png`)}); }

  // 2. toggle
  const lit = () => page.evaluate(() => document.querySelector('.rink .rk-lamp[data-lamp="bench"]').classList.contains('is-on'));
  check(!(await lit()), tag + 'lamp is unlit while the button is off');
  await page.click('.rink-bench');
  check(await until(() => lit()), tag + 'tap lights the lamp');
  check(presses.length === 1 && presses[0].uuid === BENCH_UUID && presses[0].on === true, tag + `tap sent the on press for the mapped button (${JSON.stringify(presses)})`);
  check((await page.getAttribute('.rink-bench', 'aria-pressed')) === 'true', tag + 'aria-pressed is true');
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `licht-${size.w}x${size.h}.png`)});
  await page.click('.rink-bench');
  check(await until(async () => !(await lit())), tag + 'second tap switches it off');
  check(presses.length === 2 && presses[1].on === false, tag + 'second tap sent the off press');
  await ctx.close();

  // 3. unmapped (and the show has no button of that name): the lamp is still drawn, dimmed, and a tap says what to create (#245); Daslight offline: drawn grey, a tap says it is not connected
  const un = await lightPage(browser, base, size, {mapped: false, has: false, online: true, on: false}, []);
  await un.page.waitForSelector('.rink-bench');
  await un.page.waitForTimeout(600);
  check(await un.page.evaluate(() => { const b = document.querySelector('.rink-bench'); const l = document.querySelector('.rink .rk-lamp[data-lamp="bench"]');
    return !b.hidden && getComputedStyle(b).display !== 'none' && l.classList.contains('is-unmapped') && getComputedStyle(l).display !== 'none' && +getComputedStyle(l).opacity < 1; }), tag + 'not mapped: the lamp is drawn dimmed, with its tap target');
  await un.page.click('.rink-bench');
  check(await until(() => un.page.evaluate(() => /TOUCH-Seite/.test(document.body.innerText))), tag + 'not mapped: a tap shows the hint to create the button');
  await un.ctx.close();
  const by = await lightPage(browser, base, size, {mapped: false, online: true, on: false}, []);
  await by.page.waitForSelector('.rink-bench:not(.is-unmapped)');
  check(true, tag + 'not mapped, but the show has a button named Strafbank Heim: found by name, as for the other roles');
  await by.ctx.close();
  const off = await lightPage(browser, base, size, {mapped: true, online: false, on: false}, []);
  await off.page.waitForTimeout(600);
  check(await off.page.evaluate(() => { const l = document.querySelector('.rink .rk-lamp[data-lamp="bench"]'); return getComputedStyle(l).display !== 'none' && !l.classList.contains('is-on'); }), tag + 'Daslight offline: the lamp is drawn grey');
  await off.page.click('.rink-bench');
  check(await until(() => off.page.evaluate(() => /Nicht verbunden/.test(document.body.innerText))), tag + 'Daslight offline: a tap says it is not connected');
  await off.ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-benchlight107-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch();
  try {
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}, {w: 360, h: 640}]) await run(browser, base, size);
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
