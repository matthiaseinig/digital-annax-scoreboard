// Licht: the Daslight light control (docs/LIGHTS.md). The Pi is one more remote next to the laptop and the phones.
// Operator page: master switch "Licht-Automatik", status, the rink with the side flip, the Einlauf scene buttons (the
// admin picks and names them, admin-light.js), Licht aus and every Touch button of the live show. Everything that
// is set up once (Daslight PC, mapping, scene buttons, rules, times, Spielmodi) lives in the admin area.
// The page polls /api/light/status while it is open.
import {api, esc, h, isAdmin, state, switchRow, t, toast, ui} from './core.js';
import {icon} from './icons.js';
import {DEFAULT_COLORS, isHex} from './teamcolor.js';
import {gameOn, modeKeyOf, sceneOffer} from './player-math.js';
import {lightCheckButton} from './lightcheck.js';

// the hall light (a Shelly relay, not Daslight) lives in hall.js; pregame.js takes these two from here
export {hallSet, hallText} from './hall.js';
import {hallButton, hallText} from './hall.js';

const POLL_MS = 2000;
// the home penalty bench light (manual only, #107): at the near rink edge (the scorekeeper's side), halfway between the left blue line
// (x 290) and the centre line (x 400). The tap target is an HTML button over the picture at the same spot (percent of the viewBox).
const BENCH = {x: 345, y: 328};
const VIEW = {x: -110, y: -26, w: 1020, h: 426};   // 40 units of ice-free room under the Strafbank lamp: its 48 px tap target stays inside the picture and 8 px clear of Mitte on phones (#267)
// lamp centres: over the crease (left, right) and the centre circle; the lamp keys with the Touch role each one stands for
const LAMP_X = {left: 90, right: 710, center: 400, bench: BENCH.x};
const LAMPS = [['left', 'goal_left'], ['right', 'goal_right'], ['center', 'light_center'], ['bench', 'bench_home']];

export const press = body => api('/api/light/press', body, {quiet: true}).then(r => {
  if (r && r.result !== 'confirmed') toast(t('light.unconfirmed'), 'bad');
  return r;
}).catch(e => { toast(errText(e), 'bad'); });

/** The running mode remembers the scene the operator last switched on (a scene button of the Licht page): PUT /api/mode-memory. */
export const rememberScene = (label, mode = modeKeyOf(state)) => api('/api/mode-memory', {scene: label, mode: mode || ''}, {method: 'PUT', quiet: true}).catch(() => {});

/** "Licht wie letztes Mal: <Szene>": the scene the running mode last had on is offered as one tap on the mode's page and never
 * pressed by itself (light automation is opt-in per game, docs/LIGHTS.md). Hidden without a remembered scene, while Daslight is
 * offline, when the scene is gone from the show or already on. ``update(s)`` reads the memory when the mode changes. */
export function sceneOfferButton() {
  let offer = null, mode, token = 0;
  const label = h('span.light-offer-label');
  const el = h('button.btn.btn-large.light-offer', {hidden: true, onclick: async () => {
    if (!offer) return;
    const r = await press({uuid: offer.uuid, on: true});
    if (r) { offer = null; el.hidden = true; }
  }}, icon('bulb', 28), label);
  async function load() {
    const mine = ++token;
    offer = null;
    el.hidden = true;
    try {
      const mem = await api('/api/mode-memory', undefined, {quiet: true});
      if (!mem?.scene) return;
      const [cfg, st] = await Promise.all([api('/api/light/config', undefined, {quiet: true}), api('/api/light/status', undefined, {quiet: true})]);
      if (mine !== token || st.connection !== 'online') return;
      offer = sceneOffer(mem.scene, cfg.scenes, st.buttons);
    } catch { return; }       // no lights, not paired: no offer
    if (offer) label.textContent = t('light.offer', {name: offer.label});
    el.hidden = !offer;
  }
  return {el, update(s) { const m = modeKeyOf(s); if (s && m !== mode) { mode = m; load(); } }};
}

export function errText(e) {
  const d = e && e.detail;
  return (d && typeof d === 'object' && d.message) ? d.message : t('light.failed');
}

/** The status chip: Verbunden / Nicht erreichbar / Nicht eingerichtet (also used by the Spiel page). */
export function connText(l) {
  if (!l || !l.configured) return t('light.conn.unconfigured');
  return t('light.conn.' + (l.connection || 'offline'));
}

/** The master switch "Licht-Automatik": same API and same state (config key ``auto``) on the Licht page and the start
 * page. ``set(auto)`` shows the state the page just learned; a failed save puts the switch back. */
export function masterSwitch({onSaved, label = t('light.auto'), hint = t('light.autoHint')} = {}) {
  const sw = switchRow(label, false, v => {
    api('/api/light/config', {auto: v}, {method: 'PUT', quiet: true})
      .then(r => { sw.input.checked = !!r.auto; if (onSaved) onSaved(r); })
      .catch(e => { sw.input.checked = !v; toast(errText(e), 'bad'); });
  }, hint);
  const el = h('div.master-switch', sw.el);
  return {el, input: sw.input, set: auto => { sw.input.checked = !!auto; }};
}

/** The show button a scene stands for: the picked uuid while the show has it, else the one button with the scene's
 * show name (a show saved again keeps its names, not always its uuids). */
export function sceneButton(scene, buttons) {
  if (scene.uuid) {
    const b = buttons.find(x => x.uuid === scene.uuid);
    if (b) return b;
  }
  const name = (scene.match || (scene.uuid ? '' : scene.label) || '').trim();
  const hits = name ? buttons.filter(x => x.label.trim() === name) : [];
  return hits.length === 1 ? hits[0] : null;
}

/** The Touch button of a goal light, centre light or Torjubel role: same lookup as the server's resolve_role (the picked uuid while
 * the show has it, else the one button with the role's label). Null while Daslight is offline or the show lacks it. */
function roleButton(role, cfg, buttons) {
  const m = (cfg && cfg.mapping && cfg.mapping[role]) || {};
  if (m.uuid) {
    const b = buttons.find(x => x.uuid === m.uuid);
    if (b) return b;
  }
  const label = m.label || (cfg && cfg.default_labels && cfg.default_labels[role]);
  const hits = label ? buttons.filter(x => x.label === label) : [];
  return hits.length === 1 ? hits[0] : null;
}

/** What the rink picture says about the teams (#245). Only while a game is on the board: the home team's name in the arrow and
 * each team's colour on the goal it shoots at, the same colour as that end's legend dot. Without a game (idle, training, free
 * skate, disco) the board still holds the last game's teams, so the picture stays neutral: "Heim greift an", grey goals. A
 * short name of one or two letters is no name ("Bw"): the full name is shown instead, and "Heim" when that is missing too. */
export function rinkTeams(s = state) {
  const live = gameOn(s);
  const color = team => (isHex(s?.[team]?.color) ? s[team].color : DEFAULT_COLORS[team]);
  const short = (s?.home?.short || '').trim(), name = (s?.home?.name || '').trim();
  const home = !live ? '' : short.length >= 3 ? short : name.length >= 3 ? name : '';
  return {live, home: home || t('team.home'), homeColor: live ? color('home') : null, guestColor: live ? color('guest') : null};
}

/** Rink from the scorekeeper's seat, seen from above: Tor Links (Wertach) on the left, Tor Rechts (Waldstr.) on the right.
 * The goal lights and the centre light hang above the creases and the centre circle and shine down onto the ice: a
 * small grey lamp marker when off, a soft yellow pool of light on the ice around it when on (the ``is-on`` class is set
 * by ``paintLamps``, so the picture itself is only redrawn when the sides change). Each lamp's name stands above the
 * rink edge. The ice is always white, whatever the theme: it is a picture of a real rink. */
function rinkSvg(side, teams) {
  // the arrow box is 176 units wide: the short name ("ESVT") fits, a long name does not
  const home = teams.home;
  const cut = s => (s.length > 12 ? s.slice(0, 11) + '…' : s);
  const arrowRight = side.home_scores === 'right';
  const faceoff = (x, y) => `<circle class="rk-circle" cx="${x}" cy="${y}" r="46"/><circle class="rk-dot" cx="${x}" cy="${y}" r="7"/>`
    + `<path class="rk-hash" d="M${x - 12} ${y - 46}v-9M${x + 12} ${y - 46}v-9M${x - 12} ${y + 46}v9M${x + 12} ${y + 46}v9"/>`;
  // the goal shows the colour of the team that shoots at it (the legend dot of that end); grey without a game
  const goal = (x, dir, isHome) => `<path class="rk-crease" d="M${x} ${178 - 36}a36 36 0 0 ${dir > 0 ? 1 : 0} 0 72z"/>`
    + `<rect class="rk-goal ${teams.live ? '' : 'is-neutral'}"${teams.live ? ` style="fill: ${isHome ? teams.homeColor : teams.guestColor}"` : ''} x="${dir > 0 ? x - 20 : x}" y="164" width="20" height="28" rx="4"/>`;
  const pool = (key, r) => `<circle class="rk-pool" data-lamp="${key}" cx="${LAMP_X[key]}" cy="${key === 'bench' ? BENCH.y : 178}" r="${r}" fill="url(#rk-pool)"/>`;
  const lamp = key => { const y = key === 'bench' ? BENCH.y : 178, k = key === 'bench' ? 0.75 : 1;   // the bench lamp is smaller: the period text stands right of it
    return `<g class="rk-lamp" data-lamp="${key}"><circle class="rk-lamp-ring" cx="${LAMP_X[key]}" cy="${y}" r="${17 * k}"/>`
    + `<circle class="rk-lamp-dome" cx="${LAMP_X[key]}" cy="${y}" r="${11 * k}"/>`
    + `<path class="rk-lamp-shine" d="M${LAMP_X[key] - 6} ${y - 3}a7 7 0 0 1 5-5"/></g>`; };
  // the name stands above the rink edge: one or two lines (the second after the dot in the i18n text)
  const lampName = key => {
    const [l1, l2] = t({left: 'light.goalLeft', right: 'light.goalRight', center: 'light.center'}[key]).split(' · ');
    return `<text class="rk-lamp-name" x="${LAMP_X[key]}" y="${l2 ? -3 : 16}" text-anchor="middle">${esc(l1)}</text>`
      + (l2 ? `<text class="rk-lamp-sub" x="${LAMP_X[key]}" y="16" text-anchor="middle">${esc(l2)}</text>` : '');
  };
  // the bench name stands left of its lamp, under the ice edge, so the period text (centred at x 400) stays clear
  const benchName = () => `<text class="rk-lamp-name rk-bench-name" x="${BENCH.x - 24}" y="${BENCH.y + 24}" text-anchor="end">${esc(t('light.bench'))}</text>`;
  const homeLeft = side.home_scores === 'left';
  return `<svg class="rink" viewBox="-110 -26 1020 426" role="img" aria-label="${esc(t('light.rinkAria'))}">
    <defs><clipPath id="rk-clip"><rect x="10" y="28" width="780" height="300" rx="104"/></clipPath>
      <linearGradient id="rk-sheen" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#e3eff9"/></linearGradient>
      <radialGradient id="rk-pool"><stop offset="0" stop-color="#ffc400" stop-opacity="0.8"/><stop offset="0.5" stop-color="#ffc400" stop-opacity="0.36"/><stop offset="1" stop-color="#ffc400" stop-opacity="0"/></radialGradient></defs>
    <rect class="rk-ice" x="10" y="28" width="780" height="300" rx="104"/>
    <rect class="rk-glow" x="10" y="28" width="780" height="300" rx="104"/>
    <g clip-path="url(#rk-clip)">
      ${pool('left', 92)}${pool('right', 92)}${pool('center', 112)}${pool('bench', 70)}
      <circle class="rk-circle rk-center" cx="400" cy="178" r="46"/>
      <line class="rk-red" x1="400" y1="28" x2="400" y2="328"/>
      <line class="rk-blue" x1="290" y1="28" x2="290" y2="328"/><line class="rk-blue" x1="510" y1="28" x2="510" y2="328"/>
      <line class="rk-goalline" x1="70" y1="28" x2="70" y2="328"/><line class="rk-goalline" x1="730" y1="28" x2="730" y2="328"/>
      ${faceoff(185, 103)}${faceoff(185, 253)}${faceoff(615, 103)}${faceoff(615, 253)}
      <circle class="rk-dot rk-blue-dot" cx="340" cy="103" r="6"/><circle class="rk-dot rk-blue-dot" cx="340" cy="253" r="6"/>
      <circle class="rk-dot rk-blue-dot" cx="460" cy="103" r="6"/><circle class="rk-dot rk-blue-dot" cx="460" cy="253" r="6"/>
      ${goal(70, 1, homeLeft)}${goal(730, -1, !homeLeft)}
    </g>
    <rect class="rk-ice-edge" x="10" y="28" width="780" height="300" rx="104"/>
    ${lamp('left')}${lamp('right')}${lamp('center')}${lamp('bench')}${benchName()}${lampName('left')}${lampName('right')}${lampName('center')}
    <g class="rk-arrow"><rect class="rk-arrow-bg" x="312" y="38" width="176" height="60" rx="20"/>
      <path d="${arrowRight ? 'M338 54h104l-12-11M442 54l-12 11' : 'M462 54H358l12-11M358 54l12 11'}"/>
      <text x="400" y="89" text-anchor="middle">${esc(t('light.homeAttacks', {team: cut(home)}))}</text></g>
    <text class="rk-period" x="400" y="352" text-anchor="middle">${esc(side.overtime ? t('light.overtime') : t('light.periodN', {n: side.period}))}</text>
  </svg>`;
}

/** The legend lines under the two ends: who shoots at this goal, with the team colour dot. */
function rinkLegend(side, teams) {
  const cell = (key, team) => {
    const color = team === 'home' ? teams.homeColor : teams.guestColor;   // null without a game: a neutral dot, like the goals
    return h('div.rink-legend-item.rl-' + key, h('span.rink-legend-dot' + (color ? '' : '.is-neutral'), {style: color ? `background: ${color}` : ''}),
      h('span', t(team === 'home' ? 'light.shootsHome' : 'light.shootsGuest')));
  };
  const homeLeft = side.home_scores === 'left';
  return [cell('left', homeLeft ? 'home' : 'guest'), cell('right', homeLeft ? 'guest' : 'home')];
}

export default {
  async mount(view) {
    let st = null, cfg = null, timer = null, gone = false, lastTeams = null;
    // the status icons in the top right corner of the rink picture: shown only while Daslight or the Shelly is not reachable
    const flags = h('div.rink-flags');
    const hall = hallButton({poll: false, confirmOff: true});   // the hall light (Shelly), same ask-before-off rule as the top bar; this page feeds its status
    // Shelly not set up: the hall light switch is disabled; this says where to set it up (Admin > Licht > Shelly)
    const hallHint = h('div.light-hall-hint', {hidden: true}, h('small.muted', t('light.hallSetupHint')),
      h('button.btn', {type: 'button', onclick: () => ui.navigate('#admin/light')}, icon(isAdmin() ? 'system' : 'lock', 20), h('span', t(isAdmin() ? 'light.setupOpen' : 'light.unlock'))));
    const warn = h('div.light-warn', {hidden: true, role: 'status'});
    const master = masterSwitch({onSaved: () => refresh()});
    const blockNote = h('small.muted.light-block');
    const sideSeg = [true, false].map(left => h('button.btn.seg', {onclick: () => saveCfg({home_starts_left: left})},
      t(left ? 'light.startLeft' : 'light.startRight')));
    const rink = h('div.light-rink');
    // the tap targets of the four lamps: HTML buttons over the picture (real 56 px targets even on a phone, kept inside the picture: see panel.css).
    // A tap presses the Touch button mapped to the lamp's role (the same press path as the scene buttons); an unmapped lamp says what to create.
    const pending = new Set();
    const tapBtns = Object.fromEntries(LAMPS.map(([key, role]) => {
      const pos = key === 'bench' ? BENCH : {x: LAMP_X[key], y: 178};
      return [key, h('button.rink-tap' + (key === 'bench' ? '.rink-bench' : ''), {type: 'button', 'aria-pressed': 'false', 'data-lamp': key,
        style: `left: ${((pos.x - VIEW.x) / VIEW.w * 100).toFixed(2)}%; --by: ${((pos.y - VIEW.y) / VIEW.h * 100).toFixed(2)}%`,
        onclick: () => tapLamp(key, role)})];
    }));
    const rinkWrap = h('div.light-rink-wrap', h('div.light-rink-pic', rink, ...Object.values(tapBtns)), flags);
    const legend = h('div.rink-legend');
    const cueRow = h('div.light-cue-row');
    const offBtn = h('button.btn.btn-large.btn-primary.light-off', {onclick: () => api('/api/light/off', {}, {quiet: true})
      .then(r => { toast(t('light.offDone', {n: r.switched_off})); refresh(); }).catch(e => toast(errText(e), 'bad'))},
    icon('stop', 34), h('span', t('light.off')));
    const showTitle = h('span.muted.light-project');
    const grid = h('div.light-pages');
    const setup = h('section.card.light-setup-link', icon('system', 26), h('span', t('light.setupLink')),
      h('button.btn', {onclick: () => ui.navigate('#admin/light')}, icon(isAdmin() ? 'system' : 'lock', 20), h('span', t(isAdmin() ? 'light.setupOpen' : 'light.unlock'))));

    const offer = sceneOfferButton();     // the running mode's last scene as one tap (also for the game modes)
    const page = h('div.page.page-scroll.page-light',
      warn,
      h('div.light-top',   // above the rink: the hall light button is in the first screen at 1280x800 and 800x480 (#168)
        h('section.card.light-auto', master.el, blockNote, lightCheckButton()),
        h('section.card.light-sidecard', h('span.light-side-label', t('light.sideLabel')), h('div.seg-row', ...sideSeg)),
        h('section.card.light-hallcard', hall.el, hallHint)),
      h('section.card.light-rink-card', rinkWrap, legend),
      h('section.card.light-cues', h('h2', t('light.cues')), offer.el, cueRow),
      h('section.card.light-show', h('div.light-show-head', h('h2', t('light.allButtons')), showTitle), grid),
      setup);
    view.append(page);

    async function saveCfg(patch) {
      try {
        cfg = {...cfg, ...(await api('/api/light/config', patch, {method: 'PUT', quiet: true}))};
      } catch (e) { toast(errText(e), 'bad'); }
      refresh();
    }

    function renderStatus() {
      if (!st) return;
      // design decision: Daslight not connected is a normal state (no lights are switched, nothing is
      // replayed), so the chip stays neutral and there is no warning banner for it, nor for goals dropped meanwhile.
      const down = [];
      if (st.connection !== 'online') down.push(['daslight', t('light.daslight'), connText(st)]);
      if (st.shelly && st.shelly.configured && st.shelly.state === 'unreachable') down.push(['shelly', t('light.shellyName'), hallText(st.shelly)]);
      flags.replaceChildren(...down.map(([key, label, why]) => h('span.rink-flag.rf-' + key, {role: 'img', title: why, 'aria-label': label + ': ' + why}, icon('unlink', 22), h('span', label))));
      hall.setStatus(st.shelly);
      hallHint.hidden = !!(st.shelly && st.shelly.configured);
      const msgs = [];
      if (!st.configured && st.auto) msgs.push(t('light.warnUnconfigured'));
      warn.hidden = !msgs.length;
      warn.replaceChildren(icon('signal', 22), h('span', msgs.join(' ')));
      master.set(st.auto);
      const seq = st.sequence;
      blockNote.textContent = seq ? (seq.stage === 'celebration' ? t('light.seq.celebration', {s: Math.ceil(seq.remaining_s)})
        : t('light.seq.light', {goal: t(seq.side === 'left' ? 'light.goalLeft' : 'light.goalRight'), s: Math.ceil(seq.remaining_s)}))
        : st.auto && st.block && st.block !== 'off' ? t('light.block.' + st.block) : '';
      blockNote.classList.toggle('is-running', !!seq);
      sideSeg[0].classList.toggle('selected', st.home_starts_left);
      sideSeg[1].classList.toggle('selected', !st.home_starts_left);
      const teams = rinkTeams();
      const key = JSON.stringify([st.side, teams]);
      if (rink.dataset.key !== key) { rink.dataset.key = key; rink.innerHTML = rinkSvg(st.side, teams); }
      if (ui.hallStatus) ui.hallStatus(st.shelly);   // the top bar's hall light takes the status read here (it does not poll on this page)
      paintLamps();
      legend.replaceChildren(...rinkLegend(st.side, teams));
      const online = st.connection === 'online';
      renderScenes(online);
      offBtn.disabled = !online;
      showTitle.textContent = st.project ? t('light.show', {name: st.project}) : '';
      renderGrid(online);
    }

    /** Lamp on while its light (goal light, centre light or penalty bench light) is on in Daslight (grey when off or offline); a calm glow over the ice while
     * Torjubel is on (its scene, or the celebration stage of a running goal sequence). */
    function paintLamps() {
      const btns = st.connection === 'online' ? st.buttons : [];
      const svg = rink.firstElementChild;
      if (!svg) return;
      const online = st.connection === 'online';
      for (const [key, role] of LAMPS) {
        const b = roleButton(role, cfg, btns);
        for (const el of svg.querySelectorAll(`[data-lamp="${key}"]`)) {
          el.classList.toggle('is-on', !!(b && b.on));
          el.classList.toggle('is-unmapped', online && !b);   // drawn dimmed: nothing is mapped to this lamp (tap: the hint)
          el.classList.toggle('is-pending', pending.has(key));
        }
        const btn = tapBtns[key];
        btn.setAttribute('aria-pressed', b && b.on ? 'true' : 'false');
        btn.setAttribute('aria-busy', pending.has(key) ? 'true' : 'false');
        btn.classList.toggle('is-unmapped', online && !b);
        const label = lampLabel(key, role);
        const hint = online && !b ? ' ' + missingText(role) : '';
        btn.setAttribute('aria-label', t('light.lampAria', {lamp: label}) + hint);
        btn.title = hint ? label + ':' + hint : label;
      }
      const c = roleButton('celebration', cfg, btns);
      svg.classList.toggle('is-celebrating', !!(c && c.on) || !!(st.sequence && st.sequence.stage === 'celebration'));
    }

    const lampLabel = (key, role) => t({left: 'light.goalLeft', right: 'light.goalRight', center: 'light.center', bench: 'light.bench'}[key]).replace(' · ', ' ');
    const missingText = role => t('light.roleMissing', {role: t('light.role.' + role), label: (cfg && cfg.mapping && cfg.mapping[role] && cfg.mapping[role].label) || (cfg && cfg.default_labels && cfg.default_labels[role]) || ''});

    /** A tap on a lamp: switches the Touch button mapped to the role (a real Daslight press, also in test mode). Pending (the lamp pulses) until Daslight has
     * answered; a tap meanwhile is queued (the last one wins) and sent when the pending press settles, so the final state is that of the last tap.
     * The server's refusals (rate limit, not the operator) come back as their text in the error toast. */
    const intent = new Map();   // key -> the state the last tap asked for, while a press is pending
    async function tapLamp(key, role) {
      if (!st) return;
      if (st.connection !== 'online') { toast(t('light.notConnected'), 'bad'); return; }
      const b = roleButton(role, cfg, st.buttons);
      if (!b) { toast(missingText(role)); return; }
      if (pending.has(key)) { intent.set(key, !intent.get(key)); return; }
      intent.set(key, !b.on);
      pending.add(key);
      paintLamps();
      try {
        let sent;
        do {
          sent = intent.get(key);
          await press({uuid: b.uuid, on: sent});
        } while (intent.get(key) !== sent);
      } finally { pending.delete(key); intent.delete(key); }
      if (!gone) await refresh();
    }

    function renderScenes(online) {
      const scenes = (cfg && cfg.scenes) || [];
      cueRow.replaceChildren(...scenes.map(sc => {
        const b = sceneButton(sc, st.buttons);
        const el = h('button.btn.btn-large.light-cue', {disabled: !online || !b, 'aria-pressed': b && b.on ? 'true' : 'false',
          onclick: () => press({uuid: b.uuid, on: !b.on}).then(r => { if (r && !b.on) rememberScene(sc.label); return refresh(); })}, icon('bulb', 34), h('span.light-cue-label', sc.label));
        el.classList.toggle('is-on', !!(b && b.on));
        return el;
      }), offBtn);
      if (!scenes.length) cueRow.prepend(h('p.muted.light-no-scenes', t('light.noScenes')));
    }

    function renderGrid(online) {
      const pages = new Map();
      for (const b of st.buttons) {
        if (!pages.has(b.page)) pages.set(b.page, []);
        pages.get(b.page).push(b);
      }
      if (!pages.size) { grid.replaceChildren(h('p.muted', online && st.project ? t('light.noButtonsShow', {show: st.project}) : t(online ? 'light.noButtons' : 'light.notConnected'))); return; }
      grid.replaceChildren(...[...pages].map(([name, btns]) => {
        const cols = Math.max(...btns.map(b => b.x + b.w));
        const g = h('div.light-grid', {style: `grid-template-columns: repeat(${cols}, minmax(0, 1fr))`},
          btns.map(b => h('button.btn.light-btn' + (b.on ? '.is-on' : '') + (b.owned ? '.is-owned' : ''), {
            style: `grid-column: ${b.x + 1} / span ${b.w}; grid-row: ${b.y + 1} / span ${b.h}`,
            'aria-pressed': b.on ? 'true' : 'false', disabled: !online,
            onclick: () => press({uuid: b.uuid}).then(refresh)},
          h('span.light-btn-label', b.label), h('small.light-btn-state', t(b.on ? 'light.on' : 'light.offState')))));
        return h('div.light-page', h('h3', name), g);
      }));
    }

    async function refresh() {
      if (gone) return;
      try {
        st = await api('/api/light/status', undefined, {quiet: true});
        cfg = await api('/api/light/config', undefined, {quiet: true});
      } catch (e) {
        if (e.status === 404) {
          warn.hidden = false;
          warn.replaceChildren(h('span', t('light.unavailable')));
        }
        return;
      }
      renderStatus();
    }

    await refresh();
    const loop = () => { timer = setTimeout(async () => { await refresh(); if (!gone) loop(); }, POLL_MS); };
    loop();
    return {
      update(s) {
        offer.update(s);
        hall.update(s);
        if (st && s && s.lights && s.lights.connection !== st.connection) refresh();
        // team colours and names come with the engine state, not with the light status: keep legend and arrow current
        if (st && s) {
          const colors = JSON.stringify([s.home?.color, s.guest?.color, s.home?.short, s.home?.name, gameOn(s)]);
          if (colors !== lastTeams) { lastTeams = colors; renderStatus(); }
        }
      },
      destroy() { gone = true; clearTimeout(timer); hall.destroy(); },
    };
  },
};

/** Spiel page: a small light status icon (only when lights are set up) and a quick "Licht aus". */
export function lightQuick() {
  const status = h('button.btn.light-quick-status', {'aria-label': t('light.title'), onclick: () => ui.navigate('#light')}, icon('bulb', 22));
  const el = h('div.light-quick', {hidden: true}, status);   // "Licht aus" is the hall light in the top bar now (#105, #112)
  return {
    el,
    update(s) {
      const l = s && s.lights;
      el.hidden = !(l && l.configured);
      if (el.hidden) return;
      const online = l.connection === 'online';
      status.classList.toggle('is-online', online);
      status.classList.toggle('is-offline', !online);
      status.classList.toggle('has-on', l.owned > 0);
      status.title = connText(l);
      status.setAttribute('aria-label', t('light.title') + ': ' + connText(l));
    },
  };
}

