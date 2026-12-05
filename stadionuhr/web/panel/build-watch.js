// Reload after an update (#163). An open page keeps running the JavaScript and CSS it was loaded with; after an in-app update the
// server runs another build. The server names its build in the first message of every WebSocket connection (server.py), so the
// reconnect after its restart tells every open page: the panel (with the Eismeister page) and the trainer page. The page's own
// build is the /panel/v/<build>/ prefix of this module's URL (stadionuhr/web_assets.py).
//
// The reload waits for a quiet moment (``blocked``) and never loops: one try per target build (sessionStorage), and only after a
// probe that the server answers with a page of that build, so a server that is restarting never leaves a browser error page.
import {dialogOpen, isOnline, onMessage, state} from './core.js';

const KEY = 'su.reload-for';       // the build this tab has already reloaded for
const TICK_MS = 1000;
const GIVE_UP_MS = 15 * 60000;     // a field with the focus or a change not saved does not hold the reload longer than this without a touch or key
const QUIET_MS = 3000;             // nobody touched or typed for this long: never under a finger
const TEXT_FIELD = 'textarea, select, [contenteditable=""], [contenteditable="true"], '
  + 'input:not([type=button], [type=checkbox], [type=radio], [type=range], [type=submit], [type=reset], [type=file], [type=color])';

/** The build id in a versioned asset URL, or null (an unversioned page has none and never reloads by itself). */
export const buildOf = url => (/\/panel\/v\/([0-9a-f]{12})\//.exec(String(url)) || [])[1] || null;

/** The give-up time of the page: ``?givewait=SECONDS`` (for tests, up to the 15 minutes); a negative, zero or non-numeric value is refused
 * (the default), like ``?bootwait`` of panel.html. */
export function giveUpFor(search) {
  const v = Number(new URLSearchParams(search).get('givewait'));
  return Number.isFinite(v) && v > 0 ? Math.min(GIVE_UP_MS, v * 1000) : GIVE_UP_MS;
}

/** Whether a page of build ``own`` should reload for the server's build; ``tried``: the build it already reloaded for. */
export const wantsReload = (own, server, tried) => !!own && !!server && own !== server && tried !== server;

/** Why a wanted reload has to wait, or null: the link is down, the device shuts down or restarts, the game clock runs, the horn is held,
 * a dialog is open, the full-screen keyboard is open (the focus can be anywhere, its text is in a field of its own), a text field has the
 * focus or holds a change that was not saved (not after ``GIVE_UP_MS`` without any touch or key: a forgotten page still updates), or
 * somebody is using the page right now. ``quietMs``: the time since the last touch or key, or since the page started. */
export function blocked({online, s, dialog, typing, keyboard, unsaved, idleMs, quietMs = 0, giveUpMs = GIVE_UP_MS}) {
  if (!online || !s) return 'offline';
  if (s.shutdown === 'saving' || s.shutdown === 'powering_off') return 'shutdown';
  if (s.clock?.running) return 'clock';
  if (s.horn_hold?.on) return 'horn';
  if (dialog) return 'dialog';
  if (keyboard) return 'keyboard';
  if (quietMs < giveUpMs) {
    if (typing) return 'typing';
    if (unsaved) return 'unsaved';
  }
  return idleMs < QUIET_MS ? 'input' : null;
}

// without a session storage nothing could stop a loop: then the page counts as already tried and stays
const tried = server => { try { return sessionStorage.getItem(KEY); } catch { return server; } };
const note = build => { try { if (build) sessionStorage.setItem(KEY, build); else sessionStorage.removeItem(KEY); return true; } catch { return false; } };

/** Text fields (and text areas) the user changed and the page has not saved: an input event on a field of the page (the keyboard writes into
 * the original field and fires one). A change counts as unsaved while its field is on the page and holds another value than when it got the
 * focus. A page that is left drops its fields, so leaving it ends the wait. Only a field that carries ``data-autosave`` saves itself on its
 * ``change`` event (Modus: the team names): it is saved then. Every other field stays unsaved until the page is left or the give-up time. */
function changeTracker() {
  const start = new WeakMap(), changed = new Set();
  const field = e => (e.target?.matches?.(TEXT_FIELD) && !e.target.closest('.osk-full') && e.target.tagName !== 'SELECT' ? e.target : null);
  document.addEventListener('focusin', e => { const f = field(e); if (f && !start.has(f)) start.set(f, f.value); }, true);
  document.addEventListener('input', e => { const f = field(e); if (f) { if (!start.has(f)) start.set(f, ''); changed.add(f); } }, true);
  document.addEventListener('change', e => { const f = field(e); if (f && f.hasAttribute('data-autosave')) { changed.delete(f); start.set(f, f.value); } }, true);
  return () => { for (const f of changed) if (!f.isConnected) changed.delete(f); return [...changed].some(f => f.value !== start.get(f)); };
}

/** The page the server would send now is of this build (no cache). */
async function served(build) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 4000);
  try {
    const res = await fetch(location.pathname + location.search, {cache: 'no-store', credentials: 'same-origin', signal: ctl.signal});
    return res.ok && (await res.text()).includes(`/panel/v/${build}/`);
  } catch { return false; } finally { clearTimeout(timer); }
}

/** Call once, before connect(). */
export function watchBuild() {
  const own = buildOf(import.meta.url);
  let target = null, timer = null, busy = false, lastInput = 0;
  const began = performance.now();
  const giveUpMs = giveUpFor(location.search);
  const unsaved = changeTracker();
  for (const type of ['pointerdown', 'pointermove', 'pointerup', 'keydown', 'input']) {
    window.addEventListener(type, () => { lastInput = performance.now(); }, {capture: true, passive: true});
  }
  const why = () => blocked({online: isOnline(), s: state, dialog: dialogOpen(), typing: !!document.activeElement?.matches?.(TEXT_FIELD),
    keyboard: !!document.querySelector('.osk-full'), unsaved: unsaved(), idleMs: lastInput ? performance.now() - lastInput : Infinity, quietMs: performance.now() - Math.max(lastInput, began), giveUpMs});
  const stop = () => { clearInterval(timer); timer = null; };
  async function tick() {
    if (busy || !target || why()) return;
    busy = true;
    const build = target;
    const ok = await served(build);
    busy = false;
    if (!ok || build !== target || why()) return;      // not now: the next tick looks again
    stop();
    if (note(build)) location.reload();
  }
  onMessage('state', m => {
    if (!m.build) return;                              // only the first message of a connection names it
    if (m.build === own) note(null);                   // arrived: a later change back and forth counts as new again
    target = wantsReload(own, m.build, tried(m.build)) ? m.build : null;
    if (!target) return stop();
    if (!timer) timer = setInterval(tick, TICK_MS);
  });
}
