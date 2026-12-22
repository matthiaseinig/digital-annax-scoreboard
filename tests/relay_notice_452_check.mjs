// #452: what is missing on a scoresheet is seen without opening anything: the relay chip shows "!" and the count, never cut, at
// 800x480, 1280x800 and 390x844, German and English, 1 and 3 digits, one field and three; where the chip shows its line the notice is
// its start. The relay's answers are routed (no relay, no hockey-online), the language comes from the server (POST /api/config).
//   node tests/relay_notice_452_check.mjs [--shots DIR]     Real headless browser against `serve --mock` on a private port. Exit code 1 on
//   a failure. Needs playwright (NODE_PATH).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const require = createRequire(import.meta.url);
const ROOT = process.env.STADIONUHR_ROOT || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const SHOTS = opt('--shots');
const PYTHON = process.env.PYTHON || 'python3';
function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright, or NODE_PATH)');
}
const freePort = () => new Promise((res, rej) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); }); s.on('error', rej); });
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
  throw new Error('server did not start');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };
const TEXT = {de: JSON.parse(fs.readFileSync(path.join(ROOT, 'stadionuhr/web/i18n/de.json'), 'utf8')),
  en: JSON.parse(fs.readFileSync(path.join(ROOT, 'stadionuhr/web/i18n/en.json'), 'utf8'))};

const {chromium} = loadPlaywright();
const port = await freePort();
const base = `http://127.0.0.1:${port}`;
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'relay-notice-452-'));
const srv = spawn(PYTHON, ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data,
  '--captures', path.join(data, 'cap')], {cwd: ROOT, env: {...process.env, PYTHONDONTWRITEBYTECODE: '1', PYTHONPATH: ROOT,
  STADIONUHR_HO_BASE: 'http://127.0.0.1:9'}, stdio: ['ignore', 'ignore', 'ignore']});
let browser;
try {
  await waitUp(base);
  browser = await chromium.launch({headless: true});
  for (const lang of ['de', 'en']) {
    const r = await fetch(`${base}/api/config`, {method: 'POST', headers: {'Content-Type': 'application/json', Origin: base}, body: JSON.stringify({language: lang})});
    check(r.status === 200, `${lang}: language set (${r.status})`);
    for (const [w, h] of [[800, 480], [1280, 800], [390, 844]]) {
      for (const n of [1, 123]) {
        for (const multi of [false, true]) {
          const tag = `${w}x${h} ${lang} ${multi ? 'three fields' : 'one field'} ${n}`;
          const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
          await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
          const page = await ctx.newPage();
          const errors = []; page.on('pageerror', e => errors.push(String(e)));
          const st = {paired: true, state: 'online', link: 'AbCd', since: '2026-12-28T10:00:00+00:00', peer: true, peer_offline: false, mode: 'live',
            error: null, retry_in_s: null, ended: null, clock_sync: 'ok', rtt_ms: 20, anchor_rev: 3, pending: 12, lost: n, refused: 2, entries: []};
          const field = (f, lost) => ({field: f, paired: true, state: 'online', since: '2026-12-28T10:00:00+00:00', peer_mode: 'live', open_entries: 2, free: false, lost});
          await page.route('**/api/ho/relay/status', q => q.fulfill({json: st}));
          await page.route('**/api/ho/fields', q => q.fulfill({json: multi ? {count: 3, max: 3, multi: true, fields: [field('A', 0), field('B', n), field('C', 0)]}
            : {count: 1, max: 3, multi: false, fields: [field('A', n)]}}));
          await page.goto(`${base}/panel?role=operator#game`);
          await page.waitForSelector('.horelay-status:not([hidden])', {timeout: 15000});
          await page.waitForTimeout(500);
          const got = await page.evaluate(() => {
            const chip = document.querySelector('.horelay-status');
            const c = chip.getBoundingClientRect();
            const marks = [...chip.querySelectorAll('.horelay-lost')].filter(m => getComputedStyle(m).display !== 'none' && m.getBoundingClientRect().width > 0);
            const line = chip.querySelector('.horelay-text');
            const shown = getComputedStyle(line).display !== 'none' && line.getBoundingClientRect().width > 0;
            return {
              marks: marks.map(m => { const r = m.getBoundingClientRect();
                return {text: m.textContent, inside: r.left >= c.left - 0.5 && r.right <= c.right + 0.5 && r.right <= innerWidth + 0.5 && r.top >= 0,
                  whole: m.scrollWidth <= m.clientWidth + 0.5, field: m.closest('.horelay-f')?.firstChild?.textContent || null}; }),
              shown, line: line.textContent, label: chip.getAttribute('aria-label'), overflow: document.documentElement.scrollWidth > innerWidth + 0.5,
            };
          });
          const notice = TEXT[lang]['horelay.lost'].replace('{n}', n);
          check(got.marks.length === 1 && got.marks[0].text === '!' + n, `${tag}: one mark "!${n}" (${JSON.stringify(got.marks.map(m => m.text))})`);
          check(got.marks.every(m => m.inside && m.whole), `${tag}: the mark is whole and inside the chip and the screen`);
          if (multi) check(got.marks[0]?.field === 'B', `${tag}: the mark is field B's`);
          check(got.label.includes(notice), `${tag}: the chip's label says "${notice}"`);
          // the line may end in an ellipsis where the bar is narrow: the mark keeps the count, the line begins with the notice
          if (got.shown) check(got.line.startsWith(multi ? '' : notice), `${tag}: the line begins with the notice ("${got.line}")`);
          check(!got.overflow, `${tag}: nothing wider than the screen`);
          check(errors.length === 0, `${tag}: no page error ${errors.join(' | ')}`);
          if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, tag.replace(/ /g, '_') + '.png')}); }
          await ctx.close();
        }
      }
    }
  }
} finally {
  await browser?.close();
  srv.kill('SIGTERM');
  await new Promise(r => srv.on('exit', r));
  fs.rmSync(data, {recursive: true, force: true});
}
console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
process.exit(failures.length ? 1 : 0);
