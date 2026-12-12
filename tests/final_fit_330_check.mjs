// Issue #330: after the last period (Spielende 0:00) the Spiel page's centre column (music player, clock hint, overtime card, final keys)
//   fits the screen at 800x480 (device), 1280x800 and 390x844: no element below the viewport, no scrolling, keys at least 44 px.
//   Also the intermission, the finished end and the shootout.
//   node tests/final_fit_330_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Real headless browser against `serve --mock` on a private port. Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
  throw new Error('server did not start');
}
const until = async (fn, ms = 5000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
async function open(browser, base, w, h) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/disco', {active: false});
  await page.reload(); await page.waitForSelector('.page-start');
  return {ctx, page, errors};
}
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

const inject = (page, sound) => page.evaluate(async x => {
  const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  c.setState({...c.state, sound: {...c.state.sound, ...x}});
}, sound);
const playing = {available: true, locked: false,
  music: {playing: true, paused: false, held: false, user_paused: false, tile_id: null, sound_id: null, cover: false, name: 'Melissa Etheridge - Like the Way I Do', artist: 'Melissa Etheridge', pos_ms: 24000, dur_ms: 324000},
  player: {source: 'playlist', playlist_id: null, volume: null, tile_id: null, title: 'Melissa Etheridge - Like the Way I Do', playing: true, paused: false}};

async function toState(page, name) {
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  if (name === 'lead') await post(page, '/api/score', {team: 'home', delta: 1});   // not tied: no tie banner, as on the owner's photo
  if (name === 'intermission') { await post(page, '/api/period/end'); return; }
  for (const p of ['end', 'next', 'end', 'next', 'end']) await post(page, '/api/period/' + p);
  if (name === 'shootout') await post(page, '/api/game/shootout');
  if (name === 'finished') { await post(page, '/api/period/undo-end'); await post(page, '/api/game/overtime', {minutes: 5, sudden_death: true}); await post(page, '/api/score', {team: 'home', delta: 1}); }
}
const measure = page => page.evaluate(() => {
  const vis = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const root = [...document.querySelectorAll('.page-game')].find(vis);
  const mid = root.querySelector('.g-center') || root;
  const phone = innerWidth <= 600;   // the phone page is one scrolling column: scrolled to its end, the last key must be whole on the screen
  if (phone) root.scrollTop = root.scrollHeight;
  const items = [...mid.querySelectorAll(':scope > *, .btn, .g-ot, .g-final-row')].filter(vis);
  const low = items.map(e => ({c: e.className || e.tagName, b: e.getBoundingClientRect().bottom})).sort((a, b) => b.b - a.b)[0];
  const keys = [...mid.querySelectorAll('button')].filter(vis).map(b => ({t: b.textContent.trim().slice(0, 24), h: b.getBoundingClientRect().height}));
  const out = items.filter(e => e.getBoundingClientRect().bottom > innerHeight + 0.5 || e.getBoundingClientRect().right > innerWidth + 0.5).map(e => e.className || e.tagName);
  return {low, out, keys, phone, ih: innerHeight, pageScroll: document.documentElement.scrollHeight > innerHeight + 1,
    midScroll: mid.scrollHeight > mid.clientHeight + 1, hint: !!root.querySelector('.g-post:not([hidden])'), music: !!root.querySelector('.sound-strip .ss-status:not([hidden])')};
});

async function run(browser, base) {
  for (const [w, h] of [[800, 480], [1280, 800], [390, 844]]) {
    for (const st of ['intermission', 'final', 'lead', 'finished', 'shootout']) {
      if (st === 'shootout' && w <= 600) continue;   // the shootout page has no phone layout yet: #334
      const {ctx, page, errors} = await open(browser, base, w, h);
      await toState(page, st);
      await page.goto(`${base}/panel#game`); await page.waitForSelector('.page-game:not([hidden])');
      await page.routeWebSocket(/\/ws$/, ws => { const s = ws.connectToServer(); let first = true; s.onMessage(m => { if (first) { first = false; ws.send(m); } }); });
      await page.reload(); await page.waitForSelector('.page-game:not([hidden])');
      await page.waitForTimeout(500);
      await inject(page, playing); await page.waitForTimeout(300);
      const m = await measure(page);
      const tag = `${w}x${h} ${st}`;
      if (st === 'final') check(m.hint && m.music, `AC1 ${tag}: the music player and the clock hint are both shown (hint ${m.hint}, music ${m.music})`);
      check(m.out.length === 0, `AC1/2 ${tag}: no centre element below the screen (lowest ${m.low && m.low.c} at ${m.low && Math.round(m.low.b)} of ${m.ih}; out: ${m.out.join(',')})`);
      check(m.phone || (!m.pageScroll && !m.midScroll), `AC1/2 ${tag}: nothing scrolls`);
      check(m.keys.every(k => k.h >= 43.5), `AC1/2 ${tag}: every centre key is at least 44 px high (${m.keys.filter(k => k.h < 43.5).map(k => k.t + ' ' + Math.round(k.h)).join(', ')})`);
      check(errors.length === 0, `${tag}: no page errors`);
      await shot(page, `final-${st}-${w}x${h}`);
      await ctx.close();
    }
  }
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-final330-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser, base);
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
