// node player_check.mjs <player-math.js>: search folding, the Play/Pause mapping (MUSIK STOPP while the game is in play, else
// a plain pause; the icon follows the player's music, never an effect).
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';

const m = await import(pathToFileURL(process.argv[2]).href);
assert.equal(m.fold('Ärzte'), m.fold('Aerzte'));
assert.equal(m.fold('Ärzte'), m.fold('arzte'));
assert.equal(m.fold('Straße'), m.fold('strasse'));
const items = [{title: 'Schrei nach Liebe', artist: 'Die Ärzte', name: 'x.mp3'}, {title: 'Hells Bells', artist: 'AC/DC', name: 'hb.mp3'},
  {name: 'Pause Mix 1.mp3'}];
assert.deepEqual(m.search(items, 'aerzte liebe').map(i => i.title), ['Schrei nach Liebe']);
assert.deepEqual(m.search(items, 'mix').map(i => i.name), ['Pause Mix 1.mp3']);
assert.equal(m.search(items, '  ').length, 3);
// design decision (docs/SOUND.md "Transport"): Play/Pause locks (MUSIK STOPP) only while the game is in play:
// phase game, no intermission running, not pregame. Intermission, pregame, final, shootout, Eisdisco, no game: a plain pause.
const base = {period: 1, phase: 'game', home: {score: 0, penalties: []}, guest: {score: 0, penalties: []}, clock: {running: false, elapsed: 0},
  intermission: {active: false}};
const live = {...base, clock: {running: true, elapsed: 3}};
const playing = {locked: false, music: {playing: true, paused: false, user_paused: false}};
assert.equal(m.locksMusic(base), false);                                                         // pregame (no game yet)
assert.equal(m.locksMusic(live), true);                                                          // in play
assert.equal(m.locksMusic({...base, home: {score: 1, penalties: []}}), true);                    // stoppage in a game
assert.equal(m.locksMusic({...live, phase: 'intermission', intermission: {active: true}}), false);
assert.equal(m.locksMusic({...live, intermission: {active: true}}), false);                      // the break clock runs
assert.equal(m.locksMusic({...live, phase: 'final'}), false);
assert.equal(m.locksMusic({...live, phase: 'shootout'}), false);
assert.equal(m.locksMusic({...live, disco: {active: true}}), false);                             // Eisdisco
assert.equal(m.locksMusic({...live, disco: {active: true, kind: 'free'}}), false);               // Freier Lauf
assert.equal(m.locksMusic({...live, disco: {active: true, kind: 'figure'}}), false);             // Eiskunstlauf
assert.equal(m.locksMusic(null), false);                                                         // no game state
// pregame and postgame (docs/SPEC.md 4.10): the server's explicit flag wins over the board shape, so a warm-up penalty or a
// score set before the faceoff never turns Pause into MUSIK STOPP; postgame (phase final) is a plain pause too
const warmup = {...base, home: {score: 1, penalties: [{remaining: 120}]}, pregame: {active: true}};
assert.equal(m.locksMusic(warmup), false);
assert.equal(m.playAction({...warmup, sound: playing}), 'pause');
assert.equal(m.locksMusic({...warmup, pregame: {active: false}}), true);                          // after "Spiel beginnen"
assert.equal(m.locksMusic({...live, phase: 'final', postgame: {active: true, board: true}}), false);
assert.equal(m.playAction({...live, phase: 'final', postgame: {active: true}, sound: playing}), 'pause');
assert.equal(m.playAction({...base, sound: playing}), 'pause');                                  // pregame: plain pause
assert.equal(m.playAction({...live, sound: playing}), 'lock');                                   // in play: MUSIK STOPP
assert.equal(m.playAction({...live, phase: 'intermission', intermission: {active: true}, sound: playing}), 'pause');
assert.equal(m.playAction({...live, phase: 'final', sound: playing}), 'pause');
assert.equal(m.playAction({...live, disco: {active: true}, sound: playing}), 'pause');
assert.equal(m.playAction({...live, disco: {active: true, kind: 'free'}, sound: playing}), 'pause');   // Freier Lauf: plain pause
assert.equal(m.playAction({...live, disco: {active: true, kind: 'figure'}, sound: playing}), 'pause');   // Eiskunstlauf: plain pause
assert.equal(m.playAction({...live, sound: {locked: true, music: {held: true}}}), 'unlock');      // lock active: Play unlocks
assert.equal(m.showsPause({...live, sound: {locked: true, music: {held: true}}}), false);
assert.equal(m.playAction({...base, sound: {locked: false, music: {playing: true, paused: true, user_paused: true}}}), 'play');
// the button shows Pause whenever music the player controls is audible; an effect (horn, jingle) never flips it, even one
// with bed "pause" that holds the song for a moment (music.paused true, user_paused false)
assert.equal(m.showsPause({...base, sound: playing}), true);
assert.equal(m.showsPause({...base, sound: {locked: false, music: {playing: true, paused: true, user_paused: false}, effects: [{name: 'Horn'}]}}), true);
assert.equal(m.showsPause({...base, sound: {locked: false, music: {playing: false}, effects: [{name: 'Horn'}]}}), false);
assert.equal(m.showsPause({...base, sound: {locked: true, music: {}}}), false);
assert.equal(m.showsPause({...base, sound: {locked: false, music: {playing: true, paused: true, user_paused: true}}}), false);
assert.deepEqual(m.moved(['a', 'b', 'c'], 0, 2), ['b', 'c', 'a']);

// issue #20 review: the Eismeister switches the mode under a mounted player. Each mode has its own memory; the new mode's
// playlist is preselected (or its default list), and a pick equal to the old mode's value is still stored for the new mode.
assert.equal(m.modeKeyOf({disco: {active: true, kind: 'figure'}, preset: 'FRIENDLY'}), 'figure');
assert.equal(m.modeKeyOf({disco: {active: true, kind: 'free'}}), 'free');
assert.equal(m.modeKeyOf({disco: {active: true, kind: null}}), 'disco');
assert.equal(m.modeKeyOf({disco: {active: false, kind: null}, preset: 'FRIENDLY'}), 'FRIENDLY');
assert.equal(m.modeKeyOf(null), null);
const lists = ['eisdisco', 'freierlauf', 'eiskunstlauf', 'pl1'];
assert.equal(m.preselect(lists, {modePick: 'pl1', first: 'eiskunstlauf', recalled: 'freierlauf'}), 'pl1');          // the mode's memory wins
assert.equal(m.preselect(lists, {modePick: null, first: 'eiskunstlauf', recalled: 'freierlauf'}), 'eiskunstlauf'); // the mode's default list
assert.equal(m.preselect(lists, {modePick: 'gone', first: null, recalled: 'freierlauf'}), 'freierlauf');           // a deleted list falls through
assert.equal(m.preselect(lists, {}), 'eisdisco');
assert.equal(m.preselect([], {modePick: 'x'}), null);
{
  // the player of the Eismeister, as player.js drives it: memory = what the server holds per mode, picker = what is shown
  const memory = {free: 'pl1'};
  const first = {free: 'freierlauf', figure: 'eiskunstlauf'};
  const player = {modePick: null, shown: null, stored: []};
  const modeChanged = mode => { player.modePick = memory[mode] || null; player.shown = m.preselect(lists, {modePick: player.modePick, first: first[mode] || null}); };
  const pick = (mode, id) => { player.shown = id; if (m.needsKeep(id, player.modePick)) { player.modePick = id; memory[mode] = id; player.stored.push([mode, id]); } };
  modeChanged('free');
  assert.equal(player.shown, 'pl1');                                   // Freier Lauf: its remembered list
  modeChanged('figure');                                               // the button "Eiskunstlauf starten"
  assert.equal(player.shown, 'eiskunstlauf');                          // not Freier Lauf's list: the mode's default
  pick('figure', 'pl1');                                               // the same id the old mode remembered
  assert.deepEqual(player.stored, [['figure', 'pl1']]);                // still stored for the new mode
  modeChanged('free'); modeChanged('figure');
  assert.equal(player.shown, 'pl1');                                   // and preselected the next time
}
assert.equal(m.needsKeep('pl1', 'pl1'), false);
assert.equal(m.needsKeep('pl1', null), true);
assert.equal(m.needsKeep(null, 'pl1'), false);
// the light scene offered as one tap (never pressed by the server): only a remembered scene that is still one of the Licht page's
// scenes, whose Touch button exists and is not on yet
const scenes = [{uuid: 'u1', label: 'Kür', match: 'Kuer Show'}, {uuid: null, label: 'Disco', match: null}];
const btns = [{uuid: 'u1', label: 'Anders', on: false}, {uuid: 'u9', label: 'Disco', on: false}];
assert.deepEqual(m.sceneOffer('Kür', scenes, btns), {label: 'Kür', uuid: 'u1', on: false});         // by the picked uuid
assert.deepEqual(m.sceneOffer('Disco', scenes, btns), {label: 'Disco', uuid: 'u9', on: false});     // by the show name
assert.equal(m.sceneOffer('Disco', scenes, [{uuid: 'u9', label: 'Disco', on: true}]), null);         // already on
assert.equal(m.sceneOffer('Disco', scenes, [{uuid: 'a', label: 'Disco', on: false}, {uuid: 'b', label: 'Disco', on: false}]), null);   // ambiguous
assert.equal(m.sceneOffer('Weg', scenes, btns), null);                                               // no longer a scene
assert.equal(m.sceneOffer(null, scenes, btns), null);
assert.equal(m.sceneOffer('Kür', scenes, []), null);                                                 // offline: no buttons
// the tag rule (docs/SPEC.md 4.9): the start page and the Eismeister tag only a running Eisdisco kind (else ""); the pregame
// page, the Musik tab and the Licht page tag modeKeyOf (the selected game mode) in a pregame, an Einlauf, an untouched game after
// "Spiel beginnen" and a game
assert.equal(m.activeModeKeyOf, undefined);
for (const pristine of [true, false]) {
  assert.equal(m.eisdiscKeyOf({disco: {active: false}, preset: 'FRIENDLY', pristine}), null);              // start page / Eismeister: ""
  assert.equal(m.modeKeyOf({disco: {active: false}, preset: 'FRIENDLY', pristine}), 'FRIENDLY');          // pregame, Musik, Licht
}
assert.equal(m.eisdiscKeyOf({disco: {active: true, kind: 'figure'}, preset: 'FRIENDLY', pristine: true}), 'figure');
assert.equal(m.eisdiscKeyOf({disco: {active: true, kind: 'free'}, preset: 'FRIENDLY'}), 'free');
assert.equal(m.eisdiscKeyOf({disco: {active: true, kind: null}, preset: 'FRIENDLY'}), 'disco');
assert.equal(m.modeKeyOf({disco: {active: true, kind: 'figure'}, preset: 'FRIENDLY', pristine: true}), 'figure');
assert.equal(m.eisdiscKeyOf(null), null);
// the pregame music column preselects the mode's pick over the Musik tab's own memory
assert.equal(m.preselect(['a', 'b', 'c'], {modePick: 'b', recalled: 'c'}), 'b');
assert.equal(m.preselect(['a', 'b', 'c'], {modePick: null, recalled: 'c'}), 'c');

// issue #29: Training is a fourth Eisdisco kind with its own memory key
assert.equal(m.modeKeyOf({disco: {active: true, kind: 'training'}, preset: 'FRIENDLY'}), 'training');
assert.equal(m.eisdiscKeyOf({disco: {active: true, kind: 'training'}, preset: 'FRIENDLY', pristine: true}), 'training');
assert.equal(m.eisdiscKeyOf({disco: {active: false, kind: null}, preset: 'FRIENDLY', pristine: true}), null);
assert.equal(m.playAction({...live, disco: {active: true, kind: 'training'}, sound: playing}), 'pause');   // Training: plain pause
// the Musik tab tag rule: the Eisdisco kind while one runs, else the preset key only once the board left the untouched state
{
  const untouched = {disco: {active: false}, preset: 'FRIENDLY', pristine: true, pregame: {active: true, countdown: {state: 'ready'}}};
  assert.equal(m.musikKeyOf(untouched), null);                                                     // outside any mode: nothing is saved
  assert.equal(m.musikKeyOf({...untouched, pregame: {active: true}}), null);                       // no countdown block: still untouched
  assert.equal(m.musikKeyOf({...untouched, pristine: false}), 'FRIENDLY');                         // a goal, a penalty, a started clock
  assert.equal(m.musikKeyOf({...untouched, pregame: {active: false}}), 'FRIENDLY');               // "Spiel beginnen" was pressed
  assert.equal(m.musikKeyOf({...untouched, pregame: {active: true, countdown: {state: 'pregame'}}}), 'FRIENDLY');   // warm-up countdown touched
  for (const kind of ['disco', 'free', 'figure', 'training']) {
    assert.equal(m.musikKeyOf({...untouched, disco: {active: true, kind}}), kind);                // an Eisdisco kind wins on an untouched board too
  }
  assert.equal(m.musikKeyOf({disco: {active: true, kind: null}, pristine: true}), 'disco');
  assert.equal(m.musikKeyOf(null), null);
  assert.equal(m.modeKeyOf(untouched), 'FRIENDLY');                                                // the pregame, Licht and game pages keep their rule
  assert.equal(m.eisdiscKeyOf(untouched), null);
}
console.log('ok');

// byAlbumTrack (issue #123): library and USB songs by album, then track number; a curated order stays when nothing is numbered
const song = (id, album, track) => ({id, album, track});
const order = l => l.map(x => x.id).join(',');
const lib = [song('b2', 'Beta', 2), song('a2', 'Alpha', 2), song('b1', 'Beta', 1), song('a1', 'Alpha', 1), song('x', '', null), song('a-', 'Alpha', null)];
assert.equal(order(m.byAlbumTrack(lib)), 'a1,a2,a-,b1,b2,x');                                      // album, then number; unnumbered last in the album; no album last
assert.equal(order(m.byAlbumTrack([song('c', '', null), song('a', '', null), song('b', 'Z', null)])), 'c,a,b');   // no track numbers: the incoming order
assert.equal(order(m.byAlbumTrack([song('b', 'Same', 1), song('a', 'Same', 1)])), 'b,a');          // ties keep the incoming order
assert.equal(order(m.byAlbumTrack([song('z', 'Älbum', 2), song('y', 'album', 1)])), 'y,z');        // album compared folded
assert.deepEqual(m.byAlbumTrack([]), []);
const unnumbered = [song('b', 'B', null), song('a', 'A', null)];
assert.equal(m.byAlbumTrack(unnumbered), unnumbered);                                              // returned as is, not a re-sorted copy
const before = order(lib); m.byAlbumTrack(lib); assert.equal(order(lib), before);                  // the input is never mutated
assert.equal(order(m.byAlbumTrack([{id: 'n', album: 'A', track: '3'}, {id: 'm', album: 'A', track: 1}])), 'm,n');   // a non-integer number counts as none
// oneLine: "Artist - Title" for a one-line place, the title alone when there is no artist
assert.equal(m.oneLine('Thunderstruck', 'AC/DC'), 'AC/DC - Thunderstruck');
assert.equal(m.oneLine('Torhorn', ''), 'Torhorn');
assert.equal(m.oneLine('Torhorn', undefined), 'Torhorn');
assert.equal(m.oneLine('', 'Band'), 'Band');
assert.equal(m.oneLine('', ''), '');
assert.equal(m.oneLine(null, null), '');
// byName: playlists for a picker, German collation, case-insensitive, numbers in natural order; a copy, the input is never mutated
const names = a => m.byName(a.map(name => ({id: name.toLowerCase(), name}))).map(p => p.name).join('|');
assert.equal(names(['Zebra', 'apfel', 'Ärzte', 'Österreich', 'Oma', 'ski']), 'apfel|Ärzte|Oma|Österreich|ski|Zebra');
assert.equal(names(['Pause 10', 'Pause 2', 'pause 1']), 'pause 1|Pause 2|Pause 10');
assert.equal(names(['b', 'B', 'a']).toLowerCase(), 'a|b|b');
assert.equal(m.byName([{id: 'x'}, {id: 'a', name: 'M'}]).map(p => p.id).join(), 'a,x');            // no name: sorted by id
const unsortedLists = [{id: '1', name: 'b'}, {id: '2', name: 'a'}];
assert.notEqual(m.byName(unsortedLists), unsortedLists);
assert.equal(unsortedLists[0].name, 'b');
assert.deepEqual(m.byName([]), []);
// Issue #179 point 6: the picker order. Groups Spiel, Eisdisco, Weitere, Eigene; inside a group the stored rank (the settings file's
// list order), then the lists without a rank alphabetically; a list without a group is the owner's own.
const L = (id, name, rank, group) => ({id, name, ...(rank === undefined ? {} : {rank}), ...(group ? {group} : {})});
const mixed = [L('z', 'Zebra'), L('b', 'Bravo'), L('tor', 'Tor Heim', 5, 'spiel'), L('vor', 'Vor dem Spiel', 0, 'spiel'), L('ed', 'Eisdisco Dezember', 14, 'eisdisco'),
  L('e', 'Eisdisco', 13, 'eisdisco'), L('f', 'Freier Lauf', 15, 'weitere'), L('a', 'Apfel'), L('x', 'Extra', 99, 'nonsense')];
assert.equal(m.orderedLists(mixed).map(p => p.id).join(), 'vor,tor,e,ed,f,x,a,b,z');
assert.deepEqual(m.GROUPS, ['spiel', 'eisdisco', 'weitere', 'eigene']);
assert.deepEqual(m.groupedLists(mixed).map(g => [g.group, g.items.length]), [['spiel', 2], ['eisdisco', 2], ['weitere', 1], ['eigene', 4]]);
assert.deepEqual(m.groupedLists([L('q', 'Q', 1, 'weitere')]).map(g => g.group), ['weitere']);       // empty groups do not appear
assert.deepEqual(m.orderedLists([]), []);
assert.equal(m.orderedLists([L('p', 'Pause 10'), L('q', 'Pause 2')]).map(p => p.id).join(), 'q,p');   // no rank: byName (natural numbers)
assert.equal(m.orderedLists([L('p', 'P', 3, 'eigene'), L('q', 'A')]).map(p => p.id).join(), 'p,q');   // a ranked own list comes before the unranked ones
const copy = [L('b', 'b'), L('a', 'a')]; m.orderedLists(copy); assert.equal(copy[0].id, 'b');         // never mutates
// Issue #179 point 7: which game event's list the Play key plays. Only phase game (not pregame/postgame, not Eisdisco): stoppage while the
// period runs or the clock is stopped in play, intermission in a break; elsewhere none (the selected list plays).
assert.equal(m.gameEventOf(live), 'stoppage');
assert.equal(m.gameEventOf({...base, home: {score: 1, penalties: []}}), 'stoppage');                  // clock stopped in play
assert.equal(m.gameEventOf(base), null);                                                              // pregame
assert.equal(m.gameEventOf({...live, pregame: {active: true}}), null);
assert.equal(m.gameEventOf({...live, phase: 'intermission', intermission: {active: true}}), 'intermission');
assert.equal(m.gameEventOf({...live, phase: 'intermission', intermission: {active: false}}), 'intermission');   // a manual break
assert.equal(m.gameEventOf({...live, phase: 'final'}), null);                                         // postgame
assert.equal(m.gameEventOf({...live, phase: 'shootout'}), 'stoppage');                                // the shootout is part of the game
assert.equal(m.gameEventOf({...live, disco: {active: true}}), null);
assert.equal(m.gameEventOf(null), null);
const oneSong = [{tile_id: 't', missing: false}];
const bound = [{id: 'u', name: 'Unterbrechung', bound: ['stoppage'], tracks: oneSong}, {id: 'p', name: 'Pause', bound: ['intermission'], tracks: oneSong}, {id: 'o', name: 'Other', bound: [], tracks: oneSong}];
assert.equal(m.gameListOf(live, bound).id, 'u');
assert.equal(m.gameListOf({...live, phase: 'intermission'}, bound).id, 'p');
assert.equal(m.gameListOf(base, bound), null);
assert.equal(m.gameListOf(live, [{id: 'o', name: 'Other', bound: [], tracks: oneSong}]), null);                       // nothing bound: the selected list plays
assert.equal(m.gameListOf(live, undefined), null);
// Issue #179 point 9: a game is on in phase game (not pregame) and in an intermission, never in Eisdisco or after the end
assert.equal(m.gameOn(live), true);
assert.equal(m.gameOn({...live, phase: 'intermission', intermission: {active: true}}), true);
assert.equal(m.gameOn(base), false);
assert.equal(m.gameOn({...live, phase: 'shootout'}), true);
assert.equal(m.gameOn({...live, phase: 'final'}), false);
assert.equal(m.gameOn({...live, disco: {active: true}}), false);
assert.equal(m.gameOn(null), false);
// a list bound to a game event without a group is a game list, in game order of its event, after the ranked ones; the rest alphabetical
const B = (id, name, bound, extra = {}) => ({id, name, bound, tracks: [{tile_id: id + 't', missing: false}], ...extra});
const game = [B('z', 'Zebra', []), B('pa', 'Pause', ['intermission']), B('un', 'Unterbrechung', ['stoppage']), B('sg', 'Strafe Gast', ['penalty_guest']), B('tg', 'Tor Gast', ['goal_guest']),
  B('th', 'Tor Heim', ['goal_home']), B('vo', 'Vor dem Spiel', [], {rank: 0, group: 'spiel'}), B('a', 'Apfel', [])];
assert.equal(m.orderedLists(game).map(p => p.id).join(), 'vo,th,tg,sg,un,pa,a,z');
assert.equal(m.groupOf(B('x', 'X', ['goal_home'])), 'spiel');
assert.equal(m.groupOf(B('x', 'X', ['goal_home'], {group: 'weitere'})), 'weitere');
assert.equal(m.groupOf(B('x', 'X', [])), 'eigene');
assert.deepEqual(m.groupedLists(game).map(g => g.group), ['spiel', 'eigene']);
// an empty bound list: the selected list plays (gameListOf is null), emptyGameListOf names the list for the label
const emptyBound = [{id: 'u', name: 'Unterbrechung', bound: ['stoppage'], tracks: [{tile_id: 't', missing: true}]}];
assert.equal(m.gameListOf(live, emptyBound), null);
assert.equal(m.emptyGameListOf(live, emptyBound).id, 'u');
assert.equal(m.emptyGameListOf(live, bound), null);
assert.equal(m.emptyGameListOf(base, emptyBound), null);
assert.equal(m.gameListOf(live, [{id: 'u', name: 'U', bound: ['stoppage'], tracks: []}]), null);
// mergeEdit: the draft's order and deletions, songs added elsewhere at the end, songs removed elsewhere dropped
assert.deepEqual(m.mergeEdit(['a', 'b', 'c'], ['c', 'a', 'b'], ['a', 'b', 'c']), ['c', 'a', 'b']);
assert.deepEqual(m.mergeEdit(['a', 'b', 'c'], ['c', 'a', 'b'], ['a', 'b', 'c', 'n']), ['c', 'a', 'b', 'n']);      // n added elsewhere
assert.deepEqual(m.mergeEdit(['a', 'b', 'c'], ['c', 'a', 'b'], ['a', 'c']), ['c', 'a']);                           // b removed elsewhere
assert.deepEqual(m.mergeEdit(['a', 'b', 'c'], ['c', 'a'], ['a', 'b', 'c', 'n']), ['c', 'a', 'n']);                // b deleted here: it stays gone
assert.deepEqual(m.mergeEdit(['a', 'b'], [], ['a', 'b', 'n']), ['n']);
