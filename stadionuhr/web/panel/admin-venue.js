// Admin > System > Spielort: the venue name as hockey-online writes it and the leagues to watch. The connect
// sheet offers today's games at that venue in those leagues first ("Heute in Türkheim"). Free text, matched without case
// and umlauts, several names separated by ; or ,. Saved with POST /api/ho/venue (PIN session, JSON).
import {api, h, hasKey, t, toast} from './core.js';

const failText = e => {
  const d = e && typeof e.detail === 'object' ? e.detail : null;
  if (e && (e.status === 401 || e.status === 403)) return t('venue.err.session');
  return d?.code && hasKey('venue.err.' + d.code) ? t('venue.err.' + d.code) : t('err.network');
};

export function venueCard() {
  let leagues = [];
  const input = h('input.text-input', {type: 'text', autocomplete: 'off', spellcheck: false, maxlength: 120, 'aria-label': t('venue.name')});
  const chips = h('div.venue-chips'), results = h('div.ho-leagues');
  const q = h('input.text-input', {type: 'search', placeholder: t('ho.league'), 'aria-label': t('ho.league')});
  const save = h('button.btn.btn-large', {onclick: async () => {
    try {
      paint(await api('/api/ho/venue', {venue: input.value.trim(), leagues}, {quiet: true}));
      toast(t('venue.saved'));
    } catch (e) { toast(failText(e), 'bad'); }
  }}, t('venue.save'));
  const el = h('section.card.epl-admin', h('h2', t('venue.title')), h('p.muted', t('venue.hint')),
    h('label.field-label', t('venue.name')), input,
    h('label.field-label', t('venue.leagues')), chips, q, results, h('div.button-col', save));
  function paintChips() {
    chips.replaceChildren(...(leagues.length ? leagues.map(l => h('button.btn.venue-chip', {'aria-label': t('venue.removeLeague', {league: l.label || l.id}),
      onclick: () => { leagues = leagues.filter(x => x.id !== l.id); paintChips(); }}, `${l.label || l.id} \u00d7`)) : [h('p.muted', t('venue.noLeagues'))]));
  }
  function paint(cfg) {
    input.value = cfg.venue;
    leagues = cfg.leagues;
    paintChips();
  }
  let timer = null;
  q.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (q.value.trim().length < 2) { results.replaceChildren(); return; }
      try {
        const rows = await api('/api/hd/leagues?q=' + encodeURIComponent(q.value.trim()), undefined, {quiet: true});
        results.replaceChildren(...rows.slice(0, 8).map(l => h('button.btn.ho-league', {onclick: () => {
          if (leagues.length < 6 && !leagues.some(x => x.id === l.id)) leagues = [...leagues, {id: l.id, label: l.label}];
          q.value = ''; results.replaceChildren(); paintChips();
        }}, h('span', l.label), h('small.muted', l.sub || ''))));
      } catch { results.replaceChildren(); }
    }, 250);
  });
  paintChips();
  queueMicrotask(async () => { try { paint(await api('/api/ho/venue', undefined, {quiet: true})); } catch { /* the defaults stay */ } });
  return {el};
}
