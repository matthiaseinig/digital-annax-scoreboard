// Admin > Testmodus (issue #223): on-site troubleshooting without a measuring adapter. While it is on the device sends nothing by
// itself; every signal goes out only on a tap here (POST /api/test/...). Entering and leaving ask first. The banner and the HUPE/START
// lock are testmode.js.
import {ApiError, api, confirmDialog, h, hasKey, stepper, switchRow, t, toast, ui} from './core.js';
import {icon} from './icons.js';
import {boardCard} from './admin-testboard.js';

const POLL_MS = 3000;
const LINES = ['XP', 'XD'];   // GET /api/test answers ``lines``: the configured ones
const FALLBACK_BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200];
const FALLBACK_PARITIES = ['N', 'E', 'O'];
const TIME_RE = /^\d{1,2}:[0-5]\d$/;
const HEX_RE = /^(?:[0-9a-fA-F]{2}[\s,:-]*){1,64}$/;

const errText = e => {
  const d = e && typeof e.detail === 'object' && e.detail ? e.detail : null;
  if (e && (e.status === 401 || e.status === 403)) return t('err.unauthorized');
  if (d?.code && hasKey('tm.err.' + d.code)) return t('tm.err.' + d.code);
  return d?.message || t('err.network');
};
const clockOf = iso => { const d = new Date(iso); return isNaN(d) ? '' : d.toLocaleTimeString('de-DE', {hour: '2-digit', minute: '2-digit', second: '2-digit'}); };
const subHead = title => h('header.page-head',
  h('button.btn', {type: 'button', onclick: () => ui.navigate('#admin'), 'aria-label': t('common.back')}, icon('back')), h('h1', title));
const kindLabel = k => (hasKey('tm.kind.' + k) ? t('tm.kind.' + k) : k);

/** One log row: time, kind, line and format, the hex, what the board should show, and ok or the error. */
export function logRow(e) {
  return h('li.tm-entry' + (e.ok ? '' : '.tm-bad'),
    h('span.tm-entry-head', h('time', clockOf(e.t)), h('strong', kindLabel(e.kind)), h('span', `${e.line} ${e.baud} ${e.parity}`),
      h('span.tm-entry-state', e.ok ? t('tm.ok') : t('tm.fail'))),
    h('code.tm-entry-hex', e.hex || '-'),
    e.decoded ? h('span.tm-entry-decoded', e.decoded) : null,
    !e.ok && e.error ? h('span.tm-entry-error', e.error) : null);
}

export const testmodePage = {
  mount(view) {
    let st = null, repeat = false, timer = null, destroyed = false, busy = false;
    const root = h('div.page.page-scroll.page-admin.page-testmode');
    view.append(root);

    const call = async (path, body) => {
      if (busy) { toast(t('tm.busy')); return null; }
      busy = true;
      try { return await api(path, body, {quiet: true}); }
      catch (e) { toast(errText(e), 'bad'); if (e instanceof ApiError && e.status === 409) refresh(); return null; }
      finally { busy = false; }
    };
    const apply = s => { if (s && typeof s === 'object') { st = s; paint(); } };

    async function enter() {
      if (!(await confirmDialog(t('tm.enterConfirm'), {ok: t('tm.enter')}))) return;
      apply(await call('/api/test/enter', {}));
    }
    async function leave() {
      if (!(await confirmDialog(t('tm.leaveConfirm'), {ok: t('tm.leave'), danger: true}))) return;
      // like "Alles stoppen": never dropped by the in-flight guard of call(), the way out must always go
      try { apply(await api('/api/test/leave', {confirm: true}, {quiet: true})); }
      catch (e) { toast(errText(e), 'bad'); if (e instanceof ApiError && e.status === 409) refresh(); }
    }
    const settings = async patch => apply(await call('/api/test/settings', patch));
    const send = async body => {
      const r = await call('/api/test/send', body);
      if (r) apply(r.state);
    };
    // "Alles stoppen" never waits for the in-flight guard of call(): it posts at once, even while a send is pending
    // (so does leaving, below)
    const stopAll = async () => {
      try { apply(await api('/api/test/stop', {}, {quiet: true})); }
      catch (e) { toast(errText(e), 'bad'); if (e instanceof ApiError && e.status === 409) refresh(); }
    };
    async function horn() {
      if (!(await confirmDialog(t('tm.hornConfirm'), {ok: t('tm.hornSend'), danger: true}))) return;
      await send({kind: 'horn', confirm: true});
    }

    const btn = (label, onclick, cls = '') => h('button.btn.btn-large' + cls, {type: 'button', onclick}, label);
    const seg = (label, selected, onclick) => h('button.btn.seg' + (selected ? '.selected' : ''), {type: 'button', 'aria-pressed': String(selected), onclick}, label);

    function intro() {
      return [subHead(t('tm.title')),
        h('section.card', h('h2', t('tm.title')), h('p', t('tm.intro')), h('p.muted', t('tm.polarity')),
          h('div.button-col.mt-s', btn(t('tm.enter'), enter, '.btn-blue')))];
    }

    function lineCard() {
      const bauds = st.bauds || FALLBACK_BAUDS, parities = st.parities || FALLBACK_PARITIES;
      return h('section.card', h('h2', t('tm.line')),
        h('div.seg-row.tm-lines', ...(st.lines || LINES).map(l => seg(l, st.line === l, () => settings({line: l})))),
        h('h3.mt-s', t('tm.baud')),
        h('div.seg-row.seg-wrap.tm-bauds', ...bauds.map(b => seg(String(b), st.baud === b, () => settings({baud: b})))),
        h('h3.mt-s', t('tm.parity')),
        h('div.seg-row.tm-parities', ...parities.map(p => seg(t('tm.parity.' + p), st.parity === p, () => settings({parity: p})))),
        h('p.muted.small', t('tm.settingsHint')));
    }

    let sendEl = null, boardEl = null;      // built once: the poll repaints the page, not the cells being edited
    function sendCard() {
      if (sendEl) return sendEl;
      const time = h('input.text-input.tm-time', {type: 'text', inputmode: 'numeric', maxlength: 5, placeholder: 'MM:SS', value: '12:34', 'aria-label': t('tm.time')});
      const sendTime = () => {
        const v = time.value.trim();
        if (!TIME_RE.test(v)) { toast(t('tm.err.bad_time'), 'bad'); return; }
        send({kind: 'digits', time: v.padStart(5, '0')});
      };
      let home = 3, away = 2;
      const hs = stepper({value: home, min: 0, max: 99, label: t('tm.home'), onChange: v => { home = v; }});
      const as = stepper({value: away, min: 0, max: 99, label: t('tm.away'), onChange: v => { away = v; }});
      const hex = h('input.text-input.tm-hex', {type: 'text', autocomplete: 'off', spellcheck: 'false', placeholder: 'AA 55 00', 'aria-label': t('tm.hex')});
      const sendHex = () => {
        const v = hex.value.trim();
        if (!HEX_RE.test(v)) { toast(t('tm.err.bad_hex'), 'bad'); return; }
        send({kind: 'hex', hex: v});
      };
      const rep = switchRow(t('tm.repeat'), repeat, v => { repeat = v; }, t('tm.repeatHint'));
      sendEl = h('section.card', h('h2', t('tm.send')), h('p.muted.small', t('tm.sendHint')),
        h('div.tm-grid',
          h('div.tm-group', btn(t('tm.pattern'), () => send(repeat ? {kind: 'pattern', repeat: true} : {kind: 'pattern'}), '.tm-send-pattern'), rep.el),
          h('div.tm-group', h('div.inline-row', time, btn(t('tm.digits'), sendTime, '.tm-send-digits'))),
          h('div.tm-group', btn(t('tm.segments'), () => send({kind: 'segments'}), '.tm-send-segments'), btn(t('tm.blank'), () => send({kind: 'blank'}), '.tm-send-blank')),
          h('div.tm-group', h('div.tm-score', hs.el, as.el), btn(t('tm.score'), () => send({kind: 'score', home, away}), '.tm-send-score')),
          h('div.tm-group', btn(t('tm.penalty'), () => send({kind: 'penalty'}), '.tm-send-penalty')),
          h('div.tm-group', h('div.inline-row', hex, btn(t('tm.hexSend'), sendHex, '.tm-send-hex'))),
          h('div.tm-group', btn(t('tm.horn'), horn, '.tm-send-horn'))));
      return sendEl;
    }

    function logCard() {
      const log = st.log || [];
      return h('section.card', h('h2', t('tm.log')),
        log.length ? h('ol.tm-log', ...log.map(logRow)) : h('p.muted', t('tm.logEmpty')));
    }

    function active() {
      return [subHead(t('tm.title')),
        h('div.tm-stop-row',
          h('button.btn.btn-large.btn-danger.tm-stop', {type: 'button', onclick: stopAll}, t('tm.stopAll')),
          h('span.muted', {role: 'status'}, st.repeating ? t('tm.repeating') : t('tm.idle'))),
        lineCard(), sendCard(), boardEl || (boardEl = boardCard(send)), logCard(),
        h('section.card', h('p.muted', t('tm.polarity')), h('div.button-col.mt-s', btn(t('tm.leave'), leave, '.tm-leave')))];
    }

    function paint() {
      root.replaceChildren(...(st?.active ? active() : intro()));
    }

    async function refresh(poll = false) {
      if (poll && root.querySelector('input:focus')) return;      // a poll never rebuilds the page under a typing finger
      try { st = await api('/api/test', undefined, {quiet: true}); }
      catch (e) { toast(errText(e), 'bad'); }
      paint();
    }
    const stopPoll = () => { if (timer) { clearInterval(timer); timer = null; } };
    const startPoll = () => { if (!timer && !destroyed && document.visibilityState === 'visible') { timer = setInterval(() => refresh(true), POLL_MS); } };
    const onVis = () => (document.visibilityState === 'visible' ? (refresh(true), startPoll()) : stopPoll());

    refresh();
    document.addEventListener('visibilitychange', onVis);
    startPoll();
    return {destroy() { destroyed = true; stopPoll(); document.removeEventListener('visibilitychange', onVis); }};
  },
};
