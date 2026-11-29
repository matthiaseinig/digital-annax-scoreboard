// The hall light button (a Shelly relay, not Daslight; docs/LIGHTS.md "Hall light (Shelly)"): one component for the
// Licht, start and Modus page. A toggle with its state: "Hallenlicht an" / "aus" / "nicht erreichbar"; disabled with
// "Shelly nicht eingerichtet" until the Shelly is set up in Admin > Licht. The state comes with every state push
// (``hall_light``); it polls only while needed (hall-poll.js). pregame.js shares hallSet and hallText.
import {api, confirmDialog, h, t, toast} from './core.js';
import {icon} from './icons.js';
import {hallPoller} from './hall-poll.js';

const errText = e => {
  const d = e && e.detail;
  return (d && typeof d === 'object' && d.message) ? d.message : t('light.failed');
};

/** Switch the hall light; failures show the server's German text. Resolves to the new status or undefined. */
export const hallSet = on => api('/api/light/hall', {on}, {quiet: true}).catch(e => { toast(errText(e), 'bad'); });

/** The text of a hall light button: not set up, on, off, not reachable (still tappable: a tap tries again), not read yet. */
export function hallText(sh) {
  if (!sh || !sh.configured) return t('light.shelly.unconfigured');
  if (sh.state === 'on') return t('pre.light.hallOn');
  if (sh.state === 'off') return t('pre.light.hallOff');
  if (sh.state === 'unreachable') return t('pre.light.hallUnreachable');
  return t('light.hallBtn');
}

/** Paint a hall light toggle (this component, or the pregame's ``.pg-hall`` button): enabled once set up, yellow while
 * on, its text. ``busy``: a tap is in flight. */
export function paintHall(btn, sh, busy = false) {
  const on = !!sh && sh.state === 'on';
  btn.disabled = busy || !sh || !sh.configured;
  btn.classList.toggle('is-on', on);
  btn.classList.toggle('is-unreachable', !!sh && !!sh.configured && sh.state === 'unreachable');
  btn.setAttribute('aria-pressed', String(on));
  const text = btn.querySelector('.hall-btn-text, .pg-hall-text');
  if (text) text.textContent = hallText(sh);
  if (btn.classList.contains('hall-compact')) { btn.setAttribute('aria-label', hallText(sh)); btn.title = hallText(sh); }   // icon only: the text is the label and the hint
}

/** The pregame's tiny hook: the pushed ``hall_light`` merged into the page's last status (so a tap toggles from the
 * state the panel shows) and painted at once. Returns the merged status. */
export function pushHall(btn, last, hl) {
  if (!hl || hl.state === 'unknown') return last;
  const sh = {...(last || {}), ...hl};
  paintHall(btn, sh);
  return sh;
}

/** ``{el, update(state), setStatus(status), destroy()}``. ``poll: false`` for a page that reads the status itself
 * (the Licht page polls /api/light/status). ``bulb: false`` leaves out the icon (a card that shows its own).
 * ``paused()``: true while another reader feeds ``setStatus`` (the Licht page). ``compact``: the top bar's icon-only button (the text stays as its aria-label and tooltip).
 * ``confirmOff``: switching the light OFF asks first (confirmDialog, danger style; the top bar, issue #105); switching it on never asks. */
export function hallButton({poll = true, bulb = true, compact = false, confirmOff = false, paused = () => false} = {}) {
  let sh = null, busy = false;
  const text = h('span.hall-btn-text', t('light.hallBtn'));
  const el = h('button.btn.hall-btn' + (compact ? '.hall-compact' : ''), {hidden: true, disabled: true, 'aria-pressed': 'false', onclick: async () => {
    if (!sh || !sh.configured || busy) return;
    const on = sh.state !== 'on';              // the target is fixed at tap time: a confirmed "off" never turns into "on"
    if (confirmOff && !on) {
      busy = true;                             // a second press while the dialog is open does nothing
      const ok = await confirmDialog(t('light.hallOffConfirm'), {danger: true, ok: t('light.hallOffOk')});
      busy = false;
      if (!ok || !sh || sh.state !== 'on') return;   // cancelled, or the light went off meanwhile: nothing to send
    }
    busy = true;
    el.disabled = true;
    if (sh.state === 'unknown') {              // never switch on blindly: read the relay first, the next tap acts
      const s = await api('/api/light/hall', undefined, {quiet: true}).catch(e => { toast(errText(e), 'bad'); });
      busy = false;
      paint(s ? {...s, live: sh.live} : sh);
      return;
    }
    const r = await hallSet(on);
    busy = false;
    if (r) paint({...r, live: sh.live}); else paint(sh);
  }}, bulb ? icon('hall', compact ? 34 : 28) : null, text);

  function paint(s) {
    sh = s;
    el.hidden = !s;
    paintHall(el, s, busy);
  }

  const poller = poll ? hallPoller({
    load: () => api('/api/light/hall', undefined, {quiet: true}),
    onStatus: s => paint(s),
    alive: () => el.isConnected,
    // checkVisibility: a button under display:none (a hidden bar, a hidden role) is still connected and must not poll
    visible: () => !document.hidden && !paused() && (el.checkVisibility ? el.checkVisibility() : !!el.offsetParent),
  }) : null;

  return {
    el,
    /** The state push: ``state.hall_light`` (absent: no light service, the button stays hidden). */
    update(state) {
      const hl = state && state.hall_light;
      if (!hl) return;
      paint(hl);
      if (poller) poller.push(hl);
    },
    setStatus(s) { if (s) paint(s); },
    destroy() { if (poller) poller.stop(); },
  };
}
