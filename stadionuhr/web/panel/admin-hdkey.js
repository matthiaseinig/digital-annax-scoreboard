// Admin > System > hockeydata key: the API key of the team search. Write-only: the page
// shows only where the key comes from ("gesetzt (Admin)", "aus Umgebung", "eingebaut") and at most its last 4 characters;
// set, replace and remove go to POST /api/hd/key, "Testen" to POST /api/hd/key/test (PIN session, JSON).
import {api, confirmDialog, h, hasKey, t, toast} from './core.js';

export const HDKEY_CARD_ID = 'hdkey-card';

const failText = e => {
  if (e && (e.status === 401 || e.status === 403)) return t('hdkey.err.session');   // the PIN session ended
  const d = e && typeof e.detail === 'object' ? e.detail : null;
  return d?.code && hasKey('hdkey.err.' + d.code) ? t('hdkey.err.' + d.code) : t('err.network');
};
const sourceText = src => t(hasKey('hdkey.src.' + src) ? 'hdkey.src.' + src : 'hdkey.src.none');

export function hdKeyCard() {
  let st = null, loadFailed = false;
  const state = h('strong'), warn = h('p.health-warn.hw-warn', {hidden: true}, t('hdkey.rejected'));
  const result = h('p.muted.small', {role: 'status', 'aria-live': 'polite'});
  const input = h('input.text-input', {type: 'password', autocomplete: 'off', spellcheck: false, maxlength: 128,
    'aria-label': t('hdkey.key')});
  const save = h('button.btn.btn-large', {onclick: () => {
    const key = input.value.trim();
    if (!key) { toast(t('hdkey.enterKey'), 'bad'); input.focus(); return; }   // empty never removes: "Entfernen" does
    send(key);
  }});
  const remove = h('button.btn.btn-large.btn-danger', {onclick: async () => {
    if (await confirmDialog(t('hdkey.removeConfirm'), {danger: true, ok: t('hdkey.remove')})) send('');
  }}, t('hdkey.remove'));
  const test = h('button.btn.btn-large', {onclick: async () => {
    test.disabled = true;
    result.textContent = t('hdkey.testing');
    try {
      const r = await api('/api/hd/key/test', {}, {quiet: true});
      result.textContent = hasKey('hdkey.test.' + r.code) ? t('hdkey.test.' + r.code) : t('err.network');
      load();
    } catch (e) { result.textContent = failText(e); }
    test.disabled = false;
  }}, t('hdkey.test'));
  const el = h('section.card.epl-admin', {id: HDKEY_CARD_ID}, h('h2', t('hdkey.title')), h('p.muted', t('hdkey.hint')),
    h('p', state), warn,
    h('label.field-label', t('hdkey.key')), input, h('div.button-col', save, test, remove), result);

  function paint() {
    const src = st?.source || null;
    if (loadFailed) {
      state.textContent = t('hdkey.statusFailed');            // never "kein Schlüssel" for an unknown state
      warn.hidden = true;
      save.textContent = t('hdkey.save');
      remove.hidden = true;
      return;
    }
    state.textContent = `${t('hdkey.source')}: ${sourceText(src)}` + (st?.last4 ? `, ${t('hdkey.endsWith')} ${st.last4}` : '');
    warn.hidden = !st?.rejected;
    save.textContent = t(src === 'admin' ? 'hdkey.replace' : 'hdkey.save');
    remove.hidden = src !== 'admin';
  }
  async function load() {
    try { st = await api('/api/hd/key', undefined, {quiet: true}); loadFailed = false; } catch { st = null; loadFailed = true; }
    paint();
  }
  async function send(key) {
    if (!key && st?.source !== 'admin') return;
    try {
      st = await api('/api/hd/key', {key}, {quiet: true});
      loadFailed = false;
      input.value = '';                         // the key leaves the page at once
      result.textContent = '';
      toast(t(key ? 'hdkey.saved' : 'hdkey.removed'));
    } catch (e) { toast(failText(e), 'bad'); return; }
    paint();
  }
  paint();
  queueMicrotask(load);
  return {el};
}
