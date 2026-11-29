// Bluetooth (docs/SOUND.md "Bluetooth"): the box behind "Bluetooth / externes Gerät" in the music player and the pairing
// confirmation dialog. The public snapshot (state.sound.bluetooth) only carries flags and a revision number; names,
// addresses and the pairing request come from GET /api/sound/external (operators), fetched again whenever `rev` moves.
// Operators pair, connect, disconnect and remove (removal asks first). The dialog is global: one per request, wherever
// the panel is, closed by itself when the request ends (timeout, the phone cancelled, answered elsewhere).
import {api, confirmDialog, h, isOperator, onState, openDialog, state, t} from './core.js';
import {icon} from './icons.js';
import {soundCall} from './sound.js';

const enc = encodeURIComponent;
const pubOf = s => s?.sound?.bluetooth || null;
const mmss = s => (s == null ? '' : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`);

/** "21.11. 19:30" (de) / "21 Nov 19:30" (en); null: never connected. */
export function lastSeen(epoch, now = Date.now()) {
  if (!epoch) return t('bt.never');
  const d = new Date(epoch * 1000);
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  const today = new Date(now);
  if (d.toDateString() === today.toDateString()) return t('bt.lastToday', {time: hm});
  return t('bt.lastDate', {date: `${d.getDate()}.${d.getMonth() + 1}.`, time: hm});
}

// ---- the pairing dialog (one, global) -------------------------------------------------------------------------------
let shown = null;          // {id, close}
let installed = false;

async function showRequest(id) {
  let st;
  try { st = (await api('/api/sound/external', undefined, {quiet: true})).bluetooth; } catch { return; }
  const req = st?.request;
  if (!req || req.id !== id || shown?.id === id) return;
  const answer = accept => soundCall('/api/sound/bluetooth/confirm', {id, accept}).catch(() => {});
  const dlg = openDialog({
    title: t('bt.reqTitle'), className: 'dialog-small bt-req', dismissable: false,
    onClose: () => { if (shown?.id === id) shown = null; },
    body: (el, close) => {
      const who = h('p.dialog-text.bt-req-who', t('bt.reqWho', {name: req.name || req.address}));
      const code = req.passkey ? h('div.bt-code', {'aria-label': t('bt.reqCodeLabel')}, req.passkey.slice(0, 3) + ' ' + req.passkey.slice(3)) : null;
      const hint = h('p.muted.bt-req-hint', t(req.passkey ? 'bt.reqCompare' : 'bt.reqJustWorks'));
      el.append(who, code || '', hint, h('div.dialog-actions.bt-req-actions',
        h('button.btn.btn-large.bt-reject', {onclick: () => { answer(false); close(); }}, icon('stop', 24), h('span', t('bt.reject'))),
        h('button.btn.btn-large.btn-blue.bt-accept', {onclick: () => { answer(true); close(); }}, icon('check', 24), h('span', t('bt.accept')))));
    },
  });
  shown = {id, close: dlg.close};
}

/** Once per page (app.js installs it at start, on every page): watch the snapshot for pairing requests (operators only). */
export function watchPairing() {
  if (installed) return;
  installed = true;
  onState(s => {
    const id = pubOf(s)?.request || null;
    if (shown && shown.id !== id) { const c = shown.close; shown = null; c(); }
    if (id && !shown && isOperator()) showRequest(id);
  });
}

// ---- the box in the player ------------------------------------------------------------------------------------------
/** {el, refresh(), update(s), ext()}: ``changed(ext)`` gets every new /api/sound/external answer (the transport uses it). */
export function bluetoothBox({onLeave, changed}) {
  let ext = null;
  let rev = -1;
  let loading = null;
  const status = h('div.bt-status');
  const statusSub = h('div.bt-status-sub.muted');
  const pairBtn = h('button.btn.btn-large.btn-blue.bt-pair', {onclick: () => pair(true)}, icon('plus', 24), h('span', t('bt.pairNew')));
  const pairStop = h('button.btn.btn-large.bt-pair-stop', {onclick: () => pair(false)}, icon('stop', 22), h('span', t('common.cancel')));
  const pairInfo = h('div.bt-pairing', {hidden: true}, h('div.bt-count'), h('p.bt-pair-hint', t('bt.pairHint')), pairStop);
  const list = h('div.bt-list');
  const listHead = h('h3.bt-list-head', t('bt.known'));
  const leave = h('button.btn', {onclick: onLeave}, icon('back', 20), h('span', t('player.extLeave')));
  const el = h('div.pl-box.ext-box.bt-box', {hidden: true},
    h('div.bt-head', h('div.bt-state', icon('bluetooth', 36), h('div', status, statusSub)), pairBtn),
    pairInfo, listHead, h('div.pl-scroll.bt-scroll', list), h('div.ext-actions', leave));

  async function pair(on) {
    try { await soundCall('/api/sound/bluetooth/pairing', {on}); } catch { /* toast shown */ }
    refresh();
  }
  async function act(path, method = 'POST') {
    try { await soundCall(path, method === 'POST' ? {} : undefined, {method}); } catch { /* toast shown */ }
    refresh();
  }

  function draw() {
    const bt = ext?.bluetooth || {};
    const pub = pubOf(state) || {};
    const avail = !!bt.available;
    const con = bt.connected;
    status.textContent = !avail ? t('bt.off') : con ? t('bt.connectedTo', {name: con.name}) : t('bt.ready');
    // title and artist of the phone stand in the transport above (the same player); here only what it lacks
    statusSub.textContent = !avail ? t('bt.reason.' + (bt.reason || 'unavailable')) : bt.busy?.action === 'connect' ? t('bt.connecting')
      : con ? (ext?.controls ? '' : t('bt.noControls')) : t('bt.readyHint', {name: bt.name || 'Stadion'});
    const pairing = avail && !!(pub.pairing ?? bt.pairing);
    pairBtn.hidden = pairing;
    pairBtn.disabled = !avail;
    pairInfo.hidden = !pairing;
    pairInfo.querySelector('.bt-count').textContent = t('bt.pairing', {left: mmss(pub.pair_remaining_s ?? bt.pair_remaining_s)});
    const devs = bt.devices || [];
    listHead.hidden = !avail;
    list.replaceChildren(...(devs.length ? devs.map(d => {
      const busy = bt.busy?.address === d.address;
      const sub = d.connected ? t('bt.connected') : busy ? t('bt.connecting') : lastSeen(d.last_connected);
      return h('div.bt-row' + (d.connected ? '.connected' : ''), {dataset: {address: d.address}},
        icon('bluetooth', 26), h('div.bt-row-text', h('span.bt-row-name', d.name), h('span.bt-row-sub', sub)),
        d.connected ? h('button.btn.bt-disconnect', {disabled: !avail, onclick: () => act(`/api/sound/bluetooth/devices/${enc(d.address)}/disconnect`)}, h('span', t('bt.disconnect')))
          : h('button.btn.btn-blue.bt-connect', {disabled: !avail || busy || !!bt.busy, onclick: () => act(`/api/sound/bluetooth/devices/${enc(d.address)}/connect`)}, h('span', t('bt.connect'))),
        h('button.btn.bt-remove', {disabled: !avail, 'aria-label': t('bt.remove', {name: d.name}), title: t('bt.remove', {name: d.name}), onclick: async () => {
          if (await confirmDialog(t('bt.removeConfirm', {name: d.name}), {danger: true, ok: t('bt.removeOk')})) act(`/api/sound/bluetooth/devices/${enc(d.address)}`, 'DELETE');
        }}, icon('trash', 22)));
    }) : avail ? [h('p.muted.bt-empty', t('bt.noKnown'))] : []));
  }

  async function refresh() {
    if (loading) return loading;
    loading = (async () => {
      try { ext = await api('/api/sound/external', undefined, {quiet: true}); } catch { ext = null; }
      loading = null;
      draw();
      changed && changed(ext);
    })();
    return loading;
  }

  function update(s) {
    if (el.hidden) return;
    const pub = pubOf(s);
    if (pub && pub.rev !== rev) { rev = pub.rev; refresh(); return; }
    draw();
  }
  return {el, refresh: () => { rev = pubOf(state)?.rev ?? -1; return refresh(); }, update, ext: () => ext};
}
