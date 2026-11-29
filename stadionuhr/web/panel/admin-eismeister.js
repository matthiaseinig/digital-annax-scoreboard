// Admin > Fernbedienung: the permanent Eismeister link (issue #66), a bookmark for the ice master's computer.
// POST /api/eismeister/link makes a new secret link (the only response that carries it; the server keeps a hash), POST
// /api/eismeister/link/revoke ends it and the computers it paired. PIN-unlocked admin only (the whole page is).
import {api, confirmDialog, h, t, toast} from './core.js';
import {icon} from './icons.js';

/** The card. ``reload`` refreshes the device list of the page after the link changed (its devices go with it); ``fmtTime`` formats the creation time. */
export function eismeisterLinkCard(reload, fmtTime) {
  const status = h('p.muted.small', {role: 'status'});
  const fresh = h('div.eis-link-fresh', {hidden: true});
  const actions = h('div.eis-link-actions');
  let active = false;

  const copy = async url => {
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      const tmp = h('input', {value: url});               // no clipboard on plain http: select it, the copy command still works
      document.body.append(tmp);
      tmp.select();
      const ok = document.execCommand && document.execCommand('copy');
      tmp.remove();
      if (!ok) return;
    }
    toast(t('remote.eisLink.copied'));
  };

  const show = r => {
    const qr = h('div.tpair-qr.eis-link-qr', {role: 'img', 'aria-label': t('remote.eisLink.qrAlt')});
    qr.innerHTML = r.qr;
    const input = h('input.text-input.eis-link-url', {type: 'text', readonly: true, value: r.url, 'aria-label': t('remote.eisLink.title'),
      onfocus: e => e.target.select()});
    fresh.replaceChildren(h('p.eis-link-once', t('remote.eisLink.fresh')), input,
      h('div.eis-link-row', qr, h('button.btn.btn-large.btn-blue', {onclick: () => copy(r.url)}, icon('upload', 22), h('span', t('remote.eisLink.copy')))));
    fresh.hidden = false;
  };

  const render = v => {
    active = !!v.active;
    status.textContent = active ? t('remote.eisLink.active', {time: fmtTime(v.info?.created_at)}) : t('remote.eisLink.none');
    actions.replaceChildren(
      h('button.btn.btn-large', {onclick: make}, icon('repeat'), h('span', t(active ? 'remote.eisLink.regen' : 'remote.eisLink.create'))),
      ...(active ? [h('button.btn.btn-large.btn-danger', {onclick: revoke}, h('span', t('remote.eisLink.revoke')))] : []));
  };

  async function load() {
    try { render(await api('/api/eismeister/link', undefined, {quiet: true})); } catch { status.textContent = t('remote.eisLink.failed'); }
  }
  async function make() {
    if (active && !(await confirmDialog(t('remote.eisLink.regenConfirm'), {danger: true, ok: t('remote.eisLink.regen')}))) return;
    try {
      const r = await api('/api/eismeister/link', {});
      render(r);
      show(r);
      reload();
    } catch { /* toast shown */ }
  }
  async function revoke() {
    if (!(await confirmDialog(t('remote.eisLink.revokeConfirm'), {danger: true, ok: t('remote.eisLink.revoke')}))) return;
    try {
      render(await api('/api/eismeister/link/revoke', {}));
      fresh.hidden = true;
      fresh.replaceChildren();
      reload();
    } catch { /* toast shown */ }
  }

  load();
  return {el: h('section.card.eis-link', h('h2', icon('board', 24), h('span', t('remote.eisLink.title'))),
    h('p.muted.small', t('remote.eisLink.hint')), status, actions, fresh), load};
}
