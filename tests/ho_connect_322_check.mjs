// Rendered check of #322 (web/panel/ho-offer.js offerDialog, connectEntry): "Spiel auf Hockey Online gefunden im <Stadion>"
// in the game view, pregame and live, at 800x480 (the panel's fallback size), 390x844 (a phone) and 1280x800 (the 10.1" panel).
//   AC1  the dialog shows the venue's games pregame and live; "Stadionuhr verbinden" posts the pick, "Abbrechen" the dismiss.
//   AC2  an open offer (automatic or picked) says "Wartet auf den Punktrichter", never asks again; a declined one "Erneut
//        anbieten".
//   AC3  the Modus menu ("Spielmodus ändern") has "Mit Hockey Online verbinden", which posts /api/ho/offer/connect.
//   AC4  with more fields the dialog names the field: one "Feld X" button per free field, per-field rows for open offers.
//   AC5  "Code eingeben" opens the HockeyOnline sheet (the code path).
//   the game (main loop decisions after the verifier of PR #346): the dialog never opens by itself once the game began;
//        the "HO" mark at the clock shows what is pending and covers no key (Start/Stop, scores, penalties, the music
//        strip, "Drittel beenden", "Alle Strafen", the clock card's keys, every key of the centre's top rows). A tap opens
//        the dialog while the clock is stopped; the mark is disabled while the clock runs, and a dialog that is open closes
//        at once when the clock starts and does not come back by itself when it stops. The pregame is unchanged.
// Safety: the pregame dialog is not modal (no scrim, no focus taken) and covers neither "Spiel beginnen" nor the setup row;
// in the game Space still reaches the clock while the mark shows; every control of the dialog is at least 55 x 55 px with
// 8 px between controls; nothing is cut sideways. A state without anything to say (idle, linked) shows neither.
// The state frames of the mock server's WebSocket are rewritten (the mock has no enrolled device); the offer routes are stubbed.
//
//   node tests/ho_connect_322_check.mjs [--shots DIR]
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
const SIZES = [[800, 480], [390, 844], [1280, 800]];
const U = n => `${n}f8fad5b-d9cb-469f-a165-70867728950e`;
const VENUE = 'Sieben-Schwaben-Stadion';
const game = (n, home, guest, extra = {}) => ({uuid: U(n), home, guest, time: '19:30', league: 'Bayernliga', venue: VENUE, strong: false, swapped: false, in_window: true, live: false, closed: false, ...extra});
const BASE = {enrolled: true, phase: 'idle', decision: null, offer: null, candidates: [], refused: null, linked: null, field: null, venue: '', multi: false};
const LONG = 'ESV Türkheim Eisbären Nachwuchs Spielgemeinschaft';
const OFFER = {...game(0, 'ESV Türkheim', 'EC Südhafen'), via: 'venue', accepted: false, expires_at: '2026-12-12T21:30:00.000Z'};
const FIELD = (f, phase, extra = {}) => ({field: f, phase, offer: null, refused: null, linked: null, ...extra});
const SCENES = {
  hidden: {...BASE},
  linked: {...BASE, phase: 'linked', linked: {home: 'ESV Türkheim', guest: 'EC Südhafen', time: '19:30', league: 'Bayernliga'}},
  propose: {...BASE, phase: 'propose', decision: 'propose', venue: VENUE, candidates: [game(1, 'ESV Türkheim', 'EHC Fremd')]},
  choose: {...BASE, phase: 'choose', decision: 'choose', venue: VENUE, candidates: [game(1, 'ESV Türkheim', 'EC Südhafen'), game(2, 'ESV Türkheim U13', 'EC Südhafen U13', {time: '17:00', league: 'U13'}), game(3, LONG, 'EC Südhafen Altherren', {live: true})]},
  offered: {...BASE, phase: 'offered', venue: VENUE, offer: OFFER},
  waiting: {...BASE, phase: 'waiting', venue: VENUE, offer: {...OFFER, accepted: true}},
  declined: {...BASE, phase: 'refused', venue: VENUE, refused: {code: 'declined', uuid: U(0), home: 'ESV Türkheim', guest: 'EC Südhafen', time: '19:30', league: 'Bayernliga', venue: VENUE}},
  multi: {...BASE, multi: true, phase: 'choose', decision: 'choose', venue: VENUE, free: ['B', 'C'],
    candidates: [game(4, 'Celtics', 'Wölfe', {time: '10:00'}), game(5, 'Eisbären', 'Haie', {time: '10:15'})],
    fields: [FIELD('A', 'offered', {offer: {...game(6, 'Adler', 'Falken', {time: '09:45'}), via: 'pick', accepted: false}}), FIELD('B', 'idle'), FIELD('C', 'idle')]},
};
const WORDS = {
  propose: [`Spiel auf Hockey Online gefunden im ${VENUE}`, 'ESV Türkheim gegen EHC Fremd, 19:30', 'Stadionuhr verbinden', 'Abbrechen', 'Code eingeben'],
  choose: [`Spiel auf Hockey Online gefunden im ${VENUE}`, 'Stadionuhr verbinden', 'Abbrechen', 'Code eingeben'],
  offered: ['Wartet auf den Punktrichter', 'ESV Türkheim gegen EC Südhafen, 19:30', 'Abbrechen', 'Code eingeben'],
  waiting: ['Punktrichter hat angenommen'],
  declined: ['Punktrichter hat abgelehnt', 'Erneut anbieten', 'Abbrechen', 'Code eingeben'],
  multi: ['Feld A', 'Wartet auf den Punktrichter', 'Feld B', 'Feld C', 'Celtics gegen Wölfe, 10:00', 'Abbrechen'],
};
const NOT_WORDS = {offered: ['Stadionuhr verbinden'], waiting: ['Stadionuhr verbinden', 'Abbrechen']};
const HIDDEN = new Set(['hidden', 'linked']);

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

const MEASURE = ({min, gap, hiddenExpected, where}) => {
  const page = document.querySelector(where === 'pregame' ? '.page-pregame' : '#dialog-root');
  const bad = [];
  const dlgs = [...document.querySelectorAll(where === 'pregame' ? '.ho-dlg' : '.ho-dlg-modal')];
  const R = e => e.getBoundingClientRect();
  const shown = e => { const r = R(e); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && !e.closest('[hidden]'); };
  const desc = e => e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).trim().split(/\s+/).join('.') : '');
  const visible = dlgs.filter(shown);
  if (hiddenExpected) { if (visible.length) bad.push('dialog shown while there is nothing to say'); return {bad, text: ''}; }
  if (visible.length !== 1) return {bad: [`${visible.length} dialogs shown (want 1)`]};
  const dlg = visible[0];
  if (!page.contains(dlg)) bad.push(`the dialog is not in the ${where} page`);
  if (where === 'pregame' && (dlg.closest('.scrim') || document.querySelector('#dialog-root .scrim'))) bad.push('the pregame dialog is modal (a scrim)');
  if (dlg.contains(document.activeElement)) bad.push('a button of the dialog has the focus');
  const c = R(dlg);
  if (c.left < -0.5 || c.right > innerWidth + 0.5 || c.top < -0.5 || c.bottom > innerHeight + 0.5) bad.push(`dialog outside the window (${Math.round(c.left)}..${Math.round(c.right)}, ${Math.round(c.top)}..${Math.round(c.bottom)})`);
  if (dlg.scrollWidth > dlg.clientWidth + 1) bad.push(`dialog content cut sideways (${dlg.scrollWidth} in ${dlg.clientWidth})`);
  for (const e of dlg.querySelectorAll('*')) {
    if (!shown(e) || e.children.length) continue;
    const r = R(e);
    if (r.right > c.right + 0.5 || r.left < c.left - 0.5) bad.push(`${desc(e)} sticks out of the dialog`);
    if (e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX !== 'visible') bad.push(`${desc(e)} text cut (${e.scrollWidth} in ${e.clientWidth})`);
  }
  const list = dlg.querySelector('.ho-dlg-body');
  const ctl = [...dlg.querySelectorAll('button')].filter(shown).filter(e => {
    if (!list || !list.contains(e)) return true;
    const r = R(e), l = R(list);
    return r.top >= l.top - 0.5 && r.bottom <= l.bottom + 0.5;           // scrolled out of the list: not tapped now
  });
  if (!ctl.length && !/Punktrichter hat angenommen/.test(dlg.innerText)) bad.push('no control in view');
  for (const e of ctl) {
    const r = R(e);
    if (r.width < min - 0.5 || r.height < min - 0.5) bad.push(`${desc(e)} is ${Math.round(r.width)}x${Math.round(r.height)} (needs ${min})`);
    if (r.bottom > c.bottom + 0.5) bad.push(`${desc(e)} is cut at the dialog's bottom`);
  }
  for (let i = 0; i < ctl.length; i++) for (let j = i + 1; j < ctl.length; j++) {
    const a = R(ctl[i]), b = R(ctl[j]);
    const dx = Math.max(0, Math.max(a.left, b.left) - Math.min(a.right, b.right));
    const dy = Math.max(0, Math.max(a.top, b.top) - Math.min(a.bottom, b.bottom));
    if (dx === 0 && dy === 0) bad.push(`${desc(ctl[i])} overlaps ${desc(ctl[j])}`);
    else if (Math.max(dx, dy) < gap - 0.5) bad.push(`${desc(ctl[i])} and ${desc(ctl[j])} only ${Math.max(dx, dy).toFixed(1)} px apart`);
  }
  const hit = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const keep = where === 'pregame' ? ['.page-pregame .pg-begin-box', '.page-pregame .pg-setup'] : [];   // the game's dialog is opened by a tap
  for (const sel of keep) for (const o of document.querySelectorAll(sel)) if (shown(o) && hit(c, R(o))) bad.push(`dialog covers ${sel}`);
  return {bad, text: dlg.innerText};
};

// the game: no dialog by itself, the "HO" mark shown when there is something to say, over no key
const PROTECTED = ['.startstop', '.g-score', '.g-pen', '.sound-strip', '.g-timeouts', '.g-period', '.g-all-pens',
  '.tk-clock-btn', '.tk-ctl button', '.g-center-actions button', '.g-gamemode', '.g-verlauf'];
const MARK = ({wanted, protectedSel}) => {
  const bad = [];
  const vis = e => !!e && !e.closest('[hidden]') && e.getBoundingClientRect().height > 0 && getComputedStyle(e).visibility !== 'hidden';
  const R = e => e.getBoundingClientRect();
  const hit = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  if ([...document.querySelectorAll('.page-game .ho-dlg, .ho-dlg-modal')].some(vis)) bad.push('a dialog opened by itself in the game');
  const mark = document.querySelector('.page-game .ho-ind');
  if (!wanted) { if (vis(mark)) bad.push('the "HO" mark shows with nothing to say'); return {bad}; }
  if (!vis(mark)) return {bad: [...bad, 'no "HO" mark']};
  const m = R(mark);
  if (m.left < -0.5 || m.right > innerWidth + 0.5 || m.top < -0.5 || m.bottom > innerHeight + 0.5) bad.push('the "HO" mark is outside the window');
  for (const sel of protectedSel) for (const o of document.querySelectorAll('.page-game ' + sel)) {
    if (o !== mark && vis(o) && hit(m, R(o))) bad.push(`the "HO" mark covers ${sel}`);
  }
  return {bad, size: [Math.round(m.width), Math.round(m.height)]};
};

async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-ho322-ui-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT, STADIONUHR_HO_BASE: 'http://127.0.0.1:9'}, stdio: ['ignore', 'ignore', 'pipe']});
  let srvErr = '';
  srv.stderr.on('data', d => { srvErr += d; });
  let browser;
  const findings = [];
  const base = `http://127.0.0.1:${port}`;
  const post = (p, body = {}) => fetch(base + p, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body)});
  try {
    await waitPort(port);
    browser = await chromium.launch();
    for (const [w, hgt] of SIZES) {
      for (const where of ['pregame', 'live']) {
        const ctx = await browser.newContext({viewport: {width: w, height: hgt}, colorScheme: 'dark', hasTouch: true});
        await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
        const page = await ctx.newPage();
        const errors = [], calls = [], clockCalls = [];
        page.on('pageerror', e => errors.push(String(e)));
        page.on('request', r => { if (new URL(r.url()).pathname === '/api/clock/toggle') clockCalls.push(r.url()); });
        let current = SCENES.hidden, latest = null, toPage = null, running = null;
        const frame = s => JSON.stringify({type: 'state', state: {...s, ho_offer: current, ...(running === null ? {} : {clock: {...s.clock, running}})}});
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
        await post('/api/reset');
        if (where === 'live') {
          await post('/api/pregame/begin', {override: true});
          const g = await post('/api/score', {team: 'home', delta: 1});    // played: the Modus key is "Spielmodus ändern"
          if (!g.ok) throw new Error('the game could not be played: ' + g.status);
        }
        await page.goto(base + '/panel#game');
        await page.waitForSelector(where === 'pregame' ? '.page-pregame:not([hidden])' : '.page-game:not([hidden])', {timeout: 15000});
        const show = async name => {
          current = SCENES[name];
          for (let i = 0; i < 50 && !latest; i++) await page.waitForTimeout(100);
          toPage.send(frame(latest));
          await page.waitForTimeout(250);
        };
        const tag = `${w}x${hgt} ${where}`;
        const openMark = async () => {             // the game: a tap on the "HO" mark opens the dialog
          if (where !== 'live') return;
          await page.click('.page-game .ho-ind');
          await page.waitForSelector('.ho-dlg-modal', {timeout: 3000}).catch(() => findings.push(`${tag}: a tap on the "HO" mark opens no dialog`));
        };
        const closeModal = async () => {
          await page.evaluate(() => document.querySelectorAll('.ho-dlg-modal .dialog-x').forEach(x => x.click()));
          await page.waitForTimeout(100);
        };
        for (const name of Object.keys(SCENES)) {
          await show(name);
          if (where === 'live') {
            const m = await page.evaluate(MARK, {wanted: !HIDDEN.has(name), protectedSel: PROTECTED});
            for (const b of m.bad) findings.push(`${tag} ${name}: ${b}`);
            if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `${w}x${hgt}-${where}-${name}-mark.png`)}); }
            if (HIDDEN.has(name)) continue;
            await openMark();
          }
          const r = await page.evaluate(MEASURE, {min: MIN, gap: MIN_GAP, hiddenExpected: HIDDEN.has(name), where});
          for (const b of r.bad) findings.push(`${tag} ${name}: ${b}`);
          const flat = (r.text || '').replace(/\s+/g, ' ');
          for (const word of WORDS[name] || []) if (!flat.includes(word)) findings.push(`${tag} ${name}: missing "${word}"`);
          for (const word of NOT_WORDS[name] || []) if (flat.includes(word)) findings.push(`${tag} ${name}: "${word}" shown`);
          if (/undefined|null|\[object/.test(r.text || '')) findings.push(`${tag} ${name}: stray text in the dialog`);
          if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `${w}x${hgt}-${where}-${name}.png`)}); }
          await closeModal();
        }
        const dlg = where === 'pregame' ? '.page-pregame .ho-dlg' : '.ho-dlg-modal';
        // AC1, AC2, AC4: the buttons call the routes
        await show('propose'); await openMark(); await page.click(`${dlg} .ho-dlg-connect`); await closeModal();
        await show('choose'); await openMark(); await page.click(`${dlg} .ho-dlg-cancel`); await closeModal();
        await show('offered'); await openMark(); await page.click(`${dlg} .ho-dlg-cancel`); await closeModal();
        await show('declined'); await openMark(); await page.click(`${dlg} .ho-dlg-again`); await closeModal();
        await show('multi'); await openMark(); await page.click(`${dlg} .ho-dlg-cand:not(.ho-dlg-field) >> nth=1 >> .ho-dlg-connect >> nth=1`);
        await page.click(`${dlg} .ho-dlg-field .ho-dlg-cancel`); await closeModal();
        const want = [`POST /api/ho/offer/pick {"uuid":"${U(1)}"}`, 'POST /api/ho/offer/dismiss {}', 'POST /api/ho/offer/again {}',
          `POST /api/ho/offer/pick {"uuid":"${U(5)}","field":"C"}`, 'POST /api/ho/offer/dismiss {"field":"A"}'];
        for (const x of want) if (!calls.includes(x)) findings.push(`${tag}: no call "${x}" (calls: ${calls.join(' | ')})`);
        // Space still reaches the clock while the "HO" mark shows (live only: the pregame has no blind start)
        if (where === 'live') {
          await show('choose');
          const n = clockCalls.length;
          await page.keyboard.press('Space');
          await page.waitForTimeout(300);
          if (clockCalls.length === n) findings.push(`${tag}: Space did not reach the clock while the "HO" mark shows`);
          await page.keyboard.press('Space');                               // stop it again
          await page.waitForTimeout(200);
        }
        // the clock starts: an open dialog goes at once, the mark is disabled; the clock stops: nothing opens by itself
        {
          const look = () => page.evaluate(({where}) => {
            const vis = e => !!e && !e.closest('[hidden]') && e.getBoundingClientRect().height > 0;
            const dlg = document.querySelector(where === 'pregame' ? '.page-pregame .ho-dlg' : '.ho-dlg-modal');
            const ind = document.querySelector('.page-game .ho-ind');
            const R = e => e.getBoundingClientRect();
            const hit = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
            const keys = [...document.querySelectorAll('.page-game button')].filter(vis);
            return {dlg: vis(dlg), ind: vis(ind), indOff: !!ind && ind.disabled,
                    covers: vis(ind) ? keys.filter(k => k !== ind && hit(R(ind), R(k))).map(k => k.className) : [],
                    inWindow: !vis(ind) || (R(ind).right <= innerWidth + 0.5 && R(ind).left >= -0.5)};
          }, {where});
          for (const name of ['choose', 'offered', 'declined', 'multi']) {
            running = false; await show(name);
            await openMark();
            const a = await look();
            running = true; toPage.send(frame(latest)); await page.waitForTimeout(120);
            const b = await look();
            if (SHOTS && name === 'offered') await page.screenshot({path: path.join(SHOTS, `${w}x${hgt}-${where}-running-${name}.png`)});
            await page.click('.page-game .ho-ind', {timeout: 500, force: true}).catch(() => {});   // a tap while it runs: nothing
            await page.waitForTimeout(120);
            const b2 = await look();
            running = false; toPage.send(frame(latest)); await page.waitForTimeout(120);
            const c = await look();
            if (where === 'live') {
              if (!a.dlg) findings.push(`${tag} ${name}: a tap on the mark opened no dialog with the clock stopped`);
              if (b.dlg) findings.push(`${tag} ${name}: the dialog stays while the clock runs`);
              if (!b.ind || !b.indOff) findings.push(`${tag} ${name}: no disabled "HO" mark while the clock runs`);
              if (b2.dlg) findings.push(`${tag} ${name}: a tap on the mark opened the dialog while the clock runs`);
              if (b.covers.length) findings.push(`${tag} ${name}: the "HO" mark covers ${b.covers.join(', ')}`);
              if (!b.inWindow) findings.push(`${tag} ${name}: the "HO" mark is outside the window`);
              if (c.dlg || !c.ind || c.indOff) findings.push(`${tag} ${name}: the clock stopped and the dialog opened by itself, or the mark stayed off`);
            } else if (!a.dlg || !b.dlg || !c.dlg) findings.push(`${tag} ${name}: the pregame dialog changed with its clock`);
          }
          running = null;
        }
        // AC5: "Code eingeben" opens the HockeyOnline sheet
        await show('offered');
        await openMark();
        await page.click(`${dlg} .ho-dlg-code`);
        await page.waitForSelector('.ho-sheet', {timeout: 3000}).catch(() => findings.push(`${tag}: "Code eingeben" opens no sheet`));
        await page.keyboard.press('Escape').catch(() => {});
        await page.evaluate(() => document.querySelectorAll('#dialog-root .scrim').forEach(s => s.remove()));
        // AC3: the Modus menu has "Mit Hockey Online verbinden" (in a played game)
        if (where === 'live') {
          await show('hidden');
          await page.click('.g-gamemode');
          const entry = await page.waitForSelector('.dialog-gmode .ho-connect-entry', {timeout: 3000}).catch(() => null);
          if (!entry) findings.push(`${tag}: the Modus menu has no "Mit Hockey Online verbinden"`);
          else {
            const txt = (await entry.innerText()).trim();
            if (txt !== 'Mit Hockey Online verbinden') findings.push(`${tag}: the Modus entry says "${txt}"`);
            const box = await entry.boundingBox();
            if (box.height < MIN - 0.5 || box.width < MIN - 0.5) findings.push(`${tag}: the Modus entry is ${Math.round(box.width)}x${Math.round(box.height)}`);
            if (SHOTS) await page.screenshot({path: path.join(SHOTS, `${w}x${hgt}-modus-menu.png`)});
            current = SCENES.offered;
            await entry.click();
            await page.waitForTimeout(300);
            if (!calls.includes('POST /api/ho/offer/connect {}')) findings.push(`${tag}: the Modus entry did not call connect`);
            if (await page.$('.dialog-gmode')) findings.push(`${tag}: the Modus menu stayed open after "Mit Hockey Online verbinden"`);
          }
        }
        for (const e of errors) findings.push(`${tag}: page error ${e}`);
        await ctx.close();
      }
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
  console.log(`ho connect dialog (#322): ok (${SIZES.map(s => s.join('x')).join(', ')}; pregame and live)`);
}
main().catch(e => { console.error(e); process.exit(1); });
