// Eismeister: one page for the ice master, on his phone or his computer, paired once in the rink network (the button "Gerät koppeln"
// here, or Mehr > Admin > Fernbedienung, which also offers a permanent link for his computer, issue #66). It fills the screen (two
// columns on a landscape screen: status, modes and horn left, music right) under the top bar, whose Home button is the way back.
// From the office he starts and ends Freier Lauf, Eiskunstlauf, Training and Eisdisco, runs the music, sounds the horn and switches the light
// automation; everything else is one tap away in the full panel. Every control is a shared component (player.js,
// hornButton, masterSwitch) on the same endpoints the Eisdisco page uses, nothing new on the server.
// An unpaired device (viewer) gets the same status line read-only with a hint how to pair, and no control at all.
import {api, confirmDialog, h, isOperator, setState, state, t, ui} from './core.js';
import {hornButton} from './game.js';
import {icon} from './icons.js';
import {masterSwitch, sceneOfferButton} from './light.js';
import {eisdiscKeyOf, oneLine} from './player-math.js';
import {musicPlayer} from './player.js';
import {checkBeforeStart} from './lightcheck.js';
import {isPristine} from './start.js';
import {soundCall} from './sound.js';
import {coverThumb} from './cover.js';
import {devicePairButton} from './trainer-pair.js';
import {confirmEndTest, testKind} from './testgame.js';
import {markTestLocked} from './testmode.js';

const KINDS = ['free', 'figure', 'training', 'disco'];

/** What the board shows now: 'free' | 'figure' | 'training' | 'disco' | 'game' (a game was started or is running) | 'idle'. */
export function modeOf(s) {
  if (s?.disco?.active) return KINDS.includes(s.disco.kind) ? s.disco.kind : 'disco';
  return s && !isPristine(s) ? 'game' : 'idle';
}

/** Start Freier Lauf, Eiskunstlauf, Training or Eisdisco. Starting while a game is on resets it, so that asks first; switching between the
 * kinds keeps the fresh game (the server only changes the kind) and stops the music of the old mode. */
async function startMode(kind) {
  const now = state?.disco;
  if (now?.active && (now.kind || 'disco') === kind) return;
  const confirm = now?.active ? undefined : state?.game_token;       // the game the question is about (#442)
  if (!now?.active && testKind(state)) { if (!await confirmEndTest()) return; }
  else if (!now?.active && state && !isPristine(state) && !(await confirmDialog(t(kind + '.resetConfirm'), {danger: true, ok: t('start.resetOk')}))) return;
  try {
    if (kind === 'disco' && await checkBeforeStart('disco') === null) return;     // the light check (#243, #285), as the panel's start page: dismissed = do not start, the old music keeps playing
    if (now?.active) await soundCall('/api/sound/stop', {layer: 'music'}).catch(() => {});
    setState(await api('/api/disco', {active: true, kind, confirm}));
  } catch { /* toast shown */ }
}

async function endMode() {
  try {
    if (state?.disco?.active) setState(await api('/api/disco', {active: false}));
    await soundCall('/api/sound/stop', {layer: 'music'}).catch(() => {});
  } catch { /* toast shown */ }
}

function statusLine() {
  const mode = h('strong.eis-mode');
  const time = h('span.eis-time');
  const el = h('section.card.eis-status', {role: 'status'}, icon('board', 30), h('div.eis-status-text', mode, time));
  return {el, update(s) {
    if (!s) return;
    const m = modeOf(s);
    el.dataset.mode = m;
    mode.textContent = t('eis.mode.' + m);
    const ic = s.idle_clock;
    const clock = m === 'game' ? s.clock?.display : (ic?.active ? ic.time : null);
    time.textContent = clock ? t(m === 'game' ? 'eis.gameClock' : 'eis.boardTime', {time: clock}) : t('eis.boardDark');
  }};
}

/** The back button of a full page (like Admin and Start): to Start (#168). */
const backBtn = () => h('button.btn.eis-back', {type: 'button', onclick: () => ui.navigate('#start'), 'aria-label': t('common.back'), title: t('common.back')}, icon('back'));

export default {
  async mount(view) {
    const status = statusLine();
    const operator = isOperator();
    const toPanel = h('button.btn.eis-full', {onclick: () => ui.navigate('#game')}, icon('system', 24), h('span', t('eis.fullPanel')));

    if (!operator) {   // unpaired: look, don't touch (every control here would answer 401)
      const np = h('p.eis-np');
      const cov = coverThumb('md', {fetch: false});    // unpaired: the cover route answers 401, the placeholder shows
      const page = h('div.page.page-scroll.page-eis.eis-viewer',
        h('header.page-head', backBtn(), h('h1', t('eis.title'))),
        status.el,
        h('section.card.eis-now', h('h2', icon('music', 24), h('span', t('eis.music'))), h('div.cv-row', cov.el, np)),
        h('section.card.eis-pair', h('h2', icon('qr', 24), h('span', t('eis.pairTitle'))), h('p', t('eis.pairHint')), h('p.muted.small', t('eis.pairHint2'))),
        h('button.btn.eis-full', {onclick: () => ui.navigate('#board')}, icon('board', 24), h('span', t('eis.viewBoard'))));
      view.append(page);
      return {update(s) {
        status.update(s);
        const m = s?.sound?.music;
        np.textContent = m?.playing ? oneLine(m.name || '-', m.artist) + (m.paused ? ' · ' + t('sound.paused') : '') : t('sound.nothingPlaying');
      }};
    }

    const player = musicPlayer({route: 'eismeister', tag: eisdiscKeyOf, first: s => ({free: 'freierlauf', figure: 'eiskunstlauf', training: 'training'})[s?.disco?.active ? s.disco.kind : ''] || null});    // follows the mode (player.js modeChanged)
    const horn = hornButton();
    const master = masterSwitch();
    const offer = sceneOfferButton();
    const lightCard = h('section.card.eis-light', {hidden: true}, master.el, offer.el);
    const modeBtn = (cls, ic, key, onclick) => markTestLocked(h('button.btn.btn-large.eis-btn.' + cls, {onclick}, icon(ic, 34), h('span', t(key))));   // Testmodus (#223): a start sends the idle clock
    const free = modeBtn('eis-free', 'clock', 'eis.startFree', () => startMode('free'));
    const figure = modeBtn('eis-figure', 'music', 'eis.startFigure', () => startMode('figure'));
    const training = modeBtn('eis-training', 'music', 'eis.startTraining', () => startMode('training'));
    const disco = modeBtn('eis-disco', 'music', 'eis.startDisco', () => startMode('disco'));
    const end = h('button.btn.btn-large.btn-danger.btn-end.eis-btn.eis-end', {onclick: endMode}, icon('stop', 34), h('span', t('common.end')));
    const warn = h('div.disco-warn', {hidden: true, role: 'status'}, icon('clock', 24), h('span', t('disco.noTime')));

    view.append(h('div.page.page-scroll.page-eis',
      h('header.page-head', backBtn(), h('h1', t('eis.title'))),
      h('div.eis-cols',
        h('div.eis-col.eis-left',
          status.el, warn,
          h('div.eis-modes', free, figure, training, disco, end),
          h('div.eis-horn', horn),
          devicePairButton(),
          lightCard,
          toPanel),
        h('div.eis-col.eis-right',
          h('section.card.eis-music', h('h2', icon('music', 24), h('span', t('eis.music'))),
            player.transport),   // the volume is the top bar's button
          player.panel))));

    function update(s) {
      if (!s) return;
      status.update(s);
      const m = modeOf(s);
      free.disabled = m === 'free';
      figure.disabled = m === 'figure';
      training.disabled = m === 'training';
      disco.disabled = m === 'disco';
      end.disabled = !s.disco?.active;     // a game is ended on the Spiel page, not from here
      free.setAttribute('aria-pressed', String(m === 'free'));
      figure.setAttribute('aria-pressed', String(m === 'figure'));
      training.setAttribute('aria-pressed', String(m === 'training'));
      disco.setAttribute('aria-pressed', String(m === 'disco'));
      warn.hidden = !s.disco?.active || !s.idle_clock || s.idle_clock.synced !== false;
      lightCard.hidden = !s.lights;
      if (s.lights && document.activeElement !== master.input) master.set(s.lights.auto);
      player.update(s);
      offer.update(s);
    }
    await player.ready;
    return {update, destroy: player.destroy};
  },
};
