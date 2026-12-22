// "Spiel abbrechen" (#207, #233): the running game ends at once as aborted and is removed (POST /api/game/abort): the server
// answers with the fresh game of "Neues Spiel", the board shows the idle clock, no saved game is offered. One dialog for both keys
// (the Spiel page and the red bar on Start): the question, then the hold button (the one of "Herunterfahren") as the second step.
// No undo. Afterwards the panel is on Start, the page without a game.
import {api, h, openDialog, setState, t, toast, ui} from './core.js';
import {holdButton} from './shutdown.js';
import {icon} from './icons.js';

/** A game is on the board and can be aborted: past the faceoff (period, break, shootout), not final. */
export const gameRunning = s => !!s && !s.disco?.active && (['intermission', 'shootout'].includes(s.phase) || (s.phase === 'game' && !s.pregame?.active));

/** The steps of the clear that failed (#233), of the answer to an abort or "Verwerfen", as one text ('' without any): the panel's
 * own text for a test game whose journal could not end, else the server's German one. */
export const removalWarning = r => (r?.warnings || []).map(w => (w.code === 'journal_error' ? t('abort.journalError') : w.message)).filter(Boolean).join(' ');

/** The question with the hold key; after the server took the abort the panel goes to Start, then ``onDone`` runs. */
export function openAbortGame(onDone) {
  openDialog({
    title: t('abort.btn'),
    className: 'dialog-small dialog-abort',
    body: (el, close) => {
      const hold = holdButton({label: t('abort.hold'), ic: 'stop', cls: 'btn-danger', onDone: async () => {
        let done = null;
        try { done = await api('/api/game/abort', {}); setState(done); } catch { /* toast shown */ }
        close();
        if (done) {
          // the game is gone either way; a step of the clear that failed (#233: a test game whose journal could not end) is named
          const warn = removalWarning(done);
          toast(warn || t('vl.gameAborted'), warn ? 'bad' : '');
          ui.navigate('#start');
        }
        if (onDone) onDone();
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
