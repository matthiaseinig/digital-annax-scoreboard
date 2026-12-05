// Line test card (issue #185) on Admin > System against `serve --mock` on a private port: choose XP, XD or both, the
// expected picture and the garbage steps are on screen, Start pauses the normal sending (state link.line_test), Stop
// resumes it, a game on the board refuses the start with its message, leaving the page ends a running test.
//
//   node tests/line_test_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). $PYTHON: server python.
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
const SHOTS = process.argv.includes('--shots') ? process.argv[process.argv.indexOf('--shots') + 1] : null;
if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const sleep = ms => new Promise(r => setTimeout(r, ms));

let srv, browser;
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'linetest-'));
try {
  const port = await freePort();
  srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/session')).ok) break; } catch { /* starting */ } await sleep(300); }
  browser = await loadPlaywright().chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
  const page = await ctx.newPage();
  await page.request.post(`${base}/api/admin/unlock`, {data: {pin: '0000'}});
  const linkTest = async () => (await (await page.request.get(base + '/api/state')).json()).link.line_test;
  await page.goto(base + '/#admin/system');
  await page.waitForSelector('#linetest-card');
  const card = page.locator('#linetest-card');
  await card.scrollIntoViewIfNeeded();
  const text = () => card.innerText();
  check((await text()).includes('12 : 10') && (await text()).includes('DN ist der Pfosten näher an J1'), 'expected picture and the plug hint are on screen');
  check((await text()).includes('4 = DP') && (await text()).includes('5 = DN'), 'socket pin numbers are on screen');
  await card.getByRole('button', {name: 'XD', exact: true}).click();
  check(!(await text()).includes('Spielstand 12 : 10, Drittel 1, ruhig'), 'XD only does not promise the score picture');
  await card.getByRole('button', {name: 'XP', exact: true}).click();
  check((await text()).includes('Spielstand 12 : 10, Drittel 1, ruhig'), 'XP only: 12 : 10, period 1, steady');
  await card.getByRole('button', {name: 'XP und XD'}).click();
  await card.getByRole('button', {name: 'Test starten'}).click();
  await page.waitForFunction(() => document.querySelector('#linetest-card')?.innerText.includes('Normales Senden pausiert'));
  check(await linkTest() === true, 'start pauses the normal sending (state link.line_test)');
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, 'line-test-1280x800.png')});
  await card.getByRole('button', {name: 'Stopp'}).click();
  await page.waitForFunction(() => document.querySelector('#linetest-card')?.innerText.includes('Der Test läuft nicht'));
  check(await linkTest() === false, 'stop resumes the normal sending');
  // leaving the page ends a running test
  await card.getByRole('button', {name: 'Test starten'}).click();
  await page.waitForFunction(() => document.querySelector('#linetest-card')?.innerText.includes('Normales Senden pausiert'));
  await page.evaluate(() => { location.hash = '#admin'; });
  for (let i = 0; i < 20 && await linkTest(); i++) await sleep(100);
  check(await linkTest() === false, 'leaving the page ends the test');
  // a game on the board refuses
  await page.request.post(base + '/api/clock/start', {data: {}}); await page.request.post(base + '/api/clock/stop', {data: {}});
  await page.goto(base + '/#admin/system');
  await page.waitForSelector('#linetest-card');
  await page.waitForFunction(() => document.querySelector('#linetest-card')?.innerText.includes('Spiel steht auf der Tafel'));
  check(await page.locator('#linetest-card').getByRole('button', {name: 'Test starten'}).isDisabled(), 'a game on the board disables the start and says why');
  const r = await page.request.post(base + '/api/system/line-test/start', {data: {line: 'xp'}});
  check(r.status() === 409, 'the server refuses the start with a game on the board');
} finally {
  if (browser) await browser.close();
  if (srv) {   // wait for the server to exit before its data folder goes (it writes there while it shuts down)
    const exited = new Promise(res => srv.once('exit', res));
    srv.kill('SIGTERM');
    if (await Promise.race([exited.then(() => true), sleep(8000).then(() => false)]) === false) { srv.kill('SIGKILL'); await exited; }
  }
  fs.rmSync(data, {recursive: true, force: true});
}
console.log(failures.length ? `${failures.length} FAILED` : 'all ok');
process.exit(failures.length ? 1 : 0);
