// node scorer_check.mjs: the pure parts of panel/scorer.js (pad state machine, request body) without a DOM.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const src = fs.readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'stadionuhr', 'web', 'panel', 'scorer.js'), 'utf-8');
const from = src.indexOf('/** The pad');
const to = src.indexOf('/** The entry panel');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'scorer-check-'));
process.on('exit', () => fs.rmSync(dir, {recursive: true, force: true}));
fs.writeFileSync(path.join(dir, 'pure.mjs'), src.slice(from, to));
const {padKey, scorerBody} = await import(pathToFileURL(path.join(dir, 'pure.mjs')).href);

let f = {scorer: '', a1: '', a2: ''};
for (const k of ['1', '9', '4', '2']) f = padKey(f, 'scorer', k);          // a fourth digit is ignored
const typed = f.scorer;
f = padKey(f, 'scorer', 'back');
const back = f.scorer;
f = padKey(padKey(f, 'a1', '7'), 'a2', '7');
const out = {typed, back, bodyDup: scorerBody({scorer: '19', a1: '7', a2: '7'}), bodyAssistIsScorer: scorerBody({scorer: '7', a1: '7', a2: ''}),
  noScorer: scorerBody({scorer: '', a1: '5', a2: ''}), zero: scorerBody({scorer: '0', a1: '', a2: ''}),
  letters: padKey({scorer: '', a1: '', a2: ''}, 'scorer', 'x'), clearIgnored: padKey(f, 'a1', 'clear')};
console.log(JSON.stringify(out));
