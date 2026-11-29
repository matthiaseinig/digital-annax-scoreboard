// Arithmetic of the crescendo volume control (volume.js): percent values snapped to 5 %, no DOM, tested under node.
export const STEP = 5;
const clamp = v => Math.max(0, Math.min(100, v));

/** Nearest multiple of 5 within 0 to 100 (not a number reads 0). */
export const snap = v => (Number.isFinite(v) ? clamp(Math.round(v / STEP) * STEP) : 0);

/** The speaker's icon name for a volume in percent: muted with an X at 0, then one arc up to 33 %, two up to 66 %, three above. */
export const volumeIcon = p => (p <= 0 ? 'mute' : p <= 33 ? 'volume1' : p <= 66 ? 'volume2' : 'volume3');

/** Percent for a pointer at ``x`` over a track that starts at ``left`` and is ``width`` px wide. */
export const pctFromX = (x, left, width) => (width > 0 ? snap(((x - left) / width) * 100) : 0);

/** The value after a key press (arrows move one step, Page keys two, Home and End the ends); null for other keys. */
export function keyStep(key, v) {
  switch (key) {
    case 'ArrowRight': case 'ArrowUp': return clamp(Math.floor(v / STEP) * STEP + STEP);
    case 'ArrowLeft': case 'ArrowDown': return clamp(Math.ceil(v / STEP) * STEP - STEP);
    case 'PageUp': return clamp(Math.floor(v / STEP) * STEP + 2 * STEP);
    case 'PageDown': return clamp(Math.ceil(v / STEP) * STEP - 2 * STEP);
    case 'Home': return 0;
    case 'End': return 100;
    default: return null;
  }
}

/** The pending user value of a volume control.
 * user(v): the finger moved (pending until sent); sent(v): the debounce sent v (pending until the server echoes it or
 * ``holdMs`` passed); server(v): true when the server value may be shown now. */
export function volumeSync(now = () => Date.now(), holdMs = 1500) {
  let pending = null, until = 0;
  return {
    user(v) { pending = v; until = Infinity; },
    sent(v) { pending = v; until = now() + holdMs; },
    server(v) {
      if (pending === null) return true;
      if (v === pending || now() >= until) { pending = null; return true; }
      return false;
    },
    get pending() { return pending; },
  };
}

/** The options of the master volume call (sound.js masterVolume) for a route of the top bar's volume button (docs/SPEC.md 4.9):
 * the Musik tab names its own key, the pages of a game or of an Eisdisco kind name ``modeKeyOf``, every other page (start, Modus,
 * Mehr, Admin, custom mode) names only a running Eisdisco kind, else "": nothing is remembered under the last game mode there. */
const GAME_ROUTES = new Set(['game', 'penalties', 'light', 'disco', 'free', 'figure', 'training']);
export function volumeOptions(route) {
  return route === 'sound' ? {musik: true} : GAME_ROUTES.has(route) ? {} : {idle: true};
}
