// Signal-Assistent: guided recording of every key of a controller (DESIGN-PANEL section 4, contract section 8).
import {api, h, lang, onMessage, t, toast, txt, ui} from './core.js';
import {icon} from './icons.js';
import {adminOnly, subHead} from './admin.js';

const enc = encodeURIComponent;
const fmtDate = v => {
  if (!v) return '';
  const d = typeof v === 'number' ? new Date(v < 1e12 ? v * 1000 : v) : new Date(v);
  return isNaN(d) ? String(v) : d.toLocaleString(lang === 'de' ? 'de-DE' : 'en-GB', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
};
const choiceValue = c => (c && typeof c === 'object' ? (c.id ?? c.value ?? c.de ?? txt(c.label ?? c)) : c);
const choiceLabel = c => (c && typeof c === 'object' ? txt(c.label ?? c.title ?? c) : String(c));

/** Step records keyed by step id, whatever shape the server sends (map or list). */
function stepRecords(sess) {
  const s = sess.steps || {};
  if (Array.isArray(s)) return Object.fromEntries(s.map(x => [x.id ?? x.step, x]));
  return s;
}
const statusOf = (sess, id) => (stepRecords(sess)[id] || {}).status || 'pending';

/** Groups of the plan plus a group for this session's own steps. */
function groupsOf(plan, sess) {
  const groups = (plan?.groups || []).map(g => ({...g, steps: g.steps || []}));
  const custom = sess.custom_steps || Object.values(stepRecords(sess)).filter(r => r.custom);
  if (custom.length) groups.push({id: '_custom', title: sess.plan_id === 'blank' && sess.device ? sess.device : t('lab.customGroup'), steps: custom.map(c => ({choices: [], ...c, id: c.id ?? c.step, custom: true}))});
  return groups;
}
const allSteps = groups => groups.flatMap(g => g.steps.map(s => ({...s, group: g})));
const progressOf = (plan, sess) => {
  const steps = allSteps(groupsOf(plan, sess));
  const done = steps.filter(s => ['done', 'skipped'].includes(statusOf(sess, s.id))).length;
  return {done, total: steps.length};
};

function cableHint(line) {
  return t('lab.cable.' + (line === 'xd' ? 'xd' : 'xp'));
}

// ---- styles for the start screen additions (kept here, panel.css is outside this lane's scope) --------------
const LAB_CSS = `
.page-lab .lab-intro { font-size: 1rem; font-weight: 600; margin: 2px 0 6px; max-width: 110ch; }
.page-lab .lab-hardware { margin: 0 0 8px; padding: 8px 14px; border-radius: var(--radius-button); background: var(--boards-yellow); color: var(--on-boards-yellow); font-weight: 700; font-size: 0.95rem; max-width: 110ch; }
.rx-panel { display: flex; flex-direction: column; gap: 6px; padding: 8px 14px; }
.rx-panel > h2 { margin: 0; font-size: 1.1rem; }
.rx-rows { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.rx-rows > .rx-hint { grid-column: 1 / -1; }
.rx-panel.compact .rx-rows { grid-template-columns: 1fr; }
.rx-row { display: flex; flex-direction: column; gap: 2px; padding: 6px 10px; min-width: 0; border-radius: var(--radius-button); background: var(--surface-sunk); border-left: 8px solid var(--border-soft); }
.rx-row.live { border-left-color: var(--ok); }
.rx-row.silent { border-left-color: #d9a400; }
.rx-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.rx-dot { width: 14px; height: 14px; border-radius: 50%; background: var(--ink-muted); opacity: 0.5; }
.rx-row.live .rx-dot { background: var(--ok); opacity: 1; }
.rx-row.silent .rx-dot { background: #d9a400; opacity: 1; }
.rx-count { font-variant-numeric: tabular-nums; font-weight: 800; }
.rx-last { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }
.rx-hex, .rx-ascii { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 0.95rem; overflow-wrap: anywhere; }
.rx-ascii { padding: 1px 6px; border-radius: 6px; background: var(--surface); }
.rx-hint { margin: 0; font-weight: 700; color: var(--on-boards-yellow); background: var(--boards-yellow); padding: 6px 10px; border-radius: var(--radius-button); }
.rx-panel.compact { padding: 6px 12px; }
.rx-panel.compact > h2 { display: none; }
.rx-panel.compact .rx-row { flex-direction: row; align-items: center; flex-wrap: wrap; gap: 6px 16px; padding: 4px 10px; }
.new-device { display: flex; flex-direction: column; gap: 6px; }
.new-device .seg-row { flex-wrap: wrap; }
.lab-custom { display: flex; flex-direction: column; gap: 6px; }
.ref-tel, .ref-step { display: flex; flex-direction: column; gap: 2px; padding: 6px 0; border-bottom: 1px solid var(--border-soft); }
.ref-step p { margin: 0; }
.plan-card.decoded h3 { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
`;
if (!document.getElementById('lab-extra-css')) {
  const style = document.createElement('style');
  style.id = 'lab-extra-css';
  style.textContent = LAB_CSS;
  document.head.append(style);
}

// ---- receive indicator ----------------------------------------------------------------------------------
/** Live receive indicator: bytes and frames of the last 5 s per line, last frame as hex and ascii, hint after 10 s of silence.
 *  Polls /api/lab/rx once a second while it is in the DOM. ``only`` limits it to one line. */
function rxPanel(only) {
  const box = h('section.card.rx-panel', h('h2', t('lab.rx.title')));
  const rows = h('div.rx-rows');
  box.append(rows);
  const hex = v => String(v || '').replace(/\s+/g, ' ').trim();
  function render(data) {
    const lines = Object.entries(data.lines || {}).filter(([l]) => !only || l === only);
    const allSilent = lines.length > 0 && lines.every(([, st]) => st.no_signal);
    const items = lines.map(([line, st]) => {
      const live = st.frames > 0;
      return h('div.rx-row' + (live ? '.live' : st.no_signal ? '.silent' : ''),
        h('div.rx-head', h('span.rx-dot'), h('strong', t('lab.rx.line', {line: line.toUpperCase()})),
          h('span.rx-count', t('lab.rx.frames', {n: st.frames})), h('span.rx-count', t('lab.rx.bytes', {n: st.bytes})),
          h('span.small.muted', t('lab.rx.window', {s: data.window_s}))),
        st.last
          ? h('div.rx-last', h('span.small.muted', t('lab.rx.last') + ' (' + t('lab.rx.ago', {s: Math.round(st.last.age_s)}) + ')'),
            h('code.rx-hex', hex(st.last.hex)), h('code.rx-ascii', st.last.ascii))
          : h('div.rx-last', h('span.small.muted', t('lab.rx.never'))),
        st.no_signal && !allSilent ? h('p.rx-hint', t('lab.rx.hint', {s: Math.floor(st.silent_s)})) : null);
    });
    rows.replaceChildren(...items, ...(allSilent ? [ h('p.rx-hint', t('lab.rx.hint', {s: Math.floor(Math.min(...lines.map(([, st]) => st.silent_s)))}))] : []));
  }
  async function poll() {
    try { render(await api('/api/lab/rx', undefined, {quiet: true})); }
    catch { rows.replaceChildren(h('p.muted', t('lab.rx.unavailable'))); }
  }
  poll();
  const timer = setInterval(() => { if (!box.isConnected) clearInterval(timer); else poll(); }, 1000);
  box.destroy = () => clearInterval(timer);
  return box;
}

// ---- start screen: explanation, receive indicator, new device, template, decoded references, saved sessions
const BAUDS = [4800, 9600, 19200, 38400, 115200];

function newDeviceCard() {
  let line = 'xp';
  let baud = 9600;
  const name = h('input.text-input', {type: 'text', maxlength: 80, autocomplete: 'off', 'aria-label': t('lab.new.device'), placeholder: t('lab.new.devicePh')});
  const seg = (items, cur, set, label) => {
    const btns = items.map(v => h('button.btn.seg' + (v === cur ? '.selected' : ''), {onclick: () => { set(v); btns.forEach(b => b.classList.toggle('selected', b.dataset.v === String(v))); }, dataset: {v: String(v)}}, label(v)));
    return h('div.seg-row', ...btns);
  };
  return h('section.card.new-device',
    h('h2', t('lab.new.title')),
    h('p.muted.small', t('lab.new.hint')),
    h('label.field-label', t('lab.new.device')), name,
    h('label.field-label.mt', t('lab.new.line')), seg(['xp', 'xd'], line, v => { line = v; }, v => t('lab.line.' + v)),
    h('label.field-label.mt', t('lab.new.baud')), seg(BAUDS, baud, v => { baud = v; }, v => String(v)),
    h('button.btn.btn-large.btn-blue.mt', {onclick: async () => {
      if (!name.value.trim()) { toast(t('lab.new.nameRequired'), 'bad'); name.focus(); return; }
      try {
        const sess = await api('/api/lab/sessions', {plan_id: 'blank', device: name.value.trim(), line, baud});
        ui.navigate('#admin/lab/' + enc(sess.id));
      } catch { /* toast shown */ }
    }}, icon('plus', 20), h('span', t('lab.new.create'))));
}

function templateCard(plan) {
  let line = plan.line || 'xp';
  const lineBtns = ['xp', 'xd'].map(l => h('button.btn.seg' + (l === line ? '.selected' : ''), {
    onclick: () => { line = l; lineBtns.forEach(b => b.classList.toggle('selected', b.dataset.line === l)); hint.textContent = cableHint(l); },
    dataset: {line: l},
  }, t('lab.line.' + l)));
  const hint = h('p.small.cable-hint', cableHint(line));
  const total = (plan.groups || []).reduce((n, g) => n + (g.steps || []).length, 0);
  return h('section.card.plan-card',
    h('h2', txt(plan.title)),
    h('p.muted.small', t('lab.templateHint'), ' ', t('lab.stepCount', {n: total})),
    plan.line_selectable ? h('div.seg-row', ...lineBtns) : null,
    hint,
    h('button.btn.btn-large.btn-blue', {onclick: async () => {
      try {
        const sess = await api('/api/lab/sessions', {plan_id: plan.id, line});
        ui.navigate('#admin/lab/' + enc(sess.id));
      } catch { /* toast shown */ }
    }}, icon('rec', 20), h('span', t('lab.newSession'))));
}

async function chooserView(view) {
  const plansBox = h('div.plan-grid');
  const refBox = h('div.plan-grid');
  const sessBox = h('div.session-list');
  const rx = rxPanel();
  view.append(h('div.page.page-scroll.page-lab',
    subHead(t('admin.lab')),
    h('p.lab-intro', t('lab.intro')),
    h('p.lab-hardware', t('lab.hardware')),
    rx,
    h('div.plan-grid.mt', newDeviceCard(), plansBox),
    h('h2.mt', t('lab.decodedTitle')), h('p.muted.small', t('lab.decodedHint')), refBox,
    h('h2.mt', t('lab.sessions')), sessBox));
  let plans = [];
  try { plans = await api('/api/lab/plans', undefined, {quiet: true}); } catch { plansBox.append(h('p.muted', t('lab.loadFailed'))); }
  plans.filter(p => p.template).forEach(p => plansBox.append(templateCard(p)));
  plans.filter(p => p.decoded).sort((a, b) => (a.line < b.line ? 1 : -1)).forEach(plan => {
    const total = (plan.groups || []).reduce((n, g) => n + (g.steps || []).length, 0);
    refBox.append(h('section.card.plan-card.decoded',
      h('h3', txt(plan.title), ' ', h('span.chip.chip-ok', t('lab.decoded'))),
      h('p.muted.small', t('lab.controller', {name: plan.controller}) + ' · ' + t('lab.stepCount', {n: total}) + ' · ' + t('lab.line.' + plan.line)),
      h('button.btn.btn-large', {onclick: () => ui.navigate('#admin/lab/ref~' + enc(plan.id))}, t('lab.ref.view'))));
  });
  try {
    const sessions = await api('/api/lab/sessions', undefined, {quiet: true});
    const list = Array.isArray(sessions) ? sessions : Object.values(sessions || {});
    if (!list.length) sessBox.append(h('p.muted', t('lab.noSessions')));
    list.slice().sort((a, b) => (b.created ?? 0) - (a.created ?? 0)).forEach(sess => {
      const plan = plans.find(p => p.id === sess.plan_id);
      const pr = progressOf(plan, sess);
      const title = sess.device || (plan ? txt(plan.title) : sess.plan_id);
      sessBox.append(h('div.session-row',
        h('div', h('strong', title), h('small.muted', ' ' + fmtDate(sess.created ?? sess.created_at) + ' · ' + t('lab.line.' + sess.line) + ' · ' + t('lab.progress', {done: (sess.status_counts?.done ?? 0) + (sess.status_counts?.skipped ?? 0), total: sess.steps_total ?? pr.total}))),
        h('a.btn', {href: `/api/lab/sessions/${enc(sess.id)}/export.zip`, download: ''}, icon('download', 20), h('span', t('lab.export'))),
        h('button.btn.btn-blue', {onclick: () => ui.navigate('#admin/lab/' + enc(sess.id))}, t('lab.resume'))));
    });
  } catch { sessBox.append(h('p.muted', t('lab.loadFailed'))); }
  return {destroy: () => rx.destroy()};
}

// ---- decoded reference (read-only) ------------------------------------------------------------------------
async function referenceView(view, planId) {
  let plan;
  try { plan = (await api('/api/lab/plans')).find(p => p.id === planId); } catch { plan = null; }
  const back = h('button.btn', {onclick: () => ui.navigate('#admin/lab'), 'aria-label': t('common.back')}, icon('back'));
  if (!plan) { view.append(h('div.page', h('header.page-head', back, h('h1', t('admin.lab'))), h('p.muted', t('lab.ref.missing')))); return {}; }
  const ref = plan.reference || {};
  const pairs = v => String(v || '').replace(/\s+/g, '').replace(/(..)/g, '$1 ').trim();
  const ascii = v => (String(v).replace(/\s+/g, '').match(/../g) || []).map(x => { const c = parseInt(x, 16); return c >= 0x20 && c < 0x7f ? String.fromCharCode(c) : '.'; }).join('');
  view.append(h('div.page.page-scroll.page-lab',
    h('header.page-head', back, h('h1', txt(plan.title)), h('span.chip.chip-ok', t('lab.decoded'))),
    h('p.muted', t('lab.ref.readOnly'), ' ', t('lab.controller', {name: plan.controller}), ' · ', t('lab.line.' + plan.line)),
    (ref.telegrams || []).length ? h('section.card', h('h2', t('lab.ref.telegrams')),
      h('div.ref-list', ref.telegrams.map(f => h('div.ref-tel', h('strong', txt(f.title)),
        h('div', h('code.rx-hex', pairs(f.hex)), h('code.rx-ascii', ascii(f.hex))), f.source ? h('span.small.muted', f.source) : null)))) : null,
    (ref.docs || ref.captures) ? h('p.small.muted', t('lab.ref.docs') + ': ' + [...(ref.docs || []), ...(ref.captures || [])].join(', ')) : null,
    h('section.card', h('h2', t('lab.ref.steps')),
      ...plan.groups.map(g => h('div.lab-group',
        h('h3.lab-group-title', txt(g.title)),
        ...g.steps.map(st => h('div.ref-step', h('strong', txt(st.title)), h('p.small', txt(st.instruction)),
          h('p.small.muted', t('lab.ref.possible') + ': ' + (st.choices || []).map(txt).join(' / ')))))))));
  return {};
}

// ---- one session ----------------------------------------------------------------------------------------
async function sessionView(view, sid) {
  let sess, plan;
  try {
    sess = await api('/api/lab/sessions/' + enc(sid));
    const plans = await api('/api/lab/plans');
    plan = plans.find(p => p.id === sess.plan_id) || {groups: []};
  } catch {
    view.append(h('div.page', subHead(t('admin.lab')), h('p.muted', t('lab.loadFailed'))));
    return {};
  }
  let current = null;           // step id
  let recording = false;
  let liveCount = 0;
  let result = null;            // {frames, count} after stop
  let choice = null;

  const stepsBox = h('div.lab-steps-list');
  const bar = h('div.progress', h('div.progress-fill'));
  const barText = h('span.small.muted');
  const card = h('section.lab-card');
  const rx = rxPanel(sess.line);
  rx.classList.add('compact');
  const page = h('div.page.page-lab-session',
    h('header.page-head',
      h('button.btn', {onclick: () => ui.navigate('#admin/lab'), 'aria-label': t('common.back')}, icon('back')),
      h('h1', sess.device || txt(plan.title) || t('admin.lab')),
      h('span.chip', t('lab.line.' + (sess.line || 'xp'))),
      sess.baud ? h('span.chip', t('lab.baud', {baud: sess.baud})) : null,
      h('a.btn', {href: `/api/lab/sessions/${enc(sid)}/export.zip`, download: ''}, icon('download', 20), h('span', t('lab.export')))),
    rx,
    h('div.lab-grid',
      h('aside.lab-steps', h('div.lab-progress', bar, barText), stepsBox,
        h('button.btn.btn-large.lab-add', {onclick: addCustom}, icon('plus', 20), h('span', t('lab.customStep')))),
      card));
  view.append(page);

  async function reload() {
    try { sess = await api('/api/lab/sessions/' + enc(sid), undefined, {quiet: true}); } catch { /* keep */ }
  }
  function stepById(id) { return allSteps(groupsOf(plan, sess)).find(s => s.id === id); }
  function nextPending(afterId) {
    const steps = allSteps(groupsOf(plan, sess));
    const i = steps.findIndex(s => s.id === afterId);
    return [...steps.slice(i + 1), ...steps.slice(0, i + 1)].find(s => !['done', 'skipped'].includes(statusOf(sess, s.id)));
  }
  function renderList() {
    const pr = progressOf(plan, sess);
    bar.firstChild.style.width = pr.total ? (100 * pr.done / pr.total) + '%' : '0';
    barText.textContent = t('lab.progress', pr);
    stepsBox.replaceChildren(...groupsOf(plan, sess).map(g => h('div.lab-group',
      h('h3.lab-group-title', txt(g.title)),
      ...g.steps.map(s => {
        const st = statusOf(sess, s.id);
        return h('button.lab-step' + (s.id === current ? '.current' : '') + '.st-' + st, {onclick: () => select(s.id)},
          h('span.lab-step-mark', {'aria-label': t('lab.status.' + st)}, st === 'done' ? icon('check', 18) : st === 'skipped' ? icon('skip', 16) : ''),
          h('span.lab-step-title', txt(s.title)));
      }))));
    if (!groupsOf(plan, sess).length) stepsBox.append(h('p.muted.small', t('lab.noSteps')));
    stepsBox.querySelector('.current')?.scrollIntoView({block: 'nearest'});
  }
  function select(id) {
    if (recording) { toast(t('lab.stopFirst'), 'bad'); return; }
    current = id;
    const rec = stepRecords(sess)[id] || {};
    result = rec.frames ? {frames: rec.frames, count: rec.count ?? rec.frames.length} : null;
    choice = rec.observation?.choice ?? null;
    liveCount = 0;
    renderList(); renderCard();
  }
  function renderCard() {
    const s = current && stepById(current);
    if (!s) {
      card.replaceChildren(h('div.lab-empty', h('h2', t('lab.allDone')), h('p.muted', t('lab.allDoneHint')),
        h('a.btn.btn-large.btn-blue', {href: `/api/lab/sessions/${enc(sid)}/export.zip`, download: ''}, icon('download'), h('span', t('lab.export')))));
      return;
    }
    const rec = stepRecords(sess)[s.id] || {};
    const counter = h('output.lab-counter', String(liveCount));
    const recZone = recording
      ? h('div.lab-rec.on', h('span.rec-dot'), h('div', counter, h('span.small', t('lab.framesLive'))),
        h('button.btn.btn-large.btn-primary', {onclick: stop}, icon('stop'), h('span', t('lab.done'))))
      : h('div.lab-rec', h('button.btn.btn-large.btn-primary', {onclick: start}, icon('rec'), h('span', t(result ? 'lab.recordAgain' : 'lab.record'))));
    const resBox = result ? (result.count
      ? h('div.lab-result', h('strong', t('lab.captured', {n: result.count})),
        h('div.frame-list', (result.frames || []).slice(0, 40).map(f => h('div.frame-row', h('code', f.hex || ''), h('span.small', [f.kind, f.fields ? JSON.stringify(f.fields) : ''].filter(Boolean).join(' '))))))
      : h('div.lab-result.none', h('strong', t('lab.nothing')), h('span.small', t('lab.nothingHint'))))
      : null;
    const choices = s.choices || [];
    const choiceBtns = choices.map(c => {
      const v = choiceValue(c);
      const b = h('button.btn.seg' + (v === choice ? '.selected' : ''), {onclick: () => { choice = v; choiceBtns.forEach(x => x.classList.toggle('selected', x === b)); }}, choiceLabel(c));
      return b;
    });
    const text = h('textarea.text-input', {rows: 2, 'aria-label': t('lab.freeText')});
    text.value = rec.observation?.text || '';
    text.setAttribute('placeholder', t('lab.freeTextPh'));
    const photo = h('input', {type: 'file', accept: 'image/*', capture: 'environment', hidden: true});
    photo.addEventListener('change', async () => {
      const f = photo.files && photo.files[0];
      if (!f) return;
      const form = new FormData();
      form.append('file', f, f.name);
      try {
        await api(`/api/lab/sessions/${enc(sid)}/steps/${enc(s.id)}/photo`, undefined, {form});
        toast(t('lab.photoSaved'));
        await reload(); renderCard();
      } catch { /* toast shown */ }
      photo.value = '';
    });
    const photos = (rec.photos || []).length;
    card.replaceChildren(...[
      h('div.lab-card-head', h('span.field-label', txt(s.group?.title)), h('span.chip.st-' + statusOf(sess, s.id), t('lab.status.' + statusOf(sess, s.id)))),
      s.custom ? customFields(s, rec) : h('h2.lab-title', txt(s.title)),
      !s.custom && s.instruction ? h('p.lab-instruction', txt(s.instruction)) : null,
      recZone,
      resBox,
      h('div.lab-observe',
        h('h3', s.observe ? txt(s.observe) : t('lab.question')),
        choiceBtns.length ? h('div.seg-row.seg-wrap', ...choiceBtns) : null,
        text,
        h('div.lab-photo', photo,
          h('button.btn', {onclick: () => photo.click()}, icon('camera', 20), h('span', t('lab.photo'))),
          photos ? h('span.small.muted', t('lab.photos', {n: photos})) : null)),
      h('div.lab-actions',
        h('button.btn.btn-large', {onclick: skip, disabled: recording}, icon('skip', 20), h('span', t('lab.skip'))),
        h('button.btn.btn-large', {onclick: start, disabled: recording}, icon('repeat', 20), h('span', t('lab.repeat'))),
        h('button.btn.btn-large.btn-blue', {disabled: recording, onclick: () => observe(text.value)}, icon('check', 20), h('span', t('lab.saveNext')))),
    ].filter(Boolean));
  }
  /** Name and description of one of the user's own steps; saved on change. */
  function customFields(s, rec) {
    const save = async () => {
      if (!name.value.trim()) { name.value = txt(s.title); return; }
      try {
        await api(`/api/lab/sessions/${enc(sid)}/steps/${enc(s.id)}/rename`, {title: name.value.trim(), instruction: desc.value});
        await reload(); renderList();
      } catch { /* toast shown */ }
    };
    const name = h('input.text-input.lab-name', {type: 'text', maxlength: 80, autocomplete: 'off', 'aria-label': t('lab.step.name'), placeholder: t('lab.step.namePh'), 'data-autosave': true, onchange: save});
    const desc = h('input.text-input', {type: 'text', autocomplete: 'off', 'aria-label': t('lab.step.desc'), placeholder: t('lab.step.descPh'), 'data-autosave': true, onchange: save});
    name.value = txt(s.title);
    desc.value = rec.instruction || '';
    return h('div.lab-custom', h('label.field-label', t('lab.step.name')), name, h('label.field-label', t('lab.step.desc')), desc);
  }
  async function start() {
    if (recording) return;
    try {
      await api(`/api/lab/sessions/${enc(sid)}/steps/${enc(current)}/start`, {});
      recording = true; liveCount = 0; result = null;
      await reload();
      renderList(); renderCard();
    } catch { /* toast shown */ }
  }
  async function stop() {
    try {
      result = await api(`/api/lab/sessions/${enc(sid)}/steps/${enc(current)}/stop`, {});
      if (result && result.count === undefined) result.count = (result.frames || []).length;
    } catch { result = null; }
    recording = false;
    await reload();
    renderList(); renderCard();
  }
  async function observe(text) {
    try {
      await api(`/api/lab/sessions/${enc(sid)}/steps/${enc(current)}/observe`, {choice, text});
      await reload();
      const next = nextPending(current);
      if (next) select(next.id); else { current = null; renderList(); renderCard(); }
    } catch { /* toast shown */ }
  }
  async function skip() {
    try {
      await api(`/api/lab/sessions/${enc(sid)}/steps/${enc(current)}/skip`, {});
      await reload();
      const next = nextPending(current);
      if (next) select(next.id); else { current = null; renderList(); renderCard(); }
    } catch { /* toast shown */ }
  }
  async function addCustom() {
    const n = groupsOf(plan, sess).filter(g => g.id === '_custom').reduce((c, g) => c + g.steps.length, 0) + 1;
    try {
      const step = await api(`/api/lab/sessions/${enc(sid)}/custom-step`, {title: t('lab.customStepName', {n})});
      await reload();
      select(step.id);
    } catch { /* toast shown */ }
  }

  const off = onMessage('lab', m => {
    if ((m.sid ?? m.session) !== sid || (m.step !== undefined && m.step !== current) || !recording) return;
    liveCount = m.count ?? m.frames ?? liveCount + 1;
    const c = card.querySelector('.lab-counter');
    if (c) c.textContent = String(liveCount);
  });
  const first = nextPending(null) || allSteps(groupsOf(plan, sess))[0];
  if (first) select(first.id); else { renderList(); renderCard(); }
  return {destroy: () => { off(); rx.destroy(); }};
}

export const labPage = adminOnly({
  mount(view, param) {
    const id = param ? decodeURIComponent(param) : '';
    if (id.startsWith('ref~')) return referenceView(view, id.slice(4));
    if (id) return sessionView(view, id);
    return chooserView(view);
  },
});
