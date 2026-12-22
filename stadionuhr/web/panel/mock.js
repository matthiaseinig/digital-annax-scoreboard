// DEV ONLY. Loaded by app.js only when the URL has ?mock=1. Fakes the endpoints that other lanes add
// (session, admin, remote, config, custom presets, autosave, signal assistant, own commands) and the
// {type:"lab"} WebSocket events, so the panel can be tried and screenshotted before they exist.
// Everything else (state, clock, score, penalties, presets, effects, captures, /ws) goes to the real server.
// URL options: role=viewer|operator|admin, lang=de|en, saved=0 (no autosave), pin=1234 (non-default PIN).
import {dispatchMessage, state as liveState} from './core.js';
import {installSoundMock} from './mock-sound.js';

const params = new URLSearchParams(location.search);
const realFetch = window.fetch.bind(window);
const now = () => Date.now() / 1000;

const db = {
  role: params.get('role') || 'operator',
  pin: params.get('pin') || '0000',
  adminUntil: params.get('role') === 'admin' ? now() + 600 : null,
  config: {language: params.get('lang') || 'de', default_preset: 'DEB_SENIOR', version: '0.3.0-dev (mock)', ip: '192.168.178.42:8080', tx_enabled: false},
  custom: [{key: 'CUSTOM_1', label: 'Hobbyliga 3×15', periods: 3, period_minutes: 15, intermission_minutes: 5, running_time: false,
    timeouts_per_team: 1, timeout_seconds: 60, shift_horn: false, shift_interval_s: 60, count_down: false,
    horns: {period_end: true, intermission_end: true, timeout_end: true}}],
  saved: params.get('saved') === '0' ? null
    : {saved_at: now() - 420, preset: 'DEB_SENIOR', period: 2, clock: {display: '12:34'}, home: {score: 3}, guest: {score: 2}},
  devices: [
    {id: 'd1', name: 'iPhone (Zeitnehmer)', paired_at: now() - 3600, last_seen: now() - 12},
    {id: 'd2', name: 'Pixel 8', paired_at: now() - 86400, last_seen: now() - 4000},
  ],
  commands: [{id: 'c1', name: 'Hupe (gelernt)', line: 'xp', frames: ['a7 81 9d 81 9f 81 97 81 81 bf f9'], spacing_ms: 50, function: 'horn'},
    {id: 'c2', name: 'Werbung an', line: 'xp', frames: ['a7 81 81 81 81 81 81 81 81 bf f9', 'a7 81 83 81 81 81 81 81 81 bf f9'], spacing_ms: 120, function: null}],
  sessions: {},
  timers: {},
};

const T = (de, en) => ({de, en});
const CH = {
  zero: T('Alles auf 0', 'All zero'), none: T('Keine Änderung', 'No change'), dark: T('Anzeige dunkel', 'Display dark'),
  plus: T('Wert +1', 'Value +1'), minus: T('Wert −1', 'Value −1'), runs: T('Uhr läuft', 'Clock runs'), stops: T('Uhr steht', 'Clock stops'),
  horn: T('Hupe ertönt', 'Horn sounds'), blink: T('Blinkt', 'Blinks'),
};
const step = (id, de, en, ide, ien, choices) => ({id, title: T(de, en), instruction: T(ide, ien), choices: choices.map(c => CH[c])});
const PLANS = [
  {id: 'annax-xp280', controller: 'ANNAX XP 280', line: 'xp', title: T('ANNAX XP 280 (Uhr)', 'ANNAX XP 280 (clock)'), groups: [
    {id: 'basic', title: T('Grundfunktionen', 'Basics'), steps: [
      step('xp-t1', 'T1 Löschen', 'T1 Clear', 'Drücke T1 Löschen einmal.', 'Press T1 Clear once.', ['zero', 'none', 'dark']),
      step('xp-t2', 'T2 Sportart', 'T2 Sport', 'Drücke T2 Sportart einmal.', 'Press T2 Sport once.', ['blink', 'none'])]},
    {id: 'clock', title: T('Uhr', 'Clock'), steps: [
      step('xp-t15', 'T15 Start/Stop', 'T15 Start/Stop', 'Drücke T15 Start/Stop, warte 3 Sekunden, drücke T15 noch einmal.', 'Press T15 Start/Stop, wait 3 seconds, press T15 again.', ['runs', 'stops', 'none']),
      step('xp-t5', 'T5 Minuten', 'T5 Minutes', 'Drücke T5 Minuten einmal.', 'Press T5 Minutes once.', ['plus', 'minus', 'none']),
      step('xp-t6', 'T6 Sekunden', 'T6 Seconds', 'Drücke T6 Sekunden einmal.', 'Press T6 Seconds once.', ['plus', 'minus', 'none']),
      step('xp-t3', 'T3 Vor/Rück', 'T3 Up/Down', 'Drücke T3 Vor/Rück einmal.', 'Press T3 Up/Down once.', ['blink', 'none'])]},
    {id: 'score', title: T('Spielstand', 'Score'), steps: [
      step('xp-t13', 'T13 Ergebnis Heim', 'T13 Score home', 'Drücke T13 Ergebnis Heim einmal.', 'Press T13 Score home once.', ['plus', 'minus', 'none']),
      step('xp-t14', 'T14 Ergebnis Gast', 'T14 Score guest', 'Drücke T14 Ergebnis Gast einmal.', 'Press T14 Score guest once.', ['plus', 'minus', 'none'])]},
    {id: 'horn', title: T('Hupe', 'Horn'), steps: [
      step('xp-t7', 'T7 Hupe', 'T7 Horn', 'Halte T7 Hupe zwei Sekunden lang gedrückt.', 'Hold T7 Horn for two seconds.', ['horn', 'none'])]},
    {id: 'icehockey', title: T('Eishockey', 'Ice hockey'), steps: [
      step('xp-t9', 'T9 Auszeit Heim', 'T9 Timeout home', 'Drücke T9 Auszeit Heim einmal.', 'Press T9 Timeout home once.', ['runs', 'none']),
      step('xp-t10', 'T10 Spielabschnitt', 'T10 Period', 'Drücke T10 Spielabschnitt einmal.', 'Press T10 Period once.', ['plus', 'none'])]},
  ]},
  {id: 'annax-xd280', controller: 'ANNAX XD 280', line: 'xd', title: T('ANNAX XD 280 (Strafen)', 'ANNAX XD 280 (penalties)'), groups: [
    {id: 'pen', title: T('Strafen', 'Penalties'), steps: [
      step('xd-h2', 'Strafe Heim 2 min', 'Home penalty 2 min', 'Gib eine 2-Minuten-Strafe für Heim ein.', 'Enter a 2 minute penalty for home.', ['plus', 'none']),
      step('xd-g2', 'Strafe Gast 2 min', 'Guest penalty 2 min', 'Gib eine 2-Minuten-Strafe für Gast ein.', 'Enter a 2 minute penalty for guest.', ['plus', 'none'])]},
  ]},
  {id: 'other', controller: null, line: null, title: T('Anderes Gerät', 'Other device'), groups: []},
];

const FRAMES = [
  {hex: 'a7 81 9d 81 9f 81 97 81 81 bf f9', kind: 'score', fields: {home: 3, guest: 2}},
  {hex: 'b1 83 85 81 81 99 f9', kind: 'unknown', fields: {}},
  {hex: 'b1 83 85 81 83 99 f9', kind: 'unknown', fields: {}},
];

// one session in progress, so the assistant has something to resume
db.sessions.s1 = {id: 's1', plan_id: 'annax-xp280', line: 'xp', created_at: now() - 1800, custom_steps: [], steps: {
  'xp-t1': {status: 'done', count: 3, frames: FRAMES.slice(0, 3), observation: {choice: 'Alles auf 0', text: ''}, photos: ['IMG_1.jpg']},
  'xp-t2': {status: 'skipped'},
}};

function qrSvg() {
  // a QR-looking pattern for screenshots (not a real code)
  const n = 29, cells = [];
  let seed = 7;
  const rnd = () => (seed = (seed * 9301 + 49297) % 233280) / 233280;
  const finder = (x, y) => cells.push(`<path d="M${x} ${y}h7v7h-7zM${x + 1} ${y + 1}v5h5v-5zM${x + 2} ${y + 2}h3v3h-3z" fill-rule="evenodd"/>`);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const inF = (x < 8 && y < 8) || (x > n - 9 && y < 8) || (x < 8 && y > n - 9);
    if (!inF && rnd() > 0.52) cells.push(`<rect x="${x}" y="${y}" width="1" height="1"/>`);
  }
  finder(0, 0); finder(n - 7, 0); finder(0, n - 7);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-2 -2 ${n + 4} ${n + 4}" shape-rendering="crispEdges"><rect x="-2" y="-2" width="${n + 4}" height="${n + 4}" fill="#fff"/><g fill="#0b1d33">${cells.join('')}</g></svg>`;
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}
window.__panelMock = {qrUrl: qrSvg, notPanel: params.get('nopanel') === '1'};

const session = () => ({role: db.role, admin_until: db.role === 'admin' ? db.adminUntil : null, language: db.config.language, pin_is_default: db.pin === '0000'});
const realJson = async (path, body) => (await realFetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})).json();
const S = (status, json) => ({status, json});
const sessOr404 = sid => db.sessions[sid] || null;

const ROUTES = [
  ['GET', /^\/api\/session$/, () => session()],
  ['POST', /^\/api\/admin\/unlock$/, (m, b) => {
    if (db.role === 'viewer') return S(403, {detail: 'operator only'});
    if (b.pin !== db.pin) return S(403, {detail: 'wrong pin'});
    db.role = 'admin'; db.adminUntil = now() + 600; return session();
  }],
  ['POST', /^\/api\/admin\/lock$/, () => { if (db.role === 'admin') db.role = 'operator'; return session(); }],
  ['POST', /^\/api\/admin\/pin$/, (m, b) => { if (db.role !== 'admin') return S(401, {detail: 'admin only'}); db.pin = String(b.new); return {ok: true}; }],
  ['GET', /^\/api\/remote$/, () => (db.role === 'admin' ? {url: 'http://192.168.178.42:8080/r/7KQ2-9XHM', devices: db.devices} : S(401, {detail: 'admin only'}))],
  ['POST', /^\/api\/remote\/revoke$/, (m, b) => { db.devices = b.id ? db.devices.filter(d => d.id !== b.id) : []; return {ok: true}; }],
  ['GET', /^\/api\/system\/health$/, () => {
    if (db.role !== 'admin') return S(401, {detail: 'admin required'});
    const t = Number(params.get('temp') || 64.2), uv = params.get('uv') === '1';
    return {cpu_temp_c: t, load: [0.42, 0.37, 0.31], memory: {total_mb: 3796, available_mb: 2710}, disk: {total_mb: 29800, free_mb: 21400},
      uptime_s: 93784, throttled: {raw: uv ? '0x50005' : '0x0', now: {under_voltage: uv, freq_capped: false, throttled: false, soft_temp_limit: false},
        since_boot: {under_voltage: uv, freq_capped: false, throttled: false, soft_temp_limit: false}}};
  }],
  ['GET', /^\/api\/config$/, () => db.config],
  ['POST', /^\/api\/config$/, (m, b) => { Object.assign(db.config, b); return db.config; }],
  ['GET', /^\/api\/presets\/custom$/, () => db.custom],
  ['POST', /^\/api\/presets\/custom$/, (m, b) => {
    const key = b.key || 'CUSTOM_' + (db.custom.length + 1) + '_' + Math.floor(Math.random() * 1000);
    const p = {...b, key};
    db.custom = db.custom.filter(c => c.key !== key).concat(p);
    return p;
  }],
  ['DELETE', /^\/api\/presets\/custom\/(.+)$/, m => { db.custom = db.custom.filter(c => c.key !== decodeURIComponent(m[1])); return {ok: true}; }],
  ['POST', /^\/api\/preset$/, async (m, b) => {
    const c = db.custom.find(x => x.key === b.key);
    if (!c) return undefined; // built-in: the real server
    const r = await realJson('/api/preset', {key: 'FRIENDLY', confirm: b.confirm});
    if (r.detail) return S(409, r);       // a game is on the board: the panel asks (#442)
    await realJson('/api/settings', {periods: c.periods, period_minutes: c.period_minutes, intermission_minutes: c.intermission_minutes,
      timeouts_per_team: c.timeouts_per_team, timeout_seconds: c.timeout_seconds});
    return realJson('/api/horns', {shift_enabled: c.shift_horn, shift_interval_s: c.shift_interval_s});
  }],
  ['GET', /^\/api\/game\/saved$/, () => db.saved],
  ['POST', /^\/api\/game\/restore$/, async () => {
    const g = db.saved;
    if (!g) return S(404, {detail: 'no autosave'});
    await realJson('/api/preset', {key: g.preset});
    await realJson('/api/score', {team: 'home', value: g.home.score});
    await realJson('/api/score', {team: 'guest', value: g.guest.score});
    await realJson('/api/period', {value: g.period});
    db.saved = null;
    return realJson('/api/clock', {display: g.clock.display});
  }],
  // signal assistant
  ['GET', /^\/api\/lab\/plans$/, () => PLANS],
  ['GET', /^\/api\/lab\/sessions$/, () => Object.values(db.sessions)],
  ['POST', /^\/api\/lab\/sessions$/, (m, b) => {
    const id = 's' + (Object.keys(db.sessions).length + 1);
    db.sessions[id] = {id, plan_id: b.plan_id, line: b.line, created_at: now(), steps: {}, custom_steps: []};
    return db.sessions[id];
  }],
  ['GET', /^\/api\/lab\/sessions\/([^/]+)$/, m => sessOr404(m[1]) || S(404, {detail: 'no session'})],
  ['POST', /^\/api\/lab\/sessions\/([^/]+)\/steps\/([^/]+)\/start$/, m => {
    const s = sessOr404(m[1]); if (!s) return S(404, {detail: 'no session'});
    const st = decodeURIComponent(m[2]);
    s.steps[st] = {...(s.steps[st] || {}), status: 'recording', count: 0, frames: []};
    clearInterval(db.timers.rec);
    db.timers.rec = setInterval(() => {
      s.steps[st].count += 1 + Math.floor(Math.random() * 3);
      dispatchMessage({type: 'lab', sid: s.id, step: st, count: s.steps[st].count});
    }, 350);
    return {ok: true};
  }],
  ['POST', /^\/api\/lab\/sessions\/([^/]+)\/steps\/([^/]+)\/stop$/, m => {
    const s = sessOr404(m[1]); if (!s) return S(404, {detail: 'no session'});
    clearInterval(db.timers.rec);
    const rec = s.steps[decodeURIComponent(m[2])];
    rec.status = 'recorded';
    rec.frames = Array.from({length: Math.min(rec.count, 6)}, (_, i) => FRAMES[i % FRAMES.length]);
    return {frames: rec.frames, count: rec.count};
  }],
  ['POST', /^\/api\/lab\/sessions\/([^/]+)\/steps\/([^/]+)\/observe$/, (m, b) => {
    const s = sessOr404(m[1]); const st = decodeURIComponent(m[2]);
    s.steps[st] = {...(s.steps[st] || {}), status: 'done', observation: b};
    return s.steps[st];
  }],
  ['POST', /^\/api\/lab\/sessions\/([^/]+)\/steps\/([^/]+)\/skip$/, m => {
    const s = sessOr404(m[1]); const st = decodeURIComponent(m[2]);
    s.steps[st] = {...(s.steps[st] || {}), status: 'skipped'};
    return s.steps[st];
  }],
  ['POST', /^\/api\/lab\/sessions\/([^/]+)\/steps\/([^/]+)\/photo$/, (m, b) => {
    const s = sessOr404(m[1]); const st = decodeURIComponent(m[2]);
    const rec = s.steps[st] = {...(s.steps[st] || {status: 'pending'})};
    rec.photos = [...(rec.photos || []), (b instanceof FormData && b.get('file')?.name) || 'photo.jpg'];
    return {ok: true};
  }],
  ['POST', /^\/api\/lab\/sessions\/([^/]+)\/custom-step$/, (m, b) => {
    const s = sessOr404(m[1]);
    const st = {id: 'custom-' + (s.custom_steps.length + 1), title: b.title, instruction: T('Drücke die Taste und beschreibe, was passiert.', 'Press the key and describe what happens.'), choices: [CH.none]};
    s.custom_steps.push(st);
    return st;
  }],
  // own commands
  ['GET', /^\/api\/commands$/, () => db.commands],
  ['POST', /^\/api\/commands$/, (m, b) => {
    const c = {...b, id: b.id || 'c' + (db.commands.length + 1)};
    db.commands = db.commands.filter(x => x.id !== c.id).concat(c);
    return c;
  }],
  ['POST', /^\/api\/commands\/from-step$/, (m, b) => {
    const rec = db.sessions[b.sid]?.steps[b.step];
    const c = {id: 'c' + (db.commands.length + 1), name: b.name, line: db.sessions[b.sid].line, frames: (rec?.frames || []).map(f => f.hex), spacing_ms: 50, function: null};
    db.commands.push(c);
    return c;
  }],
  ['DELETE', /^\/api\/commands\/([^/]+)$/, m => { db.commands = db.commands.filter(c => c.id !== m[1]); return {ok: true}; }],
  ['POST', /^\/api\/commands\/([^/]+)\/send$/, () => (db.config.tx_enabled ? {sent: true} : S(409, {detail: 'TX disabled'}))],
];


// ---- overtime, shootout and player names (contract of the backend lane; simulated on top of the real state) ----
// snapshot adds overtime {active, sudden_death, minutes, default_minutes}, shootout {active, home[], guest[], winner},
// tied; phase may be "final" or "shootout"; penalty entries carry "name".
let soundMock = null;
const sim = {ot: {active: false, sudden_death: true, minutes: 0, default_minutes: 5}, so: {active: false, order: [], winner: null}, ended: false};
const NAMES = {7: 'Müller', 12: 'Schmidt', 44: 'Bauer', 23: 'Weber', 9: 'Hofmann', 17: 'Kowalski'};
const soArr = k => sim.so.order.filter(a => a.team === k).map(a => a.scored);
function augment(s) {
  if (!s || typeof s !== 'object' || !s.clock || !s.home) return s;
  const o = structuredClone(s);
  for (const k of ['home', 'guest']) o[k].penalties.forEach(p => { if (p.remaining > 0 && NAMES[p.number]) p.name = NAMES[p.number]; });
  if (soundMock) o.sound = soundMock.snapshot();
  if (mf.clockRunning) o.clock = {...o.clock, running: true};     // dev/test: a running clock without a game
  o.multi_field = {on: mf.count > 1 && mfPaired() > 1, count: mf.count};
  if (!tmReal) o.test_mode = {active: tm.active};     // realtest=1: the real server's own
  o.overtime = {...sim.ot};
  o.shootout = {active: sim.so.active, home: soArr('home'), guest: soArr('guest'), winner: sim.so.winner};
  if (sim.so.active) o.phase = 'shootout';
  else if (sim.ot.active && s.phase === 'final') o.phase = 'game';
  o.tied = o.phase === 'final' && !sim.so.winner && o.home.score === o.guest.score;
  return o;
}
// ---- Testmodus (issue #223; contract: claude-notes/testmode-223-plan.md "API") ----
// URL: testmode=1 (already active), tmfail=1 (the next send answers an entry with ok false, HTTP 200), realtest=1 (no /api/test mock
// and no test_mode in the mocked state: the panel talks to the real backend). state().test_mode = {active}. Refusals are
// {"detail": {"code", "message"}}; a new send or a settings change ends a repeat; only the first repeat send is logged.
// GET /api/test, POST /api/test/{enter|leave|settings|send|stop}. enter refuses 409 clock_running while the clock runs; a send while
// inactive answers 409 test_mode_off; horn needs {"confirm": true} (400 confirm); the log is newest first, at most 50.
const tmReal = params.get('realtest') === '1';
const tm = {active: params.get('testmode') === '1', since: params.get('testmode') === '1' ? new Date().toISOString() : null, line: 'XP', baud: 19200, parity: 'N', repeating: false, log: [], fail: params.get('tmfail') === '1'};
const TM_BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200], TM_PARITIES = ['N', 'E', 'O'];
const tmState = () => ({active: tm.active, since: tm.since, line: tm.line, baud: tm.baud, parity: tm.parity, bauds: TM_BAUDS, parities: TM_PARITIES, lines: ['XP', 'XD'], repeating: tm.repeating, log: tm.log.slice(0, 50)});
const tmFail = (status, code, message) => S(status, {detail: {code, message}});
const tmEntry = (kind, hex, decoded) => {
  const bad = tm.fail;
  tm.fail = false;
  const e = {t: new Date().toISOString(), kind, line: tm.line, baud: tm.baud, parity: tm.parity, hex, decoded: decoded ?? null, ok: !bad, error: bad ? 'Schreibfehler: /dev/ttyUSB0 nicht erreichbar' : null};
  tm.log.unshift(e);
  tm.log.length = Math.min(tm.log.length, 50);
  return e;
};
window.__panelMock.tm = tm;
if (!tmReal) ROUTES.unshift(
  ['GET', /^\/api\/test$/, () => (db.role === 'admin' ? tmState() : S(401, {detail: 'admin only'}))],
  ['POST', /^\/api\/test\/enter$/, () => {
    if (db.role !== 'admin') return S(401, {detail: 'admin only'});
    if (mf.clockRunning || liveState?.clock?.running) return tmFail(409, 'clock_running', 'Die Uhr läuft.');
    if (!tm.active) Object.assign(tm, {active: true, since: new Date().toISOString(), repeating: false});
    return tmState();
  }],
  ['POST', /^\/api\/test\/leave$/, (m, b) => {
    if (db.role !== 'admin') return S(401, {detail: 'admin only'});
    if (b.confirm !== true) return tmFail(400, 'confirm', 'Bitte bestätigen.');
    Object.assign(tm, {active: false, since: null, repeating: false});
    return tmState();
  }],
  ['POST', /^\/api\/test\/settings$/, (m, b) => {
    if (!tm.active) return tmFail(409, 'test_mode_off', 'Der Testmodus ist aus.');
    if (b.line !== undefined && !['XP', 'XD'].includes(b.line)) return tmFail(400, 'bad_line', 'Unbekannte Leitung.');
    if (b.baud !== undefined && !TM_BAUDS.includes(b.baud)) return tmFail(400, 'bad_baud', 'Diese Baudrate gibt es nicht.');
    if (b.parity !== undefined && !TM_PARITIES.includes(b.parity)) return tmFail(400, 'bad_parity', 'Parität: N, E oder O.');
    tm.repeating = false;
    for (const k of ['line', 'baud', 'parity']) if (b[k] !== undefined) tm[k] = b[k];
    return tmState();
  }],
  ['POST', /^\/api\/test\/send$/, (m, b) => {
    if (!tm.active) return tmFail(409, 'test_mode_off', 'Der Testmodus ist aus.');
    let entry;
    tm.repeating = false;
    switch (b.kind) {
      case 'pattern': tm.repeating = b.repeat === true; entry = tmEntry('pattern', '02 31 38 38 38 38 03', 'Leitungstest-Muster'); break;
      case 'digits': if (typeof b.time !== 'string' || !/^\d\d:[0-5]\d$/.test(b.time)) return tmFail(400, 'bad_time', 'Zeit als MM:SS.'); entry = tmEntry('digits', '02 31 32 33 34 03', b.time); break;
      case 'segments': entry = tmEntry('segments', '02 38 38 38 38 03', '88:88'); break;
      case 'blank': entry = tmEntry('blank', '02 20 20 20 20 03', 'leer'); break;
      case 'score': if (![b.home, b.away].every(v => Number.isInteger(v) && v >= 0 && v <= 99)) return tmFail(400, 'bad_score', 'Stand 0 bis 99.'); entry = tmEntry('score', '02 53 03', `${b.home}:${b.away}`); break;
      case 'penalty': entry = tmEntry('penalty', '02 50 03', 'Strafzeit-Paar'); break;
      case 'hex': if (typeof b.hex !== 'string' || !/^(?:[0-9a-fA-F]{2}[\s,:-]*){1,64}$/.test(b.hex)) return tmFail(400, 'bad_hex', 'Ungültiges Hex.'); entry = tmEntry('hex', b.hex.toUpperCase(), null); break;
      case 'horn': if (b.confirm !== true) return tmFail(400, 'confirm', 'Bitte bestätigen.'); entry = tmEntry('horn', '02 48 03 02 68 03', 'Hupe kurz'); break;
      case 'board': {
        const cell = v => v === null || (Number.isInteger(v) && v >= 0 && v <= 9) || (typeof v === 'string' && v.length === 1 && v >= ' ' && v <= '~' && !'abefgh'.includes(v));
        const cells = [b.time, b.score, ...['home', 'guest'].flatMap(k => (b.pen?.[k] || []))].flat();
        if (!Array.isArray(b.time) || b.time.length !== 4 || !Array.isArray(b.score) || b.score.length !== 5 || !cells.every(cell)) return tmFail(400, 'bad_board', 'Ungültige Tafel.');
        if (cells.some(v => typeof v === 'string') && b.experimental !== true) return tmFail(400, 'experimental', 'Versuchszeichen brauchen experimental.');
        entry = tmEntry('board', '61 31 32 33 34 3f 3d 3f 3f 3f 3f 30 30 31 03', 'board'); break;
      }
      default: return tmFail(400, 'bad_kind', 'Unbekannte Art.');
    }
    return {entry, state: tmState()};
  }],
  ['POST', /^\/api\/test\/stop$/, () => { tm.repeating = false; return tmState(); }],
);

// ---- several fields (issue #217; contract: claude-notes/mf217-plan.md "Interface contract") ----
// URL: fields=1|2|3 (count), paired=AB (fields already paired). GET /api/ho/fields, POST /api/ho/fields/count and
// /{A|B|C}/pair|unpair; state().multi_field = {on: more than one field paired, count}. Codes are 8 Crockford characters.
const mfIso = (offsetS = 0) => new Date(Date.now() + offsetS * 1000).toISOString().replace(/\.\d+Z$/, '+00:00');   // the Pi's "since": ISO text, UTC, whole seconds
const mf = {count: Math.min(3, Math.max(1, Number(params.get('fields')) || 1)), max: 3, fields: ['A', 'B', 'C'].map(f => ({field: f, paired: false, state: 'unpaired', since: null, peer_mode: null, open_entries: 0, free: false}))};
for (const f of (params.get('paired') || '').toUpperCase()) {
  const row = mf.fields.find(x => x.field === f);
  if (row) Object.assign(row, {paired: true, state: 'online', since: mfIso(-600), peer_mode: 'pregame', free: false});
}
const mfLink = f => ({paired: f.paired, state: f.state, link: f.paired ? 'mock' : null, since: f.since, peer: f.paired ? true : null, peer_offline: false, mode: f.peer_mode, error: null,
  retry_in_s: null, ended: false, clock_sync: f.paired ? 'ok' : null, rtt_ms: null, anchor_rev: null, pending: 0, entries: []});   // HoRelay.status(), what the pair and unpair routes answer
const mfPaired = () => mf.fields.filter(f => f.paired).length;
const mfAnswer = () => ({count: mf.count, max: mf.max, multi: mfPaired() > 1, fields: mf.fields.slice(0, mf.count).map(f => ({...f}))});
const mfFail = (status, code, message) => S(status, {detail: {code, message}});
const mfField = m => mf.fields.find(f => f.field === m[1]);
window.__panelMock.mf = mf;
window.__panelMock.calls = [];
const realState = async () => augment(await (await realFetch('/api/state')).json());
window.__panelMock.sim = sim;
window.__panelMock.snd = soundMock;
const RealWS = window.WebSocket;
window.WebSocket = class extends RealWS {
  set onmessage(fn) {
    super.onmessage = fn ? ev => {
      try { const m = JSON.parse(ev.data); if (m.type === 'state') m.state = augment(m.state); fn({data: JSON.stringify(m)}); } catch { fn(ev); }
    } : fn;
  }
  get onmessage() { return super.onmessage; }
};
ROUTES.unshift(
  ['GET', /^\/api\/ho\/fields$/, () => mfAnswer()],
  ['POST', /^\/api\/ho\/fields\/count$/, (m, b) => {
    if (!Number.isInteger(b.count) || b.count < 1 || b.count > mf.max) return mfFail(422, 'bad_count', `Anzahl Felder: 1 bis ${mf.max}.`);
    if (b.count !== mf.count && (mf.clockRunning || liveState?.clock?.running)) return mfFail(409, 'clock_running', 'Die Anzahl Felder lässt sich nur bei gestoppter Uhr ändern.');
    mf.count = b.count;
    mf.fields.forEach((f, i) => { if (i >= b.count) Object.assign(f, {paired: false, state: 'unpaired', since: null, peer_mode: null, open_entries: 0, free: false}); });
    return mfAnswer();
  }],
  ['POST', /^\/api\/ho\/fields\/([ABC])\/pair$/, (m, b) => {
    const f = mfField(m);
    if (m[1] > 'ABC'[mf.count - 1]) return mfFail(409, 'field_off', `Feld ${m[1]} ist nicht eingestellt. Erst die Anzahl Felder erhöhen.`);
    if (typeof b.code !== 'string' || !/^[0-9A-HJKMNP-TV-Z]{8}$/.test(b.code)) return mfFail(422, 'bad_code', 'Der Code hat 8 Zeichen (Buchstaben und Ziffern), z. B. 7KQ2-M9XD.');
    if (f.paired) return mfFail(409, 'already_paired', 'Die Stadionuhr ist schon verbunden. Erst trennen.');
    Object.assign(f, {paired: true, state: 'online', since: mfIso(), peer_mode: 'preparation', free: false});
    return mfLink(f);
  }],
  ['POST', /^\/api\/ho\/fields\/([ABC])\/unpair$/, m => {
    const f = mfField(m);
    Object.assign(f, {paired: false, state: 'unpaired', since: null, peer_mode: null, open_entries: 0, free: false});
    return {...mfLink(f), end_confirmed: false, end_pending: false};
  }],
  ['POST', /^\/api\/game\/overtime$/, async (m, b) => {
    sim.ot = {...sim.ot, active: true, minutes: b.minutes, sudden_death: !!b.sudden_death};
    await realJson('/api/clock', {display: String(b.minutes).padStart(2, '0') + ':00', count_down: true}).catch(() => {});
    return realState();
  }],
  ['POST', /^\/api\/game\/shootout$/, async () => { sim.so = {active: true, order: [], winner: null}; return realState(); }],
  ['POST', /^\/api\/shootout\/attempt$/, async (m, b) => { sim.so.order.push({team: b.team, scored: !!b.scored}); return realState(); }],
  ['POST', /^\/api\/shootout\/undo$/, async () => { sim.so.order.pop(); return realState(); }],
  ['POST', /^\/api\/shootout\/finish$/, async (m, b) => { sim.so.active = false; sim.so.winner = b.winner; return realState(); }],
  ['POST', /^\/api\/game\/end$/, async () => { sim.ended = true; sim.so = {active: false, order: [], winner: null}; sim.ot.active = false; return realState(); }],
);

soundMock = installSoundMock(ROUTES, params);
window.__panelMock.snd = soundMock;
window.__panelMock.upload = soundMock.upload;
// the real server only publishes when its own state changes; the simulated sound moves on its own, so re-publish
setInterval(() => { if (liveState) dispatchMessage({type: 'state', state: augment(liveState)}); }, 250);

window.fetch = async (input, init = {}) => {
  const url = new URL(typeof input === 'string' ? input : input.url, location.href);
  const method = (init.method || 'GET').toUpperCase();
  if (url.origin === location.origin) {
    for (const [m, re, fn] of ROUTES) {
      const match = m === method && url.pathname.match(re);
      if (!match) continue;
      let body = {};
      if (init.body instanceof FormData) body = init.body;
      else if (typeof init.body === 'string') { try { body = JSON.parse(init.body); } catch { body = {}; } }
      if (method !== 'GET') window.__panelMock.calls.push(`${url.pathname} ${typeof body === 'object' && !(body instanceof FormData) ? JSON.stringify(body) : ''}`.trim());   // tests read what the panel sent
      let r = await fn(match, body);
      if (r === undefined) break;
      if (r && r.clock && r.home) r = augment(r);
      if (m === 'POST' && /^\/api\/preset$/.test(url.pathname)) { sim.ot.active = false; sim.so = {active: false, order: [], winner: null}; }
      const isS = r && typeof r === 'object' && 'status' in r && 'json' in r && Object.keys(r).length === 2;
      const res = new Response(JSON.stringify(isS ? r.json : r), {status: isS ? r.status : 200, headers: {'Content-Type': 'application/json'}});
      return res;
    }
  }
  const res = await realFetch(input, init);
  if (url.origin === location.origin && url.pathname.startsWith('/api/') && (res.headers.get('content-type') || '').includes('json')) {
    const j = await res.clone().json().catch(() => null);
    if (j && j.clock && j.home) return new Response(JSON.stringify(augment(j)), {status: res.status, headers: {'Content-Type': 'application/json'}});
  }
  return res;
};

console.info('[mock] panel mock active', {role: db.role});
