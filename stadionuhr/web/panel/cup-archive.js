// Celtics Cup 2026 (#394 AC22): the games played on this clock, kept by the server (stadionuhr/cuparchive.py). The cup page lists them
// per class; one tap shows a game's goals, penalties, time-outs and period marks in order, to type them into a scoresheet by hand;
// downloads as CSV and JSON per game and for the whole tournament. Deleting is in the Admin area only (``archiveAdmin``), after a question.
import {api, confirmDialog, h, hasKey, isAdmin, openDialog, t, toast, txt} from './core.js';

const STATUS = ['open', 'finished', 'aborted', 'interrupted', 'discarded'];

/** GET /api/cup/archive, quiet: null when it fails. */
export async function fetchArchive() {
  try { return await api('/api/cup/archive', undefined, {quiet: true}); } catch { return null; }
}

const name = g => {
  const nos = g.nos || [];
  const base = t(nos.length > 1 ? 'cup.name.more' : 'cup.name.one', {division: g.division_name, no: nos.join(', ')});
  return g.label && nos.length === 1 ? `${base}, ${txt(g.label)}` : base;
};
const teamText = (g, side) => g.teams?.[side]?.short || g.teams?.[side]?.name || '';
const statusText = s => t('cup.archive.status.' + (STATUS.includes(s) ? s : 'open'));
const scoreText = g => {
  const so = g.shootout ? ' ' + t('cup.archive.so', {home: g.shootout.home.filter(Boolean).length, guest: g.shootout.guest.filter(Boolean).length}) : '';
  return `${g.score?.home ?? 0}:${g.score?.guest ?? 0}${so}`;
};
// the U11 (#508): the scores counted on the panel, one line per game of the slot, and what became of each result at HockeyOnline
const resultText = r => `${r.score.home}:${r.score.away}` + (r.shootout ? ' ' + t('cup.archive.so', {home: r.shootout.home, guest: r.shootout.away}) : '');
const why = code => t(hasKey('cup.res.why.' + code) ? 'cup.res.why.' + code : 'cup.res.why.other');
function sendText(g) {
  if (g.state === 'refused') {
    const no = t('cup.archive.send.refused', {why: why(g.reason === 'too_early' ? 'too_early_open' : g.reason)}) + (g.other ? ` (${resultText(g.other)})` : '');
    return g.sent ? `${t('cup.archive.send.sentAs', {result: resultText(g.sent)})}, ${no}` : no;
  }
  const state = g.state === 'changed' ? t('cup.archive.send.changed', {result: resultText(g.sent)})
    : t('cup.archive.send.' + (['sending', 'sent'].includes(g.state) ? g.state : 'open'));
  return g.reason === 'gave_up' ? why('gave_up') : state;
}
const countedGames = g => h('span.cup-arch-u11', g.u11.map(x => h('div.cup-arch-u11-game',
  h('span', `${t('cup.res.no', {no: x.no})}: ${x.home.short} ${resultText(x)} ${x.away.short}`), ' · ', h('span.cup-arch-u11-send', sendText(x)))));
/** What a saved game shows for its teams and score: the U11 the counted scores, without any "time only". */
const teamsLine = (g, home, guest) => (g.u11 ? countedGames(g) : g.time_only ? t('cup.archive.timeOnly') : `${home} ${scoreText(g)} ${guest}`);
const download = (href, label) => h('a.btn.cup-arch-dl', {href, download: ''}, label);
export const errorText = e => (e ? t('cup.archive.error.' + (['write', 'full', 'truncated'].includes(e) ? e : 'write')) : '');

/** One row of the list: "U13, Spiel 1  ESVT 2:1 EVP  beendet". */
function gameRow(g) {
  const teams = teamsLine(g, teamText(g, 'home'), teamText(g, 'guest'));
  return h('button.cup-arch-row', {dataset: {key: g.key}, onclick: () => openGame(g.key)},
    h('strong.cup-arch-name', name(g)), h('span.cup-arch-teams', teams), h('span.cup-arch-status.is-' + g.status, statusText(g.status)));
}

/** The section of the cup page: the games played per class, and the downloads of the whole tournament. */
export function archiveSection() {
  const body = h('div.cup-arch-body');
  const el = h('section.cup-arch', h('h2', t('cup.archive.title')), body);
  const render = v => {
    if (!v) return;
    const by = {};
    for (const g of v.games) (by[g.division] ||= []).push(g);
    const groups = ['u13', 'u20', 'u11', 'u15'].filter(d => by[d]).map(d => h('div.cup-arch-class', {dataset: {division: d}},
      h('h3', by[d][0].division_name), ...by[d].map(gameRow)));
    body.replaceChildren(
      v.error ? h('p.cup-arch-error', {role: 'alert'}, errorText(v.error)) : '',
      ...(groups.length ? groups : [h('p.muted', t('cup.archive.none'))]),
      v.games.length ? h('div.cup-arch-all', h('span', t('cup.archive.all')),
        download('/api/cup/archive/all.csv', 'CSV'), download('/api/cup/archive/all.json', 'JSON')) : '');
  };
  return {el, refresh: async () => render(await fetchArchive())};
}

const kindText = r => {
  if (r.type === 'game.start') return t('cup.archive.kind.gameStart');
  if (r.type === 'period.start') return t('cup.archive.kind.periodStart', {n: r.period});
  if (r.type === 'period.end') return t('cup.archive.kind.periodEnd', {n: r.period});
  if (r.kind === 'penalty') return t('cup.archive.kind.penalty', {m: r.minutes ?? ''});
  return t('cup.archive.kind.' + (['goal', 'timeout', 'goalie', 'end'].includes(r.kind) ? r.kind : 'goal'));
};

/** A game's rows in order: time of the period, what, which team, the number as entered; downloads of this game. */
export async function openGame(key) {
  let g;
  try { g = await api('/api/cup/archive/' + encodeURIComponent(key), undefined, {quiet: true}); } catch { toast(t('err.network'), 'bad'); return; }
  const teams = {home: g.teams?.home?.name || t('cup.side.home'), guest: g.teams?.guest?.name || t('cup.side.guest')};
  const rows = g.rows.map(r => h('li.cup-arch-line' + (r.kind === 'period' || r.kind === 'end' ? '.is-mark' : ''),
    h('span.cup-arch-clock', r.clock), h('span.cup-arch-what', kindText(r)),
    h('span.cup-arch-team', r.team ? teams[r.team] : ''),
    h('span.cup-arch-no', r.number != null ? '#' + r.number + (r.assists?.length ? ` (${r.assists.map(a => '#' + a).join(', ')})` : '') : ''),
    h('span.cup-arch-score', r.score || '')));
  const periods = (g.by_period || []).map(p => `${p.home}:${p.guest}`).join(', ');
  openDialog({title: name(g), className: 'dialog-wide cup-arch-dialog', body: el => el.append(
    h('p.cup-arch-head', h('strong', teamsLine(g, teams.home, teams.guest)),
      ' ', h('span.cup-arch-status.is-' + g.status, statusText(g.status)), periods && g.by_period.length > 1 ? ` (${periods})` : ''),
    rows.length ? h('ol.cup-arch-lines', rows) : h('p.muted', t('cup.archive.empty')),
    h('div.dialog-actions', download(`/api/cup/archive/${encodeURIComponent(key)}.csv`, 'CSV'), download(`/api/cup/archive/${encodeURIComponent(key)}.json`, 'JSON')))});
}

/** The part of the Admin card: how many games, each one to open, the downloads and the deleting, each after a question. */
export function archiveAdmin() {
  const list = h('div.cup-arch-admin-list');
  const head = h('p.cup-arch-admin-head');
  const el = h('div.cup-arch-admin', h('h3', t('cup.archive.title')), head, list);
  const render = v => {
    if (!v) return;
    head.replaceChildren(t('cup.archive.count', {n: v.games.length}), ' ', ...(v.games.length ? [download('/api/cup/archive/all.csv', 'CSV'), download('/api/cup/archive/all.json', 'JSON')] : []));
    // the name opens the game as on the cup page: from 31.12. the start page has no cup tile any more, the games stay readable here
    list.replaceChildren(...v.games.map(g => h('div.cup-arch-admin-row',
      h('button.cup-arch-open', {onclick: () => openGame(g.key)}, `${name(g)}: `, teamsLine(g, teamText(g, 'home'), teamText(g, 'guest'))),
      h('button.btn.btn-danger', {disabled: !isAdmin(), onclick: async () => {
        if (!(await confirmDialog(t('cup.archive.deleteConfirm', {name: name(g)}), {danger: true, ok: t('cup.archive.delete')}))) return;
        try { render(await api('/api/cup/archive/' + encodeURIComponent(g.key), undefined, {method: 'DELETE'})); } catch { /* toast shown */ }
      }}, t('cup.archive.delete')))));
  };
  fetchArchive().then(render);
  return el;
}
