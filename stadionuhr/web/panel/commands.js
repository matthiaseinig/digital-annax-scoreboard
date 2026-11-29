// Eigene Befehle: learned telegrams as buttons, mapped to functions (DESIGN-PANEL section 5, contract section 8).
import {api, confirmDialog, h, openDialog, t, toast, txt} from './core.js';
import {icon} from './icons.js';
import {adminOnly, subHead} from './admin.js';

// functions a command can replace on the game page (the server stores the id)
export const FUNCTIONS = ['horn', 'clock_start', 'clock_stop', 'clock_toggle', 'period_next', 'period_end',
  'score_home_plus', 'score_home_minus', 'score_guest_plus', 'score_guest_minus', 'timeout_home', 'timeout_guest', 'reset'];
const fnLabel = f => (f ? t('fn.' + f) : t('fn.none'));
const enc = encodeURIComponent;

function pickFunction(cmd, done) {
  openDialog({
    title: t('cmd.assignTitle', {name: cmd.name}),
    className: 'dialog-wide',
    body: (el, close) => el.append(h('div.choice-grid', [null, ...FUNCTIONS].map(f => h('button.btn.btn-large' + ((cmd.function ?? null) === f ? '.selected' : ''), {
      onclick: async () => {
        try { await api('/api/commands', {...cmd, function: f}); close(); done(); } catch { /* toast shown */ }
      },
    }, fnLabel(f))))),
  });
}

function fromStepDialog(done) {
  openDialog({
    title: t('cmd.fromStep'),
    className: 'dialog-wide',
    body: async (el, close) => {
      el.append(h('p.muted', t('common.loading')));
      let sessions = [], plans = [];
      try {
        sessions = await api('/api/lab/sessions');
        sessions = Array.isArray(sessions) ? sessions : Object.values(sessions || {});
        plans = await api('/api/lab/plans');
      } catch { el.replaceChildren(h('p.muted', t('lab.loadFailed'))); return; }
      const titles = {};
      plans.forEach(p => (p.groups || []).forEach(g => (g.steps || []).forEach(s => { titles[s.id] = txt(s.title); })));
      const rows = [];
      for (const sess of sessions.slice().reverse()) {
        const recs = Array.isArray(sess.steps) ? Object.fromEntries(sess.steps.map(x => [x.id ?? x.step, x])) : (sess.steps || {});
        (sess.custom_steps || []).forEach(c => { titles[c.id] = txt(c.title); });
        for (const [id, r] of Object.entries(recs)) {
          if (!(r.count > 0)) continue;
          const name = titles[id] || id;
          rows.push(h('button.btn.btn-large.step-pick', {
            onclick: async () => {
              try { await api('/api/commands/from-step', {sid: sess.id, step: id, name}); toast(t('cmd.created', {name})); close(); done(); } catch { /* toast */ }
            },
          }, h('span', name), h('small.muted', t('cmd.frames', {n: r.count}) + ' · ' + (sess.line || '').toUpperCase())));
        }
      }
      el.replaceChildren(rows.length ? h('div.choice-list', ...rows) : h('p.muted', t('cmd.noSteps')));
    },
  });
}

export const commandsPage = adminOnly({
  mount(view) {
    const keys = h('div.key-grid');
    const list = h('div.cmd-list');
    view.append(h('div.page.page-scroll.page-commands',
      subHead(t('admin.commands')),
      h('p.muted', t('cmd.intro')),
      h('h2', t('cmd.keys')), keys,
      h('h2.mt', t('cmd.manage')), list,
      h('div.card-actions', h('button.btn.btn-large.btn-blue', {onclick: () => fromStepDialog(load)}, icon('plus'), h('span', t('cmd.fromStep'))))));
    const send = async c => {
      try { await api(`/api/commands/${enc(c.id)}/send`, {}); toast(t('cmd.sent', {name: c.name})); } catch { /* 409 when TX is off: toast shown */ }
    };
    async function load() {
      let cmds = [];
      try { cmds = await api('/api/commands', undefined, {quiet: true}); } catch { list.replaceChildren(h('p.muted', t('cmd.loadFailed'))); return; }
      keys.replaceChildren(...(cmds.length ? cmds.map(c => h('button.btn.btn-large.key-btn', {onclick: () => send(c)},
        h('strong', c.name), h('small', c.function ? fnLabel(c.function) : (c.line || '').toUpperCase()))) : [h('p.muted', t('cmd.none'))]));
      list.replaceChildren(...cmds.map(c => h('div.cmd-row',
        h('div.cmd-info', h('strong', c.name),
          h('small.muted', [(c.line || '').toUpperCase(), t('cmd.frames', {n: (c.frames || []).length}), c.spacing_ms != null ? t('cmd.spacing', {ms: c.spacing_ms}) : null].filter(Boolean).join(' · '))),
        h('button.btn', {onclick: () => pickFunction(c, load)}, h('span.small.muted', t('cmd.function')), h('span', fnLabel(c.function))),
        h('button.btn', {onclick: () => send(c)}, icon('send', 20), h('span', t('cmd.send'))),
        h('button.btn', {'aria-label': t('common.delete'), onclick: async () => {
          if (await confirmDialog(t('cmd.deleteConfirm', {name: c.name}), {danger: true, ok: t('common.delete')})) {
            await api('/api/commands/' + enc(c.id), undefined, {method: 'DELETE'}).catch(() => {});
            load();
          }
        }}, icon('trash', 20)))));
    }
    load();
    return {};
  },
});
