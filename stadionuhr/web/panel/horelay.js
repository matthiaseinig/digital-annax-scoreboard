// hockey-online relay link (stadionuhr/horelay, slice P2a): one small status chip in the tab bar's status area (next to the
// warning chip and the time, never laid over the tabs or the clock) while the StadionUhr is paired with a hockey-online
// game. Pairing and "Stadionuhr trennen" live on the HockeyOnline sheet (ho-relay-card.js); this module only shows the
// link: connection, scorekeeper, open and refused entries, weak clock sync. A narrow bar shows the dot and "HO" only, the
// whole line is the chip's label (tests/layout_audit.mjs, scenes "relay chip").
import {api, h, isOperator, t} from './core.js';

const POLL_PAIRED_MS = 3000;     // a local GET on the Pi; only operators poll
const POLL_IDLE_MS = 15000;      // not paired: look now and then (a pairing from another screen)

let el = null, dot = null, line = null;
let timer = null;

/** The line for a status of GET /api/ho/relay/status, and its tone: '' (hidden), 'ok', 'warn' or 'bad'. */
export function relayLine(st) {
  if (!st || st.state === 'unpaired') return {text: '', tone: ''};
  const parts = [t('horelay.state.' + st.state, {s: Math.round(st.retry_in_s || 0)})];
  let tone = st.state === 'online' ? 'ok' : (st.state === 'ended' ? '' : (st.state === 'wrong_link' ? 'bad' : 'warn'));
  if (st.state === 'online' && st.peer_offline) { parts.push(t('horelay.peerOffline')); tone = 'warn'; }
  else if (st.state === 'online' && st.peer) parts.push(t('horelay.peerOnline'));
  if (st.pending > 0) parts.push(t('horelay.pending', {n: st.pending}));
  const refused = (st.entries || []).filter(e => e.state === 'rejected' || e.state === 'refused').length;
  if (refused > 0) { parts.push(t('horelay.refused', {n: refused})); tone = 'bad'; }
  if (st.clock_sync === 'weak') parts.push(t('horelay.syncWeak'));
  return {text: parts.join(' · '), tone};
}

function render(st) {
  const {text, tone} = relayLine(st);
  el.hidden = !text;
  line.textContent = text;
  el.title = text;
  el.setAttribute('aria-label', text);
  el.dataset.tone = tone;
  dot.className = 'ho-dot ' + (tone || 'off');
}

export async function refreshRelayStatus() {
  if (!el) return;
  clearTimeout(timer);
  let st = null;
  if (isOperator()) {
    try { st = await api('/api/ho/relay/status', undefined, {quiet: true}); } catch { st = null; }
  }
  render(st);
  timer = setTimeout(refreshRelayStatus, st && st.state !== 'unpaired' ? POLL_PAIRED_MS : POLL_IDLE_MS);
}

/** Puts the status chip into the tab bar's status area, first in it (once); without a tab bar nothing is shown. */
export function mountRelayStatus(parent = document.querySelector('#tabbar .tab-status')) {
  if (el || !parent) return el;
  dot = h('span.ho-dot.off');
  line = h('span.horelay-text');
  el = h('span.chip.horelay-status', {role: 'status', 'aria-live': 'polite', hidden: true}, dot, line, h('span.horelay-short', 'HO'));
  parent.prepend(el);
  refreshRelayStatus();
  return el;
}
