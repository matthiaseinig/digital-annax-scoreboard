// Team colour: ONE helper for the team surface and the text colour on it, used by the Spiel and Strafen pages and the
// board view (Anzeige), so a team looks the same everywhere. The text colour is picked for contrast (WCAG AA, 4.5:1)
// on the whole surface: the colour itself, its darker end (the gradient) and its lighter top (the board's gloss).
import {api, h, openDialog, setState, state, t, teamName} from './core.js';

export const DEFAULT_COLORS = {home: '#1d5bd6', guest: '#eef4f9'};
/** About a dozen hockey colours to tap (names: i18n color.<key>). */
export const PALETTE = [
  ['blue', '#1d5bd6'], ['navy', '#0b2a5b'], ['sky', '#4ba3e3'], ['red', '#c8102e'], ['maroon', '#7a1230'], ['orange', '#e8710a'],
  ['yellow', '#f2c100'], ['green', '#0a7d3e'], ['purple', '#6a2c91'], ['black', '#1a1a1a'], ['grey', '#8a949e'], ['white', '#eef4f9'],
];
const INK = ['#ffffff', '#0b1d33', '#000000'];   // tried in this order, the first with AA on the colour wins

export const isHex = v => typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v);
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
const hex2 = n => Math.round(Math.max(0, Math.min(255, n))).toString(16).padStart(2, '0');
const toHex = ([r, g, b]) => '#' + hex2(r) + hex2(g) + hex2(b);
const mix = (a, b, k) => toHex(rgb(a).map((v, i) => v + (rgb(b)[i] - v) * k));   // k = share of b

export function luminance(hex) {
  const [r, g, b] = rgb(hex).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** {c, c2, c0, on}: base colour, darker end of the gradient, lighter top, and the text colour. The text colour has AA
 * (4.5:1) on the base colour (some ink always does: white or black reaches 4.58 on any colour), and the gradient ends
 * are only moved as far from the base as that stays true: white text gets the full darker end and a limited lighter
 * top, dark text the other way round. */
export function teamSurface(color, side = 'home') {
  const c = isHex(color) ? color.toLowerCase() : DEFAULT_COLORS[side];
  const on = INK.find(ink => contrast(ink, c) >= 4.5) || INK[2];
  const end = (target, max) => {          // the furthest shade towards ``target`` (up to max) that keeps AA with ``on``
    for (let k = max; k > 0; k -= 0.02) { const x = mix(c, target, k); if (contrast(on, x) >= 4.5) return x; }
    return c;
  };
  return {c, c2: end('#000000', 0.22), c0: end('#ffffff', 0.14), on};
}

/** Sets --team-c, --team-c2, --team-c0 and --team-on on ``el``; panel.css paints .g-slab, .p-name and .bv-slab from them. */
export function applyTeamColor(el, color, side) {
  const s = teamSurface(color, side);
  const st = el.style;
  if (st.getPropertyValue('--team-c') !== s.c) { st.setProperty('--team-c', s.c); st.setProperty('--team-c2', s.c2); st.setProperty('--team-c0', s.c0); st.setProperty('--team-on', s.on); }
}

// ---- colour dialog: palette to tap, or a custom colour (hue, saturation, lightness) ---------------------
function hexToHsl(hex) {
  const [r, g, b] = rgb(hex).map(v => v / 255);
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn, l = (mx + mn) / 2;
  const s = d === 0 ? 0 : d / (1 - Math.abs(2 * l - 1));
  let hh = 0;
  if (d) hh = mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [Math.round(hh * 60), Math.round(s * 100), Math.round(l * 100)];
}
function hslToHex(hh, s, l) {
  s /= 100; l /= 100;
  const k = n => (n + hh / 30) % 12, a = s * Math.min(l, 1 - l);
  const f = n => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return toHex([f(0) * 255, f(8) * 255, f(4) * 255]);
}

/** ``custom``: the colour is only for this game (jersey "custom"); the club's colours in the library stay. */
export function colorDialog(side, {custom = false} = {}) {
  openDialog({
    title: t('color.title', {team: teamName(side)}),
    className: 'dialog-wide dialog-color',
    body: (el, close) => {
      let cur = isHex(state?.[side]?.color) ? state[side].color : DEFAULT_COLORS[side];
      const orig = {color: state?.[side]?.color, jersey: state?.[side]?.jersey};   // what "Abbrechen" puts back
      const preview = h('div.color-preview', h('div.g-slab', h('span.g-name', teamName(side))));
      const ratio = h('span.muted.small');
      const hint = h('span.tl-tag.color-auto-hint', t('color.fromCrest'));   // the colour was taken from the crest
      const paint = () => { applyTeamColor(preview, cur, side); hint.hidden = !(state?.[side]?.color_auto && cur.toLowerCase() === String(state[side].color).toLowerCase()); ratio.textContent = t('color.contrast', {ratio: contrast(teamSurface(cur, side).on, cur).toFixed(1)}); };
      // saves run one after the other, so Abbrechen can wait for the last one and then restore (it never loses to an in-flight save)
      let chain = Promise.resolve();
      const send = body => { chain = chain.then(async () => { try { setState(await api('/api/team/' + side, body)); } catch { /* toast shown */ } }); return chain; };
      const save = hex => { cur = hex; paint(); sync(); return send(custom ? {color: hex, jersey: 'custom'} : {color: hex}); };
      // a colour tap or a slider release is saved at once (the board shows it live); Abbrechen takes back what the dialog opened with.
      // The server refuses a colour together with the home/away jersey (the club's colour is used), so that case sends the jersey alone.
      const cancel = async () => {
        await chain;
        const now = state?.[side];
        if (isHex(orig.color) && now && (now.color !== orig.color || now.jersey !== orig.jersey)) {
          await send(orig.jersey === 'home' || orig.jersey === 'away' ? {jersey: orig.jersey}
            : orig.jersey === 'custom' ? {color: orig.color, jersey: 'custom'} : {color: orig.color});
        }
        close();
      };
      const tiles = PALETTE.map(([key, hex]) => {
        const b = h('button.btn.color-tile', {'aria-label': t('color.' + key), title: t('color.' + key), onclick: () => { save(hex).then(close); }});
        b.style.background = hex;
        return b;
      });
      const sync = () => tiles.forEach((b, i) => { const on = PALETTE[i][1] === cur.toLowerCase(); b.classList.toggle('selected', on); b.setAttribute('aria-pressed', String(on)); });
      // custom colour: three sliders, the colour is saved when the finger lifts
      let [hh, ss, ll] = hexToHsl(cur);
      const hex = h('output.color-hex');
      const slider = (key, max, onInput) => h('input.color-range.cr-' + key, {type: 'range', min: 0, max, step: 1, 'aria-label': t('color.' + key), oninput: onInput});
      const sl = {
        h: slider('hue', 360, e => { hh = +e.target.value; live(); }),
        s: slider('sat', 100, e => { ss = +e.target.value; live(); }),
        l: slider('light', 100, e => { ll = +e.target.value; live(); }),
      };
      const track = () => {
        sl.s.style.background = `linear-gradient(90deg, ${hslToHex(hh, 0, ll)}, ${hslToHex(hh, 100, ll)})`;
        sl.l.style.background = `linear-gradient(90deg, #000, ${hslToHex(hh, ss, 50)}, #fff)`;
      };
      const live = () => { cur = hslToHex(hh, ss, ll); hex.textContent = cur; track(); paint(); sync(); };
      for (const k of ['h', 's', 'l']) sl[k].addEventListener('change', () => save(cur));
      const setSliders = () => { [hh, ss, ll] = hexToHsl(cur); sl.h.value = hh; sl.s.value = ss; sl.l.value = ll; hex.textContent = cur; track(); };
      const custom = h('div.color-custom', {hidden: true},
        h('label.color-row', h('span.field-label', t('color.hue')), sl.h),
        h('label.color-row', h('span.field-label', t('color.sat')), sl.s),
        h('label.color-row', h('span.field-label', t('color.light')), sl.l),
        h('div.color-hexrow', h('span.field-label', t('color.hex')), hex));
      const customBtn = h('button.btn', {'aria-expanded': 'false', onclick: () => {
        custom.hidden = !custom.hidden; customBtn.setAttribute('aria-expanded', String(!custom.hidden));
        if (!custom.hidden) setSliders();
      }}, t('color.custom'));
      el.append(preview, h('div.color-meta', ratio, hint), h('div.color-grid', ...tiles), h('div.color-custom-bar', customBtn), custom,
        h('div.dialog-actions',
          h('button.btn.btn-large.dialog-cancel', {onclick: cancel}, t('common.cancel')),
          h('button.btn.btn-large.btn-blue', {onclick: () => close()}, t('common.close'))));
      paint(); sync();
    },
  });
}
