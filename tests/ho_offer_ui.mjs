// Rendered check of the offer card on the pregame hub (issue #196, web/panel/ho-offer.js) at 1280x800 (the 10.1" panel) and
// 800x480 (the fallback size): offered, waiting, linked, propose, choose (with long names and many candidates) and refused.
// The card is painted from state.ho_offer; the real mock server never offers (no device is enrolled), so the state frames of
// its WebSocket are rewritten here and the offer routes are stubbed. At every state: the card is whole inside the window's
// width, nothing in it is cut off sideways, every control is at least 55 x 55 px with at least 8 px between controls, the
// card covers none of the setup row, "Spiel beginnen" and the middle column, and "Spiel beginnen" stays in the window.
// A hidden state (idle, not enrolled, a viewer) leaves no card. The buttons call the right routes. Every trigger (Eisplan adopt,
// mode tile) reaches the Pi in every phase, also while an offer is open, waiting or linked, and two at once both go.
// Starts `python -m stadionuhr serve --mock` on a private port; it never talks to hockey-online.
//
//   node tests/ho_offer_ui.mjs [--shots DIR]
// Exit code 1 on a finding. Needs playwright (NODE_PATH) and its chromium. The python of the server: $PYTHON, else "python".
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
const MIN = 55, MIN_GAP = 8;
const SIZES = [[1280, 800], [800, 480]];
const U = n => `${n}f8fad5b-d9cb-469f-a165-70867728950e`;
const game = (n, home, guest, extra = {}) => ({uuid: U(n), home, guest, time: '19:30', league: 'Bayernliga', venue: 'Eisstadion Türkheim', strong: true, swapped: false, in_window: true, live: false, closed: false, ...extra});
const BASE = {enrolled: true, phase: 'idle', decision: null, offer: null, candidates: [], refused: null, linked: null};
const LONG = 'ESV Türkheim Eisbären Nachwuchs Spielgemeinschaft';
const SCENES = {
  hidden: {...BASE},
  offered: {...BASE, phase: 'offered', offer: {...game(0, 'EV Nordstadt', 'EC Südhafen'), via: 'auto', accepted: false, expires_at: '2026-12-05T21:30:00.000Z'}},
  'offered-long': {...BASE, phase: 'offered', offer: {...game(0, LONG, 'EC Südhafen Altherren Spielgemeinschaft'), via: 'auto', accepted: false, expires_at: '2026-12-05T21:30:00.000Z'}},
  waiting: {...BASE, phase: 'waiting', offer: {...game(0, 'EV Nordstadt', 'EC Südhafen'), via: 'auto', accepted: true, expires_at: '2026-12-05T21:30:00.000Z'}},
  linked: {...BASE, phase: 'linked', linked: {home: 'EV Nordstadt', guest: 'EC Südhafen', time: '19:30', league: 'Bayernliga'}},
  propose: {...BASE, phase: 'propose', decision: 'propose', candidates: [game(1, 'EV Nordstadt', 'EHC Fremd', {strong: false})]},
  choose: {...BASE, phase: 'choose', decision: 'choose', candidates: [game(1, 'EV Nordstadt', 'EC Südhafen'), game(2, 'EV Nordstadt U13', 'EC Südhafen U13', {time: '17:00', league: 'U13'}),
    game(3, LONG, 'EC Südhafen Altherren', {live: true})]},
  'choose-many': {...BASE, phase: 'choose', decision: 'choose', candidates: Array.from({length: 8}, (_, i) => game(i + 1, 'EV Nordstadt ' + i, 'EC Südhafen ' + i, {time: `1${i}:30`}))},
  refused: {...BASE, phase: 'refused', refused: {code: 'declined', home: 'EV Nordstadt', guest: 'EC Südhafen', time: '19:30'}},
  'refused-window': {...BASE, phase: 'refused', refused: {code: 'not_in_window', home: LONG, guest: 'EC Südhafen', time: '19:30'}},
};
const WORDS = {
  offered: ['Angeboten: EV Nordstadt gegen EC Südhafen, 19:30', 'Anderes Spiel', 'Nicht anbieten'],
  waiting: ['Punktrichter hat angenommen'],
  linked: ['Verbunden mit dem Punktrichter: EV Nordstadt gegen EC Südhafen, 19:30'],
  propose: ['Gefunden: EV Nordstadt gegen EHC Fremd, 19:30', 'Anbieten', 'Nicht anbieten'],
  choose: ['Welches Spiel anbieten?', '17:00  EV Nordstadt U13 - EC Südhafen U13', 'Nicht anbieten'],
  refused: ['Der Punktrichter hat abgelehnt', 'Mit Code verbinden bleibt möglich', 'Mit Code verbinden'],
  'refused-window': ['Erst 90 Minuten vor Spielbeginn möglich'],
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

const MEASURE = ({min, gap, hiddenExpected}) => {
  const card = document.querySelector('.page-pregame .ho-offer');
  const bad = [];
  if (!card) return {bad: ['card not mounted']};
  const R = e => e.getBoundingClientRect();
  const shown = e => { const r = R(e); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && !e.closest('[hidden]'); };
  const desc = e => e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).trim().split(/\s+/).join('.') : '');
  if (hiddenExpected) { if (shown(card)) bad.push('card shown while there is nothing to say'); return {bad, text: '', mid: Math.round(R(document.querySelector('.page-pregame .pg-mid')).height), begin: Math.round(R(document.querySelector('.page-pregame .pg-begin')).top)}; }
  if (!shown(card)) return {bad: ['card not shown']};
  const c = R(card);
  if (c.left < -0.5 || c.right > innerWidth + 0.5 || c.bottom > innerHeight + 0.5) bad.push(`card outside the window (${Math.round(c.left)}..${Math.round(c.right)}, bottom ${Math.round(c.bottom)} of ${innerWidth}x${innerHeight})`);
  if (card.scrollWidth > card.clientWidth + 1) bad.push(`card content cut sideways (${card.scrollWidth} in ${card.clientWidth})`);
  for (const e of card.querySelectorAll('*')) {
    if (!shown(e) || e.children.length) continue;
    const r = R(e);
    if (r.right > c.right + 0.5 || r.left < c.left - 0.5) bad.push(`${desc(e)} sticks out of the card`);
    if (e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX !== 'visible') bad.push(`${desc(e)} text cut (${e.scrollWidth} in ${e.clientWidth})`);
  }
  const list = card.querySelector('.ho-offer-list');
  const ctl = [...card.querySelectorAll('button')].filter(shown).filter(e => {
    if (!list || !list.contains(e)) return true;
    const r = R(e), l = R(list);
    return r.top >= l.top - 0.5 && r.bottom <= l.bottom + 0.5;           // a candidate scrolled out of the list is not tapped now
  });
  for (const e of ctl) {
    const r = R(e);
    if (r.width < min - 0.5 || r.height < min - 0.5) bad.push(`${desc(e)} is ${Math.round(r.width)}x${Math.round(r.height)} (needs ${min})`);
  }
  for (let i = 0; i < ctl.length; i++) for (let j = i + 1; j < ctl.length; j++) {
    const a = R(ctl[i]), b = R(ctl[j]);
    const dx = Math.max(0, Math.max(a.left, b.left) - Math.min(a.right, b.right));
    const dy = Math.max(0, Math.max(a.top, b.top) - Math.min(a.bottom, b.bottom));
    if (dx === 0 && dy === 0) bad.push(`${desc(ctl[i])} overlaps ${desc(ctl[j])}`);
    else if (Math.max(dx, dy) < gap - 0.5) bad.push(`${desc(ctl[i])} and ${desc(ctl[j])} only ${Math.max(dx, dy).toFixed(1)} px apart`);
  }
  const begin = document.querySelector('.page-pregame .pg-begin');
  const hit = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  for (const sel of ['.page-pregame .pg-setup', '.page-pregame .pg-begin-box', '.page-pregame .pg-mid', '.page-pregame .pg-light']) {
    const o = document.querySelector(sel);
    if (o && shown(o) && hit(c, R(o))) bad.push(`card covers ${sel}`);
  }
  const col = card.closest('.pg-col');
  if (col && (c.right > R(col).right + 0.5 || c.top < R(col).top - 0.5 || c.bottom > innerHeight + 0.5)) bad.push('card does not fit its column or the window');
  if (begin) { const b = R(begin); if (b.bottom > innerHeight + 0.5 || b.height < min) bad.push(`"Spiel beginnen" is cut (${Math.round(b.top)}..${Math.round(b.bottom)} of ${innerHeight})`); }
  return {bad, text: card.innerText, controls: ctl.map(desc), mid: Math.round(R(document.querySelector('.page-pregame .pg-mid')).height), begin: Math.round(R(begin).top)};
};

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-hooffer-ui-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, STADIONUHR_HO_BASE: 'http://127.0.0.1:9'}, stdio: ['ignore', 'ignore', 'pipe']});
  let srvErr = '';
  srv.stderr.on('data', d => { srvErr += d; });
  let browser;
  const findings = [];
  const base = `http://127.0.0.1:${port}`;
  try {
    await waitPort(port);
    browser = await chromium.launch();
    for (const [w, hgt] of SIZES) {
      const ctx = await browser.newContext({viewport: {width: w, height: hgt}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      const errors = [], calls = [];
      let baseline = null;
      page.on('pageerror', e => errors.push(String(e)));
      let current = SCENES.hidden, latest = null, toPage = null;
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
        calls.push(`${r.request().method()} ${new URL(r.request().url()).pathname} ${r.request().postData() || ''}`.trim());
        return r.fulfill({json: current});
      });
      await fetch(`${base}/api/reset`, {method: 'POST'});                 // a fresh game: the pregame hub shows
      await page.goto(base + '/panel#game');
      await page.waitForSelector('.page-pregame:not([hidden])', {timeout: 15000});
      const show = async name => {
        current = SCENES[name];
        for (let i = 0; i < 50 && !latest; i++) await page.waitForTimeout(100);
        toPage.send(frame(latest));
        await page.waitForTimeout(300);
      };
      const check = async name => {
        const hiddenExpected = name === 'hidden';
        const r = await page.evaluate(MEASURE, {min: MIN, gap: MIN_GAP, hiddenExpected});
        for (const b of r.bad) findings.push(`${w}x${hgt} ${name}: ${b}`);
        if (hiddenExpected) baseline = r;
        else if (r.mid !== baseline.mid || r.begin !== baseline.begin) findings.push(`${w}x${hgt} ${name}: the centre column moved (middle ${baseline.mid} -> ${r.mid}, Spiel beginnen ${baseline.begin} -> ${r.begin})`);
        const flat = (r.text || '').replace(/\s+/g, ' ');
        for (const word of /-long|-many/.test(name) ? [] : WORDS[name] || []) {
          if (hgt < 600 && /Mit Code verbinden bleibt|Der Punktrichter nimmt|Dieses Spiel anbieten/.test(word)) continue;     // the small line is dropped on the small screen
          if (!flat.includes(word.replace(/\s+/g, ' '))) findings.push(`${w}x${hgt} ${name}: missing "${word}"`);
        }
        if (/undefined|null|\[object/.test(r.text || '')) findings.push(`${w}x${hgt} ${name}: stray text in the card`);
        if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `${w}x${hgt}-${name}.png`)}); }
        return r;
      };
      for (const name of Object.keys(SCENES)) { await show(name); await check(name); }
      // the buttons call the routes
      await show('offered');
      await page.click('.ho-offer-dismiss');
      await page.waitForTimeout(150);
      await page.click('.ho-offer-another').catch(() => {});
      await show('choose');
      await page.click('.ho-offer-cand >> nth=1');
      await show('propose');
      await page.click('.ho-offer-pick');
      await show('refused');
      await page.click('.ho-offer-code');
      await page.waitForSelector('.ho-sheet', {timeout: 3000}).catch(() => findings.push(`${w}x${hgt}: "Mit Code verbinden" opens no sheet`));
      // every trigger reaches the Pi in every phase (the Pi decides whether the game changed), and a trigger that comes
      // while one is on its way goes next instead of being dropped (#200 review)
      const trigger = (...args) => page.evaluate(async a => {
        const m = await import(new URL('ho-offer.js', document.querySelector('script[type=module][src]').src).href);
        await Promise.all(a.map(([tr, ref]) => m.offerCheck(tr, ref)));
      }, args);
      for (const name of ['offered', 'waiting', 'linked']) {
        await show(name);
        const n = calls.length;
        await trigger(['eisplan', 1767000000000]);
        if (!calls.slice(n).includes('POST /api/ho/offer/check {"trigger":"eisplan","reference_ms":1767000000000}')) findings.push(`${w}x${hgt} ${name}: an Eisplan adopt did not reach the Pi`);
        const m = calls.length;
        await trigger(['mode']);
        if (!calls.slice(m).includes('POST /api/ho/offer/check {"trigger":"mode"}')) findings.push(`${w}x${hgt} ${name}: a mode tile did not reach the Pi`);
      }
      await show('linked');
      const k = calls.length;
      await trigger(['mode'], ['eisplan', 1767000000001]);
      const both = calls.slice(k).filter(c => c.startsWith('POST /api/ho/offer/check'));
      if (both.length !== 2 || !both[1].includes('"eisplan"')) findings.push(`${w}x${hgt}: two triggers at once did not both reach the Pi (${both.join(' | ')})`);
      const want = ['POST /api/ho/offer/dismiss {}', 'POST /api/ho/offer/another {}', `POST /api/ho/offer/pick {"uuid":"${U(2)}"}`, `POST /api/ho/offer/pick {"uuid":"${U(1)}"}`];
      for (const x of want) if (!calls.includes(x)) findings.push(`${w}x${hgt}: no call "${x}" (calls: ${calls.join(' | ')})`);
      for (const e of errors) findings.push(`${w}x${hgt}: page error ${e}`);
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
    if (srvErr && process.env.DEBUG) console.error(srvErr.slice(-2000));
    process.exit(1);
  }
  console.log(`ho offer card: ok (${SIZES.map(s => s.join('x')).join(', ')})`);
}
main().catch(e => { console.error(e); process.exit(1); });
