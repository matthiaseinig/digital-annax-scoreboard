// The pointer plumbing of "drag a row by its handle" (the playlist edit mode, issue #179), shared by the music player (player.js, DOM
// rows) and Admin > Sounds (admin-sound-playlists.js, a virtual list). The caller decides what moving means.
export const AUTO_SCROLL_PX = 48;     // a drag near the top or bottom edge of the list scrolls it

/** Start a drag after a pointerdown ``e`` on a handle. ``box``: the scrolling element (auto-scrolled near its edges);
 * ``onMove(ev)`` on every pointer move; ``onEnd()`` once when the pointer lets go. The listeners sit on the window: moving the row in
 * the list lets go of a pointer captured by its handle. */
export function trackDrag(e, {box, onMove, onEnd}) {
  e.preventDefault();
  const move = ev => {
    if (ev.pointerId !== e.pointerId) return;
    const b = box.getBoundingClientRect();
    if (ev.clientY < b.top + AUTO_SCROLL_PX) box.scrollTop -= 14; else if (ev.clientY > b.bottom - AUTO_SCROLL_PX) box.scrollTop += 14;
    onMove(ev);
  };
  const end = ev => {
    if (ev.pointerId !== e.pointerId) return;
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', end);
    window.removeEventListener('pointercancel', end);
    onEnd();
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', end);
  window.addEventListener('pointercancel', end);
}
