// node tests/pwa_manifest_check.mjs: the browser-level check of the trainer home-screen app (issue #75). Starts `serve --mock` on a
// private port on the LAN address (a loopback client is the panel, never a trainer), pairs a Chromium context as a trainer phone
// and asserts with the browser's own manifest pipeline (CDP Page.getAppManifest) that the manifest Chromium fetched carries this
// device's start_url /t/app/<token>: browsers fetch a manifest without cookies unless the link says crossorigin="use-credentials".
// Also: an unpaired browser gets /trainer, and the app link pairs a fresh context (the iOS standalone case) as the same device.
// Needs a non-loopback IPv4 address; exits 0 with a note when there is none.
import {spawn} from 'node:child_process';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';

const require = createRequire(import.meta.url);
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const lan = Object.values(os.networkInterfaces()).flat().find(i => i && i.family === 'IPv4' && !i.internal)?.address;
if (!lan) { console.log('no LAN address: skipped'); process.exit(0); }
const port = await new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); s.on('error', rej); });
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-pwa-data-'));
const LAN = `http://${lan}:${port}`, LOC = `http://127.0.0.1:${port}`;
const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '0.0.0.0', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')], {stdio: 'ignore'});
let browser, failed = false;
const manifestOf = async page => {
  const cdp = await page.context().newCDPSession(page);
  const m = await cdp.send('Page.getAppManifest');
  return {start: JSON.parse(m.data || '{}').start_url, errors: m.errors};
};
try {
  for (let i = 0; i < 80; i++) { try { if ((await fetch(LOC + '/api/state')).ok) break; } catch { /* starting */ } await new Promise(r => setTimeout(r, 500)); }
  const {chromium} = loadPlaywright();
  browser = await chromium.launch();
  const vp = {viewport: {width: 390, height: 844}};
  const phoneCtx = await browser.newContext(vp);
  const q = await (await phoneCtx.request.post(LOC + '/api/trainer/pairing', {data: {}})).json();
  const phone = await phoneCtx.newPage();
  await phone.goto(q.url.replace(/^https?:\/\/[^/]+/, LAN));
  await phone.waitForURL(LAN + '/trainer');
  const app = (await phoneCtx.cookies()).find(c => c.name === 'su_app');
  assert.ok(app && app.value.length >= 43, 'su_app cookie');
  await phone.waitForTimeout(1000);
  const m = await manifestOf(phone);
  assert.equal(m.start, '/t/app/' + app.value, 'Chromium fetched the manifest with the device cookie: ' + JSON.stringify(m.errors));
  console.log('ok   paired trainer: Page.getAppManifest start_url is /t/app/<device token>');

  const anon = await browser.newPage(vp);
  await anon.goto(LAN + '/trainer');
  await anon.waitForTimeout(1000);
  assert.equal((await manifestOf(anon)).start, '/trainer');
  console.log('ok   unpaired browser: start_url /trainer, no token');

  const installed = await browser.newContext(vp);                     // the iOS standalone app: empty cookie storage
  const page = await installed.newPage();
  await page.goto(LAN + m.start);
  await page.waitForURL(LAN + '/trainer');
  assert.equal((await (await installed.request.get(LAN + '/api/session')).json()).role, 'trainer');
  console.log('ok   app link pairs a fresh browser context as the trainer');

  // phone B (another trainer device) opens A's app link: a confirm page, the tap switches it to A (the form POST carries a real
  // Origin: a no-referrer policy on the confirm page makes Chromium send "Origin: null", which the server refuses)
  const bCtx = await browser.newContext(vp);
  const qb = await (await bCtx.request.post(LOC + '/api/trainer/pairing', {data: {}})).json();
  const b = await bCtx.newPage();
  await b.goto(qb.url.replace(/^https?:\/\/[^/]+/, LAN));
  await b.waitForURL(LAN + '/trainer');
  const bBefore = (await bCtx.cookies()).find(c => c.name === 'su_op').value;
  assert.notEqual(bBefore, app.value);
  await b.goto(LAN + m.start);
  await b.waitForSelector('form button');                              // the confirm page, nothing switched yet
  assert.equal((await bCtx.cookies()).find(c => c.name === 'su_op').value, bBefore);
  await Promise.all([b.waitForURL(LAN + '/trainer'), b.click('form button')]);
  assert.equal((await bCtx.cookies()).find(c => c.name === 'su_op').value, app.value, 'after the confirm tap B is A');
  console.log('ok   paired phone B: confirm page, tap, B is now device A');
} catch (e) {
  failed = true;
  console.error('FAIL', e.message);
} finally {
  await browser?.close();
  srv.kill('SIGTERM');
  fs.rmSync(data, {recursive: true, force: true});
}
process.exit(failed ? 1 : 0);
