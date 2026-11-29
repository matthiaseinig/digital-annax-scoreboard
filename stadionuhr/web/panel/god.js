// Gott-Modus (hidden, admin only; entry: tap the version on Admin, System 7 times): every digit of the real board set
// freely (0-9 or blank), saved as templates, built-in templates and animations. The board is drawn as docs/SPEC.md 2.1
// describes the real one: clock center top with the red lamp on its left, "10 Min" lamps left and right top, two
// penalty rows per team left and right, score home / period / score guest center bottom (docs/SPEC.md 4.10).
import {ApiError, api, confirmDialog, h, hasKey, openDialog, setState, state, t, toast, ui} from './core.js';
import {icon} from './icons.js';
import {adminOnly} from './admin.js';

const DIGITS = ['m10', 'm1', 's10', 's1', 'h10', 'h1', 'g10', 'g1', 'period',
  'hp1_10', 'hp1_1', 'hp2_10', 'hp2_1', 'gp1_10', 'gp1_1', 'gp2_10', 'gp2_1'];
const LAMPS = ['clock', 'home_ten1', 'home_ten2', 'guest_ten1', 'guest_ten2'];
// Left to right, top to bottom (same as godmode.READING_ORDER): the picker moves on in this order
const ORDER = ['m10', 'm1', 's10', 's1', 'hp1_10', 'hp1_1', 'gp1_10', 'gp1_1',
  'hp2_10', 'hp2_1', 'h10', 'h1', 'period', 'g10', 'g1', 'gp2_10', 'gp2_1'];
const GROUP = {m10: 'clock', m1: 'clock', s10: 'clock', s1: 'clock', h10: 'home', h1: 'home', g10: 'guest', g1: 'guest', period: 'period',
  hp1_10: 'homePen1', hp1_1: 'homePen1', hp2_10: 'homePen2', hp2_1: 'homePen2',
  gp1_10: 'guestPen1', gp1_1: 'guestPen1', gp2_10: 'guestPen2', gp2_1: 'guestPen2'};

const emptyFrame = () => ({digits: Object.fromEntries(DIGITS.map(k => [k, null])), lamps: Object.fromEntries(LAMPS.map(k => [k, false]))});
const copyFrame = f => ({digits: {...emptyFrame().digits, ...(f?.digits || {})}, lamps: {...emptyFrame().lamps, ...(f?.lamps || {})}});
const errText = e => {
  const d = e instanceof ApiError ? e.detail : null;
  if (d && typeof d === 'object' && d.code && hasKey('god.err.' + d.code)) return t('god.err.' + d.code);
  return typeof d === 'string' ? d : (d?.message || t('err.network'));
};

/** The schematic board. onCell(key) when a digit is tapped, onLamp(key) when a lamp is tapped. */
export function godBoard({onCell, onLamp}) {
  const cells = {}, lamps = {};
  const cell = key => {
    const v = h('span.gb-v');
    const b = h('button.gb-d', {type: 'button', dataset: {pos: key}, onclick: () => onCell(key)}, h('span.gb-ghost', '8'), v);
    cells[key] = {b, v};
    return b;
  };
  const lamp = (key, cls = '') => {
    const b = h('button.gb-lamp' + cls, {type: 'button', dataset: {lamp: key}, 'aria-pressed': 'false',
      'aria-label': t('god.lamp.' + key), onclick: () => onLamp(key)}, h('span.gb-bulb'));
    lamps[key] = b;
    return b;
  };
  const pair = (a, b) => h('div.gb-pair', cell(a), cell(b));
  // grid areas: ten-lamps | clock | ten-lamps, row 1 | label | row 1, row 2 | scores | row 2
  const ten = side => h('div.gb-ten.gb-' + side, lamp(side + '_ten1'), h('span.gb-label', t('god.tenMin')), lamp(side + '_ten2'));
  const row = (side, p, n) => h('div.gb-row.gb-' + side + '.gb-r' + n, h('span.gb-rowlabel', String(n)), pair(p + n + '_10', p + n + '_1'));
  const el = h('div.gb', {role: 'group', 'aria-label': t('god.boardLabel')},
    ten('home'),
    h('div.gb-clockrow', lamp('clock', '.gb-lamp-red'), pair('m10', 'm1'), h('span.gb-colon', ':'), pair('s10', 's1')),
    ten('guest'),
    row('home', 'hp', 1),
    h('div.gb-name', h('span', t('team.home')), h('span.gb-annax', 'ANNAX'), h('span', t('team.guest'))),
    row('guest', 'gp', 1),
    row('home', 'hp', 2),
    h('div.gb-scores', pair('h10', 'h1'), h('div.gb-period', h('span.gb-label', t('god.period')), cell('period')), pair('g10', 'g1')),
    row('guest', 'gp', 2));

  function render(frame, selected, live) {
    el.classList.toggle('gb-live', !!live);
    for (const k of DIGITS) {
      const v = frame.digits[k];
      const c = cells[k];
      c.v.textContent = v === null || v === undefined ? '' : String(v);
      c.b.classList.toggle('blank', v === null || v === undefined);
      c.b.classList.toggle('sel', k === selected);
      c.b.setAttribute('aria-label', `${t('god.group.' + GROUP[k])} ${ORDER.filter(x => GROUP[x] === GROUP[k]).indexOf(k) + 1}: ${v ?? t('god.blank')}`);
    }
    for (const k of LAMPS) {
      lamps[k].classList.toggle('on', !!frame.lamps[k]);
      lamps[k].setAttribute('aria-pressed', String(!!frame.lamps[k]));
    }
  }
  return {el, render};
}

// ---- Hupen-Rhythmen (docs/SPEC.md 4.10): predefined samples, a step editor, tempo; played on the board horn in god mode ----
// Same bounds as godmode.py (the server checks again): on 80..1500 ms, off 60..2000 ms, at most 64 steps, 20 s in total.
const RT = {onMin: 80, onMax: 1500, offMin: 60, offMax: 2000, maxSteps: 64, maxTotal: 20, repeatMax: 4, bpmMin: 60, bpmMax: 180, bpmBase: 120,
  short: 150, long: 500, pauseDefault: 300};
const clampN = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
/** The steps as played at ``bpm`` (ms, repeats included): on and off are clamped like godmode.Rhythm.timeline. */
export function scaledSteps(steps, repeat, bpm) {
  const k = RT.bpmBase / bpm;
  const one = steps.map(([on, off]) => [clampN(on * k, RT.onMin, RT.onMax), clampN(off * k, RT.offMin, RT.offMax)]);
  return Array.from({length: repeat}, () => one).flat();
}
const totalMs = steps => steps.reduce((a, [on, off]) => a + on + off, 0);

/** A rhythm as a bar: sound blocks (blue) and gaps, proportional to time; ``head`` is the playhead (0..1). */
function timelineBar(steps, extra = '') {
  const el = h('div.rt-bar' + extra, {role: 'img'});
  const head = h('span.rt-head');
  el.append(...steps.flatMap(([on, off]) => [h('span.rt-on'), h('span.rt-off')]), head);
  const kids = el.children;
  steps.forEach(([on, off], i) => { kids[2 * i].style.flexGrow = on; kids[2 * i + 1].style.flexGrow = off; });
  return {el, setHead(f) { head.hidden = f === null; if (f !== null) head.style.left = (f * 100).toFixed(2) + '%'; }};
}

/** Browser-audio preview: one square tone, gated like the horn. Returns stop(). */
function audioPreview(steps, onEnd) {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  const ctx = new AC();
  const osc = ctx.createOscillator(), gain = ctx.createGain();
  osc.type = 'square';
  osc.frequency.value = 330;
  gain.gain.value = 0;
  osc.connect(gain).connect(ctx.destination);
  let at = ctx.currentTime + 0.05;
  for (const [on, off] of steps) {
    gain.gain.setValueAtTime(0.15, at);
    gain.gain.setValueAtTime(0, at + on / 1000);
    at += (on + off) / 1000;
  }
  osc.start();
  osc.stop(at + 0.05);
  osc.onended = () => { ctx.close().catch(() => {}); onEnd(); };
  return () => { try { osc.stop(); } catch { /* already stopped */ } };
}

export function rhythmSection({getInfo, getState, call, reload}) {
  let steps = [];            // the editor: [[on_ms, off_ms], ...]
  let repeat = 1;
  let bpm = RT.bpmBase;
  let pause = RT.pauseDefault;
  let stopAudio = null, audioT0 = 0, raf = 0;

  const rname = r => (r.builtin ? t('god.rhythm.s.' + r.id) : r.name);
  const status = h('span.chip.rt-status', {hidden: true});
  const txNote = h('p.god-tx', {hidden: true}, t('god.rhythm.txOff'));
  const listBody = h('div.rt-list');
  const heads = new Map();   // rhythm id -> setHead of its mini bar

  const edBar = h('div.rt-edbar');
  const edInfo = h('span.rt-edinfo.muted');
  const bpmVal = h('output.rt-bpmval');
  const pauseVal = h('output.rt-pauseval');
  const repSeg = Array.from({length: RT.repeatMax}, (_, i) => h('button.btn.seg.rt-rep', {type: 'button', onclick: () => { repeat = i + 1; draw(); }}, '×' + (i + 1)));
  const slider = h('input.rt-range', {type: 'range', min: RT.bpmMin, max: RT.bpmMax, step: 1, value: bpm, 'aria-label': t('god.rhythm.tempo'),
    oninput: () => { bpm = Number(slider.value); draw(); }});
  const bump = d => { bpm = clampN(bpm + d, RT.bpmMin, RT.bpmMax); slider.value = bpm; draw(); };
  const bumpPause = d => { pause = clampN(pause + d, RT.offMin, RT.offMax); draw(); };
  const addStep = on => {
    if (steps.length >= RT.maxSteps) { toast(t('god.rhythm.full'), 'bad'); return; }
    steps.push([on, pause]);
    draw();
  };
  const pauseMore = () => {
    if (!steps.length) return;
    const last = steps[steps.length - 1];
    last[1] = Math.min(RT.offMax, last[1] + pause);
    draw();
  };
  let editBar = null;
  const stopPreview = () => { if (stopAudio) { stopAudio(); stopAudio = null; } cancelAnimationFrame(raf); raf = 0; if (editBar) editBar.setHead(null); previewBtn.replaceChildren(icon('play', 22), h('span', t('god.rhythm.preview'))); };
  const previewBtn = h('button.btn.btn-large', {type: 'button', onclick: () => {
    if (stopAudio) { stopPreview(); return; }
    const played = scaledSteps(steps, repeat, bpm);
    if (!played.length) return;
    const total = totalMs(played);
    stopAudio = audioPreview(played, stopPreview) || (() => {});
    audioT0 = performance.now();
    previewBtn.replaceChildren(icon('stop', 22), h('span', t('god.rhythm.previewStop')));
    const tick = () => {
      const f = (performance.now() - audioT0) / total;
      if (f >= 1) { stopPreview(); return; }
      if (editBar) editBar.setHead(f);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
  }}, icon('play', 22), h('span', t('god.rhythm.preview')));

  const playSteps = body => call('/api/god/rhythm/play', {bpm, ...body}).catch(() => {});
  const send = () => { if (steps.length) playSteps({rhythm: {name: t('god.rhythm.live'), steps, repeat}}); };
  const saveAs = () => openDialog({
    title: t('god.rhythm.saveTitle'),
    body: (el, close) => {
      const name = h('input.text-input', {type: 'text', maxlength: getInfo()?.name_max || 40, autocomplete: 'off', spellcheck: 'false', 'aria-label': t('god.name')});
      name.setAttribute('placeholder', t('god.rhythm.namePh'));
      const go = h('button.btn.btn-large.btn-blue', {onclick: async () => {
        const n = name.value.trim();
        if (!n) { name.focus(); return; }
        try {
          await call('/api/god/rhythms', {name: n, steps, repeat});
          toast(t('god.rhythm.saved', {name: n}));
          close();
          await reload();
        } catch { /* toast shown */ }
      }}, icon('check', 22), h('span', t('common.save')));
      el.append(h('div.god-save', h('label.field-label', t('god.name')), name,
        h('div.card-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')), go)));
      setTimeout(() => name.focus(), 0);
    },
  });

  const key = (cls, label, fn, ic) => h('button.btn.btn-large' + cls, {type: 'button', onclick: fn}, ic ? icon(ic, 22) : null, h('span', label));
  const stepper = (label, out, dec, inc) => h('div.rt-stepper', h('span.field-label', label),
    h('div.rt-stepper-row', h('button.btn.rt-pm', {type: 'button', 'aria-label': '−', onclick: dec}, '−'), out,
      h('button.btn.rt-pm', {type: 'button', 'aria-label': '+', onclick: inc}, '+')));

  const editor = h('div.rt-editor',
    h('h3.rt-sub', t('god.rhythm.editor')),
    edBar, edInfo,
    h('div.rt-keys',
      key('.rt-add', t('god.rhythm.addShort'), () => addStep(RT.short), 'plus'),
      key('.rt-add', t('god.rhythm.addLong'), () => addStep(RT.long), 'plus'),
      key('', t('god.rhythm.pauseMore'), pauseMore),
      key('', t('god.rhythm.undo'), () => { steps.pop(); draw(); }, 'back'),
      key('', t('god.clear'), () => { steps = []; draw(); }, 'trash')),
    h('div.rt-ctl',
      stepper(t('god.rhythm.pause'), pauseVal, () => bumpPause(-50), () => bumpPause(50)),
      h('div.rt-stepper', h('span.field-label', t('god.rhythm.repeat')), h('div.seg-row', ...repSeg))),
    h('div.rt-tempo',
      h('span.field-label', t('god.rhythm.tempo')),
      h('div.rt-stepper-row', h('button.btn.rt-pm', {type: 'button', 'aria-label': t('god.rhythm.slower'), onclick: () => bump(-10)}, '−'), slider,
        h('button.btn.rt-pm', {type: 'button', 'aria-label': t('god.rhythm.faster'), onclick: () => bump(10)}, '+'), bpmVal)),
    h('div.god-actions', previewBtn,
      key('.btn-blue', t('god.rhythm.send'), send, 'send'),
      key('', t('god.rhythm.saveAs'), saveAs, 'download')));

  let barOf = null;
  function draw() {
    stopPreview();
    bpmVal.textContent = t('god.rhythm.bpm', {bpm});
    pauseVal.textContent = pause + ' ms';
    repSeg.forEach((b, i) => b.classList.toggle('selected', i + 1 === repeat));
    const played = scaledSteps(steps, repeat, bpm);
    const total = totalMs(played) / 1000;
    barOf = timelineBar(played, '.rt-bar-big');
    barOf.el.setAttribute('aria-label', t('god.rhythm.timeline'));
    editBar = barOf;
    edBar.replaceChildren(steps.length ? barOf.el : h('p.muted.rt-empty', t('god.rhythm.empty')));
    const over = total > RT.maxTotal;
    edInfo.textContent = t('god.rhythm.info', {n: steps.length, max: RT.maxSteps, s: total.toFixed(1), limit: RT.maxTotal});
    edInfo.classList.toggle('rt-over', over);
  }

  function drawList() {
    const info = getInfo();
    heads.clear();
    if (!info) { listBody.replaceChildren(h('p.muted', t('god.loading'))); return; }
    const playing = getState()?.god?.rhythm;
    listBody.replaceChildren(...(info.rhythms || []).map(r => {
      const on = !!playing?.active && playing.playing?.id === r.id;
      const bar = timelineBar(r.steps.length ? scaledSteps(r.steps, r.repeat, RT.bpmBase) : [], '.rt-bar-mini');
      heads.set(r.id, bar);
      return h('div.god-item.rt-item' + (on ? '.playing' : ''),
        h('div.god-item-name', h('strong', rname(r)), r.builtin ? null : h('small.muted', t('god.rhythm.own')), bar.el),
        h('div.god-item-actions',
          h('button.btn.god-act', {type: 'button', 'aria-label': t('god.load') + ': ' + rname(r), onclick: () => {
            steps = r.steps.map(x => [...x]); repeat = r.repeat; draw();
          }}, icon('edit', 22)),
          on ? h('button.btn.god-act.rt-stop', {type: 'button', 'aria-label': t('god.rhythm.stop') + ': ' + rname(r),
            onclick: () => call('/api/god/rhythm/stop', {}).catch(() => {})}, icon('stop', 22))
            : h('button.btn.btn-blue.god-act', {type: 'button', 'aria-label': t('god.play') + ': ' + rname(r),
              onclick: () => playSteps({rhythm_id: r.id})}, icon('play', 22)),
          r.builtin ? null : h('button.btn.god-act', {type: 'button', 'aria-label': t('god.delete') + ': ' + r.name, onclick: async () => {
            if (!(await confirmDialog(t('god.rhythm.deleteConfirm', {name: r.name}), {danger: true, ok: t('god.delete')}))) return;
            try { await call(`/api/god/rhythms/${encodeURIComponent(r.id)}`, undefined, {method: 'DELETE'}); await reload(); } catch { /* toast */ }
          }}, icon('trash', 22))));
    }));
  }

  const stopAll = h('button.btn.btn-large.rt-stopall', {type: 'button', hidden: true, onclick: () => call('/api/god/rhythm/stop', {}).catch(() => {})},
    icon('stop', 24), h('span', t('god.rhythm.stopAll')));
  const el = h('section.card.god-rhythms', {'aria-label': t('god.rhythm.title')},
    h('div.rt-top', h('h2', t('god.rhythm.title')), status, stopAll),
    h('p.muted.small', t('god.rhythm.note', {s: RT.maxTotal, pause: 3})),
    txNote,
    h('div.rt-cols', h('div.rt-listcol', listBody), editor));

  let lastKey = '';
  function update(s) {
    const r = s?.god?.rhythm;
    txNote.hidden = !!s?.link?.tx_enabled;
    const active = !!r?.active;
    stopAll.hidden = !active;
    status.hidden = !active && !(r?.cooldown_s > 0);
    status.textContent = active ? t('god.rhythm.playing', {name: r.name}) : (r?.cooldown_s > 0 ? t('god.rhythm.cooldown', {s: Math.ceil(r.cooldown_s)}) : '');
    const k = JSON.stringify([active, r?.playing?.id ?? null]);
    if (k !== lastKey) { lastKey = k; drawList(); }
    const f = active && r.total_s ? r.elapsed_s / r.total_s : null;
    for (const [id, bar] of heads) bar.setHead(active && r.playing?.id === id ? f : null);
    if (active && r.playing?.kind === 'live' && !stopAudio) barOf?.setHead(f); else if (!stopAudio) barOf?.setHead(null);
  }
  draw();
  return {el, update, drawList, destroy: stopPreview};
}

export const godPage = adminOnly({
  async mount(view) {
    let buf = emptyFrame();
    let sel = ORDER[0];
    let info = null;          // GET /api/god
    let tab = 'templates';
    let live = false;         // an animation plays: the board follows the engine's frame (preview, also with TX off)

    const board = godBoard({
      onCell: key => { if (live) { buf = copyFrame(state?.god?.frame); live = false; } sel = key; draw(); },
      onLamp: key => { if (live) { buf = copyFrame(state?.god?.frame); live = false; } buf.lamps[key] = !buf.lamps[key]; draw(); },
    });
    const setDigit = v => {
      if (live) { buf = copyFrame(state?.god?.frame); live = false; }
      buf.digits[sel] = v;
      sel = ORDER[(ORDER.indexOf(sel) + 1) % ORDER.length];   // move on, as typing
      draw();
    };
    const picker = h('div.god-picker', {role: 'group', 'aria-label': t('god.picker')},
      ...[1, 2, 3, 4, 5, 6, 7, 8, 9, 0].map(d => h('button.btn.god-key', {type: 'button', onclick: () => setDigit(d)}, String(d))),
      h('button.btn.god-key.god-key-blank', {type: 'button', onclick: () => setDigit(null)}, t('god.blank')));

    const banner = h('div.god-banner', {role: 'status', hidden: true}, icon('board', 26), h('span', t('god.banner')));
    const txNote = h('p.god-tx', {hidden: true}, t('god.txOff'));
    const liveNote = h('span.chip.god-livechip', {hidden: true});

    const call = async (path, body, opts = {}) => {
      try {
        const r = await api(path, body, {allow: [404, 409, 422], ...opts});
        if (r && r.god) setState(r);
        return r;
      } catch (e) {
        if (e instanceof ApiError && [404, 409, 422].includes(e.status)) toast(errText(e), 'bad');
        throw e;
      }
    };
    const send = () => call('/api/god/play', {template: buf}).then(() => toast(t('god.sent'))).catch(() => {});
    const exit = async () => {
      await call('/api/god/stop', {}).catch(() => {});
      ui.navigate('#admin');
    };
    const saveAs = () => openDialog({
      title: t('god.saveTitle'),
      body: (el, close) => {
        const name = h('input.text-input', {type: 'text', maxlength: info?.name_max || 40, autocomplete: 'off', spellcheck: 'false', 'aria-label': t('god.name')});
        name.setAttribute('placeholder', t('god.namePh'));
        const go = h('button.btn.btn-large.btn-blue', {onclick: async () => {
          const n = name.value.trim();
          if (!n) { name.focus(); return; }
          try {
            await call('/api/god/templates', {name: n, ...buf});
            toast(t('god.saved', {name: n}));
            close();
            await load();
            tab = 'templates'; drawSide();
          } catch { /* toast shown */ }
        }}, icon('check', 22), h('span', t('common.save')));
        el.append(h('div.god-save', h('label.field-label', t('god.name')), name,
          h('div.card-actions', h('button.btn.btn-large', {onclick: () => close()}, t('common.cancel')), go)));
        setTimeout(() => name.focus(), 0);
      },
    });

    const tplName = tp => (tp.builtin ? t('god.tpl.' + tp.id) : tp.name);
    const sideBody = h('div.god-side-body');
    const segs = ['templates', 'animations'].map(k => h('button.btn.seg', {type: 'button', onclick: () => { tab = k; drawSide(); }}, t('god.' + k)));
    function drawSide() {
      segs.forEach((b, i) => b.classList.toggle('selected', ['templates', 'animations'][i] === tab));
      if (!info) { sideBody.replaceChildren(h('p.muted', t('god.loading'))); return; }
      const playing = state?.god?.playing;
      if (tab === 'templates') {
        sideBody.replaceChildren(...info.templates.map(tp => h('div.god-item' + (playing?.kind === 'template' && playing.id === tp.id ? '.playing' : ''),
          h('div.god-item-name', h('strong', tplName(tp)), tp.builtin ? h('small.muted', tp.live ? t('god.liveTpl') : t('god.builtin')) : null),
          h('div.god-item-actions',
            h('button.btn.god-act', {type: 'button', 'aria-label': t('god.load') + ': ' + tplName(tp), onclick: () => {
              buf = copyFrame(tp.frame); live = false; sel = ORDER[0]; draw();
            }}, icon('edit', 22)),
            h('button.btn.btn-blue.god-act', {type: 'button', 'aria-label': t('god.play') + ': ' + tplName(tp), onclick: async () => {
              try { await call('/api/god/play', {template_id: tp.id}); if (!tp.live) { buf = copyFrame(tp.frame); live = false; draw(); } } catch { /* toast */ }
            }}, icon('play', 22)),
            tp.builtin ? null : h('button.btn.god-act', {type: 'button', 'aria-label': t('god.delete') + ': ' + tp.name, onclick: async () => {
              if (!(await confirmDialog(t('god.deleteConfirm', {name: tp.name}), {danger: true, ok: t('god.delete')}))) return;
              try { await call(`/api/god/templates/${encodeURIComponent(tp.id)}`, undefined, {method: 'DELETE'}); await load(); } catch { /* toast */ }
            }}, icon('trash', 22))))));
        if (!info.templates.some(tp => !tp.builtin)) sideBody.append(h('p.muted.small', t('god.noUser')));
      } else {
        const playingAnim = playing?.kind === 'animation' ? playing.id : null;
        sideBody.replaceChildren(
          h('div.god-anims', ...info.animations.map(a => h('button.btn.btn-large.god-anim' + (a.id === playingAnim ? '.selected' : ''), {type: 'button', onclick: () => {
            call('/api/god/play', {animation_id: a.id}).then(() => { live = true; draw(); }).catch(() => {});
          }}, icon('play', 22), h('span', t('god.anim.' + a.id)), h('small.muted', t('god.fps', {fps: Math.round(10 / a.frame_s) / 10}))))),
          h('button.btn.btn-large.god-anim-stop', {type: 'button', disabled: !playingAnim, onclick: () => {
            // stop the animation, keep god mode: the board holds the frame shown at that moment
            const f = copyFrame(state?.god?.frame);
            call('/api/god/play', {template: f}).then(() => { buf = f; live = false; draw(); }).catch(() => {});
          }}, icon('stop', 22), h('span', t('god.animStop'))),
          h('p.muted.small', t('god.rateNote', {fps: Math.round(10 / (info.min_frame_s || 0.1)) / 10})));
      }
    }

    function draw() {
      const g = state?.god;
      live = live && !!g?.animation;
      board.render(live ? copyFrame(g.frame) : buf, live ? null : sel, live);
      liveNote.hidden = !live;
      liveNote.textContent = live ? t('god.previewAnim', {name: t('god.anim.' + g.playing.id)}) : '';
    }

    async function load() {
      try { info = await api('/api/god'); } catch { info = null; }
      drawSide();
      rhythms.drawList();
    }
    const rhythms = rhythmSection({getInfo: () => info, getState: () => state, call, reload: () => load()});

    view.append(h('div.page.page-scroll.page-god',
      h('header.page-head',
        h('button.btn', {type: 'button', onclick: () => ui.navigate('#admin'), 'aria-label': t('common.back')}, icon('back')),
        h('h1', t('god.title')),
        liveNote,
        h('button.btn.btn-large.btn-danger.btn-end.god-exit', {type: 'button', onclick: exit}, icon('stop', 24), h('span', t('common.end')))),
      banner, txNote,
      h('div.god-cols',
        h('section.card.god-editor',
          board.el,
          picker,
          h('div.god-actions',
            h('button.btn.btn-large.btn-blue', {type: 'button', onclick: send}, icon('send', 24), h('span', t('god.send'))),
            h('button.btn.btn-large', {type: 'button', onclick: saveAs}, icon('download', 24), h('span', t('god.saveAs'))),
            h('button.btn.btn-large', {type: 'button', onclick: () => { buf = emptyFrame(); live = false; sel = ORDER[0]; draw(); }}, icon('trash', 24), h('span', t('god.clear'))))),
        h('section.card.god-side', h('div.seg-row', ...segs), sideBody)),
      rhythms.el));

    let lastPlaying = '';
    function update(s) {
      if (!s) return;
      const g = s.god || {};
      banner.hidden = !g.active;
      txNote.hidden = !!s.link?.tx_enabled;
      if (g.animation && !live && JSON.stringify(g.playing) !== lastPlaying) live = true;   // started elsewhere
      const key = JSON.stringify(g.playing || null);
      if (key !== lastPlaying) { lastPlaying = key; drawSide(); }
      draw();
      rhythms.update(s);
    }
    if (state?.god?.animation) live = true;
    draw();
    await load();
    return {update};
  },
});
