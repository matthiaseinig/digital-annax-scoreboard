// Testmodus panel UI (issue #223), web/panel/{testmode,admin-testmode}.js and mock.js (the panel's ?mock=1 routes for /api/test).
//   node tests/testmode_panel_check.mjs [--shots DIR]
// Real browser against `serve --mock` on a private port, at 1280x800 and 800x480: entering through the admin tile (with the
// confirmation, and the clock-running refusal), the banner on the Start, Spiel and admin pages, HUPE and START locked with the hint
// (nothing reaches the server), every send button posts the right body, bad time and hex post nothing, the horn behind its confirm
// dialog, the settings, "Alles stoppen", the log including an error entry, leaving with its confirmation, and no overflow or too
// small controls on the test page. TM_REAL=1: the panel runs with ?realtest=1 (no /api/test mock) against the real backend of
// `serve --mock` (admin unlocked with the default PIN); the bodies are read from the requests, the content of the log entries is not compared.
// Exit code 1 on a finding. Needs playwright (NODE_PATH); python: $PYTHON, browser: $CHROMIUM_PATH.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {postTo} from './guard_answer.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const SHOTS = (i => (i < 0 ? null : args[i + 1]))(args.indexOf('--shots'));
const SIZES = [[1280, 800], [800, 480], [390, 844], [360, 740]];   // the two phone sizes (portrait) are where the top bar wraps to more rows
const MIN = 44;
const BANNER = 'TESTMODUS: Das Gerät sendet nichts von selbst';
const REAL = process.env.TM_REAL === '1';
const Q = REAL ? '&realtest=1' : '';
const HINT = 'Testmodus aktiv: senden nur auf der Testseite';

function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright')]) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
async function waitPort(port) {
  for (let i = 0; i < 150; i++) {
    try { const r = await fetch(`http://127.0.0.1:${port}/api/session`); if (r.ok) return; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not start');
}

// geometry of the test page: runs in the page
const MEASURE = ({min}) => {
  const root = document.querySelector('.page-testmode');
  if (!root) return {bad: ['test page not mounted']};
  const bad = [];
  const R = e => e.getBoundingClientRect();
  const shown = e => { const r = R(e); return r.width > 0 && r.height > 0 && !e.closest('[hidden]'); };
  const desc = e => e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).trim().split(/\s+/).join('.') : '');
  if (root.scrollWidth > root.clientWidth + 1) bad.push(`page content cut sideways (${root.scrollWidth} in ${root.clientWidth})`);
  for (const e of root.querySelectorAll('button, input:not([type=checkbox])')) {
    if (!shown(e)) continue;
    const r = R(e);
    if (r.right > innerWidth + 0.5 || r.left < -0.5) bad.push(`${desc(e)} outside the window`);
    if (r.height < min - 0.5) bad.push(`${desc(e)} is ${Math.round(r.width)}x${Math.round(r.height)} (needs ${min} high)`);
  }
  return {bad};
};

// the banner is fully visible and no top bar control overlaps it: runs in the page
const BANNER_CLEAR = () => {
  const b = document.querySelector('.tm-banner');
  if (!b || b.hidden) return ['banner missing'];
  const out = [], r = b.getBoundingClientRect();
  if (r.height < 1 || r.left < -0.5 || r.right > innerWidth + 0.5 || r.top < -0.5 || r.bottom > innerHeight + 0.5) out.push(`not inside the window: ${JSON.stringify(r)}`);
  if (b.scrollWidth > b.clientWidth + 1 || b.scrollHeight > b.clientHeight + 1) out.push('banner content cut off');
  const hit = (x, y) => { const e = document.elementFromPoint(x, y); return !!e && b.contains(e); };
  for (const [fx, fy] of [[0.5, 0.5], [0.1, 0.5], [0.9, 0.5], [0.5, 0.15], [0.5, 0.85]]) {
    if (!hit(r.left + r.width * fx, r.top + r.height * fy)) out.push(`covered at ${fx},${fy}`);
  }
  for (const e of document.querySelectorAll('#tabbar button, #tabbar a, #tabbar input, #tabbar [role=button], #tabbar svg, #tabbar .tab-clock')) {
    const c = e.getBoundingClientRect();
    if (c.width <= 0 || c.height <= 0 || e.closest('[hidden]')) continue;
    if (c.left < r.right - 0.5 && c.right > r.left + 0.5 && c.top < r.bottom - 0.5 && c.bottom > r.top + 0.5) out.push(`overlaps ${e.tagName.toLowerCase()}.${String(e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className).trim().split(/\s+/).join('.')}`);
  }
  return out;
};

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-tm223-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, STADIONUHR_HO_BASE: 'http://127.0.0.1:9'}, stdio: ['ignore', 'ignore', 'pipe']});
  let srvErr = '';
  srv.stderr.on('data', d => { srvErr += d; });
  let browser;
  const findings = [];
  const base = `http://127.0.0.1:${port}`;
  try {
    await waitPort(port);
    browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH || undefined});
    for (const [w, hgt] of SIZES) {
      const tag = `${w}x${hgt}`;
      const bad = m => findings.push(`${tag}: ${m}`);
      const ctx = await browser.newContext({viewport: {width: w, height: hgt}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      const real = [];
      page.on('request', r => { if (r.method() === 'POST') real.push(new URL(r.url()).pathname); });
      const seen = [];            // TM_REAL: what the panel posted to /api/test
      page.on('request', r => { if (r.method() === 'POST' && new URL(r.url()).pathname.startsWith('/api/test')) seen.push(`${new URL(r.url()).pathname} ${r.postData() || ''}`.trim()); });
      const calls = () => (REAL ? Promise.resolve(seen.slice()) : page.evaluate(() => window.__panelMock.calls.slice()));
      const clear = async () => { if (!REAL) await page.evaluate(() => { window.__panelMock.calls.length = 0; }); seen.length = 0; real.length = 0; };
      const shot = async name => {
        if (!SHOTS) return;
        await page.evaluate(() => { const t = document.getElementById('toast'); if (t) t.hidden = true; });
        fs.mkdirSync(SHOTS, {recursive: true});
        await page.screenshot({path: path.join(SHOTS, `${tag}-${name}.png`)});
      };
      const expectPost = async (what, wanted) => {
        const c = await calls();
        if (!c.includes(wanted)) bad(`${what}: expected "${wanted}", got ${c.join(' | ') || 'nothing'}`);
      };
      const confirm = async (what, ok) => {
        await page.waitForSelector('#dialog-root .dialog-small', {timeout: 3000});
        const btns = page.locator('#dialog-root .dialog-small .dialog-actions .btn');
        await (ok ? btns.last() : btns.first()).click();
        await page.waitForSelector('#dialog-root .dialog-small', {state: 'detached', timeout: 3000}).catch(() => bad(`${what}: dialog stays`));
      };
      const bannerOn = () => page.evaluate(() => { const b = document.querySelector('.tm-banner'); return !!b && !b.hidden && b.getBoundingClientRect().height > 0; });
      const toastText = () => page.evaluate(() => { const t = document.getElementById('toast'); return t && !t.hidden ? t.textContent : ''; });

      await postTo(base, '/api/reset');
      if (REAL) await ctx.request.post(`${base}/api/admin/unlock`, {data: {pin: '0000'}, headers: {Origin: base}});
      await page.goto(`${base}/panel?mock=1&role=admin${Q}#admin`);
      await page.waitForSelector('.tile-admin', {timeout: 15000});
      if (await bannerOn()) bad('banner shown before the test mode');

      // enter through the admin tile: the clock refusal first, then the confirmation
      await page.locator('.tile-admin', {hasText: 'Testmodus'}).click();
      await page.waitForSelector('.page-testmode', {timeout: 5000});
      await page.waitForFunction(() => /Testmodus starten/.test(document.querySelector('.page-testmode')?.innerText || ''), null, {timeout: 5000});
      await shot('intro');
      if (!REAL) {
        await page.evaluate(() => { window.__panelMock.mf.clockRunning = true; });
        await page.waitForTimeout(400);
        await clear();
        await page.getByRole('button', {name: 'Testmodus starten'}).click();
        await confirm('enter', true);
        await page.waitForTimeout(400);
        if (!/Uhr läuft/.test(await toastText())) bad(`no clock-running message: "${await toastText()}"`);
        await page.evaluate(() => { window.__panelMock.mf.clockRunning = false; });
        await page.waitForTimeout(400);
      }
      await clear();
      await page.getByRole('button', {name: 'Testmodus starten'}).click();
      await confirm('enter cancel', false);
      await page.waitForTimeout(300);
      if ((await calls()).some(p => p.includes('/api/test/enter'))) bad('enter posted without the confirmation');
      await page.getByRole('button', {name: 'Testmodus starten'}).click();
      await confirm('enter', true);
      await page.waitForSelector('.tm-stop', {timeout: 5000});
      await expectPost('enter', '/api/test/enter {}');
      await page.waitForFunction(() => document.querySelector('.tm-banner') && !document.querySelector('.tm-banner').hidden, null, {timeout: 5000}).catch(() => bad('banner not shown after entering'));
      if ((await page.locator('.tm-banner').innerText()).trim() !== BANNER) bad(`banner text "${await page.locator('.tm-banner').innerText()}"`);
      if (!/A\/B am Stecker/.test(await page.locator('.page-testmode').innerText())) bad('no polarity hint');
      await shot('active');

      // every screen: banner, HUPE and START locked, nothing reaches the server
      await page.evaluate(() => fetch('/api/pregame/begin', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{"override":true}'}));
      for (const hash of ['#start', '#game', '#admin', '#eismeister']) {
        await page.evaluate(h => { location.hash = h; }, hash);
        await page.waitForTimeout(500);
        if (!(await bannerOn())) bad(`banner missing on ${hash}`);
        const geo = await page.evaluate(() => { const b = document.querySelector('.tm-banner').getBoundingClientRect(), v = document.getElementById('view').getBoundingClientRect(), t = document.getElementById('tabbar').getBoundingClientRect(); return {b: [b.top, b.bottom], v: v.top, t: t.bottom, vw: innerWidth, br: b.right}; });
        if (geo.b[0] < geo.t - 0.5 || geo.b[1] > geo.v + 0.5 || geo.br > geo.vw + 0.5) bad(`banner overlaps its neighbours on ${hash}: ${JSON.stringify(geo)}`);
        for (const m of await page.evaluate(BANNER_CLEAR)) bad(`banner on ${hash}: ${m}`);
      }
      await page.evaluate(() => { location.hash = '#game'; });
      await page.waitForSelector('.page-game .startstop', {timeout: 10000});
      await shot('game-banner');
      const horn = page.locator('.g-horn-top');
      if ((await horn.getAttribute('aria-disabled')) !== 'true') bad('HUPE not aria-disabled while active');
      await clear();
      await horn.click({force: true});
      await page.waitForTimeout(300);
      if (!(await toastText()).includes(HINT)) bad(`no hint on HUPE: "${await toastText()}"`);
      await horn.dispatchEvent('pointerdown');
      const start = page.locator('.page-game .startstop');
      if ((await start.getAttribute('aria-disabled')) !== 'true') bad('START not aria-disabled while active');
      await start.click({force: true});
      await page.keyboard.press('Space');
      await page.waitForTimeout(400);
      if (real.some(p => /horn|clock/.test(p))) bad(`HUPE or START reached the server: ${real.join(' | ')}`);
      if ((await calls()).length) bad(`HUPE or START sent something: ${(await calls()).join(' | ')}`);
      await page.evaluate(() => { location.hash = '#start'; });
      await page.waitForTimeout(500);
      if (!(await bannerOn())) bad('banner missing on the start page');
      await shot('start-banner');

      // the test page: every send button posts the right body
      await page.evaluate(() => { location.hash = '#admin/test'; });
      await page.waitForSelector('.tm-stop', {timeout: 5000});
      const press = async (sel, wanted, what) => { await clear(); await page.locator(sel).click(); await page.waitForTimeout(250); await expectPost(what, wanted); };
      const lines = await page.locator('.tm-lines .seg').allInnerTexts();
      if (!lines.length || lines[0] !== 'XP') bad(`line buttons: ${lines.join(',')}`);
      const hasXD = lines.includes('XD');
      if (hasXD) await press('.tm-lines .seg:has-text("XD")', '/api/test/settings {"line":"XD"}', 'line XD');
      await press('.tm-bauds .seg:has-text("9600")', '/api/test/settings {"baud":9600}', 'baud 9600');
      await press('.tm-parities .seg:has-text("(E)")', '/api/test/settings {"parity":"E"}', 'parity E');
      await page.waitForFunction(() => (!document.querySelector('.tm-lines .seg:nth-child(2)') || document.querySelector('.tm-lines .seg.selected')?.textContent === 'XD') && document.querySelector('.tm-bauds .seg.selected')?.textContent === '9600', null, {timeout: 3000}).catch(() => bad('selected line/baud not shown'));
      await press('.tm-send-pattern', '/api/test/send {"kind":"pattern"}', 'pattern');
      await page.locator('.page-testmode .switch-row').click();
      await press('.tm-send-pattern', '/api/test/send {"kind":"pattern","repeat":true}', 'pattern repeat');
      await page.waitForFunction(() => /Wiederholung läuft/.test(document.querySelector('.tm-stop-row')?.innerText || ''), null, {timeout: 3000}).catch(() => bad('repeat status not shown'));
      await press('.tm-stop', '/api/test/stop {}', 'stop all');
      await page.waitForFunction(() => /Es läuft nichts/.test(document.querySelector('.tm-stop-row')?.innerText || ''), null, {timeout: 3000}).catch(() => bad('stop did not clear the repeat status'));
      await page.fill('.tm-time', '9:05');
      await press('.tm-send-digits', '/api/test/send {"kind":"digits","time":"09:05"}', 'digits');
      await page.fill('.tm-time', '99:99');
      await clear();
      await page.locator('.tm-send-digits').click();
      await page.waitForTimeout(250);
      if ((await calls()).length) bad('a bad time was posted');
      await press('.tm-send-segments', '/api/test/send {"kind":"segments"}', 'segments');
      await press('.tm-send-blank', '/api/test/send {"kind":"blank"}', 'blank');
      await press('.tm-send-penalty', '/api/test/send {"kind":"penalty"}', 'penalty');
      await press('.tm-send-score', '/api/test/send {"kind":"score","home":3,"away":2}', 'score');
      await page.locator('.tm-score .stepper').first().locator('.stepper-btn').last().click();
      await press('.tm-send-score', '/api/test/send {"kind":"score","home":4,"away":2}', 'score after +');
      await page.fill('.tm-hex', 'aa 55 00');
      await press('.tm-send-hex', '/api/test/send {"kind":"hex","hex":"aa 55 00"}', 'hex');
      await page.fill('.tm-hex', 'zz');
      await clear();
      await page.locator('.tm-send-hex').click();
      await page.waitForTimeout(250);
      if ((await calls()).length) bad('bad hex was posted');

      // a send still pending: another tap shows "Bitte warten" (not dropped silently), and leaving is never dropped
      await page.evaluate(() => {
        const f = window.fetch;
        window.__slowSend = true;
        window.fetch = async (input, init) => {
          const r = await f(input, init);
          if (window.__slowSend && /\/api\/test\/send$/.test(new URL(typeof input === 'string' ? input : input.url, location.href).pathname)) await new Promise(res => setTimeout(res, 1200));
          return r;
        };
      });
      await clear();
      await page.locator('.tm-send-blank').click();
      await page.waitForTimeout(150);
      await page.locator('.tm-send-segments').click();
      await page.waitForTimeout(150);
      if (!/Bitte warten, Senden läuft/.test(await toastText())) bad(`no wait toast for a tap during a pending send: "${await toastText()}"`);
      if ((await calls()).some(p => p.includes('"segments"'))) bad('a tap during a pending send was posted');
      await page.getByRole('button', {name: 'Testmodus beenden'}).click();
      await page.waitForSelector('#dialog-root .dialog-small', {timeout: 3000});
      await page.evaluate(() => { window.__slowSend = false; });
      await confirm('leave while sending', false);
      await page.waitForTimeout(1300);
      await clear();
      // pending again; leave (confirmed) must post even though the guard is busy
      await page.evaluate(() => { window.__slowSend = true; });
      await page.locator('.tm-send-blank').click();
      await page.waitForTimeout(150);
      await page.getByRole('button', {name: 'Testmodus beenden'}).click();
      await confirm('leave while sending', true);
      await page.waitForTimeout(300);
      if (!(await calls()).includes('/api/test/leave {"confirm":true}')) bad('leave was dropped while a send was pending');
      await page.waitForSelector('.tm-stop', {state: 'detached', timeout: 5000}).catch(() => bad('test page stays after leaving while sending'));
      await page.evaluate(() => { window.__slowSend = false; });
      await page.waitForTimeout(1200);
      // back into the test mode for the rest of the run
      await page.evaluate(() => { location.hash = '#admin/test'; });
      await page.getByRole('button', {name: 'Testmodus starten'}).click();
      await confirm('enter again', true);
      await page.waitForSelector('.tm-stop', {timeout: 5000});

      // the horn: only behind its confirm dialog
      await clear();
      await page.locator('.tm-send-horn').click();
      await confirm('horn cancel', false);
      await page.waitForTimeout(250);
      if ((await calls()).length) bad('horn posted without the confirmation');
      await page.locator('.tm-send-horn').click();
      await confirm('horn', true);
      await page.waitForTimeout(300);
      await expectPost('horn', '/api/test/send {"kind":"horn","confirm":true}');

      // the log: newest first, an error entry in the warning colour
      if (!REAL) {
        await page.evaluate(() => { window.__panelMock.tm.fail = true; });
        await press('.tm-send-blank', '/api/test/send {"kind":"blank"}', 'blank (failing)');
        await page.waitForSelector('.tm-entry.tm-bad', {timeout: 3000}).catch(() => bad('no error entry in the log'));
        const first = (await page.locator('.tm-entry').first().innerText()).replace(/\s+/g, ' ');
        if (!/Leer.*XD 9600 E.*Fehler.*Schreibfehler/.test(first)) bad(`newest entry (error): ${first}`);
      }
      const entries = await page.locator('.tm-entry').allInnerTexts();
      if (entries.length < 8) bad(`log has ${entries.length} entries`);
      const hornEntry = entries.find(e => /Hupe/.test(e));
      if (!hornEntry || !/OK/.test(hornEntry) || (!REAL && !/02 48 03/.test(hornEntry))) bad(`horn entry: ${hornEntry}`);
      if (!REAL && !entries.some(e => /Hex[\s\S]*AA 55 00/.test(e))) bad('hex entry missing');
      if (!REAL && !entries.some(e => /Zeit[\s\S]*09:05/.test(e))) bad('digits entry (decoded 09:05) missing');
      const wide = await page.evaluate(() => [...document.querySelectorAll('.tm-entry')].filter(e => e.scrollWidth > e.clientWidth + 1).length);
      if (wide) bad(`${wide} log entries wider than their row`);
      await shot('log');
      const m = await page.evaluate(MEASURE, {min: MIN});
      for (const b of m.bad) bad(`test page: ${b}`);

      // leave: the question first
      await clear();
      await page.getByRole('button', {name: 'Testmodus beenden'}).click();
      await confirm('leave cancel', false);
      await page.waitForTimeout(250);
      if ((await calls()).some(p => p.includes('/leave'))) bad('leave posted without the confirmation');
      if (!(await bannerOn())) bad('banner gone after cancelling the leave');
      await page.getByRole('button', {name: 'Testmodus beenden'}).click();
      await confirm('leave', true);
      await page.waitForSelector('.tm-stop', {state: 'detached', timeout: 5000}).catch(() => bad('test page stays after leaving'));
      await expectPost('leave', '/api/test/leave {"confirm":true}');
      await page.waitForFunction(() => document.querySelector('.tm-banner')?.hidden === true, null, {timeout: 5000}).catch(() => bad('banner stays after leaving'));
      await page.evaluate(() => { location.hash = '#game'; });
      await page.waitForSelector('.page-game .startstop', {timeout: 10000});
      if ((await page.locator('.g-horn-top').getAttribute('aria-disabled')) === 'true') bad('HUPE stays locked after leaving');
      if ((await page.locator('.page-game .startstop').getAttribute('aria-disabled')) === 'true') bad('START stays locked after leaving');
      await clear();
      await page.locator('.page-game .startstop').click();
      await page.waitForTimeout(300);
      if (!real.includes('/api/clock/toggle')) bad('START after leaving did not reach the server');

      // already active at load (state from the server): banner on every screen at once
      if (!REAL) {
        await page.goto('about:blank');
        await page.goto(`${base}/panel?mock=1&role=operator&testmode=1#start`);
        await page.waitForSelector('.tm-banner:not([hidden])', {timeout: 10000}).catch(() => bad('banner not shown when loading in test mode'));
      }
      for (const e of errors) bad(`page error ${e}`);
      await ctx.close();
    }
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
    await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
    fs.rmSync(data, {recursive: true, force: true});
  }
  if (findings.length) {
    console.log(findings.join('\n'));
    if (srvErr && process.env.DEBUG) console.error(srvErr.slice(-2000));
    process.exit(1);
  }
  console.log(`testmode panel 223${REAL ? ' (real backend)' : ''}: ok (${SIZES.map(s => s.join('x')).join(', ')})`);
}
main().catch(e => { console.error(e); process.exit(1); });
