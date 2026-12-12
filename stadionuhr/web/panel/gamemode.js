// Spiel page, centre column: the one button for what can still change about the game's frame. While the game is pristine
// (after an accidental "Spiel beginnen") it is "Zurück ins Pregame"; once the game has been played it is "Spielmodus ändern":
// a mode list, then a confirmation (the score, penalties and the clock stay, the rules of the new mode apply from now on).
import {api, confirmDialog, h, openDialog, setState, t, toast} from './core.js';
import {icon} from './icons.js';
import {isPristine, loadPresets, presetLabel, presetSummary} from './start.js';
import {connectEntry} from './ho-offer.js';

// the server answers a refusal as {code, message} (state.py Refused); each code has its own text
const CODES = ['clock_running', 'game_over', 'periods', 'not_pristine'];
const reason = (e, fallback = 'gmode.refused') => {
  if (!e || !e.status) return t('err.network');
  const code = e.detail && typeof e.detail === 'object' ? e.detail.code : null;
  return t(CODES.includes(code) ? 'gmode.err.' + code : fallback);
};

async function changeMode(p) {
  if (!(await confirmDialog(t('gmode.confirm', {mode: presetLabel(p)}), {ok: t('gmode.ok')}))) return false;
  try { setState(await api('/api/preset', {key: p.key, midgame: true}, {quiet: true})); return true; }
  catch (e) { toast(reason(e), 'bad'); return false; }
}

function modeDialog() {
  openDialog({
    title: t('gmode.title'), className: 'dialog-wide dialog-gmode',
    body: (el, close) => {
      const grid = h('div.pg-sheet-mode-grid', h('p.muted', t('gmode.loading')));
      const ho = connectEntry(close);       // #322: "Mit Hockey Online verbinden" while the game runs (the clock stays)
      el.append(...[ho ? h('div.gmode-ho', ho) : null, grid].filter(Boolean),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel'))));
      loadPresets().then(({builtIn, custom}) => grid.replaceChildren(...[...builtIn, ...custom].map(p =>
        h('button.btn.pg-sheet-mode-btn', {onclick: async () => { if (await changeMode(p)) close(); }},
          h('strong', presetLabel(p)), h('small.muted', presetSummary(p)))))).catch(() => {});
    },
  });
}

export function gameModeButton() {
  const label = h('span');
  let back = false;
  const el = h('button.btn.btn-large.g-gamemode', {onclick: async () => {
    if (!back) { modeDialog(); return; }
    try { setState(await api('/api/pregame/back', {}, {quiet: true})); }
    catch (e) { toast(reason(e, 'gmode.err.not_pristine'), 'bad'); }
  }}, icon('repeat', 26), label);
  return {el, update(s) {
    back = isPristine(s);       // the server's pristine flag (s.pristine), the same check the route makes
    label.textContent = t(back ? 'gmode.back' : 'gmode.change');
    el.hidden = !!s.pregame?.active || s.phase === 'final' || s.phase === 'shootout';
  }};
}
