// Mehr: language, this device's settings, second-screen board, admin entry (DESIGN-PANEL 3.5).
import {api, h, isAdmin, LANGS, lang, loadLang, local, session, switchRow, t, toast, ui} from './core.js';
import {icon} from './icons.js';
import {startPractice} from './testgame.js';

export function applyTheme() {
  const th = local.get('theme', 'dark');
  if (th === 'auto') document.documentElement.removeAttribute('data-theme');
  else document.documentElement.setAttribute('data-theme', th);
}

export async function setLanguage(code) {
  if (code === lang) return;
  try {
    await api('/api/config', {language: code}, {quiet: session.legacy, allow: session.legacy ? [404, 405] : []});
  } catch (e) {
    if (!session.legacy) return;
  }
  session.language = code;
  await loadLang(code);
  ui.relocalize();
}

export default {
  mount(view) {
    const segs = (items, current, onPick) => {
      const row = h('div.seg-row');
      items.forEach(([v, label]) => {
        const btn = h('button.btn.seg' + (v === current ? '.selected' : ''), {'aria-pressed': String(v === current)}, label);
        btn.addEventListener('click', () => {
          row.querySelectorAll('.seg').forEach(b => { b.classList.toggle('selected', b === btn); b.setAttribute('aria-pressed', String(b === btn)); });
          onPick(v);
        });
        row.append(btn);
      });
      return row;
    };
    const until = session.admin_until ? new Date(typeof session.admin_until === 'number' && session.admin_until < 1e12 ? session.admin_until * 1000 : session.admin_until) : null;
    view.append(h('div.page.page-scroll.page-more',
      h('div.more-grid',
        h('section.card',
          h('h2', icon('lang'), h('span', t('more.language'))),
          segs(LANGS.map(c => [c, t('lang.' + c)]), lang, setLanguage),
          h('h2.mt', icon('theme'), h('span', t('more.theme'))),
          segs([['auto', t('theme.auto')], ['light', t('theme.light')], ['dark', t('theme.dark')]], local.get('theme', 'dark'), v => { local.set('theme', v); applyTheme(); }),
          h('h2.mt', icon('horn'), h('span', t('more.thisDevice'))),
          switchRow(t('more.hornHere'), local.get('hornHere', true), v => { local.set('hornHere', v); toast(t(v ? 'more.hornOn' : 'more.hornOff')); }, t('more.hornHereHint')).el,
          h('h2.mt', icon('keys'), h('span', t('more.osk'))),
          segs([['auto', t('osk.auto')], ['on', t('osk.on')], ['off', t('osk.off')]], local.get('osk', 'auto'), v => local.set('osk', v)),
          h('p.muted.small.mt-s', t('more.oskHint'))),
        h('section.card.more-links',
          h('button.btn.btn-large.more-link', {onclick: () => ui.navigate('#eismeister')}, icon('music'), h('span', h('strong', t('more.eismeister')), h('small', t('more.eismeisterHint')))),
          h('button.btn.btn-large.more-link', {onclick: () => ui.navigate('#board')}, icon('board'), h('span', h('strong', t('more.board')), h('small', t('more.boardHint')))),
          h('button.btn.btn-large.more-link', {onclick: () => ui.navigate('#start')}, icon('start'), h('span', h('strong', t('more.newGame')), h('small', t('more.newGameHint')))),
          h('button.btn.btn-large.more-link', {onclick: startPractice}, icon('flask'), h('span', h('strong', t('practice.title')), h('small', t('practice.hint')))),
          h('button.btn.btn-large.more-link', {onclick: () => ui.navigate('#admin')}, icon(isAdmin() ? 'unlock' : 'lock'),
            h('span', h('strong', t('more.admin')),
              h('small', isAdmin() && until && !isNaN(until) ? t('more.adminUntil', {time: until.toLocaleTimeString(lang === 'de' ? 'de-DE' : 'en-GB', {hour: '2-digit', minute: '2-digit'})}) : t('more.adminHint')))))),
      h('p.about', 'StadionUhr · ', t('system.author'), ': ', h('strong', 'hockeyonline.app'))));
    return {};
  },
};
