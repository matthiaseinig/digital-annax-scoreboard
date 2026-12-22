// #452: the panel says when the relay refused entries of the game on the board for good: the chip (horelay.js), the row and the
// dot of a field (fields-math.js), both languages. No browser: horelay.js runs in node with core.js and ho.js replaced.
//   node tests/relay_lost_452_check.mjs        Exit code 1 on a failure.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const WEB = path.join(ROOT, 'stadionuhr/web');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'relay-lost-452-'));
try {
  fs.writeFileSync(path.join(dir, 'package.json'), '{"type": "module"}');
  for (const f of ['horelay.js', 'fields-math.js']) fs.copyFileSync(path.join(WEB, 'panel', f), path.join(dir, f));
  fs.writeFileSync(path.join(dir, 'ho.js'), 'export const hoSheet = () => {};');
  fs.writeFileSync(path.join(dir, 'core.js'), `let dict = {};
    export const use = d => { dict = d; };
    export const t = (key, p = {}) => { if (!(key in dict)) throw new Error('no text: ' + key); return dict[key].replace(/\\{(\\w+)\\}/g, (_, k) => p[k]); };
    export const api = null, h = null, isOperator = () => false, state = null;`);
  const {use} = await import(path.join(dir, 'core.js'));
  const {relayLine, fieldsLine} = await import(path.join(dir, 'horelay.js'));
  const {t} = await import(path.join(dir, 'core.js'));
  const t0 = f => t('horelay.fields.field', {f});
  const entry = (state, code = null) => ({state, code});
  const st = {state: 'online', peer: true, pending: 0, entries: [entry('applied'), entry('refused', 'epoch-old'), entry('refused', 'epoch-old'), entry('rejected', 'target')]};
  for (const [lang, missing, refused] of [['de', '! 2 fehlen im Spielbericht', '! 1 abgelehnt'], ['en', '! 2 missing on the scoresheet', '! 1 refused']]) {
    use(JSON.parse(fs.readFileSync(path.join(WEB, 'i18n', lang + '.json'), 'utf8')));
    const line = relayLine({...st, lost: 2});
    assert.equal(line.tone, 'bad');
    assert.ok(line.text.startsWith(`${missing} · `) && line.text.endsWith(refused), line.text);   // first: a cut line still says it
    assert.equal(line.lost, 2);
    const apart = relayLine({...st, lost: 2, apart: true});             // held apart across a takeover (#451, i2): both stay
    assert.ok(apart.text.startsWith(`${missing} · `) && apart.text.includes(t('horelay.apart')), apart.text);
    assert.deepEqual([apart.tone, apart.lost], ['bad', 2]);
    assert.ok(!relayLine({...st, entries: st.entries.slice(0, 1), lost: 0}).text.includes('!'));
    assert.ok(relayLine(st).text.endsWith(refused.replace('1', '3')), 'an older clock has no count');
    assert.ok(!relayLine({...st, lost: 2, refused: 0}).text.includes(refused), 'the clock\'s own count of the refused');
    const field = (f, lost) => ({field: f, paired: true, state: 'online', peer_mode: 'live', open_entries: 0, free: false, lost});
    const multi = fieldsLine({count: 2, fields: [field('A', 0), field('B', 2)]});
    assert.equal(multi.tone, 'bad');
    assert.deepEqual(multi.fields.map(f => f.tone), ['ok', 'bad']);
    assert.ok(multi.text.startsWith(`${t0('B')}: ${missing}, `), multi.text);                    // the field that misses first
    assert.deepEqual(multi.fields.map(f => f.lost), [0, 2]);
    assert.equal(fieldsLine({count: 2, fields: [field('A', 0), field('B', undefined)]}).tone, 'ok');
  }
} finally {
  fs.rmSync(dir, {recursive: true, force: true});
}
