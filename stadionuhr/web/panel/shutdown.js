// "Herunterfahren" and "Neu starten" in the top bar (issues #72, #105, #163): a button for the panel itself (or the PIN-unlocked admin
// session), a dialog, then a hold button for each as the second step; with a game on the board a switch must be on as well.
// The server saves the game and powers off or restarts (POST /api/system/shutdown, /api/system/restart); every panel then shows which.
import {api, h, openDialog, setState, switchRow, t, toast} from './core.js';
import {icon} from './icons.js';

const HOLD_MS = 1500;

/** Press and hold: onDone() after HOLD_MS; letting go earlier starts over. The fill shows the progress. */
export function holdButton({label, ic, cls, onDone}) {
  const fill = h('span.hold-fill', {'aria-hidden': 'true'});
  const hint = h('small.hold-hint', t('shutdown.hold'));
  const btn = h('button.btn.btn-large.hold-btn.' + cls, {type: 'button'}, fill, icon(ic, 34), h('span.hold-text', label, hint));
  let timer = null;
  // another touch anywhere else (a second finger, the scrim) ends the hold; a dialog closed meanwhile (Escape, the cross, the scrim,
  // a cancel key) takes the button off the page, and a hold never completes on a button that is not on the page
  const elsewhere = e => { if (!btn.contains(e.target)) stop(); };
  const stop = () => {
    clearTimeout(timer); timer = null;
    document.removeEventListener('pointerdown', elsewhere, true);
    btn.classList.remove('holding');
    hint.textContent = t('shutdown.hold');
  };
  const start = () => {
    if (timer || btn.disabled) return;
    btn.classList.add('holding');
    hint.textContent = t('shutdown.holding');
    document.addEventListener('pointerdown', elsewhere, true);
    timer = setTimeout(() => { const live = btn.isConnected; stop(); if (live) onDone(); }, HOLD_MS);
  };
  btn.addEventListener('pointerdown', e => { e.preventDefault(); start(); });
  for (const ev of ['pointerup', 'pointerleave', 'pointercancel']) btn.addEventListener(ev, stop);
  btn.addEventListener('contextmenu', e => e.preventDefault());
  btn.addEventListener('keydown', e => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); start(); } });
  btn.addEventListener('keyup', stop);
  btn.addEventListener('blur', stop);
  return btn;
}

// the words of the two actions: the state's "shutdown_action" (an older server names none: a shutdown)
const TEXTS = {
  poweroff: {working: 'shutdown.working', wait: 'shutdown.wait', failed: 'shutdown.failed', ic: 'power'},
  restart: {working: 'shutdown.restarting', wait: 'shutdown.restartWait', failed: 'shutdown.restartFailed', ic: 'restart'},
};

let screen = null;

/** The full-screen state, driven by the server's state ("shutdown" in /api/state, so every panel shows it, the Pi's own
 * kiosk included): nothing to tap; it says whether the device goes off (the power may be cut once the screen is black) or restarts
 * (the power stays on). It goes away again when the server reports "failed" (the power-off or the restart did not work: that, and
 * only that, is toasted) or no shutdown any more (a restarted server after a reconnect: silent, never a false failure). */
export function watchShutdown(s) {
  const phase = s?.shutdown;
  const text = TEXTS[s?.shutdown_action] || TEXTS.poweroff;
  if ((phase === 'saving' || phase === 'powering_off') && !screen) {
    screen = h('div.shutdown-screen', {role: 'alert'},
      h('div.shutdown-box', icon(text.ic, 64), h('h2', t(text.working)), h('p', t(text.wait))));
    document.body.append(screen);
  } else if (phase !== 'saving' && phase !== 'powering_off' && screen) {
    screen.remove();
    screen = null;
    if (phase === 'failed') toast(t(text.failed), 'bad');
  }
}

async function send(action, force) {
  try {
    await api(action === 'restart' ? '/api/system/restart' : '/api/system/shutdown', {confirm: true, force}, {allow: [409]});
    setState(await api('/api/state', undefined, {quiet: true}));    // the screen comes from the state
    return true;
  } catch (e) {
    if (e.status === 409) toast(String(e.detail?.message || t(TEXTS[action].failed)), 'bad');
    return false;
  }
}

function openShutdown(info) {
  const busy = info.game_on_board || info.clock_running;
  openDialog({
    title: t('shutdown.title'),
    className: 'dialog-small dialog-shutdown',
    body: (el, close) => {
      const hold = (action, label, cls) => holdButton({label: t(label), ic: TEXTS[action].ic, cls, onDone: async () => { if (await send(action, busy)) close(); }});
      const holds = [hold('restart', 'shutdown.restart', 'btn-restart'), hold('poweroff', 'shutdown.off', 'btn-danger')];
      const parts = [h('p.dialog-text', t('shutdown.text'))];
      if (busy) {
        parts.push(h('p.dialog-text.shutdown-warn', t('shutdown.gameWarn')), switchRow(t('shutdown.force'), false, on => holds.forEach(b => { b.disabled = !on; })).el);
        holds.forEach(b => { b.disabled = true; });
      }
      el.append(...parts, h('div.hold-row', ...holds), h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel'))));
    },
  });
}

/** The top bar's button (issue #105: right of the clock, icon only; the text is the aria-label and the tooltip). Hidden until the
 * server says this client may shut the device down. */
export function shutdownButton() {
  const btn = h('button.btn.shutdown-btn', {hidden: true, type: 'button', onclick: async () => {
    try { openShutdown(await api('/api/system/shutdown', undefined, {quiet: true})); } catch { /* toast or role change handled */ }
  }, 'aria-label': t('shutdown.btn'), title: t('shutdown.btn')}, icon('power', 28));
  api('/api/system/shutdown', undefined, {quiet: true}).then(s => { btn.hidden = !s.allowed; }).catch(() => {});
  return btn;
}
