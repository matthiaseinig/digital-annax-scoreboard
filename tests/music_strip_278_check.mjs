// Issue #278 (first half): in the wide Spiel layout (Verlauf view, >= 1200x790) the music strip shows a song title of 40 characters in full (no clamp,
//   no ellipsis) with its time under it, at 1280x800 and 1920x1080 (and 1366x1024); every other layout (the Zeitnehmer view of the tablet and of 1920x1080, 800x480, the phone)
//   keeps the geometry it had before (BEFORE below: strip pieces measured on origin/main before the change, [left, width, height] in px, 1 px tolerance; a font that
//   makes the time up to 6 px wider moves its left edge and takes that width from the title).
//   node tests/music_strip_278_check.mjs [--url http://127.0.0.1:PORT] [--shots DIR]     Exit code 1 on a failure. Needs playwright (NODE_PATH).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {post} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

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
async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
  throw new Error('server did not start');
}
const failures = [];
const check = (ok, msg) => { if (!ok) { failures.push(msg); console.error('FAIL:', msg); } else console.log('ok:', msg); };

const TITLE = 'We Are The Champions - Queen (Remastered)'.slice(0, 40);   // 40 characters
const TIME = '1:23 / 3:35';
// the strip as it looked on origin/main with that title playing: [left, width, height] of the status, the title and the time
const BEFORE = {
  '800x480 spiel': {status: [245, 231, 71], text: [317, 145, 37], time: [317, 145, 14], btn: [485, 70, 71]},
  '1280x800 spiel': {status: [397, 407, 70], text: [469, 220, 37], time: [699, 90, 18], btn: [813, 70, 70]},
  '1920x1080 spiel': {status: [593, 650, 70], text: [665, 463, 18], time: [1139, 90, 18], btn: [1257, 70, 70]},
  '390x844 spiel': {status: [8, 296, 70], text: [80, 110, 37], time: [200, 90, 18], btn: [312, 70, 70]},
};

async function strip(browser, base, w, h, view, shot) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, hasTouch: true});
  await ctx.addInitScript(v => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); localStorage.setItem('stadionuhr.game.view', v); } catch { /* none */ } }, view);
  const page = await ctx.newPage();
  await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
  await post(page, '/api/admin/unlock', {pin: '0000'}).catch(() => {});
  await post(page, '/api/reset'); await post(page, '/api/pregame/begin');
  await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(700);
  // the title and time of a playing song are set and measured in one step (the state tick would rewrite them)
  const m = await page.evaluate(([title, time]) => {
    const s = document.querySelector('.sound-strip'); if (!s) return null;
    s.querySelector('.ss-name').textContent = title; s.querySelector('.ss-time').textContent = time;
    const R = x => { const e = s.querySelector(x), r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.width), Math.round(r.height)]; };
    const t = s.querySelector('.ss-text'), st = s.querySelector('.ss-status'), b = s.querySelector('.musik-stopp');
    return {status: R('.ss-status'), text: R('.ss-text'), time: R('.ss-time'), btn: R('.musik-stopp'), shown: st.getClientRects().length > 0,
      clipped: t.scrollHeight > t.clientHeight + 1, timeUnder: s.querySelector('.ss-time').getBoundingClientRect().top >= t.getBoundingClientRect().bottom - 1,
      inside: t.getBoundingClientRect().right <= st.getBoundingClientRect().right && b.getBoundingClientRect().left >= st.getBoundingClientRect().right - 1};
  }, [TITLE, TIME]);
  if (shot && SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, shot)}); }
  await ctx.close();
  return m;
}

async function main() {
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-strip278-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  try {
    await waitUp(base);
    browser = await loadPlaywright().chromium.launch({headless: true});
    check(TITLE.length === 40, `the test title has 40 characters (${TITLE.length})`);
    for (const [w, h] of [[1280, 800], [1920, 1080], [1366, 1024]]) {
      const m = await strip(browser, base, w, h, 'verlauf', w === 1280 ? 'after-1280x800.png' : null);
      check(m && m.shown && !m.clipped && m.timeUnder && m.inside, `${w}x${h} wide Verlauf: a 40-character title shows in full (title ${m && m.text}, clipped ${m && m.clipped}, time under it ${m && m.timeUnder}, inside the strip ${m && m.inside})`);
    }
    for (const [tag, want] of Object.entries(BEFORE)) {
      const [sz, view] = tag.split(' '), [w, h] = sz.split('x').map(Number);
      const m = await strip(browser, base, w, h, view, null);
      // the time column is as wide as its text in the system font (90 px on the Mac, 95 px on Linux): what it takes more, the title gives (#591)
      const grown = m ? Math.max(0, m.time[1] - want.time[1]) : 0;
      const expect = {...want, text: [want.text[0], want.text[1] - grown, want.text[2]], time: [want.time[0] - grown, want.time[1] + grown, want.time[2]]};
      const same = m && grown <= 6 && Object.keys(expect).every(k => expect[k].every((v, i) => Math.abs(v - m[k][i]) <= 1));
      check(same, `${tag}: the strip keeps its geometry (${m ? JSON.stringify(m.status) + ' ' + JSON.stringify(m.text) + ' ' + JSON.stringify(m.time) : 'no strip'})`);
    }
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  console.log(failures.length ? `${failures.length} failure(s)` : 'all ok');
  process.exit(failures.length ? 1 : 0);
}
main().catch(e => { console.error(e); process.exit(1); });
