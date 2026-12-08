// Licht-Check (issue #243): the checklist before the Eisdisco and before a game with light automation, and on the Licht page.
// Four steps, live from /api/light/status: Daslight connected, the right show loaded (the show of the mode, admin setting
// "Erwartete Show"; no show name from Daslight is "nicht prüfbar", never a failure), the buttons of the mode found, a short
// test the operator watches in the hall. It never blocks: "Starten" is always on, "Ohne Licht starten" starts with the light
// automation off. Contract: docs/LIGHTS.md, "Licht-Check".
import {api, h, openDialog, state, t, toast} from './core.js';
import {icon} from './icons.js';
import {connText, errText, press} from './light.js';
import {markTestLocked} from './testmode.js';

let dialogOpen = false;     // one check at a time: a double tap never opens a second one
const POLL_MS = 1500;
const TEST_MS = 2000;                 // the test button stays on this long, then goes off again
const GAME_ROLES = ['celebration', 'goal_left', 'goal_right', 'light_center', 'bench_home'];   // rules.GAME_CHECK_ROLES
const roleName = role => t('light.role.' + role);

/** True while a Daslight PC is configured (the state's small ``lights`` block): without one there is no check. */
export const lightsConfigured = s => !!(s === undefined ? state : s)?.lights?.configured;

/** The check asks before a game of a mode that uses the light (``lights.game_light``: the admin's per-mode switch, else the
 * Celtics senior modes; rules.preset_enabled), whether the Licht-Automatik is on or not (a new game switches it off). */
export const gameUsesLight = s => lightsConfigured(s) && !!(s === undefined ? state : s)?.lights?.game_light;

/** The roles a mode uses: the game's fixed set; the Eisdisco's are the ones with a picked button. */
export const modeRoles = (mode, st) => mode === 'game' ? GAME_ROLES : Object.keys(st?.roles || {}).filter(r => st.roles[r].picked);

/** The four steps for ``mode`` ("game" | "disco") from a status answer: [{key, state: ok|bad|unknown, text, hints}]. ``tested``:
 * the operator ticked "Licht geht". Pure, so the panel and its checks share it. */
export function checkSteps(mode, st, tested, t_ = t) {
  const online = !!st && st.connection === 'online';
  const steps = [];
  steps.push(online ? {key: 'pc', state: 'ok', text: t_('lcheck.pcOk')}
    : {key: 'pc', state: 'bad', text: t_('lcheck.pcBad'), hints: [t_('light.diag.offline', {error: (st && st.error) || connText(st)})]});
  const sc = st && st.show_check;
  const match = online && sc ? sc.match[mode] : null;
  const expected = sc ? sc.expected[mode] : '';
  steps.push(!online ? {key: 'show', state: 'unknown', text: t_('lcheck.showUnknown')}
    : match === true ? {key: 'show', state: 'ok', text: t_('lcheck.showOk', {show: sc.loaded})}
    : match === false ? {key: 'show', state: 'bad', text: t_('lcheck.showBad'), hints: [t_('lcheck.showWrong', {loaded: sc.loaded, expected})]}
    : {key: 'show', state: 'unknown', text: t_('lcheck.showUnknown'), hints: [t_('lcheck.showNoName', {expected})]});
  const roles = modeRoles(mode, st);
  const missing = online ? roles.filter(r => !st.roles[r].found) : [];
  steps.push(!online ? {key: 'buttons', state: 'unknown', text: t_('lcheck.buttonsUnknown')}
    : missing.length ? {key: 'buttons', state: 'bad', text: t_('lcheck.buttonsBad'), hints: missing.map(r => t_('light.roleMissing', {role: roleName(r), label: st.roles[r].label}))}
    : roles.length ? {key: 'buttons', state: 'ok', text: t_('lcheck.buttonsOk', {n: roles.length})}
    : {key: 'buttons', state: 'unknown', text: t_('lcheck.buttonsNone')});
  steps.push(tested ? {key: 'test', state: 'ok', text: t_('lcheck.testOk')}
    : {key: 'test', state: online && !testRole(mode, st) ? 'unknown' : 'bad', text: t_('lcheck.testOpen')});
  return steps;
}

/** The role the test presses: the first found button of the mode (the centre light first, it hangs over the ice). */
export function testRole(mode, st) {
  if (!st || st.connection !== 'online') return null;
  const order = ['light_center', ...modeRoles(mode, st).filter(r => r !== 'light_center')];
  return order.find(r => modeRoles(mode, st).includes(r) && st.roles[r] && st.roles[r].found) || null;
}

const MARK = {ok: '✓', bad: '✗', unknown: '?'};

/** The Licht-Check dialog. ``mode``: "game" | "disco". ``start``: true before a start (buttons "Starten" and "Ohne Licht
 * starten"; resolves "start", "nolight" or null when dismissed), false from the Licht page (a mode switch and "Schließen";
 * resolves null). */
export function lightCheck({mode = 'game', start = false} = {}) {
  if (dialogOpen) return Promise.resolve(null);
  dialogOpen = true;
  return new Promise(resolve => {
    let st = null, tested = false, testing = false, timer = null, closed = false, ran = false, closeDialog = null;
    let cur = mode;
    const list = h('ul.lcheck-list', {role: 'status'});
    const hint = h('p.muted.lcheck-open', {hidden: true});
    const testBtn = markTestLocked(h('button.btn.btn-large.lcheck-test', {onclick: runTest}, icon('bulb', 26), h('span.lcheck-test-label', t('lcheck.test'))));
    const reconnect = h('button.btn.lcheck-reconnect', {hidden: true, onclick: () => {
      reconnect.disabled = true;
      api('/api/light/reconnect', {}, {quiet: true}).then(poll).catch(e => toast(errText(e), 'bad')).finally(() => { reconnect.disabled = false; });
    }}, icon('repeat', 22), h('span', t('light.reconnect')));
    const okBtn = h('button.btn.btn-large.lcheck-ok', {onclick: () => { tested = true; ran = true; paint(); }}, icon('check', 26), h('span', t('lcheck.lightsOk')));
    const seg = start ? null : h('div.seg-row.lcheck-modes', ['game', 'disco'].map(m =>
      h('button.btn.seg', {'data-mode': m, onclick: () => { cur = m; tested = false; ran = false; paint(); }}, t('lcheck.mode.' + m))));

    async function runTest() {
      const role = testRole(cur, st);
      if (!role || testing) return;
      testing = true;
      paint();
      const was = !!st.roles[role].on;
      const r = await press({role, on: !was});          // the Licht page's press path
      if (r) ran = true;
      // back after a moment, even when the dialog is closed meanwhile: a light must never stay on
      setTimeout(async () => { await press({role, on: was}); testing = false; if (!closed) { paint(); poll(); } }, TEST_MS);
      if (!r) { testing = false; }
      paint();
    }

    function paint() {
      const steps = checkSteps(cur, st, tested);
      list.replaceChildren(...steps.map(s => h('li.lcheck-step.is-' + s.state, {'data-step': s.key, 'data-state': s.state},
        h('span.lcheck-mark', {'aria-hidden': 'true'}, MARK[s.state]),
        h('div.lcheck-body', h('strong', s.text), ...(s.hints || []).map(x => h('p.lcheck-hint', x))))));
      const role = testRole(cur, st);
      testBtn.disabled = !role || testing;
      testBtn.querySelector('.lcheck-test-label').textContent = t(testing ? 'lcheck.testing' : 'lcheck.test');
      okBtn.disabled = !ran || tested;
      reconnect.hidden = !!st && st.connection === 'online';
      const open = steps.filter(s => s.state !== 'ok').length;
      hint.hidden = !start || !open;
      hint.textContent = t('lcheck.openHint', {n: open});
      if (seg) for (const b of seg.children) b.classList.toggle('selected', b.dataset.mode === cur);
    }
    async function poll() {
      clearTimeout(timer);
      if (closed) return;
      if (start && cur === 'game' && !state?.pregame?.active && closeDialog) { closeDialog(); return; }     // the game began elsewhere: a stale check does nothing
      try { st = await api('/api/light/status', undefined, {quiet: true}); paint(); } catch { /* the next poll */ }
      if (!closed) timer = setTimeout(poll, POLL_MS);
    }

    openDialog({
      title: t('lcheck.title'), className: 'dialog-wide dialog-lcheck',
      onClose: r => { closed = true; dialogOpen = false; clearTimeout(timer); resolve(start && (r === 'start' || r === 'nolight') ? r : null); },
      body: (el, close) => {
        closeDialog = close;
        el.append(h('p.muted', t(start ? 'lcheck.intro.' + mode : 'lcheck.introPage')), ...(seg ? [seg] : []), list,
          h('div.lcheck-testrow', testBtn, okBtn, reconnect), hint,
          h('div.dialog-actions',
            ...(start ? [
              h('button.btn.btn-large.lcheck-nolight', {onclick: () => close('nolight')}, t('lcheck.noLight')),
              h('button.btn.btn-large.btn-blue.lcheck-start', {onclick: () => close('start')}, t('lcheck.start'))]
              : [h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))])));
        paint();
        poll();
      },
    });
  });
}

/** The gate of a start: shows the check when it applies, and returns what to do: "start" (also without a check), "nolight"
 * (start with the light automation left off) or null (dismissed, or the check is already open: do not start). It changes
 * nothing itself: after the game has begun, ``applyChoice`` switches the Licht-Automatik for it. */
export async function checkBeforeStart(mode) {
  if (mode === 'game' ? !gameUsesLight() : !lightsConfigured()) return 'start';
  return lightCheck({mode, start: true});
}

/** After a game began: "Starten" switches the Licht-Automatik on for it, "Ohne Licht starten" off. Never for a game that is not
 * running: a stale answer does nothing. */
export async function applyChoice(r) {
  if (r !== 'start' && r !== 'nolight') return;
  try { await api('/api/light/config', {auto: r === 'start'}, {method: 'PUT', quiet: true}); }
  catch (e) { toast(errText(e), 'bad'); }
}

/** The "Licht-Check" button of the Licht page: runs the check without starting anything. */
export function lightCheckButton() {
  return h('button.btn.btn-large.light-check-btn', {onclick: () => lightCheck({mode: state?.disco?.active ? 'disco' : 'game'})},
    icon('bulb', 26), h('span', t('lcheck.title')));
}
