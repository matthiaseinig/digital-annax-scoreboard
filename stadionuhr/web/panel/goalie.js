// Torhüterwechsel: one button per team, on the Spiel page beside the timeout and in the Verlauf; blue "Tor leer" while the net is empty.
// The game second is taken at the tap. The sheet needs no number (#301): "Wechsel" and "Leeres Tor", or, while the net is empty,
// "Zurück ins Tor"; ±1 s. The scorekeeper fills in who it was later in hockey-online. Recorded locally in the journal
// (POST /api/goalie, no number); an undo toast stays 4 s. Works without hockey-online.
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
    body: (el, close) => {
      const when = h('strong.gk-when');
      const paintWhen = () => { when.textContent = `${s0.period}. ${t('vl.period')} ${String(Math.floor(at / 60)).padStart(2, '0')}:${String(at % 60).padStart(2, '0')}`; };
      paintWhen();
      const send = async action => {
        try {
          const r = await api('/api/goalie', {team: side, action, elapsed: at}, {quiet: true});
          setState(r);
          close();
          undoBanner(r.entry_id);
        } catch (e) { toast(e.detail?.message || t('gk.failed'), 'bad'); }
      };
      el.append(
        h('div.gk-time', when,
          h('button.btn', {onclick: () => { at = Math.max(0, at - 1); paintWhen(); }}, '-1 s'),
          h('button.btn', {onclick: () => { at = Math.min(s0.clock.period_length || 3600, at + 1); paintWhen(); }}, '+1 s')),
        // no number: the scorekeeper fills in who it was later in hockey-online (#301)
        ...(g.empty
          ? [h('button.btn.btn-large.btn-blue.gk-refill', {onclick: () => send('in')}, t('gk.refill'))]
          : [h('button.btn.btn-large.gk-change', {onclick: () => send('in')}, t('gk.change')),
            h('button.btn.btn-large.btn-blue.gk-empty', {onclick: () => send('empty')}, t('gk.empty'))]),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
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
