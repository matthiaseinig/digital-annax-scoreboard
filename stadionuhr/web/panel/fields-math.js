// Pure helpers of the multi-field panel (issue #217): the scorekeeper's code, the field rows of GET /api/ho/fields.
// No imports, so node can load it (tests/multi_field_217_check.mjs).

export const CODE_LEN = 8;
const CROCKFORD = /^[0-9A-HJKMNP-TV-Z]+$/;     // Crockford base 32: no I, L, O, U

/** What the scorekeeper typed or read out, as the code the Pi sends: capitals, "-" and spaces ignored, O is 0, I and L are 1. */
export function normaliseCode(raw) {
  return String(raw ?? '').toUpperCase().replace(/[\s-]+/g, '').replace(/O/g, '0').replace(/[IL]/g, '1');
}

/** True for a complete code: 8 Crockford characters (call with the normalised code). */
export const codeComplete = code => code.length === CODE_LEN && CROCKFORD.test(code);

const MODES = ['preparation', 'pregame', 'live', 'final'];

/** "HH:MM" of a "since" (ISO text, epoch seconds or epoch milliseconds), '' when unknown. */
export function sinceLabel(since, locale = 'de') {
  if (since === null || since === undefined || since === '') return '';
  const d = new Date(typeof since === 'number' ? (since < 1e12 ? since * 1000 : since) : since);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleTimeString(locale, {hour: '2-digit', minute: '2-digit'});
}

/** One field of the answer as the row shows it: {field, paired, tone ('ok'|'warn'|'bad'|'off'), connKey, since, modeKey, open, free}.
 * modeKey is '' for a field that is not paired; "Feld frei" (free) wins over the mode of the game report. */
export function fieldRow(f, locale = 'de') {
  const paired = f?.paired === true;
  const st = paired ? (f.state || 'connecting') : 'off';
  const tone = st === 'online' ? 'ok' : st === 'wrong_link' ? 'bad' : paired ? 'warn' : 'off';
  const known = ['online', 'connecting', 'offline', 'ending', 'wrong_link'].includes(st) ? st : 'off';
  const modeKey = !paired ? '' : f.free ? 'free' : MODES.includes(f.peer_mode) ? f.peer_mode : '';
  return {
    field: String(f?.field || ''), paired, tone, connKey: known,
    since: paired && st === 'online' ? sinceLabel(f.since, locale) : '',
    modeKey, open: paired ? Math.max(0, Number(f.open_entries) || 0) : 0, free: paired && f.free === true,
  };
}

/** The fields to show for a count (the answer lists the configured ones; fill up when it is shorter, never more than max). */
export function visibleFields(answer) {
  const list = Array.isArray(answer?.fields) ? answer.fields : [];
  return list.slice(0, Math.max(1, Number(answer?.count) || 1));
}

/** Whether the game-event keys are locked: state().multi_field.on. */
export const multiOn = s => s?.multi_field?.on === true;
