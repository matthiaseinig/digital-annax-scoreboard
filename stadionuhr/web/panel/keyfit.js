// A key with an icon and a short label never shows a cut label (#204): the label is shown whole, or dropped. Tries icon + label, then
// the label alone, then the icon alone (the key carries an aria-label for that). Re-runs when the key is resized and when fonts load.
const OFF = 'fk-off';

function overflows(btn, parts) {
  const cs = getComputedStyle(btn);
  const room = btn.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const shown = parts.filter(p => !p.classList.contains(OFF));
  const need = shown.reduce((n, p) => n + p.getBoundingClientRect().width, 0) + (parseFloat(cs.columnGap) || 0) * Math.max(0, shown.length - 1);
  return need > room + 0.5;
}

export function fitKey(btn, icon, label) {
  if (!btn.isConnected || !btn.clientWidth) return;
  const parts = [icon, label];
  icon.classList.remove(OFF); label.classList.remove(OFF);
  if (!label.textContent || !overflows(btn, parts)) return;
  icon.classList.add(OFF);
  if (!overflows(btn, parts)) return;
  icon.classList.remove(OFF); label.classList.add(OFF);
}

export function watchKey(btn, icon, label) {
  const run = () => fitKey(btn, icon, label);
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(run).observe(btn);
  document.fonts?.ready.then(run);
  return run;
}
