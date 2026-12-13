// Sound: the Musik tab (the central music player, player.js) and the pieces the Spiel and start pages share (the compact
// strip with the plain Play/Pause; no MUSIK STOPP any more, issue #372). Contract: docs/SOUND.md. The snapshot's
// `sound` block drives everything live; board and library are read once per visit.
import {api, h, state, t, toast, ui} from './core.js';
import {icon} from './icons.js';
import {coverThumb} from './cover.js';
import {eisdiscKeyOf, modeKeyOf, musikKeyOf, oneLine, playAction, showsPause} from './player-math.js';
import {volumeButton} from './volume-button.js';

export const mmssMs = ms => {
  if (ms === null || ms === undefined) return '-:--';
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};

/** Operator and admin calls: errors show the server's German message, 423 with code timeout (Auszeit) gets its own translated text. */
export async function soundCall(path, body, opts = {}) {
  try {
    return await api(path, body, {quiet: true, ...opts});
  } catch (e) {
    const d = e.detail && typeof e.detail === 'object' ? e.detail : null;
    if (e.status === 423 && d?.code === 'timeout') toast(t('sound.timeoutRefusal'), 'bad');
    else if (e.status !== 401 && e.status !== 403) toast(d?.message || (e.status === 0 ? t('err.network') : t('err.server', {detail: String(e.message)})), 'bad');
    else toast(t('err.unauthorized'), 'bad');
    throw e;
  }
}

/** The master volume slider's call. It names the mode the slider was moved in, so the server remembers the volume under that
 * mode and a late request never lands in the memory of the mode running by then: ``idle`` (the start page and the Eismeister
 * page) names only a running Eisdisco kind, else ""; the Musik tab (``musik``) names ``musikKeyOf`` (the Eisdisco kind, or the
 * game mode once the board left the untouched state); every other page names ``modeKeyOf`` (the selected game mode in the
 * pregame, the Einlauf and the game, or the Eisdisco kind). */
export const masterVolume = (v, {idle = false, musik = false} = {}) => soundCall('/api/sound/volume',
  {master: v, mode: (musik ? musikKeyOf(state) : idle ? eisdiscKeyOf(state) : modeKeyOf(state)) || ''}).catch(() => {});

export const sound = {board: null, library: null};
export async function loadSound() {
  const [board, library] = await Promise.all([api('/api/sound/board', undefined, {quiet: true}), api('/api/sound/library', undefined, {quiet: true})]);
  sound.board = board; sound.library = library;
  return sound;
}

export const TILE_COLORS = ['red', 'orange', 'yellow', 'green', 'teal', 'blue', 'indigo', 'purple', 'pink', 'grey'];
export const TILE_ICONS = ['horn', 'megaphone', 'music', 'goal', 'penalty', 'timeout', 'goalie', 'period'];
export const tileIcon = name => ({period: 'clock'}[name] || name);

/** What a tap on the strips' Play/Pause does (the start page and the Spiel page). The Musik tab's main button and the top bar's are
 * not this: they share player.js ``playerToggle``, which knows the selected source. A pause is only a pause (issue #372). */
async function playPauseAction() {
  const path = playAction(state) === 'pause' ? '/api/sound/player/pause' : '/api/sound/player/play';
  try { await soundCall(path, {}); } catch { /* toast shown */ }
}

/** The strips' Play/Pause: the same mapping as the Musik tab's button (player-math.js playAction): while music is audible it
 * pauses (also while the game is in play, issue #372: the next clock stop starts the stoppage music); with nothing audible it
 * plays (resume, or the player's last source). */
export function playPauseButton({compact = false} = {}) {
  const ic = h('span.ms-icon');
  const label = h('span.ms-label');
  const btn = h('button.btn.musik-stopp.play-pause' + (compact ? '.compact' : ''), {onclick: () => playPauseAction()}, ic, h('span.ms-text' + (compact ? '.ms-sr' : ''), label));
  let last = null;
  return {
    el: btn,
    update(s) {
      const pause = showsPause(s);
      if (last === pause) return;
      last = pause;
      btn.classList.toggle('is-pause', pause);
      btn.setAttribute('aria-pressed', String(pause));
      ic.replaceChildren(icon(pause ? 'pause' : 'play', compact ? 32 : 44));
      label.textContent = t(pause ? 'player.pause' : 'player.play');
      btn.setAttribute('aria-label', label.textContent);
    },
  };
}

function progress(el, pos, dur) {
  el.style.width = pos != null && dur ? Math.max(0, Math.min(100, (pos / dur) * 100)) + '%' : '0';
}

/** The strip on the Spiel page, one row: what plays (`extra` optional, left of it), the plain Play/Pause right (in every phase:
 * the slot where MUSIK STOPP was in play until issue #372). The horn, the hall light and the volume are in the top bar (topbar.js).
 * Play/Pause and the now-playing line are hidden when the server has no sound block; `extra` stays. */
export function soundStrip({extra = null} = {}) {
  const pp = playPauseButton({compact: true});
  const name = h('span.ss-name');
  const time = h('span.ss-time');
  const bar = h('i');
  const cov = coverThumb('md');
  // the cover left, the title (wraps, never cut at its start), the time right-aligned at a fixed place (issue #179 point 8)
  const status = h('div.ss-status', h('span.ss-note', icon('music', 22)), cov.el, h('span.ss-text', name), time, h('span.ss-bar', bar));
  pp.el.hidden = status.hidden = true;
  const el = h('div.sound-strip', extra, status, pp.el);
  return {
    el,
    update(s) {
      const sn = s.sound;
      pp.el.hidden = status.hidden = !sn;
      el.classList.toggle('no-sound', !sn);
      if (!sn) return;
      pp.update(s);
      el.classList.toggle('timeout-hold', !!sn.timeout_hold);
      const m = sn.music;
      const fx = sn.effects?.length ? sn.effects[0] : null;
      let text, p = null, clock = '', song = null;
      if (sn.timeout_hold) text = t('sound.timeoutShort');
      else if (m.playing) { text = (m.paused ? '⏸ ' : '') + oneLine(m.name || '-', m.artist); clock = mmssMs(m.pos_ms) + (m.dur_ms ? ' / ' + mmssMs(m.dur_ms) : ''); p = m; song = m; }
      else if (fx) { text = fx.name; clock = mmssMs(fx.pos_ms); p = fx; }
      else text = sn.available ? t('sound.idleShort') : t('sound.unavailable');
      name.textContent = text;
      time.textContent = clock;
      cov.set(song?.sound_id, song?.cover);
      progress(bar, p?.pos_ms, p?.dur_ms);
    },
  };
}

// ---- the page: the central music player (docs/SOUND.md "Musik und Playlists") ---------------------------------------
// The game event playlists (Tor, Strafe, Unterbrechung, Pause ...) are set on their own page, reached from here by the labelled button
// "Playlisten für Ereignisse" (#sound/events, sound-events.js, operator without PIN; issue #350). The volume is the button in the top bar
// (volume-button.js); no page has its own slider.

export default {
  async mount(view) {
    const {musicPlayer} = await import('./player.js');
    // the volume key sits with the transport keys (issue #109), the top bar's stays too; the Musik tab names its own memory key (masterVolume ``musik``)
    const vol = volumeButton({label: t('sound.volume'), onInput: v => masterVolume(v, {musik: true})});
    // outside any mode nothing is saved under the last game mode (issue #29); ``route``: the top bar follows this player's selection
    // Playlisten für Ereignisse (issue #350): in the list's header, with its words at every width (the source row and the controls column
    // have no room left at 800x480)
    const events = h('button.btn.ev-lists-open', {type: 'button', title: t('sound.evPage.openSub'), onclick: () => ui.navigate('#sound/events')},
      icon('goal', 22), h('span', t('sound.evPage.open')));
    const player = musicPlayer({tag: musikKeyOf, route: 'sound', extra: [vol.el], search: true, headExtra: [events]});
    // two columns (issue #109): the controls left (one third, never scrolled away), the playlist and the source settings right (two thirds,
    // the list scrolls inside its card); phones stack them, controls first
    const page = h('div.page.page-sound',
      h('div.music-cols',
        h('div.music-left', h('div.music-top', player.transport)),
        player.panel));
    view.append(page);
    function update(s) {
      player.update(s);
      const sn = s?.sound;
      if (!sn) return;
      if (sn.volume) vol.set(sn.volume.master);
    }
    if (state) update(state);      // on the page now: the top bar takes this player's selection at once
    await player.ready;
    return {update, destroy() { vol.destroy(); player.destroy(); }};
  },
};
