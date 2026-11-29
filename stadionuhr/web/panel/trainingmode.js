// Training mit Wechselhupe (#110): the typical durations for the mode card and, on the running Spiel page, one dialog to
// change the duration and the horn interval (the same routes as the Modus page: /api/settings, /api/horns).
import {api, confirmDialog, h, openDialog, setState, state, stepper, t} from './core.js';
import {icon} from './icons.js';

export const TRAINING_KEY = 'TRAINING';
export const QUICK_MINUTES = [20, 30, 45, 60];

function trainingDialog() {
  openDialog({
    title: t('train.title'), className: 'dialog-train',
    body: (el, close) => {
      const cur = state ? Math.round(state.clock.period_length / 60) : 60;
      const chips = QUICK_MINUTES.map(m => h('button.btn.seg', {onclick: () => setMinutes(m)}, t('train.pickMinutes', {minutes: m})));
      const minutes = stepper({label: t('train.duration'), value: cur, min: 1, max: 90, step: 5, onChange: v => setMinutes(v)});
      let timer = null, pending = null;   // the debounced changes; "Fertig" sends what is still waiting instead of dropping it after the close
      const send = v => api('/api/settings', {period_minutes: v, keep_played: true}).then(setState).catch(() => {});   // api() shows the error toast
      // A length at or below the played time ends the training at once (#114): ask first, a longer one needs no confirm.
      // Only a counting-down clock outside an overtime ends (state.py set_period_length: _regular_length is None and count_down);
      // in an overtime or a count-up clock nothing ends, so no question.
      const endsPeriod = v => state && state.clock.count_down && !state.overtime?.active && v * 60 <= state.clock.elapsed + 0.05;
      const sendMinutes = async v => {
        if (endsPeriod(v) && !(await confirmDialog(t('train.shrinkConfirm', {minutes: v}), {danger: true, ok: t('train.shrinkEnd')}))) {
          const back = Math.round(state.clock.period_length / 60);
          minutes.set(back); mark(back);
          return;
        }
        send(v);
      };
      const setMinutes = v => {
        minutes.set(v);
        clearTimeout(timer);
        pending = v;
        timer = setTimeout(() => { pending = null; sendMinutes(v); }, 300);
        mark(v);
      };
      const mark = v => chips.forEach((b, i) => b.classList.toggle('selected', QUICK_MINUTES[i] === v));
      const interval = stepper({label: t('train.interval'), value: state?.horns?.shift_interval_s || 60, min: 10, max: 600, step: 10, fmt: v => v + ' s',
        onChange: v => {
          clearTimeout(interval.timer); interval.pendingV = v;
          interval.timer = setTimeout(() => { interval.pendingV = null; api('/api/horns', {shift_interval_s: v}).then(setState).catch(() => {}); }, 300);
        }});
      const flush = () => {
        clearTimeout(timer); clearTimeout(interval.timer);
        if (pending !== null) { const v = pending; pending = null; sendMinutes(v); }
        if (interval.pendingV != null) { const v = interval.pendingV; interval.pendingV = null; api('/api/horns', {shift_interval_s: v}).then(setState).catch(() => {}); }
      };
      mark(cur);
      el.append(h('div.form-grid', h('div.seg-row.train-chips', ...chips), minutes.el, interval.el),
        h('div.dialog-actions', h('button.btn.btn-large.btn-blue', {onclick: () => { flush(); close(); }}, t('train.done'))));
    },
  });
}

/** The button on the Spiel page (centre row); only while the game mode is the training. */
export function trainingButton() {
  const el = h('button.btn.btn-large.g-training', {onclick: trainingDialog}, icon('clock', 26), h('span', t('train.btn')));
  return {el, update(s) { el.hidden = s.preset !== TRAINING_KEY || s.phase === 'final' || s.phase === 'shootout' || !!s.pregame?.active; }};
}
