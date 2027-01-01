// Issue #564 (the pregame on the rink panel): AC1 "Verwerfen" on the Start page's Spielvorbereitung bar, AC2 it stays gone after a restart,
// AC3 the phone remote QR on the hobby league pregame, AC4 the QR only on an unlocked panel, AC5 the pregame page fits 800x480.
//   node tests/pregame_564_check.mjs [--shots DIR]     Real headless browser against the mock server (pregame_564_serve.py) on a private
// port. Exit code 1 on a failure. Needs playwright (NODE_PATH) and PYTHON.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {post} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..');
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
const until = async (fn, ms = 6000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

let srv = null, data = null, base = '', phoneBase = '', port = 0;
async function start() {
  srv = spawn(process.env.PYTHON || 'python', [path.join(HERE, 'pregame_564_serve.py'), String(port), data], {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  drainPipes(srv);
  await waitUp(base);
}
async function stop() {
  if (!srv) return;
  const p = srv; srv = null;
  if (p.exitCode !== null) return;
  await new Promise(r => { const t = setTimeout(() => p.kill('SIGKILL'), 3000); p.once('exit', () => { clearTimeout(t); r(); }); p.kill('SIGTERM'); });
}

const visible = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); return !!e && e.getClientRects().length > 0; }, sel);
const state = page => page.evaluate(() => fetch('/api/state').then(r => r.json()));
const hobbyTile = async page => {       // picked on the Start page, as the operator does: the bar knows it then
  await page.evaluate(() => { location.hash = '#start'; });
  await page.locator('.page-start button', {hasText: /^Hobby/}).first().click();
  await page.waitForSelector('.page-pregame:not([hidden])');
};

async function run(browser) {
  for (const lang of ['de', 'en']) {
    const ctx = await browser.newContext({viewport: {width: 800, height: 480}, hasTouch: true});
    await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
    const page = await ctx.newPage();
    const errors = []; page.on('pageerror', e => errors.push(String(e)));
    await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
    await post(page, '/api/admin/unlock', {pin: '0000'});
    await post(page, '/api/config', {language: lang});
    await post(page, '/api/eisplan/config', {url: 'https://calendar.example.invalid/ical/synthetic-id/private-x/basic.ics'});
    const day = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
    check(await until(() => page.evaluate(d => fetch('/api/eisplan?date=' + d).then(r => r.json()).then(j => j.entries?.length > 0), day)), 'the Eisplan is loaded (its card is on the pregame)');
    await post(page, '/api/reset'); await post(page, '/api/admin/lock');
    await page.reload(); await page.waitForSelector('.page-start .tile-cell, .page-start .tile');

    // AC3 + AC4, the panel locked: the line and the key, no code and no request for one
    let asked = 0; page.on('request', r => { if (r.url().includes('/pairing')) asked++; });
    await hobbyTile(page);
    check(await until(() => visible(page, '.pg-phone-key')), `AC3 ${lang}: the hobby pregame offers the phone in the left column`);
    check(await page.evaluate(() => !!document.querySelector('.pg-music .pg-phone-line')?.textContent.trim()), `AC3 ${lang}: with a short line`);
    await page.waitForTimeout(600);
    check(asked === 0 && !(await visible(page, '.pg-phone-qr')), `AC4 ${lang}: a locked panel shows no QR code and asks for none`);
    await layout(page, `${lang} locked`);
    await shot(page, `after-pregame-hobby-locked-${lang}-800x480`);

    // AC3: the PIN, then the code in the column; it pairs an operator remote (/r/), the existing flow
    const code = page.waitForResponse(r => r.url().includes('/api/eismeister/pairing'));
    await page.click('.pg-phone-key');
    for (const d of '0000') await page.locator('#dialog-root button', {hasText: new RegExp(`^${d}$`)}).click();
    await page.locator('#dialog-root button', {hasText: /^(Entsperren|Unlock)$/}).click();
    const {url} = await (await code).json();
    check(await until(() => visible(page, '.pg-phone-qr svg')), `AC3 ${lang}: the QR code shows on the page, no dialog (${await page.locator('#dialog-root .scrim').count()})`);
    check(/\/r\/[A-Za-z0-9_-]+$/.test(url), `AC3 ${lang}: the code is the operator pairing link`);
    check(await page.evaluate(() => { const q = document.querySelector('.pg-phone-qr').getBoundingClientRect(), c = document.querySelector('.pg-music').getBoundingClientRect(); return q.top >= c.top && q.bottom <= c.bottom && q.width >= 110; }),
      `AC3 ${lang}: the whole code is in view in the left column without scrolling`);
    await layout(page, `${lang} with the code`);
    await shot(page, `after-pregame-hobby-qr-${lang}-800x480`);
    // AC5 with the countdown's keys too, and with long team names
    await post(page, '/api/team/home', {name: 'Sportgemeinschaft Beispielheim Eisbaeren'}); await post(page, '/api/team/guest', {name: 'Wintersportverein Musterstadt'});
    await post(page, '/api/pregame', {mode: 'countdown'});
    await until(() => visible(page, '.pg-cd-go'));
    await layout(page, `${lang} countdown`);
    await shot(page, `after-pregame-hobby-countdown-${lang}-800x480`);
    await post(page, '/api/pregame', {mode: 'clock'});
    // the phone is another device: it comes from ::1, which this server does not take for the panel (pregame_564_serve.py)
    const phone = await browser.newContext({viewport: {width: 390, height: 844}});
    const pp = await phone.newPage();
    const phoneSession = () => pp.evaluate(() => fetch('/api/session').then(r => r.json()));
    await pp.goto(`${phoneBase}/api/session`);
    const before = await phoneSession();
    check(before.role === 'viewer' && !before.paired, `AC3 ${lang}: before the scan the phone is no operator (${before.role})`);
    await pp.goto(url.replace(/^https?:\/\/[^/]+/, phoneBase)); await pp.waitForSelector('#app[data-role="operator"]');
    const after = await phoneSession();
    check(new URL(pp.url()).pathname === '/panel' && after.role === 'operator' && after.paired === true,
      `AC3 ${lang}: scanning it opens the panel on the phone, paired to this clock (${after.role}, paired ${after.paired})`);
    await phone.close();
    // AC4: the PIN was for the code only; leaving the pregame locks again and the code is gone
    await page.evaluate(() => { location.hash = '#start'; });
    check(await until(() => page.evaluate(() => fetch('/api/session').then(r => r.json()).then(s => s.role === 'operator'))), `AC4 ${lang}: leaving the page locks the admin area again`);
    // AC4: the PIN for the code only does not outlive a reload of the panel either (the code goes with the page)
    await hobbyTile(page);
    await until(() => visible(page, '.pg-phone-key'));
    await page.click('.pg-phone-key');
    for (const d of '0000') await page.locator('#dialog-root button', {hasText: new RegExp(`^${d}$`)}).click();
    await page.locator('#dialog-root button', {hasText: /^(Entsperren|Unlock)$/}).click();
    check(await until(() => visible(page, '.pg-phone-qr svg')), `AC4 ${lang}: the code shows again after the PIN`);
    await page.reload(); await page.waitForSelector('#app[data-role]');
    check(await until(() => page.evaluate(() => fetch('/api/session').then(r => r.json()).then(s => s.role === 'operator'))), `AC4 ${lang}: a reload with the code open locks the admin area again`);
    check(await until(() => visible(page, '.pg-phone-key')) && !(await visible(page, '.pg-phone-qr svg')), `AC4 ${lang}: after the reload the pregame shows the key, no code`);
    await page.evaluate(() => { location.hash = '#start'; });

    // AC1: Verwerfen on the Start page
    await post(page, '/api/team/home', {name: 'Beispielheim'}); await post(page, '/api/team/guest', {name: 'Musterstadt'});
    check(await until(() => visible(page, '.resume-discard-pre')), `AC1 ${lang}: the Spielvorbereitung bar has a Verwerfen button`);
    await shot(page, `after-start-bar-${lang}-800x480`);
    await page.click('.resume-discard-pre');
    await page.locator('#dialog-root .dialog-actions button:not(.btn-danger)').first().click();
    check(await visible(page, '.resume-running') && (await state(page)).home.name === 'Beispielheim', `AC1 ${lang}: the confirm can be declined, nothing changes`);
    await page.click('.resume-discard-pre');
    await page.click('#dialog-root .dialog-actions .btn-danger');
    check(await until(async () => !(await visible(page, '.resume-running'))), `AC1 ${lang}: after the confirm the bar is gone`);
    const s = await state(page);
    check(!s.home.name && !s.guest.name && s.preset === 'DEB_SENIOR', `AC1 ${lang}: teams and mode are discarded (${s.home.name}, ${s.guest.name}, ${s.preset})`);

    // AC2: a restart of the clock and a reload of the panel
    await stop(); await start();
    await page.reload(); await page.waitForSelector('.page-start .tile-cell, .page-start .tile');
    await page.waitForTimeout(800);
    check(!(await visible(page, '.resume-running')) && !(await visible(page, '.resume-card')), `AC2 ${lang}: after a restart the bar stays gone and nothing is offered to resume`);
    check(errors.length === 0, `no page errors ${lang} (${errors.join('; ')})`);
    await ctx.close();
  }
}

// AC5: nothing to scroll in the main column, nothing over anything else
async function layout(page, tag) {
  await page.waitForSelector('.pg-eis:not([hidden])', {state: 'attached'});
  await page.waitForTimeout(300);
  const m = await page.evaluate(() => {
    const mid = document.querySelector('.pg-mid'), mb = mid.getBoundingClientRect();
    const boxes = [...document.querySelectorAll('.pg-teams, .pg-mid > .clash-bar, .pg-clock-card, .pg-mid > .pg-actions, .pg-mid > .pg-eis, .pg-centre > .pg-setup, .pg-begin-box')]
      .filter(e => e.getClientRects().length).map(e => ({n: e.className, inMid: mid.contains(e), r: e.getBoundingClientRect()}));
    const over = [];
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i].r, b = boxes[j].r;
      if (a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5) over.push(`${boxes[i].n} / ${boxes[j].n}`);
    }
    const out = boxes.filter(x => x.r.bottom > (x.inMid ? mb.bottom : innerHeight) + 0.5).map(x => x.n);
    return {sh: mid.scrollHeight, ch: mid.clientHeight, over, out, doc: document.documentElement.scrollHeight, vh: innerHeight};
  });
  check(m.sh <= m.ch && m.doc <= m.vh, `AC5 ${tag}: the main column does not scroll (${m.sh} of ${m.ch})`);
  check(!m.over.length && !m.out.length, `AC5 ${tag}: nothing overlaps or is cut off (${[...m.over, ...m.out].join('; ')})`);
}

async function main() {
  port = await freePort();
  base = `http://127.0.0.1:${port}`;
  phoneBase = `http://[::1]:${port}`;
  data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-pg564-data-'));
  let browser;
  try {
    await start();
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser);
  } finally {
    if (browser) await browser.close();
    await stop();
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(async e => { console.error(e); await stop(); process.exit(2); });
