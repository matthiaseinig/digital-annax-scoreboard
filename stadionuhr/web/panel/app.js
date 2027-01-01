// Entry of the touch panel (/panel): session and role, routing by hash, tab bar, live state.
// Dev only: /panel?mock=1 loads mock.js, which fakes the endpoints other lanes add (session, admin, lab, ...).
import {$, $$, api, applyI18n, closeTopDialog, confirmDialog, connect, h, hornHoldSound, isAdmin, isOperator, loadLang, onMessage, onState, openDialog, playHorn,
  refreshSession, session, setState, state, t, ui} from './core.js';
import {createBoard} from './board.js';
import game from './game.js';
import penalties from './penalties.js';
import mode from './mode.js';
import more, {applyTheme} from './more.js';
import {initScreensaver} from './screensaver.js';
import {watchShutdown} from './shutdown.js';
import start, {customPage, isPristine} from './start.js';
import {adminHome, apiPage, networkPage, remotePage, systemPage, testmodePage} from './admin.js';
import {overridePage} from './override.js';
import {soundsAdminPage} from './admin-sound.js';
import sound from './sound.js';
import soundEvents from './sound-events.js';
import {labPage} from './lab.js';
import light from './light.js';
import {lightAdminPage} from './admin-light.js';
import disco, {figure, free, modeHash, training} from './disco.js';
import {commandsPage} from './commands.js';
import eismeister from './eismeister.js';
import eisplan from './eisplan.js';
import {experimentalPage} from './experimental.js';
import {godPage} from './god.js';
import {icon} from './icons.js';
import {watchPairing} from './bluetooth.js';
import {initOsk} from './osk.js';
import {rememberPlaylist} from './player.js';
import {gameOn} from './player-math.js';
import {pregameOpen} from './pregame-open.js';
import {mountRelayStatus} from './horelay.js';
import {createTopbar} from './topbar.js';
import {mountTestBanner} from './testmode.js';
import {mountTournament} from './tournament.js';
import {watchBuild} from './build-watch.js';
import {relockAfterReload, relockCodeSession} from './trainer-pair.js';

// nothing above fetches at import time, so the mock can still patch fetch and WebSocket before boot()
if (new URLSearchParams(location.search).has('mock')) await import('./mock.js');

// Fullscreen needs a user gesture, so it is always started from a tap: the visible button, or a tap on the board.
const fsApi = () => document.documentElement.requestFullscreen ? {on: () => document.documentElement.requestFullscreen({navigationUI: 'hide'}), off: () => document.exitFullscreen(), el: () => document.fullscreenElement}
  : document.documentElement.webkitRequestFullscreen ? {on: () => document.documentElement.webkitRequestFullscreen(), off: () => document.webkitExitFullscreen(), el: () => document.webkitFullscreenElement} : null;

/** The fullscreen buttons of the board view (also a "second screen" button where the browser can place windows). Returns
 * {el, stop}: stop() takes the document listeners off again when the page goes (#317: they kept every board page alive). */
function fullscreenControls() {
  const fs = fsApi();
  const wrap = h('div.board-tools');
  if (!fs) return {el: wrap, stop: () => {}};
  const label = h('span');
  const ic = h('span.icon');
  const btn = h('button.btn.board-fs', {onclick: () => { if (fs.el()) fs.off(); else Promise.resolve(fs.on()).catch(() => {}); }}, ic, label);
  const sync = () => {
    const on = !!fs.el();
    ic.replaceChildren(icon(on ? 'exitfs' : 'fullscreen', 22));
    label.textContent = t(on ? 'board.fullscreenExit' : 'board.fullscreen');
  };
  sync();
  document.addEventListener('fullscreenchange', sync);
  document.addEventListener('webkitfullscreenchange', sync);
  const stop = () => {
    document.removeEventListener('fullscreenchange', sync);
    document.removeEventListener('webkitfullscreenchange', sync);
  };
  wrap.append(btn);
  // Window Management API (Chrome): put the board fullscreen on the other monitor
  if (window.screen?.isExtended && window.getScreenDetails) {
    wrap.append(h('button.btn.board-fs', {onclick: async () => {
      try {
        const d = await window.getScreenDetails();
        const other = d.screens.find(x => x !== d.currentScreen) || d.currentScreen;
        await document.documentElement.requestFullscreen({navigationUI: 'hide', screen: other});
      } catch { /* permission denied: the normal button still works */ }
    }}, icon('board', 22), h('span', t('board.secondScreen'))));
  }
  return {el: wrap, stop};
}

const boardPage = {
  mount(view, _param, {viewer = false} = {}) {
    const b = createBoard();
    const {el: tools, stop} = fullscreenControls();
    if (viewer) tools.classList.add('viewer-tools');
    else tools.prepend(h('button.btn.board-fs.board-back', {'aria-label': t('common.back'), onclick: () => ui.navigate('#more')}, icon('back'), h('span', t('common.back'))));
    const page = h('div.page-board' + (viewer ? '.viewer' : ''), b.el, tools,
      viewer ? h('div.board-hint', icon('qr', 22), h('span', t('viewer.hint'))) : null);
    // a tap on the board itself also asks for fullscreen (second screen); ignored where not allowed
    b.el.addEventListener('click', () => { const fs = fsApi(); if (fs && !fs.el()) Promise.resolve(fs.on()).catch(() => {}); });
    view.append(page);
    if (state) b.update(state);
    return {update: b.update, destroy: stop};
  },
};

const ROUTES = {
  start: {page: start, tab: 'start'},   // the Home button
  custom: {page: customPage, tab: null},
  game: {page: game, tab: 'game'},
  penalties: {page: penalties, tab: null},   // no tab: reached from the Spiel page
  sound: {page: sound, tab: 'sound'},
  'sound/events': {page: soundEvents, tab: 'sound'},   // Playlisten für Ereignisse, from the Musik tab (issue #350), operator without PIN
  light: {page: light, tab: 'light'},
  eisplan: {page: eisplan, tab: 'eisplan'},   // the Eisplan tab after Licht (#193)
  disco: {page: disco, tab: null},
  free: {page: free, tab: null},
  figure: {page: figure, tab: null},
  training: {page: training, tab: null},
  mode: {page: mode, tab: 'mode'},
  more: {page: more, tab: 'more'},
  board: {page: boardPage, tab: null},   // the top bar stays here too: every screen but the screensaver has it (issue #67, docs/DESIGN-PANEL.md)
  eismeister: {page: eismeister, tab: null},   // the ice master's page, with the top bar and its Home button (issue #66); an unpaired device sees it read-only
  admin: {page: adminHome, tab: 'more'},
  'admin/remote': {page: remotePage, tab: 'more'},
  'admin/override': {page: overridePage, tab: 'more'},
  'admin/api': {page: apiPage, tab: 'more'},
  'admin/lab': {page: labPage, tab: 'more', param: true},
  'admin/commands': {page: commandsPage, tab: 'more'},
  'admin/experimental': {page: experimentalPage, tab: 'more'},
  'admin/god': {page: godPage, tab: 'more'},   // hidden: 7 taps on the version (Admin, System)
  'admin/light': {page: lightAdminPage, tab: 'more'},
  'admin/sounds': {page: soundsAdminPage, tab: 'more'},
  'admin/test': {page: testmodePage, tab: 'more'},   // Testmodus (#223)
  'admin/system': {page: systemPage, tab: 'more', param: true},   // #admin/system/update lands on the update card (#183)
  'admin/network': {page: networkPage, tab: 'more', param: true},   // #admin/network/update: the old place of the update card, goes on to System
};

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, '');
  if (raw.split('/')[0] === 'cup') return {name: 'start', param: null};    // the pages of 2.0 (a bookmark, a reloaded tab): the start page
  if (ROUTES[raw]) return {name: raw, param: null};
  for (const name of Object.keys(ROUTES).filter(k => ROUTES[k].param)) {
    if (raw.startsWith(name + '/')) return {name, param: raw.slice(name.length + 1)};
  }
  return {name: 'game', param: null};
}

// Home button, far left: back to the start page. It never ends or resets the game (the start page shows the red bar of a running game, and the Spiel tab leads back); it is locked while the game clock runs.
const homeBtn = $('#tab-home');
function syncHome() {
  const running = !!(state && state.clock && state.clock.running);
  homeBtn.disabled = running;
  homeBtn.title = running ? t('tab.homeRunning') : t('tab.homeHint');
  syncGameTab();
}
// While a game is on (phase game after the pregame, or an intermission: player-math.js gameOn) the Spiel tab is highlighted on every page
// (the selected colours and a running dot, panel.css .tab.live), so the way back to the game is obvious. The dot and the tab icon stay when
// the labels collapse; the aria label and the tooltip say it too.
function syncGameTab() {
  const tab = $('#tabbar .tab[data-tab="game"]');
  if (!tab) return;
  // the pregame of a picked mode lights the tab too (the Start page's red bar, #208). Asked on every state, not only while no game is on:
  // the flag of this tab ends with its pregame, so it never outlives the game and a restart of the clock (#394)
  const picked = !!state && pregameOpen(state);
  const on = gameOn(state), prep = !on && picked;
  const live = isOperator() && (on || prep);
  const label = prep ? t('tab.gamePrep') : t('tab.gameRunning');
  tab.classList.toggle('live', live);
  tab.title = live ? label : '';
  tab.setAttribute('aria-label', live ? label : t('tab.game'));
}
let routeName = 'game';
const topbar = createTopbar({clockEl: $('#st-clock'), getRoute: () => routeName});

let current = null;   // {key, ctrl}
let mountSeq = 0;

// the boot placeholder of panel.html (issue #103) goes with the first rendered page, or when boot() has to show its error
// ``rendered`` false (boot error text, a throw): stop the timers and remove the placeholder, but keep the reload counter: the
// page that panel.html is reloading dies through this path too (the reload aborts /api/session) and must not reset the backoff.
// A dying page can also render (a reload that aborts /api/state is swallowed): while panel.html reloads (__bootReloading) the
// counter stays too
function endBoot(rendered = true) {
  window.__bootStop?.();   // the no-JS fallback timers of panel.html
  if (rendered && !window.__bootReloading) try { sessionStorage.removeItem('bootTries'); } catch { /* no storage */ }
  document.getElementById('boot')?.remove();
}

// a synchronous throw of the first mount must not leave the placeholder up (it would cover the tab bar): same error behaviour, placeholder gone
function render() {
  try { renderPage(); } catch (e) { endBoot(false); throw e; }
}

function renderPage() {
  const view = $('#view');
  const app = $('#app');
  if (current?.ctrl?.destroy) current.ctrl.destroy();
  current = null;
  while (document.querySelector('#dialog-root .scrim')) closeTopDialog();
  view.replaceChildren();
  app.dataset.role = session.role;
  topbar.sync(isOperator(), state, `${session.role}|${session.admin_until ? 'admin' : 'no-admin'}|${session.language}`);
  const seq = ++mountSeq;
  let ctrlP;
  if (!isOperator()) {
    // viewers see the board only, and the Eismeister page read-only (its hint tells how to pair); their bar has the clock and the
    // warning chip, no tabs and none of the operator controls (panel.css)
    ctrlP = parseHash().name === 'eismeister' ? eismeister.mount(view, null) : boardPage.mount(view, null, {viewer: true});
  } else {
    const {name, param} = parseHash();
    const r = ROUTES[name];
    app.dataset.route = name;
    routeName = name;
    tournament.route(name);
    topbar.closeVolume();
    $$('#tabbar .tab').forEach(b => {
      b.classList.toggle('active', b.dataset.tab === r.tab);
      if (b.dataset.tab === r.tab) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
    ctrlP = r.page.mount(view, param);
  }
  syncUpdateBanner();
  syncHome();
  Promise.resolve(ctrlP).then(ctrl => {
    if (seq !== mountSeq) { ctrl?.destroy?.(); return; }
    current = {ctrl: ctrl || {}};
    if (state && current.ctrl.update) current.ctrl.update(state);
  }).catch(e => console.error(e)).finally(endBoot);
}

ui.navigate = hash => {
  if (location.hash === hash) render();
  else location.hash = hash;
};
ui.onSessionChange = () => render();
ui.relocalize = () => { applyI18n(document); labelTabs(); render(); renderStatus(); };
window.addEventListener('hashchange', render);

// ---- "Update verfügbar" banner for operators and admins (the install itself is on the admin page) ----------------
// One cheap GET (a file read and a local git call on the Pi) at start and then every 10 minutes: the check against
// GitHub itself runs on the Pi's own 6 h timer, the panel only reads its answer.
let updateInfo = null;
const bannerEl = h('div.update-banner', {role: 'status', hidden: true});
$('#view').before(bannerEl);
mountTestBanner();           // the Testmodus banner (#223) sits right under the top bar
const tournament = mountTournament();   // the tournament modes: the last-2-minutes reminder (in the flow above the page) and the penalty hint
const bannerKey = 'update-dismissed';
const dismissedFor = () => { try { return localStorage.getItem('su.' + bannerKey); } catch { return null; } };
// A paired phone (operator on a narrow screen: the Pi panel and laptops are wider) is offered the Eismeister page once.
// The server does not tell the panel whether this device is paired, so a narrow operator screen stands for it.
const offerKey = 'eis-offer-dismissed';
const offerDismissed = () => { try { return localStorage.getItem('su.' + offerKey) === '1'; } catch { return false; } };
const narrowScreen = () => window.matchMedia('(max-width: 599px)').matches;
// After an update the server restores the state and puts a notice into the state ("resume", stadionuhr/resume.py) for
// 10 minutes; it takes the banner's place (one banner row in the layout). × hides it for every screen.
const resumeNotice = () => (state?.resume?.id ? state.resume : null);
function syncUpdateBanner() {
  const notice = resumeNotice();
  if (notice && isOperator()) {
    $('#app').dataset.banner = 'true';
    bannerEl.hidden = false;
    const kind = ['installed', 'rolled_back'].includes(notice.kind) ? notice.kind : 'restored';
    bannerEl.replaceChildren(icon(kind === 'rolled_back' ? 'signal' : 'check', 24), h('span', t('resume.' + kind, {version: notice.version || ''})),
      h('button.btn.btn-quiet', {'aria-label': t('update.bannerDismiss'), title: t('update.bannerDismiss'),
        onclick: () => api('/api/system/resume/dismiss', {}, {quiet: true}).catch(() => {})}, '×'));
    return;
  }
  const latest = updateInfo?.available ? updateInfo.latest : null;
  const room = isOperator();
  // #371: on the Start page and the pregame the open update is not a banner to dismiss: it says what to do (never while the game clock runs, never on the live game page)
  const hintPage = routeName === 'start' || (routeName === 'game' && !!state?.pregame?.active);
  if (latest && room && hintPage && !state?.clock?.running && !location.hash.startsWith('#admin')) {
    const blocked = typeof state?.update_blocked === 'boolean' ? state.update_blocked : !!updateInfo.game_on_board;
    $('#app').dataset.banner = 'true';
    bannerEl.hidden = false;
    bannerEl.classList.add('update-hint');
    bannerEl.classList.toggle('blocked', blocked);
    bannerEl.replaceChildren(icon('download', 24), h('span', t(blocked ? 'update.hintBlocked' : 'update.hintReady', {version: latest.ref})),
      ...(blocked ? [] : [h('button.btn.btn-blue', {onclick: () => ui.navigate('#admin/system/update')}, t('update.hintInstall'))]));
    return;
  }
  bannerEl.classList.remove('update-hint', 'blocked');
  const show = !!latest && room && dismissedFor() !== latest.sha && !location.hash.startsWith('#admin/system');
  const offer = !show && room && narrowScreen() && !offerDismissed() && !location.hash.startsWith('#eismeister');   // never on the Eismeister page itself (#168)
  $('#app').dataset.banner = show || offer ? 'true' : 'false';
  bannerEl.hidden = !show && !offer;
  if (offer) {
    bannerEl.replaceChildren(icon('music', 24), h('span', t('eis.offer')),
      h('button.btn.btn-blue', {onclick: () => ui.navigate('#eismeister')}, t('eis.offerOpen')),
      h('button.btn.btn-quiet', {'aria-label': t('update.bannerDismiss'), title: t('update.bannerDismiss'),
        onclick: () => { try { localStorage.setItem('su.' + offerKey, '1'); } catch { /* private mode */ } syncUpdateBanner(); }}, '×'));
    return;
  }
  if (!show) return;
  bannerEl.replaceChildren(icon('download', 24), h('span', t('update.available', {version: latest.ref})),
    h('button.btn.btn-blue', {onclick: () => ui.navigate('#admin/system/update')}, t('update.bannerShow')),
    h('button.btn.btn-quiet', {'aria-label': t('update.bannerDismiss'), title: t('update.bannerDismiss'),
      onclick: () => { try { localStorage.setItem('su.' + bannerKey, latest.sha); } catch { /* private mode */ } syncUpdateBanner(); }}, '×'));
}
async function refreshUpdateInfo() {
  if (!isOperator()) return;
  try { updateInfo = await api('/api/system/update', undefined, {quiet: true}); } catch { return; }
  syncUpdateBanner();
}
window.addEventListener('hashchange', syncUpdateBanner);

// ---- clock and warning chip in the tab bar ------------------------------------------------------------
// The clock is always there (browser clock, HH:MM, once a minute). Connection, TX and "Tafel nicht ansteuern" show nothing
// while everything is fine; a problem is one warning chip that opens a dialog with the details and the action.
let online = false;
const clockEl = $('#st-clock');
function renderClock() {
  const d = new Date();
  clockEl.textContent = d.toLocaleTimeString(session.language === 'en' ? 'en-GB' : 'de-DE', {hour: '2-digit', minute: '2-digit'});
  clockEl.setAttribute('datetime', `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`);
  clockEl.setAttribute('aria-label', t('tab.clock'));
  setTimeout(renderClock, 60000 - (d.getSeconds() * 1000 + d.getMilliseconds()) + 50);
}
renderClock();

const problems = () => {
  const list = [];
  if (!online) list.push('link');
  if (state && !state.link.tx_enabled) list.push('tx');
  else if (state && !state.link.auto_send) list.push('nosend');   // defensive: TX on, but nothing would be sent
  if (state?.board_mute) list.push('mute');   // "Tafel nicht ansteuern", with or without a link or a test game (#518)
  return list;
};
let statusDialog = null;
function statusBody(el, close) {
  const row = (ok, text) => h('div.st-row' + (ok ? '.ok' : '.bad'), icon(ok ? 'check' : 'signal', 26), h('span', text));
  el.append(row(online, t(online ? 'status.linkOk' : 'status.linkBad')));
  if (!state) return;
  const {tx_enabled: tx, auto_send: sends} = state.link;
  if (tx && !sends) el.append(row(false, t('status.noSend')));
  else if (!tx || !state.board_mute) el.append(row(tx, t(tx ? 'status.txOk' : 'status.txBad')));   // muted: "Senden an die Tafel ist an" would be wrong
  if (!tx && isAdmin()) {
    el.append(h('button.btn.btn-large.btn-primary', {onclick: async () => {
      if (!(await confirmDialog(t('system.txOnConfirm'), {danger: true, ok: t('system.txOn')}))) return;
      try { await api('/api/config', {tx_enabled: true}); setState(await api('/api/state')); } catch { /* toast shown */ }
      close();
    }}, t('status.txEnable')));
  } else if (!tx) {
    el.append(h('p.muted', t('status.txAdminHint')), h('button.btn.btn-large', {onclick: () => { close(); ui.navigate('#admin/system'); }}, t('status.openSystem')));
  }
  if (!state.board_mute) return;
  el.append(row(false, t('status.muted')));
  if (!isOperator()) return;   // the route is the operator's
  el.append(h('button.btn.btn-large.btn-primary.st-unmute', {onclick: async () => {
    try { setState(await api('/api/ho/board-mute', {on: false})); close(); } catch { /* toast shown */ }
  }}, t('status.unmute')));
}
function renderStatus() {
  const warn = $('#st-warn');
  const p = problems();
  warn.hidden = !p.length;
  if (p.length) {
    const text = t({link: 'status.warnOffline', tx: 'status.warnTx', nosend: 'status.warnNoSend', mute: 'status.warnMute'}[p[0]]);
    const brief = t({link: 'status.warnOfflineShort', tx: 'status.warnTxShort', nosend: 'status.warnNoSendShort', mute: 'status.warnMuteShort'}[p[0]]);
    warn.replaceChildren(icon('signal', 18), h('span.warn-long', text), h('span.warn-brief', brief));   // the short form shows when the bar is tight (fitBar "warn-brief")
    warn.setAttribute('aria-label', text);   // the text is hidden on a narrow bar: the icon alone has no name
    warn.onclick = () => { statusDialog = openDialog({title: t('status.dialogTitle'), className: 'dialog-small', body: statusBody, onClose: () => { statusDialog = null; }}); };
  } else {
    warn.removeAttribute('aria-label');      // a hidden chip keeps no name or action of the last warning
    warn.onclick = null;
    warn.replaceChildren();
  }
  fitBar();
  if (statusDialog && !p.length) statusDialog.close();   // fine again: the dialog has nothing left to say
}
// The bar fits whatever its content and the window (the fonts grow with the height, the relay and warning chips come and go): measured,
// not guessed per width. Everything shows in full at first; when the bar overflows, the tab labels go (#app "tabs-short": icons only), and
// if it still overflows the warning text goes ("warn-short": the icon alone, its aria-label is the name), and as the last step play/pause and the
// shutdown button leave the bar ("bar-tight"; the shutdown button is then in the Start header). A relay chip cut short also
// gives up the warning text. Up to 900 px the tab labels are off anyway (panel.css). Overflow: the bar or the status area scrolls
// sideways, a tab gets under 55 px (--tap-min), or the clock leaves the window.
// The six tabs are equally wide in every state (#163): none gets less than the widest of them needs for its icon and label (--tab-min,
// the minimum of all six grid columns in panel.css), so no label is cut and the chips take from all tabs alike.
const tabNeeds = tab => {
  const c = getComputedStyle(tab), kids = [...tab.children].filter(e => e.getClientRects().length).map(e => e.getBoundingClientRect());
  return kids.length ? kids[kids.length - 1].right - kids[0].left + parseFloat(c.paddingLeft) + parseFloat(c.paddingRight) : 0;
};
let fitQueued = false, fitKey = null;
function fitBar() {
  if (fitQueued) return;
  fitQueued = true;
  requestAnimationFrame(() => {
    fitQueued = false;
    const app = $('#app');
    const bar = $('#tabbar');
    if (!bar.getClientRects().length) return;   // no bar yet (the session is loading)
    const status = bar.querySelector('.tab-status');
    const relay = status.querySelector('.horelay-status:not([hidden])');
    const warn = !$('#st-warn').hidden;
    // measure again only when an input of the fit changed (the window, the chips and their texts, the clock's digits, the language, the controls shown)
    const key = [innerWidth, innerHeight, bar.clientWidth, warn && $('#st-warn').textContent, relay && relay.textContent, $('#st-clock').textContent, session.language, status.querySelectorAll(':scope > :not([hidden])').length].join('|');
    if (key === fitKey) return;
    fitKey = key;
    app.classList.remove('tabs-short', 'warn-short', 'warn-brief', 'bar-tight', 'bar-minimal', 'relay-short');
    const equalTabs = () => bar.style.setProperty('--tab-min', Math.ceil(Math.max(55, ...[...bar.querySelectorAll('.tab')].map(tabNeeds))) + 'px');
    equalTabs();
    const overflows = () => {
      const c = $('#st-clock').getBoundingClientRect();
      return bar.scrollWidth > bar.clientWidth + 1 || status.scrollWidth > status.clientWidth + 1 || c.right > innerWidth + 0.5
        || [...bar.querySelectorAll('.tab')].some(b => b.offsetWidth && b.offsetWidth < 55);   // Home is a tab like the others (#105)
    };
    // the order of the fit (issue #193): the chips compress first (the warning to icon and a short word, the relay chip to its dot and "HO", the
    // warning to its icon alone), only then the tab labels go to icons, and only after that controls leave the bar
    const cut = warn && relay && relay.scrollWidth > relay.clientWidth + 1;
    if (cut) app.classList.add('warn-brief');
    if (overflows()) { app.classList.add('warn-brief', 'relay-short'); }
    if (warn && overflows()) app.classList.add('warn-short');
    if (overflows()) { app.classList.add('tabs-short'); equalTabs(); }
    if (overflows()) app.classList.add('bar-minimal');   // then controls (seven tabs, #193): first the hall light button (the Licht page has it) ...
    if (overflows()) app.classList.add('bar-tight');   // ... last play/pause and the shutdown button (panel.css)

    const line = relay && relay.querySelector('.horelay-text');
    if (line && line.clientWidth && line.clientWidth < 60 && line.scrollWidth > line.clientWidth) app.classList.add('relay-short');   // "H…" says nothing: the dot and "HO", as on a narrow bar
  });
}
if (window.ResizeObserver) new ResizeObserver(fitBar).observe($('#tabbar'));
window.addEventListener('resize', fitBar);
new MutationObserver(fitBar).observe($('#tabbar .tab-status'), {childList: true, subtree: true, attributes: true, attributeFilter: ['hidden'], characterData: true});
// a label is wider in its own font than in the fallback it was first measured with
const refit = () => { fitKey = null; fitBar(); };
document.fonts?.ready.then(refit);
document.fonts?.addEventListener?.('loadingdone', refit);
onMessage('link', m => { online = m.online; renderStatus(); });
let lastTx = null;
let lastNotice, lastHint;
const appliedKey = 'su.resume-applied';
onState(s => {
  watchShutdown(s);
  if (current?.ctrl?.update) current.ctrl.update(s);
  syncHome();
  topbar.update(s);
  const notice = resumeNotice();
  if ((notice?.id ?? null) !== lastNotice) {
    lastNotice = notice?.id ?? null;
    // the music player's source as it was before the update: selected, never started (the server plays nothing)
    let applied = null;
    try { applied = localStorage.getItem(appliedKey); } catch { /* private mode */ }
    if (notice && String(notice.id) !== applied && notice.music?.source === 'playlist' && notice.music.playlist_id) {
      rememberPlaylist(notice.music.playlist_id);
      try { localStorage.setItem(appliedKey, String(notice.id)); } catch { /* private mode */ }
    }
    syncUpdateBanner();
  }
  const hintKey = `${s.pregame?.active}/${s.clock?.running}/${s.update_blocked}`;   // #371: the update hint follows the board
  if (hintKey !== lastHint) { lastHint = hintKey; syncUpdateBanner(); }
  const txKey = `${s.link.tx_enabled}/${s.link.auto_send}/${!!s.board_mute}`;
  if (txKey !== lastTx) { lastTx = txKey; renderStatus(); }
});
onMessage('horn', m => playHorn(m.pattern));
onMessage('horn_hold', m => hornHoldSound(m.on));                         // the held HUPE button, as long as it is held
onMessage('link', m => { if (!m.online) hornHoldSound(false); });
onState(s => { if (!s.horn_hold?.on) hornHoldSound(false); });

// ---- touch hygiene: no long-press menu, no double-tap zoom, no selection on controls ------------------
document.addEventListener('contextmenu', e => { if (!e.target.closest('input, textarea')) e.preventDefault(); });
document.addEventListener('dblclick', e => e.preventDefault(), {passive: false});
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeTopDialog(); });
$$('#tabbar .tab').forEach(b => b.addEventListener('click', () => ui.navigate('#' + b.dataset.tab)));
$$('#tabbar .tab').forEach(b => b.prepend(icon({start: 'home', game: 'clock', sound: 'speaker', light: 'bulb', eisplan: 'calendar', mode: 'mode', more: 'more'}[b.dataset.tab], 22)));
$$('#tabbar .tab-icon').forEach(x => x.remove());
// at 900 px and narrower the tabs show their icon only (panel.css): the label is then the accessible name
function labelTabs() {
  $$('#tabbar .tab[data-tab]:not(.tab-home)').forEach(b => b.setAttribute('aria-label', t('tab.' + b.dataset.tab)));
  const more = $('#tabbar .tab[data-tab=more]');   // icon only (#193): the label is the accessible name and the tooltip
  if (more) more.title = t('tab.more');
  homeBtn.setAttribute('aria-label', t('tab.home'));
}

initOsk();

/** Home-screen app (issue #75): once per page load a paired operator device asks for its own app link (a cookie, the server never
 * answers with the token) and the manifest link is read again so "Add to home screen" carries it. A failure is not retried. */
async function prepareApp() {
  try {
    const res = await fetch('/api/eismeister/app', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}', credentials: 'same-origin'});
    const link = document.querySelector('link[rel="manifest"]');
    if (res.ok && (await res.json())?.app && link) link.href = '/eismeister/manifest.webmanifest?v=' + Date.now().toString(36);
  } catch { /* not an app device (the board's own panel) or offline: nothing to install */ }
}

// ---- start ----------------------------------------------------------------------------------------
async function boot() {
  applyTheme();
  for (let i = 0; ; i++) {
    try { await refreshSession(); break; } catch {
      $('#view').textContent = 'StadionUhr: …';
      endBoot(false);
      await new Promise(r => setTimeout(r, Math.min(5000, 500 * (i + 1))));
    }
  }
  await relockAfterReload();   // #564: a PIN that was open for the pregame's phone code only does not outlive a reload
  await loadLang(session.language || 'de');
  $('#tabbar').setAttribute('aria-label', t('tab.label'));
  labelTabs();
  try { setState(await api('/api/state', undefined, {quiet: true})); } catch { /* the socket brings it */ }
  watchBuild();            // after an update the server runs another build: this page reloads itself (#163)
  connect();
  if (isOperator()) prepareApp();
  if (!location.hash && isOperator()) {
    let saved = null;
    try { saved = await api('/api/game/saved', undefined, {quiet: true, allow: [404]}); } catch { /* none */ }
    history.replaceState(null, '', state?.disco?.active ? modeHash(state.disco.kind) : (state && isPristine(state)) || saved ? '#start' : '#game');
  }
  render();
  renderStatus();
  refreshUpdateInfo();
  setInterval(refreshUpdateInfo, 600000);
  watchPairing();          // the Bluetooth pairing dialog appears on every page (docs/SOUND.md)
  mountRelayStatus();      // the hockey-online link line while paired (stadionuhr/horelay)
  // screensaver on operator screens, never on the read-only board view (second screen) or the Eismeister phone page
  initScreensaver(() => isOperator() && !location.hash.startsWith('#board') && !location.hash.startsWith('#eismeister'));
  // the admin unlock lasts 10 minutes and a device can be revoked: look again now and then
  setInterval(async () => {
    const before = session.role;
    try { await refreshSession(); } catch { return; }
    await relockCodeSession();     // #588: a code's tab that was closed leaves the admin area open
    if (session.role !== before) render();
  }, 30000);
}
boot();
