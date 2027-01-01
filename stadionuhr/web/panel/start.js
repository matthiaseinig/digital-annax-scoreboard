// Start (after boot, after "Neues Spiel"): resume an autosaved game or pick a game mode (DESIGN-PANEL 3.1).
// Also the "Eigener Modus" editor.
import {api, confirmDialog, h, hasKey, isAdmin, lang, openDialog, setState, state, stepper, storedAtStake, switchRow, t, teamName, toast, ui} from './core.js';
import {icon} from './icons.js';
import {modeHash} from './disco.js';
import {soundCall} from './sound.js';
import {checkBeforeStart} from './lightcheck.js';
import {confirmEndTest, testKind} from './testgame.js';
import {markTestLocked} from './testmode.js';
import {shutdownButton} from './shutdown.js';
import {ownTimeDialog, QUICK_MINUTES} from './trainingmode.js';
import {eisplanColumn} from './start-eisplan.js';
import {adopt} from './eisplan.js';
import {columnTap} from './eisplan-math.js';
import {clearPregamePicked, markPregamePicked, pregameOpen} from './pregame-open.js';
import {offerCheck} from './ho-offer.js';
import {abortButton, removalWarning} from './abort-game.js';
import {endMode} from './disco.js';

const YOUTH = ['DEB_U20', 'DEB_U17', 'DEB_U15', 'DEB_U13', 'DEB_U11_D', 'DEB_U11_A', 'U11_TURNIER_GRUPPE', 'U11_TURNIER_PLATZ', 'DEB_U9_A', 'DEB_U9_B', 'DEB_U7',
  'CUP_1X20_STOP', 'CUP_1X20_RUN', 'CUP_U20_1X20_STOP', 'CUP_U20_1X20_RUN'];
const ONE_PERIOD = new Set(['CUP_1X20_STOP', 'CUP_1X20_RUN', 'CUP_U20_1X20_STOP', 'CUP_U20_1X20_RUN']);   // tournament modes: in the chooser, not in the tile's summary
const FRIENDLY = ['FRIENDLY', 'FRIENDLY_SHORT'];
const GROUPED = new Set(['DEB_SENIOR', 'BEV_BAYERNLIGA', 'TRAINING', 'HOBBY_2X30', ...YOUTH]);   // the friendlies are variants of BEV Standard (#193)

export function presetLabel(p) {
  if (!p) return '';
  if (p.custom) return p.label;
  const k = 'preset.' + p.key;
  return hasKey(k) ? t(k) : p.label;
}
export function presetSummary(p) {
  const parts = [t('mode.summary', {periods: p.periods, minutes: p.period_minutes})];
  if (p.running_time) parts.push(t('mode.running'));
  if (p.shift_horn) parts.push(t('mode.shiftHorn'));
  return parts.join(' · ');
}

/** {name, summary} of the mode on the board. A mode that is not in ``presets`` (yet) gets a text of the panel, never the bare key. */
export function modeText(presets, s) {
  const p = presets.find(x => x.key === s.preset);
  return {name: presetLabel(p || {key: s.preset, label: s.preset}), summary: p ? presetSummary(p) : ''};
}

const num = v => String(Math.round(v * 10) / 10).replace('.', lang === 'de' ? ',' : '.');

/** What a mode contains, line by line, from the preset data (never typed by hand, so it stays correct). */
export function presetLines(p, {minutes} = {}) {
  const m = minutes ?? num(p.period_minutes);
  const lines = [t(p.periods === 1 ? 'mode.desc.single' : p.periods === 2 ? 'mode.desc.halves' : 'mode.desc.periods', {periods: p.periods, minutes: m})];
  if (p.periods > 1 && p.intermission_minutes > 0) lines.push(t('mode.desc.intermission', {minutes: num(p.intermission_minutes)}));
  lines.push(t(p.running_time ? 'mode.desc.run' : 'mode.desc.stop'));
  lines.push(p.timeouts_per_team > 0 ? t('mode.desc.timeouts', {n: p.timeouts_per_team, sec: p.timeout_seconds}) : t('mode.desc.noTimeouts'));
  if (p.shift_horn) lines.push(t('mode.desc.shift', {sec: p.shift_interval_s}));
  if (p.count_down) lines.push(t('mode.desc.down'));
  if (p.overtime_minutes > 0) lines.push(t('mode.desc.overtime', {minutes: num(p.overtime_minutes)}));
  return lines;
}
const lineList = lines => h('ul.tile-desc', lines.map(l => h('li', l)));

/** Short name inside a group line: "U11 Freundschaftsspiel" reads "U11", "U9 (32 min)" reads "U9". */
const shortName = p => presetLabel(p).replace(/ Freundschaftsspiel$/, '').replace(/ \(.*\)$/, '');

/** Presets with identical rules are one line each ("U20 bis U13: wie Senioren (3×20, Stoppzeit)"). Several periods
 * group by exact length, a single period groups by its type (so 24 to 32 min reads as a range). */
function groupedLines(presets, {senior, short = false} = {}) {
  const sig = p => [p.periods, p.periods > 1 ? p.period_minutes : '', p.running_time, p.shift_horn].join('|');
  const groups = [];
  for (const p of presets) {
    const g = groups.find(x => x.sig === sig(p));
    if (g) g.items.push(p); else groups.push({sig: sig(p), items: [p]});
  }
  return groups.map(g => {
    const a = g.items[0], b = g.items[g.items.length - 1];
    const mins = g.items.map(p => p.period_minutes);
    const lo = Math.min(...mins), hi = Math.max(...mins);
    const len = lo === hi ? t('start.rule.len', {periods: a.periods, minutes: num(lo)})
      : t('start.rule.lenRange', {periods: a.periods, a: num(lo), b: num(hi)});
    const rest = [len, t(a.running_time ? 'start.rule.run' : 'start.rule.stop')];
    if (a.shift_horn) rest.push(t('start.rule.horn'));
    const sameAsSenior = senior && a.periods === senior.periods && a.period_minutes === senior.period_minutes &&
      a.running_time === senior.running_time && a.shift_horn === senior.shift_horn;
    const text = sameAsSenior ? t('start.rule.likeSenior', {rest: rest.join(', ')}) : rest.join(', ');
    const nm = p => (short ? shortName(p) : presetLabel(p));
    const name = g.items.length > 1 ? t('start.groupRange', {a: nm(a), b: nm(b)}) : nm(a);
    return h('li', h('strong', name + ': '), text);
  });
}

/** An untouched fresh game: nothing to lose by a new mode. The server's own check (``s.pristine``, state.py
 * is_pristine) decides; a started warm-up countdown (pregame) also counts as touched. Older servers: the panel's check. */
export function isPristine(s) {
  const cd = s?.pregame?.active ? s.pregame.countdown?.state : null;
  if (s && typeof s.pristine === 'boolean') return s.pristine && (!cd || cd === 'ready');
  return s && s.period === 1 && s.phase === 'game' && s.home.score === 0 && s.guest.score === 0 &&
    !s.clock.running && s.clock.elapsed === 0 && (!cd || cd === 'ready') &&
    ![...s.home.penalties, ...s.guest.penalties].some(p => p.remaining > 0);
}

/** The game on the board was ended by "Spiel beenden" (#331): over, the Start page shows no running game and a new mode
 * starts without the reset question (the journal and the history keep the ended game). */
export const gameEnded = s => !!s && s.phase === 'final' && s.final_reason === 'end_game';

export async function loadPresets() {
  const builtIn = await api('/api/presets').catch(() => []);
  let custom = [];
  try {
    const c = await api('/api/presets/custom', undefined, {quiet: true, allow: [404]});
    custom = (Array.isArray(c) ? c : Object.values(c || {})).map(p => ({...p, custom: true}));
  } catch { /* server without custom presets */ }
  return {builtIn, custom};
}

/** The question before something new takes the board: null for "no", else what the request sends: ``confirm`` names the game the question was
 * about (#442), so a game that another device began meanwhile is asked about by itself (core.js). */
async function askReset(text) {
  const confirm = state?.game_token;
  if (testKind(state)) return await confirmEndTest() ? {confirm} : null;
  if (!state || isPristine(state) || gameEnded(state)) return {};
  return await confirmDialog(text, {danger: true, ok: t('start.resetOk')}) ? {confirm} : null;
}

/** Apply a preset (built-in or saved custom). Asks first if a game is running. */
export async function applyPreset(p, referenceMs) {
  const yes = await askReset(t('start.resetConfirm', {mode: presetLabel(p)}));
  if (!yes) return false;
  try {
    let s = await api('/api/preset', {key: p.key, ...yes});
    if (p.horns) s = await api('/api/horns', p.horns);
    markPregamePicked(s);
    setState(s);
    ui.navigate('#game');
    offerCheck(referenceMs ? 'eisplan' : 'mode', referenceMs);     // a game mode: offer it to hockey-online (#196)
    return true;
  } catch { return false; }
}

/** A game of today tapped in the Eisplan column (#437): on a board that can take it over, the entry is taken over the way "Übernehmen" of the Eisplan
 * tab does it (teams, mode, planned start; the question of the tab first where a test game, a stored game or another entry's warm-up is at stake).
 * False: the tap is today's, the mode only (``applyPreset``, with its own question while a game is on the board). */
async function takeOver(entry, todayIso) {
  if (!columnTap(entry, state, isPristine(state), todayIso)) return false;
  const stored = await storedAtStake();
  const how = columnTap(entry, state, isPristine(state), todayIso, !!stored);
  if (!how) return false;
  // refused (the panel's state was old, a game is on the board by now): the message shows and the tap ends here, the operator looks again
  if (await adopt(entry, () => ui.navigate('#game'), todayIso, {ask: how.ask, stored})) markPregamePicked(state);
  return true;
}

/** Start Eisdisco, Freier Lauf, Eiskunstlauf or Training (kind "disco" | "free" | "figure" | "training"; the board shows the time of day until the operator leaves):
 * resets a running game after asking. A running mode of the same kind is just opened again; the other kind is switched
 * to (the fresh game stays, the music of the old page stops). */
export async function enterMode(kind) {
  const page = modeHash(kind);
  const now = state?.disco;
  if (now?.active && (now.kind || 'disco') === kind) { ui.navigate(page); return; }
  const yes = now?.active ? {} : await askReset(t(kind + '.resetConfirm'));
  if (!yes) return;
  try {
    if (kind === 'disco' && await checkBeforeStart('disco') === null) return;     // the light check (#243): dismissed = do not start, the old music keeps playing
    if (now?.active) await soundCall('/api/sound/stop', {layer: 'music'}).catch(() => {});
    setState(await api('/api/disco', {active: true, kind, ...yes}));
    ui.navigate(page);
  } catch { /* toast shown */ }
}
const enterDisco = () => enterMode('disco');
const enterFree = () => enterMode('free');
const enterFigure = () => enterMode('figure');
const enterTraining = () => enterMode('training');

/** Grid shape for n tiles: as square as possible, wide rather than tall (rows scale the dialog height). */
const shape = n => { const cols = n <= 3 ? n : n === 4 ? 2 : n <= 9 ? 3 : 4; return {cols, rows: Math.ceil(n / cols)}; };

function chooser(title, presets, labelOf = presetLabel, dflt = null) {
  const {cols, rows} = shape(presets.length);
  openDialog({
    title,
    className: `dialog-wide dialog-fill dialog-rows-${Math.min(rows, 3)}`,
    body: (el, close) => {
      const marks = [];    // dflt: {isDefault(p), set(p)}; one key per variant (admin only) makes it the default of the tile
      const tileOf = p => h('button.tile', {
        onclick: async () => { if (await applyPreset(p)) close(); },
      }, h('span.tile-head', h('span.tile-title', labelOf(p))), h('span.tile-text', lineList(presetLines(p))));
      const cellOf = p => {
        const key = h('button.btn.tile-chip.tile-default', {onclick: async () => { if (await dflt.set(p)) marks.forEach(m => m()); }});
        const mark = () => { const on = dflt.isDefault(p); key.classList.toggle('is-default', on); key.setAttribute('aria-pressed', String(on)); key.textContent = t(on ? 'start.isDefault' : 'start.makeDefault'); };
        marks.push(mark); mark();
        return h('div.tile-cell.has-chip', tileOf(p), key);
      };
      const grid = h('div.tile-grid.tile-grid-dialog', presets.map(p => dflt ? cellOf(p) : tileOf(p)));
      grid.style.setProperty('--cols', cols);
      grid.style.setProperty('--rows', rows);
      el.append(grid);
    },
  });
}

const SHORT_NAME_OVER = 14;     // longer team names show their short name
const TZ = 'Europe/Berlin';

function sideName(g, side) {
  const name = g[`${side}_name`], short = g[`${side}_short`];
  if (!name) return t(side === 'home' ? 'team.home' : 'team.guest');
  return name.length > SHORT_NAME_OVER && short ? short : name;
}

// "heute 18:40", "gestern 21:05" or "24.11. 21:05", then "vor 2 Std."
function savedWhen(epoch, now = Date.now()) {
  const d = new Date(epoch * 1000);
  if (isNaN(d)) return '';
  const loc = lang === 'de' ? 'de-DE' : 'en-GB';
  const day = x => new Intl.DateTimeFormat('en-CA', {timeZone: TZ}).format(x);
  const time = d.toLocaleTimeString(loc, {hour: '2-digit', minute: '2-digit', timeZone: TZ});
  const dayMs = 86400000;
  let when;
  if (day(d) === day(new Date(now))) when = t('start.savedToday', {time});
  else if (day(d) === day(new Date(now - dayMs))) when = t('start.savedYesterday', {time});
  else when = t('start.savedDate', {date: d.toLocaleDateString(loc, {day: '2-digit', month: '2-digit', timeZone: TZ}), time});
  const mins = Math.floor((now - d.getTime()) / 60000);
  const ago = mins < 1 ? t('start.agoNow') : mins < 60 ? t('start.agoMin', {n: mins}) : t('start.agoHour', {n: Math.floor(mins / 60)});
  return `${when} · ${ago}`;
}

function savedLines(g) {
  const score = `${sideName(g, 'home')} ${g.home}:${g.guest} ${sideName(g, 'guest')}`;
  const game = [t('start.savedPeriod', {n: g.period}), g.clock, g.preset_label].filter(Boolean).join(' · ');
  const when = typeof g.saved_at === 'number' ? savedWhen(g.saved_at) : '';
  return {score, game, when};
}

export default {
  mount(view) {
    const resume = h('div.resume-slot');
    const grid = h('div.tile-grid.tile-grid-start');
    let eis = null, gone = false;
    // the tile rows are sized so that the last whole row is followed by a clearly cut-off one (about 40 percent): the page visibly scrolls on
    const scroller = () => view.querySelector('.page-start');
    const fit = () => {
      const sc = scroller();
      if (!sc || gone || !grid.children.length) return;
      grid.style.removeProperty('--tile-row');
      grid.style.maxHeight = 'none';   // measured at its full height: the rows are as tall as the tallest tile, not squeezed to the box
      const gap = parseFloat(getComputedStyle(grid).rowGap) || 0, natural = grid.children[0].getBoundingClientRect().height;
      grid.style.removeProperty('max-height');
      // #241: next to the Eisplan the grid scrolls in its own box (the body's height); on a phone the page scrolls and the room is what is left of it
      const split = getComputedStyle(grid).overflowY !== 'visible';
      const top = grid.getBoundingClientRect().top - sc.getBoundingClientRect().top + sc.scrollTop - sc.clientTop, room = split ? grid.parentElement.clientHeight : sc.clientHeight - top;
      let rowH = 0;
      for (let n = Math.floor((room + gap) / (natural + gap)); n >= 1 && !rowH; n--) { const r = (room - n * gap) / (n + 0.4); if (r >= natural) rowH = r; }
      grid.style.setProperty('--tile-row', Math.floor(rowH || natural) + 'px');   // not even one row fits: a whole tile (the grid or the page scrolls)
    };
    const watch = new ResizeObserver(fit);
    view.append(h('div.page.page-start',
      h('header.page-head', shutdownButton()),   // no headline (the Home tab names the page), no now-playing card (the top bar has Play/Pause, the Musik page the details), no Back and no light switch (#202: the mode tiles and the Eisplan only; the Spiel tab leads back to the game)
      resume, h('div.start-body', grid)));

    // the red bar (#202): while a game is on the board or a music mode runs, a card names it and its one key only opens that page (the board is
    // not touched, nothing is reloaded from the autosave). The saved-game card (Fortsetzen / Verwerfen) is for a saved game that is NOT on the board.
    let barTarget = '#game', saved = null, savedCard = null, latest = state, covers = false;    // covers: a game that is on (or a mode) is on the board
    let epoch = state?.journal?.epoch;    // of the board at the last state: a reset or an abort opens the next one
    const barTitle = h('strong'), barLine = h('span.resume-score'), barSub = h('span.muted'), barKey = h('span');
    const barAbort = abortButton('.g-abort-bar');   // "Spiel abbrechen" (#207): only while a game runs, never for a music mode or the pregame
    const barEnd = h('button.btn.btn-large.btn-danger.btn-end.resume-end', {type: 'button', hidden: true, onclick: () => endMode()}, icon('stop', 22), h('span', t('common.end')));   // #299: ends the running mode the way its page does
    // #564: "Verwerfen" of the prepared game, only while it is untouched (the server checks again: 409)
    const barDiscard = h('button.btn.btn-large.resume-discard-pre', {type: 'button', hidden: true, onclick: async () => {
      if (!(await confirmDialog(t('start.discardPregameConfirm'), {danger: true, ok: t('start.discardOk')}))) return;
      let s = null;
      try { s = await api('/api/pregame/discard', {}); } catch { return; }    // toast shown, the bar stays
      clearPregamePicked();
      setState(s);
      await loadSaved();
    }}, t('start.discardBtn'));
    const bar = h('div.resume-card.resume-running', {hidden: true},
      h('div.resume-info', barTitle, barLine, barSub),
      h('div.resume-actions', barAbort.el, barEnd, barDiscard, h('button.btn.btn-large.btn-primary', {onclick: () => ui.navigate(barTarget)}, icon('play'), barKey)));
    resume.append(bar);
    const sync = () => {
      const s = latest;
      const kind = s?.disco?.active ? s.disco.kind || 'disco' : null;
      const prep = !!s?.pregame?.active;      // the pregame of a picked mode (or a started warm-up countdown): the same bar, named for what it is
      const picked = !!s && pregameOpen(s);   // asked on every state, so the flag of a tab ends with its pregame (#394: never behind a short circuit)
      const real = !!s && !kind && !gameEnded(s) && !isPristine(s);       // #331: an ended game is no game
      const game = real || (!!s && !kind && !gameEnded(s) && picked);
      const left = covers && !kind && !real;
      covers = !!kind || real;
      const cleared = s?.journal?.epoch !== epoch;  // the board was cleared since: maybe of a game this panel never saw (#536)
      epoch = s?.journal?.epoch;
      bar.hidden = !kind && !game;
      if (left || (cleared && !covers)) loadSaved().catch(() => {});       // what was on the board is gone: the game it interrupted or replaced is offered (#442)
      if (kind) {
        barTarget = modeHash(kind);
        barTitle.textContent = t(kind + '.title');
        barLine.textContent = t('start.modeRunning');
        barSub.textContent = '';
        barKey.textContent = t('start.openMode');
      } else if (game) {
        barTarget = '#game';
        const score = `${teamName('home')} ${s.home.score}:${s.guest.score} ${teamName('guest')}`;
        barTitle.textContent = t(prep ? 'start.pregame' : s.final_reason === 'aborted' ? 'abort.final' : 'start.gameRunning');
        barLine.textContent = !prep || s.home.score || s.guest.score ? score : '';
        barSub.textContent = prep ? '' : [t('start.savedPeriod', {n: s.period}), s.clock?.display].filter(Boolean).join(' · ');
        barKey.textContent = t('start.openGame');
      }
      barAbort.update(kind ? null : s);
      barEnd.hidden = !kind;
      barDiscard.hidden = !!kind || !prep || s.pristine === false;
      // a stored game that is not on the board is offered whenever only the pregame shows (#394: after a restart of the clock the board
      // shows a fresh pregame, whatever flag this tab holds); only a game that is on (or a mode) covers it, its bar leads there
      if (savedCard) savedCard.hidden = covers || !!saved?.on_board;
    };
    sync();

    // the saved-game card: shown only while no game is on the board ("Spiel abbrechen" removes a live game), so the question
    // always says "not live". "Verwerfen" sends what it showed (#233): the save's id and live: false. 409 "changed" (a game went
    // live or the save changed since, another device): the message, then the card is loaded again.
    const DISCARD_REASONS = ['live', 'gone', 'saved', 'unsaved'];   // 409 "changed" of DELETE /api/game/saved
    const discard = async () => {
      if (!(await confirmDialog(t('start.discardConfirm'), {danger: true, ok: t('start.discardOk')}))) return;
      let done = null;
      try {
        done = await api('/api/game/saved', {id: saved?.id ?? null, live: false}, {method: 'DELETE', allow: [404, 409]});
      } catch (e) {
        if (e.status === 409) {
          const why = e.detail?.reason;         // the panel's own text in its language; the German message is for API clients
          toast(t(DISCARD_REASONS.includes(why) ? 'start.discardChanged.' + why : 'start.discardChanged'), 'bad');
          await loadSaved();
          return;
        }
        if (e.status !== 404) return;      // a failure (network, role) keeps the card; 404 = already discarded
      }
      // a step of the clear that failed is named, as after "Spiel abbrechen"
      const warn = removalWarning(done);
      if (warn) toast(warn, 'bad');
      await loadSaved();                   // the game that this one had replaced, if any (#442)
    };
    // "Fortsetzen" names the game of the card: another one by now (another device), or a game on the board: the message, then the card again
    const resumeSaved = async () => {
      try {
        const s = await api('/api/game/restore', {id: saved?.id ?? null}, {ask: false, allow: [404, 409]});
        if (s && s.clock) setState(s);
        ui.navigate('#game');
      } catch (e) {
        if (![404, 409].includes(e.status)) return;      // toast shown
        toast(t(e.detail?.code === 'game_begun' ? 'start.discardChanged.live' : 'start.resumeChanged'), 'bad');
        await loadSaved();
      }
    };
    let loads = 0;
    const loadSaved = async () => {
      const mine = ++loads;
      const g = await api('/api/game/saved', undefined, {quiet: true, allow: [404]}).catch(() => null);
      if (gone || mine !== loads) return;
      savedCard?.remove(); savedCard = null; saved = g;
      if (!g) return;
      const l = savedLines(g);
      const card = savedCard = h('div.resume-card',
        h('div.resume-info', h('strong', t(g.replaced ? 'start.resumeReplaced' : 'start.resume')), h('span.resume-score', l.score),
          h('span.muted', l.game), l.when ? h('span.muted', l.when) : null),
        h('div.resume-actions',
          h('button.btn.btn-large.resume-discard', {onclick: discard}, h('span', t('start.discardBtn'))),
          h('button.btn.btn-large.btn-primary', {onclick: resumeSaved}, icon('play'), h('span', t('start.resumeBtn')))));
      resume.append(card);
      sync();
    };

    (async () => {
      try { await loadSaved(); } catch { /* no autosave support */ }
      const {builtIn, custom} = await loadPresets();
      const by = Object.fromEntries(builtIn.map(p => [p.key, p]));
      let bevTile = null, youthTile = null, hobbyTile = null, trainingCell = null;
      // every tile: title, optional kicker line (who it is for), then the rules; the icon only marks "Eigener Modus"
      // Eisdisco: time of day on the board, music page; a running Eisdisco is just opened again
      const discoTile = () => markTestLocked(h('button.tile.tile-disco', {onclick: enterDisco},
        h('span.disco-fx.disco-flow', {'aria-hidden': 'true'}), h('span.disco-fx.disco-dots', {'aria-hidden': 'true'}), h('span.disco-fx.disco-glint', {'aria-hidden': 'true'}),
        h('span.tile-head', h('span.tile-title', t('disco.title')), h('span.tile-icon', icon('music', 40))),
        h('span.tile-kicker', t('disco.kicker')),
        h('span.tile-text', lineList([t('disco.line.time'), t('disco.line.music'), t('disco.line.horn')]))));
      // Freier Lauf: public skating, the same mechanism without the show: calm static colour, no glitter
      const freeTile = () => markTestLocked(h('button.tile.tile-free', {onclick: enterFree},
        h('span.tile-head', h('span.tile-title', t('free.title')), h('span.tile-icon', icon('clock', 40))),
        h('span.tile-kicker', t('free.kicker')),
        h('span.tile-text', lineList([t('free.line.time'), t('free.line.music'), t('free.line.horn')]))));
      // Eiskunstlauf (also Eislaufschule): no game clock, only music, the board shows the time of day; own playlist
      const figureTile = () => markTestLocked(h('button.tile.tile-figure', {onclick: enterFigure},
        h('span.tile-head', h('span.tile-title', t('figure.title')), h('span.tile-icon', icon('music', 40))),
        h('span.tile-kicker', t('figure.kicker')),
        h('span.tile-text', lineList([t('figure.line.time'), t('figure.line.music'), t('figure.line.horn')]))));
      // Training (issue #29): music only, the board shows the time of day; a paired trainer phone runs the music and the hall light
      const trainingTile = () => markTestLocked(h('button.tile.tile-training', {onclick: enterTraining},
        h('span.tile-head', h('span.tile-title', t('training.title')), h('span.tile-icon', icon('music', 40))),
        h('span.tile-kicker', t('training.kicker')),
        h('span.tile-text', lineList([t('training.line.time'), t('training.line.music'), t('training.line.trainer')]))));
      const tile = (cls, title, sub, onclick, ic, kicker) => h('button.tile' + cls, {onclick},
        h('span.tile-head', h('span.tile-title', title), ic ? h('span.tile-icon', icon(ic, 40)) : null),
        kicker ? h('span.tile-kicker', kicker) : null,
        h('span.tile-text', typeof sub === 'string' ? h('span.tile-sub', sub) : sub));
      const seniorMain = by.DEB_SENIOR || by.BEV_BAYERNLIGA;
      // the Celtics tile starts config default_preset when it is one of the tile's variants, else DEB Senioren (15 min intermission, #253)
      let defaultKey = null;
      try { defaultKey = (await api('/api/config', undefined, {quiet: true}))?.default_preset || null; } catch { /* no config for this role */ }
      const buildBev = () => {
        const variants = [...new Set([seniorMain, by.BEV_BAYERNLIGA, ...builtIn.filter(p => !GROUPED.has(p.key))].filter(Boolean))];
        const start = variants.find(p => p.key === defaultKey) || seniorMain;
        const main = tile('.tile-main', t('start.tileBev'), lineList(presetLines(start)), () => applyPreset(start), null, t('start.kickerSenior'));
        const variantLabel = p => p.key === 'DEB_SENIOR' ? t('start.variantDeb', {minutes: num(p.intermission_minutes)}) : p.key === 'BEV_BAYERNLIGA' ? t('start.variantBev', {minutes: num(p.intermission_minutes)})
          : FRIENDLY.includes(p.key) ? t('start.variantFriendly', {mode: presetLabel(p), periods: p.periods, minutes: num(p.period_minutes)}) : presetLabel(p);
        // setting the default is an admin call (POST /api/config), so the keys show only while the admin area is unlocked
        const dflt = isAdmin() ? {isDefault: p => p.key === (variants.find(v => v.key === defaultKey) || seniorMain).key, set: async p => {
          try { await api('/api/config', {default_preset: p.key}); } catch { return false; }    // toast shown
          defaultKey = p.key;
          const next = buildBev(); bevTile.replaceWith(next); bevTile = next; fit();
          return true;
        }} : null;
        return variants.length > 1
          ? h('div.tile-cell.has-chip', main, h('button.btn.tile-chip', {onclick: () => chooser(t('start.variantsTitle'), variants, variantLabel, dflt)}, t('start.tileVariants')))
          : main;
      };
      if (seniorMain) bevTile = buildBev();
      const youth = YOUTH.map(k => by[k]).filter(Boolean);
      if (youth.length) youthTile = (tile('', t('start.tileYouth'), h('ul.tile-desc', groupedLines(youth.filter(p => !ONE_PERIOD.has(p.key)), {senior: by.DEB_SENIOR, short: true})), () => chooser(t('start.tileYouth'), youth), null, t('start.tileYouthSub')));
      if (by.HOBBY_2X30) hobbyTile = tile('', presetLabel(by.HOBBY_2X30), lineList(presetLines(by.HOBBY_2X30)), () => applyPreset(by.HOBBY_2X30));
      if (by.TRAINING) {
        // #110: "1 Spielabschnitt" and the typical durations to pick, #163: any other time; the duration also changes later on the Spiel page
        const tp = by.TRAINING;
        // the mode first, then what differs from its defaults; a value that was not taken is named, the training has started anyway
        const startTraining = async (minutes, interval = tp.shift_interval_s) => {
          if (!(await applyPreset(tp))) return false;
          const missed = [];
          const set = async (path, body, text) => { try { setState(await api(path, body, {quiet: true})); } catch { missed.push(text); } };
          if (minutes !== Math.round(tp.period_minutes)) await set('/api/settings', {period_minutes: minutes}, t('train.notApplied', {minutes}));
          if (interval !== tp.shift_interval_s) await set('/api/horns', {shift_interval_s: interval}, t('train.notAppliedHorn', {sec: interval}));
          if (missed.length) toast(missed.join(' '), 'bad');
          return true;
        };
        const own = h('button.btn.training-own', {'aria-label': t('train.own'), title: t('train.own'),
          onclick: () => ownTimeDialog({minutes: Math.round(tp.period_minutes), interval: tp.shift_interval_s, onStart: startTraining})}, icon('stopwatch', 30));
        const lines = presetLines(tp).map((l, i) => (i === 0 ? t('train.periodLine') : l));
        trainingCell = (h('div.tile-cell.training-cell',
          tile('', t('start.tileTraining'), lines.join(' · '), () => startTraining(Math.round(tp.period_minutes))),   // one wrapped line of facts: the card also holds the minute keys, and all tiles are as tall as the tallest (#202)
          h('div.training-minutes', {role: 'group', 'aria-label': t('train.quickMinutes')},
            ...QUICK_MINUTES.map(m => h('button.btn.training-min', {onclick: () => startTraining(m)}, t('train.pickMinutes', {minutes: m}))), own)));
      }
      // issue #193, two columns read row by row: BEV Standard | Nachwuchs, Freier Lauf | Eisdisco, Eiskunstlauf | Hobby, Training | Training
      // mit Wechselhupe, then the saved own modes and "Eigener Modus" last
      if (gone) return;
      const tiles = [bevTile, youthTile, freeTile(), discoTile(), figureTile(), hobbyTile, trainingTile(), trainingCell,
        ...custom.map(p => tile('.tile-custom', p.label, lineList(presetLines(p)), () => applyPreset(p))),
        tile('.tile-add', t('start.tileCustom'), t('start.tileCustomSub'), () => ui.navigate('#custom'), 'plus')].filter(Boolean);
      grid.replaceChildren(...tiles);
      watch.observe(scroller()); watch.observe(resume); fit();
      // the Eisplan column: one tap starts the slot's mode the way its tile does (the same confirmation); a game of today is taken over (#437)
      if (gone) return;
      eis = eisplanColumn({byKey: by, presetLabel, startPreset: applyPreset, startKind: enterMode, open: () => ui.navigate('#eisplan'),
        takeOver});
      view.querySelector('.start-body').append(eis.el);
    })();

    return {
      destroy() { gone = true; watch.disconnect(); if (eis) eis.destroy(); },
      update(s) { latest = s; sync(); },
    };
  },
};

// ---- Eigener Modus ------------------------------------------------------------------------------------
const DEFAULT_CUSTOM = {
  label: '', periods: 3, period_minutes: 20, intermission_minutes: 15, timeouts_per_team: 1, timeout_seconds: 30,
  count_down: false, shift_horn: false, shift_interval_s: 60, running_time: false,
  intermission_warning_s: 180,
  horns: {period_end: true, intermission_end: true, timeout_end: true},
};

const warnMinutes = s => Math.round(s / 6) / 10;     // seconds as minutes with one decimal at most (180 -> 3, 150 -> 2.5)

export const customPage = {
  mount(view) {
    let p = structuredClone(DEFAULT_CUSTOM);
    let warnKeep = 0;       // the last non-zero warning seconds of the form
    const form = h('div.form-grid');
    const savedRow = h('div.chip-row');
    const name = h('input.text-input', {type: 'text', maxlength: 40, 'aria-label': t('custom.name')});
    const page = h('div.page.page-scroll.page-custom',
      h('header.page-head', h('button.btn', {onclick: () => ui.navigate('#start'), 'aria-label': t('common.back')}, icon('back')),
        h('h1', t('custom.title'))),
      savedRow, form,
      h('div.page-actions',
        h('label.field.field-name', h('span.field-label', t('custom.name')), name),
        h('button.btn.btn-large', {onclick: () => save()}, t('custom.save')),
        h('button.btn.btn-large.btn-primary', {onclick: () => start()}, icon('play'), h('span', t('custom.start')))));
    view.append(page);

    const build = () => {
      name.value = p.label || '';
      const st = (label, key, min, max, step = 1, fmt) => stepper({label, value: p[key], min, max, step, fmt, onChange: v => { p[key] = v; }}).el;
      const dir = h('div.seg-row',
        ...[false, true].map(v => {
          const b = h('button.btn.seg' + (p.count_down === v ? '.selected' : ''), {
            onclick: () => { p.count_down = v; dir.querySelectorAll('.seg').forEach((x, i) => x.classList.toggle('selected', i === Number(v))); },
          }, t(v ? 'mode.countDown' : 'mode.countUp'));
          return b;
        }));
      form.replaceChildren(
        st(t('mode.periods'), 'periods', 1, 9),
        st(t('mode.minutes'), 'period_minutes', 1, 90),
        st(t('mode.intermission'), 'intermission_minutes', 0, 60),
        st(t('mode.timeouts'), 'timeouts_per_team', 0, 3),
        st(t('mode.timeoutLength'), 'timeout_seconds', 10, 120, 10, v => v + ' s'),
        h('div.stepper', h('span.stepper-label', t('mode.direction')), dir),
        switchRow(t('mode.shiftHorn'), p.shift_horn, v => { p.shift_horn = v; }).el,
        st(t('mode.shiftInterval'), 'shift_interval_s', 10, 600, 10, v => v + ' s'),
        switchRow(t('horn.periodEnd'), p.horns.period_end, v => { p.horns.period_end = v; }).el,
        switchRow(t('horn.intermissionEnd'), p.horns.intermission_end, v => { p.horns.intermission_end = v; }).el,
        switchRow(t('horn.timeoutEnd'), p.horns.timeout_end, v => { p.horns.timeout_end = v; }).el,
        switchRow(t('horn.intermissionWarning', {minutes: warnMinutes(warnKeep || p.intermission_warning_s || 180)}), p.intermission_warning_s > 0, v => {
          if (!v && p.intermission_warning_s > 0) warnKeep = p.intermission_warning_s;      // switching it off and on again keeps a custom value
          p.intermission_warning_s = v ? (warnKeep || 180) : 0;
        }).el,
      );
    };
    const loadSaved = async () => {
      const {custom} = await loadPresets();
      savedRow.replaceChildren(...custom.map(c => h('span.chip-pair',
        h('button.btn.chip-btn', {onclick: () => { p = {...structuredClone(DEFAULT_CUSTOM), ...c, horns: {...DEFAULT_CUSTOM.horns, ...(c.horns || {})}}; warnKeep = 0; build(); }}, c.label),
        h('button.btn.chip-btn.chip-del', {'aria-label': t('custom.delete', {name: c.label}), onclick: async () => {
          if (await confirmDialog(t('custom.deleteConfirm', {name: c.label}), {danger: true, ok: t('common.delete')})) {
            await api('/api/presets/custom/' + encodeURIComponent(c.key), undefined, {method: 'DELETE'}).catch(() => {});
            loadSaved();
          }
        }}, icon('trash', 20)))));
    };
    const body = () => {
      const label = name.value.trim() || t('custom.defaultName', {periods: p.periods, minutes: p.period_minutes});
      return {...p, label, custom: undefined};
    };
    const save = async () => {
      try {
        const saved = await api('/api/presets/custom', body());
        if (saved && saved.key) p.key = saved.key;
        toast(t('custom.saved', {name: body().label}));
        loadSaved();
        return saved;
      } catch { return null; }
    };
    const start = async () => {
      const yes = await askReset(t('start.resetConfirm', {mode: body().label}));
      if (!yes) return;
      // works with or without saving: a base mode, then this game's settings
      try {
        await api('/api/preset', {key: p.key || 'FRIENDLY', ...yes});
        await api('/api/settings', {periods: p.periods, period_minutes: p.period_minutes, intermission_minutes: p.intermission_minutes,
          timeouts_per_team: p.timeouts_per_team, timeout_seconds: p.timeout_seconds});
        await api('/api/clock', {count_down: p.count_down});
        setState(await api('/api/horns', {shift_enabled: p.shift_horn, shift_interval_s: p.shift_interval_s, ...p.horns, intermission_warning: p.intermission_warning_s > 0}));
        ui.navigate('#game');
      } catch { /* toast shown */ }
    };
    build();
    loadSaved();
    return {};
  },
};
