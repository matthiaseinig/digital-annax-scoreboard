// The first update from an install whose server sent the panel modules without Cache-Control (#103): Chromium keeps such files
// heuristically fresh (10 % of their age since Last-Modified), so the new panel.html must never run next to the cached old app.js.
// The new pages load their assets under /panel/v/<build>/ (stadionuhr/web_assets.py), a URL the old cache has never seen.
//
// A persistent Chromium profile visits the old server (git rev --old-rev, files dated 60 days back, no Cache-Control), then the
// server is swapped for this tree on the same port and the page is reloaded: the placeholder (#boot) must go, the tab bar must
// work and the app.js that runs must come from the network. Then the browser restarts on the same profile, and a second profile
// restarts the browser right after the swap without a reload first (a Pi that reboots after the update).
//
//   node tests/stale_cache_upgrade_check.mjs [--old-rev REV] [--new-root DIR]
// Exit code 1 on a finding. Needs git, playwright (NODE_PATH) and its chromium; the python of the servers: $PYTHON, else "python".
import {execFileSync, spawn} from 'node:child_process';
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
// the last main before #103: its server sends no Cache-Control for /panel and /panel/*
const OLD_REV = opt('--old-rev') || 'bf7c859';
const NEW_ROOT = path.resolve(opt('--new-root') || ROOT);
const PY = process.env.PYTHON || 'python';
const AGE_S = 60 * 24 * 3600;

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
function ageTree(dir, when) {
  for (const e of fs.readdirSync(dir, {withFileTypes: true})) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) ageTree(p, when);
    fs.utimesSync(p, when, when);
  }
}

const findings = [];
const notes = [];
const check = (ok, msg) => { if (!ok) findings.push(msg); };

async function main() {
  const {chromium} = loadPlaywright();
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'su-stale-cache-'));
  const oldRoot = path.join(tmp, 'old'), data = path.join(tmp, 'data');
  fs.mkdirSync(oldRoot);
  fs.mkdirSync(data);
  execFileSync('sh', ['-c', `git -C "${ROOT}" archive "${OLD_REV}" stadionuhr | tar -x -C "${oldRoot}"`]);
  ageTree(path.join(oldRoot, 'stadionuhr', 'web'), new Date(Date.now() - AGE_S * 1000));
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  let srv = null, ctx = null;

  async function start(root) {
    srv = spawn(PY, ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: root, env: {...process.env, PYTHONPATH: root}, stdio: ['ignore', 'ignore', 'ignore']});
    for (const t0 = Date.now(); Date.now() - t0 < 40000;) {
      try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ }
      await new Promise(r => setTimeout(r, 250));
    }
    throw new Error(`server (${root}) did not come up`);
  }
  async function stop() {
    if (!srv) return;
    const s = srv;
    srv = null;
    const gone = new Promise(r => s.once('exit', r));
    s.kill('SIGTERM');
    await Promise.race([gone, new Promise(r => setTimeout(r, 10000))]);
    if (s.exitCode === null && s.signalCode === null) { s.kill('SIGKILL'); await gone; }
  }
  // which app.js requests a page made, and whether the cache answered them
  async function watch(page, label) {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Network.enable');
    const reqs = {}, seen = [];
    cdp.on('Network.requestWillBeSent', e => { if (/\/app\.js(\?|$)/.test(e.request.url)) reqs[e.requestId] = {url: e.request.url.replace(base, ''), cache: false}; });
    cdp.on('Network.requestServedFromCache', e => { if (reqs[e.requestId]) reqs[e.requestId].cache = true; });
    cdp.on('Network.responseReceived', e => {
      const r = reqs[e.requestId];
      if (r) seen.push({...r, status: e.response.status, cache: r.cache || e.response.fromDiskCache || e.response.fromPrefetchCache, label});
    });
    return seen;
  }
  async function healthy(page, label) {
    const gone = await page.waitForSelector('#boot', {state: 'detached', timeout: 20000}).then(() => true, () => false);
    check(gone, `${label}: #boot still covers the panel 20 s after the load`);
    const tabs = await page.waitForSelector('#tabbar .tab', {state: 'visible', timeout: 10000}).then(() => true, () => false);
    check(tabs, `${label}: the tab bar is not visible`);
    return page.evaluate(() => document.querySelector('script[type=module][src]')?.getAttribute('src') || '');
  }

  let ctxB = null;
  try {
    // 1. the old install: two kiosk browsers fill their caches; profile A stays open over the update, profile B is shut down
    await start(oldRoot);
    const open = async (profile, name) => {
      const c = await chromium.launchPersistentContext(profile, {viewport: {width: 1024, height: 600}});
      const p = c.pages()[0] || await c.newPage();
      const first = await watch(p, 'old');
      await p.goto(`${base}/panel?kiosk=1#game`);
      await p.waitForSelector('#tabbar .tab', {state: 'visible', timeout: 30000});
      await p.waitForTimeout(1500);   // the cache entries are written
      check(first.some(r => r.url === '/panel/app.js' && r.status === 200), `${name}: the old panel did not load /panel/app.js (old rev ${OLD_REV}?)`);
      return [c, p];
    };
    let page;
    [ctx, page] = await open(path.join(tmp, 'profile-a'), 'reload');
    [ctxB] = await open(path.join(tmp, 'profile-b'), 'reboot');
    await ctxB.close();
    ctxB = null;
    // sanity: the old server really sends no Cache-Control (otherwise this check proves nothing)
    const oldHead = await fetch(`${base}/panel/app.js`);
    check(!oldHead.headers.get('cache-control'), `old rev ${OLD_REV} sends Cache-Control on /panel/app.js: not the stale-cache case`);

    // 2. the update: the new tree on the same port
    await stop();
    await start(NEW_ROOT);

    // 2a. the open kiosk page reloads, then the browser restarts on the same profile
    let seen = await watch(page, 'reload');
    await page.reload({waitUntil: 'commit'});
    let src = await healthy(page, 'reload');
    check(src.startsWith('/panel/v/'), `reload: the page loads ${src || 'no module'}, not a versioned app.js`);
    const ran = seen.filter(r => r.url === src);
    check(ran.length > 0 && ran.every(r => !r.cache), `reload: the app.js that runs came from the cache (${JSON.stringify(seen)})`);
    await ctx.close();
    ctx = await chromium.launchPersistentContext(path.join(tmp, 'profile-a'), {viewport: {width: 1024, height: 600}});
    page = ctx.pages()[0] || await ctx.newPage();
    await page.goto(`${base}/panel?kiosk=1#game`, {waitUntil: 'commit'});
    src = await healthy(page, 'browser restart');
    check(src.startsWith('/panel/v/'), `browser restart: the page loads ${src || 'no module'}, not a versioned app.js`);
    await ctx.close();
    ctx = null;

    // 2b. the browser starts again right after the update, no reload first: Chromium may still show the cached old panel.html with
    // its own (consistent) old app.js; that page is the old version, not a hang. The new one is reached at the latest on a reload
    ctx = await chromium.launchPersistentContext(path.join(tmp, 'profile-b'), {viewport: {width: 1024, height: 600}});
    page = ctx.pages()[0] || await ctx.newPage();
    seen = await watch(page, 'reboot');
    await page.goto(`${base}/panel?kiosk=1#game`, {waitUntil: 'commit'});
    src = await healthy(page, 'reboot');
    notes.push(`reboot without a reload: the page runs ${src.startsWith('/panel/v/') ? 'the new versioned app.js' : 'the cached old panel.html and ' + src}`);
    await page.reload({waitUntil: 'commit'});
    src = await healthy(page, 'reboot, then reload');
    check(src.startsWith('/panel/v/'), `reboot, then reload: the page loads ${src || 'no module'}, not a versioned app.js`);
    await ctx.close();
    ctx = null;
  } finally {
    if (ctx) await ctx.close().catch(() => {});
    if (ctxB) await ctxB.close().catch(() => {});
    await stop();
    fs.rmSync(tmp, {recursive: true, force: true});
  }
  for (const n of notes) console.log('note:', n);
  if (findings.length) { console.error('FINDINGS:\n- ' + findings.join('\n- ')); process.exit(1); }
  console.log('stale cache upgrade: ok');
}
main().catch(e => { console.error(e); process.exit(1); });
