// Spiel: the timekeeper's main page (DESIGN-PANEL 3.2). Big start/stop in the middle, scores and penalties
// left and right, end period and set clock on top, music and horn below the clock. Never scrolls.
import {api, confirmDialog, dialogOpen, h, mm_ss, mmss, onMessage, openDialog, setState, state, stepper, switchRow, t, teamName, ui, undoToast, closeUndoToast, wsSend} from './core.js';
import {holdSender, hornHold} from './horn-hold.js';
import {clockDialog, isSd, penaltyDialog} from './dialogs.js';
import {phaseText, powerplayChip} from './board.js';
import {clockFace} from './clockface.js';
import {liveClock} from './livetime.js';
import {RESERVE, endPeriodQuestion, misconductTiles, nextPeriodQuestion, penOf, penaltyEditDialog, reserveRef, reserveTens, waitingTags} from './penalties.js';
import {fitName} from './fitname.js';
import {icon} from './icons.js';
import {goalieButton} from './goalie.js';
import {abortButton} from './abort-game.js';
import {playerName} from './roster-names.js';
import {watchKey} from './keyfit.js';
import {soundStrip} from './sound.js';
import {lightQuick} from './light.js';
import {applyTeamColor} from './teamcolor.js';
import {teamEditDialog} from './teamedit.js';
import {gameModeButton} from './gamemode.js';
import {trainingButton} from './trainingmode.js';
import {isPristine} from './start.js';
import {pregamePage} from './pregame.js';
import {gameView, setGameView, verlaufView} from './verlauf.js';
import {WIDE, gamePbp} from './game-pbp.js';
import {testBand} from './testgame.js';
import {markGameKey} from './multifield.js';
import {markTestLocked, testBlocks} from './testmode.js';
import {offerMark} from './ho-offer.js';
import {hoSheet} from './ho.js';
import {cupName, cupTeams} from './cup.js';
import {fieldScores, u11Game} from './cup-game.js';
import {timeoutUndoHold} from './timeout-undo.js';

const post = (path, body = {}) => api(path, body).then(setState).catch(() => {});

export function releaseText(r) {
  return t('release.text', {team: teamName(r.team), number: r.number != null ? '#' + r.number : '', rest: mmss(r.remaining)});
}

// #323: the release notice is a small self-hiding undo toast, shown once per release (module-level, so a re-render or a page
// switch never brings the same one back). The first state after a load only notes the key: an old release is not announced again.
let seenRelease;
export function releaseBanner() {
  return {
    update(s) {
      const r = s.last_release;
      const key = r ? `${r.team}-${r.slot}-${r.number}-${r.remaining}` : null;
      if (key === seenRelease) return;
      const first = seenRelease === undefined;
      seenRelease = key;
      if (!r) closeUndoToast();
      else if (!first) undoToast(releaseText(r), () => post('/api/penalty/undo-release'));
    },
  };
}

/** #550 AC5: the period length of a cup game beside its running time: "Spielzeit 16:00" (one period), "Drittel 20:00". */
export function lengthText(s) {
  const L = Math.round(s.clock.period_length);
  return t(s.periods === 1 ? 'game.lengthGame' : 'game.lengthPeriod', {time: `${Math.floor(L / 60)}:${String(L % 60).padStart(2, '0')}`});
}

const pct = p => (p.length > 0 ? Math.max(0, Math.min(1, p.remaining / Math.max(p.length, p.remaining))) : 0);

function teamColumn(side) {
  const score = h('output.g-score', '0');
  const timeouts = h('span.g-timeouts');
  // rows 1 and 2 (the board's slots) and the third row, the first waiting penalty (reserve, #121): one component, the same
  // taps (the edit dialog; a free row enters a penalty). The reserve is named by its pid and is not on the board.
  const penRow = slot => markGameKey(h('button.g-pen' + (slot === RESERVE ? '.g-pen-reserve' : ''), {onclick: () => {
    const ref = slot === RESERVE ? reserveRef(side) : slot;
    const p = ref == null ? null : penOf(side, ref);
    if (p && p.remaining > 0) penaltyEditDialog(side, ref); else penaltyDialog(side, slot === RESERVE ? null : slot);   // #262: a free row 1 or 2 takes the penalty exactly there
  }},
    h('span.g-pen-id', h('span.g-pen-line', h('span.g-pen-num'), h('span.g-pen-name'))),
    h('span.g-pen-right', h('span.g-pen-time')),
    h('span.g-pen-tags'),                // a row of its own under number, name and time (#422)
    h('span.g-pen-bar', h('i'))));
  const pens = [0, 1].map(penRow);
  const reserve = penRow(RESERVE);
  const ms = misconductTiles(side);   // the 10-min tiles sit at the right end of penalty rows 1, 2 and the reserve row (#249)
  const toBtn = markGameKey(h('button.btn.btn-large.g-timeout.btn-timeout'));
  const toIcon = icon('timeout', 26), toLabel = h('span');
  toBtn.append(toIcon, toLabel);
  const fitTimeout = watchKey(toBtn, toIcon, toLabel);
  const gk = goalieButton(side, {short: true});   // #204: the goalie change beside the timeout (blue "Tor leer" while the net is empty)
  gk.el.classList.add('g-gk');
  const nameEl = h('span.g-name', teamName(side));
  const nameRoom = el => { const slab = el.closest('.g-slab'); return slab.clientHeight - 12 - (el.nextElementSibling ? el.nextElementSibling.offsetHeight + 4 : 0); };
  const penLabel = h('span', t('game.penaltyFor', {team: teamName(side)}));
  const badge = h('span.g-pen-badge', {hidden: true});   // 800x480 only (panel.css): the reserve row's count on the Strafe key
  // 800x480 only (panel.css): the third 10-min box as a chip on the Strafe key (#249: number and state of the reserve's first 10)
  const tenNum = h('span.g-ten-chip-num'), tenState = h('span.g-ten-chip-state');
  const tenChip = h('span.g-ten-chip', {hidden: true}, tenNum, tenState);
  const crest = h('img.g-crest', {alt: '', hidden: true});
  // the team name chip of the wide Spiel layout under the Uebung/Testspiel band (game-pbp.css; shown only there): the name in the team colour, the timeouts left under it; opens the same dialog as the slab
  const chipName = h('span.g-chip-name', teamName(side)), chipCount = h('span.g-chip-count');
  const chip = h('button.g-chip', {type: 'button', 'aria-label': t('tedit.open', {team: teamName(side)}), onclick: () => teamEditDialog(side)}, chipName, chipCount);
  timeoutUndoHold(toBtn, side);   // #370: holding the key 2.5 s takes the team's last timeout back
  toBtn.addEventListener('click', () => {
    const s = state;
    if (toBtn.classList.contains('to-off')) return;   // no timeout to call: a tap does nothing, as on the switched-off key
    if (s.timeout.active && s.timeout.team === side) post('/api/timeout/cancel');
    else post('/api/timeout', {team: side});
  });
  const el = h('section.g-team.g-' + side, {'aria-label': teamName(side)},
    h('div.g-slab', {role: 'button', tabindex: '0', 'aria-label': t('tedit.open', {team: teamName(side)}), onclick: () => teamEditDialog(side),
      onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); teamEditDialog(side); } }},
      crest, h('span.g-name-wrap', nameEl, timeouts)),
    h('div.g-score-row',
      markGameKey(h('button.btn.g-score-btn', {'aria-label': t('game.goalMinus', {team: teamName(side)}), onclick: () => post('/api/score', {team: side, delta: -1})}, icon('minus', 40))),
      score, chip,
      markGameKey(h('button.btn.g-score-btn.g-score-plus', {'aria-label': t('game.goalPlus', {team: teamName(side)}), onclick: () => api('/api/score', {team: side, delta: 1}).then(setState).catch(() => {})}, icon('plus', 40)))),
    h('div.g-pens', ...pens.map((row, i) => h('div.g-pen-row', row, ms.tiles[i])),
      h('div.g-pen-row.g-pen-row-reserve', reserve, ms.tiles[2])),
    h('div.g-actions',
      h('div.g-tg', toBtn, gk.el),
      markGameKey(h('button.btn.btn-large.btn-penalty.g-penalty', {onclick: () => penaltyDialog(side)}, icon('penalty', 30), penLabel, badge, tenChip))));

  function update(s) {
    const d = s[side];
    applyTeamColor(el, d.color, side);
    score.textContent = d.score;
    const paint = (row, p, extra = []) => {
      const on = p.remaining > 0;
      row.classList.toggle('on', on);
      row.classList.toggle('held', on && p.hold);
      row.setAttribute('aria-label', on ? t('pen.openEdit') : t('pen.freeSlot'));
      const q = c => row.querySelector(c);
      q('.g-pen-num').textContent = on ? (p.number != null ? '#' + p.number : t('game.noNumber')) : '-';
      row.classList.toggle('no-num', on && p.number == null);   // the word instead of a number: smaller on a phone (panel.css)
      q('.g-pen-name').textContent = on ? p.name || playerName(side, p.number) : '';
      q('.g-pen-time').textContent = on ? mmss(p.remaining) : '';
      const tags = on ? [...extra] : [];
      if (on && p.follow > 0) tags.push('+' + mmss(p.follow));
      if (on && p.hold) tags.push(t('pen.held'));
      if (isSd(side, p)) tags.push(t('pen.sd'));
      q('.g-pen-tags').textContent = tags.join(' · ');
      q('.g-pen-bar i').style.width = on ? Math.round(pct(p) * 100) + '%' : '0';
    };
    d.penalties.forEach((p, i) => paint(pens[i], p));
    // a waiting penalty does not count: its time is its full time ("wartet"; "+n" when more wait behind it)
    paint(reserve, penOf(side, reserveRef(side, s), s) || {remaining: 0}, waitingTags(d));
    ms.update(d);
    const tens = reserveTens(d), ten = tens[0];
    const minors = d.queued_penalties ? d.queued_penalties.filter(p => !p.misconduct).length : (d.queued || 0);
    badge.hidden = !minors;                     // the reserve row's minors and majors; its 10s are in the chip
    badge.textContent = minors ? '+' + minors : '';
    tenChip.hidden = !ten;
    if (ten) {
      tenNum.textContent = '10 ' + (ten.number != null ? '#' + ten.number : t('game.noNumber')) + (tens.length > 1 ? ' +' + (tens.length - 1) : '');
      tenState.textContent = ten.waiting ? t('pen.waiting') : t('mis.noLamp');
      tenChip.title = t('mis.third');
    }
    const per = s.timeout.per_team, left = Math.max(0, per - d.timeouts_used);
    timeouts.textContent = per ? t('game.timeoutsLeft', {n: left}) : '';
    chipCount.textContent = timeouts.textContent;
    chipName.textContent = teamName(side);
    chip.setAttribute('aria-label', t('tedit.open', {team: teamName(side)}));
    const mine = s.timeout.active && s.timeout.team === side;
    fitName(nameEl, teamName(side), d.short, nameRoom);
    el.firstElementChild.setAttribute('aria-label', t('tedit.open', {team: teamName(side)}));
    penLabel.textContent = t('game.penaltyFor', {team: teamName(side)});
    const logo = d.logo_url || null;
    if ((crest.getAttribute('src') || null) !== logo) { if (logo) crest.src = logo; else crest.removeAttribute('src'); }
    crest.hidden = !logo;
    // the key shows its icon and "Auszeit" (a running one: the countdown, "0:27"); the long wording is the aria-label (#204)
    const toFull = mine ? t('game.timeoutEnd', {sec: s.timeout.remaining})
      : per ? t('game.timeoutFor', {team: teamName(side)}) : t('game.noTimeouts');
    toLabel.textContent = mine ? mmss(s.timeout.remaining) : per ? t('game.timeoutFor', {team: teamName(side)}) : t('game.noTimeouts');   // #212: a mode without timeouts says so (keyfit drops the icon, then the label, when it does not fit)
    toBtn.setAttribute('aria-label', mine || !per ? toFull : `${toFull} ${teamName(side)}`);
    fitTimeout();
    gk.update(s);
    // a key with nothing to call stays enabled while the team has a timeout to take back (#370: the long press), and looks off
    const off = !mine && (!per || left <= 0 || s.timeout.active);
    toBtn.disabled = off && !(d.timeouts_used > 0);
    toBtn.classList.toggle('to-off', off && d.timeouts_used > 0);
    toBtn.classList.toggle('btn-blue', mine);
  }
  return {el, update};
}

// The HUPE button holds the board horn like the T7 key: it sounds from press to release (Space/Enter as well), renewed
// every 250 ms (horn-hold.js). Every way the press can get lost ends the hold here (pointercancel, focus lost, page
// hidden, link lost, the button leaving the page), and the server stops the horn on its own when renewals stop.
const liveHolds = new Set();
const cancelAllHolds = () => [...liveHolds].forEach(c => c());
window.addEventListener('blur', cancelAllHolds);
document.addEventListener('visibilitychange', () => { if (document.hidden) cancelAllHolds(); });
onMessage('link', m => { if (!m.online) cancelAllHolds(); });
const holdEnded = new Set();
const endHold = id => [...holdEnded].forEach(fn => fn(id));
onMessage('horn_hold_ended', m => endHold(m.id));
const sendHold = holdSender({wsSend, post: (path, body) => api(path, body, {quiet: true}), ended: endHold});

/** The HUPE button. ``compact``: the top bar's (topbar.js) one, the same hold behaviour in a smaller box; the Eismeister page
 * keeps the large one. */
export function hornButton({compact = false} = {}) {
  const btn = h('button.btn.g-horn' + (compact ? '.g-horn-top' : '.btn-large'), {'aria-label': t('game.horn')}, icon('horn', compact ? 30 : 40), h('span', t('game.horn')));
  btn.style.touchAction = 'none';
  markTestLocked(btn);      // Testmodus (#223): no horn but the one on the test page
  const hold = hornHold({send: sendHold, alive: () => btn.isConnected});
  const cancel = () => { hold.cancel(); sync(); };
  const onEnded = id => { hold.ended(id); sync(); };
  function sync() {
    btn.classList.toggle('pressed', hold.holding);
    if (hold.holding) { liveHolds.add(cancel); holdEnded.add(onEnded); } else { liveHolds.delete(cancel); holdEnded.delete(onEnded); }
  }
  btn.addEventListener('pointerdown', e => {
    if (e.button > 0) return;
    try { btn.setPointerCapture(e.pointerId); } catch { /* not capturable: pointerleave ends it */ }
    hold.press('pointer'); sync();
  });
  const up = () => { hold.release('pointer'); sync(); };
  btn.addEventListener('pointerup', up);
  btn.addEventListener('lostpointercapture', up);
  btn.addEventListener('pointerleave', up);
  btn.addEventListener('pointercancel', cancel);
  btn.addEventListener('blur', cancel);
  btn.addEventListener('contextmenu', e => e.preventDefault());
  const isKey = e => e.key === ' ' || e.key === 'Enter';
  btn.addEventListener('keydown', e => {
    if (!isKey(e)) return;
    e.preventDefault();                          // no click, no page scroll
    if (!e.repeat) { hold.press('key'); sync(); }
  });
  btn.addEventListener('keyup', e => { if (isKey(e)) { e.preventDefault(); hold.release('key'); sync(); } });
  return btn;
}

// ---- postgame (docs/SPEC.md 4.11): final score, then the time of day on the board ----------------------------
function postgamePanel() {
  let dark = false;       // the board was cleared while the time of day would show: the key puts it back (#258)
  const score = h('output.g-post-score');
  const status = h('span.g-post-status', {role: 'status'});
  const sub = h('small.g-post-sub');
  const clockBtn = markTestLocked(h('button.btn.btn-large.g-post-clock', {onclick: () => { if (dark) api('/api/board/time', {}).catch(() => {}); else post('/api/postgame/clock'); }}, icon('clock', 26), h('span.g-post-btn', h('span', t('post.clockNow')), sub)));   // Testmodus (#223): sends the idle clock
  const newGame = h('button.btn.btn-large.btn-primary.g-post-new', {onclick: () => ui.navigate('#start')}, icon('start', 26), h('span', t('game.newGame')));
  const label = h('span.g-post-label', t('post.final'));
  const head = h('div.g-post-head', label, score, status);
  const el = h('div.g-post', head, h('div.g-post-row', clockBtn, newGame));
  return {
    el,
    update(s) {
      const pg = s.postgame || {};
      score.textContent = `${s.home.score}:${s.guest.score}`;
      label.textContent = t(s.final_reason === 'aborted' ? 'abort.final' : 'post.final');
      const ic = s.idle_clock || {};
      status.textContent = sub.textContent = pg.pending ? t('post.pending') : pg.board
        ? (pg.time ? t('post.boardTime', {time: pg.time}) : ic.synced ? t('post.noClock') : t('post.unsynced'))
        : t('post.clockIn', {sec: pg.clock_in ?? 0});
      dark = !!pg.board && !!ic.dark;
      if (dark) status.textContent = sub.textContent = t('post.tapTime');
      clockBtn.disabled = (!!pg.board && !dark) || !!pg.pending;
      clockBtn.classList.toggle('tap', dark);
      // after a period end the overtime offer needs the room: the clock key alone (its status inside, the score is on the
      // team columns), "Spiel beenden" leads to a new game
      const compact = s.final_reason === 'period_end';
      el.classList.toggle('compact', compact);
      newGame.hidden = head.hidden = compact;
      sub.hidden = !compact;
    },
  };
}

// ---- after regulation: overtime, shootout, end game -----------------------------------------------------
function finalPanel() {
  const tied = h('div.g-tied', {role: 'status'}, h('strong', t('game.tied')), h('span', t('game.tiedHint')));
  let minutes = 5, sudden = true, seeded = false;
  const step = stepper({value: 5, min: 1, max: 30, label: t('game.overtimeMinutes'), fmt: v => v + ' Min', onChange: v => { minutes = v; }});
  const sd = switchRow(t('game.suddenDeath'), true, v => { sudden = v; }, t('game.suddenDeathHint'));
  const start = h('button.btn.btn-large.btn-blue', {onclick: async () => {
    if (!(await confirmDialog(t('game.overtimeConfirm')))) return;
    post('/api/game/overtime', {minutes, sudden_death: sudden});
  }}, icon('play', 26), h('span', t('game.overtimeStart')));
  const card = h('div.g-ot', h('h3', t('game.overtime')), h('div.g-ot-row', step.el, sd.el), start);
  const so = h('button.btn.btn-large.g-so-start', {onclick: async () => {
    if (!(await confirmDialog(t('game.shootoutConfirm')))) return;
    post('/api/game/shootout');
  }}, t('game.shootout'));
  const end = h('button.btn.btn-large.g-end', {onclick: async () => {
    if (!(await confirmDialog(t('game.endGameConfirm')))) return;
    try { setState(await api('/api/game/end', {})); ui.navigate('#start'); } catch { /* toast shown */ }
  }}, t('game.endGame'));
  // The game ended by the clock (or "end period") too early, e.g. a missed whistle or after a video review: "Uhr
  // korrigieren" (#378) opens the clock dialog at once; its Übernehmen reopens the period with the corrected time in one
  // step, Abbrechen changes nothing (the dialog is the one question). Only for final_reason "period_end": a sudden-death
  // goal is taken back by its score, end game and shootout are final.
  const undoEnd = h('button.btn.btn-large.g-undo-end', {hidden: true, onclick: () => clockDialog({reopen: true})},
    icon('repeat', 22), h('span', t('game.correctClock')));
  const row = h('div.g-final-row', undoEnd, so, end);   // third column only while it is offered (page never scrolls)
  const el = h('div.g-final', tied, card, row);
  return {
    el,
    update(s) {
      // "final" is terminal: overtime, shootout and end game are offered only after a period end. After sudden
      // death, end game or a shootout only the result and the new-game button (centre column) remain.
      const open = s.final_reason === 'period_end';
      undoEnd.hidden = !open;
      card.hidden = !open; so.hidden = !open; end.hidden = !open; row.hidden = !open;
      row.style.gridTemplateColumns = undoEnd.hidden ? '' : 'repeat(3, minmax(0, 1fr))';
      if (!seeded && s.overtime) { seeded = true; minutes = s.overtime.default_minutes || 5; sudden = s.overtime.sudden_death !== false; step.set(minutes); sd.input.checked = sudden; }
      const isTied = !!s.tied && open;
      el.classList.toggle('tied', isTied);
      tied.hidden = !isTied;
      end.classList.toggle('btn-primary', !isTied);
    },
  };
}

function winnerDialog(lead) {
  let pick = lead;
  openDialog({
    title: t('shootout.finish'),
    className: 'dialog-small',
    body: (el, close) => {
      const btns = {};
      const sel = () => { Object.entries(btns).forEach(([k, b]) => { b.classList.toggle('selected', k === pick); b.setAttribute('aria-pressed', String(k === pick)); }); ok.disabled = !pick; };
      for (const k of ['home', 'guest']) btns[k] = h('button.btn.btn-large.seg', {onclick: () => { pick = k; sel(); }}, teamName(k));
      const ok = h('button.btn.btn-large.btn-blue', {onclick: async () => { try { setState(await api('/api/shootout/finish', {winner: pick})); close(); } catch { /* toast */ } }}, t('shootout.confirm'));
      el.append(h('p.dialog-text', t('shootout.winnerAsk')), h('div.seg-row', btns.home, btns.guest),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')), ok));
      sel();
    },
  });
}

function shootoutPage() {
  const cols = {};
  const side = k => {
    const dots = h('div.so-dots');
    const count = h('span.g-timeouts');
    const goal = h('button.btn.so-btn.so-goal', {onclick: () => post('/api/shootout/attempt', {team: k, scored: true})}, icon('check', 40), h('span', t('shootout.goal')));
    const miss = h('button.btn.so-btn.so-miss', {onclick: () => post('/api/shootout/attempt', {team: k, scored: false})}, h('span.so-x', '✕'), h('span', t('shootout.miss')));
    const sec = h('section.g-team.so-team.g-' + k, {'aria-label': teamName(k)},
      h('div.g-slab', h('span.g-name', teamName(k)), count), dots, goal, miss);
    cols[k] = {dots, count, goal, miss, sec};
    return sec;
  };
  const label = h('span.tk-phase');
  const face = clockFace('tk-clock');
  const sub = h('span.tk-sub');
  const undo = h('button.btn.btn-large', {onclick: () => post('/api/shootout/undo')}, icon('repeat', 26), h('span', t('shootout.undo')));
  const fin = h('button.btn.btn-large.btn-blue.so-finish', {onclick: () => winnerDialog(state && leader(state))}, t('shootout.finish'));
  const leader = s => { const a = goals(s.shootout.home), b = goals(s.shootout.guest); return a > b ? 'home' : b > a ? 'guest' : null; };
  const goals = arr => (arr || []).filter(Boolean).length;
  const el = h('div.page.page-game.page-shootout', {hidden: true}, side('home'),
    h('section.g-center', h('div.tk-clock-card', label, face.el, sub), h('div.so-center-actions', undo, fin)), side('guest'));
  return {
    el,
    update(s) {
      const so = s.shootout || {home: [], guest: [], winner: null};
      label.textContent = t('game.shootout');
      face.set(`${goals(so.home)}:${goals(so.guest)}`);
      sub.textContent = so.winner ? t('shootout.winnerIs', {team: teamName(so.winner)}) : '';
      const n = Math.max(3, so.home.length + 1, so.guest.length + 1);
      for (const k of ['home', 'guest']) {
        const arr = so[k];
        cols[k].dots.replaceChildren(...Array.from({length: n}, (_, i) => h('span.so-dot' + (i < arr.length ? (arr[i] ? '.on' : '.miss') : ''), i < arr.length && !arr[i] ? '✕' : '')));
        cols[k].count.textContent = t('shootout.goalsOf', {n: goals(arr)});
        cols[k].goal.disabled = cols[k].miss.disabled = !!so.winner;
        applyTeamColor(cols[k].sec, s[k].color, k);
      }
      undo.disabled = !so.home.length && !so.guest.length;
    },
  };
}

// Uhr stellen (the key and the clock face): after a period end (#378) it is "Uhr korrigieren", the time applied opens
// that period again; in a running period the plain clock set; nothing before the faceoff or in a game that is over.
function reopenable(s) {
  return (s.phase === 'final' && s.final_reason === 'period_end') || (s.phase === 'intermission' && !s.intermission?.resumes);
}
function openClock() {
  if (!state || state.pregame?.active) return;
  if (reopenable(state)) clockDialog({reopen: true});
  else if (state.phase !== 'final') clockDialog();
}

export default {
  mount(view) {
    const home = teamColumn('home'), guest = teamColumn('guest');
    const banner = releaseBanner();
    const phase = h('span.tk-phase');
    const face = clockFace('tk-clock');
    const pp = powerplayChip('g-pp');
    const clockBtn = h('button.tk-clock-btn', {onclick: () => {
      if (tapDark) api('/api/board/time', {}).catch(() => {});   // #258: the cleared board's clock after a final is a key
      else openClock();
    }, 'aria-label': t('game.setClock')}, face.el);
    let tapDark = false;
    // after "Spiel beginnen", before the first start: the board shows the time of day; from a minute before the Eisplan
    // faceoff this key switches between the time of day and the game time (Uhr stellen always has the switch)
    const prestartBtn = h('button.btn.tk-prestart', {type: 'button', hidden: true, onclick: e => {
      e.currentTarget.blur();
      if (state?.prestart?.active) post('/api/prestart', {time: !state.prestart.time});
    }});
    const sub = h('span.tk-sub');
    const cupPair = h('span.tk-cup-teams', {hidden: true});      // a phone shows the short names only: the full ones of a cup game (cup.css, #394)
    const run = markTestLocked(h('button.btn.startstop', {onclick: () => (state && state.timeout.active ? post('/api/timeout/cancel') : post('/api/clock/toggle'))},
      h('span.startstop-label')));
    // the last minute (#423): the hundredths count on every screen refresh between two state messages; what is repainted
    // follows the last update (the centre face, or the game clock in the timeout caption)
    let liveFace = false, liveSub = false;
    const live = liveClock(text => { if (liveFace) face.set(text); if (liveSub) sub.textContent = t('board.gameClock', {time: text}); });
    const periodBtn = h('button.btn.btn-large.btn-blue.g-period');
    periodBtn.addEventListener('click', async () => {
      const s = state;
      if (s.phase === 'final') ui.navigate('#start');
      else if (s.phase === 'intermission') {
        const q = nextPeriodQuestion(s);      // a break in the middle of a period: "next" ends it early (#206)
        if (q === null || await confirmDialog(q)) post('/api/period/next');
      } else if (await confirmDialog(endPeriodQuestion(s))) post('/api/period/end');
    });
    const fin = finalPanel();
    const pre = pregamePage();   // the setup hub replaces the whole Spiel page until the game begins (pregame.js)
    const postg = postgamePanel();
    const so = shootoutPage();
    // the strip's music key is the plain Play/Pause in every phase (issue #372: no MUSIK STOPP in play any more)
    const strip = soundStrip();
    const lq = lightQuick();
    const ab = abortButton();
    const gm = gameModeButton();
    const tr = trainingButton();
    const gp = gamePbp();   // the play-by-play between the teams on wide screens (game-pbp.js)
    // #550: a U11 slot of the cup has its fields instead of home and guest: no penalties, timeouts, goalie (cup-game.js)
    const fields = fieldScores();
    const vl = verlaufView();   // the Verlauf sub view (verlauf.js), opened by its button in the action row, left by its back bar
    const verlaufBtn = h('button.btn.btn-large.g-verlauf', {onclick: () => setGameView('verlauf')}, icon('list', 22), h('span', t('vl.view.verlauf')));
    // the Verlauf view (wide layout, game-pbp.css) has no Verlauf key: top left is the way back to the Zeitnehmer view, remembered like the Verlauf choice
    const zeitBtn = h('button.btn.btn-large.g-zeit', {onclick: () => setGameView('spiel')}, icon('back', 22), h('span', t('vl.view.zeit')));
    const wideMq = window.matchMedia(WIDE);
    const onWide = () => { if (last) this_.update(last); };
    wideMq.addEventListener('change', onWide);
    const setClock = h('button.btn.tk-setclock', {'aria-label': t('game.setClock'), title: t('game.setClock'), onclick: () => openClock()}, icon('stopwatch', 28));
    const band = testBand();   // TESTSPIEL / ÜBUNG with the Übung steps (testgame.js), in the flow above the pages
    // #322 (main loop decision 3): in a game the offer dialog never opens by itself; the "HO" mark at the clock shows that
    // something is pending, and a tap opens the dialog while the clock is stopped
    const hoInd = offerMark({openSheet: hoSheet});
    const ctl = h('div.tk-ctl', setClock, verlaufBtn, lq.el);   // Uhr stellen, Verlauf, Licht: the row under the action row (#300); wide Verlauf view (game-pbp.js): this row moves to the key group right of the clock
    const card = h('div.tk-clock-card', {onclick: e => {      // #258: after a final a tap anywhere on the card (caption, label) is the key, except its controls
      if (tapDark && !e.target.closest('.tk-ctl') && !e.target.closest('.tk-clock-btn')) api('/api/board/time', {}).catch(() => {});
    }}, ctl, h('div.tk-head', phase, pp.el, hoInd.el), clockBtn, sub, cupPair, prestartBtn);
    const allPensBtn = h('button.btn.btn-large.g-all-pens', {onclick: () => ui.navigate('#penalties')}, icon('penalty', 22), h('span', t('game.allPenalties')));
    const center = h('section.g-center',
      h('div.g-center-actions',
        periodBtn,
        allPensBtn,
        ab.el, zeitBtn,   // Spiel abbrechen sits where the Verlauf key was; Verlauf is in the row under (#300)
        gm.el, tr.el),
      card,
      strip.el,
      run, postg.el, fin.el);
    gp.attach({ctl, card});
    const page = h('div.page.page-game',
      home.el,
      fields.el,
      center,
      guest.el,
      gp.el);
    view.append(band.el, page, so.el, pre.el, vl.el);
    let last = null;
    const offView = vl.onChange(() => { vl.shown(); if (last) this_.update(last); });

    const onKey = e => {
      if (e.code !== 'Space' || dialogOpen() || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
      if (state && (state.phase === 'final' || state.phase === 'shootout' || state.pregame?.active)) return;   // pregame: the card's buttons, never a blind start
      e.preventDefault();
      if (testBlocks()) return;
      if (!e.repeat) post('/api/clock/toggle');
    };
    document.addEventListener('keydown', onKey);

    const this_ = {
      update(s) {
        last = s;
        const shoot = s.phase === 'shootout';
        const fnow = s.phase === 'final', pgnow = !fnow && !shoot && !!s.pregame?.active;
        // the Verlauf choice is the wide play-by-play layout on wide screens (page[data-view], game-pbp.css) and the Verlauf sub view below that
        const vlnow = !shoot && !pgnow && gameView() === 'verlauf' && (!wideMq.matches || fnow);   // postgame has no wide Verlauf layout: its Verlauf choice is the sub view
        page.hidden = shoot || pgnow || vlnow; so.el.hidden = !shoot; pre.el.hidden = !pgnow; vl.el.hidden = !vlnow;
        page.dataset.view = gameView();
        page.dataset.mode = fnow ? 'final' : pgnow ? 'pregame' : 'play';
        // the game-control keys of the Verlauf view say it short ("Strafen", "Modus", "Abbrechen"); the full text stays the name and the title (CSS: game-pbp.css)
        const short = (el, full, shortText) => {
          const lab = el.querySelector(':scope > span:not(.icon)');
          if (!lab) return;
          if (shortText) { lab.dataset.short = shortText; el.setAttribute('aria-label', full); el.title = full; } else { delete lab.dataset.short; el.removeAttribute('aria-label'); el.removeAttribute('title'); }
        };
        short(allPensBtn, t('game.allPenalties'), t('game.allPenaltiesShort'));
        short(ab.el, t('abort.btn'), t('game.abortShort'));
        short(gm.el, t('gmode.change'), gm.el.textContent.trim() === t('gmode.change') ? t('game.modeShort') : '');
        vl.update(s); gp.update(s); band.update(s);
        view.classList.toggle('has-band', !band.el.hidden);
        so.update(s);
        pp.update(s);
        strip.update(s);
        lq.update(s);
        gm.update(s);
        tr.update(s);
        ab.update(s);
        if (!tr.el.hidden && !isPristine(s)) gm.el.hidden = true;   // mid-game the centre row has room for one of the two: in a training "Dauer und Hupe" takes "Spielmodus ändern" (Modus page still changes the mode); the untouched game keeps "Zurück ins Pregame"
        home.update(s); guest.update(s); banner.update(s); hoInd.update(s);
        const u11 = u11Game(s);
        page.classList.toggle('u11-game', u11);
        fields.el.hidden = !u11;
        home.el.hidden = guest.el.hidden = u11;
        if (u11) { fields.update(s); allPensBtn.hidden = true; pp.el.hidden = true; } else allPensBtn.hidden = false;
        const fn = s.phase === 'final';
        const pg = !fn && !!s.pregame?.active;
        pp.el.hidden = pp.el.hidden || pg || (s.phase === 'intermission' && !s.timeout.active);   // no strength chip in pregame; in an intermission the label says "Pause" (issue #112)
        page.classList.toggle('ot-offer', fn && s.final_reason === 'period_end');
        fin.el.hidden = !fn;
        fin.update(s);
        postg.el.hidden = !fn;
        if (fn) postg.update(s);
        if (u11) fin.el.querySelectorAll('.g-tied, .g-ot').forEach(x => { x.hidden = true; });   // the board's 0:0 is no tie: the scores are per field
        postg.el.classList.toggle('u11', u11);
        pre.update(s);
        // the centre shows what is counting: a timeout, the intermission or the game clock
        const pause = s.phase === 'intermission', to = s.timeout.active;
        const resume = pause && !!s.intermission.resumes;   // a manual break inside a period: Start continues it
        const gameText = page.hidden ? (live.stop(), s.clock.display) : live.feed(s.clock);   // a hidden page counts nothing per frame
        // a cup game has one period, so this line is free: "U13, Spiel 1" (#394)
        let text = gameText, label = phaseText(s) || (s.cup ? cupName(s.cup) : ''), subText = '', onFace = true;
        if (to) {
          text = mm_ss(s.timeout.remaining); label = t('game.timeoutLabel', {team: teamName(s.timeout.team)});
          subText = t('board.gameClock', {time: gameText}); onFace = false;
        } else if (pause) {
          text = s.intermission.display; label = t('game.pause'); onFace = false;
          subText = resume ? t('game.interruption') : t('game.pauseAfter', {n: s.period});
        } else if (fn && s.postgame?.board && s.postgame.time) {
          text = s.postgame.time; subText = t('pre.timeOfDay'); onFace = false;
        } else if (s.prestart?.shown) {
          text = s.prestart.shown; subText = t('pre.timeOfDay'); onFace = false;   // before the first start: the time of day (default)
        } else if (s.clock.tenths_active && !s.clock.count_down) {
          subText = t('game.remaining');   // a counting-up clock in its last minute: the board shows the time left (#259)
        }
        const showLength = !subText && !!s.cup && !fn;
        if (showLength) subText = lengthText(s);                  // #550 AC5: "Spielzeit 16:00" under the running time of a cup game
        sub.classList.toggle('tk-length', showLength);
        const ps = s.prestart || {};
        prestartBtn.hidden = !(ps.active && ps.switch);
        prestartBtn.textContent = t(ps.time ? 'prestart.showGame' : 'prestart.showTime');
        tapDark = fn && !!s.postgame?.board && !!s.idle_clock?.dark;
        if (tapDark) subText = t('pre.tapTime');
        card.classList.toggle('tap', tapDark);
        clockBtn.setAttribute('aria-label', t(tapDark ? 'pre.timeOfDay' : 'game.setClock'));
        // otherwise the game clock itself has no caption (the counting direction is a setting, not news)
        phase.textContent = label;
        cupPair.hidden = !s.cup || fn;
        if (s.cup) cupPair.textContent = cupTeams(s);
        liveFace = onFace; liveSub = to;
        face.set(text);
        sub.textContent = subText;
        face.el.classList.toggle('alt', to || pause);
        face.el.classList.toggle('tenths', !!s.clock.tenths_active && !to && !pause);
        run.classList.toggle('running', s.clock.running && !to);
        run.classList.toggle('timeout', to);
        phase.classList.toggle('alert', to);
        run.setAttribute('aria-pressed', String(s.clock.running));
        run.children[0].textContent = to ? t('game.endTimeout') : s.clock.running ? t('game.stop') : (resume ? t('game.resume') : pause ? t('game.startNext') : t('game.start'));
        run.disabled = fn;
        periodBtn.textContent = fn ? t('game.newGame') : pause ? t('game.nextPeriod') : t('game.endPeriod');
        periodBtn.hidden = resume || (!tr.el.hidden && isPristine(s));   // an untouched training keeps the row for Zurück ins Pregame next to Dauer und Hupe (nothing to end yet)
      },
      destroy() { live.stop(); vl.stop(); offView(); document.removeEventListener('keydown', onKey); wideMq.removeEventListener('change', onWide); pre.destroy(); gp.destroy(); view.classList.remove('has-band'); },
    };
    return this_;
  },
};
