// Admin > Testmodus > "Tafel" (issue #235): the ANNAX board as an editor. Every 7-segment digit is its own tappable cell; tap a cell,
// enter a character, and one tap on "Tafel senden" sends the whole board (POST /api/test/send {kind: 'board', ...}). Nothing is
// sent before that tap. 0-9 and blank use the measured encoders; "Versuch" characters (any printable ASCII) are placed raw into the
// digit's byte position, to find out what the board renders. The server validates everything again (stadionuhr/testmode.py).
import {h, t, toast} from './core.js';

const HEADERS = 'abefgh';          // telegram header bytes: never a raw character (as protocol.RAW_HEADERS)
const NIBBLES = [':', ';', '<', '=', '>'];     // the raw nibbles 0xA..0xE of the score line (0x30 + n)
const isRaw = v => typeof v === 'string';
export const rawOk = ch => typeof ch === 'string' && ch.length === 1 && ch >= ' ' && ch <= '~' && !HEADERS.includes(ch);

/** The request body of the board: the cells are numbers 0-9, null (blank) or a one character string (a Versuch character). */
export function boardBody(b) {
  const pen = side => [0, 1].map(r => b.pen[side][r].slice());
  const raw = [...b.time, ...b.score, ...['home', 'guest'].flatMap(s => b.pen[s].flat())].some(isRaw);
  return {kind: 'board', time: b.time.slice(), score: b.score.slice(), pen: {home: pen('home'), guest: pen('guest')},
    lamps: {home: b.lamps.home.slice(), guest: b.lamps.guest.slice()}, experimental: raw};
}

const blankBoard = () => ({time: [null, null, null, null], score: [null, null, null, null, null],
  pen: {home: [[null, null], [null, null]], guest: [[null, null], [null, null]]}, lamps: {home: [false, false], guest: [false, false]}});

/** The board editor card. ``send(body)`` posts one explicit send. */
export function boardCard(send) {
  const b = blankBoard();
  let sel = null;                   // the selected cell: {group, list, i, label}
  const cells = [];                 // {el, cell}
  const info = h('p.muted.small.tm-board-sel', {role: 'status'}, t('tm.board.none'));
  const rawIn = h('input.text-input.tm-board-raw', {type: 'text', maxlength: 1, autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', 'aria-label': t('tm.board.char')});
  const nibbleRow = h('div.tm-board-keys.tm-board-nibbles');

  const show = v => (v === null ? '' : String(v));
  const valueText = v => (v === null ? t('tm.board.blank') : String(v));
  const repaintCell = c => {
    const v = c.list[c.i];
    c.el.textContent = show(v);
    c.el.classList.toggle('tm-blank', v === null);
    c.el.classList.toggle('tm-raw', isRaw(v));
    c.el.setAttribute('aria-label', `${c.label}: ${valueText(v)}${isRaw(v) ? ', ' + t('tm.board.try') : ''}`);
    c.el.setAttribute('aria-pressed', String(sel === c));
    c.el.classList.toggle('selected', sel === c);
  };
  const setVal = v => {
    if (!sel) { toast(t('tm.board.none')); return; }
    sel.list[sel.i] = v;
    repaintCell(sel);
    syncSel();
  };
  const syncSel = () => {
    info.textContent = sel ? `${sel.label}: ${valueText(sel.list[sel.i])}` : t('tm.board.none');
    nibbleRow.hidden = !(sel && sel.group === 'score');
  };
  const select = c => { const old = sel; sel = c; if (old) repaintCell(old); repaintCell(c); syncSel(); };
  const cell = (group, list, i, label) => {
    const c = {group, list, i, label};
    c.el = h('button.tm-digit', {type: 'button', onclick: () => select(c)});
    cells.push(c);
    repaintCell(c);
    return c.el;
  };
  const digits = (group, list, n, label) => Array.from({length: n}, (_, i) => cell(group, list, i, `${label} ${i + 1}`));

  const lamp = (side, i) => {
    const on = () => b.lamps[side][i];
    const el = h('button.tm-lamp', {type: 'button', 'aria-pressed': 'false', onclick: () => { b.lamps[side][i] = !on(); paint(); }}, t('tm.board.tenMin'));
    const paint = () => { el.setAttribute('aria-pressed', String(on())); el.classList.toggle('on', on()); el.setAttribute('aria-label', `${t('tm.board.lamps')} ${i + 1} ${t(side === 'home' ? 'tm.board.home' : 'tm.board.guest')}: ${on() ? t('tm.board.lampOn') : t('tm.board.lampOff')}`); };
    paint();
    return el;
  };
  const side = name => h('div.tm-board-side',
    h('h3', t(name === 'home' ? 'tm.board.home' : 'tm.board.guest')),
    ...[0, 1].map(r => h('div.tm-board-row', ...digits('pen', b.pen[name][r], 2, `${t('tm.board.pen')} ${t(name === 'home' ? 'tm.board.home' : 'tm.board.guest')} ${r + 1}.`))),
    h('div.tm-board-row', lamp(name, 0), lamp(name, 1)));

  const keys = h('div.tm-board-keys', ...[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map(d => h('button.btn.tm-key', {type: 'button', onclick: () => setVal(d)}, String(d))),
    h('button.btn.tm-key.tm-key-blank', {type: 'button', onclick: () => setVal(null)}, t('tm.board.blank')));
  for (const [n, ch] of NIBBLES.entries()) {
    nibbleRow.append(h('button.btn.tm-key.tm-key-try', {type: 'button', 'aria-label': `${t('tm.board.nibble')} ${'ABCDE'[n]}`, onclick: () => setVal(ch)}, 'ABCDE'[n]));
  }
  nibbleRow.hidden = true;
  const takeRaw = () => {
    const ch = rawIn.value.slice(-1);
    rawIn.value = '';
    if (!ch) return;
    if (!rawOk(ch)) { toast(t('tm.err.bad_char'), 'bad'); return; }
    setVal(ch);
  };
  rawIn.addEventListener('input', takeRaw);

  const clockCells = [0, 1, 2, 3].map(i => cell('time', b.time, i, `${t('tm.board.clock')} ${i + 1}`));
  const time = h('div.tm-board-clock', clockCells[0], clockCells[1], h('span.tm-board-colon', {'aria-hidden': 'true'}, ':'), clockCells[2], clockCells[3]);
  const scoreCells = [0, 1, 2, 3, 4].map(i => cell('score', b.score, i, `${t(i < 2 ? 'tm.board.home' : i < 4 ? 'tm.board.guest' : 'tm.board.period')} ${i < 4 ? (i % 2) + 1 : ''}`.trim()));
  const score = h('div.tm-board-score',
    h('div.tm-board-pair', scoreCells[0], scoreCells[1]),
    h('div.tm-board-period', h('small', t('tm.board.period')), scoreCells[4]),
    h('div.tm-board-pair', scoreCells[2], scoreCells[3]));

  return h('section.card.tm-board', h('h2', t('tm.board')), h('p.muted.small', t('tm.board.hint')),
    h('div.tm-board-face', time, score, h('div.tm-board-pens', side('home'), side('guest'))),
    info,
    h('div.tm-board-pad', h('h3', t('tm.board.pick')), keys,
      h('div.tm-board-try', h('h3', h('span.tm-badge', t('tm.board.try')), ' ', t('tm.board.tryTitle')), h('p.muted.small', t('tm.board.tryHint')),
        h('div.inline-row', rawIn), nibbleRow)),
    h('button.btn.btn-large.tm-send-board', {type: 'button', onclick: () => send(boardBody(b))}, t('tm.board.send')));
}
