// The results of the U11 at the Celtics Cup (#476): the page #cup/results with the score of each of the three games of a slot, the key that
// sends a result to HockeyOnline, its correction, and the QR code of a game on demand. The server side is stadionuhr/api_cup_results.py.
// The clock, the horn and the board have no part in it: the scores are notes of the operator until "Senden" is confirmed, and "gespeichert" stands
// here only once HockeyOnline said so. A game's row is built once and changed in place, so that a quick second tap never misses its key.
// The address of a code is fetched when the operator asks, drawn, and forgotten: it is in no state, no log and no storage.
import {api, confirmDialog, h, hasKey, onState, openDialog, state, t, toast, txt, ui} from './core.js';
import {clockText, crest, dayText, refreshCup} from './cup.js';
import {icon} from './icons.js';
import {encode, toSvg} from './qr.js';

const FEED_MS = 60 * 1000;      // while the page is open: the public plan, for the teams of the placement games and what the site shows
const CODE_MS = 120 * 1000;     // a code left open closes by itself
const SIDES = ['home', 'away'];

const why = (code, p) => t(hasKey('cup.res.why.' + code) ? 'cup.res.why.' + code : 'cup.res.why.other', p);
const reason = x => why(x.code === 'too_early' && !x.opens_at ? 'too_early_open' : x.code, {time: x.opens_at ? clockText(x.opens_at) : ''});
const pair = p => `${p.home}:${p.away}`;
const resultText = r => pair(r.score) + (r.shootout ? ' ' + t('cup.so', r.shootout) : '');
const sideName = (g, s, long = false) => (g[s].team ? g[s].team[long ? 'name' : 'short'] : txt(g[s].source));
const same = (a, b) => a.home === b.home && a.away === b.away;

/** A request id of its own for every tap on a score (8 to 64 of A-Za-z0-9_-, #550): a call sent twice counts once. getRandomValues
 * also works in a page that is not a secure context (a tablet on http://192.168.x.y), randomUUID does not. */
export const requestId = () => 'p' + Array.from(crypto.getRandomValues(new Uint8Array(12)), b => b.toString(16).padStart(2, '0')).join('');

/** The key to this page with the number of results still to send (``state.cup_results``). */
export function resultsKey(spec = 'button.btn.cup-res-key', {always = false} = {}) {
  const el = h(spec, {type: 'button', onclick: e => { e.currentTarget.blur(); ui.navigate('#cup/results'); }});
  const sync = s => {
    const r = s?.cup_results;
    el.hidden = !r && !always;
    el.textContent = r?.open ? t('cup.res.keyOpen', {n: r.open}) : t('cup.res.key');
    el.classList.toggle('btn-primary', !!r?.open);
  };
  if (state) sync(state);      // cup-game.js makes its key at module load, before the texts and the first state are there
  return {el, sync};
}

/** One sentence or two about where a result stands. "gespeichert" only for a result HockeyOnline confirmed. */
function statusText(g, slot, fixing) {
  const problem = g.problem ? reason(g.problem) + ' ' : '';
  if (g.phase === 'sending') {
    if (!g.wait) return t(g.maybe ? 'cup.res.unclear' : 'cup.res.sending');
    return `${reason(g.wait)} ${t(g.maybe ? 'cup.res.unclear' : 'cup.res.waiting')}`;
  }
  if (g.phase === 'other') return g.other ? t('cup.res.otherWith', {result: resultText(g.other)}) : t('cup.res.other');
  if (g.phase === 'changed') return problem + t('cup.res.changed', {result: resultText(g.sent)});
  if (g.phase === 'sent') return t('cup.res.sent', {result: resultText(g.sent)}) + (g.public ? ' ' + t('cup.res.public', {result: resultText(g.public)}) : '') + (fixing ? ' ' + t('cup.res.fixing') : '');
  if (g.problem) return g.problem.code === 'gave_up' ? problem : problem + t('cup.res.notSent');
  if (slot.running) return '';
  if (!g.over) return g.score.home || g.score.away ? t('cup.res.notOver') : '';      // a result goes only for a game that was played
  return g.played || g.score.home || g.score.away ? t('cup.res.open') : '';
}

/** The row of one game: built once, ``update`` sets what it shows. ``act``: {post, code}. */
function gameRow(act) {
  let g = null, slot = null, fixing = false;
  const step = (side, delta, shootout) => h('button.btn.cup-res-step', {onclick: () => act.post('score', {game: g.id, side, delta, request_id: requestId(), ...(shootout ? {shootout: true} : {})})}, icon(delta < 0 ? 'minus' : 'plus', 24));
  const counter = (side, shootout) => {
    const minus = step(side, -1, shootout), plus = step(side, 1, shootout), n = h('strong.cup-res-n');
    return {el: h('span.cup-res-count', {dataset: {side}}, minus, n, plus), set(value, name, edit) {
      n.textContent = String(value);
      minus.hidden = plus.hidden = !edit;
      minus.disabled = value === 0;
      minus.setAttribute('aria-label', t('cup.res.less', {team: name}));
      plus.setAttribute('aria-label', t('cup.res.more', {team: name}));
    }};
  };
  const rink = h('span.cup-rink'), no = h('span.cup-res-no');
  const names = {}, score = {}, so = {};
  for (const s of SIDES) { names[s] = h('span.cup-res-team.cup-res-' + s); score[s] = counter(s, false); so[s] = counter(s, true); }
  const soName = {home: h('span.cup-res-so-name'), away: h('span.cup-res-so-name')};
  const soLine = h('div.cup-res-so', h('span.cup-res-so-label', t('cup.res.shootout')), soName.home, so.home.el, h('span.cup-res-colon', ':'), so.away.el, soName.away);
  const code = h('button.btn.cup-res-code', {onclick: () => act.code(g)}, icon('qr', 22), h('span', t('cup.res.code')));
  const status = h('p.cup-res-status', {role: 'status'});
  const send = h('button.btn.btn-primary.cup-res-send', {onclick: () => ask()});
  const fix = h('button.btn.cup-res-fix', {onclick: () => { fixing = true; paint(); }}, t('cup.res.fix'));
  const cancel = h('button.btn.cup-res-cancel', {onclick: () => act.post('cancel', {game: g.id})}, t('cup.res.cancel'));
  const foot = h('div.cup-res-foot', status, cancel, fix, send);
  const el = h('div.cup-res', h('div.cup-res-main', h('span.cup-res-where', rink, no), names.home, score.home.el, h('span.cup-res-colon', ':'), score.away.el, names.away, code), soLine, foot);

  const level = () => g.by_shootout && g.score.home === g.score.away;      // the plan's decidedByShootout, as HockeyOnline has it
  async function ask() {
    const now = g, shootout = level() ? now.shootout : null;
    if (SIDES.some(s => !now[s].team)) return toast(why('teams_open'), 'bad');
    if (level() && (!shootout || shootout.home === shootout.away)) return toast(why('no_winner'), 'bad');
    const words = {home: sideName(now, 'home', true), away: sideName(now, 'away', true), result: resultText({score: now.score, shootout}), old: now.sent ? resultText(now.sent) : ''};
    if (!(await confirmDialog(t(now.sent ? 'cup.res.askFix' : 'cup.res.ask', words), {ok: t(now.sent ? 'cup.res.sendFix' : 'cup.res.send')}))) return;
    // the server compares this with what it holds: what goes out is what was confirmed
    const ok = await act.post('send', {game: now.id, ...now.score, teams: {home: now.home.team.id, away: now.away.team.id}, ...(shootout ? {shootout} : {})});
    if (ok) { fixing = false; paint(); }
  }
  function paint() {
    const edit = g.phase === 'open' || g.phase === 'changed' || (g.phase === 'sent' && fixing);
    const shown = g.phase === 'other' && g.other ? g.other : g;
    el.dataset.game = g.id; el.dataset.phase = g.phase;
    rink.textContent = t('cup.field', {n: g.rink}); no.textContent = g.label ? txt(g.label) : t('cup.res.no', {no: g.no});
    for (const s of SIDES) {
      const key = g[s].team?.id || sideName(g, s);
      if (names[s].dataset.team !== key) {
        names[s].dataset.team = key;
        names[s].replaceChildren(...(g[s].team ? [crest(g[s].team)] : []), h('span.cup-name', {title: sideName(g, s, true)}, sideName(g, s)));
      }
      score[s].set(shown.score[s], sideName(g, s, true), edit);
      so[s].set(shown.shootout?.[s] ?? 0, sideName(g, s, true), edit);
      soName[s].textContent = sideName(g, s);
    }
    soLine.hidden = !(level() && edit) && !shown.shootout;
    const text = statusText(g, slot, fixing);
    if (status.textContent !== text) status.textContent = text;
    status.classList.toggle('is-bad', !!g.problem || (g.phase === 'sending' && !!g.wait));
    status.classList.toggle('is-ok', g.phase === 'sent');
    const counted = g.played || g.score.home || g.score.away;
    send.hidden = slot.running || !g.over || !(g.phase === 'changed' || (g.phase === 'open' && counted));
    send.textContent = t(g.sent ? 'cup.res.sendFix' : 'cup.res.send');
    fix.hidden = g.phase !== 'sent' || fixing;
    cancel.hidden = g.phase !== 'sending' || g.maybe || !g.wait;
    foot.hidden = !text && send.hidden && fix.hidden && cancel.hidden;
  }
  return {el, update(game, of) { g = game; slot = of; paint(); }};
}

// ---- the QR code -------------------------------------------------------------------------------------------------------
/** The code of one game, asked for by a tap: field, teams and time beside it. Closes on a tap, after two minutes and with the page. */
function codeDialog(g) {
  let open = true, timer = null;
  const box = h('div.cup-code-box', h('p.muted', {role: 'status'}, t('cup.res.codeWait')));
  const dlg = openDialog({
    title: t('cup.res.codeTitle', {n: g.rink, game: g.label ? txt(g.label) : t('cup.res.no', {no: g.no})}), className: 'cup-code-dialog',
    onClose: () => { open = false; clearTimeout(timer); box.replaceChildren(); },
    body: (el, close) => el.append(box, h('div.dialog-actions', h('button.btn.btn-large.btn-blue', {onclick: () => close()}, t('common.close')))),
  });
  timer = setTimeout(() => dlg.close(), CODE_MS);
  api('/api/cup/results/code', {game: g.id}, {quiet: true, allow: [404, 409]}).then(c => {
    if (!open) return;
    const note = c.final ? 'cup.res.codeFinal' : c.window === 'early' ? 'cup.res.codeEarly' : c.window === 'late' ? 'cup.res.codeLate' : 'cup.res.codeHint';
    box.replaceChildren(
      h('div.cup-code-qr', {role: 'img', 'aria-label': t('cup.res.code'), html: toSvg(encode(c.url, {ecl: 'M'}))}),
      h('div.cup-code-text',
        h('p.cup-code-teams', h('strong', sideName(c, 'home', true)), h('span.muted', t('cup.vs')), h('strong', sideName(c, 'away', true))),
        h('p.cup-code-time', t('cup.res.codeTime', {n: c.rink, start: c.start, end: c.end})),      // "07:50": the plan's time as HockeyOnline has it now
        h('p', t(note, {time: clockText(c.opens_at)})),
        c.stale ? h('p.muted', t('cup.res.codeStale')) : null));
  }, e => {
    if (open) box.replaceChildren(h('p.cup-code-none', {role: 'alert'}, `${e.status ? why(e.detail?.code) : t('err.network')} ${t('cup.res.codeNone')}`));
  });
  return dlg;
}

// ---- the page --------------------------------------------------------------------------------------------------------------
export function resultsPage(view) {
  let gone = false, data = null, all = false, code = null, feed = null, chain = Promise.resolve(), seen = '';
  const rows = new Map(), heads = new Map(), kept = new Set();      // kept: a slot shown once stays while the page is open, also when its last result is stored
  const back = h('button.btn.cup-back', {'aria-label': t('common.back'), title: t('common.back'), onclick: () => ui.navigate(data?.slots.some(s => s.on_board) ? '#game' : '#cup/u11')}, icon('back'));
  const notes = h('div.cup-res-notes'), list = h('div.cup-res-slots');
  const more = h('button.btn.cup-res-all', {hidden: true, onclick: () => { all = !all; paint(); }});
  view.append(h('div.page.page-scroll.page-cup.page-cup-results', h('header.page-head', back, h('h1', t('cup.res.title'))), notes, list, more));

  // one request after the other: the answers, each with all scores, are applied in the order of the taps
  const run = fn => (chain = chain.then(async () => {
    try { const v = await fn(); if (!gone && v?.slots) { data = v; paint(); } return true; }
    catch (e) { return e; }
  }));
  const load = () => run(() => api('/api/cup/results', undefined, {quiet: true}));
  const act = {
    async post(what, body) {
      const r = await run(() => api('/api/cup/results/' + what, body, {allow: [404, 409]}));
      if (r === true) return true;
      if ([404, 409].includes(r.status)) toast(why(r.detail?.code), 'bad');      // the others were shown by api()
      load();
      return false;
    },
    code(g) { code = codeDialog(g); },
  };

  function slotEl(s) {
    let x = heads.get(s.id);
    if (!x) {
      const title = h('h2'), note = h('span.muted.cup-res-note'), games = h('div.cup-res-games');
      x = {el: h('section.cup-res-slot', {dataset: {slot: s.id}}, h('header.cup-res-head', title, note), games), title, note};
      for (const g of s.games) { const row = gameRow(act); rows.set(g.id, row); games.append(row.el); }
      heads.set(s.id, x);
    }
    x.title.textContent = s.on_board ? t('cup.res.onBoard', {time: s.start}) : `${dayText(s.date)} ${s.start}`;
    x.note.textContent = s.running ? t('cup.res.running') : '';
    for (const g of s.games) rows.get(g.id)?.update(g, s);
    return x.el;
  }
  function paint() {
    const todo = s => s.games.some(g => g.played && ['open', 'sending', 'changed'].includes(g.phase));
    for (const s of data.slots) if (s.on_board || todo(s)) kept.add(s.id);
    const first = data.slots.filter(s => s.on_board), then = data.slots.filter(s => !s.on_board && kept.has(s.id));
    const rest = data.slots.filter(s => !s.on_board && !kept.has(s.id));
    const show = [...first, ...then, ...(all || !(first.length + then.length) ? rest : [])].map(slotEl);
    if (show.length !== list.children.length || show.some((el, i) => list.children[i] !== el)) list.replaceChildren(...show);
    more.hidden = !(first.length + then.length) || !rest.length;
    more.textContent = t(all ? 'cup.res.less.games' : 'cup.res.all');
    const lines = [data.enrolled ? null : why('not_enrolled'), data.error ? t('cup.res.card') : null].filter(Boolean);
    if (notes.dataset.lines !== lines.join()) { notes.dataset.lines = lines.join(); notes.replaceChildren(...lines.map(x => h('p.cup-res-warn', {role: 'alert'}, x))); }
  }
  // the server says when something changed (``rev``); the slot, the start and the end of the game change what can be sent
  const key = s => JSON.stringify([s?.cup_results, s?.cup?.slot, s?.phase, (s?.clock?.elapsed || 0) > 0]);
  const off = onState(s => { const k = key(s); if (k !== seen) { seen = k; load(); } });
  seen = key(state);
  load();
  const readFeed = () => refreshCup().then(() => { if (!gone) load(); });
  readFeed();
  feed = setInterval(readFeed, FEED_MS);
  return {destroy() { gone = true; off(); clearInterval(feed); code?.close(); }};
}
