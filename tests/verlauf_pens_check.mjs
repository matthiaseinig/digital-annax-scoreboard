// node verlauf_pens_check.mjs: the running penalty slots of the Verlauf clock column (penaltySlots in
// stadionuhr/web/panel/verlauf.js) for a few states, with the panel modules it imports
// stubbed (no DOM). Prints JSON for tests/test_history.py.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const panel = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'stadionuhr', 'web', 'panel');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'verlauf-pens-check-'));
process.on('exit', () => fs.rmSync(dir, {recursive: true, force: true}));   // also when a check throws
const core = fs.readFileSync(path.join(panel, 'core.js'), 'utf-8');
const mmss = core.slice(core.indexOf('export function mmss('), core.indexOf('\n}\n', core.indexOf('export function mmss(')) + 3);
fs.writeFileSync(path.join(dir, 'core.js'), `${mmss}
export const api = async () => ({}); export const confirmDialog = async () => true; export const h = () => ({});
export const openDialog = () => {}; export const setState = () => {}; export let state = null; export const t = k => k;
export const teamName = s => ({home: 'Heim', guest: 'Gast'})[s]; export const toast = () => {};`);
fs.writeFileSync(path.join(dir, 'dialogs.js'), 'export const clockDialog = () => {}; export const paintClockKey = () => {}; export const penaltyDialog = () => {}; export const toggleClock = () => {};');
fs.writeFileSync(path.join(dir, 'game.js'), 'export const hornButton = () => ({});');
fs.writeFileSync(path.join(dir, 'goalie.js'), 'export const goalieButton = () => ({el: {}, update() {}});');
fs.writeFileSync(path.join(dir, 'multifield.js'), 'export const markGameKey = el => el;');
fs.writeFileSync(path.join(dir, 'timeout-undo.js'), 'export const timeoutUndoHold = () => ({stop() {}});');
fs.writeFileSync(path.join(dir, 'testmode.js'), 'export const markTestLocked = el => el; export const testBlocks = () => false; export const testActive = () => false;');
fs.writeFileSync(path.join(dir, 'icons.js'), 'export const icon = () => ({});');
fs.writeFileSync(path.join(dir, 'scorer.js'), 'export const scorerSheet = () => {};');
fs.writeFileSync(path.join(dir, 'pbp.js'), 'export const goalieWhat = () => ""; export const pbpList = () => ({el: {classList: {add() {}}}, set() {}, setNewestFirst() {}});');
fs.writeFileSync(path.join(dir, 'penalties.js'), 'export const penaltyEditDialog = () => {}; export const endPeriodQuestion = () => ""; export const nextPeriodQuestion = () => null;');
fs.copyFileSync(path.join(panel, 'livetime.js'), path.join(dir, 'livetime.js'));      // it imports nothing (#423)
fs.copyFileSync(path.join(panel, 'verlauf.js'), path.join(dir, 'verlauf.js'));
const {penaltySlots} = await import(pathToFileURL(path.join(dir, 'verlauf.js')).href);
const team = (short, pens) => ({short, penalties: pens});
const pen = (number, remaining, hold = false) => ({number, remaining, length: 120, hold});
const free = {number: null, remaining: 0, length: 0, hold: false};
const out = {
  none: penaltySlots({home: team('NORD', [free, free]), guest: team('', [free, free])}),
  running: penaltySlots({home: team('NORD', [pen(7, 72.2), free]), guest: team('ECS', [pen(44, 45, true), pen(null, 120)])}),
  missing: penaltySlots({home: team('NORD', undefined), guest: team('ECS', [])}),
};
fs.rmSync(dir, {recursive: true, force: true});
console.log(JSON.stringify(out));
