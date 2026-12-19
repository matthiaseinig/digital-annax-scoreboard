// Touch-size audit of the StadionUhr panel for the Waveshare 10.1" display (1280x800 px on 217x136 mm, 10 mm = 60 px).
// Starts `python -m stadionuhr serve --mock` on a private port, loads every main page and dialog at 1280x800 in the dark
// theme, collects every visible tappable element (button, a, input, select, textarea, [role=button], [role=switch],
// elements with a click or pointerdown listener) and reports
//   - hit areas below the minimum: 70 x 70 px for game-critical controls, 55 x 55 px for all others (at every size, 800x480 and the phones included),
//   - gaps below 8 px between neighbouring tappable controls.
// A checkbox or switch input that is visually hidden is measured by the <label> around it (the label is the hit area).
//
//   node tests/touch_audit.mjs [--shots DIR] [--json] [--only game,light]
// Exit code 1 when there is a violation. Needs playwright (global install) and its chromium (PLAYWRIGHT_BROWSERS_PATH).
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const MIN_CRIT = 70, MIN_OTHER = 55, MIN_GAP = 8;

const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const SHOTS = opt('--shots');
const ONLY = opt('--only') ? new Set(opt('--only').split(',')) : null;
const AS_JSON = args.includes('--json');

function loadPlaywright() {
  for (const p of ['playwright', path.join(process.env.NODE_PATH || '', 'playwright'), '/opt/node22/lib/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (npm i -g playwright)');
}

const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});

// ---- what counts as game-critical (70 px) --------------------------------------------------------------------------
// Whole views: Spiel, Start, Eisdisco, Freier Lauf, Eiskunstlauf and Training (transport, horn); on the trainer phone page the mode
// buttons, transport, stop, volume and the hall light. On the Licht page only the master switch, the scene
// tiles and "Licht aus"; on the penalty page the penalty rows.
// #204: the Auszeit and goalie keys of the Spiel page (.g-tg) are half-height rows and only need the 55 px floor
const CRITICAL = {
  start: ['*'],
  game: ['*'],
  // the game keys at the small sizes (the clock and light keys are 55 px there by design, tests/layout_audit.mjs)
  'game-small': ['.g-score-btn', '.g-pen', '.m-tile', '.btn-penalty', '.g-center-actions .btn', '.musik-stopp', '.startstop'],
  penalties: ['.p-row', '.p-hold', '.g-pen', '.p-min', '.p-plus', '.p-minus'],
  light: ['.master-switch', '.light-cue', '.light-btn', '.light-off'],
  disco: ['.disco-leave', '.g-horn', '.tp-btn', '.tp-play', '.cres', '.musik-stopp'],
  free: ['.disco-leave', '.g-horn', '.tp-btn', '.tp-play', '.cres', '.musik-stopp'],
  figure: ['.disco-leave', '.g-horn', '.tp-btn', '.tp-play', '.cres', '.musik-stopp'],
  training: ['.disco-leave', '.g-horn', '.tp-btn', '.tp-play', '.cres', '.musik-stopp', '.trainer-pair-btn'],
  eismeister: ['.eis-btn', '.g-horn', '.tp-btn', '.tp-play', '.cres', '.device-pair-btn'],
  trainer: ['.tr-mode', '.tp-btn', '.tp-play', '.tr-stop', '.tr-wide', '.tr-picker', '.cres', '.hall-btn'],
};

// ---- the pages and dialogs ----------------------------------------------------------------------------------------
const clickIf = async (page, sel) => { const el = page.locator(sel).first(); if (await el.count()) await el.click(); };
const closeDialogs = async page => { for (let i = 0; i < 4 && (await page.locator('#dialog-root .scrim').count()); i++) { await page.keyboard.press('Escape'); await page.mouse.click(2, 2); await page.waitForTimeout(80); } };

const post = (p, path, body = {}) => p.evaluate(([u, b]) => fetch(u, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}), [path, body]);
const STEPS = [
  {id: 'start', hash: '#start', crit: 'start'},
  // the pregame setup hub (a fresh game is in pregame): exactly one green button, the Einlauf and the setup sheet
  {id: 'pregame', hash: '#game', crit: 'game', noV: true, green: 1},
  {id: 'pregame-countdown', hash: '#game', crit: 'game', noV: true, green: 1, prep: p => post(p, '/api/pregame', {mode: 'countdown'})},
  {id: 'pregame-setup-sheet', hash: '#game', crit: null, open: p => clickIf(p, '.pg-ho'), dialog: true},
  // the mode list exists only in the pregame: before "Spiel beginnen" below
  {id: 'pregame-setup-modes', hash: '#game', crit: null, open: async p => { await clickIf(p, '.pg-ho'); await p.waitForTimeout(150); await clickIf(p, '.pg-sheet-mode .btn'); await p.waitForTimeout(250); }, dialog: true},
  // from here on the game has begun (goals, penalties and timeouts do not exist in pregame)
  {id: 'game', hash: '#game', crit: 'game', noV: true, prep: p => post(p, '/api/pregame/begin')},
  // the docked scorer pad after a goal (1280x800 keeps the pad; the 800x480 button and dialog are in layout_audit.mjs)
  {id: 'game-scorer-pad', hash: '#game', crit: null, prep: p => post(p, '/api/pregame/begin'), open: async p => { await clickIf(p, '.g-home .g-score-plus'); await p.waitForSelector('.sc-dock', {timeout: 3000});
    // the penalty rows lie under the pad and cannot be touched while it is open: not part of this scene
    await p.evaluate(() => document.querySelectorAll('.g-pens > :not(.sc-dock)').forEach(e => { e.style.visibility = 'hidden'; })); }},
  // #204: the goalie sheet, and a running timeout with an empty net (the Auszeit and goalie keys need 55 px, see CRITICAL)
  {id: 'game-timeout-empty', hash: '#game', crit: 'game', noV: true, prep: async p => { await post(p, '/api/pregame/begin'); await post(p, '/api/goalie', {team: 'home', action: 'empty', elapsed: 5}); await post(p, '/api/timeout', {team: 'guest'}); }},
  {id: 'game-goalie-sheet', hash: '#game', crit: null, prep: async p => { await post(p, '/api/timeout/cancel'); }, open: p => clickIf(p, '.g-gk'), dialog: true},
  {id: 'game-penalty-dialog', hash: '#game', crit: null, open: p => clickIf(p, '.g-penalty'), dialog: true},
  {id: 'game-clock-dialog', hash: '#game', crit: null, open: p => clickIf(p, '.tk-clock-btn'), dialog: true},
  {id: 'game-penalty-edit-dialog', hash: '#game', crit: null, dialog: true,
    prep: p => p.evaluate(() => fetch('/api/penalty/add', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({team: 'home', minutes: 2, number: 7, double: false})})),
    open: async p => { await p.waitForSelector('.g-pen.on'); await p.locator('.g-pen.on').first().click(); }},
  {id: 'mode-osk-keyboard', hash: '#mode', crit: null, dialog: true, root: '.osk-full',
    prep: p => p.evaluate(() => localStorage.setItem('stadionuhr.panel.osk', '"on"')),
    open: async p => { await p.locator('.team-fields input').first().click(); await p.waitForSelector('.osk-full'); },
    after: async p => { await p.keyboard.press('Escape'); await p.evaluate(() => localStorage.setItem('stadionuhr.panel.osk', '"off"')); }},
  {id: 'mode-team-pick-dialog', hash: '#mode', crit: null, open: p => clickIf(p, '.team-pick'), dialog: true},
  {id: 'mode-color-dialog', hash: '#mode', crit: null, open: p => clickIf(p, '.team-color-btn'), dialog: true},
  {id: 'mode-crest-dialog', hash: '#mode', crit: null, open: p => clickIf(p, 'button:has-text("Wappen wählen")'), dialog: true},
  {id: 'start-variants-dialog', hash: '#start', crit: null, open: p => clickIf(p, '.tile-chip'), dialog: true},
  {id: 'start-own-time-dialog', hash: '#start', crit: null, open: async p => { await clickIf(p, '.training-own'); await p.waitForSelector('.dialog-train-own', {timeout: 3000}); }, dialog: true},
  // with a game on the board: the switch and both hold buttons (in the bar, or up to 900 px in the Start header)
  {id: 'shutdown-dialog', hash: '#start', crit: null, open: async p => { await clickIf(p, '.shutdown-btn:visible'); await p.waitForSelector('.dialog-shutdown .hold-btn', {timeout: 3000}); }, dialog: true},
  {id: 'sound-library-dialog', hash: '#sound', crit: null, open: p => clickIf(p, 'button:has-text("Aus der Bibliothek")'), dialog: true},
  {id: 'sound-picker-sheet', hash: '#sound', crit: null, open: async p => { await clickIf(p, '.music-cols .pl-picker'); await p.waitForSelector('.pl-sheet-row', {timeout: 3000}); }, dialog: true},
  {id: 'sound-playlists-dialog', hash: '#sound', crit: null, open: async p => { await clickIf(p, '.music-cols .pl-picker'); await clickIf(p, '.pl-sheet-foot button'); }, dialog: true},
  {id: 'game-confirm-dialog', hash: '#game', crit: null, open: p => clickIf(p, '.g-period'), dialog: true},
  {id: 'penalties', hash: '#penalties', crit: 'penalties', noV: true},
  {id: 'sound', hash: '#sound', crit: null},
  {id: 'light', hash: '#light', crit: 'light'},
  {id: 'mode', hash: '#mode', crit: null},
  {id: 'more', hash: '#more', crit: null},
  {id: 'board', hash: '#board', crit: null},
  {id: 'custom', hash: '#custom', crit: null},
  {id: 'disco', hash: '#disco', crit: 'disco', prep: p => p.evaluate(() => fetch('/api/disco', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({active: true, kind: 'disco'})}))},
  {id: 'free', hash: '#free', crit: 'free', prep: p => p.evaluate(() => fetch('/api/disco', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({active: true, kind: 'free'})}))},
  {id: 'figure', hash: '#figure', crit: 'figure', prep: p => p.evaluate(() => fetch('/api/disco', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({active: true, kind: 'figure'})}))},
  {id: 'training', hash: '#training', crit: 'training', prep: p => p.evaluate(() => fetch('/api/disco', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({active: true, kind: 'training'})}))},
  {id: 'training-pair-dialog', hash: '#training', crit: null, open: p => clickIf(p, '.trainer-pair-btn'), dialog: true},
  // the Eismeister page (issue #66) under the top bar, "Gerät koppeln" with its choice and the Eismeister code
  {id: 'eismeister', hash: '#eismeister', crit: 'eismeister'},
  {id: 'eismeister-pair-choice-dialog', hash: '#eismeister', crit: null, open: p => clickIf(p, '.device-pair-btn'), dialog: true},
  {id: 'eismeister-pair-pin-dialog', hash: '#eismeister', crit: null, open: async p => { await clickIf(p, '.device-pair-btn'); await p.waitForTimeout(250); await clickIf(p, '.pair-eismeister'); await p.waitForSelector('.pin-pad', {timeout: 3000}); }, dialog: true},
  {id: 'eismeister-pair-qr-dialog', hash: '#eismeister', crit: null, admin: true, open: async p => { await clickIf(p, '.device-pair-btn'); await p.waitForTimeout(250); await clickIf(p, '.pair-eismeister'); await p.waitForSelector('.tpair-qr svg', {timeout: 3000}); }, dialog: true},
  {id: 'admin-pin', hash: '#admin', crit: null},
  {id: 'admin', hash: '#admin', crit: null, admin: true},
  ...['remote', 'lab', 'commands', 'experimental', 'light', 'sounds', 'system', 'network'].map(n => ({id: 'admin-' + n, hash: '#admin/' + n, crit: null, admin: true})),
  // every tab of Admin > Sounds (#183), and the add-songs sheet
  ...['events', 'output', 'library', 'tools'].map(k => ({id: 'admin-sounds-' + k, hash: '#admin/sounds', crit: null, admin: true, open: p => clickIf(p, `.sd-tabs [data-tab="${k}"]`)})),
  {id: 'admin-sounds-edit-mode', hash: '#admin/sounds', crit: null, admin: true, open: async p => { await clickIf(p, '.sd-tabs [data-tab="playlists"]'); await p.waitForTimeout(200); await clickIf(p, '.sa-pl-item'); await clickIf(p, '.pl-edit'); await p.waitForTimeout(200); }},
  {id: 'admin-sounds-event-picker', hash: '#admin/sounds', crit: null, admin: true, open: async p => { await clickIf(p, '.sd-tabs [data-tab="events"]'); await p.waitForTimeout(300); await clickIf(p, '.ev-picker'); await p.waitForSelector('.pl-sheet', {timeout: 3000}); }, dialog: true},
  {id: 'admin-sounds-add-dialog', hash: '#admin/sounds', crit: null, admin: true, open: async p => { await clickIf(p, '.sd-tabs [data-tab="playlists"]'); await p.waitForTimeout(200); await clickIf(p, '.sa-pl-item'); await clickIf(p, '.sa-pl-tools .btn-blue'); await p.waitForSelector('.dialog-sa-add', {timeout: 3000}); }, dialog: true},
];

// ---- collector, runs in the page ------------------------------------------------------------------------------------
const COLLECT = ({critSel, dialogOnly, min, noVScroll, rootSel, green}) => {
  const SEL = 'button, a[href], a, input, select, textarea, [role=button], [role=switch], [role=tab], [tabindex]:not([tabindex="-1"]), [data-tap]';
  // a phone (issue #74): portrait up to 600 px wide, or landscape up to 430 px high. The three relaxations below apply only there.
  const phone = matchMedia('(max-width: 600px) and (orientation: portrait), (orientation: landscape) and (max-height: 430px)').matches;
  const root = dialogOnly ? document.querySelector(rootSel || '#dialog-root .scrim:last-of-type .dialog') : document;
  if (!root) return [];
  const all = new Set([...root.querySelectorAll(SEL), ...[...root.querySelectorAll('*')].filter(e => e.__tap)]);
  if (!dialogOnly) {   // the tab bar and the toast live outside #view; the dialog layer belongs to the dialog steps
    for (const e of [...all]) if (e.closest('#dialog-root')) all.delete(e);
  }
  const out = [];
  const desc = e => {
    const id = e.id ? '#' + e.id : '';
    const cls = [...e.classList].slice(0, 3).map(c => '.' + c).join('');
    const txt = (e.getAttribute('aria-label') || e.textContent || e.value || '').trim().replace(/\s+/g, ' ').slice(0, 28);
    return `${e.tagName.toLowerCase()}${id}${cls}${txt ? ' "' + txt + '"' : ''}`;
  };
  const hidden = e => {
    for (let n = e; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden) return true;
    }
    return false;
  };
  for (let e of all) {
    if (hidden(e)) continue;
    // an invisible form control is measured by the label that carries it
    let target = e;
    if (e.tagName === 'INPUT' && /checkbox|radio/.test(e.type)) {
      const lab = e.closest('label') || (e.id && document.querySelector(`label[for="${e.id}"]`));
      if (lab) target = lab;
    }
    if (target !== e && all.has(target)) continue;
    const r = target.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.right < 0 || r.bottom < 0 || r.left > innerWidth || r.top > innerHeight) {
      // off screen: only count when it lives in a scrolling page (it is reached by scrolling), keep its size
      if (!target.closest('.page-scroll, .dialog-body, [style*="overflow"]')) continue;
    }
    const cs = getComputedStyle(target);
    if (cs.pointerEvents === 'none') continue;
    if (phone && target.matches('.tk-clock-btn')) continue;   // phone (#204): the clock face is one big button under the light and Spiel/Verlauf buttons by design (layout_audit.mjs skips it too); at 800x480 it is a key of at least 55 px (#212)
    // EXCEPTION (owner decision 2026-11-27, issue #105): HUPE in the top bar is NOT game-critical (70 px); it has the bar's one button size like the volume
    // button next to it (at least MIN_OTHER, 55 px). Only that one button: the horn keys on the pages (.g-horn in #view) stay game-critical.
    const topHorn = target.matches('#tabbar .g-horn');
    const critical = !topHorn && (!!critSel && critSel.some(s => s === '*' ? !!target.closest('#view') && !target.closest('.g-tg') : target.matches(s) || !!target.closest(s)));
    out.push({el: desc(target), x: r.left, y: r.top, w: r.width, h: r.height, critical, node: target, disabled: !!target.disabled});
  }
  // overlap and gap: bounding boxes of two tappables that are neither nested nor at least `gap` apart
  const res = out.map((o, i) => ({...o, i}));
  const gaps = [];
  // a sticky bottom bar on a phone (START, "Spiel beginnen", "Zurück", issue #74) lies over what scrolls under it; layout_audit.mjs checks that every control scrolls clear of it
  const stuck = e => { for (let n = e; n && n !== document.documentElement; n = n.parentElement) { const o = getComputedStyle(n); if (o.position === 'sticky' && o.bottom !== 'auto') return n; } return null; };
  for (const r of res) r.stuck = phone ? stuck(r.node) : null;   // phone only: the sticky bars exist only in the phone blocks of panel.css
  // two controls in different scroll boxes are compared by what is on screen (a row scrolled out of a list does not lie on the field below it)
  const clipOf = e => { for (let n = e.parentElement; n && n !== document.documentElement; n = n.parentElement) { const o = getComputedStyle(n); if (/hidden|clip|auto|scroll/.test(o.overflowX + o.overflowY)) return n; } return null; };
  const visibleOf = r => {
    let left = r.x, top = r.y, right = r.x + r.w, bottom = r.y + r.h;
    for (let n = r.node.parentElement; n && n !== document.documentElement; n = n.parentElement) {
      const o = getComputedStyle(n);
      if (/hidden|clip|auto|scroll/.test(o.overflowX + o.overflowY)) { const p = n.getBoundingClientRect(); left = Math.max(left, p.left); top = Math.max(top, p.top); right = Math.min(right, p.right); bottom = Math.min(bottom, p.bottom); }
    }
    return {x: left, y: top, w: right - left, h: bottom - top};
  };
  for (const r of res) { r.clip = clipOf(r.node); r.vis = visibleOf(r); }
  for (let i = 0; i < res.length; i++) {
    for (let j = i + 1; j < res.length; j++) {
      const a = res[i], b = res[j];
      if (a.node.contains(b.node) || b.node.contains(a.node)) continue;
      if (a.stuck !== b.stuck) continue;
      const [ra, rb] = !phone || a.clip === b.clip ? [a, b] : [a.vis, b.vis];
      if (ra.w <= 0 || ra.h <= 0 || rb.w <= 0 || rb.h <= 0) continue;
      const dx = Math.max(rb.x - (ra.x + ra.w), ra.x - (rb.x + rb.w));
      const dy = Math.max(rb.y - (ra.y + ra.h), ra.y - (rb.y + rb.h));
      const d = Math.max(dx, dy);   // negative: overlap in both axes
      if (phone && a.clip !== b.clip && d >= 0) continue;   // phone only (the kiosk keeps the plain 8 px rule between any two controls): the 8 px rule is for neighbours in the same scroll box; across boxes only an overlap of what is on screen counts
      // a small control layered on a big surface (Varianten chip on its tile, Licht buttons on the clock face, Zurück on
      // the board) is on purpose: the top one wins the tap. Such a pair is not a neighbour pair.
      const big = Math.max(a.w * a.h, b.w * b.h), small = Math.min(a.w * a.h, b.w * b.h);
      if (d < 0 && big >= 4 * small) continue;
      if (a.node.matches('.board-view') || b.node.matches('.board-view')) continue;   // the board is a surface under the top bar (issue #67), not a neighbour control
      if (d < min.gap - 0.01 && !(dx > 0 && dy > 0 && Math.hypot(dx, dy) >= min.gap)) gaps.push({a: a.el, b: b.el, gap: Math.round(d * 10) / 10});
    }
  }
  // layout: no horizontal scroll anywhere; the Spiel page (and Strafen) fit without vertical scroll
  const pg = document.querySelector('#view > .page');
  const layout = [];
  if (document.documentElement.scrollWidth > innerWidth + 1) layout.push('horizontal scroll of the document');
  if (pg && pg.scrollWidth > pg.clientWidth + 1) {
    const wide = [...pg.querySelectorAll('*')].filter(e => e.getClientRects().length && e.getBoundingClientRect().right > pg.getBoundingClientRect().right + 1).slice(0, 3).map(desc);
    layout.push(`horizontal scroll of the page (${pg.scrollWidth} > ${pg.clientWidth})${wide.length ? ': ' + wide.join(' | ') : ''}`);
  }
  if (!dialogOnly && pg && noVScroll && pg.scrollHeight > pg.clientHeight + 1) layout.push(`vertical scroll of the page (${pg.scrollHeight} > ${pg.clientHeight})`);
  // green buttons (owner feedback: too many green start buttons): the page may have at most `green` of them
  if (green) {
    const rgb = css => [...css.matchAll(/rgba?\(([^)]+)\)|color\(srgb ([^)]+)\)/g)].map(m => (m[1] ? m[1].split(/[ ,\/]+/).slice(0, 3).map(Number) : m[2].split(/[ \/]+/).slice(0, 3).map(x => Number(x) * 255)));
    const greens = [...document.querySelectorAll('#view button')].filter(b => {
      if (hidden(b)) return false;
      const cs = getComputedStyle(b);
      return rgb(cs.backgroundImage + ' ' + cs.backgroundColor).some(([r, g, bl]) => g > 90 && g > r + 40 && g > bl + 40);
    });
    if (greens.length > green) layout.push(`${greens.length} green buttons (at most ${green}): ${greens.map(desc).join(' | ')}`);
  }
  return {items: res.map(({node, i, stuck, clip, vis, ...o}) => o), gaps, layout};
};

async function waitPort(port, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { const r = await fetch(`http://127.0.0.1:${port}/api/session`); if (r.status < 500) return; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not start');
}

// Seeds the mock server with a few tiny sounds and puts them in the Eisdisco and Freier Lauf playlists, so the playlist
// rows (up, down, delete) exist on the pages. Returns nothing; a failure only means fewer rows are audited.
function wav() {
  const n = 4000, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22); b.writeUInt32LE(8000, 24); b.writeUInt32LE(16000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34);
  b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.floor(i / 20) % 2 ? 3000 : -3000, 44 + i * 2);
  return b;
}
async function seed(base) {
  const un = await fetch(base + '/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})});
  const cookie = (un.headers.get('set-cookie') || '').split(';')[0];
  const H = {Cookie: cookie};
  const form = new FormData();
  for (const n of ['Eins', 'Zwei', 'Drei']) form.append('files', new Blob([wav()], {type: 'audio/wav'}), n + '.wav');
  const up = await (await fetch(base + '/api/sound/library/upload', {method: 'POST', headers: H, body: form})).json();
  const ids = (up.added || []).map(x => x.id);
  for (const pid of ['eisdisco', 'freierlauf', 'eiskunstlauf', 'training']) {
    await fetch(base + '/api/sound/playlists/' + pid, {method: 'PUT', headers: {...H, 'Content-Type': 'application/json'}, body: JSON.stringify({add_sound_ids: ids})});
  }
  // a list of its own (the trainer page's "Meine Playlists": an operator sees every list but the modes' own ones)
  const mine = await (await fetch(base + '/api/sound/playlists', {method: 'POST', headers: {...H, 'Content-Type': 'application/json'}, body: JSON.stringify({name: 'Eigene Liste'})})).json();
  await fetch(base + '/api/sound/playlists/' + mine.id, {method: 'PUT', headers: {...H, 'Content-Type': 'application/json'}, body: JSON.stringify({add_sound_ids: ids.slice(0, 2)})});
}

const round = n => Math.round(n);

// one measured page or dialog into the report
const INIT = () => {
  try { localStorage.setItem('stadionuhr.panel.theme', '"dark"'); localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ }
  const add = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, fn, o) {
    if ((type === 'click' || type === 'pointerdown' || type === 'pointerup') && this instanceof Element && !(this.tagName === 'DIV' && this.id === 'dialog-root')) this.__tap = true;
    return add.call(this, type, fn, o);
  };
};
async function main() {
  const {chromium} = loadPlaywright();
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-touch-data-'));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
  let srvErr = '';
  srv.stderr.on('data', d => { srvErr += d; });
  let browser;
  const report = {pages: [], total: 0};
  const record = async (pg, st) => {
    const r = await pg.evaluate(COLLECT, {critSel: CRITICAL[st.crit] || null, dialogOnly: !!st.dialog, min: {gap: MIN_GAP}, rootSel: st.root || null, noVScroll: !!st.noV || st.id === 'game', green: st.green || 0});
    if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await pg.screenshot({path: path.join(SHOTS, st.id + '.png')}); }
    if (st.after) await st.after(pg);
    const items = r.items || [], gaps = r.gaps || [], layout = r.layout || [];
    const crit = MIN_CRIT;   // game-critical controls are 70 px at every size, phones in landscape included
    const small = items.filter(i => i.w < (i.critical ? crit : MIN_OTHER) - 0.5 || i.h < (i.critical ? crit : MIN_OTHER) - 0.5);
    // the tab bar is part of every page (not of dialogs): audited once, on the first page step
    report.pages.push({id: st.id, tappables: items.length, layout, small: small.map(i => ({el: i.el, w: round(i.w), h: round(i.h), need: i.critical ? crit : MIN_OTHER})), gaps});
  };
  try {
    await waitPort(port);
    await seed(`http://127.0.0.1:${port}`).catch(e => console.error('seed failed:', e.message));
    browser = await chromium.launch();
    const ctx = await browser.newContext({viewport: {width: 1280, height: 800}, colorScheme: 'dark', hasTouch: true});
    await ctx.addInitScript(INIT);
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    await page.goto(`http://127.0.0.1:${port}/panel`);
    await page.waitForSelector('#app[data-role="operator"], #app[data-role="admin"]', {timeout: 15000}).catch(() => {});
    const runSteps = async (pg, steps, suffix = '') => {
      let unlocked = false;
      for (const st0 of steps) {
        const st = {...st0, id: st0.id + suffix};
        if (ONLY && ![...ONLY].some(o => st.id === o || st.id.startsWith(o))) continue;
        if (st.admin && !unlocked) {
          await pg.evaluate(() => fetch('/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})}));
          unlocked = true;
          await pg.reload();   // the role is read at boot
          await pg.waitForSelector('#app[data-role="admin"]', {timeout: 15000}).catch(() => {});
        }
        await closeDialogs(pg);
        if (st.prep) await st.prep(pg);
        await pg.evaluate(h => { if (location.hash === h) location.hash = '#more'; }, st.hash);   // force a fresh mount
        await pg.waitForTimeout(60);
        await pg.evaluate(h => { location.hash = h; }, st.hash);
        await pg.waitForTimeout(450);
        if (st.open) { await st.open(pg); await pg.waitForTimeout(350); }
        await record(pg, st);
      }
    };
    await runSteps(page, STEPS);
    // phones (issue #74): the same pages and dialogs at the four phone sizes; a phone page may scroll, so no "fits without scrolling" rule.
    // The Eismeister page (its own lane), the on-screen keyboard (the phone uses its own) and the docked scorer pad (a 1280x800 element) are not part of it
    const PHONE_STEPS = STEPS.filter(st => !/^eismeister|^mode-osk-keyboard|^game-scorer-pad/.test(st.id)).map(st => ({...st, noV: false}));
    for (const size of [{w: 360, h: 740}, {w: 390, h: 844}, {w: 412, h: 915}, {w: 844, h: 390}]) {
      const pctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: true});
      await pctx.addInitScript(INIT);
      const pp = await pctx.newPage();
      pp.on('pageerror', e => errors.push(String(e)));
      await pp.goto(`http://127.0.0.1:${port}/panel`);
      await pp.waitForSelector('#app[data-role="operator"], #app[data-role="admin"]', {timeout: 15000}).catch(() => {});
      await post(pp, '/api/reset');   // the desktop pass left a game running: the pregame steps need a fresh one
      await runSteps(pp, PHONE_STEPS, `-${size.w}x${size.h}`);
      await pctx.close();
    }
    // #204: the Spiel page and the goalie sheet at the two small landscape sizes (800x480 kiosk, 740x360 phone)
    for (const size of [{w: 800, h: 480}, {w: 740, h: 360}]) {
      const sctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: size.w < 800});
      await sctx.addInitScript(INIT);
      const sp = await sctx.newPage();
      sp.on('pageerror', e => errors.push(String(e)));
      await sp.goto(`http://127.0.0.1:${port}/panel`);
      await sp.waitForSelector('#app[data-role="operator"], #app[data-role="admin"]', {timeout: 15000}).catch(() => {});
      await post(sp, '/api/reset');
      await runSteps(sp, STEPS.filter(st => /^game$|^game-timeout-empty$|^game-goalie-sheet$/.test(st.id)).map(st => ({...st, crit: st.crit === 'game' ? 'game-small' : st.crit, noV: size.w < 800 ? false : st.noV})), `-${size.w}x${size.h}`);
      await sctx.close();
    }
    // the trainer phone page (/trainer, issue #29) on a portrait phone and the 800x480 fallback; run as localhost, so as operator
    const TRAINER_STEPS = [
      {id: 'trainer', crit: 'trainer'},
      {id: 'trainer-edit', crit: 'trainer', open: p => clickIf(p, '.tr-edit')},
      {id: 'trainer-add-dialog', crit: null, dialog: true, open: async p => { await clickIf(p, '.tr-edit'); await p.waitForTimeout(150); await clickIf(p, '.tr-editor .tr-wide'); }},
    ];
    for (const size of [{w: 360, h: 740}, {w: 390, h: 844}, {w: 412, h: 915}, {w: 844, h: 390}, {w: 800, h: 480}]) {
      const tctx = await browser.newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: size.w < 500});
      await tctx.addInitScript(INIT);
      const tp = await tctx.newPage();
      tp.on('pageerror', e => errors.push(String(e)));
      for (const st of TRAINER_STEPS) {
        const id = `${st.id}-${size.w}x${size.h}`;
        if (ONLY && ![...ONLY].some(o => id === o || id.startsWith(o))) continue;
        await post(page, '/api/disco', {active: true, kind: 'training'}).catch(() => {});
        await tp.goto(`http://127.0.0.1:${port}/trainer`);
        await tp.waitForSelector('.page-trainer .tr-mode', {timeout: 15000}).catch(() => {});
        await tp.waitForTimeout(700);
        if (st.open) { await st.open(tp); await tp.waitForTimeout(350); }
        await record(tp, {...st, id});
      }
      await tctx.close();
    }
    if (errors.length) report.pageErrors = errors;
  } finally {
    if (browser) await browser.close().catch(() => {});
    srv.kill('SIGTERM');
    await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
    fs.rmSync(data, {recursive: true, force: true});
  }
  report.total = report.pages.reduce((n, p) => n + p.small.length + p.gaps.length + p.layout.length, 0);
  if (AS_JSON) { console.log(JSON.stringify(report, null, 1)); }
  else {
    for (const p of report.pages) {
      console.log(`${p.id}: ${p.tappables} tappable, ${p.small.length} too small, ${p.gaps.length} gaps < ${MIN_GAP} px, ${p.layout.length} layout`);
      for (const l of p.layout) console.log(`   LAYOUT ${l}`);
      for (const s of p.small) console.log(`   SIZE ${s.w}x${s.h} (need ${s.need}) ${s.el}`);
      for (const g of p.gaps) console.log(`   GAP ${g.gap} px: ${g.a}  <->  ${g.b}`);
    }
    if (report.pageErrors) console.log('page errors:', report.pageErrors.join(' | '));
    console.log(`TOTAL violations: ${report.total}`);
  }
  if (report.total && !AS_JSON) process.exitCode = 1;
  else if (AS_JSON) process.exitCode = report.total ? 1 : 0;
  if (srvErr && /Traceback/.test(srvErr)) console.error(srvErr.slice(-800));
}
main().catch(e => { console.error(e); process.exit(2); });
