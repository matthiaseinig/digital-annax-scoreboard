// node ho_sheet_check.mjs: the linked hockey-online sheet (stadionuhr/web/panel/ho.js) under a small DOM stand-in whose
// append/replaceChildren turn every non-node into a text node, as the browser does (null becomes the text "null").
// Prints the text nodes that read "null", "undefined" or "false" for a real and a test game (tests/test_ho_api.py).
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const panel = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'stadionuhr', 'web', 'panel');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ho-sheet-check-'));
process.on('exit', () => fs.rmSync(dir, {recursive: true, force: true}));   // also when a check throws

class Text { constructor(s) { this.text = s; } }
class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.dataset = {}; this.style = {}; this.hidden = false; this.className = ''; }
  append(...c) { for (const x of c) this.children.push(x instanceof El || x instanceof Text ? x : new Text(String(x))); }
  replaceChildren(...c) { this.children = []; this.append(...c); }
  set textContent(v) { this.children = [new Text(String(v))]; }
  addEventListener() {}
  setAttribute(k, v) { this.attrs[k] = v; }
  hasAttribute(k) { return k in this.attrs; }
  closest() { return this; }
  get classList() { return {toggle() {}, add() {}, remove() {}}; }
}
globalThis.document = {createElement: tag => new El(tag), createTextNode: s => new Text(s)};
globalThis.Node = El;
globalThis.localStorage = {getItem: () => null, setItem() {}};

const core = fs.readFileSync(path.join(panel, 'core.js'), 'utf-8');
const hSrc = core.slice(core.indexOf('export function h('), core.indexOf('\n}\n', core.indexOf('export function h(')) + 3);
let listener = null;
fs.writeFileSync(path.join(dir, 'core.js'), `${hSrc}
export let state = null;
export const api = async p => { (globalThis.__calls ||= []).push(p); return p === '/api/ho/relay/status' ? (globalThis.__relay || {}) : {}; }; export const confirmDialog = async () => true; export const setState = () => {}; export const gameLine = () => ''; export const storedAtStake = async () => null;
export const lang = 'de'; export const isOperator = () => true; export const t = k => k; export const toast = () => {}; export const ui = {navigate() {}}; export const teamName = s => s; export const txt = s => s;
export const onState = fn => { globalThis.__paint = fn; return () => {}; };
export const openDialog = ({body}) => { const el = document.createElement('div'); globalThis.__sheet = el; body(el, () => {}); };
export function switchRow(label, checked, onChange, hint) {
  const input = h('input.switch-input', {type: 'checkbox'});
  return {el: h('label.switch-row', input, h('span', label), hint ? h('small', hint) : null), input};
}`);
fs.writeFileSync(path.join(dir, 'light.js'), 'export const errText = e => String(e);');
fs.writeFileSync(path.join(dir, 'cup.js'), 'export const cupName = s => s; export const fetchCup = async () => null;');   // ho.js imports the cup page since #549
fs.writeFileSync(path.join(dir, 'icons.js'), "export const icon = () => document.createElement('span');");   // testgame.js draws a stop icon (#48)
for (const f of ['ho.js', 'testgame.js', 'ho-relay-card.js', 'ho-fields-card.js', 'fields-math.js', 'code-boxes.js', 'ho-offer.js']) fs.copyFileSync(path.join(panel, f), path.join(dir, f));
const ho = await import(pathToFileURL(path.join(dir, 'ho.js')).href);

const team = {name: 'EV Nordstadt', crest: true, players: 18, goalies: 2};
const base = {linked: true, reachable: true, live: true, teams: {home: team, guest: {...team, name: 'EC Südhafen'}}, time: '19:30'};
const bad = [];
const walk = (n, where) => {
  if (n instanceof Text) { if (['null', 'undefined', 'false'].includes(n.text)) bad.push(`${where}: "${n.text}"`); return; }
  n.children.forEach(c => walk(c, where));
};
ho.hoSheet();
for (const [name, h] of [['real', {...base, test: null}], ['test', {...base, test: 'manual-test'}],
                          ['crest error', {...base, test: null, crest_error: 'Wappen nicht geladen: x'}]]) {
  globalThis.__paint({ho: h, journal: {test: h.test}, board_mute: false});
  walk(globalThis.__sheet, name);
}
const whileLinked = (globalThis.__calls || []).filter(p => p.startsWith('/api/ho/games')).length;   // never fetched while linked
globalThis.__paint({ho: {linked: false}, journal: {test: null}, board_mute: false});
globalThis.__paint({ho: {linked: false}, journal: {test: null}, board_mute: false});
await new Promise(r => setTimeout(r, 20));
const unlinked = (globalThis.__calls || []).filter(p => p.startsWith('/api/ho/games')).length;          // once, after the unlink
// the relay section: every status of the link names its word and renders without "null" text
const card = await import(pathToFileURL(path.join(dir, 'ho-relay-card.js')).href);
const sec = card.relaySection();
const wordOf = n => n instanceof Text ? [n.text] : n.children.flatMap(wordOf);
const relay = {};
for (const st of [{}, {paired: false, state: 'unpaired'}, {paired: true, state: 'online', pending: 2}, {paired: true, state: 'connecting', pending: 0},
                  {paired: true, state: 'offline', pending: 1}, {paired: true, state: 'ending', pending: 0},
                  {paired: true, state: 'wrong_link', pending: 0}, {paired: true, state: 'ended'}]) {
  sec.show(st);
  walk(sec.el, 'relay ' + (st.state || 'empty'));
  relay[st.state || 'empty'] = wordOf(sec.el).filter(x => x.startsWith('horelay.card.') && x !== 'horelay.card.title' && !['pair', 'unpair', 'hint', 'code'].some(k => x === 'horelay.card.' + k)).join(',');
}
globalThis.__paint({ho: {linked: false}, journal: {test: null}, board_mute: false});     // the sheet reads the status once
await new Promise(r => setTimeout(r, 20));
const relayReads = (globalThis.__calls || []).filter(p => p === '/api/ho/relay/status').length;
fs.rmSync(dir, {recursive: true, force: true});
console.log(JSON.stringify({bad, whileLinked, unlinked, relayReads, relay}));
