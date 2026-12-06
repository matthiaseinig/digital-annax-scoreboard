// The StadionUhr offers itself to the matched hockey-online game (issue #196, stadionuhr/horelay/offer.py). Three parts:
//   offerCheck(trigger, referenceMs): the triggers (after an Eisplan adopt or a Start tap in the Eisplan column, after a mode
//     tile switched to a game mode, when the pregame page opens) ask the Pi to match the game and, on one strong match, offer
//     it (POST /api/ho/offer/check). Operators and admins only. Every trigger reaches the Pi whatever the phase (an offer
//     open, waiting or linked): the Pi decides whether the game changed and ends the old offer or its link.
//   offerCard(): the card on the pregame hub, painted from state.ho_offer: offered, waiting, linked, propose, choose, refused.
//     Nothing is shown while there is nothing to say (also for "none" and "unsynced": the code path stays in the sheet).
//   searchSection(close): "Spiel suchen" in the HockeyOnline sheet, the way back after "Nicht anbieten".
import {api, h, isOperator, setState, state, t} from './core.js';
import {errText} from './light.js';

const SHOWN = new Set(['offered', 'waiting', 'linked', 'propose', 'choose', 'refused']);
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
      const show = !!o && isOperator() && SHOWN.has(o.phase);
      const next = show ? JSON.stringify([o.phase, o.offer, o.candidates, o.refused, o.linked]) : '';
      el.hidden = !show;
      if (next === key) return;
      key = next;
      el.dataset.phase = show ? o.phase : '';
      el.replaceChildren(...(show ? body(o).filter(Boolean) : []));
    },
  };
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
