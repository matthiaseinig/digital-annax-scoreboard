// Pure helpers of the Eisplan card (eisplan.js, issue #19): no DOM, no imports, so node can check them.

const TYPE_KEY = {game: 'game', tournament: 'tournament', cup: 'tournament', training: 'training', public: 'free', party: 'disco'};

/** Text key of the type badge of an entry (Spiel, Turnier, Training, Freier Lauf, Eisdisco, everything else "other"). */
export const badgeKey = type => 'eplan.type.' + (TYPE_KEY[type] || 'other');

/** Badge key of an entry (#307): an Eiskunstlauf entry (mode_kind figure, type training in the feed) has its own tag, every other entry follows its type. */
export const entryBadgeKey = e => e?.mode_kind === 'figure' ? 'eplan.type.figure' : badgeKey(e?.type);

/** "YYYY-MM-DD" plus n days (calendar arithmetic in UTC, never a time zone step). */
export function shiftDay(iso, n) {
  const d = new Date(iso + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** "HH:MM" of an ISO time as the feed gives it (Europe/Berlin offset), independent of the browser's time zone. */
export const timeLabel = iso => String(iso || '').slice(11, 16);

/** Index of the running entry and of the next one (the first that starts later); nowMs null (not today): nothing marked. */
export function dayMarks(entries, nowMs) {
  const none = {current: -1, next: -1};
  if (nowMs == null) return none;
  const ms = e => Date.parse(e);
  const current = entries.findIndex(e => ms(e.start) <= nowMs && nowMs < ms(e.end));
  const next = entries.findIndex(e => ms(e.start) > nowMs);
  return {current, next};
}

const isGame = e => e.mode_kind === 'game' || !!(e.home && e.away);

/** The entry may be taken now: in the pregame of an untouched game, a game also while the time before its start runs by itself (#420). */
export const canAdopt = (entry, s, pristine) => !!s?.pregame?.active && (pristine || (isGame(entry) && !!s.pregame.auto));

// taking the entry changes the planned start, or switches the automatic countdown on (again); as eisplan_apply in server.py
function newStart(entry, s, nowMs) {
  const at = entry.faceoff ? Date.parse(entry.faceoff) : null;
  return at !== (s.prestart?.faceoff_at ?? null) || (at !== null && at > nowMs && !!s.idle_clock?.synced && !s.pregame?.auto);
}

/**
 * What "Übernehmen" would change for an entry: ``{ok, reason, changes}``. ``pristine`` is the panel's isPristine(state).
 * ``endsTest`` (a test or practice game runs, begun or not): the offer is "Testspiel beenden und übernehmen"; the test
 * ends first and the game after it is a fresh one, so every wanted change is listed (not only what differs now).
 * ``{kind: 'start', at}`` (#420): the planned start of the entry differs from the game's, or the time before it does not run by itself yet.
 * An entry of a game may also be taken while that time runs (the only touched pregame the server lets pass).
 * changes: {kind: 'preset', key} (POST /api/preset keep), {kind: 'disco', disco: 'free' | 'disco' | 'figure' | 'training'}, {kind: 'team', side, name}.
 * Only what differs from the state is listed. reason when not ok: 'running' (not the pregame of an untouched game),
 * 'nothing' (the entry suggests nothing), 'same' (everything already holds).
 */
export function offerPlan(entry, s, pristine, nowMs = Date.now()) {
  const endsTest = !!s?.journal?.test;
  if (!s || (!endsTest && !canAdopt(entry, s, pristine))) return {ok: false, reason: 'running', changes: []};
  const wanted = [];
  if (entry.mode_kind === 'game' && entry.mode) wanted.push({kind: 'preset', key: entry.mode});
  else if (['free', 'disco', 'figure', 'training'].includes(entry.mode_kind)) wanted.push({kind: 'disco', disco: entry.mode_kind});
  if (entry.home && entry.away) {
    wanted.push({kind: 'team', side: 'home', name: entry.home}, {kind: 'team', side: 'guest', name: entry.away});
  }
  if (!wanted.length) return {ok: false, reason: 'nothing', changes: []};
  const start = isGame(entry) ? [{kind: 'start', at: entry.faceoff || null}] : [];
  if (endsTest) return {ok: true, reason: null, endsTest, changes: entry.faceoff ? [...wanted, ...start] : wanted};
  const changes = wanted.filter(c => c.kind === 'preset' ? s.preset !== c.key : c.kind === 'team' ? (s[c.side]?.name || '') !== c.name : true)
    .concat(start.filter(() => newStart(entry, s, nowMs)));
  return changes.length ? {ok: true, reason: null, changes} : {ok: false, reason: 'same', changes: []};
}

/** What a tap on a game of today in the Start page's Eisplan column does (#437): ``{ask}`` takes the entry over like "Übernehmen" of the
 * Eisplan tab (teams, mode and planned start, so the automatic warm-up of #420 runs), or null: today's start of the mode only (games of other days,
 * entries that are no game, and a board that cannot be taken over: a game on it, the plan holds already). ``ask``: the Eisplan tab's question
 * comes first, because something is at stake: a test or practice game ends (``plan.endsTest``), a stored game is still offered (``stored``), or the
 * automatic warm-up of another entry runs and would be replaced. An untouched board with nothing stored is taken over by the tap alone. */
export function columnTap(entry, s, pristine, todayIso, stored = false, nowMs = Date.now()) {
  if (entry.mode_kind !== 'game' || !entry.mode || String(entry.start).slice(0, 10) !== todayIso) return null;
  const plan = offerPlan(entry, s, pristine, nowMs);
  if (!plan.ok) return null;
  return {ask: !!plan.endsTest || !!stored || !!s?.pregame?.auto};
}

/** The slots of the Start page's Eisplan column (issue #193): what of today has not ended yet (the running one first, as the feed
 * orders it) merged with tomorrow's entries, sorted by start, at most ``limit``. ``today`` / ``tomorrow`` are the day answers of /api/eisplan
 * (``entries``) or null; ``todayIso`` is Berlin's date ("YYYY-MM-DD"). An entry that overlaps midnight is in both answers and listed
 * once (same start and title). Each slot is ``{entry, day: 'today' | 'tomorrow', current}``, the day being the one the entry
 * STARTS on (an entry that began before today counts as today). */
export function startSlots(today, tomorrow, nowMs, limit = 8, todayIso = null) {
  const seen = new Set(), out = [];
  const add = (entry, keep) => {
    const key = entry.start + '|' + entry.title;
    if (seen.has(key) || !keep) return;
    seen.add(key);
    const startDay = String(entry.start).slice(0, 10);
    const day = todayIso && startDay > todayIso ? 'tomorrow' : 'today';
    out.push({entry, day, current: Date.parse(entry.start) <= nowMs});
  };
  for (const e of today?.entries || []) add(e, Date.parse(e.end) > nowMs);
  for (const e of tomorrow?.entries || []) add(e, true);
  // by absolute start (the feed's order is not trusted, today's and tomorrow's answers are merged): a running slot starts earliest, a tomorrow slot never precedes a today slot
  return out.map((x, i) => [x, i]).sort((a, b) => Date.parse(a[0].entry.start) - Date.parse(b[0].entry.start) || a[1] - b[1]).map(x => x[0]).slice(0, limit);
}

/** What a tap on a slot starts, from the entry's suggested mode (the one "Übernehmen" would set, server side classify.py):
 * ``{kind: 'preset', preset}`` for a game mode this clock has (``byKey``: preset key to preset), ``{kind: 'disco' | 'free' | 'figure' | 'training'}``
 * for a music mode, or null (the slot suggests no mode, or one this clock does not have: no start button). */
export function slotStart(entry, byKey) {
  if (entry.mode_kind === 'game' && entry.mode) return byKey[entry.mode] ? {kind: 'preset', preset: byKey[entry.mode]} : null;
  if (['disco', 'free', 'figure', 'training'].includes(entry.mode_kind)) return {kind: entry.mode_kind};
  return null;
}

/** "YYYY-MM" plus n months. */
export function shiftMonth(ym, n) {
  const [y, m] = ym.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 7);
}

/** The cells of a month calendar, Monday first, whole weeks: ``{iso, day, inMonth}`` (days of the neighbouring months fill the first and last week). */
export function monthCells(ym) {
  const [y, m] = ym.split('-').map(Number);
  const first = Date.UTC(y, m - 1, 1);
  const lead = (new Date(first).getUTCDay() + 6) % 7;
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const out = [];
  for (let i = 0; i < Math.ceil((lead + days) / 7) * 7; i++) {
    const d = new Date(first + (i - lead) * 86400000);
    out.push({iso: d.toISOString().slice(0, 10), day: d.getUTCDate(), inMonth: d.getUTCMonth() === m - 1});
  }
  return out;
}

/** The text key of what an entry starts, as the name in "<name> starten" (the same mapping as slotStart / offerPlan: the entry's
 * ``mode_kind`` and ``mode``), or null when the entry starts nothing (no button). Youth presets are the Young Celtics, the Hobby cup
 * has its own name, every other game mode is a Celtics game; two teams without a mode still prefill the teams ("Spiel"). */
export function startNameKey(entry) {
  if (entry.cup) return 'eplan.name.game';      // a game of the Celtics Cup (#394): loaded by cup.js
  const kind = entry.mode_kind;
  if (kind === 'disco' || kind === 'free' || kind === 'figure' || kind === 'training') return kind + '.title';
  if (kind === 'game' && entry.mode) {
    if (/^(DEB_U\d|U11_TURNIER)/.test(entry.mode)) return 'eplan.name.young';
    return entry.mode === 'HOBBY_2X30' ? 'preset.HOBBY_2X30' : 'eplan.name.celtics';
  }
  return entry.home && entry.away ? 'eplan.name.game' : null;
}

/** The club of a game entry (#298): 'young' for the Young Celtics (youth presets), 'celtics' for every other game of the club, null for
 * an entry that is no game. The rows colour the type tag and the team line by it. */
export function clubOf(entry) {
  const key = entry.cup ? null : startNameKey(entry);
  return key === 'eplan.name.young' ? 'young' : key === 'eplan.name.celtics' || key === 'eplan.name.game' ? 'celtics' : null;
}
