// Eisdisco: the board shows the time of day, the music plays from any playlist (the "Eisdisco" one by default), a USB
// stick or an external device. "Beenden" top left, the horn top right (under the tab bar clock), the
// shared transport (player.js), no volume control of its own (the top bar's volume button), the playlist with drag-and-drop and "add from the library".
// No MUSIK STOPP button here (owner): Play/Pause is a plain pause outside a game. Contract: docs/SOUND.md, docs/SPEC.md 4.9.
// Freier Lauf (public skating) is the same page with kind "free": its own playlist ("freierlauf") is the first pick,
// its own title and exit label; from 760 px wide the page has two columns (issue #50): the music controls left (about 40%), the playlist right; the server mode is the same (time of day, nothing automatic), see docs/SPEC.md 4.9.
// Eiskunstlauf (figure skating, Eislaufschule) is again the same page with kind "figure": no game clock, music only, its
// own playlist ("eiskunstlauf"). Training (issue #29) is again the same page with kind "training": music only, its own playlist
// ("training"); a paired trainer phone runs it too (trainer.js). Every mode remembers its playlist and volume (player.js, docs/SPEC.md 4.9).
import {api, confirmDialog, h, setState, state, t, ui} from './core.js';
import {icon} from './icons.js';
import {sceneOfferButton} from './light.js';
import {musicPlayer} from './player.js';
import {soundCall} from './sound.js';
import {trainerPairButton} from './trainer-pair.js';

/** End the running mode and stop its music (the "Beenden" key of the mode page and of the Start page's banner); true when it worked. #307: asks first (Beenden / Abbrechen); Abbrechen leaves the mode running and returns false. */
export async function endMode() {
  if (!(await confirmDialog(t('disco.endConfirm'), {danger: true, ok: t('common.end')}))) return false;
  try {
    if (state?.disco?.active) setState(await api('/api/disco', {active: false}));
    await soundCall('/api/sound/stop', {layer: 'music'}).catch(() => {});
    return true;
  } catch { return false; /* toast shown */ }
}

const KINDS = {
  disco: {hash: '#disco', key: 'disco', first: null},
  free: {hash: '#free', key: 'free', first: 'freierlauf'},
  figure: {hash: '#figure', key: 'figure', first: 'eiskunstlauf'},
  training: {hash: '#training', key: 'training', first: 'training'},
};

function modePage(kind) {
  const K = KINDS[kind];
  return {
    async mount(view) {
      const player = musicPlayer({route: kind, first: K.first});
      const offer = sceneOfferButton();
      const warn = h('div.disco-warn', {hidden: true, role: 'status'}, icon('clock', 24), h('span', t('disco.noTime')));
      const leave = h('button.btn.btn-large.btn-danger.btn-end.disco-leave', {onclick: async () => {
        if (await endMode()) ui.navigate('#start');
      }}, icon('stop', 28), h('span', t('common.end')));
      const pair = kind === 'training' ? trainerPairButton() : null;     // an operator pairs the trainer phone here (issue #29)
      // two columns (issue #50): the music controls left (about 40%, the transport buttons at its bottom), the playlist right;
      // one column on a narrow window
      const page = h('div.page.page-disco.page-' + kind,
        h('div.disco-cols',
          h('div.disco-left',
            h('header.disco-head', leave, h('h1', ...(kind === 'free' ? [icon('clock', 36)] : kind === 'figure' || kind === 'training' ? [icon('music', 36)] : []), t(K.key + '.title'))),
            h('div.disco-info', warn, offer.el, pair),      // scrolls when the window is low: the transport below stays whole
            h('div.music-top', player.transport)),
          player.panel));
      view.append(page);
      function update(s) {
        if (!s) return;
        // left on another panel, or the server restarted (the mode is not kept over a restart): back to Modus; the other
        // kind (switched from another panel): its page
        if (s.disco && location.hash.startsWith(K.hash)) {
          if (!s.disco.active) { ui.navigate('#start'); return; }
          const there = KINDS[s.disco.kind] || KINDS.disco;
          if (there !== K) { ui.navigate(there.hash); return; }
        }
        const ic = s.idle_clock;
        warn.hidden = !ic || ic.synced !== false;
        player.update(s);
        offer.update(s);
      }
      await player.ready;
      return {update, destroy: player.destroy};
    },
  };
}

export default modePage('disco');
export const free = modePage('free');
export const figure = modePage('figure');
export const training = modePage('training');
export const modeHash = kind => (KINDS[kind] || KINDS.disco).hash;
