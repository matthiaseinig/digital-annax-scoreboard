// Read-only virtual scoreboard (viewers, "Anzeige" for a second screen): hockey-online's arena kiosk look,
// scoreboard black, home slab on the blue line, guest on ice, LED clock, penalties as boards-yellow patches.
import {h, mm_ss, mmss, t, teamName} from './core.js';
import {clockFace} from './clockface.js';
import {applyTeamColor} from './teamcolor.js';
import {fitName} from './fitname.js';

// Period codes as hockey-online: P1 P2 P3, OT, SO; intermission reads "Pause" (i18n phase.*)
export function phaseText(s) {
  if (s.timeout.active) return t('phase.timeout', {team: teamName(s.timeout.team), sec: s.timeout.remaining});
  if (s.phase === 'shootout') return t('phase.shootout');
  if (s.phase === 'intermission') return s.intermission.active ? t('phase.intermissionLeft', {time: s.intermission.display}) : t('phase.intermission');
  if (s.phase === 'final') return t(s.final_reason === 'aborted' ? 'abort.final' : 'phase.final');
  if (s.overtime?.active) return t('phase.overtime');
  if (s.periods === 1) return '';   // a single-period game (youth 1×24..32): no period code, the strength chip stands alone
  return t('phase.period', {n: s.period});
}

/** Strength on ice, as hockey-online's scoreboard chip: a pill "5:4",
 * boards-yellow on an uneven strength, a dark pill "5:5" at even strength. No power-play words below it (hockey-online
 * shows none). Reads the snapshot field powerplay. */
export function powerplayChip(cls = '') {
  const versus = h('span.pp-versus');
  const el = h('div.pp' + (cls ? '.' + cls : ''), {role: 'status'}, versus);
  return {
    el,
    update(s) {
      const p = s.powerplay;
      const hide = !p || s.phase === 'shootout' || s.phase === 'final' || (s.phase === 'intermission' && !s.timeout?.active);   // in the break the label says only "Pause" (#168, as the Spiel page)
      el.hidden = hide;
      if (hide) return;
      const adv = p.advantage;
      el.dataset.adv = adv || 'none';
      versus.textContent = `${p.home_skaters}:${p.guest_skaters}`;   // always home:guest, as hockey-online
      versus.setAttribute('aria-label', adv ? t('pp.advantage', {team: s[adv]?.short || teamName(adv)}) : versus.textContent);
    },
  };
}

// Height 2 lines of the name may use: the slab minus padding, crest, score and the two gaps
function nameRoom(el) {
  const slab = el.parentElement, cs = getComputedStyle(slab);
  let used = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) + 2 * (parseFloat(cs.rowGap) || 0);
  for (const c of slab.children) if (c !== el && !c.hidden) used += c.getBoundingClientRect().height;
  return Math.max(0, slab.clientHeight - used);
}

export function createBoard() {
  const parts = {};
  const team = side => {
    const pens = [0, 1].map(i => h('div.bv-pen', {dataset: {slot: i}}, h('span.bv-pen-num'), h('span.bv-pen-time')));
    parts[side] = {
      score: h('span.bv-score', '0'),
      name: h('span.bv-name', teamName(side)),
      crest: h('img.bv-crest', {alt: '', hidden: true}),
      ten: h('span.bv-ten', t('board.tenMin')),
      tens: [0, 1].map(() => {   // the two lamp halves, lamp 1 left, lamp 2 right (read-only copy of the Spiel page's .m-tile 10-min tiles)
        const lamp = h('span.bv-lamp'), num = h('span.bv-ten-num'), time = h('span.bv-ten-time');
        return {lamp, num, time, el: h('div.bv-tenslot', h('span.bv-ten-id', lamp, num), time)};
      }),
      pens,
      queued: h('span.bv-queued'),
    };
    parts[side].el = h('section.bv-team.bv-' + side,
      h('div.bv-slab', parts[side].crest, parts[side].name, parts[side].score),
      h('div.bv-pens', parts[side].ten, h('div.bv-tens', ...parts[side].tens.map(x => x.el)), ...pens, parts[side].queued));
    return parts[side].el;
  };
  const phase = h('div.bv-phase');
  const face = clockFace('bv-clock');
  const clock = face.el;
  const period = h('div.bv-period');
  const pp = powerplayChip('bv-pp');
  const el = h('div.board-view',
    h('div.bv-grid', team('home'), h('section.bv-center', h('div.bv-head', phase, pp.el), clock, period), team('guest')));

  function update(s) {
    if (!s) return;
    const so = s.shootout, shoot = s.phase === 'shootout' && so;
    face.set(shoot ? `${so.home.filter(Boolean).length}:${so.guest.filter(Boolean).length}` : s.timeout.active ? mm_ss(s.timeout.remaining)
      : s.phase === 'intermission' && s.intermission.active ? s.intermission.display : s.clock.display);
    clock.classList.toggle('bv-clock-alt', s.timeout.active || (s.phase === 'intermission' && s.intermission.active));
    phase.textContent = phaseText(s);
    pp.update(s);
    period.textContent = shoot ? '' : s.timeout.active || s.phase === 'intermission' ? t('board.gameClock', {time: s.clock.display}) : '';
    for (const side of ['home', 'guest']) {
      const p = parts[side], d = s[side];
      applyTeamColor(p.el, d.color, side);
      p.score.textContent = d.score;
      fitName(p.name, d.name || teamName(side), d.short, nameRoom);
      const logo = d.logo_url || null;
      if ((p.crest.getAttribute('src') || null) !== logo) { if (logo) p.crest.src = logo; else p.crest.removeAttribute('src'); }
      p.crest.hidden = !logo;
      const rows = d.misconduct_rows || [0, 1].map(i => ({number: null, remaining: (d.misconducts || [0, 0])[i], waiting: false, lamp: (d.misconducts || [0, 0])[i] > 0}));
      const manual = !!d.ten_min && !rows[0].lamp && !rows[1].lamp;     // a hand-set indicator lights lamp 1 (as penalties.js lamps())
      p.tens.forEach((x, i) => {
        const r = rows[i], on = r.remaining > 0;
        x.el.classList.toggle('on', on || (manual && i === 0));
        x.el.classList.toggle('waiting', !!r.waiting);
        x.lamp.classList.toggle('on', !!(r.lit ?? r.lamp) || (manual && i === 0));   // as the XD lamp now: blinks in a 10's last 10 s, dark in the 10 s after an expiry (#249)
        x.num.textContent = on && r.number != null ? '#' + r.number : '';
        x.time.textContent = on ? (r.waiting ? t('pen.waiting') + ' ' : '') + mmss(r.remaining) : '';
      });
      d.penalties.forEach((pen, i) => {
        const on = pen.remaining > 0 && !pen.hold;      // a held (coincidental) penalty is not on the board either (#387)
        p.pens[i].classList.toggle('on', on);
        p.pens[i].children[0].textContent = on && pen.number != null ? '#' + pen.number : '';
        p.pens[i].children[1].textContent = on ? mmss(pen.remaining) : '';
      });
      const waiting = (d.queued_penalties || []).filter(q => !q.misconduct && !q.hold).length;   // only minors wait; a 10 in the reserve counts (#203)
      p.queued.textContent = waiting ? t('board.queued', {n: waiting}) : '';
    }
  }
  return {el, update};
}
