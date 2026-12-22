// hockey-online relay link (stadionuhr/horelay, slice P2a): one small status chip in the tab bar's status area (next to the
// warning chip and the time, never laid over the tabs or the clock) while the StadionUhr is paired with a hockey-online
// game. Pairing and "Stadionuhr trennen" live on the HockeyOnline sheet (ho-relay-card.js); this module only shows the
// link: connection, scorekeeper, open, missing and refused entries, weak clock sync. A narrow bar shows the dot and "HO" only, the
// whole line is the chip's label (tests/layout_audit.mjs, scenes "relay chip"). What is missing on a scoresheet (#452) comes first in the
// line and as a mark with its count ("!3") that is never cut, at every width and with several fields (tests/relay_notice_452_check.mjs).
import {api, h, isOperator, state, t} from './core.js';
import {fieldRow, visibleFields} from './fields-math.js';
import {hoSheet} from './ho.js';

const POLL_PAIRED_MS = 3000;     // a local GET on the Pi; only operators poll
const POLL_IDLE_MS = 15000;      // not paired: look now and then (a pairing from another screen)

let el = null, dot = null, line = null, multiBox = null, mark = null;
let timer = null;

/** The line for a status of GET /api/ho/relay/status, its tone ('' hidden, 'ok', 'warn' or 'bad') and ``lost``: how many entries are
 * missing on a scoresheet for good (#452). They come first: a cut line still says it. */
export function relayLine(st) {
  if (!st || st.state === 'unpaired') return {text: '', tone: '', lost: 0};
  const lost = st.lost > 0 ? st.lost : 0;
  const parts = lost > 0 ? [t('horelay.lost', {n: lost})] : [];
  parts.push(t('horelay.state.' + st.state, {s: Math.round(st.retry_in_s || 0)}));
  let tone = st.state === 'online' ? 'ok' : (st.state === 'ended' ? '' : (st.state === 'wrong_link' ? 'bad' : 'warn'));
  if (st.state === 'online' && st.peer_offline) { parts.push(t('horelay.peerOffline')); tone = 'warn'; }
  else if (st.state === 'online' && st.peer) parts.push(t('horelay.peerOnline'));
  if (st.pending > 0) parts.push(t('horelay.pending', {n: st.pending}));
  if (lost > 0) tone = 'bad';
  // the clock's own count; an older clock has none: every refused entry but those named above
  const refused = Number.isInteger(st.refused) ? st.refused
    : (st.entries || []).filter(e => e.state === 'rejected' || e.state === 'refused').length - lost;
  if (refused > 0) { parts.push(t('horelay.refused', {n: refused})); tone = 'bad'; }
  if (st.clock_sync === 'weak') parts.push(t('horelay.syncWeak'));
  // a resumed game whose sheet is another game's: nothing of it goes there (#442, HoRelay.resumed)
  if (st.apart) { parts.push(t('horelay.apart')); if (tone !== 'bad') tone = 'warn'; }
  return {text: parts.join(' · '), tone, lost};
}

/** The chip for GET /api/ho/fields with more than one field: "A ● B ● C ●" (dot: green online, amber paired without a link,
 * red wrong link, grey not paired). Always shown, so the sheet is one tap away to pair a field. The tone is the worst one. */
export function fieldsLine(ans) {
  if (!ans || !(Number(ans.count) > 1)) return null;
  const rows = visibleFields(ans).map(f => fieldRow(f));
  const tone = rows.some(r => r.paired && r.tone === 'bad') ? 'bad' : rows.some(r => r.paired && r.tone === 'warn') ? 'warn' : rows.some(r => r.paired) ? 'ok' : '';
  // a field that misses entries first, with the notice first
  const order = [...rows.filter(r => r.lost > 0), ...rows.filter(r => !(r.lost > 0))];
  const words = order.map(r => `${t('horelay.fields.field', {f: r.field})}: ${r.lost > 0 ? t('horelay.lost', {n: r.lost}) + ', ' : ''}${r.paired ? (r.connKey === 'online' ? t('horelay.fields.connected') : t('horelay.card.' + r.connKey)) : t('horelay.fields.unpaired')}`);
  return {text: words.join(' · '), tone, lost: rows.reduce((n, r) => n + (r.lost > 0 ? r.lost : 0), 0),
    fields: rows.map(r => ({field: r.field, tone: r.tone, lost: r.lost > 0 ? r.lost : 0}))};
}

/** The mark of what is missing on a scoresheet: "!" and the count, never cut (it does not shrink, the chip makes room for it). */
export const lostMark = n => (n > 0 ? '!' + n : '');

function render(st, multi = null) {
  const {text: line_, tone, fields, lost} = multi || relayLine(st);
  const text = line_ && state?.time_only ? `${line_} · ${t('cup.timeOnly')}` : line_;      // a U11 slot (#394): the link stays, nothing goes there
  el.hidden = !text;
  line.textContent = text;
  el.title = text;
  el.setAttribute('aria-label', text);
  el.dataset.tone = tone;
  el.classList.toggle('horelay-multi', !!fields);
  el.classList.toggle('horelay-has-lost', lost > 0);
  el.style.setProperty('--lost-ch', String(lostMark(lost).length || 2));
  dot.className = 'ho-dot ' + (tone || 'off');
  mark.textContent = lostMark(lost);
  mark.hidden = !(lost > 0) || !!fields;
  multiBox.replaceChildren(...(fields || []).map(f => h('span.horelay-f', f.field, h('span.ho-dot.' + f.tone),
    ...(f.lost > 0 ? [h('span.horelay-lost', lostMark(f.lost))] : []))));
}

export async function refreshRelayStatus() {
  if (!el) return;
  clearTimeout(timer);
  let st = null, multi = null;
  if (isOperator()) {
    try { multi = fieldsLine(await api('/api/ho/fields', undefined, {quiet: true})); } catch { multi = null; }   // an older Pi has no fields route
    if (!multi) { try { st = await api('/api/ho/relay/status', undefined, {quiet: true}); } catch { st = null; } }
  }
  render(st, multi);
  const active = multi ? !!multi.tone : st && st.state !== 'unpaired';
  timer = setTimeout(refreshRelayStatus, active ? POLL_PAIRED_MS : POLL_IDLE_MS);
}

/** Puts the status chip into the tab bar's status area, first in it (once); without a tab bar nothing is shown. */
export function mountRelayStatus(parent = document.querySelector('#tabbar .tab-status')) {
  if (el || !parent) return el;
  dot = h('span.ho-dot.off');
  line = h('span.horelay-text');
  mark = h('span.horelay-lost', {hidden: true, 'aria-hidden': 'true'});
  multiBox = h('span.horelay-fields');
  // a tap opens the HockeyOnline sheet from every tab (the fields: pair, unpair, status), also while a game runs
  el = h('span.chip.horelay-status', {role: 'button', tabindex: '0', hidden: true, onclick: () => hoSheet(),
    onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); hoSheet(); } }}, dot, mark, line, h('span.horelay-short', 'HO'), multiBox);
  parent.prepend(el);
  refreshRelayStatus();
  return el;
}
