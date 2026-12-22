// The relay part of the HockeyOnline sheet (stadionuhr/horelay): "Stadionuhr koppeln" with the scorekeeper's 8-character
// code (POST /api/ho/relay/pair), the link status (gekoppelt / verbindet / keine Verbindung / wird getrennt / falscher
// Link / getrennt), the number of entries not delivered yet, and "Trennen" (POST /api/ho/relay/unpair). Operator login
// only: the routes refuse API tokens.
// The code is never stored or shown again: the boxes are emptied as soon as it is sent.
// The code is typed into 8 boxes with a fixed dash between the groups (code-boxes.js, issue #381).
import {api, confirmDialog, h, t, toast} from './core.js';
import {codeBoxes} from './code-boxes.js';
import {errText} from './light.js';

const REFRESH_MS = 3000;     // the sheet's state paints come about every second; the local GET is cheap, not that often

/** Word and dot colour of a relay status: gekoppelt, verbindet, gekoppelt ohne Verbindung, wird getrennt, falscher
 * Link, getrennt (only a link that is gone). */
export function relayWord(st) {
  switch (st?.state) {
    case 'online': return ['ok', t('horelay.card.online')];
    case 'connecting': return ['warn', t('horelay.card.connecting')];
    case 'offline': return ['warn', t('horelay.card.offline')];
    case 'ending': return ['warn', t('horelay.card.ending')];
    case 'wrong_link': return ['bad', t('horelay.card.wrongLink')];
    default: return ['off', t('horelay.card.off')];
  }
}

const linked = st => !!st && st.paired === true;

/** The section. ``paint(s)`` is called with every state of the sheet; it reads the relay status now and then. */
export function relaySection() {
  let st = null, busy = false, last = 0;
  const code = codeBoxes({onChange: () => show(st), onEnter: () => pair()});
  const pairBtn = h('button.btn.btn-blue', {onclick: () => pair()}, t('horelay.card.pair'));
  const unpairBtn = h('button.btn', {onclick: () => unpair()}, t('horelay.card.unpair'));
  const dot = h('span.ho-dot'), word = h('span'), detail = h('p.muted');
  const form = h('div', h('p.muted', t('horelay.card.hint')), h('div.ho-code-row.cb-line', code.el, pairBtn));
  const status = h('div', h('p.ho-status', dot, word), detail, h('div.dialog-actions', unpairBtn));
  const el = h('section.pg-sheet-sec.ho-relay', h('h3', t('horelay.card.title')), form, status);

  function show(next) {
    st = next && typeof next === 'object' ? next : null;
    form.hidden = linked(st) && st.state !== 'wrong_link';
    status.hidden = !linked(st);
    pairBtn.disabled = busy || !code.complete();
    unpairBtn.disabled = busy;
    if (!linked(st)) return;
    const [cls, txt] = relayWord(st);
    dot.className = 'ho-dot ' + cls;
    word.textContent = txt;
    const parts = [];
    if (st.state === 'wrong_link') parts.push(t('horelay.card.wrongLinkHint'));
    if (st.lost > 0) parts.push(t('horelay.lost', {n: st.lost}));
    if (st.pending > 0) parts.push(t('horelay.pending', {n: st.pending}));
    detail.textContent = parts.join(' · ');
    detail.hidden = !parts.length;
  }

  async function read() {
    last = Date.now();
    try { show(await api('/api/ho/relay/status', undefined, {quiet: true})); } catch { /* not an operator: the section stays as it was */ }
  }

  async function pair() {
    if (busy || !code.complete()) return;
    const value = code.value();
    code.clear();                       // the code is single use and secret: gone from the screen at once
    busy = true; show(st);
    try {
      show(await api('/api/ho/relay/pair', {code: value}, {quiet: true}));
    } catch (e) { toast(errText(e), 'bad'); }
    busy = false; show(st);
  }

  async function unpair() {
    if (busy || !await confirmDialog(t('horelay.card.unpairConfirm'), {ok: t('horelay.card.unpair')})) return;
    busy = true; show(st);
    try {
      const out = await api('/api/ho/relay/unpair', {}, {quiet: true});
      show(out);
      if (out && out.end_pending) toast(t('horelay.card.endPending'));
    } catch (e) { toast(errText(e), 'bad'); }
    busy = false; show(st);
  }

  show(null);
  return {el, paint() { if (!busy && Date.now() - last >= REFRESH_MS) read(); }, show};
}
