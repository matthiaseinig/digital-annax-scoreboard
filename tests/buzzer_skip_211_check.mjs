// Runs penaltiesExpireInSkip of stadionuhr/web/panel/penalties.js under node with stubbed imports on the snapshots given on
// stdin (a JSON list) and prints the list of answers (tests/test_clock_exact_211_342.py). No DOM, no network.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const src = fs.readFileSync(process.argv[2], 'utf8');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'buzzer-skip-211-'));
try {
  for (const [, names, file] of src.matchAll(/^import \{([^}]+)\} from '\.\/([\w-]+\.js)';$/gm)) {
    fs.writeFileSync(path.join(dir, file), names.split(',').map(n => `export const ${n.trim().split(' ')[0]} = () => null;`).join('\n'));
  }
  fs.writeFileSync(path.join(dir, 'package.json'), '{"type": "module"}');
  fs.writeFileSync(path.join(dir, 'penalties.js'), src);
  const {penaltiesExpireInSkip} = await import(pathToFileURL(path.join(dir, 'penalties.js')).href);
  console.log(JSON.stringify(JSON.parse(fs.readFileSync(0, 'utf8')).map(penaltiesExpireInSkip)));
} finally {
  fs.rmSync(dir, {recursive: true, force: true});
}
