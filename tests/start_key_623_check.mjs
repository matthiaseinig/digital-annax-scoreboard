// Issues #623 and #621: the start/stop key of the game views shows the state of the clock, and a counting-up clock at the end of
// the period says why it does not start. Real headless browser against `serve --mock` on a private port.
//   #623 AC1: red "Uhr steht" / "Clock stopped" while the clock stands, green "Uhr läuft" / "Clock running" while it runs; a tap toggles.
//   #623 AC2: the same on a phone and a laptop (the remote panel).   AC3: in the break, the interruption, the Verlauf view, a
//   training game and on /classic.   AC4: "Spiel beginnen" stays green.   AC5: the accessible name says state and action.
//   AC6: the printed timekeeper guides name the key as the panel does.
//   #621: at the end of the period a counting-up clock explains itself and offers 0:00 (key, Space, /classic); the "Uhr stellen"
//   title says that the clock counts up. The dialog closes when another device moves the game on and never sets a running clock
//   back; a double tap does not close it.
//   #628 AC1: the same explanation and next step for a counting-down clock at 0:00.
//   node tests/start_key_623_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath, pathToFileURL} from 'node:url';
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
const until = async (fn, ms = 5000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await new Promise(r => setTimeout(r, 100)); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const st = page => page.evaluate(() => fetch('/api/state').then(r => r.json()));
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

const TEXT = {
  de: {stopped: 'Uhr steht', running: 'Uhr läuft', sa: 'Uhr steht, tippen zum Starten', ra: 'Uhr läuft, tippen zum Anhalten',
    next: 'Uhr steht, tippen zum Starten des nächsten Drittels', resume: 'Uhr steht, tippen zum Weiterspielen', up: 'zählt vorwärts'},
  en: {stopped: 'Clock stopped', running: 'Clock running', sa: 'Clock stopped, tap to start', ra: 'Clock running, tap to stop',
    next: 'Clock stopped, tap to start the next period', resume: 'Clock stopped, tap to resume', up: 'counts up'},
};
const SIZES = {panel: {width: 1280, height: 800}, small: {width: 800, height: 480}, phone: {width: 390, height: 844}};

async function open(browser, base, {size = 'panel', lang = 'de', theme = null} = {}) {
  const ctx = await browser.newContext({viewport: SIZES[size], hasTouch: size !== 'panel'});
  await ctx.addInitScript(th => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); if (th) localStorage.setItem('stadionuhr.panel.theme', JSON.stringify(th)); } catch { /* none */ } }, theme);
  const page = await ctx.newPage();
  if (lang !== 'de') await page.route('**/api/session', async route => { const r = await route.fetch(); await route.fulfill({response: r, json: {...await r.json(), language: lang}}); });
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/disco', {active: false}); await post(page, '/api/reset');
  await page.evaluate(() => localStorage.removeItem('stadionuhr.game.view'));
  return {ctx, page, errors};
}
const toGame = async (page, base) => { await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(500); };

/** What the visible key shows: words, accessible name, hue of the fill, the worst contrast of the label on its gradient, whether the label is whole. */
const look = (page, sel) => page.evaluate(s => {
  const el = [...document.querySelectorAll(s)].find(e => e.offsetParent !== null);
  if (!el) return null;
  const rgb = c => { const n = c.match(/-?[\d.]+(e-?\d+)?/g).map(Number); return c.startsWith('color(') ? n.slice(0, 3).map(v => v * 255) : n.slice(0, 3); };
  const cs = getComputedStyle(el);
  const stops = (cs.backgroundImage.match(/(rgba?|color)\([^()]*\)/g) || [cs.backgroundColor]).map(rgb);
  const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const fg = lum(rgb(cs.color));
  const ratio = Math.min(...stops.map(c => { const l = lum(c); return (Math.max(l, fg) + 0.05) / (Math.min(l, fg) + 0.05); }));
  const [r, g, b] = stops[stops.length - 1];
  const label = el.children[0], range = document.createRange(); range.selectNodeContents(label);
  const a = el.getBoundingClientRect(), t = range.getBoundingClientRect();
  return {text: label.textContent, name: el.getAttribute('aria-label') || label.textContent,
    hue: r > 2 * g ? 'red' : g > 2 * r ? 'green' : `rgb(${r},${g},${b})`, ratio: Math.round(ratio * 100) / 100,
    large: parseFloat(cs.fontSize) >= 18.66 && Number(cs.fontWeight) >= 700, disabled: el.disabled,
    whole: t.left >= a.left - 0.5 && t.right <= a.right + 0.5 && t.top >= a.top - 0.5 && t.bottom <= a.bottom + 0.5 && a.bottom <= innerHeight + 0.5};
}, sel);

async function expectKey(page, sel, want, tag) {
  await until(async () => { const k = await look(page, sel); return k?.text === want.text && k.name === want.name && k.hue === want.hue; });
  const k = await look(page, sel);
  check(k && k.text === want.text && k.hue === want.hue && k.name === want.name, `${tag}: ${want.hue} "${want.text}", name "${want.name}" (got ${JSON.stringify(k)})`);
  check(k && k.large && k.ratio >= 3, `${tag}: label contrast ${k?.ratio}:1 meets WCAG AA for large text (3:1)`);
  check(k && k.whole, `${tag}: the label is whole inside the key`);
}
const stopped = (x, name = x.sa) => ({text: x.stopped, hue: 'red', name});
const running = x => ({text: x.running, hue: 'green', name: x.ra});
const KEY = '.page-game .startstop:not(.vl-run)';

async function toggles(browser, base, size, lang, theme) {
  const x = TEXT[lang], tag = `${size} ${lang}${theme ? ' ' + theme : ''}`;
  const {ctx, page, errors} = await open(browser, base, {size, lang, theme});
  await toGame(page, base);
  const begin = await page.evaluate(() => { const b = document.querySelector('.pg-begin'); return {text: b.textContent, bg: getComputedStyle(b).backgroundImage + getComputedStyle(b).backgroundColor}; });
  const [r, g] = (begin.bg.match(/color\(srgb ([\d.]+) ([\d.]+)|rgb\((\d+), (\d+)/) || []).slice(1).filter(v => v !== undefined).map(Number);
  check(begin.text.includes('Spiel beginnen') || lang === 'en', `#623 AC4 ${tag}: the pre-game key keeps its own label ("${begin.text}")`);
  check(g > 2 * r, `#623 AC4 ${tag}: the pre-game key stays green`);
  await post(page, '/api/pregame/begin');
  const id = size === 'phone' ? 'AC2' : 'AC1';
  await expectKey(page, KEY, stopped(x), `#623 ${id}/AC5 ${tag} stopped`);
  await shot(page, `${tag.replaceAll(' ', '-')}-stopped`);
  await page.locator(KEY).click();
  await expectKey(page, KEY, running(x), `#623 ${id}/AC5 ${tag} running`);
  await shot(page, `${tag.replaceAll(' ', '-')}-running`);
  await page.locator(KEY).click();
  await expectKey(page, KEY, stopped(x), `#623 ${id} ${tag} stopped again by a tap`);
  // the Verlauf view has a narrow clock column: the longer words stay whole there too
  await page.evaluate(() => localStorage.setItem('stadionuhr.game.view', 'verlauf'));
  await toGame(page, base);
  const vl = size === 'panel' ? KEY : '.vl-run';
  await expectKey(page, vl, stopped(x), `#623 ${id} ${tag} Verlauf stopped`);
  await page.locator(vl).click();
  await expectKey(page, vl, running(x), `#623 ${id} ${tag} Verlauf running`);
  await shot(page, `${tag.replaceAll(' ', '-')}-verlauf-running`);
  await page.locator(vl).click();
  await page.evaluate(() => localStorage.removeItem('stadionuhr.game.view'));
  check(errors.length === 0, `${tag}: no page errors ${errors.join(' | ')}`);
  await ctx.close();
}

async function modes(browser, base, size) {
  const x = TEXT.de, tag = `#623 AC3 ${size}`;
  const {ctx, page, errors} = await open(browser, base, {size});
  await post(page, '/api/pregame/begin'); await toGame(page, base);
  await post(page, '/api/intermission', {minutes: 5});
  await expectKey(page, KEY, stopped(x, x.resume), `${tag} interruption inside a period`);
  await post(page, '/api/clock/toggle'); await post(page, '/api/clock/toggle');
  await post(page, '/api/period/end');
  await expectKey(page, KEY, stopped(x, x.next), `${tag} break between periods`);
  await post(page, '/api/reset'); await post(page, '/api/preset', {name: 'TRAINING'}); await post(page, '/api/pregame/begin');
  await expectKey(page, KEY, stopped(x), `${tag} training game, stopped`);
  await post(page, '/api/clock/start');
  await expectKey(page, KEY, running(x), `${tag} training game, running`);
  await post(page, '/api/clock/stop');
  // the Verlauf view: its own key (the sub view up to 1199 px wide; wider screens keep the game page's key, styled for the view)
  await page.evaluate(() => localStorage.setItem('stadionuhr.game.view', 'verlauf'));
  await toGame(page, base);
  const vl = size === 'panel' ? KEY : '.vl-run';
  await expectKey(page, vl, stopped(x), `${tag} Verlauf view, stopped`);
  await page.locator(vl).click();
  await expectKey(page, vl, running(x), `${tag} Verlauf view, running`);
  await page.locator(vl).click();
  await page.evaluate(() => localStorage.removeItem('stadionuhr.game.view'));
  check(errors.length === 0, `${tag}: no page errors ${errors.join(' | ')}`);
  await ctx.close();
}

// ---- #621 -------------------------------------------------------------------------------------------
// #621 (counting up) and #628 AC1 (counting down): the same explanation, the next step sets the start of the period
async function atEnd(browser, base, size, down = false) {
  const x = TEXT.de, tag = `${down ? '#628 AC1' : '#621'} ${size}`;
  const {ctx, page, errors} = await open(browser, base, {size});
  await post(page, '/api/pregame/begin'); await post(page, '/api/clock', {count_down: down});
  await toGame(page, base);
  const length = (await st(page)).clock.period_length;
  const start = down ? `${String(length / 60).padStart(2, '0')}:00` : '0:00';
  const stuck = () => post(page, '/api/clock', {seconds: down ? 0 : length});
  const dialog = page.locator('.dialog-small');
  for (const how of ['key', 'Space']) {
    await stuck(); await page.waitForTimeout(400);
    const press = () => how === 'key' ? page.locator(KEY).click() : page.keyboard.press('Space');
    await press();
    const shown = await until(async () => await dialog.count() === 1, 3000);
    const text = shown ? await dialog.locator('.dialog-text').innerText() : '';
    check(shown && (down ? /0:00/ : /zählt vorwärts/).test(text) && /startet sie nicht/.test(text) && text.includes(`auf ${start} stellen`), `${tag} ${how}: a dialog says why the clock does not start ("${text}")`);
    if (how === 'key') await shot(page, `${size}-${down ? '628' : '621'}-at-end`);
    await dialog.locator('.dialog-actions button').first().click();
    await page.waitForTimeout(300);
    let s = await st(page);
    check(s.clock.elapsed === length && !s.clock.running, `${tag} ${how}: Abbrechen changes nothing`);
    await press();
    await dialog.locator('.dialog-actions .btn-blue').click();
    check(await until(async () => (await st(page)).clock.elapsed === 0), `${tag} ${how}: "Auf ${start} stellen" sets the start of the period`);
    s = await st(page);
    check(!s.clock.running, `${tag} ${how}: setting it does not start it`);
    await press();
    check(await until(async () => (await st(page)).clock.running), `${tag} ${how}: the next press starts`);
    await post(page, '/api/clock/stop');
  }
  // a manual break at the end of the period: Start would continue the period, and cannot
  await post(page, '/api/intermission', {minutes: 5}); await stuck(); await page.waitForTimeout(400);
  await page.locator(KEY).click();
  check(await until(async () => await dialog.count() === 1, 3000), `${tag}: the same from a break inside the period`);
  await dialog.locator('.dialog-actions button').first().click();
  await post(page, '/api/clock', {seconds: 60});
  if (down) { check(errors.length === 0, `${tag}: no page errors ${errors.join(' | ')}`); return ctx.close(); }
  // "Uhr stellen" says the direction of the clock, only when it counts up
  const title = async dir => {
    await page.locator('.tk-setclock:visible, .tk-clock-btn:visible').first().click();
    const t = await page.locator('.dialog-clock .dialog-header h2').innerText();
    await shot(page, `${size}-621-set-clock-${dir}`);
    await page.locator('.dialog-clock .dialog-actions button').first().click();
    return t;
  };
  let t = await title('up');
  check(t.toLowerCase().includes(x.up), `${tag}: the clock dialog says that the clock counts up ("${t}")`);
  await post(page, '/api/clock', {count_down: true}); await page.waitForTimeout(400);
  t = await title('down');
  check(!t.toLowerCase().includes(x.up), `${tag}: a clock counting down has the plain title ("${t}")`);
  check(errors.length === 0, `${tag}: no page errors ${errors.join(' | ')}`);
  await ctx.close();
}

// the dialog is open on device A while device B (plain API calls here) moves the clock on: A must never set it back
async function elsewhere(browser, base, down) {
  const tag = `#621 other device, counting ${down ? 'down' : 'up'}`;
  const {ctx, page, errors} = await open(browser, base);
  let muted = false;      // A hears nothing: only the re-check at the confirm is left
  await page.routeWebSocket(/\/ws/, ws => { const srv = ws.connectToServer(); srv.onMessage(m => { if (!muted) ws.send(m); }); });
  const sent = []; page.on('request', r => { if (r.method() === 'POST' && r.url().endsWith('/api/clock')) sent.push(r.postData()); });
  await post(page, '/api/pregame/begin'); await post(page, '/api/clock', {count_down: down});
  await toGame(page, base);
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(500);     // the socket goes through the route
  const length = (await st(page)).clock.period_length;
  const b = (p, body) => postTo(base, p, body);
  const dialog = page.locator('.dialog-small');
  const openIt = async () => {
    await b('/api/clock/stop'); await b('/api/clock', {seconds: down ? 0 : length}); await page.waitForTimeout(400);
    await page.locator(KEY).click(); await until(async () => await dialog.count() === 1, 3000);
  };
  const restart = async () => { await b('/api/clock', {seconds: down ? length : 0}); await b('/api/clock/start'); };
  await openIt(); await restart();
  check(await until(async () => await dialog.count() === 0, 3000), `${tag}: the dialog closes when the clock starts`);
  await openIt(); await b('/api/period/end');
  check(await until(async () => await dialog.count() === 0, 3000), `${tag}: the dialog closes when the period changes`);
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin'); await post(page, '/api/clock', {count_down: down});
  await openIt(); muted = true; await restart(); await page.waitForTimeout(1500);
  const before = (await st(page)).clock.elapsed;
  sent.length = 0;
  await dialog.locator('.dialog-actions .btn-blue').click(); await page.waitForTimeout(600);
  const s = (await st(page)).clock;
  check(sent.length === 0 && s.running && s.elapsed >= before, `${tag}: a confirm on a stale dialog sends nothing (${sent.join()}, ${before} -> ${s.elapsed})`);
  check(errors.length === 0, `${tag}: no page errors ${errors.join(' | ')}`);
  await b('/api/clock/stop');
  await ctx.close();
}

// a quick second tap of a double tap lands on the backdrop: the dialog that just opened stays
async function doubleTap(browser, base, size) {
  const {ctx, page} = await open(browser, base, {size});
  await post(page, '/api/pregame/begin'); await post(page, '/api/clock', {count_down: false});
  await toGame(page, base);
  await post(page, '/api/clock', {seconds: (await st(page)).clock.period_length}); await page.waitForTimeout(400);
  const dialog = page.locator('.dialog-small'), aside = () => page.mouse.click(4, SIZES[size].height - 4);
  await page.locator(KEY).click(); await aside(); await page.waitForTimeout(100);
  check(await dialog.count() === 1, `#621 ${size}: the second tap of a double tap does not close the dialog`);
  await page.waitForTimeout(600); await aside();
  check(await until(async () => await dialog.count() === 0, 2000), `#621 ${size}: a later tap on the backdrop closes it`);
  await ctx.close();
}

async function classic(browser, base) {
  const x = TEXT.de;
  const {ctx, page, errors} = await open(browser, base);
  await post(page, '/api/pregame/begin'); await post(page, '/api/clock', {count_down: false});
  await page.goto(`${base}/classic`); await page.waitForTimeout(800);
  const key = () => page.evaluate(() => { const b = document.getElementById('startstop'); return `${b.textContent}|${b.getAttribute('aria-label')}|${getComputedStyle(b).borderColor}`; });
  check(await key() === `${x.stopped}|${x.sa}|rgb(214, 69, 69)`, `#623 AC3 /classic stopped: red, state and action (${await key()})`);
  await page.click('#startstop');
  await until(async () => (await key()).startsWith(x.running));
  check(await key() === `${x.running}|${x.ra}|rgb(34, 160, 107)`, `#623 AC3 /classic running: green (${await key()})`);
  await page.click('#startstop'); await until(async () => !(await st(page)).clock.running);
  await post(page, '/api/clock', {seconds: (await st(page)).clock.period_length}); await page.waitForTimeout(500);
  let asked = '';
  page.once('dialog', d => { asked = d.message(); d.accept(); });
  await page.click('#startstop');
  check(await until(async () => (await st(page)).clock.elapsed === 0) && /startet sie nicht/.test(asked), `#621 /classic: says why and sets 0:00 ("${asked}")`);
  const length = (await st(page)).clock.period_length;
  for (const [tag, down, brk] of [['#621 /classic manual break', false, true], ['#628 AC1 /classic', true, false]]) {
    await post(page, '/api/clock', {count_down: down});
    if (brk) await post(page, '/api/intermission', {minutes: 5});
    await post(page, '/api/clock', {seconds: down ? 0 : length}); await page.waitForTimeout(500);
    asked = '';
    page.once('dialog', d => { asked = d.message(); d.accept(); });
    await page.click('#startstop');
    check(await until(async () => (await st(page)).clock.elapsed === 0) && /startet sie nicht/.test(asked), `${tag}: says why and sets the start of the period ("${asked}")`);
  }
  // another device starts the clock while the question stands: the answer changes nothing
  await post(page, '/api/clock', {count_down: false}); await post(page, '/api/clock', {seconds: length}); await page.waitForTimeout(500);
  page.once('dialog', async d => {
    await postTo(base, '/api/clock', {seconds: 0}); await postTo(base, '/api/clock/start');
    await new Promise(r => setTimeout(r, 1500)); await d.accept();
  });
  await page.click('#startstop'); await page.waitForTimeout(800);
  const after = (await st(page)).clock;
  check(after.running && after.elapsed >= 1, `#621 /classic: a stale question sets nothing back (${after.elapsed})`);
  await post(page, '/api/clock/stop');
  check(errors.length === 0, `/classic: no page errors ${errors.join(' | ')}`);
  await ctx.close();
}

async function guides(browser) {
  for (const lang of ['de', 'en']) {
    const page = await browser.newPage();
    await page.goto(pathToFileURL(path.join(ROOT, 'docs', 'guides', `zeitnehmer${lang === 'de' ? '.de' : ''}.html`)).href);
    const bold = await page.locator('b').allInnerTexts();
    const dict = JSON.parse(fs.readFileSync(path.join(ROOT, 'stadionuhr', 'web', 'i18n', `${lang}.json`), 'utf8'));
    check(bold.includes(dict['game.clockStopped']) && bold.includes(dict['game.clockRunning']), `#623 AC6 ${lang} guide names the key as the panel does`);
    await page.close();
  }
}

async function main() {
  const {chromium} = loadPlaywright();
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-623-data-'));
    srv = spawn(process.env.PYTHON || 'python3', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'pipe', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    await postTo(base, '/api/reset', {}).catch(() => {});
    browser = await chromium.launch();
    for (const [size, lang, theme] of [['panel', 'de'], ['small', 'de'], ['phone', 'de'], ['panel', 'en'], ['small', 'en'], ['phone', 'en'], ['panel', 'de', 'light'], ['phone', 'en', 'light']])
      await toggles(browser, base, size, lang, theme);
    for (const size of ['panel', 'small', 'phone']) await modes(browser, base, size);
    for (const size of ['panel', 'small', 'phone']) for (const down of [false, true]) await atEnd(browser, base, size, down);
    for (const down of [false, true]) await elsewhere(browser, base, down);
    for (const size of ['panel', 'small', 'phone']) await doubleTap(browser, base, size);
    await classic(browser, base);
    await guides(browser);
  } finally {
    await browser?.close();
    if (srv) { srv.kill(); fs.rmSync(data, {recursive: true, force: true}); }
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all checks passed');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(1); });
