// Celtics Cup 2026 (#394): the start tile, the cup page (#cup), the class pages (#cup/u13 ...), loading a game and the team picker.
// The server side is stadionuhr/api_cup.py; styles are in cup.css. The cup pages are the only ones that ask the server to read the
// public plan (POST /api/cup/refresh, on open and every 60 s while the page is open); nothing else here makes a request by itself.
import {api, confirmDialog, h, hasKey, isAdmin, lang, onState, openDialog, setState, state, switchRow, t, teamName, toast, txt, ui} from './core.js';
import {archiveAdmin, archiveSection} from './cup-archive.js';
import {resultsKey} from './cup-results.js';
import {icon} from './icons.js';
import {markPregamePicked} from './pregame-open.js';
import {confirmEndTest} from './testgame.js';

const REFRESH_MS = 60 * 1000;
const TZ = 'Europe/Berlin';
const locale = () => (lang === 'en' ? 'en-GB' : 'de-DE');
const asset = file => new URL('./cup/' + file, import.meta.url).href;

let lastView = null;      // the last answer of any cup call: the Admin switch reads it instead of asking again

/** GET /api/cup: quiet; null when it fails (the start page then shows no tile and stays as it was). */
export async function fetchCup() {
  try {
    lastView = await api('/api/cup', undefined, {quiet: true});
    return lastView;
  } catch { return null; }
}

export const clockText = ms => new Date(ms).toLocaleTimeString(locale(), {hour: '2-digit', minute: '2-digit', timeZone: TZ});

/** "U13, Spiel 1", "U15, Spiel 11, Finale", a U11 slot "U11, Spiele 1, 2, 3": the cup game on the board (state.cup). */
export function cupName(c) {
  const name = t(c.nos.length > 1 ? 'cup.name.more' : 'cup.name.one', {division: c.division_name, no: c.nos.join(', ')});
  return c.label && c.nos.length === 1 ? `${name}, ${txt(c.label)}` : name;
}

/** "ESV Türkheim gegen EV Pfronten"; a U11 slot is time only, no team is on the clock: empty (its fields: fieldRows). */
export const cupTeams = s => (!s.time_only ? `${teamName('home')} ${t('cup.vs')} ${teamName('guest')}` : '');

export const dayText = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString(locale(), {weekday: 'short', day: '2-digit', month: '2-digit', timeZone: 'UTC'});

// ---- crests and sides ------------------------------------------------------------------------------------
/** The crest on a light chip (a dark crest stays readable on the dark theme); a team without one shows its short name. */
export function crest(team) {
  return team?.logo
    ? h('span.cup-crest', h('img', {src: asset(team.logo), alt: ''}))
    : h('span.cup-crest.cup-crest-none', team ? team.short : '');
}

function side(g, which) {
  const s = g[which];
  const name = s.team ? s.team.name : txt(s.source);
  return h('span.cup-side.cup-' + which + (s.team ? '' : '.is-open'), s.team ? crest(s.team) : null, h('span.cup-name', name));
}

/** The games of the U11 slot on the board (state.cup), one per field: "Feld 1  ESVT gegen EVP". */
export const fieldRows = c => c.games.map(g => h('span.cup-on-field', {dataset: {game: g.id}}, h('span.cup-rink', t('cup.field', {n: g.rink})),
  ...['home', 'away'].flatMap((which, i) => {
    const {team, source} = g[which];
    return [i ? h('span.muted', t('cup.vs')) : null, team ? crest(team) : null, h('strong', team ? team.short : txt(source))];
  }).filter(Boolean)));

function scoreText(g) {
  if (!g.score) return t('cup.vs');
  const so = g.shootout ? ' ' + t('cup.so', {home: g.shootout.home, away: g.shootout.away}) : '';
  return `${g.score.home}:${g.score.away}${so}`;
}

// ---- the Eisplan of the two days (AC20) ----------------------------------------------------------------------
/** The games of an Eisplan entry (``entry.cup``) in words, one line each; a side that is still open says where it comes from. */
export const cupLines = c => c.games.map(g => {
  const name = w => (g[w].team ? (c.games.length > 1 ? g[w].team.short : g[w].team.name) : txt(g[w].source));
  return `${g.rink ? t('cup.field', {n: g.rink}) + ': ' : ''}${name('home')} - ${name('away')}`;
});

/** A day of /api/eisplan with games of the cup: its view asks for the results (``refreshCup``), so that the finals get their teams. */
export const hasCup = day => !!day?.entries?.some(e => e.cup);
export const refreshCup = () => api('/api/cup/refresh', {}, {quiet: true}).then(v => { lastView = v; }, () => {});

/** A tap on a game of the cup in the Eisplan: the load of the cup page, with its questions. True when the game was loaded. */
export async function loadEntry({cup}) {
  const div = (await fetchCup())?.divisions.find(d => d.id === cup.division);
  const slot = div?.slots.find(s => s.id === cup.slot);
  if (slot) return loadGame(div, slot);
  toast(t('err.network'), 'bad');
  return false;
}

// ---- the start tile --------------------------------------------------------------------------------------
/** The tile after Young Celtics: the logo names the cup, the dates stand at the bottom right. ``view``: the answer of GET /api/cup (show true). */
export function cupTile(view) {
  return h('button.tile.tile-cup', {onclick: () => ui.navigate('#cup'), 'aria-label': `${view.name || t('cup.title')}, ${t('cup.tileKicker')}`},
    h('img.cup-tile-bg', {src: asset('celticscup-tile.png'), alt: ''}),
    h('span.tile-kicker.cup-tile-date', t('cup.tileKicker')));
}

/** From ``cup.HIDE_FROM`` on (#477): the same tile, while the clock holds games of the cup (``view.saved``), leads to the games played only
 * (#cup/saved). Read-only: no class, no load, no delete; the panel is enough, as for the list on the cup page. */
export function cupSavedTile(view) {
  return h('button.tile.tile-cup.tile-cup-saved', {onclick: () => ui.navigate('#cup/saved'), 'aria-label': `${view.name || t('cup.title')}, ${t('cup.archive.title')}`},
    h('img.cup-tile-bg', {src: asset('celticscup-tile.png'), alt: ''}),
    h('span.tile-kicker.cup-tile-date', t('cup.archive.title')));
}

// ---- loading a game ----------------------------------------------------------------------------------------
/** The question about the game that waits on the clock with its warm-up: named when its teams are known, with its planned start. Or the
 * one before a tied knockout game is left without its shootout (``shootout``). */
function warmupText({game: g, shootout}) {
  if (shootout) return t('cup.confirm.shootout', {home: g.home || t('cup.side.home'), guest: g.guest || t('cup.side.guest'), score: g.score.join(':')});
  if (!g?.home || !g.guest) return t('cup.confirm.warmup');
  const teams = {home: g.home, guest: g.guest};
  return typeof g.start === 'number' ? t('cup.confirm.warmupAt', {...teams, time: clockText(g.start)}) : t('cup.confirm.warmupNamed', teams);
}

/** The team picker for a slot with one game: both sides from the class's teams, preselected with the automatic entries.
 * Resolves {home, away} (team ids) or null. */
function pickDialog(div, slot) {
  const g = slot.games[0];
  const pick = {home: g.home.team?.id || null, away: g.away.team?.id || null};
  return new Promise(resolve => openDialog({
    title: t('cup.pick'), className: 'dialog-wide cup-pick-dialog', onClose: r => resolve(r && r.home && r.away ? r : null),
    body: (el, close) => {
      const go = h('button.btn.btn-large.btn-blue', {onclick: () => close({...pick})}, t('cup.pick.load'));
      const cols = {};
      const paint = () => {
        for (const w of ['home', 'away']) {
          cols[w].querySelectorAll('.cup-team').forEach(b => {
            const on = b.dataset.team === pick[w];
            b.classList.toggle('selected', on);
            b.setAttribute('aria-pressed', String(on));
          });
        }
        go.disabled = !(pick.home && pick.away && pick.home !== pick.away);
      };
      const column = which => {
        const other = which === 'home' ? 'away' : 'home';
        const keys = div.teams.map(tm => h('button.btn.cup-team', {dataset: {team: tm.id}, onclick: () => {
          pick[which] = tm.id;
          if (pick[other] === tm.id) pick[other] = null;      // the two teams differ: taking one from the other side empties that side
          paint();
        }}, crest(tm), h('span.cup-name', tm.name)));
        return cols[which] = h('div.cup-pick-col', {dataset: {side: which}}, h('h3', t(which === 'home' ? 'cup.pick.home' : 'cup.pick.away')),
          h('div.cup-pick-keys', keys));
      };
      el.append(h('div.cup-pick-body', column('home'), column('away')),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close(null)}, t('common.cancel')), go));
      paint();
    },
  }));
}

const errText = d => (d?.code && hasKey('cup.err.' + d.code) ? t('cup.err.' + d.code) : (d?.message || t('err.network')));

let loading = false;      // a load is under way (loadGame)

/** Loads a slot (POST /api/cup/load) and goes to the game page. A game on the board and a stored one are asked about by api(), as
 * everywhere (#442). The refusals of the load itself are answered here: ``confirm_needed`` (a waiting warm-up) asks and sends the
 * server's token back, again for as long as the server asks anew; ``test_running`` ends the test game first; ``teams_open``
 * opens the team picker. ``pick``: {home, away}. True when the game was loaded. */
export async function loadGame(div, slot, pick = {}) {
  if (loading) return false;      // one at a time: a second tap sends nothing
  loading = true;
  try { return await askAndLoad(div, slot, pick); } finally { loading = false; }
}

async function askAndLoad(div, slot, pick) {
  let extra = {};
  for (;;) {
    let s;
    try {
      s = await api('/api/cup/load', {slot: slot.id, ...pick, ...extra}, {allow: [404, 409, 422]});
    } catch (e) {
      const d = e.detail && typeof e.detail === 'object' ? e.detail : {};
      if (e.status === 409 && d.code === 'confirm_needed') {
        if (!(await confirmDialog(warmupText(d), {danger: true, ok: t('cup.confirm.ok')}))) return false;
        extra = {...extra, confirm: d.confirm};
        continue;
      }
      if (e.status === 409 && d.code === 'test_running') {
        if (!(await confirmEndTest({journal: {test: true}}))) return false;
        try { setState(await api('/api/ho/test/end', {})); } catch { return false; }      // toast shown
        continue;
      }
      if (e.status === 409 && d.code === 'teams_open') {
        const got = await pickDialog(div, slot);
        if (!got) return false;
        pick = {home: got.home, away: got.away};
        continue;
      }
      if ([404, 409, 422].includes(e.status) && !e.cancelled) toast(errText(d), 'bad');   // the others (network, role) were shown by api()
      return false;
    }
    markPregamePicked();
    setState(s);
    ui.navigate('#game');      // no offerCheck: the pairing of a cup game is by code
    return true;
  }
}

/** The key "Teams wählen" of a slot with one game that is not a group game: pick, then load with the picks. */
async function pickAndLoad(div, slot) {
  const got = await pickDialog(div, slot);
  if (got) await loadGame(div, slot, got);
}

// ---- the pages ---------------------------------------------------------------------------------------------
function feedLine(view) {
  const f = view?.feed;
  if (!f) return '';
  if (f.failed) return t('cup.offline');
  if (typeof f.checked_at !== 'number') return '';
  return t('cup.stand', {time: clockText(f.checked_at * 1000)});
}

/** Both pages hold the same data and refresh it the same way: a cup page is open, so the plan is read now and every 60 s. */
function livePage(view, render) {
  let gone = false, data = null, timer = null;
  const scroller = () => view.querySelector('.page-cup');
  const apply = v => {
    if (gone || !v || !Array.isArray(v.divisions)) return;
    lastView = data = v;
    const sc = scroller(), top = sc ? sc.scrollTop : 0;
    if (render(data) !== 'scrolled' && sc) sc.scrollTop = top;      // a refresh keeps the place; the first render of a class page scrolls to the next game
  };
  const refresh = async () => {
    try { apply(await api('/api/cup/refresh', {}, {quiet: true})); } catch { /* keep what is shown */ }
  };
  (async () => {
    try { apply(await api('/api/cup', undefined, {quiet: true})); } catch { /* the refresh below may still answer */ }
    await refresh();
    if (!gone) timer = setInterval(refresh, REFRESH_MS);
  })();
  return {destroy() { gone = true; clearInterval(timer); }, apply};
}

const back = to => h('button.btn.cup-back', {'aria-label': t('common.back'), title: t('common.back'), onclick: () => ui.navigate(to)}, icon('back'));

function cupPage(view) {
  const feed = h('span.cup-feed.muted', {role: 'status'});
  const classes = h('div.cup-classes');
  const played = archiveSection();      // AC22: the games played on this clock, also without internet
  view.append(h('div.page.page-scroll.page-cup', h('header.page-head', back('#start'), h('h1', t('cup.title')), feed), classes, played.el));
  return livePage(view, v => {
    feed.textContent = feedLine(v);
    played.refresh();
    classes.replaceChildren(...v.divisions.map(d => h('button.cup-class' + (d.today ? '.is-today' : ''), {dataset: {division: d.id}, onclick: () => ui.navigate('#cup/' + d.id)},
      h('span.cup-class-name', d.name),
      h('span.cup-class-day', dayText(d.date)),
      h('span.cup-class-games', t('cup.games', {n: d.games})),
      d.today ? h('span.cup-today', t('cup.today')) : null)));
  });
}

function classPage(view, id) {
  const feed = h('span.cup-feed.muted', {role: 'status'});
  const title = h('h1', id.toUpperCase());
  const setting = h('div.cup-setting');
  const list = h('div.cup-rows');
  const scores = id === 'u11' ? resultsKey('button.btn.cup-res-key', {always: true}) : null;      // #476: the scores and results of the U11
  view.append(h('div.page.page-scroll.page-cup.page-cup-class', {dataset: {division: id}},
    h('header.page-head', back('#cup'), title, feed, scores?.el), setting, list));
  let first = true;
  const live = livePage(view, v => {
    const div = v.divisions.find(d => d.id === id);
    if (!div) { ui.navigate('#cup'); return; }
    title.textContent = `${div.name} · ${dayText(div.date)}`;
    feed.textContent = feedLine(v);
    setting.replaceChildren(...clockSetting(div, nv => live.apply(nv)));
    list.replaceChildren(...div.slots.map(s => slotRow(v, div, s)));
    if (first) {
      first = false;
      const next = list.querySelector('.cup-row.is-next'), sc = view.querySelector('.page-cup');
      const r = next?.getBoundingClientRect(), box = sc?.getBoundingClientRect();
      if (next && (r.top < box.top || r.bottom > box.bottom)) { next.scrollIntoView({block: 'center'}); return 'scrolled'; }      // already in view: the header stays
    }
  });
  if (!scores) return live;
  scores.sync(state);
  const off = onState(s => scores.sync(s));      // the number of results still to send follows the clock
  return {...live, destroy() { off(); live.destroy(); }};
}

/** Stoppzeit or Durchlaufend for the next games of the class (POST /api/cup/clock); the U11 has no choice. */
function clockSetting(div, applyView) {
  if (div.clock_fixed) {
    return [h('span.cup-setting-label', t('cup.clock')), h('strong.cup-fixed', t('cup.clock.running')), h('span.muted.cup-hint', t('cup.clock.fixed'))];
  }
  const set = async clock => {
    try { applyView(await api('/api/cup/clock', {division: div.id, clock})); } catch { /* toast shown */ }
  };
  const key = clock => h('button.btn.seg' + (div.clock === clock ? '.selected' : ''), {dataset: {clock}, 'aria-pressed': String(div.clock === clock), onclick: () => set(clock)},
    t('cup.clock.' + clock));
  return [h('span.cup-setting-label', t('cup.clock')), h('div.seg-row.cup-seg', key('stop'), key('running')), h('span.muted.cup-hint', t('cup.clock.hint'))];
}

function slotRow(v, div, slot) {
  const next = div.next === slot.id, onBoard = v.on_board === slot.id;
  const games = slot.games.map(g => h('span.cup-game' + (g.rink ? '.has-rink' : ''), {dataset: {game: g.id}},
    g.rink ? h('span.cup-rink', t('cup.field', {n: g.rink})) : null,
    side(g, 'home'),
    h('span.cup-score' + (g.score ? '.has-score' : ''), scoreText(g)),
    side(g, 'away'),
    g.label || g.status === 'live' ? h('span.cup-label', g.status === 'live' ? t('cup.live') : '', g.status === 'live' && g.label ? ' · ' : '', g.label ? txt(g.label) : '') : null));
  const flags = [next ? h('span.cup-flag.cup-flag-next', t('cup.next')) : null, onBoard ? h('span.cup-flag.cup-flag-board', t('cup.onBoard')) : null].filter(Boolean);
  const one = div.id !== 'u11' && slot.games[0].stage !== 'group';      // no team of the U11 is on the clock
  return h('div.cup-row' + (next ? '.is-next' : '') + (onBoard ? '.is-board' : ''), {dataset: {slot: slot.id}},
    h('button.cup-row-main', {onclick: () => loadGame(div, slot)},
      h('span.cup-time', slot.start),
      h('span.cup-games', games),
      flags.length ? h('span.cup-flags', flags) : null),
    one ? h('button.btn.cup-pick', {onclick: () => pickAndLoad(div, slot)}, t('cup.pick')) : null);
}

/** #cup/saved (#477): the games played on this clock, to read and download, after the cup too. Nothing here loads a game or deletes one. */
function savedPage(view) {
  const played = archiveSection();
  view.append(h('div.page.page-scroll.page-cup.page-cup-saved', h('header.page-head', back('#start'), h('h1', t('cup.title'))), played.el));
  played.refresh();
  return {};
}

export default {
  mount(view, param) {
    if (param === 'saved') return savedPage(view);
    if (param && !['u13', 'u20', 'u11', 'u15'].includes(param)) { ui.navigate('#cup'); return {}; }
    return param ? classPage(view, param) : cupPage(view);
  },
};

// ---- Admin: the switch of the start tile -----------------------------------------------------------------------
/** A card for the system page: "Celtics Cup auf der Startseite zeigen" (POST /api/cup/settings, admin). The state is the last
 * answer of any cup call; the card asks once when there is none. */
export function cupSettingsCard() {
  const sw = switchRow(t('cup.settings.show'), true, async on => {
    try { lastView = await api('/api/cup/settings', {hidden: !on}, {quiet: true}); } catch { sw.input.checked = !on; toast(t('err.network'), 'bad'); }
  }, t('cup.settings.hint'));
  const known = v => { if (v && typeof v.hidden === 'boolean') { sw.input.checked = !v.hidden; sw.input.disabled = !isAdmin(); } };
  sw.input.disabled = true;      // neutral until the state is known: never a made-up "on"
  if (lastView) known(lastView); else fetchCup().then(known);
  return h('section.card.cup-settings', h('h2', t('cup.title')), sw.el, archiveAdmin());
}
