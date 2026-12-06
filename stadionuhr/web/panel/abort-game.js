// "Spiel abbrechen" (#207): the running game ends at once as aborted (POST /api/game/abort). One dialog for both keys (the Spiel
// page and the red bar on Start): the question, then the hold button (the one of "Herunterfahren") as the second step. No undo.
import {api, h, openDialog, setState, t} from './core.js';
import {holdButton} from './shutdown.js';
import {icon} from './icons.js';

/** A game is on the board and can be aborted: past the faceoff (period, break, shootout), not final. */
export const gameRunning = s => !!s && !s.disco?.active && (['intermission', 'shootout'].includes(s.phase) || (s.phase === 'game' && !s.pregame?.active));

/** The question with the hold key; ``onDone`` runs after the server took the abort. */
export function openAbortGame(onDone) {
  openDialog({
    title: t('abort.btn'),
    className: 'dialog-small dialog-abort',
    body: (el, close) => {
      const hold = holdButton({label: t('abort.hold'), ic: 'stop', cls: 'btn-danger', onDone: async () => {
        try { setState(await api('/api/game/abort', {})); } catch { /* toast shown */ }
        close(); if (onDone) onDone();
      }});
      hold.classList.add('g-abort-hold');
      el.append(h('p.dialog-text', t('abort.question')), h('div.hold-row', hold),
        h('div.dialog-actions', h('button.btn.btn-large.g-abort-cancel', {onclick: () => close()}, t('abort.keep'))));
    },
  });
}

/** The key: opens the dialog; hidden while no game runs. */
export function abortButton(cls = '') {
  const btn = h('button.btn.btn-large.g-abort' + cls, {type: 'button', onclick: () => openAbortGame()}, icon('stop', 22), h('span', t('abort.btn')));
  return {el: btn, update(s) { btn.hidden = !gameRunning(s); }};
}
