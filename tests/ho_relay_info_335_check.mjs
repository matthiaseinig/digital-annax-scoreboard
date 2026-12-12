// #335 in a real browser: the panel at 800x480 with a clock linked over the (fake) relay speaking tk.v3. The host's game
// info puts both team heads on the Spiel page (name, colour with readable text, crest), the roster names the penalty
// row's player next to the number (#17 Lukas Brandl), the Verlauf shows number and name, and a later revision (the guest
// renamed and recoloured) reaches the panel without a reconnect.
//   node tests/ho_relay_info_335_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
// The python of the server: $PYTHON, else "python". The server is tests/ho_relay_info_serve.py (no network).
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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
async function until(fn, what, ms = 10000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { if (await fn()) return true; await sleep(100); }
  check(false, 'timed out: ' + what);
  return false;
}
// WCAG contrast of two "#rrggbb" colours
function contrast(a, b) {
  const lum = s => { const [r, g, bl] = [1, 3, 5].map(i => parseInt(s.trim().slice(i, i + 2), 16)).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * bl; };
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

const data = fs.mkdtempSync(path.join(os.tmpdir(), 'ho-relay-info-335-'));
const port = await freePort();
const srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests', 'ho_relay_info_serve.py'), String(port), data],
  {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['pipe', 'pipe', 'inherit']});
let out = '';
srv.stdout.on('data', d => { out += d; });
const base = `http://127.0.0.1:${port}`;
let browser;
try {
  const t0 = Date.now();
  while (!out.includes('READY')) { if (Date.now() - t0 > 30000) throw new Error('server not ready'); await sleep(100); }
  browser = await loadPlaywright().chromium.launch({headless: true});
  const ctx = await browser.newContext({viewport: {width: 800, height: 480}});
  const page = await ctx.newPage();
  await page.goto(`${base}/#game`);
  await until(() => page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => s.ho_info && s.ho_info.players.home === 3 && s.home.logo_url && s.guest.logo_url)), 'game info applied');
  await post(page, '/api/clock/start');
  await post(page, '/api/penalty/add', {team: 'home', minutes: 2, number: 17});
  const head = side => page.evaluate(sd => {
    const el = document.querySelector('.g-team.g-' + sd);
    if (!el) return {name: null, crest: false};
    const name = el.querySelector('.g-name'), img = el.querySelector('img.g-crest'), cs = getComputedStyle(el);
    return {name: name.textContent, bg: cs.getPropertyValue('--team-c'), ink: cs.getPropertyValue('--team-on'),
            crest: !!img && !img.hidden && img.complete && img.naturalWidth > 0};
  }, side);
  await until(async () => (await head('home')).name === 'EV Füssen' && (await head('home')).crest, 'home head painted');
  for (const [sd, name] of [['home', 'EV Füssen'], ['guest', 'ESV Türkheim']]) {
    const hd = await head(sd);
    check(hd.name === name, `${sd} head shows "${name}" (got "${hd.name}")`);
    check(hd.crest, `${sd} crest loaded`);
    check(contrast(hd.bg, hd.ink) >= 4.5, `${sd} name readable on its colour (${hd.ink} on ${hd.bg}, ${contrast(hd.bg, hd.ink).toFixed(1)}:1)`);
  }
  await until(() => page.evaluate(() => [...document.querySelectorAll('.g-home .g-pen-name')].some(e => e.textContent === 'Lukas Brandl')), 'penalty row name');
  const pen = await page.evaluate(() => { const r = [...document.querySelectorAll('.g-home .g-pen')].find(b => b.classList.contains('on')); return r ? r.querySelector('.g-pen-num').textContent + ' ' + r.querySelector('.g-pen-name').textContent : ''; });
  check(pen === '#17 Lukas Brandl', `penalty row shows number and name (${pen})`);
  await shot(page, '335-game-800x480');
  // at 800x480 the row hides names (panel.css, max-height 560px): the penalty's edit dialog shows number and name
  await page.click('.g-home .g-pen.on');
  await until(() => page.evaluate(() => (document.querySelector('.pe-id') || {}).textContent === '#17Lukas Brandl'), 'edit dialog: #17 Lukas Brandl');
  await shot(page, '335-penalty-800x480');
  await page.keyboard.press('Escape');
  await sleep(300);
  const hist = await page.evaluate(() => fetch('/api/history').then(r => r.json()));
  const row = hist.rows.find(r => r.kind === 'penalty');
  check(row && row.n === 17 && row.name === 'Lukas Brandl', 'Verlauf row carries number and name');
  await page.evaluate(() => document.querySelector('.g-verlauf').click());
  await until(() => page.evaluate(() => document.body.innerText.includes('#17 Lukas Brandl')), 'Verlauf shows #17 Lukas Brandl');
  await shot(page, '335-verlauf-800x480');
  await page.getByRole('button', {name: 'Zurück'}).first().click();       // back to the Zeitnehmer view
  await until(async () => (await head('guest')).name === 'ESV Türkheim', 'Spiel page again');
  // a later revision without a reconnect
  srv.stdin.write('UPDATE\n');
  await until(async () => (await head('guest')).name === 'ESV Türkheim II', 'revision 2 on the panel');
  const g2 = await head('guest');
  check(contrast(g2.bg, g2.ink) >= 4.5, `guest readable after the change (${contrast(g2.bg, g2.ink).toFixed(1)}:1)`);
  const relay = await page.evaluate(() => fetch('/api/ho/relay/status').then(r => r.json()));
  check(relay.state === 'online', 'still the same link (online)');
  await shot(page, '335-game-rev2-800x480');
} catch (e) {
  check(false, String(e && e.stack || e));
} finally {
  if (browser) await browser.close();
  srv.stdin.end();
  srv.kill();
  fs.rmSync(data, {recursive: true, force: true});
}
console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
process.exit(failures.length ? 1 : 0);
