// Vor dem Spiel (docs/SPEC.md 4.11, docs/DESIGN-PANEL.md 3.2a): the setup hub, shown instead of the Spiel page until the
// game begins. Three columns: LEFT the music (what plays, the playlist, transport, volume, Bluetooth), CENTRE the teams, the
// clock (time of day or warm-up countdown), the horn, the Einlauf and "Spiel beginnen" (the only green button), RIGHT the
// light (master switch, hall light, the Einlauf scenes). The operator does the whole setup here, lets the music run and plans
// the Einlauf. No goals, penalties or timeouts exist before the first faceoff.
import {api, h, onState, openDialog, setState, state, t, teamName, toast, ui} from './core.js';
import {clockFace} from './clockface.js';
import {countdownDialog} from './dialogs.js';
import {eisplanCard} from './eisplan.js';
import {applyChoice, checkBeforeStart, gameUsesLight} from './lightcheck.js';
import {hoBegin, hoCard, hoSheet, paintBegin} from './ho.js';
import {markTestLocked} from './testmode.js';
import {offerCard, offerCheck, offerDialog} from './ho-offer.js';
import {icon} from './icons.js';
import {connText, errText, hallSet, hallText, masterSwitch, press, rememberScene, sceneButton, sceneOfferButton} from './light.js';
import {pushHall} from './hall.js';
import {modeKeyOf, needsKeep, orderedLists, playAction, preselect, showsPause} from './player-math.js';
import {playlistPicker} from './playlist-picker.js';
import {phoneRemoteCard} from './trainer-pair.js';
import {managePlaylists, recalled, rememberPlaylist} from './player.js';
import {mmssMs, soundCall} from './sound.js';
import {coverThumb} from './cover.js';
import {clashBar, teamEditDialog} from './teamedit.js';
import {teamPicker} from './teamlib.js';
import {loadPresets, modeText, presetLabel, presetSummary} from './start.js';
import {MAX_COUNTDOWN_S, countdownView} from './warmup-math.js';

const post = (path, body = {}) => api(path, body).then(setState).catch(() => {});
const SHORT = '(max-height: 560px) and (orientation: landscape)';   // the rink panel, 800x480 (#564)
const LIGHT_POLL_MS = 3000;   // one GET status and one GET config per open pregame panel, only while the pregame page shows

// ---- LEFT: music ---------------------------------------------------------------------------------------------------------
function musicColumn() {
  let lists = [], allLists = [], sel = null;
  let modePick = null, lastMode;     // the playlist the selected game mode remembers (GET /api/mode-memory); lastMode: the mode it was read for
  const title = h('div.pg-now-title'), artist = h('div.pg-now-artist'), time = h('div.pg-now-time'), bar = h('i');
  const cov = coverThumb('md');
  const now = h('div.pg-now.cv-row', cov.el, h('div.cv-text', title, artist, h('div.pg-now-bar', bar), time));
  const picker = playlistPicker({cls: 'pg-picker', label: t('player.playlist'), manage: () => managePlaylists(allLists, async () => { await reload(); return allLists; }), onPick: id => {
    sel = id;
    picker.set(lists, sel);
    rememberPlaylist(sel);
    if (needsKeep(sel, modePick)) {          // every pick is stored for the selected game mode, like the pregame volume
      modePick = sel;
      api('/api/mode-memory', {playlist: sel, mode: modeKeyOf(state) || ''}, {method: 'PUT', quiet: true}).catch(() => {});
    }
    if (showsPause(state)) play(true);       // music is running: the chosen list takes over at once
  }});
  const tb = (name, key, onclick) => h('button.btn.pg-tp', {'aria-label': t(key), title: t(key), onclick}, icon(name, 32));
  const prev = tb('prev', 'player.prev', () => soundCall('/api/sound/player/prev', {}).catch(() => {}));
  const next = tb('skip', 'player.next', () => soundCall('/api/sound/player/next', {}).catch(() => {}));
  const playBtn = h('button.btn.pg-tp.pg-play', {onclick: () => play(false)});
  function play(force) {
    const pause = !force && playAction(state) === 'pause';   // a plain pause (player-math.js, issue #372)
    return soundCall(pause ? '/api/sound/player/pause' : '/api/sound/player/play', pause ? {} : {playlist_id: sel}).catch(() => {});
  }
  const btText = h('span.pg-bt-text');
  const btBtn = h('button.btn.pg-bt-btn', {onclick: () => ui.navigate('#sound')}, icon('bluetooth', 24), h('span', t('player.connect')));
  const el = h('section.card.pg-col.pg-music', h('h2', icon('music', 26), h('span', t('pre.music'))), now,
    h('div.pg-picker-wrap', h('span.field-label', t('player.playlist')), picker.el),
    h('div.pg-transport', prev, playBtn, next),
    h('div.pg-bt', btText, btBtn));

  async function reload() {
    try { allLists = await api('/api/sound/playlists', undefined, {quiet: true}); lists = orderedLists(allLists); } catch { allLists = []; lists = []; }
    try { modePick = (await api('/api/mode-memory', undefined, {quiet: true}))?.playlist || null; } catch { modePick = null; }
    if (!lists.some(p => p.id === sel)) sel = preselect(lists.map(p => p.id), {modePick, recalled: recalled()});
    picker.set(lists, sel);
    picker.setDisabled(!lists.length);
  }
  return {
    el, reload,
    update(s) {
      const mk = modeKeyOf(s);
      if (lastMode !== undefined && mk !== lastMode) { sel = null; reload(); }     // another game mode: its own remembered playlist
      lastMode = mk;
      const sn = s.sound;
      const m = sn?.music || {};
      title.textContent = m.playing || m.held ? m.name || '-' : sn ? (sn.available ? t('sound.nothingPlaying') : t('sound.unavailable')) : t('pre.noSound');
      artist.textContent = m.playing || m.held ? m.artist || '' : '';
      cov.set(m.playing || m.held ? m.sound_id : '', m.cover);
      time.textContent = m.playing && !m.held ? mmssMs(m.pos_ms) + (m.dur_ms ? ' / ' + mmssMs(m.dur_ms) : '') + (m.paused ? ' · ' + t('sound.paused') : '') : '';
      bar.style.width = m.pos_ms != null && m.dur_ms && m.playing ? Math.max(0, Math.min(100, (m.pos_ms / m.dur_ms) * 100)) + '%' : '0';
      const pause = showsPause(s);
      playBtn.replaceChildren(icon(pause ? 'pause' : 'play', 40));
      playBtn.setAttribute('aria-label', t(pause ? 'player.pause' : 'player.play'));
      playBtn.classList.toggle('is-pause', pause);
      for (const b of [playBtn, prev, next]) b.disabled = !sn?.available;
      const bt = sn?.bluetooth;
      btText.textContent = !bt || !bt.available ? t('pre.bt.off') : bt.connected ? t('pre.bt.connected') : bt.pairing ? t('pre.bt.pairing') : t('pre.bt.ready');
      btText.classList.toggle('on', !!bt?.connected);
    },
  };
}

// ---- RIGHT: light --------------------------------------------------------------------------------------------------------
function lightColumn() {
  let st = null, cfg = null, timer = null, active = false;
  const chip = h('span.chip.light-conn');
  const master = masterSwitch({label: t('pre.light.master'), hint: t('pre.light.masterHint'), onSaved: () => refresh()});
  const hall = h('button.btn.pg-hall', {onclick: () => {
    if (st?.shelly?.configured) hallSet(st.shelly.state !== 'on').then(refresh);
  }}, icon('hall', 28), h('span.pg-hall-text'));
  const scenes = h('div.pg-scenes');
  const off = h('button.btn.pg-light-off', {onclick: () => api('/api/light/off', {}, {quiet: true})
    .then(r => { toast(t('light.offDone', {n: r.switched_off})); refresh(); }).catch(e => toast(errText(e), 'bad'))}, icon('stop', 26), h('span', t('light.off')));
  const note = h('p.muted.pg-light-note');
  const offer = sceneOfferButton();     // the game mode's last scene as one tap, never pressed by itself
  const el = h('section.card.pg-col.pg-light', h('h2', icon('bulb', 26), h('span', t('light.title')), chip), master.el, hall, scenes, offer.el, off, note);

  function paint() {
    const online = st?.connection === 'online';
    chip.className = 'chip light-conn ' + (online ? 'chip-ok' : '');
    chip.textContent = connText(st);
    master.set(st?.auto);
    const sh = st?.shelly;   // the hall light is the Shelly's: it works with Daslight offline
    hall.disabled = !sh || !sh.configured;
    hall.classList.toggle('is-on', sh?.state === 'on');
    hall.setAttribute('aria-pressed', String(sh?.state === 'on'));
    hall.querySelector('.pg-hall-text').textContent = hallText(sh);
    const list = (cfg?.scenes || []);
    scenes.replaceChildren(...list.map(sc => {
      const b = st ? sceneButton(sc, st.buttons || []) : null;
      const x = h('button.btn.pg-scene', {disabled: !online || !b, 'aria-pressed': String(!!(b && b.on)), onclick: () => press({uuid: b.uuid, on: !b.on}).then(r => { if (r && !b.on) rememberScene(sc.label, modeKeyOf(state)); return refresh(); })},
        icon('bulb', 26), h('span', sc.label));
      x.classList.toggle('is-on', !!(b && b.on));
      return x;
    }));
    off.disabled = !online;
    note.textContent = !list.length ? t('light.noScenes') : !st?.configured ? t('pre.light.unconfigured') : '';
  }
  async function refresh() {
    if (!active) return;
    try {
      st = await api('/api/light/status', undefined, {quiet: true});
      cfg = await api('/api/light/config', undefined, {quiet: true});
    } catch { return; }
    paint();
  }
  // one timer per page: it ends when the page is left (destroy, or the element is gone) and rests while the tab is hidden
  const loop = () => {
    clearTimeout(timer);
    if (!active) return;
    timer = setTimeout(async () => {
      if (!el.isConnected) { active = false; return; }
      if (!document.hidden) await refresh();
      loop();
    }, LIGHT_POLL_MS);
  };
  return {
    el, refresh,
    setActive(on) { if (on === active) return; active = on; if (on) { refresh(); loop(); } else clearTimeout(timer); },
    update(s) { offer.update(s); if (st) st.shelly = pushHall(hall, st.shelly, s.hall_light); if (st && s.lights && s.lights.connection !== st.connection) refresh(); },
  };
}

// ---- the setup sheet ("Spiel einrichten") -------------------------------------------------------------------------------
function setupSheet() {
  let unsub = null;
  openDialog({
    title: t('pre.setup.title'), className: 'dialog-wide pg-sheet', onClose: () => unsub && unsub(),
    body: (el, close) => {
      const teamBtn = side => {
        const img = h('img.pg-sheet-crest', {alt: '', hidden: true}), name = h('strong');
        const b = h('button.btn.pg-sheet-team', {onclick: () => teamPicker(side)}, img, h('span.pg-sheet-team-text', name, h('small.muted', t('mode.teamFromList'))));
        const color = h('button.btn.pg-sheet-color', {onclick: () => teamEditDialog(side)}, h('span.team-swatch'), h('span', t('tedit.edit')));
        const paint = s => {
          name.textContent = teamName(side);
          const logo = s[side].logo_url || null;
          if ((img.getAttribute('src') || null) !== logo) { if (logo) img.src = logo; else img.removeAttribute('src'); }
          img.hidden = !logo;
          color.querySelector('.team-swatch').style.background = s[side].color || '';
        };
        return {el: h('div.pg-sheet-row', b, color), paint};
      };
      const home = teamBtn('home'), guest = teamBtn('guest');
      const modeName = h('strong'), modeSub = h('small.muted');
      let presets = [];
      const paintMode = s => { const m = modeText(presets, s); modeName.textContent = m.name; modeSub.textContent = m.summary; };
      const sheetClash = clashBar();
      const paint = s => { home.paint(s); guest.paint(s); paintMode(s); sheetClash.update(s); };
      // "Spielmodus wählen" opens the mode list inside the sheet and changes the mode without a reset (POST /api/preset keep)
      const main = h('div.pg-sheet-main'), list = h('div.pg-sheet-modes', {hidden: true});
      const showList = on => { main.hidden = on; list.hidden = !on; };
      const pick = async p => {
        try { setState(await api('/api/preset', {key: p.key, keep: true}, {quiet: true})); showList(false); }
        catch (e) { toast(e.status === 409 ? t('pre.setup.modeLocked') : errText(e), 'bad'); }
      };
      const fillList = () => list.replaceChildren(
        h('div.pg-sheet-modes-head', h('h3', t('pre.setup.modeList')), h('button.btn', {onclick: () => showList(false)}, t('common.back'))),
        h('div.pg-sheet-mode-grid', presets.map(p => h('button.btn.pg-sheet-mode-btn', {'aria-pressed': String(state?.preset === p.key), onclick: () => pick(p)},
          h('strong', presetLabel(p)), h('small.muted', presetSummary(p))))));
      main.append(
        h('section.pg-sheet-sec', h('h3', t('mode.teams')), home.el, guest.el, sheetClash.el),
        h('section.pg-sheet-sec', h('h3', t('pre.setup.mode')), h('div.pg-sheet-mode', h('span', modeName, modeSub),
          h('button.btn', {onclick: () => { fillList(); showList(true); }}, t('pre.setup.modePick')),
          h('button.btn', {onclick: () => { close(); ui.navigate('#mode'); }}, t('pre.setup.more')))),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
      el.append(main, list);
      if (state) paint(state);
      unsub = onState(s => paint(s));
      loadPresets().then(({builtIn, custom}) => { presets = [...builtIn, ...custom]; if (state) paintMode(state); }).catch(() => {});
    },
  });
}

// ---- the page ------------------------------------------------------------------------------------------------------------
export function pregamePage() {
  const music = musicColumn(), light = lightColumn(), eis = eisplanCard(), phone = phoneRemoteCard();

  // centre: teams
  const teamBtn = side => {
    const crest = h('img.pg-crest', {alt: '', hidden: true}), name = h('span.pg-team-name');
    return {el: h('button.btn.pg-team.pg-team-' + side, {'aria-label': t('mode.teamPick', {team: teamName(side)}), onclick: () => teamPicker(side)}, crest, name),
      update(s) {
        const d = s[side];
        name.textContent = d.short || teamName(side);
        const logo = d.logo_url || null;
        if ((crest.getAttribute('src') || null) !== logo) { if (logo) crest.src = logo; else crest.removeAttribute('src'); }
        crest.hidden = !logo;
        this.el.setAttribute('aria-label', t('mode.teamPick', {team: teamName(side)}));
      }};
  };
  const home = teamBtn('home'), guest = teamBtn('guest');
  const score = h('output.pg-score', '0:0');
  const clash = clashBar();

  // centre: the clock card, the mode switch and the countdown section
  const face = clockFace('tk-clock'), sub = h('span.tk-sub');
  // after "Tafel leeren" the card is a key: a tap puts the time of day on the board again (#258, only while no game runs)
  const clock = markTestLocked(h('button.tk-clock-card.pg-clock.pg-clock-key', {type: 'button', disabled: true,
    onclick: () => { api('/api/board/time', {}).catch(() => {}); }}, face.el, sub));
  const seg = k => h('button.btn.seg.pg-seg', {onclick: () => post('/api/pregame', {mode: k})}, t('pre.mode.' + k));
  const segs = {clock: seg('clock'), countdown: seg('countdown')};
  const hint = h('p.pg-hint', {role: 'status'});
  const setTime = h('button.btn.pg-cd-set', {onclick: () => { if (state?.pregame?.active) countdownDialog(countdownView(state).seconds, MAX_COUNTDOWN_S); }},
    icon('stopwatch', 24), h('span', t('pre.setTime')));
  const go = markTestLocked(h('button.btn.btn-blue.pg-cd-go', {onclick: () => post(state?.pregame?.countdown?.state === 'running' ? '/api/pregame/pause' : '/api/pregame/start')}));
  const reset = h('button.btn.pg-cd-reset', {onclick: () => post('/api/pregame/reset')}, icon('repeat', 22), h('span', t('pre.reset')));
  const cdHint = h('span.pg-cd-hint');
  const cdName = h('span.pg-cd-name');
  const cd = h('div.pg-cd', h('h3', cdName, cdHint), h('div.pg-cd-row', setTime, go, reset));
  const clockCard = h('div.pg-clock-card', clock, h('div.seg-row.pg-modes', segs.clock, segs.countdown), hint, cd);

  // centre: horn and Einlauf
  const eIcon = h('span.pg-ent-icon'), eLabel = h('span');
  let eIc = null;
  let starting = false, toldHall = false;   // a double tap never sends a second start; the "relay not reachable" hint comes once per session
  const entrance = h('button.btn.btn-large.pg-entrance', {onclick: async () => {
    if (state?.pregame?.entrance) { post('/api/pregame/entrance/stop'); return; }
    if (starting) return;
    starting = true;
    try {
      const r = await api('/api/pregame/entrance', {}, {quiet: true});
      setState(r);
      const res = r.entrance_result || {};
      // one toast (a second one would replace the first): song problem (MUSIK STOPP, not found) before lights, before the hall hint
      // (a Shelly that is not set up is skipped silently; only a configured one that does not answer is worth a word)
      const msgs = [];
      if (res.song && !res.song.ok) msgs.push(res.song.message || t('pre.entrance.songFailed'));
      if (res.lights && !res.lights.ok && res.lights.message) msgs.push(res.lights.message);
      if (!msgs.length && res.hall && !res.hall.ok && res.hall.message && !toldHall) { toldHall = true; msgs.push(res.hall.message); }
      if (msgs.length) toast(msgs.join(' '), 'bad');
    } catch (e) { toast(e.status === 409 ? t('pre.entrance.notPregame') : errText(e), 'bad'); }
    starting = false;
    light.refresh();
  }}, eIcon, eLabel);
  const actions = h('div.pg-actions', entrance);

  // centre: setup row and "Spiel beginnen"
  const ho = hoCard();
  const offer = offerCard({openSheet: hoSheet});     // the offer to hockey-online (issue #196): hidden until there is something to say
  const setup = h('div.pg-setup.pg-setup-ho', h('strong', t('pre.setup.title')),
    h('button.btn.pg-ho', {onclick: setupSheet}, icon('edit', 24), h('span', t('pre.setup.connect'))), ho.el);
  let beginning = false;     // a double tap on a phone must not start a second check or a second begin
  async function beginGame() {
    if (beginning) return;
    beginning = true;
    try {
      const asks = gameUsesLight();       // the check is shown only for a mode that uses the light; otherwise the automation stays as it is
      const choice = await checkBeforeStart('game');
      if (choice === null || !state?.pregame?.active) return;      // dismissed, or the game began meanwhile (another device): nothing to switch
      await hoBegin(post);
      if (asks && !state?.pregame?.active) await applyChoice(choice);      // only once the game really began ("Trotzdem beginnen?" cancelled: nothing changes)
    } finally { beginning = false; }
  }
  const begin = h('button.btn.btn-large.pg-begin', {onclick: beginGame}, t('pre.begin'));      // only opens the game, the clock does not start: not locked in the Testmodus (#223)
  const beginBox = h('div.pg-begin-box', begin, h('p.pg-begin-hint', t('pre.begin.hint')));

  // the middle (teams to Eisplan) scrolls when the screen is short; the setup row and "Spiel beginnen" keep their place below it
  const mid = h('div.pg-mid', h('div.pg-teams', home.el, score, guest.el), clash.el, clockCard, actions, eis.el);
  const hoDlg = offerDialog({openSheet: hoSheet, limit: () => setup});   // #322: over the top of the middle, never over the setup row or "Spiel beginnen"
  const centre = h('section.pg-centre', mid, setup, beginBox, hoDlg.el);
  music.el.prepend(offer.el, phone.el);      // the offer, then the hobby league's phone remote (#564), above the music
  // the music column scrolls on small screens; the centre column has no room (clock, setup row, Spiel beginnen)
  const el = h('div.page.page-pregame', {hidden: true}, music.el, centre, light.el);
  music.reload();
  // #564: on a short screen the middle holds only what fits without scrolling: the Einlauf goes to the top of the light column,
  // the Eisplan card under the music (both side columns scroll there)
  const short = window.matchMedia(SHORT);
  const place = () => {
    if (short.matches) { light.el.querySelector('h2').after(actions); music.el.append(eis.el); }
    else mid.append(actions, eis.el);
  };
  short.addEventListener('change', place);
  place();

  let wasOn = false;
  return {
    el,
    destroy() { short.removeEventListener('change', place); light.setActive(false); phone.destroy(); hoDlg.destroy(); },
    update(s) {
      const pg = s.pregame;
      const on = !!pg?.active && !el.hidden;
      light.setActive(on);
      phone.setActive(on && s.preset === 'HOBBY_2X30');
      if (on && !wasOn) offerCheck('pregame');       // the pregame page opened: match the game and offer it
      wasOn = on;
      if (!pg?.active) { clock.disabled = true; clock.classList.remove('tap'); return; }   // the hidden card is no key (#258)
      music.update(s); light.update(s); eis.update();
      home.update(s); guest.update(s); clash.update(s); ho.update(s); offer.update(s); hoDlg.update(s); paintBegin(begin, s);
      score.textContent = `${s.home.score}:${s.guest.score}`;
      const v = countdownView(s), line = t(v.hint.key, v.hint.vars), clockMode = v.mode !== 'countdown';
      for (const [k, b] of Object.entries(segs)) { b.classList.toggle('selected', v.mode === k); b.setAttribute('aria-pressed', String(v.mode === k)); }
      cd.hidden = clockMode;
      go.textContent = t(v.go);
      go.disabled = !v.canGo;
      reset.disabled = !v.canReset;
      hint.textContent = clockMode ? line : '';
      hint.hidden = !clockMode;
      cdName.textContent = t(v.name || 'pre.countdown');
      cdHint.textContent = line;
      // the face shows what the board shows (the time of day, the warm-up countdown or the start), only the countdown to the planned
      // start is the panel's alone (#420)
      const ic = s.idle_clock || {}, cdOn = v.face !== null;
      let text = s.clock.display, sub2 = '';
      if (cdOn) { text = v.face; sub2 = t(v.name); }
      else if (ic.active) { text = ic.time; sub2 = t('pre.timeOfDay'); }
      else sub2 = t('pre.ready');
      const tap = !!ic.active && !!ic.dark && !cdOn;      // the board is blank while the time of day would show
      clock.disabled = !tap;
      clock.classList.toggle('tap', tap);
      face.set(text);
      sub.textContent = tap ? t('pre.tapTime') : sub2;
      face.el.classList.toggle('alt', cdOn);
      const ent = !!pg.entrance;
      entrance.classList.toggle('running', ent);
      entrance.setAttribute('aria-pressed', String(ent));
      eLabel.textContent = ent ? t('pre.entrance.stop') : t('pre.entrance.start');
      const want = ent ? 'stop' : 'music';
      if (want !== eIc) { eIcon.replaceChildren(icon(want, 34)); eIc = want; }
    },
  };
}
