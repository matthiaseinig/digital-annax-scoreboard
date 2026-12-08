// The Licht page's rink view (issue #245), in a real browser against `serve --mock` (the Daslight simulator) on a private port, at 1280x800 and 390x844:
//   1  "Heim greift an" while idle and in training (the board still holds the last game's teams); the team's name in a game; "Heim" for a
//      one- or two-letter short without a name; the goals are grey without a game and the team colours with one, each the colour of its legend dot
//   2  a tap on Tor Links presses the simulator's button and the lamp glows; a second tap switches it off
//      and taps made while a press is pending are queued: the last tap wins (two quick taps end off, three end on)
//   3  Mitte and Strafbank have no button in the simulator's show: both lamps are drawn dimmed and a tap shows the hint
//   3b no tap target overlaps another (getBoundingClientRect), also at 390x844 and 360x640
//   4  the hall light has no Shelly in the mock: the switch is disabled and the hint says where to set it up (Admin > Licht > Shelly)
//
//   node tests/rink245_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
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
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const until = async (cond, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await cond()) return true; await new Promise(r => setTimeout(r, 60)); } return false; };

async function run(browser, base, size) {
  const tag = `${size.w}x${size.h}: `;
  const post = (url, body) => fetch(base + url, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body || {})});
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `${name}-${size.w}x${size.h}.png`)}); } };
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const arrow = () => page.evaluate(() => document.querySelector('.rink .rk-arrow text')?.textContent || '');
  const goalFills = () => page.evaluate(() => [...document.querySelectorAll('.rink .rk-goal')].map(g => getComputedStyle(g).fill));
  const dots = () => page.evaluate(() => [...document.querySelectorAll('.rink-legend-dot')].map(d => getComputedStyle(d).backgroundColor));
  try {
    await post('/api/preset', {key: 'DEB_SENIOR'});   // a fresh game: nothing on the clock, no score
    await post('/api/disco', {active: false});
    await post('/api/team/home', {name: 'ESV Testhausen', short: 'ESVT', color: '#1d5bd6'});
    await post('/api/team/guest', {name: 'Gaeste', short: 'GAE', color: '#c4241c'});
    await page.goto(`${base}/panel#start`);
    await page.waitForSelector('#tabbar');
    await page.evaluate(() => { location.hash = '#light'; });
    await page.waitForSelector('.light-rink .rink');

    // 1a. idle: no game on the board, the teams of the last game are not shown
    check(await until(async () => (await arrow()) === 'Heim greift an'), tag + `idle: "Heim greift an" (got "${await arrow()}")`);
    let fills = await goalFills();
    check(fills.length === 2 && fills[0] === fills[1] && (await page.evaluate(() => document.querySelectorAll('.rk-goal.is-neutral').length)) === 2, tag + `idle: both goals neutral (${fills})`);
    const d0 = await dots();
    check(d0.every(c => c === d0[0]), tag + 'idle: both legend dots neutral too');
    await shot(page, 'rink-idle');

    // 1b. training
    await post('/api/disco', {active: true, kind: 'training'});
    check(await until(async () => (await page.evaluate(() => document.querySelectorAll('.rk-goal.is-neutral').length)) === 2), tag + 'training: goals neutral');
    check((await arrow()) === 'Heim greift an', tag + `training: "Heim greift an" (got "${await arrow()}")`);
    await shot(page, 'rink-training');
    await post('/api/disco', {active: false});

    // 1c. a game: the name, and each goal in the colour of its legend dot
    await post('/api/clock/start');
    check(await until(async () => (await arrow()) === 'ESVT greift an'), tag + `game: the team name (got "${await arrow()}")`);
    fills = await goalFills();
    const d = await dots();
    check(fills.length === 2 && fills[0] !== fills[1], tag + `game: the two goals differ (${fills})`);
    // the legend lists the left end first; the goal on the left is the first rect in the picture
    check(fills[0] === d[0] && fills[1] === d[1], tag + `game: each goal has the colour of its legend dot (goals ${fills}, dots ${d})`);
    await shot(page, 'rink-game');
    await post('/api/team/home', {short: 'Bw'});
    check(await until(async () => (await arrow()) === 'ESV Testhau… greift an'), tag + `game: a two-letter short falls back to the name (got "${await arrow()}")`);
    await post('/api/team/home', {name: '', short: ''});
    check(await until(async () => (await arrow()) === 'Heim greift an'), tag + `game: no name, no short: "Heim" (got "${await arrow()}")`);
    await post('/api/clock/stop');

    // 2. Tor Links: a tap presses the simulator's button, the lamp glows, a second tap switches it off
    const lit = () => page.evaluate(() => document.querySelector('.rink .rk-lamp[data-lamp="left"]').classList.contains('is-on'));
    const simOn = async () => (await (await fetch(base + '/api/light/status')).json()).buttons.find(b => b.label === 'Tor Links').on;
    check(!(await lit()) && !(await simOn()), tag + 'Tor Links starts off');
    const tapBox = await page.evaluate(() => { const r = document.querySelector('.rink-tap[data-lamp="left"]').getBoundingClientRect(); return [r.width, r.height]; });
    check(tapBox[0] >= 48 && tapBox[1] >= 48, tag + `tap target ${Math.round(tapBox[0])}x${Math.round(tapBox[1])} px`);
    await page.click('.rink-tap[data-lamp="left"]');
    const settled = () => until(() => page.evaluate(() => !document.querySelector('.rink-tap[data-lamp="left"]').matches('[aria-busy="true"]')));
    check(await until(() => lit()) && await settled(), tag + 'tap: the lamp glows, pending cleared');
    check(await simOn(), tag + 'tap: the simulator button is on');
    check((await page.getAttribute('.rink-tap[data-lamp="left"]', 'aria-pressed')) === 'true', tag + 'aria-pressed is true');
    await shot(page, 'rink-left-on');
    await page.click('.rink-tap[data-lamp="left"]');
    check(await until(async () => !(await lit()) && !(await simOn())) && await settled(), tag + 'second tap: the lamp and the simulator button are off');
    // taps during a pending press are queued, the last one wins: two quick taps end off, three end on
    const quick = n => page.evaluate(k => { const b = document.querySelector('.rink-tap[data-lamp="left"]'); for (let i = 0; i < k; i++) b.click(); }, n);
    await quick(2);
    check(await settled() && await until(async () => !(await simOn())) && !(await lit()), tag + 'two quick taps: the last wins, the lamp ends off');
    await quick(3);
    check(await settled() && await until(async () => await simOn()) && await until(() => lit()), tag + 'three quick taps: the lamp ends on');
    await quick(1);
    check(await settled() && await until(async () => !(await simOn())) && await until(async () => !(await lit())), tag + 'a tap after the queue: off again');

    // 3. unmapped lamps: drawn dimmed, a tap shows the hint
    for (const [key, label] of [['bench', 'Strafbank Heim'], ['center', 'Mitte']]) {
      const dim = await page.evaluate(k => { const l = document.querySelector(`.rink .rk-lamp[data-lamp="${k}"]`); return getComputedStyle(l).display !== 'none' && l.classList.contains('is-unmapped') && +getComputedStyle(l).opacity < 1; }, key);
      check(dim, tag + `${key}: drawn dimmed without a mapped button`);
      await page.click(`.rink-tap[data-lamp="${key}"]`);
      check(await until(() => page.evaluate(l => document.body.innerText.includes('In Daslight auf der TOUCH-Seite eine Schaltfläche „' + l + '“ anlegen'), label)), tag + `${key}: the hint names „${label}“`);
      if (key === 'bench') await shot(page, 'rink-bench-hint');
      await page.waitForTimeout(300);
    }

    // 3b. no tap target overlaps another
    const boxes = await page.evaluate(() => [...document.querySelectorAll('.rink-tap')].map(e => { const r = e.getBoundingClientRect(); return {k: e.dataset.lamp, l: r.left, t: r.top, r: r.right, b: r.bottom}; }));
    const hits = [];
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], c = boxes[j];
      if (a.l < c.r - 0.5 && c.l < a.r - 0.5 && a.t < c.b - 0.5 && c.t < a.b - 0.5) hits.push(a.k + '/' + c.k);
    }
    check(boxes.length === 4 && !hits.length, tag + `no tap targets overlap (${hits.join(', ') || 'none'})`);

    // 4. no Shelly in the mock: the hall light switch is disabled and says where to set it up
    const hall = await page.evaluate(() => ({btn: document.querySelector('.light-hallcard .hall-btn')?.disabled, text: document.querySelector('.light-hallcard .hall-btn')?.innerText,
      hint: document.querySelector('.light-hall-hint') && !document.querySelector('.light-hall-hint').hidden ? document.querySelector('.light-hall-hint').innerText : ''}));
    check(hall.btn === true && /nicht eingerichtet/.test(hall.text || ''), tag + `hall switch disabled: "${hall.text}"`);
    check(/Admin > Licht > Shelly/.test(hall.hint), tag + `hall hint: "${hall.hint.replace(/\n/g, ' ')}"`);
    await shot(page, 'rink-hall-hint');
    await page.evaluate(() => window.scrollTo(0, 0));
  } finally {
    await post('/api/disco', {active: false}).catch(() => {});
    await ctx.close();
  }
}

// 3c. every dome lies inside its own tap target, the targets are 48 px at least, do not overlap and are 8 px apart (#267)
async function geometry(browser, base, size) {
  const tag = `${size.w}x${size.h}: `;
  const ctx = await browser.newContext({viewport: {width: size.w, height: size.h}, hasTouch: true});
  const page = await ctx.newPage();
  try {
    await page.goto(`${base}/panel#light`);
    await page.waitForSelector('.light-rink .rink');
    await page.waitForTimeout(800);
    const r = await page.evaluate(() => {
      const box = e => { const b = e.getBoundingClientRect(); return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height}; };
      const taps = [...document.querySelectorAll('.rink-tap')].map(e => ({k: e.dataset.lamp, ...box(e), dome: box(document.querySelector(`.rk-lamp[data-lamp="${e.dataset.lamp}"] .rk-lamp-dome`))}));
      const inside = taps.filter(a => a.dome.l < a.l - 0.5 || a.dome.r > a.r + 0.5 || a.dome.t < a.t - 0.5 || a.dome.b > a.b + 0.5).map(a => a.k);
      const small = taps.filter(a => a.w < 47.5 || a.h < 47.5).map(a => a.k);
      let gap = 1e9;
      for (let i = 0; i < taps.length; i++) for (let j = i + 1; j < taps.length; j++) {
        const a = taps[i], c = taps[j];
        gap = Math.min(gap, Math.max(c.l - a.r, a.l - c.r, c.t - a.b, a.t - c.b));
      }
      return {inside, small, gap, n: taps.length};
    });
    check(r.n === 4 && !r.inside.length, tag + `every lamp dome lies inside its tap target (outside: ${r.inside.join(', ') || 'none'})`);
    check(!r.small.length, tag + `tap targets are 48 px at least (${r.small.join(', ') || 'none'} smaller)`);
    check(r.gap >= 8, tag + `tap targets are at least 8 px apart (${Math.round(r.gap * 10) / 10} px)`);
  } finally { await ctx.close(); }
}

async function main() {
  const {chromium} = loadPlaywright();
  let srv = null, base = opt('--url'), data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-rink245-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
    base = `http://127.0.0.1:${port}`;
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  }
  const browser = await chromium.launch({headless: true});
  try {
    for (const size of [{w: 1280, h: 800}, {w: 390, h: 844}, {w: 360, h: 640}]) await run(browser, base, size);
    for (const size of [{w: 320, h: 640}, {w: 360, h: 740}, {w: 390, h: 844}, {w: 500, h: 900}, {w: 700, h: 900}]) await geometry(browser, base, size);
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
