// A long list that only keeps the visible rows in the DOM (Admin > Sounds, issue #183: 730 tiles, 321 songs, 250 entries in one
// playlist made 16,000 elements). Every row has the same height (CSS variable --sa-row of the list, default 68 px).
import {h} from './core.js';
import {windowRange} from './admin-sound-math.js';

/** ``render(item, index)`` returns one row element; the row's height is the list's row height (set by CSS, absolute position by
 * the list). Returns {el, setItems, refreshRow, refresh, scrollToIndex, items}. */
export function vlist({items = [], render, label, className = ''}) {
  const sizer = h('div.sa-vl-sizer');
  const el = h('div.sa-vl' + className, {role: 'list', 'aria-label': label || null, tabindex: '-1'}, sizer);
  const rows = new Map();     // index -> element
  let list = items, rowH = 68, viewH = 0, queued = false;

  const measure = () => {
    const v = parseFloat(getComputedStyle(el).getPropertyValue('--sa-row'));
    rowH = v > 0 ? v : 68;
    viewH = el.clientHeight || 480;       // not laid out yet (a dialog that is opening): a screenful, the scroll event corrects it
  };
  const place = (node, i) => { node.style.transform = `translateY(${i * rowH}px)`; node.dataset.i = String(i); };
  const paint = () => {
    queued = false;
    measure();
    sizer.style.height = `${list.length * rowH}px`;
    const {from, to} = windowRange({scrollTop: el.scrollTop, viewH, rowH, count: list.length});
    for (const [i, node] of rows) if (i < from || i >= to) { node.remove(); rows.delete(i); }
    for (let i = from; i < to; i++) {
      let node = rows.get(i);
      if (!node) { node = render(list[i], i); node.classList.add('sa-vl-row'); node.setAttribute('role', 'listitem'); sizer.append(node); rows.set(i, node); }
      place(node, i);
    }
  };
  const queue = () => { if (!queued) { queued = true; requestAnimationFrame(paint); } };
  el.addEventListener('scroll', queue, {passive: true});
  if (typeof ResizeObserver === 'function') new ResizeObserver(queue).observe(el);

  const ctl = {
    el,
    get items() { return list; },
    get rowH() { return rowH; },
    /** A new list (a search, a save): rows are rebuilt for what is visible; the scroll position stays unless ``top``. */
    setItems(next, {top = false} = {}) {
      list = next;
      for (const node of rows.values()) node.remove();
      rows.clear();
      if (top) el.scrollTop = 0;
      paint();
    },
    /** One row again (the entry at ``i`` changed). */
    refreshRow(i) {
      const old = rows.get(i);
      if (!old) return;
      const node = render(list[i], i);
      node.classList.add('sa-vl-row'); node.setAttribute('role', 'listitem');
      old.replaceWith(node); rows.set(i, node); place(node, i);
    },
    refresh() { ctl.setItems(list); },
    scrollToIndex(i) {
      measure();
      const top = i * rowH;
      if (top < el.scrollTop) el.scrollTop = top;
      else if (top + rowH > el.scrollTop + viewH) el.scrollTop = top + rowH - viewH;
      paint();
    },
  };
  // first paint as soon as the list is in the page (the height is known only then); the first rows are there at once
  paint();
  queue();
  return ctl;
}
