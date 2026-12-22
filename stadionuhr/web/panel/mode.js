// Modus: current mode, settings of the running game, horns (DESIGN-PANEL 3.4).
import {api, confirmDialog, h, setState, state, stepper, switchRow, t, teamName, toast, ui} from './core.js';
import {icon} from './icons.js';
import {applyCrestState, crestPicker} from './crests.js';
import {colorDialog} from './teamcolor.js';
import {teamPicker} from './teamlib.js';
import {loadPresets, modeText} from './start.js';
import {confirmEndTest, testKind} from './testgame.js';
import {markTestLocked} from './testmode.js';

/** Name and crest of one team (stored locally on the Pi, in the snapshot as home.name and home.logo_url). */
function teamRow(side) {
  const img = h('img.team-crest', {alt: '', hidden: true});
  const name = h('input.text-input', {type: 'text', maxlength: 48, placeholder: t(side === 'home' ? 'team.home' : 'team.guest'), 'aria-label': t('mode.teamName'), 'data-autosave': true});
  const short = h('input.text-input.team-short', {type: 'text', maxlength: 5, 'aria-label': t('mode.teamShort'), placeholder: t('mode.teamShort'), 'data-autosave': true});
  const save = () => api('/api/team/' + side, {name: name.value, short: short.value}).then(setState).catch(() => {});
  for (const f of [name, short]) {
    f.addEventListener('change', save);
    f.addEventListener('keydown', e => { if (e.key === 'Enter') { f.blur(); } });
  }
  const swatch = h('span.team-swatch');
  const colorBtn = h('button.btn.team-color-btn', {onclick: () => colorDialog(side)}, swatch, h('span', t('mode.teamColor')));
  const crestBox = h('span.team-crest-box', {hidden: true}, img);
  const pickName = h('strong.team-pick-name', teamName(side));
  const remove = h('button.btn', {onclick: () => api('/api/team/' + side + '/logo', undefined, {method: 'DELETE'}).then(applyCrestState).catch(() => {})}, t('mode.teamLogoRemove'));
  const el = h('div.team-row.team-' + side,
    h('div.team-fields',
      h('button.btn.team-pick', {'aria-label': t('mode.teamPick', {team: teamName(side)}), onclick: () => teamPicker(side)},
        crestBox, pickName, h('span.muted.small.team-pick-hint', t('mode.teamFromList'))),
      h('div.inline-row', name),
      h('div.inline-row', short, colorBtn),
      h('div.inline-row', h('button.btn', {onclick: () => crestPicker(side)}, icon('upload', 22), h('span', t('mode.teamLogoPick'))), remove)));
  return {el, update(s) {
    const d = s[side];
    if (document.activeElement !== name) name.value = d.name || '';
    if (document.activeElement !== short) short.value = d.short || '';
    swatch.style.background = d.color || '';
    const logo = d.logo_url || null;
    if ((img.getAttribute('src') || null) !== logo) { if (logo) img.src = logo; else img.removeAttribute('src'); }
    img.hidden = !logo; crestBox.hidden = !logo;
    pickName.textContent = d.name || t(side === 'home' ? 'team.home' : 'team.guest');
    remove.disabled = !logo;
  }};
}

export default {
  mount(view) {
    const teams = {home: teamRow('home'), guest: teamRow('guest')};
    const s0 = state;
    const current = h('div.mode-current', h('span.mode-kicker', t('mode.title')), h('strong.mode-name'), h('span.muted.mode-sum'));
    const vals = {
      periods: s0 ? s0.periods : 3,
      period_minutes: s0 ? s0.clock.period_length / 60 : 20,
      intermission_minutes: s0 ? s0.intermission.length / 60 : 15,
      timeouts_per_team: s0 ? s0.timeout.per_team : 1,
      timeout_seconds: s0 ? s0.timeout.length : 30,
      tenths_last_minute: s0 ? s0.clock.tenths_last_minute : true,
    };
    let countDown = s0 ? s0.clock.count_down : false;
    let dirty = false;
    const applyBtn = h('button.btn.btn-large.btn-blue', {disabled: true}, t('mode.apply'));
    const mark = () => { dirty = true; applyBtn.disabled = false; };
    const steppers = {
      periods: stepper({label: t('mode.periods'), value: vals.periods, min: 1, max: 9, onChange: v => { vals.periods = v; mark(); }}),
      period_minutes: stepper({label: t('mode.minutes'), value: vals.period_minutes, min: 1, max: 90, onChange: v => { vals.period_minutes = v; mark(); }}),
      intermission_minutes: stepper({label: t('mode.intermission'), value: vals.intermission_minutes, min: 0, max: 60, onChange: v => { vals.intermission_minutes = v; mark(); }}),
      timeouts_per_team: stepper({label: t('mode.timeouts'), value: vals.timeouts_per_team, min: 0, max: 3, onChange: v => { vals.timeouts_per_team = v; mark(); }}),
      timeout_seconds: stepper({label: t('mode.timeoutLength'), value: vals.timeout_seconds, min: 10, max: 120, step: 10, fmt: v => v + ' s', onChange: v => { vals.timeout_seconds = v; mark(); }}),
    };
    const dirBtns = [false, true].map(v => h('button.btn.seg', {onclick: () => { countDown = v; renderDir(); mark(); }}, t(v ? 'mode.countDown' : 'mode.countUp')));
    const renderDir = () => dirBtns.forEach((b, i) => b.classList.toggle('selected', countDown === Boolean(i)));
    applyBtn.addEventListener('click', async () => {
      try {
        await api('/api/settings', vals);
        setState(await api('/api/clock', {count_down: countDown}));
        dirty = false; applyBtn.disabled = true;
        toast(t('mode.applied'));
      } catch { /* toast shown */ }
    });

    const periodOut = h('output.stepper-value');
    const setPeriod = d => api('/api/period', {value: Math.max(0, Math.min(9, state.period + d))}).then(setState).catch(() => {});
    const hornPost = body => api('/api/horns', body).then(setState).catch(() => {});
    const horns = s0 ? s0.horns : {};
    const sw = {
      shift_enabled: switchRow(t('mode.shiftHorn'), horns.shift_enabled, v => hornPost({shift_enabled: v})),
      period_end: switchRow(t('horn.periodEnd'), horns.period_end, v => hornPost({period_end: v})),
      intermission_end: switchRow(t('horn.intermissionEnd'), horns.intermission_end, v => hornPost({intermission_end: v})),
      timeout_end: switchRow(t('horn.timeoutEnd'), horns.timeout_end, v => hornPost({timeout_end: v})),
      intermission_warning: switchRow(t('horn.intermissionWarning', {minutes: Math.round((horns.intermission_warning_s || 180) / 6) / 10}), horns.intermission_warning, v => hornPost({intermission_warning: v})),
    };
    // applied with "Übernehmen" like the other game settings; works in both counting directions (#259)
    const tenthsSw = switchRow(t('mode.tenths'), vals.tenths_last_minute, v => { vals.tenths_last_minute = v; mark(); });
    const tenthsBlock = h('div.tenths-block', tenthsSw.el, h('span.muted.small', t('mode.tenthsHint')));
    renderDir();
    const shiftIv = stepper({label: t('mode.shiftInterval'), value: horns.shift_interval_s || 60, min: 10, max: 600, step: 10, fmt: v => v + ' s',
      onChange: v => { clearTimeout(shiftIv.timer); shiftIv.timer = setTimeout(() => { shiftIv.timer = null; hornPost({shift_interval_s: v}); }, 500); }});

    view.append(h('div.page.page-scroll.page-mode',
      h('header.page-head.mode-head',
        h('button.btn.btn-large.btn-blue', {onclick: () => ui.navigate('#game')}, icon('back'), h('span', t('start.backToGame'))),
        current,
        h('button.btn.btn-large', {onclick: () => ui.navigate('#start')}, h('span', t('mode.change')))),
      h('div.mode-grid',
        h('section.card',
          h('h2', t('mode.thisGame')),
          h('div.form-grid', ...Object.values(steppers).map(x => x.el),
            h('div.stepper', h('span.stepper-label', t('mode.direction')), h('div.seg-row', ...dirBtns)),
            tenthsBlock),
          h('div.card-actions', applyBtn)),
        h('section.card',
          h('h2', t('mode.horns')),
          sw.shift_enabled.el, shiftIv.el,
          h('div.horn-switches', sw.period_end.el, sw.intermission_end.el, sw.timeout_end.el, sw.intermission_warning.el),
          h('h2.mt', t('mode.period')),
          h('div.stepper', h('span.stepper-label', t('mode.periodFix')),
            h('div.stepper-row', h('button.btn.stepper-btn', {onclick: () => setPeriod(-1), 'aria-label': t('mode.periodMinus')}, '−'), periodOut,
              h('button.btn.stepper-btn', {onclick: () => setPeriod(1), 'aria-label': t('mode.periodPlus')}, '+'))),
          h('div.card-actions',
            h('button.btn.btn-large.btn-danger', {onclick: async () => {
              const confirm = state?.game_token;       // the game the question is about (#442)
              if (await (testKind(state) ? confirmEndTest() : confirmDialog(t('mode.resetConfirm'), {danger: true, ok: t('mode.reset')}))) api('/api/reset', {confirm}).then(setState).catch(() => {});
            }}, t('mode.reset')),
            markTestLocked(h('button.btn.btn-large', {onclick: async () => {
              if (await confirmDialog(t('mode.clearConfirm'), {ok: t('mode.clear')})) api('/api/board/clear', {}).catch(() => {});
            }}, t('mode.clear'))))),
      h('section.card.teams-card', h('h2', t('mode.teams')), h('div.teams-grid', teams.home.el, teams.guest.el),
        h('p.muted.small.mt-s', t('mode.teamsHint'), ' ', t('mode.teamLogoHint'))))));

    let presets = [];
    loadPresets().then(({builtIn, custom}) => { presets = [...builtIn, ...custom]; if (state) this_update(state); });
    function this_update(s) {
      teams.home.update(s); teams.guest.update(s);
      const m = modeText(presets, s);
      current.children[1].textContent = m.name;
      current.children[2].textContent = m.summary;
      periodOut.textContent = s.period;
      if (!dirty) {
        steppers.periods.set(s.periods);
        steppers.period_minutes.set(s.clock.period_length / 60);
        steppers.intermission_minutes.set(s.intermission.length / 60);
        steppers.timeouts_per_team.set(s.timeout.per_team);
        steppers.timeout_seconds.set(s.timeout.length);
        Object.assign(vals, {periods: s.periods, period_minutes: s.clock.period_length / 60, intermission_minutes: s.intermission.length / 60,
          timeouts_per_team: s.timeout.per_team, timeout_seconds: s.timeout.length});
        vals.tenths_last_minute = !!s.clock.tenths_last_minute; tenthsSw.input.checked = vals.tenths_last_minute;
        countDown = s.clock.count_down; renderDir();
      }
      for (const [k, r] of Object.entries(sw)) if (document.activeElement !== r.input) r.input.checked = !!s.horns[k];
      if (!shiftIv.timer) shiftIv.set(s.horns.shift_interval_s);
    }
    return {update: this_update};
  },
};
