// Multi-field panel UI (issue #217), web/panel/{fields-math,ho-fields-card,multifield,horelay}.js and mock.js.
//   node tests/multi_field_217_check.mjs [--shots DIR]
// Part 1 (pure, no browser): the scorekeeper's code (8 Crockford characters, "-" and spaces ignored, O is 0, I and L are 1) and
// the field rows of GET /api/ho/fields (pairing, connection, mode, "Feld frei", open entries).
// Part 2 (real browser against `serve --mock` on a private port, the panel's ?mock=1 routes for /api/ho/fields) at 1280x800 and
// 800x480: "Anzahl Felder" (disabled while the clock runs), the rows, the code entry and its normalised POST, "Feld trennen" with
// its confirmation, the game-event keys greyed with "Bei mehreren Feldern am Spielbericht erfassen" (and no POST /api/score), and
// no overflow or too small / overlapping controls. Exit code 1 on a finding. Needs playwright (NODE_PATH); python: $PYTHON, browser: $CHROMIUM_PATH (optional).
import assert from 'node:assert/strict';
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
const {codeChars, codeComplete, fieldRow, multiOn, normaliseCode, sinceLabel, visibleFields} = await import(path.join(ROOT, 'stadionuhr/web/panel/fields-math.js'));

// ---- part 1: pure ----
assert.equal(normaliseCode('abcd-efgh'), 'ABCDEFGH');
assert.equal(normaliseCode(' 7kq2 9xhm '), '7KQ29XHM');
assert.equal(normaliseCode('7K-Q2 9X-HM'), '7KQ29XHM');
assert.equal(normaliseCode('O0oO'), '0000', 'O is 0');
assert.equal(normaliseCode('iIlL'), '1111', 'I and L are 1');
assert.equal(normaliseCode(null), '');
assert.equal(normaliseCode('1A2B-3C4D'), '1A2B3C4D');
assert.ok(codeComplete(normaliseCode('7kq2-9xhm')));
// any Unicode dash, the soft hyphen and zero-width characters count like "-" (issue #381)
for (const d of ['\u2010', '\u2011', '\u2012', '\u2013', '\u2014', '\u2015', '\u2212', '\ufe58', '\ufe63', '\uff0d', '\u2043', '\u00ad']) {
  assert.equal(normaliseCode(`7KQ2${d}M9XD`), '7KQ2M9XD', `U+${d.codePointAt(0).toString(16)}`);
}
assert.equal(normaliseCode('7KQ2\u200b-\u200dM9XD\ufeff'), '7KQ2M9XD', 'zero-width characters');
assert.deepEqual(codeChars('7kq2\u2013m9xd!'), [...'7KQ2M9XD'], 'a symbol is dropped, the rest kept');
assert.deepEqual(codeChars('oilu'), [...'011'], 'U is not in the alphabet');
assert.ok(codeComplete(normaliseCode('OILO-OILO')), 'a code typed with O, I and L is complete after the mapping');
assert.ok(!codeComplete('7KQ29XH'), '7 characters');
assert.ok(!codeComplete('7KQ29XHMA'), '9 characters');
assert.ok(!codeComplete('7KQ29XHU'), 'U is not in the alphabet');
assert.ok(!codeComplete('7KQ29XH!'), 'a symbol is not');

const unp = fieldRow({field: 'B', paired: false, state: 'unpaired'});
assert.deepEqual([unp.paired, unp.tone, unp.modeKey, unp.open, unp.since], [false, 'off', '', 0, '']);
const on = fieldRow({field: 'A', paired: true, state: 'online', since: '2026-12-07T09:05:00', peer_mode: 'pregame', open_entries: 3, free: false});
assert.deepEqual([on.paired, on.tone, on.connKey, on.modeKey, on.open, on.since], [true, 'ok', 'online', 'pregame', 3, '09:05']);
assert.equal(fieldRow({field: 'A', paired: true, state: 'online', peer_mode: 'live', free: true}).modeKey, 'free', '"Feld frei" wins over the mode');
for (const m of ['preparation', 'pregame', 'live', 'final']) assert.equal(fieldRow({paired: true, state: 'online', peer_mode: m}).modeKey, m);
assert.equal(fieldRow({paired: true, state: 'online', peer_mode: 'bogus'}).modeKey, '');
assert.equal(fieldRow({paired: true, state: 'offline', open_entries: -2}).open, 0);
assert.equal(fieldRow({paired: true, state: 'offline'}).tone, 'warn');
assert.equal(fieldRow({paired: true, state: 'wrong_link'}).tone, 'bad');
assert.equal(sinceLabel(null), '');
assert.equal(sinceLabel('nonsense'), '');
assert.equal(visibleFields({count: 2, fields: [{field: 'A'}, {field: 'B'}, {field: 'C'}]}).length, 2);
assert.equal(visibleFields({count: 1, fields: [{field: 'A'}]}).length, 1);
assert.equal(visibleFields(null).length, 0);
assert.ok(multiOn({multi_field: {on: true, count: 2}}));
assert.ok(!multiOn({multi_field: {on: false, count: 2}}));
assert.ok(!multiOn({}));
assert.ok(!multiOn(null));

// ---- part 2: browser ----
const args = process.argv.slice(2);
const SHOTS = (i => (i < 0 ? null : args[i + 1]))(args.indexOf('--shots'));
const MIN = 55, MIN_GAP = 8;
const SIZES = [[1280, 800], [800, 480]];
const HINT = 'Bei mehreren Feldern am Spielbericht erfassen';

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

// geometry of the sheet's fields section: runs in the page
const MEASURE = ({min, gap}) => {
  const card = document.querySelector('.ho-fields');
  if (!card) return {bad: ['fields section not mounted']};
  const bad = [];
  const R = e => e.getBoundingClientRect();
  const shown = e => { const r = R(e); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && !e.closest('[hidden]'); };
  const desc = e => e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).trim().split(/\s+/).join('.') : '');
  const c = R(card);
  if (c.left < -0.5 || c.right > innerWidth + 0.5) bad.push(`section outside the window (${Math.round(c.left)}..${Math.round(c.right)} of ${innerWidth})`);
  if (card.scrollWidth > card.clientWidth + 1) bad.push(`section content cut sideways (${card.scrollWidth} in ${card.clientWidth})`);
  for (const e of card.querySelectorAll('*')) {
    if (!shown(e) || e.children.length) continue;
    const r = R(e);
    if (r.right > c.right + 0.5 || r.left < c.left - 0.5) bad.push(`${desc(e)} sticks out of the section`);
    if (e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX !== 'visible' && !/INPUT|TEXTAREA/.test(e.tagName)) bad.push(`${desc(e)} text cut (${e.scrollWidth} in ${e.clientWidth})`);
  }
  const ctl = [...card.querySelectorAll('button, input')].filter(shown);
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
  return {bad, text: card.innerText};
};

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-mf217-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, STADIONUHR_HO_BASE: 'http://127.0.0.1:9'}, stdio: ['ignore', 'ignore', 'pipe']});
  let srvErr = '';
  srv.stderr.on('data', d => { srvErr += d; });
  let browser;
  const findings = [];
  const base = `http://127.0.0.1:${port}`;
  try {
    await waitPort(port);
    browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH || undefined});
    for (const [w, hgt] of SIZES) {
      const tag = `${w}x${hgt}`;
      const bad = m => findings.push(`${tag}: ${m}`);
      const ctx = await browser.newContext({viewport: {width: w, height: hgt}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      const real = [];            // requests that reach the real server (the score is not faked)
      page.on('request', r => { if (r.method() === 'POST') real.push(new URL(r.url()).pathname); });
      const calls = () => page.evaluate(() => window.__panelMock.calls.slice());      // what the panel sent (mock.js logs the faked routes)
      const clear = () => page.evaluate(() => { window.__panelMock.calls.length = 0; });
      const open = async query => {
        await postTo(base, '/api/reset');                 // a fresh game: the pregame hub shows
        await page.goto('about:blank');
        await page.goto(`${base}/panel?mock=1&role=operator&${query}#game`);
        await page.waitForSelector('.page-pregame:not([hidden]) .ho-btn', {timeout: 15000});
        await page.click('.page-pregame .ho-btn');
        await page.waitForSelector('.ho-sheet .ho-fields', {timeout: 5000});
        await page.waitForTimeout(500);
      };
      const shot = async name => {
        if (!SHOTS) return;
        await page.evaluate(() => { const t = document.getElementById('toast'); if (t) t.hidden = true; });     // no toast over the picture
        fs.mkdirSync(SHOTS, {recursive: true});
        if (await page.locator('.ho-sheet .ho-fields').count()) await page.locator('.ho-sheet .ho-fields').scrollIntoViewIfNeeded();
        await page.screenshot({path: path.join(SHOTS, `${tag}-${name}.png`)});
      };
      const check = async name => {
        await page.locator('.ho-sheet .ho-fields').scrollIntoViewIfNeeded();
        const r = await page.evaluate(MEASURE, {min: MIN, gap: MIN_GAP});
        for (const b of r.bad) bad(`${name}: ${b}`);
        return r;
      };
      // the code boxes (#381): a paste into the first box fills them all
      const pasteCode = (sel, text) => page.evaluate(([s, tx]) => {
        const dt = new DataTransfer(); dt.setData('text', tx);
        document.querySelector(s).dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
      }, [sel, text]);
      const count = n => page.locator('.hof-count', {hasText: new RegExp(`^${n}$`)});

      // one field: the count only, the single relay section stays; code and test game sit behind the fold (#382)
      await open('fields=1');
      let r = await check('one-field');
      if (await page.locator('.hof-row').count()) bad('field rows shown with one field');
      if (!(await page.locator('.ho-relay').isVisible())) bad('the single relay section is hidden with one field');
      if (!(await count(1).getAttribute('class')).includes('selected')) bad('count 1 not selected');
      if (!/Anzahl Felder/.test(r.text)) bad('no "Anzahl Felder"');
      await page.click('.ho-sheet .ho-more > summary');
      for (const [what, loc] of [['code field', page.getByPlaceholder('Code, Link oder Spiel-ID')], ['Testspiel', page.getByText('Als Testspiel verbinden')], ['Spiel aus Liste', page.getByText('Spiel aus Liste')]]) {
        if (!(await loc.first().isVisible())) bad(`"${what}" is hidden with one field (count 1 stays as today)`);
      }
      await shot('1-field');
      await clear();
      await count(3).click();
      await page.waitForSelector('.hof-row[data-field="C"]', {timeout: 5000});
      if (!(await calls()).some(p => p === '/api/ho/fields/count {"count":3}')) bad(`count 3 not posted: ${(await calls()).join(' | ')}`);
      if (await page.locator('.ho-relay').isVisible()) bad('the single relay section stays with three fields');
      if ((await page.locator('.hof-row').count()) !== 3) bad('three fields: not three rows');
      r = await check('three-unpaired');
      for (const [what, loc] of [['code field', page.getByPlaceholder('Code, Link oder Spiel-ID')], ['Testspiel', page.getByText('Als Testspiel verbinden')], ['Spiel aus Liste', page.getByText('Spiel aus Liste')]]) {
        if (await loc.first().isVisible()) bad(`"${what}" shown with several fields (the sheet shows the fields only)`);
      }

      // pair B through the code entry: the POST carries the normalised code, the input is emptied
      await page.click('.hof-row[data-field="B"] .hof-act');
      await page.waitForSelector('.hof-form .cb-box', {timeout: 3000});
      if ((await page.locator('.hof-form .cb-box').count()) !== 8) bad('the code entry has not 8 boxes');
      await pasteCode('.hof-form .cb-box', '7kq2\u20139xhm');
      await clear();
      r = await check('code-entry');
      await shot('3-fields-code-entry');
      await pasteCode('.hof-form .cb-box', 'OILO');
      if (!(await page.locator('.hof-form button.btn-blue').isDisabled())) bad('pair enabled with an incomplete code');
      await pasteCode('.hof-form .cb-box', '7kq2-9xhm');
      await page.click('.hof-form button.btn-blue');
      await page.waitForSelector('.hof-row[data-field="B"] .hof-act:has-text("Feld trennen")', {timeout: 5000});
      if (!(await calls()).some(p => p === '/api/ho/fields/B/pair {"code":"7KQ29XHM"}')) bad(`B pair post wrong: ${(await calls()).join(' | ')}`);
      if (await page.locator('.hof-form .cb-box').count()) bad('the code boxes stay after pairing');
      const bText = await page.locator('.hof-row[data-field="B"]').innerText();
      if (!/gekoppelt/.test(bText) || !/Vorbereitung/.test(bText) || !/0 offen/.test(bText)) bad(`row B: ${bText.replace(/\s+/g, ' ')}`);

      // pairing / connection / mode / free / open entries from the answer
      await page.evaluate(() => {
        const f = window.__panelMock.mf.fields;
        Object.assign(f[0], {paired: true, state: 'online', since: new Date(Date.now() - 3600e3).toISOString(), peer_mode: 'live', open_entries: 4, free: false});
        Object.assign(f[1], {paired: true, state: 'offline', peer_mode: 'pregame', open_entries: 12, free: false});
        Object.assign(f[2], {paired: true, state: 'online', since: new Date(Date.now() - 60e3).toISOString(), peer_mode: 'final', open_entries: 0, free: true});
      });
      await page.waitForFunction(() => /Feld frei/.test(document.querySelector('.hof-row[data-field="C"]')?.innerText || ''), null, {timeout: 8000});
      const rowText = async f => (await page.locator(`.hof-row[data-field="${f}"]`).innerText()).replace(/\s+/g, ' ');
      const [ta, tb, tc] = [await rowText('A'), await rowText('B'), await rowText('C')];
      if (!/Feld A.*verbunden seit \d\d:\d\d.*gekoppelt.*Live.*4 offen/.test(ta)) bad(`row A: ${ta}`);
      if (!/Feld B.*keine Verbindung.*Vor dem Spiel.*12 offen/.test(tb)) bad(`row B: ${tb}`);
      if (!/Feld C.*Feld frei.*0 offen/.test(tc) || /Beendet/.test(tc)) bad(`row C: ${tc}`);
      await check('three-paired');
      await shot('3-fields');

      // "Feld trennen": the question first; "Abbrechen" posts nothing, the confirmation does
      await clear();
      await page.click('.hof-row[data-field="C"] .hof-act');
      await page.waitForSelector('#dialog-root .dialog-small', {timeout: 3000});
      if (!/Feld C/.test(await page.locator('#dialog-root .dialog-small').innerText())) bad('the unpair question does not name the field');
      await page.locator('#dialog-root .dialog-small .btn', {hasText: 'Abbrechen'}).click();
      await page.waitForTimeout(300);
      if ((await calls()).some(p => p.includes('unpair'))) bad('unpair posted without the confirmation');
      await page.click('.hof-row[data-field="C"] .hof-act');
      await page.waitForSelector('#dialog-root .dialog-small', {timeout: 3000});
      await page.locator('#dialog-root .dialog-small .btn-blue').click();
      await page.waitForSelector('.hof-row[data-field="C"] .hof-act:has-text("Code eingeben")', {timeout: 5000});
      if (!(await calls()).some(p => p === '/api/ho/fields/C/unpair {}')) bad(`C unpair post wrong: ${(await calls()).join(' | ')}`);

      // the count is locked while the clock runs
      await page.evaluate(() => { window.__panelMock.mf.clockRunning = true; });
      await page.waitForFunction(() => document.querySelector('.hof-count')?.disabled === true, null, {timeout: 8000});
      for (const n of [1, 2, 3]) if (!(await count(n).isDisabled())) bad(`count ${n} enabled while the clock runs`);
      if (!(await page.locator('.hof-hint').isVisible())) bad('no hint while the count is locked');
      await clear();
      await count(1).click({force: true}).catch(() => {});
      if ((await calls()).some(p => p.includes('/fields/count'))) bad('count posted while the clock runs');
      await shot('3-fields-clock-running');
      await page.evaluate(() => { window.__panelMock.mf.clockRunning = false; });
      await page.waitForFunction(() => document.querySelector('.hof-count')?.disabled === false, null, {timeout: 8000});

      // game-event keys: one paired field = not locked; two paired = greyed with the hint, and nothing is sent
      await open('fields=3&paired=A');
      await page.click('.ho-foot .btn');
      await page.evaluate(() => fetch('/api/pregame/begin', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{"override":true}'}));
      await page.waitForSelector('.page-game:not([hidden]) .g-score-plus, .page-game .g-score-plus', {timeout: 10000}).catch(() => {});
      await page.waitForTimeout(600);
      const plus = page.locator('.g-home .g-score-plus');
      if (await plus.count()) {
        if ((await plus.getAttribute('class')).includes('mf-locked')) bad('a key is locked with one paired field');
        await page.evaluate(() => { const f = window.__panelMock.mf.fields; Object.assign(f[1], {paired: true, state: 'online', since: new Date().toISOString(), peer_mode: 'live'}); });
        await page.waitForFunction(() => document.querySelector('.g-home .g-score-plus')?.classList.contains('mf-locked'), null, {timeout: 5000});
        for (const sel of ['.g-home .g-score-plus', '.g-home .g-score-btn:not(.g-score-plus)', '.g-home .g-penalty', '.g-home .g-gk', '.g-home .g-pen']) {
          const el = page.locator(sel).first();
          if ((await el.getAttribute('aria-disabled')) !== 'true') bad(`${sel} not aria-disabled while multi_field.on`);
          if (!(await el.getAttribute('class')).includes('mf-locked')) bad(`${sel} not greyed while multi_field.on`);
          const op = await el.evaluate(e => getComputedStyle(e).opacity);
          if (!(Number(op) < 0.6)) bad(`${sel} not visibly grey (opacity ${op})`);
        }
        await clear();
        real.length = 0;
        await plus.click({force: true});       // aria-disabled: Playwright waits for "enabled", a finger just taps
        await page.waitForSelector('#toast:not([hidden])', {timeout: 2000});
        if ((await page.locator('#toast').innerText()) !== HINT) bad(`the hint is "${await page.locator('#toast').innerText()}"`);
        await page.locator('.g-home .g-penalty').click({force: true});
        await page.waitForTimeout(300);
        if (real.includes('/api/score')) bad('a locked goal key posted /api/score');
        if (await page.locator('#dialog-root .dialog').count()) bad('a locked penalty key opened its dialog');
        if (SHOTS) await page.screenshot({path: path.join(SHOTS, `${tag}-3-fields-keys-greyed.png`)});
        // the clock stays: the start/stop key is not marked
        if ((await page.locator('.startstop').first().getAttribute('class')).includes('mf-locked')) bad('the clock key is greyed');
        // the Auszeit keys are game events too: greyed, the hint, no /api/timeout
        const to = page.locator('.g-home .g-timeout');
        if (!(await to.getAttribute('class')).includes('mf-locked')) bad('the Auszeit key is not greyed while multi_field.on');
        real.length = 0;
        await page.evaluate(() => { document.getElementById('toast').hidden = true; });
        await to.click({force: true});
        await page.waitForSelector('#toast:not([hidden])', {timeout: 2000});
        if ((await page.locator('#toast').innerText()) !== HINT) bad('the Auszeit key does not show the hint');
        if (real.includes('/api/timeout')) bad('a locked Auszeit key posted /api/timeout');
        // the penalty +/- keys (press and hold): greyed, the hint, nothing sent
        await page.locator('.startstop').first().scrollIntoViewIfNeeded();
        await page.getByRole('button', {name: 'Alle Strafen'}).click();
        await page.waitForSelector('.p-adj', {timeout: 5000});
        const adj = page.locator('.p-adj').first();
        if (!(await adj.getAttribute('class')).includes('mf-locked')) bad('a penalty +/- key is not greyed while multi_field.on');
        await page.evaluate(() => { document.getElementById('toast').hidden = true; });
        real.length = 0;
        await adj.dispatchEvent('pointerdown', {button: 0});
        await page.waitForSelector('#toast:not([hidden])', {timeout: 2000});
        if ((await page.locator('#toast').innerText()) !== HINT) bad('a penalty +/- key does not show the hint');
        if (real.some(p => p.startsWith('/api/penalty'))) bad('a locked penalty +/- key posted');
        await page.goBack();
        await page.waitForSelector('.g-home .g-score-plus', {timeout: 5000});
        // the clock runs: the chip shows "A B C" with a dot each, opens the sheet from the game tab; the fields stay usable, the count is locked
        await page.evaluate(() => { Object.assign(window.__panelMock.mf.fields[0], {paired: true, state: 'online'}); Object.assign(window.__panelMock.mf.fields[1], {paired: true, state: 'offline'}); });
        await page.evaluate(() => fetch('/api/clock/toggle', {method: 'POST'}));
        await page.waitForFunction(() => document.querySelector('.horelay-status')?.classList.contains('horelay-multi') && document.querySelectorAll('.horelay-f').length === 3, null, {timeout: 8000});
        await page.waitForFunction(() => document.querySelectorAll('.horelay-f .ho-dot.warn').length === 1, null, {timeout: 8000});
        const chip = await page.evaluate(() => {
          const c = document.querySelector('.horelay-status'), r = c.getBoundingClientRect();
          const near = [...c.parentElement.children].filter(e => e !== c && e.getBoundingClientRect().width > 0).map(e => e.getBoundingClientRect());
          return {text: c.innerText.replace(/\s+/g, ' ').trim(), dots: [...c.querySelectorAll('.horelay-f .ho-dot')].map(d => d.className.replace('ho-dot ', '')), left: r.left, right: r.right, vw: innerWidth, h: r.height,
            overlap: near.some(n => !(n.right <= r.left + 0.5 || n.left >= r.right - 0.5 || n.bottom <= r.top || n.top >= r.bottom)), label: c.getAttribute('aria-label')};
        });
        if (chip.text !== 'A B C') bad(`the chip reads "${chip.text}"`);
        if (chip.dots.join(',') !== 'ok,warn,off') bad(`the chip dots are ${chip.dots.join(',')}`);
        if (chip.right > chip.vw + 0.5 || chip.left < 0) bad('the chip is outside the window');
        if (chip.overlap) bad('the chip overlaps a neighbour in the status area');
        if (!/Feld A/.test(chip.label || '')) bad('the chip has no full label');
        await shot('game-tab-chip');
        await page.locator('.horelay-status').click();
        await page.waitForSelector('.ho-sheet .ho-fields', {timeout: 5000});
        await page.waitForTimeout(400);
        for (const n of [1, 2, 3]) if (!(await count(n).isDisabled())) bad(`count ${n} enabled in the sheet while the clock runs`);
        if (!(await page.locator('.hof-hint').isVisible())) bad('no count hint in the sheet while the clock runs');
        if (await page.getByPlaceholder('Code, Link oder Spiel-ID').isVisible()) bad('the single game section shows in the sheet opened from the chip');
        await check('sheet-from-game-tab');
        await shot('fields-sheet-clock-running');
        // re-pair C and unpair A while the clock runs
        await clear();
        await page.click('.hof-row[data-field="C"] .hof-act');
        await pasteCode('.hof-form .cb-box', 'oilo-oilo');
        await page.click('.hof-form button.btn-blue');
        await page.waitForSelector('.hof-row[data-field="C"] .hof-act:has-text("Feld trennen")', {timeout: 5000});
        if (!(await calls()).includes('/api/ho/fields/C/pair {"code":"01100110"}')) bad(`pairing C while the clock runs: ${(await calls()).join(' | ')}`);
        await page.click('.hof-row[data-field="A"] .hof-act');
        await page.waitForSelector('#dialog-root .dialog-small', {timeout: 3000});
        await page.locator('#dialog-root .dialog-small .btn-blue').click();
        await page.waitForSelector('.hof-row[data-field="A"] .hof-act:has-text("Code eingeben")', {timeout: 5000});
        if (!(await calls()).includes('/api/ho/fields/A/unpair {}')) bad('unpairing A while the clock runs did not post');
        await page.click('.ho-foot .btn');
        await page.evaluate(() => fetch('/api/clock/toggle', {method: 'POST'}));
        await page.evaluate(() => { Object.assign(window.__panelMock.mf.fields[0], {paired: true, state: 'online'}); });
        // back to one paired field: the keys work again
        await page.evaluate(() => { for (const i of [1, 2]) Object.assign(window.__panelMock.mf.fields[i], {paired: false, state: 'unpaired'}); });
        await page.waitForFunction(() => !document.querySelector('.g-home .g-score-plus')?.classList.contains('mf-locked'), null, {timeout: 5000});
      } else bad('no goal key on the Spiel page');
      for (const e of errors) bad(`page error ${e}`);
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
  console.log(`multi field 217: ok (${SIZES.map(s => s.join('x')).join(', ')})`);
}
main().catch(e => { console.error(e); process.exit(1); });
