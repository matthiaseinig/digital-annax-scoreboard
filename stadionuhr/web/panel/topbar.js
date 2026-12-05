// The controls of the top bar (issues #52, #105): play/pause, volume, hall light and HUPE left of the clock, the shutdown button
// right of it. They are the same on every page, so no page header repeats them. The page entries (Home, Spiel, ...) are flat tabs
// (panel.html, panel.css); only these are buttons. The hall light is hall.js, the horn is game.js, the volume is volume-button.js,
// the shutdown is shutdown.js.
// Only operators and admins get them (a viewer is not allowed any of the calls, and must not poll /api/light/hall).
import {h, state, t, ui} from './core.js';
import {hornButton} from './game.js';
import {hallButton} from './hall.js';
import {icon} from './icons.js';
import {playLabel, playerButton, playerToggle} from './player.js';
import {masterVolume} from './sound.js';
import {shutdownButton} from './shutdown.js';
import {volumeButton} from './volume-button.js';
import {volumeOptions} from './volume-math.js';

/** The player's Play/Pause, icon only (the label is the aria-label and the tooltip, Play names the list it starts): the Musik tab's main
 * button's one decision (player.js playerToggle and playerButton; while a game is on Play starts the stoppage or the intermission
 * list, issue #179): red is MUSIK STOPP while music plays in a running game, green lifts MUSIK STOPP; then a
 * connected Bluetooth phone the snapshot names (AVRCP); then the player. On the Musik tab, the Eismeister page and the Eisdisco pages it follows that
 * page's player selection, anywhere else the live snapshot (Play resumes the server's current source). Hidden until the server has a sound block. */
function playButton(getRoute) {
  const ic = h('span.tb-play-icon');
  const btn = h('button.btn.tb-play', {type: 'button', hidden: true, 'aria-pressed': 'false', onclick: () => playerToggle({page: getRoute()})}, ic);
  let last = null;
  return {
    el: btn,
    update(s) {
      btn.hidden = !s.sound;
      if (!s.sound) return;
      const pb = playerButton(s, {page: getRoute()});
      const {pause, disabled} = pb;
      const label = playLabel(pb);     // Play names the list it starts (the game's stoppage or break list while a game is on)
      const key = (pause ? 'p' : 'P') + (disabled ? 'D' : '') + '|' + label;
      if (last === key) return;
      last = key;
      ic.replaceChildren(icon(pause ? 'pause' : 'play', 30));
      btn.disabled = disabled;
      btn.classList.toggle('is-pause', pause);
      btn.setAttribute('aria-pressed', String(pause));
      btn.setAttribute('aria-label', label);
      btn.title = label;
    },
  };
}

function mount(clockEl, getRoute) {
  const play = playButton(getRoute);
  const vol = volumeButton({label: t('sound.volume'), onInput: v => masterVolume(v, volumeOptions(getRoute()))});
  const hall = hallButton({compact: true, confirmOff: true, paused: () => getRoute() === 'light'});   // the Licht page reads the status itself and hands it on
  const horn = hornButton({compact: true});
  const off = shutdownButton();
  const els = [play.el, vol.el, hall.el, horn];
  vol.el.hidden = true;                      // until the server says it has a sound block
  clockEl.before(...els);
  clockEl.after(off);
  ui.hallStatus = s => hall.setStatus(s);
  ui.playerChanged = () => { if (state) play.update(state); };    // a page's player was painted or left (player.js)
  return {
    update(s) {
      hall.update(s);
      play.update(s);
      vol.el.hidden = !s.sound;
      if (s.sound && s.sound.volume) vol.set(s.sound.volume.master);
    },
    closeVolume: vol.close,
    destroy() {
      vol.destroy(); hall.destroy();
      [...els, off].forEach(e => e.remove());
      ui.hallStatus = null;
      ui.playerChanged = null;
    },
  };
}

/** createTopbar({clockEl, getRoute}) -> {sync(operator, state, key), update(state), closeVolume()}. ``sync`` mounts the controls for an
 * operator or admin and removes them again (poll stopped) when the role drops. ``key`` names what the controls were built from (role,
 * admin unlock, language): when it changes they are built again, so the shutdown button's permission and every label are read anew
 * without a reload. */
export function createTopbar({clockEl, getRoute}) {
  let bar = null, built = null;
  return {
    sync(operator, state, key = '') {
      if (bar && (!operator || key !== built)) { bar.destroy(); bar = null; }
      if (operator && !bar) { bar = mount(clockEl, getRoute); built = key; }
      if (bar && state) bar.update(state);
    },
    update(s) { if (bar) bar.update(s); },
    closeVolume() { if (bar) bar.closeVolume(); },
  };
}
