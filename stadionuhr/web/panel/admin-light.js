// Admin > Licht (behind the PIN, like every admin page): the Daslight PC and its search, the role mapping with a test
// button per role, the scene buttons of the Licht page (pick from the show, name, order), hold times, the goal light
// switches and the per-Spielmodus switch, and the Shelly of the hall light (not Daslight: its fixed IP address, no search)
// with its webhook (admin-shelly-hook.js). The operator's Licht page only runs the light (light.js).
// The Daslight card also shows the diagnosis (issue #236): connection and its error, PC, show, pages, controls by type,
// Touch buttons, a German hint when the show offers no usable button, and the capture download for the owner.
import {api, h, stepper, switchRow, t, toast} from './core.js';
import {adminOnly, subHead} from './admin.js';
import {connText, errText, sceneButton} from './light.js';
import {hookCard} from './admin-shelly-hook.js';
import {icon} from './icons.js';

const MAP_ROLES = ['celebration', 'goal_left', 'goal_right', 'light_center', 'bench_home'];   // the Einlauf roles are the scene buttons now
const POLL_MS = 2000;
const roleName = role => t('light.role.' + role);
/** A show button in a list: its label; the Daslight page name only when the show has more than one Touch page. The page
 * name is Daslight's own (the rink's page is called "Seite 2 (2)" in Daslight), never a number added here. */
export function buttonText(b, buttons) {
  const pages = new Set((buttons || []).map(x => x.page));
  return pages.size > 1 && b.page ? b.label + ' · ' + b.page : b.label;
}

export const lightAdminPage = adminOnly({
  async mount(view) {
    let st = null, cfg = null, presets = [], songs = [], timer = null, gone = false, sig = '';
    const body = h('div.light-admin');
    view.append(h('div.page.page-scroll.page-light.page-light-admin', subHead(t('light.setup')), body));

    async function saveCfg(patch) {
      try {
        cfg = {...cfg, ...(await api('/api/light/config', patch, {method: 'PUT', quiet: true}))};
      } catch (e) { toast(errText(e), 'bad'); }
      sig = ''; refresh();
    }

    let diagEl = null;
    /** Connection, the reason when it is not online, and what the live show offers (status ``diag``). */
    function paintDiag() {
      if (!diagEl || !st) return;
      const d = st.diag, lines = [];
      const chip = h('span.chip' + (st.connection === 'online' ? '.chip-ok' : st.configured ? '.chip-bad' : ''), connText(st));
      if (st.connection !== 'online') {
        if (st.configured && st.error) lines.push(h('p.light-diag-msg', t('light.diag.offline', {error: st.error})));
      } else if (d) {
        const types = Object.entries(d.by_type || {}).map(([k, n]) => n + ' × ' + k).join(', ') || '0';
        lines.push(h('ul.light-diag-facts',
          h('li', t('light.diag.pc', {name: st.name || '?', host: st.host || ''})),
          h('li', t('light.diag.show', {name: d.project || '?'})),
          h('li', t('light.diag.pages', {n: d.pages, labels: (d.page_labels || []).length ? '· ' + d.page_labels.join(', ') : ''})),
          h('li', t('light.diag.controls', {list: types})),
          h('li', t('light.diag.buttons', {n: d.buttons})),
          d.json_version ? h('li', t('light.diag.format', {v: d.json_version})) : null));
        const show = d.project || '?';
        if (d.problem === 'format') lines.push(h('p.light-diag-msg', t('light.diag.formatUnknown', {n: (d.unreadable || 0) + (d.outside || 0)})));
        else if (d.problem) lines.push(h('p.light-diag-msg', t('light.diag.noButtons', {show})));
        if (d.duplicates && d.duplicates.length) lines.push(h('p.light-diag-msg', t('light.diag.duplicates', {labels: d.duplicates.join(', ')})));
      }
      diagEl.replaceChildren(h('div.light-diag-head', h('strong', t('light.diag.title')), chip), ...lines,
        h('div.inline-row', h('a.btn.light-capture', {href: '/api/light/capture', download: ''}, icon('download', 20), h('span', t('light.capture')))),
        h('p.muted.small', t('light.captureHint')));
    }

    function pcCard() {
      const host = h('input.text-input', {type: 'text', inputmode: 'decimal', maxlength: 15, placeholder: '192.168.1.20', 'aria-label': t('light.pcIp')});
      host.value = cfg.pc.host || '';
      const found = h('div.light-found');
      const search = h('button.btn', {onclick: async () => {
        search.disabled = true;
        found.replaceChildren(h('span.muted', t('light.searching')));
        try {
          const r = await api('/api/light/discover', {}, {quiet: true});
          found.replaceChildren(...(r.found.length ? r.found.map(f => h('button.btn.light-pick', {onclick: () => saveCfg({pc: {host: f.ip, name: f.name}})},
            icon('system', 20), h('span', f.name + ' · ' + f.ip))) : [h('span.muted', t('light.noneFound'))]));
        } catch (e) { found.replaceChildren(h('span.muted', errText(e))); }
        search.disabled = false;
      }}, icon('search', 20), h('span', t('light.search')));
      diagEl = h('div.light-diag', {role: 'status'});
      paintDiag();
      return h('section.card.light-pc', h('h2', t('light.pc')),
        h('p.muted', cfg.simulator ? t('light.pcSim') : t('light.pcHint')),
        h('div.inline-row', host, h('button.btn.btn-blue', {onclick: () => saveCfg({pc: {host: host.value.trim(), name: null}})}, t('common.save')),
          search, h('button.btn', {onclick: () => api('/api/light/reconnect', {}, {quiet: true}).then(refresh).catch(e => toast(errText(e), 'bad'))}, t('light.reconnect'))),
        found, diagEl);
    }

    const shellyText = sh => t(!sh || !sh.configured ? 'light.shellyUnconfigured' : sh.state === 'on' ? 'light.shellyOn' : sh.state === 'off' ? 'light.shellyOff' : 'light.shellyUnreachable');
    let shellyChip = null, hook = null;
    function paintShelly() {
      if (!shellyChip) return;
      const sh = st && st.shelly;
      shellyChip.textContent = shellyText(sh);
      shellyChip.className = 'chip shelly-state ' + (sh && ['on', 'off'].includes(sh.state) ? 'chip-ok' : sh && sh.configured ? 'chip-bad' : '');
      if (hook) hook.paint(!!(sh && sh.live));
    }

    /** The hall light: a Shelly relay at a fixed IP address (never a URL), generation, channel, optional password
     * (write-only), Testen (reads only, never switches), and the webhook the Shelly calls on every change. */
    function shellyCard() {
      const sc = cfg.shelly || {};
      const host = h('input.text-input', {type: 'text', inputmode: 'decimal', maxlength: 253, placeholder: '192.168.1.40', autocapitalize: 'off', spellcheck: 'false', 'aria-label': t('light.shellyHost')});
      host.value = sc.host || '';
      const gen = h('select.text-input', {'aria-label': t('light.shellyGen')},
        h('option', {value: '1', selected: sc.gen === 1}, t('light.shellyGen1')), h('option', {value: '2', selected: sc.gen !== 1}, t('light.shellyGen2')));
      const channel = h('select.text-input', {'aria-label': t('light.shellyChannel')},
        [0, 1, 2, 3].map(n => h('option', {value: String(n), selected: (sc.channel || 0) === n}, t('light.shellyChannel') + ' ' + n)));
      const pass = h('input.text-input', {type: 'password', maxlength: 64, autocomplete: 'new-password', 'aria-label': t('light.shellyPass'),
        placeholder: sc.password_set ? t('light.shellyPassSet') : t('light.shellyPass')});
      const save = h('button.btn.btn-blue', {onclick: () => {
        const h2 = host.value.trim();
        if (h2 && (/[\s\/:@?#]/.test(h2) || h2.length > 253)) { toast(t('light.shellyHostBad'), 'bad'); return; }
        const body = {host: h2, gen: Number(gen.value), channel: Number(channel.value)};
        if (pass.value) body.password = pass.value;
        saveCfg({shelly: body});
      }}, t('common.save'));
      const clear = h('button.btn', {disabled: !sc.password_set, onclick: () => saveCfg({shelly: {password: ''}})}, t('light.shellyPassClear'));
      shellyChip = h('span.chip.shelly-state');
      const test = h('button.btn', {disabled: !sc.host, onclick: async () => {
        test.disabled = true;
        toast(t('light.shellyTesting'));
        try {
          const r = await api('/api/light/hall/test', {}, {quiet: true});
          toast(r.ok ? t('light.shellyTestOk', {state: t(r.state === 'on' ? 'light.shellyOn' : 'light.shellyOff')}) : r.message || t('light.shellyUnreachable'), r.ok ? '' : 'bad');
        } catch (e) { toast(errText(e), 'bad'); }
        test.disabled = !sc.host;
        refresh();
      }}, t('light.shellyTest'));
      hook = hookCard({hook: cfg.hall_hook, host: sc.host, onChange: () => { cfg = null; sig = ''; refresh(); }});
      paintShelly();
      return h('section.card.light-shelly', h('h2', t('light.shelly'), shellyChip), h('p.muted', t('light.shellyHint')),
        h('div.light-map-row', h('strong', t('light.shellyHost')), host),
        h('div.light-map-row', h('strong', t('light.shellyGen')), gen),
        h('div.light-map-row', h('strong', t('light.shellyChannel')), channel),
        h('div.light-map-row', h('strong', t('light.shellyPass')), pass),
        h('div.light-map-row.light-shelly-actions', h('div.inline-row', save, clear, test)),
        h('p.muted.small', t('light.shellyTestHint')),
        hook.el);
    }

    function mapCard() {
      const online = st.connection === 'online';
      const rows = MAP_ROLES.map(role => {
        const r = st.roles[role];
        const sel = h('select.text-input', {'aria-label': roleName(role), disabled: !online});
        sel.append(h('option', {value: ''}, t('light.byLabel', {label: cfg.default_labels[role]})));
        const live = h('optgroup', {label: t('light.mappingLive')});
        for (const b of st.buttons) {
          const o = h('option', {value: b.uuid}, buttonText(b, st.buttons));
          if (cfg.mapping[role] && cfg.mapping[role].uuid === b.uuid) o.selected = true;
          live.append(o);
        }
        if (st.buttons.length) sel.append(live);
        sel.addEventListener('change', () => {
          const b = st.buttons.find(x => x.uuid === sel.value);
          saveCfg({mapping: {[role]: b ? {uuid: b.uuid, label: b.label} : null}});
        });
        return h('div.light-map-row', h('strong', roleName(role) + (['light_center', 'bench_home'].includes(role) && !r.found ? ' ' + t('light.unassigned') : '')), sel,
          h('span.chip' + (r.found ? '.chip-ok' : '.chip-bad'), r.found ? (r.on ? t('light.on') : t('light.found')) : t('light.missing')),
          h('button.btn', {disabled: !online || !r.found, onclick: () => api('/api/light/test', {role}, {quiet: true})
            .then(x => { toast(x.result === 'confirmed' ? t('light.testOk') : t('light.unconfirmed'), x.result === 'confirmed' ? '' : 'bad'); refresh(); })
            .catch(e => toast(errText(e), 'bad'))}, t('light.test')));
      });
      // a role whose button the live show lacks: say exactly what to add in Daslight (issue #236)
      const missing = online ? MAP_ROLES.filter(role => !st.roles[role].found) : [];
      return h('section.card.light-map', h('h2', t('light.mapping')), h('p.muted', t('light.mappingHint')),
        h('p.muted.small.light-map-live', online ? t('light.mappingLive') + ': ' + st.buttons.length : t('light.notConnected')),
        ...rows,
        ...missing.map(role => h('p.light-diag-msg.light-role-missing', t('light.roleMissing', {role: roleName(role), label: st.roles[role].label}))));
    }

    /** Einlauf buttons: the list the operator sees, in this order, each with its own display name. */
    function sceneCard() {
      const scenes = (cfg.scenes || []).map(s => ({...s}));
      const save = list => saveCfg({scenes: list});
      const move = (i, d) => { const l = scenes.slice(); [l[i], l[i + d]] = [l[i + d], l[i]]; save(l); };
      const rows = scenes.map((sc, i) => {
        const b = sceneButton(sc, st.buttons);
        const name = h('input.text-input', {type: 'text', maxlength: 40, value: sc.label, 'aria-label': t('light.sceneName'), 'data-autosave': true});
        name.addEventListener('change', () => {
          const label = name.value.trim();
          if (!label) { name.value = sc.label; return; }
          save(scenes.map((x, j) => (j === i ? {...x, label} : x)));
        });
        const sel = h('select.text-input', {'aria-label': t('light.sceneSource'), disabled: !st.buttons.length});
        sel.append(h('option', {value: ''}, b ? b.label : (sc.match || sc.label) + ' (' + t('light.missing') + ')'));
        sel.firstChild.selected = true;
        for (const x of st.buttons) if (!b || x.uuid !== b.uuid) sel.append(h('option', {value: x.uuid}, buttonText(x, st.buttons)));
        sel.addEventListener('change', () => {
          const x = st.buttons.find(y => y.uuid === sel.value);
          if (x) save(scenes.map((y, j) => (j === i ? {...y, uuid: x.uuid, match: x.label} : y)));
        });
        return h('div.light-scene-row',
          h('div.light-scene-move',
            h('button.btn.scene-up', {'aria-label': t('light.sceneUp'), disabled: i === 0, onclick: () => move(i, -1)}, icon('back', 20)),
            h('button.btn.scene-down', {'aria-label': t('light.sceneDown'), disabled: i === scenes.length - 1, onclick: () => move(i, 1)}, icon('back', 20))),
          name, sel,
          h('span.chip' + (b ? '.chip-ok' : '.chip-bad'), b ? t('light.found') : t('light.missing')),
          h('button.btn', {'aria-label': t('light.sceneRemove', {name: sc.label}), onclick: () => save(scenes.filter((_, j) => j !== i))}, icon('trash', 22)));
      });
      const used = new Set(scenes.map(sc => (sceneButton(sc, st.buttons) || {}).uuid));
      const free = st.buttons.filter(b => !used.has(b.uuid));
      const add = h('select.text-input', {'aria-label': t('light.sceneAdd'), disabled: !free.length});
      add.append(h('option', {value: ''}, free.length ? t('light.sceneAddPick') : t(st.buttons.length ? 'light.sceneNoneLeft' : 'light.notConnected')));
      for (const b of free) add.append(h('option', {value: b.uuid}, buttonText(b, st.buttons)));
      add.addEventListener('change', () => {
        const b = st.buttons.find(x => x.uuid === add.value);
        if (b && scenes.length < 12) save([...scenes, {uuid: b.uuid, label: b.label, match: b.label}]);
      });
      return h('section.card.light-scenes', h('h2', t('light.scenes')), h('p.muted', t('light.scenesHint')),
        ...(rows.length ? rows : [h('p.muted', t('light.noScenes'))]),
        h('div.light-scene-add', icon('plus', 22), add));
    }

    /** The Einlauf of the pregame (Spiel page, "Einlauf starten"): hall light off, this song, this scene. */
    function entranceCard() {
      const en = cfg.entrance || {};
      const list = h('datalist', {id: 'entrance-songs'}, songs.map(x => h('option', {value: x})));
      const song = h('input.text-input', {type: 'text', maxlength: 80, value: en.song || '', list: 'entrance-songs', 'aria-label': t('light.entranceSong'), 'data-autosave': true});
      song.addEventListener('change', () => { const v = song.value.trim(); if (v) saveCfg({entrance: {song: v}}); else song.value = en.song || ''; });
      const scene = h('select.text-input', {'aria-label': t('light.entranceScene')});
      const labels = (cfg.scenes || []).map(x => x.label);
      if (en.scene && !labels.includes(en.scene)) labels.unshift(en.scene);
      for (const l of labels) scene.append(h('option', {value: l, selected: l === en.scene}, l));
      scene.addEventListener('change', () => saveCfg({entrance: {scene: scene.value}}));
      return h('section.card.light-entrance', h('h2', t('light.entrance')), h('p.muted', t('light.entranceHint')),
        h('div.light-map-row', h('strong', t('light.entranceSong')), song, list),
        h('div.light-map-row', h('strong', t('light.entranceScene')), scene),
        h('div.light-map-row.light-entrance-hall', switchRow(t('light.entranceHallOff'), en.hall_off !== false, v => saveCfg({entrance: {hall_off: v}})).el));
    }

    function rulesCard() {
      const lim = cfg.time_limits;
      const cel = stepper({label: t('light.celebrationS'), value: cfg.times.celebration_s, min: lim.celebration_s[0], max: lim.celebration_s[1],
        fmt: v => v + ' s', onChange: v => saveCfg({times: {celebration_s: v}})});
      const cap = stepper({label: t('light.capS'), value: cfg.times.goal_light_cap_s, min: lim.goal_light_cap_s[0], max: lim.goal_light_cap_s[1], step: 5,
        fmt: v => v + ' s', onChange: v => saveCfg({times: {goal_light_cap_s: v}})});
      const otSeg = ['last', 'switch'].map(v => h('button.btn.seg' + (cfg.ot_side === v ? '.selected' : ''), {onclick: () => saveCfg({ot_side: v})}, t('light.ot.' + v)));
      return h('section.card.light-rules', h('h2', t('light.rules')),
        h('div.light-steppers', cel.el, cap.el),
        switchRow(t('light.homeCelebration'), cfg.home_celebration, v => saveCfg({home_celebration: v})).el,
        switchRow(t('light.homeGoalLight'), cfg.home_goal_light, v => saveCfg({home_goal_light: v})).el,
        switchRow(t('light.guestGoalLight'), cfg.guest_goal_light, v => saveCfg({guest_goal_light: v})).el,
        h('div.light-side', h('span.light-side-label', t('light.otSide')), h('div.seg-row', ...otSeg)));
    }

    /** The show each mode expects on the Daslight PC (issue #243): the light check compares the loaded show with it. */
    function expectedCard() {
      const ex = cfg.expected_show || {};
      const row = mode => {
        const input = h('input.text-input', {type: 'text', maxlength: 80, value: ex[mode] || '', 'aria-label': t('light.expectedShow') + ': ' + (mode === 'game' ? t('light.expectedGame') : t('light.expectedDisco')), 'data-autosave': true, 'data-mode': mode});
        input.addEventListener('change', () => { const v = input.value.trim(); if (v) saveCfg({expected_show: {[mode]: v}}); else input.value = ex[mode] || ''; });
        return h('div.light-map-row', h('strong', (mode === 'game' ? t('light.expectedGame') : t('light.expectedDisco'))), input);
      };
      return h('section.card.light-expected', h('h2', t('light.expectedShow')), h('p.muted', t('light.expectedShowHint')), row('game'), row('disco'));
    }

    function presetCard() {
      const enabled = p => (typeof cfg.presets[p.key] === 'boolean' ? cfg.presets[p.key] : (cfg.light_presets || []).includes(p.key));     // the effective state: rules.preset_enabled
      return h('section.card.light-presets', h('h2', t('light.presets')), h('p.muted', t('light.presetsHint')),
        h('div.light-preset-list', presets.map(p => switchRow(p.label, enabled(p), v => saveCfg({presets: {[p.key]: v}})).el)));
    }

    async function refresh() {
      if (gone) return;
      try {
        st = await api('/api/light/status', undefined, {quiet: true});
        if (!cfg) cfg = await api('/api/light/config', undefined, {quiet: true});
      } catch (e) {
        if (e.status === 404) body.replaceChildren(h('p.muted', t('light.unavailable')));
        return;
      }
      // rebuild only when what the page shows changed (a rebuild would drop focus in the IP field)
      const s = JSON.stringify([st.connection, st.buttons.map(b => b.uuid + b.label), st.roles, cfg]);
      paintShelly();     // the relay's state changes on its own: only the chip is repainted, never the fields
      paintDiag();       // so do the connection and the show: repainted without a rebuild (the IP field keeps focus)
      if (s === sig) return;
      sig = s;
      body.replaceChildren(pcCard(), mapCard(), shellyCard(), sceneCard(), entranceCard(), rulesCard(), presetCard(), expectedCard());
    }

    try { presets = await api('/api/presets', undefined, {quiet: true}).catch(() => []); } catch { /* none */ }
    try { songs = [...new Set(((await api('/api/sound/board', undefined, {quiet: true})).tiles || []).filter(x => x.sound_id).map(x => x.label))]; } catch { songs = []; }
    await refresh();
    const loop = () => { timer = setTimeout(async () => { await refresh(); if (!gone) loop(); }, POLL_MS); };
    loop();
    return {destroy() { gone = true; clearTimeout(timer); }};
  },
});
