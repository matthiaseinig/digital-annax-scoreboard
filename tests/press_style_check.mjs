// Press feedback of the panel (issue #184) in a real browser against `serve --mock` on a private port: every kind of button (tab, normal,
// primary, danger, large, chip, tile, top bar keys, dialog keys) is pressed with the mouse and with touch, and while it is down it
// has no coloured or outer box-shadow (no glow), no scale or shift, and the browser's tap highlight is off; a keyboard focus ring is
// visible. HUPE (inverted while held, #105), the hold-to-confirm fill and the hall light's on-glow are states, not presses, and
// are left alone. The top bar's play and pause symbols are centred in their key (within 0.5 px, optically for the triangle).
//
//   node tests/press_style_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
// The python of the server: $PYTHON, else "python".
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {postTo} from './guard_answer.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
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
const SHOTS = opt('--shots');
let DATA = null;   // the private data folder: a running game autosaves, and the Start page then shows its resume card instead of the mode tiles
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const setState = (page, patch) => page.evaluate(async patch => {
  const core = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  core.setState({...core.state, ...patch});
}, patch);

// kind -> [selector, route to find it on]; "synth" kinds are buttons the page does not show in the mock state, built in the page with the
// panel's own classes (the press style is class based)
const KINDS = [
  ['tab', '#tabbar .tab:not(.active)', 'start'],
  ['normal (seg)', '.page-pregame .seg:not(.selected)', 'game'],
  ['normal (scene)', '.page-pregame .pg-scene:not(:disabled)', 'game'],
  ['normal (admin key)', '.view .key:not(.btn-blue)', 'admin'],
  ['primary (begin)', '.page-pregame .pg-begin:not(:disabled)', 'game'],
  ['blue (admin key)', '.view .key.btn-blue', 'admin'],
  ['chip', '.tile-chip', 'start'],
  ['tile', '.tile.tile-main', 'start'],
  ['tile (disco)', '.tile-disco', 'start'],
  ['volume key', '#tabbar .vol-btn', 'start'],
  ['hall light key (off)', '#tabbar .hall-btn:not(.is-on)', 'start'],
  ['play key', '#tabbar .tb-play', 'start'],
  ['shutdown key', '#tabbar .shutdown-btn', 'start'],
  ['game: penalty key', '.page-game .g-penalty', 'game', false, 'game'],
  ['game: all penalties', '.page-game .g-all-pens', 'game', false, 'game'],
  ['game: verlauf', '.page-game .g-verlauf', 'game', false, 'game'],
  ['game: goal key', '.page-game .g-score-plus:not(:disabled)', 'game', false, 'game'],
  ['game: timeout', '.page-game .g-timeout:not(:disabled)', 'game', false, 'game'],
  ['game: start/stop', '.page-game .startstop:not(:disabled)', 'game', false, 'game'],
  ['synth normal', '.btn-synth.s-normal', 'start', true],
  ['synth primary', '.btn-synth.s-primary', 'start', true],
  ['synth danger', '.btn-synth.s-danger', 'start', true],
  ['synth blue', '.btn-synth.s-blue', 'start', true],
  ['synth large', '.btn-synth.s-large', 'start', true],
  ['synth small', '.btn-synth.s-small', 'start', true],
  ['synth sound tile', '.btn-synth.s-sound', 'start', true],
  ['synth goal key', '.btn-synth.s-goal', 'start', true],
];
const FOCUS = 'button.btn, #tabbar .tab';

/** Colour channels of a computed box-shadow list: [{inset, blur, spread, r, g, b, a}]. */
const parseShadows = s => {
  if (!s || s === 'none') return [];
  const out = [];
  let depth = 0, cur = '';
  for (const ch of s + ',') {
    if (ch === '(') depth++; if (ch === ')') depth--;
    if (ch === ',' && depth === 0) { out.push(cur.trim()); cur = ''; } else cur += ch;
  }
  return out.filter(Boolean).map(p => {
    const col = p.match(/rgba?\([^)]*\)/)[0].match(/[\d.]+/g).map(Number);
    const rest = p.replace(/rgba?\([^)]*\)/, '').trim();
    const nums = (rest.replace('inset', '').match(/-?[\d.]+px|-?0(?!\.)/g) || []).map(parseFloat);
    return {inset: /inset/.test(rest), blur: nums[2] || 0, spread: nums[3] || 0, r: col[0], g: col[1], b: col[2], a: col.length > 3 ? col[3] : 1};
  });
};

const pressedStyle = (page, sel) => page.evaluate(s => {
  const e = document.querySelector(s); const c = getComputedStyle(e);
  return {shadow: c.boxShadow, transform: c.transform, tap: c.webkitTapHighlightColor, filter: c.filter, bg: c.backgroundColor, active: e.matches(':active')};
}, sel);

function verdict(tag, st) {
  const sh = parseShadows(st.shadow);
  const outer = sh.filter(x => !x.inset);
  const chroma = sh.filter(x => Math.max(x.r, x.g, x.b) - Math.min(x.r, x.g, x.b) > 8 && x.a > 0.02);
  check(st.active, tag + 'is :active while pressed');
  check(outer.length === 0, tag + `no outer shadow or glow while pressed (${st.shadow})`);
  check(chroma.length === 0, tag + 'no coloured shadow while pressed');
  check(st.transform === 'none', tag + `no scale or shift while pressed (${st.transform})`);
  check(/rgba\(0, 0, 0, 0\)|transparent/.test(st.tap), tag + `tap highlight is off (${st.tap})`);
}

async function findFirst(page, selector) {
  return page.evaluate(sel => {
    const all = [...document.querySelectorAll(sel)];
    const i = all.findIndex(e => { const r = e.getBoundingClientRect(); return !e.disabled && r.width > 8 && r.height > 8 && r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth && getComputedStyle(e).visibility !== 'hidden'; });
    if (i < 0) return null;
    all[i].setAttribute('data-press-probe', '1');
    const r = all[i].getBoundingClientRect();
    return {x: r.left + r.width / 2, y: r.top + r.height / 2};
  }, selector);
}

async function pressWith(page, cdp, mode, pt, fn) {
  if (mode === 'mouse') {
    await page.mouse.move(pt.x, pt.y); await page.mouse.down();
    await page.waitForTimeout(mode === 'touch' ? 450 : 160);
    await fn();
    await page.mouse.up();
  } else {
    // headless Chrome does not set :active for a synthetic touch, so the state a finger gives is forced next to the real touch events
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: pt.x, y: pt.y}]});
    await cdp.send('DOM.enable'); await cdp.send('CSS.enable');
    const {root} = await cdp.send('DOM.getDocument', {depth: 0});
    const {nodeId} = await cdp.send('DOM.querySelector', {nodeId: root.nodeId, selector: '[data-press-probe]'});
    await cdp.send('CSS.forcePseudoState', {nodeId, forcedPseudoClasses: ['active']});
    await page.waitForTimeout(300);
    await fn();
    await cdp.send('CSS.forcePseudoState', {nodeId, forcedPseudoClasses: []});
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  }
}

/** Ink of the play/pause symbol against the key's box, from the pixels: the symbol's bounding box centre and (for the triangle) its area centroid. */
async function inkOffset(page, sel) {
  const style = await page.addStyleTag({content: `${sel} { background: #fff !important; border-color: #fff !important; box-shadow: none !important; border-radius: 0 !important; transition: none !important; filter: none !important; } ${sel} .icon { color: #000 !important; }`});
  const r = await page.evaluate(s => { const b = document.querySelector(s).getBoundingClientRect(); return {l: b.left, t: b.top, w: b.width, h: b.height}; }, sel);
  const at = {x: Math.floor(r.l), y: Math.floor(r.t)};
  const png = (await page.screenshot({clip: {...at, width: Math.ceil(r.w) + 1, height: Math.ceil(r.h) + 1}, scale: 'device'})).toString('base64');
  await style.evaluate(e => e.remove());
  return page.evaluate(async ({png, w, h, ox, oy}) => {
    const img = new Image(); img.src = 'data:image/png;base64,' + png; await img.decode();
    const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
    const g = c.getContext('2d'); g.drawImage(img, 0, 0);
    const d = g.getImageData(0, 0, c.width, c.height).data, k = devicePixelRatio, edge = Math.ceil(4 * k);
    let x0 = Infinity, x1 = -1, y0 = Infinity, y1 = -1, sx = 0, sy = 0, n = 0;
    for (let y = edge; y < (oy + h) * k - edge; y++) for (let x = edge; x < (ox + w) * k - edge; x++) {
      const v = 255 - d[(y * c.width + x) * 4];
      if (v > 128) { x0 = Math.min(x0, x); x1 = Math.max(x1, x + 1); y0 = Math.min(y0, y); y1 = Math.max(y1, y + 1); sx += x + 0.5; sy += y + 0.5; n++; }
    }
    const px = v => Math.round(v * 100) / 100;
    const cx = (x0 + x1) / 2 / k - ox, cy = (y0 + y1) / 2 / k - oy;
    return {bboxDx: px(cx - w / 2), bboxDy: px(cy - h / 2), centroidDx: px(sx / n / k - ox - w / 2), centroidDy: px(sy / n / k - oy - h / 2), top: px(y0 / k - oy), bottom: px(h - y1 / k + oy), left: px(x0 / k - ox), right: px(w - x1 / k + ox)};
  }, {png, w: r.w, h: r.h, ox: r.l - at.x, oy: r.t - at.y});
}

async function run(browser, base, size, mode) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, deviceScaleFactor: 2, colorScheme: 'dark', hasTouch: mode === 'touch'});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  await page.routeWebSocket(/\/ws$/, ws => { const server = ws.connectToServer(); let first = true; server.onMessage(m => { if (first) { first = false; ws.send(m); } }); });
  await page.route('**/api/light/hall', r => r.abort());
  const sound0 = {...(await (await page.request.get(`${base}/api/state`)).json()).sound, available: true, locked: false};
  let gameLive = false;
  for (const [name, sel, to, synth, running] of KINDS) {
    const tag = `${size.w}x${size.h} ${mode} ${name}: `;
    await page.goto(`${base}/panel#${to}`); await page.reload(); await page.waitForSelector('#tabbar .tab'); await page.waitForTimeout(500);
    const post = async (u, b) => { const r = await postTo(base, u, b); if (!r.ok) console.log('POST', u, r.status, JSON.stringify(r.body).slice(0, 120)); };
    if (!running && gameLive) { await post('/api/reset'); gameLive = false; if (DATA) fs.rmSync(path.join(DATA, 'game.json'), {force: true}); await page.reload(); await page.waitForSelector('#tabbar .tab'); await page.waitForTimeout(400); }
    if (running) {   // a running game on the Spiel page (the mock server's own state, reset by the next kind)
      gameLive = true; await post('/api/reset'); await post('/api/pregame/begin'); await post('/api/score', {team: 'home', delta: 1});
      await post('/api/penalty/add', {team: 'home', number: 12, minutes: 2, double: false, name: ''}); await post('/api/penalty/add', {team: 'guest', number: 7, minutes: 2, double: false, name: ''});
      await post('/api/clock/start');
      await page.evaluate(() => { try { localStorage.removeItem('stadionuhr.game.view'); } catch { /* none */ } });   // the Verlauf key remembers its view
      await page.reload(); await page.waitForSelector('.page-game:not([hidden])'); await page.waitForTimeout(500); await page.waitForTimeout(500);
    }
    await setState(page, {sound: {...sound0, music: {...sound0.music, playing: false, paused: true, held: false, user_paused: true}}, hall_light: {configured: true, state: 'off', live: true}});
    if (synth) await page.evaluate(() => {
      const host = document.createElement('div'); host.style.cssText = 'position:fixed;left:40px;top:120px;z-index:99;display:flex;gap:12px;padding:12px;background:var(--ground);flex-wrap:wrap;width:560px';
      for (const [k, cls] of [['normal', 'btn'], ['primary', 'btn btn-primary'], ['danger', 'btn btn-danger'], ['blue', 'btn btn-blue'], ['large', 'btn btn-large'], ['small', 'btn btn-small'], ['sound', 'sound-tile'], ['goal', 'btn g-score-plus']]) {
        const b = document.createElement('button'); b.type = 'button'; b.className = `${cls} btn-synth s-${k}`; b.textContent = k; host.append(b);
      }
      document.body.append(host);
    });
    await page.waitForTimeout(150);
    if (size.w === 800 && name === 'normal (scene)') {   // #613 AC1: before anything scrolls, the Einlauf and every scene key are whole in the window
      const keys = await page.evaluate(() => [...document.querySelectorAll('.page-pregame .pg-entrance, .page-pregame .pg-scene')].map(e => {
        const r = e.getBoundingClientRect(), hit = y => e.contains(document.elementFromPoint(r.left + r.width / 2, y));
        return {name: e.textContent.trim(), scene: e.matches('.pg-scene'), whole: r.height > 8 && hit(r.top + 2) && hit(r.bottom - 2)};
      }));
      check(keys.some(k => k.scene) && keys.some(k => !k.scene) && keys.every(k => k.whole), tag + `#613 AC1: the Einlauf and every scene key are whole without scrolling (${keys.filter(k => !k.whole).map(k => k.name).join(', ') || keys.length + ' keys'})`);
    }
    // the Start page's tile grid scrolls in its own box (#241): a resume card or the Spielvorbereitung bar move a lower tile below its edge
    if (/^tile/.test(name)) await page.locator(sel).first().scrollIntoViewIfNeeded({timeout: 2000}).catch(() => {});      // not there: said below
    const pt = await findFirst(page, sel);
    if (!pt) {
      if (size.w <= 900 && /disco|shutdown/.test(name)) { console.log('skip:', tag + 'not shown at this size'); continue; }   // the 800x480 start page has no disco tile, the bar no shutdown key
      check(false, tag + 'a button of this kind is on the page'); continue;
    }
    let st;
    await pressWith(page, cdp, mode, pt, async () => { st = await pressedStyle(page, '[data-press-probe]'); if (SHOTS && /^(tab|normal \(seg\)|primary|synth normal|synth primary|synth danger)/.test(name)) await page.screenshot({path: path.join(SHOTS, `pressed-${name.replace(/[^a-z]+/g, '-')}-${size.w}x${size.h}-${mode}.png`), clip: {x: Math.max(0, pt.x - 140), y: Math.max(0, pt.y - 60), width: 280, height: 120}}); });
    verdict(tag, st);
  }
  if (gameLive) { await postTo(base, '/api/reset'); gameLive = false; if (DATA) fs.rmSync(path.join(DATA, 'game.json'), {force: true}); }
  // dialog keys: the shutdown confirmation (opened by a click, nothing is powered off)
  if (size.w > 900 || true) {
    await page.goto(`${base}/panel#start`); await page.reload(); await page.waitForSelector('#tabbar .tab'); await page.waitForTimeout(300);
    const opener = size.w > 900 ? '#tabbar .shutdown-btn' : '.page-head .shutdown-btn';
    const el = await page.$(opener);
    if (el && await el.isVisible()) {
      await el.click(); await page.waitForSelector('.dialog');
      const pt = await findFirst(page, '.dialog .btn:not(.hold-btn)');
      if (pt) {
        let st;
        await pressWith(page, cdp, mode, pt, async () => { st = await pressedStyle(page, '[data-press-probe]'); });
        verdict(`${size.w}x${size.h} ${mode} dialog key: `, st);
      } else check(false, `${size.w}x${size.h} ${mode} dialog key: found`);
    } else console.log('skip: no shutdown opener at', size.w);
  }
  // keyboard focus ring
  await page.goto(`${base}/panel#start`); await page.waitForSelector('#tabbar .tab'); await page.waitForTimeout(300);
  if (mode === 'mouse') {
    await page.keyboard.press('Tab'); await page.keyboard.press('Tab');
    const f = await page.evaluate(() => { const e = document.activeElement; const c = getComputedStyle(e); return {tag: e.tagName, style: c.outlineStyle, width: parseFloat(c.outlineWidth), match: e.matches(':focus-visible')}; });
    check(f.match && f.style !== 'none' && f.width >= 2, `${size.w}x${size.h} keyboard focus ring is visible (${f.tag} ${f.style} ${f.width}px)`);
  }
  // play / pause centring
  if (mode === 'mouse') {
    for (const [name, music] of [['play', {playing: false, paused: true, user_paused: true}], ['pause', {playing: true, paused: false, user_paused: false}]]) {
      await setState(page, {sound: {...sound0, music: {...sound0.music, held: false, ...music}}});
      await page.waitForTimeout(250);
      const want = name === 'pause' ? 'is-pause' : null;
      const isPause = await page.evaluate(() => document.querySelector('#tabbar .tb-play')?.classList.contains('is-pause'));
      if (want && !isPause) { check(false, `${size.w}x${size.h} ${name}: state reached`); continue; }
      const ink = await inkOffset(page, '#tabbar .tb-play');
      // the box is the measure for pause; the triangle is judged by the mean of its box and its area centroid (optical centre)
      const dx = name === 'play' ? (ink.bboxDx + ink.centroidDx) / 2 : ink.bboxDx;
      console.log(`INK ${size.w}x${size.h} ${name}:`, JSON.stringify(ink), 'optical dx', Math.round(dx * 100) / 100);
      check(Math.abs(ink.bboxDy) <= 0.5 && Math.abs(ink.centroidDy) <= 0.5 + (name === 'play' ? 0.5 : 0), `${size.w}x${size.h} ${name} symbol is centred vertically (${ink.bboxDy} px)`);
      check(Math.abs(dx) <= 0.5, `${size.w}x${size.h} ${name} symbol is centred horizontally (${Math.round(dx * 100) / 100} px)`);
      if (SHOTS) await page.screenshot({path: path.join(SHOTS, `bar-${name}-${size.w}x${size.h}.png`), clip: {x: 0, y: 0, width: size.w, height: 90}});
    }
  }
  await ctx.close();
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-press184-')); DATA = data;
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch();
  try {
    if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) for (const mode of ['mouse', 'touch']) await run(browser, base, size, mode);
  } catch (e) {
    failures.push(String(e && e.stack || e));
    console.error(e);
  } finally {
    await browser.close();
    if (srv) srv.kill();
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  if (failures.length) { console.error(`${failures.length} failure(s)`); process.exit(1); }
  console.log('ok');
}
main();
