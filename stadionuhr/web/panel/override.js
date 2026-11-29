// Admin: Notfall-Zugang (emergency override, docs/SPEC.md 5.2). If the touch display breaks, anyone with the printed
// sheet scans its QR code and the phone, tablet or laptop becomes an operator (admin settings still need the PIN).
// The server returns the plain code once, on creation, together with the QR codes for the sheet; it lives only in this
// page's memory until the admin leaves. The Wi-Fi name and password for the optional Wi-Fi QR are typed here at print
// time and never leave the browser (no API call, no storage).
import {api, confirmDialog, h, lang, openDialog, t, toast} from './core.js';
import {adminOnly, deviceRow, subHead} from './admin.js';
import {icon} from './icons.js';
import {encode, toSvg, wifiPayload} from './qr.js';

const fmtDate = s => (s ? new Date(s * 1000).toLocaleDateString(lang === 'de' ? 'de-DE' : 'en-GB', {day: '2-digit', month: '2-digit', year: 'numeric'}) : '');

/** Regenerate or disable: asks whether the devices paired with the old sheet lose access too. Resolves null on cancel. */
function askRevoke(text, okLabel) {
  return new Promise(resolve => {
    openDialog({title: t('common.confirmTitle'), className: 'dialog-small', onClose: r => resolve(typeof r === 'object' ? r : null), body: (el, close) => {
      const cb = h('input', {type: 'checkbox'});
      el.append(h('p.dialog-text', text),
        h('label.ovr-check', cb, h('span', t('override.revokeOld'))),
        h('div.dialog-actions',
          h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')),
          h('button.btn.btn-large.btn-danger', {onclick: () => close({revoke_devices: cb.checked})}, okLabel)));
    }});
  });
}

/** The printable sheet. ``created`` is the creation response; ``wifi`` what the admin typed (never sent). */
function sheet(created, wifi) {
  const qrBox = (svg, label) => h('figure.ovr-qr', h('div.ovr-qr-img', {html: svg}), h('figcaption', label));
  const [main, second] = created.urls;
  const ssid = wifi.ssid.trim();
  const steps = h('ol.ovr-steps',
    h('li', ssid ? t('override.step1', {ssid}) : t('override.step1NoSsid')),
    h('li', t('override.step2')),
    h('li', t('override.step3')));
  const qrs = h('div.ovr-qrs', qrBox(created.qr[0], second ? t('override.qrName') : t('override.qrOne')));
  if (second) qrs.append(qrBox(created.qr[1], t('override.qrIp')));
  let wifiBlock = null;
  if (ssid) {
    const svg = toSvg(encode(wifiPayload(ssid, wifi.password), {ecl: 'M'}));
    wifiBlock = h('div.ovr-wifi', qrBox(svg, t('override.wifiQr', {ssid})),
      h('div', h('p', h('strong', t('override.wifiName')), ' ', ssid),
        wifi.showPassword && wifi.password ? h('p', h('strong', t('override.wifiPassword')), ' ', wifi.password) : null,
        h('p.ovr-small', t('override.wifiHint'))));
  }
  return h('article.ovr-sheet', {lang},
    h('header', h('h1', t('override.sheetTitle')), h('p.ovr-lead', t('override.sheetLead'))),
    steps,
    qrs,
    h('div.ovr-urls',
      h('p', h('span.ovr-small', t('override.urlLabel')), h('br'), h('code', main)),
      second ? h('p', h('span.ovr-small', t('override.urlIpLabel')), h('br'), h('code', second)) : null,
      second ? h('p.ovr-small', t('override.ipChanges')) : null),
    wifiBlock,
    h('footer',
      h('p', t('override.keepSafe')),
      h('p.ovr-small', t('override.created', {date: fmtDate(created.created_at)}) + ' ' + t('override.newInvalidates'))));
}

function printSheet(node, paper) {
  document.getElementById('print-root')?.remove();     // left over if a browser skipped afterprint
  document.getElementById('print-page')?.remove();
  const root = h('div.print-root');
  root.id = 'print-root';
  root.append(node.cloneNode(true));
  const page = document.createElement('style');
  page.id = 'print-page';
  // no page margin: Chrome paints it with the dark panel canvas. The sheet pads itself instead (print CSS).
  page.textContent = `@page { size: ${paper} portrait; margin: 0; }`;
  document.body.append(root, page);
  document.documentElement.classList.add('print-sheet');
  document.body.classList.add('print-sheet', 'print-' + paper.toLowerCase());
  const done = () => {
    root.remove();
    page.remove();
    document.documentElement.classList.remove('print-sheet');
    document.body.classList.remove('print-sheet', 'print-a4', 'print-a5');
    window.removeEventListener('afterprint', done);
  };
  window.addEventListener('afterprint', done);
  window.print();
}

export const overridePage = adminOnly({
  mount(view) {
    let created = null;                 // the one-time creation response (holds the plain code)
    const wifi = {ssid: '', password: '', showPassword: false};
    let paper = 'A4';
    const status = h('div.ovr-status');
    const actions = h('div.card-actions');
    const printArea = h('div.ovr-print');
    const list = h('div.device-list');

    const load = async () => {
      try {
        const r = await api('/api/override', undefined, {quiet: true});
        render(r);
      } catch { list.replaceChildren(h('p.muted', t('remote.loadFailed'))); }
    };
    const create = async revoke => {
      try {
        created = await api('/api/override', {revoke_devices: !!revoke});
        render(created);
        if (created.revoked) toast(t('override.revoked', {n: created.revoked}));
      } catch { /* toast shown by api() */ }
    };
    const render = r => {
      status.replaceChildren(r.configured
        ? h('p', h('span.chip.chip-ok', t('override.active')), ' ', t('override.since', {date: fmtDate(r.created_at)}))
        : h('p', h('span.chip', t('override.inactive'))));
      actions.replaceChildren(
        r.configured
          ? h('button.btn.btn-large', {onclick: async () => {
            const a = await askRevoke(t('override.regenConfirm'), t('override.regen'));
            if (a) create(a.revoke_devices);
          }}, icon('repeat'), h('span', t('override.regen')))
          : h('button.btn.btn-large.btn-blue', {onclick: () => create(false)}, icon('qr'), h('span', t('override.create'))),
        ...(r.configured ? [h('button.btn.btn-large', {onclick: async () => {
          const a = await askRevoke(t('override.disableConfirm'), t('override.disable'));
          if (!a) return;
          const res = await api('/api/override/disable', a).catch(() => null);
          if (res) { created = null; render(res); }
        }}, t('override.disable'))] : []));
      const devs = r.devices || [];
      list.replaceChildren(...(devs.length ? devs.map(d => deviceRow(d, load)) : [h('p.muted', t('override.noDevices'))]));
      renderPrint();
    };
    const preview = h('div.ovr-preview');
    const redraw = () => { if (created) preview.replaceChildren(sheet(created, wifi)); };
    const renderPrint = () => {
      if (!created) {
        printArea.replaceChildren(h('p.muted', t('override.printOnlyNow')));
        return;
      }
      const ssid = h('input.text-input', {type: 'text', maxlength: 32, autocomplete: 'off', spellcheck: 'false', placeholder: t('override.ssidPh'), 'aria-label': t('override.ssid')});
      const pass = h('input.text-input', {type: 'password', maxlength: 63, autocomplete: 'off', placeholder: t('override.passwordPh'), 'aria-label': t('override.password')});
      const show = h('input', {type: 'checkbox'});
      ssid.value = wifi.ssid;
      pass.value = wifi.password;
      show.checked = wifi.showPassword;
      ssid.addEventListener('input', () => { wifi.ssid = ssid.value; redraw(); });
      pass.addEventListener('input', () => { wifi.password = pass.value; redraw(); });
      show.addEventListener('change', () => { wifi.showPassword = show.checked; redraw(); });
      const paperBtns = ['A4', 'A5'].map(p => h('button.btn.seg' + (p === paper ? '.selected' : ''), {onclick: () => {
        paper = p;
        paperBtns.forEach(b => b.classList.toggle('selected', b.textContent === p));
        preview.dataset.paper = p;
      }}, p));
      preview.dataset.paper = paper;
      printArea.replaceChildren(
        h('p.nag', t('override.onlyNow')),
        h('div.ovr-form',
          h('label.fld', h('span.field-label', t('override.ssid')), ssid),
          h('label.fld', h('span.field-label', t('override.password')), pass),
          h('label.ovr-check', show, h('span', t('override.showPassword'))),
          h('p.muted.small', t('override.wifiLocal')),
          h('div.fld', h('span.field-label', t('override.paper')), h('div.seg-row', paperBtns)),
          h('div.card-actions', h('button.btn.btn-large.btn-blue', {onclick: () => printSheet(preview.firstChild, paper)}, icon('download'), h('span', t('override.print'))))),
        preview);
      redraw();
    };

    view.append(h('div.page.page-scroll.page-override',
      subHead(t('admin.override')),
      h('div.remote-grid',
        h('section.card',
          h('h2', t('override.sheet')),
          h('p.muted', t('override.intro')),
          status,
          actions),
        h('section.card',
          h('h2', t('override.devices')),
          list)),
      h('section.card.ovr-print-card', h('h2', t('override.printTitle')), printArea)));
    load();
    const timer = setInterval(async () => {
      // refresh the device list only: the plain code must survive (it is not in GET /api/override)
      const r = await api('/api/override', undefined, {quiet: true}).catch(() => null);
      if (r) list.replaceChildren(...((r.devices || []).length ? r.devices.map(d => deviceRow(d, load)) : [h('p.muted', t('override.noDevices'))]));
    }, 5000);
    return {destroy: () => { clearInterval(timer); created = null; }};
  },
});
