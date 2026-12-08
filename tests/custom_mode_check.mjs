// Eigener Modus (#172) in a real browser: save a custom mode with changed horn switches, reload the page, pick it from the saved list,
// start it and read the horns on the server. Before the fix the save was refused (422 extra_forbidden horns).
//
//   node tests/custom_mode_check.mjs     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python of the server: $PYTHON.
//   $CHROME: path of a chromium executable (optional).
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

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'su-custom-mode-'));
const port = await freePort(), base = `http://127.0.0.1:${port}`;
let srv = null, browser = null;
const horns = async () => (await (await fetch(base + '/api/state')).json()).horns;
try {
  srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', path.join(tmp, 'data'), '--captures', path.join(tmp, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  if (!await until(async () => { try { return (await fetch(base + '/panel')).ok; } catch { return false; } }, 60000)) throw new Error('server did not start');
  browser = await loadPlaywright().chromium.launch(process.env.CHROME ? {executablePath: process.env.CHROME} : {});
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, locale: 'de-DE'});
  const page = await ctx.newPage();
  const statuses = [];
  page.on('response', r => { if (r.url().endsWith('/api/presets/custom') && r.request().method() === 'POST') statuses.push(r.status()); });
  const ready = async () => { await page.waitForSelector('.page-custom .switch-row'); };
  await page.goto(base + '/panel#custom');
  await ready();

  // a mode with the period-end and timeout-end horns off, the intermission-end horn on
  const rows = page.locator('.page-custom .switch-row');
  const label = async i => (await rows.nth(i).textContent()).trim();
  const idx = {};
  for (let i = 0, n = await rows.count(); i < n; i++) idx[await label(i)] = i;
  const pick = async text => { const k = Object.keys(idx).find(l => l.includes(text)); if (k === undefined) throw new Error('no switch ' + text); return rows.nth(idx[k]).locator('input'); };
  const periodEnd = await pick('Drittelende'), timeoutEnd = await pick('Auszeit');
  const warning = await pick('3 Min vor Pausenende');       // #253: the intermission warning horn, on in a new mode
  check(await warning.isChecked(), 'the warning horn switch is on in a new mode');
  await warning.uncheck({force: true});
  await periodEnd.uncheck({force: true});
  await timeoutEnd.uncheck({force: true});
  await page.fill('.page-custom .field-name input', 'Hupentest');
  await page.click('.page-custom button:has-text("Speichern")');
  check(await until(() => statuses.length > 0, 10000), 'the save was sent');
  check(statuses[0] === 200, `the save is accepted (status ${statuses[0]})`);
  const listed = await (await fetch(base + '/api/presets/custom')).json();
  check(listed.length === 1 && listed[0].horns?.period_end === false && listed[0].horns?.timeout_end === false && listed[0].horns?.intermission_end === true,
    'the server keeps the horn switches with the preset ' + JSON.stringify(listed[0]?.horns));

  // reload, pick it from the saved list, start it
  await page.reload();
  await ready();
  const chip = page.locator('.page-custom .chip-btn', {hasText: 'Hupentest'});
  await chip.waitFor();
  await chip.click();
  check(listed[0].intermission_warning_s === 0, 'the server keeps the warning off (intermission_warning_s ' + listed[0].intermission_warning_s + ')');
  const again = page.locator('.page-custom .switch-row input');
  const states = [];
  for (let i = 0, n = await again.count(); i < n; i++) states.push([(await rows.nth(i).textContent()).trim(), await again.nth(i).isChecked()]);
  const on = text => states.find(([l]) => l.includes(text))?.[1];
  check(on('Drittelende') === false && on('Auszeit') === false && on('Pausenende') !== false && on('3 Min vor') === false, 'the saved mode fills the form with its switches ' + JSON.stringify(states));
  await page.click('.page-custom button:has-text("Spiel starten")');
  await page.waitForFunction(() => location.hash === '#game', null, {timeout: 10000});
  const h = await horns();
  check(h.period_end === false && h.intermission_end === true && h.timeout_end === false && h.intermission_warning === false, 'the horns on the server after the start: ' + JSON.stringify(h));

  // an unsaved start sends the form's warning switch too (#253)
  await page.goto(base + '/panel#custom');
  await ready();
  const w2 = await pick('3 Min vor Pausenende');
  await w2.uncheck({force: true});
  await page.click('.page-custom button:has-text("Spiel starten")');
  await page.waitForFunction(() => location.hash === '#game', null, {timeout: 10000});
  check((await horns()).intermission_warning === false, 'an unsaved start with the warning switch off: the server has it off');
} catch (e) { console.log('FAIL: ' + (e && e.stack || e)); failed++; } finally {
  if (browser) await browser.close().catch(() => {});
  if (srv && srv.exitCode === null) { const gone = new Promise(r => srv.once('exit', r)); srv.kill('SIGTERM'); setTimeout(() => srv.kill('SIGKILL'), 8000).unref(); await gone; }
  fs.rmSync(tmp, {recursive: true, force: true});
}
console.log(failed ? `${failed} FAILED` : 'all ok');
process.exit(failed ? 1 : 0);
