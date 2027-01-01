// Chromium against the Pi peer over localhost. Usage: node tests/remote_browser_check.mjs <port> <token> [pid-of-server]
// Needs the server running through tests/remote_runner.py. Exit code 0 = passed.
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");

const [port = "8096", token = "tok", ] = process.argv.slice(2);
const base = `http://127.0.0.1:${port}`;
const browser = await chromium.launch({ args: ["--no-sandbox"] });
const page = await browser.newPage();
page.on("console", (m) => process.env.VERBOSE && console.log("console:", m.text()));
const fail = async (msg) => { console.error("FAIL:", msg); await browser.close(); process.exit(1); };

// the server refuses a token in the query (apiguard.py): it is typed into the page, which sends it over the data channel
const open = async (p, t) => { await p.goto(`${base}/static/remote-test.html`); await p.fill("#token", t); await p.click("#connect"); };

await open(page, token);
try {
  await page.waitForFunction(() => window.remoteTest && window.remoteTest.ready, null, { timeout: 15000 });
} catch { await fail("no state message, status=" + await page.evaluate(() => document.body.dataset.status)); }
const first = await page.evaluate(() => window.remoteTest.lastState);
if (!first?.clock) await fail("state without clock");
console.log("state received, clock", first.clock.display, "running", first.clock.running);

await page.evaluate(() => window.remoteTest.cmd("start"));
await page.waitForFunction(() => window.remoteTest.lastState.clock.running === true, null, { timeout: 5000 }).catch(() => fail("start not reflected"));
await page.evaluate(() => window.remoteTest.cmd("stop"));
await page.waitForFunction(() => window.remoteTest.lastState.clock.running === false, null, { timeout: 5000 }).catch(() => fail("stop not reflected"));
const acks = await page.evaluate(() => window.remoteTest.acks);
if (acks.length < 2 || !acks.every((a) => a.ok)) await fail("acks " + JSON.stringify(acks));
console.log("start and stop acked, state followed");

await page.evaluate(() => window.remoteTest.pingMany(200));
const rtts = (await page.evaluate(() => window.remoteTest.rtts)).sort((a, b) => a - b);
const pct = (p) => rtts[Math.min(rtts.length - 1, Math.floor(rtts.length * p))].toFixed(2);
console.log(`RTT ms n=${rtts.length} min ${rtts[0].toFixed(2)} p50 ${pct(0.5)} p95 ${pct(0.95)} max ${rtts[rtts.length - 1].toFixed(2)}`);
if (rtts.length < 190) await fail("lost pongs");

// wrong token must be refused
const bad = await browser.newPage();
await open(bad, "wrong");
await bad.waitForFunction(() => document.body.dataset.status === "auth refused", null, { timeout: 10000 }).catch(() => fail("wrong token not refused"));
console.log("wrong token refused");
await browser.close();
console.log("PASS");
