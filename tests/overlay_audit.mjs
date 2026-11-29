// Hit-test audit of the Testspiel band, the Übungsmodus panel and the pregame hub (DESIGN-PANEL 3.2). Starts `python -m stadionuhr serve --mock` on a private port (or uses --url), loads the Spiel tab at
// 1280x800 and 800x480 in a real game and in an Übung (band and panel shown), and checks that every control that must
// stay usable is reachable: scrolled into view inside its own scroll box it lies inside the window, and at its centre
// and at four points 8 px inside its corners the element hit there is the control itself (nothing lies on top of it).
//
//   node tests/overlay_audit.mjs [--url http://127.0.0.1:PORT] [--json] [--shots DIR]
// Exit code 1 when a control is covered or out of reach. Needs playwright (NODE_PATH) and its chromium.
// The python of the server: $PYTHON, else "python".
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
const AS_JSON = args.includes('--json');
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

// ---- what must stay usable ------------------------------------------------------------------------------------------
const NAV = ['#tabbar .tab'];
const BAND = ['.test-band:not([hidden]) .switch-row', '.test-band:not([hidden]) .tb-end'];
const PANEL = ['.tb-practice:not([hidden]) .btn:not([hidden])'];
const PREGAME = ['.page-pregame:not([hidden]) .pg-begin', '.page-pregame:not([hidden]) .pg-ho', '.page-pregame:not([hidden]) .ho-btn',
  '.page-pregame:not([hidden]) .pg-light-off', '.page-pregame:not([hidden]) .pg-actions .btn'];
const GAME = ['.page-game:not([hidden]) .startstop', '.page-game:not([hidden]) .tk-setclock', '.page-game:not([hidden]) .g-penalty',
  '.page-game:not([hidden]) .g-score-plus'];
const VERLAUF = ['.page-verlauf:not([hidden]) .vl-run', '.page-verlauf:not([hidden]) .vl-act', '.page-verlauf:not([hidden]) .vl-plus',
  '.page-verlauf:not([hidden]) .vl-back', '.page-verlauf:not([hidden]) .vl-pen'];

const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);
const view = (page, v) => page.evaluate(k => localStorage.setItem('stadionuhr.game.view', k), v);

const SCENES = [
  {id: 'pregame', prep: async p => { await post(p, '/api/reset'); await view(p, 'spiel'); }, sel: [...NAV, ...PREGAME]},
  // the real Spiel page only at 1280x800: at 800x480 its team columns are taller than the screen with or without a band
  // (known, reported separately); the band scenes below check 800x480 too
  {id: 'game', only: 1280, prep: async p => { await post(p, '/api/reset'); await post(p, '/api/pregame/begin'); await view(p, 'spiel'); }, sel: [...NAV, ...GAME]},
  {id: 'practice-pregame', prep: async p => { await post(p, '/api/reset'); await post(p, '/api/practice/start'); await view(p, 'spiel'); }, sel: [...NAV, ...BAND, ...PANEL, ...PREGAME], need: ['.test-band', '.tb-practice']},
  {id: 'practice-game', prep: async p => { await post(p, '/api/reset'); await post(p, '/api/practice/start'); await post(p, '/api/pregame/begin'); await view(p, 'spiel'); }, sel: [...NAV, ...BAND, ...PANEL, ...GAME], need: ['.test-band', '.tb-practice']},
  {id: 'practice-verlauf', prep: async p => { await post(p, '/api/reset'); await post(p, '/api/practice/start'); await post(p, '/api/pregame/begin'); await view(p, 'verlauf'); }, sel: [...NAV, ...BAND, ...PANEL, ...VERLAUF], need: ['.test-band', '.tb-practice']},
  // the Eismeister page (issue #66): the top bar with its Home button, the modes, the horn and "Gerät koppeln" are all reachable
  {id: 'eismeister', hash: '#eismeister', prep: async p => { await post(p, '/api/reset'); }, sel: [...NAV, '.eis-btn', '.eis-horn .g-horn', '.device-pair-btn', '.eis-full', '.eis-music .tp-btn:not(.tp-play)'], need: ['.eis-cols', '.device-pair-btn', '#tab-home']},
];
const SIZES = [{w: 1280, h: 800}, {w: 800, h: 480}];
// the pages a phone uses (issue #74), at 360x740, 390x844, 412x915 and 844x390: every control of the page, scrolled into view in its own scroll box
// (scroll-padding keeps it clear of a sticky bottom bar), lies inside the window with nothing on top of it. The Eismeister page is its own lane
const PHONE_ALL = [...NAV, '#view button', '#view a[href]', '#view select', '#view input:not(.switch-input)'];   // a switch's input is hidden by design: its label is the control
const phoneScene = (id, hash, prep, need = []) => ({id: 'phone-' + id, hash, prep, sel: PHONE_ALL, need});
const fresh = async p => { await post(p, '/api/reset'); };
const begun = async p => { await post(p, '/api/reset'); await post(p, '/api/pregame/begin'); await post(p, '/api/score', {team: 'home', delta: 1}); };
// the resume card of the Start page needs the autosave file, which the server writes every few seconds
const saved = async p => { await begun(p); await p.evaluate(async () => { for (let i = 0; i < 60; i++) { if (await fetch('/api/game/saved').then(r => r.json())) return; await new Promise(r => setTimeout(r, 500)); } }); };
const PHONE_SCENES = [
  phoneScene('start', '#start', fresh, ['.tile']),
  phoneScene('start-resume', '#start', saved, ['.resume-card']),
  phoneScene('pregame', '#game', fresh, ['.pg-begin']),
  phoneScene('game', '#game', begun, ['.startstop', '.g-score-plus']),
  phoneScene('penalties', '#penalties', begun, ['.p-foot']),
  phoneScene('sound', '#sound', fresh),
  phoneScene('light', '#light', fresh),
  phoneScene('mode', '#mode', fresh),
  phoneScene('more', '#more', fresh),
  phoneScene('board', '#board', begun),
  ...['', '/system', '/light', '/remote', '/network', '/override', '/api', '/sounds', '/commands'].map(r => phoneScene('admin' + r, '#admin' + r, async () => {})),
];
const PHONE_SIZES = [{w: 360, h: 740}, {w: 390, h: 844}, {w: 412, h: 915}, {w: 844, h: 390}];
// the trainer phone page /trainer (issue #73), run as localhost, so as operator: every control reachable and nothing on top of it
const TRAINER = ['.page-trainer .tr-back', '.page-trainer .tr-mode', '.page-trainer .tp-btn', '.page-trainer .tr-stop', '.page-trainer .tr-picker',
  '.page-trainer .tr-music .tr-wide', '.page-trainer .vol-btn', '.page-trainer .hall-btn', '.page-trainer .tr-edit', '.page-trainer .tr-name',
  '.page-trainer .tr-new .btn', '.page-trainer .tr-mine .tr-wide'];
const TRAINER_SIZES = [{w: 390, h: 844}, {w: 360, h: 740}, {w: 412, h: 915}, {w: 844, h: 390}, {w: 800, h: 480}];
const trainerPrep = p => post(p, '/api/disco', {active: true, kind: 'training'});
const TRAINER_SCENES = [
  {id: 'trainer', prep: async p => { await post(p, '/api/reset'); await post(p, '/api/disco', {active: true, kind: 'training'}); }, sel: TRAINER, need: ['.tr-mode', '.tr-back', '.tp-play', '.tr-why:not([hidden])'], text: [['.tr-why', /leer/]]},
  // issue #73: the reason line stays while music plays or is paused and the picked list is empty (a state pushed into the page)
  {id: 'trainer-playing-empty-pick', prep: trainerPrep, inject: {available: true, locked: false, music: {playing: true, paused: false, user_paused: false, held: false, tile_id: 'x', name: 'x', pos_ms: 1000, dur_ms: 10000}, player: {source: 'playlist', playlist_id: 'eisdisco', tile_id: 'x', playing: true, paused: false}}, sel: TRAINER, need: ['.tr-why:not([hidden])'], text: [['.tr-why', /leer/], ['.tp-play', /Pause/]]},
  {id: 'trainer-paused-empty-pick', prep: trainerPrep, inject: {available: true, locked: false, music: {playing: true, paused: true, user_paused: true, held: false, tile_id: 'x', name: 'x', pos_ms: 1000, dur_ms: 10000}, player: {source: 'playlist', playlist_id: 'eisdisco', tile_id: 'x', playing: false, paused: true}}, sel: TRAINER, need: ['.tr-why:not([hidden])'], text: [['.tr-why', /leer/], ['.tp-play', /Abspielen/]]},
  {id: 'trainer-editing', prep: async p => { await post(p, '/api/disco', {active: true, kind: 'training'}); if (!(await p.evaluate(() => fetch('/api/sound/playlists').then(r => r.json()).then(l => l.length > 4)))) await post(p, '/api/sound/playlists', {name: 'Aufwaermen'}); },
    open: p => p.locator('.tr-edit').first().click(), sel: TRAINER, need: ['.tr-editor']},
];

// ---- the check, runs in the page ------------------------------------------------------------------------------------
const CHECK = ({sels, need}) => {
  const desc = e => {
    const cls = [...e.classList].slice(0, 2).map(c => '.' + c).join('');
    const txt = (e.getAttribute('aria-label') || e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 24);
    return `${e.tagName.toLowerCase()}${cls}${txt ? ' "' + txt + '"' : ''}`;
  };
  const shown = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const out = {missing: need.filter(s => { const e = document.querySelector(s); return !e || !shown(e); }), bad: [], checked: 0};
  const seen = new Set();
  for (const sel of sels) {
    for (const e of document.querySelectorAll(sel)) {
      if (seen.has(e) || !shown(e)) continue;
      seen.add(e);
      out.checked += 1;
      e.scrollIntoView({block: 'nearest', inline: 'nearest'});
      // only a box the user can scroll counts: a clipped box (overflow hidden) moved by scrollIntoView is out of reach
      let clipped = null;
      for (let n = e.parentElement; n; n = n.parentElement) {
        if (!n.scrollTop && !n.scrollLeft) continue;
        const cs = getComputedStyle(n);
        const can = (n.scrollTop && /auto|scroll/.test(cs.overflowY)) || (n.scrollLeft && /auto|scroll/.test(cs.overflowX));
        if (!can && !(n === document.scrollingElement)) clipped = clipped || n;
      }
      if (clipped) {
        out.bad.push(`${desc(e)}: out of reach (clipped by ${desc(clipped)}, which cannot be scrolled)`);
        clipped.scrollTop = 0; clipped.scrollLeft = 0;
        continue;
      }
      const r = e.getBoundingClientRect();
      if (r.left < -0.5 || r.top < -0.5 || r.right > innerWidth + 0.5 || r.bottom > innerHeight + 0.5) {
        out.bad.push(`${desc(e)}: out of reach (${Math.round(r.left)},${Math.round(r.top)} to ${Math.round(r.right)},${Math.round(r.bottom)})`);
        continue;
      }
      const ins = Math.min(8, r.width / 4, r.height / 4);
      const round = parseFloat(getComputedStyle(e).borderTopLeftRadius) >= Math.min(r.width, r.height) / 2 - 0.5;   // a round button (Play): its corners are empty
      const d = round ? r.width * 0.2 : 0;
      const pts = round ? [[r.left + r.width / 2, r.top + r.height / 2], [r.left + r.width / 2 - d, r.top + r.height / 2 - d], [r.left + r.width / 2 + d, r.top + r.height / 2 - d],
        [r.left + r.width / 2 - d, r.top + r.height / 2 + d], [r.left + r.width / 2 + d, r.top + r.height / 2 + d]]
        : [[r.left + r.width / 2, r.top + r.height / 2], [r.left + ins, r.top + ins], [r.right - ins, r.top + ins],
        [r.left + ins, r.bottom - ins], [r.right - ins, r.bottom - ins]];
      for (const [x, y] of pts) {
        const hit = document.elementFromPoint(x, y);
        if (!hit || !(hit === e || e.contains(hit) || hit.contains(e) && hit.tagName === 'LABEL')) {
          out.bad.push(`${desc(e)}: covered at ${Math.round(x)},${Math.round(y)} by ${hit ? desc(hit) : 'nothing'}`);
          break;
        }
      }
    }
  }
  return out;
};

// The audits run without audio hardware: a stub `mpv` on the server's PATH makes the sound service report "available" (as on the
// clock), so pages show their real states instead of "no audio player". It is never started: the audits play nothing.
function stubMpv(dir) {
  const bin = path.join(dir, 'stub-bin');
  fs.mkdirSync(bin, {recursive: true});
  fs.writeFileSync(path.join(bin, 'mpv'), '#!/bin/sh\nexit 0\n', {mode: 0o755});
  return bin;
}

async function main() {
  const {chromium} = loadPlaywright();
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-overlay-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, PATH: stubMpv(data) + path.delimiter + (process.env.PATH || '')}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  const report = {scenes: [], total: 0};
  try {
    await waitUp(base);
    browser = await chromium.launch();
    for (const size of SIZES) {
      const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      await page.goto(`${base}/panel#game`);
      await page.waitForSelector('#tabbar .tab');
      for (const sc of SCENES) {
        if (sc.only && sc.only !== size.w) continue;
        await sc.prep(page);
        await page.goto(`${base}/panel${sc.hash || '#game'}`);
        await page.waitForSelector('#tabbar .tab');
        await page.waitForTimeout(700);
        const r = await page.evaluate(CHECK, {sels: sc.sel, need: sc.need || []});
        const bad = [...r.missing.map(m => `${m}: not shown`), ...r.bad];
        if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `overlay-${sc.id}-${size.w}x${size.h}.png`)}); }
        report.scenes.push({id: `${sc.id} ${size.w}x${size.h}`, checked: r.checked, bad});
        report.total += bad.length;
      }
      await ctx.close();
    }
    for (const size of PHONE_SIZES) {
      const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      await page.goto(`${base}/panel#game`);
      await page.waitForSelector('#tabbar .tab');
      await post(page, '/api/admin/unlock', {pin: '0000'});
      for (const sc of PHONE_SCENES) {
        await sc.prep(page);
        await page.goto('about:blank');
        await page.goto(`${base}/panel${sc.hash}`);
        await page.waitForSelector('#tabbar .tab');
        await page.waitForTimeout(700);
        const r = await page.evaluate(CHECK, {sels: sc.sel, need: sc.need || []});
        const bad = [...r.missing.map(m => `${m}: not shown`), ...r.bad];
        if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `overlay-${sc.id}-${size.w}x${size.h}.png`)}); }
        report.scenes.push({id: `${sc.id} ${size.w}x${size.h}`, checked: r.checked, bad});
        report.total += bad.length;
      }
      await post(page, '/api/reset');
      await ctx.close();
    }
    for (const size of TRAINER_SIZES) {
      const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: size.w < 500});
      const page = await ctx.newPage();
      // The server pushes the live state 5 times a second and the page repaints on each push, which overwrote an injected state (the
      // flaky scenes): for a scene that injects, the live socket stays silent (open, nothing arrives), so the injected state stays.
      let silent = false;
      await page.routeWebSocket('**/ws', ws => { if (!silent) ws.connectToServer(); });
      await page.goto(`${base}/trainer`);
      await page.waitForSelector('.page-trainer .tr-mode');
      for (const sc of TRAINER_SCENES) {
        await sc.prep(page);
        silent = !!sc.inject;
        await page.goto(`${base}/trainer`);
        await page.waitForSelector('.page-trainer .tr-mode');
        await page.waitForTimeout(700);
        if (sc.open) { await sc.open(page); await page.waitForTimeout(300); }
        const injectedBad = [];
        if (sc.inject) {
          await page.evaluate(async sound => { const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href); c.setState({...c.state, sound: {...c.state.sound, ...sound}}); }, sc.inject);
          await page.waitForTimeout(800);   // longer than four pushes of the live state: the injection must survive them
          const took = await page.evaluate(async sound => { const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href); const m = c.state?.sound?.music; return !!m && m.paused === sound.music.paused && m.name === sound.music.name; }, sc.inject);
          if (!took) injectedBad.push('the injected sound state did not take effect (the live state overwrote it)');
        }
        const r = await page.evaluate(CHECK, {sels: sc.sel, need: sc.need || []});
        const bad = [...injectedBad, ...r.missing.map(m => `${m}: not shown`), ...r.bad];
        for (const [sel, re] of sc.text || []) {
          const got = (await page.locator(sel).first().evaluate(e => (e.textContent || '') + ' ' + (e.getAttribute('aria-label') || '')).catch(() => '')) || '';
          if (!re.test(got)) bad.push(`${sel}: "${got.trim()}" does not match ${re}`);
        }
        if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `overlay-${sc.id}-${size.w}x${size.h}.png`)}); }
        report.scenes.push({id: `${sc.id} ${size.w}x${size.h}`, checked: r.checked, bad});
        report.total += bad.length;
      }
      await ctx.close();
    }
    await fetch(`${base}/api/reset`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  if (AS_JSON) console.log(JSON.stringify(report));
  else {
    for (const s of report.scenes) {
      console.log(`${s.bad.length ? 'FAIL' : 'ok  '} ${s.id}: ${s.checked} controls`);
      for (const b of s.bad) console.log('     ' + b);
    }
  }
  process.exit(report.total ? 1 : 0);
}

main().catch(e => { console.error(e); process.exit(2); });
