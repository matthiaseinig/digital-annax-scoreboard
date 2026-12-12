// Issue #328: the four event keys (Tor, Strafe, Auszeit, Torhüterwechsel) use hockey-online's colours in light and dark, in a real headless browser
//   against `serve --mock` on a private port.
//   AC1  goal red, penalty yellow, time-out green, goalie blue: the computed fill (the gradient's base stop) is the token colour of the theme
//   AC2  the text colour is the matching --on-* colour, and the text contrast on every stop of the gradient is at least 4.5:1 (WCAG AA)
//   AC3  this holds on the Spiel page and the Verlauf page, at 800x480 and 390x844; a disabled key keeps the global dashed look
//   #336 (owner feedback): Auszeit and Torhueter are the light hockey-online swatch instead: fill 20 % of the colour on --surface, text 55 % of the colour on --ink, the strong colour
//   (--ok / --blue-line) only as the border; readable (AA) in light and dark. Goal red and penalty yellow stay as above.
//   node tests/event_colours_328_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

// hockey-online's tokens (app/src/index.css), light and dark
const TOKENS = {
  light: {goal: ['#c4241c', '#ffffff'], penalty: ['#f2a516', '#1d1300'], timeout: ['#117a44', '#ffffff'], goalie: ['#1d5bd6', '#ffffff']},
  dark: {goal: ['#c4241c', '#ffffff'], penalty: ['#ffb42a', '#1d1300'], timeout: ['#4fd08a', '#062012'], goalie: ['#5b95ff', '#061022']},
};
const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const rgbs = s => [...s.matchAll(/(?:rgba?\(|color\(srgb )([^)]+)\)/g)].map(m => { const v = m[1].split(/[ ,/]+/).slice(0, 3).map(Number); return m[0].startsWith('color(') ? v.map(x => Math.round(x * 255)) : v; });
const mix = (a, pa, b) => a.map((v, i) => v * pa + b[i] * (1 - pa));   // a at pa, b at the rest (sRGB, like color-mix(in srgb))
const near = (a, b, d = 2) => a.every((v, i) => Math.abs(v - b[i]) <= d);

const SPIEL = {goal: '.g-home .g-score-plus', penalty: '.g-home .g-penalty', timeout: '.g-home .g-timeout', goalie: '.g-home .g-gk'};
const VERLAUF = {goal: '.vl-team .vl-plus', penalty: '.vl-actions-team:first-of-type .btn-penalty', timeout: '.vl-actions-team:first-of-type .btn-timeout', goalie: '.vl-actions-team:first-of-type .gk-btn'};
const SIZES = [{w: 800, h: 480}, {w: 390, h: 844}];

const style = (page, sel) => page.evaluate(s => {
  const e = document.querySelector(s); if (!e) return null;
  const c = getComputedStyle(e); return {bg: c.backgroundImage !== 'none' ? c.backgroundImage : c.backgroundColor, color: c.color, disabled: e.disabled, border: c.borderStyle, borderColor: c.borderTopColor};
}, sel);
const themeVar = (page, v) => page.evaluate(n => { const p = document.createElement('i'); p.style.color = `var(${n})`; document.body.append(p); const c = getComputedStyle(p).color; p.remove(); return c; }, v);

async function run(browser, base, size, view) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  await ctx.addInitScript(v => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', v); } catch { /* none */ } }, view);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(800);
  const SEL = view === 'verlauf' ? VERLAUF : SPIEL;
  for (const theme of ['light', 'dark']) {
    await page.evaluate(t => { document.documentElement.dataset.theme = t; }, theme);
    await page.waitForTimeout(250);
    for (const [ev, [fill, on]] of Object.entries(TOKENS[theme])) {
      const tag = `${size.w}x${size.h} ${view} ${theme} ${ev}`;
      const s = await style(page, SEL[ev]);
      if (!s) { check(false, `${tag}: key ${SEL[ev]} exists`); continue; }
      check(!s.disabled, `${tag}: key is enabled`);
      const cols = rgbs(s.bg);
      const base = hex(fill);
      if (ev === 'timeout' || ev === 'goalie') {   // #336: light swatch, strong colour as the border
        const surface = rgbs(await themeVar(page, '--surface'))[0], ink = rgbs(await themeVar(page, '--ink'))[0];
        const wantFill = mix(base, 0.2, surface), wantText = mix(base, 0.55, ink);
        check(cols.length === 1 && near(cols[0], wantFill), `${tag} AC2: fill is the light swatch (20 % ${fill} on the surface): ${s.bg.slice(0, 60)}`);
        check(near(rgbs(s.borderColor)[0], base, 1), `${tag} AC2: border is the strong colour ${fill} (${s.borderColor})`);
        check(near(rgbs(s.color)[0], wantText), `${tag} AC2: text is 55 % ${fill} on the ink (${s.color})`);
        const r = ratio(rgbs(s.color)[0], cols[0]);
        check(r >= 4.5, `${tag} AC2: text contrast on the light fill is at least 4.5:1 (${r.toFixed(2)})`);
        continue;
      }
      check(cols.length > 0 && cols[cols.length - 1].every((v, i) => v === base[i]), `${tag} AC3: fill base stop is ${fill} (${s.bg.slice(0, 90)})`);
      check(rgbs(s.color)[0].every((v, i) => v === hex(on)[i]), `${tag} AC3: text colour is ${on} (${s.color})`);
      const worst = Math.min(...cols.map(c => ratio(c, hex(on))));
      check(worst >= 4.5, `${tag} AC3: text contrast >= 4.5 on every stop (${worst.toFixed(2)})`);
    }
    await shot(page, `${view}-${size.w}x${size.h}-${theme}`);
  }
  check(errors.length === 0, `${size.w}x${size.h} ${view}: no page errors (${errors.join('; ')})`);
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-evcol328-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of SIZES) for (const view of ['spiel', 'verlauf']) await run(browser, base, size, view);
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  if (failures.length) { console.error(`\n${failures.length} failure(s)`); process.exit(1); }
  console.log('\nall checks passed');
}
main().catch(e => { console.error(e); process.exit(1); });
