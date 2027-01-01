// Boot placeholder of panel.html (issue #103): from the first paint until the app's first render the panel shows the logo and
// "Wird geladen" like deploy/kiosk/loading.html (no black frame between the loading page and the panel); it is gone once the first
// page is rendered, and when boot() cannot reach the server its error text is visible (placeholder removed).
//
//   node tests/boot_placeholder_check.mjs [--url http://127.0.0.1:PORT]
// Exit code 1 on a finding. Needs playwright (NODE_PATH) and its chromium. Starts `python -m stadionuhr serve --mock` on a
// private port (or uses --url). The python of the server: $PYTHON, else "python".
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {drainPipes} from './drain_pipes.mjs';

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
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not come up');
}

const findings = [];
const check = (ok, msg) => { if (!ok) findings.push(msg); };

async function main() {
  const {chromium} = loadPlaywright();
  let base = opt('--url'), srv = null, data = null, browser = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-boot-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  try {
    await waitUp(base);
    browser = await chromium.launch();

    // 1. app.js held back: the placeholder is what the screen shows; released: it goes with the first render
    {
      const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
      let release;
      const gate = new Promise(r => { release = r; });
      await page.route('**/panel/app.js', async route => { await gate; await route.continue(); });
      await page.goto(`${base}/panel#game`, {waitUntil: 'commit'});
      await page.waitForSelector('#boot', {state: 'visible'});
      const before = await page.evaluate(() => {
        const b = document.getElementById('boot'), r = b.getBoundingClientRect();
        return {w: r.width, h: r.height, bg: getComputedStyle(b).backgroundColor, txt: b.textContent.trim(),
                hasLogo: !!document.getElementById('boot-logo'), onTop: document.elementFromPoint(640, 400)?.closest('#boot') !== null};
      });
      check(before.w === 1280 && before.h === 800, `placeholder does not cover the window (${before.w}x${before.h})`);
      check(before.bg === 'rgb(0, 0, 0)', `placeholder background is ${before.bg}, not black`);
      check(before.txt.startsWith('Wird geladen'), `placeholder text is "${before.txt}"`);
      check(before.hasLogo, 'placeholder has no logo');
      check(before.onTop, 'placeholder is not on top');
      release();
      await page.waitForSelector('#tabbar .tab', {state: 'visible'});
      await page.waitForSelector('#boot', {state: 'detached', timeout: 10000}).catch(() => check(false, 'placeholder still there after the first render'));
      await page.context().close();
    }

    // 2. the session request fails: boot() shows its own text, not hidden behind the placeholder
    {
      const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
      await page.route('**/api/session', route => route.abort());
      await page.goto(`${base}/panel#game`);
      await page.waitForFunction(() => document.querySelector('#view')?.textContent.includes('StadionUhr'), null, {timeout: 10000})
        .catch(() => check(false, 'boot error text not shown'));
      check(await page.locator('#boot').count() === 0, 'placeholder hides the boot error text');
      await page.context().close();
    }

    // 3. mount() of the first page throws synchronously: the placeholder still goes and the tab bar works
    {
      const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
      await page.route('**/panel/game.js', async route => {
        const r = await route.fetch();
        await route.fulfill({response: r, body: (await r.text()).replace('mount(view) {', "mount(view) { throw new Error('boot test: sync mount error');")});
      });
      page.on('pageerror', () => { /* the thrown error is the point */ });
      await page.goto(`${base}/panel#game`);
      await page.waitForSelector('#boot', {state: 'detached', timeout: 10000}).catch(() => check(false, 'sync mount throw: placeholder stays up'));
      const tabOk = await page.evaluate(() => { const b = document.querySelector('#tabbar .tab[data-tab="sound"]'), r = b.getBoundingClientRect();
        return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.closest('.tab') === b; });
      check(tabOk, 'sync mount throw: tab bar is not usable');
      await page.click('#tabbar .tab[data-tab="sound"]', {timeout: 3000}).catch(() => check(false, 'sync mount throw: tab click blocked'));
      check(await page.evaluate(() => location.hash) === '#sound', 'sync mount throw: tab click does not navigate');
      await page.context().close();
    }

    // 4. app.js does not load (404): after ?bootwait seconds the hint shows; kiosk mode reloads by itself, other modes do not
    {
      const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
      await page.route('**/panel/app.js', route => route.fulfill({status: 404, body: 'nope'}));
      await page.goto(`${base}/panel?bootwait=2#game`);
      check(await page.evaluate(() => (document.getElementById('boot-hint') ? getComputedStyle(document.getElementById('boot-hint')).display : 'missing')) === 'none', 'hint is visible right at the start');
      await page.waitForFunction(() => (document.getElementById('boot-hint') ? getComputedStyle(document.getElementById('boot-hint')).display : 'missing') !== 'none', null, {timeout: 6000})
        .catch(() => check(false, 'app.js 404: no hint within the timeout'));
      check(/Neu laden/.test(await page.locator('#boot-hint').textContent({timeout: 1000}).catch(() => '')), 'hint text lacks "Neu laden"');
      await page.context().close();
      const kp = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
      await kp.route('**/panel/app.js', route => route.fulfill({status: 404, body: 'nope'}));
      let loads = 0;
      kp.on('load', () => { loads++; });
      await kp.goto(`${base}/panel?kiosk=1&bootwait=1#game`);
      await new Promise(r => setTimeout(r, 4500));   // reloads at 1.5 s, then every 3 s
      check(loads >= 2, `kiosk: no automatic reload (loads: ${loads})`);
      await kp.context().close();
      const np = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
      await np.route('**/panel/app.js', route => route.fulfill({status: 404, body: 'nope'}));
      let nloads = 0;
      np.on('load', () => { nloads++; });
      await np.goto(`${base}/panel?bootwait=1#game`);
      await new Promise(r => setTimeout(r, 3500));
      check(nloads === 1, `no kiosk: page reloaded (${nloads})`);
      await np.context().close();
    }

    // 5. viewer role on #board: the placeholder goes with the board page
    {
      const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
      await page.route('**/api/session', async route => {
        const r = await route.fetch();
        await route.fulfill({response: r, json: {...(await r.json()), role: 'viewer'}});
      });
      await page.goto(`${base}/panel#board`);
      await page.waitForSelector('#boot', {state: 'detached', timeout: 10000}).catch(() => check(false, 'viewer on #board: placeholder stays up'));
      await page.context().close();
    }

    // 6. kiosk reload timers: a healthy start never reloads (endBoot stops them); a slow session reloads with the backoff
    // (1.5 x wait, then 3 x wait) because the dying page's endBoot keeps the counter; ?bootwait is clamped to 1..20 s
    {
      const hp = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
      let hloads = 0;
      hp.on('load', () => { hloads++; });
      await hp.goto(`${base}/panel?kiosk=1&bootwait=3#game`);   // 3 s: a loaded machine still renders before the reload at 4.5 s
      await new Promise(r => setTimeout(r, 6000));
      check(hloads === 1, `healthy kiosk start reloaded (loads: ${hloads})`);
      await hp.context().close();

      // a slow request of any kind: the reload aborts it, the dying page goes on (a slow /api/state is swallowed and it still
      // renders), and the backoff must hold: first reload after 1.5 x wait (3 s), the next one 3 x wait (6 s) after that, not 1.5 x
      // again. Measured as the gap between navigations, so a slow machine only makes the gaps longer (the broken gap is ~3 s)
      for (const slow of ['**/api/session', '**/api/state', '**/i18n/*.json']) {
        const sp = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
        const navs = [];
        sp.on('domcontentloaded', () => { navs.push(Date.now()); });   // once per document (no same-document navigations)
        await sp.route(slow, async route => { await new Promise(r => setTimeout(r, 30000)); await route.continue().catch(() => {}); });
        await sp.goto(`${base}/panel?kiosk=1&bootwait=2#game`, {waitUntil: 'commit'});
        for (const t0 = Date.now(); navs.length < 3 && Date.now() - t0 < 20000;) await new Promise(r => setTimeout(r, 200));
        const gaps = navs.slice(1).map((t, i) => (t - navs[i]) / 1000);
        check(navs.length >= 3, `slow ${slow}: fewer than 2 reloads within 20 s (navigations: ${navs.length})`);
        if (navs.length >= 3) check(gaps[1] >= 5, `slow ${slow}: backoff lost, second reload ${gaps[1].toFixed(1)} s after the first (want ~6 s; gaps ${gaps.map(g => g.toFixed(1)).join(', ')})`);
        await sp.context().close();
      }

      for (const bw of ['0.001', '-1', 'Infinity', 'abc']) {
        const cp = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
        let cloads = 0;
        cp.on('load', () => { cloads++; });
        await cp.route('**/panel/app.js', route => route.fulfill({status: 404, body: 'nope'}));
        await cp.goto(`${base}/panel?kiosk=1&bootwait=${bw}#game`);
        await new Promise(r => setTimeout(r, 2500));
        check(cloads <= 2, `bootwait=${bw}: not clamped to >= 1 s (loads: ${cloads})`);
        await cp.context().close();
      }
    }

    // 7. an app without endBoot (an old app.js from a stale cache): panel.html's own observer removes the placeholder once a page is
    // rendered into #view, stops the kiosk reload and clears the reload counter
    {
      const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
      await page.route('**/panel/app.js', async route => {
        const r = await route.fetch();
        const src = await r.text(), body = src.replace(/function endBoot\(rendered = true\) \{/, '$& return;');
        if (body === src) check(false, 'old-app case: endBoot not found in app.js (test needs an update)');
        await route.fulfill({response: r, body});
      });
      await page.addInitScript(() => { try { if (!sessionStorage.getItem('seeded')) { sessionStorage.setItem('seeded', '1'); sessionStorage.setItem('bootTries', '2'); } } catch { /* none */ } });
      let loads = 0;
      page.on('load', () => { loads++; });
      await page.goto(`${base}/panel?kiosk=1&bootwait=3#game`);
      await page.waitForSelector('#boot', {state: 'detached', timeout: 15000}).catch(() => check(false, 'app without endBoot: placeholder stays up'));
      await new Promise(r => setTimeout(r, 10000));   // past the kiosk reload (3 x 3 s with bootTries 2)
      check(loads === 1, `app without endBoot: the kiosk reload was not stopped (loads: ${loads})`);
      check(await page.evaluate(() => sessionStorage.getItem('bootTries')) === null, 'app without endBoot: reload counter not cleared');
      await page.context().close();
    }

    // 8. logo and "Wird geladen" (and the hint) fit any screen, also a phone in landscape
    {
      for (const [w, h] of [[1024, 600], [800, 480], [1280, 800], [390, 844], [844, 390], [320, 568], [568, 320]]) {
        const page = await (await browser.newContext({viewport: {width: w, height: h}})).newPage();
        await page.route('**/panel/app.js', route => route.fulfill({status: 404, body: 'x'}));
        await page.goto(`${base}/panel?bootwait=1#game`);
        await page.waitForFunction(() => getComputedStyle(document.getElementById('boot-hint')).display !== 'none', null, {timeout: 8000})
          .catch(() => check(false, `${w}x${h}: hint not shown`));
        const m = await page.evaluate(() => {
          const r = id => { const b = document.getElementById(id).getBoundingClientRect(); return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width}; };
          const hint = document.getElementById('boot-hint');
          return {hint: r('boot-hint'), logo: r('boot-logo'), text: r('boot-text'), sw: document.documentElement.scrollWidth, hintOverflow: hint.scrollWidth > hint.clientWidth};
        });
        const inside = b => b.l >= 0 && b.t >= 0 && b.r <= w && b.b <= h;
        const overlap = (a, b) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;
        check(inside(m.text), `${w}x${h}: "Wird geladen" outside the screen ${JSON.stringify(m.text)}`);
        check(inside(m.hint), `${w}x${h}: hint outside the screen`);
        check(inside(m.logo), `${w}x${h}: logo box outside the screen`);
        check(m.logo.w >= 80, `${w}x${h}: logo box too small (${m.logo.w})`);
        check(!overlap(m.hint, m.logo) && !overlap(m.hint, m.text), `${w}x${h}: hint overlaps logo or text`);
        check(!m.hintOverflow && m.sw <= w, `${w}x${h}: hint overflows or the page scrolls sideways`);
        if (w >= 800 && h >= 480) check(Math.abs(m.logo.w - Math.min(w, h) * 0.6) < 16, `${w}x${h}: logo box ${m.logo.w} px, not ~60vmin like loading.html`);
        await page.context().close();
      }
    }
  } finally {
    if (browser) await browser.close();
    if (srv) srv.kill('SIGTERM');
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (findings.length) { console.error('FINDINGS:\n- ' + findings.join('\n- ')); process.exit(1); }
  console.log('boot placeholder: ok');
}
main().catch(e => { console.error(e); process.exit(1); });
