// Issue #420, AC5, AC8 to AC10: the time before a game from the Eisplan on the pregame page. Real headless browser against a mock server whose
// wall clock this check moves (tests/warmup_420_serve.py): every phase and the dialog "Countdown stellen" at 1280x800, 800x480, 1366x650
// and 390x844, German and English. Every key of the clock card is inside the window (or its own scroll area), none is cut or covers another.
//   node tests/warmup_420_browser_check.mjs [--shots DIR] [--lang de] [--size 800x480]     Exit code 1 on a failure. Needs playwright (NODE_PATH), PYTHON.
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
const SIZES = [[1280, 800], [800, 480], [1366, 650], [390, 844]].filter(([w, h]) => !opt('--size') || opt('--size') === `${w}x${h}`);
const LANGS = ['de', 'en'].filter(l => !opt('--lang') || opt('--lang') === l);
const TEXT = {de: {warmup: 'Aufwärmen', start: 'Bis Spielbeginn'}, en: {warmup: 'Warm-up', start: 'Until faceoff'}};

let base = '', data = '', jar = '';
async function api(p, body) {
  const r = await fetch(base + p, {method: body === undefined ? 'GET' : 'POST', headers: {'Content-Type': 'application/json', Cookie: jar}, body: body === undefined ? undefined : JSON.stringify(body)});
  const c = r.headers.get('set-cookie'); if (c) jar = c.split(';')[0];
  const j = await r.json().catch(() => null);
  if (r.status === 409 && j?.detail?.confirm) return api(p, {...body, confirm: j.detail.confirm});       // the check's own request replaces a game (#442)
  if (!r.ok) throw new Error(`${p}: ${r.status} ${JSON.stringify(j)}`);
  return j;
}
let entry = null, day = '';
/** The wall clock of the server: minutes from the planned start (23:55 today). */
async function clockAt(min) {
  fs.writeFileSync(path.join(data, 'clock-offset.new'), String((Date.parse(entry.faceoff) + min * 60000 - Date.now()) / 1000));
  fs.renameSync(path.join(data, 'clock-offset.new'), path.join(data, 'clock-offset'));
  await sleep(200);
}
async function fresh(min) { await api('/api/reset', {}); await clockAt(min); await api('/api/reset', {}); }
const adopt = () => api('/api/eisplan/adopt', {date: day, start: entry.start, title: entry.title});
const PHASES = {
  before: async () => { await fresh(-40); await adopt(); },
  warmup: async () => { await fresh(-22); await adopt(); },
  start: async () => { await fresh(-8); await adopt(); },
  over: async () => { await fresh(-1); await adopt(); await clockAt(2); },
  stopped: async () => { await fresh(-22); await adopt(); await api('/api/pregame/pause', {}); },
  'off-clock': async () => { await fresh(-22); await adopt(); await api('/api/pregame', {mode: 'clock'}); },
  manual: async () => { await fresh(-200); await api('/api/pregame', {mode: 'countdown', seconds: 1200}); },
};

async function open(browser, w, h) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: w < 700, isMobile: w < 700});
  await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/panel#game`); await page.waitForSelector('.page-pregame:not([hidden])');
  return {ctx, page, errors};
}
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, name + '.png')}); } };

// the clock card: what it says, and whether every key and line is whole
const card = page => page.evaluate(() => {
  const q = s => document.querySelector('.page-pregame ' + s), vis = e => !!e && e.getClientRects().length > 0;
  const txt = s => (vis(q(s)) ? q(s).textContent.trim() : null);
  q('.pg-clock-card').scrollIntoView({block: 'nearest'});
  const keys = [...q('.pg-clock-card').querySelectorAll('button')].filter(vis).map(b => ({t: b.textContent.trim().slice(0, 24), b, r: b.getBoundingClientRect()}));
  const bad = keys.filter(k => k.r.left < -0.5 || k.r.right > innerWidth + 0.5 || k.b.scrollWidth > k.b.clientWidth + 1 || k.r.height < 63.5).map(k => `${k.t} ${Math.round(k.r.left)}..${Math.round(k.r.right)} h${Math.round(k.r.height)} ${k.b.scrollWidth}/${k.b.clientWidth}`);
  const over = [];
  for (let i = 0; i < keys.length; i++) for (let j = i + 1; j < keys.length; j++) {
    const a = keys[i].r, b = keys[j].r;
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) over.push(`${keys[i].t} x ${keys[j].t}`);
  }
  const beg = q('.pg-begin').getBoundingClientRect();
  const face = q('.pg-clock .tk-clock');
  return {face: (face.getAttribute('aria-label') || face.textContent).trim(), sub: txt('.pg-clock .tk-sub'), name: txt('.pg-cd-name'), line: txt('.pg-cd-hint') || txt('.pg-hint'), set: txt('.pg-cd-set'),
    go: txt('.pg-cd-go'), goOff: q('.pg-cd-go').disabled, bad, over, wide: document.documentElement.scrollWidth > innerWidth + 1,
    beginWhole: innerWidth < 700 || (beg.top >= 0 && beg.bottom <= innerHeight + 0.5), steppers: q('.pg-clock-card').querySelectorAll('.stepper').length};
});
const confirmRow = page => page.evaluate(() => {
  const dlg = [...document.querySelectorAll('#dialog-root .dialog')].pop(), d = dlg.getBoundingClientRect(), br = dlg.querySelector('.dialog-body').getBoundingClientRect();
  const all = [...dlg.querySelectorAll('.dialog-actions button, .keypad button, .clock-board button')];
  return all.map(b => ({t: b.textContent, r: b.getBoundingClientRect()})).filter(x => x.r.top < br.top - 0.5 || x.r.bottom > Math.min(br.bottom, d.bottom, innerHeight) + 0.5 || x.r.right > innerWidth + 0.5 || x.r.left < -0.5).map(x => x.t);
});
const digits = page => page.locator('#dialog-root .clock-digits').allInnerTexts().then(x => x.join(':'));

async function dialogFlow(browser, w, h, lang) {
  const tag = `${lang} ${w}x${h}`;
  await PHASES.manual();
  const {ctx, page, errors} = await open(browser, w, h);
  const key = k => page.locator('#dialog-root .keypad .key', {hasText: new RegExp(`^${k}$`)}).click();
  const apply = () => page.locator('#dialog-root .dialog-actions .btn-blue');
  await page.locator('.pg-cd-set').click(); await page.waitForSelector('.dialog-countdown'); await page.waitForTimeout(400);
  check(await digits(page) === '20:00', `AC8 ${tag}: the dialog opens with the time that stands`);
  await key('1'); await key('2'); await key('3'); await key('4');
  check(await digits(page) === '12:34', `AC8 ${tag}: 1 2 3 4 on the number pad is 12:34`);
  const out = await confirmRow(page);
  check(out.length === 0, `AC8 ${tag}: every key of the dialog is whole (${out.join(', ')})`);
  await shot(page, `dialog-${lang}-${w}x${h}`);
  await key('C');
  check(await apply().isDisabled(), `AC8 ${tag}: 0:00 cannot be applied`);
  for (const k of '9999') await page.keyboard.press(k);
  check(await digits(page) === '60:00', `AC8 ${tag}: more than 60:00 becomes 60:00`);
  await page.keyboard.press('ArrowDown'); await page.keyboard.press('Shift+ArrowDown');
  check(await digits(page) === '58:59', `AC8 ${tag}: arrows change seconds, with Shift minutes`);
  for (const k of '730') await page.keyboard.press(k);
  await page.keyboard.press('Enter'); await page.waitForSelector('.dialog-countdown', {state: 'detached'});
  let cd = (await api('/api/state')).pregame.countdown;
  check(cd.state === 'ready' && cd.length === 450, `AC8 ${tag}: 7:30 typed and applied standing (${JSON.stringify(cd)})`);
  await api('/api/pregame/start', {}); await page.waitForTimeout(300);
  await page.locator('.pg-cd-set').click(); await page.waitForSelector('.dialog-countdown');
  for (const k of '500') await key(k);
  await apply().click(); await page.waitForSelector('.dialog-countdown', {state: 'detached'});
  cd = (await api('/api/state')).pregame.countdown;
  check(cd.state === 'running' && cd.remaining > 295 && cd.remaining <= 300, `AC8 ${tag}: 5:00 while it runs, it goes on from there (${JSON.stringify(cd)})`);
  check(errors.length === 0, `${tag}: no page errors ${errors.join('|')}`);
  await ctx.close();
}

async function adoptFlow(browser) {          // through the page: the plan of the day, the question, the countdown on the card
  await fresh(-22);
  const {ctx, page, errors} = await open(browser, 1280, 800);
  await page.locator('.epl-open').click();
  await page.locator('.epl-dialog .epl-start').first().click();
  await page.waitForSelector('.epl-changes li');
  const lines = await page.locator('.epl-changes li').allInnerTexts();
  check(lines.includes('Spielbeginn 23:55'), `the question before taking the entry names the planned start (${lines.join(' / ')})`);
  await shot(page, 'adopt-de-1280x800');
  await page.locator('.dialog-small .dialog-actions .btn').last().click();
  await page.waitForFunction(() => document.querySelector('.pg-cd-name')?.textContent === 'Aufwärmen');
  await api('/api/pregame/reset', {});
  await page.waitForFunction(() => /Automatik aus/.test(document.querySelector('.pg-cd-hint')?.textContent || ''));
  check(true, 'AC9: "Zurücksetzen" shows "Automatik aus"');
  await page.locator('.epl-open').click();
  check(await page.locator('.epl-dialog .epl-start').first().isEnabled(), 'the entry can be taken again to switch the countdown on');
  check(errors.length === 0, `adopt: no page errors ${errors.join('|')}`);
  await ctx.close();
}

async function run(browser) {
  if (!opt('--size') && !opt('--lang')) await adoptFlow(browser);
  for (const lang of LANGS) for (const [w, h] of SIZES) {
    await api('/api/config', {language: lang});
    for (const [name, set] of Object.entries(PHASES)) {
      await set();
      const {ctx, page, errors} = await open(browser, w, h);
      await page.waitForTimeout(500);
      const c = await card(page), tag = `${lang} ${w}x${h} ${name}`, T = TEXT[lang];
      const face = {warmup: /^0?[67]:\d\d$/, start: /^0?[78]:\d\d$/, over: /^0?0:00$/, stopped: /^0?[67]:\d\d$/, manual: /^20:00$/}[name] || /^23:\d\d$/;
      check(face.test(c.face), `${tag}: the card shows ${c.face}`);
      const want = {warmup: T.warmup, stopped: T.warmup, manual: T.warmup, start: T.start, over: T.start}[name] || null;
      check(c.name === want, `AC10 ${tag}: the countdown is called ${c.name}`);
      check(name === 'manual' ? !/23:55/.test(c.line) : /23:55/.test(c.line), `AC10 ${tag}: the line reads "${c.line}"`);
      check(c.bad.length === 0 && c.over.length === 0 && !c.wide && c.steppers === 0, `AC10 ${tag}: every key of the card is whole (${c.bad.join(', ')} ${c.over.join(', ')}${c.wide ? ' page too wide' : ''})`);
      check(c.beginWhole, `${tag}: "Spiel beginnen" stays whole on the screen`);
      await shot(page, `${name}-${lang}-${w}x${h}`);
      check(errors.length === 0, `${tag}: no page errors ${errors.join('|')}`);
      await ctx.close();
    }
    await dialogFlow(browser, w, h, lang);
  }
}

async function main() {
  const port = await freePort();
  data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-warmup420-'));
  const srv = spawn(process.env.PYTHON || 'python', [path.join(ROOT, 'tests', 'warmup_420_serve.py'), String(port), data], {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  let log = ''; srv.stderr.on('data', d => { log = (log + d).slice(-4000); });
  base = `http://127.0.0.1:${port}`;
  let browser;
  try {
    for (let i = 0; ; i++) { try { if ((await fetch(`${base}/api/session`)).status < 500) break; } catch { /* not yet */ } if (i > 100) throw new Error('server did not start\n' + log); await sleep(200); }
    await api('/api/admin/unlock', {pin: '0000'});
    await api('/api/eisplan/config', {url: 'https://calendar.example.invalid/ical/synthetic-id/private-x/basic.ics'});
    day = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Europe/Berlin'}).format(new Date());
    for (let i = 0; i < 50 && !entry; i++) { entry = (await api('/api/eisplan?date=' + day)).entries.find(e => e.faceoff) || null; if (!entry) await sleep(200); }
    if (!entry) throw new Error('the Eisplan entry did not arrive\n' + log);
    browser = await loadPlaywright().chromium.launch({headless: true});
    await run(browser);
  } finally {
    if (browser) await browser.close();
    srv.kill('SIGTERM');
    await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
    fs.rmSync(data, {recursive: true, force: true});
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(2); });
