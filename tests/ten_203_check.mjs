// #203: a 10 sits beside its own player's row, a running 10 takes a lamp before a waiting one (rule 4), a 10 without a lamp
// counts in the reserve (#249: shown in the third 10-min box), the reserve dialog offers every kind (10, 2+10).
// Real browser against `serve --mock` on a private port, 1280x800. The penalties are made through the public API.
//   node tests/ten_203_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python: $PYTHON.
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
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const SHOTS = opt('--shots');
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
  throw new Error('server did not start');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const settle = (page, ms = 700) => page.waitForTimeout(ms);
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const add = (page, team, number, minutes, misconduct = false) => post(page, '/api/penalty/add', {team, number, minutes, double: false, name: '', misconduct});
const texts = (page, sel) => page.evaluate(s => [...document.querySelectorAll(s)].map(e => e.textContent.replace(/\s+/g, ' ').trim()), sel);

async function run(browser, base) {
  const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, colorScheme: 'dark'});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  await add(page, 'home', 5, 10);               // A: a 10
  await add(page, 'home', 9, 2, true);          // B: 2+10
  await page.reload(); await page.waitForSelector('#app[data-role]'); await settle(page, 900);
  const rows = () => texts(page, '.g-home .g-pen-row .g-pen');
  const tiles = () => texts(page, '.g-home .g-pen-row .m-tile');
  check(await until(async () => (await rows())[0].includes('#9')), `owner: B's 2 is on row 1 (${(await rows())[0]})`);
  const t = await tiles();
  check(t[0].includes('#9') && t[0].includes('wartet'), `owner: B's 10 shares row 1 with B's 2, waiting (${t[0]})`);
  check(t[1].includes('#5') && !t[1].includes('wartet'), `owner: A's 10 runs on the other lamp (${t[1]})`);
  const lamp = await page.evaluate(() => [...document.querySelectorAll('.g-home .g-pen-row .m-tile .lamp')].map(e => e.classList.contains('on')));
  check(lamp[0] === false && lamp[1] === true, `owner: only A's lamp is lit (${lamp})`);
  await shot(page, 'spiel-owner-1280x800');
  await add(page, 'home', 7, 10);               // a third 10 runs and needs a lamp: B's waiting 10 gives up the lamp beside its 2
  // #249: the 10s of the reserve list are in the third 10-min box beside the reserve row, which shows only minors and majors
  check(await until(async () => /#9/.test((await tiles())[2] || '') && /wartet/.test((await tiles())[2] || '')), `third 10: B's waiting 10 goes to the third box (${(await tiles())[2]})`);
  check((await tiles())[0].includes('#7') && (await tiles())[1].includes('#5'), `third 10: both lamps show running 10s, A's keeps its lamp (${await tiles()})`);
  check(!/#9/.test((await texts(page, '.g-home .g-pen-reserve'))[0]), 'third 10: the reserve row does not show the 10');
  await add(page, 'home', 8, 10);               // a fourth: it counts in the reserve, before the waiting one
  const q = await page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => s.home.queued_penalties.map(p => [p.number, p.misconduct, p.waiting, p.remaining])));
  check(q.length === 2 && q[0][0] === 8 && q[0][2] === false && q[0][3] > 0 && q[1][0] === 9 && q[1][2] === true && q.every(x => x[1] === true),
    `fourth 10 counts without a lamp, B's waits behind it (${JSON.stringify(q)})`);
  await shot(page, 'spiel-four-tens-1280x800');
  // the reserve of a team with nothing waiting offers every kind
  await page.click('.g-guest .g-pen-reserve');
  await page.waitForSelector('#dialog-root .pen-kinds');
  const kinds = await page.evaluate(() => [...document.querySelectorAll('#dialog-root .pen-kind')].map(b => b.dataset.kind));
  check(['2', '2+2', '2+10', '5', '10', '5+SD'].every(k => kinds.includes(k)), `reserve dialog offers all kinds (${kinds})`);
  await shot(page, 'reserve-dialog-1280x800');
  await page.keyboard.press('Escape');
  const st = await page.evaluate(() => fetch('/api/state').then(r => r.json()));
  check(st.home.misconduct_rows.map(r => r.number).sort().join() === '5,7' && st.home.penalties.every(p => p.length !== 600), 'state json keeps the 10s misconducts, never a penalty row');
  await ctx.close();
}

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-ten203-data-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch();
    await run(browser, base);
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
    await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
