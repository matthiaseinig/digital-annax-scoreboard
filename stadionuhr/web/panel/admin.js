// Admin (behind the PIN): home with tiles, Fernbedienung, System (DESIGN-PANEL 3.6, section 2). Notfall-Zugang: override.js.
import {ApiError, api, confirmDialog, h, hasKey, isAdmin, lang, openDialog, session, setState, state, switchRow, t, toast, ui} from './core.js';
import {pinPad} from './dialogs.js';
import {icon} from './icons.js';
import {credentialsCard, staticIpCard} from './admin-network.js';
import {eisplanCard} from './admin-eisplan.js';
import {eismeisterLinkCard} from './admin-eismeister.js';
import {venueCard} from './admin-venue.js';
import {hdKeyCard} from './admin-hdkey.js';
import {signageCard} from './admin-signage.js';
import {hoDeviceCard} from './admin-hodevice.js';
import {lineTestCard} from './admin-linetest.js';
import {testmodePage as testmodeBody} from './admin-testmode.js';
import {setDisplayOffMinutes, setScreensaverMinutes} from './screensaver.js';
import {cupSettingsCard} from './cup.js';

const fmtTime = v => {
  if (v === null || v === undefined || v === '') return '-';
  const d = typeof v === 'number' ? new Date(v < 1e12 ? v * 1000 : v) : new Date(v);
  return isNaN(d) ? String(v) : d.toLocaleString(lang === 'de' ? 'de-DE' : 'en-GB', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
};

/** The PIN pad that unlocks admin. On success the app re-renders the current route as admin. */
export function unlockView(view, {subtitle} = {}) {
  view.append(h('div.page.page-pin',
    h('div.pin-side',
      h('div.pin-lock', icon('lock', 48)),
      h('h1', t('admin.title')),
      h('p.muted', subtitle || t('admin.pinPrompt')),
      session.pin_is_default ? h('p.nag', t('admin.nagShort')) : null),
    pinPad({
      okLabel: t('admin.unlock'),
      onSubmit: async pin => {
        try {
          const s = await api('/api/admin/unlock', {pin}, {allow: [400, 401, 403]});
          if (s && typeof s === 'object' && s.role) Object.assign(session, s);
          else session.role = 'admin';
          ui.onSessionChange();
          return true;
        } catch (e) {
          if ([400, 401, 403].includes(e.status)) return false;
          return true;
        }
      },
    })));
  return {};
}

/** Wraps an admin page: shows the PIN pad until the session is admin. */
export function adminOnly(page) {
  return {
    mount(view, ...rest) {
      if (!isAdmin()) return unlockView(view);
      return page.mount(view, ...rest);
    },
  };
}

export function nag() {
  return session.pin_is_default ? h('div.nag-banner', {role: 'alert'}, icon('lock', 22), h('span', t('admin.nag')),
    h('button.btn.btn-blue', {onclick: () => ui.navigate('#admin/system')}, t('admin.nagAction'))) : null;
}

export function subHead(title) {
  return h('header.page-head',
    h('button.btn', {onclick: () => ui.navigate('#admin'), 'aria-label': t('common.back')}, icon('back')),
    h('h1', title));
}

async function lock() {
  await api('/api/admin/lock', {}).catch(() => {});
  session.role = 'operator';
  session.admin_until = null;
  ui.onSessionChange();
}

// ---- Admin home ---------------------------------------------------------------------------------------
export const adminHome = adminOnly({
  mount(view) {
    const until = h('span.muted');
    const tick = () => {
      if (!session.admin_until) { until.textContent = ''; return; }
      const end = typeof session.admin_until === 'number' ? (session.admin_until < 1e12 ? session.admin_until * 1000 : session.admin_until) : Date.parse(session.admin_until);
      const left = Math.max(0, Math.round((end - Date.now()) / 1000));
      until.textContent = t('admin.lockIn', {time: `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`});
    };
    tick();
    const timer = setInterval(tick, 1000);
    const tile = (route, ic, title, sub) => h('button.tile.tile-admin', {onclick: () => ui.navigate(route)}, icon(ic, 30), h('span.tile-title', title), h('span.tile-sub', sub));
    view.append(h('div.page.page-scroll.page-admin',
      h('header.page-head', h('h1', t('admin.title')), until,
        h('button.btn.btn-large', {onclick: lock}, icon('lock'), h('span', t('admin.lock')))),
      nag(),
      h('div.tile-grid',
        tile('#admin/remote', 'qr', t('admin.remote'), t('admin.remoteSub')),
        tile('#admin/override', 'unlock', t('admin.override'), t('admin.overrideSub')),
        tile('#admin/api', 'lock', t('admin.api'), t('admin.apiSub')),
        tile('#admin/lab', 'signal', t('admin.lab'), t('admin.labSub')),
        tile('#admin/commands', 'keys', t('admin.commands'), t('admin.commandsSub')),
        tile('#admin/experimental', 'flask', t('admin.experimental'), t('admin.experimentalSub')),
        tile('#admin/network', 'repeat', t('admin.network'), t('admin.networkSub')),
        tile('#admin/light', 'bulb', t('admin.light'), t('admin.lightSub')),
        tile('#admin/sounds', 'speaker', t('admin.sounds'), t('admin.soundsSub')),
        tile('#admin/test', 'flask', t('admin.test'), t('admin.testSub')),
        tile('#admin/system', 'system', t('admin.system'), t('admin.systemSub')))));
    return {destroy: () => clearInterval(timer)};
  },
});

/** The Testmodus page (#223): nothing is sent by itself, every signal on a tap. */
export const testmodePage = adminOnly(testmodeBody);

// ---- Fernbedienung ------------------------------------------------------------------------------------
function renameDialog(d) {
  return new Promise(resolve => {
    openDialog({title: t('remote.renameTitle'), className: 'dialog-small', onClose: r => resolve(typeof r === 'string' ? r : null), body: (el, close) => {
      const input = h('input.text-input', {type: 'text', maxlength: 40, autocomplete: 'off', 'aria-label': t('remote.renameTitle')});
      input.value = d.name || '';
      const save = () => { const v = input.value.trim(); if (v) close(v); };
      input.addEventListener('keydown', e => { if (e.key === 'Enter') save(); });
      el.append(input, h('p.muted.small', t('remote.renameHint')),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')),
          h('button.btn.btn-large.btn-blue', {onclick: save}, t('common.save'))));
      setTimeout(() => input.focus(), 0);
    }});
  });
}

/** One paired device with rename and revoke (Fernbedienung and Notfall-Zugang). ``reload`` refreshes the list. */
export function deviceRow(d, reload) {
  const via = d.via === 'override' ? h('span.chip', t('remote.viaOverride')) : d.via === 'eismeister' ? h('span.chip', t('remote.viaEismeister')) : null;
  const role = d.role === 'trainer' ? h('span.chip.chip-trainer', t('remote.roleTrainer')) : null;    // issue #29: a paired trainer phone
  const appLink = d.app_link ? h('span.chip', t('remote.appLink')) : null;     // issue #75: a trainer phone with a home-screen app link (revoked with the device)
  return h('div.device-row',
    h('div.device-info', h('strong', d.name || d.id, role ? ' ' : null, role, appLink ? ' ' : null, appLink, via ? ' ' : null, via),
      h('small.muted', t('remote.paired', {time: fmtTime(d.paired_at)}) + ' · ' + t('remote.seen', {time: fmtTime(d.last_seen)}))),
    h('button.btn', {'aria-label': t('remote.rename'), onclick: async () => {
      const name = await renameDialog(d);
      if (name && name !== d.name) { await api('/api/remote/rename', {id: d.id, name}).catch(() => {}); reload(); }
    }}, icon('edit')),
    h('button.btn', {onclick: async () => {
      if (await confirmDialog(t('remote.revokeConfirm', {name: d.name || d.id}), {danger: true, ok: t('remote.revoke')})) {
        await api('/api/remote/revoke', {id: d.id}).catch(() => {}); reload();
      }
    }}, t('remote.revoke')));
}

export const remotePage = adminOnly({
  mount(view) {
    const img = h('img.qr', {alt: t('remote.qrAlt'), width: 240, height: 240});
    const url = h('code.remote-url');
    const list = h('div.device-list');
    // every load of the SVG mints a fresh pairing URL; the dev mock (?mock=1) hands a data URL instead
    const newCode = () => { img.src = window.__panelMock?.qrUrl?.() ?? '/api/remote/qr.svg?t=' + Date.now(); load(); };
    const load = async () => {
      try {
        const r = await api('/api/remote', undefined, {quiet: true});
        url.textContent = r.url || '';
        const devs = r.devices || [];
        list.replaceChildren(...(devs.length ? devs.map(d => deviceRow(d, load)) : [h('p.muted', t('remote.none'))]));
      } catch { list.replaceChildren(h('p.muted', t('remote.loadFailed'))); }
    };
    const link = eismeisterLinkCard(() => load(), fmtTime);
    view.append(h('div.page.page-scroll.page-remote',
      subHead(t('admin.remote')),
      h('div.remote-grid',
        h('section.card.remote-qr', img, url, h('p.muted.small', t('remote.hint')), h('p.muted.small', t('remote.eismeisterHint')),
          h('button.btn.btn-large', {onclick: newCode}, icon('repeat'), h('span', t('remote.newCode')))),
        h('section.card',
          h('h2', t('remote.devices')),
          list,
          h('div.card-actions', h('button.btn.btn-large.btn-danger', {onclick: async () => {
            if (await confirmDialog(t('remote.revokeAllConfirm'), {danger: true, ok: t('remote.revokeAll')})) {
              await api('/api/remote/revoke', {}).catch(() => {}); load();
            }
          }}, t('remote.revokeAll')))),
        link.el)));
    newCode();
    const timer = setInterval(load, 5000);
    return {destroy: () => clearInterval(timer)};
  },
});

// ---- API-Zugriff (super admin API, docs/API.md): named tokens, shown once; backup download -------------
export const apiPage = adminOnly({
  mount(view) {
    const list = h('div.device-list');
    const fresh = h('div');
    const name = h('input.text-input', {type: 'text', maxlength: 40, autocomplete: 'off', placeholder: t('api.namePlaceholder'), 'aria-label': t('api.name')});
    const load = async () => {
      try {
        const rows = await api('/api/admin/tokens', undefined, {quiet: true});
        list.replaceChildren(...(rows.length ? rows.map(r => h('div.device-row',
          h('div.device-info', h('strong', r.name),
            h('small.muted', t('api.created', {time: fmtTime(r.created_at)}) + ' · '
              + (r.last_used_at ? t('api.used', {time: fmtTime(r.last_used_at)}) : t('api.neverUsed')))),
          h('button.btn', {onclick: async () => {
            if (await confirmDialog(t('api.revokeConfirm', {name: r.name}), {danger: true, ok: t('api.revoke')})) {
              await api('/api/admin/tokens/' + encodeURIComponent(r.id), undefined, {method: 'DELETE'}).catch(() => {});
              load();
            }
          }}, t('api.revoke')))) : [h('p.muted', t('api.none'))]));
      } catch { list.replaceChildren(h('p.muted', t('api.loadFailed'))); }
    };
    const create = async () => {
      const n = name.value.trim();
      if (!n) { name.focus(); return; }
      try {
        const r = await api('/api/admin/tokens', {name: n});
        name.value = '';
        const code = h('code.remote-url.api-token', r.token);
        // shown once: nothing keeps the token after this card is closed or the page is left
        fresh.replaceChildren(h('section.card.api-fresh',
          h('h2', t('api.shownOnce')),
          code,
          h('p.muted.small', t('api.copyHint')),
          h('pre.api-example', `export STADIONUHR_URL=${location.origin}\nexport STADIONUHR_TOKEN=<Token>\n`
            + 'curl -H "Authorization: Bearer $STADIONUHR_TOKEN" $STADIONUHR_URL/api/admin/state'),
          h('div.card-actions',
            h('button.btn.btn-large', {onclick: async () => {
              try { await navigator.clipboard.writeText(r.token); toast(t('api.copied')); }
              catch { const sel = window.getSelection(); const rg = document.createRange(); rg.selectNodeContents(code); sel.removeAllRanges(); sel.addRange(rg); }
            }}, t('api.copy')),
            h('button.btn.btn-large', {onclick: () => fresh.replaceChildren()}, t('api.done')))));
        load();
      } catch { /* api() showed the error */ }
    };
    view.append(h('div.page.page-scroll.page-remote',
      subHead(t('admin.api')),
      fresh,
      h('div.remote-grid',
        h('section.card',
          h('h2', t('api.new')),
          h('p.muted.small', t('api.hint')),
          name,
          h('div.card-actions', h('button.btn.btn-large', {onclick: create}, icon('plus'), h('span', t('api.create'))))),
        h('section.card',
          h('h2', t('api.tokens')),
          list),
        h('section.card',
          h('h2', t('api.backup')),
          h('p.muted.small', t('api.backupHint')),
          h('div.card-actions',
            h('a.btn.btn-large', {href: '/api/backup', download: ''}, icon('download'), h('span', t('api.backupDownload'))),
            h('a.btn.btn-large', {href: '/docs', target: '_blank', rel: 'noopener'}, h('span', t('api.docs'))))))));
    load();
    return {};
  },
});

// ---- System -------------------------------------------------------------------------------------------
function changePin() {
  // the server asks for the PIN in force too (POST /api/admin/pin {current, new}): an unlocked panel is not enough
  let current = null;
  let first = null;
  openDialog({
    title: t('system.pinChange'),
    className: 'dialog-keypad',
    body: (el, close) => {
      const render = () => el.replaceChildren(pinPad({
        title: current === null ? t('system.pinCurrent') : first === null ? t('system.pinNew') : t('system.pinRepeat'),
        okLabel: current !== null && first !== null ? t('common.save') : t('common.next'),
        onSubmit: async pin => {
          if (current === null) { current = pin; render(); return true; }
          if (first === null) {
            if (pin.length < 4) { toast(t('system.pinShort'), 'bad'); return false; }
            first = pin; render(); return true;
          }
          if (pin !== first) { first = null; toast(t('system.pinMismatch'), 'bad'); render(); return false; }
          try {
            await api('/api/admin/pin', {current, new: first, repeat: pin}, {allow: [403]});
            session.pin_is_default = false;
            toast(t('system.pinChanged'));
            close();
            ui.onSessionChange();
          } catch (e) {
            current = null; first = null; render();       // start over with the current PIN
            if (e.status === 403) { toast(t('admin.pinWrong'), 'bad'); return false; }
          }
          return true;
        },
      }));
      render();
    },
  });
}

/** Club logo for the screensaver: upload (panel or phone), from a URL, remove; screensaver delay. */
function logoCard() {
  const preview = h('img.logo-preview', {alt: ''});
  const none = h('p.muted', t('logo.none'));
  const refresh = () => {
    preview.hidden = false; none.hidden = true;
    preview.src = '/api/logo?t=' + Date.now();
  };
  preview.addEventListener('error', () => { preview.hidden = true; none.hidden = false; });
  const file = h('input', {type: 'file', accept: 'image/png,image/svg+xml,.png,.svg', hidden: true});
  file.addEventListener('change', async () => {
    const f = file.files && file.files[0];
    if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    const r = await fetch('/api/logo', {method: 'POST', body: fd, credentials: 'same-origin'});
    if (r.ok) { toast(t('logo.saved')); refresh(); } else toast((await r.json().catch(() => ({}))).detail || r.statusText, 'bad');
    file.value = '';
  });
  const fromUrl = async () => {
    const url = prompt(t('logo.urlPrompt'), 'https://');
    if (!url || url === 'https://') return;
    try { await api('/api/logo/url', {url}); toast(t('logo.saved')); refresh(); } catch { /* toast shown by api() */ }
  };
  const remove = async () => {
    if (!(await confirmDialog(t('logo.remove') + '?', {danger: true, ok: t('logo.remove')}))) return;
    try { await fetch('/api/logo', {method: 'DELETE', credentials: 'same-origin'}); refresh(); } catch { /* ignore */ }
  };
  const minutesOut = h('output.saver-min', '10');
  let minutes = 10;
  const setMin = async m => {
    minutes = Math.max(0, Math.min(120, m));
    minutesOut.textContent = minutes ? String(minutes) : '-';
    try { await api('/api/config', {screensaver_minutes: minutes}, {quiet: true}); setScreensaverMinutes(minutes); } catch { /* ignore */ }
  };
  const offOut = h('output.saver-min', '30');
  let offMinutes = 30;
  const setOff = async m => {
    offMinutes = Math.max(0, Math.min(240, m));
    offOut.textContent = offMinutes ? String(offMinutes) : '-';
    try { await api('/api/config', {display_off_minutes: offMinutes}, {quiet: true}); setDisplayOffMinutes(offMinutes); } catch { /* ignore */ }
  };
  const ROTATIONS = [0, 90, 180, 270];
  let rotation = 0;
  const rotBtns = ROTATIONS.map(deg => h('button.btn.seg', {onclick: () => setRotation(deg)}, `${deg}°`));
  const showRotation = () => rotBtns.forEach((b, i) => b.classList.toggle('selected', ROTATIONS[i] === rotation));
  const setRotation = async deg => {
    const before = rotation;
    rotation = deg; showRotation();
    try {
      const r = await api('/api/config', {display_rotation: deg}, {quiet: true});
      if (r && Array.isArray(r.warnings) && r.warnings.includes('display_rotation_not_applied')) toast(t('display.rotate.notApplied'), 'bad');
    } catch { rotation = before; showRotation(); }
  };
  showRotation();
  // neutral (off, disabled) until GET /api/config has answered: never a made-up "on"
  const idle = switchRow(t('idle.show'), false, async on => {
    try { await api('/api/config', {idle_clock: on}, {quiet: true}); } catch { idle.input.checked = !on; }
  }, t('idle.hint'));
  idle.input.disabled = true;
  // last minute of a count-down clock (#259): how often the board gets a time telegram, 50..100 ms
  const lmOut = h('output.saver-min', '-');
  let lmMs = null;   // unknown until GET /api/config has answered
  const setLm = async ms => {
    if (lmMs === null) return;
    const before = lmMs;
    lmMs = Math.max(50, Math.min(100, ms)); lmOut.textContent = String(lmMs);
    try { await api('/api/config', {last_minute_interval_ms: lmMs}, {quiet: true}); } catch { lmMs = before; lmOut.textContent = String(lmMs); }
  };
  api('/api/config', undefined, {quiet: true}).then(c => {
    if (c && typeof c.last_minute_interval_ms === 'number') { lmMs = c.last_minute_interval_ms; lmOut.textContent = String(lmMs); }
    if (c && typeof c.idle_clock === 'boolean') { idle.input.checked = c.idle_clock; idle.input.disabled = false; }
    if (c && typeof c.screensaver_minutes === 'number') { minutes = c.screensaver_minutes; minutesOut.textContent = minutes ? String(minutes) : '-'; }
    if (c && typeof c.display_off_minutes === 'number') { offMinutes = c.display_off_minutes; offOut.textContent = offMinutes ? String(offMinutes) : '-'; }
    if (c && ROTATIONS.includes(c.display_rotation)) { rotation = c.display_rotation; showRotation(); }
  }).catch(() => {});
  refresh();
  return h('section.card',
    h('h2', t('logo.title')),
    h('div.logo-row', preview, none),
    h('div.button-col',
      h('button.btn.btn-large', {onclick: () => file.click()}, icon('download'), h('span', t('logo.upload'))),
      h('button.btn.btn-large', {onclick: fromUrl}, icon('send'), h('span', t('logo.url'))),
      h('button.btn', {onclick: remove}, icon('trash'), h('span', t('logo.remove'))), file),
    h('div.stepper.mt', h('span.stepper-label', t('saver.minutes')),
      h('div.stepper-row',
        h('button.btn.stepper-btn', {onclick: () => setMin(minutes - 5)}, '−'), minutesOut,
        h('button.btn.stepper-btn', {onclick: () => setMin(minutes + 5)}, '+'))),
    h('div.stepper.mt', h('span.stepper-label', t('display.off.minutes')),
      h('div.stepper-row',
        h('button.btn.stepper-btn', {onclick: () => setOff(offMinutes - 5)}, '−'), offOut,
        h('button.btn.stepper-btn', {onclick: () => setOff(offMinutes + 5)}, '+'))),
    h('p.muted.small', t('display.off.hint')),
    h('div.stepper.mt', h('span.stepper-label', t('display.rotate')), h('div.seg-row', ...rotBtns)),
    h('p.muted.small', t('display.rotate.hint')),
    h('p.muted.small', t('logo.hint')),
    idle.el,
    h('div.stepper.mt', h('span.stepper-label', t('lastMinute.interval')),
      h('div.stepper-row',
        h('button.btn.stepper-btn', {onclick: () => setLm(lmMs - 5)}, '−'), lmOut,
        h('button.btn.stepper-btn', {onclick: () => setLm(lmMs + 5)}, '+'))),
    h('p.muted.small', t('lastMinute.hint')));
}

// ---- System health ------------------------------------------------------------------------------------
// Polls /api/system/health every 5 s, only while the page is mounted and the browser tab is visible.
const tempLevel = c => (c > 70 ? 'hot' : c >= 60 ? 'warm' : 'ok');
const fmtUptime = s => {
  const d = Math.floor(s / 86400), hh = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  return d ? `${d} d ${hh} h` : hh ? `${hh} h ${m} min` : `${m} min`;
};
const fmtMb = mb => (mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`);

function healthCard() {
  const temp = h('div.health-temp');
  const warns = h('div.health-warns', {role: 'status'});
  const info = h('dl.kv');
  const kv = (k, v) => [h('dt', k), h('dd', v)];
  const render = d => {
    const c = d.cpu_temp_c;
    temp.className = 'health-temp' + (typeof c === 'number' ? ' temp-' + tempLevel(c) : '');
    temp.replaceChildren(
      h('span.health-temp-label', t('health.temp')),
      ...(typeof c === 'number'
        ? [h('strong.health-temp-value', `${c.toFixed(1)} °C`), h('span.health-temp-state', t('health.temp' + {ok: 'Normal', warm: 'Warm', hot: 'Hot'}[tempLevel(c)]))]
        : [h('span.muted', t('health.noTemp'))]));
    const th = d.throttled, rows = [];
    if (th) {
      if (th.now.under_voltage) rows.push(['bad', t('health.underVoltage')]);
      else if (th.since_boot.under_voltage) rows.push(['warn', t('health.underVoltageSince')]);
      for (const [key, label] of [['freq_capped', 'health.capped'], ['throttled', 'health.throttled'], ['soft_temp_limit', 'health.softTemp']]) {
        if (th.now[key]) rows.push(['warn', t(label)]);
        else if (th.since_boot[key]) rows.push(['note', `${t(label)} (${t('health.since')})`]);
      }
      if (!rows.length) rows.push(['ok', t('health.powerOk')]);
    }
    if (d.idle_clock === true && d.clock_synced === false) rows.push(['warn', t('health.clockUnsynced')]);
    // the kiosk and splash setup the in-app update does not apply (stadionuhr/setupcheck.py, #168): what is old and the command to run
    const setupOld = (d.setup?.items || []).filter(i => i.outdated).map(i =>
      h('div.health-warn.hw-warn.health-setup', h('span', t('health.setupOld', {part: t('health.setup.' + i.name), installed: i.installed, required: i.required})), h('code.health-cmd', i.command)));
    warns.replaceChildren(...rows.map(([k, text]) => h('p.health-warn.hw-' + k, text)), ...setupOld);
    info.replaceChildren(
      ...(d.load ? kv(t('health.load'), d.load.map(x => x.toFixed(2)).join(' / ')) : []),
      ...(d.memory ? kv(t('health.memory'), `${fmtMb(d.memory.available_mb)} / ${fmtMb(d.memory.total_mb)}`) : []),
      ...(d.disk ? kv(t('health.disk'), `${fmtMb(d.disk.free_mb)} / ${fmtMb(d.disk.total_mb)}`) : []),
      ...(typeof d.uptime_s === 'number' ? kv(t('health.uptime'), fmtUptime(d.uptime_s)) : []));
  };
  const load = async () => {
    try {
      render(await api('/api/system/health', undefined, {quiet: true, allow: [404, 502, 503, 504]}));
    } catch {
      temp.replaceChildren(h('span.muted', t('health.unavailable'))); warns.replaceChildren(); info.replaceChildren();
    }
  };
  let timer = null;
  const stop = () => { if (timer) { clearInterval(timer); timer = null; } };
  const start = () => { if (!timer && document.visibilityState === 'visible') { load(); timer = setInterval(load, 5000); } };
  const onVis = () => (document.visibilityState === 'visible' ? start() : stop());
  document.addEventListener('visibilitychange', onVis);
  start();
  return {
    el: h('section.card.health-card', h('h2', t('health.title')), temp, warns, info),
    destroy: () => { stop(); document.removeEventListener('visibilitychange', onVis); },
  };
}

/** Hidden entry to Gott-Modus: 7 taps on the version within 4 s (the page itself is admin only anyway). */
function versionTaps(text) {
  let taps = [];
  return h('span.version-taps', {onclick: () => {
    const now = Date.now();
    taps = [...taps.filter(x => now - x < 4000), now];
    if (taps.length >= 7) { taps = []; ui.navigate('#admin/god'); }
    else if (taps.length >= 4) toast(t('god.tapsLeft', {n: 7 - taps.length}));
  }}, text);
}

export const systemPage = adminOnly({
  mount(view, param) {
    const info = h('dl.kv');
    const health = healthCard();
    const lineTest = lineTestCard();
    const upd = updateCard();      // moved here from the Wi-Fi page (#183); #admin/system/update lands on it
    const tx = switchRow(t('system.tx'), state ? state.link.tx_enabled : false, async on => {
      const ok = await confirmDialog(t(on ? 'system.txOnConfirm' : 'system.txOffConfirm'), {danger: on, ok: t(on ? 'system.txOn' : 'system.txOff')});
      if (!ok) { tx.input.checked = !on; return; }
      try {
        await api('/api/config', {tx_enabled: on});
        const s = await api('/api/state'); setState(s);
      } catch { tx.input.checked = !on; }
    }, t('system.txHint'));
    const txNote = h('p');
    const renderTxNote = s => {   // defensive: TX on but nothing would go out; quiet info while TX is off on real hardware
      const l = s && s.link;
      if (l && l.tx_enabled && !l.auto_send) txNote.replaceChildren(h('span.health-warn.hw-warn', t('system.txNoSend')));
      else if (l && !l.tx_enabled && l.transport !== 'MockTransport') txNote.replaceChildren(h('span.muted', t('system.txIdle')));
      else txNote.replaceChildren();
    };
    renderTxNote(state);
    const kv = (k, v) => [h('dt', k), h('dd', v)];
    view.append(h('div.page.page-scroll.page-system',
      subHead(t('admin.system')),
      nag(),
      h('div.mode-cols',
        h('section.card',
          h('h2', t('system.board')), tx.el, txNote,
          h('h2.mt', t('system.info')), info),
        h('section.card',
          h('h2', t('system.security')),
          h('div.button-col',
            h('button.btn.btn-large', {onclick: changePin}, icon('lock'), h('span', t('system.pinChange'))),
            h('button.btn.btn-large', {onclick: lock}, icon('lock'), h('span', t('admin.lock')))),
          h('h2.mt', t('system.more')),
          h('div.button-col',
            h('button.btn.btn-large', {disabled: true}, icon('download'), h('span', t('system.exportAll')), h('small.badge', t('system.notYet'))))),
        upd.el, health.el, lineTest.el, logoCard(), eisplanCard().el, cupSettingsCard(), venueCard().el, hoDeviceCard().el, signageCard().el, credentialsCard(changePin), hdKeyCard().el)));
    (async () => {
      let cfg = {};
      try { cfg = await api('/api/config', undefined, {quiet: true}) || {}; } catch { /* older server */ }
      const ip = cfg.ip || (Array.isArray(cfg.addresses) ? cfg.addresses.join(', ') : '') || location.host;
      info.replaceChildren(
        ...kv(t('system.address'), ip),
        ...kv(t('system.version'), versionTaps(cfg.version || '-')),
        ...kv(t('system.author'), 'hockeyonline.app'),
        ...kv(t('system.transport'), state ? `${state.link.transport} (${state.link.lines.join(', ')})` : '-'),
        ...kv(t('system.role'), t('role.' + session.role)));
    })();
    upd.el.id = UPDATE_CARD_ID;
    if (param === 'update') setTimeout(() => upd.el.scrollIntoView({block: 'start'}), 0);
    const timer = setInterval(() => upd.reload(), 10000);     // whether a game is on the board changes while the page is open
    return {
      update(s) { if (document.activeElement !== tx.input) tx.input.checked = !!s.link.tx_enabled; renderTxNote(s); upd.refresh(); },
      destroy() { health.destroy(); lineTest.destroy(); clearInterval(timer); upd.destroy(); },
    };
  },
});

// ---- WLAN and update ----------------------------------------------------------------------------------
// The server answers failures as {detail: {code, message}}; the panel translates the code.
const detailOf = e => (e && typeof e.detail === 'object' ? e.detail : null);
const apiErr = (prefix, e) => {
  const d = detailOf(e);
  return d?.code && hasKey(`${prefix}.${d.code}`) ? t(`${prefix}.${d.code}`) : (d?.message || t('err.network'));
};
const SEC_KEYS = ['personal', 'enterprise', 'open'];

/** Dialog to join a network. net: {ssid, kind, saved} or null for a hidden network. */
function connectDialog(net, onDone) {
  const hidden = !net;
  let kind = net ? net.kind : 'personal';
  const ssid = h('input.text-input', {type: 'text', maxlength: 32, autocomplete: 'off', spellcheck: 'false', 'aria-label': t('wlan.ssid'), value: net ? net.ssid : ''});
  const user = h('input.text-input', {type: 'text', maxlength: 128, autocomplete: 'off', spellcheck: 'false', 'aria-label': t('wlan.username')});
  const pw = h('input.text-input', {type: 'password', maxlength: 128, autocomplete: 'off', spellcheck: 'false', 'aria-label': t('wlan.password')});
  const show = h('input', {type: 'checkbox'});
  show.addEventListener('change', () => { pw.type = show.checked ? 'text' : 'password'; });
  const secRow = h('div.seg-row.seg-wrap');
  const userRow = h('div.field');
  const pwRow = h('div.field');
  const msg = h('p.wlan-msg', {role: 'alert'});
  const field = (label, input) => [h('label.field-label', label), input];
  userRow.append(...field(t('wlan.username'), user));
  pwRow.append(...field(t('wlan.password'), pw), h('label.check', show, h('span', t('wlan.showPassword'))));
  const sync = () => {
    secRow.replaceChildren(...SEC_KEYS.map(k => h('button.btn.seg' + (k === kind ? '.selected' : ''), {onclick: () => { kind = k; sync(); }}, t('wlan.sec.' + k))));
    secRow.hidden = !hidden;
    ssid.readOnly = !hidden;
    userRow.hidden = kind !== 'enterprise';
    pwRow.hidden = kind === 'open';
  };
  sync();
  openDialog({
    title: hidden ? t('wlan.hidden') : net.ssid,
    body: (el, close) => {
      const go = h('button.btn.btn-large.btn-blue', t('wlan.connect'));
      const run = async body => {
        go.disabled = true; go.textContent = t('wlan.connecting'); msg.textContent = '';
        try {
          let r;
          try {
            r = await api('/api/system/wifi/connect', body, {allow: [400, 404, 409, 502, 503, 504], quiet: true});
          } catch (e) {
            // the server asks first when this device may be cut off by the change (409 connect_drops_client)
            if (e.status !== 409 || detailOf(e)?.code !== 'connect_drops_client' || body.confirm) throw e;
            if (!(await confirmDialog(apiErr('wlan.err', e), {danger: true, ok: t('wlan.connect')}))) {
              go.disabled = false; go.textContent = t('wlan.connect');
              return;
            }
            r = await api('/api/system/wifi/connect', {...body, confirm: true}, {allow: [400, 404, 409, 502, 503, 504], quiet: true});
          }
          toast(t('wlan.connectedOk', {ssid: body.ssid}));
          if (r?.warning) toast(hasKey('wlan.warn.' + r.warning) ? t('wlan.warn.' + r.warning) : r.warning, 'bad');
          close();
          onDone();
        } catch (e) {
          msg.textContent = apiErr('wlan.err', e);
          go.disabled = false; go.textContent = t('wlan.connect');
        }
      };
      go.addEventListener('click', () => run({
        ssid: ssid.value, hidden, enterprise: kind === 'enterprise',
        password: kind === 'open' ? null : pw.value, username: kind === 'enterprise' ? user.value : null,
      }));
      const saved = net?.saved ? h('button.btn.btn-large', {onclick: () => run({ssid: net.ssid, use_saved: true})}, t('wlan.useSaved')) : null;
      el.append(h('div.wlan-form',
        hidden ? field(t('wlan.ssid'), ssid) : null, hidden ? [h('label.field-label', t('wlan.security')), secRow] : null,
        userRow, pwRow, msg,
        h('div.card-actions', saved, h('button.btn.btn-large', {onclick: close}, t('common.cancel')), go)));
    },
  });
}

function wlanCard() {
  const info = h('dl.kv');
  const warn = h('p.muted', t('common.loading'));
  const list = h('div.wlan-list');
  const scanBtn = h('button.btn.btn-large', t('wlan.scan'));
  let status = null;
  // Radio off: ask the server without confirm first. It answers 409 when this device is on Wi-Fi (client_via_wifi)
  // or cannot be placed (client_unknown); show that warning, and only then send confirm: true.
  const radio = switchRow(t('wlan.radio'), false, async on => {
    const send = confirm => api('/api/system/wifi/radio', confirm ? {on, confirm: true} : {on},
      {allow: [400, 404, 409, 502, 503, 504], quiet: true});
    try {
      try {
        await send(false);
      } catch (e) {
        const code = detailOf(e)?.code;
        if (on || e.status !== 409 || !['client_via_wifi', 'client_unknown'].includes(code)) throw e;
        const ok = await confirmDialog(code === 'client_via_wifi' ? t('wlan.radioOffWarn') : apiErr('wlan.err', e),
          {danger: true, ok: t('wlan.radioOffOk')});
        if (!ok) { radio.input.checked = true; return; }
        await send(true);
      }
    } catch (e) { toast(apiErr('wlan.err', e), 'bad'); radio.input.checked = !on; return; }
    load();
    if (on) setTimeout(load, 3000);   // the radio needs a moment to join a saved network
  });
  const kv = (k, v) => [h('dt', k), h('dd', v)];
  const load = async () => {
    try {
      status = await api('/api/system/wifi', undefined, {quiet: true, allow: [404, 502, 503, 504]});
    } catch (e) {
      status = null;
      warn.textContent = e instanceof ApiError && detailOf(e) ? apiErr('wlan.err', e) : t('wlan.unavailable');
      info.replaceChildren(); radio.input.disabled = true; scanBtn.disabled = true;
      return;
    }
    warn.hidden = true;
    radio.input.disabled = false; scanBtn.disabled = !status.radio;
    radio.input.checked = !!status.radio;
    const state_ = !status.radio ? t('wlan.radioOffState') : status.connected ? t('wlan.connected', {ssid: status.ssid}) : t('wlan.notConnected');
    info.replaceChildren(
      ...kv(t('wlan.state'), state_),
      ...(status.connected ? kv(t('wlan.signal'), status.signal === null ? '-' : status.signal + ' %') : []),
      ...kv(t('wlan.lan'), status.eth_ip.join(', ') || '-'),
      ...kv(t('wlan.wlanIp'), status.wlan_ip.join(', ') || '-'));
  };
  const row = n => h('div.wlan-row',
    h('button.btn.wlan-net', {onclick: () => connectDialog(n, afterChange)},
      h('span.wlan-name', n.ssid),
      h('span.wlan-meta', [n.kind === 'open' ? t('wlan.sec.open') : n.security, n.signal + ' %'].join(' · ')),
      n.in_use ? h('small.badge', t('wlan.inUse')) : (n.saved ? h('small.badge', t('wlan.saved')) : null)),
    n.saved ? h('button.btn.wlan-forget', {onclick: () => forget(n.ssid)}, icon('trash', 22), h('span', t('wlan.forget'))) : null);
  const forget = async name => {
    if (!(await confirmDialog(t('wlan.forgetConfirm', {ssid: name}), {danger: true, ok: t('wlan.forget')}))) return;
    try { await api('/api/system/wifi/forget', {name}, {allow: [400, 404, 502, 503, 504], quiet: true}); } catch (e) { toast(apiErr('wlan.err', e), 'bad'); }
    scan();
  };
  const afterChange = () => { load(); scan(); };
  const scan = async () => {
    scanBtn.disabled = true; scanBtn.textContent = t('wlan.scanning');
    try {
      const r = await api('/api/system/wifi/networks', undefined, {quiet: true, allow: [404, 502, 503, 504]});
      list.replaceChildren(...(r.networks.length ? r.networks.map(row) : [h('p.muted', t('wlan.none'))]));
    } catch (e) {
      list.replaceChildren(h('p.muted', apiErr('wlan.err', e)));
    }
    scanBtn.textContent = t('wlan.scan'); scanBtn.disabled = !(status && status.radio);
  };
  scanBtn.addEventListener('click', scan);
  load().then(() => { if (status?.radio) scan(); });
  return {
    el: h('section.card.wlan-card',
      h('h2', t('wlan.title')), warn, info, radio.el,
      h('div.button-wrap.mt', scanBtn, h('button.btn.btn-large', {onclick: () => connectDialog(null, afterChange)}, t('wlan.hidden'))),
      list),
    refresh: load,
  };
}

export const UPDATE_CARD_ID = 'update-card';
const fmtChecked = v => (v ? fmtTime(v) : t('update.never'));
// "1.1" -> "v1.1" (the release number from stadionuhr/VERSION); anything else as it is
const fmtRelease = v => (/^\d+(\.\d+)+$/.test(String(v || '')) ? `v${v}` : (v || '?'));
// The last step update.sh logged ("== git fetch refs/tags/v1.2"), shown as the progress line while it runs
const lastStep = lines => { const s = [...(lines || [])].reverse().find(l => l.startsWith('== ')); return s ? s.slice(3) : ''; };
const fmtDay = iso => { const d = iso ? new Date(iso) : null; return d && !isNaN(d) ? d.toLocaleDateString('de-DE') : ''; };

function updateCard() {
  const info = h('dl.kv');
  const msg = h('p.update-msg', {role: 'status'});
  const result = h('p.muted.small');
  const log = h('pre.update-log', {hidden: true});
  const logBtn = h('button.btn.btn-quiet', {hidden: true}, t('update.log'));
  logBtn.addEventListener('click', () => { log.hidden = !log.hidden; logBtn.textContent = t(log.hidden ? 'update.log' : 'update.logHide'); });
  const checkBtn = h('button.btn.btn-large', icon('repeat'), h('span', t('update.check')));
  const installBtn = h('button.btn.btn-large.btn-primary', icon('download'), h('span', t('update.install')));
  const notes = h('pre.update-log.update-notes', {hidden: true});
  const notesBtn = h('button.btn.btn-quiet', {hidden: true}, t('update.notes'));
  notesBtn.addEventListener('click', () => { notes.hidden = !notes.hidden; notesBtn.textContent = t(notes.hidden ? 'update.notes' : 'update.notesHide'); });
  let snap = null, installing = false, poll = null, step = '';
  const kv = (k, v) => [h('dt', k), h('dd', v)];
  const ver = o => (o ? `${o.ref || o.version}${o.commit ? ` (${o.commit})` : ''}` : '-');
  const clockRunning = () => !!(state && state.clock && state.clock.running);

  const render = () => {
    if (!snap) return;
    info.replaceChildren(
      ...kv(t('update.installed'), `${fmtRelease(snap.current.version)}${snap.current.commit ? ` (${snap.current.commit})` : ''}`),
      ...kv(t('update.latest'), `${ver(snap.latest)}${snap.latest && fmtDay(snap.latest.published_at) ? ' · ' + fmtDay(snap.latest.published_at) : ''}`),
      ...kv(t('update.checked'), fmtChecked(snap.checked_at)));
    const relNotes = (snap.latest && snap.latest.notes) || '';
    notes.textContent = relNotes;
    notesBtn.hidden = !relNotes;
    if (!relNotes) notes.hidden = true;
    msg.className = 'update-msg';
    if (installing) msg.textContent = step ? `${t('update.running')} ${t('update.step', {step})}` : t('update.running');
    else if (snap.error) { msg.textContent = hasKey('update.err.' + snap.error) ? t('update.err.' + snap.error) : (snap.error_text || snap.error); msg.classList.add('bad'); }
    else if (snap.available) { msg.textContent = t('update.available', {version: snap.latest.ref}); msg.classList.add('good'); }
    else msg.textContent = snap.latest ? t('update.upToDate') : '';
    const running = clockRunning();
    // the live state stream's update_blocked (a finished game does not block); the stored answer for an older server
    const onBoard = state && typeof state.update_blocked === 'boolean' ? state.update_blocked : !!snap.game_on_board;
    installBtn.disabled = installing || !snap.available || running || onBoard;
    checkBtn.disabled = installing;
    if (snap.available && running && !installing) msg.textContent += ' ' + t('update.clockRunning');
    else if (snap.available && onBoard && !installing) msg.textContent += ' ' + t('update.gameOnBoard');
  };
  const renderResult = st => {
    const r = st.result;
    if (!r) { result.textContent = ''; logBtn.hidden = true; log.hidden = true; return; }
    const reason = r.reason && r.reason !== 'ok' && hasKey('update.reason.' + r.reason) ? ` (${t('update.reason.' + r.reason)})` : '';
    result.textContent = `${t('update.lastResult')}: ${t('update.result.' + r.state)}${reason}${r.finished_at ? ' · ' + fmtTime(r.finished_at) : ''}`;
    log.textContent = (st.log || []).join('\n');
    logBtn.hidden = !st.log || !st.log.length;
    step = r.state === 'running' ? lastStep(st.log) : '';
    if (st.installing && log.hidden && st.log && st.log.length) { log.hidden = false; logBtn.textContent = t('update.logHide'); }
  };
  const loadStatus = async () => {
    try { const st = await api('/api/system/update/status', undefined, {quiet: true}); installing = !!st.installing; renderResult(st); return st; } catch { return null; }
  };
  const load = async () => {
    try { snap = await api('/api/system/update', undefined, {quiet: true}); } catch { return; }
    await loadStatus();
    render();
    if (installing) startPolling();
  };
  // While the installer runs, the server restarts: requests fail for a while. Keep asking quietly. The new JavaScript comes with the
  // reload every open page does by itself when the server runs another build (build-watch.js).
  const startPolling = () => {
    if (poll) return;
    installing = true; render();
    poll = setInterval(async () => {
      const st = await loadStatus();
      if (!st) return;   // server restarting
      if (!st.installing && st.result && st.result.state !== 'running') {
        clearInterval(poll); poll = null; installing = false;
        if (st.result.state === 'ok') toast(t('update.result.ok'));
        await refreshCheck();
        render();
      }
    }, 2000);
  };
  const refreshCheck = async () => {
    checkBtn.disabled = true; checkBtn.lastChild.textContent = t('update.checking');
    try { snap = await api('/api/system/update/check', {}, {quiet: true}); } catch { /* keep the old answer */ }
    checkBtn.lastChild.textContent = t('update.check');
    render();
  };
  checkBtn.addEventListener('click', () => refreshCheck());
  installBtn.addEventListener('click', async () => {
    if (!snap?.available) return;
    if (!(await confirmDialog(t('update.installConfirm', {version: snap.latest.ref}), {ok: t('update.install')}))) return;
    try {
      await api('/api/system/update/install', {}, {allow: [409, 503], quiet: true});
      startPolling();
    } catch (e) {
      const d = detailOf(e);
      toast(d && hasKey('update.refuse.' + d.code) ? t('update.refuse.' + d.code) : t('err.network'), 'bad');
    }
  });
  load();
  return {
    el: h('section.card.update-card',
      h('h2', t('update.title')), info, notesBtn, notes, msg,
      h('div.button-wrap.mt', checkBtn, installBtn),
      result, logBtn, log),
    refresh: render,
    // the stored answer again (no network): whether a game is on the board changes while the page is open
    reload: async () => { if (installing) return; try { snap = await api('/api/system/update', undefined, {quiet: true}); } catch { return; } render(); },
    destroy: () => { if (poll) clearInterval(poll); },
  };
}

export const networkPage = adminOnly({
  mount(view, param) {
    // the old place of the update card (#admin/network/update, the update banner of earlier versions): on to the card
    if (param === 'update') { setTimeout(() => ui.navigate('#admin/system/update'), 0); return {}; }
    const wlan = wlanCard();
    const ip = staticIpCard();
    view.append(h('div.page.page-scroll.page-network',
      subHead(t('admin.network')),
      h('div.mode-cols', wlan.el, ip.el,
        h('section.card.update-moved', h('p.muted', t('wlan.updateMoved')),
          h('button.btn.btn-large', {onclick: () => ui.navigate('#admin/system/update')}, icon('download'), h('span', t('wlan.updateOpen')))))));
    const timer = setInterval(() => { wlan.refresh(); ip.refresh(); }, 10000);
    return {destroy: () => clearInterval(timer)};
  },
});
