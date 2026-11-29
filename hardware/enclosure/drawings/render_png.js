// SVG -> PNG mit Playwright (Groesse aus width/height der SVG). Aufruf: node render_png.js gehaeuse_v4.svg gehaeuse_v4.png
const { chromium } = require('/opt/node22/lib/node_modules/playwright');
const fs = require('fs'), path = require('path');
(async () => {
  const [svg, png] = process.argv.slice(2);
  const t = fs.readFileSync(svg, 'utf8');
  const w = parseInt(/<svg[^>]*\swidth="(\d+)"/.exec(t)[1]), h = parseInt(/<svg[^>]*\sheight="(\d+)"/.exec(t)[1]);
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: w, height: h } });
  await p.goto('file://' + path.resolve(svg)); await p.screenshot({ path: png }); await b.close();
})();
