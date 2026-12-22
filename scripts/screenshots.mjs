// Regenerates the screenshot gallery in docs/screenshots/ from the mock server (no hardware, no network).
//
//   node scripts/screenshots.mjs [--out DIR] [--only name,name] [--url http://127.0.0.1:PORT]
//
// Without --url it starts `python -m stadionuhr serve --mock` on a free port with an empty data folder and stops it
// at the end. The python of the server is $PYTHON, else "python". Needs playwright (npm i -g playwright, or NODE_PATH)
// and its chromium. Pages are shot at 1280x800 (the trainer phone page at 390x844), device scale 1, as PNG.
//
// Only fictional teams (EV Nordstadt, EC Südhafen) and the neutral default logo appear. Any IP address on a page is
// rewritten to 192.168.1.50 (192.168.1.1 for a ".1" router address) before the shot, so no address of the machine that runs the script leaks into the docs.
// The top bar of the panel is still being redesigned: refresh the gallery after UI changes (see CONTRIBUTING.md).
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
const OUT = path.resolve(opt('--out') || path.join(ROOT, 'docs', 'screenshots'));
const ONLY = opt('--only') ? new Set(opt('--only').split(',')) : null;
const MAX_BYTES = 400 * 1024;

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

const post = async (base, p, body = {}) => {
  const r = await fetch(base + p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  if (r.status >= 400) throw new Error(`${p} -> ${r.status} ${await r.text()}`);
  return r.json().catch(() => ({}));
};
const wait = (page, ms) => page.waitForTimeout(ms);

// One game with two fictional teams, in the state each shot needs.
const HOME = {name: 'EV Nordstadt', short: 'NOR', color: '#c8102e'};
const GUEST = {name: 'EC Südhafen', short: 'SUD', color: '#1d5fa8'};
const teams = async base => { await post(base, '/api/team/home', HOME); await post(base, '/api/team/guest', GUEST); };
const fresh = async base => {
  await post(base, '/api/disco', {active: false}).catch(() => {});
  await post(base, '/api/reset');
  await teams(base);
};
const inGame = async base => {
  await fresh(base);
  await post(base, '/api/pregame/begin');
  await post(base, '/api/period', {value: 2}).catch(() => {});
  await post(base, '/api/clock', {display: '12:34'}).catch(() => {});
  for (const [team, n] of [['home', 3], ['guest', 2]]) for (let i = 0; i < n; i++) await post(base, '/api/score', {team, delta: 1});
  for (const [team, n, m] of [['home', 12, 2], ['home', 7, 2], ['guest', 4, 5]]) {
    await post(base, '/api/penalty/add', {team, number: n, minutes: m, double: false, name: '', misconduct: false});
  }
};

// Unlock the admin area with the default PIN on the pad, then open the hash.
async function unlockAdmin(page, base, hash, query = '') {
  await page.goto(`${base}/panel${query}#${hash}`); await wait(page, 1200);
  const key = page.locator('button', {hasText: /^0$/});
  if (await key.count()) {
    for (let i = 0; i < 4; i++) await key.first().click();
    await page.locator('button', {hasText: /Entsperren|Unlock/}).click(); await wait(page, 800);
    const later = page.locator('button', {hasText: /Später|Nicht jetzt/});
    if (await later.count()) await later.first().click().catch(() => {});
    await page.goto(`${base}/panel${query}#${hash}`); await wait(page, 1500);
  }
}

// The mock has no GitHub: a fictional newer release (v1.3 over v1.2) for the update card and the banner.
const fakeUpdate = page => page.route(/\/api\/system\/update(\/check)?$/, route => route.fulfill({
  contentType: 'application/json',
  body: JSON.stringify({available: true, current: {version: 'v1.2', commit: 'a1b2c3d'}, error: null, error_text: null, source: 'release',
    repo: 'owner/repo', game_on_board: false, checked_at: Date.now() / 1000,
    latest: {ref: 'v1.3', commit: 'e4f5a6b', name: 'v1.3', url: 'https://example.invalid/releases/v1.3', published_at: '2026-11-28T10:00:00Z',
      notes: 'Fictional release notes for the documentation.'}}),
}));

// The start page's Eisplan column (issue #193): a fictional plan of today and tomorrow (fictional teams only), built around the time of the shot.
const fakeEisplan = page => page.route(/\/api\/eisplan\?date=/, route => {
  const date = new URL(route.request().url()).searchParams.get('date');
  const iso = min => {
    const d = new Date(Date.now() + min * 60000);
    const off = new Intl.DateTimeFormat('en-US', {timeZone: 'Europe/Berlin', timeZoneName: 'longOffset'}).formatToParts(d).find(p => p.type === 'timeZoneName').value.replace('GMT', '') || '+00:00';
    return d.toLocaleString('sv-SE', {timeZone: 'Europe/Berlin'}).replace(' ', 'T') + off;
  };
  const e = (title, from, to, x = {}) => ({title, start: iso(from), end: iso(to), all_day: false, type: 'training', mode_kind: null, mode: null, highlight: false, age_class: null,
    home: null, away: null, home_text: null, away_text: null, teams: [], faceoff: null, ...x});
  const g = (title, from, to, cls, mode, home, away) => e(title, from, to, {type: 'game', mode_kind: 'game', mode, highlight: true, age_class: cls, home, away});
  const today = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
  const entries = date === today
    ? [g('Spieltermin: U13 EV Nordstadt - EC Südhafen', -20, 70, 'U13', 'DEB_U13', 'EV Nordstadt', 'EC Südhafen'), e('Training U9', 100, 160, {age_class: 'U9'}),
      e('Publikumslauf', 190, 250, {type: 'public', mode_kind: 'free', highlight: true})]
    : [g('Spieltermin: U15 EV Nordstadt - EC Südhafen', 1500, 1600, 'U15', 'DEB_U15', 'EV Nordstadt', 'EC Südhafen')];
  return route.fulfill({contentType: 'application/json', body: JSON.stringify({date, configured: true, covered: true, stale: false, entries})});
});

// name: file name (without .png); setup: server state before the page opens; hash, query, admin, trainer and saver say how
// the page is reached; routes: fake some API answers before the page loads; after: a click or two on the opened page (a dialog).
const SCENES = [
  {name: 'start', setup: fresh, hash: 'start', routes: fakeEisplan},
  {name: 'modus', setup: fresh, hash: 'mode'},
  {name: 'pregame', setup: async b => { await fresh(b); await post(b, '/api/pregame', {mode: 'countdown', minutes: 20}); }, hash: 'game'},
  {name: 'spiel', setup: inGame, hash: 'game'},
  {name: 'strafen', setup: inGame, hash: 'penalties'},
  {name: 'strafe-bearbeiten', setup: inGame, hash: 'game', after: p => p.locator('.g-pen').first().click()},
  {name: 'strafe-neu', setup: inGame, hash: 'game', after: p => p.locator('.btn-penalty').first().click()},
  {name: 'modus-teamwahl', setup: fresh, hash: 'mode', after: p => p.locator('.team-pick').first().click()},
  {name: 'musik', setup: fresh, hash: 'sound', query: '?mock=1'},
  {name: 'eisdisco', setup: async b => { await fresh(b); await post(b, '/api/disco', {active: true, kind: 'disco'}); }, hash: 'disco'},
  {name: 'licht', setup: fresh, hash: 'light'},
  {name: 'admin', setup: fresh, admin: 'admin'},
  // taller than the others so the Leitungstest (line test) card and the update card are in the shot
  {name: 'admin-system', setup: fresh, admin: 'admin/system', viewport: {width: 1280, height: 1150}},
  {name: 'admin-update', setup: fresh, admin: 'admin/system/update', routes: fakeUpdate, viewport: {width: 1280, height: 800}},
  {name: 'mehr', setup: fresh, hash: 'more'},
  {name: 'admin-fernbedienung', setup: fresh, admin: 'admin/remote'},
  {name: 'admin-notfall', setup: fresh, admin: 'admin/override'},
  // one token with a fictional name; the secret is shown once on creation and dismissed again before the shot
  {name: 'admin-api', setup: fresh, admin: 'admin/api', after: async p => {
    await p.locator('input').first().fill('Scoreboard script');
    await p.locator('button', {hasText: /Erstellen/}).click(); await wait(p, 800);
    await p.locator('button', {hasText: /^Fertig$/}).click();
  }},
  {name: 'admin-wlan-update', setup: fresh, admin: 'admin/network'},
  {name: 'admin-licht', setup: fresh, admin: 'admin/light'},
  {name: 'admin-sounds', setup: fresh, admin: 'admin/sounds', query: '?mock=1'},
  {name: 'admin-signal', setup: fresh, admin: 'admin/lab'},
  {name: 'eismeister', setup: fresh, hash: 'eismeister'},
  {name: 'anzeige', setup: inGame, hash: 'board'},
  {name: 'trainer-handy', setup: fresh, trainer: true, viewport: {width: 390, height: 844}},
  {name: 'bildschirmschoner', setup: fresh, saver: true},
];

// Every IPv4 address in the visible text becomes a documentation example address: a router-like ".1" (gateway, DNS)
// becomes 192.168.1.1, everything else 192.168.1.50, and the port of the screenshot server becomes the product's 8080.
const SCRUB = () => {
  const re = /\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{2,5})?\b/g;
  const fix = m => {
    const ip = m.split(':')[0];
    return (/\.1$/.test(ip) && !ip.startsWith('127.') ? '192.168.1.1' : '192.168.1.50') + (m.includes(':') ? ':8080' : '');
  };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) n.nodeValue = n.nodeValue.replace(re, fix);
  for (const i of document.querySelectorAll('input')) i.value = i.value.replace(re, fix);
  for (const i of document.querySelectorAll('input[placeholder]')) i.placeholder = i.placeholder.replace(re, fix);
};

// Show names that belong to one real rink become neutral, and the load and disk figures of the machine that runs the
// script are replaced by fixed example values.
const NEUTRAL = () => {
  const names = [[/Valhalla Calling?/g, 'Einlauf 1'], [/Warriors Call/g, 'Einlauf 2']];
  const fig = [[/^\s*\d+\.\d+ \/ \d+\.\d+ \/ \d+\.\d+\s*$/, '0.40 / 0.35 / 0.30'], [/^\s*[\d.]+ GB \/ [\d.]+ GB\s*$/, '28.4 GB / 57.6 GB']];
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    let v = n.nodeValue;
    for (const [re, to] of names) v = v.replace(re, to);
    for (const [re, to] of fig) if (re.test(v)) v = to;
    if (v !== n.nodeValue) n.nodeValue = v;
  }
};

async function shot(page, file) {
  await page.evaluate(NEUTRAL).catch(() => {});
  await page.evaluate(SCRUB).catch(() => {});
  await page.screenshot({path: file, type: 'png'});
  const size = fs.statSync(file).size;
  if (size > MAX_BYTES) throw new Error(`${path.basename(file)} is ${Math.round(size / 1024)} KB, over the ${MAX_BYTES / 1024} KB limit`);
  console.log(`${path.basename(file)}  ${Math.round(size / 1024)} KB`);
}

async function main() {
  const {chromium} = loadPlaywright();
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-shots-data-'));
    fs.writeFileSync(path.join(data, 'cup.json'), '{"hidden": true}');      // no Celtics Cup tile (#394): its logo is a real one, not for the docs
    // a stub "mpv" on the server's PATH only, so the music pages see an installed player (nothing is ever played)
    const bin = path.join(data, 'bin'); fs.mkdirSync(bin);
    fs.writeFileSync(path.join(bin, 'mpv'), '#!/bin/sh\nexit 0\n', {mode: 0o755});
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, PATH: bin + path.delimiter + (process.env.PATH || '')}, stdio: ['ignore', 'ignore', 'pipe']});
    base = `http://127.0.0.1:${port}`;
  }
  let browser, failed = false;
  try {
    await waitUp(base);
    fs.mkdirSync(OUT, {recursive: true});
    browser = await chromium.launch();
    for (const sc of SCENES) {
      if (ONLY && !ONLY.has(sc.name)) continue;
      await sc.setup(base);
      const ctx = await browser.newContext({viewport: sc.viewport || {width: 1280, height: 800}, deviceScaleFactor: 1, locale: 'de-DE'});
      const page = await ctx.newPage();
      if (sc.routes) await sc.routes(page);
      try {
        const file = path.join(OUT, `${sc.name}.png`);
        if (sc.admin) {
          await unlockAdmin(page, base, sc.admin, sc.query || '');
          if (sc.after) { await sc.after(page); await wait(page, 800); }
        } else if (sc.trainer) {
          // the panel itself (localhost) asks for the one-time trainer link; this browser opens it like a phone would
          const {url} = await post(base, '/api/trainer/pairing');
          await page.goto(new URL(new URL(url).pathname, base).href); await page.waitForSelector('body'); await wait(page, 1500);
        } else if (sc.saver) {
          await page.clock.install();
          await page.goto(`${base}/panel#start`); await page.waitForSelector('#app[data-role]'); await wait(page, 800);
          await page.clock.fastForward('11:00');   // the saver starts after 10 minutes by default
          await wait(page, 600);
          await page.waitForSelector('.saver', {timeout: 5000});
        } else {
          await page.goto(`${base}/panel${sc.query || ''}#${sc.hash}`);
          await page.waitForSelector('#app[data-role]'); await wait(page, 1200);
          if (sc.after) { await sc.after(page); await wait(page, 800); }
        }
        await shot(page, file);
      } finally { await ctx.close(); }
    }
    await fresh(base);
  } catch (e) { failed = true; console.error(e.message || e); }
  finally {
    if (browser) await browser.close();
    if (srv) srv.kill('SIGTERM');
    if (data) fs.rmSync(data, {recursive: true, force: true});
  }
  process.exit(failed ? 1 : 0);
}
main();
