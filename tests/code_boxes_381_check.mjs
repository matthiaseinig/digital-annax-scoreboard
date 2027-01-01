// The pairing code as 8 boxes with a fixed dash (issue #381), web/panel/{code-boxes,fields-math,ho-relay-card}.js.
//   node tests/code_boxes_381_check.mjs [--shots DIR]
// Real browser against `serve --mock` on a private port (the panel's ?mock=1 routes), 1280x800 and 800x480. The Remote-Punktrichter
// card (one field) shows 8 boxes in two groups of 4 and a fixed "-" between them (not an input); typing moves the focus on;
// a character outside the alphabet is refused; Backspace in an empty box clears the previous one; arrow keys move; a paste of
// "7KQ2" + EN DASH + "M9XD" (and of the text with a hyphen, spaces, no dash, other Unicode dashes and zero-width characters) fills
// all 8; "Koppeln" is enabled only with 8 valid characters; the POST carries the 8 normalised characters; the boxes are empty after
// sending. Exit code 1 on a finding. Needs playwright (NODE_PATH); python: $PYTHON, browser: $CHROMIUM_PATH (optional).
import assert from 'node:assert/strict';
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
const {codeChars, normaliseCode} = await import(path.join(ROOT, 'stadionuhr/web/panel/fields-math.js'));

// ---- part 1: pure. The dash list is pinned here: removing one from NOISE in fields-math.js must fail this check ----
const DASHES = ['\u2010', '\u2011', '\u2012', '\u2013', '\u2014', '\u2015', '\u2212', '\ufe58', '\ufe63', '\uff0d', '\u2043', '\u00ad', '-'];
for (const d of DASHES) assert.equal(normaliseCode(`7KQ2${d}M9XD`), '7KQ2M9XD', `U+${d.codePointAt(0).toString(16)} is not dropped`);
for (const z of ['\u200b', '\u200c', '\u200d', '\u2060', '\ufeff', '\u180e', ' ', '\t', '\u00a0']) assert.equal(normaliseCode(`7KQ2${z}M9XD`), '7KQ2M9XD', `U+${z.codePointAt(0).toString(16)} is not dropped`);
assert.deepEqual(codeChars('7kq2\u2013m9xd'), [...'7KQ2M9XD']);
assert.deepEqual(codeChars('oil!u'), [...'011']);

const SIZES = [[1280, 800], [800, 480]];
const MIN = 55, MIN_GAP = 8;
const args = process.argv.slice(2);
const SHOTS = (i => (i < 0 ? null : args[i + 1]))(args.indexOf('--shots'));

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
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-cb381-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, STADIONUHR_HO_BASE: 'http://127.0.0.1:9'}, stdio: ['ignore', 'ignore', 'pipe']});
  drainPipes(srv);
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
      const posts = [];
      await page.route('**/api/ho/relay/pair', async route => {
        posts.push(route.request().postData());
        await route.fulfill({json: {paired: true, state: 'online', pending: 0}});
      });
      await postTo(base, '/api/reset');
      await page.goto(`${base}/panel?mock=1&role=operator&fields=1#game`);
      await page.waitForSelector('.page-pregame:not([hidden]) .ho-btn', {timeout: 15000});
      await page.click('.page-pregame .ho-btn');
      await page.waitForSelector('.ho-sheet .ho-relay .cb-box', {timeout: 5000});
      await page.locator('.ho-sheet .ho-relay').scrollIntoViewIfNeeded();

      const boxes = page.locator('.ho-relay .cb-box');
      const vals = () => page.evaluate(() => [...document.querySelectorAll('.ho-relay .cb-box')].map(b => b.value).join(''));
      const active = () => page.evaluate(() => document.activeElement?.dataset?.i ?? null);
      const pairBtn = page.locator('.ho-relay .ho-code-row .btn-blue');
      const paste = text => page.evaluate(tx => {
        const dt = new DataTransfer(); dt.setData('text', tx);
        document.querySelector('.ho-relay .cb-box').dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
      }, text);
      const clearAll = async () => { await page.evaluate(() => document.querySelectorAll('.ho-relay .cb-box').forEach(b => { b.value = ''; b.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'deleteContentBackward'})); })); };

      // structure: 8 boxes, two groups of 4, a fixed dash that is not an input, labels, attributes
      if ((await boxes.count()) !== 8) bad(`${await boxes.count()} boxes`);
      const shape = await page.evaluate(() => {
        const row = document.querySelector('.ho-relay .cb-row');
        const groups = [...row.querySelectorAll('.cb-group')].map(g => g.querySelectorAll('input').length);
        const dash = row.querySelector('.cb-dash');
        const b = row.querySelectorAll('input');
        return {groups, dash: dash && dash.textContent, dashIsInput: dash && dash.tagName === 'INPUT', order: [...row.children].map(c => c.className.split(' ')[0]),
          labels: [...b].map(x => x.getAttribute('aria-label')), attrs: [...b].map(x => [x.autocomplete, x.spellcheck, x.getAttribute('autocapitalize'), x.getAttribute('inputmode')].join('|'))};
      });
      if (shape.groups.join() !== '4,4') bad(`groups ${shape.groups}`);
      if (shape.dash !== '-' || shape.dashIsInput) bad(`dash ${JSON.stringify(shape.dash)} input ${shape.dashIsInput}`);
      if (shape.order.join() !== 'cb-group,cb-dash,cb-group') bad(`order ${shape.order}`);
      if (shape.labels[0] !== 'Zeichen 1 von 8' || shape.labels[7] !== 'Zeichen 8 von 8') bad(`labels ${shape.labels}`);
      if (new Set(shape.attrs).size !== 1 || shape.attrs[0] !== 'off|false|characters|text') bad(`attributes ${shape.attrs[0]}`);
      if (!(await pairBtn.isDisabled())) bad('Koppeln enabled with empty boxes');

      // geometry: touch size, no overlap, inside the section
      const geo = await page.evaluate(({min, gap}) => {
        const card = document.querySelector('.ho-relay'), c = card.getBoundingClientRect(), out = [];
        const ctl = [...card.querySelectorAll('input, button')].filter(e => e.getClientRects().length && !e.closest('[hidden]'));
        for (const e of ctl) {
          const r = e.getBoundingClientRect();
          if (r.width < min - 0.5 || r.height < min - 0.5) out.push(`${e.tagName} ${Math.round(r.width)}x${Math.round(r.height)} too small`);
          if (r.right > c.right + 0.5 || r.left < c.left - 0.5) out.push(`${e.tagName} sticks out of the card`);
        }
        for (let i = 0; i < ctl.length; i++) for (let j = i + 1; j < ctl.length; j++) {
          const a = ctl[i].getBoundingClientRect(), b = ctl[j].getBoundingClientRect();
          const dx = Math.max(0, Math.max(a.left, b.left) - Math.min(a.right, b.right)), dy = Math.max(0, Math.max(a.top, b.top) - Math.min(a.bottom, b.bottom));
          if (Math.max(dx, dy) < gap - 0.5) out.push(`${ctl[i].tagName} and ${ctl[j].tagName} only ${Math.max(dx, dy).toFixed(1)} px apart`);
        }
        if (card.scrollWidth > card.clientWidth + 1) out.push('card content cut sideways');
        const f = getComputedStyle(document.querySelector('.cb-box')).fontFamily;
        return {out, mono: /mono/i.test(f)};
      }, {min: MIN, gap: MIN_GAP});
      for (const m of geo.out) bad(m);
      if (!geo.mono) bad('boxes are not monospace');
      if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `${tag}-code-boxes-empty.png`)}); }

      // typing advances; lower case and O, I, L are normalised; a character outside the alphabet is refused
      await boxes.nth(0).click();
      await page.keyboard.type('7k');
      if ((await vals()) !== '7K' || (await active()) !== '2') bad(`typing 7k: "${await vals()}" focus ${await active()}`);
      await page.keyboard.type('u');
      if ((await vals()) !== '7K' || (await active()) !== '2') bad(`U was not refused: "${await vals()}" focus ${await active()}`);
      await page.keyboard.type('!');
      if ((await vals()) !== '7K') bad('a symbol was accepted');
      await page.keyboard.type('-');
      if ((await vals()) !== '7K' || (await active()) !== '2') bad(`a typed dash changed the boxes: "${await vals()}" focus ${await active()}`);
      if (!/Bindestrich steht schon da/.test(await page.locator('.ho-relay .cb-msg:not([hidden])').innerText().catch(() => ''))) bad('a typed dash shows no message');
      await page.keyboard.type('\u2013');
      if ((await vals()) !== '7K') bad('a typed en dash changed the boxes');
      await page.keyboard.type('oil');
      if ((await vals()) !== '7K011' || (await active()) !== '5') bad(`o, i, l: "${await vals()}" focus ${await active()}`);
      // Backspace in an empty box goes back and clears the previous one
      await page.keyboard.press('Backspace');
      if ((await vals()) !== '7K01' || (await active()) !== '4') bad(`Backspace in an empty box: "${await vals()}" focus ${await active()}`);
      await page.keyboard.press('ArrowLeft');
      if ((await active()) !== '3') bad(`ArrowLeft: focus ${await active()}`);
      await page.keyboard.press('ArrowRight');
      await page.keyboard.press('ArrowRight');
      if ((await active()) !== '5') bad(`ArrowRight: focus ${await active()}`);
      if (!(await pairBtn.isDisabled())) bad('Koppeln enabled with an incomplete code');
      await page.keyboard.type('9XD');
      if ((await vals()) !== '7K01' + '9XD' || (await active()) !== '7') bad(`typing to the end: "${await vals()}" focus ${await active()}`);
      if (!(await pairBtn.isDisabled())) bad('Koppeln enabled with 7 characters');
      await clearAll();

      // paste: the en dash of the issue, a hyphen, spaces, no dash, other dashes and zero-width characters
      for (const text of ['7KQ2\u2013M9XD', '7KQ2-M9XD', ' 7kq2 m9xd ', '7KQ2M9XD', '7KQ2\u2212M9XD', '7KQ2\u2010M9XD', '7KQ2\u2014M9XD', '7KQ2\u00adM9XD', '7KQ2\u200b-\u200bM9XD', '7KQ2\uff0dM9XD', '7KQ2\ufe58M9XD']) {
        await clearAll();
        await paste(text);
        if ((await vals()) !== '7KQ2M9XD') bad(`paste ${JSON.stringify(text)}: "${await vals()}"`);
        if (await pairBtn.isDisabled()) bad(`Koppeln disabled after pasting ${JSON.stringify(text)}`);
      }
      // several characters typed into one box (an on-screen keyboard that sends a whole word) fill from that box
      await clearAll();
      await boxes.nth(2).evaluate(b => { b.value = 'Q2\u2013M9'; b.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'insertText'})); });
      if ((await vals()) !== 'Q2M9') bad(`several characters into box 3: "${await vals()}"`);
      // too short or with a refused character: not complete
      await clearAll();
      await paste('7KQ2M9X');
      if (!(await pairBtn.isDisabled())) bad('Koppeln enabled with 7 pasted characters');
      await paste('7KQ2M9XU');
      if ((await vals()) !== '7KQ2M9X') bad(`U accepted by a paste: "${await vals()}"`);
      if (!(await pairBtn.isDisabled())) bad('Koppeln enabled with a code containing U');

      // pair: the POST carries the 8 normalised characters; the boxes are empty afterwards
      await clearAll();
      await paste('7kq2\u2013m9xd');
      if (SHOTS) await page.screenshot({path: path.join(SHOTS, `${tag}-code-boxes-filled.png`)});
      posts.length = 0;
      await pairBtn.click();
      await page.waitForTimeout(300);
      if (posts.length !== 1 || posts[0] !== '{"code":"7KQ2M9XD"}') bad(`POST body ${JSON.stringify(posts)}`);
      if ((await vals()) !== '') bad(`boxes not emptied after sending: "${await vals()}"`);
      for (const e of errors) bad(`page error ${e}`);
      await ctx.close();
    }

    // ---- the panel keyboard (?osk=1, 800x480): ONE editor for the whole code ----
    {
      const bad = m => findings.push(`osk 800x480: ${m}`);
      const ctx = await browser.newContext({viewport: {width: 800, height: 480}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => {
        window.__oskOpens = 0;
        new MutationObserver(ms => { for (const m of ms) for (const n of m.addedNodes) if (n.classList?.contains('osk-full')) window.__oskOpens++; })
          .observe(document, {childList: true, subtree: true});
      });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      const posts = [];
      await page.route('**/api/ho/relay/pair', async route => { posts.push(route.request().postData()); await route.fulfill({json: {paired: true, state: 'online', pending: 0}}); });
      await postTo(base, '/api/reset');
      await page.goto(`${base}/panel?mock=1&role=operator&fields=1&osk=1#game`);
      await page.waitForSelector('.page-pregame:not([hidden]) .ho-btn', {timeout: 15000});
      await page.click('.page-pregame .ho-btn');
      await page.waitForSelector('.ho-sheet .ho-relay .cb-box', {timeout: 5000});
      const key = txt => page.locator('.osk-full .osk-key', {hasText: new RegExp(`^${txt.replace(/[+?]/g, '\\$&')}$`)}).first();
      const vals = () => page.evaluate(() => [...document.querySelectorAll('.ho-relay .cb-box')].map(b => b.value).join(''));
      await page.locator('.ho-relay .cb-box').nth(3).tap();         // any box
      await page.waitForSelector('.osk-full', {timeout: 3000});
      const title = await page.locator('.osk-title').innerText();
      if (title !== 'Kopplungscode (8 Zeichen)') bad(`editor title "${title}"`);
      if (await page.locator('.osk-shift.selected').count()) bad('the editor opens in Shift (digits would type symbols)');
      for (const k of ['7', 'k', 'q', '2']) await key(k).click();
      await key('?123').click(); await key('#+=').click(); await key('\u2013').click(); await key('ABC').click();
      for (const k of ['m', '9', 'x', 'd']) await key(k).click();
      const typed = await page.locator('.osk-copy').inputValue();
      if (typed !== '7k' + 'q2\u2013m9xd') bad(`the editor holds "${typed}"`);
      await page.locator('.osk-full .osk-done').click();
      await page.waitForTimeout(300);
      if ((await vals()) !== '7KQ2M9XD') bad(`boxes after Fertig: "${await vals()}"`);
      if (await page.locator('.osk-full').count()) bad('the editor stays open after Fertig');
      if (await page.locator('.ho-relay .ho-code-row .btn-blue').isDisabled()) bad('Koppeln disabled with 8 characters');
      if ((await page.evaluate(() => window.__oskOpens)) !== 1) bad(`the editor opened ${await page.evaluate(() => window.__oskOpens)} times`);
      posts.length = 0;
      await page.locator('.ho-relay .ho-code-row .btn-blue').click();
      await page.waitForTimeout(300);
      if (posts.length !== 1 || posts[0] !== '{"code":"7KQ2M9XD"}') bad(`POST body ${JSON.stringify(posts)}`);
      if ((await vals()) !== '') bad('boxes not emptied after sending');
      for (const e of errors) bad(`page error ${e}`);
      await ctx.close();

      // the per-field form: the title names the field, not "Zeichen n von 8"; the editor keeps the focus
      const ctx2 = await browser.newContext({viewport: {width: 800, height: 480}, colorScheme: 'dark', hasTouch: true});
      const p2 = await ctx2.newPage();
      await postTo(base, '/api/reset');
      await p2.goto(`${base}/panel?mock=1&role=operator&fields=3&osk=1#game`);
      await p2.waitForSelector('.page-pregame:not([hidden]) .ho-btn', {timeout: 15000});
      await p2.click('.page-pregame .ho-btn');
      await p2.waitForSelector('.hof-row[data-field="B"]', {timeout: 5000});
      await p2.click('.hof-row[data-field="B"] .hof-act');
      await p2.waitForSelector('.osk-full', {timeout: 3000});      // the form focuses its first box: the one editor opens
      await p2.waitForTimeout(300);
      const t2 = await p2.locator('.osk-title').innerText();
      if (t2 !== 'Code des Punktrichters für Feld B') bad(`per-field editor title "${t2}"`);
      if (await p2.evaluate(() => document.activeElement?.classList.contains('osk-copy')) !== true) bad('the open editor lost the focus');
      await ctx2.close();
    }
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
    await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
    fs.rmSync(data, {recursive: true, force: true});
  }
  if (findings.length) { console.log(findings.join('\n')); process.exit(1); }
  console.log(`code boxes 381: ok (${SIZES.map(s => s.join('x')).join(', ')})`);
}
main().catch(e => { console.error(e); process.exit(1); });
