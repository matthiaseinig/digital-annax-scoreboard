// Strafen: both teams side by side, two slots each plus the reserve card (the first waiting penalty, #121; DESIGN-PANEL 3.3).
// Scrolls only where the three cards do not fit (the bar with the way back stays on top).
import {api, confirmDialog, dialogKeys, h, mm_ss, mmss, onState, openDialog, repeatOnHold, setState, state, switchRow, t, teamName, toast, typedTime, ui} from './core.js';
import {isSd, keypad, keypadKeys, penaltyDialog} from './dialogs.js';
import {releaseBanner} from './game.js';
import {fitName} from './fitname.js';
import {icon} from './icons.js';
import {applyTeamColor} from './teamcolor.js';
import {oskEnabled} from './osk.js';
import {markGameKey, unlessLocked} from './multifield.js';
import {playerName} from './roster-names.js';

/** Time adjust steps of the edit dialogs, in seconds. */
const ADJ_STEPS = [-60, -10, -1, 1, 10, 60];

const post = (path, body) => api(path, body).then(setState).catch(() => {});

/** A penalty row is named by its slot (0, 1: the board's two rows) or by ``{pid}``: a waiting penalty, the third row
 * (reserve, #121). It looks and works like rows 1 and 2; the only difference is that the board does not show it. */
export const RESERVE = 'reserve';
const samePid = (a, b) => Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => x === b[i]);
/** The penalty a row names now (a slot's penalty, the waiting one with that pid), null when it is not there any more. */
export function penOf(team, ref, s = state) {
  if (typeof ref === 'number') return s[team].penalties[ref];
  if (!ref) return null;
  return (s[team].queued_penalties || []).find(p => samePid(p.pid, ref.pid)) || null;
}
/** The reserve row's penalty now: the first waiting minor or major as ``{pid}``, null when none waits. A 10 of the
 * reserve list is not on it: it has its own 10-min box beside the row (#249). */
export function reserveRef(team, s = state) {
  const q = (s[team].queued_penalties || []).find(p => !p.misconduct);
  return q && Array.isArray(q.pid) ? {pid: q.pid} : null;
}
/** The 10s of the reserve list (#249): a third 10 of the team, counting without a lamp ("ohne Punkt") or
 * waiting for its call (2+10). The first is in the third 10-min box. */
export const reserveTens = d => (d.queued_penalties || []).filter(p => p.misconduct && p.remaining > 0);
/** The API target of a penalty row, and its row number in titles (the reserve is row 3). */
const penTarget = ref => (typeof ref === 'number' ? {slot: ref} : {pid: ref.pid});
const rowNo = ref => (typeof ref === 'number' ? ref + 1 : 3);

/** Target of an edit: a penalty row (default) or a 10-min row (kind 'mis'). */
const editTarget = (kind, team, slot) => (kind === 'mis' ? ['/api/misconduct/edit', {team, row: slot}] : ['/api/penalty/edit', {team, ...penTarget(slot)}]);

export function numberDialog(team, slot, current, kind = 'pen') {
  let num = current == null ? '' : String(current);
  openDialog({
    title: t('pen.numberTitle', {team: teamName(team), slot: rowNo(slot)}),
    className: 'dialog-small dialog-keypad',
    body: (el, close) => {
      const out = h('output.pen-num');
      const render = () => { out.textContent = num ? '#' + num : t('pen.noNumber'); out.classList.toggle('muted', !num); };
      render();
      const onKey = k => {
        if (k === 'back') num = num.slice(0, -1);
        else if (k === 'clear') num = '';
        else num = (num + k).replace(/^0(\d)/, '$1').slice(-2);
        render();
      };
      const onOk = () => post(editTarget(kind, team, slot)[0], {...editTarget(kind, team, slot)[1], number: num === '' ? null : Number(num), set_number: true}).then(close);
      keypadKeys(el, onKey, onOk);
      el.append(out, keypad(onKey, {okLabel: t('common.save'), onOk}));
    },
  });
}

/** Player name of a penalty or 10-min row: a small dialog with one text field. Tapping the field opens the
 * full-screen on-screen keyboard editor (osk.js); its "Fertig" saves at once, otherwise Speichern / Enter. */
export function nameDialog(team, slot, current, kind = 'pen') {
  openDialog({
    title: t('pen.nameTitle', {team: teamName(team), slot: rowNo(slot)}),
    className: 'dialog-small dialog-pen-name',
    body: (el, close) => {
      const input = h('input.text-input', {type: 'text', maxlength: 40, value: current || '', 'aria-label': t('pen.name'), placeholder: t('pen.namePh')});
      const [path, target] = editTarget(kind, team, slot);
      const save = () => post(path, {...target, name: input.value.trim()}).then(close);
      input.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); save(); } });
      if (oskEnabled()) { input.addEventListener('change', save); input.setAttribute('data-autosave', ''); }
      el.append(input, h('div.pe-follow-row.pe-name-btns', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')), h('span'), h('span'),
        h('button.btn.btn-large.btn-blue', {onclick: save}, t('common.save'))));
      setTimeout(() => input.focus(), 0);
    },
  });
}

/** Remaining penalty time: keypad or keyboard, typed like the clock (130 = 1:30). */
export function penaltyTimeDialog(team, slot, current, kind = 'pen') {
  openDialog({
    title: t('pen.timeTitle', {team: teamName(team), slot: rowNo(slot)}),
    className: 'dialog-small dialog-keypad',
    body: (el, close) => {
      const typed = typedTime();
      let sec = Math.round(current);
      const out = h('output.pen-num');
      const render = () => { out.textContent = mm_ss(sec); out.classList.toggle('typing', typed.active); };
      const onKey = k => {
        if (k === 'back') typed.back();
        else if (k === 'clear') typed.clear();
        else typed.press(k);
        const v = typed.seconds();
        sec = v === null ? 0 : Math.min(20 * 60, v);
        render();
      };
      const onOk = () => post(editTarget(kind, team, slot)[0], {...editTarget(kind, team, slot)[1], remaining: sec}).then(close);
      keypadKeys(el, onKey, onOk);
      render();
      el.append(out, keypad(onKey, {okLabel: t('common.save'), onOk}), h('p.muted.small.kbd-hint', t('pen.timeHint')));
    },
  });
}


/** Edit one penalty (opened by a tap on its row on the Spiel page): time, number, hold, release, follow-up. ``slot``: 0, 1
 * or ``{pid}`` of a waiting penalty (the reserve row, the same dialog). Uses the same endpoints as the Strafen page. The
 * dialog follows the live state and closes when the penalty ends (a waiting one also when it moves up into a slot). */
export function penaltyEditDialog(team, slot) {
  let off = () => {};
  const at = penTarget(slot);
  openDialog({
    title: t('pen.editTitle', {team: teamName(team), slot: rowNo(slot)}),
    className: 'dialog-wide dialog-pen-edit',
    onClose: () => off(),
    body: (el, close) => {
      const cur = () => penOf(team, slot) || {};
      const num = h('span.pe-num'), name = h('span.pe-name'), time = h('span.pe-time'), tags = h('span.pe-tags');
      const bar = h('span.g-pen-bar', h('i'));
      const board = h('div.pe-board', h('div.pe-id', num, name), h('div.pe-right', time, tags), bar);
      const adj = ADJ_STEPS.map(d => repeatOnHold(h('button.btn.btn-large.p-adj', {'aria-label': t('pen.adjust', {d})},
        t(d < 0 ? 'pen.minus' : 'pen.plus', {v: Math.abs(d) >= 60 ? '1:00' : Math.abs(d) + ' s'})),
      () => post('/api/penalty/edit', {team, ...at, adjust: d})));
      const hold = h('button.btn.btn-large', {title: t('pen.held'), onclick: () => post('/api/penalty/edit', {team, ...at, hold: !cur().hold})}, t('pen.hold'));
      const release = h('button.btn.btn-large.btn-danger', {onclick: async () => {
        const p = cur();
        if (await confirmDialog(t('pen.releaseConfirm', {team: teamName(team), number: p.number != null ? '#' + p.number : ''}))) {
          await post('/api/penalty/clear', {team, ...at});
          close();
        }
      }}, t('pen.release'));
      const follow = [2, 5].map(m => h('button.btn.btn-large.btn-penalty', {onclick: async () => {
        try {
          setState(await api('/api/penalty/add', {team, minutes: m, number: cur().number ?? null, double: false}));
          toast(t('pen.added', {kind: t('pen.kind.' + m), team: teamName(team), number: cur().number ?? '-'}));
        } catch { /* toast shown */ }
      }}, t('pen.followAdd', {m})));
      el.append(board,
        h('div.pe-grid',
          h('div.pe-adjs.pe-adj6', ...adj),
          h('div.pe-adjs.pe-acts',
          h('button.btn.btn-large', {onclick: () => penaltyTimeDialog(team, slot, cur().remaining)}, t('pen.editTime')),
          h('button.btn.btn-large', {onclick: () => numberDialog(team, slot, cur().number)}, t('pen.editNumber')),
          h('button.btn.btn-large', {onclick: () => nameDialog(team, slot, cur().name)}, t('pen.editName')),
            hold, release),
          h('div.pe-follow', h('span.field-label', t('pen.followUp') + ' (' + t('pen.followUpHint').replace(/\.$/, '').toLowerCase() + ')'),
            h('div.pe-follow-row', ...follow, h('span'), h('button.btn.btn-large.btn-blue', {onclick: () => close()}, t('pen.done'))))));
      const update = s => {
        const p = penOf(team, slot, s);
        if (!p || !(p.remaining > 0)) { close(); return; }
        num.textContent = p.number != null ? '#' + p.number : t('game.noNumber');
        name.textContent = p.name || playerName(team, p.number);
        time.textContent = mmss(p.remaining);
        const tg = [];
        if (typeof slot !== 'number') tg.push(t('pen.waiting'));
        if (p.length) tg.push(t('pen.lengthMin', {m: Math.round(p.length / 60)}));
        if (p.follow > 0) tg.push('+' + mmss(p.follow));
        if (isSd(team, p)) tg.push(t('pen.sd'));
        tags.textContent = tg.join(' · ');
        bar.firstChild.style.width = Math.round(Math.max(0, Math.min(1, p.remaining / Math.max(p.length || p.remaining, p.remaining))) * 100) + '%';
        hold.classList.toggle('selected', !!p.hold);
        hold.setAttribute('aria-pressed', String(!!p.hold));
      };
      update(state);
      off = onState(update);
    },
  });
}

/** The two "10 Min" lamps of one team on the XD 280: lamp 1 belongs to 10-min row 1, lamp 2 to row 2. A waiting
 * misconduct (2+10) keeps its lamp dark. A hand-set indicator (no misconduct running) lights lamp 1, as on the board. */
export function lamps(d) {
  const rows = d.misconduct_rows || [0, 1].map(i => ({number: null, name: '', remaining: (d.misconducts || [0, 0])[i], length: 0, waiting: false, lamp: (d.misconducts || [0, 0])[i] > 0}));
  const manual = !!d.ten_min && !rows[0].lamp && !rows[1].lamp;
  // ``lit``: the lamp as the board shows it now, blinking in a 10's last 10 s (#249); an older server: its ``lamp``
  return rows.map((r, i) => ({...r, on: (r.lit ?? r.lamp) || (manual && i === 0), manual: manual && i === 0 && !r.lamp}));
}

/** Release / adjust one 10-min row (opened by a tap on its slot). Same layout as the penalty edit dialog. */
export function misconductDialog(team, row) {
  let off = () => {};
  openDialog({
    title: t('mis.editTitle', {team: teamName(team), n: row + 1}),
    className: 'dialog-wide dialog-pen-edit',
    onClose: () => off(),
    body: (el, close) => {
      const cur = () => state[team].misconduct_rows[row];
      const num = h('span.pe-num'), name = h('span.pe-name'), time = h('span.pe-time'), tags = h('span.pe-tags');
      const bar = h('span.g-pen-bar', h('i'));
      const board = h('div.pe-board', h('div.pe-id', num, name), h('div.pe-right', time, tags), bar);
      const post2 = body => post('/api/misconduct/edit', {team, row, ...body});
      const adj = ADJ_STEPS.map(d => repeatOnHold(h('button.btn.btn-large.p-adj', {'aria-label': t('pen.adjust', {d})},
        t(d < 0 ? 'pen.minus' : 'pen.plus', {v: Math.abs(d) >= 60 ? '1:00' : Math.abs(d) + ' s'})), () => post2({adjust: d})));
      const release = h('button.btn.btn-large.btn-danger', {onclick: async () => {
        const r = cur();
        if (await confirmDialog(t('pen.releaseConfirm', {team: teamName(team), number: r.number != null ? '#' + r.number : ''}))) {
          await post('/api/misconduct/clear', {team, row});
          close();
        }
      }}, t('pen.release'));
      el.append(board,
        h('div.pe-grid',
          h('div.pe-adjs.pe-adj6', ...adj),
          h('div.pe-adjs.pe-acts',
            h('button.btn.btn-large', {onclick: () => penaltyTimeDialog(team, row, cur().remaining, 'mis')}, t('pen.editTime')),
            h('button.btn.btn-large', {onclick: () => numberDialog(team, row, cur().number, 'mis')}, t('pen.editNumber')),
            h('button.btn.btn-large', {onclick: () => nameDialog(team, row, cur().name, 'mis')}, t('pen.editName')),
            release),
          h('div.pe-follow', h('div.pe-follow-row', h('span'), h('button.btn.btn-large.btn-blue', {onclick: () => close()}, t('pen.done'))))));
      const update = s => {
        const r = s[team].misconduct_rows[row];
        if (!(r.remaining > 0)) { close(); return; }
        num.textContent = r.number != null ? '#' + r.number : t('game.noNumber');
        name.textContent = r.name || playerName(team, r.number);
        time.textContent = mmss(r.remaining);
        tags.textContent = r.waiting ? t('pen.waiting') : '';
        bar.firstChild.style.width = Math.round(Math.max(0, Math.min(1, r.remaining / Math.max(r.length || r.remaining, r.remaining))) * 100) + '%';
      };
      update(state);
      off = onState(update);
    },
  });
}

/** The square 10-min tile at the right end of penalty row ``row + 1`` (first misconduct in row 1, second in row 2, home and guest alike):
 * lamp, number, time or "wartet", bar. A running one opens its dialog, a free one enters a penalty. Display only: the same
 * misconduct_rows of the snapshot as before. ``row`` 2 (#249): the third box, beside the reserve row: the first 10 of the
 * reserve list, which has no lamp on the board ("ohne Punkt" while it counts, "wartet" while its 2 runs), "+n" when
 * more 10s are in the list. A tap opens its edit dialog by pid, as the reserve row does. */
export function misconductTile(team, row) {
  const third = row === 2;
  const lamp = h('span.lamp', t('board.tenMin'));
  const num = h('span.m-num'), time = h('span.m-time');
  const cur = () => (third ? reserveTens(state[team])[0] : state[team].misconduct_rows[row]);
  const el = h('button.m-tile' + (third ? '.m-tile-third' : ''), {title: third ? t('mis.third') : t('pen.lamp', {n: row + 1}), onclick: () => {
    const r = cur();
    if (!(r && r.remaining > 0)) penaltyDialog(team);
    else if (third) penaltyEditDialog(team, {pid: r.pid});
    else misconductDialog(team, row);
  }}, lamp, num, time, h('span.m-bar', h('i')));
  return {el, update(d, l) {
    const tens = third ? reserveTens(d) : [];
    const r = (third ? tens[0] : d.misconduct_rows[row]) || {remaining: 0, waiting: false};
    const on = r.remaining > 0;
    const unlit = third && on && !r.waiting;            // counts, but the board has no lamp for it (yet)
    el.classList.toggle('on', on);
    el.classList.toggle('waiting', !!r.waiting || unlit);
    el.classList.toggle('unlit', unlit);
    lamp.classList.toggle('on', !third && !!l.on);
    num.textContent = on ? (r.number != null ? '#' + r.number : t('game.noNumber')) + (tens.length > 1 ? ' +' + (tens.length - 1) : '') : '';
    lamp.textContent = r.waiting ? t('pen.waiting') : unlit ? t('mis.noLamp') : t('board.tenMin');
    time.textContent = on ? mmss(r.remaining) : t('pen.free');
    el.querySelector('.m-bar i').style.width = on && !r.waiting ? Math.round(Math.max(0, Math.min(1, r.remaining / Math.max(r.length || r.remaining, r.remaining))) * 100) + '%' : '0';
    el.setAttribute('aria-label', on ? t('pen.openEdit') + (unlit ? ' (' + t('mis.noLamp') + ')' : '') : t('mis.free'));
  }};
}

/** The three 10-min tiles of a team (lamp 1, lamp 2, the reserve list's first 10) and the one call that paints them. */
export function misconductTiles(team) {
  const tiles = [0, 1, 2].map(row => misconductTile(team, row));
  return {tiles: tiles.map(x => x.el), update(d) { const ls = lamps(d); tiles.forEach((x, i) => x.update(d, ls[i] || {})); }};
}

/** An early period end skips the rest of the period, and every penalty runs on to the period's end as in hockey-online
 * (#206): true when one of them (a running minor, a counting 10 on a lamp or in the reserve) expires in the skipped time. */
export function penaltiesExpireInSkip(s) {
  // the board shows whole seconds: a penalty that ends at the buzzer (to the shown second) expires, whatever the tenths say.
  // From the exact time: ``elapsed`` is rounded to a tenth, so 1170.97 would count as 1171 and the skip come out 1 s short (#211)
  const skip = Math.ceil(s.clock.period_length - 1e-6) - Math.floor((s.clock.elapsed_exact ?? s.clock.elapsed) + 1e-6);
  if (!(skip > 0)) return false;
  const ends = x => x.remaining > 0 && Math.ceil(x.remaining - 1e-6) <= skip;
  return ['home', 'guest'].some(side => {
    const d = s[side];
    return d.penalties.some(ends) || d.misconduct_rows.some(r => !r.waiting && ends(r))
      || (d.queued_penalties || []).some(p => p.misconduct && !p.waiting && ends(p));
  });
}

/** The question before "Drittel beenden"; it says what happens to the penalties when one would expire (#206). */
export function endPeriodQuestion(s) {
  return t(penaltiesExpireInSkip(s) ? 'game.endPeriodConfirmPenalties' : 'game.endPeriodConfirm', {n: s.period});
}

/** "Nächstes Drittel": from a live period or a break in the middle of one it ends the period early, so it asks the same
 * question as "Drittel beenden"; from the break after a natural period end it asks nothing (null). */
export function nextPeriodQuestion(s) {
  return s.phase === 'intermission' && !(s.intermission && s.intermission.resumes) ? null : endPeriodQuestion(s);
}

/** Tags of a waiting penalty's row: "wartet", and "+n" when n more minors or majors wait behind it (the 10s of the
 * reserve list are in the third 10-min box, #249). */
export function waitingTags(d) {
  const more = (d.queued_penalties ? d.queued_penalties.filter(p => !p.misconduct).length : (d.queued || 0)) - 1;
  return [t('pen.waiting'), ...(more > 0 ? [t('pen.reserveMore', {n: more})] : [])];
}

/** One penalty row of the Strafen page: slot 0, 1 or RESERVE (the first waiting penalty, by its pid: #121). */
function slotCard(team, slot) {
  const reserve = slot === RESERVE;
  const ref = () => (reserve ? reserveRef(team) : slot);
  const cur = () => { const r = ref(); const p = r == null ? null : penOf(team, r); return p && p.remaining > 0 ? p : null; };
  const num = markGameKey(h('button.btn.p-num', {onclick: () => { const p = cur(); if (p) numberDialog(team, ref(), p.number); }}));
  const time = markGameKey(h('button.btn.btn-quiet.p-time', {onclick: () => {
    const p = cur();
    if (p) penaltyTimeDialog(team, ref(), p.remaining);
    else if (reserve) penaltyDialog(team);        // nothing waits: a new penalty (it waits only when both slots are taken)
    else penaltyTimeDialog(team, slot, 120);
  }}));
  const tags = h('span.p-tags');
  const hold = markGameKey(h('button.btn.p-hold', {title: t('pen.held'), onclick: () => { const p = cur(); if (p) post('/api/penalty/edit', {team, ...penTarget(ref()), hold: !p.hold}); }}, t('pen.hold')));
  const release = markGameKey(h('button.btn.p-release', {
    onclick: async () => {
      const p = cur(), r = ref();
      if (!p) return;
      if (await confirmDialog(t('pen.releaseConfirm', {team: teamName(team), number: p.number != null ? '#' + p.number : ''}))) {
        post('/api/penalty/clear', {team, ...penTarget(r)});
      }
    },
  }, t('pen.release')));
  const adj = [-60, -10, 10, 60].map(d => repeatOnHold(markGameKey(h('button.btn.p-adj', {'aria-label': t('pen.adjust', {d})}, t(d < 0 ? 'pen.minus' : 'pen.plus', {v: Math.abs(d) >= 60 ? '1:00' : Math.abs(d) + ' s'}))),
    unlessLocked(() => { const r = ref(); if (r != null && cur()) post('/api/penalty/edit', {team, ...penTarget(r), adjust: d}); })));
  const el = h('div.p-slot' + (reserve ? '.p-slot-reserve' : ''),
    h('div.p-row', h('span.p-slot-label', reserve ? t('pen.reserve') : t('pen.slot', {n: slot + 1})), num, time, tags, hold, release),
    h('div.p-row.p-adjs', ...adj));
  return {
    el,
    /** ``p``: the row's penalty (a free one: remaining 0); ``extra``: tags in front (a waiting penalty's) */
    update(p, extra = []) {
      const on = p.remaining > 0;
      el.classList.toggle('on', on);
      el.classList.toggle('held', on && p.hold);
      num.textContent = on ? (p.number != null ? '#' + p.number : t('pen.setNumber')) : '-';
      num.disabled = !on;
      time.textContent = on ? mmss(p.remaining) + (p.follow > 0 ? ' + ' + mmss(p.follow) : '') : t('pen.free');
      const tg = on ? [...extra] : [];
      if (on && p.length && !extra.length) tg.push(t('pen.lengthMin', {m: Math.round(p.length / 60)}));   // waiting: its time is its length
      if (isSd(team, p)) tg.push(t('pen.sd'));
      tags.textContent = tg.join(' · ');
      hold.disabled = release.disabled = !on;
      hold.classList.toggle('selected', on && p.hold);
      hold.setAttribute('aria-pressed', String(on && p.hold));
      adj.forEach(b => { b.disabled = !on; });
    },
  };
}

function teamCol(team) {
  const slots = [0, 1].map(i => slotCard(team, i));
  const ten = h('button.btn.p-ten', {onclick: () => post('/api/tenmin', {team, on: !state[team].ten_min})});
  const ms = misconductTiles(team);
  // the third row: the first waiting penalty, the same card as rows 1 and 2 (#121); beside it the third 10-min box (#249)
  const reserve = slotCard(team, RESERVE);
  const pName = h('span.p-name', teamName(team));
  const el = h('section.p-team.p-' + team, {'aria-label': teamName(team)},
    h('div.p-head', pName, ten),
    ...slots.map((s, i) => h('div.p-slot-row', s.el, ms.tiles[i])),
    h('div.p-slot-row.p-slot-row-reserve', reserve.el, ms.tiles[2]),
    markGameKey(h('button.btn.btn-penalty.p-add', {onclick: () => penaltyDialog(team)}, icon('penalty', 26), h('span', t('pen.add')))));
  return {
    el,
    update(s) {
      const d = s[team];
      applyTeamColor(el, d.color, team);
      fitName(pName, teamName(team), d.short);
      d.penalties.forEach((p, i) => slots[i].update(p));
      ms.update(d);
      ten.textContent = t('board.tenMin');
      ten.classList.toggle('selected', !!d.ten_min);
      ten.setAttribute('aria-pressed', String(!!d.ten_min));
      reserve.update(penOf(team, reserveRef(team, s), s) || {remaining: 0}, waitingTags(d));
    },
  };
}

export default {
  mount(view) {
    const home = teamCol('home'), guest = teamCol('guest');
    const banner = releaseBanner();
    const auto = switchRow(t('pen.autoRelease'), state ? state.auto_release : true, on => post('/api/penalty/auto-release', {on}), t('pen.autoReleaseHint'));
    // the bar with the back button is at the top (no frame around it, issue #112)
    view.append(h('div.page.page-pen', h('div.p-foot', h('button.btn.btn-quiet.p-back', {onclick: () => ui.navigate('#game')}, icon('back'), h('span', t('common.back'))), auto.el), home.el, guest.el));
    return {
      update(s) {
        home.update(s); guest.update(s); banner.update(s);
        if (document.activeElement !== auto.input) auto.input.checked = !!s.auto_release;
      },
    };
  },
};
