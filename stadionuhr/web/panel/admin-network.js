// Admin: static IP address of the StadionUhr and the overview of the
// admin credentials. Server: stadionuhr/api_netpin.py. A change applies at once and comes back by itself
// after rollback_s seconds unless another device reaches the server at the new address with the one-time token. The
// Pi itself never confirms (the touch panel always reaches its own server): on the touch panel a phone or tablet
// scans the QR code (/net-keep#<token>); a laptop that started the change confirms by itself.
import {ApiError, api, confirmDialog, h, hasKey, openDialog, t, toast, ui} from './core.js';
import {icon} from './icons.js';
import {encode, toSvg} from './qr.js';
import {HDKEY_CARD_ID} from './admin-hdkey.js';

const detailOf = e => (e && typeof e.detail === 'object' ? e.detail : null);
const codeText = (code, fallback) => (code && hasKey('net.err.' + code) ? t('net.err.' + code) : fallback);
const netErr = e => {
  const d = detailOf(e);
  return codeText(d?.code, d?.message || t('err.network'));
};
const kv = (k, v) => [h('dt', k), h('dd', v)];
const isLocalPanel = () => ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
const WAITING = ['applying', 'applied', 'stuck'];

/** POST the token to one base URL. Resolves {kind: 'ok' | 'gone' | 'self' | 'gateway' | 'retry', code}. */
async function sendConfirm(base, token) {
  try {
    const res = await fetch(base.replace(/\/$/, '') + '/api/system/net/confirm',
      {method: 'POST', body: token, headers: {'Content-Type': 'text/plain'}, cache: 'no-store'});
    if (res.ok) return {kind: 'ok'};
    const code = (await res.json().catch(() => null))?.detail?.code;
    if (res.status === 404 || res.status === 410) return {kind: 'gone', code};
    if (code === 'self_confirm') return {kind: 'self', code};
    if (code === 'gateway_unreachable') return {kind: 'gateway', code};
  } catch { /* not reachable (yet) */ }
  return {kind: 'retry'};
}

/** The text for a change that ended without being kept: "too late" only when it really was too late. */
const endText = code => (!code || code === 'expired' || code === 'not_pending' ? t('net.expired')
  : codeText(code, t('net.state.failed')));

/** The confirm window after a change: countdown, the confirm from this device (never the Pi itself) or the QR code
 *  for a phone, the change's own status (failed, confirmed elsewhere, expired), "Jetzt zurück". */
function confirmWindow(p, onDone) {
  const urls = p.confirm_urls || [];
  let phone = isLocalPanel() && urls.length > 0;
  const bases = [...new Set([...(p.same_origin ? [location.origin] : []), ...urls])];
  const end = Date.now() + p.rollback_s * 1000;
  let state = 'waiting', tick = null, tryT = null, pollT = null;
  const left = h('strong.net-countdown');
  const msg = h('p', {role: 'status'}, t('net.searching'));
  const how = h('p.muted.small');
  const intro = h('p', t('net.confirmText', {s: p.rollback_s}));
  const phoneBox = h('div.net-phone', {hidden: true});
  const goBtn = h('button.btn.btn-large.btn-blue', {hidden: true}, t('net.openNew'));
  const backBtn = h('button.btn.btn-large.btn-danger', t('net.revertNow'));
  const closeBtn = h('button.btn.btn-large', {hidden: true}, t('common.close'));
  const newBase = urls[0];
  const stop = () => { clearInterval(tick); clearTimeout(tryT); clearTimeout(pollT); };
  const showPhone = () => {
    phone = true;
    const links = urls.map(u => u.replace(/\/$/, '') + '/net-keep#' + p.token);
    phoneBox.replaceChildren(h('p', h('strong', t('net.phoneText', {s: p.rollback_s}))),
      h('div.net-qr', {html: toSvg(encode(links[0], {ecl: 'M'}))}),
      ...links.map(l => h('p.net-url', l)));
    phoneBox.hidden = false; how.hidden = true; intro.hidden = true;
    msg.textContent = t('net.phoneWaiting');
  };
  openDialog({
    title: t('net.confirmTitle'),
    dismissable: false,
    onClose: () => { stop(); onDone(); },
    body: (el, close) => {
      const finish = (s, text) => {
        if (state !== 'waiting' && state !== 'reverting') return;
        state = s; stop();
        msg.textContent = text;
        phoneBox.hidden = true;
        backBtn.hidden = true; closeBtn.hidden = false;
        // confirmed on another address, from a device that is not the panel itself: offer the new address (this
        // device has to be paired there again, cookies belong to an address)
        goBtn.hidden = !(s === 'ok' && newBase && !isLocalPanel() && !newBase.includes('//' + location.hostname));
      };
      const finishOk = () => finish('ok', t(p.kind === 'dhcp' ? 'net.confirmedDhcp' : 'net.confirmed', {address: p.address || ''}));
      const render = () => {
        const s = Math.max(0, Math.ceil((end - Date.now()) / 1000));
        left.textContent = t('net.secondsLeft', {s});
        if (s === 0 && state === 'waiting') finish('expired', t('net.expired'));
      };
      // one round over the base URLs; the next round starts only after this one has answered (never overlapping)
      const attempt = async () => {
        if (state !== 'waiting' || phone) return;
        for (const b of bases) {
          const r = await sendConfirm(b, p.token);
          if (state !== 'waiting') return;
          if (r.kind === 'ok') { finishOk(); return; }
          if (r.kind === 'gone') { finish(r.code && r.code !== 'expired' && r.code !== 'not_pending' ? 'failed' : 'expired', endText(r.code)); return; }
          if (r.kind === 'self') { showPhone(); return; }
          if (r.kind === 'gateway') msg.textContent = t('net.err.gateway_unreachable');
        }
        tryT = setTimeout(attempt, 2000);
      };
      // the change's own state on this origin: a failed apply, a confirm from the phone, the rollback
      const poll = async () => {
        if (state !== 'waiting') return;
        try {
          const st = await api('/api/system/net', undefined, {quiet: true, allow: [401, 403, 502, 503]});
          const mine = [st.pending, st.last].find(x => x && x.id === p.id);
          if (mine?.state === 'confirmed') finishOk();
          else if (mine?.state === 'failed') finish('failed', endText(mine.error || 'helper_failed'));
          else if (mine?.state === 'expired') finish('expired', t('net.expired'));
          else if (mine?.state === 'reverted') finish('reverted', t(mine.error === 'bad_backup' ? 'net.revertedDhcp' : 'net.reverted'));
          else if (mine?.state === 'reset') finish('reverted', t('net.resetDone'));
          else if (mine?.state === 'stuck') finish('stuck', t('net.state.stuck'));
        } catch { /* the old address is gone (a static change from another device): only the confirm counts */ }
        if (state === 'waiting') pollT = setTimeout(poll, 2000);
      };
      backBtn.addEventListener('click', async () => {
        state = 'reverting'; stop();
        try {
          const r = await api('/api/system/net/revert', {}, {allow: [400, 409, 410, 502, 503], quiet: true});
          finish(r?.rolled_back || r?.fallback ? 'reverted' : 'expired', t(revertKey(r)));
        } catch (e) {
          if (e instanceof ApiError && detailOf(e)?.code === 'restore_failed') finish('failed', netErr(e));
          else finish('expired', t('net.revertLater', {s: Math.max(0, Math.ceil((end - Date.now()) / 1000))}));
        }
      });
      goBtn.addEventListener('click', () => { location.href = newBase + location.pathname + location.search + location.hash; });
      closeBtn.addEventListener('click', () => close());
      how.textContent = bases.length ? t('net.confirmHow', {url: bases[bases.length - 1]}) : '';
      el.append(intro, left, msg, phoneBox, how,
        h('div.dialog-actions', backBtn, goBtn, closeBtn));
      if (phone) showPhone();
      render();
      tick = setInterval(render, 500);
      tryT = setTimeout(attempt, 800);
      pollT = setTimeout(poll, 1200);
    },
  });
}

/** Dialog for an address by hand, prefilled with what the interface has now. Resolves the body or null. */
function manualDialog(st) {
  return new Promise(resolve => {
    const input = (label, value, attrs = {}) => {
      const el = h('input.text-input', {type: 'text', inputmode: 'decimal', autocomplete: 'off', spellcheck: 'false',
        maxlength: 64, 'aria-label': label, value: value ?? '', ...attrs});
      return {el, row: h('div.field', h('label.field-label', label), el)};
    };
    const addr = input(t('net.address'), st.address);
    const prefix = input(t('net.prefix'), st.prefix ?? 24, {inputmode: 'numeric', maxlength: 2});
    const gw = input(t('net.gateway'), st.gateway);
    const dns = input(t('net.dns'), (st.dns || []).join(', '));
    openDialog({
      title: t('net.manualTitle'),
      onClose: r => resolve(r && typeof r === 'object' ? r : null),
      body: (el, close) => {
        const go = () => close({address: addr.el.value.trim(), prefix: prefix.el.value.trim(),
          gateway: gw.el.value.trim(), dns: dns.el.value.split(/[\s,;]+/).filter(Boolean)});
        el.append(addr.row, prefix.row, gw.row, dns.row, h('p.muted.small', t('net.manualHint')),
          h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')),
            h('button.btn.btn-large.btn-blue', {onclick: go}, t('net.apply'))));
      },
    });
  });
}

/** Card "Feste Adresse" for the page WLAN und Update. While a change is pending or stuck it always offers
 *  "Rückgängig" (restore the old settings) and "Zurück zu DHCP" (at once, no timer). */
/** The text for the answer of /revert: the real result (nothing was rolled back when a confirm won). */
const revertKey = r => r?.fallback === 'dhcp' ? 'net.revertedDhcp' : r?.rolled_back === false ? 'net.revertNothing' : 'net.reverted';

export function staticIpCard() {
  const info = h('dl.kv');
  const warn = h('p.muted', t('common.loading'));
  const pend = h('p.net-pending', {hidden: true});
  const keepBtn = h('button.btn.btn-large.btn-blue', icon('lock'), h('span', t('net.keep')));
  const manualBtn = h('button.btn.btn-large', icon('edit'), h('span', t('net.manual')));
  const dhcpBtn = h('button.btn.btn-large', icon('repeat'), h('span', t('net.dhcp')));
  const undoBtn = h('button.btn.btn-large.btn-danger', {hidden: true}, h('span', t('net.undo')));
  const sim = h('small.badge', {hidden: true}, t('net.simulated'));
  let st = null, busy = false, waiting = false;

  const load = async () => {
    try {
      st = await api('/api/system/net', undefined, {quiet: true, allow: [502, 503]});
    } catch (e) {
      st = null;
      warn.hidden = false; warn.textContent = e instanceof ApiError && detailOf(e) ? netErr(e) : t('net.unavailable');
      [keepBtn, manualBtn, dhcpBtn, undoBtn].forEach(b => { b.disabled = true; });
      return;
    }
    sim.hidden = !st.simulated;
    const ok = st.available && st.interface;
    warn.hidden = !!ok;
    if (!st.available) warn.textContent = codeText(st.error, t('net.unavailable'));
    else if (!st.interface) warn.textContent = t('net.err.no_connection');
    const manual = st.method === 'manual';
    info.replaceChildren(...(ok ? [
      ...kv(t('net.interface'), `${st.interface} · ${st.type === 'wifi' ? t('net.wifi') : t('net.ethernet')}`),
      ...kv(t('net.connection'), st.connection || '-'),
      ...kv(t('net.method'), manual ? t('net.methodStatic') : t('net.methodDhcp')),
      ...kv(t('net.address'), st.address ? `${st.address}/${st.prefix}` : '-'),
      ...kv(t('net.gateway'), st.gateway || '-'),
      ...kv(t('net.dns'), (st.dns || []).join(', ') || '-')] : []));
    const p = st.pending;
    waiting = !!p && WAITING.includes(p.state);
    pend.hidden = !p;
    if (p) {
      pend.textContent = p.state === 'stuck' ? t('net.state.stuck')
        : waiting ? t('net.pendingNow', {s: Math.round(p.remaining_s)})
          : p.state === 'failed' ? endText(p.error || 'helper_failed')
            : p.state === 'reverted' && p.error === 'bad_backup' ? t('net.revertedDhcp') : t('net.state.' + p.state);
    }
    // a pending or stuck change: "Rückgängig" and "Zurück zu DHCP" (even without a working connection)
    keepBtn.hidden = manual || waiting; manualBtn.hidden = waiting;
    dhcpBtn.hidden = !manual && !waiting; undoBtn.hidden = !waiting;
    [keepBtn, manualBtn].forEach(b => { b.disabled = busy || !ok || waiting; });
    dhcpBtn.disabled = busy || (!ok && !waiting);
    undoBtn.disabled = busy;
  };

  const start = async (path, body) => {
    busy = true; load();
    try {
      const p = await api(path, body, {allow: [400, 409, 502, 503], quiet: true});
      confirmWindow(p, () => { busy = false; load(); });
    } catch (e) {
      busy = false; toast(netErr(e), 'bad'); load();
    }
  };
  const act = async (path, done) => {
    busy = true; load();
    try {
      toast(done(await api(path, {}, {allow: [400, 409, 410, 502, 503], quiet: true})));
    } catch (e) {
      toast(netErr(e), 'bad');
    }
    busy = false; load();
  };
  keepBtn.addEventListener('click', async () => {
    if (!st) return;
    if (await confirmDialog(t('net.keepConfirm', {address: st.address}), {ok: t('net.keep')})) start('/api/system/net/static', {keep: true});
  });
  manualBtn.addEventListener('click', async () => {
    if (!st) return;
    const body = await manualDialog(st);
    if (body) start('/api/system/net/static', body);
  });
  dhcpBtn.addEventListener('click', async () => {
    if (waiting) {
      if (await confirmDialog(t('net.resetConfirm'), {ok: t('net.dhcp')})) act('/api/system/net/reset', () => t('net.resetDone'));
    } else if (await confirmDialog(t('net.dhcpConfirm'), {ok: t('net.dhcp')})) start('/api/system/net/dhcp', {});
  });
  undoBtn.addEventListener('click', () => act('/api/system/net/revert',
    r => t(revertKey(r))));
  load();
  return {
    el: h('section.card.net-card',
      h('h2', t('net.title'), ' ', sim), h('p.muted.small', t('net.why')), warn, info, pend,
      h('div.button-wrap.mt', keepBtn, manualBtn, undoBtn, dhcpBtn)),
    refresh: load,
    destroy: () => {},
  };
}

/** Card "Zugangsdaten" for the System page: every admin credential and where it is changed or renewed.
 *  ``onPin`` opens the PIN change (admin.js keeps it). */
export function credentialsCard(onPin) {
  const row = (title, sub, label, route) => h('div.device-row',
    h('div.device-info', h('strong', title), h('small.muted', sub)),
    h('button.btn', {onclick: () => ui.navigate(route)}, label));
  return h('section.card.cred-card',
    h('h2', t('cred.title')),
    h('p.muted.small', t('cred.hint')),
    h('div.device-row', h('div.device-info', h('strong', t('cred.pin')), h('small.muted', t('cred.pinSub'))),
      h('button.btn', {onclick: onPin}, t('cred.change'))),
    row(t('cred.tokens'), t('cred.tokensSub'), t('cred.manage'), '#admin/api'),
    row(t('cred.devices'), t('cred.devicesSub'), t('cred.manage'), '#admin/remote'),
    row(t('cred.override'), t('cred.overrideSub'), t('cred.renew'), '#admin/override'),
    row(t('cred.shelly'), t('cred.shellySub'), t('cred.change'), '#admin/light'),
    h('div.device-row', h('div.device-info', h('strong', t('cred.hdkey')), h('small.muted', t('cred.hdkeySub'))),
      h('button.btn', {onclick: () => document.getElementById(HDKEY_CARD_ID)?.scrollIntoView({behavior: 'smooth', block: 'start'})},
        t('cred.change'))));
}
