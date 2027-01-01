// Geometry audit of the panel pages (DESIGN-PANEL 3.2, touch sizes of tests/touch_audit.mjs): the pregame hub in every
// combination of Eisplan card, colour clash bar and warm-up countdown, the Start tiles, the Spiel page, the Licht and Modus
// pages, Admin > System, the Training page (with its "Trainer-Handy koppeln" button) and the Eismeister page (under the top bar, on phones and on the landscape sizes), and the
// trainer phone page /trainer (issue #29) at 360x740 and 800x480 (also with a playlist open for editing), the Spiel page under the Uebung and TESTSPIEL band, the Verlauf view,
// the HockeyOnline sheet (its relay card unpaired and paired, nothing under the fixed "Schliessen" footer) and the relay
// status chip in the tab bar (never over a tab, the time or the clock digits), also together with each warning chip ("TX aus", "Keine Verbindung") at 1280x800, 1024x600, 960x540, 901x600, 800x480 and 360x740 (the tabs are never narrower than their content, 55 px at least). At every size: no two controls overlap, at least 8 px between
// controls, nothing is cut off by a box that cannot scroll, and the pregame "Spiel beginnen" and "Spiel einrichten" row are
// in the window without scrolling and never cover each other. The game-critical controls of the pregame hub (teams, Uhrzeit /
// Countdown, setup row, "Spiel beginnen") and of the Spiel page (goal keys, both penalty rows, Auszeit, Strafe, the centre row,
// Play/Pause, START; also running and in a timeout) are whole and at 70 px without scrolling, at 1280x800 and 800x480 (CRIT_FULL). Starts `python -m stadionuhr serve --mock` on a private port
// (or uses --url). Also the top bar rule (issue #67, docs/DESIGN-PANEL.md 3): every route of app.js (read from its source) at
// 1280x800, 800x480 and 390x844 has the bar, whole, inside the window and not covered (Home, the tabs, volume, hall light, HUPE and the
// clock; a viewer, from /panel?mock=1&role=viewer, only the clock and no operator control), and the warning chip's aria-label follows it.
//
//   node tests/layout_audit.mjs [--url http://127.0.0.1:PORT] [--json] [--shots DIR] [--part NAME]
// --part: one of PARTS (tests/test_testgame.py runs each as its own test, the whole audit takes longer than one test may, #519);
// without it every part runs. The browser's date is TODAY in every part, so the Eisplan shows the same games on any day (#561).
// Exit code 1 on a finding. Needs playwright (NODE_PATH) and its chromium. The python of the server: $PYTHON, else "python".
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {post, postTo} from './guard_answer.mjs';
import {drainPipes} from './drain_pipes.mjs';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const AS_JSON = args.includes('--json');
const SHOTS = opt('--shots');
const MIN_GAP = 8, MIN_CRIT = 70, MIN_OTHER = 55;
const A = 'A';   // a size token: 70 px on the 1280x800 target, 55 px on the 800x480 fallback
// a day with a full Eisplan ahead: the Start page's Eisplan column shows tomorrow's games with their long team lines (#561)
const TODAY = '2026-12-27T12:00:00+01:00';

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

async function waitUp(base, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { const r = await fetch(`${base}/api/session`); if (r.status < 500) return; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 200));
  }
  throw new Error('server did not start');
}

const go = async (page, hash) => {
  await page.evaluate(h => { if (location.hash === h) location.hash = '#more'; }, hash);
  await page.waitForTimeout(80);
  await page.evaluate(h => { location.hash = h; }, hash);
  await page.waitForTimeout(700);
};

// ---- the measurement, runs in the page ------------------------------------------------------------------------------
// opts: root (selector, default #view), min (minimum size of a control: {sel: px}), fit (selectors whose text must fit its box),
//       must (selectors that must be inside the window with the page at scroll 0), visible ({selector: px}: at least one match
//       shows a full box of that height without scrolling), noOverlapOnly (skip the 8 px rule)
const MEASURE = ({root, sizes, fit, must, visible, minGap}) => {
  const SEL = 'button, a[href], input, select, textarea, [role=button], [role=switch], [role=tab], [data-tap]';
  const scope = document.querySelector(root || '#view');
  const out = {controls: 0, digitsCovered: [], overlaps: [], gaps: [], cut: [], small: [], textCut: [], notInWindow: [], metrics: {}};
  if (!scope) { out.cut.push('root not found: ' + root); return out; }
  const desc = e => {
    const cls = [...e.classList].slice(0, 2).map(c => '.' + c).join('');
    const txt = (e.getAttribute('aria-label') || e.textContent || e.value || '').trim().replace(/\s+/g, ' ').slice(0, 24);
    return `${e.tagName.toLowerCase()}${cls}${txt ? ' "' + txt + '"' : ''}`;
  };
  // not rendered: display none, hidden, or inside a closed <details> (its content keeps a box in Chrome but is not painted nor hit)
  const hidden = e => { for (let n = e; n && n.nodeType === 1; n = n.parentElement) { const cs = getComputedStyle(n); if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden || cs.contentVisibility === 'hidden' || (n.tagName === 'DETAILS' && !n.open && !(e.closest('summary') && e.closest('details') === n))) return true; } return false; };
  const W = innerWidth, H = innerHeight;
  const items = [];
  for (const e of scope.querySelectorAll(SEL)) {
    if (hidden(e)) continue;
    let t = e;
    if (e.tagName === 'INPUT' && /checkbox|radio/.test(e.type)) { const lab = e.closest('label'); if (lab) t = lab; }
    if (items.some(i => i.node === t)) continue;
    // by design: the clock face is one big button under the clock-set and light buttons in the corners of its card
    if (t.matches('.tk-clock-btn')) continue;
    const r = t.getBoundingClientRect();
    if (!r.width || !r.height || getComputedStyle(t).pointerEvents === 'none') continue;
    items.push({node: t, el: desc(t), r});
  }
  out.controls = items.length;
  // the box that clips a control (overflow other than visible), nearest first: scrolled to 0, so a control below the fold is clipped, not "overlapping"
  const clipOf = e => { for (let n = e.parentElement; n && n !== document.documentElement; n = n.parentElement) { const o = getComputedStyle(n); if (/hidden|clip|auto|scroll/.test(o.overflowX + o.overflowY)) return n; } return null; };
  const visibleRect = i => {
    let {left, top, right, bottom} = i.r;
    for (let n = i.node.parentElement; n && n !== document.documentElement; n = n.parentElement) {
      const o = getComputedStyle(n);
      if (/hidden|clip|auto|scroll/.test(o.overflowX + o.overflowY)) { const p = n.getBoundingClientRect(); left = Math.max(left, p.left); top = Math.max(top, p.top); right = Math.min(right, p.right); bottom = Math.min(bottom, p.bottom); }
    }
    return {left, top, right, bottom, w: right - left, h: bottom - top};
  };
  // a sticky bottom bar (START, "Spiel beginnen", "Zurueck" on a phone, issue #74) lies over what scrolls under it; REACH checks that every control can be scrolled clear of it
  const stuck = e => { for (let n = e; n && n !== document.documentElement; n = n.parentElement) { const o = getComputedStyle(n); if (o.position === 'sticky' && o.bottom !== 'auto') return n; } return null; };
  for (const i of items) { i.clip = clipOf(i.node); i.v = visibleRect(i); i.stuck = stuck(i.node); }
  for (let a = 0; a < items.length; a++) for (let b = a + 1; b < items.length; b++) {
    const A = items[a], B = items[b];
    if (A.node.contains(B.node) || B.node.contains(A.node)) continue;
    if (A.stuck !== B.stuck) continue;
    // the "Varianten" chip lies in the corner of its own tile by design
    const cell = A.node.closest('.tile-cell');
    if (cell && cell === B.node.closest('.tile-cell')) continue;
    // overlap of what is on screen
    const ox = Math.min(A.v.right, B.v.right) - Math.max(A.v.left, B.v.left), oy = Math.min(A.v.bottom, B.v.bottom) - Math.max(A.v.top, B.v.top);
    if (A.v.w > 0 && A.v.h > 0 && B.v.w > 0 && B.v.h > 0 && ox > 1 && oy > 1) out.overlaps.push({a: A.el, b: B.el, px: `${Math.round(ox)}x${Math.round(oy)}`});
    // the 8 px rule between controls that lie in the same scroll box (or in none)
    if (A.clip !== B.clip) continue;
    // a sticky footer (the HockeyOnline sheet) lies over the content that scrolls under it: its distance to that content is not a gap
    if (A.node.closest('.dialog-actions') !== B.node.closest('.dialog-actions') && [A, B].some(i => { const f = i.node.closest('.dialog-actions'); return f && getComputedStyle(f).position === 'sticky'; })) continue;
    const dx = Math.max(B.r.left - A.r.right, A.r.left - B.r.right), dy = Math.max(B.r.top - A.r.bottom, A.r.top - B.r.bottom);
    const d = Math.max(dx, dy);
    if (d < minGap - 0.01 && d >= -1 && !(dx > 0 && dy > 0 && Math.hypot(dx, dy) >= minGap)) out.gaps.push({a: A.el, b: B.el, gap: Math.round(d * 10) / 10});
  }
  // the clock digits are never covered: their bounding box (the minutes, separator and seconds boxes) meets no control
  for (const f of scope.querySelectorAll('.cf')) {
    if (hidden(f)) continue;
    const parts = [...f.children].map(k => k.getBoundingClientRect()).filter(r => r.width > 0 && r.height > 0);
    if (!parts.length) continue;
    const D = {left: Math.min(...parts.map(r => r.left)), top: Math.min(...parts.map(r => r.top)), right: Math.max(...parts.map(r => r.right)), bottom: Math.max(...parts.map(r => r.bottom))};
    const V = visibleRect({node: f, r: D});   // what of the digits is on screen (a scroll box may clip them)
    if (V.w <= 0 || V.h <= 0) continue;
    out.metrics['digits'] = `${Math.round(D.left)},${Math.round(D.top)} to ${Math.round(D.right)},${Math.round(D.bottom)}`;
    for (const i of items) {
      if (i.node.contains(f) || f.contains(i.node)) continue;
      const ox = Math.min(V.right, i.v.right) - Math.max(V.left, i.v.left), oy = Math.min(V.bottom, i.v.bottom) - Math.max(V.top, i.v.top);
      if (i.v.w > 0 && i.v.h > 0 && ox > 0 && oy > 0) out.digitsCovered.push({el: i.el, px: `${Math.round(ox)}x${Math.round(oy)}`});
    }
  }
  // cut off: a control whose box is cut by an ancestor that does not scroll
  for (const i of items) {
    for (let n = i.node.parentElement; n && n !== document.documentElement; n = n.parentElement) {
      const o = getComputedStyle(n);
      const scrolls = /auto|scroll/.test(o.overflowY) && n.scrollHeight > n.clientHeight + 1;
      if (/hidden|clip/.test(o.overflowX + o.overflowY) && !/auto|scroll/.test(o.overflowY)) {
        const p = n.getBoundingClientRect();
        if (i.r.bottom > p.bottom + 1 || i.r.top < p.top - 1 || i.r.right > p.right + 1 || i.r.left < p.left - 1) out.cut.push({el: i.el, by: desc(n)});
      }
      if (scrolls) break;
    }
    if (i.r.right > W + 1 || i.r.left < -1) out.cut.push({el: i.el, by: 'window (x ' + Math.round(i.r.left) + '..' + Math.round(i.r.right) + ')'});
  }
  for (const [sel, px] of Object.entries(sizes || {})) {
    for (const e of scope.querySelectorAll(sel)) {
      if (hidden(e)) continue;
      const r = e.getBoundingClientRect();
      out.metrics[sel] = `${Math.round(r.width)}x${Math.round(r.height)}`;
      if (r.width < px - 0.5 || r.height < px - 0.5) out.small.push({el: desc(e), w: Math.round(r.width), h: Math.round(r.height), need: px});
    }
  }
  for (const sel of fit || []) for (const e of scope.querySelectorAll(sel)) {
    if (hidden(e)) continue;
    if (sel === '.tile') {   // a tile's decoration (the Eisdisco flow) may stick out; its text may not
      const b = e.getBoundingClientRect();
      for (const k of e.querySelectorAll('.tile-head, .tile-kicker, .tile-text')) { const r = k.getBoundingClientRect(); if (r.bottom > b.bottom + 1 || r.right > b.right + 1) out.textCut.push({el: desc(e), sw: Math.round(r.right - b.left), cw: Math.round(b.width), sh: Math.round(r.bottom - b.top), ch: Math.round(b.height)}); }
      continue;
    }
    if (e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1) out.textCut.push({el: desc(e), sw: e.scrollWidth, cw: e.clientWidth, sh: e.scrollHeight, ch: e.clientHeight});
  }
  for (const sel of must || []) for (const e of scope.querySelectorAll(sel)) {
    if (hidden(e)) continue;
    const r = e.getBoundingClientRect();
    out.metrics['must ' + sel] = `y ${Math.round(r.top)}..${Math.round(r.bottom)} of ${H}`;
    // inside the window and inside every box that clips it, without scrolling anything
    const v = visibleRect({node: e, r});
    if (v.w < r.width - 1 || v.h < r.height - 1 || r.bottom > H + 0.5 || r.top < -0.5) out.notInWindow.push({el: desc(e), visibleH: Math.round(v.h), h: Math.round(r.height)});
  }
  for (const [sel, px] of Object.entries(visible || {})) {
    let best = 0;
    for (const e of scope.querySelectorAll(sel)) {
      if (hidden(e)) continue;
      const r = e.getBoundingClientRect();
      const v = visibleRect({node: e, r});
      if (r.top >= -0.5 && r.bottom <= H + 0.5) best = Math.max(best, Math.min(v.h, r.height));
    }
    out.metrics['visible ' + sel] = `${Math.round(best)} px`;
    if (best < px - 0.5) out.notInWindow.push({el: `${sel} (a box of ${px} px)`, visibleH: Math.round(best), h: px});
  }
  return out;
};

// reachability: scrolled into view inside its own scroll box, a control lies in the window and nothing lies on top of it
const REACH = ({root, only}) => {
  const SEL = 'button, a[href], input, select, textarea, [role=button], [role=switch], [role=tab]';
  const scope = document.querySelector(root || '#view');
  const bad = [];
  const shown = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const desc = e => `${e.tagName.toLowerCase()}${[...e.classList].slice(0, 2).map(c => '.' + c).join('')} "${(e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 24)}"`;
  for (let e of scope.querySelectorAll(only || SEL)) {
    if (!shown(e) || e.closest('[hidden]') || e.disabled || e.matches('.tk-clock-btn')) continue;
    const dt = e.closest('details'); if (dt && !dt.open && !e.closest('summary')) continue;   // inside a closed details: not rendered
    if (e.tagName === 'INPUT' && /checkbox|radio/.test(e.type)) { const lab = e.closest('label'); if (!lab) continue; e = lab; }
    e.scrollIntoView({block: 'nearest', inline: 'nearest'});
    const r = e.getBoundingClientRect();
    if (r.left < -0.5 || r.top < -0.5 || r.right > innerWidth + 0.5 || r.bottom > innerHeight + 0.5) { bad.push(`${desc(e)}: out of the window (${Math.round(r.left)},${Math.round(r.top)} to ${Math.round(r.right)},${Math.round(r.bottom)})`); continue; }
    const rad = Math.min(parseFloat(getComputedStyle(e).borderTopLeftRadius) || 0, r.width / 2, r.height / 2);   // a pill's corner point lies outside its rounded shape at a flat 8 px inset
    const ins = Math.max(Math.min(8, r.width / 4, r.height / 4), Math.min(rad * 0.293 + 2, r.width / 4, r.height / 4));
    for (const [x, y] of [[r.left + r.width / 2, r.top + r.height / 2], [r.left + ins, r.top + ins], [r.right - ins, r.bottom - ins]]) {
      const hit = document.elementFromPoint(x, y);
      if (!hit || !(hit === e || e.contains(hit) || (hit.contains(e) && hit.tagName === 'LABEL'))) { bad.push(`${desc(e)}: covered at ${Math.round(x)},${Math.round(y)} by ${hit ? desc(hit) : 'nothing'}`); break; }
    }
  }
  for (const n of document.querySelectorAll('*')) if (n.scrollTop) n.scrollTop = 0;
  return bad;
};

// the scorer dialog (opened from a goal row of the Verlauf, issue #421): every button meets the touch minimum, 8 px between neighbours
const SHEET = ({min, gap}) => {
  const box = document.querySelector('.sc-sheet');
  if (!box) return {open: false};
  const bs = [...box.querySelectorAll('button')].filter(b => b.getClientRects().length), rs = bs.map(b => b.getBoundingClientRect());
  const bad = [], name = b => `${(b.className || '').toString().split(' ').slice(0, 2).join('.')} "${(b.getAttribute('aria-label') || b.textContent || '').trim().slice(0, 12)}"`;
  rs.forEach((r, i) => { if (r.width < min - 0.5 || r.height < min - 0.5) bad.push(`size ${Math.round(r.width)}x${Math.round(r.height)} (need ${min}): ${name(bs[i])}`); });
  for (let i = 0; i < rs.length; i++) for (let j = i + 1; j < rs.length; j++) {
    const a = rs[i], b = rs[j];
    const gx = Math.max(a.left, b.left) - Math.min(a.right, b.right), gy = Math.max(a.top, b.top) - Math.min(a.bottom, b.bottom);
    const g = gx < 0 ? gy : gy < 0 ? gx : Math.max(gx, gy);     // overlapping on one axis: the gap on the other
    if (g < gap - 0.5 && (gx < 0 || gy < 0 || Math.max(gx, gy) < gap)) bad.push(`gap ${Math.round(g * 10) / 10}px: ${name(bs[i])} / ${name(bs[j])}`);
  }
  const v = box.getBoundingClientRect();
  if (v.top < -0.5 || v.left < -0.5 || v.bottom > innerHeight + 0.5 || v.right > innerWidth + 0.5) bad.push('dialog does not fit the window');
  return {open: true, bad, count: bs.length, smallest: `${Math.round(Math.min(...rs.map(r => r.width)))}x${Math.round(Math.min(...rs.map(r => r.height)))}`, box: `${Math.round(v.width)}x${Math.round(v.height)}`};
};

// the default colours (stadionuhr/state.py): a scene that runs after the clash scene starts without the clash bar
const PLAIN = async p => { await post(p, '/api/team/home', {color: '#1d5bd6'}); await post(p, '/api/team/guest', {color: '#eef4f9'}); };
const CLASH = async p => { await post(p, '/api/team/home', {color: '#c8102e'}); await post(p, '/api/team/guest', {color: '#d01030'}); };
const COUNTDOWN = p => post(p, '/api/pregame', {mode: 'countdown', minutes: 20});
// the Eisplan card needs a configured feed; it is shown here with the text of a running slot, the widest case
const EIS = p => p.evaluate(() => {
  const c = document.querySelector('.pg-eis'); if (!c) return;
  c.hidden = false; const l = c.querySelector(':scope > :not(strong):not(button)'); if (l) l.textContent = 'Läuft jetzt: 13:30 Spiel ESV Tegernsee - EV Füssen';
});
const LONGTITLE = p => p.evaluate(() => {
  const o = document.querySelector('.light-offer'); if (o) { o.hidden = false; o.querySelector('.light-offer-label').textContent = 'Szene: Eisdisco Blau Rot Gelb'; }
  const w = document.querySelector('.disco-warn'); if (w) w.hidden = false;
  const t = document.querySelector('.tp-title'); if (t) t.textContent = 'Ein sehr langer Titel '.repeat(7).slice(0, 140);
});
const reset = async p => { await post(p, '/api/reset'); await post(p, '/api/practice/stop').catch(() => {}); };
const begin = async p => { await reset(p); await post(p, '/api/pregame/begin'); await post(p, '/api/score', {team: 'home', delta: 1}); };

const PENS = async p => {
  for (const [team, n, m] of [['home', 12, 2], ['home', 7, 2], ['guest', 12, 2], ['guest', 4, 5], ['home', 9, 2], ['guest', 21, 2], ['home', 23, 10], ['guest', 8, 10]]) await post(p, '/api/penalty/add', {team, number: n, minutes: m, double: false, name: '', misconduct: false});
};
const practiceGame = async p => { await reset(p); await post(p, '/api/practice/start'); await post(p, '/api/pregame/begin'); await post(p, '/api/score', {team: 'home', delta: 1}); await PENS(p); };
// a TESTSPIEL band (a linked HockeyOnline test game) needs the HockeyOnline service; the practice band, relabelled, has the same box
const TESTSPIEL = p => p.evaluate(() => { const b = document.querySelector('.test-band'); if (!b) return; b.querySelector('.tb-label').textContent = 'TESTSPIEL'; b.querySelector('.tb-practice').hidden = true; });
const BAND = {
  must: ['.startstop', '.g-name', '.g-center-actions .btn'], visible: {'.m-tile, .g-pen': MIN_CRIT},
  sizes: {'.po-skip': A, '.test-band .switch-row': A, '.tb-end': A, '.g-slab': MIN_CRIT, '.tk-setclock': A},
};
const VERLAUF = {
  // the Verlauf choice is the sub view below the wide window and the wide play-by-play view (#279: its back key is .g-zeit, the goalie key is the Spiel page's) from 1200x790 up
  view: 'verlauf', fit: ['.vl-actions-team .vl-act', '.vl-filter'], sizes: {'.vl-back': A, '.vl-filter': A, '.vl-order': A, '.vl-plus': A, '.vl-pen': A, '.vl-actions-team .vl-act': A, '.g-zeit': A, '.startstop': A},
  must: ['.startstop'],   // #486: whole in the window, no box cuts it, nothing has to be scrolled
};
const verlaufGame = async p => { await begin(p); await post(p, '/api/score', {team: 'guest', delta: 1}); await post(p, '/api/score', {team: 'home', delta: 1}); await PENS(p); };
// #486: START/STOPP of the Verlauf view is whole in the window without scrolling, and stays so with the clock column scrolled to its end, in every period state
const startScrolled = async page => {
  await page.evaluate(() => { const c = document.querySelector('.vl-col'); if (c) c.scrollTop = c.scrollHeight; });
  const {bad} = await page.evaluate(CRIT_FULL, {sels: ['.startstop'], min: MIN_CRIT});
  await page.evaluate(() => { const c = document.querySelector('.vl-col'); if (c) c.scrollTop = 0; });
  return bad.map(b => `with the clock column scrolled: ${b}`);
};
const vlEnd = p => post(p, '/api/period/end');
const VL_STATES = {
  'running': p => post(p, '/api/clock/start'),
  'timeout': p => post(p, '/api/timeout', {team: 'home'}),
  'break': vlEnd,
  'final': async p => { await vlEnd(p); await post(p, '/api/period/next'); await vlEnd(p); await post(p, '/api/period/next'); await vlEnd(p); },
};
const vlScene = (id, prep, extra = {}) => ({id: `verlauf ${id}`, prep, hash: '#game', ...VERLAUF, only800: true, check: startScrolled, ...extra});
const VL_SCENES = ['de', 'en'].flatMap(lang => [
  vlScene(`stopped no penalties ${lang}`, begin, {lang}),
  ...Object.entries(VL_STATES).map(([name, to]) => vlScene(`${name} with penalties ${lang}`, async p => { await verlaufGame(p); await to(p); }, {lang})),
  vlScene(`practice band ${lang}`, practiceGame, {lang}),
]);
const OPEN_HO = async p => {
  for (let i = 0; i < 5 && await p.$('#dialog-root .scrim'); i++) { await p.keyboard.press('Escape'); await p.waitForTimeout(100); }
  await p.locator('.ho-btn').first().click({timeout: 3000}); await p.waitForTimeout(800);
};
// the relay link (stadionuhr/horelay) cannot pair against the mock server: its status route answers these instead (the
// widest texts: every part of the status line, a pending count in the card)
const RELAY_ONLINE = {paired: true, state: 'online', link: 'AbCd', since: null, peer: true, peer_offline: false, mode: 'live', error: null,
  retry_in_s: null, ended: null, clock_sync: 'weak', rtt_ms: 900, anchor_rev: 3, pending: 2,
  entries: [{id: 'suj_01JD3ZK7Q8M4W5X6Y7Z8A9B0CD', type: 'period.end', period: 1, gs: 1200, epoch: 1, seq: 2, state: 'rejected', code: 'period', label: 'abgelehnt'}]};
const RELAY_OFFLINE = {...RELAY_ONLINE, state: 'offline', peer: null, retry_in_s: 30, clock_sync: null, entries: [], pending: 1};
// the relay chip lies in the tab bar's status area: it meets no tab, the time, the warning chip, any control of the page or the
// clock digits, the tabs keep their labels whole, and it is not laid over the page (position fixed or absolute)
const PILL = () => {
  const pill = document.querySelector('.horelay-status');
  if (!pill || pill.hidden || !pill.getClientRects().length) return {shown: false, bad: []};
  const R = e => e.getBoundingClientRect();
  const p = R(pill), bad = [];
  const inter = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5;
  const shown = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden' && !e.closest('[hidden]');
  const desc = e => `${e.tagName.toLowerCase()}${[...e.classList].slice(0, 2).map(c => '.' + c).join('')} "${(e.getAttribute('aria-label') || e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 24)}"`;
  if (!pill.closest('#tabbar .tab-status')) bad.push('relay chip is not in the tab bar status area');
  for (let n = pill; n && n !== document.body; n = n.parentElement) if (/fixed|absolute/.test(getComputedStyle(n).position)) { bad.push(`relay chip is laid over the page (${desc(n)} is ${getComputedStyle(n).position})`); break; }
  for (const e of document.querySelectorAll('#tabbar .tab, #st-clock, #st-warn, #tabbar .vol-btn, #tabbar .hall-btn, #tabbar .g-horn, #view button, #view [role=button], #view input')) {
    if (shown(e) && inter(p, R(e))) bad.push(`relay chip covers ${desc(e)}`);
  }
  for (const f of document.querySelectorAll('.cf')) {
    const parts = [...f.children].map(R).filter(r => r.width > 0);
    if (shown(f) && parts.length && inter(p, {left: Math.min(...parts.map(r => r.left)), top: Math.min(...parts.map(r => r.top)), right: Math.max(...parts.map(r => r.right)), bottom: Math.max(...parts.map(r => r.bottom))})) bad.push('relay chip covers the clock digits');
  }
  for (const tab of document.querySelectorAll('#tabbar .tab')) if (shown(tab) && tab.scrollWidth > tab.clientWidth + 1) bad.push(`tab label cut: ${desc(tab)} (${tab.scrollWidth} in ${tab.clientWidth})`);
  if (p.right > innerWidth + 0.5 || p.left < -0.5) bad.push('relay chip is outside the window');
  if (p.width < 62 - 0.5) bad.push(`relay chip is ${Math.round(p.width)} px wide (dot and "HO" need 62)`);
  const kids = [...pill.children].filter(shown);
  if (pill.scrollWidth > pill.clientWidth + 1) bad.push(`relay chip content is cut (${pill.scrollWidth} in ${pill.clientWidth})`);
  for (const k of kids) { const r = R(k); if (r.right > p.right + 0.5 || r.left < p.left - 0.5) bad.push(`relay chip part ${k.className} lies outside the chip`); }
  if (!kids.some(k => k.classList.contains('horelay-text') || k.classList.contains('horelay-short'))) bad.push('relay chip shows neither its text nor "HO"');
  const bar = R(document.querySelector('#tabbar')), view = document.querySelector('#view');
  if (p.top < bar.top - 0.5 || p.bottom > bar.bottom + 0.5) bad.push(`relay chip sticks out of the tab bar (${Math.round(p.top)}..${Math.round(p.bottom)} in ${Math.round(bar.top)}..${Math.round(bar.bottom)})`);
  if (view && inter(p, R(view))) bad.push('relay chip lies over the page');
  // the rows of the shell keep their own heights: the tab bar meets no other row, and no row (the banner) is squeezed so that
  // its content spills over the next one
  for (const n of document.querySelectorAll('#app > *')) {
    if (!shown(n)) continue;
    if (n.id === 'tabbar') continue;     // (its controls fit the row since issue #52)
    if (inter(bar, R(n))) bad.push(`the tab bar lies over ${desc(n)}`);
    if (getComputedStyle(n).overflowY === 'visible' && n.scrollHeight > n.clientHeight + 1) bad.push(`${desc(n)} is squeezed (${n.scrollHeight} px of content in ${n.clientHeight})`);
  }
  return {shown: true, bad, box: `${Math.round(p.left)},${Math.round(p.top)} to ${Math.round(p.right)},${Math.round(p.bottom)}`, text: pill.textContent};
};
// game-critical controls whole and at full size without scrolling (PR #58 review): every shown match of `sels` is at least `min`
// in both directions, and its box lies inside the window and inside every ancestor up to #view (a box that scrolls counts at
// scroll 0, a box that clips cuts it, and no control sticks out of the column or card that holds it)
const CRIT_FULL = ({sels, min}) => {
  const bad = [], metrics = {}, view = document.querySelector('#view');
  const shown = e => e.getClientRects().length > 0 && !e.closest('[hidden]') && getComputedStyle(e).visibility !== 'hidden';
  const desc = e => `${e.tagName.toLowerCase()}${[...e.classList].slice(0, 2).map(c => '.' + c).join('')} "${(e.getAttribute('aria-label') || e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 20)}"`;
  for (const sel of sels) {
    const seen = [];
    for (const e of document.querySelectorAll(sel)) {
      if (!shown(e) || (view && !view.contains(e))) continue;
      const r = e.getBoundingClientRect();
      let top = Math.max(r.top, 0), bottom = Math.min(r.bottom, innerHeight), left = Math.max(r.left, 0), right = Math.min(r.right, innerWidth);
      let out = null;
      for (let n = e.parentElement; n && n !== document.documentElement; n = n.parentElement) {
        const p = n.getBoundingClientRect();
        if (!p.width || !p.height) continue;                             // display: contents and the like have no box
        const o = getComputedStyle(n);
        if (/hidden|clip|auto|scroll/.test(o.overflowX + o.overflowY)) { top = Math.max(top, p.top); bottom = Math.min(bottom, p.bottom); left = Math.max(left, p.left); right = Math.min(right, p.right); }
        if (!out && (r.top < p.top - 0.5 || r.bottom > p.bottom + 0.5 || r.left < p.left - 0.5 || r.right > p.right + 0.5)) out = n;
        if (n === view) break;
      }
      const vw = Math.max(0, right - left), vh = Math.max(0, bottom - top);
      seen.push(`${Math.round(vw)}x${Math.round(vh)}`);
      if (vw < min - 0.5 || vh < min - 0.5) bad.push(`critical control ${Math.round(vw)}x${Math.round(vh)} visible (box ${Math.round(r.width)}x${Math.round(r.height)}, need ${min}): ${desc(e)}`);
      else if (out) bad.push(`critical control sticks out of ${desc(out)}: ${desc(e)}`);
    }
    if (!seen.length) bad.push(`critical control missing: ${sel}`);
    metrics['crit ' + sel] = seen.join(' ');
  }
  return {bad, metrics};
};
const CRIT_PG = ['.pg-team', '.pg-seg', '.pg-setup .btn', '.pg-begin'];
// #204: .g-timeout and the goalie key are half-height (55 px floor), so they are not in this 70 px list
const CRIT_GAME = ['.g-score-btn', '.g-pen', '.m-tile', '.btn-penalty', '.g-center-actions .btn', '.musik-stopp', '.startstop'];
// the tabs of the top bar keep their room: no label or icon cut or overlapping (a tab never scrolls inside), the bar and the page do not
// scroll sideways, every tab and the status area lie inside the window
const TABS = () => {
  const bad = [], R = e => e.getBoundingClientRect();
  const shown = e => e.getClientRects().length > 0 && !e.closest('[hidden]');
  for (const tab of document.querySelectorAll('#tabbar .tab')) {
    if (!shown(tab)) continue;
    if (tab.scrollWidth > tab.clientWidth + 1) bad.push(`tab label cut: ${tab.dataset.tab} (${tab.scrollWidth} in ${tab.clientWidth})`);
    const r = R(tab);
    {     // the icon and the label do not touch the tab's border: at least 6 px on each side (Home is a tab like the others, #105)
      const rg = document.createRange(); rg.selectNodeContents(tab);
      const c = rg.getBoundingClientRect();
      if (c.width && (c.left - r.left < 6 - 0.5 || r.right - c.right < 6 - 0.5)) bad.push(`tab ${tab.dataset.tab} content touches its border (${Math.round((c.left - r.left) * 10) / 10} px left, ${Math.round((r.right - c.right) * 10) / 10} px right, tab ${Math.round(r.width)} px)`);
    }
    if (r.left < -0.5 || r.right > innerWidth + 0.5) bad.push(`tab ${tab.dataset.tab} is outside the window`);
  }
  // all tabs are equally wide, whatever chips the bar shows (#163); on a narrow phone Home is in the second row and has its own width
  const rows = new Map();
  for (const tab of document.querySelectorAll('#tabbar .tab:not([data-tab=more])')) if (shown(tab)) { const r = R(tab), k = Math.round(r.top); rows.set(k, [...(rows.get(k) || []), r.width]); }   // Mehr is an icon of its own width (#193)
  for (const w of rows.values()) if (Math.max(...w) - Math.min(...w) > 1) bad.push(`the tabs are not equally wide (${w.map(x => Math.round(x * 10) / 10).join(', ')})`);
  const bar = document.querySelector('#tabbar');
  if (bar.scrollWidth > bar.clientWidth + 1) bad.push(`tab bar scrolls sideways (${bar.scrollWidth} in ${bar.clientWidth})`);
  if (document.documentElement.scrollWidth > innerWidth + 1) bad.push(`page scrolls sideways (${document.documentElement.scrollWidth} in ${innerWidth})`);
  for (const e of bar.querySelectorAll('.tab-status > *')) if (shown(e)) { const r = R(e); if (r.right > innerWidth + 0.5 || r.left < -0.5) bad.push(`status control ${e.id || e.className} is outside the window`); }
  const clock = bar.querySelector('#st-clock');   // the time is whole and inside the window (a bar that overflows pushed it off: "0" of "12:34")
  if (clock && shown(clock)) {
    const r = R(clock);
    if (r.right > innerWidth + 0.5 || r.left < -0.5 || clock.scrollWidth > clock.clientWidth + 1 || r.width < 40) bad.push(`the clock is cut off or outside the window (${Math.round(r.left)}..${Math.round(r.right)} of ${innerWidth}, ${Math.round(r.width)} px wide)`);
  }
  const act = bar.querySelector('.tab.active');
  if (act) { const r = R(act), b = R(bar); if (r.top < b.top - 0.5 || r.bottom > b.bottom + 0.5) bad.push('the selected tab sticks out of the bar'); }
  return bad;
};
const PG = {must: ['.pg-begin', '.pg-setup'], fit: ['.pg-begin'], sizes: {'.pg-begin': MIN_CRIT, '.pg-ho': MIN_CRIT}};
const DESK = [
  {id: 'start', prep: async p => { await reset(p); }, hash: '#start', fit: ['.tile']},
  // the top bar (issue #52): Home, tabs, volume, hall light, HUPE and the clock in one row, no overlap, HUPE and the rest at the size token
  {id: 'top bar', prep: async p => { await reset(p); }, hash: '#start', root: '#tabbar', sizes: {'.g-horn': MIN_OTHER, '.hall-btn': MIN_OTHER, '.vol-btn': MIN_OTHER, '.tab': MIN_OTHER}},
  // the Modus page (issue #51): the three cards of a row have the same height; at 1280x800 the page needs no scrolling
  {id: 'mode', prep: async p => { await reset(p); }, hash: '#mode', equal: '.mode-grid > .card', noScroll: '.page-mode'},
  // the music-only modes (issue #50): the controls left (about 40%), the playlist right, the transport buttons at the bottom left, no page scrolling
  // worst case for the left column (issue #50): clock warning, scene offer and a 140-character title; the transport stays whole, the list keeps its room
  ...['training', 'disco'].map(kind => ({id: kind + ' worst', prep: async p => { await reset(p); await post(p, '/api/disco', {active: true, kind}); }, hash: '#' + kind, fresh: true, cols: true, after: LONGTITLE, worst: true, sizes: {'.tp-btn': MIN_OTHER}})),
  ...['disco', 'free', 'figure'].map(kind => ({id: kind, prep: async p => { await reset(p); await post(p, '/api/disco', {active: true, kind}); }, hash: '#' + kind, fresh: true, cols: true, sizes: {'.disco-leave': A, '.tp-btn': MIN_OTHER}})),
  {id: 'pregame plain', prep: async p => { await reset(p); await PLAIN(p); }, hash: '#game', ...PG, crit: CRIT_PG},
  {id: 'pregame clash', prep: async p => { await reset(p); await CLASH(p); }, hash: '#game', ...PG},
  {id: 'pregame countdown', prep: async p => { await reset(p); await PLAIN(p); await COUNTDOWN(p); }, hash: '#game', ...PG, crit: CRIT_PG},
  {id: 'pregame eisplan', prep: reset, hash: '#game', after: EIS, ...PG},
  {id: 'pregame all', prep: async p => { await reset(p); await CLASH(p); await COUNTDOWN(p); }, hash: '#game', after: EIS, ...PG},
  {id: 'game', prep: begin, hash: '#game', fit: ['.g-gamemode', '.g-timeout', '.btn-penalty', '.g-all-pens', '.g-verlauf', '.g-period', '.g-pen-reserve'], reach: ['.g-all-pens', '.g-verlauf', '.g-timeout', '.btn-penalty', '.g-gamemode'],
   sizes: {'.tk-setclock': A}, crit: CRIT_GAME},
  // the running game with two penalties per team, and a timeout (its caption under the clock takes a line): both penalty rows,
  // Play/Pause, the goal, penalty and timeout keys and START whole at 70 px, at 800x480 too
  {id: 'game running penalties', prep: async p => { await begin(p); await PENS(p); await post(p, '/api/clock/start'); }, hash: '#game', crit: CRIT_GAME},
  {id: 'game timeout', prep: async p => { await begin(p); await PENS(p); await post(p, '/api/timeout', {team: 'home'}); }, hash: '#game', crit: CRIT_GAME},
  // #204: a running timeout and an empty net: the Auszeit and goalie keys are whole, 55 px at least, their labels fit; the goalie sheet
  {id: 'game timeout empty net', prep: async p => { await begin(p); await PENS(p); await post(p, '/api/goalie', {team: 'home', action: 'empty', elapsed: 5}); await post(p, '/api/timeout', {team: 'guest'}); }, hash: '#game', crit: CRIT_GAME, fit: ['.g-timeout', '.g-gk'], sizes: {'.g-tg .btn': MIN_OTHER}},
  {id: 'goalie sheet', prep: begin, hash: '#game', after: async p => { await p.locator('.g-gk').first().click(); await p.waitForSelector('#dialog-root .dialog'); await p.waitForTimeout(400); }, root: '#dialog-root .scrim:last-of-type .dialog'},
  {id: 'game practice band', prep: practiceGame, hash: '#game', ...BAND},
  {id: 'game testspiel band', prep: practiceGame, hash: '#game', after: TESTSPIEL, ...BAND},
  {id: 'verlauf', prep: verlaufGame, hash: '#game', ...VERLAUF},
  ...VL_SCENES,
  {id: 'ho sheet', prep: async p => { await reset(p); }, hash: '#game', after: OPEN_HO, root: '#dialog-root .scrim:last-of-type .dialog', must: ['.dialog > .dialog-actions:last-child .btn'], relayCard: 'unpaired'},
  {id: 'ho sheet relay paired', prep: async p => { await reset(p); }, hash: '#game', relay: RELAY_ONLINE, after: OPEN_HO, root: '#dialog-root .scrim:last-of-type .dialog', must: ['.dialog > .dialog-actions:last-child .btn'], relayCard: 'paired'},
  {id: 'relay chip online', prep: begin, hash: '#game', relay: RELAY_ONLINE, pill: true},
  {id: 'relay chip offline', prep: begin, hash: '#game', relay: RELAY_OFFLINE, pill: true},
  {id: 'relay chip pregame', prep: reset, hash: '#game', relay: RELAY_ONLINE, pill: true, ...PG},
  {id: 'light', prep: async p => { await reset(p); }, hash: '#light'},
  // Training: the same page as Freier Lauf plus the "Trainer-Handy koppeln" button
  {id: 'training', prep: async p => { await reset(p); await post(p, '/api/disco', {active: true, kind: 'training'}); }, hash: '#training', fresh: true, cols: true, sizes: {'.trainer-pair-btn': MIN_CRIT, '.disco-leave': A, '.tp-btn': MIN_OTHER}, fit: ['.trainer-pair-btn']},
  // the Eismeister page under the top bar (issue #66): two columns on a landscape screen, the modes, the horn and "Gerät koppeln" at 70 px
  {id: 'eismeister', prep: async p => { await reset(p); }, hash: '#eismeister', sizes: {'.eis-btn': MIN_CRIT, '.eis-horn .g-horn': MIN_CRIT, '.device-pair-btn': MIN_CRIT, '.tp-btn': MIN_OTHER}, fit: ['.eis-btn', '.device-pair-btn']},
];
// the trainer phone page: modes, transport, stop, playlist pick and the hall light are critical (70 px), the list editing 55 px
const LONG = 'Aufwärmen Jugend U13 Montag Training Halle zwei lange Liste';
const TR = {path: '/trainer', sizes: {'.tr-mode': MIN_CRIT, '.tp-btn': MIN_CRIT, '.tr-stop': MIN_CRIT, '.tr-wide': MIN_CRIT, '.tr-picker': MIN_CRIT, '.hall-btn': MIN_CRIT, '.vol-btn': MIN_CRIT, '.tr-start': MIN_CRIT, '.tr-edit': MIN_OTHER, '.tr-icon': MIN_OTHER, '.tr-name': MIN_OTHER},
  fit: ['.tr-mode', '.tr-wide', '.tr-edit', '.tr-start', '.vol-btn', '.tr-status', '.tr-banner', '.tr-why', '.tr-back']};
const trainerPrep = async p => {
  await reset(p); await post(p, '/api/disco', {active: true, kind: 'training'});
  if (!await p.evaluate(n => fetch('/api/sound/playlists').then(r => r.json()).then(l => l.some(x => x.name === n)), LONG)) await post(p, '/api/sound/playlists', {name: LONG});
};
const TRAINER = [
  {id: 'trainer', prep: trainerPrep, ...TR},
  {id: 'trainer idle (Training starten)', prep: async p => { await reset(p); }, asTrainer: true, visible: {'.tr-start': 70}, must: ['.tr-start'], ...TR},
  {id: 'trainer editing', prep: trainerPrep, after: p => p.locator('.tr-edit').first().click(), ...TR},
  // Play is off and the line under the transport says why (issue #73). The reason must match the real state: no audio player (the
  // mock) or the picked list is empty (a clock with mpv); with a playable list picked there is no line. A mismatch is a finding.
  {id: 'trainer reason', prep: trainerPrep, must: ['.tp-play', '.tr-why:not([hidden])'], ...TR,
    check: async p => {
      const got = await p.evaluate(async () => {
        const [st, lists] = await Promise.all([fetch('/api/state').then(r => r.json()), fetch('/api/sound/playlists').then(r => r.json())]);
        const pick = lists.find(l => l.id === document.querySelector('.tr-picker').value);
        const why = document.querySelector('.tr-why');
        return {available: !!st.sound?.available, empty: !!pick && !pick.tracks.some(x => !x.missing), text: why && !why.hidden ? why.textContent : ''};
      });
      const want = !got.available ? /Audio-Player/ : got.empty ? /leer/ : null;
      if (want && !want.test(got.text)) return [`the reason line is "${got.text}", expected ${want} (player ${got.available ? 'there' : 'missing'}, picked list ${got.empty ? 'empty' : 'playable'})`];
      if (!want && got.text) return [`the reason line "${got.text}" shows although a playable list is picked`];
      return [];
    }},
];
// ---- the top bar on every route (issue #67) ---------------------------------------------------------------------------------------
// Runs in the page: the bar and its controls are there, shown, inside the window and not covered by anything. A viewer's bar has the
// clock and no operator control.
const BAR_CHECK = ({viewer}) => {
  const shown = e => {
    for (let n = e; n && n.nodeType === 1; n = n.parentElement) { const cs = getComputedStyle(n); if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden || Number(cs.opacity) === 0) return false; }
    const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const bad = [];
  const bar = document.querySelector('#tabbar');
  if (!bar || !shown(bar)) return ['the top bar is missing or hidden'];
  const need = viewer ? ['#st-clock'] : ['#tab-home', '.tab[data-tab=game]', '.tab[data-tab=sound]', '.tab[data-tab=light]', '.tab[data-tab=eisplan]', '.tab[data-tab=mode]', '.tab[data-tab=more]', '.tb-play', '.vol-btn', '.hall-btn', '.g-horn', '#st-clock'];
  for (const sel of need) {
    const e = bar.querySelector(sel);
    if (!e || !shown(e)) { bad.push(`${sel} is missing or hidden in the top bar`); continue; }
    const r = e.getBoundingClientRect();
    if (r.left < -0.5 || r.top < -0.5 || r.right > innerWidth + 0.5 || r.bottom > innerHeight + 0.5) { bad.push(`${sel} is outside the window`); continue; }
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!top || !(e.contains(top) || top.contains(e))) bad.push(`${sel} is covered by ${top ? top.tagName.toLowerCase() + (top.className ? '.' + String(top.className).split(' ')[0] : '') : 'nothing'}`);
  }
  if (viewer) { const c = bar.querySelector('#st-clock').getBoundingClientRect(); if (c.top < 6 || innerHeight - c.bottom < 0) bad.push(`the clock touches the top edge (${Math.round(c.top)} px)`); }
  if (viewer) for (const sel of ['.tab', '.tb-play', '.vol-btn', '.hall-btn', '.g-horn', '.shutdown-btn']) { const e = bar.querySelector(sel); if (e && shown(e)) bad.push(`${sel} shows in a viewer's top bar`); }
  return bad;
};
// every route of app.js (its ROUTES table, read from the source so a new route is audited without touching this file); a route that takes
// a parameter is visited with and without one
async function routeList(base) {
  const src = await (await fetch(`${base}/panel/app.js`)).text();
  const table = src.slice(src.indexOf('const ROUTES = {'), src.indexOf('function parseHash'));
  const names = [];
  for (const m of table.matchAll(/^\s+'?([a-z0-9]+(?:[-\/][a-z0-9]+)*)'?: \{page:([^\n]*)/gm)) { names.push(m[1]); if (/param: true/.test(m[2])) names.push(`${m[1]}/audit`); }
  const declared = (table.match(/^\s+\S+: \{page:/gm) || []).length;   // every ROUTES row, matched loosely: a name the reader above cannot parse shows as a difference
  return {names, declared};
}

// a phone page (issue #74): nothing wider than the window and no box that scrolls sideways, running text of at least 16 px (short labels
// at least 12 px), no layout shift after the page is up, and the meta tag and the style sheet keep the safe areas
const PHONE_CHECK = ({cls, sticky, stickyTop}) => {
  const bad = [];
  const desc = e => `${e.tagName.toLowerCase()}${[...e.classList].slice(0, 2).map(c => '.' + c).join('')}`;
  const shown = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const de = document.documentElement;
  if (de.scrollWidth > innerWidth + 1 || document.body.scrollWidth > innerWidth + 1) bad.push(`the page scrolls sideways (${Math.max(de.scrollWidth, document.body.scrollWidth)} px in ${innerWidth})`);
  const scoped = [...document.querySelectorAll('#app *, #dialog-root *')].filter(shown);
  const seen = new Set();
  for (const e of scoped) {
    const o = getComputedStyle(e);
    if (/auto|scroll/.test(o.overflowX) && e.scrollWidth > e.clientWidth + 1 && !e.closest('.live-log')) { bad.push(`${desc(e)} scrolls sideways (${e.scrollWidth} px in ${e.clientWidth})`); continue; }
    const r = e.getBoundingClientRect();
    if (!r.width || (r.right <= innerWidth + 1 && r.left >= -1)) continue;
    let clipped = false;
    for (let n = e.parentElement; n && n !== de; n = n.parentElement) { const p = getComputedStyle(n); if (/hidden|clip|auto|scroll/.test(p.overflowX)) { const q = n.getBoundingClientRect(); if (q.right <= innerWidth + 1 && q.left >= -1) { clipped = true; break; } } }
    if (!clipped && !seen.has(e.className)) { seen.add(e.className); bad.push(`${desc(e)} is wider than the window (${Math.round(r.left)}..${Math.round(r.right)} of ${innerWidth})`); }
  }
  const small = new Map();
  for (const e of scoped) {
    const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join(' ').trim();
    if (!own || e.closest('[aria-hidden="true"], .disco-fx, .live-log')) continue;
    const fs = parseFloat(getComputedStyle(e).fontSize);
    const need = own.length > 24 ? 16 : 12;
    if (fs < need - 0.05) small.set(`${desc(e)} ${fs.toFixed(1)} px (need ${need})`, own.slice(0, 24));
  }
  for (const [k, v] of [...small].slice(0, 6)) bad.push(`text too small: ${k} "${v}"`);
  // text that a clipping box cuts off sideways without an ellipsis ("10 Min fr" instead of "10 Min frei"): a text element that reaches beyond the edge of the box that clips it
  const cut = new Set();
  for (const e of scoped) {
    const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join(' ').trim();
    if (!own || e.closest('[aria-hidden="true"], .disco-fx, .live-log') || getComputedStyle(e).textOverflow === 'ellipsis') continue;
    const r = e.getBoundingClientRect();
    for (let n = e.parentElement; n && n !== de; n = n.parentElement) {
      const o = getComputedStyle(n);
      if (!/hidden|clip/.test(o.overflowX)) continue;
      if (o.textOverflow === 'ellipsis') break;   // the box shows an ellipsis: cut on purpose
      const q = n.getBoundingClientRect();
      if (q.width > 2 && (r.right > q.right + 1 || r.left < q.left - 1)) cut.add(`${desc(e)} in ${desc(n)} (text ${Math.round(r.left)}..${Math.round(r.right)}, box ${Math.round(q.left)}..${Math.round(q.right)}) "${own.slice(0, 24)}"`);
      break;
    }
  }
  for (const k of [...cut].slice(0, 6)) bad.push(`text cut off sideways: ${k}`);
  // inputs, selects and pickers are at least 16 px: a smaller font makes iOS zoom the page when the field is focused
  const formBad = new Set();
  for (const e of scoped) {
    if (!e.matches('input, select, textarea') || /^(checkbox|radio|range|hidden|button|submit|file|color)$/.test(e.type || '')) continue;
    const fs = parseFloat(getComputedStyle(e).fontSize);
    if (fs < 15.95) formBad.add(`${desc(e)} ${fs.toFixed(1)} px`);
  }
  for (const k of [...formBad].slice(0, 6)) bad.push(`form control font below 16 px: ${k}`);
  // the primary action sticks to the bottom edge (SPEC phone rules): on screen at the bottom of the window at the top of the page and at its end
  for (const sel of sticky || []) {
    const e = document.querySelector(sel);
    if (!e || !shown(e)) { bad.push(`${sel} is not on the page`); continue; }
    let sc = null;
    for (let n = e.parentElement; n && n !== de; n = n.parentElement) { const o = getComputedStyle(n); if (/auto|scroll/.test(o.overflowY) && n.scrollHeight > n.clientHeight + 1) { sc = n; break; } }
    for (const at of sc ? [0, sc.scrollHeight] : [null]) {
      if (sc) sc.scrollTop = at;
      const r = e.getBoundingClientRect();
      if (r.bottom > innerHeight + 1 || r.bottom < innerHeight - 140) bad.push(`${sel} is not at the bottom edge of the window${sc ? (at ? ' at the end of the page' : ' at the top of the page') : ''} (bottom ${Math.round(r.bottom)} of ${innerHeight})`);
    }
    if (sc) sc.scrollTop = 0;
  }
  // a bar that sticks to the top edge (the Strafen page's back bar, issue #112): on screen at the top of the window at the top of the page and at its end
  for (const sel of stickyTop || []) {
    const e = document.querySelector(sel);
    if (!e || !shown(e)) { bad.push(`${sel} is not on the page`); continue; }
    let sc = null;
    for (let n = e.parentElement; n && n !== de; n = n.parentElement) { const o = getComputedStyle(n); if (/auto|scroll/.test(o.overflowY) && n.scrollHeight > n.clientHeight + 1) { sc = n; break; } }
    for (const at of sc ? [0, sc.scrollHeight] : [null]) {
      if (sc) sc.scrollTop = at;
      const r = e.getBoundingClientRect();
      if (r.top < -1 || r.top > 260) bad.push(`${sel} is not at the top edge of the window${sc ? (at ? ' at the end of the page' : ' at the top of the page') : ''} (top ${Math.round(r.top)})`);
    }
    if (sc) sc.scrollTop = 0;
  }
  if (cls > 0.1) bad.push(`layout shift ${cls.toFixed(3)} after the page is up (at most 0.1)`);
  return bad;
};
const PHONE_PG = {sizes: {'.pg-begin': MIN_CRIT}, reach: ['.pg-begin', '.pg-setup'], sticky: ['.pg-begin-box']};
const savedGame = async p => { await begin(p); await p.evaluate(async () => { for (let i = 0; i < 60; i++) { if (await fetch('/api/game/saved').then(r => r.json())) return; await new Promise(r => setTimeout(r, 500)); } }); };   // the resume card needs the autosave file, written every few seconds
const PH_CRIT = {'.g-score-plus': MIN_CRIT, '.startstop': MIN_CRIT};
const PHONE_SCENES = [
  {id: 'start', prep: reset, hash: '#start', fit: ['.tile'], sizes: {'.tile': 80}},
  {id: 'start resume', prep: savedGame, hash: '#start', fit: ['.tile', '.resume-card'], must: ['.resume-card'], sizes: {'.resume-actions .btn': MIN_CRIT},
    check: async p => { await p.waitForSelector('.resume-card', {timeout: 5000}).catch(() => {}); return (await p.$('.resume-card')) ? [] : ['the resume card is not shown']; }},
  {id: 'pregame', prep: reset, hash: '#game', ...PHONE_PG},
  {id: 'pregame all', prep: async p => { await reset(p); await CLASH(p); await COUNTDOWN(p); }, hash: '#game', after: EIS, ...PHONE_PG},
  {id: 'game', prep: begin, hash: '#game', sizes: PH_CRIT, must: ['.startstop'], sticky: ['.startstop']},
  {id: 'game running', prep: async p => { await begin(p); await post(p, '/api/clock/toggle'); }, hash: '#game', sizes: PH_CRIT, must: ['.startstop']},
  // two running minors, a waiting one and a running 10-min penalty per team: the numbers and times of the rows and tiles are whole (issue #111 review: the 10-min number was cut off)
  {id: 'game penalties', prep: async p => { await begin(p); await PENS(p); }, hash: '#game', sizes: PH_CRIT, must: ['.startstop'], fit: ['.g-pen', '.g-pen-reserve', '.m-tile', '.m-num', '.m-time', '.g-center-actions .btn']},
  // (at 740x360 the sticky START of a running timeout covers the clock digits, as it does on main: that size runs the empty net without the timeout; tests/gameview_check.mjs has the running timeout there)
  {id: 'game timeout empty net', prep: async p => { await begin(p); await PENS(p); await post(p, '/api/goalie', {team: 'home', action: 'empty', elapsed: 5}); if (p.viewportSize().height > 360) await post(p, '/api/timeout', {team: 'guest'}); }, hash: '#game', sizes: {...PH_CRIT, '.g-tg .btn': MIN_OTHER}, must: ['.startstop'], fit: ['.g-timeout', '.g-gk']},
  {id: 'goalie sheet', prep: begin, hash: '#game', after: async p => { await p.locator('.g-gk').first().click(); await p.waitForSelector('#dialog-root .dialog'); await p.waitForTimeout(400); }, root: '#dialog-root .scrim:last-of-type .dialog'},
  {id: 'penalties', prep: begin, hash: '#penalties', sizes: {'.p-add': MIN_CRIT, '.p-foot .btn': MIN_OTHER}, stickyTop: ['.page-pen .p-foot']},
  // #581: the slot rows with running penalties are as narrow as the empty ones
  {id: 'penalties running', prep: async p => { await begin(p); await PENS(p); }, hash: '#penalties', sizes: {'.p-add': MIN_CRIT}},
  // the Strafen dialog: the running text of a dialog is held to the same 16 px rule as the pages
  {id: 'penalty dialog', prep: begin, hash: '#game', after: async p => { await p.locator('.g-penalty').first().click(); await p.waitForSelector('#dialog-root .dialog'); await p.waitForTimeout(300); }, root: '#dialog-root .scrim:last-of-type .dialog'},
  // the Musik page (issue #109): the controls column (transport keys and the volume key) is whole inside the window; tests/musik_check.mjs has the rest
  {id: 'sound', prep: reset, hash: '#sound', sizes: {'.tp-btn': MIN_OTHER, '.vol-btn': MIN_OTHER}, must: ['.tp-play', '.vol-btn', '.transport']},
  // #592: the month calendar beside the day (a wide screen only, the phone held sideways): its days are keys, 8 px apart
  {id: 'eisplan', prep: reset, hash: '#eisplan', check: async p => { await p.waitForSelector('#view .epl-nav .btn', {timeout: 5000}).catch(() => {});
    return p.evaluate(() => !document.querySelector('#view .epl-nav .btn') || (innerWidth >= 700 && !document.querySelector('.cal-day')?.getClientRects().length) ? ['the Eisplan view or its calendar is not shown'] : []); }},
  {id: 'light', prep: reset, hash: '#light'},
  {id: 'mode', prep: reset, hash: '#mode'},
  {id: 'more', prep: reset, hash: '#more'},
  {id: 'board', prep: begin, hash: '#board'},
  ...['', '/system', '/light', '/remote', '/network', '/override', '/api', '/sounds', '/commands', '/experimental'].map(r => ({id: 'admin' + r, prep: async () => {}, hash: '#admin' + r})),
];
const PHONE_SIZES = [{w: 360, h: 740}, {w: 390, h: 844}, {w: 412, h: 915}, {w: 844, h: 390}];
const PHONES = [360, 390, 430];
// the pregame Spiel page on a phone in portrait: the cards stack and the page scrolls (nothing overlaps, nothing is cut off)
const PHONE_PORTRAIT = [{w: 360, h: 740}, {w: 390, h: 844}];
const PHONE_PREGAME = [
  {id: 'pregame phone', prep: reset, hash: '#game', ...PHONE_PG},
  {id: 'pregame phone clash', prep: async p => { await reset(p); await CLASH(p); }, hash: '#game', ...PHONE_PG},
  {id: 'pregame phone all', prep: async p => { await reset(p); await CLASH(p); await COUNTDOWN(p); }, hash: '#game', after: EIS, ...PHONE_PG},
  {id: 'pregame phone relay chip', prep: reset, hash: '#game', relay: RELAY_ONLINE, pill: true, ...PHONE_PG},
  {id: 'pregame phone all relay chip', prep: async p => { await reset(p); await CLASH(p); await COUNTDOWN(p); }, hash: '#game', relay: RELAY_ONLINE, pill: true, after: EIS, ...PHONE_PG},
];

// the top bar with each warning chip, with and without the relay chip: the same checks as the "top bar" scene, the chips and
// the tabs never meet, no tab is narrower than its content (TABS), the relay chip is whole (PILL)
const BAR_SIZES = {'.g-horn': MIN_OTHER, '.hall-btn': MIN_OTHER, '.vol-btn': MIN_OTHER, '.tab': MIN_OTHER};
const chipScene = (name, {relay = null, tx = true, link = true}) => ({
  id: `top bar chips: ${name}`, hash: '#game', root: '#tabbar', sizes: BAR_SIZES, tabs: true, pill: !!relay, ...(relay ? {relay} : {}), wsDown: !link,
  barMax: w => (!tx || !link ? (w < 390 ? 183 : 172) : relay ? 172 : (w < 390 ? 160 : 140)),   // a phone's bar: seven tabs (#193) no longer leave room for the clock in the second row: tabs 55 + HUPE and the rest 55 + the clock's line + gaps and border, a third line for what does not fit
  fresh: true, warn: link ? (tx ? null : /TX/) : /Keine Verbindung|No connection/,   // a fresh page load, and the warning chip must really be there (or really not)
  prep: async p => { await reset(p); await post(p, '/api/config', {tx_enabled: tx}); },
});
const CHIP_SCENES = [
  chipScene('relay', {relay: RELAY_ONLINE}),
  chipScene('relay and TX aus', {relay: RELAY_ONLINE, tx: false}),
  chipScene('relay and Keine Verbindung', {relay: RELAY_ONLINE, link: false}),
  chipScene('TX aus', {tx: false}),
  chipScene('Keine Verbindung', {link: false}),
];
// the tall sizes (fonts grow with the height) with the relay chip alone and with a warning: the bar fits, the clock is whole (issue #67)
const TALL_CHIP_SCENES = ['relay', 'relay and TX aus', 'relay and Keine Verbindung'];
const CHIP_SIZES = [{w: 1280, h: 800}, {w: 1161, h: 800}, {w: 1024, h: 600}, {w: 960, h: 540}, {w: 901, h: 600}, {w: 800, h: 480}, {w: 360, h: 740}, {w: 390, h: 844}, {w: 414, h: 896},
  ...[[920, 640], [920, 800], [940, 800], [959, 800], [960, 600], [960, 800], [1000, 800], [1024, 768]].map(([w, h]) => ({w, h, scenes: TALL_CHIP_SCENES}))];
// team names of the Eisplan on a phone are running text, however short (issue #561): in the Start column and in the Eisplan view's
// next day (the third key of its head). Only the font size: the geometry of these pages is for the other parts
const NAMES = [
  {id: 'start', hash: '#start'},
  {id: 'next day', hash: '#eisplan', open: async p => { await p.locator('#view .epl-nav .btn').nth(2).click(); }},
];
// the server of the audit has no feed: two games with long team lines on whatever day the panel asks for (fictional names)
const stubNames = ctx => ctx.route(/\/api\/eisplan\?date=/, route => {
  const date = new URL(route.request().url()).searchParams.get('date');
  const entries = [['14:00', 'Sportfreunde Beispielhausen', 'Eissportgemeinschaft Musterdorf'], ['16:00', 'EC Beispielberg 1b', 'TSV Oberbeispielried']]
    .map(([at, home, away]) => ({title: `Spieltermin: ${home} - ${away}`, start: `${date}T${at}:00+01:00`, end: `${date}T${at.slice(0, 2)}:50:00+01:00`, all_day: false,
      type: 'game', mode_kind: 'game', mode: 'DEB_U13', highlight: true, age_class: 'U13', home, away, home_text: home, away_text: away, teams: [], faceoff: null}));
  return route.fulfill({json: {date, configured: true, covered: true, stale: false, entries}});
});
const namesCheck = async page => {
  await page.waitForSelector('#view .eis-teams', {timeout: 5000}).catch(() => {});
  const px = await page.evaluate(() => [...document.querySelectorAll('#view .eis-teams')].filter(e => e.getClientRects().length).map(e => parseFloat(getComputedStyle(e).fontSize)));
  if (!px.length) return ['no Eisplan team names are shown'];
  return Math.min(...px) < 15.95 ? [`Eisplan team names are ${Math.min(...px).toFixed(1)} px (at least 16)`] : [];
};
const PARTS = ['names', 'phone', 'desk', 'topbar', 'mobile', 'chips'];
const PART = opt('--part');
if (PART && !PARTS.includes(PART)) { console.error(`--part is one of ${PARTS.join(', ')}`); process.exit(2); }
const wanted = name => !PART || PART === name;

async function main() {
  const {chromium} = loadPlaywright();
  let base = opt('--url'), srv = null, data = null;
  if (!base) {
    const port = await freePort();
    data = fs.mkdtempSync(path.join(os.tmpdir(), 'su-layout-data-'));
    srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
      {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: ['ignore', 'ignore', 'pipe']});
    drainPipes(srv);
    base = `http://127.0.0.1:${port}`;
  }
  let browser;
  const rows = [];
  let lastRelay = false;
  let wsDown = false;                                   // the scenes with the "Keine Verbindung" chip: the live WebSocket is closed at once
  const run = async (page, tag, sc) => {
    for (let i = 0; i < 5 && await page.$('#dialog-root .scrim'); i++) { await page.keyboard.press('Escape'); await page.waitForTimeout(100); }   // a dialog of the scene before (a hash-only goto keeps the page)
    await sc.prep(page);
    await page.unroute('**/api/ho/relay/status');
    await page.unroute('**/api/session');
    if (sc.asTrainer) await page.route('**/api/session', async r => r.fulfill({json: {...(await (await r.fetch()).json()), role: 'trainer'}}));   // the audit runs as localhost (operator): show the page a paired trainer gets
    if (sc.relay) await page.route('**/api/ho/relay/status', r => r.fulfill({json: sc.relay}));
    if (sc.relay || lastRelay || sc.fresh) await page.goto('about:blank');     // a fresh load: the status chip reads the (stubbed) status at once
    lastRelay = !!sc.relay;
    wsDown = !!sc.wsDown;
    await page.evaluate(v => { try { localStorage.setItem('stadionuhr.game.view', v); } catch { /* none */ } }, sc.view || 'spiel');
    if (sc.lang) { await post(page, '/api/config', {language: sc.lang}); await page.goto('about:blank'); }
    await page.goto(`${base}${sc.path || '/panel'}${sc.hash || ''}`);
    await page.waitForSelector('#app[data-role]');
    await page.waitForTimeout(900);
    if (sc.after) await sc.after(page);
    await page.waitForTimeout(100);
    // the Spiel / Verlauf switch is 70 px on the target screen and 55 px on the 800x480 fallback
    const small = page.viewportSize().height <= 560;
    const sizes = Object.fromEntries(Object.entries(sc.sizes || {}).map(([k, v]) => [k, v === A ? (small ? MIN_OTHER : MIN_CRIT) : v]));
    const m = await page.evaluate(MEASURE, {root: sc.root, sizes, fit: sc.fit, must: sc.must, visible: sc.visible, minGap: MIN_GAP});
    const reach = await page.evaluate(REACH, {root: sc.root});
    const extra = [];
    // HUPE is in the top bar of every page that has one: on screen, inside the window, at least the bar's button size, MIN_OTHER (it was --tap-crit before the owner decision of 2026-11-27, issue #105)
    const hupe = await page.evaluate(() => {
      if (!document.querySelector('#tabbar') || document.querySelector('#app[data-role="viewer"]')) return null;
      const e = document.querySelector('#tabbar .g-horn');
      if (!e || !e.getClientRects().length) return {missing: true};
      const r = e.getBoundingClientRect();
      return {w: r.width, h: r.height, inside: r.left >= -0.5 && r.top >= -0.5 && r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5};
    });
    if (hupe) {
      if (hupe.missing) extra.push('HUPE is not in the top bar');
      else if (hupe.w < MIN_OTHER - 0.5 || hupe.h < MIN_OTHER - 0.5) extra.push(`HUPE is ${Math.round(hupe.w)}x${Math.round(hupe.h)} (need ${MIN_OTHER})`);
      else if (!hupe.inside) extra.push('HUPE is outside the window');
    }
    if (sc.equal) {
      const hs = await page.evaluate(sel => [...document.querySelectorAll(sel)].map(e => ({top: Math.round(e.getBoundingClientRect().top), h: Math.round(e.getBoundingClientRect().height)})), sc.equal);
      for (const top of new Set(hs.map(x => x.top))) {                                  // the cards of one row
        const row = hs.filter(x => x.top === top);
        if (row.length > 1 && Math.max(...row.map(x => x.h)) - Math.min(...row.map(x => x.h)) > 1) extra.push(`cards of a row differ in height: ${row.map(x => x.h).join(', ')}`);
      }
      if (hs.length === 3 && new Set(hs.map(x => x.top)).size > 1 && page.viewportSize().width >= 1100) extra.push('the three cards are not in one row');
    }
    if (sc.noScroll && !small) {
      const sc2 = await page.evaluate(sel => { const e = document.querySelector(sel); return e ? e.scrollHeight - e.clientHeight : 0; }, sc.noScroll);
      if (sc2 > 1) extra.push(`${sc.noScroll} scrolls by ${sc2} px (it must fit the window)`);
    }
    if (sc.cols) {
      const g = await page.evaluate(() => {
        const R = s => { const e = document.querySelector(s); return e && e.getBoundingClientRect(); };
        const L = R('.disco-left'), P = R('.player-panel'), B = R('.tp-buttons'), T = R('.transport'), S = R('.pl-scroll'), pg = document.querySelector('.page-disco'), left = document.querySelector('.disco-left'), cols = document.querySelector('.disco-cols');
        if (!L || !P || !B || !T || !S || !pg || !cols) return {missing: true};
        return {L, P, B, T, S, pageScroll: pg.scrollHeight - pg.clientHeight, leftScroll: left.scrollHeight - left.clientHeight, W: cols.getBoundingClientRect().width, vh: innerHeight, sliders: document.querySelectorAll('.page-disco input[type=range], .page-disco .cres').length};
      });
      if (g.missing) { extra.push('the two-column structure (.disco-left, .player-panel, .tp-buttons, .transport, .pl-scroll) is missing'); }
      else {
      if (g.T.bottom > g.vh + 0.5 || g.B.bottom > g.vh + 0.5 || g.T.top < 0) extra.push(`the transport leaves the window (bottom ${Math.round(Math.max(g.T.bottom, g.B.bottom))} of ${g.vh})`);
      if (g.S.height < 150) extra.push(`only ${Math.round(g.S.height)} px of the playlist show (150 px expected)`);
      const share = g.L.width / g.W;
      if (share < 0.36 || share > 0.48) extra.push(`music controls are ${Math.round(share * 100)}% wide (about 40% expected)`);
      if (g.P.left < g.L.right - 0.5) extra.push('the playlist is not right of the controls');
      if (g.B.bottom < g.L.bottom - 20) extra.push('the transport buttons are not at the bottom of the left column');
      if (g.pageScroll > 1) extra.push(`the page scrolls by ${g.pageScroll} px`);
      if (g.sliders) extra.push('an in-page volume slider (the top bar has the button)');
      m.metrics.leftShare = Math.round(share * 100) + '%';
      m.metrics.list = Math.round(g.S.height);
      }
    }
    if (sc.crit) {
      const cm = await page.evaluate(CRIT_FULL, {sels: sc.crit, min: MIN_CRIT});
      Object.assign(m.metrics, cm.metrics); extra.push(...cm.bad);
    }
    if (sc.check) extra.push(...await sc.check(page));
    if (sc.phone) extra.push(...await page.evaluate(PHONE_CHECK, {cls: await page.evaluate(() => window.__cls || 0), sticky: sc.sticky || [], stickyTop: sc.stickyTop || []}));
    if (sc.tabs) extra.push(...await page.evaluate(TABS));
    if (sc.warn !== undefined) {
      const w = await page.evaluate(() => { const e = document.querySelector('#st-warn'); return e && !e.hidden && e.getClientRects().length ? e.textContent : null; });
      if (sc.warn === null) { if (w !== null) extra.push(`warning chip shown ("${w}") but none expected`); }
      else if (w === null) extra.push(`warning chip ${sc.warn} not shown`);
      else if (!sc.warn.test(w)) extra.push(`warning chip says "${w}", expected ${sc.warn}`);
    }
    if (sc.tabs) {
      const bh = await page.evaluate(() => Math.round(document.querySelector('#tabbar').getBoundingClientRect().height));
      m.metrics.bar = bh;
      if (sc.maxBar && bh > sc.maxBar) extra.push(`tab bar is ${bh} px high (at most ${sc.maxBar})`);
    }
    if (sc.pill) {
      const pm = await page.evaluate(PILL);
      if (!pm.shown) extra.push('relay chip not shown');
      else { m.metrics.relayChip = pm.box; extra.push(...pm.bad); }
    }
    if (sc.relayCard) {        // the relay card in the state the scene asks for: its controls are there (and REACH: reachable)
      const rc = await page.evaluate(() => {
        const c = document.querySelector('#dialog-root .ho-relay');
        const vis = e => e && e.getClientRects().length > 0 && !e.closest('[hidden]');
        return {card: vis(c), pair: vis(c?.querySelector('.ho-code-row .btn')), unpair: vis(c?.querySelector('.dialog-actions .btn'))};
      });
      if (!rc.card) extra.push('relay card not shown');
      else if (sc.relayCard === 'unpaired' && !(rc.pair && !rc.unpair)) extra.push('relay card is not in the unpaired state');
      else if (sc.relayCard === 'paired' && !(rc.unpair && !rc.pair)) extra.push('relay card is not in the paired state');
      const foot = await page.evaluate(() => {         // the footer is outside the box that scrolls
        const f = document.querySelector('#dialog-root .scrim:last-of-type .dialog > .dialog-actions:last-child');
        return f ? getComputedStyle(f).position : null;
      });
      if (foot === null) extra.push('the sheet footer is not fixed below the scrolling body');
    }
    let opacity = null;
    if (sc.opacity) opacity = await page.evaluate(s => { const e = document.querySelector(s); return e ? getComputedStyle(e).opacity : null; }, sc.opacity);
    if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `layout-${sc.id.replace(/ /g, '-')}-${tag}.png`)}); }
    const bad = [
      ...m.overlaps.map(o => `overlap ${o.px}: ${o.a} / ${o.b}`),
      ...(sc.skipDigits ? [] : m.digitsCovered.map(d => `clock digits covered ${d.px} by ${d.el}`)),   // skipDigits: 740x360, where the sticky START covers the digits on every Spiel scene (not part of #204)
      ...m.gaps.map(g => `gap ${g.gap}px: ${g.a} / ${g.b}`),
      ...m.cut.map(c => typeof c === 'string' ? c : `cut off by ${c.by}: ${c.el}`),
      ...m.small.map(s => `size ${s.w}x${s.h} (need ${s.need}): ${s.el}`),
      ...m.textCut.map(t => `text does not fit ${t.el} (${t.sw}x${t.sh} in ${t.cw}x${t.ch})`),
      ...m.notInWindow.map(n => `not in the window without scrolling: ${n.el} (${n.visibleH} of ${n.h} px visible)`),
      ...reach.map(r => `unreachable ${r}`),
      ...extra,
      ...(opacity !== null && Number(opacity) < 1 ? [`${sc.opacity} is dimmed (opacity ${opacity})`] : []),
    ];
    if (sc.lang) await post(page, '/api/config', {language: 'de'});
    rows.push({id: `${sc.id} ${tag}`, controls: m.controls, metrics: m.metrics, bad});
  };
  // issue #421 AC1/AC3: a tap on "+" counts the goal and opens nothing (no pad, button or dialog, no new element), on the Spiel page
  // and in the Verlauf; the scorer entry stays reachable from the goal's row of the Verlauf (the dialog: keys at the touch minimum)
  const padScene = async (page, tag) => {
    const bad = [], metrics = {};
    const small = page.viewportSize().height <= 560;
    const SEL = '.sc-dock, .sc-open, .sc-sheet, dialog[open], [role=dialog]:not([hidden])';
    const probe = () => page.evaluate(sel => ({n: [...document.querySelectorAll('body *')].filter(e => !e.closest('.g-pbp, .vl-list')).length, open: document.querySelectorAll(sel).length}), SEL);
    const home = () => page.evaluate(() => fetch('/api/state').then(r => r.json()).then(s => s.home.score));
    await reset(page); await post(page, '/api/pregame/begin');
    await page.evaluate(() => { try { localStorage.setItem('stadionuhr.game.view', 'spiel'); } catch {} });
    await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
    const tapAndCheck = async (what, sel) => {
      const before = await probe(), score0 = await home();
      await page.click(sel); await page.waitForTimeout(1200);
      const after = await probe();
      if (await home() !== score0 + 1) bad.push(`${what}: the goal was not counted`);
      if (after.open !== before.open) bad.push(`${what}: something opened (${before.open} to ${after.open} of ${SEL})`);
      if (after.n !== before.n) bad.push(`${what}: ${after.n - before.n} new elements after the tap`);
      return after;
    };
    await tapAndCheck('Spiel page', '.g-home .g-score-plus');
    await page.waitForTimeout(500);
    await tapAndCheck('Spiel page, second goal', '.g-home .g-score-plus');
    if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `layout-goal-direct-${tag}.png`)}); }
    // the Verlauf: its "+" counts at once as well, and the goal's row opens the scorer entry
    await page.evaluate(() => { try { localStorage.setItem('stadionuhr.game.view', 'verlauf'); } catch {} });
    await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
    const VPLUS = '.vl-plus:visible, .g-home .g-score-plus:visible';        // the Verlauf sub view has its own "+", the wide play-by-play layout the column's
    if (await page.$(VPLUS)) await tapAndCheck('Verlauf', VPLUS); else bad.push('the Verlauf "+" was not found');
    const row = await page.$('.pbp-ev');
    if (!row) bad.push('no goal row in the Verlauf');
    else {
      await row.click({position: {x: 4, y: 4}});
      const sheet = await page.waitForSelector('.pbp-actions .pbp-edit, .vl-sheet', {timeout: 3000}).catch(() => null);   // the wide list shows Edit keys, the sub view opens the sheet
      if (!sheet) bad.push('the goal row opens neither Edit nor the row sheet');
      else {
        if (!await page.$('.vl-sheet')) { await page.click('.pbp-actions .pbp-edit'); await page.waitForSelector('.vl-sheet', {timeout: 3000}); }
        await page.click('.vl-sheet >> text=/Torsch.tze und Vorlagen eintragen|Enter scorer and assists/'); await page.waitForSelector('.sc-sheet .sc-pad', {timeout: 3000});
        const d = await page.evaluate(SHEET, {min: MIN_OTHER, gap: small ? MIN_GAP : 0});
        Object.assign(metrics, {dialog: d.box, dialogSmallest: d.smallest, dialogControls: d.count});
        for (const b of d.bad) bad.push(`scorer dialog ${b}`);
        await page.click('.sc-key >> text=7'); await page.click('.sc-save'); await page.waitForTimeout(600);
        const sc = await page.evaluate(() => fetch('/api/history').then(r => r.json()).then(h => h.rows.filter(r => r.kind === 'goal' && r.side === 'home').map(r => r.n)));
        if (!sc.includes(7)) bad.push(`scorer not saved from the Verlauf row (${JSON.stringify(sc)})`);
      }
    }
    await reset(page);
    return {id: `goal tap ${tag}`, controls: 0, metrics, bad};
  };
  const newContext = async options => {
    const ctx = await browser.newContext(options);
    await ctx.clock.setFixedTime(TODAY);
    return ctx;
  };
  try {
    await waitUp(base);
    browser = await chromium.launch();
    if (wanted('names')) for (const w of PHONES) {
      const ctx = await newContext({viewport: {width: w, height: 844}, colorScheme: 'dark', hasTouch: true, isMobile: true});
      await stubNames(ctx);
      const page = await ctx.newPage();
      for (const sc of NAMES) {
        await page.goto(`${base}/panel${sc.hash}`);
        await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
        if (sc.open) await sc.open(page);
        rows.push({id: `eisplan names ${sc.id} ${w}x844`, controls: 0, metrics: {}, bad: await namesCheck(page)});
      }
      await ctx.close();
    }
    if (wanted('phone')) {
    {   // issue #74: every page a phone uses, at the four phone sizes (the Eismeister page and the hidden God mode are not part of it)
      const meta = fs.readFileSync(path.join(ROOT, 'stadionuhr/web/panel.html'), 'utf8'), css = fs.readFileSync(path.join(ROOT, 'stadionuhr/web/panel/panel.css'), 'utf8');
      const bad = [];
      if (!/<meta name="viewport"[^>]*viewport-fit=cover/.test(meta)) bad.push('panel.html: the viewport meta has no viewport-fit=cover');
      for (const side of ['top', 'right', 'bottom', 'left']) if (!css.includes(`env(safe-area-inset-${side}`)) bad.push(`panel.css keeps no safe-area-inset-${side} free`);
      rows.push({id: 'phone safe areas (meta and style sheet)', controls: 0, metrics: {}, bad});
      for (const size of PHONE_SIZES) {
        const ctx = await newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: true});
        await ctx.addInitScript(() => {
          try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ }
          window.__cls = 0;
          try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; }).observe({type: 'layout-shift', buffered: true}); } catch { /* none */ }
        });
        const page = await ctx.newPage();
        await page.goto(`${base}/panel#game`);
        await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
        await post(page, '/api/admin/unlock', {pin: '0000'});
        for (const sc of PHONE_SCENES) await run(page, `${size.w}x${size.h}`, {...sc, phone: true, id: 'phone ' + sc.id, fresh: true});
        await reset(page);
        await ctx.close();
      }
      // #204: the Auszeit / goalie keys and the goalie sheet on the 740x360 landscape phone too (the other phone pages are not held to it there)
      {
        const ctx = await newContext({viewport: {width: 740, height: 360}, colorScheme: 'dark', hasTouch: true, isMobile: true});
        await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
        const page = await ctx.newPage();
        await page.goto(`${base}/panel#game`);
        await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
        await post(page, '/api/admin/unlock', {pin: '0000'});
        for (const sc of PHONE_SCENES.filter(x => /^(game timeout empty net|goalie sheet)$/.test(x.id))) await run(page, '740x360', {...sc, phone: true, skipDigits: true, id: 'phone ' + sc.id, fresh: true});
        await reset(page);
        await ctx.close();
      }
    }
    }
    if (wanted('desk')) {
    {   // the worst-case left column also at 1024x600
      const ctx = await newContext({viewport: {width: 1024, height: 600}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      await page.goto(`${base}/panel#game`);
      await page.waitForSelector('#tabbar .tab');
      for (const sc of DESK) if (sc.worst) await run(page, '1024x600', sc);
      await ctx.close();
    }
    for (const size of [{w: 1366, h: 768}, {w: 390, h: 844}]) {   // issue #421: a laptop window and a phone: a tap on "+" opens nothing there either
      const ctx = await newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]');
      rows.push(await padScene(page, `${size.w}x${size.h}`));
      await ctx.close();
    }
    for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}]) {
      const ctx = await newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      await page.goto(`${base}/panel#game`);
      await page.waitForSelector('#tabbar .tab');
      for (const sc of DESK) if (!sc.only800 || size.h <= 560) await run(page, `${size.w}x${size.h}`, sc);
      rows.push(await padScene(page, `${size.w}x${size.h}`));
      // Admin > System: the version label that opens the hidden menu is a real touch target
      await post(page, '/api/admin/unlock', {pin: '0000'});
      await page.reload(); await page.waitForTimeout(600);
      await run(page, `${size.w}x${size.h}`, {id: 'admin-system', prep: async () => {}, hash: '#admin/system', sizes: {'.version-taps': MIN_OTHER}});
      await run(page, `${size.w}x${size.h}`, {id: 'admin-light', prep: async () => {}, hash: '#admin/light'});
      await ctx.close();
    }
    }
    if (wanted('topbar')) {   // the top bar on every route, as an admin, at the three sizes of the rule; then a viewer's bar; and the warning chip's aria-label
      const {names: routes, declared} = await routeList(base);
      const plain = routes.filter(r => !r.endsWith('/audit')).length;
      if (plain !== declared || plain === 0) rows.push({id: 'top bar routes', controls: 0, metrics: {}, bad: [`${plain} routes read from app.js, ${declared} declared`]});
      for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) {
        const tag = `${size.w}x${size.h}`;
        const ctx = await newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: size.w < 500});
        await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
        const page = await ctx.newPage();
        await page.goto(`${base}/panel#game`);
        await page.waitForSelector('#tabbar .tab');
        await reset(page);
        await post(page, '/api/admin/unlock', {pin: '0000'});
        await page.reload(); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(700);
        for (const name of routes) {
          await go(page, '#' + name);
          const bad = await page.evaluate(BAR_CHECK, {viewer: false});
          if (SHOTS && (name === 'board' || name === 'eismeister' || name === 'admin/god')) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `topbar-${name.replace(/\//g, '-')}-${tag}.png`)}); }
          rows.push({id: `top bar on #${name} ${tag}`, controls: 0, metrics: {}, bad});
        }
        // the warning chip's name is the warning (the text is hidden on a narrow bar) and goes with the chip
        await go(page, '#game');
        const chipLabel = () => page.evaluate(() => { const e = document.querySelector('#st-warn'); return {hidden: e.hidden, label: e.getAttribute('aria-label'), text: e.textContent.trim(), kids: e.childNodes.length}; });
        const chipBad = [];
        await post(page, '/api/config', {tx_enabled: false}); await page.waitForTimeout(700);
        const on = await chipLabel();
        if (on.hidden || !on.label || !/TX/.test(on.label)) chipBad.push(`warning chip shown without its aria-label (${JSON.stringify(on)})`);
        await post(page, '/api/config', {tx_enabled: true}); await page.waitForTimeout(700);
        const off = await chipLabel();
        if (!off.hidden || off.label !== null || off.kids) chipBad.push(`warning chip hidden but still named or filled (${JSON.stringify(off)})`);
        rows.push({id: `warning chip aria-label ${tag}`, controls: 0, metrics: {}, bad: chipBad});
        await ctx.close();
      }
      // a viewer (the mock's role): the board and the Eismeister page have the bar with the clock only
      for (const size of [{w: 1280, h: 800}, {w: 800, h: 480}, {w: 390, h: 844}]) {
        const ctx = await newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: size.w < 500});
        const page = await ctx.newPage();
        for (const name of ['board', 'eismeister']) {
          await page.goto(`${base}/panel?mock=1&role=viewer#${name}`);
          await page.waitForSelector('#app[data-role="viewer"]'); await page.waitForTimeout(700);
          const bad = await page.evaluate(BAR_CHECK, {viewer: true});
          if (SHOTS) { fs.mkdirSync(SHOTS, {recursive: true}); await page.screenshot({path: path.join(SHOTS, `topbar-viewer-${name}-${size.w}x${size.h}.png`)}); }
          rows.push({id: `top bar for a viewer on #${name} ${size.w}x${size.h}`, controls: 0, metrics: {}, bad});
        }
        await ctx.close();
      }
    }
    if (wanted('mobile')) {
    for (const w of PHONES) {
      const ctx = await newContext({viewport: {width: w, height: 844}, colorScheme: 'dark', hasTouch: true, isMobile: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      await page.goto(`${base}/panel#eismeister`);
      await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
      await run(page, `${w}x844`, {id: 'eismeister', prep: async () => {}, hash: '#eismeister', sizes: {'.eis-btn': MIN_CRIT, '.g-horn': MIN_CRIT, '.tp-btn': MIN_OTHER}});
      // #582: the head of the Eisplan view (previous day, date, next day, today): 8 px between its keys
      await run(page, `${w}x844`, {id: 'eisplan', prep: reset, hash: '#eisplan', check: async p => { await p.waitForSelector('#view .epl-nav .btn', {timeout: 5000}).catch(() => {}); return (await p.$('#view .epl-nav .btn')) ? [] : ['the Eisplan view head is not shown']; }});
      // an operator's phone in portrait: the status area is a row under the tabs, the relay chip (dot and "HO") is in it
      if (w === 390) await run(page, `${w}x844`, {id: 'relay chip phone', prep: begin, hash: '#game', relay: RELAY_ONLINE, pill: true, root: '#tabbar'});
      // the phone's top bar: tabs on one row, volume, hall light, HUPE (full size) and the clock under them, on every page
      if (w === 390) {
        const phone = id => ({id: 'phone ' + id, root: '#tabbar', sizes: {'.g-horn': MIN_OTHER, '.hall-btn': MIN_OTHER, '.vol-btn': MIN_OTHER, '.tab': MIN_OTHER}});
        await run(page, `${w}x844`, {...phone('start'), prep: async p => { await reset(p); }, hash: '#start'});
        await run(page, `${w}x844`, {...phone('pregame'), prep: async p => { await reset(p); }, hash: '#game'});
        await run(page, `${w}x844`, {...phone('game'), prep: begin, hash: '#game'});
        await run(page, `${w}x844`, {...phone('disco'), prep: p => post(p, '/api/disco', {active: true, kind: 'disco'}), hash: '#disco'});
        await post(page, '/api/disco', {active: false});
      }
      await ctx.close();
    }
    for (const size of [{w: 360, h: 740}, {w: 390, h: 844}, {w: 412, h: 915}, {w: 844, h: 390}, {w: 800, h: 480}]) {
      const ctx = await newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: size.w < 500});
      const page = await ctx.newPage();
      await page.goto(`${base}/trainer`);
      await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
      for (const sc of TRAINER) await run(page, `${size.w}x${size.h}`, sc);
      await ctx.close();
    }
    for (const size of PHONE_PORTRAIT) {
      const ctx = await newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: true});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      await page.goto(`${base}/panel#game`);
      await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
      for (const sc of PHONE_PREGAME) await run(page, `${size.w}x${size.h}`, sc);
      await ctx.close();
    }
    }
    if (wanted('chips')) for (const size of CHIP_SIZES) {
      const phone = size.w < 500;
      const ctx = await newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true, isMobile: phone});
      await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
      const page = await ctx.newPage();
      await page.routeWebSocket('**/ws', ws => { if (wsDown) ws.close(); else ws.connectToServer(); });
      await page.goto(`${base}/panel#game`);
      await page.waitForSelector('#app[data-role]');
      await post(page, '/api/admin/unlock', {pin: '0000'});                      // the tx_enabled switch is an admin call
      if (phone) await run(page, `${size.w}x${size.h}`, {id: 'top bar phone', prep: reset, hash: '#game', root: '#tabbar', sizes: BAR_SIZES, tabs: true, maxBar: size.w < 390 ? 160 : 140, fresh: true, warn: null});
      for (const sc of CHIP_SCENES) if (!size.scenes || size.scenes.some(n => sc.id.endsWith(': ' + n))) await run(page, `${size.w}x${size.h}`, {...sc, maxBar: phone ? sc.barMax(size.w) : undefined});
      await post(page, '/api/config', {tx_enabled: true});
      await ctx.close();
    }
    if (wanted('chips')) {   // a roomy bar shows everything: the tab labels at the kiosk and larger sizes, the warning text with "TX aus" (a bar that gives up too early fails here)
      for (const size of [{w: 1280, h: 800}, {w: 1280, h: 720}, {w: 1920, h: 1080}]) {
        const ctx = await newContext({viewport: {width: size.w, height: size.h}, colorScheme: 'dark', hasTouch: true});
        await ctx.addInitScript(() => { try { localStorage.setItem('stadionuhr.panel.osk', '"off"'); } catch { /* none */ } });
        const page = await ctx.newPage();
        await page.goto(`${base}/panel#game`);
        await page.waitForSelector('#tabbar .tab');
        await post(page, '/api/admin/unlock', {pin: '0000'});
        const full = () => page.evaluate(() => {
          const vis = e => e && e.getClientRects().length > 0 && getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().width > 0;
          const labels = [...document.querySelectorAll('#tabbar .tab[data-tab]:not([data-tab=more]) > span:not(.icon)')];   // Mehr has no label (#193)
          const warn = document.querySelector('#st-warn > span:not(.icon)');
          return {labels: labels.length, shown: labels.filter(vis).length, warnShown: vis(warn)};
        });
        for (const tx of size.w === 1280 && size.h === 800 ? [true, false] : [true]) {
          await reset(page); await post(page, '/api/config', {tx_enabled: tx});
          await page.goto('about:blank'); await page.goto(`${base}/panel#game`); await page.waitForSelector('#app[data-role]'); await page.waitForTimeout(900);
          const f = await full();
          const bad = [];
          if (!f.labels || f.shown !== f.labels) bad.push(`tab labels shown: ${f.shown} of ${f.labels} (all expected)`);
          if (!tx && !f.warnShown) bad.push('the warning text is hidden (it fits at this size)');
          rows.push({id: `top bar is full at ${size.w}x${size.h}${tx ? '' : ' with TX aus'}`, controls: 0, metrics: {}, bad});
        }
        await post(page, '/api/config', {tx_enabled: true});
        await ctx.close();
      }
    }
    await postTo(base, '/api/reset').catch(() => {});
  } finally {
    if (browser) await browser.close();
    if (srv) {
      srv.kill('SIGTERM');
      await new Promise(r => { srv.once('exit', r); setTimeout(() => { srv.kill('SIGKILL'); r(); }, 3000); });
      fs.rmSync(data, {recursive: true, force: true});
    }
  }
  const total = rows.reduce((n, r) => n + r.bad.length, 0);
  if (AS_JSON) console.log(JSON.stringify({rows, total}));
  else {
    for (const r of rows) {
      console.log(`${r.bad.length ? 'FAIL' : 'ok  '} ${r.id}: ${r.controls} controls ${JSON.stringify(r.metrics)}`);
      for (const b of r.bad) console.log('     ' + b);
    }
  }
  process.exit(total ? 1 : 0);
}

main().catch(e => { console.error(e); process.exit(2); });
