// Torhüterwechsel (wording as hockey-online's GoalieDialog): one button per team, on the Spiel page beside the timeout and in the Verlauf; blue "Tor leer" while the net is empty.
// The game second is taken at the tap. The sheet: "Tor leer" (big) or, while the net is empty, "Torhüter zurück: #30
// Müller" first; the team's goalies from the lineup (the one in net marked); a number field when there is no lineup;
// ±1 s. Recorded locally in the journal (POST /api/goalie); an undo toast stays 4 s. Works without hockey-online.
import {api, h, openDialog, setState, state, t, teamName, toast} from './core.js';
import {icon} from './icons.js';
import {watchKey} from './keyfit.js';
import {markGameKey} from './multifield.js';

const UNDO_MS = 4000;

function undoBanner(entryId) {
  const el = h('div.release-banner.gk-undo', {role: 'status'},
    h('span.release-text', t('gk.saved')),
    h('button.btn.btn-blue', {onclick: async () => {
      try { await api(`/api/history/${encodeURIComponent(entryId)}/delete`, {}, {quiet: true}); toast(t('gk.undone')); } catch { toast(t('gk.failed'), 'bad'); }
      el.remove();
    }}, t('release.undo')));
  document.body.append(el);
  setTimeout(() => el.remove(), UNDO_MS);
}

export function goalieSheet(side) {
  const s0 = state;
  if (!s0) return;
  let at = Math.floor(s0.clock.elapsed || 0);       // seconds played in the period at the tap
  const g = s0.goalies?.[side] || {empty: false, number: null};
  openDialog({
    title: t('gk.title', {team: teamName(side)}),
    className: 'dialog-small gk-sheet',
    body: async (el, close) => {
      const when = h('strong.gk-when');
      const paintWhen = () => { when.textContent = `${s0.period}. ${t('vl.period')} ${String(Math.floor(at / 60)).padStart(2, '0')}:${String(at % 60).padStart(2, '0')}`; };
      paintWhen();
      const send = async (action, number) => {
        try {
          const r = await api('/api/goalie', {team: side, action, elapsed: at, ...(number != null ? {number} : {})}, {quiet: true});
          setState(r);
          close();
          undoBanner(r.entry_id);
        } catch (e) { toast(e.detail?.message || t('gk.failed'), 'bad'); }
      };
      const list = h('div.gk-list');
      const refill = h('button.btn.btn-large.btn-blue.gk-refill', {hidden: true, onclick: () => send('in')}, t('gk.refill'));
      const num = h('input.text-input.gk-num', {type: 'number', min: 0, max: 999, inputmode: 'numeric', placeholder: t('gk.number'), 'aria-label': t('gk.number')});
      el.append(
        h('div.gk-time', when,
          h('button.btn', {onclick: () => { at = Math.max(0, at - 1); paintWhen(); }}, '-1 s'),
          h('button.btn', {onclick: () => { at = Math.min(s0.clock.period_length || 3600, at + 1); paintWhen(); }}, '+1 s')),
        g.empty ? h('p.gk-ice', t('gk.empty')) : g.number != null ? h('p.gk-ice', t('gk.onIce', {n: g.number})) : null,
        g.empty ? null : h('button.btn.btn-large.btn-blue.gk-empty', {onclick: () => send('empty')}, t('gk.empty')),
        refill,
        list,
        h('div.gk-numrow', num, h('button.btn', {onclick: () => num.value !== '' && send('in', Math.max(0, Math.min(999, parseInt(num.value, 10) || 0)))}, t('gk.in'))),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
      let goalies = [];
      try { goalies = (await api('/api/roster/' + side, undefined, {quiet: true})).players.filter(p => p.goalie); } catch { /* no lineup */ }
      const back = g.empty && g.number != null ? [g.number] : [];
      // empty net without a known number: one tap refills it (POST /api/goalie "in" without number), #252
      if (g.empty && g.number == null) refill.hidden = false;
      const rows = [...back.map(n => ({n, name: goalies.find(p => p.n === n)?.name || '', back: true})),
        ...goalies.filter(p => !back.includes(p.n)).map(p => ({n: p.n, name: p.name}))];
      list.replaceChildren(...rows.map(p => h('button.btn.btn-large.gk-goalie' + (p.back ? '.btn-blue' : ''), {onclick: () => send('in', p.n)},
        h('span', p.back ? t('gk.back', {who: `#${p.n} ${p.name}`.trim()}) : `#${p.n ?? '?'} ${p.name}`.trim()),
        !g.empty && g.number === p.n ? h('small.muted', t('gk.inNet')) : null)));
    },
  });
}

/** The per-team button ("Torhüter"; blue "Tor leer" while the net is empty). */
export function goalieButton(side, {short = false} = {}) {
  const label = h('span');
  const ic = icon('goalie', 22);
  const el = markGameKey(h('button.btn.vl-act.gk-btn', {onclick: () => goalieSheet(side)}, ic, label));
  const fit = short ? watchKey(el, ic, label) : null;
  return {
    el,
    update(s) {
      const g = s.goalies?.[side] || {};
      const empty = !!g.empty;
      // on the Spiel page (short): "Tor leer", or the number of the goalie in net, else "Torhüter"; the aria-label says it in full
      label.textContent = empty ? t('gk.emptyNow') : short && g.number != null ? `#${g.number}` : t('gk.button');
      el.setAttribute('aria-label', `${t('gk.button')} ${teamName(side)}: ${empty ? t('gk.emptyNow') : g.number != null ? `#${g.number}` : t('gk.inNet')}`);
      fit?.();
      el.classList.toggle('btn-blue', empty);
      el.disabled = !!s.pregame?.active || s.phase !== 'game';
    },
  };
}
