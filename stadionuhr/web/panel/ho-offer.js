// The StadionUhr offers itself to the matched hockey-online game (issue #196, stadionuhr/horelay/offer.py). Three parts:
//   offerCheck(trigger, referenceMs): the triggers (after an Eisplan adopt or a Start tap in the Eisplan column, after a mode
//     tile switched to a game mode, when the pregame page opens) ask the Pi to match the game and, on one strong match, offer
//     it (POST /api/ho/offer/check). Operators and admins only. Every trigger reaches the Pi whatever the phase (an offer
//     open, waiting or linked): the Pi decides whether the game changed and ends the old offer or its link.
//   offerCard(): the card on the pregame hub, painted from state.ho_offer: offered, waiting, linked, propose, choose, refused.
//     Nothing is shown while there is nothing to say (also for "none" and "unsynced": the code path stays in the sheet).
//   searchSection(close): "Spiel suchen" in the HockeyOnline sheet, the way back after "Nicht anbieten".
//   offerDialog({openSheet}) (#322): "Spiel auf Hockey Online gefunden im <Stadion>" in the game view, pregame and live. Not
//     modal: no scrim, no focus taken, the Space key stays the clock's; it lies over the top of the centre column and never
//     over the scores, the penalties, Start/Stop or "Spiel beginnen". "Stadionuhr verbinden" offers a game (with more fields
//     one button per free field: "Feld B"), "Abbrechen" closes it for those games (or withdraws the open offer), "Code
//     eingeben" opens the HockeyOnline sheet (the code path). An open offer shows "Wartet auf den Punktrichter"; a declined
//     one "Erneut anbieten". The pregame card keeps the rest (linked, a refusal of hockey-online).
//     That is the pregame. In a game (main loop decisions after PR #346) the dialog never opens by itself: offerMark() is a
//     small "HO" mark at the clock; a tap opens the same content as a dialog, only while the clock is stopped, and it closes
//     at once when the clock starts. The offer runs on in the background.
//   callsSection(close) (#382): "HockeyOnline wartet: A gegen B, 10:30", the games a scorekeeper has open in HockeyOnline at this
//     venue (state.ho_offer.calls), as large tap targets at the top of the HockeyOnline sheet; a tap offers that game (with
//     more fields one button per free field). The dialog shows them too while there is nothing else to say.
//   connectEntry(close): "Mit Hockey Online verbinden" for the Modus menu (POST /api/ho/offer/connect; the clock stays).
import {api, h, isOperator, onState, openDialog, setState, state, t, toast} from './core.js';
import {errText} from './light.js';

const SHOWN = new Set(['linked', 'refused']);     // the card; the dialog has offered, waiting, propose, choose and "declined"
const REPEAT_MS = 4000;          // the pregame page opening twice within this is one (a state push can touch the page twice)
let busy = false, queued = null, lastKey = '', lastAt = 0;

/** The game in words: "EV Nordstadt gegen EC Südhafen, 19:30". */
export const gameLine = g => t('ho.vs', {home: g.home || '?', guest: g.guest || '?'}) + (g.time ? ', ' + g.time : '');

/** The Eisplan entry's reference time (its faceoff, else its start) in epoch ms, or undefined. */
export function entryReference(e) {
  const ms = Date.parse((e && (e.faceoff || e.start)) || '');
  return Number.isFinite(ms) ? ms : undefined;
}

function take(status) {
  if (status && typeof status === 'object' && state) setState({...state, ho_offer: status});
  return status;
}

/** A trigger. Never throws; asks only as an operator on a Pi that has the offers (state.ho_offer), in every phase. A trigger
 * that comes while one is on its way waits for it and goes next (the latest one; none is dropped). */
export async function offerCheck(trigger, referenceMs) {
  if (!isOperator() || !state?.ho_offer) return null;
  const key = trigger + ':' + (referenceMs || '');
  if (trigger === 'pregame' && key === lastKey && Date.now() - lastAt < REPEAT_MS) return null;
  lastKey = key; lastAt = Date.now();
  if (busy) { queued = [trigger, referenceMs]; return null; }
  busy = true;
  let out = null;
  try {
    for (let next = [trigger, referenceMs]; next; next = queued, queued = null) {
      const [tr, ref] = next;
      try {
        out = take(await api('/api/ho/offer/check', ref ? {trigger: tr, reference_ms: ref} : {trigger: tr}, {quiet: true}));
      } catch { out = null; }
    }
  } finally { busy = false; }
  return out;
}

async function call(path, body) {
  try { return take(await api(path, body ?? {}, {quiet: true})); } catch (e) { return {error: errText(e)}; }
}

/** The card. ``openSheet``: opens the HockeyOnline sheet (the code path, "Mit Code verbinden"). */
export function offerCard({openSheet} = {}) {
  const el = h('section.ho-offer', {hidden: true, 'aria-live': 'polite'});
  let key = '', working = false;
  const act = async (path, body) => {
    if (working) return;
    working = true; el.classList.add('is-busy');
    await call(path, body);
    working = false; el.classList.remove('is-busy');
  };
  const btn = (cls, label, onclick) => h('button.btn.' + cls, {onclick}, label);
  const another = () => btn('ho-offer-another', t('hooffer.another'), () => act('/api/ho/offer/another'));
  const dismiss = () => btn('ho-offer-dismiss', t('hooffer.dismiss'), () => act('/api/ho/offer/dismiss'));
  const head = (cls, title, sub) => h('div.ho-offer-text', h('span.ho-dot.' + cls), h('strong.ho-offer-title', title),
    sub ? h('small.muted.ho-offer-sub', sub) : null);

  function body(o) {
    switch (o.phase) {
      case 'offered':
        return [head('warn', t('hooffer.offered', {game: gameLine(o.offer)}), t('hooffer.offeredHint')),
          h('div.ho-offer-actions', another(), dismiss())];
      case 'waiting':
        return [head('warn', t('hooffer.waiting'), gameLine(o.offer))];
      case 'linked':
        return [head('ok', t('hooffer.linked', {game: gameLine(o.linked)}))];
      case 'propose': {
        const c = o.candidates[0];
        return [head('warn', t('hooffer.propose', {game: gameLine(c)}), t('hooffer.proposeHint')),
          h('div.ho-offer-actions', btn('ho-offer-pick.btn-blue', t('hooffer.offer'), () => act('/api/ho/offer/pick', {uuid: c.uuid})), dismiss())];
      }
      case 'choose':
        return [head('warn', t('hooffer.choose')),
          h('div.ho-offer-list', o.candidates.map(c => h('button.btn.ho-offer-cand', {onclick: () => act('/api/ho/offer/pick', {uuid: c.uuid})},
            h('strong', `${c.time || '--:--'}  ${c.home} - ${c.guest}`), h('small.muted', [c.league, c.live ? t('ho.todayLive') : ''].filter(Boolean).join(' · '))))),
          h('div.ho-offer-actions', dismiss())];
      default: {      // refused
        const r = o.refused || {};
        return [head('bad', t('hooffer.refused.' + r.code), (r.home ? gameLine(r) + '. ' : '') + t('hooffer.codeStays')),
          h('div.ho-offer-actions', openSheet ? btn('ho-offer-code', t('hooffer.withCode'), openSheet) : null,
            btn('ho-offer-search', t('hooffer.search'), () => act('/api/ho/offer/check', {trigger: 'search'})))];
      }
    }
  }

  return {
    el,
    update(s) {
      const o = s.ho_offer;
      const show = !!o && isOperator() && !o.multi && SHOWN.has(o.phase) && !(o.phase === 'refused' && o.refused?.code === 'declined');
      const next = show ? JSON.stringify([o.phase, o.offer, o.candidates, o.refused, o.linked]) : '';
      el.hidden = !show;
      if (next === key) return;
      key = next;
      el.dataset.phase = show ? o.phase : '';
      el.replaceChildren(...(show ? body(o).filter(Boolean) : []));
    },
  };
}

/** The calls to show: not while another phase has something to say (single field), only with a free field (more fields). */
export function callRows(o) {
  if (!o || !o.enrolled || !isOperator() || !(o.calls || []).length) return [];
  if (o.multi) return o.free?.length ? o.calls : [];
  return o.phase === 'idle' ? o.calls : [];
}

/** The fields a tap on a call may connect: the one the call names, else every free one; [null] with one field. */
const callFields = (o, row) => (o.multi ? (row.field ? [row.field] : o.free || []) : [null]);

/** "HockeyOnline wartet" for the top of the HockeyOnline sheet: one large button per call (and field). */
export function callsSection(close) {
  const list = h('div.ho-calls-list');
  const el = h('section.pg-sheet-sec.ho-calls', {hidden: true, 'aria-live': 'polite'}, h('h3', t('hooffer.calls.title')),
    h('p.muted', t('hooffer.calls.hint')), list);
  let key = '', working = false;
  const pick = async (row, field) => {
    if (working) return;
    working = true; el.classList.add('is-busy');
    const r = await call('/api/ho/offer/pick', field ? {uuid: row.uuid, field} : {uuid: row.uuid});
    working = false; el.classList.remove('is-busy');
    if (r?.error) toast(r.error, 'bad'); else close?.();
  };
  return {el, update(s) {
    const o = s.ho_offer, rows = callRows(o);
    const next = JSON.stringify([rows, o?.free, o?.multi]);
    el.hidden = !rows.length;
    if (next === key) return;
    key = next;
    list.replaceChildren(...rows.flatMap(row => callFields(o, row).map(f => {
      const text = t('hooffer.calls.waits', {game: gameLine(row)});
      return h('button.btn.btn-blue.btn-large.ho-call-pick', {type: 'button', 'data-uuid': row.uuid, 'aria-label': (f ? t('hooffer.dlg.field', {field: f}) + ': ' : '') + text,
        onclick: e => { e.currentTarget.blur(); pick(row, f); }},
      f ? h('small', t('hooffer.dlg.field', {field: f})) : null, h('strong', text), row.league ? h('small.muted', row.league) : null);
    })));
  }};
}

/** "Spiel suchen" for the HockeyOnline sheet: lists the games of the venue for one tap (the pregame card shows them). */
export function searchSection(close) {
  const note = h('p.muted', {hidden: true});
  const go = h('button.btn.btn-blue.ho-offer-find', {onclick: async () => {
    go.disabled = true;
    const r = await call('/api/ho/offer/check', {trigger: 'search'});
    go.disabled = false;
    if (r.error) { note.textContent = r.error; note.hidden = false; return; }
    if (['propose', 'choose', 'offered', 'refused'].includes(r.phase)) { close?.(); return; }
    note.textContent = t('hooffer.none'); note.hidden = false;
  }}, t('hooffer.find'));
  const el = h('section.pg-sheet-sec.ho-offer-sec', {hidden: true}, h('h3', t('hooffer.title')), h('p.muted', t('hooffer.findHint')), go, note);
  return {el, update(s) {
    const o = s.ho_offer;
    el.hidden = !(o && o.enrolled && isOperator() && ['idle', 'off', 'refused', 'propose', 'choose'].includes(o.phase));
  }};
}

/** Does the dialog have something to say? (the same rule for every panel) */
export function dialogWanted(o) {
  if (!o || !o.enrolled || !isOperator()) return false;
  if (o.multi) {
    return (o.candidates?.length > 0 && o.free?.length > 0)
      || (o.fields || []).some(f => ['offered', 'waiting'].includes(f.phase) || (f.phase === 'refused' && f.refused?.code === 'declined'));
  }
  return ['propose', 'choose', 'offered', 'waiting'].includes(o.phase) || (o.phase === 'refused' && o.refused?.code === 'declined')
    || callRows(o).length > 0;
}

/** The dialog's content (shared by the pregame card and the game's dialog opened from the "HO" mark): [title, ...nodes].
 * ``busy``: the element that dims while a request runs. */
function dialogParts(o, {openSheet, busy}) {
  let working = false;
  const act = async (path, body) => {
    if (working) return;
    working = true; busy?.classList.add('is-busy');
    const r = await call(path, body);
    working = false; busy?.classList.remove('is-busy');
    if (r?.error) toast(r.error, 'bad');
  };
  // a tap never leaves the focus on a button of the dialog: the Space key stays Start/Stop (game.js)
  const btn = (cls, label, path, body) => h('button.btn.' + cls, {type: 'button', onclick: e => { e.currentTarget.blur(); act(path, body); }}, label);
  const code = () => (openSheet ? h('button.btn.ho-dlg-code', {type: 'button', onclick: e => { e.currentTarget.blur(); openSheet(); }}, t('hooffer.dlg.code')) : null);
  const cancel = body => btn('ho-dlg-cancel', t('hooffer.dlg.cancel'), '/api/ho/offer/dismiss', body);
  const title = o.venue ? t('hooffer.dlg.title', {venue: o.venue}) : t('hooffer.dlg.titlePlain');
  const words = (g, field) => h('div.ho-dlg-text', h('span.ho-dlg-game', (field ? t('hooffer.dlg.field', {field}) + ': ' : '') + gameLine(g)),
    g.league ? h('small.muted.ho-dlg-league', g.league) : null);
  const stateLine = (cls, text) => h('small.ho-dlg-state', h('span.ho-dot.' + cls), text);
  const fieldName = f => t('hooffer.dlg.field', {field: f});
  const actions = (...b) => h('div.ho-dlg-actions', ...b.filter(Boolean));
  const callCands = callRows(o).map(c => h('div.ho-dlg-cand', h('div.ho-dlg-text', h('span.ho-dlg-game', t('hooffer.calls.waits', {game: gameLine(c)}))),
    h('div.ho-dlg-fields', callFields(o, c).map(f => btn('ho-dlg-connect.btn-blue', f ? fieldName(f) : t('hooffer.dlg.connect'), '/api/ho/offer/pick', f ? {uuid: c.uuid, field: f} : {uuid: c.uuid})))));

  if (!o.multi) {
    if (o.phase === 'offered' || o.phase === 'waiting') {
      const waiting = o.phase === 'waiting';
      return [title, h('div.ho-dlg-body', h('div.ho-dlg-row', words(o.offer),
        stateLine('warn', t(waiting ? 'hooffer.waiting' : 'hooffer.dlg.waiting')))),
        waiting ? null : actions(cancel(), code())];
    }
    if (o.phase === 'refused') {
      return [title, h('div.ho-dlg-body', h('div.ho-dlg-row', words(o.refused), stateLine('bad', t('hooffer.dlg.declined')))),
        actions(btn('ho-dlg-again.btn-blue', t('hooffer.dlg.again'), '/api/ho/offer/again'), cancel(), code())];
    }
    return [title,
      h('div.ho-dlg-body', callCands.length ? callCands : o.candidates.map(c => h('div.ho-dlg-cand', words(c),
        btn('ho-dlg-connect.btn-blue', t('hooffer.dlg.connect'), '/api/ho/offer/pick', {uuid: c.uuid})))),
      actions(cancel(), code())];
  }
  const rows = (o.fields || []).filter(f => ['offered', 'waiting'].includes(f.phase) || (f.phase === 'refused' && f.refused?.code === 'declined'));
  const fieldRows = rows.map(f => {
    if (f.phase === 'refused') {
      return h('div.ho-dlg-cand.ho-dlg-field', h('div', words(f.refused, f.field), stateLine('bad', t('hooffer.dlg.declined'))),
        h('div.ho-dlg-fields', btn('ho-dlg-again.btn-blue', t('hooffer.dlg.again'), '/api/ho/offer/again', {field: f.field}), cancel({field: f.field})));
    }
    const waiting = f.phase === 'waiting';
    return h('div.ho-dlg-cand.ho-dlg-field', h('div', words(f.offer, f.field), stateLine('warn', t(waiting ? 'hooffer.waiting' : 'hooffer.dlg.waiting'))),
      waiting ? null : cancel({field: f.field}));
  });
  const free = o.free || [];
  const cands = free.length ? (o.candidates || []) : [];
  return [title,
    h('div.ho-dlg-body', ...callCands, ...cands.map(c => h('div.ho-dlg-cand', words(c),          // the games to connect first, then the fields' offers
      h('div.ho-dlg-fields', free.map(f => btn('ho-dlg-connect.btn-blue', fieldName(f), '/api/ho/offer/pick', {uuid: c.uuid, field: f}))))), ...fieldRows),
    actions(cands.length || callCands.length ? cancel() : null, code())];
}

const partsKey = o => JSON.stringify([o.phase, o.venue, o.offer, o.candidates, o.refused, o.fields, o.free, o.calls]);

/** The pregame's dialog (see the head of this file). ``openSheet``: the HockeyOnline sheet with the code. ``limit()``: the
 * elements whose top the dialog never passes when they lie below its top (the setup row); its list scrolls instead. */
export function offerDialog({openSheet, limit} = {}) {
  const el = h('section.ho-dlg', {hidden: true, role: 'dialog', 'aria-modal': 'false', 'aria-live': 'polite'});
  let key = '';
  // the dialog ends above ``limit()`` (the setup row): measured, so every screen size keeps its keys free
  const fit = () => {
    const parent = el.offsetParent;
    if (!limit || !parent || el.hidden) return;
    const top = parent.getBoundingClientRect().top;
    const tops = [].concat(limit()).filter(e => e && e.offsetParent).map(e => e.getBoundingClientRect().top).filter(y => y > top + 40);
    if (tops.length) el.style.maxHeight = Math.floor(Math.min(...tops) - top - 8) + 'px';
  };
  window.addEventListener('resize', fit);
  return {
    el,
    destroy: () => window.removeEventListener('resize', fit),
    update(s) {
      const o = s.ho_offer;
      const show = dialogWanted(o);
      const next = show ? partsKey(o) : '';
      el.hidden = !show;
      if (next !== key) {
        key = next;
        el.dataset.phase = show ? (o.multi ? 'multi' : o.phase) : '';
        if (show) {
          const [title, ...nodes] = dialogParts(o, {openSheet, busy: el});
          el.replaceChildren(h('strong.ho-dlg-title', title), ...nodes.filter(Boolean));
        } else el.replaceChildren();
      }
      if (show) requestAnimationFrame(fit);
    },
  };
}

/** The game's "HO" mark at the clock (main loop decision 3, after the verifier of PR #346): in a game the dialog never opens
 * by itself; the mark shows that something is pending (found: blue, waiting for the scorekeeper: yellow, declined: red), and
 * a tap opens the dialog, only while the clock is stopped (the mark is disabled while it runs; an open dialog closes at once
 * when the clock starts or when there is nothing more to say). */
export function offerMark({openSheet} = {}) {
  const dot = h('span.ho-dot');
  let close = null;
  const open = () => {
    if (close || !state || state.clock?.running || !dialogWanted(state.ho_offer)) return;
    let key = '', unsub = null;
    openDialog({
      title: t('hooffer.dlg.titlePlain'), className: 'dialog-wide ho-dlg-modal',
      onClose: () => { unsub?.(); close = null; },
      body: (el, c) => {
        close = c;
        const paint = s => {
          const o = s?.ho_offer;
          if (!s || s.clock?.running || !dialogWanted(o)) { c(); return; }   // the clock started, or nothing to say
          const next = partsKey(o);
          if (next === key) return;
          key = next;
          const [title, ...nodes] = dialogParts(o, {openSheet, busy: el});
          const head = el.closest('.dialog')?.querySelector('.dialog-header h2');
          if (head) head.textContent = title;
          el.replaceChildren(...nodes.filter(Boolean));
        };
        paint(state);
        unsub = onState(paint);
      },
    });
  };
  const el = h('button.ho-ind', {type: 'button', hidden: true, onclick: e => { e.stopPropagation(); e.currentTarget.blur(); open(); }},
    dot, h('span.ho-ind-text', 'HO'));
  return {
    el,
    update(s) {
      const o = s.ho_offer;
      const show = dialogWanted(o);
      el.hidden = !show;
      if (!show) return;
      el.disabled = !!s.clock?.running;
      const rows = o.multi ? (o.fields || []) : [o];
      const declined = rows.some(f => f.phase === 'refused' && f.refused?.code === 'declined');
      const waiting = rows.some(f => f.phase === 'offered' || f.phase === 'waiting');
      dot.className = 'ho-dot ' + (declined ? 'bad' : waiting ? 'warn' : 'info');
      el.setAttribute('aria-label', 'Hockey Online: ' + (declined ? t('hooffer.dlg.declined') : waiting ? t('hooffer.dlg.waiting') : t('hooffer.dlg.titlePlain')));
    },
  };
}

/** "Mit Hockey Online verbinden" (Modus menu, #322): search and offer again; the clock, the score and the mode stay. */
export function connectEntry(close) {
  const o = state?.ho_offer;
  if (!o || !o.enrolled || !isOperator()) return null;
  return h('button.btn.btn-large.ho-connect-entry', {type: 'button', onclick: async e => {
    e.currentTarget.disabled = true;
    const r = await call('/api/ho/offer/connect');
    close?.();
    if (r?.error) { toast(r.error, 'bad'); return; }
    if (!dialogWanted(r) && r?.phase !== 'linked') toast(t('hooffer.dlg.none'));
  }}, t('hooffer.connectModus'));
}
