// HockeyOnline on the pregame page. One compact line on the pregame
// hub: status dot, the game or "Nicht verbunden", one button. The sheet holds the rest: code or link field, "Spiel aus
// Liste" (league, today's games), "Als Testspiel verbinden", lineup counts, missing crests, Aktualisieren, Trennen.
// A cup game of U13, U15 or U20 on the board (state.cup.link) connects by hand (#549 AC2): the key reads "Mit Spielbericht verbinden" and
// opens the list of the cup games (``cupConnectDialog``); the sheet has the same choice on top. Nothing connects by itself (AC1).
// "Spiel beginnen" asks once while hockey-online is not Live ("Trotzdem beginnen"). The relay (stadionuhr/horelay) has its own
// section in the sheet (ho-relay-card.js): the scorekeeper's code, the link status, Trennen.
import {api, confirmDialog, gameLine, h, onState, openDialog, setState, state, storedAtStake, t, teamName, toast, txt} from './core.js';
import {errText} from './light.js';
import {relaySection} from './ho-relay-card.js';
import {fieldsSection} from './ho-fields-card.js';
import {callsSection, searchSection} from './ho-offer.js';
import {cupName, fetchCup} from './cup.js';
import {boardMuteSwitch, confirmEndTest, endTestGame} from './testgame.js';

const LEAGUE_KEY = 'stadionuhr.ho.league';

function remembered() {
  try { return JSON.parse(localStorage.getItem(LEAGUE_KEY) || 'null'); } catch { return null; }
}
function remember(league) {
  try { localStorage.setItem(LEAGUE_KEY, JSON.stringify(league)); } catch { /* private window: not remembered */ }
}

/** The game in words: "EV Nordstadt gegen EC Südhafen, 19:30". */
export function hoLine(ho) {
  const n = side => ho.teams?.[side]?.name || teamName(side);
  return t('ho.vs', {home: n('home'), guest: n('guest')}) + (ho.time ? ', ' + ho.time : '');
}

/** Punktrichter status: [css class, text]. */
export function hoStatus(ho) {
  if (!ho?.linked) return ['off', t('ho.none')];
  if (!ho.reachable) return ['bad', t('ho.offline', {time: ho.stand ? new Date(ho.stand).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}) : '-'})];
  if (ho.final) return ['ok', t('ho.final')];
  if (ho.published === false) return ['warn', t('ho.notPublished')];
  return ho.live ? ['ok', t('ho.live')] : ['warn', t('ho.notLive')];
}

const lineupText = tm => tm.players || tm.goalies ? `${tm.players}+${tm.goalies}` : t('ho.lineupMissing');

/** The rule of "Spiel beginnen": linked and not Live asks once, then begins with the override. */
export async function hoBegin(post) {
  const ho = state?.ho;
  if (!ho?.linked || ho.live) return post('/api/pregame/begin');
  const stored = await storedAtStake();       // one dialog for both questions (#442)
  const text = ho.reachable ? t('ho.beginConfirm') : t('ho.beginOffline');
  const ok = await confirmDialog(stored ? t('stake.stored', {game: gameLine(stored)}) + ' ' + text : text, {ok: t('ho.beginAnyway')});
  if (ok) return post('/api/pregame/begin', {override: true, confirm: stored?.confirm});
}

/** Label and colour of the begin button: green "Spiel beginnen", else "Trotzdem beginnen". */
export function paintBegin(btn, s) {
  const warn = !!s.ho?.linked && !s.ho.live;
  btn.textContent = warn ? t('ho.beginAnyway') : t('pre.begin');
  btn.classList.toggle('pg-begin-warn', warn);
}

async function link(ref, test, close) {
  if (!test && !await confirmEndTest()) return;     // a real game ends a running test or practice game first
  try {
    setState(await api('/api/ho/game', {ref, test}, {quiet: true}));
    close?.();
  } catch (e) { toast(errText(e), 'bad'); }
}

function scheduleSection(test) {
  const out = h('div.ho-games');
  const q = h('input.text-input.ho-league-q', {type: 'search', placeholder: t('ho.league'), 'aria-label': t('ho.league')});
  const leagues = h('div.ho-leagues');
  async function showGames(league) {
    remember(league);
    leagues.replaceChildren();
    q.value = league.label;
    out.replaceChildren(h('p.muted', t('common.loading')));
    try {
      const r = await api('/api/ho/schedule?division=' + encodeURIComponent(league.id), undefined, {quiet: true});
      out.replaceChildren(...(r.games.length ? r.games.map(g => h('button.btn.ho-game', {onclick: e => link(g.uuid, test(), e.currentTarget.closest('.dialog')?.__close)},
        h('strong', `${g.time || '--:--'}  ${g.home.name} - ${g.guest.name}`), h('small.muted', g.venue || ''))) : [h('p.muted', t('ho.noGames'))]));
    } catch (e) { out.replaceChildren(h('p.muted', errText(e))); }
  }
  let timer = null;
  q.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (q.value.trim().length < 2) { leagues.replaceChildren(); return; }
      try {
        const rows = await api('/api/hd/leagues?q=' + encodeURIComponent(q.value.trim()), undefined, {quiet: true});
        leagues.replaceChildren(...rows.slice(0, 8).map(l => h('button.btn.ho-league', {onclick: () => showGames(l)}, h('span', l.label), h('small.muted', l.sub || ''))));
      } catch { leagues.replaceChildren(); }
    }, 250);
  });
  const last = remembered();
  if (last?.id) showGames(last);
  return h('section.pg-sheet-sec', h('h3', t('ho.list')), q, leagues, out);
}

/** "Heute in <Spielort>": today's games at the venue setting across the watched leagues (GET /api/ho/games, cached on the
 * Pi and by ETag), listed first in the sheet for one-tap linking. Hidden while linked and while nothing is set up; it is
 * never fetched while a game is linked (the linked game's reads come first), only once the sheet shows it unlinked. */
function todaySection(test) {
  const title = h('h3'), out = h('div.ho-games'), hint = h('p.muted', {hidden: true});
  const el = h('section.pg-sheet-sec.ho-today', {hidden: true}, title, out, hint);
  let loaded = false, linked = false, started = false;
  const show = () => { el.hidden = !loaded || linked; };
  const load = async () => {
    if (started || linked) return;
    started = true;
    try {
      const r = await api('/api/ho/games', undefined, {quiet: true});
      title.textContent = t('ho.today', {venue: r.venue});
      if (!r.leagues.length) { hint.textContent = t('ho.todayNoLeagues'); hint.hidden = false; }
      else if (!r.games.length) { hint.textContent = t('ho.todayNone', {venue: r.venue}); hint.hidden = false; }
      out.replaceChildren(...r.games.map(g => h('button.btn.ho-game', {onclick: e => link(g.uuid, test(), e.currentTarget.closest('.dialog')?.__close)},
        h('strong', `${g.time || '--:--'}  ${g.home.name} - ${g.guest.name}`), h('small.muted', [g.venue, g.league, g.state === 'live' ? t('ho.todayLive') : ''].filter(Boolean).join(' · ')))));
      if (r.stale) { hint.textContent = t('ho.todayStale'); hint.hidden = false; }
      const gone = (r.errors || []).find(x => x.code === 'league_gone');      // names the league to pick again (#547)
      if (gone) { hint.textContent = `${r.leagues.find(l => l.id === gone.division)?.label || gone.division}: ${gone.message}`; hint.hidden = false; }
    } catch (e) {
      title.textContent = t('ho.todayTitle');
      hint.textContent = errText(e); hint.hidden = false;
    }
    loaded = true;
    show();
  };
  return {el, setLinked(on) { linked = on; show(); load(); }};
}

/** The HockeyOnline sheet: connect (code, list, test) or, when linked, the game's details. */
export function hoSheet() {
  let unsub = null;
  openDialog({
    title: t('ho.title'),
    className: 'pg-sheet ho-sheet',
    onClose: () => unsub && unsub(),
    body: (el, close) => {
      el.closest('.dialog').__close = close;
      const asTest = h('input', {type: 'checkbox'});
      const code = h('input.text-input.ho-code', {type: 'text', autocomplete: 'off', spellcheck: false, placeholder: t('ho.code'), 'aria-label': t('ho.code')});
      // #382: the clock is offered the game HockeyOnline calls for; typing a code, a link or a game id is the way back, behind a fold
      const connectBody = h('section.pg-sheet-sec',
        h('h3', t('ho.connectTitle')), h('p.muted', t('ho.codeHint')),
        h('div.ho-code-row', code, h('button.btn.btn-blue', {onclick: () => code.value.trim() && link(code.value.trim(), asTest.checked, close)}, t('ho.link'))),
        h('label.ho-test', asTest, h('span', t('ho.asTest'))));
      const connect = h('details.ho-more', h('summary.btn', t('hooffer.more')), connectBody);
      const calls = callsSection(close);
      const linkedBox = h('section.pg-sheet-sec.ho-linked');
      const mute = boardMuteSwitch();
      const relay = relaySection();
      // more than one field (#217): the sheet shows the fields only; the single game (code, test game, list, linked game) and the
      // single relay section are for count 1
      let multi = false, lastState = null;
      const fields = fieldsSection({onCount: n => {
        if ((n > 1) === multi) return;
        multi = n > 1;
        relay.el.hidden = multi;
        if (lastState) paint(lastState);
      }});
      const search = searchSection(close);
      const cupBox = cupSection(close);
      const paint = s => {
        lastState = s;
        cupBox.update(s);
        if (s.multi_field && !fields.known()) { multi = s.multi_field.count > 1; relay.el.hidden = multi; }     // the state knows the count before the first read; after it the read is newer
        fields.paint(s);
        if (!multi) relay.paint();
        search.update(s);
        calls.update(s);
        const ho = s.ho || {};
        connect.hidden = list.hidden = !!ho.linked || multi;
        today.setLinked(!!ho.linked || multi);          // "linked" keeps the day's games from being fetched
        linkedBox.hidden = !ho.linked || multi;
        if (multi) search.el.hidden = true;
        if (!ho.linked || multi) return;
        const [cls, txt] = hoStatus(ho);
        const missing = ['home', 'guest'].filter(sd => !ho.teams[sd].crest).map(sd => ho.teams[sd].name || teamName(sd));
        linkedBox.replaceChildren(...[         // replaceChildren turns null into the text "null": only nodes
          ho.test ? h('div.ho-band', t('ho.test')) : null,
          h('h3', hoLine(ho)),
          h('p.ho-status', h('span.ho-dot.' + cls), h('span', txt)),
          h('p', t('ho.lineup', {home: lineupText(ho.teams.home), guest: lineupText(ho.teams.guest)})),
          missing.length ? h('p.muted', t('ho.crestMissing', {teams: missing.join(', ')})) : null,
          ho.crest_error ? h('p.ho-crest-error', ho.crest_error) : null,
          mute.el,
          h('div.dialog-actions',
            h('button.btn', {onclick: async () => { try { setState(await api('/api/ho/refresh', {}, {quiet: true})); } catch (e) { toast(errText(e), 'bad'); } }}, t('ho.refresh')),
            h('button.btn', {onclick: async () => {
              if (await confirmDialog(t('ho.unlinkConfirm'), {ok: t('ho.unlink')})) setState(await api('/api/ho/game', undefined, {method: 'DELETE'}).catch(() => state));
            }}, t('ho.unlink')),
            ho.test ? h('button.btn.btn-blue', {onclick: () => { close(); endTestGame(); }}, t('test.end')) : null)].filter(Boolean));
        mute.update(s);
      };
      const list = scheduleSection(() => asTest.checked);
      const today = todaySection(() => asTest.checked);
      el.append(cupBox.el, calls.el, linkedBox, search.el, today.el, connect, list, fields.el, relay.el);
      // "Schließen" is a footer of the sheet below its body: the body scrolls above it, nothing ever lies under it
      el.closest('.dialog').append(h('div.dialog-actions.ho-foot', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
      if (state) paint(state);
      unsub = onState(paint);
    },
  });
}

/** The scoresheet link of a cup game (state.cup.link, #394 AC17, #549 AC2): [css class, text]. ``idle``: not chosen, nothing is offered. */
export function cupLinkStatus(l) {
  const on = l.phase === 'connected' || l.phase === 'code';
  if (l.phase === 'idle') return ['off', t(l.wanted && l.wanted !== l.fixture ? 'cup.link.armed' : 'cup.link.connect')];
  const txt = t(`cup.link.${on ? 'connected' : l.phase === 'off' ? 'off' : 'waiting'}`);
  const note = !on && l.note ? ` (${t(`cup.link.note.${l.note}`)})` : '';
  return [on ? 'ok' : l.phase === 'off' ? '' : 'warn', txt + note];
}

const FULL_ICE = ['u13', 'u20', 'u15'];
const MORE = 3;           // the game on the board and this many after it, until "Alle Spiele"

/** "Mit Spielbericht verbinden" (#549 AC2): the cup games of U13, U20 and U15 (by default the one on the board and the next ones of its
 * day, "Alle Spiele" for every one), a tap offers the chosen one to hockey-online by the existing path (POST /api/cup/connect). A game
 * that is not on the board is offered once it comes there; the link of a connected game ends when another game comes to the board. */
export async function cupConnectDialog() {
  const v = await fetchCup();
  if (!v) { toast(t('err.network'), 'bad'); return; }
  const rows = v.divisions.filter(d => FULL_ICE.includes(d.id)).flatMap(d => d.slots.filter(s => s.games.length === 1).map(s => ({d, s})))
    .sort((a, b) => (a.s.date + a.s.start + a.d.id < b.s.date + b.s.start + b.d.id ? -1 : 1));
  const link = () => state?.cup?.link || {};
  const board = state?.cup?.slot;
  const at = Math.max(0, rows.findIndex(r => r.s.id === board));
  const first = rows.findIndex(r => r.s.id === board) >= 0 ? at
    : Math.max(0, rows.findIndex(r => r.s.date === v.today && r.s.end > new Date().toTimeString().slice(0, 5)));
  let all = false;
  openDialog({
    title: t('cup.link.connect'), className: 'dialog-wide cup-connect-dialog',
    body: (el, close) => {
      const listEl = h('div.cup-connect-list');
      const more = h('button.btn.cup-connect-all', {type: 'button', onclick: () => { all = !all; paint(); }});
      const cancel = h('button.btn.cup-connect-cancel', {type: 'button', onclick: () => choose(null)}, t('cup.link.cancel'));
      const choose = async slot => {
        const l = link();
        // a live link ends: another game, or "Nicht verbinden" (slot null), asks first
        const lost = l.phase === 'connected' && l.fixture !== slot;
        if (lost && !(await confirmDialog(t(slot ? 'cup.link.replace' : 'cup.link.drop'), {ok: t(slot ? 'cup.link.connect' : 'cup.link.cancel')}))) return;
        try {
          setState(await api('/api/cup/connect', {slot}, {allow: [404, 422]}));
          close();
          if (slot) toast(t(slot === state?.cup?.slot ? 'cup.link.chosen' : 'cup.link.chosenAhead'));
        } catch (e) { if ([404, 422].includes(e.status)) toast(e.detail?.message || t('err.network'), 'bad'); }
      };
      const paint = () => {
        const shown = all ? rows : rows.slice(first, first + 1 + MORE);
        const l = link();
        listEl.replaceChildren(...shown.map(({d, s}) => {
          const g = s.games[0];
          const teams = ['home', 'away'].map(w => g[w].team ? g[w].team.short : txt(g[w].source)).join(` ${t('cup.vs')} `);
          return h('button.btn.cup-connect-game' + (s.id === l.wanted ? '.selected' : ''), {type: 'button', dataset: {slot: s.id}, onclick: () => choose(s.id)},
            h('strong', cupName({division_name: d.name, nos: [g.no], label: g.label})),
            h('span.cup-connect-when', `${s.start} ${t('cup.until')} ${s.end}`), h('span.cup-connect-teams', teams),
            s.id === board ? h('span.cup-flag.cup-flag-board', t('cup.onBoard')) : null,
            s.id === l.wanted ? h('span.cup-flag.cup-flag-next', t('cup.link.wanted')) : null);
        }));
        more.textContent = t(all ? 'cup.link.fewer' : 'cup.link.all');
        cancel.hidden = !l.wanted;
      };
      el.append(h('p.muted', t('cup.link.hint')), listEl, h('div.dialog-actions', more, cancel, h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
      paint();
    },
  });
}

/** The top of the sheet while a cup game of U13, U15 or U20 is on the board: its link and "Mit Spielbericht verbinden". */
function cupSection(closeSheet) {
  const status = h('p.ho-status', h('span.ho-dot'), h('span'));
  const go = h('button.btn.btn-blue.cup-connect', {type: 'button', onclick: () => { closeSheet(); cupConnectDialog(); }});
  const el = h('section.pg-sheet-sec.ho-cup', {hidden: true}, h('h3', t('cup.link.title')), status, h('div.dialog-actions', go));
  return {el, update(s) {
    const l = !s.ho?.linked ? s.cup?.link : null;
    el.hidden = !l;
    if (!l) return;
    const [cls, text] = cupLinkStatus(l);
    status.firstChild.className = 'ho-dot ' + cls;
    status.lastChild.textContent = text;
    go.textContent = t(l.wanted ? 'cup.link.other' : 'cup.link.connect');
  }};
}

/** The HockeyOnline button in the "Spiel einrichten" row of the pregame hub: status dot, the game or "Nicht
 * verbunden" (TESTSPIEL first in a test game); a tap opens the sheet. No extra row, so the hub keeps its height. */
export function hoCard() {
  const dot = h('span.ho-dot'), text = h('span.ho-text'), band = h('span.ho-band', {hidden: true}, t('ho.test'));
  // a cup game that is not connected (#549 AC2): the key is "Mit Spielbericht verbinden" and opens the list of the cup games
  const el = h('button.btn.ho-btn', {onclick: () => (state?.cup?.link?.phase === 'idle' && !state?.ho?.linked ? cupConnectDialog() : hoSheet())}, dot, band, text);
  return {
    el,
    update(s) {
      const ho = s.ho || {};
      const [cls, txt] = hoStatus(ho);
      const l = !ho.linked ? s.cup?.link : null;          // a cup game of U13, U15, U20 (#394 AC17, #549 AC2): its link here
      const cup = l && cupLinkStatus(l);
      dot.className = 'ho-dot ' + (cup ? cup[0] : cls);
      text.textContent = ho.linked ? `${hoLine(ho)} · ${txt}` : cup ? cup[1] : `${t('ho.title')}: ${txt}`;      // "Spielbericht ..." names it
      band.hidden = !ho.test;
      el.setAttribute('aria-label', `${t('ho.title')}: ${text.textContent}`);
    },
  };
}

/** "aus HockeyOnline" or "manuell geändert" per club field in the team editor; a manual field gets
 * "HockeyOnline-Wert übernehmen", which hands it back (POST /api/teams/{club_id}/field-from-ho). */
export function provenanceRow(side) {
  const el = h('div.ho-prov');
  return {
    el,
    update(s) {
      const d = s[side] || {};
      const manual = d.manual || [], fromHo = d.from_ho || [];
      el.hidden = !d.club_id || !(manual.length || fromHo.length);
      if (el.hidden) return;
      el.replaceChildren(...['short', 'crest', 'color_home', 'color_away'].filter(f => manual.includes(f) || fromHo.includes(f)).map(f =>
        h('div.ho-prov-row', h('span', t('ho.field.' + f) + ': '), h('strong', manual.includes(f) ? t('ho.manual') : t('ho.fromHo')),
          manual.includes(f) && s.ho?.linked ? h('button.btn.btn-quiet', {onclick: async () => {
            try { setState((await api(`/api/teams/${encodeURIComponent(d.club_id)}/field-from-ho`, {field: f}, {quiet: true})).state); }
            catch (e) { toast(errText(e), 'bad'); }
          }}, t('ho.takeHo')) : null)));
    },
  };
}
