// Admin > System > HockeyOnline-Gerät (issue #194, tk-relay-protocol 9.3): the one-time enrollment code from the
// operator's script is entered here once; the StadionUhr then holds a device token (never shown, never sent to the page).
// Enrolled, the card shows the owner's label and the venues hockey-online bound the device to, and "Gerät abmelden".
// GET /api/ho/device, POST /api/ho/device/enroll and /api/ho/device/revoke (PIN session, JSON).
import {api, confirmDialog, h, hasKey, session, t, toast} from './core.js';

export const HODEVICE_CARD_ID = 'hodevice-card';
const LOCAL_ONLY_AFTER = new Set(['unreachable', 'offers_off', 'unavailable', 'base_not_allowed']);

const fmtDate = iso => {
  const d = new Date(iso);
  return isNaN(d) ? '-' : d.toLocaleDateString(session.language === 'en' ? 'en-GB' : 'de-DE', {day: '2-digit', month: '2-digit', year: 'numeric'});
};
const codeOf = e => (e && typeof e.detail === 'object' && e.detail ? e.detail.code : null);
const failText = e => {
  if (e && (e.status === 401 || e.status === 403)) return t('hodevice.err.session');   // the PIN session ended
  const c = codeOf(e);
  return c && hasKey('hodevice.err.' + c) ? t('hodevice.err.' + c) : t('err.network');
};

export function hoDeviceCard() {
  let st = null, loadFailed = false, busy = false;
  const state = h('p.hodevice-state', h('strong', t('hodevice.loading')));
  const facts = h('dl.kv.hodevice-facts', {hidden: true});
  const result = h('p.muted.small', {role: 'status', 'aria-live': 'polite'});
  const code = h('input.text-input.hodevice-code', {type: 'text', autocomplete: 'off', spellcheck: false, maxlength: 24,
    autocapitalize: 'characters', placeholder: 'XXXX-XXXX-XXXX-XXXX', 'aria-label': t('hodevice.code')});
  const enrollBtn = h('button.btn.btn-large.btn-blue.hodevice-enroll', {onclick: () => enroll()}, t('hodevice.enroll'));
  const revokeBtn = h('button.btn.btn-large.btn-danger.hodevice-revoke', {onclick: () => revoke()}, t('hodevice.revoke'));
  const form = h('div.hodevice-form',
    h('label.field-label', t('hodevice.code')), code,
    h('div.button-col', enrollBtn));
  const enrolled = h('div.hodevice-enrolled', facts, h('div.button-col', revokeBtn));
  const el = h('section.card.epl-admin', {id: HODEVICE_CARD_ID}, h('h2', t('hodevice.title')), h('p.muted', t('hodevice.hint')),
    state, form, enrolled, result);

  function paint() {
    const on = !!st?.enrolled;
    form.hidden = loadFailed || on;
    enrolled.hidden = loadFailed || !on;
    facts.hidden = !on;
    if (loadFailed) { state.replaceChildren(h('strong', t('hodevice.statusFailed'))); return; }
    state.replaceChildren(h('strong', t(on ? 'hodevice.enrolled' : 'hodevice.notEnrolled')));
    if (!on) { facts.replaceChildren(); return; }
    const kv = (k, v) => [h('dt', k), h('dd', v)];
    facts.replaceChildren(
      ...kv(t('hodevice.labelShown'), st.label || t('hodevice.noLabel')),
      ...kv(t('hodevice.venue'), (st.venue || []).join('; ') || '-'),
      ...(st.enrolled_at ? kv(t('hodevice.since'), fmtDate(st.enrolled_at)) : []));
  }
  async function load() {
    try { st = await api('/api/ho/device', undefined, {quiet: true}); loadFailed = false; } catch { st = null; loadFailed = true; }
    paint();
  }
  async function enroll() {
    const c = code.value.trim();
    if (!c) { toast(t('hodevice.enterCode'), 'bad'); code.focus(); return; }
    if (busy) return;
    busy = true; enrollBtn.disabled = true; result.textContent = t('hodevice.enrolling');
    try {
      st = await api('/api/ho/device/enroll', {code: c}, {quiet: true});
      code.value = '';                               // the code leaves the page at once
      result.textContent = '';
      toast(t('hodevice.enrolledToast'));
    } catch (e) {
      result.textContent = failText(e);
      if (codeOf(e) === 'already_enrolled') await load();
    } finally { busy = false; enrollBtn.disabled = false; }
    paint();
  }
  async function revoke() {
    if (busy || !await confirmDialog(t('hodevice.revokeConfirm'), {danger: true, ok: t('hodevice.revoke')})) return;
    busy = true; revokeBtn.disabled = true; result.textContent = t('hodevice.revoking');
    try {
      const r = await api('/api/ho/device/revoke', {}, {quiet: true});
      st = r;
      result.textContent = '';
      toast(t(r && r.revoked === 'already' ? 'hodevice.revokedAlready' : 'hodevice.revokedToast'));
    } catch (e) {
      result.textContent = failText(e);
      if (LOCAL_ONLY_AFTER.has(codeOf(e))
          && await confirmDialog(t('hodevice.localOnlyConfirm'), {danger: true, ok: t('hodevice.localOnly')})) {
        try {
          st = await api('/api/ho/device/revoke', {local_only: true}, {quiet: true});
          result.textContent = t('hodevice.localOnlyDone');
        } catch (e2) { result.textContent = failText(e2); }
      }
    } finally { busy = false; revokeBtn.disabled = false; }
    paint();
  }
  paint();
  queueMicrotask(load);
  return {el};
}
