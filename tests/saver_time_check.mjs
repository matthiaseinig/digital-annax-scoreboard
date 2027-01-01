// Screensaver time of day (issue #68), against `serve --mock` on a private port with fake browser timers: the time
// (Europe/Berlin, 24 h, winter and summer) is shown while the server reports a synchronised clock, nothing while it
// does not, it changes exactly on the minute boundary, and the box stays fully on screen. --shot FILE writes a screenshot.
//
//   node tests/saver_time_check.mjs [--shot FILE]     Exit code 1 on a failure. Needs playwright (NODE_PATH). $PYTHON: server python.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {drainPipes} from './drain_pipes.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const SHOT = args.includes('--shot') ? args[args.indexOf('--shot') + 1] : null;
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

// Tell the panel what the server says about the clock: the panel's own state, with idle_clock.synced replaced.
const setSynced = (page, synced) => page.evaluate(async v => {
  const core = await import(new URL('core.js', document.querySelector('script[type=module][src]').src).href);
  const s = await (await fetch('/api/state')).json();
  core.setState({...s, idle_clock: {...(s.idle_clock || {}), synced: v}});
}, synced);
const timeText = page => page.evaluate(() => document.querySelector('.saver-time')?.textContent ?? null);
// The page's clock is paused: it moves only here, so a slow machine cannot push it over a minute boundary (#591). The server is real time:
// every step waits until the /api/session requests it started are answered.
const answered = async page => { for (const end = Date.now() + 5000; page.ctl.busy > 0 && Date.now() < end;) await page.waitForTimeout(10); await page.waitForTimeout(25); };
const run = async (page, ms) => { for (let left = ms; left > 0; left -= 3000) { await page.clock.runFor(Math.min(3000, left)); await answered(page); } await page.waitForTimeout(200); };

// The box slides for 3 s when it moves: wait until every animation is over before looking at where it ended up.
const settle = page => page.evaluate(() => Promise.all(document.querySelector('.saver-box').getAnimations().map(a => a.finished.catch(() => {}))));
const fitsOnScreen = async page => { await settle(page); return page.evaluate(() => { const r = document.querySelector('.saver-box').getBoundingClientRect();
  return r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; }); };

// opts.skewMs: how far the server's clock is ahead of the browser's (a phone with a wrong clock); opts.noLogo: /api/logo is a 404;
// opts.viewport; opts.date: 'missing' or 'garbage' = the Date header of /api/session; ctl.hang = n: the next n /api/session requests made while the saver is up never answer
async function scenario(browser, base, name, startIso, fn, opts = {}) {
  const ctx = await browser.newContext({viewport: opts.viewport || {width: 1280, height: 800}, timezoneId: 'America/New_York'});   // the page zone must not matter
  const page = await ctx.newPage();
  await page.route('**/api/display', route => route.fulfill({json: {supported: false, ok: false, on: true, method: null}}));
  await page.route('**/api/config', async route => {
    if (route.request().method() !== 'GET') return route.continue();
    const res = await route.fetch();
    await route.fulfill({response: res, json: {...(await res.json()), screensaver_minutes: 1, display_off_minutes: 0}});
  });
  // the server's time is the Date header of its answers: the fake browser clock plus the chosen skew
  const ctl = page.ctl = {hang: 0, busy: 0};
  await page.route('**/api/session', async route => {
    if (ctl.hang > 0 && await page.evaluate(() => !!document.querySelector('.saver'))) { ctl.hang--; return; }   // the saver's own request never answers (its timeout aborts it)
    ctl.busy++;
    const now = await page.evaluate(() => Date.now()) + (opts.skewMs || 0);
    const res = await route.fetch();
    const headers = {...res.headers(), date: new Date(now).toUTCString()};
    if (opts.date === 'missing') delete headers.date;
    if (opts.date === 'garbage') headers.date = 'not a date';
    await route.fulfill({response: res, headers});
    ctl.busy--;
  });
  if (opts.noLogo) await page.route('**/api/logo*', route => route.fulfill({status: 404, body: ''}));
  // opts.rnd: a constant, or an array of values handed out in turn (so placing the box again gives another spot)
  if (opts.rnd !== undefined) await page.addInitScript(v => { let i = 0; Math.random = Array.isArray(v) ? () => v[i++ % v.length] : () => v; }, opts.rnd);
  await page.routeWebSocket('**/ws', () => {});   // the live state would overwrite the sync state this test sets
  const start = new Date(startIso);
  await page.clock.install({time: new Date(start.getTime() - 30000)});   // 30 s to load, then paused at startIso
  const cfgSeen = page.waitForResponse(r => r.url().endsWith('/api/config') && r.request().method() === 'GET');
  await page.goto(`${base}/panel#game`);
  await page.waitForSelector('#app[data-role]');
  await cfgSeen;
  await page.waitForTimeout(500);
  await page.clock.pauseAt(start);
  await page.keyboard.press('Shift');   // activity now: the saver comes up one minute after startIso
  page.on('pageerror', e => console.log('pageerror:', e.message));
  console.log('--', name);
  try { await fn(page, ctl); } finally { await ctx.close(); }
}

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-savertime-data-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  drainPipes(srv);
  const base = `http://127.0.0.1:${port}`;
  let browser;
  process.on('exit', () => { try { srv.kill('SIGKILL'); } catch { /* gone */ } });
  try {
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base + '/api/session')).ok) break; } catch { /* not yet */ } await new Promise(r => setTimeout(r, 200)); }
    browser = await chromium.launch();

    // 10:57:30 UTC = 11:57:30 in Berlin (winter); the saver comes up after 1 minute without activity
    await scenario(browser, base, 'synced: Berlin time (winter), on the minute', '2026-11-25T10:57:30Z', async page => {
      await setSynced(page, true);
      await run(page, 70000);   // 10:58:40 UTC
      check(await page.locator('.saver').count() === 1, 'saver up');
      await setSynced(page, true);
      check(await timeText(page) === '11:58', 'shows 11:58 at 10:58:40 UTC: ' + await timeText(page));
      await run(page, 18000);   // 10:58:58
      check(await timeText(page) === '11:58', 'still 11:58 before the minute boundary: ' + await timeText(page));
      await run(page, 4000);    // 10:59:02
      check(await timeText(page) === '11:59', 'changed to 11:59 right after the boundary: ' + await timeText(page));
      check(await fitsOnScreen(page), 'logo, time and hint fully on screen (after the slide)');
      const op = await page.evaluate(() => [getComputedStyle(document.querySelector('.saver-time')).opacity, getComputedStyle(document.querySelector('.saver-logo')).opacity]);
      check(Number(op[0]) < 1 && Number(op[0]) <= Number(op[1]) + 0.05, 'time is dimmed like the logo: ' + op);
      check(await page.locator('.saver-hint').count() === 0, 'no touch hint line (owner 2026-12-05)');
      if (SHOT) { await page.waitForTimeout(3500); await page.screenshot({path: SHOT}); }
      await setSynced(page, false);
      check(await timeText(page) === '', 'not synced: no time: ' + await timeText(page));
      await run(page, 61000);
      check(await timeText(page) === '', 'not synced: still no time after a minute');
      await setSynced(page, true);
      check(/^\d\d:\d\d$/.test(await timeText(page)), 'synced again: time back: ' + await timeText(page));
    });

    await scenario(browser, base, 'summer time (CEST, UTC+2) and midnight', '2026-07-01T21:57:30Z', async page => {
      await setSynced(page, true);
      await run(page, 70000);   // 21:58:40 UTC = 23:58 Berlin
      await setSynced(page, true);
      check(await timeText(page) === '23:58', 'shows 23:58: ' + await timeText(page));
      await run(page, 80000);   // 22:00:00+ UTC = 00:00 Berlin
      check(await timeText(page) === '00:00', '24 h clock, 00:00 not 24:00: ' + await timeText(page));
    });

    // the phone's clock is 7 h 13 min behind the server's: the server's time is shown, not the browser's
    await scenario(browser, base, 'server time, not the browser clock', '2026-11-25T03:45:30Z', async page => {
      await setSynced(page, true);
      await run(page, 70000);   // browser 03:46:40 UTC, server 10:59:40 UTC = 11:59 Berlin
      check(await timeText(page) === '11:59', 'shows the server time 11:59: ' + await timeText(page));
      await run(page, 30000);   // server 11:00:10 UTC = 12:00 Berlin
      check(await timeText(page) === '12:00', 'changes with the server minute 12:00: ' + await timeText(page));
    }, {skewMs: (7 * 60 + 13) * 60000});

    // logo 404 (the box is built around the fallback), extreme and ordinary random positions (a sequence: placing the box
    // again would give another spot), and the sync flipping while the saver is up: the box stays where it is
    const boxPos = page => page.evaluate(() => { const b = document.querySelector('.saver-box'); return b.style.left + ' ' + b.style.top; });
    for (const rnd of [0, 0.999999, [0.3, 0.7, 0.45, 0.85, 0.15]]) {
      await scenario(browser, base, 'no logo, sync flips while up, random ' + JSON.stringify(rnd), '2026-11-25T10:57:30Z', async page => {
        await setSynced(page, false);
        await run(page, 70000);
        check(await page.locator('.saver').count() === 1 && await timeText(page) === '', 'saver up without a time');
        check(await fitsOnScreen(page), 'fits on screen without time');
        const before = await boxPos(page);
        await setSynced(page, true);
        await page.waitForTimeout(500);
        check(/^\d\d:\d\d$/.test(await timeText(page)), 'time appears after the flip: ' + await timeText(page));
        check(await fitsOnScreen(page), 'fits on screen right after the flip');
        check(await boxPos(page) === before, 'the flip did not move the box: ' + before + ' -> ' + await boxPos(page));
        await run(page, 61000);
        check(await fitsOnScreen(page), 'fits on screen after the minute move');
      }, {noLogo: true, rnd});
    }

    // the minute tick must not move the box: the time has a fixed width (11:59 -> 12:00 changes the digits), only the
    // regular once-a-minute move changes the position; kiosk, small screen and phones in portrait (the time must fit);
    // with the logo and without it (then the time is the widest part of the box, the case that used to jump)
    for (const noLogo of [false, true]) for (const viewport of [{width: 1280, height: 800}, {width: 800, height: 480}, {width: 390, height: 844}, {width: 360, height: 740}]) {
      await scenario(browser, base, `minute ticks do not move the box, ${viewport.width}x${viewport.height}${noLogo ? ', no logo' : ''}`, '2026-11-25T10:58:25Z', async page => {
        await setSynced(page, true);
        for (let i = 0; i < 30 && await page.locator('.saver').count() === 0; i++) await run(page, 3000);
        await setSynced(page, true);
        check(await fitsOnScreen(page), 'logo, time and hint fully on screen');
        const timeFits = await page.evaluate(() => { const r = document.querySelector('.saver-time').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; });
        check(timeFits, 'the time fits the screen width');
        const pos = () => page.evaluate(() => { const b = document.querySelector('.saver-box'); return [b.style.left, b.style.top, b.offsetWidth, b.offsetHeight].join(' '); });
        const before = await pos(), textBefore = await timeText(page);
        await run(page, 45000);   // across the minute boundary (11:59 -> 12:00 in Berlin), before the regular move
        check(await timeText(page) !== textBefore, `a minute tick happened: ${textBefore} -> ${await timeText(page)}`);
        check(await pos() === before, 'the box did not move or change size at the tick: ' + before + ' -> ' + await pos());
        await run(page, 20000);   // the regular move
        if (!noLogo) check(await pos() !== before, 'the regular move changed the position');
        check(await fitsOnScreen(page), 'fits on screen after the move');
        const widths = await page.evaluate(() => ['11:11', '00:00', '23:59', '88:88', ''].map(v => { const el = document.querySelector('.saver-time'); el.textContent = v; return el.getBoundingClientRect().width; }));
        check(new Set(widths).size === 1, 'the time element has the same width for every digit: ' + widths);
      }, {viewport, noLogo, rnd: noLogo ? [0.3, 0.7, 0.45, 0.85, 0.15] : undefined});
    }

    // a smaller screen: the box is clamped in place at once (no slide), not placed again at a new random spot
    await scenario(browser, base, 'resize clamps in place without a slide', '2026-11-25T10:57:30Z', async page => {
      await setSynced(page, true);
      await run(page, 70000);
      await settle(page);
      const at = () => page.evaluate(() => { const b = document.querySelector('.saver-box'); return {left: parseFloat(b.style.left), top: parseFloat(b.style.top)}; });
      const before = await at();
      await page.setViewportSize({width: 800, height: 480});
      await page.waitForTimeout(300);
      const state = await page.evaluate(() => { const b = document.querySelector('.saver-box'), r = b.getBoundingClientRect();
        return {anim: b.getAnimations().length, fits: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight,
          hMin: b.offsetHeight / 2 + 12, hMax: innerHeight - b.offsetHeight / 2 - 12}; });
      const after = await at();
      check(state.fits, 'on the small screen at once: ' + JSON.stringify(state));
      check(after.left === before.left, 'the horizontal spot is kept (clamped, not placed again): ' + before.left + ' -> ' + after.left);
      check(before.top > state.hMax ? Math.abs(after.top - state.hMax) < 0.5 : after.top === before.top, 'the vertical spot is pulled in to the edge (kept when it already fits): ' + before.top + ' -> ' + after.top + ' (max ' + state.hMax + ')');
      check(state.anim === 0, 'the re-placement did not slide (snap): ' + state.anim + ' animation(s)');
    }, {rnd: 0.3});

    // the first /api/session never answers: the saver's own timeout and the retry (10 s later) get the time on screen
    // within 20 s of the saver coming up, long before the next minute tick would
    await scenario(browser, base, 'hung first request, retry shows the time', '2026-11-25T10:57:30Z', async (page, ctl) => {
      await setSynced(page, true);
      ctl.hang = 1;
      for (let i = 0; i < 30 && await page.locator('.saver').count() === 0; i++) await run(page, 3000);
      check(await page.locator('.saver').count() === 1 && await timeText(page) === '', 'saver up, time not known yet');
      await run(page, 18000);
      check(/^\d\d:\d\d$/.test(await timeText(page) || ''), 'time appears after the hung request and the retry: ' + await timeText(page));
    });

    // a refresh of the offset that fails (every request hangs) must not delay the minute tick
    await scenario(browser, base, 'failed offset refresh keeps the minute tick on time', '2026-11-25T10:57:30Z', async (page, ctl) => {
      await setSynced(page, true);
      await run(page, 75000);
      check(/^\d\d:\d\d$/.test(await timeText(page) || ''), 'time shown: ' + await timeText(page));
      ctl.hang = 1e6;
      await run(page, 1305000 - 60000);   // well past the 10 minutes after which the offset is measured again
      const berlin = ms => new Intl.DateTimeFormat('de-DE', {timeZone: 'Europe/Berlin', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).format(ms);
      for (let n = 0; n < 4; n++) {
        const now = await page.evaluate(() => Date.now());
        await run(page, (63000 - now % 60000) % 60000 || 60000);   // 3 s after the next full minute
        const at = await page.evaluate(() => Date.now());
        check(await timeText(page) === berlin(at), 'minute ' + n + ' flipped on time with the refresh failing: ' + await timeText(page) + ' at ' + new Date(at).toISOString());
      }
    });

    for (const date of ['missing', 'garbage']) {
      await scenario(browser, base, 'Date header ' + date + ': no time', '2026-11-25T10:57:30Z', async page => {
        await setSynced(page, true);
        await run(page, 100000);
        check(await page.locator('.saver').count() === 1 && await timeText(page) === '', 'no time without a usable Date header: ' + await timeText(page));
      }, {date});
    }

    await scenario(browser, base, 'not synced from the start: nothing shown', '2026-11-25T10:57:30Z', async page => {
      await setSynced(page, false);
      await run(page, 70000);
      check(await page.locator('.saver').count() === 1 && await timeText(page) === '', 'saver without a time');
    });
  } finally {
    if (browser) await browser.close();
    await new Promise(res => { if (srv.exitCode !== null) return res(); srv.once('exit', res); srv.kill('SIGTERM'); setTimeout(() => { srv.kill('SIGKILL'); res(); }, 8000); });
    fs.rmSync(data, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
  }
  if (failures.length) { console.error(failures.length + ' failure(s)'); process.exit(1); }
  console.log('PASS');
}
main().catch(e => { console.error(e); process.exit(1); });
