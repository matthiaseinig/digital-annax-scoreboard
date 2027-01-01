// The tournament modes of one period (presets.py: 1×20 stop time and running, also U20), the two hints during a game:
// * running time: in the last 2 minutes of a final the time is effective, so a reminder stands above the Spiel page. The clock is
//   never touched by it; the panel does not know whether a game is a final, so the text says for which game it holds.
// * in the penalty dialog while the clock runs: "Uhr bei Strafen anhalten" (entering a penalty never stops it).
// Mounted once from app.js.
import {$, h, isOperator, onState, state, t} from './core.js';
import {onPenaltyDialog} from './dialogs.js';
import {icon} from './icons.js';

const LAST_S = 120;
const RUNNING = ['CUP_1X20_RUN', 'CUP_U20_1X20_RUN'];
const ONE_PERIOD = [...RUNNING, 'CUP_1X20_STOP', 'CUP_U20_1X20_STOP'];

function penaltyStopHint(box) {
  const el = h('p.tn-pen-hint', {role: 'status', hidden: true}, icon('stopwatch', 22), h('span', t('tn.penaltyStop')));
  box.querySelector('.dialog-header h2').after(el);
  const sync = s => { el.hidden = !(ONE_PERIOD.includes(s?.preset) && s.clock.running); };
  sync(state);
  return onState(sync);      // ended with the dialog
}

export function mountTournament() {
  onPenaltyDialog(penaltyStopHint);
  let route = 'game', dismissed = false;
  // the texts are set in sync(): this runs at module load, before the translations are there (and they follow a language change)
  const text = h('span.tn-reminder-text');
  const dismiss = h('button.btn.tn-dismiss', {onclick: () => { dismissed = true; sync(state); }});
  const reminder = h('div.tn-reminder', {role: 'status'}, icon('clock', 26), text, dismiss);
  const view = $('#view');

  function sync(s) {
    const due = !!s && RUNNING.includes(s.preset) && s.phase === 'game' && !s.pregame?.active && s.clock.elapsed > 0
      && s.clock.period_length - s.clock.elapsed <= LAST_S;
    if (!due) dismissed = false;       // the next game, or a clock set back, asks anew
    if (due && !dismissed && isOperator() && route === 'game') {
      text.textContent = t('tn.reminder'); dismiss.textContent = t('tn.reminder.dismiss');
      if (reminder.parentNode !== view) view.prepend(reminder);      // renderPage() empties #view: it comes back with the next sync
      view.classList.add('has-tn');
    } else {
      reminder.remove();
      view.classList.remove('has-tn');
    }
  }
  onState(sync);
  sync(state);
  return {route(name) { route = name; sync(state); }};
}
