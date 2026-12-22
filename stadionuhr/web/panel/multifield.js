// Game-event keys while several fields keep the match report (issue #217): goals, penalties, goalie changes are entered at
// the match report (hockey-online) then, so the Pi refuses them (409 "multi_field"). The keys stay in place, greyed; a tap
// says why instead of doing nothing. Only the time (clock, horn, music, timeouts) stays on the Pi.
// markGameKey(el) is all a key module does; the state is read when the key is tapped, the grey comes from the page flag.
import {onState, state, t, toast} from './core.js';
import {multiOn} from './fields-math.js';

let on = multiOn(state);
const why = () => t(state?.time_only ? 'cup.timeOnly.hint' : 'multi.hint');      // a U11 slot of the Celtics Cup is time only (#394)
// the marked keys (class mf-key) are found in the page when the flag toggles, never kept in a list: a list held every key of
// every page mounted since the start, and with each key its whole removed page (#317)

function paint(btn) {
  btn.classList.toggle('mf-locked', on);
  if (on) btn.setAttribute('aria-disabled', 'true'); else btn.removeAttribute('aria-disabled');
}

onState(s => {
  const next = multiOn(s);
  if (next === on) return;
  on = next;
  document.documentElement.toggleAttribute('data-multi-field', on);
  document.querySelectorAll('.mf-key').forEach(paint);
});

/** For keys that act on pointerdown (repeat on hold): runs fn unless the keys are locked, then it says why (once per press). */
export function unlessLocked(fn) {
  return (...a) => {
    if (!on) return fn(...a);
    toast(why(), 'bad mf-hint');
    return undefined;
  };
}

/** Marks a key as a game-event key: greyed and answering with the hint while state.multi_field.on. Returns the element. */
export function markGameKey(el) {
  el.classList.add('mf-key');
  el.addEventListener('click', e => {
    if (!on) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    toast(why(), 'bad mf-hint');
  }, true);
  paint(el);
  return el;
}
