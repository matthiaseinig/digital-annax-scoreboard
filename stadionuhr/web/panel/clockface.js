// A clock face with fixed-width boxes: minutes | separator | seconds. Every digit sits in its own box of equal
// width and the separator box is the middle column of a symmetric grid, so the colon (or the decimal point of the
// tenths display) never moves when digits change from "1" to "0" or from "9:59" to "10:00".
import {h} from './core.js';

const digits = (box, text) => {
  if (box.dataset.v === text) return;
  box.dataset.v = text;
  box.replaceChildren(...[...text].map(c => h('span.cf-d', c)));
};

/** clockFace('tk-clock') returns {el, set('20:00' | '56.5' | '1:05')}. */
export function clockFace(cls = '') {
  const m = h('span.cf-m'), sep = h('span.cf-sep'), s = h('span.cf-s');
  const el = h('span.cf' + (cls ? '.' + cls : ''), {role: 'timer'}, m, sep, s);
  return {
    el,
    set(text) {
      const x = /^(\d+)([:.])(\d+)$/.exec(String(text));
      if (!x) { digits(m, String(text)); sep.textContent = ''; digits(s, ''); return; }
      digits(m, String(Number(x[1])));      // "05:03" reads "5:03"
      sep.textContent = x[2];
      digits(s, x[3]);
      // a screen reader hears the time once per second at most: in the last minute (hundredths, #423) the label follows the whole seconds
      const key = x[2] === '.' ? x[1] + '.' : `${x[1]}:${x[3]}`;
      if (el.dataset.lbl !== key) { el.dataset.lbl = key; el.setAttribute('aria-label', `${Number(x[1])}${x[2]}${x[3]}`); }
    },
  };
}
