// Tafel editor of the Testmodus (issue #235), web/panel/admin-testboard.js and the mock of /api/test/send.
//   node tests/testmode_board_check.mjs [--shots DIR]
// Headless browser against `serve --mock` on a private port, at two phone sizes (portrait) and two wider ones: the board fits without
// sideways scroll, every digit is at least 36 px tall, tapping digits and entering characters (digit, blank, a Versuch letter, a
// score code) sends nothing, one tap on "Tafel senden" posts the whole board, a header letter is refused on the client, and a
// Versuch character sets experimental. Exit code 1 on a finding. Needs playwright (NODE_PATH); python: $PYTHON, browser: $CHROMIUM_PATH.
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
const SHOTS = (i => (i < 0 ? null : args[i + 1]))(args.indexOf('--shots'));
const SIZES = [[360, 740], [390, 844], [800, 480], [1280, 800]];   // the two phone sizes are portrait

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

const MIN_DIGIT = 36;

// geometry of the board: runs in the page
const MEASURE = ({min}) => {
  const root = document.querySelector('.page-testmode');
  const bad = [];
  if (!root || !root.querySelector('.tm-board')) return {bad: ['board card not mounted']};
  if (root.scrollWidth > root.clientWidth + 1) bad.push(`page content cut sideways (${root.scrollWidth} in ${root.clientWidth})`);
  const digits = root.querySelectorAll('.tm-board .tm-digit');
  if (digits.length !== 4 + 5 + 8) bad.push(`${digits.length} digits (needs 17)`);
  for (const e of root.querySelectorAll('.tm-board button, .tm-board input')) {
    const r = e.getBoundingClientRect();
    if (r.width <= 0 || e.closest('[hidden]')) continue;
    if (r.right > innerWidth + 0.5 || r.left < -0.5) bad.push(`${e.className} outside the window`);
    if (e.classList.contains('tm-digit') && r.height < min) bad.push(`digit ${e.getAttribute('aria-label')} is ${Math.round(r.height)} high (needs ${min})`);
  }
  const face = root.querySelector('.tm-board-face').getBoundingClientRect();
  for (const e of root.querySelectorAll('.tm-board-face button')) { const r = e.getBoundingClientRect(); if (r.right > face.right + 0.5 || r.left < face.left - 0.5) bad.push(`${e.getAttribute('aria-label')} outside the board`); }
  return {bad};
};

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-tm235-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, STADIONUHR_HO_BASE: 'http://127.0.0.1:9'}, stdio: ['ignore', 'ignore', 'pipe']});
  drainPipes(srv);
  let browser;
  const findings = [];
  const base = `http://127.0.0.1:${port}`;
  try {
    await waitPort(port);
    browser = await chromium.launch({headless: true, executablePath: process.env.CHROMIUM_PATH || undefined});
    for (const [w, hgt] of SIZES) {
      const tag = `${w}x${hgt}`;
      const bad = m => findings.push(`${tag}: ${m}`);
      const ctx = await browser.newContext({viewport: {width: w, height: hgt}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      const calls = () => page.evaluate(() => window.__panelMock.calls.slice());
      const cell = label => page.locator(`.tm-board .tm-digit[aria-label^="${label}"]`);
      const key = name => page.locator('.tm-board-keys:not(.tm-board-nibbles) .tm-key', {hasText: name}).first();
      await page.goto(`${base}/panel?mock=1&role=admin&testmode=1#admin/test`);
      await page.waitForSelector('.tm-board .tm-digit', {timeout: 15000});
      await page.locator('.tm-send-board').scrollIntoViewIfNeeded();
      for (const m of (await page.evaluate(MEASURE, {min: MIN_DIGIT})).bad) bad(m);
      if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.locator('.tm-board-face').screenshot({path: path.join(SHOTS, `${tag}-board.png`)}); }

      await page.evaluate(() => { window.__panelMock.calls.length = 0; });
      await cell('Uhr 1').click();                                   // the clock, first digit: 5
      await key('5').click();
      await cell('Uhr 2').click();
      await key('9').click();
      await cell('Uhr 4').click();                                   // a Versuch letter
      await page.locator('.tm-board-raw').fill('Z');
      await cell('Heim 2').click();                                  // the home score, second digit: 3
      await key('3').click();
      await cell('Gast 1').click();                                  // a score code (nibble C = "<") through its chip
      await page.locator('.tm-board-nibbles .tm-key', {hasText: 'C'}).click();
      await cell('Periode').click();
      await key('2').click();
      await cell('Strafe Gast 2. 2').click();                        // guest penalty row 2, digit 2
      await key('7').click();
      await cell('Strafe Heim 1. 1').click();                        // blank stays blank
      await key('Leer').click();
      await page.locator('.tm-lamp').first().click();               // home lamp 1
      if ((await calls()).length) bad(`tapping digits sent something: ${(await calls()).join(' | ')}`);
      if ((await cell('Uhr 4').getAttribute('aria-label')).indexOf('Versuch') < 0) bad('the raw cell is not marked Versuch');
      if (!(await cell('Uhr 4').evaluate(e => e.classList.contains('tm-raw')))) bad('the raw cell has no tm-raw mark');

      await page.locator('.tm-board-raw').fill('a');                  // a header byte: refused, nothing changes
      await page.waitForTimeout(150);
      if ((await cell('Periode').innerText()) !== '2') bad('a header letter changed the period cell');
      await page.locator('.tm-send-board').click();
      await page.waitForTimeout(300);
      const sent = (await calls()).filter(c => c.startsWith('/api/test/send'));
      const want = {kind: 'board', time: [5, 9, null, 'Z'], score: [null, 3, '<', null, 2],
        pen: {home: [[null, null], [null, null]], guest: [[null, null], [null, 7]]}, lamps: {home: [true, false], guest: [false, false]}, experimental: true};
      if (sent.length !== 1) bad(`send posted ${sent.length} times: ${sent.join(' | ')}`);
      else if (JSON.stringify(JSON.parse(sent[0].slice('/api/test/send '.length))) !== JSON.stringify(want)) bad(`body ${sent[0]} (wanted ${JSON.stringify(want)})`);
      await page.waitForFunction(() => /Tafel/.test(document.querySelector('.tm-log')?.innerText || ''), null, {timeout: 3000}).catch(() => bad('no log entry for the board send'));

      // without a Versuch character: experimental false
      await page.evaluate(() => { window.__panelMock.calls.length = 0; });
      await cell('Uhr 4').click();
      await key('Leer').click();
      await cell('Gast 1').click();
      await key('Leer').click();
      await page.locator('.tm-send-board').click();
      await page.waitForTimeout(300);
      const second = (await calls()).filter(c => c.startsWith('/api/test/send'));
      if (second.length !== 1 || JSON.parse(second[0].slice('/api/test/send '.length)).experimental !== false) bad(`second send: ${second.join(' | ')}`);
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
    process.exit(1);
  }
  console.log(`testmode board 235: ok (${SIZES.map(s => s.join('x')).join(', ')})`);
}
main().catch(e => { console.error(e); process.exit(1); });
