# StadionUhr Specification

Status: 2026-11-20, release 0.2.0. Collects everything known about the installation, the protocol and the
software. Protocol details and open measurements are in [PROTOCOL.md](PROTOCOL.md).

## 1. Goal

Replace or complement the ANNAX controllers with a Raspberry Pi that operates the existing scoreboard.
Operation runs through a web UI on any device in the local network. Later, the Pi syncs with hockey-online
so the scorekeeper's game data drives the board.

Ground rules:

1. The board must not be damaged or disrupted in game operation.
2. Transmitting is on at every start, for everyone, the same as `--enable-tx --auto-send` (design decision:
   the TX switch is removed entirely; a stored `tx_on_start` in an older `config.json` is ignored and dropped at the next
   write). After an app update restart (`resume.py`, docs/UPDATING.md) the Pi transmits again like after a
   normal start, whatever the marker saved. The runtime switch "An die Tafel senden" (Admin, System) still turns sending
   off until the next start. Only connect the Pi to the board with the original controller unplugged.
3. Effects stay close to the original telegram rate (at most 4 per second, auto-stop after 60 s). They use the score digits and the XD 280 penalty digits and 10-min lamps; unchanged telegrams are not repeated, and the score and the penalties are sent again when an effect ends or is stopped.

## 2. Installation

### 2.1 Board

ANNAX board in the ice rink, about 1990s.

| Area | Content | Digits |
|---|---|---|
| Center top | Game clock mm:ss | 4 |
| Center | "HEIM ANNAX GAST" label | |
| Center bottom | Score home, period, score guest | 1+2, 1 small, 1+2 (hundreds digit shows only "1") |
| Left and right, top | "10 Min" indicator with dot blocks | lamp |
| Left and right, middle and bottom | Two penalty rows per team | 2 each |

Penalty rows show "2" for 2 minutes, "5" for 5 minutes, and count the seconds down under one minute.
The period digit is small and shows 1, 2 or 3 in practice (0 to 9 possible).

### 2.2 Controllers

Each controller has its own cable to the board (6-pin round connector, Lumberg SV60 family suspected,
labeled "ANZEIGE/BOARD").

**ANNAX 280XP, black, clock and score.** (The manufacturer key chart from the case lid is not published; the keys are listed below and in docs/PROTOCOL.md.)

| Key | Function | Key | Function |
|---|---|---|---|
| T1 | Löschen (clear) | T9 | Auszeit HEIM (timeout home) |
| T2 | Sportart (sport mode) | T10 | Spielabschnitt (period) |
| T3 | Vorwärts/Rückwärts (direction) | T11 | Auszeit GAST (timeout guest) |
| T4 | Normalzeit (standard length) | T12 | Aufschlag GAST (serve guest) |
| T5 | Minuten (set minutes) | T13 | Ergebnis HEIM (score home) |
| T6 | Sekunden (set seconds) | T14 | Ergebnis GAST (score guest) |
| T7 | Hupe (horn) | T15 | Start/Stop |
| T8 | Aufschlag HEIM (serve home) | SHIFT | second function, e.g. score minus 1 |

**ANNAX XD 280, red, penalties.** Sport selector (Handball, Basketball, Volleyball, Eishockey, Tennis,
Manuell ST, Manuell SP, Extern), SHIFT, a time row 30", 35", 45", 60", a minutes row 2, 3, 4, 5, 10
("2-Min", "5-Min", "10-Min"), numeric keypad, four keys per team (T16 to T19 home, T12 to T15 guest) next to
the LED fields.

![XD 280 keys](photos/xd280-keys.jpg)

Operating manual "STRAFZEITEN - ANNAX XD" (key sequences):

| Step | Keys |
|---|---|
| Start | Diode plug (XD) into socket A, program switch B to EISHOCKEY, entry key T10 (*): red program lamp on |
| Enter penalty | Only while the game clock is stopped |
| Home 2 / 5 min | T18 or T19 (row), then T6 (2-Min) or T8 (5-Min) |
| Home 10 min | T16 or T17 (row), then T9 (10-Min) |
| Guest 2 / 5 min | T14 or T15, then T6 or T8 |
| Guest 10 min | T12 or T13, then T9 |
| Countdown | Penalties count down while the clock on the XP 280 runs. Under 1 minute seconds are shown, otherwise minutes only |
| 2+2 | Each row takes two penalties. When the first ends or is deleted, the second shows automatically |
| Delete | Row key (T12 to T19) together with SHIFT (T1) |
| Switch off | Program switch to x, press SHIFT |

Conclusions: two 2/5-min rows and two 10-min rows per team, no player numbers on the board. The penalty
countdown follows the XP 280 clock although the XD has its own cable, so the board most likely counts penalties
itself. To be confirmed by the signal assistant (XD plan, group "Countdown").

Photos of the connectors and the plug pinout: [annax/connections.md](annax/connections.md).

### 2.3 Interface hardware

* 5 V TTL UART (not RS-485; measured by Christian Fischbach (fishbach), 2026-11-30), 9600 baud 8-N-1. The transistor stage on the interface board drives the 5 V TTL line from the Pi's 3.3 V TX, Pi UART `/dev/serial0`.
* Game operation is send only, no GPIO for direction (2026-11-21). Receiving was used only for the
  captures. `--de-pin` remains available as an optional generic driver-enable GPIO.
* The early captures went through a MAX485 receiver; its A and B inputs were swapped in the first capture, so the received bits were inverted. The capture with A/B
  swapped back was done on 2026-11-21 (history). The byte values in `captures/2026-11-19_daten2.md` are therefore the inverted view.
* Still to measure: line state with no controller connected (idle level).
* A second interface (for example a USB-to-TTL serial adapter, 5 V level) is needed for the XD 280 cable.

## 3. Protocol

Summary. Full detail, confidence levels and the test plan: [PROTOCOL.md](PROTOCOL.md).

* Physical layer: 5 V TTL UART, 9600 baud 8-N-1, send only (XP 280 and XD 280 each on their own line).
* Telegrams are ASCII: every telegram starts with a letter and ends with ETX (`0x03`).
* Layout, examples and captured frames: [PROTOCOL.md](PROTOCOL.md).

History: the first capture (2026-11-19) went through a MAX485 receiver with its inputs swapped, so the bytes were
read inverted (`0x4F`/`0xA7` telegrams ending in `0xF9`). The capture of 2026-11-21 corrected this and gave the ASCII
telegrams above; the inverted view is kept only as history (`stadionuhr/legacy.py` and the Legacy section of PROTOCOL.md).

## 4. Game rules and modes

Aligned with hockey-online's presets, league rules and penalty clock.

### 4.1 Presets

| Preset | Periods × min | Time | Timeouts | Shift horn default |
|---|---|---|---|---|
| Senioren (DEB) | 3 × 20 | stop time | 1 | off |
| Bayernliga (BEV) | 3 × 20, 18 min intermission | stop time | 1 | off |
| U20, U17, U15, U13 | 3 × 20 | stop time | 1 | off |
| U11 Freundschaftsspiel | 3 × 18 | stop time | 1 | off |
| U11 Kleinfeld | 1 × 30 | running time | 0 | on |
| U9 | 1 × 32 or 1 × 27 | running time | 0 | on |
| U7 | 1 × 24 | running time | 0 | on |
| Freundschaftsspiel | 3 × 20 or 3 × 15 | stop time | 1 | off |
| Training | 1 × 60, counting down | running time | 0 | on |

Intermission 15 min unless stated. All values can be changed in the UI.

**Youth games and music (issue #425):** the game events of the sound board can name a second list, `youth_playlist_id`, that a youth game plays instead of the event's normal list (automatic event and key alike; docs/SOUND.md "Youth games"). Youth games are the built-in modes U17, U15, U13, U11 (Freundschaftsspiel, Kleinfeld, Turnier Gruppe, Turnier Platzierung), U9 and U7, and the games of the U11, U13 and U15 in the Celtics Cup 2026 (4.12). U20 (also in the cup), Senioren, Bayernliga, Freundschaftsspiel, Hobby, Training and every custom mode are not.

### 4.2 Clock

* Elapsed time counts up internally, the board can display up or down.
* Start, stop, set to mm:ss, ±1 s, end period, next period.
* Last minute on the panel (#423): the board gets hundredths about every 55 ms at most; the panel's control display (Spiel, Verlauf) counts them on every
  screen refresh between two state messages, from `clock.remaining` (the time left to the millisecond) and a local monotonic clock. The server stays the
  only truth: each message corrects the value, a small correction never makes the shown value run backwards (it holds until the clock has caught up),
  a bigger one (clock set) is shown at once. A stop shows `clock.display` exactly; it never runs below 0.00 and stops after 1 s without a message.
  Outside the last minute, with the clock stopped, in a hidden view or tab nothing runs per frame; the aria-label changes once per second at most. The
  virtual scoreboard view keeps showing what the board shows. The scoreboard line is not touched. Code: `stadionuhr/web/panel/livetime.js`.
* At period end: clock stops, intermission countdown starts (or game ends after the last period).

### 4.3 Penalties

* Run on game time only, locked to the game clock: a penalty expires at a game-clock instant (2:00 entered at 0:33
  ends at 2:33). Every running penalty and 10-min row has the clock's sub-second phase, so its shown second changes
  in the same tick as the clock's (count up or down, tenths in the last minute), on the panel and in the XD
  telegrams. Whole seconds as entered or edited (add, ±1 s, ±10 s, typed time), the fraction follows the clock; a
  penalty that starts later (queue, second half of a 2+2, a 10 after its minor) starts at that clock instant.
* A manual clock correction moves the penalties with the game clock, as in hockey-online (#71): penalty state is a
  function of game time. Set back to T, the board shows exactly what it showed when the game time was T: every running
  penalty and 10 has the time it had at T (so n seconds more for a set back by n), a penalty that ran out after T
  comes back with end minus T, a queued penalty that moved up goes back to the queue, a 2+2 is in its first minor
  again, a 10 waits for its minor again. Set forward, they run on (a penalty expires because of the set, the next one
  starts at that expiry, however many expiries the jump passes). Never a horn.
* Every penalty and every operator action keeps the game time it was made at (owner decision, as hockey-online): set
  back to T before that time, a penalty entered later is not shown (not in a row, not counting, not queued) and starts
  with its full time when the game time reaches its start again; what the operator did by hand later (cleared,
  released by a goal, edited) is not done yet at T and happens again at its game time. Nothing is moved to T. An
  action entered after a set back goes before the later ones in game time.
* A goal is an action of its game time too: played again, it looks at the power-play rule at that game time (which
  minor is released, if any). A goal that is taken back ("goal minus one") is gone from the game: the
  penalty it released runs again as if the goal never happened (use "undo release" only for a release by a goal that
  stays); a goal that waits for its game time after a clock set back and is taken back never releases anything later. Replaying a goal never changes the score and never announces a release or a horn. "Minus one"
  removes the goal the operator entered last for that team (entry order, not game time, so after a set back a goal
  that waits for its game time is not preferred; this is also the goal row the Spielverlauf hides) and records nothing
  itself; its "undo release" goes with it, and an "undo release" applies only to the release of its own goal. A
  team with no goal of this period behind its score (an earlier period) loses none. A typed score (`set_score`: the
  remote, `/api/score` with a value) changes the shown score only, as before: it never removes a goal and never
  touches a penalty.
* After a "minus one" of the newest goal (one that had happened) no older goal's release is on offer; the take-back
  stays in the list as a marker at its own place and game time (so the offer is the same at every game time). It carries
  the id of that goal and removes only the release of an older goal, never one of a goal entered later (also at an
  earlier game time), and never a release that a recorded "undo release" still waits for (the operator's undo wins). A
  goal that still waits for its game time and is taken back leaves no marker.
* A penalty typed into a free slot (also a typed time of 5 or 10 minutes) goes back into that slot when it is free at its
  game time; if another penalty has taken the slot after a clock set, the typed one goes to a free slot, else to the head
  of the queue (like an "undo release"), and is never written over the penalty in the slot nor dropped.
* A penalty aimed at a free row (`slot` 0 or 1 of `add_penalty`, `POST /api/penalty/add`, #262: a tap on a free penalty line) goes
  exactly there; a taken row is refused (409, nothing changes) and a 10 has no clock row (400). It is recorded with a "free
  slot" guard: if another penalty has taken that row after a clock set, the replayed entry takes the default seating (first free
  row, else the tail of the queue), unlike a typed time (a hand fill), which goes to the head of the queue.
* "Undo release" never overwrites a penalty that filled the slot meanwhile (unlike before #71): the released penalty
  goes to a free row, else the one in its row moves to the head of the queue.
* Implementation: the board keeps a checkpoint of the penalties at the start of the period and the list of the
  operator's penalty actions with their game times; a set back to T restores the checkpoint and plays it forward to T
  with the same code that plays the game (the autosave format is unchanged: a restore is a new checkpoint). Each
  penalty has a stable id (`pid`, the 10-min rows `mid`) that survives this; it is not saved. Limit: a set back to a
  time before the checkpoint (after a restore of the autosave) cannot undo anything; every counting time gets the n
  seconds, never above its full length. A restore of the autosave also forgets what waits for its game time (a
  penalty hidden by a set back is not in the save, whose format is unchanged); a game mode or period length change
  keeps it. Not in the intermission after a
  period end (the clock is made ready for the next period) and not for a period length change.
* An early period end ("Drittel beenden" at 15:33, or "Nächstes Drittel" from a period that is on or from a break in the
  middle of it) skips the rest of the period, and the penalties run on to the period's nominal end as in hockey-online
  (#206): what expires in the skipped time ends, what starts there (a queued penalty, a 2+2 second minor, a 10 whose
  minor ended, a reserve 10 that gets a lamp) starts and runs there, and only the true remainder carries into the next
  period (also into an overtime). It is the same as playing on to the end. "Undo period end" and a set back to 15:33 play
  the penalties again to 15:33. The confirm question of an early end says so when a penalty would expire: "Drittel jetzt
  beenden? Die restliche Zeit wird übersprungen. Strafen laufen bis zum Drittelende weiter, abgelaufene Strafen enden."
  The panel works this out from the unrounded `clock.elapsed_exact` (#211).
  A natural end (the clock runs out) and a sudden-death goal are unchanged: the penalties stand where the game time stood.
  Both buttons write the same journal entry: `period.end` at the nominal end of the period (gs = the period's end on
  hockey-online's period grid, elapsed = the period length), wherever the clock stood.
* The "10 Min" lamp switch off (`POST /api/tenmin`) clears both 10-min rows; a 10 of the reserve list takes a freed lamp,
  and a 10 that begins to count because of it (its call's first 10 was on a cleared lamp) begins at that game time, so it
  ranks after the 10s that ran before it. The clearing is a recorded penalty action: a clock set back to after it keeps
  the rows cleared, one to before it shows them until the game time reaches it again (the manual lamp is not replayed).
* Running 10s rank by the period and game time they began (a 10 that began in period 1 ranks ahead of one that began
  in period 2); a save keeps both, an older save works them out from the time left.
* Two running penalties per team, more wait in a queue and move up when a slot frees.
* A power-play goal ends the shortest running minor of the team that conceded.
* A game event entered by the operator stops the running game clock at the moment it is entered (#355): a goal (plus
  one: panel, Spielverlauf, remote), a new penalty (panel, remote), a goalie change (`/api/goalie`: empty net, goalie
  back) and a timeout (as before). It is the same stop as the Start/Stop key (stoppage music after the event song, the
  stop anchor to hockey-online, the last-minute blink) and the journal writes the key's `clock.run` first, then the
  event's entry at the same game time. Not in a running-time mode (Bruttospielzeit: U7 to U11, Training; a timeout is
  an explicit pause and still stops), not a clock that has just run out (the period ends by the clock), never while
  recorded penalty actions are played again after a clock set. A stopped clock stays as it is; minus one, a typed
  score, penalty corrections, clears and undo, goalie-entry corrections and undo never stop or start the clock.
* 10-min misconduct runs on game time and lights the "10 Min" indicator; it is never on a penalty row (#249).
* 10-min rules as in hockey-online (`penalty-model.ts` `takesSlot`, `disciplinary.ts` `disciplinaryStart`, `servesBefore`,
  `sameCall`; #203): a 10 never takes a penalty slot and always counts in the state. A **call** is every penalty of one
  player of one team entered in the same game second of the same period (a penalty carried from period 1 at 19:59 and
  one entered at 19:59 of period 2 are two calls), in any order, as separate actions or as one "2+10" (`POST
  /api/penalty/add` with `misconduct: true`). The members of a call with a 10 share an internal chain id (a later
  member of the call joins it; chains of the call merge; a minor of the call that a goal released belongs to it too, so
  an undo of that release makes its 10s wait for it again). A 10 alone starts at once. A 10 of a call with time penalties
  starts when the **last** of them ends (2+5+10: after the 5; 2+10 and another 2 of that second: after both 2s; both
  halves of a 2+2; a held 2; also while a 2 waits in the reserve). A second 10 of one call starts when the first ends
  (`servesBefore`: the one that has begun, then the shorter, then the order of entry; a save keeps that order and each
  penalty's game second and period, so a member entered after a restore in the same second still joins its call; a save
  from before has neither, so nothing joins its penalties). A 2+10
  without a number is one call by its chain only. Minors of the same player from other calls (another second) neither
  delay nor pause it; renumbering a minor changes nothing. A waiting 10 counts nothing and keeps its whole time; a 10
  that has to wait because a member of its call joins it in the same second waits with its whole time, and a time the
  operator typed for it is kept. Once a 10 counts ("started") it never waits again. The only way back is undoing a goal
  release: the minor and each 10 of that minor's call come back and wait again with the time it had at the release (by
  its id; 10s of other calls are not touched). Saves from before this load as they are (a 10 that waited by number only
  counts from the load on). The panel requires a player number for every kind with a 10 (2+10, 10): a misconduct
  without a number is not valid on the scoresheet.
* Where a 10 sits (#203, `Team.arrange`, run after every change: add, tick, release, undo, edit, clear, number edit, 10 min
  off, load, the end of a lamp's dark gap; a function of the penalties and the lamps they hold, so a replay agrees): the
  two 10-min lamps are beside the two penalty rows (lamp i beside row i). In this order:
  (a) a running 10 of a player with a minor on row r takes lamp r (one per row, that player's 10 that began first);
  (b) the other lamps go to the running 10s by the game time they began (never their time left, so a time edit changes
  nothing). A running 10 that holds a lamp keeps it (#249: holders are sticky; a lamp never jumps from one running 10 to
  another, so a third 10 takes exactly the lamp that freed). Only (a) takes a lamp from its holder; the displaced holder
  takes the other lamp if it is free (not in its gap, held by no running 10), else it counts in the reserve list. A
  running 10 without a lamp takes a lamp whose row has no minor first, then one whose row a waiting 10 of that row's
  player does not need, then the lowest free lamp;
  (c) a 2+10 (a waiting 10 of the player whose minor is on row r) takes lamp r when it is free; when a running 10 not
  beside row r holds it, that holder moves to the other lamp, only if that one is still free after (b). A lamp still
  free then goes to a waiting 10 by entry (a row without a minor first, then the lowest). So a waiting 10 never pushes
  a running one into the reserve list, and no running 10 is without a lamp while a lamp holds a waiting one. When both
  lamps expire together, both stay dark for their gap, so a new 10 entered then waits up to 10 s for a lamp (decided
  on PR #265: the gap rule stays as is). A 10 without a lamp counts in the reserve
  list (a `queued_penalties` entry with `misconduct: true`, `waiting` false for a running one, its running time; it is
  edited and deleted by `pid` like a minor; running ones first in the order they began, waiting ones behind them) and
  takes a lamp when one frees (hand release, edit to 0, undo, 10 min off: it clears both lamps, then the 10s of the
  reserve take them; after an expiry only when the lamp's dark gap is over, below). A goal releases only minors. The
  relay journal does not list 10s in the reserve as penalty rows, and the screens count only waiting minors as "wartend".
* **The board shows a 10 by its lamp only (#249, owner rule 2026-12-08, the original plan; #203 had shown a running 10 on
  a free penalty row, taken back).** `Engine._board_rows` sends the minors and majors only, so the rows stay free for
  them. A 2+10: the 2 runs in its row, the 10 waits with its lamp dark; when the 2 ends the 10 begins, its lamp lights
  and the row is free.
* **Blink (#249):** in the last 10 s of a running 10 its lamp blinks: lit in the first half of every second the 10
  shows, dark in the second half (`Team.lamp_lit`). The 10's time has the clock's sub-second phase, so the lamp lights in
  the same engine step as the clock's next second (that XD telegram goes out anyway when a row changes) and goes dark
  half a second later: two XD sends per second (2 x 12 bytes, 48 bytes/s, 5 % of the 9600 baud line) only during the
  blink; the XD line still sends only on a change. A stopped clock stops the 10, so the lamp then stays lit (a dark lamp
  would read as an expired one). The operator's "10 Min" switch still lights lamp 1 steadily while no 10 runs.
* **Third 10 of a team (#249):** allowed; the board has two lamps per side, so it counts in the reserve list from its own
  start (it runs at once unless its call still has time penalties to serve, as every 10). When a lamp's 10 **expires**
  (not a hand release), that lamp stays dark for 10 s of game time (`Team.lamp_gap`, saved in game.json as `lamp_gap`;
  an older save has none and loads as before); no 10 takes it in that time. At the end of the gap the first 10 of the
  reserve list, if it still runs, takes that lamp and keeps it until it ends, with the same blink. A third 10 that
  expires while it waits for a lamp simply ends. A time typed by hand onto a free lamp ends its gap; the 10 Min switch
  off clears the gaps with the lamps. The gap runs on game time, so a clock set, a replay and a restart agree.
* The panel, the screens and the relay keep the 10 a misconduct (`misconduct_rows` per lamp with `lamp`, `lit` = the
  lamp as the board shows it now, `blink`, `gap`; the reserve entry), never a row of the snapshot's `penalties`, and it
  is never a strength penalty. On the Spiel and Strafen pages the 10-min boxes stay beside the penalty rows: lamp 1
  beside row 1, lamp 2 beside row 2, and a third box beside the reserve row with the first 10 of the reserve list
  ("ohne Punkt" while it counts without a lamp, "wartet" while its 2 runs, "+n" when more 10s are in the list).
  The reserve row itself shows only waiting minors and majors.
* 5+SD (match penalty or game misconduct, "Spieldauer"): the board runs the 5 minutes in a penalty row; "SD" is a
  mark on the panel device only. There is no separate 20-minute game-misconduct kind and no 10-min lamp for it.
* Manual control per penalty slot, for cases the automatic rule gets wrong (for example coincidental
  penalties, or two players serving the same penalty, where a goal must not release anyone):
  * set remaining time (m:ss) and player number directly, ±10 s
  * key "Aufgehoben", line tag "Aufgehoben (gleichzeitig)" (coincidental, `Penalty.hold`): a goal never releases this penalty, it does not count for
    the power play (an auto pair included, below), and it never appears on the scoreboard penalty rows (the row stays blank, no lamp; #387). It keeps
    running on the panel, in the journal and towards hockey-online. Two plain 2-min minors, one per team, entered in the
    same stoppage (the game clock has not started between them; clock stopped, both on a penalty clock, no other
    penalty of either team in that stoppage) are marked by themselves. One tap on the key takes back both halves of
    such a pair together; a hold set by hand toggles alone. A third penalty entered in that stoppage ends the
    automatic marks of the pair (a hand hold stays); clearing that third penalty again does not bring the marks back,
    the operator sets them by hand on the key. Removing one half of an auto pair by hand (clear, or a time of zero)
    takes the mark off the other half too, so it shows and counts again. Strength of an auto pair (owner decision
    #422, BEV rule as in hockey-online, replaces the 4 against 4 of #387): a coincidental pair never changes the strength,
    at full strength (5 against 5) and when a team is already short (5 against 4 with one more penalty for one team,
    not 4 against 3); no power play, and a goal releases neither half. This holds after taking the pair back and marking it
    again, after a restart and after "Uhr stellen". A hold set by hand never counts either. The board and the virtual
    scoreboard view hide the pair. Taking the pair back, a third penalty in the stoppage and removing one half end the
    marks, so the halves are plain minors again (a goal releases them as usual). Majors, 2+2, 2+10, 10s and running-time
    modes are never marked by themselves. The decision is kept, not worked out again: each entry records whether it marked
    a pair (a clock-set replay follows it), and the autosave keeps the stoppage of every penalty and the clock's stoppage
    count, so a resume pairs and unpairs as without it. A save or a recorded action of v1.9.7 with its `counts` or
    `counted` flag still loads; the flag is ignored and the pair loads as 5 against 5.
  * release a slot immediately
  * undo the last automatic release, restoring the remaining time
  * switch automatic release off entirely
* The original controllers cannot do this. Today the timekeeper clears the penalty and counts by hand.

### 4.3a Team crests

* A crest is a PNG or SVG up to 1 MB, uploaded, fetched from a public URL or picked from the crest library.
* The library keeps every crest that was set, at most **50** entries. When it is full the oldest unused crest is
  removed first; a crest that is currently a team logo is never removed. An uploaded SVG with scripts, links or
  other unsafe content may still be set as a team logo but is not added to the library.

### 4.4 Timeout

* 30 seconds (IIHF/DEB), one per team in standard presets, configurable 0 to 3 and 10 to 120 s.
* Calling a timeout stops the clock. Starting the clock ends the timeout.
* Taking a timeout back (#370): holding the team's Auszeit key for 2.5 s (Spiel page, Verlauf, phone; no question, a bar
  fills the key while held, then the toast "Auszeit zurückgenommen") calls `POST /api/timeout/undo {team}`: the team's
  last timeout is taken back, a running one ends like a cancel (sound as after a cancel; the clock stop it caused stays),
  the count stands as before, the journal writes `timeout.undo` (its `target` the `timeout` entry) and the Verlauf drops
  that row. 409 when the team has none to take back; gated like `/api/timeout` (multi-field). A short tap is unchanged;
  a key with no timeout left stays enabled (looks off, a tap does nothing) while the team has one to take back. Works
  before the first faceoff: the game is untouched again. Not sent to hockey-online (tk.v2 has no retract for a timeout).
* Where the board shows the timeout countdown is open (likely via the XD 280 30" key).

### 4.5 Horns

| Horn | Trigger | Signal |
|---|---|---|
| Shift horn | Every full interval (default 60 s) of game time, only while the clock runs | 1 blast |
| Period end, not the last regular period | Clock reaches the period length (or "Drittel beenden") in a period that is followed by another regular one | 1 blast |
| Period end, game over | The last regular period, the overtime, a sudden death goal, the shootout (#424) | 3 blasts |
| Period end in a mode with the shift horn | Every period end, also a middle one | 3 blasts |
| Intermission end | Intermission countdown reaches 0 | 1 blast |
| Timeout end | Timeout countdown reaches 0 | 1 blast |
| Intermission warning | 3 minutes (`intermission_warning_s`, 0 = off) before an intermission ends | one 3 s blast |
| End of the warm-up | 15 min before the planned start of a game from the Eisplan (#420, 4.11) | one 2 s blast |
| Manual | Horn button (HUPE), held | As long as it is held (at least 0.3 s, at most 10 s, then 2 s of silence) |
| Manual (API, remote) | `POST /api/horn {pattern}` | short 0.9 s, long 1.5 s, end 3 x 0.9 s |

**Intermission warning (#253).** Once per intermission, one 3 s blast (the "f" stream, pattern `warn`, played on the devices too) 3 minutes
before it ends. Preset field `intermission_warning_s`: 180 for DEB Standard, Bayernliga, U13 to U20, the Freundschaftsspiele and Hobby
2×30; 0 (off) for U11, U9, U7, the U11 tournaments and Training. A custom mode sets it in the editor; the game switch is Modus > Hupen
(`POST /api/horns {intermission_warning}`). It does not sound in multi-field mode, test mode, line test, with "Tafel nicht ansteuern",
in Eisdisco or Gott-Modus, in a manual break inside a period, when the intermission is not longer than the warning, when it is skipped, or
more than 10 s late (a loop stall). It never replays: the flag lives in the countdown and a restart restores only what is left. Like the
pregame horn it waits out a held horn, a rhythm or a queued manual blast. The Celtics start tile defaults to DEB Senioren (15 min break);
the stored `default_preset` still wins.

**The pattern of #424.** One blast ends a break and a regular period but the last (1st and 2nd of three, 1st to 3rd of four);
three blasts end the game: after the last regular period (a one-period game ends with three), the overtime, the sudden death goal
and the shootout. A mode with the shift horn (the minute horn) has three at every period end, the end of a break stays one.
The same pattern goes to the devices (event `horn`, `pattern` `short` or `end`; "Hupe hier abspielen" and the browser play one
or three blasts). On the board one blast is the automatic horn "e", whose length the board fixes; three blasts are the "f"
stream of the manual horn (3 x 0.9 s, 0.35 s apart), because "e" cannot be repeated at a known interval. At a period end of a
running clock the sequence keeps its recorded order: with one blast "e", stop, dark; with three blasts stop, dark and then the
stream, without "e". The 2 s horn of the warm-up (#420), the 3 s warning, the timeout end and the manual horn are as before.

A manual clock jump of more than 5 s never sounds a horn. On the board the automatic horns are "e" (timed by the
board) and the manual horn is the "f" stream of the T7 key (docs/PROTOCOL.md); every horn also plays on the
devices that have "Hupe hier abspielen" on (Web Audio). The Pi's own audio plays no horn.

**Held horn (lease).** Press starts a lease with a hold id chosen by the panel (`{"type": "horn_hold", "id", "on":
true}` on `/ws`, or `POST /api/horn/hold {id, on}` without a WebSocket; operator only), the panel renews it every
250 ms while the button (or Space/Enter) is down and sends `on: false` on release. The server stops the horn when no
renewal arrived within 0.7 s, on release, when the holder's WebSocket closes, and when the blast reaches 10 s; a
quick tap still sounds 0.3 s. A blast runs from a press until the horn has been silent for at least 0.5 s (as the
engine sees it): a release with a new press right after it, or a second operator taking over within 0.5 s, continues
the same blast and is capped 10 s after it began; a press after 0.5 s of silence starts a new one. After the cap no
lease sounds for 2 s (cool-down): a press in that time is refused and its id spent, so a scripted client cannot keep
the horn on. The horn sounds while any lease is alive (two operators). An ended id never restarts (a late renewal):
spent ids never age out, the server keeps the 4096 most recently touched, and a refused renewal touches its id, so an
id that keeps being renewed (an object resting on HUPE) is never forgotten. A release of an unknown id spends it too
(an HTTP release that overtook its press), and so does a press refused as `cooldown` or `busy`. `/ws` answers a refusal with `{"type": "horn_hold_ended", "id", "reason"}`, `POST
/api/horn/hold` with `{"id", "active": false, "reason"}` (`operator`: not allowed, `/ws` only since HTTP answers 401;
`ended`: spent; `cooldown`: after the cap; `busy`: 32 leases held); the panel then ends the hold (stops renewing, the
button comes up), over either path. The panel also ends the hold on pointercancel, focus or visibility loss, a lost
link, and when the button leaves the page. The `/ws` role check runs in the threadpool (it may write the device's
last-seen time), never on the event loop. The engine publishes `{"type": "horn_hold",
"on"}` on each change and `state.horn_hold.on`; the devices play one tone from on to off. On the XP line the engine
sends back-to-back "f" ETX in 50 ms chunks (24 telegrams), the next chunk handed to the TX thread when the previous
one has left the line, so a release stops the board horn within one chunk; time and score telegrams queued meanwhile
go out between two chunks. Routes only change the lease; nothing waits for the serial line. On a line that switches
a driver-enable pin (`--de-pin`; the deployed setup has none) every frame, a horn frame too, raises DE, waits the drain
time after the flush and drops DE, so there a horn frame is written whole (no gaps in the horn; not tested on
hardware). Without a DE pin the TX queue also writes any horn stream longer than 50 ms (`protocol.HORN_CHUNK_S`) in
pieces of whole "f" telegrams, back to back, and checks its gate between two pieces: entering the test mode (#223)
then cuts a long manual blast within 50 ms. On a DE line enter waits (at most 2 s) until the write on the wire has ended.

### 4.6 Overtime and shootout

* After the last period (phase "final") the operator may start an overtime (`POST /api/game/overtime`, minutes
  default from the preset: 5 for DEB senior and BEV, 0 = none stated so 5 is used unless the operator sets it)
  or a shootout (`POST /api/game/shootout`), or end the game (`POST /api/game/end`).
* **Abort** (#207, #233, `POST /api/game/abort`, operator, same origin): a running game (past the faceoff: a period, a break,
  a timeout or the shootout; 409 in the pregame and when final) ends at once with `final_reason` "aborted" (clock, break and
  timeout stopped, no end horn, no game-end sound) and is then removed completely. The abort comes first, so what a game end
  reports is kept: the journal writes `period.end` (a live period) and `game.end` `{reason: "aborted"}` into the aborted game's
  epoch (its history stays on the card), and hockey-online gets the period end (the relay has no reason field and takes no
  `game.end`; the entry is in the outbox before the clear). Then the clear of "Neues Spiel" (`POST /api/reset`): a fresh game
  in its pregame, the board in its idle state (only the time of day, 4.8), a new journal epoch, a running test or practice
  game ends, the link to the hockey-online game ends (as with "Neues Spiel"); the stored game is discarded
  (`game.discarded.json`), so no "Spiel fortsetzen" is offered. Unlike "Neues Spiel" the abort keeps "Tafel nicht
  ansteuern" (board mute) as it was: a muted board stays dark. Abort and board reset happen under one hold of the board
  lock, so no engine step, state broadcast or relay sample sees the aborted final (no final frames go out). Once the abort
  is taken the clear always finishes; a step that fails (a test game whose journal cannot end on a full card) is logged and
  named in `warnings` of the 200 answer, which the panel shows. The panel goes to Start, which shows no game bar. Nothing can
  be reopened. **"Verwerfen"** of the stored game (`DELETE /api/game/saved`, owner decision 2026-12-08: "Spielstand und
  Strafen gelöscht, nur noch die Uhrzeit"): the request states what the question showed, the save's `id` and `live` (the
  game on the board). The start page offers the stored game only while no game is on the board (a live game is removed
  with "Spiel abbrechen"), so its question always says `live: false`: the file is discarded and the board gets its idle
  telegrams again (only the time of day; score, period and penalties dark), so nothing of the discarded game stays on it
  (after a restart the board may still show it). The board is never reset there: no new journal epoch, a test or
  practice game and its link stay; a fresh game begun but not started goes back into the pregame as "Zurück ins
  Pregame" does; the pregame itself (its mode, a prepared warm-up countdown, hockey-online offers) is not touched.
  `live: true` removes the game on the board like the abort, only when it is the stored game itself, unchanged since
  that autosave (an old id never removes a newer or unsaved game). Checked under the board lock in the same hold as the
  change, and abort, discard and "Spiel fortsetzen" run one at a time: a game that went live since (another device
  resumed or started one, also before its first autosave), a stored game that changed, a game on the board that is not
  the stored one, or a game another removal already took is answered with 409 `changed` and a `reason` (`live`, `gone`,
  `saved`, `unsaved`) and nothing changes; the panel shows its own text for the reason and loads the card again.
  Concurrent removals clear once (one `game.end`, one new epoch).
* **A game is never replaced without a question** (#442, `stadionuhr/gameguard.py`, one place for every route and device).
  Two things can be at stake, and the server answers 409 until the request names the very game the operator saw
  ([API.md](API.md#the-question-before-a-game-is-replaced)):
  * *The game on the board* (it has begun and was not ended by "Spiel beenden"; also a warm-up that runs, a practice, a test
    game): a mode, "Neues Spiel", Eisdisco and the like take it away, 409 `game_begun`. It is stored as it was in that moment.
  * *The offered game* (below): the next game takes its place on the card, so the action that makes the game on the board the
    one to store asks, 409 `stored_game`: the countdown started by hand, "Pause" in the automatic warm-up, "Spiel beginnen", a
    start or a correction of the clock or the period. One question counts for one next game. It only ever comes while nothing
    has happened on the board: goals, penalties, clock, breaks and overtime of a running game are never asked about. A mode,
    Eisdisco and a practice leave the offered game where it is and do not ask about it. In Eisdisco, Freier Lauf, Eiskunstlauf
    and Training an action that begins a game ("Spiel beginnen", the period, a break, a clock correction) asks the same
    question; nothing asks in a practice.
  The panel asks once, with the game in the question. Where it asks anyway (a mode over a running game, "Trotzdem beginnen",
  an entry of the Eisplan) it names the game at once and there is no second question; a game that another device began
  meanwhile has another name and is asked about by itself.
  **The offered game** is found in one place (`Engine.offered`), and the question, the card of the Start page, the anchor hold and
  the age limit all go by it:
  1. the stored game (`game.json`) when it is *unfinished*: something happened in it and it is not over. A tie after the last
     period in a mode with an overtime is unfinished too;
  2. else the game that another one replaced last (`game.replaced.json`) when that one is unfinished: "Vorheriges Spiel
     fortsetzen";
  3. else the stored game when it can be resumed but nothing is at stake in it: an untouched 0:0, also with a warm-up countdown, a
     game whose last period ran out (it can be reopened), a hockey-online test game. It is offered and never asked about.

  A game that is over ("Spiel beenden", an abort, a shootout, sudden death) is not offered. A game that is more than 4 h old
  is not offered either (when the clock is synchronised); a save written without a synchronised clock ages from the first look at
  it with one (`aged_from` in the file).

  Nothing unfinished leaves the card without a question that named it, "Fortsetzen", "Verwerfen" or the age limit. The first
  save of the next game moves the stored game to `game.replaced.json`; so it comes back when the next game was a mistake or is
  over, with its own game number. There is one replaced game; the one before it, which a question had named too, becomes the
  discarded copy (`game.discarded.json`, the way back by hand). A countdown by mistake, "Neues Spiel" or a restart never
  hides an unfinished game. While a game is offered and no new one has begun, no clock anchor goes to HockeyOnline; the hold
  is on before the board is reset, at every start, and again after "Zurück ins Pregame".

  **The resumed game has its own teams** (`stadionuhr/gameteams.py`): every save holds the names, short names, crests, jersey
  colours and the colour chosen by hand of both sides, next to the mode in the board's state; the crest pictures are kept in
  `game-teams/`, so a crest that was deleted since comes back too. "Fortsetzen" puts them back on the board, the panel and the
  history, whatever changed them since: the next game, an entry of the Eisplan, another mode, by hand. The team library is
  neither read for this nor written. The teams of a linked HockeyOnline sheet win when the sheet sets others than at the time
  of the save. A save of 1.9.7 has only names: those come back, and what belongs to another club (its HockeyOnline team, the jersey
  mark) is cleared; the crest stays as it is on the board.
* Overtime is one more period (period digit +1, max 9) with its own length, clock stopped. With sudden death a goal
  ends the game at once (clock stops, phase "final", end horn). Expiry ends it like a period end.
* Shootout (phase "shootout"): attempts per team (`/api/shootout/attempt`, `/undo`), `/api/shootout/finish` gives the
  winner one goal (DEB rule) and ends the game. Reset and preset change clear overtime and shootout.
* The end horn sounds at every period end, also on a manual "Drittel beenden", once per period end and only if the
  period-end horn (or the shift horn) is on (#424): one blast after any regular period but the last (the 1st and 2nd of
  three), three blasts where the game ends (the last regular period, so a one-period game too, the overtime, the sudden
  death goal, the shootout) and at every period end in a mode with the shift horn. The board then gets exactly one
  automatic horn "e" for one blast (first in the period-end sequence when the clock was running, on its own when it was
  stopped) or one "f" stream of three blasts for three (behind the stop and dark telegrams of the sequence, without "e"),
  otherwise none. The blast length of "e" is the board's own (4.5).
* A penalty has an optional player `name`: in the state and autosave only, never sent to the board.

### 4.7 Teams: colour and library

* Each team has a name and short name (config), a crest (crest library id) and a **colour** `"#rrggbb"` (game state,
  `home.color` and `guest.color` in the snapshot, export and autosave). Default per side: home `#1d5bd6` (blue),
  guest `#eef4f9` (white). An invalid or missing colour in a save falls back to the side's default; reset keeps the
  teams, so it keeps their colours too. Set with `POST /api/team/{side}` `{"color": "#c8102e"}`.
* Colour drives the team header on the Spiel and Strafen pages and the team panel of the board view. One helper
  (`web/panel/teamcolor.js`) builds the surface and picks the text colour: the first of white, `#0b1d33`, black with
  WCAG AA contrast (4.5:1) on the colour, and the gradient ends are limited so AA holds on the whole surface. The
  colour dialog offers 12 hockey colours to tap and "Eigene Farbe" (hue, saturation, lightness sliders).
* **Team library** (`stadionuhr/teams.py`, `<data>/teams.json`, atomic writes): a club has an entry with name, short
  name, abbreviation (`abbr`), `aliases`, home colour, away colour (`color_away`), crest (a crest library id; a pruned
  crest only means no crest), `ho_team_id` and `used_at`.
  **Identity: the club is its normalised full name, or an exact abbreviation or alias.** A name is matched folded (case
  and umlauts ignored, whitespace normalised), exactly, never fuzzy or by substring. The short name is NOT an identity:
  two clubs may share a short name and stay two entries. `ho_team_id` (the hockeydata team id, latest seen) is an
  attribute, not the identity (ids change per season and division).
  **Entry id.** The API id of an entry is a random 12 hex character id stored in the entry (`teams.json`), stable across
  restarts and never reused after a delete, so a stale `DELETE /api/teams/{id}` is a 404 and never removes another
  club. Loading `teams.json` never merges or deletes; each entry gets an id once (the file is saved at once).
  **Board side edits never write library fields.** `POST /api/team/{side}` changes the side only (name, short name,
  colour, jersey; a colour on a club is the one-game colour). Its library effects are exactly: an unknown name creates a
  new entry (colour from the sent colour, else the side's home colour, else the side default; no away colour); a known
  name (full name, abbreviation or alias) loads that club onto the side (short name, crest, hockeydata id, jersey colour)
  and only makes it the most recently used; the hockeydata link of a club may be set.
  **Library edits only via `PATCH /api/teams/{club_id}`** (fields `short`, `abbr`, `aliases`, `color_home`,
  `color_away`; only the fields sent change, the name never does). Errors: 409 `alias_taken` (an abbreviation or alias
  that names another club), 404 `unknown_club`, 503 `library_unavailable`. `POST /api/teams` for a known club is
  409 `exists` (it never merges). Applying an entry (`POST /api/team/{side}/library`) takes exactly the picked id.
  **Recency (`used_at`) is best-effort.** Loading a known club (by name, from the list, or a hockeydata pick of an
  existing club) still succeeds when `teams.json` cannot be written: the side is updated, the recency update is skipped
  and logged once. The same holds for the fill of a missing hockeydata id or crest of a known club and for the board
  route's `ho_team_id` (written only when it changed). Creating a club or any explicit library edit answers 503
  `library_unavailable` and changes nothing.
  **Crest changes of a side** (`POST /api/team/{side}/logo`, `/logo/url`, `/logo/library`, `DELETE .../logo`) always stand:
  when the club's library entry cannot be synced, the answer is still 200 with `library_synced: false` and the panel
  shows a short hint. A backup restore of `teams.json` writes and reloads under the library lock.
  The aliases field of the team dialog splits on newlines and semicolons only, so a comma inside an alias stays.
  **One-game colours** (the side's colour on a club, jersey `custom`) belong to the game, not the club: they reset on a
  new game, a new mode and on leaving Eisdisco.
  **Unreadable `teams.json`** (not valid JSON or wrong shape) is copied to `teams.json.corrupt-<UTC>` before it is
  overwritten; the library starts empty.
  Names are at most 48 characters, short names 5.
  Ceiling `MAX_TEAMS` = 200: the least recently used goes first, never a team in the game. `crest_in_use` (crest
  prune) counts the crests of both game teams and of every library team.
* **Colour from the crest.** A team that gets a crest (hockeydata logo, upload, URL) and has no colour chosen by the user
  takes the dominant saturated colour of a PNG crest (`crests.dominant_color`: transparent, near-white, near-black and
  grey pixels ignored, 12 hue buckets by pixel count; nothing qualifies = the side default). The PNG is decoded with
  zlib (Pillow is not a dependency of the clock). An SVG crest leaves the colour alone. The colour dialog shows the hint
  "aus Wappen" while the colour is the automatic one. A colour set by the user (`POST /api/team/{side}` with `color`)
  sets `color_custom` on the game team and on the library entry; no later crest change, pick or hockeydata load
  overwrites it (`color_auto` marks the automatic one).
* **Team picker** (Modus page, tap the team row; `web/panel/teamlib.js`): ONE search list. Local library teams first
  (most recently used; prefix, word start, substring, exact short name before all; umlauts and case ignored), then
  hockeydata teams from the cache (tagged "Liga" with their league). Below the list: "In Liga suchen" and "Eigenen Verein
  anlegen" (name, short name, colour, optional crest from the crest picker; it goes into the library). A team without a
  crest shows none (no initials) in the header, the board view and the list. Admins can delete local entries.
* **Hockeydata teams** (`stadionuhr/hdindex.py`), per league and on demand, no timer, no background work:
  * "In Liga suchen" lists the bundled division catalogue (`stadionuhr/data/hd-divisions.json`, 131 divisions: German
    league divisions only, no tournaments or national teams, each answered by hockey-online on 2026-12-26; #547), offline. A saved
    league that hockey-online refuses (HTTP 400) is named in plain words so that another one can be chosen. Opening a
    league fetches its teams once (Standings; Schedule as fallback) and caches them in `<data>/hd-teams.json` with the
    long and the short name as hockeydata sends them (a missing short name stays empty). A cached league is used without
    any age limit until
    "Liste aktualisieren" refetches it. Cap `MAX_LEAGUES` = 100, least recently used first. Cached teams also show in the
    local search.
  * Picking a team downloads its logo once (1 request per team logo, cached in `<data>/hd-logos`, a body under 200 bytes
    or a 404 is "no logo") into the crest library, derives the colour, and stores the team in the library with
    `ho_team_id`. A pick of a club that is already in the library is matched in this order: hockeydata id, then full
    name, abbreviation or alias, then the short-name route (only clubs without a hockeydata id). It loads that entry
    unchanged (a missing crest or hockeydata id is filled in, best-effort like the recency: when the library cannot be
    written the club still loads and the fill is skipped; no colour, short name or name is overwritten; a club that
    already has another hockeydata id never gets a second one, and no two clubs share a hockeydata id).
  * Backends: `hockeydata` (default once a key is set) calls `api.hockeydata.net/data/ebel/{Service}` with the public DEB
    key (by precedence: set in Admin > System, a backup secret `hd_key`; env `STADIONUHR_HD_KEY`; `HOCKEYDATA_API_KEY` in
    the module; stadionuhr/hdkey.py), `referer=deb-online.live`; `hockeyonline` uses
    hockey-online's keyless `/api/hd/v1` routes (base URL configurable) and is the fallback when the key is empty or
    hockeydata answers 401/403 or a key error. Hosts are allowlisted, redirects are not followed, requests time out
    after 10 s, bodies are capped (4 MB data, 200 KB logo); a body shorter than its Content-Length is an error and never cached, and a cached logo that is not a complete PNG (no IEND at the end) is deleted and fetched again. A 429, a 5xx with Retry-After or a timeout stops and blocks
    further requests until Retry-After (default 60 s; an HTTP date without a zone is UTC). A 5xx without Retry-After
    fails only that request: the league falls back to its Schedule and other leagues are not blocked. 401/403 counts as
    a key rejection only from hockeydata; from hockey-online it is shown with its status. A server that accepts and never answers, or
    drips its headers, is a timeout: once the deadline has passed, whatever error the cut connection causes counts as
    one. A caller that waits for the same league or logo in flight gets the first caller's error, and a refresh that
    joins an open in flight still forgets that league's "no logo" answers. One log line per league load, counts only.
  * Errors in the panel are German and name the service (hockeydata or hockey-online): no internet (no DNS, no
    route, connection refused; cached leagues stay usable), timeout (with the 10 s limit), certificate (a hint to the
    device clock), interrupted connection, and the HTTP status (429 busy, 5xx server error, other codes as such). The
    text or number of an OS error never reaches the panel. A complete answer with `Connection: close` is read to its
    end without touching the socket that http.client already closed (#247: "[Errno 9] Bad file descriptor").
  * Cost: 1 request per league the first time it is opened (2 at most with the Schedule fallback), none afterwards until
    "Liste aktualisieren", plus 1 request per team logo the first time it is shown or picked.

### 4.8 Idle clock (time of day)

* **Idle** = pregame in mode "Uhrzeit" (4.11) and `Scoreboard.is_pristine()`: phase "game", period 1, clock never started (or reset), elapsed 0, no score,
  penalty, misconduct or timeout, no intermission. That is the state at power-on, on the start page and mode selection
  (the server does not know which page the panel shows, so idle depends on the game only), and after a reset that
  follows a final. A final result (phase "final") is never idle: the result stays on the board until the reset.
  Any game entry (mode chosen and clock set or started, score, penalty, period change), "Spiel beginnen" or the
  pregame mode "Countdown" leaves idle at once.
* While idle the main clock telegram carries HH:MM (24 h, Europe/Berlin, zero padded) in the mm:ss digits, status 1
  (running layout, red "stopped" lamp off): `a1945?=????001` ETX = 19:45. It is sent at the minute change, aligned to
  the wall clock (the engine step runs every 50 ms), twice 40 ms apart: **2 telegrams per minute**, nothing in
  between (a running clock sends 2 per second). **Only the time of day shows** (owner decision 2026-12-08, reversing the 0:0
  of commit d4e7f2e, which had replaced the blank score of 2026-11-22): while idle the score digits and the period are dark
  (the blank score telegram `b????????? `, the one of Eisdisco and of multi-field mode) and the XD penalty rows are blank; no
  horn. That holds after power-on, after "Neues Spiel" and after "Spiel abbrechen", and also when no time of day can show
  (the setting below off, or the system clock not synchronised): then the clock digits read 0:00 as before and the score
  stays dark (`Engine.no_game`: Eisdisco, or a pristine game in the pregame mode "Uhrzeit"). The score lights up (`b??0?0?1??`) as
  soon as idle ends: "Spiel beginnen", the first clock start, the pregame mode "Countdown" (the warm-up shows the live
  score as before) or any game entry. Gott-Modus, the test mode, an effect or a line test give the board back to the
  next engine step, which sends the dark idle score again.
* "Tafel leeren" (clear board) while idle keeps the board dark: no minute update relights it until the game state
  changes (`Scoreboard.version`) or the board is refreshed (reset, mode select, TX on); the state carries `dark`.
* Top bar (issue #52): the horn (HUPE, the same size as the other bar buttons: 70 px, 55 px on a small screen, also in the final phase), the hall light and the volume button (speaker and percent, a
  tap opens the slider, closed by a tap outside or after 4 s) sit left of the clock on every page for operators and admins; the Home button is far left.
  On the start page (no game) the panel shows the music strip (now playing, Play/Pause); while a music mode runs, the start page offers "Zurück zu <Modus>";
  the engine accepts a manual horn while the game is pristine.
* Setting "Uhrzeit anzeigen, wenn kein Spiel läuft" (Admin, `idle_clock` in config.json, default on, `POST /api/config`).
  Off: the clock digits show 0:00 stopped as before; score, period and penalties stay dark while no game runs (2026-12-08).
* Time source: system time (NTP via systemd-timesyncd when online). The Pi has no RTC, so the time is shown only when
  `/run/systemd/timesync/synchronized` exists and the year is 2025 or later (checked every 30 s). Otherwise the board
  shows 0:00 as before (score, period and penalties dark while no game runs) and the panel health card says "Uhrzeit nicht synchronisiert" (`clock_synced` in
  `/api/system/health`; null when the host has no time source, i.e. no `/run/systemd/timesync` folder, and the warning
  shows only while the setting is on). The state carries `idle_clock: {active, time, synced, dark}`.
* The HH:MM layout is not captured from an original controller (status 1 and the colon position are those of the
  measured running telegram); to confirm on the real board.

### 4.8a Display off after the screensaver

* Setting "Display aus nach Bildschirmschoner (Minuten, 0 = nie)" (Admin, next to the screensaver, `display_off_minutes`
  in config.json, 0..240, default 30, included in the backup with strict integer validation).
* The panel decides the timing (`screensaver.js`): when the saver has been visible that long it calls `POST /api/display`
  `{on: false}`; the first touch or key, and everything that wakes the saver (running clock, timeout, intermission, any
  game change from a paired phone, Eisplan or hockey-online), calls `{on: true}` first and then hides the saver. The waking
  touch presses nothing underneath. A failed or unsupported off call leaves the saver as it is (a failure is retried after
  a minute, "unsupported" is not asked again until the next saver). Only the kiosk screen itself (host `localhost` or
  `127.0.0.1`) switches the display; a phone showing the panel never does.
* The server switches the display on at every start and the panel at every load (after a restart or reload during the
  off time). Only the panel display is affected, never the LED scoreboard (TX).
* Pi: `stadionuhr/display_power.py` runs `wlopm --off '*'` / `wlopm --on '*'` (DPMS under labwc, the output stays enabled so
  touch still reaches Chromium) with `XDG_RUNTIME_DIR` and the first `wayland-N` socket found in it (the service unit sets
  `XDG_RUNTIME_DIR`). `deploy/kiosk.sh` installs `wlopm`. Without it the fallback writes `/sys/class/backlight/*/bl_power`
  (needs write permission for the service user). Elsewhere it is a no-op that answers `supported: false`.

### 4.9 Eisdisco (mode)

* **Eisdisco** is a mode like a game mode, chosen with its own tile on the start page ("Modus"). While it is active the
  board shows the time of day exactly as the idle clock does (4.8: HH:MM in the clock digits, blank score, no
  penalties, no game clock, no horn on its own) **whatever the game holds**: `Engine.disco` replaces the pristine-game
  test and the `idle_clock` setting, so it also works with that setting off. It needs the same synchronised system
  clock; without one the board shows 0:00 and the Eisdisco page says so.
* `POST /api/disco {"active": true|false, "kind"?: "disco"|"free"|"figure"|"training"}` (operator; a trainer phone only the last
  three, 5.2): either way the game is reset to a fresh one (the tile asks first when a
  game is running, like any mode) and the board is refreshed. The state carries `disco: {active, kind}` (`kind` is `"disco"` or `"free"` while
  active, `null` otherwise; `kind` defaults to `"disco"` and is ignored when leaving). Asking for the mode that already runs changes nothing;
  asking for the other kind while one runs only switches the kind (the fresh game stays). Active stays on until the
  operator leaves: the page's "Beenden" (back to idle, the time of day, and the music stops), picking a game mode
  (`POST /api/preset`), a reset (`POST /api/reset`) or restoring a saved game. It is held in memory only: a restart of the
  server ends it (the board then shows the idle clock).
* While active the XD penalty frames are sent blank even if the game behind it holds penalties. The horn stays available
  (the horn is the top bar's HUPE; the manual horn works because Eisdisco is a fresh game).
* Panel: the page `#disco` (no tab) has the now-playing display, play or pause, next, shuffle, repeat, the playlist editor (no MUSIK STOPP button there). Music: docs/SOUND.md "Eisdisco".
* **Freier Lauf** (public skating) is the same mechanism with `kind: "free"`, not a second copy: `Engine.disco` stays true (so the
  time of day, the blank score and penalties, no game clock (409 "Freier Lauf is on"), no automatic horn, the plain pause and
  every lock that keys on the flag apply exactly as in Eisdisco; the light service reads the same flag and stays off) and
  `Engine.disco_kind` tells the two apart. Owner definition: public skating without music show and without light. Its Modus
  tile is a calm static colour (teal, no glitter; Eisdisco keeps its glitter tile) and its page `#free` is the Eisdisco page
  with its own title and exit ("Beenden"): Play/Pause (a plain pause, never MUSIK STOPP), the playlist pick
  (first pick: the list "Freier Lauf"), volume, the horn. Picking a game mode, a reset or restoring a game ends it like Eisdisco.
* **Eiskunstlauf** (figure skating, Eislaufschule; issue #20) is the third kind of the same mechanism, `kind: "figure"`: no game clock
  (409 "Eiskunstlauf is on"), music only, the board shows the time of day, no light rules, the plain pause. Its Modus tile is a
  flat rose, its page `#figure` is the Eisdisco page with its own title and exit ("Beenden"), first pick: the list
  "Eiskunstlauf" (`eiskunstlauf`). Eisplan titles with "Eiskunstlauf" or "Eislaufschule" suggest it (`mode_kind: "figure"`).
* **Training** (issue #29) is the fourth kind of the same mechanism, `kind: "training"`: no game clock (409 "Training is on"), music
  only, the board shows the time of day, no light rules, the plain pause. Its Modus tile has its own flat colour, its page `#training`
  is the Eisdisco page with its own title and exit ("Beenden") and the button "Trainer-Handy koppeln" (also on the Eismeister
  page), first pick: the list "Training" (`training`). A trainer phone (role `trainer`, 5.2) starts and ends Training, Freier Lauf and
  Eiskunstlauf from its own page `/trainer`, never Eisdisco. A restart after an update brings it back like the other kinds.
* **Memory per mode** (issue #20, `stadionuhr/modememory.py`): every mode remembers the playlist the operator picked and the master
  volume and restores them when the mode starts again: Eisdisco, Freier Lauf, Eiskunstlauf, Training (key `disco`, `free`, `figure`,
  `training`) and every
  game mode (its preset key, also Freundschaftsspiel and the custom modes). It is the config section `mode_memory`
  (`{mode: {"playlist"?, "volume"?}}`, at most 64 modes), so a backup carries it (backup.py validates it, unknown fields refused).
  `GET /api/mode-memory` reads the running mode's entry, `PUT /api/mode-memory {"playlist"}` stores a pick; the master volume is
  noted by `POST /api/sound/volume` and written once the slider rests (2 s). A mode start (`POST /api/preset` without `midgame`,
  `POST /api/disco` entering or switching the kind, the pregame mode change) sets the remembered master volume; the panel
  preselects the remembered playlist. Restoring never plays, never unlocks and never stops anything: MUSIK STOPP stays as it is
  and the operator presses play. The volume is restored only while no music plays (it never jumps under the listeners). The master
  volume is saved under the mode the slider names (`mode` of `POST /api/sound/volume`, "" on the start page and on every page outside a game, Musik tab and mode, e.g. Modus, Mehr, Admin: not saved); a request
  without one uses the running mode, and none while nothing runs; so a volume request without a tag (Stream Deck, remote commands) is not remembered in a pregame that is still untouched. The mode tag must be Eisdisco, Freier Lauf, Eiskunstlauf, Training, "" or an existing preset (built in or custom), else 422. **Tag rule of the panel** (playlist picks, volume and light scenes alike): the start page and the Eismeister page tag "" unless an Eisdisco kind (disco, free, figure, training) runs, then that kind; the pregame page and the Licht page tag the selected game mode (the preset key) whenever the board is in a game mode (pregame, Einlauf, game, also an untouched game after "Spiel beginnen"), and the Eisdisco kind when one runs. The **Musik tab** (owner 2026-11-25) tags the Eisdisco kind when one runs, the game mode only once the board has left the untouched state (a pregame whose warm-up countdown started, "Spiel beginnen", any score, penalty or clock time), and "" otherwise: outside any mode it no longer saves under the last game mode (`musikKeyOf`, panel/player-math.js). The trainer page tags the running trainer kind, else "". The pregame page preselects the mode's remembered playlist. Where the server sets the volume (restore), the sound process decides "unless music plays" against the live player, not the cached snapshot. The **light scene** (the Licht page's scene button switched on last,
  `PUT /api/mode-memory {"scene"}`, label of at most 40 characters) is remembered per mode and only offered: the panel shows one tap
  "Licht wie letztes Mal: <Szene>" on the mode's page (Eisdisco pages, Eismeister, Licht page); the server never presses it and the
  light master switch stays opt-in per game.
* Tab bar (panel): Spiel, Musik, Licht, Modus, Mehr. The Strafen page keeps its route `#penalties` and is reached from the
  Spiel page ("Alle Strafen" under the penalty rows). The tab bar's right end shows the local time (browser clock, HH:MM);
  connection and TX show nothing while fine, otherwise one warning chip that opens a dialog with the details and the action.

### 4.10 Gott-Modus (hidden admin mode)

* **What:** the admin sets every digit of the board freely (0..9 or blank, the only values the board shows), saves
  the picture as a template, plays saved and built-in templates and built-in animations. Code: `stadionuhr/godmode.py`
  (model, encoding, built-ins, store), `Engine.god*` (mode), `stadionuhr/api_god.py` (API), panel `god.js`.
* **Entry:** hidden. Admin, System: tap the version 7 times within 4 s (from the 4th tap a toast counts down); the page
  `#admin/god` is admin only (PIN) like every admin page, and every API route requires admin (operator: 401).
* **Positions** (17 digits, telegram bytes in docs/PROTOCOL.md "Free digits"): clock `m10 m1 s10 s1`, score `h10 h1`,
  `g10 g1`, `period`, penalties `hp1_10 hp1_1 hp2_10 hp2_1` and `gp1_10 gp1_1 gp2_10 gp2_1`. Lamps: `clock` (red lamp left
  of the clock), `home_ten1 home_ten2 guest_ten1 guest_ten2` ("10 Min" lamps). A frame missing a position is blank there.
  The panel draws the board as 2.1 describes it (clock center top, "10 Min" lamps left and right top, penalty rows at the
  sides, score home / period / score guest center bottom). No photo of the board was used: the arrangement follows 2.1.
* **Mode:** exclusive like Eisdisco and only while nothing counts: refused (409, codes `clock`, `timeout`, `intermission`,
  `disco`) while the game clock, a timeout or the intermission countdown runs, or Eisdisco / Freier Lauf is on. Entering
  does not touch the game (score, clock, penalties stay). While on, the engine sends only the telegrams of the current
  frame ("a", "b" on XP, "g", "h" on XD), each only when its bytes change, only with TX on (the existing gate: `auto_send`
  and TX on the XP line, the XD line's own TX switch for "g"/"h"); no automatic horn reaches the board (the manual horn
  still works). The game clock cannot start (409 "Gott-Modus is on", also `toggle` and the remote `start` command), and
  neither can a timeout or an intermission countdown. Effects (Experimentell) stop when god mode starts.
* **Leaving** (`POST /api/god/stop`, the page's "Beenden", a new game `POST /api/reset`, a preset, Eisdisco or Freier Lauf,
  restoring a saved game, a server restart: the mode is held in memory only) refreshes the board: the normal telegrams of the
  game go out again on the next step.
* **Rate:** an animation shows at most 10 frames per second (`MIN_FRAME_S` 0.1 s, design decision; a faster
  frame is clamped to 0.1 s; built-ins 0.1 to 0.5 s: running 8, chase and slot machine 0.1 s, wave 0.15 s). The engine
  sends a new god frame at most every 0.1 s whichever source it comes from (a play right after an animation frame waits for
  the next slot, the latest wins; a resend of the same frame after T1 or an effect is not a new frame). A frame
  costs at most 27 bytes on XP (28 ms at 9600 baud) and 24 on XD, so at most 270 bytes/s on XP and 240 bytes/s on XD
  (28 % and 25 % of the 960 bytes/s of a 9600 baud line; the engine step runs every 50 ms, so frames land on 2 or 3 ticks). The original sends "a" twice per second during a timeout and an
  "f" stream back to back for the horn, so the board is known to take frames at line rate; 10 per second stays below.
  Frames are computed from the elapsed time (no thread, no sleep): an animation never blocks the engine step.
* **Hupen-Rhythmen (horn rhythms):** in god mode the admin plays horn rhythms on the board horn: a rhythm is a name, a list of
  `(on_ms, off_ms)` steps and a repeat count 1..4. Bounds (checked on save, on play and again in the engine): on 80..1500 ms,
  off 60..2000 ms, at most 64 steps, at most 20 s in total with repeats; the tempo (60..180 BPM, 120 = as written) is applied at
  play time (on is clamped to 80..1500 ms, off to 60..2000 ms; a play over 20 s at that tempo is refused, 422). Playback
  (`Engine.god_rhythm_play` / `god_rhythm_stop`, `godmode.RhythmPlayer`): no sleep, no thread; the 50 ms engine step hands out
  each on-step when its start has passed and submits one "f" stream job of exactly the remaining on length (a late step is
  shortened so it still ends on the grid, a missed one is skipped, never played late); nothing is sent during off-steps. XP line
  only, only with TX on and automatic sending on (TX off: the timeline still advances for the panel, nothing is sent; TX switched
  off mid-play: the rest is silent). Refused (409) outside god mode (`not_god`), with the game clock, a timeout, the intermission
  or Eisdisco (the god refusals), while one plays (`busy`) and for 3 s after a play ended or was stopped (`cooldown`). Leaving god
  mode, a started game clock or `POST /api/god/rhythm/stop` stops it: the on-step still queued is taken off the line, one
  already on the wire ends within its own step (at most 1.5 s). Check, hand-out and stop run under one hold of the board lock,
  so a stop or a clock start never lets an on-step out after it. At most one on-step is queued: while the line is busy the next
  ones are skipped, one whose window has passed is taken back (never a backlog, never late). One horn at a time: while a rhythm
  plays the manual horn key is ignored and a HUPE press (held horn, 4.5) is refused with reason `rhythm`; while the horn is
  held a rhythm is refused (`horn`). Starting a rhythm drops a manual horn chain still waiting; an on-step keeps the 0.35 s
  horn pause after the last manual blast or held-horn chunk (it then comes shortened, still on the grid). Ten built-in samples, generated in code, rhythm only (ids `letsgo stomp riff7 hey ole charge drumroll
  countdown sos heartbeat`, ms at 120 BPM in `godmode.SAMPLES`); own rhythms in `data/god_rhythms.json` (atomic write, validated
  on load, at most 30, file at most 64 KB). API (admin only): `POST /api/god/rhythm/play` (`rhythm_id` or inline `rhythm`, `bpm`),
  `POST /api/god/rhythm/stop`, `POST /api/god/rhythms`, `DELETE /api/god/rhythms/{id}`; `GET /api/god` lists them with
  `rhythm_limits`. Cost: no timer or poll; a play of n on-steps is n jobs on XP and at most 20 s of "f" stream.
* **Templates:** built-in (read-only): all 8 (lamps on), all 0, all dark, "1234567890" along the reading order, the current
  time (live, follows the wall clock; blank while the clock is not synchronised), 2026 on the clock, two mirror patterns.
  Saved: `data/god_templates.json` (atomic write, validated on load, at most 50 templates, names 1..40 printable characters
  with at least one visible one (not only spaces, format characters or blank fillers such as U+3164, U+2800), file at most 64 KB; saving an existing name replaces it).
* **Animations** (generated in code): running 8 along the reading order, wave (each digit counts up, phase offset by
  position), countdown (all digits 9 to 0), slot machine (random flicker, the digits settle on 8 one after another, holds
  all 8; seeded, so always the same), blinking all 8 (with lamps), chase (three 8s around the "HEIM ANNAX GAST" label),
  penalty blink (penalty rows and the four 10-min lamps), ping-pong (home side, guest side), fill rows (penalty rows in to the
  clock, then all with lamps), lamp chase (one lamp runs around, the digits beside it lit).
  Reading order: clock, penalty row 1 home and guest, row 2 home, score home, period, score guest, row 2 guest.
* **API** (admin): `GET /api/god` (state, positions, templates, animations), `GET /api/god/templates/{id}`,
  `POST /api/god/templates {name, digits, lamps}`, `DELETE /api/god/templates/{id}` (built-in: 409), `GET /api/god/animations/{id}`
  (frames), `POST /api/god/play` with exactly one of `template_id`, `template` (inline frame, "Senden"), `animation_id`,
  `POST /api/god/stop`. The state carries `god: {active, playing, frame, animation?}` (the frame also while TX is off: the
  panel preview).

### 4.11 Pregame and postgame

* **Pregame** = the explicit flag `Scoreboard.pregame_active`: set by every fresh game (power-on, `POST /api/reset`,
  `/api/preset`, leaving Eisdisco), cleared by the first start of the game clock, by "Spiel beginnen"
  (`POST /api/pregame/begin`, the clock is not started) and by anything that leaves period 1 of phase "game" (period
  change, intermission, end of period or game). It is never inferred from the board shape. The state carries
  `pregame: {active, mode, minutes, auto, countdown: {state, kind, remaining, length, display}}`.
* Mode **"Uhrzeit"** (`clock`, the default of every new game): the idle clock of 4.8, i.e. HH:MM on the clock digits with
  score, period and penalties dark (2026-12-08), as long
  as the game is pristine. With the setting off or no synchronised clock the board shows the game's starting time and
  dark score digits (2026-12-08: dark whenever no game runs, `Engine.no_game`); a warm-up penalty or score before the
  faceoff also shows the game board (the flag stays).
* Mode **"Countdown"** (`countdown`): a warm-up countdown of 0:01 to 60:00 (default 20:00) with Start, Pause, Reset
  (`POST /api/pregame {mode?, seconds?}`, `/api/pregame/start`, `/pause`, `/reset`). It runs on the main clock digits
  in the ordinary time telegrams: running twice per new second (lamp off), standing as a stop telegram (red lamp on,
  tenth of the stop moment), like the game clock; the score digits show the normal score (0:0, period 1). At 0:00 the
  automatic horn `e` sounds **once** (state "done", only Reset leaves it) and the board then shows the game's starting
  time (period 1, 0:00, or the period length when the preset counts down), ready for the faceoff. The manual horn works
  throughout. The countdown is wall-clock time of its own: it never touches game time, periods, penalties or timeouts.
  Switching to "Uhrzeit" pauses a running countdown (it must not run and sound unseen). A new time (`seconds`, 1 to 3600, #420) works
  standing (the countdown is then ready at it) and while it runs (it goes on from there). Old clients send `minutes` (1 to 60, not
  together with `seconds`), which still answers 409 while a countdown runs; Eisdisco suppresses its horn and refuses a start (409). The first start of the game clock
  ends the pregame and stops the countdown without a horn. A pause that lands exactly on 0:00 does nothing (the next
  tick ends the countdown with its horn); a countdown paused or ended on 0:00 by any other path is "done", never
  stuck. **Horn arbitration:** the `e` of 0:00 is skipped while a god mode rhythm plays or the horn is held (that horn
  already sounds; checked under the engine's rhythm lock like the manual horn), and in Eisdisco and god mode as every
  automatic horn. **No goal, penalty or timeout in pregame**: `POST /api/score`, `/api/penalty/add`,
  `/api/penalty` and `/api/timeout` answer 409 ("Pregame: no timeout before the game begins. Press Spiel beginnen first.")
  while `pregame.active`, so no hidden timeout, score or penalty state can build up behind the countdown; they work as
  usual after "Spiel beginnen" or the first clock start.
* **The time before a game from the Eisplan runs by itself** (#420, `stadionuhr/warmup.py`). Taking over an entry with a planned start T
  (its `faceoff`, "Spielbeginn: HH:MM", never the start of the ice slot) sets a plan of three instants; what the board and the panel show
  follows from the plan and the time of day alone, so every step is independent of the tap that took the entry over:

  | Time of day | Board | Panel |
  |---|---|---|
  | before T-30 min | time of day, as "Uhrzeit" | time of day, "Aufwärmen ab HH:MM Uhr von selbst, Spielbeginn HH:MM Uhr" |
  | T-30 to T-15 min | warm-up countdown 15:00 to 0:00, score lit | the same, named "Aufwärmen" |
  | T-15 min | one horn of 2 s | |
  | T-15 to T-1 min | time of day, score lit | countdown to T, named "Bis Spielbeginn" |
  | T-1 min to T | the game's starting time (0:00, or the period length when the preset counts down) | the same countdown |
  | from T on | still the starting time | stays on 0:00, no horn |
  | T+60 min, never begun | as without a game: time of day, score and period dark | time of day, "Automatik aus" |

  * **The clock digits between T-15 and T** (owner, 2026-12-20: "the clock shows, then 1min before it switches to 0:00, or when the game
    starts"; "the clock" is read as the time of day, to be confirmed) come from one function, `Engine._to_start_frame`: the time of day as in the
    prestart (two telegrams at every minute change, score and period lit), and from `warmup.START_SHOWN_S` (60 s) before T the starting
    time, which then stays until the faceoff or the 60 minutes below. It follows from what is left of the countdown alone, so a restart, a
    step of the clock and a time typed by hand need no case of their own. "Spiel beginnen" from T-15 on shows the starting time at once
    (`prestart.time` is then false; the operator can still switch to the time of day); before T-15 the prestart rule below stays. With the
    time of day switched off in the settings the starting time shows from T-15 on.
  * The operator starts the game by hand ("Spiel beginnen" or the first start of the clock), at any time; both end the sequence. The game
    clock never starts by itself. "Zurück ins Pregame" brings the sequence back.
  * Taken over before T-30 the sequence begins by itself at T-30, later it joins the countdown that runs; after T nothing begins.
  * The horn is an `f` stream of 2 s (pattern `warmup`): the automatic `e` has a length the board fixes. It sounds once, only when the
    service saw the warm-up run out, at most 2 s late: never after a stall, a restart past T-15 or a late take-over, and not a second time
    when the clock is set back over T-15, also after a restart (the horn that sounded is saved), nor when the same entry is taken over again. The time of day goes on the line first. The first start of the
    game clock ends this horn at once (within one piece of 50 ms; a line with a driver-enable pin writes it whole), so the running clock
    shows without delay. It is skipped as every automatic horn: horn held, a
    rhythm, Eisdisco, god mode, test mode, "Tafel nicht ansteuern".
  * **A new time** ("Zeit stellen") moves the planned start by the same amount: in the warm-up the horn and T move together (the horn
    stays 15 min before T), after the horn only T moves and the warm-up does not come back. It also works on 0:00 after T.
  * **"Pause", "Zurücksetzen" and "Uhrzeit" end the sequence**, and so does "Countdown" before T-30. Pause leaves the countdown standing at
    its time as a countdown by hand ("Weiter" goes on, with the horn `e` at 0:00); Zurücksetzen goes back to the operator's own length;
    the panel says "Automatik aus". Taking the entry over again switches the sequence on again (after Pause: "Zurücksetzen" first, a paused
    countdown counts as touched).
  * **A changed entry** is not followed by itself. Taking it over again takes the new start, also while the warm-up runs (the only touched
    pregame the take-over accepts, and only for a game); 409 `same` when nothing differs.
  * **From the Start page (#437).** A tap on a game of today in the Eisplan column of the Start page takes the entry over through the same
    call (`POST /api/eisplan/adopt`: teams, mode and planned start, so the automatic warm-up runs) when the board can take it (untouched game,
    or the warm-up of another game still running). The tap alone is the question on an untouched board with nothing stored. Where something is at
    stake the panel asks the question of the Eisplan tab first (the list of what changes, Abbrechen / start): a stored game is still offered, a test
    or practice game runs (it ends), the warm-up of another entry runs (it is replaced). A game on the board, a game of another day, an entry that
    is no game and an entry that holds already are as before: the mode only (`POST /api/preset`, the Start page's own question while a game is on).
    The hockey-online check afterwards is the Eisplan tab's (trigger `eisplan`, reference time the planned start).
  * **Wall clock:** Europe/Berlin, only while it is synchronised. An entry taken over without a synchronised clock starts nothing; when the
    synchronisation goes away later the time before the game is as "Uhrzeit" until it is back. A step of NTP moves the countdowns with the
    time of day. A slot that begins before midnight may have its game after it.
  * The state carries `pregame.auto: {phase, opens_at, horn_at, start_at, shows_start_at, board}` (epoch ms, `board` the clock digits of the board as MM:SS or HH:MM; `phase` `before`, `warmup`, `start`, `over`, or null
    while the clock is not synchronised) or null; `pregame.countdown.kind` is `warmup` or `start`. `pregame.mode` is `clock` before T-30 and
    `countdown` after.
  * From T-30 on it counts as a game on the board, like a countdown started by hand (no update, no practice, no line test, no trainer phone, no
    other mode of the Eisplan). Every refusal names the way out: "Zurücksetzen".
  * **A game that never began** stops counting as one 60 minutes after its planned start (`warmup.NEVER_BEGAN_S`; a start moved with "Zeit
    stellen" moves this too): the sequence ends by itself, nothing is blocked any more, the board shows what it shows without a game, and no
    restart brings it back. Teams and mode stay set, so the game can still begin by hand. Until then the board keeps the starting time.
    Music and light rules see a pregame with a countdown, nothing new. With several fields in use the score stays dark, as in every countdown.
  * Without a planned start (no Eisplan entry, or one without "Spielbeginn") nothing runs by itself: the countdown by hand, with its horn.
* **Prestart** (owner 2026-12-19): after "Spiel beginnen", until the first start of the game clock (period 1 of phase
  "game", the clock never ran, `Scoreboard.prestart_active`), the clock digits show the time of day by default with
  score and period lit (`Engine.prestart_hhmm`, telegram kind `prestart`); begun in the countdown to a planned start or after it (#420
  above) the starting time shows instead. `POST /api/prestart {time}` switches between
  time of day (`true`) and the game's starting time (`false`); allowed in the pregame and the prestart, 409 once the
  clock has run. A reset, a preset and "Zurück ins Pregame" restore the time of day. An Eisplan adopt stores the
  entry's faceoff (`faceoff_at`). The state carries `prestart: {active, time, faceoff_at (epoch ms), shown (HH:MM on the
  board or null), switch}`: `switch` is true from 60 s before the faceoff, when the game view shows the switch key;
  "Uhr stellen" always has it while the prestart lasts. With the idle clock setting off or no synchronised clock the
  board shows the game's starting time as before.
* **"Spiel beginnen"** (`POST /api/pregame/begin`) only ends the pregame: it never starts the game clock, the operator
  starts it manually as usual.
* **Postgame** = phase "final" (clock expiry of the last period, "Spiel beenden" `POST /api/game/end`, a sudden-death
  goal, the shootout). The existing final sequence runs first unchanged (a running clock's period-end sequence: `e`,
  stop, dark repeat; a manual end keeps its stopped time). The final time then stays for `postgame_clock_delay_s`
  (config, admin, 0 to 600, default 60), after which the clock digits show the time of day (2 telegrams per minute as
  the idle clock), the score telegram stays the final score and the XD penalty rows go blank.
  `POST /api/postgame/clock` ("Uhrzeit auf der Tafel") switches at once. **After "Tafel leeren"** (#258) the clock on the
  panel is a key while no game is in progress (the idle clock on the Spiel-Beginn page, the postgame time of day after a final; dashed
  outline, hint "Tippen: Uhrzeit auf der Tafel"): `POST /api/board/time` puts the time of day on the board again (the refresh of a
  reset). Idle: score, period and penalties stay dark. After a final: the final score shows again (postgame rule), the penalty
  rows stay blank. After "Spiel abbrechen" the game is removed and the board is idle. 409 `{"code": ...}`: `game_on` during a game
  (running, stopped, intermission, shootout, after "Spiel beginnen", final time still shown), `idle_clock_off` (setting off),
  `clock_not_synced`, `test_mode` in the test mode; 409 with "Tafel nicht ansteuern"; operator only. **A tie after a period end** (overtime or
  shootout still to be decided, `postgame.pending`) is no automatic postgame: the game
  display and the penalty rows stay however long it stands, the delay does not run and "Uhrzeit auf der Tafel" is
  refused (409). Overtime, the shootout (its result) or "Spiel beenden" decide it; a decided game starts its delay then. Without a synchronised clock, or with the
  idle setting off, the final time stays (the penalty rows still go blank after the delay). The state carries
  `postgame: {active, forced, pending, board, delay_s, clock_in, time}`; `board` is true once the postgame display applies.
  Postgame ends with a new game, a preset, a reset or Eisdisco/Freier Lauf (all reset the game into pregame), and with
  the explicit reopenings of a final (undo period end, overtime, shootout, a sudden-death goal taken back), which start
  their own delay when the game is final again.
* Music: both phases are a plain player (Play/Pause, never MUSIK STOPP, docs/SOUND.md "Transport"); the countdown and
  the postgame switch trigger no sound event and no stoppage music. Light automation is blocked in pregame and from the
  postgame display on (`auto_block` "pregame", "postgame"); in the delay before it a last-second goal entered after the
  end horn still gets its light.
* Restart: a started warm-up countdown counts as worth an autosave; restoring it brings back the pregame with the
  countdown paused at its saved time (like the game clock comes back stopped). A game with a running sequence of #420 is stored from the
  take-over on, in a file of its own (`warmup.json`), and comes back by itself after every restart until 60 minutes after its planned start
  (`Engine.resume_sequence`), with the countdown of the time of day. After a power cut it waits for the synchronised clock; any choice of the operator since the start (an entry, the
  mode, a team, a time, "Uhrzeit", "Zurücksetzen", a new game, another page's mode, a team colour) ends the wait, and so does a team that HockeyOnline changed meanwhile. Once the
  operator has left that game it does not come back.
  **An unfinished game** (the offered one, 4.6) is never replaced or deleted by an untouched game whose time before the game runs by itself: it stays
  offered, also after more restarts, and while it is, no clock anchor goes to HockeyOnline. Only the operator replaces it, after a
  question (#442): a countdown started or paused by hand, or the game itself. A countdown that was all that happened does not hide it after "Neues
  Spiel" or a restart. A restored final shows the postgame
  display at once (its final time was long visible). A save from before this feature restores without pregame.
* Panel (Spiel page): the pregame screen is the setup hub (owner feedback 2026-11-23), three columns instead of the Spiel
  page, no goal, penalty or timeout keys. LEFT "Musik": what plays, the playlist dropdown, Prev/Play-Pause/Next (a plain
  pause, never MUSIK STOPP), the volume and the Bluetooth status line. CENTRE: the two teams (crest, short name, 0:0; a tap
  opens the team selection), the clock card (Uhrzeit / Countdown; in Countdown "Zeit stellen", "Countdown starten"
  (blue, then Pause/Weiter) and Reset; "Zeit stellen" opens the dialog of "Uhr stellen": number pad, keyboard, arrows, MM:SS, 0:01 to 60:00), HUPE (`hornButton()`), "Einlauf starten", "Spiel einrichten" with "Mit HockeyOnline
  verbinden" and the large "Spiel beginnen". RIGHT "Licht": Lichtsteuerung (the master switch, config key `auto`), Hallenlicht,
  the Einlauf-Tasten as configured, "Licht aus". "Spiel beginnen" is the only green button of the page, has no play icon and
  carries the hint "Die Spieluhr startest du danach von Hand." underneath. "Mit HockeyOnline verbinden" opens a sheet with
  today's manual setup (teams with colour, game mode: "Spielmodus wählen" opens the mode list inside the sheet and changes the mode with `POST /api/preset {key, keep: true}`, which does not reset the game: period length, number of periods, overtime and shootout rules and the youth modes change, teams, colours, the warm-up countdown and the light master switch stay; only in the pregame of a pristine game, 409 after "Spiel beginnen" or in Eisdisco/Freier Lauf) and a disabled, labelled "folgt" HockeyOnline section (the [hockey-online](https://hockeyonline.app) integration): no fake function. The clock face mirrors the board (time of day, countdown, or the
  starting time); only the countdown "Bis Spielbeginn" is the panel's alone. The space key does nothing in pregame (no blind start). Touch sizes: every control of the page at least
  70 px, 8 px gaps (`node tests/touch_audit.mjs --only pregame` also counts green buttons).
* **Einlauf** (`POST /api/pregame/entrance`, `/api/pregame/entrance/stop`, operator; 409 outside the pregame): hall light off
  (the Shelly relay, docs/LIGHTS.md "Hall light (Shelly)"; skipped when `entrance.hall_off` is off or no Shelly is set up),
  the Einlauf song (`entrance.song`, default "Valhalla Calling": a soundboard tile label first, else a library sound's title
  or name that a tile plays; `sound/entrance.py`), the Einlauf scene (`entrance.scene`, a label of the Licht page's scenes,
  default "Valhalla Callin"). Config in Admin, Licht, "Einlauf" (admin keys of `PUT /api/light/config`). The answer is the
  state plus `entrance_result: {song: {ok, code?, message?}, hall: {ok, code, message?}, lights: {ok, scene}}`: a missing song or MUSIK STOPP
  (423 locked) says so (`song.message`) and the lights still run; Daslight not connected is silent (`lights.code` "offline",
  no message; the hall light does not depend on Daslight: `hall.code` is "off", "skipped", "unconfigured" (silent) or "unreachable" with a message). `pregame.entrance` in the snapshot is true while it runs: until "Einlauf stoppen" (song stops if it is the
  Einlauf song that plays, scene off, the hall light stays as it is), the end of the song, or the end of the pregame. The
  hall light is not a Daslight button (no "Licht aus" or reconnect cleanup touches it). A second start while it
  runs (or starts) is a no-op that returns the state; it counts as running only when the song or the lights did something;
  "Einlauf stoppen" during a start that is still in flight does not wait for it (that start undoes itself). The song is
  silenced only while it is still the Einlauf song that plays; another song replacing it ends the running state. Empty
  `entrance.song` or `entrance.scene` are refused (422).
* Panel (postgame): after the game a postgame card shows the final score, when the board switches, "Uhrzeit auf der Tafel"
  and "Neues Spiel" (to the start page), above the overtime offer that remains after a period end. Touch sizes: Spiel
  beginnen, Neues Spiel and the pregame page controls at least 70 px, the other keys 64 px, 8 px gaps.

### 4.12 Celtics Cup 2026 (issue #394)

A tournament mode for the Celtics Cup of 28. and 29.12.2026: four classes with their games predefined (the plan, teams and crests
come with the app and work offline; online the plan and the results are refreshed from the public copy of the tournament,
docs/API.md "Celtics Cup 2026"). One tap on a game loads it through the normal "Neues Spiel" path: mode, length and both teams (name,
short name, crest, colour; the home side is the first named team) in one step. A game that has begun, a stored game, a waiting warm-up and
a test game are never lost without a confirmation.

| Class | Games | Mode |
|---|---|---|
| U13, U20, U15 | 1 x 20 min | no time-outs, no overtime, no shift horn; running time (the timekeeper stops the clock by hand for a penalty, an injury or the referee); stopped time can be set per class, applied from the next game loaded |
| U11 group games | 1 x 16 min, time only | `U11_TURNIER_GRUPPE` (running time, shift horn 60 s) |
| U11 placement games and final | 1 x 24 min, time only | `U11_TURNIER_PLATZ` |

* **U11: time only** (owner 2026-12-21). Up to three games run at once on fields 1 to 3; the clock gives them the time, the shift horn and the
  final horn, nothing else. No goals and no penalties are entered, no team stands on the board, and nothing of the slot reaches a
  scoresheet, also when a link is on: the link stays and the panel says "Nur Zeit, kein Spielbericht". The panel shows which game is on which
  field. This holds until another game or a mode comes to the board, also after "Neues Spiel", a restart and "Spiel fortsetzen".
* **The U11 game page (#550, owner 2026-12-26):** while a U11 slot is on the board and its game has begun, the Spiel page shows a row
  per field instead of home and guest: "Feld 1", "Feld 2", "Feld 3", each with both teams (crest and short name), a minus and a plus
  per side and the score. A slot with fewer games shows only its fields (11:27: game 28 alone, on field 1). The scores are kept per
  cup game with the results of the U11 (they survive a restart and are on the U11 results page of the cup) and are never on the board:
  during a U11 slot the board shows the time only, the score and penalty digits stay dark. There are no penalties, no timeout or
  goalie keys, no "Alle Strafen" and no key "Ergebnisse" on the game page; results are sent from the cup page (U11, "Ergebnisse").
  At the end the rows stay; the board's 0:0 is no tie, so no overtime is offered. Each tap is one call per field and side with a
  request id of its own, which counts once (docs/API.md, `POST /api/cup/fields/{field}/score`). When the answer is lost on the way (a
  network error), the panel sends the same tap once more with the same request id before it shows the error.
* **Scores from hockey-online (owner rule 2026-12-26, D31, D32, D34; #554):** for the U11 the score of the scorer phones at
  hockey-online is authoritative. An enrolled clock with the cup tile on reads it (tk-relay-protocol 9.15, `cup-live`) while a U11 slot
  is on the board or within the window of a U11 day (30 minutes before its first game to 60 after its last), as often as hockey-online
  says (7 s in a game, up to 60 s between rounds) and never more often than every 5 s; on errors it waits longer, up to 60 s, and after
  a 429 as long as told. A newer rev of a game replaces its score, an older one and rev 0 (nobody counts) are ignored. Loading a U11
  game, the same one again too, forgets its last rev (9.15.2): the next rev from hockey-online is taken whatever its number; "Spiel
  fortsetzen" and a restart keep it. As a guard of the clock's own, not part of 9.15.2, the last rev also belongs to the hockey-online
  host that was asked, the cup and the game's date: a rev of another host or date never holds back a score, so a trial against staging
  never blocks the cup day. A reset of the game (one game, or "Testlauf zurücksetzen") forgets it too. Switched off, out of reach or no
  longer listed: the last score stays.
  The panel's minus and plus are for those cases and go on from the last score; a change by hand stands until the phone changes the
  score again or the game is loaded again. Each row says who set its score last, "Handy" or "Panel", and a line over the rows says
  whether the phone scores come in ("Ergebnisse vom Handy (HockeyOnline)") or why not, in red ("HockeyOnline nicht erreichbar: hier von
  Hand zählen"; with the cup tile off "Handy-Ergebnisse werden nicht abgefragt: hier von Hand zählen"). A spare clock has the cup tile
  switched off, so only one clock asks.
* **Period length:** every cup game shows its length under the running time: "Spielzeit 16:00" (one period), "Drittel 20:00" in a game
  of several periods. A timeout, a break or the last minute caption take that line while they show.
* **Fields and links** are never changed by a load: no paired field is unpaired, their number stays.
* **Scoresheet link by hand (#549 AC1, AC2, owner 2026-12-26):** putting a cup game on the board never offers it to hockey-online. The
  operator taps "Mit Spielbericht verbinden" (the HockeyOnline key of the game page, or "Verbinden" in its strip) and picks the game from
  a list: by default the game on the board and the next ones, "Alle Spiele" shows every game with a scoresheet. The chosen game is offered
  by the existing offer path while it is on the board; a game chosen ahead waits and is offered once it is loaded, so no game gets the
  entries of another. Picking another game while one is connected asks first and ends the current link. The choice stays until
  another game is picked or "Nicht verbinden" clears it, also across other games, "Neues Spiel" and a restart; it is offered only while
  its game is on the board. "Nicht verbinden" while the chosen game is connected asks first too. "Trennen" stays as before. U11 slots
  cannot be chosen (time only).
* **Plan per day (#549 AC3 to AC5):** the cup page is one page per day, 28.12. (U13, U20) and 29.12. (U11, U15); today's page opens, the
  other is one tap away. Every row shows start and end ("07:50 bis 08:06"); the breaks of the plan (Eisbereitung, Siegerehrung,
  Kabinenwechsel, Skills) are rows with their times, from the public copy and the bundled one. The page has the music strip with
  "Läuft gerade" (the shared player), so music runs between games without leaving the plan. A U11 game counted on the clock
  (on the panel or by the scorers at HockeyOnline, #550) shows that score in its row, marked, until the public copy has one.
* **Reset (#549 AC7):** a played cup game can be reset after a question: its saved games (the archive, and "Spiel fortsetzen" of it:
  its stored game goes as "Verwerfen" sends it), its counted U11 scores, the mark of a signed scoresheet and a pick of it for the
  scoresheet are removed ("Testlauf zurücksetzen": every pick), and it can be played and connected again. When it was the game loaded last, "Als Nächstes" is worked out from the plan as if it had never been
  loaded; a reset of an earlier game leaves "Als Nächstes" as it is. The game on the board cannot be reset (load another first). "Testlauf zurücksetzen" does it for every cup game after a question and the admin PIN.
* **Teams that depend on results** appear once they are certain (a table place when every group game is final and the place is not
  shared, a winner or loser when that game is decided); an entry of the organizer wins. Until then the operator picks both teams from
  the class, and may change any automatic entry by hand.
* **Colours (AC19):** ESV Türkheim is blue at home and yellow away in every cup game, never the colour of its crest, also in placement games and
  finals, with teams picked by hand, after a restart and when a scoresheet with other colours is linked. When the colours are too
  close the opponent yields and becomes white. ESV Türkheim is known by its spellings (with the team library's aliases), its teams in the
  bundled plan, the short name ESVT and its crest, so a refreshed plan that spells the name otherwise keeps the rule. The short name counts
  only when a plan or a scoresheet gives it: initials the board builds from a name ("ESVT" of ESV Tupfingen) never do. Every other team has the colour of its crest. The rule is in `stadionuhr/clubcolors.py`.
* **Every other game (#462):** the same rule. ESV Türkheim is blue as the home team and yellow as the away team, however the team comes to
  the side: a typed name, the team library, hockeydata, the HockeyOnline link, the relay's scoresheet, the Eisplan. Its teams are known by
  the spellings of the alias table and by name, in any umlaut spelling: "ESV Türkheim" or "Celtics Türkheim" anywhere in the name
  ("ESV Türkheim U13", "ESV Turkheim"); a name that starts with the town and goes on with team markers only ("Türkheim U13",
  "Türkheim 1b", "Türkheim Damen"); an "SG ..." joint team with ESV Türkheim as one of its clubs, in any order, joined by "/" or "-"
  ("SG Musterdorf/Türkheim"). A library club counts too when its name, abbreviation ("TUR") or an alias is one of these; a short
  name alone never counts. Other clubs of the town do not count ("SV Musterverein Türkheim", "SV Türkheimer Land"). Its jerseys are blue (home) and yellow (away)
  whatever its library entry says, and the library is not written. When the other club looks too similar, the other club becomes
  white ("Trikot wechseln" changes the other club too). The other club's colour facing it: the scoresheet's colour, else hockeydata's
  (a hockeydata pick: the colour of its hockeydata logo; the HockeyOnline link: the colour of the game's hockeydata crest; the relay:
  the colour of the crest the sheet sends), else the clock's own (the HockeyOnline link: its library colour of the jersey slot; the
  relay: its library colour, the away jersey on the guest side when it has one, else the home jersey; a library pick, a typed name and
  the Eisplan: its library colour as before), else the colour the side has. A colour
  or jersey the operator picks by hand on the board wins for that game only (memory of the running process: after a restart the rule
  holds again at the next load of a team). Games without ESV Türkheim do not change.
  On the relay (#504) this holds whatever the order of the frames, roster frames between the sides and later revisions that change
  one side only: the clock keeps what the sheet gave each side while the side has that team. When ESV Türkheim leaves the sheet, the
  other club that still wears the colour the rule gave it wears its own again (the sheet's, its crest's, its library colour, else
  the side's default), unless the operator picked it by hand.
* **Final of U13, U20, U15 with running time:** effective time in the last 2 minutes. The panel shows a reminder at 2:00 left and
  never stops the clock itself. No reminder in a semifinal or placement game.
* **Penalties in U13, U20, U15:** the clock runs through and stops only for a penalty, an injury and when the referees say so. Entering a
  penalty never stops it; while it runs, the penalty dialog says "Uhr bei Strafen anhalten".
* **Which game it is:** before the game and during it the panel names the class, the number and the teams ("U13, Spiel 1: ESV Türkheim gegen
  EV Bergdorf"), since two classes may begin with the same teams.
* **No automatic warm-up** before a cup game of any class: the plan has no room for it, and a cup game takes no planned start from the
  Eisplan. Loading one ends the warm-up of another game (4.11) for good, also when the power goes right after it: nothing of it starts
  or sounds the horn later. The operator can still start the warm-up countdown by hand. A game of the Eisplan taken over later is another
  game, with its warm-up as everywhere.
* **Horn** as everywhere (4.5): one period, so its end is three blasts. A U11 slot also has one horn when its clock starts the period at
  0:00 (#550: the three fields begin together); a restart of the clock after a stop sounds nothing. The shift horn every 60 s is as before.
* **Players:** with a linked scoresheet (tk.v3) their names show as in any game. Names never come with the app, are not read
  from the public copy and are not logged; without a link the game works without them.
* **Shootout:** placement games, semifinals and finals of U13, U20, U15 that end in a tie offer the existing shootout page
  ("Unentschieden: Penaltyschießen"). The U11 records it on the scoresheet; the panel only says so.
* **Next game:** at the end of a game one key loads the next game of the class. Results are not entered or sent here: the scoresheet
  stays the source.
* **Games played (AC22, owner 2026-12-21):** every cup game played on the clock, U11 slots included, is kept on the device, also without
  internet: class, numbers, fields, teams, score and score per period, shootout, every goal and penalty with game time and the number as
  entered, corrections, time-outs, start and end time and status (running, finished, aborted, interrupted, discarded). It is saved during
  the game (a power cut loses nothing the journal holds), when the game leaves the board and at shutdown; it survives restarts, updates and
  backups (a restore adds missing games and never replaces or removes one) and is never deleted by the clock (at least until 31.01.2027),
  only in the Admin area after a question or by a reset (#549 AC7). The cup page lists the games per class with score and status; a tap shows a game's entries in
  order for a scoresheet written by hand. No downloads on the clock (#549 AC6; the API keeps CSV and JSON). Saving never waits on the board, clock or
  horn; a failed write is shown on the Spiel page and the game goes on. A cup day is about 1 MB. No player names are kept or logged, and
  nothing more is sent to hockey-online.
* **Eisplan (AC20):** on 28. and 29.12. every view of the Eisplan shows the games of the cup in place of the feed's placeholder: also with no
  feed address, with an old feed and offline. What goes: an entry at the time of a cup game that names the Celtics Cup, or that is a game or
  tournament of a class playing that day, so no game appears twice. Everything else stays; an entry about the cup at another time (building
  up) stays without a start button. A tap loads the game as the cup page does, with the same questions; a cup game has no planned start
  there, so no warm-up begins by itself. Other days are as before.
* The Start page tile stands after Young Celtics, disappears from 2026-12-31 on and can be switched off in Admin ("Celtics Cup auf der
  Startseite zeigen"; the Eisplan of the two days keeps the games). Outside the cup pages and the Eisplan of the two days nothing changes: no
  request to the internet, no cup entry in the game state, the mode lists as before.
* **Next one to play:** a loaded game whose clock never ran stays "Als Nächstes" when Eisdisco, Training, "Neues Spiel" or "Spiel
  abbrechen" took its place.
* **Questions of a load:** a game that has begun and a stored game that is offered are asked about by the guard every route uses (4.6, #442), once each: "Spiel
  beginnen" then asks nothing more, and the replaced game stays on the card as everywhere. The load's own questions come first: a test game or
  practice is ended first, and a game that waits with its warm-up is named (planned or running, also after a restart without the time). A game
  that is over is replaced without a question, except a tied knockout game of U13, U20 or U15 that ended without its shootout: leaving it
  asks first, once ("Nächstes Spiel", "Neues Spiel", a mode), also after "Spiel beenden" and after a restart or a power cut, when the game
  is only in its save. An unfinished shootout keeps the question of a game in progress.
* **Restart:** the game loaded last stands on the board again, at its start (0:0), with its mode, teams, crests and colours, whatever became of
  it. A stored game is offered as always; "Spiel fortsetzen" of a cup game brings it back as a cup game with its score and time, also
  out of a practice or after another game was loaded. Whatever is answered, no other mode begins under the cup teams. This ends when the
  operator chooses another game or a mode, and with the cup (2026-12-31). "Auf der Uhr" is never shown for a game the board does not carry.
* A cup game has no overtime: at its end the Spiel page shows no overtime card, and the shootout only where a tie needs one.

## 5. Software

### 5.1 Architecture

```
 XP 280 cable ──┐                         ┌── Web UI (any device on the LAN)
                ├─ 5 V TTL ─ Pi UART ─────┤
 XD 280 cable ──┘   (second interface)    │   HTTP API + WebSocket (FastAPI, port 8080)
                                          │
              stadionuhr: transport → engine → state (clock, penalties, horns)
                                          │
                                          └── later: hockey-online connector
```

| Module | Role |
|---|---|
| `protocol.py` | Telegram encoding and decoding |
| `transport.py` | Serial lines (per controller), mock for development |
| `state.py` | Game clock, periods, intermission, penalties, timeouts, horns |
| `presets.py` | Game presets |
| `engine.py` | Links state, lines and listeners, sends telegrams |
| `effects.py` | Rate-limited display effects (score and penalty digits) |
| `godmode.py`, `api_god.py` | Gott-Modus: free digits, templates, animations (4.10) |
| `server.py` | HTTP API, WebSocket, pairing and emergency override routes |
| `auth.py`, `tokens.py`, `apiguard.py` | Roles, admin PIN, pairing tokens, override rate limit, API tokens, request guard (docs/API.md) |
| `backup.py` | Backup and restore of the configuration |
| `apiclient.py` | Command line client `stadionuhr-api` |
| `web/index.html` | Operator UI (game and lab tabs) |

### 5.2 Network and access

* The server listens on all interfaces, port 8080. Any device on the LAN can open the UI. Rink network only: the Pi is
  never exposed to the internet (no port forwarding).
* Roles (`stadionuhr/auth.py`): **viewer** (anyone, read only), **trainer** (a paired phone: music and the main hall light
  only, issue #29), **operator** (game, music, light, modes), **admin** (operator plus settings). The touch panel on the Pi itself (localhost) is operator. A **paired device** carries the
  cookie `su_op` (random token, only its SHA-256 is stored in `config.json`) and is operator. **Admin** is operator plus
  the admin PIN (salted PBKDF2): cookie `su_admin`, 10 minutes, sliding on writes only (a GET, HEAD or WebSocket poll never extends it; only the self-update status poll does, while an install runs); 5 wrong PINs per address lock it for 30 s.
* Pairing, two ways, both give the same `su_op` cookie:
  * **Fernbedienung** (admin): a QR code with a one-time token `/r/<token>`, valid 10 minutes.
  * **Notfall-Zugang** (emergency override, admin creates it): a printed sheet with `/o/<code>`. The code has 192
    random bits (URL-safe, 32 characters) and is **reusable**, so several devices can take over when the touch display
    breaks. The device is named `Notfall: <device>` and marked `via: "override"`. It is operator only; admin settings
    still need the PIN.
* **Trainer-Handy** (issue #29, `stadionuhr/trainer.py`): an operator (the panel or a paired operator phone, no admin PIN,
  never an API token: 403) taps "Trainer-Handy koppeln" on the Eismeister or the Training page; `POST /api/trainer/pairing`
  (same origin, `no-store`) returns a one-time QR `/t/<token>` valid 10 minutes (at most 8 outstanding, the oldest goes; a
  trainer token never works at `/r/` and an operator token never at `/t/`). Scanning it pairs the phone as a device with
  `role: "trainer"` (stored like every paired device, only the token hash; named `Trainer: <device>`, at most 20 trainer
  devices, the oldest is replaced) and opens `/trainer`. An expired or used code is 410. Admin lists trainer devices with
  their role next to the other paired devices and revokes them there (`POST /api/remote/revoke {id}`).
  * **Default deny:** a middleware (`TrainerGuard`) answers 403 `trainer_forbidden` to every request of a trainer cookie
    whose route (method and path template) is not on `TRAINER_ALLOW`, before the route runs, also for public routes,
    unknown paths and routes added later; `require_operator` refuses a trainer with 403 as a second line. Allowed: the
    pages `/`, `/panel` (both send a trainer to `/trainer`), `/trainer` and the `/panel/` and `/i18n/` assets; `GET
    /api/session` (`role: "trainer"`, `own_playlists`), `GET /api/state`, the WebSocket `/ws` (state only: the held horn
    is refused); `/t/`, `/r/` and `/o/` (pairing again needs its own valid code); `POST /api/disco`, `GET` and `PUT
    /api/mode-memory`; `GET /api/sound/status`, `POST /api/sound/stop` (layer `music` only), `POST /api/sound/volume`,
    `POST /api/sound/player/play` (a playlist, never a USB queue), `/pause`, `/next`, `/prev`, `GET` and `POST
    /api/sound/playlists`, `POST /api/sound/playlists/{id}/clone` (a copy of any list, its own), `PUT` and `DELETE /api/sound/playlists/{id}` (only the trainer's own lists, never the lists of
    the modes; a list an operator bound to a game event is neither changed nor deleted: 409 `in_use`; limits below), `GET /api/sound/library`, `POST
    /api/sound/library/upload`; `GET` and `POST /api/light/hall`. Everything else is 403: game, clock, horn, goals,
    penalties, spots, show lights and scenes, light presses, settings, pairing others, backups, HockeyOnline, Eisplan.
  * **Modes:** a trainer starts only Training, Freier Lauf and Eiskunstlauf (another kind 403), and only from an untouched
    board (the start page state: a fresh game in pregame, countdown not started); it switches and ends only one of these
    three. **The panel wins:** while a game, Eisdisco, Gott-Modus or a test game holds the board every trainer write is 409
    `trainer_busy` (its own playlists excepted); Gott-Modus and a test game (a HockeyOnline test link) count also while
    one of the trainer's own modes runs; reading stays possible. **MUSIK STOPP wins:** a trainer can neither engage
    nor release it, play under it stays 423, and a mode start never releases it (since issue #372 nothing engages it: the
    lock routes answer 410 to everyone, 403 to a trainer). Its own mode memory: only a playlist, only
    for the three kinds (a scene or another mode is 403).
  * **Own playlists and their limits:** the board holds at most 60 playlists (`MAX_PLAYLISTS`, sound/board.py), shared
    with the game sound. A trainer phone owns at most 5 lists (`TRAINER_MAX_PLAYLISTS`, config.py: "its own playlist"
    and a few more), all trainer phones together at most 20 (`TRAINER_MAX_PLAYLISTS_TOTAL`), and a trainer never creates
    a list that would leave fewer than 20 board slots free (`TRAINER_OPERATOR_RESERVE`; the four mode lists count as
    used even before they are first edited). Each is 409 `too_many`; operators create up to the board's 60 as before.
    **Ownership follows the board:** an id no longer on the board (an operator deleted the list, a board restore, PUT or
    import dropped it) neither counts nor shows: a delete by anyone ends the ownership, a board replaced by the admin
    drops stale ids at once, a trainer's create drops them before counting, `GET /api/session` lists only ids still on
    the board, and a trainer's PUT or DELETE of a gone list is 404 `not_found` and ends the ownership. A restore of
    `config.json` with secrets (PIN-unlocked admin area only) brings trainer devices back with `role` and their lists;
    a device without `role` (every bundle from before issue #29) is an operator device, as it was when written.
* Override code storage and checks: `config.json` holds only `HMAC-SHA256(salt, code)` with a fresh random salt per
  code, compared with `hmac.compare_digest`. While no code is configured, every `/o/...` is refused. The plain code is
  in exactly one response, the creation `POST /api/override` (`Cache-Control: no-store`), with the sheet's QR codes.
  Wrong codes: a generic 404 page; after 5 wrong codes from one address within 60 s every attempt from it gets 429
  (even the right code) until the window passed; one log line per burst with the address, never the code. The access
  log (uvicorn) masks the path as `/o/***` (and the one-time trainer QR as `/t/***`, the one-time operator QR as
  `/r/***`; any case, percent-encoded, and with extra or encoded slashes such as `/t//<token>`). The `/o/` response sends `Referrer-Policy: no-referrer` and `no-store`.
* Admin API (all need admin): `GET /api/override` `{configured, created_at, devices, bases}` (never the code),
  `POST /api/override {revoke_devices}` creates or regenerates (the old sheet stops working; `revoke_devices: true`
  also revokes every device paired via an override sheet, devices from the one-time QR stay),
  `POST /api/override/disable {revoke_devices}`. Single devices: `POST /api/remote/revoke {id}`,
  `POST /api/remote/rename {id, name}` (1 to 40 visible characters). `GET /api/session` returns `paired: true` when the
  request is authenticated by a paired-device cookie (one-time QR or override), false for the panel and viewers.
* The sheet (Admin → Notfall-Zugang → Drucken, A4 or A5): QR and plain URL. Host: `public_url` if set, else
  `http://<hostname>.local:8080` (mDNS, avahi-daemon, ensured by `deploy/install.sh`) and as a second QR and line the
  current LAN IP (it can change; the sheet says so). An optional Wi-Fi QR (`WIFI:T:WPA;S:..;P:..;;`) is built in the
  browser (`web/panel/qr.js`) from SSID and password typed at print time; they are never sent to or stored on the Pi.
  The plain code is visible only on that page right after creation: printing again means a new sheet. Club
  instructions: `docs/NOTFALL.md` (English) and `docs/NOTFALL.de.md` (German).
* **API tokens (super admin API, [API.md](API.md)):** the admin creates named tokens in Admin > API-Zugriff (PIN
  unlocked). A token (`su_...`, 256 bits) is shown once and stored as a salted HMAC only; it can be revoked and shows
  created and last-used times. `Authorization: Bearer <token>` makes that one request admin, without cookies. A wrong
  token is 401 on every path, 10 failures in 60 s lock the address for 60 s (429), tokens in query strings are refused
  (400), tokens are masked in every log record, and every bearer write logs one line (method, path, token name,
  status). Cookie requests work as before.
* **What needs the PIN session:** a token operates and configures the rink but never changes or reads security
  credentials. Changing the PIN (with the current PIN as well), creating and revoking tokens, the pairing link and QR
  code, creating or disabling the emergency sheet (`POST /api/override`, `/api/override/disable`), revoking paired devices, and exporting or importing the secret sections of a backup (`secrets=1`) need the
  PIN-unlocked admin area (`auth.require_admin_session`); a token gets 403. A restore with a token never imports the
  PIN, tokens, paired devices or the emergency sheet, whatever the bundle says.
* `/docs`, `/redoc` and `/openapi.json` are admin only (token or unlocked admin area), not open to viewers.
* `GET /api/backup` and `POST /api/restore` (admin) save and restore the configuration as a ZIP, without secrets by
  default; a restore is refused while the game clock runs and saves the current state first (API.md).

### 5.3 [hockey-online](https://hockeyonline.app) connector (planned)

Two directions, both optional:

1. **Pull from hockey-online**: read the live snapshot (`GET /api/live/v1/<publicId>`), fields
   `{running, at, wallMs, periodStart, periodEnd, countDown, phase, intermission, penalties, score}`, and drive
   the board from it. Works whenever the Pi has internet.
2. **Local timekeeper**: run the clock on the Pi without internet. The hockey-online timekeeper screen talks to
   the Pi on the LAN. hockey-online syncs when it is online.

The state model uses the same concepts (elapsed game time as anchor, periods, penalty rules), so a connector
maps fields one to one. Start with local operation, add the connector after the board protocol is complete.

## 6. Roadmap

| Step | Content | Depends on |
|---|---|---|
| 1 | Capture with correct polarity, verify byte values | none (done 2026-11-21) |
| 2 | Transmit test: score telegram (done 2026-11-21, both lines) | step 1 |
| 3 | Decode minutes/seconds, period, horn | step 1, key-by-key capture |
| 4 | Capture XD 280: penalties, 10 Min, timeout | second interface |
| 5 | Board output for all fields, horn on the board | steps 3 and 4 |
| 6 | hockey-online connector | step 5 |
| 7 | Read-only system for game operation: Raspberry Pi OS overlay file system, settings, logo and autosave on a separate writable partition | after the test phase |

## 7. Sources

* `captures/2026-11-19_daten2.md`: first capture (XP line, inverted polarity).
* [annax/reverse-engineering.md](annax/reverse-engineering.md): measurement method and safety plan; [annax/connections.md](annax/connections.md): connector photos and pinout.
* [hockey-online](https://hockeyonline.app): presets and game rules.
* Photos of board and controllers: `photos/`.

## Power and SD card

The Pi and the screen lose power when the game is over. The panel has a **Herunterfahren** button (panel itself or
PIN-unlocked admin session only, see `POST /api/system/shutdown` in [API.md](API.md)) that saves the game, writes the log
and powers the Pi off, so the power can be cut cleanly once the screen is black; unplugging without it stays safe too.
**Neu starten** beside it does the same and restarts the Pi (`POST /api/system/restart`); the game then waits for **Fortsetzen**
like after a power cut (another boot is always a passive start, `resume.py`).
Measures against SD card damage:

* Game state, settings and logo are written atomically (temporary file, then rename), only on change.
* The system log stays in RAM (journald `Storage=volatile`); `stadionuhr-logsync.timer` appends StadionUhr's lines
  to `/var/log/stadionuhr/stadionuhr.log` every 2 minutes, logrotate keeps 3 x 5 MB.
* No telegram capture file in game operation (`--no-log`).
* Later option (roadmap step 7): read-only root file system with a small writable data partition.
