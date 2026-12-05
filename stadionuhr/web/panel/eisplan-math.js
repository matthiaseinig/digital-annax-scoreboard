// Pure helpers of the Eisplan card (eisplan.js, issue #19): no DOM, no imports, so node can check them.

const TYPE_KEY = {game: 'game', tournament: 'tournament', cup: 'tournament', training: 'training', public: 'free', party: 'disco'};

/** Text key of the type badge of an entry (Spiel, Turnier, Training, Freier Lauf, Eisdisco, everything else "other"). */
export const badgeKey = type => 'eplan.type.' + (TYPE_KEY[type] || 'other');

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

/**
 * What "Übernehmen" would change for an entry: ``{ok, reason, changes}``. ``pristine`` is the panel's isPristine(state).
 * ``endsTest`` (a test or practice game runs, begun or not): the offer is "Testspiel beenden und übernehmen"; the test
 * ends first and the game after it is a fresh one, so every wanted change is listed (not only what differs now).
 * changes: {kind: 'preset', key} (POST /api/preset keep), {kind: 'disco', disco: 'free' | 'disco' | 'figure'}, {kind: 'team', side, name}.
 * Only what differs from the state is listed. reason when not ok: 'running' (not the pregame of an untouched game),
 * 'nothing' (the entry suggests nothing), 'same' (everything already holds).
 */
export function offerPlan(entry, s, pristine) {
  const endsTest = !!s?.journal?.test;
  if (!s || (!endsTest && (!s.pregame?.active || !pristine))) return {ok: false, reason: 'running', changes: []};
  const wanted = [];
  if (entry.mode_kind === 'game' && entry.mode) wanted.push({kind: 'preset', key: entry.mode});
  else if (entry.mode_kind === 'free' || entry.mode_kind === 'disco' || entry.mode_kind === 'figure') wanted.push({kind: 'disco', disco: entry.mode_kind});
  if (entry.home && entry.away) {
    wanted.push({kind: 'team', side: 'home', name: entry.home}, {kind: 'team', side: 'guest', name: entry.away});
  }
  if (!wanted.length) return {ok: false, reason: 'nothing', changes: []};
  if (endsTest) return {ok: true, reason: null, endsTest, changes: wanted};
  const changes = wanted.filter(c => c.kind === 'preset' ? s.preset !== c.key : c.kind === 'team' ? (s[c.side]?.name || '') !== c.name : true);
  return changes.length ? {ok: true, reason: null, changes} : {ok: false, reason: 'same', changes: []};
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
 * ``{kind: 'preset', preset}`` for a game mode this clock has (``byKey``: preset key to preset), ``{kind: 'disco' | 'free' | 'figure'}``
 * for a music mode, or null (the slot suggests no mode, or one this clock does not have: no start button). */
export function slotStart(entry, byKey) {
  if (entry.mode_kind === 'game' && entry.mode) return byKey[entry.mode] ? {kind: 'preset', preset: byKey[entry.mode]} : null;
  if (entry.mode_kind === 'disco' || entry.mode_kind === 'free' || entry.mode_kind === 'figure') return {kind: entry.mode_kind};
  return null;
}
