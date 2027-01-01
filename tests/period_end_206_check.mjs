// #206: an early period end runs the penalties on to the period's end, so the "Drittel beenden" question warns, on the Spiel
// view and the Verlauf view (below the wide layout of #269: from 1200x790 up there is no .vl-period, .g-period stays), when a penalty would expire in the skipped time, and asks the plain question otherwise. In a real
// browser against `serve --mock` on a private port.
//
//   node tests/period_end_206_check.mjs     Exit code 1 on a failure. Needs playwright (NODE_PATH). The python: $PYTHON, else "python".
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
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

// the Verlauf sub view and its .vl-period exist on the narrower screens only (#269, #279): 800x480, the kiosk
const sizeFor = (page, view) => page.setViewportSize(view === 'verlauf' ? {width: 800, height: 480} : {width: 1280, height: 800});

async function question(page, view) {
  await sizeFor(page, view);
  await page.evaluate(x => { try { localStorage.setItem('stadionuhr.game.view', x); } catch { /* none */ } }, view);
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
  const sel = view === 'verlauf' ? '.vl-period' : '.g-period';
  await page.click(sel);
  await page.waitForSelector('.dialog-text');
  const text = await page.textContent('.dialog-text');
  await page.click('.dialog-actions .btn:not(.btn-blue)');
  await page.waitForTimeout(300);
  return text;
}

// Click "Nächstes Drittel" (the Verlauf period button in a break): the dialog text, or null when it posts at once.
async function nextQuestion(page) {
  await sizeFor(page, 'verlauf');
  await page.evaluate(() => { try { localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch { /* none */ } });
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
  await page.click('.vl-period');
  const dlg = await page.waitForSelector('.dialog-text', {timeout: 1200}).catch(() => null);
  if (!dlg) { await page.waitForTimeout(300); return null; }
  const text = await page.textContent('.dialog-text');
  await page.click('.dialog-actions .btn:not(.btn-blue)');
  await page.waitForTimeout(300);
  return text;
}
const stateOf = page => page.evaluate(() => fetch('/api/state').then(r => r.json()));
const WARN = 'Die restliche Zeit wird übersprungen.';

async function main() {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-period-end-206-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  drainPipes(srv);
  const base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    for (let i = 0; i < 100; i++) { try { const r = await fetch(`${base}/api/session`); if (r.status < 500) break; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
    browser = await loadPlaywright().chromium.launch();
    const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
    const page = await ctx.newPage();
    await page.goto(`${base}/panel#game`);
    await page.waitForSelector('#app[data-role]');
    await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
    await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
    await post(page, '/api/clock', {seconds: 950});
    await post(page, '/api/penalty/add', {team: 'home', number: 5, minutes: 5, double: false, name: '', misconduct: false});
    for (const view of ['spiel', 'verlauf']) {
      const q = await question(page, view);
      check(/^Drittel 1 jetzt beenden\?$/.test(q.trim()), `${view}: a 5 that carries: the plain question ("${q}")`);
    }
    await post(page, '/api/penalty/add', {team: 'guest', number: 7, minutes: 2, double: false, name: '', misconduct: false});
    for (const view of ['spiel', 'verlauf']) {
      const q = await question(page, view);
      check(q.includes('Die restliche Zeit wird übersprungen. Strafen laufen bis zum Drittelende weiter, abgelaufene Strafen enden.'),
        `${view}: a 2 that expires in the skip: the warning ("${q}")`);
    }
    const st = await page.evaluate(() => fetch('/api/state').then(r => r.json()).catch(() => null));
    check(!st || st.phase === 'game', 'cancel ended nothing');
    // the board's whole seconds: a penalty that ends at the buzzer warns (a 2:00 entered at 18:00, the clock stopped just before 20:00)
    await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
    const buzzer = await page.evaluate(async () => {
      const {penaltiesExpireInSkip} = await import('/panel/penalties.js');
      const mk = (elapsed, rem) => ({clock: {period_length: 1200, elapsed}, home: {penalties: [{remaining: rem}], misconduct_rows: [], queued_penalties: []},
        guest: {penalties: [], misconduct_rows: [], queued_penalties: []}});
      return [[1170.4, 29.57], [1170.5, 29.53], [1199.9, 0.12], [1170.43, 29.57], [1170.47, 29.53], [1199.88, 0.12]].map(([e, r]) => penaltiesExpireInSkip(mk(e, r)))
        .concat([penaltiesExpireInSkip(mk(1170.4, 31.2)), penaltiesExpireInSkip(mk(1200, 5))]);
    });
    check(buzzer.slice(0, 6).every(Boolean), `a penalty ending at the buzzer warns at 1170.4, 1170.5, 1199.9, 1170.43, 1170.47, 1199.88 (${buzzer})`);
    check(!buzzer[6] && !buzzer[7], `a penalty that carries (31.2 s left with 29.6 s to play) or an ended period does not warn (${buzzer.slice(6)})`);
    // "Nächstes Drittel" from a live period and from a break in the middle of a period asks the same question; Verlauf view
    for (const [where, prep] of [['live period', async () => {}], ['break in the middle of a period', async () => { await post(page, '/api/intermission', {}); }]]) {
      await post(page, '/api/reset'); await post(page, '/api/pregame/begin'); await post(page, '/api/clock', {seconds: 950});
      await post(page, '/api/penalty/add', {team: 'guest', number: 7, minutes: 2, double: false, name: '', misconduct: false});
      await prep();
      const q = await nextQuestion(page);
      check(q !== null && q.includes(WARN), `next period from a ${where}: the warning ("${q}")`);
      const after = await stateOf(page);
      check(after.period === 1, `next period from a ${where}: cancel moves nothing (period ${after.period})`);
    }
    await post(page, '/api/reset'); await post(page, '/api/pregame/begin'); await post(page, '/api/clock', {seconds: 950});
    await post(page, '/api/penalty/add', {team: 'home', number: 5, minutes: 5, double: false, name: '', misconduct: false});
    const plain = await nextQuestion(page);
    check(plain !== null && /^Drittel 1 jetzt beenden\?$/.test(plain.trim()), `next period from a live period, a 5 that carries: the plain question ("${plain}")`);
    await post(page, '/api/period/end');            // a natural-style end: the break after it
    const none = await nextQuestion(page);
    check(none === null, `next period from the break after a period end: no question ("${none}")`);
    check((await stateOf(page)).period === 2, 'next period from the break after a period end went on to period 2');
    await ctx.close();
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
