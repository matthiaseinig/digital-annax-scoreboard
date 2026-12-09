// Licht-Check on the Eismeister page (issue #285), in a real headless browser against `serve --mock` (Daslight simulator,
// tests/light_check_243_serve.py), at 1280x800 and 390x844. The Eismeister's "Eisdisco" button must run the same check as the panel's tile:
//   1  the checklist opens with the panel's texts (de.json), the Eisdisco is not started yet
//   2  dismissing starts nothing; "Ohne Licht starten" and "Starten" start it (the check never blocks)
//   3  Freier Lauf, Eiskunstlauf and Training start at once, without a check; without a Daslight PC the Eisdisco starts at once
//   4  the trainer phone cannot start the Eisdisco at all (POST /api/disco kind disco is 403, tests/test_trainer_app.py): no check is needed there
//   node tests/eismeister_light_285_check.mjs     Exit code 1 on a failure. Needs playwright (NODE_PATH); $PYTHON is the server's python.
// Headless only; every process it starts is stopped at the end.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const de = JSON.parse(fs.readFileSync(path.join(ROOT, 'stadionuhr/web/i18n/de.json'), 'utf8'));
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const until = async (cond, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await sleep(60); } return false; };
const servers = [];

async function startServer(noLights) {
  const port = await freePort(), ctl = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-eis285-'));
  const srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests/light_check_243_serve.py'), String(ctl), ...(noLights ? ['--no-lights'] : []),
    '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap'), '--pin', '0000'],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  servers.push({srv, data});
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 150; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await sleep(200); }
  return {base};
}
const json = (base, p, body) => fetch(base + p, body === undefined ? {} : {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body)}).then(r => r.json());
const active = async (base) => { const d = (await json(base, '/api/state')).disco; return d?.active ? d.kind : null; };

async function newPage(browser, base, size) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#eismeister`);
  await page.waitForSelector('.eis-disco');
  return {ctx, page};
}

async function run(browser, size, L, N) {
  const tag = `${size.w}x${size.h}`;
  const {base} = L;
  await json(base, '/api/disco', {active: false});
  let {ctx, page} = await newPage(browser, base, size);
  await page.click('.eis-disco');
  await page.waitForSelector('.dialog-lcheck');
  check((await page.locator('.dialog-lcheck').innerText()).includes(de['lcheck.intro.disco']), tag + ': the Eismeister Eisdisco button opens the panel check, same text');
  check(await page.locator('.lcheck-start').innerText() === de['lcheck.start'] && await page.locator('.lcheck-nolight').innerText() === de['lcheck.noLight'], tag + ': same buttons "Starten" and "Ohne Licht starten"');
  check(await active(base) === null, tag + ': nothing started while the check is open');
  await page.click('.dialog-lcheck .dialog-x');
  await sleep(300);
  check(await active(base) === null && await page.locator('.dialog-lcheck').count() === 0, tag + ': dismissing starts nothing');
  await page.click('.eis-disco');
  await page.waitForSelector('.dialog-lcheck');
  await page.click('.lcheck-nolight');
  check(await until(async () => await active(base) === 'disco'), tag + ': "Ohne Licht starten" starts the Eisdisco');
  await json(base, '/api/disco', {active: false});
  await sleep(300);
  await page.click('.eis-disco');
  await page.waitForSelector('.dialog-lcheck');
  await page.click('.lcheck-start');
  check(await until(async () => await active(base) === 'disco'), tag + ': "Starten" starts the Eisdisco');
  await json(base, '/api/disco', {active: false});
  await sleep(300);
  for (const k of ['free', 'figure', 'training']) {
    await page.click('.eis-' + k);
    check(await until(async () => await active(base) === k) && await page.locator('.dialog-lcheck').count() === 0, tag + ': ' + k + ' starts at once, no check');
    await json(base, '/api/disco', {active: false});
    await sleep(300);
  }
  await ctx.close();

  ({ctx, page} = await newPage(browser, N.base, size));
  await page.click('.eis-disco');
  check(await until(async () => await active(N.base) === 'disco') && await page.locator('.dialog-lcheck').count() === 0, tag + ': without a Daslight PC the Eisdisco starts at once');
  await json(N.base, '/api/disco', {active: false});
  await ctx.close();
}

const {chromium} = loadPlaywright();
let browser;
try {
  const L = await startServer(false), N = await startServer(true);
  for (let i = 0; i < 100; i++) { if ((await json(L.base, '/api/light/status')).connection === 'online') break; await sleep(200); }
  browser = await chromium.launch({headless: true});
  for (const size of [{w: 1280, h: 800}, {w: 390, h: 844}]) await run(browser, size, L, N);
} catch (e) {
  failures.push(String(e && e.stack || e));
  console.error(e);
} finally {
  if (browser) await browser.close();
  for (const {srv, data} of servers) { srv.kill('SIGTERM'); await sleep(200); try { fs.rmSync(data, {recursive: true, force: true}); } catch { /* gone */ } }
}
if (failures.length) { console.error(`\n${failures.length} failure(s)`); process.exit(1); }
console.log('\nall checks passed');
