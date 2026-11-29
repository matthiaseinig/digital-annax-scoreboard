// Crest picker (Mannschaften on the Modus page): every crest that was ever set is kept on the box. Pick one from the
// library, upload a file, or let the box download one from a URL (the server checks the address and the image).
import {api, ApiError, confirmDialog, h, isAdmin, openDialog, setState, t, teamName, toast} from './core.js';
import {icon} from './icons.js';

/** Applies the state a crest route answered; a crest that stands while the team library could not be saved gets a hint. */
export function applyCrestState(s) {
  setState(s);
  if (s && s.library_synced === false) toast(t('crest.notSynced'), 'bad');
}

export function crestPicker(side) {
  openDialog({
    title: t('crest.title', {team: teamName(side)}),
    className: 'dialog-wide dialog-crest',
    body: (el, close) => {
      const grid = h('div.crest-grid');
      const file = h('input', {type: 'file', accept: 'image/png,image/svg+xml,.png,.svg', hidden: true, onchange: async e => {
        const f = e.target.files[0];
        e.target.value = '';
        if (!f) return;
        if (f.size > 1024 * 1024) { toast(t('mode.teamLogoBad'), 'bad'); return; }
        const form = new FormData();
        form.append('file', f, f.name);
        try { applyCrestState(await api('/api/team/' + side + '/logo', undefined, {form, quiet: true})); close(); } catch { toast(t('mode.teamLogoBad'), 'bad'); }
      }});
      const url = h('input.text-input', {type: 'url', inputmode: 'url', placeholder: 'https://', 'aria-label': t('crest.urlLabel'), maxlength: 500});
      const msg = h('p.crest-msg', {role: 'status'});
      const load = h('button.btn.btn-large.btn-blue', {onclick: async () => {
        const v = url.value.trim();
        if (!v) return;
        load.disabled = true; msg.textContent = t('crest.loading'); msg.className = 'crest-msg';
        try {
          applyCrestState(await api('/api/team/' + side + '/logo/url', {url: v}, {quiet: true}));
          close();
        } catch (e) {
          msg.textContent = e instanceof ApiError && typeof e.detail === 'string' ? e.detail : t('err.network');
          msg.className = 'crest-msg bad';
        }
        load.disabled = false;
      }}, t('crest.load'));
      const render = async () => {
        let lib = [];
        try { lib = await api('/api/crests', undefined, {quiet: true}); } catch { /* none */ }
        if (!lib.length) { grid.replaceChildren(h('p.muted.crest-empty', t('crest.empty'))); return; }
        grid.replaceChildren(...lib.map(c => h('div.crest-cell',
          h('button.btn.crest-tile', {'aria-label': t('crest.pick'), onclick: async () => {
            try { applyCrestState(await api('/api/team/' + side + '/logo/library', {id: c.id})); close(); } catch { /* toast shown */ }
          }}, h('img', {src: c.url, alt: ''})),
          isAdmin() ? h('button.btn.crest-del', {'aria-label': t('common.delete'), onclick: async () => {
            if (await confirmDialog(t('crest.deleteConfirm'), {danger: true, ok: t('common.delete')})) {
              await api('/api/crests/' + c.id, undefined, {method: 'DELETE'}).catch(() => {});
              render();
            }
          }}, icon('trash', 18)) : null)));
      };
      el.append(
        h('h3.crest-h', t('crest.library')), grid,
        h('div.crest-new',
          h('div.crest-url', h('span.field-label', t('crest.fromUrl')), h('div.inline-row', url, load), msg),
          h('div.crest-upload', h('span.field-label', t('crest.fromFile')),
            h('button.btn.btn-large', {onclick: () => file.click()}, icon('upload', 22), h('span', t('mode.teamLogoPick'))), file)),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
      render();
    },
  });
}
