// Admin "Sounds": playlists, events, output, library, and the tools an operator rarely needs. Contract: docs/SOUND.md.
// The board and the library are read once per visit; a tab renders from them (long lists only render what is visible) and every
// change is a small call that updates only what changed (admin-sound-common.js). Tabs: admin-sound-*.js.
import {api, h, local, t} from './core.js';
import {adminOnly, subHead} from './admin.js';
import {icon} from './icons.js';
import {loadSound, sound, soundCall} from './sound.js';
import {eventsTab} from './admin-sound-events.js';
import {libraryTab, resetUsb, stopPreview} from './admin-sound-library.js';
import {playlistsTab} from './admin-sound-playlists.js';
import {outputTab, toolsTab} from './admin-sound-tools.js';

/** One-time notices (an old board bound a game event to the Eisdisco list; the binding was cleared): shown until dismissed. */
function noticesBox() {
  const el = h('div.sd-notices', {hidden: true, role: 'status'});
  (async () => {
    let list = [];
    try { list = await api('/api/sound/notices', undefined, {quiet: true}); } catch { return; }
    if (!list.length) return;
    const ok = h('button.btn', {onclick: async () => {
      try { await soundCall('/api/sound/notices/dismiss', {}); el.hidden = true; } catch { /* toast shown */ }
    }}, icon('check', 20), h('span', t('sound.notice.ok')));
    el.replaceChildren(icon('bulb', 24), h('div.sd-notice-list', ...list.map(n => h('p',
      n.code === 'disco_binding_cleared' ? t('sound.notice.discoBinding', {event: t('sound.ev.' + n.event)}) : n.message))), ok);
    el.hidden = false;
  })();
  return el;
}

// ---- page --------------------------------------------------------------------------------------------------------------------
// what an operator needs first (playlists, events, output), then the library, then the rare tools
const TABS = [['playlists', 'sound.tab.playlists'], ['events', 'sound.tab.events'], ['output', 'sound.tab.output'], ['library', 'sound.tab.library'], ['tools', 'sound.tab.tools']];
const OLD_TABS = {tiles: 'tools', import: 'tools'};     // a remembered tab of the earlier page

export const soundsAdminPage = adminOnly({
  async mount(view) {
    resetUsb();
    let tab = local.get('soundAdminTab', 'playlists');
    tab = OLD_TABS[tab] || tab;
    if (!TABS.some(x => x[0] === tab)) tab = 'playlists';
    const bar = h('div.seg-row.sd-tabs', {role: 'tablist'});
    const body = h('div.sd-body');
    const paintBar = () => bar.replaceChildren(...TABS.map(([k, key]) => h('button.btn.seg' + (k === tab ? '.selected' : ''),
      {role: 'tab', dataset: {tab: k}, 'aria-selected': String(k === tab), onclick: () => ctx.go(k)}, t(key))));
    const ctx = {
      go(k) { tab = k; local.set('soundAdminTab', k); return ctx.render(); },
      /** The library only (an upload, an import, a rename, a delete): the board stays as it is. */
      async reloadLibrary() { try { sound.library = await api('/api/sound/library', undefined, {quiet: true}); sound.libraryStale = false; } catch { /* keep old */ } },
      /** Everything (a restored backup, an import of a board). */
      async reload({board = false} = {}) { if (board) { try { await loadSound(); } catch { /* keep old */ } } else await ctx.reloadLibrary(); await ctx.render(); },
      async render() {
        stopPreview();
        paintBar();
        const seq = ctx.seq = (ctx.seq || 0) + 1;
        if (tab === 'library' && sound.libraryStale) await ctx.reloadLibrary();     // "used by" changed with the playlists
        if (seq !== ctx.seq) return;
        const content = tab === 'playlists' ? playlistsTab(ctx) : tab === 'events' ? await eventsTab(ctx) : tab === 'output' ? outputTab(ctx)
          : tab === 'library' ? libraryTab(ctx) : toolsTab(ctx);
        if (seq === ctx.seq) body.replaceChildren(content);
      },
    };
    view.append(h('div.page.page-scroll.page-sound-admin', subHead(t('sound.admin.title')), noticesBox(), bar, body));
    try { await loadSound(); sound.libraryStale = false; } catch { body.append(h('p.muted', t('err.network'))); return {}; }
    await ctx.render();
    return {update() {}, destroy() { stopPreview(); }};
  },
});
