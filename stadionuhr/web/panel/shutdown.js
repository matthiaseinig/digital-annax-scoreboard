// "Herunterfahren" in the top bar (issues #72, #105): a button for the panel itself (or the PIN-unlocked admin session),
// a dialog, then a hold button as the second step; with a game on the board a switch must be on as well.
// The server saves the game and powers off (POST /api/system/shutdown); the panel then shows a "shutting down" screen.
import {api, h, openDialog, setState, switchRow, t, toast} from './core.js';
import {icon} from './icons.js';

const HOLD_MS = 1500;

/** Press and hold: onDone() after HOLD_MS; letting go earlier starts over. The fill shows the progress. */
function holdButton(label, onDone) {
  const fill = h('span.hold-fill', {'aria-hidden': 'true'});
  const text = h('span.hold-text', label);
  const btn = h('button.btn.btn-large.btn-danger.hold-btn', {type: 'button'}, fill, text);
  let timer = null;
  const stop = () => {
    clearTimeout(timer); timer = null;
    btn.classList.remove('holding');
    text.textContent = label;
  };
  const start = () => {
    if (timer || btn.disabled) return;
    btn.classList.add('holding');
    text.textContent = t('shutdown.holding');
    timer = setTimeout(() => { stop(); onDone(); }, HOLD_MS);
  };
  btn.addEventListener('pointerdown', e => { e.preventDefault(); start(); });
  for (const ev of ['pointerup', 'pointerleave', 'pointercancel']) btn.addEventListener(ev, stop);
  btn.addEventListener('contextmenu', e => e.preventDefault());
  btn.addEventListener('keydown', e => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); start(); } });
  btn.addEventListener('keyup', stop);
  btn.addEventListener('blur', stop);
  return btn;
}

let screen = null;

/** The full-screen state, driven by the server's state ("shutdown" in /api/state, so every panel shows it, the Pi's own
 * kiosk included): nothing to tap, the power may be cut once the screen is black. It goes away again when the server
 * reports "failed" (the power-off did not work: that, and only that, is toasted) or no shutdown any more (a restarted
 * server after a reconnect: silent, never a false failure). */
export function watchShutdown(s) {
  const phase = s?.shutdown;
  if ((phase === 'saving' || phase === 'powering_off') && !screen) {
    screen = h('div.shutdown-screen', {role: 'alert'},
      h('div.shutdown-box', icon('power', 64), h('h2', t('shutdown.working')), h('p', t('shutdown.wait'))));
    document.body.append(screen);
  } else if (phase !== 'saving' && phase !== 'powering_off' && screen) {
    screen.remove();
    screen = null;
    if (phase === 'failed') toast(t('shutdown.failed'), 'bad');
  }
}

async function send(force) {
  try {
    await api('/api/system/shutdown', {confirm: true, force}, {allow: [409]});
    setState(await api('/api/state', undefined, {quiet: true}));    // the screen comes from the state
    return true;
  } catch (e) {
    if (e.status === 409) toast(String(e.detail?.message || t('shutdown.failed')), 'bad');
    return false;
  }
}

function openShutdown(info) {
  const busy = info.game_on_board || info.clock_running;
  openDialog({
    title: t('shutdown.title'),
    className: 'dialog-small dialog-shutdown',
    body: (el, close) => {
      const parts = [h('p.dialog-text', t('shutdown.text'))];
      let sure = null;
      if (busy) {
        parts.push(h('p.dialog-text.shutdown-warn', t('shutdown.gameWarn')));
        sure = switchRow(t('shutdown.force'), false, on => { hold.disabled = !on; });
        parts.push(sure.el);
      }
      const hold = holdButton(t('shutdown.hold'), async () => { if (await send(busy)) close(); });
      hold.disabled = busy;
      el.append(...parts, h('div.dialog-actions',
        h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')), hold));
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
