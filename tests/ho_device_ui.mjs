// Rendered check of the "HockeyOnline-Gerät" card in Admin > System (issue #194, web/panel/admin-hodevice.js) at 1280x800
// (the 10.1" panel) and 800x480 (the fallback size): not enrolled (the real mock server), enrolled (a stubbed status with
// a long name and two venues), the enroll flow (stubbed answer: the code leaves the input, the facts show) and a revoke
// that hockey-online cannot confirm (the "Nur hier entfernen" question). At every step: the card is in the window's
// width, nothing inside it is cut off sideways, every control is at least 55 x 55 px, no two controls overlap and there
// are at least 8 px between neighbouring controls, and the token never reaches the page.
// Starts `python -m stadionuhr serve --mock` on a private port; it never talks to hockey-online (the routes are stubbed).
//
//   node tests/ho_device_ui.mjs [--shots DIR]
// Exit code 1 on a finding. Needs playwright (NODE_PATH) and its chromium. The python of the server: $PYTHON, else "python".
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
const SHOTS = (i => (i < 0 ? null : args[i + 1]))(args.indexOf('--shots'));
const MIN = 55, MIN_GAP = 8;
const SIZES = [[1280, 800], [800, 480]];
const TOKEN = 'T'.repeat(43);
const ENROLLED = {enrolled: true, label: 'Türkheim Hauptuhr an der Nordtribüne mit sehr langem Namen', venue: ['Eisstadion Türkheim', 'Eishalle Türkheim Nebenfeld'], enrolled_at: '2026-12-05T18:00:00+00:00'};
const NOT_ENROLLED = {enrolled: false, label: null, venue: [], enrolled_at: null};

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

// geometry of the card: runs in the page
const MEASURE = ({min, gap}) => {
  const card = document.getElementById('hodevice-card');
  if (!card) return {bad: ['card not mounted']};
  const bad = [];
  const R = e => e.getBoundingClientRect();
  const shown = e => { const r = R(e); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && !e.closest('[hidden]'); };
  const desc = e => e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).trim().split(/\s+/).join('.') : '');
  const c = R(card);
  if (c.left < -0.5 || c.right > innerWidth + 0.5) bad.push(`card outside the window (${Math.round(c.left)}..${Math.round(c.right)} of ${innerWidth})`);
  if (card.scrollWidth > card.clientWidth + 1) bad.push(`card content cut sideways (${card.scrollWidth} in ${card.clientWidth})`);
  for (const e of card.querySelectorAll('*')) {
    if (!shown(e) || e.children.length) continue;
    const r = R(e);
    if (r.right > c.right + 0.5 || r.left < c.left - 0.5) bad.push(`${desc(e)} sticks out of the card`);
    if (e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX !== 'visible' && !/INPUT|TEXTAREA/.test(e.tagName)) bad.push(`${desc(e)} text cut (${e.scrollWidth} in ${e.clientWidth})`);
  }
  const ctl = [...card.querySelectorAll('button, input, select, textarea, a[href]')].filter(shown);
  for (const e of ctl) {
    const r = R(e);
    if (r.width < min - 0.5 || r.height < min - 0.5) bad.push(`${desc(e)} is ${Math.round(r.width)}x${Math.round(r.height)} (needs ${min})`);
  }
  for (let i = 0; i < ctl.length; i++) for (let j = i + 1; j < ctl.length; j++) {
    const a = R(ctl[i]), b = R(ctl[j]);
    const dx = Math.max(0, Math.max(a.left, b.left) - Math.min(a.right, b.right));
    const dy = Math.max(0, Math.max(a.top, b.top) - Math.min(a.bottom, b.bottom));
    if (dx === 0 && dy === 0) bad.push(`${desc(ctl[i])} overlaps ${desc(ctl[j])}`);
    else if (Math.max(dx, dy) < gap - 0.5) bad.push(`${desc(ctl[i])} and ${desc(ctl[j])} only ${Math.max(dx, dy).toFixed(1)} px apart`);
  }
  return {bad, controls: ctl.map(desc), text: card.innerText};
};

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-hodevice-ui-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, STADIONUHR_HO_BASE: 'http://127.0.0.1:9'}, stdio: ['ignore', 'ignore', 'pipe']});
  let srvErr = '';
  srv.stderr.on('data', d => { srvErr += d; });
  let browser;
  const findings = [];
  const base = `http://127.0.0.1:${port}`;
  try {
    await waitPort(port);
    browser = await chromium.launch();
    for (const [w, hgt] of SIZES) {
      const ctx = await browser.newContext({viewport: {width: w, height: hgt}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      await page.goto(base + '/panel');
      await page.evaluate(() => fetch('/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})}));
      let status = NOT_ENROLLED;
      let revokeFails = true;
      await page.route('**/api/ho/device', r => r.fulfill({json: status}));
      await page.route('**/api/ho/device/enroll', async r => {
        const body = JSON.parse(r.request().postData() || '{}');
        if (body.code !== 'ABCD-EFGH-JKMN-PQRS' || Object.keys(body).length !== 1) return r.fulfill({status: 422, json: {detail: {code: 'bad_body', message: 'x'}}});
        status = ENROLLED;
        return r.fulfill({json: {...ENROLLED, token: undefined}});
      });
      await page.route('**/api/ho/device/revoke', async r => {
        const body = JSON.parse(r.request().postData() || '{}');
        if (!body.local_only && revokeFails) return r.fulfill({status: 503, json: {detail: {code: 'unreachable', message: 'x'}}});
        status = NOT_ENROLLED;
        return r.fulfill({json: {...NOT_ENROLLED, revoked: body.local_only ? 'local' : 'server'}});
      });
      const open = async () => {
        await page.goto('about:blank');                // a fresh load: the role and the card are read at boot
        await page.goto(base + '/panel#admin/system');
        await page.waitForSelector('#app[data-role="admin"]', {state: 'attached', timeout: 15000});
        await page.waitForSelector('#hodevice-card', {timeout: 10000});
        await page.waitForTimeout(400);
        await page.locator('#hodevice-card').scrollIntoViewIfNeeded();
      };
      const check = async name => {
        const r = await page.evaluate(MEASURE, {min: MIN, gap: MIN_GAP});
        for (const b of r.bad) findings.push(`${w}x${hgt} ${name}: ${b}`);
        if (r.text && r.text.includes(TOKEN)) findings.push(`${w}x${hgt} ${name}: the token is on the page`);
        if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.locator('#hodevice-card').screenshot({path: path.join(SHOTS, `${w}x${hgt}-${name}.png`)}); }
        return r;
      };
      // not enrolled
      await open();
      let r = await check('not-enrolled');
      if (!r.controls || !r.controls.some(c => c.includes('hodevice-enroll'))) findings.push(`${w}x${hgt}: no "Anmelden" button`);
      if (r.controls && r.controls.some(c => c.includes('hodevice-revoke'))) findings.push(`${w}x${hgt}: "Gerät abmelden" shown while not enrolled`);
      // enroll through the card
      await page.fill('#hodevice-card .hodevice-code', 'ABCD-EFGH-JKMN-PQRS');
      if (await page.locator('#hodevice-card .hodevice-label').count()) findings.push(`${w}x${hgt}: a name input (the owner's label wins)`);
      await page.click('#hodevice-card .hodevice-enroll');
      await page.waitForSelector('#hodevice-card .hodevice-revoke', {state: 'visible', timeout: 5000});
      r = await check('enrolled');
      if (!r.text.includes('Eisstadion Türkheim; Eishalle Türkheim Nebenfeld')) findings.push(`${w}x${hgt}: the venue is not shown`);
      if (!r.text.includes('Türkheim Hauptuhr')) findings.push(`${w}x${hgt}: the label is not shown`);
      if ((await page.inputValue('#hodevice-card .hodevice-code')) !== '') findings.push(`${w}x${hgt}: the code stays in the input`);
      // a fresh load while enrolled
      await open();
      await check('enrolled-reload');
      // revoke: hockey-online cannot be reached, then "Nur hier entfernen"
      await page.click('#hodevice-card .hodevice-revoke');
      await page.waitForSelector('#dialog-root .dialog', {timeout: 5000});
      await page.click('#dialog-root .dialog .btn-danger');
      const localOnly = page.locator('#dialog-root .dialog .btn-danger', {hasText: 'Nur hier entfernen'});
      try {
        await localOnly.waitFor({state: 'visible', timeout: 5000});
      } catch {
        findings.push(`${w}x${hgt}: no local-only question after a failed revoke`);
        await ctx.close();
        continue;
      }
      await page.waitForTimeout(300);
      await localOnly.click();
      await page.waitForSelector('#hodevice-card .hodevice-enroll', {state: 'visible', timeout: 5000});
      r = await check('after-local-only');
      if (!/Betreiber/.test(r.text)) findings.push(`${w}x${hgt}: no hint to ask the operator after a local-only removal`);
      revokeFails = false;
      for (const e of errors) findings.push(`${w}x${hgt}: page error ${e}`);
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
  console.log(`ho device card: ok (${SIZES.map(s => s.join('x')).join(', ')})`);
}
main().catch(e => { console.error(e); process.exit(1); });
