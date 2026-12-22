// Admin > System > Bildschirme: the hockey-signage screens on the rink network (docs/SIGNAGE.md). The StadionUhr pairs with
// a screen (its address and the 8-character code of the screen's admin page) and switches it by mode. The token never
// reaches this page: the list shows a status per screen (a fixed code), add and remove go to /api/signage (PIN session).
import {api, confirmDialog, h, hasKey, lang, t, toast} from './core.js';

export const SIGNAGE_CARD_ID = 'signage-card';
const POLL_MS = 5000;

const failText = e => {
  if (e && (e.status === 401 || e.status === 403)) return t('signage.err.session');   // the PIN session ended
  const d = e && typeof e.detail === 'object' ? e.detail : null;
  return d?.code && hasKey('signage.err.' + d.code) ? t('signage.err.' + d.code) : t('err.network');
};
const modeText = m => t(hasKey('signage.mode.' + m) ? 'signage.mode.' + m : 'signage.mode.idle');
const when = sec => sec
  ? new Date(sec * 1000).toLocaleTimeString(lang === 'de' ? 'de-DE' : 'en-GB', {hour: '2-digit', minute: '2-digit'}) : '';

function statusText(s) {
  if (s.state === 'error') return t(hasKey('signage.status.' + s.code) ? 'signage.status.' + s.code : 'signage.status.failed');
  if (s.state === 'ok') {
    const what = s.action === 'clear' ? t('signage.status.cleared') : t('signage.status.sent', {mode: modeText(s.mode)});
    return `${what} (${when(s.at)})`;
  }
  return t('signage.status.new');
}

export function signageCard() {
  let timer = null;
  const list = h('div'), current = h('p.muted.small'), result = h('p.muted.small', {role: 'status', 'aria-live': 'polite'});
  const address = h('input.text-input', {type: 'text', autocomplete: 'off', spellcheck: false, maxlength: 100,
    placeholder: '192.168.1.50', 'aria-label': t('signage.address')});
  const code = h('input.text-input', {type: 'text', autocomplete: 'off', spellcheck: false, maxlength: 20,
    'aria-label': t('signage.code')});     // 20: a code typed with a separator (ABCD-2345) fits, the server drops spaces and hyphens
  const name = h('input.text-input', {type: 'text', autocomplete: 'off', maxlength: 40, 'aria-label': t('signage.name')});
  const pairBtn = h('button.btn.btn-large', {onclick: async () => {
    if (!address.value.trim() || !code.value.trim() || !name.value.trim()) { toast(t('signage.fill'), 'bad'); return; }
    pairBtn.disabled = true;
    result.textContent = t('signage.pairing');
    try {
      await api('/api/signage/screens', {address: address.value.trim(), code: code.value.trim(), name: name.value.trim()}, {quiet: true});
      address.value = code.value = name.value = '';             // the one-time code leaves the page at once
      result.textContent = '';
      toast(t('signage.paired'));
      await load();
    } catch (e) { result.textContent = failText(e); }
    pairBtn.disabled = false;
  }}, t('signage.pair'));
  const sendBtn = h('button.btn.btn-large', {onclick: async () => {
    try { await api('/api/signage/send', {}, {quiet: true}); toast(t('signage.sentNow')); setTimeout(load, 1500); } catch (e) { toast(failText(e), 'bad'); }
  }}, t('signage.sendNow'));
  const el = h('section.card.epl-admin', {id: SIGNAGE_CARD_ID}, h('h2', t('signage.title')), h('p.muted', t('signage.hint')),
    current, list, h('div.button-col', sendBtn),
    h('h3.mt', t('signage.add')), h('p.muted.small', t('signage.addHint')),
    h('label.field-label', t('signage.address')), address, h('label.field-label', t('signage.code')), code,
    h('label.field-label', t('signage.name')), name, h('div.button-col', pairBtn), result);

  function paint(st) {
    current.textContent = `${t('signage.current')}: ${modeText(st.mode)}`;
    sendBtn.hidden = !st.screens.length;
    if (!st.screens.length) { list.replaceChildren(h('p.muted', t('signage.empty'))); return; }
    list.replaceChildren(...st.screens.map(s => h('div.device-row',
      h('div.device-info', h('strong', s.name), h('small.muted', s.url),
        h('small' + (s.state === 'error' ? '.health-warn.hw-warn' : '.muted'), statusText(s))),
      h('button.btn.btn-danger', {onclick: async () => {
        if (!await confirmDialog(t('signage.removeConfirm', {name: s.name}), {danger: true, ok: t('signage.remove')})) return;
        try { await api('/api/signage/screens/' + s.id, undefined, {method: 'DELETE', quiet: true}); toast(t('signage.removed')); await load(); }
        catch (e) { toast(failText(e), 'bad'); }
      }}, t('signage.remove')))));
  }
  async function load() {
    try { paint(await api('/api/signage', undefined, {quiet: true})); }
    catch { list.replaceChildren(h('p.health-warn.hw-warn', t('signage.loadFailed'))); }
  }
  timer = setInterval(() => { if (!el.isConnected) { clearInterval(timer); return; } if (document.visibilityState === 'visible') load(); }, POLL_MS);
  queueMicrotask(load);
  return {el};
}
