// "Spiel fortsetzen" after a restart of the clock in the middle of a game (staging test of #394, 2026-12-22): the Start page shows the card of
// the stored game whatever flag the tab holds. The flag "the pregame of a picked mode is open" (pregame-open.js) is set by every load of the
// panel (a mode tile, the cup page and a call of the console, the Eisplan) and was cleared only by the Start page, so it outlived the game
// and the restart, and the Start page showed "Spielvorbereitung" in place of the card.
//   node tests/resume_card_restart_check.mjs [--shots DIR]
// Real headless browser against `serve --mock` on a private port; the server is stopped and started again with the tab open (a software
// restart) and, for a reboot, the tab is loaded anew as well. No request reaches the network (the cup transport is offline).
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
const SHOTS = (i => (i < 0 ? null : args[i + 1]))(args.indexOf('--shots'));
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const until = async (fn, ms = 10000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await fn()) return true; await sleep(100); } return false; };
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

const SERVER = `
import sys
from stadionuhr import cup
from stadionuhr.ho.client import HoError
def offline(host):
    def get(url, headers, max_bytes):
        raise HoError('offline', 'no network in this check')
    return get
cup.HoHttp = offline
from stadionuhr.cli import main
main(['serve', '--mock', '--host', '127.0.0.1', '--http-port', sys.argv[1], '--data', sys.argv[2], '--captures', sys.argv[2] + '/cap'])
`;

const port = await freePort();
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-resume-e2e-'));
const base = `http://127.0.0.1:${port}`;
let srv = null;
const up = async () => {
  srv = spawn(process.env.PYTHON || 'python', ['-c', SERVER, String(port), data], {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'ignore']});
  check(await until(async () => { try { return (await fetch(`${base}/api/session`)).status < 500; } catch { return false; } }, 20000), 'the server is up');
};
const down = () => new Promise(r => {
  const one = srv, late = setTimeout(() => one.kill('SIGKILL'), 10000);
  one.once('exit', () => { clearTimeout(late); r(); });
  one.kill('SIGTERM');                                       // a software restart: the game is saved on the way down
});
const call = (page, p, body) => page.evaluate(([u, b]) => fetch(u, b === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)})
  .then(async r => ({status: r.status, json: await r.json().catch(() => null)})), [p, body]);
async function sure(page, p, body = {}) {
  const said = [];
  for (;;) {
    const r = await call(page, p, said.length ? {...body, confirm: said.join(',')} : body);
    if (r.status !== 409 || !r.json?.detail?.confirm || said.length > 3) return r;
    said.push(r.json.detail.confirm);
  }
}
const confirmIfAsked = async page => {
  if (await until(() => page.evaluate(() => !!document.querySelector('.dialog-small .btn-danger')), 1500)) await page.click('.dialog-small .dialog-actions .btn-danger');
};
const flag = page => page.evaluate(() => sessionStorage.getItem('stadionuhr.pregame.picked'));

// the ways a game gets on the board from the panel; each one leaves the tab's flag set, as the panel did on staging
const WAYS = {
  'a mode tile': async page => {
    await page.evaluate(() => { location.hash = '#start'; });
    await page.waitForSelector('.tile-grid-start .tile');
    await page.locator('.tile-grid-start .tile', {hasText: 'Celtics'}).first().click({position: {x: 30, y: 30}});
    await confirmIfAsked(page);
  },
  'the cup page (and a call: the same load)': async page => {
    await page.evaluate(() => { location.hash = '#cup/u13'; });
    await page.waitForSelector('.cup-row-main');
    await page.click('.cup-row-main');
    await confirmIfAsked(page);
  },
  'a flag the tab holds from anywhere (the Eisplan)': async page => {
    await sure(page, '/api/preset', {key: 'DEB_SENIOR'});
    await page.evaluate(() => sessionStorage.setItem('stadionuhr.pregame.picked', '1'));
  },
};

async function run(browser) {
  for (const [way, load] of Object.entries(WAYS)) {
    for (const how of ['restart, the tab on the Spiel page', 'restart, the tab on the Start page', 'reboot']) {
      const reboot = how === 'reboot', tag = `${way}, ${how}`;
      const ctx = await browser.newContext({viewport: {width: 1280, height: 800}});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      await ctx.route(u => new URL(u).pathname === '/api/cup/refresh', async r => {      // never the network: the plan the server has
        const v = await (await fetch(`${base}/api/cup`)).json();
        await r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(v)});
      });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      await page.goto(`${base}/panel#start`);
      await page.waitForSelector('.page-start');
      await call(page, '/api/admin/unlock', {pin: '0000'});
      await sure(page, '/api/reset');
      await load(page);
      check(await until(async () => (await flag(page)) === '1', 4000), `${tag}: the load leaves the tab's flag set (as on staging)`);
      // the game: begun, a goal, the clock ran; the tab shows the Spiel page all the time
      await page.evaluate(() => { location.hash = '#game'; });
      for (const [p, b] of [['/api/pregame/begin', {}], ['/api/score', {team: 'home', delta: 1}], ['/api/clock/start', {}]]) await sure(page, p, b);
      await sleep(1200);
      await call(page, '/api/clock/stop', {});
      if (way.startsWith('a flag')) await page.evaluate(() => sessionStorage.setItem('stadionuhr.pregame.picked', '1'));      // whatever the tab holds
      if (how.includes('Start page')) { await page.evaluate(() => { location.hash = '#start'; }); await page.waitForSelector('.page-start'); }
      await down();
      await up();
      if (reboot) await page.reload();
      await page.evaluate(() => { location.hash = '#start'; });
      await page.waitForSelector('.page-start');
      const offered = () => page.evaluate(() => [...document.querySelectorAll('.resume-card:not([hidden])')]
        .some(c => c.querySelector('.resume-discard') && /1:0/.test(c.textContent)));
      // the board's state has arrived (the fresh pregame after the restart) and the card is there, and still there a while later
      await until(() => page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => !!s?.pregame?.active)), 8000);
      await sleep(1500);
      const card = await until(offered, 8000) && (await sleep(800), await offered());
      const m = await page.evaluate(() => ({cards: [...document.querySelectorAll('.resume-card:not([hidden]) .resume-info strong')].map(e => e.textContent)}));
      check(card, `${tag}: the Start page offers "Spiel fortsetzen" for the stored game (${JSON.stringify(m)})`);
      if (SHOTS && how.includes('Spiel page')) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `resume-after-restart-${Object.keys(WAYS).indexOf(way)}.png`)}); }
      if (card) {
        await page.locator('.resume-card:not([hidden]):has(.resume-discard) .resume-actions .btn-primary').click();      // the key of the stored game's card, not "Zum Spiel" of the bar above it
        const s = await until(async () => { const r = await call(page, '/api/state'); return r.json?.home?.score === 1 && !r.json?.pregame?.active; }, 6000);
        check(s, `${tag}: "Fortsetzen" brings the game back with its score`);
      }
      check(errors.length === 0, `${tag}: no page errors (${errors.join('; ')})`);
      await ctx.close();
    }
  }
}

let browser;
try {
  await up();
  browser = await loadPlaywright().chromium.launch({headless: true});
  await run(browser);
} finally {
  if (browser) await browser.close();
  if (srv) await down();
  fs.rmSync(data, {recursive: true, force: true});
}
console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
process.exit(failures.length ? 1 : 0);
