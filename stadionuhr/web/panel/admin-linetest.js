// Admin > System > Leitungstest (issue #185): fixed reference telegrams on the XP and/or XD line, so the wiring can be
// checked without SSH. The server pauses the normal sending while it runs (stadionuhr/linetest.py) and resumes after Stop,
// leaving the page (this card stops it; the server also ends it when the status poll stops), 5 minutes or a restart.
import {api, h, hasKey, t} from './core.js';

export const LINETEST_CARD_ID = 'linetest-card';
const CHOICES = ['xp', 'xd', 'both'];
const POLL_MS = 3000;

const errText = e => {
  const d = e && typeof e.detail === 'object' ? e.detail : null;
  if (e && (e.status === 401 || e.status === 403)) return t('linetest.err.session');
  return d?.code && hasKey('linetest.err.' + d.code) ? t('linetest.err.' + d.code) : t('err.network');
};

export function lineTestCard() {
  let st = null, choice = 'both', msg = '', timer = null, destroyed = false, mine = false;   // mine: this card started the test
  const status = h('p.muted', {role: 'status', 'aria-live': 'polite'});
  const expect = h('div.linetest-expect');
  const fix = h('div.linetest-fix');
  const segs = CHOICES.map(c => h('button.btn.seg', {type: 'button', onclick: () => { choice = c; paint(); }}, t('linetest.choice.' + c)));
  const start = h('button.btn.btn-large', {type: 'button', onclick: async () => {
    start.disabled = true;
    try { st = await api('/api/system/line-test/start', {line: choice}, {quiet: true}); msg = ''; mine = true; }
    catch (e) { msg = errText(e); }
    paint();
  }}, t('linetest.start'));
  const stop = h('button.btn.btn-large.btn-danger', {type: 'button', onclick: () => end()}, t('linetest.stop'));

  const running = () => !!(st && st.running);
  const lines = () => (st && st.lines) || ['xp', 'xd'];
  const shown = () => (running() ? st.line : choice);

  function paint() {
    const which = shown();
    segs.forEach((b, i) => {
      const c = CHOICES[i];
      b.classList.toggle('selected', c === which);
      b.disabled = running() || (c !== 'xp' && !lines().includes('xd'));
    });
    const blocked = !running() && st && st.blocked;
    start.disabled = running() || !!blocked || (which !== 'xp' && !lines().includes('xd'));
    start.hidden = running();
    stop.hidden = !running();
    if (running()) status.textContent = t('linetest.running', {line: t('linetest.choice.' + st.line), s: Math.ceil(st.remaining_s)});
    else if (msg) status.textContent = msg;
    else if (blocked) status.textContent = t('linetest.err.' + blocked);
    else if (st && st.last_stop && st.last_stop !== 'stopped') {
      status.textContent = hasKey('linetest.ended.' + st.last_stop) ? t('linetest.ended.' + st.last_stop) : t('linetest.ended.error');
      if (st.error) status.textContent += ` (${st.error})`;
    }
    else status.textContent = t('linetest.idle');
    const parts = [];
    if (which === 'xp' || which === 'both') parts.push(h('p', h('strong', 'XP: '), t('linetest.expect.xp')));
    if (which === 'xd' || which === 'both') parts.push(h('p', h('strong', 'XD: '), t('linetest.expect.xd')));
    expect.replaceChildren(h('h3', t('linetest.expectTitle')), ...parts);
    fix.replaceChildren(h('h3', t('linetest.garbageTitle')),
      h('ol', ...[1, 2, 3].map(n => h('li', t('linetest.garbage.' + n)))), h('p.muted.small', t('linetest.noHorn')));
  }

  async function refresh() {
    try { st = await api('/api/system/line-test', undefined, {quiet: true}); }
    catch (e) { st = null; msg = errText(e); }
    paint();
  }
  // polls while the page is visible, so a second admin sees a running test and its Stop button; the poll also tells the
  // server the page is still open (it ends the test when nobody asks for a while)
  const stopPoll = () => { if (timer) { clearInterval(timer); timer = null; } };
  const startPoll = () => { if (!timer && !destroyed && document.visibilityState === 'visible') { refresh(); timer = setInterval(refresh, POLL_MS); } };
  const onVis = () => (document.visibilityState === 'visible' ? startPoll() : stopPoll());
  async function end() {
    stop.disabled = true;
    try { st = await api('/api/system/line-test/stop', {}, {quiet: true}); msg = ''; mine = false; }
    catch (e) { msg = errText(e); }
    stop.disabled = false;
    paint();
  }

  const el = h('section.card.linetest', {id: LINETEST_CARD_ID}, h('h2', t('linetest.title')), h('p.muted', t('linetest.hint')),
    h('div.seg-row.seg-wrap', ...segs), h('div.button-col.mt-s', start, stop), status, expect, fix);
  paint();
  document.addEventListener('visibilitychange', onVis);
  startPoll();
  return {
    el,
    destroy() {   // leaving the page ends the test this card started; the server ends it too when the poll stops
      destroyed = true;
      stopPoll();
      document.removeEventListener('visibilitychange', onVis);
      if (mine && running()) fetch('/api/system/line-test/stop', {method: 'POST', credentials: 'same-origin', keepalive: true,
        headers: {'Content-Type': 'application/json'}, body: '{}'}).catch(() => {});
    },
  };
}
