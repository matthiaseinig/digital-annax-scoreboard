// The rows of the game events with a plain sentence of when each plays, the playlist it plays or "Nichts", automatic on or off,
// shuffle and repeat of that playlist, the lead-in sound. A change is one call for that event (or that playlist) and repaints the rows
// it touches. Two places show it: Admin > Sounds > Ereignisse and "Playlisten für Ereignisse" on the Musik tab (sound-events.js,
// operator, no PIN; issue #350). The events are the server's (board.events), so new ones appear without a change here.
import {api, h, hasKey, isAdmin, stepper, switchRow, t} from './core.js';
import {sound, soundCall} from './sound.js';
import {playlistPicker} from './playlist-picker.js';
import {saveEvent, savePlaylist, segs} from './admin-sound-common.js';
import {eventNames, eventsOf, plainEventName} from './admin-sound-math.js';

// the lists of the mode pages (Eisdisco, Freier Lauf, Eiskunstlauf, Training) never belong to a game event (the server refuses them)
const APP_LISTS = ['eisdisco', 'freierlauf', 'eiskunstlauf', 'training'];
// events that play nothing until a list is chosen and need the explanation (the music between periods is "Pause")
const SILENT = ['period_end', 'game_end'];

/** The event's name ("Tor Heim"); an event without a label of its own (a newer server) reads its plain name. */
export const eventLabel = ev => (hasKey('sound.ev.' + ev) ? t('sound.ev.' + ev) : plainEventName(ev));

/** "When Heim scores, the playlist "Tor Heim" plays." / "..., nothing plays." */
export function eventSentence(ev, playlist) {
  const what = playlist ? t('sound.ev.whatList', {name: playlist.name || playlist.id}) : t('sound.ev.whatNone');
  return hasKey('sound.evSay.' + ev) ? t('sound.evSay.' + ev, {what}) : t('sound.evSay.other', {event: eventLabel(ev), what});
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
    const pick = playlistPicker({cls: 'ev-picker', label: eventLabel(ev), none: t('sound.ev.none'), onPick: async id => {
      try { await saveEvent(ev, {playlist_id: id || null}); } catch { /* toast */ }
      // binding a list to background music gives it shuffle and repeat on the server (issue #349, unless the operator chose them):
      // read the board once, so the switches of every row on that list show what the server stored
      if (id) { try { sound.board = await api('/api/sound/board', undefined, {quiet: true}); } catch { /* keep the local board */ } }
      new Set([ev, ...(id ? eventsOf(sound.board, id) : []), ...(pl ? eventsOf(sound.board, pl.id) : [])]).forEach(paint);
    }});
    pick.set(board.playlists.filter(p => !APP_LISTS.includes(p.id)).map(p => ({...p, tracks: p.tile_ids, bound: eventsOf(board, p.id)})), b.playlist_id || null);
    const auto = switchRow(t('sound.ev.auto'), b.auto, v => save({auto: v}));
    // shuffle and repeat belong to the playlist (every event on it shares them): the switches write the playlist
    const shared = pl ? eventsOf(board, pl.id).length > 1 : false;
    const listSwitch = (key, on, field) => {
      const sw = switchRow(t(key), on, async v => {
        try { await savePlaylist(pl.id, {[field]: v}); } catch { /* toast */ }
        eventsOf(sound.board, pl.id).forEach(paint);
      });
      sw.input.disabled = !pl;
      sw.el.classList.add('ev-' + field);
      return sw;
    };
    const shuffle = listSwitch('sound.ev.shuffle', pl?.mode === 'shuffle', 'shuffle');
    const repeat = listSwitch('sound.ev.repeat', !!pl && pl.repeat !== false, 'repeat');
    const notes = [];
    if (!pl && SILENT.includes(ev)) notes.push(h('small.ev-note', t('sound.ev.silentNote')));
    if (!pl && ev === 'game_win') notes.push(h('small.ev-note', t('sound.ev.winNote')));     // issue #349: a win without its list plays Spielende's
    const main = h('div.ev-main', h('div.ev-name', h('strong', eventLabel(ev)), h('span.ev-say' + (pl ? '' : '.none'), eventSentence(ev, pl)), ...notes),
      pick.el, h('div.ev-switches', h('div.ev-sw-row', auto.el, shuffle.el, repeat.el), shared ? h('small.muted.ev-hint', t('sound.ev.shuffleShared')) : null));
    // lead-in sound: an effect tile that plays first, then the song (after it ended, or together with it, ducked)
    const leadPick = playlistPicker({cls: 'ev-picker ev-lead-picker', label: t('sound.ev.lead'), none: t('sound.ev.leadNone'), empty: t('sound.ev.leadNone'),
      hintOf: () => t('sound.kindEffect'), onPick: id => save({lead_id: id || null})});
    leadPick.set(effects().map(x => ({id: x.id, name: x.label || x.id})), effects().some(x => x.id === b.lead_id) ? b.lead_id : null);
    // issue #425: the list a youth game (U7 to U17) plays at this event instead; "(wie oben)" plays the list above
    const youthPick = playlistPicker({cls: 'ev-picker ev-youth-picker', label: t('sound.ev.youth'), none: t('sound.ev.youthNone'), empty: t('sound.ev.youthNone'),
      onPick: async id => { try { await saveEvent(ev, {youth_playlist_id: id || null}); } catch { /* toast */ } paint(ev); }});
    youthPick.set(board.playlists.filter(p => !APP_LISTS.includes(p.id)).map(p => ({...p, tracks: p.tile_ids, bound: eventsOf(board, p.id)})), b.youth_playlist_id || null);
    const youth = h('div.ev-lead.ev-youth', h('span.field-label', t('sound.ev.youth')), youthPick.el, h('small.muted', t('sound.ev.youthHint')));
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
    return h('div.ev-row', {dataset: {event: ev}}, main, youth, h('div.ev-lead', ...parts));
  };
  function paint(ev) {
    const old = rows.get(ev);
    const el = row(ev);
    rows.set(ev, el);
    if (old) old.replaceWith(el);
    return el;
  }
  list.append(...eventNames(sound.board).map(paint));

  // the stoppage delay comes with the settings (admin only: the operator's page leaves it out), after the rows are there
  if (isAdmin()) (async () => {
    let settings = null;
    try { settings = await api('/api/sound/settings', undefined, {quiet: true}); } catch { return; }
    const delay = stepper({value: settings.stoppage_delay_s, min: 0, max: 30, step: 1, fmt: v => v + ' s', label: t('sound.ev.stoppageDelay'),
      onChange: v => soundCall('/api/sound/settings', {stoppage_delay_s: v}, {method: 'PUT'}).catch(() => {})});
    delayBox.replaceChildren(delay.el, h('small.muted', t('sound.ev.stoppageDelayHint')));
    delayBox.hidden = false;
  })();
  return h('div.sd-tab', h('p.ev-intro', t('sound.ev.intro')), list, delayBox);
}
