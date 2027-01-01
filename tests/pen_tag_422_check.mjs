// Issue #422 AC4 and AC5: the tag of a coincidental pair ("Aufgehoben (gleichzeitig)") stands in a row of its own in the penalty row of the Spiel page:
//   tag, number, name and time never overlap and are never cut off; what is shown lies inside the row and clear of the progress bar.
//   German and English, with and without a number and a name, at 1280x800 (the Pi's screen), 800x480, a laptop window and a phone.
//   Real headless browser against `serve --mock` on a private port. Screenshots of the rows with --shots DIR.
//   node tests/pen_tag_422_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {post, postTo} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

const SIZES = [[1280, 800, 'pi'], [800, 480, 'small'], [1366, 768, 'laptop'], [1366, 650, 'laptop-low'], [390, 844, 'phone']];
const CASES = [
  ['number and name', {number: 7, name: 'Mia Frost'}, {number: 9, name: 'Jonas Weiss'}],
  ['number only', {number: 12, name: ''}, {number: 4, name: ''}],
  ['neither', {number: null, name: ''}, {number: null, name: ''}],
];
const PARTS = ['.g-pen-num', '.g-pen-name', '.g-pen-tags', '.g-pen-time', '.g-pen-bar'];

// the boxes of one penalty row: every part that is shown, its box, whether its text is cut
const measure = (page, side) => page.evaluate(([side, PARTS]) => {
  const row = [...document.querySelectorAll(`.g-${side} .g-pen`)].find(b => b.classList.contains('on') && b.classList.contains('held'));
  if (!row) return {none: true};
  const rr = row.getBoundingClientRect();
  const out = {row: {l: rr.left, t: rr.top, r: rr.right, b: rr.bottom}, parts: {}};
  for (const sel of PARTS) {
    const e = row.querySelector(sel);
    const cs = e && getComputedStyle(e);
    const shown = !!e && cs.display !== 'none' && cs.visibility !== 'hidden' && e.getClientRects().length > 0 && (sel === '.g-pen-bar' || e.textContent.trim() !== '');
    if (!shown) { out.parts[sel] = null; continue; }
    const r = e.getBoundingClientRect();
    out.parts[sel] = {l: r.left, t: r.top, r: r.right, b: r.bottom, text: e.textContent, cut: e.scrollWidth > e.clientWidth + 1};
  }
  return out;
}, [side, PARTS]);

const hit = (a, b) => a.l < b.r - 0.5 && b.l < a.r - 0.5 && a.t < b.b - 0.5 && b.t < a.b - 0.5;
function judge(label, m, mustShowTag) {
  if (m.none) { check(false, `${label}: the held row is not there`); return; }
  const P = m.parts, names = Object.keys(P).filter(k => P[k]);
  check(!!P['.g-pen-num'] && !!P['.g-pen-time'], `${label}: number and time are shown`);
  if (mustShowTag) check(!!P['.g-pen-tags'], `${label}: the tag is shown`);
  const inside = names.filter(k => P[k].l < m.row.l - 0.5 || P[k].r > m.row.r + 0.5 || P[k].t < m.row.t - 0.5 || P[k].b > m.row.b + 0.5);
  check(!inside.length, `${label}: every shown part lies inside the row${inside.length ? ' (' + inside.join(', ') + ')' : ''}`);
  const over = [];
  for (let i = 0; i < names.length; i++) for (let j = i + 1; j < names.length; j++) if (hit(P[names[i]], P[names[j]])) over.push(`${names[i]} x ${names[j]}`);
  check(!over.length, `${label}: no two parts overlap${over.length ? ' (' + over.join(', ') + ')' : ''}`);
  const cut = names.filter(k => P[k].cut && k !== '.g-pen-bar');
  check(!cut.length, `${label}: no text is cut${cut.length ? ' (' + cut.map(k => k + ' "' + P[k].text + '"').join(', ') + ')' : ''}`);
  const tag = P['.g-pen-tags'];
  if (tag) {
    const others = ['.g-pen-num', '.g-pen-name', '.g-pen-time'].filter(k => P[k]);
    const same = others.filter(k => P[k].b > tag.t + 0.5);
    check(!same.length, `${label}: the tag has a row of its own, below ${others.join(', ')}${same.length ? ' (shares a row with ' + same.join(', ') + ')' : ''}`);
  }
}

async function run(browser, base) {
  for (const [w, h, size] of SIZES) {
    for (const lang of ['de', 'en']) {
      const ctx = await browser.newContext({viewport: {width: w, height: h}});
      const page = await ctx.newPage();
      const errors = []; page.on('pageerror', e => errors.push(String(e)));
      await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
      await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
      await post(page, '/api/config', {language: lang});   // the panel's language is the server's, not the browser's
      for (const [name, home, guest] of CASES) {
        const label = `${size} ${w}x${h} ${lang}, ${name}`;
        await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
        await post(page, '/api/penalty/add', {team: 'home', minutes: 2, double: false, misconduct: false, ...home});
        await post(page, '/api/penalty/add', {team: 'guest', minutes: 2, double: false, misconduct: false, ...guest});
        await page.goto(`${base}/panel#game`); await page.reload(); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(700);
        check(await page.evaluate(() => document.documentElement.lang) === lang, `${label}: the panel speaks ${lang}`);
        for (const side of ['home', 'guest']) {
          const m = await measure(page, side);
          judge(`${label}, ${side}`, m, size === 'pi' || size.startsWith('laptop'));
          if (SHOTS && side === 'home') {
            fs.mkdirSync(SHOTS, {recursive: true});
            await page.screenshot({path: path.join(SHOTS, `pen-tag-${size}-${w}x${h}-${lang}-${name.replace(/ /g, '-')}.png`)});
            await page.locator('.g-home .g-pens').screenshot({path: path.join(SHOTS, `pen-tag-rows-${size}-${w}x${h}-${lang}-${name.replace(/ /g, '-')}.png`)});
          }
        }
      }
      check(!errors.length, `${size} ${lang}: no page error${errors.length ? ' ' + errors[0] : ''}`);
      await ctx.close();
    }
  }
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-pentag422-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser, base);
    await postTo(base, '/api/reset').catch(() => {});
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
main().catch(e => { console.error(e); process.exit(1); });
