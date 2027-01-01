// Issue #442: the question before a stored game or the game on the board is replaced, in a real headless browser against a mock server (wall clock at 20:00,
// fictional Eisplan: tests/start_adopt_437_serve.py): on Start, in the pregame, on the Eisplan tab, on the hockey-online question and for Eisdisco, at 1280x800,
// 800x480 and 390x844. Two devices: one panel is stale (its WebSocket delivers nothing more) while the other one goes on. Then what the operator sees of a
// game that was interrupted: it stays on the card through a mistaken game, a countdown by mistake and a restart of the server, and comes back with its teams.
//   node tests/stored_game_442_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH), PYTHON.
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
const sleep = ms => new Promise(r => setTimeout(r, ms));
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 30000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await sleep(50); } return false; };
const SIZES = [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}];

let base = '', jar = '';
async function api(p, body, {strict = false} = {}) {
  const r = await fetch(base + p, {method: body === undefined ? 'GET' : 'POST', headers: {'Content-Type': 'application/json', Cookie: jar}, body: body === undefined ? undefined : JSON.stringify(body)});
  const c = r.headers.get('set-cookie'); if (c) jar = c.split(';')[0];
  const j = await r.json().catch(() => null);
  if (r.status === 409 && j?.detail?.confirm && !strict) return api(p, {...body, confirm: j.detail.confirm});       // the other device's operator says yes
  if (!r.ok) throw new Error(`${p}: ${r.status} ${JSON.stringify(j)}`);
  return j;
}
const stateOf = () => api('/api/state');
const savedOf = () => api('/api/game/saved').catch(() => null);
const home = async () => (await stateOf()).home.score;

/** A panel; ``stale(true)``: the live state stops on this device, its requests still reach the server. ``ho``: what the state says of hockey-online. */
async function open(browser, size, hash = 'start', ho = null) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: size.w < 700, isMobile: size.w < 700});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = [], posts = [];
  let frozen = false;
  const linked = m => { const x = ho && JSON.parse(m); return x?.type === 'state' ? JSON.stringify({...x, state: {...x.state, ho}}) : m; };
  if (ho) await page.route('**/api/state', async route => { const res = await route.fetch(); await route.fulfill({response: res, json: {...await res.json(), ho}}); });
  page.on('pageerror', e => errors.push(String(e)));
  page.on('request', r => { if (r.method() === 'POST') posts.push({path: new URL(r.url()).pathname, body: JSON.parse(r.postData() || '{}')}); });
  await page.routeWebSocket(/\/ws/, ws => { const server = ws.connectToServer(); server.onMessage(m => { if (!frozen) ws.send(linked(m)); }); });
  await page.goto(`${base}/panel#${hash}`);
  return {ctx, page, errors, posts, stale: on => { frozen = on; }};
}
const dialogs = page => page.locator('#dialog-root .scrim').count();
const question = page => page.locator('#dialog-root .dialog-text').last().innerText();
const yes = page => page.locator('#dialog-root .dialog-actions .btn').last();
const no = page => page.locator('#dialog-root .dialog-actions .btn').first();
const asked = (page, n = 1) => until(async () => await dialogs(page) === n);
const toast = page => page.evaluate(() => { const t = document.querySelector('#toast'); return t && !t.hidden ? t.textContent : ''; });
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };
/** Nothing sticks out of the window, every key of the question is whole and at least 44 px high. */
const fits = page => page.evaluate(() => {
  const inside = e => { const q = e.getBoundingClientRect(); return q.left >= -0.5 && q.right <= innerWidth + 0.5 && q.top >= -0.5 && q.bottom <= innerHeight + 0.5; };
  const keys = [...document.querySelectorAll('#dialog-root .dialog-actions .btn')], box = document.querySelector('#dialog-root .dialog');
  return document.documentElement.scrollWidth <= innerWidth + 1 && keys.length === 2 && keys.every(k => inside(k) && k.getBoundingClientRect().height >= 44) && inside(box);
});

/** A board with nothing on it and nothing stored. */
async function clean() {
  if ((await stateOf()).disco?.active) await api('/api/disco', {active: false});
  await api('/api/reset', {});
  for (let i = 0, s; i < 4 && (s = await savedOf()); i++) await fetch(base + '/api/game/saved', {method: 'DELETE', headers: {'Content-Type': 'application/json', Cookie: jar}, body: JSON.stringify({id: s.id, live: s.on_board})});
  for (const side of ['home', 'guest']) await api('/api/team/' + side, {name: side === 'home' ? 'EV Nordstadt' : 'EC Südhafen'});
}
/** The other device plays a game up to ``goals``:1. */
async function play(goals) {
  await api('/api/pregame/begin', {});
  await api('/api/score', {team: 'home', value: goals}); await api('/api/score', {team: 'guest', value: 1});
  return (await stateOf()).game_token;
}
/** The other device leaves the game for Eisdisco and ends that: the game is stored and offered. */
async function store(goals) {
  await play(goals);
  await api('/api/disco', {active: true, kind: 'disco'}); await api('/api/disco', {active: false});
  const s = await savedOf();
  if (!s?.confirm || s.home !== goals) throw new Error('not stored: ' + JSON.stringify(s));
  return s;
}

/** A tile; Eisdisco shows the light check first (#243). */
async function tap(page, tile) {
  await page.locator(tile).first().click();
  if (tile === '.tile-disco') await page.locator('.lcheck-start').click();
}

/** "Spiel beginnen", after the light check where the mode uses the light. */
async function begin(page) {
  await page.locator('.pg-begin').click();
  if (await until(() => page.locator('.lcheck-start').isVisible(), 800)) await page.locator('.lcheck-start').click();
}

/** Start, a stale panel: the server's question comes once and names the game on the board; "Abbrechen" leaves it alone. */
async function startStale(browser, size, tile, name, done) {
  const tag = `${size.w}x${size.h} Start, stale, ${name}: `;
  await clean();
  const p = await open(browser, size), {page} = p;
  await page.waitForSelector(tile);
  p.stale(true);
  await play(2);
  await tap(page, tile);
  check(await asked(page), tag + 'the question comes');
  const q = await question(page);
  check(/EV Nordstadt 2:1 EC Südhafen/.test(q), tag + `and names the game (${q})`);
  check(await fits(page), tag + 'it fits the window');
  await shot(page, `start-${name}-${size.w}x${size.h}`);
  await no(page).click();
  await sleep(300);
  check(await home() === 2 && await dialogs(page) === 0 && await toast(page) === '', tag + 'Abbrechen: the game stays, no message');
  await tap(page, tile);
  await asked(page);
  await yes(page).click();
  check(await until(done), tag + 'the answer starts it');
  await sleep(200);
  check(await dialogs(page) === 0, tag + 'one question only');
  check((await savedOf())?.home === 2, tag + 'the game is stored and offered');
  check(p.errors.length === 0, tag + `no page errors ${p.errors.join('|')}`);
  await p.ctx.close();
}

/** Start, a panel that knows: its own question is the only one; another game that began while it was open is asked about by itself. */
async function startKnown(browser, size) {
  const tag = `${size.w}x${size.h} Start, the game is known: `;
  await clean();
  await play(2);
  const p = await open(browser, size), {page} = p;
  await page.waitForSelector('.tile-main');
  await until(async () => page.locator('.resume-running').isVisible());
  await page.locator('.tile-main').click();
  await asked(page);
  const mine = await question(page);
  await yes(page).click();
  check(await until(async () => await home() === 0), tag + `the panel's own question is enough (${mine})`);
  await sleep(200);
  check(await dialogs(page) === 0 && p.posts.filter(x => x.path === '/api/preset').length === 1, tag + 'one question, one request');
  await page.evaluate(() => { location.hash = '#start'; });
  await clean(); await play(3);
  await until(async () => page.locator('.resume-running').isVisible());
  await page.locator('.tile-main').click();
  await asked(page);
  await api('/api/reset', {}); await play(4);                  // the other device begins the next game while the question is open
  await yes(page).click();
  check(await until(async () => await dialogs(page) === 1 && /4:1/.test(await question(page))), tag + 'a game that began meanwhile is asked about, not confirmed away');
  await no(page).click();
  await sleep(200);
  check(await home() === 4, tag + 'and stays');
  await p.ctx.close();
}

/** The pregame: the countdown by hand and "Spiel beginnen" ask for the stored game once; the stored one comes back when the new game was a mistake. */
async function pregame(browser, size) {
  const tag = `${size.w}x${size.h} pregame: `;
  await clean();
  const game = await store(2), no2 = (await savedOf()).id;
  const p = await open(browser, size, 'game'), {page} = p;
  await api('/api/pregame', {mode: 'countdown', seconds: 600});
  await page.locator('.pg-cd-go').click();
  check(await asked(page), tag + 'the countdown asks');
  check(/gespeichert: EV Nordstadt 2:1 EC Südhafen/.test(await question(page)) && await fits(page), tag + `for the stored game, and fits (${await question(page)})`);
  await shot(page, `pregame-${size.w}x${size.h}`);
  await no(page).click();
  await sleep(300);
  check((await stateOf()).pregame.countdown.state === 'ready' && (await savedOf()).id === no2, tag + 'Abbrechen: no countdown, the stored game stays');
  await begin(page);
  check(await asked(page), tag + 'Spiel beginnen asks');
  await yes(page).click();
  check(await until(async () => !(await stateOf()).pregame.active), tag + 'and begins after the answer');
  await api('/api/clock/start', undefined).catch(() => {});
  const r = await fetch(base + '/api/clock/start', {method: 'POST', headers: {Cookie: jar}});
  check(r.status === 200 && await dialogs(page) === 0, tag + 'the clock of the game asks nothing');
  await until(async () => (await stateOf()).clock.elapsed > 0); await api('/api/clock/stop', {});
  await page.evaluate(() => { location.hash = '#start'; });
  await page.waitForSelector('.tile-main');
  check(await until(async () => (await savedOf())?.id !== no2), tag + 'the new game is saved');      // the stored one has moved aside (#536: never a fixed wait)
  await api('/api/game/abort', {});                             // the other device: it was a mistake
  const card = page.locator('.resume-card:not(.resume-running)');
  check(await until(async () => await card.isVisible() && /2:1/.test(await card.innerText())), tag + 'the replaced game is offered again at once, without a reload');
  check(/Vorheriges Spiel fortsetzen/.test(await card.innerText()), tag + 'named as the previous one');
  await shot(page, `replaced-${size.w}x${size.h}`);
  await card.locator('.btn-primary').click();
  check(await until(async () => await home() === 2), tag + `and goes on (${game.clock})`);
  await p.ctx.close();
}

/** A panel that never saw the game (its live state lagged from before "Spiel beginnen" until the abort) still offers the stored one (#536). */
async function missedGame(browser, size) {
  const tag = `${size.w}x${size.h} a game the panel never saw: `;
  await clean();
  await store(2);
  const p = await open(browser, size, 'game'), {page} = p;
  await page.waitForSelector('.pg-begin');
  p.stale(true);
  await play(3);
  check(await until(async () => (await savedOf())?.home === 3), tag + 'the other device\'s game is saved');
  await page.evaluate(() => { location.hash = '#start'; });
  await page.locator('.resume-card:not(.resume-running)').waitFor({state: 'attached'});       // loaded while that game is on the board
  p.stale(false);
  await api('/api/game/abort', {});
  const card = page.locator('.resume-card:not(.resume-running)');
  check(await until(async () => await card.isVisible() && /2:1/.test(await card.innerText()), 10000), tag + 'the stored game is offered');
  check(p.errors.length === 0, tag + `no page errors ${p.errors.join('|')}`);
  await p.ctx.close();
}

/** "Fortsetzen" on a stale card: a game is on the board by now. */
async function staleCard(browser, size) {
  const tag = `${size.w}x${size.h} Fortsetzen, stale: `;
  await clean();
  await store(2);
  const p = await open(browser, size), {page} = p;
  const card = page.locator('.resume-card:not(.resume-running)');
  await card.waitFor();
  p.stale(true);
  await play(5);
  await card.locator('.btn-primary').click();
  check(await until(async () => await toast(page) !== ''), tag + `a message (${await toast(page)})`);
  await sleep(200);
  check(await home() === 5 && await dialogs(page) === 0, tag + 'the game on the board stays, no question');
  await p.ctx.close();
}

/** The Eisplan tab: its question names the stored game, "Spiel beginnen" asks nothing more. */
async function eisplan(browser, size) {
  const tag = `${size.w}x${size.h} Eisplan tab: `;
  await clean();
  await store(2);
  const p = await open(browser, size, 'eisplan'), {page} = p;
  await page.waitForSelector('.page-eisplan .eis-slot');
  await page.locator('.page-eisplan li.eis-slot', {hasText: 'Musterstadt'}).locator('.epl-start').click();
  await asked(page);
  const text = await page.locator('#dialog-root .epl-changes').innerText();
  check(/EV Nordstadt 2:1 EC Südhafen/.test(text) && await fits(page), tag + `the stored game stands in its question (${text.replace(/\n/g, ' / ')})`);
  await shot(page, `eisplan-${size.w}x${size.h}`);
  await no(page).click();
  await sleep(200);
  check(!(await stateOf()).pregame.auto && (await savedOf()).home === 2, tag + 'Abbrechen changes nothing');
  await page.locator('.page-eisplan li.eis-slot', {hasText: 'Musterstadt'}).locator('.epl-start').click();
  await asked(page);
  await yes(page).click();
  check(await until(async () => !!(await stateOf()).pregame.auto), tag + 'taken over');
  check((await savedOf())?.home === 2, tag + 'the stored game stays offered until the game begins');
  await page.waitForSelector('.pg-begin');
  await begin(page);
  check(await until(async () => !(await stateOf()).pregame.active) && await dialogs(page) === 0, tag + 'Spiel beginnen asks nothing more');
  await p.ctx.close();
}

/** hockey-online not live: one dialog for both questions. */
async function hockeyOnline(browser, size) {
  const tag = `${size.w}x${size.h} hockey-online: `;
  await clean();
  const stored = await store(2);
  const p = await open(browser, size, 'game', {linked: true, live: false, reachable: true, published: true}), {page} = p;
  await page.waitForSelector('.pg-begin-warn');
  await begin(page);
  check(await asked(page), tag + 'one question');
  const q = await question(page);
  check(/2:1/.test(q) && /Punktrichter/.test(q) && await fits(page), tag + `for both (${q})`);
  await yes(page).click();
  check(await until(async () => !(await stateOf()).pregame.active) && await dialogs(page) === 0, tag + 'and the game begins');
  const sent = p.posts.filter(x => x.path === '/api/pregame/begin');
  check(sent.length === 1 && sent[0].body.override === true && sent[0].body.confirm === stored.confirm, tag + 'the one request names the stored game');
  await p.ctx.close();
}

let srv = null, port = 0, data = '', log = '';
async function serve() {
  srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests', 'start_adopt_437_serve.py'), String(port), data], {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  srv.stderr.on('data', d => { log = (log + d).slice(-4000); });
  const late = Date.now() + 120000;          // a loaded machine takes long to start Python: fail at once only when it died
  for (;;) { try { if ((await fetch(`${base}/api/session`)).status < 500) break; } catch { /* not yet */ } if (srv.exitCode !== null || Date.now() > late) throw new Error('server did not start\n' + log); await sleep(200); }
  jar = '';
  await api('/api/admin/unlock', {pin: '0000'});
}
async function end(signal) {
  const gone = new Promise(r => srv.once('exit', r)), late = setTimeout(() => srv.kill('SIGKILL'), 3000);
  srv.kill(signal); await gone; clearTimeout(late);
}
/** The power goes and comes back. */
async function restart() { await end('SIGKILL'); await serve(); }

const card = page => page.locator('.resume-card:not(.resume-running)');
const cardSays = (page, re, ms = 30000) => until(async () => await card(page).isVisible() && re.test(await card(page).innerText()), ms);
const toStart = async page => { await page.goto(`${base}/panel#start`); await page.reload(); await page.waitForSelector('.tile-main'); };
const toGame = async page => { await page.goto(`${base}/panel#game`); await page.reload(); await page.waitForSelector('.pg-begin'); };
const names = async (home, guest) => { await api('/api/team/home', {name: home}); await api('/api/team/guest', {name: guest}); };

/** "Spiel beginnen" on the panel: no question comes and the game begins (the stored game was asked about already). */
async function beginsUnasked(page) {
  const sent = page.waitForRequest(r => r.method() === 'POST' && new URL(r.url()).pathname === '/api/pregame/begin');
  await begin(page);
  const body = JSON.parse((await sent).postData() || '{}');
  return await until(async () => !(await stateOf()).pregame.active) && await dialogs(page) === 0 && body.confirm === undefined;
}

/** One interrupted game through a whole bad evening (the findings on #453): a mistaken game, a restart, a countdown by mistake. A stored game
 *  is asked about once: the answer "new game" for the mistaken game holds (game.given.json), also across a restart, and the game stays on the card. */
async function badEvening(browser, size) {
  const tag = `${size.w}x${size.h} interrupted game: `;
  await clean();
  await store(2);
  // a game begun by mistake with other teams, and aborted: the other device answered the one question for the interrupted game with "new game"
  await names('SC Beispiel', 'TSV Muster');
  const asks = [];
  await api('/api/pregame/begin', {}, {strict: true}).catch(e => asks.push(String(e.message)));
  check(asks.length === 1 && /409/.test(asks[0]) && /stored_game/.test(asks[0]) && /EV Nordstadt/.test(asks[0]), tag + 'the mistaken game is asked about the interrupted game');
  await play(1);
  check(await until(async () => (await savedOf())?.home === 1), tag + 'the mistaken game is saved');      // the interrupted one has moved aside (#536)
  await api('/api/game/abort', {});
  const kept = await savedOf();
  check(kept?.home === 2 && !kept.confirm, tag + `after the answer it is offered with nothing left to ask (${JSON.stringify(kept && {home: kept.home, confirm: kept.confirm})})`);
  const p = await open(browser, size), {page} = p;
  await page.waitForSelector('.tile-main');
  check(await cardSays(page, /EV Nordstadt[\s\S]*2:1[\s\S]*EC Südhafen/), tag + 'on the card after the mistaken game, under its own names');
  await toGame(page);
  check(await beginsUnasked(page), tag + 'the next "Spiel beginnen" asks nothing more: it was asked about once');
  await toStart(page);
  check(await cardSays(page, /EV Nordstadt[\s\S]*2:1[\s\S]*EC Südhafen/), tag + 'and it stays on the card');
  await shot(page, `kept-begin-${size.w}x${size.h}`);
  // the power fails: it is offered as before, and the answer holds
  await restart();
  await toStart(page);
  check(await cardSays(page, /2:1/), tag + 'on the card after a restart');
  await api('/api/reset', {});
  await toGame(page);
  check(await beginsUnasked(page), tag + '"Spiel beginnen" after the restart asks nothing: the answer holds across a restart');
  await toStart(page);
  check(await cardSays(page, /2:1/), tag + 'and it stays on the card');
  await api('/api/reset', {});
  await toGame(page);
  // a countdown by mistake, ended by a restart and by "Neues Spiel": an empty 0:0 never hides it
  for (const way of ['a restart', 'Neues Spiel']) {
    await api('/api/pregame', {mode: 'countdown', seconds: 600});
    await page.locator('.pg-cd-go').click();
    check(await until(async () => (await stateOf()).pregame.countdown.state === 'running') && await dialogs(page) === 0, tag + 'a countdown by mistake runs, asking nothing');
    await sleep(2500);                                          // the save with nothing but the countdown
    if (way === 'a restart') await restart(); else await api('/api/reset', {});
    await toStart(page);
    check(await cardSays(page, /2:1/), tag + `on the card after that countdown and ${way}`);
    if (way === 'a restart') await toGame(page);
  }
  await shot(page, `kept-card-${size.w}x${size.h}`);
  await names('SC Beispiel', 'TSV Muster');
  await card(page).locator('.btn-primary').click();
  check(await until(async () => await home() === 2), tag + 'and goes on');
  const s = await stateOf();
  check(s.home.name === 'EV Nordstadt' && s.guest.name === 'EC Südhafen', tag + `with its own teams (${s.home.name}, ${s.guest.name})`);
  check(await until(() => page.evaluate(() => document.body.innerText.toUpperCase().includes('NORDSTADT'))), tag + 'on the panel too');
  check(p.errors.length === 0, tag + `no page errors ${p.errors.join('|')}`);
  await p.ctx.close();
}

/** A game that began this moment has no save yet: a mode asks once, not once here and once from the server. */
async function oneQuestion(browser, size) {
  const tag = `${size.w}x${size.h} a game of this moment: `;
  await clean();
  const p = await open(browser, size, 'game'), {page} = p;
  await page.waitForSelector('.pg-begin');
  await begin(page);
  await until(async () => !(await stateOf()).pregame.active);
  await api('/api/score', {team: 'home', value: 1});
  await page.evaluate(() => { location.hash = '#start'; });
  await page.waitForSelector('.tile-main');
  await page.locator('.resume-running').waitFor();
  await page.locator('.tile-main').click();
  await asked(page); await yes(page).click();
  check(await until(async () => await home() === 0), tag + 'one answer is enough');
  await sleep(200);
  check(await dialogs(page) === 0 && p.posts.filter(x => x.path === '/api/preset').length === 1, tag + 'one question, one request');
  await p.ctx.close();
}

async function main() {
  port = await freePort();
  data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-stored442-'));
  base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    await serve();
    await api('/api/eisplan/config', {url: 'https://calendar.example.invalid/ical/synthetic-id/private-x/basic.ics'});
    const day = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
    let n = 0;
    for (let i = 0; i < 50 && n < 3; i++) { n = ((await api('/api/eisplan?date=' + day)).entries || []).length; if (n < 3) await sleep(200); }
    if (n < 3) throw new Error('the Eisplan entries did not arrive\n' + log);
    await api('/api/config', {language: 'de'});
    browser = await loadPlaywright().chromium.launch({headless: true});
    for (const size of SIZES) {
      await startStale(browser, size, '.tile-main', 'mode', async () => await home() === 0);
      await startStale(browser, size, '.tile-disco', 'Eisdisco', async () => (await stateOf()).disco?.active);
      await startKnown(browser, size);
      await pregame(browser, size);
      await missedGame(browser, size);
      await staleCard(browser, size);
      await eisplan(browser, size);
      await hockeyOnline(browser, size);
      await badEvening(browser, size);
      await oneQuestion(browser, size);
    }
  } finally {
    if (browser) await browser.close();
    if (srv && srv.exitCode === null && srv.signalCode === null) await end('SIGTERM');
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
