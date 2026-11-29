// Team names must never leave their panel: shrink the font to fit one line (down to MIN of the CSS size), then wrap
// onto 2 lines, then try the short name the same way, and only then ellipsize (2 lines). Measures the live element
// (scrollWidth/scrollHeight against its box), so it follows the CSS size, the viewport and the loaded font.
const MIN = 0.5, STEP = 0.94, LINES = 2;

// scrollWidth is an integer and Chrome ellipsizes on a fractional overflow: also measure the text itself
function textWidth(el) {
  const rg = document.createRange();
  rg.selectNodeContents(el);
  return rg.getBoundingClientRect().width + 1;
}

function innerWidth(el) {
  const cs = getComputedStyle(el);
  return el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
}

function fits(el, lines, room) {
  if (el.scrollWidth > el.clientWidth + 0.5 || textWidth(el) > innerWidth(el)) return false;
  if (lines === 1) return true;
  const lh = parseFloat(getComputedStyle(el).lineHeight) || parseFloat(getComputedStyle(el).fontSize) * 1.1;
  const max = Math.min(lines * lh + 1, room == null ? Infinity : room);
  return el.scrollHeight <= max + 0.5;
}

function tryText(el, text, max, room) {
  el.textContent = text;
  const min = Math.max(11, max * MIN);
  // one line: proportional shrink, then verify
  el.classList.remove('fit-wrap', 'fit-clamp');
  let size = max;
  for (let i = 0; i < 4; i++) {
    el.style.fontSize = size + 'px';
    if (fits(el, 1, room)) return true;
    const next = Math.max(min, Math.floor(size * innerWidth(el) / textWidth(el) * 100) / 100 - 0.5);
    if (next >= size) break;
    size = next;
    if (size <= min) { el.style.fontSize = min + 'px'; if (fits(el, 1, room)) return true; break; }
  }
  // two lines: the largest size in [min, max] that fits
  el.classList.add('fit-wrap');
  for (size = max; ; size = Math.max(min, size * STEP)) {
    el.style.fontSize = size + 'px';
    if (fits(el, LINES, room)) return true;
    if (size <= min) return false;
  }
}

function run(el) {
  const {full, short, room} = el._fit;
  if (!el.clientWidth) return;   // hidden page: the ResizeObserver calls again when it is shown
  const r = room ? room(el) : null;
  const key = [full, short, el.clientWidth, r].join('|');
  if (el._fitKey === key) return;
  el._fitKey = key;
  el.style.fontSize = '';
  el.classList.remove('fit-wrap', 'fit-clamp');
  const max = parseFloat(getComputedStyle(el).fontSize);
  if (tryText(el, full, max, r)) return;
  if (short && short !== full && tryText(el, short, max, r)) return;
  // nothing fits: full name at the minimum size, 2 lines, ellipsis
  el.textContent = full;
  el.style.fontSize = Math.max(11, max * MIN) + 'px';
  el.classList.add('fit-wrap', 'fit-clamp');
}

/** Show `full` (or `short` when the full name cannot fit even on 2 lines) inside el, always within el's box.
 * room(el) may return the height in px that 2 lines may use (default: 2 lines). */
export function fitName(el, full, short, room) {
  const first = !el._fit;
  const changed = first || el._fit.full !== full || el._fit.short !== short;
  el._fit = {full, short: short || '', room};
  if (first) {
    let w = el.clientWidth;
    new ResizeObserver(() => { if (el.clientWidth !== w) { w = el.clientWidth; run(el); } else if (!el._fitKey) run(el); }).observe(el);
    document.fonts?.ready.then(() => { el._fitKey = null; run(el); });
  }
  if (changed) { el._fitKey = null; el.textContent = full; }
  run(el);
}
