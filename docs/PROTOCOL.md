# ANNAX XP 280 / XD 280 serial protocol

This page describes what the two ANNAX controllers send to the scoreboard, and what the StadionUhr sends in their place.
It is written for anyone who wants to drive an ANNAX board from their own hardware, or to check what the StadionUhr puts
on the wire.

The protocol was measured and decoded by [fishbach](https://github.com/fishbach), who also designed the interface
circuit board and measured the line: it is a 5 V TTL UART, not RS-485 (Christian Fischbach (fishbach), 2026-11-30). The tables are based on captures of the real controllers (see [captures/](../captures/)) and on a transmit
test on a real board (2026-11-21, both lines). Items marked as not captured or open were not measured.

The original hardware (control panels, plug pinout, CAS boards) is documented in [annax/README.md](annax/README.md).

Two controllers feed one board, each on its own cable:

* **XP 280** (black): game clock, score, period, horns.
* **XD 280** (red): penalty rows and the two "10 Min" lamps per team.

## At a glance

| Item | Value |
|---|---|
| Physical layer | 5 V TTL UART (not RS-485; measured by Christian Fischbach (fishbach)), one data line per controller cable, one transmitter per line |
| Serial settings | 9600 baud, 8 data bits, no parity, 1 stop bit (8N1) |
| Content | ASCII text telegrams |
| Telegram start | one lower case letter that names the telegram type |
| Telegram end | ETX (0x03) |
| Digits | ASCII `0` to `9`; `?` (0x3F) is an empty digit |
| Checksum | none |
| Polarity | The early captures went through a MAX485 receiver, which inverted the bits when its inputs were swapped (see "Legacy" at the end). The line itself is a 5 V TTL UART |
| Direction in game operation | the controller (or the StadionUhr) only sends; the board never answers |

Never put two transmitters on one line at the same time. The StadionUhr is meant to replace a controller, not to run
beside it: unplug the original controller before the StadionUhr sends.

## Frame layout

A telegram is `<letter> <payload> ETX`. Position `[0]` is the letter, the payload bytes are `[1]`, `[2]` and so on.

| Letter | Line | Meaning |
|---|---|---|
| `a` | XP | time and status (running, stopped, timeout) |
| `b` | XP | score home and guest, period |
| `e` | XP | automatic horn (period end, timeout end), timed by the board |
| `f` | XP | manual horn, repeated while the horn sounds |
| `g` | XD | home penalties: two rows and two 10-min lamps |
| `h` | XD | guest penalties, same layout, sent 14 ms after `g` |

The board shows digits only: a telegram with letters in a digit position is ignored. `?` blanks a digit.

## Example frame walkthrough

### Clock, running: `a?535?=????001` ETX

Captured on 2026-11-21 (the clock counting up). As bytes: `61 3f 35 33 35 3f 3d 3f 3f 3f 3f 30 30 31 03`.

| Position | Byte | Meaning |
|---|---|---|
| [0] | `a` (0x61) | time telegram |
| [1] | `?` | minutes tens digit, blank |
| [2] | `5` | minutes ones digit |
| [3] | `3` | seconds tens digit |
| [4] | `5` | seconds ones digit |
| [5] | `?` | unused, blank |
| [6] | `=` | constant marker |
| [7] to [8] | `??` | timeout markers (`8` = a timeout was taken), blank here |
| [9] to [10] | `??` | tenths of the stop moment in [9] (only in a stop telegram), blank here |
| [11] | `0` | home timeout taken (`1`) or not (`0`) |
| [12] | `0` | guest timeout taken (`1`) or not (`0`) |
| [13] | `1` | status: `1` = clock running (lamp off), `2` = stopped (lamp on) |
| end | 0x03 | ETX |

The clock shows 5:35. While the clock runs the controller sends one such telegram per second and repeats it about 40 ms
later.

### Score: `b?12?101?? ` ETX

Bytes: `62 3f 31 32 3f 31 30 31 3f 3f 20 03`.

| Position | Byte | Meaning |
|---|---|---|
| [0] | `b` | score telegram |
| [1] to [3] | `?12` | home score, right aligned: 12 |
| [4] to [6] | `?10` | guest score, left aligned toward the center: 10 |
| [7] | `1` | period 1 |
| [8] to [9] | `??` | unused |
| [10] | space | unused |

So the board shows home 12, guest 10, period 1. A score telegram is sent once per change.

### Penalties: `h==??56???5` ETX (XD 280)

Bytes: `68 3d 3d 3f 3f 35 36 3f 3f 3f 35 03`.

| Position | Byte | Meaning |
|---|---|---|
| [0] | `h` | guest penalties (`g` is home) |
| [1] | `=` | 10-min lamp 1 is on |
| [2] | `=` | 10-min lamp 2 is on |
| [3] to [4] | `??` | meaning unknown, kept blank |
| [5] to [6] | `56` | row 1: 56 seconds left (a row shows seconds under one minute) |
| [7] to [8] | `??` | meaning unknown, kept blank |
| [9] to [10] | `?5` | row 2: 5 (whole minutes while 1:00 or more) |

### Horn and period end

* Manual horn (XP key T7): `f` ETX, sent back to back (about every 2.1 ms) for as long as the horn sounds: `66 03 66 03 ...`.
* Period end at 20:00: the clock shows `a1959?=????001`, then the board horn telegram `e` ETX (`65 03`), then the stopped
  time `a2000=???0?002` (status `2`: the red lamp next to the clock lights).
* Since #424 StadionUhr sends this `e` only where one blast is wanted (a regular period but the last). Where the game ends
  (last period, overtime, sudden death goal, shootout) and in a mode with the shift horn it sends the stopped time and the
  dark repeat without `e` and then three `f` streams of 0.9 s, 0.35 s apart. How long the board sounds `e` and how it
  sounds right behind the stop telegram is still to be tried on the real board.

## Captured examples

All lines come from [captures/](../captures/) (German capture notes).

| What | Bytes (hex) | ASCII |
|---|---|---|
| Clock 5:35, running | `61 3f 35 33 35 3f 3d 3f 3f 3f 3f 30 30 31 03` | `a?535?=????001` ETX |
| Clock 13:09, running | `61 31 33 30 39 3f 3d 3f 3f 3f 3f 30 30 31 03` | `a1309?=????001` ETX |
| Clock 20:00, stopped at period end | `61 32 30 30 30 3d 3f 3f 3f 30 3f 30 30 32 03` | `a2000=???0?002` ETX |
| Score 0:1, period 1 | `62 3f 3f 30 3f 31 3f 31 3f 3f 20 03` | `b??0?1?1?? ` ETX |
| Score 12:10, period 1 | `62 3f 31 32 3f 31 30 31 3f 3f 20 03` | `b?12?101?? ` ETX |
| Period 3 | `62 3f 31 32 3f 31 30 33 3f 3f 20 03` | `b?12?103?? ` ETX |
| Manual horn | `66 03` | `f` ETX |
| Automatic horn | `65 03` | `e` ETX |
| XD home: row 1 at 37 s, row 2 = 5 min | `67 3f 3f 3f 3f 33 37 3f 3f 3f 35 03` | `g????37???5` ETX |
| XD guest: both 10-min lamps, row 1 = 56 s, row 2 = 5 min | `68 3d 3d 3f 3f 35 36 3f 3f 3f 35 03` | `h==??56???5` ETX |
| XD guest: everything dark | `68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03` | `h??????????` ETX |

## Telegram reference: XP 280

**Transmit verified 2026-11-21:** the Raspberry Pi sent telegrams successfully on both lines (XP 280 and XD 280),
the board displayed them. A time telegram with letters in the digit positions (`aAAAA...`) is ignored by the board:
digits accept `0`..`9` and `?` (blank) only.

ASCII over a 5 V TTL UART, 9600 baud 8-N-1. Every telegram starts with a letter and ends with **ETX (0x03)**.
Digits are ASCII `0`..`9`, `?` (0x3F) is an empty digit. Capture: `captures/2026-11-21_ascii_korrekte_polaritaet.md`.
In the tables, `[n]` is the byte position as in the walkthrough above.

| Header | Telegram | Example | Layout |
|---|---|---|---|
| `a` | Time, every second while running, repeated after ~40 ms | `a?535?=????001` ETX = 5:35 | [1..4] mm:ss (leading minute digit blank), [5] `?`, [6] `=`, [7] `8` home timeout taken, [8] `8` guest taken, [9..10] `??`, [11] home taken, [12] guest taken, [13] `1` running, ETX |
| `b` | Score, once per change | `b?12?101?? ` ETX = Heim 12, Gast 10, period 1 | [1..3] Heim right-aligned, [4..6] Gast left-aligned toward the center (1 = `?1?`, 10 = `?10`), [7] period, [8..9] `??`, [10] space, ETX |
| `f` | Manual horn (T7), `f` ETX back to back (~2.1 ms) for as long as the horn sounds. The Pi sends it in 50 ms chunks while the HUPE button is held (SPEC.md 4.5); captured presses were 60 to 180 ms, a longer hold and a hold during running time are not captured yet | `66 03 66 03 …` | no payload |
| `a` (stopped) | Time, stopped. Status digit = red lamp left of the clock: 1 off (running), 2 on (stopped), stays on until the next telegram | `a?045=???7?002` = 0:45.7 stopped | [1..4] mm:ss, [5] `=`, [6..8] `???`, [9] tenths of the stop moment, [10] `?`, [11..13] `002` |
| `a` (timeout) | Team timeout: main clock shows the 30 s countdown, twice per second, lamp stays on. "Timeout taken" markers stay set | `a?026=?8???102` home, `a?004=?88??112` guest after home | [1..4] remaining, [7] `8` home taken, [8] `8` guest taken, [11] `1` home taken, [12] `1` guest taken, [13] `2` stopped |
| `e` | Automatic horn, fixed length, timed by the board: period end of a regular period but the last, timeout end, intermission end (the end of the game is three `f` blasts since #424); StadionUhr also sends it once when a warm-up countdown started by hand reaches 0:00 (docs/SPEC.md 4.11; the automatic warm-up of #420 ends with 2 s of `f`) | `65 03` | no payload. After a timeout: `e`, then the stopped game time with the markers (`a?048=?888?112`). After the warm-up countdown: `e`, then the stopped starting time of the game (`a?000=???0?002`, or `a2000=???0?002` counting down) |
| clear (T1) / switch off | Whole board blank, lamp off. The XP 280 sends the same when it is switched off | `a??????????   `, `b????????? ` | status three spaces |
| `a` (time of day) | Idle clock: HH:MM in the mm:ss digits, status 1 (lamp off), twice 40 ms apart at each minute change. Not captured from an original, built from the running layout | `a1945?=????001` = 19:45 | [1..4] HHMM zero padded, rest as running |
| `b` (blank score, Eisdisco) | Eisdisco: the score telegram with every digit blank, the same bytes as the `b` half of the clear telegram, sent while the time of day shows | `b????????? ` | [1..9] `?` (home, guest, period blank) |
| pregame / postgame (StadionUhr, docs/SPEC.md 4.11) | Pregame "Uhrzeit" = the idle clock above. Pregame "Countdown": the warm-up countdown in the ordinary time telegrams (running: `a1959?=????001` twice per new second; standing: stop telegram with the tenth, `a1950=???6?002`), the normal score `b??0?0?1?? `. Postgame: after the delay the time-of-day telegram (2 per minute) with the final score unchanged, XD rows blank | `a1945?=????001` + `b??3?2?3?? ` | as the telegrams above, nothing new on the wire |
| reset / sport mode selected | Stop telegram 0:00, then score 0:0 period 1 (also when Eishockey is selected). Idle exception (idle clock on and synchronised, game pristine): the time-of-day telegram instead of the stop telegram, the score stays 0:0 | `a?000=???0?002`, `b??0?0?1?? ` (idle: `a1945?=????001`, `b??0?0?1?? `) | |

## Free digits (Gott-Modus, docs/SPEC.md 4.11)

Every digit position the telegrams above confirm, each set to `0`..`9` or `?` (blank), and nothing else:

| Telegram | Position (byte) | Source |
|---|---|---|
| `a` lamp off | `a` m10 [1] m1 [2] s10 [3] s1 [4] `?=????001` | running layout, captured |
| `a` lamp on | `a` m10 m1 s10 s1 `=?????002` | stop layout with [9] blank: the captured timeout layout without markers (inferred, the exact bytes were captured only with markers) |
| `b` | `b?` h10 [2] h1 [3] `?` g10 [5] g1 [6] period [7] `?? ` | captured ([5] is the left guest digit: 1 = `?1?`); [1] and [4] stay `?` |
| `g` / `h` | lamp1 [1] lamp2 [2] `??` row1 [5][6] `??` row2 [9][10] | captured; [3..4] and [7..8] stay `?` (meaning unknown) |

Horn rhythms (Gott-Modus): the manual horn `f` stream (above) switched on for each on-step and left silent for each off-step, on the XP line only; a rhythm step is one `f` ETX run of `round(on / 2.083 ms)` telegrams (docs/SPEC.md 4.11). Animations show at most 10 frames per second: at most 270 bytes/s on XP and 240 bytes/s on XD (28 % / 25 % of 960 bytes/s at 9600 baud).

Golden examples: all 8 with every lamp = `a8888=?????002`, `b?88?888?? `, `g==??88??88`, `h==??88??88`; all dark =
`a?????=????001`, `b????????? `, `g??????????`, `h??????????`.

Not measured (needs a test on the real board): whether the clock shows digits no game time has (seconds tens above 5, a
minutes tens digit in the running layout), period 0, `88` in a penalty row, the lamp-on layout without markers; a blank
inside a number (e.g. s10 blank, s1 lit: `?` was captured as a leading blank and in the all-blank clear telegram only). Not used:
the 0xB0 "dark digit" (hypothesis), the timeout markers, the XD bytes [3..4] and [7..8] (perhaps player numbers), the
score "hundreds" byte.

## XD 280 (penalties, own cable)

The XD 280 has its own cable and its own serial port on the Pi (`/dev/ttyAMA3`, UART3). It sends two telegrams per update, `g` (home) and `h` (guest). The two 10-min lamps and the two penalty rows each have fixed byte positions, see the walkthrough above.


| Header | Telegram | Example | Layout |
|---|---|---|---|
| `g` / `h` | Home / guest penalties, both together (h 14 ms after g), on change and every second while running | `h==??56???5` = guest: both 10-min lamps, row 1 = 56 s, row 2 = 5 min | [1] `=` 10-min lamp 1 (T16/T12), [2] `=` 10-min lamp 2 (T17/T13), [5..6] row 1, [9..10] row 2, [3..4] and [7..8] open |

Rows: whole minutes while >= 1:00, seconds below, an expired row shows `0` until deleted with SHIFT + row key.
The two 10-min lamps per team sit left and right of "10 Min"; the XD counts the 10 minutes itself.
A held (coincidental) penalty is never sent: its row stays blank (#387); the virtual board view hides it too.
StadionUhr sends a 10-min misconduct as its lamp only, never as digits in a penalty row (#249). In the last 10 s of a misconduct its
lamp blinks: lit in the first half of each second (the step in which the clock shows its next second, so it goes out with the row
changes of that step), dark in the second half. That is two `g`/`h` pairs per second during the blink only (48 bytes/s, 5 % of the
line); otherwise the XD line still sends on change. A lamp whose misconduct expired stays dark for 10 s before a third misconduct of
the team takes it.
StadionUhr clears an expired penalty automatically instead of keeping the `0` (deliberate difference).

Approach: the board is a plain display, all logic sits in the controller. StadionUhr therefore sends time
values directly (set clock, intermission countdown as ordinary running telegrams) instead of copying every
controller mode. After a period end the XP 280 shows the 15 min intermission countdown on the main clock.

SHIFT+T2 "Betriebsart fixieren" (lock the operating mode), complete dump 10:09:33 and 10:09:49, clock stopped:
the dark telegram `a B0 B0 B0 B0 =?88??112` followed 2 ms later by `0x11` ETX (DC1); at 10:09:41 the normal stop
telegram returns. Controller-internal mode lock, not needed for game operation, StadionUhr never sends it.
The dark telegram also appears as the second copy at a period end.

Last minute of every period (#259, a hypothesis, not captured: the XP 280 at the rink counts up): with the per-game
switch on (Modus page, on by default) the four clock digits show the time left as seconds (leading blank), tenth and
hundredth, in both counting directions: a counting-up clock switches at 19:00 of a 20-minute period to 59:99 and
counts down to 0:00. `a?947?=????001` is " 9:47" running, `a5999?=????001` is "59:99". The period end sequence then
shows 0:00 (`a?000=???0?002`), not 20:00; with the switch off it stays as captured. The stop telegram keeps the measured stop
layout with the same four digits and the tenth in [9]: `a?947=???4?002`. StadionUhr sends one such telegram at most
every `last_minute_interval_ms` (admin setting, 50 to 100 ms, default 55; also never sooner than that after any other
time telegram left the line). The value is the remaining time at the instant of sending, rounded down to the
hundredth, so 0.00 appears only when less than a hundredth is left; a time set by hand shows exactly as set (#342). 55 ms is not a multiple of 10 ms, so the hundredths
digit keeps changing. To confirm on the board: the layout, and that the board keeps up with this rate.

Stopped in the last minute (#329, not captured): the stop telegram blinks so that the standing time is not read as a
time of day. 0.5 s the stop telegram as above, 0.5 s the same telegram with the four clock digits and [9] blank:
`a?947=???4?002` / `a????=?????002`, one telegram per phase change (two per second, far below the paced rate). Blank
is `?` (0x3F), the code the controller sends for a dark digit (the leading blank, and the T1 clear `a??????????`); no
native blink is captured (the single `B0` telegram after a period end and with SHIFT+T2 is not understood), so the
blink is sent. Status 002 (red lamp) and the timeout markers stay in both phases; score and penalty telegrams are not
touched. Starting the clock ends it at once: the paced last-minute telegrams take over, again never sooner than
`last_minute_interval_ms` after the last time telegram. Static as before: a stop above one minute, 0.00 (a period
end, also after "undo period end") and the final time of a game.

Still open: the dark repeat (`B0 B0 B0 B0`) after a period end, the meaning of `=` and of the remaining `?` positions
(the XD bytes [3..4] and [7..8]), and the hundreds digit of the score. The timeout and the XD 280 line are captured.

## Legacy: the first capture (inverted polarity)

Everything below this heading is history (the key charts of the two controllers further down are still handy). It describes the first capture, taken before the A and B inputs of the MAX485 receiver were found to be swapped, and is kept only because `stadionuhr/legacy.py` still decodes that file. Do not use it as a reference for the protocol. The sections above are the protocol.

The byte values in the sections below were read through a MAX485 receiver with A and B swapped. They are kept for the old capture
(`stadionuhr/legacy.py`). An aligned inverted byte r maps to the true character `(~r >> 1) & 0x7F`.


> **Polarity caveat (2026-11-20):** in the first capture the A/B inputs of the MAX485 receiver were swapped (the line itself is a 5 V TTL UART),
> so the Pi received inverted bits. The byte values below are consistent and reproducible, but they are the
> inverted view and the shifting clock bytes are most likely an artifact of it. Re-capture with A/B swapped
> back before trusting the encoder for transmitting.

Status as of 2026-11-20, based on one passive capture (`captures/2026-11-19_daten2.md`, about three minutes).
The bytes are what the Raspberry Pi UART reads at **9600 baud, 8-N-1**.

## Status overview

| Item | Status | Confidence |
|---|---|---|
| Line speed and framing (9600 8-N-1 as read by the Pi) | Readable, stable | High |
| Two telegram types: `0x4F` time, `0xA7` score | Confirmed | High |
| Terminator `0xF9`, trailing `0x00` = line idle | Confirmed | High |
| Digit encoding `0x81 \| (~d & 0xF) << 1`, `0x81` = blank | Confirmed on 20 score telegrams | High |
| Score telegram layout (home/guest, 0 to 99) | Decoded, every captured score telegram re-encodes byte for byte | High |
| Score hundreds digit ("1" on the board) | Not captured | Unknown |
| Time telegram: running/stopped flag | Decoded | Medium |
| Time telegram: tenths of a second in stop telegram | Decoded, matches timestamps 5 of 5 | Medium |
| Time telegram: minutes and seconds | **Not decoded** | Open |
| Clock direction (up or down) | Not determined | Open |
| Period digit (small single digit between the scores, 0 to 9 possible) | Not captured | Open |
| Score telegram byte 6 (`97` = 4) as sport mode | Hypothesis | Low |
| Penalties (2 rows per team) | Not captured | Open |
| "10 Min" indicators | Not captured | Open |
| Horn | Not captured | Open |
| Board accepts telegrams from the Pi | **Not tested** | Open |

## Telegram behavior

* While the clock runs, the controller sends one time telegram per second, each twice about 50 ms apart.
* When the clock stops, one stop telegram is sent (status 2, with tenths). After that the line is silent.
  The board keeps showing the last value. It does not count on its own.
* Score telegrams are sent once per change.

## Digit encoding

```
byte = 0x81 | ((~digit & 0x0F) << 1)

0 -> 9F   1 -> 9D   2 -> 9B   3 -> 99   4 -> 97
5 -> 95   6 -> 93   7 -> 91   8 -> 8F   9 -> 8D   blank -> 81
```

## Score telegram

```
A7  HT HU  GT GU  81 97 81 81 BF  F9
    home   guest  (constant in all captures)
```

Hypothesis for the constant bytes: `97` is digit 4, and Eishockey is the 4th entry of the XD 280 sport selector
(Handball, Basketball, Volleyball, Eishockey). It may be the sport mode. Test by capturing a score change in
another sport mode.

Example: home 10, guest 9 = `A7 9D 9F 81 8D 81 97 81 81 BF F9`.
Leading zero is sent as blank (`81`).

## Time telegram

```
running: 4F 60 [c1 c2 c3] 85 81 81 81 81 9F 9F 9D F9
stopped: 4F 60 [c1 c2 c3] 81 81 81 [tenths] 81 9F 9F 9B F9
```

The last digit byte before `F9` is a status flag: 1 = running tick, 2 = stopped.

The clock bytes `c1..c3` do **not** follow the digit pattern. Observations:

* Bits 5 to 7 of `c2` count through 7..0 in steps of `0x20` (`F6 D6 B6 96 76 56 36 16`), then two more values
  follow with `c3` changing from `16` to `81`. That is ten states per `c1` value, so `c2/c3` carry the seconds units.
* `c1` steps `96 -> 76 -> 56 -> 67 -> B3` at each ten-second boundary.
* Between 20:45:56 and 20:46:46 the frames alternate every second between two layouts and one byte blinks (`D9`/`59`).
  This is unexplained.
* The stop telegram is one byte shorter in the clock region than the running telegram.

Interpretation: the minute/second region is most likely not 8-N-1 aligned on the wire. The UART then resynchronizes on
whatever falling edge it sees, which produces shifting byte values. A byte-level capture cannot resolve this.

## Controllers and keys

Two controllers exist: the black ANNAX XP 280 for clock and score, and the red ANNAX XD 280 for penalties. The capture so far is most likely from the XP 280.

**ANNAX 280XP** ("Bedientasten Eingabe XP", from the chart in the case lid):

| Key | Function | Key | Function |
|---|---|---|---|
| T1 | Löschen (clear) | T9 | Auszeit HEIM (timeout home) |
| T2 | Sportart (sport mode) | T10 | Spielabschnitt (period) |
| T3 | Vorwärts/Rückwärts (clock direction) | T11 | Auszeit GAST (timeout guest) |
| T4 | Normalzeit (standard period length) | T12 | Aufschlag GAST (serve guest) |
| T5 | Minuten (set minutes) | T13 | Ergebnis HEIM (score home) |
| T6 | Sekunden (set seconds) | T14 | Ergebnis GAST (score guest) |
| T7 | Hupe (horn) | T15 | Start/Stop |
| T8 | Aufschlag HEIM (serve home) | SHIFT | second function, e.g. score minus 1 (per the printed sheet, partly legible) |

The XP 280 has **no keys for penalties or the 10 Min indicators**. These come from the **ANNAX XD 280** (the red penalty controller, confirmed)
(numeric keypad, "2-Min", "5-Min", "10-Min" keys, T16 to T19 per team next to the HEIM/GAST LED fields,
sport selector with Handball, Basketball, Volleyball, Eishockey, Tennis, Manuell ST/SP, Extern).

The XD 280 uses its **own cable** to the board. It needs a second adapter and a separate recording
(`--xd-port`). Every recorded frame carries its line (`xp` or `xd`).

XD 280 keys visible on the front: a time row with **30", 35", 45", 60"**, a minutes row with 2, 3, 4, 5, 10
(labeled "2-Min", "5-Min", "10-Min" below), numeric keypad 0 to 9, SHIFT, and per team four keys T16 to T19 (home)
and T12 to T15 (guest) next to the LED fields.

Functions relevant for ice hockey:

| Function | Controller | Expected board behavior | Status |
|---|---|---|---|
| Penalty 2 / 5 min with player number | XD 280 | 2-digit row per penalty: minutes, then seconds under 1:00 | Not captured |
| 10 Min (misconduct) | XD 280, "10-Min" key | "10 Min" indicator per team | Not captured |
| Timeout | XD 280 30" key, or XP 280 T9/T11 | 30-second countdown (one timeout per team under IIHF/DEB rules). Where it shows is unknown: main clock, penalty row or the dot blocks next to "10 Min" | Not captured |
| Serve (Aufschlag) | XP 280 T8/T12 | Volleyball/tennis only, not needed for ice hockey | Skip |

Open questions:
* Whether the XD 280 uses the same line settings and telegram format as the XP 280.
* Where the timeout countdown appears on the board, and whether XP T9/T11 and XD 30" produce the same telegram.

## Next measurement session

1. **Bit-level capture.** Record the raw line with a logic analyzer (a cheap 8-channel USB analyzer with sigrok/PulseView
   is enough) or by sampling the Pi GPIO at 100 kHz or more. That shows the true framing of the clock bytes.
2. **Controlled actions with marks.** Run `stadionuhr serve` (passive) and use the "Labor" tab marks (named after the
   keys) while pressing buttons. Each key separately, a few seconds apart, clock stopped where possible. On the XP 280:
   * Clock set to 20:00, 19:59, 10:00, 01:00, 00:59, 00:00 (stopped, so only one telegram per value)
   * Direction forward and backward (T3)
   * Period +1 (T10)
   * Timeout home/guest (T9/T11), sport mode (T2)
   * Then plug in the XD 280: penalty 2 min and 5 min home and guest with player number, delete penalty,
     10 Min home and guest, 30" key (timeout) for each team, note what the board shows during the countdown
   * Horn (T7)
   * Score up to 100 for the hundreds digit
3. **First transmit test (outside of game operation, original controller unplugged).**
   Replay a captured score telegram, for example `A7 81 9D 81 9F 81 97 81 81 BF F9` (home 1, guest 0).
   If the board shows 1:0, the Pi can drive the board and the score function is ready.
4. **Nibble test.** Run the `nibble_sweep` effect once to see how the board renders codes 0xA to 0xE.

## Fallback if the clock bytes stay opaque

Record the clock telegram for every value we need (00:00 to 20:00 in the stop state gives 1201 telegrams) and replay
from a lookup table. This works without understanding the encoding, as long as the board accepts replayed telegrams.
