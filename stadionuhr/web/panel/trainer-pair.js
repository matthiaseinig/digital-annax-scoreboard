// "Trainer-Handy koppeln" (issue #29): an operator or admin on the panel (Training page, Eismeister page) shows a one-time QR
// code (POST /api/trainer/pairing: {url, expires_at, qr}, ``qr`` an inline SVG from our own server, 10 minutes, no admin PIN).
// The phone that scans it becomes a trainer device: music and the hall light only (the page /trainer, trainer.js).
// "Gerät koppeln" (issue #66, the Eismeister page): the same dialog after a choice, Eismeister (an operator remote, POST
// /api/eismeister/pairing, the one-time /r/ code, PIN-unlocked admin only: the dialog asks for the PIN first) or Trainer (no PIN).
import {api, h, isAdmin, isOperator, openDialog, refreshSession, session, t, ui} from './core.js';
import {pinPad} from './dialogs.js';
import {icon} from './icons.js';

const PAIR_TTL_S = 600;
const clockText = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

/** Seconds left of a code that expires at ``expiresAt`` (epoch seconds, the server's clock). A clock that is off by more than
 * the code's life (the phone and the clock disagree) counts the full 10 minutes from now instead. */
export function secondsLeft(expiresAt, now = Date.now() / 1000) {
  const left = expiresAt - now;
  return left > 0 && left <= PAIR_TTL_S + 5 ? left : PAIR_TTL_S;
}

const KINDS = {
  trainer: {title: 'trainer.pairTitle', hint: 'trainer.pairHint', alt: 'trainer.pairQrAlt', path: '/api/trainer/pairing'},
  eismeister: {title: 'pair.eis', hint: 'pair.eisHint', alt: 'pair.eisQrAlt', path: '/api/eismeister/pairing'},
};

/** Back to operator after the PIN was entered only for a code: the admin session ends with it. */
async function relock() {
  stopBeat();      // the code is gone: should this lock get lost, the next poll makes it up (#588)
  const ref = codeOnly();
  if (!ref || !(await lockForCode(ref))) return;      // not locked: the flag stays, the next close or start tries again
  clearCodeOnly(ref);
  if (shownRef) return;      // a newer code is up meanwhile: a new render would close it
  await refreshSession().catch(() => {});
  ui.onSessionChange();
}

/** Lock the admin session if it was opened for a code (``ref``: this tab's). One unlocked on purpose since stays (#580).
 * The server gets the session that is meant and refuses another one, unlocked in between. True: nothing left to do. */
async function lockForCode(ref) {
  await refreshSession().catch(() => {});
  const now = isAdmin() ? session.admin_ref : null;
  if (now && now === shownRef) return true;      // opened for the code this page shows now
  if (now && ref !== '1' && now !== ref && !codeRefs().includes(now)) return true;
  try { await api('/api/admin/lock', {admin_ref: now || ref}, {quiet: true}); } catch { return false; }
  session.role = 'operator';
  session.admin_until = session.admin_ref = null;
  return true;
}
function pairDialog(kind = 'trainer', {lockAfter = false} = {}) {
  const k = KINDS[kind];
  if (lockAfter) setCodeOnly();      // a reload closes the dialog without onClose: relockAfterReload locks then (#577)
  openDialog({
    title: t(k.title), className: 'dialog-trainer-pair', onClose: () => { if (lockAfter) relock(); },
    body: (el, close) => {
      const qr = h('div.tpair-qr', {role: 'img', 'aria-label': t(k.alt)});
      const url = h('code.tpair-url');
      const left = h('p.tpair-left', {role: 'timer'});
      const fresh = h('button.btn.btn-large', {onclick: () => load()}, icon('repeat'), h('span', t('trainer.pairNew')));
      let timer = null, endsAt = 0;
      const tick = () => {
        const s = (endsAt - Date.now()) / 1000;
        left.textContent = s > 0 ? t('trainer.pairLeft', {time: clockText(s)}) : t('trainer.pairExpired');
        qr.classList.toggle('expired', s <= 0);
        if (s <= 0) clearInterval(timer);
      };
      async function load() {
        clearInterval(timer);
        fresh.disabled = true;
        try {
          const r = await api(k.path, {}, {quiet: true});
          qr.innerHTML = r.qr;
          url.textContent = r.url;
          endsAt = Date.now() + secondsLeft(r.expires_at) * 1000;
          tick();
          timer = setInterval(() => { if (!el.isConnected) clearInterval(timer); else tick(); }, 1000);
        } catch {
          qr.replaceChildren();
          url.textContent = '';
          left.textContent = t('trainer.pairFailed');
        }
        fresh.disabled = false;
      }
      el.append(h('div.tpair', qr, h('div.tpair-text', h('p.tpair-hint', t(k.hint)), url, left,
        h('div.tpair-actions', fresh, h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))))));
      load();
    },
  });
}

/** The PIN pad for the Eismeister choice: an operator pairing is a security credential, so only the unlocked admin may show it.
 * ``unlocked`` runs once the PIN was right. */
function pinDialog(unlocked = () => pairDialog('eismeister', {lockAfter: true})) {
  openDialog({
    title: t('pair.pinTitle'), className: 'dialog-small',
    body: (el, close) => {
      el.append(h('p.dialog-text', t('pair.pinHint')), pinPad({
        okLabel: t('admin.unlock'),
        onSubmit: async pin => {
          try {
            const s = await api('/api/admin/unlock', {pin}, {allow: [400, 401, 403]});
            if (s && typeof s === 'object' && s.role) Object.assign(session, s); else session.role = 'admin';
          } catch (e) {
            return ![400, 401, 403].includes(e.status);
          }
          ui.onSessionChange();      // the page renders again (it closes open dialogs), then the code opens
          close();
          unlocked();         // the PIN was for this code only: lock again when it closes
          return true;
        },
      }), h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
    },
  });
}

/** The admin session is over by the panel's clock (the server says it in seconds or as a date). */
function adminOver() {
  const u = session.admin_until;
  if (!u) return false;
  return (typeof u === 'number' ? (u < 1e12 ? u * 1000 : u) : Date.parse(u)) <= Date.now();
}

// The PIN was entered for a code only (the pregame's, the Eismeister dialog's): lock again when that code goes away. Kept in
// sessionStorage, so a reload (the code is gone with the page) still locks again (relockAfterReload); the variable is the
// fallback without storage. The value names the admin session the PIN opened ('1': unknown, any session).
// localStorage names the sessions every tab opened for a code: another tab's PIN is no unlock made on purpose.
const CODE_ONLY_KEY = 'stadionuhr.panel.pinForCode';
const CODE_REFS_KEY = 'stadionuhr.panel.codeSessions';
let codeOnlyHere = null, codeRefsHere = [];
let shownRef = null;      // the session of the code this page shows now
// The page that shows a code says so every few seconds, for the other tabs of this browser (#588). A tab that is closed, or
// lost without a goodbye, stops saying it. (A hidden tab's timers may be slowed to once a minute: then the others lock.)
const CODE_ALIVE_KEY = 'stadionuhr.panel.codeAlive.';
const BEAT_MS = 5000, ALIVE_MS = 15000;
let beatTimer = null;
function beat() {
  try { localStorage.setItem(CODE_ALIVE_KEY + shownRef, String(Date.now())); } catch { /* no storage, no shared list either */ }
}
function dropBeat() {
  try { localStorage.removeItem(CODE_ALIVE_KEY + shownRef); } catch { /* no storage */ }
}
function stopBeat() {
  clearInterval(beatTimer);
  dropBeat();
  shownRef = null;
}
function shownInSomeTab(ref) {      // abs: the clock of a board without a battery may jump either way
  try { return Math.abs(Date.now() - Number(localStorage.getItem(CODE_ALIVE_KEY + ref))) < ALIVE_MS; } catch { return false; }
}
globalThis.window?.addEventListener('pagehide', dropBeat);      // a closed or reloaded tab: the others need not wait
function codeOnly() {
  try { return sessionStorage.getItem(CODE_ONLY_KEY) || codeOnlyHere; } catch { return codeOnlyHere; }
}
function codeRefs() {
  try { const got = JSON.parse(localStorage.getItem(CODE_REFS_KEY)); return Array.isArray(got) ? got : codeRefsHere; } catch { return codeRefsHere; }
}
function setCodeOnly() {
  stopBeat();
  codeOnlyHere = shownRef = session.admin_ref || '1';
  beat();
  beatTimer = setInterval(beat, BEAT_MS);
  codeRefsHere = [...codeRefs(), codeOnlyHere].slice(-20);      // a session lasts 10 minutes: the last few are plenty
  try { sessionStorage.setItem(CODE_ONLY_KEY, codeOnlyHere); } catch { /* the variable holds it */ }
  try { localStorage.setItem(CODE_REFS_KEY, JSON.stringify(codeRefsHere)); } catch { /* this tab's variable holds them */ }
}
/** Done with ``ref``'s flag (a newer code's flag, set meanwhile, stays). */
function clearCodeOnly(ref = codeOnly()) {
  if (codeOnly() !== ref) return;
  codeOnlyHere = null;
  try { sessionStorage.removeItem(CODE_ONLY_KEY); } catch { /* no storage */ }
}

/** #588: the session was opened for a code, maybe by a tab that is closed by now: lock it, unless a tab still shows that code.
 * An unlock made on purpose since has a session of its own, which is never on the list. */
export async function relockCodeSession() {
  const ref = isAdmin() ? session.admin_ref : null;
  if (ref && ref !== shownRef && codeRefs().includes(ref) && !shownInSomeTab(ref)) await lockForCode(ref);
}

/** #564: called once at the start of the panel, before it renders. The page was reloaded while the PIN was open for a code
 * only: that code went with the page, so the admin area locks again. */
export async function relockAfterReload() {
  const ref = codeOnly();
  if (ref && await lockForCode(ref)) {      // else the next start tries again; the admin session ends by itself in any case
    clearCodeOnly(ref);
    await refreshSession().catch(() => {});
  }
  await relockCodeSession();
}

/** #564: the phone remote on the hobby league pregame, the Eismeister pairing of "Gerät koppeln" (clock, horn and music) with its
 * gates: the code is asked for and shown only while the admin area is unlocked, else one key asks for the PIN. ``setActive``:
 * whether the card shows; a code is fetched only then. */
export function phoneRemoteCard() {
  let active = false, timer = null, endsAt = 0, loading = false;
  const qr = h('div.tpair-qr.pg-phone-qr', {role: 'img', 'aria-label': t('pair.eisQrAlt'), hidden: true});
  const left = h('p.pg-phone-left', {role: 'timer', hidden: true});
  const keyText = h('span');
  const key = h('button.btn.pg-phone-key', {type: 'button', onclick: () => {
    if (isAdmin()) load(); else pinDialog(setCodeOnly);
  }}, icon('qr', 24), keyText);
  const el = h('div.pg-phone', {hidden: true}, h('p.pg-phone-line', t('pre.phone.line')), qr, left, key);

  function clear() {
    clearInterval(timer);
    endsAt = 0;
    qr.replaceChildren();
    qr.hidden = left.hidden = true;
    keyText.textContent = t('pre.phone.show');
    key.hidden = false;
  }
  function tick() {
    if (!el.isConnected) { clearInterval(timer); return; }
    if (!isAdmin() || adminOver()) { clearCodeOnly(); clear(); return; }
    const s = (endsAt - Date.now()) / 1000;
    left.textContent = s > 0 ? t('trainer.pairLeft', {time: clockText(s)}) : t('trainer.pairExpired');
    qr.classList.toggle('expired', s <= 0);
    if (s <= 0) { clearInterval(timer); keyText.textContent = t('trainer.pairNew'); key.hidden = false; }
  }
  async function load() {
    if (loading || !active || !isAdmin()) return;
    loading = true;
    clear();
    try {
      const r = await api(KINDS.eismeister.path, {}, {quiet: true});
      if (active && isAdmin()) {
        qr.innerHTML = r.qr;
        endsAt = Date.now() + secondsLeft(r.expires_at) * 1000;
        qr.hidden = left.hidden = false;
        key.hidden = true;
        tick();
        timer = setInterval(tick, 1000);
      }
    } catch { /* the key stays: another try */ }
    loading = false;
  }
  function leave() {
    active = false;
    el.hidden = true;
    clear();
    relock();
  }
  clear();
  return {
    el,
    setActive(on) {
      if (on === active) return;
      if (!on) { leave(); return; }
      active = true;
      el.hidden = false;
      load();
    },
    destroy() { if (active) leave(); },
  };
}

function choiceDialog() {
  openDialog({
    title: t('pair.title'), className: 'dialog-pair-choice',
    body: (el, close) => {
      const choice = (kind, ic, key) => h('button.btn.btn-large.pair-choice.pair-' + kind, {onclick: () => { close(); if (kind === 'eismeister' && !isAdmin()) pinDialog(); else pairDialog(kind); }},
        icon(ic, 34), h('span.pair-choice-text', h('strong', t('pair.' + key)), h('small', t('pair.' + key + 'Sub'))));
      el.append(h('p.dialog-text', t('pair.choose')),
        h('div.pair-choices', choice('eismeister', 'board', 'eis'), choice('trainer', 'music', 'trainer')),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
    },
  });
}

/** "Gerät koppeln" with the choice Eismeister or Trainer (issue #66); null for a viewer or a trainer. */
export function devicePairButton() {
  if (!isOperator()) return null;
  return h('button.btn.btn-large.trainer-pair-btn.device-pair-btn', {onclick: choiceDialog}, icon('qr', 28), h('span', t('pair.title')));
}

/** The button; null for a viewer or a trainer (only an operator or admin may show a code). */
export function trainerPairButton() {
  if (!isOperator()) return null;
  return h('button.btn.btn-large.trainer-pair-btn', {onclick: () => pairDialog('trainer')}, icon('qr', 28), h('span', t('trainer.pair')));
}
