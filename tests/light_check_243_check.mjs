// Licht-Check (issue #243), in a real headless browser against `serve --mock` (the Daslight simulator, tests/light_check_243_serve.py)
// at 1280x800 and 390x844:
//   1  Eisdisco start: the checklist opens; the wrong show (rink loaded) warns with both names; the right one (eisdisco) ticks
//   2  "Licht testen" presses a sim button and releases it after about 2 s; "Licht geht" ticks the step; "Starten" starts
//   3  game begin of a senior mode with the light automation OFF (a new game switches it off): the checklist opens; a switch to the eisdisco show during it warns live; "Starten"
//      begins the game and switches the automation on; "Ohne Licht starten" begins it with the automation off; a youth mode shows no check
//   2b Freier Lauf to Eisdisco and the Eisplan adopt are checked first; 5 a double tap opens one check; 7 buttons visible, no "null", one label
//   4  dismissing the dialog starts nothing; the Licht page's "Licht-Check" opens the list without start buttons
//   5  a show without a name is "nicht pruefbar", never a failure
//   6  without a Daslight PC: no checklist, the Eisdisco and the game start at once
//   node tests/light_check_243_check.mjs [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH); $PYTHON is the server's python.
// Headless only; every process it starts is stopped at the end.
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
const SHOTS = args.includes('--shots') ? args[args.indexOf('--shots') + 1] : null;
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const until = async (cond, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await sleep(60); } return false; };
const servers = [];

async function startServer(noLights) {
  const port = await freePort(), ctl = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-lcheck243-'));
  const srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests/light_check_243_serve.py'), String(ctl), ...(noLights ? ['--no-lights'] : []),
    '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap'), '--pin', '0000'],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  servers.push({srv, data});
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 150; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await sleep(200); }
  const sim = async q => (await fetch(`http://127.0.0.1:${ctl}/${q || 'state'}`)).json();
  return {base, sim};
}
const json = (base, p, body, method) => body !== undefined && !method ? postTo(base, p, body).then(r => r.body)
  : fetch(base + p, body === undefined ? {} : {method, headers: {'content-type': 'application/json'}, body: JSON.stringify(body)}).then(r => r.json());
const online = base => until(async () => (await json(base, '/api/light/status')).connection === 'online');
const step = (page, key) => page.locator(`.lcheck-step[data-step="${key}"]`);
const stateOf = async (page, key) => (await step(page, key).getAttribute('data-state'));

async function newPage(browser, base, size) {
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#start`);
  await page.waitForSelector('#tabbar');
  return {ctx, page};
}
const noOverflow = async (page, label) => {
  check(await page.evaluate(() => {
    const d = document.querySelector('.dialog-lcheck'); if (!d) return false;
    const r = d.getBoundingClientRect();
    return r.left >= -1 && r.right <= innerWidth + 1 && r.top >= -1 && r.bottom <= innerHeight + 1 && d.scrollWidth <= d.clientWidth + 1 && d.scrollHeight <= d.clientHeight + 1;
  }), label + ': the dialog fits the screen');
  // the action buttons are visible without scrolling, and the label of "Licht testen" is one text with its icon
  check(await page.evaluate(() => [...document.querySelectorAll('.dialog-lcheck .dialog-actions .btn')].every(b => {
    const r = b.getBoundingClientRect(); const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return r.top >= 0 && r.bottom <= innerHeight && (b === top || b.contains(top));
  })), label + ': the action buttons are visible without scrolling');
  check(await page.evaluate(() => { const b = document.querySelector('.lcheck-test'); return !b || (b.querySelectorAll('.icon').length === 1 && b.querySelectorAll('.lcheck-test-label').length === 1 && /^Licht (testen|ist an)/.test(b.innerText.trim()) && b.innerText.trim().split('Licht').length === 2); }), label + ': "Licht testen" shows its icon and one label');
  check(await page.evaluate(() => !/\bnull\b|undefined/.test(document.querySelector('.dialog-lcheck').innerText)), label + ': no "null" in the dialog');
};
async function admin2(base, body) {     // an admin PUT on the light config
  const c = await loadPlaywright().request.newContext();
  await c.post(base + '/api/admin/unlock', {data: {pin: '0000'}});
  const r = await c.put(base + '/api/light/config', {data: body});
  await c.dispose();
  return r.ok();
}
async function run(browser, size, L, N) {
  const tag = `${size.w}x${size.h}`;
  const {base, sim} = L;
  // a mapped Eisdisco role (admin): the Eisdisco's roles are the ones with a picked button
  const admin = await browser.newContext();
  await admin.request.post(base + '/api/admin/unlock', {data: {pin: '0000'}});
  await sim('show?name=eisdisco');
  await until(async () => (await json(base, '/api/light/status')).project === 'Eisdisco');
  const btn = (await json(base, '/api/light/status')).buttons[0];
  const put = await admin.request.put(base + '/api/light/config', {data: {mapping: {light_center: {uuid: btn.uuid, label: btn.label}}, expected_show: {disco: 'eisdisco.DVC*'}}});
  check(put.ok(), tag + ': admin sets the mapping and the expected show');
  await admin.close();

  // 1 + 2: Eisdisco, wrong show first
  await sim('show?name=rink');
  await until(async () => (await json(base, '/api/light/status')).project === '20261010_erste_neu');
  let {ctx, page} = await newPage(browser, base, size);
  await page.click('.tile-disco');
  await page.waitForSelector('.dialog-lcheck');
  check(await until(async () => (await stateOf(page, 'pc')) === 'ok'), tag + ': Eisdisco start opens the checklist, Daslight connected');
  check(await until(async () => (await stateOf(page, 'show')) === 'bad'), tag + ': the wrong show (rink) warns');
  const wrong = await step(page, 'show').innerText();
  check(wrong.includes('20261010_erste_neu') && wrong.includes('eisdisco.DVC*'), tag + ': the warning names the loaded and the expected show');
  await noOverflow(page, tag + ' eisdisco');
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `disco-wrong-${tag}.png`)});
  await sim('show?name=eisdisco');
  check(await until(async () => (await stateOf(page, 'show')) === 'ok'), tag + ': the right show (eisdisco) ticks, live');
  check((await stateOf(page, 'test')) === 'bad' && await page.locator('.lcheck-ok').isDisabled(), tag + ': the test step is open, "Licht geht" waits for a test');
  const before = (await sim()).updates.length;
  await page.click('.lcheck-test');
  check(await until(async () => (await sim()).on.includes(btn.label)), tag + ': "Licht testen" presses the sim button');
  check(await until(async () => !(await sim()).on.includes(btn.label), 5000), tag + ': and releases it after about 2 s');
  check((await sim()).updates.length >= before + 2, tag + ': on and off both reached Daslight');
  await page.click('.lcheck-ok');
  check((await stateOf(page, 'test')) === 'ok', tag + ': "Licht geht" ticks the step');
  await page.click('.lcheck-start');
  check(await until(async () => (await json(base, '/api/state')).disco?.active === true), tag + ': "Starten" starts the Eisdisco');
  await json(base, '/api/disco', {active: false});
  await ctx.close();

  // 5: no show name is not a failure
  await sim('project?name=');
  ({ctx, page} = await newPage(browser, base, size));
  await page.click('.tile-disco');
  await page.waitForSelector('.dialog-lcheck');
  check(await until(async () => (await stateOf(page, 'show')) === 'unknown'), tag + ': a show without a name is "nicht pruefbar", not a failure');
  check(!(await step(page, 'show').innerText()).includes('falsche'), tag + ': no wrong-show text without a name');
  // 4: dismissing starts nothing
  await page.click('.dialog-lcheck .dialog-x');
  await sleep(300);
  check((await json(base, '/api/state')).disco?.active !== true && await page.locator('.dialog-lcheck').count() === 0, tag + ': dismissing the checklist starts nothing');
  await ctx.close();

  // 2: Freier Lauf to Eisdisco is checked too
  await json(base, '/api/disco', {active: true, kind: 'free'});
  ({ctx, page} = await newPage(browser, base, size));
  await sleep(500);
  await page.click('.tile-disco');
  await page.waitForSelector('.dialog-lcheck');
  check(true, tag + ': Freier Lauf to Eisdisco opens the checklist');
  await noOverflow(page, tag + ' disco from free');
  await page.click('.dialog-lcheck .dialog-x');
  await sleep(300);
  check((await json(base, '/api/state')).disco?.kind === 'free', tag + ': dismissing it keeps Freier Lauf');
  await json(base, '/api/disco', {active: false});
  await ctx.close();

  // 2: the Eisplan adopt starts the Eisdisco server-side: the check comes first, the adopt call only after "Starten"
  await json(base, '/api/preset', {key: 'DEB_SENIOR'});
  ({ctx, page} = await newPage(browser, base, size));
  const berlin = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
  const iso = ms => new Date(ms).toISOString();
  await page.route(/\/api\/eisplan\?date=/, r => r.fulfill({json: {date: berlin, configured: true, covered: true, stale: false, entries: [
    {title: 'Eisdisco', start: iso(Date.now() - 300000), end: iso(Date.now() + 3600000), all_day: false, type: 'public', mode_kind: 'disco', mode: null, highlight: true, age_class: null,
      home: null, away: null, home_text: null, away_text: null, teams: [], faceoff: null}]}}));
  let adopts = 0;
  await page.route('**/api/eisplan/adopt', async r => { adopts++; await r.fulfill({json: await (await fetch(base + '/api/state')).json()}); });
  await page.evaluate(() => { location.hash = '#eisplan'; });
  await page.waitForSelector('.page-eisplan .epl-start');
  await page.click('.page-eisplan .epl-start');
  await page.waitForSelector('.dialog');
  if (!(await page.locator('.dialog-lcheck').count())) await page.click('.dialog .dialog-actions .btn:last-child');     // the confirmation of the changes
  await page.waitForSelector('.dialog-lcheck');
  check(adopts === 0, tag + ': the Eisplan start shows the checklist before the adopt call');
  await noOverflow(page, tag + ' eisplan');
  await page.click('.lcheck-start');
  check(await until(async () => adopts === 1), tag + ': and adopts only after "Starten"');
  await ctx.close();

  // 3: game begin with the light automation on
  await sim('show?name=rink');
  await until(async () => (await json(base, '/api/light/status')).project === '20261010_erste_neu');
  await json(base, '/api/preset', {key: 'BEV_BAYERNLIGA'});
  check((await json(base, '/api/light/config')).auto === false, tag + ': the new game has the light automation off');
  ({ctx, page} = await newPage(browser, base, size));
  await page.evaluate(() => { location.hash = '#game'; });
  await page.waitForSelector('.pg-begin', {state: 'visible'});
  await until(async () => (await json(base, '/api/state')).lights?.game_light === true);
  await page.evaluate(() => { const b = document.querySelector('.pg-begin'); b.click(); b.click(); });     // a double tap on a phone
  await page.waitForSelector('.dialog-lcheck');
  check(await page.locator('.dialog-lcheck').count() === 1, tag + ': a double tap opens one checklist');
  check(await until(async () => (await stateOf(page, 'show')) === 'ok'), tag + ': game begin opens the checklist, the game show ticks');
  check((await json(base, '/api/state')).pregame?.active === true, tag + ': the game has not begun while the checklist is open');
  await sim('show?name=eisdisco');
  check(await until(async () => (await stateOf(page, 'show')) === 'bad'), tag + ': switching the sim to eisdisco during the start warns');
  check((await step(page, 'show').innerText()).includes('20261010_erste_neu'), tag + ': the warning names the expected game show');
  await sim('show?name=rink');
  await until(async () => (await stateOf(page, 'show')) === 'ok');
  check((await stateOf(page, 'buttons')) === 'bad' && (await step(page, 'buttons').innerText()).includes('Strafbank'), tag + ': missing buttons are listed with the hint');
  await noOverflow(page, tag + ' game');
  if (SHOTS) await page.screenshot({path: path.join(SHOTS, `game-${tag}.png`)});
  await page.click('.lcheck-test');
  check(await until(async () => (await sim()).on.length > 0), tag + ': the game test presses a mapped sim button');
  await until(async () => (await sim()).on.length === 0, 5000);
  await page.click('.lcheck-start');
  check(await until(async () => (await json(base, '/api/state')).pregame?.active === false), tag + ': "Starten" begins the game');
  check(await until(async () => (await json(base, '/api/light/config')).auto === true), tag + ': and switches the light automation on for it');
  await sleep(900);
  check(await page.locator('.dialog-lcheck').count() === 0, tag + ': the checklist does not come back after the game began');
  await ctx.close();
  // "Ohne Licht starten": a new game (automation off again), the same check, the automation stays off
  await json(base, '/api/preset', {key: 'DEB_SENIOR'});
  ({ctx, page} = await newPage(browser, base, size));
  await page.evaluate(() => { location.hash = '#game'; });
  await page.waitForSelector('.pg-begin', {state: 'visible'});
  await until(async () => (await json(base, '/api/state')).lights?.game_light === true && (await json(base, '/api/state')).pregame?.active === true);
  await page.click('.pg-begin');
  await page.waitForSelector('.dialog-lcheck');
  await page.click('.lcheck-nolight');
  check(await until(async () => (await json(base, '/api/state')).pregame?.active === false), tag + ': "Ohne Licht starten" begins the game');
  check((await json(base, '/api/light/config')).auto === false, tag + ': with the light automation left off');
  await ctx.close();
  // a game without light begins at once, and the automation stays exactly as it was: off stays off, on stays on
  const bare = async (preset, auto, label) => {
    await json(base, '/api/preset', {key: preset});
    await json(base, '/api/light/config', {auto}, 'PUT');
    const {ctx: c2, page: p2} = await newPage(browser, base, size);
    await p2.evaluate(() => { location.hash = '#game'; });
    await p2.waitForSelector('.pg-begin', {state: 'visible'});
    await until(async () => { const st = (await json(base, '/api/state')); return st.lights?.game_light === false && st.pregame?.active === true && st.lights?.auto === auto; });
    await p2.click('.pg-begin');
    check(await until(async () => (await json(base, '/api/state')).pregame?.active === false), tag + `: ${label} begins at once`);
    await sleep(500);
    check(await p2.locator('.dialog-lcheck').count() === 0, tag + `: ${label} shows no check`);
    check((await json(base, '/api/light/config')).auto === auto, tag + `: ${label} leaves the automation ${auto ? 'on' : 'off'}`);
    await c2.close();
  };
  await bare('DEB_U15', false, 'a youth game (automation off)');
  await bare('DEB_U15', true, 'a youth game (automation on)');
  await admin2(base, {presets: {DEB_SENIOR: false}});
  await bare('DEB_SENIOR', false, 'a senior game the admin switched off (automation off)');
  await bare('DEB_SENIOR', true, 'a senior game the admin switched off (automation on)');
  await admin2(base, {presets: {DEB_SENIOR: true}});

  // 4: the Licht page entry
  ({ctx, page} = await newPage(browser, base, size));
  await page.evaluate(() => { location.hash = '#light'; });
  await page.waitForSelector('.light-check-btn');
  await page.click('.light-check-btn');
  await page.waitForSelector('.dialog-lcheck');
  check(await page.locator('.lcheck-start').count() === 0 && await page.locator('.lcheck-modes').count() === 1, tag + ': the Licht page check has no start buttons and a mode switch');
  await noOverflow(page, tag + ' licht page');
  await ctx.close();

  // 6: no Daslight PC configured
  const n = N;
  ({ctx, page} = await newPage(browser, n.base, size));
  await page.click('.tile-disco');
  check(await until(async () => (await json(n.base, '/api/state')).disco?.active === true), tag + ': without lights the Eisdisco starts at once');
  check(await page.locator('.dialog-lcheck').count() === 0, tag + ': and no checklist shows');
  await json(n.base, '/api/disco', {active: false});
  await json(n.base, '/api/preset', {key: 'BEV_BAYERNLIGA'});
  await sleep(800);     // the panel leaves the Eisdisco page when the state arrives
  await page.evaluate(() => { location.hash = '#game'; });
  await page.waitForSelector('.pg-begin', {state: 'visible'});
  await page.click('.pg-begin');
  check(await until(async () => (await json(n.base, '/api/state')).pregame?.active === false), tag + ': without lights the game begins at once');
  check(await page.locator('.dialog-lcheck').count() === 0, tag + ': and no checklist shows');
  await ctx.close();
}

const {chromium} = loadPlaywright();
let browser;
try {
  const L = await startServer(false), N = await startServer(true);
  if (!await online(L.base)) throw new Error('Daslight simulator not online');
  browser = await chromium.launch({headless: true});
  for (const size of [{w: 1280, h: 800}, {w: 390, h: 844}]) {
    await json(L.base, '/api/disco', {active: false}); await json(N.base, '/api/disco', {active: false});
    await run(browser, size, L, N);
  }
} catch (e) {
  failures.push(String(e && e.stack || e));
  console.error(e);
} finally {
  if (browser) await browser.close();
  for (const {srv, data} of servers) { srv.kill('SIGTERM'); await sleep(200); try { fs.rmSync(data, {recursive: true, force: true}); } catch { /* gone */ } }
}
if (failures.length) { console.error(`\n${failures.length} failure(s)`); process.exit(1); }
console.log('\nall checks passed');
