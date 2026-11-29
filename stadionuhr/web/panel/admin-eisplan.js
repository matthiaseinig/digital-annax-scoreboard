// Admin > System > Eisplan (issue #19): the feed address of the rink plan. Write-only: the page shows "gesetzt" and the host,
// never the address (it holds a token); set, replace and remove go to POST /api/eisplan/config (PIN session, JSON).
import {api, confirmDialog, h, hasKey, lang, t, toast} from './core.js';

const when = iso => {
  if (!iso) return t('eplan.admin.never');
  const d = new Date(iso);
  return isNaN(d) ? '-' : d.toLocaleString(lang === 'de' ? 'de-DE' : 'en-GB', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
};
const failText = e => {
  const d = e && typeof e.detail === 'object' ? e.detail : null;
  return d?.code && hasKey('eplan.admin.err.' + d.code) ? t('eplan.admin.err.' + d.code) : (d?.message || t('err.network'));
};

export function eisplanCard() {
  let st = null;
  const state = h('strong.epl-admin-state'), last = h('span'), err = h('p.health-warn.hw-warn.epl-admin-err', {hidden: true});
  const input = h('input.text-input', {type: 'password', autocomplete: 'off', spellcheck: false, maxlength: 2000,
    placeholder: 'https://', 'aria-label': t('eplan.admin.url')});
  const save = h('button.btn.btn-large', {onclick: () => {
    const url = input.value.trim();
    if (!url) { toast(t('eplan.admin.enterUrl'), 'bad'); input.focus(); return; }      // empty never removes: "Entfernen" does, after its confirmation
    send(url);
  }});
  const remove = h('button.btn.btn-large.btn-danger', {onclick: async () => {
    if (await confirmDialog(t('eplan.admin.removeConfirm'), {danger: true, ok: t('eplan.admin.remove')})) send('');
  }}, t('eplan.admin.remove'));
  const refresh = h('button.btn.btn-large', {onclick: async () => {
    refresh.disabled = true;
    try { await api('/api/eisplan/refresh', {}, {quiet: true}); toast(t('eplan.admin.refreshing')); setTimeout(load, 2500); }
    catch (e) { toast(failText(e), 'bad'); }
    refresh.disabled = !st?.configured;
  }}, t('eplan.admin.refresh'));
  const el = h('section.card.epl-admin', h('h2', t('eplan.admin.title')), h('p.muted', t('eplan.admin.hint')),
    h('p', state, ' ', last), err,
    h('label.field-label', t('eplan.admin.url')), input, h('div.button-col', save, refresh, remove));

  function paint() {
    const on = !!st?.configured;
    state.textContent = on ? `${t('eplan.admin.set')}: ${st.host || '-'}` : t('eplan.admin.unset');
    last.textContent = on ? `${t('eplan.admin.last')}: ${when(st.last_fetch)}` : '';
    err.hidden = !on || !st.error;
    err.textContent = st?.error ? `${t('eplan.admin.error')}: ${st.error}` : '';
    save.textContent = t(on ? 'eplan.admin.replace' : 'eplan.admin.save');
    remove.hidden = !on;
    refresh.disabled = !on;
  }
  async function load() {
    try { st = await api('/api/eisplan/status', undefined, {quiet: true}); } catch { st = null; }
    paint();
  }
  async function send(url) {
    if (!url && !st?.configured) return;
    try {
      st = await api('/api/eisplan/config', {url}, {quiet: true});
      input.value = '';                         // the address leaves the page at once
      toast(t(url ? 'eplan.admin.saved' : 'eplan.admin.removed'));
    } catch (e) { toast(failText(e), 'bad'); return; }
    paint();
  }
  paint();
  queueMicrotask(load);
  return {el};
}
