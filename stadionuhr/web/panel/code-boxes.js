// The scorekeeper's pairing code as eight boxes, one character each, in two groups of four with a fixed "-" between them
// (issue #381). The dash is never typed: on the touch panel the keyboard font made a Unicode dash look like "-", and the
// code was refused. Typing normalises (capitals, O is 0, I and L are 1) and refuses what is not Crockford base 32; the focus
// moves on by itself; a paste, or several characters into one box (some on-screen keyboards do that, and so does the panel's
// own keyboard editor), fills the boxes from the current one and ignores any dash, space or zero-width character.
// With the panel's own keyboard (osk.js) a tap on any box opens ONE full-screen editor for the whole code; "Fertig" fills
// all 8 boxes from the first one (a stand-in field carries the title, the boxes' "Zeichen n von 8" labels stay for screen readers).
// Used by the Remote-Punktrichter card (ho-relay-card.js) and the per-field form (ho-fields-card.js).
import {h, t} from './core.js';
import {CODE_LEN, codeChars, codeComplete, normaliseCode} from './fields-math.js';

const GROUP = CODE_LEN / 2;

/** ``onChange()`` after every change of the boxes, ``onEnter()`` on Enter in a box. Returns {el, value, complete, clear,
 * focus, fill}: ``value()`` is the normalised text of the boxes, ``complete()`` true for 8 valid characters. */
export function codeBoxes({onChange = () => {}, onEnter = () => {}, label = ''} = {}) {
  const boxes = Array.from({length: CODE_LEN}, (_, i) => h('input.text-input.cb-box', {
    type: 'text', autocomplete: 'off', autocorrect: 'off', autocapitalize: 'characters', spellcheck: 'false', inputmode: 'text',
    'aria-label': t('horelay.card.char', {n: i + 1}), dataset: {i: String(i), osk: 'code'},
  }));
  const msg = h('p.muted.cb-msg', {'aria-live': 'polite', hidden: true});
  const title = label || t('horelay.card.codeTitle');
  const dash = h('span.cb-dash', {'aria-hidden': 'true'}, '-');
  const row = h('div.cb-row', {role: 'group', 'aria-label': title},
    h('span.cb-group', ...boxes.slice(0, GROUP)), dash, h('span.cb-group', ...boxes.slice(GROUP)));
  const el = h('div.cb', row, msg);

  const value = () => boxes.map(b => b.value).join('');
  const complete = () => boxes.every(b => b.value) && codeComplete(normaliseCode(value()));
  /** ``why``: false (no message), 'bad' (a character that is not in the alphabet) or 'dash' (the dash is already there). */
  const reject = why => {
    msg.hidden = !why;
    if (why) msg.textContent = why === 'dash' ? t('horelay.card.dashFixed') : t('horelay.fields.codeBad');
  };
  const focusAt = i => {
    if (document.querySelector('.osk-full')) return;     // the panel keyboard editor is open: it keeps the focus
    const b = boxes[Math.max(0, Math.min(CODE_LEN - 1, i))]; b.focus(); b.select();
  };

  /** Put the characters of ``raw`` into the boxes from box ``from``; ``move``: the focus follows the last one. */
  function fill(raw, from = 0, move = true) {
    const chars = codeChars(raw);
    const ignored = normaliseCode(raw).length > chars.length;
    reject(ignored && 'bad');
    if (chars.length > 1) boxes.slice(from).forEach(b => { b.value = ''; });      // a paste replaces the rest, it does not mix with an older code
    chars.slice(0, CODE_LEN - from).forEach((c, k) => { boxes[from + k].value = c; });
    if (move && chars.length) focusAt(Math.min(from + chars.length, CODE_LEN - 1));
    onChange();
  }

  // the panel keyboard: one editor for the code, opened by a tap on any box
  async function openEditor() {
    const {oskEnabled, openProxyEditor} = await import('./osk.js');
    if (!oskEnabled() || document.querySelector('.osk-full')) return false;
    const proxy = h('input', {type: 'text', autocomplete: 'off', spellcheck: 'false', 'aria-label': title, dataset: {osk: 'nocap'}});
    proxy.value = value();
    proxy.addEventListener('input', () => { boxes.forEach(b => { b.value = ''; b._prev = ''; }); fill(proxy.value, 0, false); boxes.forEach(b => { b._prev = b.value; }); });
    boxes.forEach(b => b.setAttribute('inputmode', 'none'));       // no native keyboard over ours
    openProxyEditor(proxy);
    return true;
  }

  boxes.forEach((box, i) => {
    box.addEventListener('focus', () => { box.select(); openEditor(); });
    box.addEventListener('input', e => {
      const raw = box.value, prev = box._prev || '';
      const typed = e.inputType !== undefined;        // a key or a paste; the panel keyboard editor sends a plain event: no focus jump
      if (!raw) { box._prev = ''; reject(false); onChange(); return; }
      let text = raw;
      if (prev && text.length === 2 && text.includes(prev)) text = text.startsWith(prev) ? text.slice(1) : text.slice(0, 1);   // typed over a filled box
      box.value = prev;
      if (!codeChars(text).length) { reject(normaliseCode(text) ? 'bad' : 'dash'); return; }      // refused: the box keeps what it had
      fill(text, i, typed);
      boxes.forEach(b => { b._prev = b.value; });
    });
    box.addEventListener('paste', e => {
      e.preventDefault();
      fill(e.clipboardData?.getData('text') || '', i);
      boxes.forEach(b => { b._prev = b.value; });
    });
    box.addEventListener('keydown', e => {
      if (e.key === 'Backspace' && !box.value && i > 0) {
        e.preventDefault();
        boxes[i - 1].value = ''; boxes[i - 1]._prev = '';
        focusAt(i - 1); reject(false); onChange();
      } else if (e.key === 'ArrowLeft' && i > 0) { e.preventDefault(); focusAt(i - 1); }
      else if (e.key === 'ArrowRight' && i < CODE_LEN - 1) { e.preventDefault(); focusAt(i + 1); }
      else if (e.key === 'Enter') { e.preventDefault(); onEnter(); }
    });
  });

  return {
    el, value, complete,
    clear() { boxes.forEach(b => { b.value = ''; b._prev = ''; }); reject(false); onChange(); },
    focus: (i = 0) => focusAt(i),
    fill,
  };
}
