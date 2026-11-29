// node tests/pwa_eismeister_check.mjs: the browser-level check of the Eismeister home-screen app (issue #75), like pwa_manifest_check.mjs.
// Starts `serve --mock` on a private port on the LAN address (a loopback client is the panel, never a paired device), opens the
// permanent Eismeister link in a Chromium context and asserts with the browser's own manifest pipeline (CDP Page.getAppManifest) that
// the manifest Chromium fetched carries this device's start_url /e/app/<token> once the page asked for its app link. An unpaired browser
// gets /panel, and the app link pairs a fresh context (the iOS standalone case) as the same operator device.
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
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-pwa-eis-data-'));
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
  const admin = await browser.newContext(vp);
  assert.equal((await admin.request.post(LOC + '/api/admin/unlock', {data: {pin: '0000'}})).status(), 200);
  const link = await (await admin.request.post(LOC + '/api/eismeister/link', {data: {}})).json();
  const url = link.url.replace(/^https?:\/\/[^/]+/, LAN);

  const pcCtx = await browser.newContext(vp);
  const pc = await pcCtx.newPage();
  await pc.goto(url);
  await pc.waitForURL(LAN + '/panel#eismeister');
  await pc.waitForSelector('.eis-btn');                               // the panel booted and asked for its app link
  await pc.waitForFunction(() => document.querySelector('link[rel="manifest"]').href.includes('?v='));
  const app = (await pcCtx.cookies()).find(c => c.name === 'su_app');
  assert.ok(app && app.value.length >= 43, 'su_app cookie');
  await pc.waitForTimeout(1000);
  const m = await manifestOf(pc);
  assert.equal(m.start, '/e/app/' + app.value, 'Chromium fetched the manifest with the device cookie: ' + JSON.stringify(m.errors));
  console.log('ok   paired Eismeister: Page.getAppManifest start_url is /e/app/<device token>');

  const anon = await browser.newPage(vp);
  await anon.goto(LAN + '/panel');
  await anon.waitForTimeout(1000);
  assert.equal((await manifestOf(anon)).start, '/panel');
  console.log('ok   unpaired browser: start_url /panel, no token');

  const installed = await browser.newContext(vp);                     // the iOS standalone app: empty cookie storage
  const page = await installed.newPage();
  await page.goto(LAN + m.start);
  await page.waitForURL(LAN + '/panel#eismeister');
  assert.equal((await (await installed.request.get(LAN + '/api/session')).json()).role, 'operator');
  console.log('ok   app link pairs a fresh browser context as the same operator device');

  // a second Eismeister device opens the first one's app link: confirm page, the tap switches it
  const bCtx = await browser.newContext(vp);
  const b = await bCtx.newPage();
  await b.goto(url);
  await b.waitForURL(LAN + '/panel#eismeister');
  const bBefore = (await bCtx.cookies()).find(c => c.name === 'su_op').value;
  assert.notEqual(bBefore, app.value);
  await b.goto(LAN + m.start);
  await b.waitForSelector('form button');
  assert.equal((await bCtx.cookies()).find(c => c.name === 'su_op').value, bBefore);
  await Promise.all([b.waitForURL(LAN + '/panel#eismeister'), b.click('form button')]);
  assert.equal((await bCtx.cookies()).find(c => c.name === 'su_op').value, app.value, 'after the confirm tap B is A');
  console.log('ok   second device: confirm page, tap, B is now device A');
} catch (e) {
  failed = true;
  console.error('FAIL', e.message);
} finally {
  await browser?.close();
  srv.kill('SIGTERM');
  fs.rmSync(data, {recursive: true, force: true});
}
process.exit(failed ? 1 : 0);
