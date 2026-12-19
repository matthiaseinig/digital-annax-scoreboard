// On-screen keyboard for the kiosk panel and tablets, which have no physical keyboard. Tapping a text, search,
// number or textarea field opens a FULL-SCREEN editor: the field's label and a large copy of the field on top, the
// keyboard below filling the rest. "Fertig" writes the value into the original field, "Abbrechen" discards it.
// Text fields get a keyboard that follows the UI language (German QWERTZ with ä ö ü ß, English QWERTY) with a shift
// key on both sides (double tap = caps lock), a symbols layer and a second symbols layer; number fields get a big
// numeric keypad.
//
// When it shows (osk setting under Mehr, default "auto"):
//   auto = always in the kiosk (?kiosk=1, the Pi's touch panel: Chromium on labwc does not always report its
//          touchscreen as a coarse pointer, issue #100), else any coarse pointer (touch) on a large screen (at least
//          1000 x 600 CSS px): a tablet, not a phone. Phones keep their native keyboard.
//   on / off = forced. The URL parameter ?osk=1 / ?osk=0 overrides for one load (screenshots, tests).
// A physical keyboard keeps working in the editor (typing, Enter = Fertig, Escape = Abbrechen).
import {h, lang, local, openDialog, repeatOnHold, t} from './core.js';

export function oskEnabled() {
  const q = new URLSearchParams(location.search).get('osk');
  if (q === '1') return true;
  if (q === '0') return false;
  const mode = local.get('osk', 'auto');
  if (mode === 'on') return true;
  if (mode === 'off') return false;
  if (document.documentElement.classList.contains('kiosk')) return true;
  return matchMedia('(any-pointer: coarse)').matches && Math.max(screen.width, innerWidth) >= 1000 && Math.max(screen.height, innerHeight) >= 600;
}

// ---- layouts ------------------------------------------------------------------------------------------
// A key is a character (lower case; upper() decides the shifted one) or a name: back shift sym abc sym2 space done enter.
const DE = {
  digits: [...'1234567890ß'],
  shiftDigits: [...'!"§$%&/()=?'],
  rows: [[...'qwertzuiopü'], [...'asdfghjklöä'], ['shift', ...'yxcvbnm', ',', '.', '-', 'shift']],
  shifted: {',': ';', '.': ':', '-': '_'},
};
const EN = {
  digits: [...'1234567890'],
  shiftDigits: [...'!@#$%^&*()'],
  rows: [[...'qwertyuiop'], [...'asdfghjkl', "'"], ['shift', ...'zxcvbnm', ',', '.', 'shift']],
  shifted: {',': '<', '.': '>', "'": '"'},
};
const SYM1 = [[...'@€$%&*+-=/'], [...'()[]{}<>|\\'], [...'.,:;!?\'"_#']];
const SYM2 = [[...'~^°§´`¨µ²³'], [...'©®™¿¡«»…–—'], [...'¢£¥¤¬±×÷¼½']];

const TEXT_TYPES = new Set(['text', 'search', 'url', 'email', 'password', 'tel', '']);
const isNumeric = el => el.type === 'number' || el.type === 'tel' || ['numeric', 'decimal'].includes(el.getAttribute('inputmode') || '') || el.dataset.osk === 'num';
const isField = el => el && !el.closest?.('.osk-full') && !el.readOnly && !el.disabled && el.dataset?.osk !== 'code' &&
  (el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && (TEXT_TYPES.has(el.type || '') || el.type === 'number')));

/** The name of a field for the editor header: aria-label, a label element, the placeholder or the preceding label. */
function fieldLabel(el) {
  const direct = el.getAttribute('aria-label') || el.labels?.[0]?.textContent;
  if (direct && direct.trim()) return direct.trim();
  const near = el.closest('label, .field, .stepper, .team-fields')?.querySelector('.field-label, .stepper-label');
  return (near?.textContent || el.placeholder || '').trim();
}

let editor = null;   // the open full-screen editor, one at a time

/** ``live`` (optional, a search): ``live(value, results, {close})`` runs with the text at the start and after every change; the
 * editor then has a results area (``results``, an empty div it fills) between the copy field and the keys. */
function openEditor(original, live = null) {
  if (editor) return;
  const numeric = isNumeric(original);
  const multiline = original.tagName === 'TEXTAREA';
  const L = lang === 'en' ? EN : DE;
  const decimal = numeric && (original.getAttribute('inputmode') === 'decimal' || /\./.test(String(original.step || '')) || /\./.test(String(original.min || '')));
  const negative = numeric && Number(original.min) < 0;
  const upperOk = !numeric && !['url', 'email', 'password'].includes(original.type) && original.dataset.osk !== 'nocap';

  let shift = false, caps = false, lastShift = 0, layer = 'abc';   // abc | sym | sym2
  original.blur();

  const copy = multiline
    ? h('textarea.osk-copy', {rows: 3})
    : h('input.osk-copy', {type: original.type === 'password' ? 'password' : 'text', autocomplete: 'off', spellcheck: 'false'});
  copy.value = original.value;
  copy.setAttribute('inputmode', 'none');
  if (original.maxLength > 0) copy.maxLength = original.maxLength;
  if (original.placeholder) copy.placeholder = original.placeholder;
  if (numeric) copy.dataset.num = '1';

  const close = () => {
    document.removeEventListener('keydown', onKey, true);
    root.remove();
    editor = null;
  };
  const done = () => {
    let v = copy.value;
    if (numeric) v = v.replace(',', '.');
    original.value = v;
    original.dispatchEvent(new Event('input', {bubbles: true}));
    original.dispatchEvent(new Event('change', {bubbles: true}));
    close();
  };
  const onKey = e => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === 'Enter' && !multiline) { e.preventDefault(); e.stopPropagation(); done(); }
    else e.stopPropagation();
  };

  // ---- editing ----
  const edit = key => {
    const v = copy.value;
    let a = copy.selectionStart ?? v.length, b = copy.selectionEnd ?? v.length;
    if (key === 'back') {
      if (a === b) a = Math.max(0, a - 1);
      copy.value = v.slice(0, a) + v.slice(b);
      copy.setSelectionRange(a, a);
    } else {
      if (copy.maxLength > 0 && v.length - (b - a) + key.length > copy.maxLength) return;
      copy.value = v.slice(0, a) + key + v.slice(b);
      copy.setSelectionRange(a + key.length, a + key.length);
    }
    if (shift && !caps && !numeric) { shift = false; render(); }
    copy.dispatchEvent(new Event('input', {bubbles: true}));
  };
  // typing on a physical keyboard ends the automatic capital letter, too
  copy.addEventListener('input', () => { if (shift && !caps && copy.value) { shift = false; render(); } });

  // ---- keyboard ----
  const keys = [];
  const up = () => shift || caps;
  const charKey = k => {
    const b = h('button.btn.osk-key', {type: 'button', onclick: () => edit(charOf(k))});
    b._k = k;
    keys.push(b);
    return b;
  };
  const charOf = k => {
    if (layer !== 'abc') return k;
    if (!up()) return k;
    const di = L.digits.indexOf(k);
    if (di >= 0) return L.shiftDigits[di];
    return L.shifted[k] || k.toUpperCase();
  };
  const shiftKey = () => {
    const b = h('button.btn.osk-key.osk-wide.osk-shift', {type: 'button', 'aria-label': t('osk.shift'), onclick: () => {
      const now = Date.now();
      if (caps) { caps = false; shift = false; }
      else if (shift && now - lastShift < 450) caps = true;      // second tap in a row: caps lock
      else shift = !shift;
      lastShift = now;
      render();
    }}, '⇧');
    keys.push(b);
    return b;
  };
  const special = {
    back: () => repeatOnHold(h('button.btn.osk-key.osk-wide', {type: 'button', 'aria-label': t('osk.backspace')}, '⌫'), () => edit('back')),
    shift: shiftKey,
    sym: () => h('button.btn.osk-key.osk-wide.osk-mode', {type: 'button', onclick: () => { layer = 'sym'; build(); }}, '?123'),
    abc: () => h('button.btn.osk-key.osk-wide.osk-mode', {type: 'button', onclick: () => { layer = 'abc'; build(); }}, 'ABC'),
    sym2: () => h('button.btn.osk-key.osk-wide.osk-mode', {type: 'button', onclick: () => { layer = 'sym2'; build(); }}, '#+='),
    sym1: () => h('button.btn.osk-key.osk-wide.osk-mode', {type: 'button', onclick: () => { layer = 'sym'; build(); }}, '?123'),
  };
  const row = ks => h('div.osk-row', ks.map(k => (special[k] ? special[k]() : charKey(k))));
  const enterKey = h('button.btn.btn-blue.osk-key.osk-done', {type: 'button', onclick: done}, t('osk.done'));
  const spaceRow = () => h('div.osk-row.osk-bottom',
    layer === 'abc' ? special.sym() : layer === 'sym' ? special.sym2() : special.sym1(),
    layer === 'abc' ? null : special.abc(),
    h('button.btn.osk-key.osk-space', {type: 'button', 'aria-label': t('osk.space'), onclick: () => edit(' ')}, ''),
    multiline ? h('button.btn.osk-key.osk-wide', {type: 'button', onclick: () => edit('\n')}, '⏎') : null,
    enterKey);

  const board = h('div.osk-board');
  const build = () => {
    keys.length = 0;
    let rows;
    if (layer === 'abc') {
      rows = [row([...L.digits, 'back']), ...L.rows.map(r => row(r))];
    } else {
      const src = layer === 'sym' ? SYM1 : SYM2;
      rows = [row([...L.digits, 'back']), ...src.map(r => row(r))];
    }
    board.replaceChildren(...rows, spaceRow());
    render();
  };
  const render = () => {
    keys.forEach(b => {
      if (b.classList.contains('osk-shift')) { b.classList.toggle('selected', up()); b.classList.toggle('caps', caps); return; }
      b.textContent = charOf(b._k);
    });
  };

  // ---- numeric keypad ----
  const numKeys = ['1', '2', '3', '4', '5', '6', '7', '8', '9', decimal ? '.' : negative ? '-' : 'C', '0', 'back'];
  const pad = h('div.osk-pad', numKeys.map(k => {
    const b = h('button.btn.osk-key.osk-padkey', {type: 'button', 'aria-label': k === 'back' ? t('osk.backspace') : null,
      onclick: () => { if (k === 'C') copy.value = ''; else if (k !== 'back') edit(k); }}, k === 'back' ? '⌫' : k === 'C' ? 'C' : k);
    return k === 'back' ? repeatOnHold(b, () => edit('back')) : b;
  }));

  const results = live ? h('div.osk-results', {role: 'region', 'aria-live': 'polite', 'aria-label': t('player.searchResults')}) : null;
  if (live) copy.addEventListener('input', () => live(copy.value, results, {close}));
  const title = fieldLabel(original);
  const root = h('div.osk-full', {role: 'dialog', 'aria-modal': 'true', 'aria-label': title || t('more.osk')},
    h('div.osk-top',
      h('button.btn.btn-large.osk-cancel', {type: 'button', onclick: close}, t('common.cancel')),
      h('span.osk-title', title),
      h('span.osk-ok-spacer')),
    copy,
    results,
    numeric ? h('div.osk-numwrap', pad, h('div.osk-numside', h('button.btn.btn-large.btn-blue.osk-key.osk-done', {type: 'button', onclick: done}, t('osk.done')))) : board);
  // keys must not steal the focus from the copy field
  root.addEventListener('pointerdown', e => { if (e.target.closest('.osk-key, .osk-top .btn')) e.preventDefault(); });
  root.addEventListener('mousedown', e => { if (e.target.closest('.osk-key, .osk-top .btn')) e.preventDefault(); });
  document.body.append(root);
  document.addEventListener('keydown', onKey, true);
  editor = {close};
  if (!numeric) build();
  if (upperOk && !copy.value && layer === 'abc') { shift = true; if (!numeric) render(); }   // sentence start
  if (live) live(copy.value, results, {close});
  copy.focus({preventScroll: true});
  try { copy.setSelectionRange(copy.value.length, copy.value.length); } catch { /* number-like text */ }
}

/** A search over a result list that the caller draws (Musik search, issue #257): the full-screen keyboard with a live results area
 * where the on-screen keyboard shows (oskEnabled), else a dialog with a search field for the native keyboard. ``live(value, results, {close})``
 * is called with the text now and after every change; it fills ``results``. The field itself belongs to nobody: nothing is written back. */
export function openSearch({label, placeholder = '', live}) {
  const field = h('input', {type: 'search', placeholder, 'aria-label': label, autocomplete: 'off', spellcheck: 'false'});
  field.dataset.osk = 'nocap';
  if (oskEnabled()) { openEditor(field, live); return; }
  openDialog({
    title: label, className: 'dialog-wide ms-dialog',
    body: (el, close) => {
      const results = h('div.osk-results', {role: 'region', 'aria-live': 'polite', 'aria-label': t('player.searchResults')});
      field.className = 'pl-search';
      field.addEventListener('input', () => live(field.value, results, {close}));
      el.append(h('div.pl-search-row', field), results);
      live('', results, {close});
      field.focus({preventScroll: true});
    },
  });
}

/** The full-screen editor for a field that is not on the page (a stand-in): its value goes in, and "Fertig" writes it back with an
 * input event. Used by the pairing code boxes (code-boxes.js, #381): one editor for the 8 characters, not one per box.
 * The stand-in carries its title as aria-label and ``data-osk="nocap"`` (no Shift at the start). */
export function openProxyEditor(proxy) { openEditor(proxy); }

export function initOsk() {
  // inputmode none keeps the native keyboard (of a touch laptop, a tablet in kiosk mode) from covering ours
  const quiet = e => { if (isField(e.target) && oskEnabled()) e.target.setAttribute('inputmode', 'none'); };
  document.addEventListener('pointerdown', quiet, true);
  document.addEventListener('focusin', e => {
    if (!isField(e.target) || !oskEnabled()) return;
    quiet(e);
    openEditor(e.target);
  });
  // a page change closes the editor
  window.addEventListener('hashchange', () => { if (editor) editor.close(); });
}
