// Admin > Sounds > Ereignisse: one row per game event with a plain sentence of when it plays, the playlist it plays or "Nichts",
// automatic on or off, shuffle, the lead-in sound. A change is one call for that event and repaints that row only.
import {api, h, stepper, switchRow, t} from './core.js';
import {sound, soundCall} from './sound.js';
import {playlistPicker} from './playlist-picker.js';
import {saveEvent, savePlaylist, segs} from './admin-sound-common.js';
import {eventsOf} from './admin-sound-math.js';

export const EVENTS = ['goal_home', 'goal_guest', 'penalty_home', 'penalty_guest', 'timeout_home', 'timeout_guest', 'period_start', 'period_end',
  'game_end', 'intermission', 'stoppage'];
// the lists of the mode pages (Eisdisco, Freier Lauf, Eiskunstlauf, Training) never belong to a game event (the server refuses them)
const APP_LISTS = ['eisdisco', 'freierlauf', 'eiskunstlauf', 'training'];
// events that play nothing until a list is chosen and need the explanation (the music between periods is "Pause")
const SILENT = ['period_end', 'game_end'];

/** "When Heim scores, the playlist "Tor Heim" plays." / "..., nothing plays." */
export function eventSentence(ev, playlist) {
  return t('sound.evSay.' + ev, {what: playlist ? t('sound.ev.whatList', {name: playlist.name || playlist.id}) : t('sound.ev.whatNone')});
}

export async function eventsTab(ctx) {
  const effects = () => sound.board.tiles.filter(x => x.kind === 'effect');
  const rows = new Map();
  const list = h('div.ev-list');
  const delayBox = h('section.card.ev-delay', {hidden: true});

  const row = ev => {
    const board = sound.board;
    const b = board.events[ev] || {playlist_id: null, auto: false};
    const pl = board.playlists.find(p => p.id === b.playlist_id) || null;
    const save = async body => { try { await saveEvent(ev, body); } catch { /* toast */ } paint(ev); };
    const pick = playlistPicker({cls: 'ev-picker', label: t('sound.ev.' + ev), none: t('sound.ev.none'), onPick: async id => {
      try { await saveEvent(ev, {playlist_id: id || null}); } catch { /* toast */ }
      paint(ev);
    }});
    pick.set(board.playlists.filter(p => !APP_LISTS.includes(p.id)).map(p => ({...p, tracks: p.tile_ids, bound: eventsOf(board, p.id)})), b.playlist_id || null);
    const auto = switchRow(t('sound.ev.auto'), b.auto, v => save({auto: v}));
    // shuffle belongs to the playlist (every event on it shares it): the switch writes the playlist's mode
    const shared = pl ? eventsOf(board, pl.id).length > 1 : false;
    const shuffle = switchRow(t('sound.ev.shuffle'), pl?.mode === 'shuffle', async v => {
      try { await savePlaylist(pl.id, {shuffle: v}); } catch { /* toast */ }
      eventsOf(sound.board, pl.id).forEach(paint);
    });
    shuffle.input.disabled = !pl;
    const notes = [];
    if (!pl && SILENT.includes(ev)) notes.push(h('small.ev-note', t('sound.ev.silentNote')));
    const main = h('div.ev-main', h('div.ev-name', h('strong', t('sound.ev.' + ev)), h('span.ev-say' + (pl ? '' : '.none'), eventSentence(ev, pl)), ...notes),
      pick.el, h('div.ev-switches', h('div.ev-sw-row', auto.el, shuffle.el), shared ? h('small.muted.ev-hint', t('sound.ev.shuffleShared')) : null));
    // lead-in sound: an effect tile that plays first, then the song (after it ended, or together with it, ducked)
    const leadPick = playlistPicker({cls: 'ev-picker ev-lead-picker', label: t('sound.ev.lead'), none: t('sound.ev.leadNone'), empty: t('sound.ev.leadNone'),
      hintOf: () => t('sound.kindEffect'), onPick: id => save({lead_id: id || null})});
    leadPick.set(effects().map(x => ({id: x.id, name: x.label || x.id})), effects().some(x => x.id === b.lead_id) ? b.lead_id : null);
    const parts = [h('span.field-label', t('sound.ev.lead')), leadPick.el];
    if (b.lead_id) {
      let timer = null;
      const gap = stepper({value: (b.gap_ms || 0) / 1000, min: 0, max: 2, step: 0.1, fmt: v => v.toFixed(1) + ' s', label: t('sound.ev.gap'), onChange: v => {
        clearTimeout(timer);
        timer = setTimeout(() => saveEvent(ev, {gap_ms: Math.round(v * 1000)}).catch(() => {}), 400);
      }});
      parts.push(segs([['after', t('sound.ev.after')], ['together', t('sound.ev.together')]], b.combo || 'after', v => save({combo: v})),
        gap.el, h('small.muted', t('sound.ev.combo.' + (b.combo || 'after'))));
    }
    return h('div.ev-row', {dataset: {event: ev}}, main, h('div.ev-lead', ...parts));
  };
  function paint(ev) {
    const old = rows.get(ev);
    const el = row(ev);
    rows.set(ev, el);
    if (old) old.replaceWith(el);
    return el;
  }
  list.append(...EVENTS.map(paint));

  // the stoppage delay comes with the settings, after the rows are there
  (async () => {
    let settings = null;
    try { settings = await api('/api/sound/settings', undefined, {quiet: true}); } catch { return; }
    const delay = stepper({value: settings.stoppage_delay_s, min: 0, max: 30, step: 1, fmt: v => v + ' s', label: t('sound.ev.stoppageDelay'),
      onChange: v => soundCall('/api/sound/settings', {stoppage_delay_s: v}, {method: 'PUT'}).catch(() => {})});
    delayBox.replaceChildren(delay.el, h('small.muted', t('sound.ev.stoppageDelayHint')));
    delayBox.hidden = false;
  })();
  return h('div.sd-tab', h('p.ev-intro', t('sound.ev.intro')), list, delayBox);
}
