// Core of the touch panel: DOM helpers, i18n, API calls, session, live state over WebSocket, horn audio,
// toasts and dialogs. No framework, no build step: the device runs offline.

// The kiosk launcher opens /panel?kiosk=1 (deploy/kiosk.sh): hide the mouse pointer there (labwc has no unclutter, issue #54).
if (new URLSearchParams(location.search).get('kiosk') === '1') document.documentElement.classList.add('kiosk');

export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];

/** h('button.btn.btn-large', {onclick}, 'Text', child) builds an element. */
export function h(spec, attrs, ...children) {
  const [tag, ...classes] = spec.split('.');
  const el = document.createElement(tag || 'div');
  if (classes.length) el.className = classes.join(' ');
  if (attrs && (typeof attrs !== 'object' || attrs instanceof Node || Array.isArray(attrs))) {
    children.unshift(attrs);
    attrs = null;
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className += (el.className ? ' ' : '') + v;
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (k === 'text') el.textContent = v;
    else if (k === 'html') el.innerHTML = v;
    else if (v === true) el.setAttribute(k, '');
    else el.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  if (el.tagName === 'BUTTON' && !el.hasAttribute('type')) el.type = 'button';
  return el;
}

export const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

export function mmss(sec) {
  const t = Math.max(0, Math.ceil(sec || 0));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`;
}
export function mm_ss(sec) {
  const t = Math.max(0, Math.floor(sec || 0));
  return `${String(Math.floor(t / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`;
}

// ---- local settings (per device; never needed for the game to work) -------------------------------
export const local = {
  get(key, def) {
    try {
      const v = localStorage.getItem('stadionuhr.panel.' + key);
      return v === null ? def : JSON.parse(v);
    } catch { return def; }
  },
  set(key, value) {
    try { localStorage.setItem('stadionuhr.panel.' + key, JSON.stringify(value)); } catch { /* private mode */ }
  },
};

// ---- i18n -----------------------------------------------------------------------------------------
let dict = {};
export let lang = 'de';
export const LANGS = ['de', 'en'];

export async function loadLang(code) {
  code = LANGS.includes(code) ? code : 'de';
  const res = await fetch(new URL(`../i18n/${code}.json`, import.meta.url));
  dict = await res.json();
  lang = code;
  document.documentElement.lang = code;
  applyI18n();
}

/** t('game.penaltyFor', {team: 'Heim'}): placeholders in braces. Missing keys show the key itself. */
export function t(key, params) {
  let s = dict[key];
  if (s === undefined) { console.warn('i18n: missing key', key); s = key; }
  if (params) s = s.replace(/\{(\w+)\}/g, (m, k) => (params[k] ?? m));
  return halves(key, s);
}

// Games with two periods (e.g. Hobby 2×30) use halves: "Drittel" reads "Halbzeit", "Period" reads "Half".
// Labels of the mode editor keep the generic term, since there the number of periods is being chosen.
const GENERIC_PERIOD_KEYS = new Set(['mode.periods', 'start.tileCustomSub']);
function halves(key, s) {
  if (!state || state.periods !== 2 || GENERIC_PERIOD_KEYS.has(key) || key.startsWith('mode.desc.')) return s;
  return s
    .replace(/Nächstes Drittel/g, 'Nächste Halbzeit')
    .replace(/Drittel/g, 'Halbzeit')
    .replace(/Period/g, 'Half')
    .replace(/period/g, 'half');
}

export const hasKey = key => Object.prototype.hasOwnProperty.call(dict, key);

/** Text from the server in both languages: {de, en} or a plain string. */
export function txt(v) {
  if (v === null || v === undefined) return '';
  if (typeof v === 'string' || typeof v === 'number') return String(v);
  return v[lang] ?? v.de ?? v.en ?? Object.values(v)[0] ?? '';
}

export function applyI18n(root = document) {
  $$('[data-i18n]', root).forEach(el => { el.textContent = t(el.dataset.i18n); });
  $$('[data-i18n-aria]', root).forEach(el => el.setAttribute('aria-label', t(el.dataset.i18nAria)));
  $$('[data-i18n-ph]', root).forEach(el => el.setAttribute('placeholder', t(el.dataset.i18nPh)));
}

/** The team's own name when one is set (Modus page), else the default label Heim or Gast. */
export const teamName = team => state?.[team]?.name || t(team === 'home' ? 'team.home' : 'team.guest');

// ---- UI hooks set by app.js -----------------------------------------------------------------------
export const ui = {
  onSessionChange: () => {},
  navigate: (/* hash */) => {},
};

// ---- API ------------------------------------------------------------------------------------------
export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === 'string' ? detail : JSON.stringify(detail));
    this.status = status;
    this.detail = detail;
  }
}

// The question before a game is replaced (#442): the server answers 409 with what is at stake and a ``confirm`` that names that very
// game. Every request of the panel that meets it asks once, here, and goes again with the answer. Dialogs that ask anyway send
// ``confirm`` at once, so there is never a second question about the same game.
const AT_STAKE = ['stored_game', 'game_begun'];
/** One game (GET /api/game/saved, or ``game`` of that 409) in one line: "EV Nordstadt 2:1 EC Südhafen, Drittel 2, 12:00". */
export const gameLine = g => [`${g.home_name || t('team.home')} ${g.home}:${g.guest} ${g.guest_name || t('team.guest')}`,
  t('start.savedPeriod', {n: g.period}), g.clock].filter(Boolean).join(', ');
let asking = null;       // the open question: a second request about the same game waits for the same answer
function askStake({code, confirm, game}) {
  if (asking?.confirm !== confirm) {
    const mine = asking = {confirm, answer: confirmDialog(t('stake.' + code, {game: gameLine(game)}), {danger: true, ok: t('start.resetOk')})};
    mine.answer.then(() => { if (asking === mine) asking = null; });
  }
  return asking.answer;
}
/** The stored game "Spiel beginnen" would ask about (with its ``confirm``), or null: for a dialog that asks before it. */
export async function storedAtStake() {
  const g = await api('/api/game/saved', undefined, {quiet: true, allow: [404]}).catch(() => null);
  return g?.confirm ? g : null;
}

/**
 * api('/api/state') is a GET; api('/api/clock/start', {}) a JSON POST. opts.method overrides (DELETE),
 * opts.form sends multipart, opts.quiet suppresses the error toast, opts.allow lists statuses the caller handles.
 * A game at stake is asked about here (#442); "no" throws an ApiError with ``cancelled``. opts.ask false: the caller handles that 409.
 * opts.retry (ms): after a network error the same request goes once more after that wait, with the same body, before the error shows;
 * only for a request the server takes once (a request id, #550), so an answer that was lost never counts twice.
 */
export async function api(path, body, opts = {}) {
  const init = {method: opts.method || (body === undefined && !opts.form ? 'GET' : 'POST'), headers: {}, credentials: 'same-origin'};
  if (opts.form) init.body = opts.form;
  else if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch (e) {
    if (opts.retry) {
      await new Promise(r => setTimeout(r, opts.retry));
      return api(path, body, {...opts, retry: 0});
    }
    if (!opts.quiet) toast(t('err.network'), 'bad');
    throw new ApiError(0, String(e));
  }
  const data = await res.json().catch(() => null);
  if (res.ok) return data;
  const detail = data && data.detail !== undefined ? data.detail : res.statusText;
  if (res.status === 409 && detail?.confirm && AT_STAKE.includes(detail.code) && opts.ask !== false) {
    if (await askStake(detail)) return api(path, {...body, confirm: [body?.confirm, detail.confirm].filter(Boolean).join(',')}, opts);
    throw Object.assign(new ApiError(409, detail), {cancelled: true});
  }
  if ((opts.allow || []).includes(res.status)) throw new ApiError(res.status, detail);
  if (res.status === 401 || res.status === 403) {
    // the role changed (admin unlock expired, device revoked): ask again and show the right screen
    await refreshSession().catch(() => {});
    ui.onSessionChange();
    if (!opts.quiet) toast(t('err.unauthorized'), 'bad');
  } else if (!opts.quiet) {
    toast(t('err.server', {detail: typeof detail === 'string' ? detail : JSON.stringify(detail)}), 'bad');
  }
  throw new ApiError(res.status, detail);
}

// ---- session ----------------------------------------------------------------------------------------
export const session = {role: 'loading', admin_until: null, language: 'de', pin_is_default: false, legacy: false};

export async function refreshSession() {
  try {
    const s = await api('/api/session', undefined, {quiet: true, allow: [404]});
    Object.assign(session, {admin_until: null, pin_is_default: false, legacy: false}, s);
  } catch (e) {
    if (e.status === 404) {
      // a server without roles yet (0.2.x): everything is open, so act as operator
      console.warn('no /api/session on this server, acting as operator');
      Object.assign(session, {role: 'operator', legacy: true});
    } else {
      throw e;
    }
  }
  return session;
}

export const isOperator = () => session.role === 'operator' || session.role === 'admin';
export const isAdmin = () => session.role === 'admin';

// ---- live state -----------------------------------------------------------------------------------
export let state = null;
const stateListeners = new Set();
const msgListeners = new Map();

export function onState(fn) { stateListeners.add(fn); return () => stateListeners.delete(fn); }
export function setState(s) {
  if (!s || typeof s !== 'object' || !s.clock) return;
  state = s;
  stateListeners.forEach(fn => { try { fn(s); } catch (e) { console.error(e); } });
}
/** onMessage('lab', fn) receives WebSocket events of that type. Returns an unsubscribe function. */
export function onMessage(type, fn) {
  if (!msgListeners.has(type)) msgListeners.set(type, new Set());
  msgListeners.get(type).add(fn);
  return () => msgListeners.get(type).delete(fn);
}
export function dispatchMessage(m) {
  if (m.type === 'state') setState(m.state);
  (msgListeners.get(m.type) || []).forEach(fn => { try { fn(m); } catch (e) { console.error(e); } });
}

let wsOnline = false, liveWs = null;
export const isOnline = () => wsOnline;
/** Send one message on the live WebSocket. False when it is not open (the caller falls back to HTTP). */
export function wsSend(msg) {
  if (!liveWs || liveWs.readyState !== 1) return false;
  liveWs.send(JSON.stringify(msg));
  return true;
}
export function connect() {
  let ws;
  try {
    ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
  } catch (e) {
    setTimeout(connect, 2000);
    return;
  }
  liveWs = ws;
  ws.onopen = () => { wsOnline = true; dispatchMessage({type: 'link', online: true}); };
  ws.onclose = () => {
    if (liveWs === ws) liveWs = null;
    wsOnline = false;
    dispatchMessage({type: 'link', online: false});
    setTimeout(connect, 1500);
  };
  ws.onerror = () => {};
  ws.onmessage = ev => {
    try { dispatchMessage(JSON.parse(ev.data)); } catch (e) { console.warn('bad ws message', e); }
  };
}

// ---- horn sound (Web Audio, same sound as index.html) ----------------------------------------------
// 'short' = 1 blast (a break end, a period end but the last, #424), 'end' = 3 blasts (the game ends, #424), 'long' = 1.5 s, 'warn' = 3 s (intermission warning), 'warmup' = 2 s (#420).
const HORN_S = {long: 1.5, warn: 3, warmup: 2};
let audioCtx = null;
export function playHorn(pattern) {
  if (!local.get('hornHere', true)) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const blasts = pattern === 'end' ? [0, 1.25, 2.5] : [0];
    const len = HORN_S[pattern] || 0.9;
    blasts.forEach(t0 => {
      const o1 = audioCtx.createOscillator(), o2 = audioCtx.createOscillator(), g = audioCtx.createGain();
      o1.type = 'sawtooth'; o2.type = 'square'; o1.frequency.value = 220; o2.frequency.value = 277;
      const at = audioCtx.currentTime + t0;
      g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(0.25, at + 0.03);
      g.gain.setValueAtTime(0.25, at + len - 0.05); g.gain.linearRampToValueAtTime(0, at + len);
      o1.connect(g); o2.connect(g); g.connect(audioCtx.destination);
      [o1, o2].forEach(o => { o.start(at); o.stop(at + len); });
    });
  } catch (e) { console.warn('horn audio failed', e); }
}
// the held horn (HUPE button, "horn_hold" events and state.horn_hold): one tone from on to off, at most 10.5 s here
// even if the off never arrives (the server caps the board horn at 10 s)
let held = null;
export function hornHoldSound(on) {
  if (!on || !local.get('hornHere', true)) {
    if (!held) return;
    const {o1, o2, g, cap} = held;
    held = null;
    clearTimeout(cap);
    try {
      const at = audioCtx.currentTime;
      g.gain.cancelScheduledValues(at); g.gain.setValueAtTime(g.gain.value, at); g.gain.linearRampToValueAtTime(0, at + 0.05);
      [o1, o2].forEach(o => o.stop(at + 0.06));
    } catch (e) { console.warn('horn audio failed', e); }
    return;
  }
  if (held) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const o1 = audioCtx.createOscillator(), o2 = audioCtx.createOscillator(), g = audioCtx.createGain();
    o1.type = 'sawtooth'; o2.type = 'square'; o1.frequency.value = 220; o2.frequency.value = 277;
    const at = audioCtx.currentTime;
    g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(0.25, at + 0.03);
    o1.connect(g); o2.connect(g); g.connect(audioCtx.destination);
    [o1, o2].forEach(o => o.start(at));
    held = {o1, o2, g, cap: setTimeout(() => hornHoldSound(false), 10500)};
  } catch (e) { console.warn('horn audio failed', e); }
}
document.addEventListener('pointerdown', () => { if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume(); });

// ---- toast ----------------------------------------------------------------------------------------
let toastTimer = null;
export function toast(msg, kind = '') {
  const el = $('#toast');
  if (!el) return;
  el.textContent = msg;
  el.className = 'toast ' + (kind ? 'toast-' + kind : '');
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3500);
}

/** One small undo toast for every notice after a game event (#323): text and a "Rückgängig" key, gone by itself after
 *  UNDO_TOAST_MS. A new one replaces the old; the key stays tappable until it hides. Returns {close}. */
export const UNDO_TOAST_MS = 6000;
let undoEl = null, undoTimer = null;
export function undoToast(text, onUndo, ms = UNDO_TOAST_MS) {
  closeUndoToast();
  const el = h('div.undo-toast', {role: 'status'},
    h('span.undo-text', text),
    h('button.btn.btn-blue.undo-btn', {onclick: () => { closeUndoToast(); onUndo(); }}, t('release.undo')));
  undoEl = el;
  document.body.append(el);
  undoTimer = setTimeout(closeUndoToast, ms);
  return {close: closeUndoToast};
}
export function closeUndoToast() {
  clearTimeout(undoTimer);
  if (undoEl) undoEl.remove();
  undoEl = null;
}

// ---- dialogs --------------------------------------------------------------------------------------
const openDialogs = [];
export const dialogOpen = () => openDialogs.length > 0;

/** A modal sheet. body(el, close) fills it. Returns {el, close}. */
/** Keyboard input for an open dialog: handler(e) gets keydown events until the dialog closes. Text fields keep
 * their own typing. Returns a function that stops listening. */
export function dialogKeys(el, handler) {
  const fn = e => {
    if (!el.isConnected) { window.removeEventListener('keydown', fn, true); return; }
    if (e.ctrlKey || e.metaKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    if (handler(e) !== false) { e.preventDefault(); e.stopPropagation(); }
  };
  window.addEventListener('keydown', fn, true);
  return () => window.removeEventListener('keydown', fn, true);
}

/** Time typing as in hockey-online: digits push in from the right ("1","12","123","1234" = 12:34), the first digit
 * replaces the prefilled time, Backspace drops the last digit. Returns seconds or null for an empty entry. */
export function typedTime() {
  let digits = '';
  let fresh = true;
  return {
    press(d) { if (fresh) { digits = ''; fresh = false; } if (digits.length < 4) digits = (digits + d).replace(/^0+(?=\d)/, ''); },
    back() { fresh = false; digits = digits.slice(0, -1); },
    clear() { fresh = false; digits = ''; },
    reset() { fresh = true; digits = ''; },
    get active() { return !fresh; },
    seconds() {
      if (fresh || digits === '') return null;
      const v = digits.padStart(3, '0');
      return Number(v.slice(0, -2)) * 60 + Math.min(59, Number(v.slice(-2)));
    },
  };
}

export function openDialog({title, className = '', body, onClose, dismissable = true, backdropGuardMs = 0}) {
  const root = $('#dialog-root');
  const scrim = h('div.scrim');
  const box = h('section.dialog' + (className ? '.' + className.split(' ').join('.') : ''), {role: 'dialog', 'aria-modal': 'true'});
  const content = h('div.dialog-body');
  let closed = false;
  const close = result => {
    if (closed) return;
    closed = true;
    scrim.remove();
    openDialogs.splice(openDialogs.indexOf(close), 1);
    onClose && onClose(result);
  };
  if (title) {
    box.append(h('header.dialog-header', h('h2', title),
      dismissable ? h('button.btn.btn-quiet.dialog-x', {'aria-label': t('common.close'), onclick: () => close()}, '✕') : null));
  }
  box.append(content);
  scrim.append(box);
  const opened = performance.now();      // backdropGuardMs: taps on the backdrop close only after this time
  if (dismissable) scrim.addEventListener('pointerdown', e => { if (e.target === scrim && performance.now() - opened >= backdropGuardMs) close(); });
  root.append(scrim);
  openDialogs.push(close);
  body && body(content, close);
  return {el: content, close};
}

export function closeTopDialog() {
  const c = openDialogs[openDialogs.length - 1];
  if (c) c();
}

/** confirmDialog(text) resolves true or false. */
export function confirmDialog(text, {ok, cancel, danger = false} = {}) {
  return new Promise(resolve => {
    openDialog({
      title: t('common.confirmTitle'),
      className: 'dialog-small',
      onClose: r => resolve(r === true),
      body: (el, close) => {
        el.append(
          h('p.dialog-text', text),
          h('div.dialog-actions',
            h('button.btn.btn-large', {onclick: () => close(false)}, cancel || t('common.cancel')),
            h('button.btn.btn-large' + (danger ? '.btn-danger' : '.btn-blue'), {onclick: () => close(true)}, ok || t('common.ok'))),
        );
      },
    });
  });
}

/** Press and hold repeats fn (steppers). A short tap runs it once. */
export function repeatOnHold(btn, fn) {
  let timer = null, interval = null;
  const stop = () => { clearTimeout(timer); clearInterval(interval); timer = interval = null; };
  btn.addEventListener('pointerdown', e => {
    if (e.button !== undefined && e.button !== 0) return;
    fn();
    timer = setTimeout(() => { interval = setInterval(fn, 90); }, 450);
  });
  ['pointerup', 'pointerleave', 'pointercancel'].forEach(ev => btn.addEventListener(ev, stop));
  btn.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn(); } });
  return btn;
}

/** A stepper: [−] value [+]. get/set work on numbers; fmt formats the value. ``big``: a second, larger step with buttons of its own
 * outside: [−5] [−] value [+] [+5]. */
export function stepper({value, min = 0, max = 99, step = 1, big = 0, fmt = v => String(v), onChange, label}) {
  let v = value;
  const out = h('output.stepper-value');
  const render = () => { out.textContent = fmt(v); };
  const change = d => {
    const nv = Math.max(min, Math.min(max, Math.round((v + d) * 1000) / 1000));
    if (nv !== v) { v = nv; render(); onChange && onChange(v); }
  };
  const btn = (text, d) => repeatOnHold(h('button.btn.stepper-btn', {'aria-label': (label || '') + ' ' + text}, text), () => change(d));
  render();
  const row = big ? h('div.stepper-row.has-big', btn('−' + big, -big), btn('−', -step), out, btn('+', step), btn('+' + big, big))
    : h('div.stepper-row', btn('−', -step), out, btn('+', step));
  return {el: h('div.stepper', label ? h('span.stepper-label', label) : null, row), get: () => v, set: nv => { v = nv; render(); }};
}

/** A switch row: the on/off toggle LEFT of its label (so it is clear which label a toggle belongs to; one pattern for
 * every settings list, styled by .switch-row in panel.css). */
export function switchRow(label, checked, onChange, hint) {
  const input = h('input.switch-input', {type: 'checkbox', role: 'switch'});
  input.checked = !!checked;
  input.addEventListener('change', () => onChange && onChange(input.checked));
  const el = h('label.switch-row', input, h('span.switch-track', {'aria-hidden': 'true'}), h('span.switch-text', h('span', label), hint ? h('small.muted', hint) : null));
  return {el, input};
}
