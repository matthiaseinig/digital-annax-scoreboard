// Dialogs shared by several pages: number keypad, PIN pad, set clock, add penalty.
import {ApiError, api, confirmDialog, dialogKeys, h, local, mm_ss, onState, openDialog, repeatOnHold, setState, state, t, teamName, toast, typedTime} from './core.js';

// ---- number keypad ----------------------------------------------------------------------------------
/** A 3x4 keypad. onKey receives '0'..'9', 'back' or 'clear'. */
export function keypad(onKey, {okLabel, onOk} = {}) {
  const keys = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'back', '0', onOk ? 'ok' : 'clear'];
  const label = k => ({back: '⌫', clear: 'C', ok: okLabel || t('common.ok')}[k] || k);
  return h('div.keypad', keys.map(k => h('button.btn.key' + (k === 'ok' ? '.btn-blue' : ''), {
    'aria-label': k === 'back' ? t('keypad.back') : k === 'clear' ? t('keypad.clear') : label(k),
    onclick: () => (k === 'ok' ? onOk() : onKey(k)),
  }, label(k))));
}

/** Physical keyboard for a keypad: digits, Backspace, Delete (clear), Enter (ok). */
export function keypadKeys(el, onKey, onOk) {
  return dialogKeys(el, e => {
    if (/^\d$/.test(e.key)) onKey(e.key);
    else if (e.key === 'Backspace') onKey('back');
    else if (e.key === 'Delete') onKey('clear');
    else if (e.key === 'Enter' && onOk) onOk();
    else return false;
  });
}

// ---- PIN pad ------------------------------------------------------------------------------------------
/** PIN entry with dots. onSubmit(pin) may return a promise; resolve false to shake and clear. */
export function pinPad({title, onSubmit, okLabel}) {
  let pin = '';
  const dots = h('div.pin-dots', {'aria-live': 'polite'});
  const msg = h('p.pin-msg');
  const render = () => {
    dots.replaceChildren(...Array.from({length: Math.max(4, pin.length)}, (_, i) => h('span.pin-dot' + (i < pin.length ? '.on' : ''))));
  };
  const submit = async () => {
    if (!pin) return;
    const ok = await onSubmit(pin);
    if (ok === false) {
      el.classList.remove('shake'); void el.offsetWidth; el.classList.add('shake');
      msg.textContent = t('admin.pinWrong');
    }
    pin = ''; render();
  };
  const el = h('div.pin-pad', title ? h('h2.pin-title', title) : null, dots, msg,
    keypad(k => {
      msg.textContent = '';
      if (k === 'back') pin = pin.slice(0, -1);
      else if (k === 'clear') pin = '';
      else if (pin.length < 8) pin += k;
      render();
    }, {okLabel: okLabel || t('common.ok'), onOk: submit}));
  render();
  return el;
}

// ---- a time as MM:SS --------------------------------------------------------------------------------
/** Minutes and seconds with arrows and the number keypad; the laptop keyboard works too: digits, Backspace, Delete, Enter, arrows
 * (Shift = minutes). ``start`` and ``max`` in seconds; ``onChange(seconds)`` at every change and once at the start. */
function timeEntry(el, {start, max, onChange, onEnter}) {
  let sec = Math.min(max, start);
  const mmEl = h('output.clock-digits'), ssEl = h('output.clock-digits');
  const typed = typedTime();
  const render = () => {
    const [m, s] = mm_ss(sec).split(':');
    mmEl.textContent = m; ssEl.textContent = s;
    board.classList.toggle('typing', typed.active);
    onChange(sec);
  };
  const change = d => { typed.reset(); sec = Math.max(0, Math.min(max, sec + d)); render(); };
  const onKey = k => {
    if (k === 'back') typed.back();
    else if (k === 'clear') typed.clear();
    else typed.press(k);
    const v = typed.seconds();
    sec = v === null ? 0 : Math.min(max, v);
    render();
  };
  dialogKeys(el, e => {
    if (/^\d$/.test(e.key)) onKey(e.key);
    else if (e.key === 'Backspace') onKey('back');
    else if (e.key === 'Delete') onKey('clear');
    else if (e.key === 'Enter') return void onEnter();
    else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') return void change((e.key === 'ArrowUp' ? 1 : -1) * (e.shiftKey ? 60 : 1));
    else return false;
  });
  const arrow = (label, cls, glyph, d) => repeatOnHold(h('button.btn.btn-large.' + cls, {'aria-label': label}, glyph), () => change(d));
  const col = (label, d, digits) => h('div.clock-col',
    arrow(label + ' +', 'step-up', '▲', d), digits, arrow(label + ' −', 'step-down', '▼', -d));
  const board = h('div.clock-board', {role: 'timer'}, col(t('clock.minutes'), 60, mmEl), h('span.clock-colon', ':'), col(t('clock.seconds'), 1, ssEl));
  const set = h('div.clock-set', board, keypad(onKey));
  render();
  return {el: set, seconds: () => sec};
}

// ---- the start/stop key of the game views ------------------------------------------------------------
/** The key shows the clock's state (#623): red "Uhr steht", green "Uhr läuft"; the accessible name adds what a tap does. */
export function paintClockKey(key, s) {
  const timeout = s.timeout.active, running = s.clock.running && !timeout;
  key.classList.toggle('running', running);
  key.classList.toggle('timeout', timeout);
  key.children[0].textContent = t(timeout ? 'game.endTimeout' : running ? 'game.clockRunning' : 'game.clockStopped');
  const aria = running ? 'game.clockRunningAria' : s.phase !== 'intermission' ? 'game.clockStoppedAria'
    : s.intermission.resumes ? 'game.clockResumeAria' : 'game.clockNextAria';
  if (timeout || s.phase === 'final') key.removeAttribute('aria-label');
  else key.setAttribute('aria-label', t(aria));
}

/** The clock stands at the end of its period where Start would continue it, so Start does nothing (#621, counting down #628). */
function stuckAtEnd(s) {
  const c = s?.clock;
  return !!c && !c.running && (c.elapsed_exact ?? c.elapsed) >= c.period_length
    && (s.phase === 'game' || (s.phase === 'intermission' && s.intermission.resumes));
}

/** Start or stop the clock. At the end of the period, say why it does not start and offer the start of the period; setting it
 * does not start it. The question goes away when another device moves the game on, and the answer is checked against the
 * server's state: a clock that runs again is never set back. */
export async function toggleClock() {
  if (!stuckAtEnd(state)) return api('/api/clock/toggle', {}).then(setState).catch(() => {});
  const {period} = state, {count_down: down, period_length: length} = state.clock;
  const same = s => stuckAtEnd(s) && s.period === period && s.clock.count_down === down && s.clock.period_length === length;
  const time = down ? mm_ss(length) : '0:00';
  let off;
  openDialog({
    title: t('common.confirmTitle'),
    className: 'dialog-small',
    backdropGuardMs: 500,      // the second tap of a double tap on the key lands on the backdrop
    onClose: () => off(),
    body: (el, close) => {
      off = onState(s => { if (!same(s)) close(); });
      const apply = async () => {
        close();
        const now = await api('/api/state').catch(() => null);
        if (!now) return;
        setState(now);
        if (same(now)) await api('/api/clock', {display: time}).then(setState).catch(() => {});
      };
      el.append(
        h('p.dialog-text', down ? t('clock.atEndTextDown', {time}) : t('clock.atEndText', {time: mm_ss(length)})),
        h('div.dialog-actions',
          h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')),
          h('button.btn.btn-large.btn-blue', {onclick: apply}, t('clock.atEndReset', {time}))));
    },
  });
}

// ---- set clock --------------------------------------------------------------------------------------
// ``reopen`` (#378, "Uhr korrigieren"): after a period end (the final after it, or the break after a middle period) the
// time applied opens that period again in the same step (POST /api/period/undo-end with the time). The title says the time
// left to play as it changes, so a counting-up clock (the dialog shows the time played, 19:55) cannot be mistaken for the
// board's last-minute display of the time left (0:05, #259). Abbrechen changes nothing.
export function clockDialog({reopen = false} = {}) {
  if (!state) return;
  const maxSec = Math.round(state.clock.period_length);
  const countDown = !!state.clock.count_down;
  const start = Math.floor(state.clock.seconds);
  openDialog({
    title: t(reopen ? 'clock.correctTitle' : countDown ? 'clock.title' : 'clock.titleUp'),
    className: 'dialog-clock' + (reopen ? ' dialog-reopen' : ''),
    body: (el, close) => {
      const title = el.parentElement && el.parentElement.querySelector('.dialog-header h2');
      const apply = () => api(reopen ? '/api/period/undo-end' : '/api/clock', {display: mm_ss(entry.seconds())}).then(s => { setState(s); close(); }).catch(() => {});
      const entry = timeEntry(el, {start, max: maxSec, onEnter: apply, onChange: sec => {
        if (reopen && title) title.textContent = t(countDown ? 'clock.correctLeft' : 'clock.correctLeftUp', {left: mm_ss(countDown ? sec : maxSec - sec)});
      }});
      // after "Spiel beginnen", before the first start: what the board shows until then (time of day by default)
      const pre = !reopen && state.prestart?.active ? (() => {
        const seg = on => h('button.btn.btn-large.clock-prestart-opt', {type: 'button', 'aria-pressed': String(!!state.prestart.time === on),
          onclick: () => api('/api/prestart', {time: on}).then(s => {
            setState(s);
            row.querySelectorAll('.clock-prestart-opt').forEach((b, i) => b.setAttribute('aria-pressed', String(!!s.prestart?.time === (i === 0))));
          }).catch(() => {})}, t(on ? 'prestart.time' : 'prestart.game'));
        const row = h('div.clock-prestart', h('span.muted', t('prestart.board')), seg(true), seg(false));
        return row;
      })() : null;
      el.append(
        ...(pre ? [pre] : []),
        entry.el,
        h('div.dialog-actions',
          h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')),
          h('button.btn.btn-large.btn-blue', {onclick: apply}, t('clock.apply'))));
    },
  });
}

/** "Countdown stellen" (#420): the time of the countdown before the game, entered as with "Uhr stellen", 0:01 to 60:00. A countdown that
 * runs goes on from the new time; one that runs by itself moves the planned start with it (the server does both). */
export function countdownDialog(seconds, max) {
  openDialog({
    title: t('pre.setTimeTitle'),
    className: 'dialog-clock dialog-countdown',
    body: (el, close) => {
      const apply = () => { if (entry.seconds() > 0) api('/api/pregame', {seconds: entry.seconds()}).then(s => { setState(s); close(); }).catch(() => {}); };
      const ok = h('button.btn.btn-large.btn-blue', {onclick: apply}, t('clock.apply'));
      const entry = timeEntry(el, {start: seconds, max, onEnter: apply, onChange: sec => { ok.disabled = sec < 1; }});
      el.append(entry.el, h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')), ok));
    },
  });
}

// ---- add penalty ------------------------------------------------------------------------------------
// 5+SD (match penalty, game misconduct): the board runs 5 minutes; "SD" is kept on this device only.
const SD_KEY = 'sdMarks';
export function sdMarks() { return local.get(SD_KEY, []); }
export function isSd(team, p) {
  return p && p.remaining > 0 && p.length >= 300 && p.length < 600 &&
    sdMarks().some(m => m.team === team && m.number === (p.number ?? null));
}
function addSd(team, number) {
  const live = sdMarks().filter(m => Date.now() - m.at < 3 * 3600 * 1000);
  live.push({team, number: number ?? null, at: Date.now()});
  local.set(SD_KEY, live);
}

// One API call per kind. 2+10 is one call (misconduct: true), so the server chains the 10 to exactly that minor.
// Any kind with a 10 needs the player number: a misconduct without a number is not valid on the scoresheet.
export const PENALTY_KINDS = [
  {id: '2', minutes: 2},
  {id: '2+2', minutes: 2, double: true},
  {id: '2+10', minutes: 2, misconduct: true, needsNumber: true},
  {id: '5', minutes: 5},
  {id: '10', minutes: 10, needsNumber: true},
  {id: '5+SD', minutes: 5, sd: true},
];

const penaltyExtras = [];
/** ``fn(box)`` runs for every penalty dialog that opens and may return a function that runs when it closes (tournament.js). */
export const onPenaltyDialog = fn => { penaltyExtras.push(fn); };

/** Enter a penalty. ``slot`` (#262, 0 or 1): the operator tapped that free penalty clock, so the team is fixed and the
 * penalty is sent for exactly that row; a 10 has no clock row and is off. When the row is taken by then (the server
 * answers 409), the operator is asked and may take the default seating instead. */
export function penaltyDialog(initialTeam, slot = null) {
  let team = initialTeam;
  let num = '';
  let ends = [];
  const aimed = slot === 0 || slot === 1;
  openDialog({
    title: aimed ? t('pen.addTitleSlot', {team: teamName(team), n: slot + 1}) : t('pen.addTitle'),
    className: 'dialog-penalty',
    onClose: () => ends.forEach(end => end?.()),
    body: (el, close) => {
      ends = penaltyExtras.map(fn => fn(el.parentNode));
      const display = h('output.pen-num');
      const teamBtns = {};
      const renderNum = () => {
        display.textContent = num ? '#' + num : t('pen.noNumber');
        display.classList.toggle('muted', !num);
      };
      const renderTeam = () => Object.entries(teamBtns).forEach(([k, b]) => {
        b.classList.toggle('selected', k === team);
        b.setAttribute('aria-pressed', String(k === team));
      });
      for (const k of ['home', 'guest']) {
        teamBtns[k] = h('button.btn.seg', {disabled: aimed, onclick: () => { team = k; renderTeam(); }}, teamName(k));
      }
      const submit = async (kind, row = aimed ? slot : null) => {
        if (row !== null && kind.minutes >= 10) return;
        const number = num === '' ? null : Number(num);
        if (number === null && kind.needsNumber) {
          toast(t('pen.numberRequired'));
          display.classList.remove('shake'); void display.offsetWidth; display.classList.add('shake');
          return;
        }
        try {
          const body = {team, minutes: kind.minutes, number, double: !!kind.double};
          if (kind.misconduct) body.misconduct = true;
          if (row !== null) body.slot = row;
          const s = await api('/api/penalty/add', body, row !== null ? {allow: [409]} : {});
          if (kind.sd) addSd(team, number);
          setState(s);
          toast(t('pen.added', {kind: t('pen.kind.' + kind.id), team: teamName(team), number: number ?? '-'}));
          close();
        } catch (e) {
          if (!(e instanceof ApiError) || e.status !== 409) return;            // (toast shown by api())
          if (typeof e.message === 'string' && /taken/.test(e.message)) {      // the row got taken meanwhile: offer the default seating
            if (await confirmDialog(t('pen.slotTaken', {n: row + 1}), {ok: t('pen.slotTakenOk')})) submit(kind, null);
          } else toast(typeof e.detail === 'object' && e.detail?.message ? e.detail.message : String(e.message), 'bad');   // multi-field, test mode
        }
      };
      renderNum(); renderTeam();
      const numKey = k => {
        if (k === 'back') num = num.slice(0, -1);
        else if (k === 'clear') num = '';
        else num = (num + k).replace(/^0(\d)/, '$1').slice(-2);
        renderNum();
      };
      // keyboard: digits = player number, H / G = team, Enter = 2 min
      dialogKeys(el, e => {
        if (/^\d$/.test(e.key)) numKey(e.key);
        else if (e.key === 'Backspace') numKey('back');
        else if (e.key === 'Delete') numKey('clear');
        else if (!aimed && (e.key === 'h' || e.key === 'H')) { team = 'home'; renderTeam(); }
        else if (!aimed && (e.key === 'g' || e.key === 'G')) { team = 'guest'; renderTeam(); }
        else if (e.key === 'Enter') submit(PENALTY_KINDS[0]);
        else return false;
      });
      el.append(h('div.pen-dialog-grid',
        h('div.pen-left',
          h('span.field-label', t('pen.player')),
          display,
          keypad(numKey),
          aimed ? null : h('p.muted.small.kbd-hint', t('pen.keyboardHint'))),
        h('div.pen-right',
          h('span.field-label', t('pen.team')),
          h('div.seg-row', teamBtns.home, teamBtns.guest),
          h('span.field-label', t('pen.length')),
          h('div.pen-kinds', PENALTY_KINDS.map(k => h('button.btn.btn-large.btn-penalty.pen-kind', {
            onclick: () => submit(k), dataset: {kind: k.id}, disabled: aimed && k.minutes >= 10,
          }, h('span.pen-kind-main', t('pen.kind.' + k.id)), h('small', t('pen.kindHint.' + k.id))))),
        )));
    },
  });
}
