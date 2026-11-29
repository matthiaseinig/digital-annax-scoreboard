// Fit check of the printable guides (English and German twins) (docs/guides/*.html, issue #17): each renders to exactly 1 A4 page
// (page.pdf, format A4, preferCSSPageSize) and no text is smaller than 14 pt (computed font-size >= 18.67 px).
// Usage: NODE_PATH=<dir with node_modules/playwright> node tests/guides_fit.mjs [out-dir]
// The rendered PDFs go to out-dir (default: a fresh folder in the OS temp dir), never into the repo.
// Exit code 1 on a finding. Needs playwright and its chromium.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath, pathToFileURL} from 'node:url';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const MIN_PX = 14 * 96 / 72 - 0.01;     // 14 pt = 18.67 px
const GUIDES = ['zeitnehmer', 'punktrichter', 'zeitnehmer.de', 'punktrichter.de'];

let chromium;
try { ({chromium} = require('playwright')); } catch { ({chromium} = require(path.join(process.env.NODE_PATH || '', 'playwright'))); }
const out = process.argv[2] || fs.mkdtempSync(path.join(os.tmpdir(), 'guides-fit-'));
fs.mkdirSync(out, {recursive: true});

const browser = await chromium.launch();
let bad = 0;
try {
  for (const name of GUIDES) {
    const page = await browser.newPage();
    await page.goto(pathToFileURL(path.join(ROOT, 'docs', 'guides', name + '.html')).href);
    await page.emulateMedia({media: 'print'});
    const pdf = path.join(out, name + '.pdf');
    await page.pdf({path: pdf, format: 'A4', preferCSSPageSize: true, printBackground: true});
    const pages = (fs.readFileSync(pdf, 'latin1').match(/\/Type\s*\/Page[^s]/g) || []).length;
    const sizes = await page.evaluate(() => {
      const found = [];
      const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let n = walk.nextNode(); n; n = walk.nextNode()) {
        if (!n.textContent.trim()) continue;
        if (n.parentElement.getClientRects().length === 0) continue;     // display:none in print (the language switch)
        found.push(parseFloat(getComputedStyle(n.parentElement).fontSize));
      }
      return found;
    });
    const min = Math.min(...sizes);
    const steps = await page.evaluate(() => document.querySelectorAll('li').length);
    const ok = pages === 1 && min >= MIN_PX;
    if (!ok) bad++;
    console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}: ${pages} page(s), ${steps} steps, smallest text ${min.toFixed(2)} px = ${(min * 0.75).toFixed(2)} pt, ${pdf}`);
    await page.close();
  }
} finally { await browser.close(); }
process.exit(bad ? 1 : 0);
