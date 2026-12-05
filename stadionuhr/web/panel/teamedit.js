// Team edit: one dialog for a team in the running game (before and after "Spiel beginnen", and in the postgame). Name and
// short name, the jersey (Heim, Auswärts, or a colour only for this game), crest; and the explicit library edit of the
// club ("In der Bibliothek speichern": short name, hockeydata abbreviation, aliases, and the colour on the board as the
// club's home or away colour). Only that action changes the team library, by PATCH /api/teams/{club_id} with the club id
// of the latest side answer or state push (after a pending name save has answered); a board edit (POST /api/team/{side})
// changes this game only. Nothing here touches score
// or clock. Also the colour clash warning with its one-tap "Trikot wechseln".
import {provenanceRow} from './ho.js';
import {api, h, onState, setState, openDialog, state, t, teamName, toast} from './core.js';
import {crestPicker} from './crests.js';
import {colorDialog} from './teamcolor.js';
import {teamPicker} from './teamlib.js';

/** The warning that both teams wear similar colours, with the one-tap switch; hidden when there is no clash. */
export function clashBar() {
  const btn = h('button.btn.btn-blue.clash-btn', {onclick: async () => {
    try { setState(await api('/api/teams/clash/switch', {}, {quiet: true})); }
    catch (e) { toast(e.status === 409 ? t('tedit.noSwitch') : t('err.network'), 'bad'); }
  }}, t('tedit.switch'));
  const el = h('div.clash-bar', {role: 'status', hidden: true}, h('span.health-warn.hw-warn', t('tedit.clash')), btn);
  return {el, update(s) { el.hidden = !s.color_clash; }};
}

const splitAliases = v => v.split(/[;\n]/).map(x => x.trim()).filter(Boolean);

// the server answers a refused team change as {code, message} (server.py team_problem); each code has its own text
const CODES = ['team_no_name', 'jersey_color_conflict', 'no_away_color', 'not_in_library', 'board_only', 'alias_taken', 'unknown_club',
  'library_unavailable'];
function teamError(e) {
  if (!e || !e.status) return t('err.network');
  const d = e.detail;
  if (d && typeof d === 'object' && CODES.includes(d.code)) return t('tedit.err.' + d.code);
  return t('err.server', {detail: typeof d === 'string' ? d : (d && d.message) || JSON.stringify(d)});
}

export function teamEditDialog(side) {
  let unsub = null;
  openDialog({
    title: t('tedit.title', {team: teamName(side)}), className: 'dialog-wide dialog-tedit', onClose: () => unsub && unsub(),
    body: (el, close) => {
      const field = (key, max, extra = {}) => h('input.text-input', {type: 'text', maxlength: max, placeholder: t(key), 'aria-label': t(key), ...extra});
      const name = field('mode.teamName', 48), short = field('mode.teamShort', 5), abbr = field('tedit.abbr', 8), aliases = field('tedit.aliases', 400);
      name.placeholder = t(side === 'home' ? 'team.home' : 'team.guest');
      for (const f of [name, short]) f.setAttribute('data-autosave', '');       // saved on change (saveSide); build-watch.js
      // a field the user has edited and not yet saved is never repainted from a state push (the focus does not matter);
      // a save marks a field clean only when it still holds the value that was sent
      const dirty = new Set();
      for (const f of [name, short, abbr, aliases]) f.addEventListener('input', () => dirty.add(f));
      const clean = sentFields => sentFields.forEach(([f, v]) => { if (f.value === v) dirty.delete(f); });
      let side_ = state ? state[side] : null;      // this side as of the latest answer or state push (paint)
      let pending = Promise.resolve(true);         // the last name / short name save: resolves true when it was applied
      let sent = null;                             // the name and short name of the last side save
      const post = (body, sentFields = []) => api('/api/team/' + side, body, {quiet: true})
        .then(s => { clean(sentFields); setState(s); return true; })
        .catch(e => { toast(teamError(e), 'bad'); return false; });
      // name and short name in ONE request: the board side only (a known club is loaded, a new name becomes a new club).
      // Saves run one after the other, so the latest answer is the latest name.
      const saveSide = () => {
        const v = sent = {name: name.value, short: short.value};
        pending = pending.then(() => post({name: v.name, short: v.short}, [[name, v.name], [short, v.short]]));
        return pending;
      };
      name.addEventListener('change', saveSide);
      short.addEventListener('change', saveSide);
      for (const f of [name, short, abbr, aliases]) f.addEventListener('keydown', e => { if (e.key === 'Enter') f.blur(); });
      // the club on this side after every name save has answered; a typed name or short name that was not sent (or
      // whose save failed) is saved first. null when there is no club or the name could not be saved.
      const clubNow = async () => {
        if ((dirty.has(name) || dirty.has(short)) && (!sent || sent.name !== name.value || sent.short !== short.value)) saveSide();
        let ok = await pending;
        if (!ok && (dirty.has(name) || dirty.has(short))) ok = await saveSide();      // one retry of a failed save
        return ok && side_ ? side_.club_id || null : null;
      };
      // the explicit library edit of exactly this club id (PATCH /api/teams/{club_id})
      const patch = (id, body, sentFields = []) => api('/api/teams/' + encodeURIComponent(id), body, {method: 'PATCH', quiet: true})
        .then(r => { clean(sentFields); setState(r.state); return r; })
        .catch(e => { toast(teamError(e), 'bad'); return null; });
      const saveLib = h('button.btn.tedit-save', {onclick: async () => {
        const id = await clubNow();
        if (!id) return;
        const v = {short: short.value, abbr: abbr.value, aliases: aliases.value};
        const r = await patch(id, {short: v.short, abbr: v.abbr, aliases: splitAliases(v.aliases)},
          [[short, v.short], [abbr, v.abbr], [aliases, v.aliases]]);
        if (r) toast(t('tedit.saved'));
      }}, t('tedit.saveLib'));
      // the colour on the board becomes the club's home or away colour; then the side wears that jersey (a board edit,
      // sent only while that club is still on the side)
      const saveColor = slot => h('button.btn.tedit-save', {onclick: async () => {
        const id = await clubNow();
        if (!id) return;
        const r = await patch(id, slot === 'home' ? {color_home: side_.color} : {color_away: side_.color});
        if (!r) return;
        toast(t('tedit.saved'));
        if (r.state[side] && r.state[side].club_id === id && r.state[side].jersey !== slot) await post({jersey: slot});
      }}, t(slot === 'home' ? 'tedit.saveHome' : 'tedit.saveAway'));
      const saveHome = saveColor('home'), saveAway = saveColor('away');
      const colorRow = h('div.inline-row.tedit-savecolor', {hidden: true}, saveHome, saveAway);
      const jersey = (key, label) => {
        const sw = h('span.team-swatch');
        const b = h('button.btn.tedit-jersey', {onclick: () => (key === 'custom' ? colorDialog(side, {custom: true}) : post({jersey: key}))}, sw, h('span', label));
        return {b, sw, key};
      };
      const js = [jersey('home', t('tedit.home')), jersey('away', t('tedit.away')), jersey('custom', t('tedit.custom'))];
      const clash = clashBar();
      const prov = provenanceRow(side);
      const paint = s => {
        const d = s[side];
        side_ = d;
        // only a field with a typed, unsaved edit keeps its text; every other field (focused or not) shows this side now
        for (const [f, v] of [[name, d.name || ''], [short, d.short || ''], [abbr, d.abbr || ''], [aliases, (d.aliases || []).join('; ')]]) {
          if (!dirty.has(f) && f.value !== v) f.value = v;
        }
        // library data belongs to a club: without one on the side (no name yet) there is nothing to save it to
        const noClub = !d.club_id;
        abbr.disabled = aliases.disabled = saveLib.disabled = noClub;
        saveHome.disabled = saveAway.disabled = noClub;
        const lib = d.jerseys;
        for (const j of js) {
          const on = d.jersey === j.key;
          j.b.classList.toggle('selected', on);
          j.b.setAttribute('aria-pressed', String(on));
          j.sw.style.background = j.key === 'custom' ? (on ? d.color : '') : lib?.[j.key] || '';
          j.b.disabled = j.key !== 'custom' && !lib?.[j.key];
        }
        // a one-game colour on a club can be kept as the club's home or away colour
        colorRow.hidden = !(d.name && d.jersey === 'custom');
        clash.update(s);
        prov.update(s);
      };
      el.append(
        h('div.inline-row', name, short),
        h('span.field-label', t('tedit.jersey')),
        h('div.tedit-jerseys', ...js.map(j => j.b)),
        colorRow,
        clash.el,
        h('span.field-label', t('tedit.library')),
        h('div.inline-row', abbr, aliases),
        h('div.inline-row', saveLib),
        prov.el,
        h('p.muted.small', t('tedit.hint')),
        h('div.dialog-actions',
          h('button.btn.btn-large', {onclick: () => teamPicker(side)}, h('span', t('mode.teamFromList'))),
          h('button.btn.btn-large', {onclick: () => crestPicker(side)}, h('span', t('mode.teamLogoPick'))),
          h('button.btn.btn-large.btn-blue', {onclick: () => close()}, t('common.close'))));
      if (state) paint(state);
      unsub = onState(paint);
    },
  });
}
