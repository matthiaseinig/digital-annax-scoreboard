// Runs practiceProgress of stadionuhr/web/panel/testgame.js under node with a stubbed core.js and prints the number of
// steps done for scripted journals (tests/test_testgame.py). No DOM, no network.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const [src = fileURLToPath(new URL('../stadionuhr/web/panel/testgame.js', import.meta.url))] = process.argv.slice(2);
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'practice-check-'));
fs.writeFileSync(path.join(dir, 'core.js'), `export const api = async () => ({}); export const confirmDialog = async () => true;
export const h = () => ({}); export const setState = () => {}; export let state = null; export const switchRow = () => ({el: {}, input: {}});
export const t = k => k; export const toast = () => {}; export const ui = {navigate() {}};`);
fs.writeFileSync(path.join(dir, 'icons.js'), 'export const icon = () => ({});');
fs.copyFileSync(src, path.join(dir, 'testgame.js'));
const {practiceProgress} = await import(pathToFileURL(path.join(dir, 'testgame.js')).href);
let n = 0;
const e = (type, body = {}, extra = {}) => ({id: 'e' + (++n), type, body, period: 1, gs: 10 * n, ...extra});
const s = {journal: {test: 'practice'}, pregame: {active: false}};
const pen = e('penalty.start', {team: 'guest', number: 12, minutes: 2});
const full = [e('pregame.begin'), e('clock.run', {running: true}), e('clock.run', {running: false}), pen,
  e('clock.run', {running: true}), e('goal.mark', {team: 'home'}), e('goalie.change', {team: 'guest', action: 'empty'}),
  e('goalie.change', {team: 'guest', action: 'in', number: 1}), e('timeout', {team: 'home'}),
  {...e('row.correct', {gs: pen.gs + 1}), target: pen.id}, e('period.end', {period: 1}), e('period.start', {period: 2}, {period: 2})];
const out = {
  full: practiceProgress(full, s),
  wrongNumber: practiceProgress([...full.slice(0, 3), e('penalty.start', {team: 'guest', number: 13, minutes: 2}), ...full.slice(4)], s),
  pregame: practiceProgress([], {journal: {test: 'practice'}, pregame: {active: true, countdown: {state: 'ready'}}}),
  skipped: practiceProgress(full.slice(0, 3), s, new Set([3])),
};
fs.rmSync(dir, {recursive: true, force: true});
console.log(JSON.stringify(out));
