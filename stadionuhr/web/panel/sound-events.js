// "Playlisten für Ereignisse" (issue #350): which playlist plays at Tor, Strafe, Unterbrechung, Pause ... and its shuffle and repeat.
// Reached from the Musik tab (#sound/events), for the operator without the admin PIN; the rows are the same as Admin > Sounds >
// Ereignisse (admin-sound-events.js). Roles: the panel shows its pages to operators and admins only (app.js: a viewer sees the board,
// a trainer phone has its own app); the server refuses a viewer (401) and a trainer (403) on every call this page makes
// (api_sound.py, tests/test_event_playlists_350.py). A change is stored at once in the sound process's board (soundboard.json).
import {api, h, t, ui} from './core.js';
import {icon} from './icons.js';
import {sound} from './sound.js';
import {eventsTab} from './admin-sound-events.js';

export default {
  async mount(view) {
    const body = h('div.sd-body');
    view.append(h('div.page.page-scroll.page-sound-admin.page-ev-lists',
      h('header.page-head',
        h('button.btn', {onclick: () => ui.navigate('#sound'), 'aria-label': t('common.back')}, icon('back')),
        h('h1', t('sound.evPage.title'))),
      body));
    try {
      sound.board = await api('/api/sound/board', undefined, {quiet: true});
    } catch {
      body.append(h('p.muted', t('err.network')));
      return {};
    }
    body.replaceChildren(await eventsTab({}));
    return {};
  },
};
