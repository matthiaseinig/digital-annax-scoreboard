// Play-by-play: the game's events as square tiles on both sides of a central time line (the look of
// hockey-online's play-by-play, reimplemented here; styles in pbp.css). A reusable component: it fills the width of whatever
// container it is put in (container queries, so a ~400 px centre column and the full Verlauf page both work).
//
//   const pbp = pbpList({compact: false, newestFirst: true, onRow: row => ...});
//   container.append(pbp.el);
//   pbp.set(rows, state);      // rows: GET /api/history rows; state: the board state (short names)
//   pbp.setNewestFirst(false); // the order; the next set() repaints and jumps to the newest event
//
// Options: ``compact`` read-only and tight (no row buttons, only the main line); ``newestFirst`` newest event on top (default)
// or at the bottom; ``onRow(row)`` makes the local rows buttons (ignored in compact mode unless ``tapCompact``: the Spiel
// page's centre column is compact and still opens the edit sheet, #269). ``actions`` {edit(row), del(row)}: a tap on a local row opens
// Edit and Delete over it, as hockey-online's list does (#279). The list scrolls itself. It follows
// the newest event (top or bottom, by the order) while the reader is at that end; it starts following, and follows again after
// setNewestFirst and when it becomes visible after being filled while hidden or zero-sized.
import {h, t, teamName} from './core.js';
import {icon} from './icons.js';

const who = r => (r.n != null ? `#${r.n}${r.name ? ' ' + r.name : ''}` : (r.name || ''));
const player = p => `#${p.n}${p.name ? ' ' + p.name : ''}`;

/** What a goalie row says: "Tor leer", "Zurück ins Tor" (the net was empty), "Torhüterwechsel" (no number, #301) or, with a number (older rows), "Torhüter rein". */
export const goalieWhat = r => (r.action === 'empty' || r.action === 'off' ? t('vl.goalieEmpty') : r.n != null ? t('vl.goalieIn') : r.back ? t('vl.goalieBack') : t('vl.goalieChange'));

/** The text lines of an event: {main, sub}. */
export function pbpText(r) {
  const w = who(r);
  if (r.kind === 'goal') {
    const as = (r.assists || []).map(player).join(', ');
    return {main: w || t('vl.scorerOpen'), sub: as ? `${t('vl.assists')}: ${as}` : ''};
  }
  if (r.kind === 'penalty') return {main: w || t('vl.kind.penalty'), sub: [r.minutes ? `${r.minutes} min` : '', r.offence || r.reason || ''].filter(Boolean).join(' · ')};
  if (r.kind === 'timeout') return {main: t('vl.timeout', {team: teamName(r.side)}), sub: ''};
  if (r.kind === 'goalie') return {main: goalieWhat(r), sub: w};
  return {main: '', sub: ''};
}

/** The period chip ("P2", "OT", "SO") and its spoken form. Hockey-online labels like "OT", "VL", "PSO" are normalised. */
export function pbpPeriod(p) {
  if (p == null || p === '') return {chip: '', spoken: ''};
  if (typeof p === 'number' || /^\d+$/.test(String(p))) return {chip: `P${p}`, spoken: `${p}. ${t('vl.period')}`};
  const up = String(p).trim().toUpperCase();
  if (/^(OT|VL|ZV)/.test(up)) return {chip: 'OT', spoken: t('vl.aria.ot')};
  if (/^(SO|PS|ES|GWS|PSO)/.test(up)) return {chip: 'SO', spoken: t('vl.aria.so')};
  return {chip: up, spoken: up};
}

function tile(r) {
  const c = h('span.pbp-tile.pbp-' + r.kind, {'aria-hidden': 'true'});
  if (r.kind === 'goal') c.append(h('span', r.score || '+1'));
  else if (r.kind === 'penalty') c.append(h('span', `${r.pen_kind || r.minutes || ''}'`));
  else if (r.kind === 'goalie') {   // hockey-online's goalie mark: the mask with a small arrow, out towards the team's own side, in towards the centre
    const out = r.action === 'empty' || r.action === 'off', left = out === (r.side !== 'guest');
    c.append(h('span.pbp-goalie-mark' + (left ? '' : '.pbp-arrow-right'), icon('back', 16), icon('goalie', 24)));
  } else c.append(icon('timeout', 22));
  return c;
}

function eventRow(r, {compact, onRow, tapCompact, actions, openId, setOpen}) {
  const side = r.side === 'guest' ? 'guest' : 'home';
  const local = r.source === 'local';
  const txt = pbpText(r);
  const per = pbpPeriod(r.period);
  const body = [
    tile(r),
    h('span.pbp-text', h('span.pbp-main', `${txt.main}`), !compact && txt.sub ? h('span.pbp-sub', txt.sub) : null),
    h('span.pbp-time', h('span', r.clock), !compact ? h('small', per.chip) : null),
  ];
  const what = r.kind === 'penalty' ? `${t('vl.aria.penalty')}${r.pen_kind ? ' ' + r.pen_kind : ''}` : t('vl.aria.' + r.kind);   // the minutes are in the second line, said once
  const label = `${teamName(side)}: ${what}, ${txt.main}${txt.sub ? ', ' + txt.sub : ''}, ${per.spoken} ${r.clock}`;
  if (actions && local) {   // hockey-online's flow (Timeline.tsx tl-actions): a tap on the tile opens Edit and Delete over the row
    const open = openId === r.id;
    const btn = h('button.pbp-ev.pbp-' + side, {'aria-label': label, 'aria-expanded': String(open), title: t('vl.status.local'), onclick: () => setOpen(open ? null : r.id)}, ...body);
    const over = open ? h('div.pbp-actions', {role: 'group', 'aria-label': label},
      h('button.btn.btn-small.pbp-edit', {onclick: () => { setOpen(null); actions.edit(r); }}, icon('edit', 20), h('span', t('vl.edit'))),
      h('button.btn.btn-small.pbp-delete', {onclick: () => { setOpen(null); actions.del(r); }}, icon('trash', 20), h('span', t('vl.delete')))) : null;
    return h('div.pbp-item.pbp-cell' + (open ? '.pbp-open' : ''), {role: 'listitem'}, btn, over);
  }
  const inner = (!compact || tapCompact) && onRow && local
    ? h('button.pbp-ev.pbp-' + side, {'aria-label': label, title: t('vl.status.local'), onclick: () => onRow(r)}, ...body)
    : h('div.pbp-ev.pbp-' + side, {'aria-label': label, title: !compact ? (local ? t('vl.status.local') : t('vl.status.ho')) : null}, ...body);
  return h('div.pbp-item', {role: 'listitem'}, inner);
}

// hockey-online's real-time rows (Timeline.tsx, real-time-rows.ts): a solid band across the list, the clock badge, the label ("Spielbeginn",
// "Start 2. Drittel", "Ende 2. Drittel", "Spielende") centred and the wall clock time of day (HH:MM) at the right edge; while the board's clock is not set (no tod) the period chip and the game clock ("P1 00:00"), never a bare game clock that reads like midnight (#281)
function markRow(r) {
  const txt = r.kind === 'end' ? t(r.reason === 'aborted' ? 'vl.gameAborted' : 'vl.gameEnd') : r.type === 'game.start' ? t('vl.gameStart')
    : r.type === 'period.start' ? t('vl.periodStart', {n: r.period}) : t('vl.periodEnd', {n: r.period});
  return h('div.pbp-per', {role: 'listitem', 'data-mark': r.type || r.kind}, h('span.pbp-per-badge', {'aria-hidden': 'true'}, icon('clock', 22)), h('span.pbp-per-label', txt), h('span.pbp-per-clock', r.tod || [pbpPeriod(r.period).chip, r.clock].filter(Boolean).join(' ')));
}

export function pbpList({compact = false, newestFirst = true, onRow = null, tapCompact = false, actions = null} = {}) {
  const el = h('div.pbp' + (compact ? '.pbp-compact' : ''), {role: 'list', 'aria-label': t('vl.title')});
  let order = newestFirst, lastSig = '', stick = true, openId = null, lastRows = [], lastState = null;   // stick: the reader is at the newest end (or has not scrolled yet)
  const atNewest = () => (order ? el.scrollTop <= 8 : el.scrollHeight - el.scrollTop - el.clientHeight <= 8);
  const toNewest = () => { el.scrollTop = order ? 0 : el.scrollHeight; };
  // a scroll by the reader moves the stick; only while the list has a size (a hidden list reports 0 and must not unstick)
  el.addEventListener('scroll', () => { if (el.clientHeight > 0) stick = atNewest(); }, {passive: true});
  // filled while hidden (or not yet laid out): once it gets its size, show the newest event
  if (typeof ResizeObserver === 'function') new ResizeObserver(() => { if (stick && el.clientHeight > 0) toNewest(); }).observe(el);

  // the row with Edit and Delete open (``actions``): one at a time, closed by a second tap, a tap elsewhere or Escape
  const setOpen = id => { openId = id; lastSig = ''; set(lastRows, lastState); el.querySelector('.pbp-cell.pbp-open > .pbp-ev')?.focus({preventScroll: true}); };
  const away = e => { if (openId && !e.target.closest('.pbp-cell')) setOpen(null); };
  const esc = e => { if (e.key === 'Escape' && openId && el.isConnected) setOpen(null); };
  if (actions) { document.addEventListener('pointerdown', away); document.addEventListener('keydown', esc); }

  function set(rows, s) {
    lastRows = rows; lastState = s;
    const sig = JSON.stringify([order, openId, s?.home?.short, s?.guest?.short, rows]);   // every field a row paints
    if (sig === lastSig) return;                                                                            // nothing new to paint
    lastSig = sig;
    const follow = stick || (el.clientHeight > 0 && atNewest());
    const shown = order ? [...rows].reverse() : rows;
    const nodes = shown.map(r => (r.kind === 'period' || r.kind === 'end' ? markRow(r) : eventRow(r, {compact, onRow, tapCompact, actions, openId, setOpen})));
    el.replaceChildren(...(nodes.length ? nodes : [h('p.muted.pbp-empty', t('vl.empty'))]));
    if (follow) { stick = true; toNewest(); }
  }
  return {
    el, set, destroy: () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc); },
    /** Newest event on top (true) or at the bottom (false); the list jumps to the newest event. */
    setNewestFirst(v) { order = !!v; lastSig = ''; stick = true; },
  };
}
