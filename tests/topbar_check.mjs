// node topbar_check.mjs [panel dir]: the top bar's controls (topbar.js) under node with stubbed neighbours. A viewer gets no controls and
// so no /api/light/hall poll; an operator gets them once; dropping the role removes them and stops the poll. Also the route rule of the
// volume call's mode tag (volume-math.js volumeOptions, docs/SPEC.md 4.9).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const panel = process.argv[2] || path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'stadionuhr', 'web', 'panel');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'su-topbar-'));
const w = (n, s) => fs.writeFileSync(path.join(dir, n), s);
w('core.js', "export const ui = {}; export const t = k => k; export const state = null; export const h = () => ({hidden: false, classList: {toggle() {}}, setAttribute() {}, replaceChildren() {}, remove() { globalThis.__calls.push('play-removed'); }});");
w('icons.js', 'export const icon = () => ({});');
w('shutdown.js', "export const shutdownButton = () => { (globalThis.__calls ||= []).push('off'); return {remove() { globalThis.__calls.push('off-removed'); }}; };");
w('game.js', "export const hornButton = o => { (globalThis.__calls ||= []).push('horn'); return {remove() { globalThis.__calls.push('horn-removed'); }}; };");
w('hall.js', `export const hallButton = o => { (globalThis.__calls ||= []).push('hall'); globalThis.__hallOpts = o;
  return {el: {remove() { globalThis.__calls.push('hall-removed'); }}, update() { globalThis.__calls.push('hall-update'); }, setStatus() {}, destroy() { globalThis.__calls.push('hall-destroy'); }}; };`);
w('sound.js', 'export const masterVolume = () => {};');
w('player.js', 'export const playerButton = () => ({pause: false, disabled: false}); export const playerToggle = async () => {}; export const playLabel = () => \'Play\';');
w('volume-button.js', "export const volumeButton = () => ({el: {hidden: false, remove() {}}, set() {}, close() {}, destroy() {}});");
fs.copyFileSync(path.join(panel, 'topbar.js'), path.join(dir, 'topbar.js'));
for (const f of ['volume-math.js']) fs.copyFileSync(path.join(panel, f), path.join(dir, f));
try {
  const {createTopbar} = await import(pathToFileURL(path.join(dir, 'topbar.js')).href);
  const {volumeOptions, volumeIcon} = await import(pathToFileURL(path.join(dir, 'volume-math.js')).href);
  const calls = (globalThis.__calls = []);
  const clockEl = {before() {}, after() {}};
  let route = 'game';
  const bar = createTopbar({clockEl, getRoute: () => route});
  const st = {sound: {volume: {master: 0.5}}, hall_light: {configured: true, state: 'off'}};
  bar.sync(false, st); bar.update(st);
  assert.deepEqual(calls, [], 'a viewer gets no controls, so nothing polls the hall light');
  bar.sync(true, st); bar.sync(true, st);
  assert.equal(calls.filter(c => c === 'hall').length, 1, 'mounted once');
  assert.ok(calls.includes('hall-update'));
  assert.equal(globalThis.__hallOpts.compact, true);
  assert.equal(globalThis.__hallOpts.confirmOff, true, 'the top bar asks before the hall light goes off');
  assert.ok(calls.includes('off'), 'the shutdown button is part of the bar');
  // a changed key (admin unlock, expiry, language) builds the controls again: the shutdown permission and the labels are read anew
  bar.sync(true, st, 'operator|null|de'); calls.length = 0; bar.sync(true, st, 'operator|null|de');
  assert.equal(calls.filter(c => c === 'off').length, 0, 'the same key keeps the controls');
  bar.sync(true, st, 'admin|123|de');
  assert.equal(calls.filter(c => c === 'off').length, 1, 'a new role key builds the bar again');
  assert.ok(calls.includes('off-removed') && calls.includes('hall-destroy'), 'and removes the old controls');
  bar.sync(true, st, 'admin|123|en');
  assert.equal(calls.filter(c => c === 'off').length, 2, 'a language change builds it again');
  route = 'light';
  assert.equal(globalThis.__hallOpts.paused(), true, 'no own poll on the Licht page (it hands the status on)');
  route = 'game';
  assert.equal(globalThis.__hallOpts.paused(), false);
  bar.sync(false, st);
  assert.ok(calls.includes('hall-destroy') && calls.includes('hall-removed') && calls.includes('horn-removed') && calls.includes('play-removed') && calls.includes('off-removed'), 'role dropped: poll stopped, controls removed');
  calls.length = 0; bar.update(st);
  assert.deepEqual(calls, []);
  // the volume button's speaker: X at 0, one arc 1 to 33 %, two 34 to 66 %, three 67 to 100 % (owner decision 2026-11-27, issue #105)
  const icons = [[0, 'mute'], [1, 'volume1'], [20, 'volume1'], [33, 'volume1'], [34, 'volume2'], [50, 'volume2'], [66, 'volume2'], [67, 'volume3'], [90, 'volume3'], [100, 'volume3']];
  for (const [p, want] of icons) assert.equal(volumeIcon(p), want, `${p} %`);
  // the mode tag: pages outside a game save nothing under the last game mode
  for (const r of ['start', 'custom', 'mode', 'more', 'admin', 'admin/system', 'admin/light', 'board', 'eismeister']) assert.deepEqual(volumeOptions(r), {idle: true}, r);
  for (const r of ['game', 'penalties', 'light', 'disco', 'free', 'figure', 'training']) assert.deepEqual(volumeOptions(r), {}, r);
  assert.deepEqual(volumeOptions('sound'), {musik: true});
  // the volume button's label shows what the slider shows: a state push is ignored while a finger is down, and after the finger lifts
  // (or a key press) until the server echoes the value that was sent (the real volume.js and volume-math.js under a fake DOM)
  const vdir = fs.mkdtempSync(path.join(os.tmpdir(), 'su-volbtn-'));
  try {
    const vw = (n, src) => fs.writeFileSync(path.join(vdir, n), src);
    vw('core.js', `export function h(sel, attrs, ...kids) {
      const isAttrs = attrs && typeof attrs === 'object' && !attrs.sel;
      if (attrs && !isAttrs) kids.unshift(attrs);
      const el = {sel, at: {...(isAttrs ? attrs : {})}, kids: kids.filter(k => k && typeof k === 'object'), textContent: '', hidden: !!(isAttrs && attrs.hidden), ls: {},
        style: {setProperty() {}}, classList: {add() {}, remove() {}}, setAttribute(k, v) { this.at[k] = v; }, getAttribute(k) { return this.at[k] ?? null; },
        contains: () => false, getBoundingClientRect: () => ({left: 0, bottom: 0, width: 100}), setPointerCapture() {},
        addEventListener(t, f) { (this.ls[t] ||= []).push(f); }, replaceChildren(...c) { this.kids = c; }};
      return el;
    }`);
    vw('icons.js', "export const icon = () => ({});");
    for (const f of ['volume.js', 'volume-math.js', 'volume-button.js']) fs.copyFileSync(path.join(panel, f), path.join(vdir, f));
    const docLs = {};
    globalThis.document = {addEventListener: (t, f) => { (docLs[t] ||= []).push(f); }, removeEventListener() {}};
    globalThis.innerWidth = 800;
    globalThis.innerHeight = 480;                       // volume-button.js place(): under the button, or above it in a low window
    const {volumeButton} = await import(pathToFileURL(path.join(vdir, 'volume-button.js')).href);
    const sent = [];
    const vb = volumeButton({label: 'Lautstaerke', value: 0.5, onInput: v => sent.push(v)});
    const [btn, pop] = vb.el.kids;
    const slider = pop.kids[0];
    const body = slider.kids[0];
    const pct = () => btn.kids[1].textContent;
    const wait = ms => new Promise(r => setTimeout(r, ms));
    assert.equal(pct(), '50%');
    vb.set(0.7);
    assert.equal(pct(), '70%', 'a state push moves the label while nobody touches the slider');
    btn.ls.click[0]();                                  // open the popover
    body.ls.pointerdown[0]({clientX: 80, pointerId: 1, preventDefault() {}});   // a finger lands at 80 %
    assert.equal(slider.getAttribute('aria-valuenow'), '80');
    vb.set(0.2);
    assert.equal(pct(), '80%', 'no label update from a state push while the finger is down');
    body.ls.pointerup[0]();                             // finger lifted before the value is sent
    vb.set(0.5);
    assert.equal(pct(), '80%', 'a stale push after the lift is ignored until the echo (the slider holds 80 too)');
    assert.equal(slider.getAttribute('aria-valuenow'), '80');
    await wait(200);                                    // the debounce sends 0.8
    assert.deepEqual(sent, [0.8]);
    vb.set(0.5);
    assert.equal(pct(), '80%', 'still a stale push after the value was sent');
    vb.set(0.8);                                        // the echo
    vb.set(0.3);
    assert.equal(pct(), '30%', 'the label follows state pushes again after the echo');
    slider.ls.keydown[0]({key: 'ArrowLeft', preventDefault() {}});   // a key press: 30 -> 25
    assert.equal(slider.getAttribute('aria-valuenow'), '25');
    vb.set(0.9);
    assert.equal(pct(), '25%', 'a stale push after a key press is ignored until the echo');
    await wait(200);
    vb.set(0.25);
    vb.set(0.6);
    assert.equal(pct(), '60%');
    vb.destroy();
  } finally {
    fs.rmSync(vdir, {recursive: true, force: true});
  }
  console.log('ok');
} finally {
  fs.rmSync(dir, {recursive: true, force: true});
}
