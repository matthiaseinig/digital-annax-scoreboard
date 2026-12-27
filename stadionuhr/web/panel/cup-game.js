// Celtics Cup 2026 (#394), the part during a game: before it begins the line with its class, number and teams, the reminder for the last
// 2 minutes of a final, "Nächstes Spiel" and the shootout key at the end, the hint in the penalty dialog;
// for a U11 slot, which is time only, the games on the fields and the key to their scores (#476, cup-results.js). Mounted once from app.js; it reads state.cup (absent unless the game on the board was loaded from the cup pages) and
// makes no request until a key is pressed. The strips sit in the flow of #view above the page, like the Testspiel band of the Spiel
// page, and the page gives them their room (.view.has-cup in cup.css, the same rules as .view.has-band): never over a control.
// The clock is never touched by the reminder. A failed save of the cup games (AC22) is one line here; the game goes on.
// For U13, U15 and U20 the HockeyOnline key of the pregame says whether the scoresheet is connected (state.cup.link, ho.js hoCard,
// stadionuhr/horelay/cup_offer.py; AC17) with the code one tap away; the title line names the game only. Once the clock ran without a
// connected scoresheet a red strip says so. Nothing here waits for it.
// AC21: "Spiel starten" in the HockeyOnline console asks here, on every page: "HockeyOnline: U13, Spiel 3 laden?" (state.cup_call).
// "Laden" is the normal cup load with all its questions; "Nein" or no answer changes nothing. The call itself never touches the
// board, the clock or the horn. Its strip is in the same flow as the others (never over START, the horn or the clock); while it
// shows, the title line makes room for it; the red strip of AC17 stays. Several strips at once share one line on a panel or a tablet
// (.cup-strips.many in cup.css): the texts take two lines at most, the keys stay whole, the red strip becomes its sign and its key.
// #550: a U11 slot on the board has its fields on the Spiel page instead of home and guest (fieldScores, game.js): a row per field
// with both teams, a -/+ per side and the score. Each tap is one call per field and side with a request id of its own
// (POST /api/cup/fields/{field}/score, api_cup_results.py); the score comes back with the state (state.cup.results). The board
// shows only the time. The strip then has no field list and no "Ergebnisse" key: the results are sent from the cup page.
// #554 AC4: each row says where its score comes from, "Handy" (the scorer phone at HockeyOnline, 9.15 cup-live) or "Panel" (by hand),
// and a line over the rows says whether the phone scores come in (state.cup_live.phase): live, off, HockeyOnline out of reach, the
// clock signed out or not signed in, or nothing asked now (``idle``: the cup tile off). Then the operator counts by hand with -/+.
import {$, api, confirmDialog, h, hasKey, isOperator, lang, onState, setState, state, t, toast, txt, ui} from './core.js';
import {errorText} from './cup-archive.js';
import {crest, cupName, cupTeams, fetchCup, fieldRows, loadGame} from './cup.js';
import {requestId, resultsKey} from './cup-results.js';
import {onPenaltyDialog} from './dialogs.js';
import {hoSheet} from './ho.js';
import {icon} from './icons.js';

const LAST_S = 120;
const SIDES = ['home', 'away'];
const RETRY_MS = 400;          // the wait before a tap whose answer was lost goes once more

/** #550: the game on the board is a U11 slot of the cup with its games on the fields. */
export const u11Game = s => !!(s?.cup && s.time_only && s.cup.games?.length);

const why = code => t(hasKey('cup.res.why.' + code) ? 'cup.res.why.' + code : 'cup.res.why.other');

/** The fields of the U11 slot on the board, a row each: "Feld 1", both teams with crest and short name, a -/+ per side and the score.
 * A slot with fewer games (11:27: game 28 alone) has only its rows. Built once per slot, changed in place. */
export function fieldScores() {
  const list = h('div.u11-list');
  const live = h('p.u11-live', {role: 'status', hidden: true});
  const el = h('section.u11-fields', live, list);
  let key = '', rows = new Map();
  // one request id per tap; a network error sends the same tap once more with it (the server counts it once), then the error shows
  const tap = (g, side, delta) => api(`/api/cup/fields/${encodeURIComponent(g.rink)}/score`, {side, delta, request_id: requestId(), game: g.id},
    {allow: [404, 409], retry: RETRY_MS})
    .catch(e => { if (e?.status === 404 || e?.status === 409) toast(why(e.detail?.code), 'bad'); });
  function row(g) {
    const parts = {};
    const side = which => {
      const {team, source} = g[which];
      const short = team ? team.short : txt(source), full = team ? team.name : txt(source);
      const step = d => h('button.btn.u11-step' + (d > 0 ? '.u11-plus' : '.u11-minus'), {type: 'button', 'aria-label': t(d < 0 ? 'cup.res.less' : 'cup.res.more', {team: full}),
        onclick: e => { e.currentTarget.blur(); tap(g, which, d); }}, icon(d < 0 ? 'minus' : 'plus', 30));
      const n = h('output.u11-n', '0'), minus = step(-1), plus = step(1);
      parts[which] = {n, minus, plus};
      return h('div.u11-side.u11-' + which, h('span.u11-team', team ? crest(team) : null, h('span.u11-name', {title: full}, short)), h('div.u11-count', minus, n, plus));
    };
    const src = h('span.u11-src', {hidden: true});
    const box = h('div.u11-field', {dataset: {game: g.id, field: g.rink}}, h('span.u11-rink', t('cup.field', {n: g.rink})), side('home'), h('span.u11-colon', ':'), side('away'), src);
    return {el: box, set(r) {
      const locked = !!r && (r.phase === 'sending' || r.phase === 'other');      // on its way to HockeyOnline, or somebody else's result
      for (const s of SIDES) {
        const v = r ? r[s] : 0;
        if (parts[s].n.textContent !== String(v)) parts[s].n.textContent = String(v);
        parts[s].minus.disabled = locked || v <= 0;
        parts[s].plus.disabled = locked;
      }
      box.dataset.phase = r?.phase || 'open';
      box.dataset.source = r?.source || '';                       // "ho": the score of the scorer phones at HockeyOnline (#550 AC6)
      const from = r?.source === 'ho' || r?.source === 'panel' ? r.source : '';
      src.hidden = !from;                                         // #554 AC4: "Handy" or "Panel", nothing before the first goal
      if (from && src.textContent !== t('cup.live.src.' + from)) {
        src.textContent = t('cup.live.src.' + from);
        src.title = t('cup.live.src.' + from + 'Title');
      }
    }};
  }
  return {el, update(s) {
    const games = u11Game(s) ? s.cup.games : [];
    const k = JSON.stringify([lang, games]);
    if (k !== key) {
      key = k;
      rows = new Map(games.map(g => [g.id, row(g)]));
      list.replaceChildren(...[...rows.values()].map(r => r.el));
      el.dataset.fields = String(games.length);
    }
    const by = new Map((s?.cup?.results || []).map(r => [r.id, r]));
    for (const [id, r] of rows) r.set(by.get(id));
    const phase = u11Game(s) ? s.cup_live?.phase : null;          // #554 AC4: whether the phone scores come in
    live.hidden = !phase;
    if (phase) {
      const text = t(hasKey('cup.live.' + phase) ? 'cup.live.' + phase : 'cup.live.offline');
      if (live.textContent !== text) live.textContent = text;
      live.dataset.phase = phase;
    }
  }};
}

/** In the penalty dialog of a U13, U15 or U20 game while the clock runs: "Uhr bei Strafen anhalten". These classes play with running
 * time and stop it for a penalty; entering one never stops it, the operator does. One line in the dialog's head, so no key is covered. */
function penaltyStopHint(box) {
  const el = h('p.cup-pen-hint', {role: 'status', hidden: true}, icon('stopwatch', 22), h('span', t('cup.penaltyStop')));
  box.querySelector('.dialog-header h2').after(el);
  const sync = s => { el.hidden = !(s?.cup?.penalty_stop && s.clock.running); };
  sync(state);
  return onState(sync);      // ended with the dialog
}

export function mountCupGame() {
  onPenaltyDialog(penaltyStopHint);
  let route = 'game', dismissed = null;
  const key = s => `${s.cup.slot}:${s.cup.epoch}`;

  // the texts are set in sync(): this runs at module load, before the translations are there (and they follow a language change)
  const text = h('span.cup-reminder-text');
  const dismissText = h('span.cup-dismiss-text');      // in a line shared with other strips the key shows an x (cup.css), its name stays
  const dismiss = h('button.btn.cup-dismiss', {onclick: () => { if (state?.cup) { dismissed = key(state); sync(state); } }}, dismissText, h('span.cup-dismiss-x', {'aria-hidden': 'true'}, '\u00d7'));
  const reminder = h('div.cup-reminder', {role: 'status', hidden: true}, icon('clock', 26), text, dismiss);

  let loading = false;
  const nextGame = async () => {
    const from = state?.cup;         // the game that is over names the next one: a second tap wants the same game, never the one after it
    if (loading || !from) return;
    loading = nextBtn.disabled = true;
    try {
      const v = from.next ? await fetchCup() : null;      // the one GET before the next game
      const div = v?.divisions?.find(d => d.id === from.division);
      const slot = div?.slots.find(s => s.id === from.next);
      if (!slot) { ui.navigate('#cup'); return; }         // none left: the cup page
      await loadGame(div, slot);
    } finally { loading = nextBtn.disabled = false; }
  };
  const shootout = async () => {
    if (!(await confirmDialog(t('game.shootoutConfirm')))) return;
    try { setState(await api('/api/game/shootout', {})); } catch { /* toast shown */ }
  };
  const nextBtn = h('button.btn.btn-large.cup-next', {onclick: nextGame});
  const tieBtn = h('button.btn.btn-large.btn-primary.cup-tie', {onclick: shootout});
  const sheet = h('p.cup-sheet-hint');
  const bar = h('div.cup-final', {hidden: true}, sheet, tieBtn, nextBtn);
  const name = h('strong'), teams = h('span');
  const title = h('p.cup-title', {hidden: true}, name, ' ', teams);     // the game only: the link's state is in the HockeyOnline key (ho.js)
  const warnText = h('span.cup-link-warn-text');
  const warnCode = h('button.btn.cup-code', {type: 'button', onclick: e => { e.currentTarget.blur(); hoSheet(); }});
  const warn = h('div.cup-link-warn', {role: 'alert', hidden: true}, icon('unlink', 26), warnText, warnCode);
  const onFields = h('span.cup-on-fields'), timeOnly = h('span.cup-time-only');
  const scores = resultsKey('button.btn.cup-res-key');      // #476: the scores of the three games, their results and codes, one tap away
  const fields = h('div.cup-u11', {hidden: true}, onFields, timeOnly, scores.el);
  let calling = false;
  const callText = h('span.cup-call-text');
  const callTeams = h('span.cup-call-teams');
  const callLoad = async () => {
    const c = state?.cup_call;
    if (calling || !c) return;
    calling = callYes.disabled = callNo.disabled = true;
    try {
      const v = await fetchCup();
      const div = v?.divisions?.find(d => d.id === c.division);
      const slot = div?.slots.find(x => x.id === c.slot);
      // every question of a load; the call's teams where they differ from this copy of the plan; the server answers it once loaded
      if (div && slot) await loadGame(div, slot, c.pick || {});
    } finally { calling = callYes.disabled = callNo.disabled = false; }
  };
  const callDecline = async () => {
    const c = state?.cup_call;
    if (calling || !c) return;
    calling = true;
    try { setState(await api('/api/cup/call', {id: c.id, answer: 'declined'}, {allow: [404], quiet: true})); }
    catch (e) { if (e.status !== 404) toast(t('cup.call.failed'), 'bad'); }   // 404: the call is gone already
    finally { calling = false; }
  };
  const callYes = h('button.btn.btn-primary.cup-call-yes', {type: 'button', onclick: callLoad});
  const callNo = h('button.btn.cup-call-no', {type: 'button', onclick: callDecline});
  const call = h('div.cup-call', {role: 'alert', hidden: true}, icon('clock', 26), h('span.cup-call-words', callText, ' ', callTeams), callYes, callNo);
  const saveText = h('span.cup-arch-error-text');
  const saveError = h('p.cup-arch-error', {role: 'alert', hidden: true}, saveText);      // AC22: saving the cup games failed; the game goes on
  const strips = h('div.cup-strips', call, title, fields, warn, reminder, bar, saveError);
  const view = $('#view');

  function sync(s) {
    const show = isOperator() && route === 'game' && !!s?.cup;
    const c = show ? s.cup : null;
    if (c) {
      text.textContent = t('cup.reminder'); dismissText.textContent = t('cup.reminder.dismiss'); dismiss.setAttribute('aria-label', dismissText.textContent);
      nextBtn.textContent = t('cup.nextGame'); tieBtn.textContent = t('cup.tieShootout'); sheet.textContent = t('cup.sheetShootout');
    }
    title.hidden = !s?.pregame?.active || !c;
    if (c) { name.textContent = cupName(c) + (c.nos.length === 1 ? ':' : ''); teams.textContent = cupTeams(s); }
    const l = c?.link;
    if (l) { warnCode.textContent = t('cup.link.code'); warnText.textContent = t('cup.link.warn'); }
    warn.hidden = !(l && l.warn && s.phase !== 'final');
    const k = isOperator() ? s?.cup_call : null;          // on every page
    call.hidden = !k;
    if (k) {
      const what = `${k.division_name}, ${t(k.nos.length === 1 ? 'cup.call.game' : 'cup.call.games', {nos: k.nos.join(', ')})}`;
      callText.textContent = t('cup.call.ask', {what});
      const g = k.games.length === 1 ? k.games[0] : null;
      const home = k.teams?.home?.name || g?.home?.team?.name, away = k.teams?.away?.name || g?.away?.team?.name;
      callTeams.textContent = k.time_only ? t('cup.timeOnly') : home && away ? `${home} : ${away}` : '';
      callYes.textContent = t('cup.call.load'); callNo.textContent = t('cup.call.no');
      title.hidden = true;                                // room for the question; the red strip stays (AC17)
    }
    // time only: also after "Neues Spiel" from a U11 slot, which has no cup game any more, only its rule. With the slot on the board
    // its fields are rows of the page (#550), so the strip has no field list and no key "Ergebnisse" (AC3).
    fields.hidden = !(isOperator() && route === 'game' && s?.time_only) || (u11Game(s) && !s.pregame?.active);
    const games = fields.hidden ? '' : JSON.stringify([lang, c?.games || null]);
    if (games && fields.dataset.games !== games) {
      fields.dataset.games = games;
      onFields.replaceChildren(...(c ? fieldRows(c) : []));
      timeOnly.textContent = t('cup.timeOnly');
    }
    if (!fields.hidden) { scores.sync(s); if (u11Game(s)) scores.el.hidden = true; }
    const left = c ? s.clock.period_length - s.clock.elapsed : Infinity;
    reminder.hidden = !(c && c.effective_end && s.phase === 'game' && !s.pregame?.active && s.clock.elapsed > 0 && left <= LAST_S && dismissed !== key(s));
    const end = !!c && s.phase === 'final';
    const tie = end && s.final_reason === 'period_end' && !!s.tied && c.shootout === 'panel';
    bar.hidden = !end;
    tieBtn.hidden = !tie;
    sheet.hidden = !(end && c.shootout === 'sheet');
    nextBtn.classList.toggle('btn-primary', !tie);
    const err = isOperator() && route === 'game' ? s?.cup_archive?.error : null;
    saveError.hidden = !err;
    if (err) saveText.textContent = errorText(err);
    const shown = [call, title, fields, warn, reminder, bar, saveError].filter(x => !x.hidden).length;
    if (shown) {      // renderPage() empties #view: the strips come back with the next sync
      if (strips.parentNode !== view) view.prepend(strips);
      view.classList.add('has-cup');
      // more than one: on a panel or a tablet they share one line (cup.css), so the page keeps the room of one strip
      strips.classList.toggle('many', shown > 1);
    } else {
      strips.remove();
      view.classList.remove('has-cup');
    }
  }
  onState(sync);
  sync(state);
  return {route(name) { route = name; sync(state); }};
}
