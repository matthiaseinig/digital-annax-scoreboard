// Issue #336 AC1: the arrangement of the event keys (Auszeit, Torhueter, Strafe, plus the Verlauf action keys) is the one of #492 (see BASELINE).
//   Two servers run side by side: this tree, and the baseline tree (git archive into a temp dir). In each state the boxes of the keys are compared.
//   States: pregame, running, period end, game end; 2 and 3 penalty rows; 800x480, 800x420 (a kiosk viewport under the 431 px breakpoint) and 390x844.
//   node tests/event_keys_336_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH) and git.
import {spawn, execFileSync} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {post} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const SHOTS = opt('--shots');
// #336 asked for the arrangement of before #332. Two later changes moved these keys on purpose at 800x480: #400 gave the Auszeit and goalie keys 5 px of side
// padding (a label without that air is dropped for the icon, #212), and #492 (#486) narrowed the Verlauf clock column so START/STOPP stays whole. The baseline
// is therefore the tree of #492 (#591).
const BASELINE = '926e3f36';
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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const pen = (page, team, number) => post(page, '/api/penalty/add', {team, number, minutes: 2, double: false, name: '', misconduct: false});

const SIZES = [{w: 800, h: 480}, {w: 800, h: 420}, {w: 390, h: 844}];
const STATES = [
  {name: 'pregame', pens: 0, go: async () => {}},
  {name: 'running 2 pens', pens: 2, go: async p => { await post(p, '/api/clock/start'); }},
  {name: 'running 3 pens', pens: 3, go: async p => { await post(p, '/api/clock/start'); }},
  {name: 'period end', pens: 2, go: async p => { await post(p, '/api/period/end'); }},
  {name: 'game end', pens: 2, go: async p => { await post(p, '/api/game/end'); }},
];
const KEYS = ['.g-home .g-timeout', '.g-home .g-gk', '.g-home .g-penalty', '.g-guest .g-timeout', '.g-guest .g-gk', '.g-guest .g-penalty',
  '.vl-actions-team:first-of-type > :nth-child(3)', '.vl-actions-team:first-of-type > :nth-child(4)', '.vl-actions-team:first-of-type > :nth-child(5)'];   // Verlauf: Auszeit, Torhueter, Strafe (the new classes did not exist before #332)

async function boxes(page, view) {
  return page.evaluate(keys => keys.map(sel => { const e = document.querySelector(sel); if (!e || !e.getClientRects().length) return null; const r = e.getBoundingClientRect(); const c = getComputedStyle(e);
    return {sel, l: Math.round(r.left * 10) / 10, t: Math.round(r.top * 10) / 10, w: Math.round(r.width * 10) / 10, h: Math.round(r.height * 10) / 10, gap: c.columnGap, pad: c.padding, text: [...e.querySelectorAll('span:not(.icon)')].filter(s => s.offsetParent && s.getClientRects().length).map(s => s.textContent).join('|')}; }), KEYS);
}

async function collect(browser, base, size, view) {
  const out = {};
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  await ctx.addInitScript(v => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', v); } catch { /* none */ } }, view);
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  for (const st of STATES) {
    await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
    for (let i = 0; i < st.pens; i++) await pen(page, 'home', 10 + i);
    await st.go(page);
    await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
    out[st.name] = await boxes(page, view);
    if (SHOTS && base.includes('shot')) { /* unused */ }
  }
  await ctx.close();
  return out;
}

async function start(root, data) {
  const port = await freePort();
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: root, env: {...process.env, PYTHONPATH: root}, stdio: ['ignore', 'ignore', 'pipe']});
  drainPipes(srv);
  const base = `http://127.0.0.1:${port}`;
  await waitUp(base);
  return {srv, base};
}
const stop = async s => { s.srv.kill('SIGTERM'); await new Promise(r => { s.srv.once('exit', r); setTimeout(() => { s.srv.kill('SIGKILL'); r(); }, 3000); }); };

async function main() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'su-evkeys336-'));
  const old = path.join(tmp, 'old'); fs.mkdirSync(old);
  execFileSync('sh', ['-c', `git -C "${ROOT}" archive ${BASELINE} | tar -x -C "${old}"`]);
  const servers = [];
  let browser;
  try {
    const a = await start(old, fs.mkdtempSync(path.join(tmp, 'da-'))); servers.push(a);
    const b = await start(ROOT, fs.mkdtempSync(path.join(tmp, 'db-'))); servers.push(b);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of SIZES) for (const view of ['spiel', 'verlauf']) {
      const before = await collect(browser, a.base, size, view), after = await collect(browser, b.base, size, view);
      for (const st of Object.keys(before)) {
        const tag = `${size.w}x${size.h} ${view} ${st}`;
        const present = before[st].filter(Boolean).length;
        check(present >= 3, `${tag}: the baseline shows its event keys (${present})`);
        const diffs = before[st].map((x, i) => JSON.stringify(x) === JSON.stringify(after[st][i]) ? null : `${KEYS[i]} ${JSON.stringify(x)} vs ${JSON.stringify(after[st][i])}`).filter(Boolean);
        check(diffs.length === 0, `${tag} AC1: key boxes equal the baseline (${diffs.join('; ')})`);
      }
    }
  } finally {
    if (browser) await browser.close();
    for (const s of servers) await stop(s);
    fs.rmSync(tmp, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`\n${failures.length} failure(s)`); process.exit(1); }
  console.log('\nall checks passed');
}
main().catch(e => { console.error(e); process.exit(1); });
