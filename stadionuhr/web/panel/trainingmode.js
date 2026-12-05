// Training mit Wechselhupe (#110): the typical durations for the mode card, its dialog for any other time (#163) and, on the running
// Spiel page, the dialog to change the duration and the horn interval (the same routes as the Modus page: /api/settings, /api/horns).
import {api, confirmDialog, h, openDialog, setState, state, stepper, t} from './core.js';
import {icon} from './icons.js';

export const TRAINING_KEY = 'TRAINING';
export const QUICK_MINUTES = [20, 27, 30, 45];   // owner 2026-12-05: 27 instead of 60; any other time via the stopwatch button
// what the two routes accept (server.py GameSettings, HornSettings); tests/test_training_110.py holds them together
export const MINUTES = {min: 1, max: 90, step: 1, big: 5};
export const INTERVAL_S = {min: 10, max: 600, step: 10};

/** The controls of both dialogs: the typical durations, any duration in 1 minute steps, the horn interval. ``onMinutes`` and
 * ``onInterval`` get every change; ``set`` shows a duration without reporting it. */
function trainingFields({minutes, interval, onMinutes = () => {}, onInterval = () => {}}) {
  const mark = v => chips.forEach((b, i) => {
    b.classList.toggle('selected', QUICK_MINUTES[i] === v);
    b.setAttribute('aria-pressed', String(QUICK_MINUTES[i] === v));
  });
  const set = v => { length.set(v); mark(v); };
  const chips = QUICK_MINUTES.map(m => h('button.btn.seg', {onclick: () => { set(m); onMinutes(m); }}, t('train.pickMinutes', {minutes: m})));
  const length = stepper({label: t('train.duration'), value: minutes, ...MINUTES, onChange: v => { mark(v); onMinutes(v); }});
  const horn = stepper({label: t('train.interval'), value: interval, ...INTERVAL_S, fmt: v => v + ' s', onChange: onInterval});
  mark(minutes);
  return {el: h('div.train-fields', h('div.seg-row.train-chips', ...chips), length.el, horn.el), set, minutes: length.get, interval: horn.get};
}

/** The mode card's "Eigene Zeit" (#163): pick the duration and the horn interval, then start. Nothing is sent before "Training starten";
 * ``onStart(minutes, interval)`` resolves to false when nothing was started (then the dialog stays with its values). */
export function ownTimeDialog({minutes, interval, onStart}) {
  openDialog({
    title: t('train.ownTitle'), className: 'dialog-train dialog-train-own',
    body: (el, close) => {
      const fields = trainingFields({minutes, interval});
      const go = h('button.btn.btn-large.btn-primary', {onclick: async () => {
        go.disabled = true;                  // a second tap must not start it twice
        const started = await onStart(fields.minutes(), fields.interval());
        go.disabled = false;
        if (started) close();
      }}, icon('play'), h('span', t('train.start')));
      el.append(fields.el, h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')), go));
    },
  });
}

function trainingDialog() {
  openDialog({
    title: t('train.title'), className: 'dialog-train',
    body: (el, close) => {
      const cur = state ? Math.round(state.clock.period_length / 60) : 60;
      // the debounced changes; "Fertig" sends what is still waiting instead of dropping it after the close
      const debounced = send => {
        let timer = null, pending = null;
        const flush = () => { clearTimeout(timer); if (pending !== null) { const v = pending; pending = null; send(v); } };
        return {set: v => { clearTimeout(timer); pending = v; timer = setTimeout(flush, 300); }, flush};
      };
      const post = (path, body) => api(path, body).then(setState).catch(() => {});   // api() shows the error toast
      // A length at or below the played time ends the training at once (#114): ask first, a longer one needs no confirm.
      // Only a counting-down clock outside an overtime ends (state.py set_period_length: _regular_length is None and count_down);
      // in an overtime or a count-up clock nothing ends, so no question.
      const endsPeriod = v => state && state.clock.count_down && !state.overtime?.active && v * 60 <= state.clock.elapsed + 0.05;
      const length = debounced(async v => {
        if (endsPeriod(v) && !(await confirmDialog(t('train.shrinkConfirm', {minutes: v}), {danger: true, ok: t('train.shrinkEnd')}))) {
          fields.set(Math.round(state.clock.period_length / 60));
          return;
        }
        post('/api/settings', {period_minutes: v, keep_played: true});
      });
      const horn = debounced(v => post('/api/horns', {shift_interval_s: v}));
      const fields = trainingFields({minutes: cur, interval: state?.horns?.shift_interval_s || 60, onMinutes: length.set, onInterval: horn.set});
      el.append(fields.el, h('div.dialog-actions',
        h('button.btn.btn-large.btn-blue', {onclick: () => { length.flush(); horn.flush(); close(); }}, t('train.done'))));
    },
  });
}

/** The button on the Spiel page (centre row); only while the game mode is the training. */
export function trainingButton() {
  const el = h('button.btn.btn-large.g-training', {onclick: trainingDialog}, icon('clock', 26), h('span', t('train.btn')));
  return {el, update(s) { el.hidden = s.preset !== TRAINING_KEY || s.phase === 'final' || s.phase === 'shootout' || !!s.pregame?.active; }};
}
