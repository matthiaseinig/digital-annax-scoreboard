// Team picker: ONE search list for a team row. Local teams (the library on the clock, listed first, offline) and
// hockeydata teams that were seen before (cached on the clock, tagged with their league). Below the list: "In Liga
// suchen" (league catalogue, one request when a league is opened the first time), and "Eigenen Verein anlegen"
// (a club typed in by hand). No crest means none: no initials placeholder anywhere.
import {api, ApiError, confirmDialog, h, isAdmin, openDialog, setState, t, teamName} from './core.js';
import {applyTeamColor, DEFAULT_COLORS, PALETTE} from './teamcolor.js';
import {crestPicker} from './crests.js';
import {icon} from './icons.js';

/** The crest on a neutral tile, or (no crest) a slim bar in the team colour, or nothing: never an initial. */
const chipOf = (e, side) => {
  if (e.crest_url) return h('span.tl-chip.tl-crest', h('img', {src: e.crest_url, alt: '', loading: 'lazy', onerror: ev => ev.target.closest('.tl-chip').remove()}));
  if (!e.color) return null;
  const bar = h('span.tl-chip.tl-bar');
  applyTeamColor(bar, e.color, side);
  return bar;
};
const err = e => {
  if (!(e instanceof ApiError)) return t('err.network');
  if (e.detail && e.detail.code === 'library_unavailable') return t('tedit.err.library_unavailable');
  return typeof e.detail === 'string' ? e.detail : (e.detail && e.detail.message) || t('err.network');
};

export function teamPicker(side) {
  openDialog({
    title: t('teamlib.title', {team: teamName(side)}),
    className: 'dialog-wide dialog-teamlib',
    body: (el, close) => {
      const input = (ph, extra = {}) => h('input.text-input', {type: 'search', placeholder: ph, 'aria-label': ph, maxlength: 40, autocomplete: 'off', spellcheck: 'false', 'data-autosave': true, ...extra});
      const debounce = fn => { let timer = null; return () => { clearTimeout(timer); timer = setTimeout(fn, 120); }; };
      const show = (...nodes) => el.replaceChildren(...nodes);
      const closeBtn = () => h('button.btn.btn-large', {onclick: () => close()}, t('common.close'));
      const backBtn = to => h('button.btn.btn-large', {onclick: to}, icon('back'), h('span', t('teamlib.back')));

      // ---- main list: local first, then cached hockeydata teams ------------------------------------------------
      const main = () => {
        const search = input(t('teamlib.search'));
        const list = h('div.teamlib-list', {role: 'list'});
        let seq = 0;
        const text = e => h('span.tl-text', h('strong', e.name), h('small.muted', e.short || ''),
          e.source === 'hd' && e.leagues?.length ? h('small.tl-league', e.leagues.slice(0, 2).join(' · ')) : null);
        const row = e => {
          const pick = h('button.btn.tl-pick', {onclick: async () => {
            try { setState(await api(e.source === 'hd' ? '/api/team/' + side + '/hd/' + e.id : '/api/team/' + side + '/library', e.source === 'hd' ? {} : {id: e.id})); close(); } catch { /* toast shown */ }
          }}, chipOf(e, side), text(e), e.source === 'hd' ? h('span.tl-tag', t('teamlib.hd')) : null);
          return h('div.tl-row', {role: 'listitem'}, pick, e.source === 'local' && isAdmin() ? h('button.btn.tl-del', {'aria-label': t('common.delete'), onclick: async () => {
            if (await confirmDialog(t('teamlib.deleteConfirm', {team: e.name}), {danger: true, ok: t('common.delete')})) {
              await api('/api/teams/' + e.id, undefined, {method: 'DELETE'}).catch(() => {});
              render();
            }
          }}, icon('trash', 18)) : null);
        };
        const render = async () => {
          const mine = ++seq, q = search.value.trim();
          let rows = [];
          try { rows = await api('/api/teams/search?q=' + encodeURIComponent(q), undefined, {quiet: true}); } catch { /* none */ }
          if (mine !== seq) return;
          list.replaceChildren(...(rows.length ? rows.map(row) : [h('p.muted.crest-empty', t(q ? 'teamlib.noMatch' : 'teamlib.empty'))]));
        };
        search.addEventListener('input', debounce(render));
        show(search, list,
          h('div.tl-more',
            h('button.btn.btn-large', {onclick: () => leagues()}, h('span', t('teamlib.inLeague'))),
            h('button.btn.btn-large', {onclick: () => own()}, icon('plus', 22), h('span', t('teamlib.own')))),
          h('div.dialog-actions', closeBtn()));
        render();
      };

      // ---- leagues: catalogue (offline), one request when a league is opened for the first time -------------------
      const leagues = () => {
        const search = input(t('teamlib.leagueSearch'));
        const list = h('div.teamlib-list', {role: 'list'});
        let seq = 0;
        const render = async () => {
          const mine = ++seq;
          let rows = [];
          try { rows = await api('/api/hd/leagues?q=' + encodeURIComponent(search.value.trim()), undefined, {quiet: true}); } catch { /* none */ }
          if (mine !== seq) return;
          list.replaceChildren(...(rows.length ? rows.map(r => h('div.tl-row', {role: 'listitem'},
            h('button.btn.tl-pick.tl-league-pick', {onclick: () => league(r)}, h('span.tl-text', h('strong', r.label), h('small.muted', r.sub)),
              r.cached ? h('span.tl-tag', t('teamlib.cachedTag')) : null))) : [h('p.muted.crest-empty', t('teamlib.noLeague'))]));
        };
        search.addEventListener('input', debounce(render));
        show(h('h3.crest-h', t('teamlib.inLeague')), search, list, h('div.dialog-actions', backBtn(main)));
        render();
      };

      const league = async lg => {
        const msg = h('p.crest-msg', {role: 'status'}, t('crest.loading'));
        show(h('h3.crest-h', lg.label), msg, h('div.dialog-actions', backBtn(leagues)));
        const load = refresh => api(refresh ? '/api/hd/leagues/' + lg.id + '/refresh' : '/api/hd/leagues/' + lg.id, refresh ? {} : undefined, {quiet: true});
        const paint = data => {
          const list = h('div.teamlib-list', {role: 'list'}, ...data.teams.map(tm => h('div.tl-row', {role: 'listitem'},
            h('button.btn.tl-pick', {onclick: async () => {
              try { setState(await api('/api/team/' + side + '/hd/' + tm.id, {}, {quiet: true})); close(); } catch (e) { msg.textContent = err(e); msg.className = 'crest-msg bad'; }
            }}, chipOf({crest_url: tm.logo_url}, side), h('span.tl-text', h('strong', tm.name), h('small.muted', tm.short || '')),
            tm.in_library ? h('span.tl-tag', t('teamlib.inLibrary')) : null))));
          const refreshBtn = h('button.btn.btn-large', {onclick: async () => {
            refreshBtn.disabled = true; msg.textContent = t('crest.loading'); msg.className = 'crest-msg';
            try { paint(await load(true)); } catch (e) { msg.textContent = err(e); msg.className = 'crest-msg bad'; refreshBtn.disabled = false; }
          }}, h('span', t('teamlib.refresh')));
          msg.textContent = ''; msg.className = 'crest-msg';
          show(h('h3.crest-h', lg.label), msg, list, h('div.dialog-actions', backBtn(leagues), refreshBtn));
        };
        try { paint(await load(false)); } catch (e) { msg.textContent = err(e); msg.className = 'crest-msg bad'; }
      };

      // ---- own club: name, short name, colour, optional crest; goes into the local library --------------------------
      const own = () => {
        let color = DEFAULT_COLORS[side], custom = false;
        const name = h('input.text-input', {type: 'text', maxlength: 48, placeholder: t('teamlib.ownName'), 'aria-label': t('teamlib.ownName')});
        const short = h('input.text-input.team-short', {type: 'text', maxlength: 5, placeholder: t('mode.teamShort'), 'aria-label': t('mode.teamShort')});
        const msg = h('p.crest-msg', {role: 'status'});
        const tiles = PALETTE.map(([key, hex]) => {
          const b = h('button.btn.color-tile', {'aria-label': t('color.' + key), title: t('color.' + key), onclick: () => { color = hex; custom = true; sync(); }});
          b.style.background = hex;
          return b;
        });
        const sync = () => tiles.forEach((b, i) => { const on = PALETTE[i][1] === color.toLowerCase(); b.classList.toggle('selected', on); b.setAttribute('aria-pressed', String(on)); });
        const create = async crest => {
          const n = name.value.trim();
          if (!n) { msg.textContent = t('teamlib.ownNeedName'); msg.className = 'crest-msg bad'; name.focus(); return; }
          try {
            const body = {name: n, short: short.value.trim(), side};
            if (custom) body.color = color;     // only a colour the user picked here: an untouched default is not sent
            let id;
            try { id = (await api('/api/teams', body, {quiet: true})).id; }
            catch (e) {
              // the name is a club in the library already (409 exists): that club is applied as it is, nothing changes
              if (!(e instanceof ApiError && e.status === 409 && e.detail && e.detail.code === 'exists')) throw e;
              id = e.detail.id;
            }
            setState(await api('/api/team/' + side + '/library', {id}));
            close();
            if (crest) crestPicker(side);
          } catch (e) { msg.textContent = err(e); msg.className = 'crest-msg bad'; }
        };
        show(h('h3.crest-h', t('teamlib.own')), h('div.inline-row.tl-own', name, short),
          h('span.field-label', t('mode.teamColor')), h('div.color-grid', ...tiles), msg,
          h('div.dialog-actions', backBtn(main),
            h('button.btn.btn-large', {onclick: () => create(true)}, icon('upload', 22), h('span', t('teamlib.ownCrest'))),
            h('button.btn.btn-large.btn-blue', {onclick: () => create(false)}, t('teamlib.ownCreate'))));
        sync();
      };

      main();
    },
  });
}
