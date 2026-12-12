// Player names by number for the penalty rows (#335): the lineup of GET /api/roster/{side} (the hockey-online game copy,
// else the relay's roster), loaded again whenever state.ho_info (the relay's game info) or the linked game changes.
// A name typed on the penalty itself always comes first; without a lineup the rows show the number only.
import {api, onState} from './core.js';

const names = {home: new Map(), guest: new Map()};
const asked = {home: 0, guest: 0};      // the newest request per side: an older answer that comes later is dropped
let loaded = null;

function keyOf(s) {
  const i = s.ho_info, ho = s.ho || {};
  return JSON.stringify([i ? [i.game, i.players_rev] : null, ho.linked ?? null, ho.ref ?? null, ho.has_lineups ?? null]);
}

onState(s => {
  const key = keyOf(s);
  if (key === loaded) return;
  loaded = key;
  for (const side of ['home', 'guest']) {
    const n = ++asked[side];
    names[side].clear();               // never an old game's names while the new ones load
    api('/api/roster/' + side, undefined, {quiet: true})
      .then(r => { if (n === asked[side]) names[side] = new Map((r.players || []).filter(p => p.n != null && p.name).map(p => [p.n, p.name])); })
      .catch(() => { /* no lineup: numbers only */ });
  }
});

/** The lineup name of ``number`` on ``side`` ('' when unknown). */
export const playerName = (side, number) => (number == null ? '' : names[side]?.get(number) || '');
