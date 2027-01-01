// Rendered check of #382 (web/panel/ho.js, ho-offer.js callsSection): the games a scorekeeper has open in HockeyOnline
// ("calls", state.ho_offer.calls) are the first thing in the HockeyOnline sheet, as large tap targets; a tap posts the offer
// (POST /api/ho/offer/pick); the free text "Spiel verbinden" (code, link or game id) is behind the fold "Weitere Optionen",
// closed until it is tapped; with no call the section is not there. At 800x480, 390x844 and 1280x800.
// The state frames of the mock server's WebSocket are rewritten (the mock has no enrolled device); the offer routes are stubbed.
// No network: the server is `python -m stadionuhr serve --mock` on a private port.
//
//   node tests/ho_calls_382_check.mjs
// Exit code 1 on a finding. Needs playwright (NODE_PATH) and its chromium. The python of the server: $PYTHON, else "python".
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {postTo} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const MIN = 55;
const SIZES = [[800, 480], [390, 844], [1280, 800]];
const U = n => `${n}f8fad5b-d9cb-469f-a165-70867728950e`;
const call = (n, home, guest, time, extra = {}) => ({uuid: U(n), home, guest, time, league: '', venue: '', field: null, seen_at: 1, ...extra});
const BASE = {enrolled: true, phase: 'idle', decision: null, offer: null, candidates: [], refused: null, linked: null, field: null, venue: '', multi: false, calls: []};
const SCENES = {
  none: {...BASE},
  two: {...BASE, calls: [call(1, 'EV Nordstadt', 'EC Südhafen', '10:30'), call(2, 'EV Andere', 'ESV Türkheim Eisbären Nachwuchs Spielgemeinschaft', '12:15')]},
  multi: {...BASE, multi: true, free: ['A', 'B'], calls: [call(3, 'Celtics', 'Wölfe', '10:00', {field: 'B'}), call(4, 'Adler', 'Falken', '10:15')]},
};

function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright')]) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});
async function waitPort(port) {
  for (let i = 0; i < 150; i++) {
    try { const r = await fetch(`http://127.0.0.1:${port}/api/session`); if (r.ok) return; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not start');
}

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-ho382-ui-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, STADIONUHR_HO_BASE: 'http://127.0.0.1:9'}, stdio: ['ignore', 'ignore', 'pipe']});
  drainPipes(srv);
  let browser;
  const findings = [];
  const base = `http://127.0.0.1:${port}`;
  try {
    await waitPort(port);
    await postTo(base, '/api/reset');
    browser = await chromium.launch();
    for (const [w, hgt] of SIZES) {
      const tag = `${w}x${hgt}`;
      const ctx = await browser.newContext({viewport: {width: w, height: hgt}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      const errors = [], posts = [];
      page.on('pageerror', e => errors.push(String(e)));
      let current = SCENES.none, latest = null, toPage = null;
      const frame = s => JSON.stringify({type: 'state', state: {...s, ho_offer: current}});
      await page.routeWebSocket(/\/ws$/, ws => {
        const server = ws.connectToServer();
        toPage = ws;
        server.onMessage(msg => {
          try {
            const m = JSON.parse(String(msg));
            if (m.type === 'state' && m.state) { latest = m.state; ws.send(frame(m.state)); return; }
          } catch { /* not JSON */ }
          ws.send(msg);
        });
        ws.onMessage(msg => server.send(msg));
      });
      await page.route('**/api/ho/offer/**', r => {
        posts.push(`${r.request().method()} ${new URL(r.request().url()).pathname} ${r.request().postData() || ''}`.trim());
        return r.fulfill({json: current});
      });
      await page.route('**/api/ho/games**', r => r.fulfill({json: {venue: 'Halle', leagues: [], games: [], stale: false}}));
      await page.goto(base + '/panel#game');
      await page.waitForSelector('.page-pregame:not([hidden])', {timeout: 15000});
      const show = async name => {
        current = SCENES[name];
        for (let i = 0; i < 50 && !latest; i++) await page.waitForTimeout(100);
        toPage.send(frame(latest));
        await page.waitForTimeout(250);
      };
      const openSheet = async () => {
        await page.click('.page-pregame .ho-btn');
        await page.waitForSelector('.ho-sheet .ho-more', {timeout: 3000});
      };
      const closeSheet = async () => {
        await page.evaluate(() => document.querySelectorAll('.ho-sheet .ho-foot .btn').forEach(b => b.click()));
        await page.waitForTimeout(150);
      };
      // no call: no section, the fold is closed
      await show('none');
      await openSheet();
      let r = await page.evaluate(() => ({calls: !!document.querySelector('.ho-sheet .ho-calls:not([hidden])'), open: document.querySelector('.ho-sheet .ho-more').open}));
      if (r.calls) findings.push(`${tag}: the calls section shows with no call`);
      if (r.open) findings.push(`${tag}: "Weitere Optionen" is open by default`);
      await closeSheet();
      // two calls: the section is the first of the sheet, the buttons are large, the code field is behind the fold
      await show('two');
      await openSheet();
      r = await page.evaluate(() => {
        const sheet = document.querySelector('.ho-sheet .dialog-body, .ho-sheet');
        const sec = document.querySelector('.ho-sheet .ho-calls');
        const vis = e => !!e && !e.closest('[hidden]') && e.getBoundingClientRect().height > 0;
        const btns = [...document.querySelectorAll('.ho-sheet .ho-call-pick')].map(b => { const q = b.getBoundingClientRect(); return {w: q.width, h: q.height, text: b.innerText.replace(/\s+/g, ' '), right: q.right}; });
        const code = document.querySelector('.ho-sheet .ho-more .ho-code');
        const more = document.querySelector('.ho-sheet .ho-more');
        const first = [...sec.parentElement.children].find(e => vis(e));
        return {shown: vis(sec), first: first === sec, btns, codeExists: !!code, more: more.querySelector('summary').innerText,
          moreOpen: more.open, sheetRight: document.querySelector('.ho-sheet').getBoundingClientRect().right, summaryH: more.querySelector('summary').getBoundingClientRect().height};
      });
      if (!r.shown) findings.push(`${tag}: the calls section is not shown`);
      if (!r.first) findings.push(`${tag}: the calls section is not the first of the sheet`);
      if (r.btns.length !== 2) findings.push(`${tag}: ${r.btns.length} call buttons (want 2)`);
      for (const b of r.btns) {
        if (b.w < MIN || b.h < MIN) findings.push(`${tag}: a call button is ${Math.round(b.w)}x${Math.round(b.h)}`);
        if (b.right > r.sheetRight + 0.5) findings.push(`${tag}: a call button sticks out of the sheet`);
      }
      if (!r.btns[0]?.text.includes('HockeyOnline wartet: EV Nordstadt gegen EC Südhafen, 10:30')) findings.push(`${tag}: wrong text "${r.btns[0]?.text}"`);
      if (!r.codeExists) findings.push(`${tag}: the code field is gone (it must stay behind the fold)`);
      if (await page.isVisible('.ho-sheet .ho-more .ho-code') || r.moreOpen) findings.push(`${tag}: the code field shows without the fold open`);
      if (r.more !== 'Weitere Optionen') findings.push(`${tag}: the fold says "${r.more}"`);
      if (r.summaryH < MIN - 0.5) findings.push(`${tag}: the fold is ${Math.round(r.summaryH)} px high`);
      await page.click('.ho-sheet .ho-more summary');
      if (!await page.isVisible('.ho-sheet .ho-more .ho-code')) findings.push(`${tag}: the fold does not open the code field`);
      await page.click('.ho-sheet .ho-more summary');
      // a tap posts the pick (and closes the sheet)
      await page.click('.ho-sheet .ho-call-pick >> nth=1');
      await page.waitForTimeout(300);
      if (!posts.includes(`POST /api/ho/offer/pick {"uuid":"${U(2)}"}`)) findings.push(`${tag}: no pick posted (posts: ${posts.join(' | ')})`);
      if (await page.$('.ho-sheet')) findings.push(`${tag}: the sheet stays open after the tap`);
      // more fields: the call that names a field gets that field, the other one a button per free field
      await show('multi');
      await openSheet();
      const labels = await page.$$eval('.ho-sheet .ho-call-pick', bs => bs.map(b => b.getAttribute('aria-label')));
      if (labels.length !== 3) findings.push(`${tag}: multi: ${labels.length} buttons (want 3: ${labels.join(' | ')})`);
      await page.click('.ho-sheet .ho-call-pick >> nth=2');
      await page.waitForTimeout(300);
      if (!posts.includes(`POST /api/ho/offer/pick {"uuid":"${U(4)}","field":"B"}`)) findings.push(`${tag}: multi: no pick with a field (posts: ${posts.join(' | ')})`);
      for (const e of errors) findings.push(`${tag}: page error ${e}`);
      await ctx.close();
    }
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
    await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
    fs.rmSync(data, {recursive: true, force: true});
  }
  if (findings.length) {
    console.log(findings.join('\n'));
    process.exit(1);
  }
  console.log('ho calls 382 check: ok');
}
main().catch(e => { console.error(e); process.exit(1); });
