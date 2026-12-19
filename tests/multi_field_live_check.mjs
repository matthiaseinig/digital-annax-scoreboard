// Multi-field panel (issue #217) against the REAL server, not the panel's mock: the real app (create_app on a mock transport,
// no hardware) and the strict fake relay of tests/ho_relay_fakes.py, started by a small Python program held in this file.
//   node tests/multi_field_live_check.mjs [--shots DIR]
// Count 3, pair A, B and C through the panel's code entry (three real pairings on the fake relay), three rows, the chip "A B C" with
// a dot each, the game-event keys greyed (goal, penalty, Auszeit, penalty +/-) and refused by the server (409 multi_field), the
// clock started and stopped, the count buttons locked while the clock runs, "Feld trennen" B with its confirmation, and the fields
// the server reports. Screenshots of the game tab and the fields sheet at 1280x800 and 800x480 with --shots.
// Exit code 1 on a finding. Needs playwright (NODE_PATH); python with the app's dependencies: $PYTHON; browser: $CHROMIUM_PATH (optional).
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
const HINT = 'Bei mehreren Feldern am Spielbericht erfassen';
const SIZES = [[1280, 800], [800, 480]];

// the real app and the fake relay in one process; the three codes go to codes.json (a link exists on the relay for each)
const HARNESS = `
import json, os, pathlib, sys
root, port, data = sys.argv[1], int(sys.argv[2]), pathlib.Path(sys.argv[3])
sys.path[:0] = [root, os.path.join(root, "tests")]
import uvicorn
from ho_relay_fakes import FakeRelay
from sound_fakes import make_service
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
fake = FakeRelay()
(data / "codes.json").write_text(json.dumps([fake.create_link()[1] for _ in range(3)]))
fast = {"sample_s": 0.05, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ack_timeout_s": 2.0}
app = create_app(Engine(MockTransport(), Scoreboard()), data / "captures", data_dir=data / "data", sound=make_service(data / "snd"),
                 ho_relay_kw={"base": fake.base, "ws_base": fake.ws_base, **fast})
try:
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
finally:
    fake.close()
`;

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
async function waitFor(fn, what, ms = 30000) {
  const end = Date.now() + ms;
  for (;;) {
    try { const v = await fn(); if (v) return v; } catch { /* not yet */ }
    if (Date.now() > end) throw new Error(`timeout: ${what}`);
    await new Promise(r => setTimeout(r, 200));
  }
}

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-mflive-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-c', HARNESS, ROOT, String(port), data], {cwd: ROOT, stdio: ['ignore', 'ignore', 'pipe']});
  let srvErr = '';
  srv.stderr.on('data', d => { srvErr += d; });
  let browser;
  const findings = [];
  const bad = m => findings.push(m);
  const base = `http://127.0.0.1:${port}`;
  const get = async p => (await fetch(base + p)).json();
  const post = async (p, body) => { const r = await fetch(base + p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body ?? {})}); return {status: r.status, body: await r.json().catch(() => null)}; };
  try {
    await waitFor(async () => (await fetch(`${base}/api/session`)).ok, 'server up');
    await waitFor(() => fs.existsSync(path.join(data, 'codes.json')), 'codes');
    const codes = JSON.parse(fs.readFileSync(path.join(data, 'codes.json'), 'utf8'));
    browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH || undefined});
    const pages = [];
    const newPage = async (w, h) => {
      const ctx = await browser.newContext({viewport: {width: w, height: h}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      page.on('pageerror', e => bad(`${w}x${h}: page error ${e}`));
      pages.push(ctx);
      return page;
    };
    const shot = async (page, tag, name) => {
      if (!SHOTS) return;
      fs.mkdirSync(SHOTS, {recursive: true});
      await page.evaluate(() => { const t = document.getElementById('toast'); if (t) t.hidden = true; });
      await page.screenshot({path: path.join(SHOTS, `live-${tag}-${name}.png`)});
    };
    const toastText = async page => { await page.waitForSelector('#toast:not([hidden])', {timeout: 3000}); return page.locator('#toast').innerText(); };
    // one locked key tapped as a finger does (aria-disabled: no wait for "enabled"): the hint must come from THIS tap (the toast
    // of an earlier tap is hidden first), be on screen (inside the viewport, not transparent) and open no dialog or sheet
    const hintOnTap = async (page, sel, what) => {
      await page.evaluate(() => { const t = document.getElementById('toast'); if (t) t.hidden = true; });
      await page.locator(sel).first().click({force: true});
      if ((await toastText(page)) !== HINT) { bad(`${what}: wrong hint`); return; }
      const seen = await page.evaluate(() => {
        const t = document.getElementById('toast'), r = t.getBoundingClientRect(), cs = getComputedStyle(t);
        return {inView: r.width > 0 && r.height > 0 && r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth,
          shown: cs.visibility !== 'hidden' && cs.display !== 'none' && Number(cs.opacity) > 0.5, hint: t.classList.contains('mf-hint'),
          dialog: !!document.querySelector('#dialog-root .dialog, .scrim')};
      });
      if (!seen.inView || !seen.shown || !seen.hint) bad(`${what}: the hint is not visible on screen ${JSON.stringify(seen)}`);
      if (seen.dialog) bad(`${what}: a locked key opened a dialog`);
    };

    // ---- 1280x800: the whole flow ----
    const page = await newPage(...SIZES[0]);
    await post('/api/reset');
    await page.goto(`${base}/panel#game`);
    await page.waitForSelector('.page-pregame:not([hidden]) .ho-btn', {timeout: 20000});
    await page.click('.page-pregame .ho-btn');
    await page.waitForSelector('.ho-sheet .ho-fields', {timeout: 5000});
    const count = n => page.locator('.hof-count', {hasText: new RegExp(`^${n}$`)});
    await count(3).click();
    await page.waitForSelector('.hof-row[data-field="C"]', {timeout: 10000});
    const fc = await get('/api/ho/fields');
    if (fc.count !== 3 || fc.fields.length !== 3) bad(`server after count 3: ${JSON.stringify(fc)}`);

    // a game with a penalty first (the gate is off while fewer than two fields are paired), then the three pairings from the chip's sheet
    await page.click('.ho-foot .btn');
    await post('/api/pregame/begin', {override: true});
    await page.waitForSelector('.g-home .g-score-plus', {timeout: 15000});
    const pen = await post('/api/penalty/add', {team: 'home', minutes: 2, number: 7});
    if (pen.status !== 200) bad(`penalty before pairing: ${pen.status} ${JSON.stringify(pen.body)}`);
    await page.locator('.horelay-status').click();
    await page.waitForSelector('.ho-sheet .ho-fields', {timeout: 5000});
    for (const [i, f] of ['A', 'B', 'C'].entries()) {
      await page.click(`.hof-row[data-field="${f}"] .hof-act`);
      await page.waitForSelector('.hof-form .cb-box', {timeout: 3000});
      await page.evaluate(code => {            // a paste into the first box fills all 8 (code-boxes.js, #381)
        const dt = new DataTransfer(); dt.setData('text', code);
        document.querySelector('.hof-form .cb-box').dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
      }, codes[i].slice(0, 4) + '-' + codes[i].slice(4));
      await page.click('.hof-form button.btn-blue');
      await page.waitForSelector(`.hof-row[data-field="${f}"] .hof-act:has-text("Feld trennen")`, {timeout: 15000});
    }
    await waitFor(async () => (await get('/api/ho/fields')).fields.every(f => f.paired && f.state === 'online'), 'three fields online');
    await page.waitForFunction(() => [...document.querySelectorAll('.hof-row')].every(r => /verbunden seit \d\d:\d\d/.test(r.innerText)), null, {timeout: 15000});
    if ((await page.locator('.hof-row').count()) !== 3) bad('not three rows');
    const st = await get('/api/state');
    if (!st.multi_field?.on || st.multi_field.count !== 3) bad(`state.multi_field ${JSON.stringify(st.multi_field)}`);
    for (const f of (await get('/api/ho/fields')).fields) if (JSON.stringify(f).includes('token')) bad('a token in the fields answer');
    await shot(page, `${SIZES[0].join('x')}`, 'fields-sheet');

    // the game tab: the chip "A B C" with a dot each, the game-event keys greyed
    await page.click('.ho-foot .btn');
    await page.waitForSelector('.g-home .g-score-plus', {timeout: 15000});
    await page.waitForFunction(() => document.querySelector('.g-home .g-score-plus')?.classList.contains('mf-locked'), null, {timeout: 8000});
    await page.waitForFunction(() => document.querySelectorAll('.horelay-f .ho-dot.ok').length === 3, null, {timeout: 15000});
    const chip = await page.evaluate(() => ({text: document.querySelector('.horelay-status').innerText.replace(/\s+/g, ' ').trim(),
      dots: [...document.querySelectorAll('.horelay-f .ho-dot')].map(d => d.className.replace('ho-dot ', ''))}));
    if (chip.text !== 'A B C' || chip.dots.join() !== 'ok,ok,ok') bad(`chip "${chip.text}" dots ${chip.dots}`);
    // every game-event key of the game screen, both teams: greyed, and a tap shows the hint (staging test 2026-12-08)
    const KEYS = [['.g-score-plus', 'goal +'], ['.g-score-btn:not(.g-score-plus)', 'goal -'], ['.g-penalty', 'Strafe'],
      ['.g-gk', 'Torhüter'], ['.g-timeout', 'Auszeit'], ['.g-pen', 'penalty row']];
    for (const side of ['home', 'guest']) {
      for (const [k, what] of KEYS) {
        const sel = `.g-${side} ${k}`;
        if (!(await page.locator(sel).count())) { bad(`${sel} missing`); continue; }
        const el = page.locator(sel).first();
        if (!(await el.getAttribute('class')).includes('mf-locked') || (await el.getAttribute('aria-disabled')) !== 'true') bad(`${sel} not greyed`);
        await hintOnTap(page, sel, `${side} ${what}`);
      }
    }
    const tapped = await get('/api/state');
    if (tapped.home.score !== 0 || tapped.guest.score !== 0) bad('a locked goal key changed the score');
    const pens = t => tapped[t].penalties.filter(x => x.length > 0).map(x => [x.number, x.length]);   // the slots that hold a penalty
    if (JSON.stringify([pens('home'), pens('guest')]) !== '[[[7,120]],[]]') bad(`a locked key changed the penalties: ${JSON.stringify([pens('home'), pens('guest')])}`);
    // the server refuses the game events itself, with the German text
    const goal = await post('/api/score', {team: 'home', delta: 1});
    const detail = goal.body?.detail;
    if (goal.status !== 409 || detail?.code !== 'multi_field' || detail?.message !== HINT) bad(`server goal: ${goal.status} ${JSON.stringify(goal.body)}`);
    await page.locator('.startstop:visible').first().scrollIntoViewIfNeeded();
    await page.getByRole('button', {name: 'Alle Strafen'}).click();
    await page.waitForSelector('.p-adj', {timeout: 5000});
    if (!(await page.locator('.p-adj').first().getAttribute('class')).includes('mf-locked')) bad('penalty +/- not greyed');
    const remaining = async () => (await get('/api/state')).home.penalties[0]?.remaining;
    const before = await remaining();
    await page.locator('.p-adj').first().dispatchEvent('pointerdown', {button: 0});
    if ((await toastText(page)) !== HINT) bad('penalty +/-: wrong hint');
    await page.waitForTimeout(300);
    if ((await remaining()) !== before) bad('a locked penalty +/- key changed the penalty');
    await page.getByRole('button', {name: 'Zurück'}).click();
    await page.waitForSelector('.g-home .g-score-plus', {timeout: 5000});

    // the clock: start and stop stay on the Pi; the count is locked while it runs
    // START right after a locked key: the hint toast must neither cover the key nor swallow the tap
    await page.locator('.g-home .g-score-plus').click({force: true});
    await page.waitForSelector('#toast:not([hidden])', {timeout: 2000});
    const covered = await page.evaluate(() => { const a = document.getElementById('toast').getBoundingClientRect(), b = document.querySelector('.startstop').getBoundingClientRect();
      return !(a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom) || getComputedStyle(document.getElementById('toast')).pointerEvents !== 'none'; });
    if (covered) bad('1280x800: the hint toast covers START or takes pointer events');
    await page.locator('.startstop:visible').first().click();
    await waitFor(async () => (await get('/api/state')).clock.running, 'clock running');
    await page.waitForTimeout(1200);
    await shot(page, `${SIZES[0].join('x')}`, 'game-tab');
    await page.locator('.horelay-status').click();
    await page.waitForSelector('.ho-sheet .ho-fields', {timeout: 5000});
    await page.waitForFunction(() => document.querySelector('.hof-count')?.disabled === true && document.querySelectorAll('.hof-row').length === 3, null, {timeout: 8000});
    for (const n of [1, 2, 3]) if (!(await count(n).isDisabled())) bad(`count ${n} enabled while the clock runs`);
    if (!(await count(3).getAttribute('class')).includes('selected')) bad('count 3 not selected in the sheet opened from the chip');
    const locked = await post('/api/ho/fields/count', {count: 2});
    if (locked.status !== 409 || locked.body?.detail?.code !== 'clock_running') bad(`server count while running: ${locked.status} ${JSON.stringify(locked.body)}`);
    await shot(page, `${SIZES[0].join('x')}`, 'fields-sheet-clock-running');
    await page.click('.ho-foot .btn');
    await page.waitForSelector('.ho-sheet', {state: 'detached', timeout: 5000});
    await page.locator('.startstop:visible').first().click();
    await waitFor(async () => !(await get('/api/state')).clock.running, 'clock stopped');

    // "Feld trennen" B: the question first, then the real unpair
    await page.locator('.horelay-status').click();
    await page.waitForSelector('.ho-sheet .ho-fields', {timeout: 5000});
    await page.waitForFunction(() => document.querySelector('.hof-count')?.disabled === false, null, {timeout: 8000});
    await page.click('.hof-row[data-field="B"] .hof-act');
    await page.waitForSelector('#dialog-root .dialog-small', {timeout: 3000});
    if (!/Feld B/.test(await page.locator('#dialog-root .dialog-small').innerText())) bad('the unpair question does not name field B');
    await page.locator('#dialog-root .dialog-small .btn', {hasText: 'Abbrechen'}).click();
    if (!(await get('/api/ho/fields')).fields.find(f => f.field === 'B').paired) bad('B unpaired without the confirmation');
    await page.click('.hof-row[data-field="B"] .hof-act');
    await page.waitForSelector('#dialog-root .dialog-small', {timeout: 3000});
    await page.locator('#dialog-root .dialog-small .btn-blue').click();
    await page.waitForSelector('.hof-row[data-field="B"] .hof-act:has-text("Code eingeben")', {timeout: 15000});
    const after = (await get('/api/ho/fields')).fields;
    if (after.find(f => f.field === 'B').paired || !after.find(f => f.field === 'A').paired || !after.find(f => f.field === 'C').paired) bad(`fields after unpair B: ${JSON.stringify(after.map(f => [f.field, f.paired]))}`);
    // a field that is not set up: the count down to 1 unpairs C and A stays
    const off = await post('/api/ho/fields/D/pair', {code: codes[0]});
    if (off.status !== 404) bad(`field D: ${off.status}`);
    const own = (await get('/api/state')).multi_field;
    if (!own.on) bad('A and C paired: the gate must stay on');

    // ---- 800x480: the same state (A, C paired, B not), two pictures ----
    const small = await newPage(...SIZES[1]);
    await small.goto(`${base}/panel#game`);
    await small.waitForSelector('.g-home .g-score-plus', {timeout: 20000});
    await small.waitForFunction(() => document.querySelectorAll('.horelay-f').length === 3, null, {timeout: 15000});
    await small.locator('.g-home .g-score-plus').click({force: true});
    await small.waitForSelector('#toast:not([hidden])', {timeout: 2000});
    const cover = await small.evaluate(() => { const a = document.getElementById('toast').getBoundingClientRect(), b = document.querySelector('.startstop').getBoundingClientRect();
      return !(a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom); });
    if (cover) bad('800x480: the hint toast covers START');
    await shot(small, `${SIZES[1].join('x')}`, 'game-tab');
    await small.locator('.horelay-status').click();
    await small.waitForSelector('.ho-sheet .ho-fields', {timeout: 5000});
    await small.waitForSelector('.hof-row[data-field="C"]', {timeout: 8000});
    await small.locator('.ho-sheet .ho-fields').scrollIntoViewIfNeeded();
    await small.waitForTimeout(400);
    await shot(small, `${SIZES[1].join('x')}`, 'fields-sheet');
    for (const ctx of pages) await ctx.close();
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
  console.log('multi field live: ok (1280x800, 800x480)');
}
main().catch(e => { console.error(e); process.exit(1); });
