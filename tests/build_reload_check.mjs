// Reload after an update (#163) in a real browser: open pages (the kiosk panel, the Eismeister page, the trainer page) while the server is
// swapped for another build on the same port, as an in-app update does.
//   * every page reloads by itself, once, and runs the new build;
//   * it waits while the game clock runs, a dialog is open, a text field has the focus, the full-screen keyboard is open or a typed value is
//     not saved (the page is not left), and reloads when that is over;
//   * a page that comes back old (a cache that hands out the old HTML) stays put after one try; a server that does not serve the new
//     page yet gets no reload at all; the same build again (a plain restart) reloads nothing;
//   * a page whose modules do not load (the server is down again) tries again by itself with a growing pause, and never on a healthy server.
//
//   node tests/build_reload_check.mjs     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python of the server: $PYTHON.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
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
const sleep = ms => new Promise(r => setTimeout(r, ms));
const until = async (cond, ms) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await sleep(100); } return false; };
let failed = 0;
const check = (ok, msg) => { console.log((ok ? 'ok:   ' : 'FAIL: ') + msg); if (!ok) failed++; };

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'su-build-reload-'));
// two trees that differ in one panel file: two builds
const trees = Object.fromEntries(['a', 'b'].map(n => {
  const dir = path.join(tmp, n);
  fs.cpSync(path.join(ROOT, 'stadionuhr'), path.join(dir, 'stadionuhr'), {recursive: true, filter: f => !f.includes('__pycache__')});
  fs.appendFileSync(path.join(dir, 'stadionuhr', 'web', 'panel', 'hall.css'), `\n/* release ${n} */\n`);
  return [n, dir];
}));
const port = await freePort(), base = `http://127.0.0.1:${port}`, data = path.join(tmp, 'data');
let srv = null, browser = null;
async function stopServer() {
  const old = srv;
  srv = null;
  if (!old || old.exitCode !== null) return;
  const gone = new Promise(r => old.once('exit', r));
  const hard = setTimeout(() => old.kill('SIGKILL'), 8000);
  old.kill('SIGTERM');
  await gone;
  clearTimeout(hard);
}
/** The server of tree ``n``; resolves to its build id as soon as it answers. */
async function serve(n) {
  await stopServer();
  srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(tmp, 'cap')],
    {cwd: trees[n], env: {...process.env, PYTHONPATH: trees[n]}, stdio: 'ignore'});
  let html = '';
  if (!await until(async () => { try { html = await (await fetch(base + '/panel')).text(); return true; } catch { return false; } }, 60000)) throw new Error('server did not start');
  return /\/panel\/v\/([0-9a-f]{12})\//.exec(html)[1];
}
// a pooled connection of the old server can fail the first try: once more then
const post = async (u, body = {}) => {
  const go = () => fetch(base + u, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body)});
  const r = await go().catch(go);
  if (!r.ok) throw new Error(`${u}: ${r.status}`);
};
const runs = page => page.evaluate(() => /\/panel\/v\/([0-9a-f]{12})\//.exec(document.querySelector('script[type=module][src]')?.src || '')?.[1]).catch(() => null);
const settled = async (page, build, ms = 15000) => until(async () => await runs(page) === build && await page.evaluate(() => !!document.querySelector('#view').firstElementChild && !document.querySelector('#boot')).catch(() => false), ms);
async function open(ctx, url) {
  const page = await ctx.newPage();
  page.loads = 0;
  page.on('load', () => { page.loads++; });
  await page.goto(base + url);
  await page.waitForFunction(() => document.querySelector('#view').firstElementChild && !document.querySelector('#boot'));
  await page.waitForTimeout(500);
  page.loads = 0;
  return page;
}

try {
  const A = await serve('a');
  browser = await loadPlaywright().chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, locale: 'de-DE'});

  // 1. every page that is open reloads, once
  const pages = {kiosk: await open(ctx, '/panel?kiosk=1#start'), eismeister: await open(ctx, '/panel#eismeister'), trainer: await open(ctx, '/trainer')};
  const B = await serve('b');
  check(A !== B, `the two trees are two builds (${A}, ${B})`);
  for (const [name, page] of Object.entries(pages)) check(await settled(page, B), `${name}: reloaded by itself, runs the new build`);
  await sleep(6000);
  for (const [name, page] of Object.entries(pages)) check(page.loads === 1, `${name}: exactly one reload (${page.loads})`);
  check(pages.kiosk.url() === base + '/panel?kiosk=1#start' && pages.eismeister.url().endsWith('#eismeister'), 'the pages stay where they were (kiosk flag and route)');
  for (const name of ['eismeister', 'trainer']) await pages[name].close();

  // 2. a plain restart of the same version reloads nothing
  const page = pages.kiosk;
  page.loads = 0;
  await serve('b');
  await page.waitForFunction(() => document.querySelector('#st-warn').hidden, null, {timeout: 15000});
  await sleep(5000);
  check(page.loads === 0, `a restart of the same build: no reload (${page.loads})`);

  // 3. the waits: the clock, a dialog, a text field
  const waits = async (what, to, build, before, hold, release) => {
    await before();
    page.loads = 0;
    await serve(to);
    await hold();
    await sleep(7000);
    check(page.loads === 0 && await runs(page) !== build, `${what}: no reload while it lasts`);
    await release();
    check(await settled(page, build) && page.loads === 1, `${what}: one reload when it is over (${page.loads})`);
  };
  const none = async () => {};
  await waits('the game clock runs', 'a', A, none, () => post('/api/clock/start'), () => post('/api/clock/stop'));
  await waits('a dialog is open', 'b', B, async () => { await post('/api/reset'); await page.evaluate(async () => {
    const core = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
    window.__dlg = core.openDialog({title: 'Test', body: () => {}});
  }); }, none, () => page.evaluate(() => window.__dlg.close()));
  await waits('a text field has the focus', 'a', A, async () => { await page.evaluate(() => { location.hash = '#custom'; }); await page.focus('.page-custom .text-input'); }, none,
    () => page.evaluate(() => { document.activeElement.blur(); document.querySelector('.osk-cancel')?.click(); }));   // the kiosk opens its keyboard on the focus: closed too
  // the full-screen keyboard (osk.js) is open: the focus can be anywhere, the typed text is in its own field
  await waits('the full-screen keyboard is open', 'b', B, async () => { await page.evaluate(() => { location.hash = '#start'; const k = document.createElement('div'); k.className = 'osk-full'; document.body.append(k); document.activeElement?.blur(); }); }, none,
    () => page.evaluate(() => document.querySelector('.osk-full').remove()));
  // a value that was typed and not saved: custom mode page, name typed, field left; the reload may come once the page is left
  await waits('a typed value is not saved', 'a', A, async () => { await page.evaluate(() => { location.hash = '#custom'; }); await page.fill('.page-custom .text-input', 'Mein Modus'); await page.evaluate(() => document.activeElement.blur()); }, none,
    () => page.evaluate(() => { location.hash = '#start'; }));
  // the same page, a text field WITHOUT the marker and without any Save button (Admin > API, WLAN, light: another button name): its change
  // is not a save, the typed text holds the reload until the field leaves the page
  await waits('a changed field without data-autosave', 'b', B, async () => {
    await page.evaluate(() => { location.hash = '#mode'; });
    await page.waitForSelector('.page-mode .text-input');
    await page.evaluate(() => {
      const f = document.createElement('input');
      f.type = 'text'; f.className = 'text-input'; f.id = 'plain-field';
      document.querySelector('.page-mode').append(f);
      f.value = 'Tippfehler'; f.dispatchEvent(new Event('input', {bubbles: true})); f.dispatchEvent(new Event('change', {bubbles: true}));
    });
  }, none, () => page.evaluate(() => { location.hash = '#start'; }));
  // a field that carries data-autosave (Modus: the team name) saves on its own `change`: it does not hold the reload
  await page.evaluate(() => { location.hash = '#mode'; });
  await page.waitForSelector('.page-mode .text-input');
  // what the keyboard's "Fertig" does: write the value into the field, input and change
  await page.evaluate(() => { const f = document.querySelector('.page-mode .text-input'); f.value = 'Gaeste'; f.dispatchEvent(new Event('input', {bubbles: true})); f.dispatchEvent(new Event('change', {bubbles: true})); });
  page.loads = 0;
  await serve('a');
  check(await settled(page, A) && page.loads === 1, `a field with data-autosave, changed: the page updates (${page.loads})`);
  await page.close();
  // a forgotten page: a value not saved and no touch or key for the limit (?givewait=6 here, 15 minutes in the page) does not hold the update
  {
    const p2 = await open(ctx, '/panel?givewait=6#start');
    await p2.evaluate(() => { location.hash = '#custom'; });
    await p2.fill('.page-custom .text-input', 'Vergessen');
    await p2.evaluate(() => document.activeElement.blur());
    p2.loads = 0;
    await serve('b');
    await sleep(3500);
    check(p2.loads === 0, 'a value not saved: held at first');
    check(await until(() => p2.loads === 1, 20000), 'a value not saved and nobody there for the limit: the page updates');
    await p2.close();
    await serve('a');
  }

  // 4. no loop: the reload brings the old page again (a cache in between), the probe sees the new one: one try, then it stays put
  const stale = await open(ctx, '/panel#start');
  const oldHtml = await stale.evaluate(() => fetch('/panel').then(r => r.text()));
  await stale.route(u => u.pathname === '/panel', r => (r.request().resourceType() === 'document' ? r.fulfill({contentType: 'text/html', body: oldHtml}) : r.continue()));
  await serve('b');
  check(await until(() => stale.loads >= 1, 15000), 'an old page from a cache: tried once');
  await sleep(8000);
  check(stale.loads === 1 && await runs(stale) === A, `and then it stays put on the old build (${stale.loads} reload)`);
  await stale.unroute(() => true).catch(() => {});
  await stale.close();

  // 5. the server does not serve the new page (yet): nothing is thrown away for it
  const ctx2 = await browser.newContext({viewport: {width: 800, height: 480}, locale: 'de-DE'});
  const early = await open(ctx2, '/panel#start');
  await early.route(u => u.pathname === '/panel', r => r.abort());
  await serve('a');
  await sleep(8000);
  check(early.loads === 0 && await runs(early) === B, 'a page that cannot be loaded now: the open one stays');
  await early.unrouteAll();
  check(await settled(early, A) && early.loads === 1, 'and it reloads as soon as the server serves it');

  // 6. the server is down again right after the reload: the modules do not load. The kiosk tries again by itself with a growing pause and
  // gives up after four tries (the boot fallback takes over); every other page (#103) never reloads by itself and offers a button.
  const blocking = async (page, on) => page.route(u => /\/panel\/v\/.*\.js$/.test(u.pathname), r => (on.v ? r.abort() : r.continue()));
  const shown = page => page.evaluate(() => !!document.querySelector('#view').firstElementChild && !document.querySelector('#boot')).catch(() => false);
  {
    const down = {v: true}, kiosk = await ctx2.newPage();
    kiosk.loads = 0; kiosk.on('load', () => { kiosk.loads++; });
    await blocking(kiosk, down);
    await kiosk.goto(base + '/panel?kiosk=1#start');
    await sleep(4500);
    check(kiosk.loads >= 2 && !await shown(kiosk), `kiosk: modules fail, it tries again by itself (${kiosk.loads} loads)`);
    down.v = false;
    check(await until(() => shown(kiosk), 15000), 'kiosk: and starts once the server answers');
    const n = kiosk.loads;
    await sleep(8000);
    check(kiosk.loads === n, `kiosk: no reload loop on a healthy server (${kiosk.loads - n} more)`);
    await kiosk.close();
    // a module that stays 404: four tries, no more from this script
    const dead = await ctx2.newPage();
    dead.loads = 0; dead.on('load', () => { dead.loads++; });
    await dead.route(u => /\/panel\/v\/.*\/panel\/app\.js$/.test(u.pathname), r => r.fulfill({status: 404, body: 'nope'}));
    await dead.goto(base + '/panel?kiosk=1#start');
    await sleep(23000);
    check(dead.loads === 5, `kiosk: a module that is 404: first load and four tries (${dead.loads} loads)`);
    await dead.close();
  }
  for (const url of ['/panel?bootwait=1#start', '/trainer']) {
    const down = {v: true}, p3 = await ctx2.newPage();
    p3.loads = 0; p3.on('load', () => { p3.loads++; });
    await blocking(p3, down);
    await p3.goto(base + url);
    await sleep(6000);
    const btn = p3.locator('button', {hasText: 'Neu laden'});
    check(p3.loads === 1 && await btn.isVisible().catch(() => false), `${url}: modules fail: no reload by itself, a visible "Neu laden" button (${p3.loads} loads)`);
    down.v = false;
    await btn.click();
    check(await until(() => shown(p3), 15000), `${url}: the button loads the page`);
    await p3.close();
  }
  // the trainer page's notice follows the browser language
  {
    const en = await browser.newContext({viewport: {width: 800, height: 480}, locale: 'en-US'}), p4 = await en.newPage();
    await blocking(p4, {v: true});
    await p4.goto(base + '/trainer');
    check(await until(() => p4.locator('#load-hint').isVisible().catch(() => false), 10000), 'trainer in English: the notice shows');
    check(/Controls did not start/.test(await p4.locator('#load-hint').textContent()) && await p4.locator('#load-hint button', {hasText: 'Reload'}).isVisible(),
      'trainer in English: the notice and the button are English');
    await en.close();
  }
} catch (e) { console.log('FAIL: ' + (e && e.stack || e) + (e?.cause ? ' ' + e.cause : '')); failed++; } finally {
  if (browser) await browser.close().catch(() => {});
  await stopServer();
  fs.rmSync(tmp, {recursive: true, force: true});
}
console.log(failed ? `${failed} FAILED` : 'all ok');
process.exit(failed ? 1 : 0);
