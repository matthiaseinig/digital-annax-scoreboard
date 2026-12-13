// Issue #372 (owner 2026-12-13): in a game the Pause key only pauses; MUSIK STOPP / MUSIK START is gone. In a real browser against
// `serve --mock` on a private port, at 800x480, 1280x800 and 390x844, with the game in play (clock running) and a song audible:
//   AC1  the Spiel page strip's key, the top bar's Play/Pause and the Musik tab's main key each send one plain pause
//        (POST /api/sound/player/pause), never /api/sound/lock; the next clock stop's stoppage music is the server's (tests/test_sound_normal_mode_339.py).
//   AC2  no key, label or banner says MUSIK STOPP / MUSIK START (or MUSIC STOP / START) on the Spiel page, the Musik tab, the top bar
//        or the trainer page, also when an old server still reports ``locked``: then the keys show Play and send a play, never an unlock.
//        The strip's key sits in the slot where MUSIK STOPP was (music_strip_278_check.mjs BEFORE ``btn``: left, width, height, 1 px).
// Nothing is played: the sound calls are answered by the test; the playing state is injected over the first websocket snapshot.
//
//   node tests/pause_only_372_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const until = async (cond, ms = 3000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 40)); } return false; };
const post = (page, p, body = {}) => page.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(r => r.status), [p, body]);

// where MUSIK STOPP sat in the strip (music_strip_278_check.mjs BEFORE, measured on origin/main): [left, width, height]
const SLOT = {'800x480': [485, 70, 71], '1280x800': [813, 70, 70], '390x844': [312, 70, 70]};
const MUSIC = {playing: true, paused: false, held: false, user_paused: false, tile_id: 't1', name: 'Song 372', artist: '', sound_id: '', cover: '', pos_ms: 4000, dur_ms: 60000};
const PLAYING = {available: true, locked: false, music: MUSIC, effects: [],
  player: {source: 'playlist', playlist_id: 'pl', volume: null, tile_id: 't1', title: 'Song 372', playing: true, paused: false}};
// an old server that still reports MUSIK STOPP (never set any more, AC3): held music, nothing audible
const OLD_LOCK = {...PLAYING, locked: true, music: {...MUSIC, playing: false, held: true}, player: {...PLAYING.player, playing: false}};

const inject = (page, sound) => page.evaluate(async x => {
  const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  for (let i = 0; i < 100 && !c.state?.clock; i++) await new Promise(r => setTimeout(r, 50));
  c.setState({...c.state, sound: {...(c.state.sound || {}), ...x}});
}, sound);

/** Every visible element that names the music lock (its text, aria-label or title), and the lock banners. */
const lockWords = page => page.evaluate(() => {
  const re = /MUSI[KC]\s+(STOPP?|START)\b|MUSI[KC] GESPERRT|MUSIC LOCKED/i;   // not "Musik stoppen" (the trainer's stop key)
  const seen = [];
  for (const e of document.querySelectorAll('button, [role=status], .btn, label, span, div')) {
    if (!e.getClientRects().length) continue;
    const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ');
    for (const v of [own, e.getAttribute('aria-label') || '', e.getAttribute('title') || '']) if (re.test(v)) seen.push(`${e.tagName.toLowerCase()}.${e.className}: ${v.trim()}`);
  }
  for (const sel of ['.sound-locked-banner', '.tr-locked', '.musik-stopp:not(.play-pause)']) if (document.querySelector(sel)) seen.push('element ' + sel);
  return seen;
});

async function context(browser, w, h) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const calls = [];
  await page.routeWebSocket(/\/ws$/, ws => {      // the first snapshot only: the injected sound state is not overwritten
    const server = ws.connectToServer();
    let first = true;
    server.onMessage(m => { if (first) { first = false; ws.send(m); } });
  });
  for (const p of ['player/pause', 'player/play', 'lock', 'unlock', 'external/playpause']) {
    await page.route('**/api/sound/' + p, async route => { calls.push(p); await route.fulfill({json: {ok: true}}); });
  }
  return {ctx, page, calls};
}

async function tapSends(page, calls, sel, want, why) {
  calls.length = 0;
  await page.locator(sel).first().click();
  const one = await until(() => calls.length >= 1);
  await page.waitForTimeout(150);
  check(one && calls.length === 1 && calls[0] === want, `${why}: one ${want} (${JSON.stringify(calls)})`);
}

async function run(browser, base, w, h) {
  const tag = `${w}x${h}`;
  const {ctx, page, calls} = await context(browser, w, h);
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin'); await post(page, '/api/clock/start');
  await page.reload(); await page.waitForSelector('.page-game .sound-strip');
  await inject(page, PLAYING);
  await page.waitForTimeout(400);
  const st = await page.evaluate(async () => {
    const c = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
    return {phase: c.state.phase, running: c.state.clock.running, pregame: !!c.state.pregame?.active};
  });
  check(st.phase === 'game' && st.running && !st.pregame, `${tag}: the game is in play (${JSON.stringify(st)})`);

  // ---- Spiel page: the strip's key
  const key = await page.evaluate(() => {
    const b = [...document.querySelectorAll('.page-game .sound-strip button')].filter(e => e.getClientRects().length);
    return b.map(e => { const r = e.getBoundingClientRect(); return {cls: e.className, label: e.getAttribute('aria-label'), l: Math.round(r.left), w: Math.round(r.width), h: Math.round(r.height)}; });
  });
  check(key.length === 1 && /play-pause/.test(key[0].cls) && /is-pause/.test(key[0].cls), `${tag} AC2: the strip has one key, the plain Play/Pause showing Pause (${JSON.stringify(key)})`);
  const slot = SLOT[tag];
  check(key.length === 1 && slot.every((v, i) => Math.abs(v - [key[0].l, key[0].w, key[0].h][i]) <= 1), `${tag} AC2: it sits in the slot where MUSIK STOPP was (${slot} vs ${key[0] && [key[0].l, key[0].w, key[0].h]})`);
  check((await lockWords(page)).length === 0, `${tag} AC2: nothing on the Spiel page or the top bar says MUSIK STOPP / START (${JSON.stringify(await lockWords(page))})`);
  if (SHOTS) {
    fs.mkdirSync(SHOTS, {recursive: true});
    await page.screenshot({path: path.join(SHOTS, `spiel-${tag}.png`)});
    await page.locator('.page-game .sound-strip').screenshot({path: path.join(SHOTS, `strip-${tag}.png`)});   // below the fold on a phone
  }
  await tapSends(page, calls, '.page-game .sound-strip button:visible', 'player/pause', `${tag} AC1: the strip's Pause in play sends`);
  const tb = await page.evaluate(() => { const b = document.querySelector('#tabbar .tb-play'); return b && b.getClientRects().length ? b.getAttribute('aria-label') : null; });
  if (tb !== null) {
    await inject(page, PLAYING);
    await tapSends(page, calls, '#tabbar .tb-play', 'player/pause', `${tag} AC1: the top bar's Pause in play sends`);
  } else check(w < 760, `${tag}: the top bar's Play/Pause is shown on a panel size (missing)`);
  // an old server's lock: Play, never an unlock
  await inject(page, OLD_LOCK);
  await page.waitForTimeout(200);
  check((await lockWords(page)).length === 0, `${tag} AC2: an old server's lock shows no MUSIK START on the Spiel page (${JSON.stringify(await lockWords(page))})`);
  await tapSends(page, calls, '.page-game .sound-strip button:visible', 'player/play', `${tag} AC2: under an old server's lock the strip's key sends`);

  // ---- the Musik tab
  await page.evaluate(() => { location.hash = '#sound'; });
  await page.waitForSelector('.music-left .tp-play');
  await inject(page, PLAYING);
  await page.waitForTimeout(400);
  check((await lockWords(page)).length === 0, `${tag} AC2: nothing on the Musik tab says MUSIK STOPP / START (${JSON.stringify(await lockWords(page))})`);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `musik-${tag}.png`)});
  await tapSends(page, calls, '.music-left .tp-play', 'player/pause', `${tag} AC1: the Musik tab's Pause in play sends`);
  await inject(page, OLD_LOCK);
  await page.waitForTimeout(200);
  check((await lockWords(page)).length === 0, `${tag} AC2: an old server's lock shows no banner or MUSIK START on the Musik tab (${JSON.stringify(await lockWords(page))})`);
  calls.length = 0;
  await page.locator('.music-left .tp-play').click();
  await page.waitForTimeout(300);
  check(!calls.includes('unlock') && !calls.includes('lock'), `${tag} AC2: under an old server's lock the Musik tab's key never unlocks (${JSON.stringify(calls)})`);
  await ctx.close();
}

async function trainer(browser, base, w, h) {
  const tag = `${w}x${h} trainer`;
  const {ctx, page} = await context(browser, w, h);
  await page.goto(`${base}/trainer`);
  await page.waitForSelector('.tp-play');
  await inject(page, OLD_LOCK);
  await page.waitForTimeout(300);
  check((await lockWords(page)).length === 0, `${tag} AC2: no MUSIK STOPP banner on the trainer page, also under an old server's lock (${JSON.stringify(await lockWords(page))})`);
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `trainer-${w}x${h}.png`)});
  await ctx.close();
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-pause372-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const [w, h] of [[800, 480], [1280, 800], [390, 844]]) await run(browser, base, w, h);
    await trainer(browser, base, 390, 844);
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
