// Admin > Licht, the Shelly's webhook (docs/LIGHTS.md "Webhook from the Shelly"): the Shelly reports every change of the
// hall light to the StadionUhr, also a press on the wall switch. Make the address (shown once in a dialog, to copy into
// the Shelly), make a new one (the old one stops working at once) or remove it. The address is never kept in the browser.
import {api, confirmDialog, h, openDialog, t, toast} from './core.js';
import {icon} from './icons.js';

const errText = e => {
  const d = e && e.detail;
  return (d && typeof d === 'object' && d.message) ? d.message : t('light.failed');
};
const isIp = host => /^\d{1,3}(\.\d{1,3}){3}$/.test(host || '');

/** ``{el, paint(live)}``: ``hook`` from the config answer (``hall_hook``), ``host`` the stored Shelly address,
 * ``onChange`` reloads the page after a new or removed address. */
export function hookCard({hook, host, onChange}) {
  const set = !!(hook && hook.set);
  const chip = h('span.chip.hook-state');
  const make = h('button.btn.btn-blue', {disabled: !isIp(host), onclick: async () => {
    if (set && !(await confirmDialog(t('light.hookRenewConfirm'), {ok: t('light.hookRenew')}))) return;
    try {
      showUrl(await api('/api/light/hall/webhook', {}, {quiet: true}));
    } catch (e) { toast(errText(e), 'bad'); }
    onChange();
  }}, t(set ? 'light.hookRenew' : 'light.hookMake'));
  const remove = h('button.btn', {disabled: !set, onclick: async () => {
    if (!(await confirmDialog(t('light.hookRemoveConfirm'), {danger: true, ok: t('light.hookRemove')}))) return;
    try {
      await api('/api/light/hall/webhook', undefined, {method: 'DELETE', quiet: true});
    } catch (e) { toast(errText(e), 'bad'); }
    onChange();
  }}, t('light.hookRemove'));
  const note = host && !isIp(host) ? h('p.muted', t('light.hookNeedsIp')) : null;

  function paint(live) {
    chip.textContent = t(!set ? 'light.hookOff' : live ? 'light.hookLive' : 'light.hookIdle');
    chip.className = 'chip hook-state ' + (set && live ? 'chip-ok' : '');
  }
  paint(hook && hook.live);
  const el = h('div.light-hook', h('h3', t('light.hook'), ' ', chip), h('p.muted', t('light.hookHint')), note,
    h('div.inline-row', make, remove));
  return {el, paint};
}

/** The address, once: copy it into the Shelly (Gen1 Actions, Gen2 and newer Webhooks). */
function showUrl(r) {
  openDialog({
    title: t('light.hookUrlTitle'),
    className: 'dialog-wide',
    body: (el, close) => {
      const input = h('input.text-input.hook-url', {type: 'text', readonly: true, value: r.url, 'aria-label': t('light.hookUrl'),
        onfocus: e => e.target.select()});
      const copy = h('button.btn.btn-large.btn-blue', {onclick: async () => {
        try {
          await navigator.clipboard.writeText(r.url);
        } catch {
          input.select();                          // no clipboard on plain http: select it, the copy command still works
          if (!document.execCommand || !document.execCommand('copy')) return;
        }
        toast(t('light.hookCopied'));
      }}, icon('upload', 22), h('span', t('light.hookCopy')));
      el.append(h('p.dialog-text', t('light.hookUrlOnce')), input,
        h('ol.hook-steps', h('li', t('light.hookStepGen1')), h('li', t('light.hookStepGen2'))),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close')), copy));
    },
  });
}
