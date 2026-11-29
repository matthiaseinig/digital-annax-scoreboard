// "Trainer-Handy koppeln" (issue #29): an operator or admin on the panel (Training page, Eismeister page) shows a one-time QR
// code (POST /api/trainer/pairing: {url, expires_at, qr}, ``qr`` an inline SVG from our own server, 10 minutes, no admin PIN).
// The phone that scans it becomes a trainer device: music and the hall light only (the page /trainer, trainer.js).
// "Gerät koppeln" (issue #66, the Eismeister page): the same dialog after a choice, Eismeister (an operator remote, POST
// /api/eismeister/pairing, the one-time /r/ code, PIN-unlocked admin only: the dialog asks for the PIN first) or Trainer (no PIN).
import {api, h, isAdmin, isOperator, openDialog, session, t, ui} from './core.js';
import {pinPad} from './dialogs.js';
import {icon} from './icons.js';

const PAIR_TTL_S = 600;
const clockText = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

/** Seconds left of a code that expires at ``expiresAt`` (epoch seconds, the server's clock). A clock that is off by more than
 * the code's life (the phone and the clock disagree) counts the full 10 minutes from now instead. */
export function secondsLeft(expiresAt, now = Date.now() / 1000) {
  const left = expiresAt - now;
  return left > 0 && left <= PAIR_TTL_S + 5 ? left : PAIR_TTL_S;
}

const KINDS = {
  trainer: {title: 'trainer.pairTitle', hint: 'trainer.pairHint', alt: 'trainer.pairQrAlt', path: '/api/trainer/pairing'},
  eismeister: {title: 'pair.eis', hint: 'pair.eisHint', alt: 'pair.eisQrAlt', path: '/api/eismeister/pairing'},
};

/** Back to operator after the PIN was entered only for this code: the admin session ends with the dialog. */
async function relock() {
  try { await api('/api/admin/lock', {}, {quiet: true}); } catch { /* the session expires by itself */ }
  session.role = 'operator';
  session.admin_until = null;
  ui.onSessionChange();
}

function pairDialog(kind = 'trainer', {lockAfter = false} = {}) {
  const k = KINDS[kind];
  openDialog({
    title: t(k.title), className: 'dialog-trainer-pair', onClose: () => { if (lockAfter) relock(); },
    body: (el, close) => {
      const qr = h('div.tpair-qr', {role: 'img', 'aria-label': t(k.alt)});
      const url = h('code.tpair-url');
      const left = h('p.tpair-left', {role: 'timer'});
      const fresh = h('button.btn.btn-large', {onclick: () => load()}, icon('repeat'), h('span', t('trainer.pairNew')));
      let timer = null, endsAt = 0;
      const tick = () => {
        const s = (endsAt - Date.now()) / 1000;
        left.textContent = s > 0 ? t('trainer.pairLeft', {time: clockText(s)}) : t('trainer.pairExpired');
        qr.classList.toggle('expired', s <= 0);
        if (s <= 0) clearInterval(timer);
      };
      async function load() {
        clearInterval(timer);
        fresh.disabled = true;
        try {
          const r = await api(k.path, {}, {quiet: true});
          qr.innerHTML = r.qr;
          url.textContent = r.url;
          endsAt = Date.now() + secondsLeft(r.expires_at) * 1000;
          tick();
          timer = setInterval(() => { if (!el.isConnected) clearInterval(timer); else tick(); }, 1000);
        } catch {
          qr.replaceChildren();
          url.textContent = '';
          left.textContent = t('trainer.pairFailed');
        }
        fresh.disabled = false;
      }
      el.append(h('div.tpair', qr, h('div.tpair-text', h('p.tpair-hint', t(k.hint)), url, left,
        h('div.tpair-actions', fresh, h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))))));
      load();
    },
  });
}

/** The PIN pad for the Eismeister choice: an operator pairing is a security credential, so only the unlocked admin may show it. */
function pinDialog() {
  openDialog({
    title: t('pair.pinTitle'), className: 'dialog-small',
    body: (el, close) => {
      el.append(h('p.dialog-text', t('pair.pinHint')), pinPad({
        okLabel: t('admin.unlock'),
        onSubmit: async pin => {
          try {
            const s = await api('/api/admin/unlock', {pin}, {allow: [400, 401, 403]});
            if (s && typeof s === 'object' && s.role) Object.assign(session, s); else session.role = 'admin';
          } catch (e) {
            return ![400, 401, 403].includes(e.status);
          }
          ui.onSessionChange();      // the page renders again (it closes open dialogs), then the code opens
          close();
          pairDialog('eismeister', {lockAfter: true});         // the PIN was for this code only: lock again when it closes
          return true;
        },
      }), h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
    },
  });
}

function choiceDialog() {
  openDialog({
    title: t('pair.title'), className: 'dialog-pair-choice',
    body: (el, close) => {
      const choice = (kind, ic, key) => h('button.btn.btn-large.pair-choice.pair-' + kind, {onclick: () => { close(); if (kind === 'eismeister' && !isAdmin()) pinDialog(); else pairDialog(kind); }},
        icon(ic, 34), h('span.pair-choice-text', h('strong', t('pair.' + key)), h('small', t('pair.' + key + 'Sub'))));
      el.append(h('p.dialog-text', t('pair.choose')),
        h('div.pair-choices', choice('eismeister', 'board', 'eis'), choice('trainer', 'music', 'trainer')),
        h('div.dialog-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.close'))));
    },
  });
}

/** "Gerät koppeln" with the choice Eismeister or Trainer (issue #66); null for a viewer or a trainer. */
export function devicePairButton() {
  if (!isOperator()) return null;
  return h('button.btn.btn-large.trainer-pair-btn.device-pair-btn', {onclick: choiceDialog}, icon('qr', 28), h('span', t('pair.title')));
}

/** The button; null for a viewer or a trainer (only an operator or admin may show a code). */
export function trainerPairButton() {
  if (!isOperator()) return null;
  return h('button.btn.btn-large.trainer-pair-btn', {onclick: () => pairDialog('trainer')}, icon('qr', 28), h('span', t('trainer.pair')));
}
