English | [Deutsch](TESTPLAN.de.md)

# Test plan, ice rink, Saturday 10:15

Goal: understand all commands of the XP 280 and XD 280 and do the first transmit test.
Code and docs: https://github.com/<owner>/digital-annax-scoreboard.
Background is in `docs/SPEC.md` and `docs/PROTOCOL.md`.

## Rules

- The scoreboard must not be damaged. Transmit only with the original control unit unplugged.
- Never two transmitters on one line at the same time.
- After every test, plug the original cable back in and check that the scoreboard works normally.

## 0. Preparation on the Pi

```bash
git clone https://github.com/<owner>/digital-annax-scoreboard.git StadionUhr
cd StadionUhr
./deploy/install.sh
```

Afterwards the service runs passively on `http://<pi-ip>:8080` (port `/dev/serial0`; DE/RE on GPIO17 is only needed for a transmitter board that switches a driver-enable pin, the 5 V TTL interface board needs none).
Log: `journalctl -u stadionuhr -f`. With `--log`, captures end up in `captures/<date>.jsonl`.

Test without hardware: `stadionuhr serve --mock`.

## 1. History: polarity of the early MAX485 captures

The first captures went through a MAX485 receiver whose A and B inputs were swapped, so the received bits were inverted
and the clock bytes looked shifted. The steps taken then:

1. A/B were swapped back at the MAX485 receiver.
2. The clock was captured again: time telegrams had the same length in every cycle, without a trailing `00`.
3. The result of a goal was captured and compared with the earlier assumption
   (`a7 81 9d 81 9f 81 97 81 81 bf f9` = 1:0). Where the bytes differed, the new recording applies.

The deployed link is a 5 V TTL UART, so there is no polarity to fix on the line itself.

## 2. Measure the line without the console

- Voltage of the data line against GND when no console is connected (idle level).

## 3. XP 280 (black, clock and score): capture keys one by one

In the web UI tab "Labor" (lab) there is a marker button for every key. Procedure per key:
press the key, wait a few seconds, set a marker. Keep the clock stopped if possible.

| No. | Action | Expectation / question |
|---|---|---|
| 1 | T15 start, stop after 10 s | Cycle of 1 telegram/s, stop telegram with tenths |
| 2 | T5/T6: set clock to 20:00, 19:59, 10:00, 01:00, 00:59, 00:00 | Minutes/seconds encoding |
| 3 | T3 toggle count up/down, let it run briefly | Count direction in the telegram? |
| 4 | T4 time of day | Standard length |
| 5 | T10 period +1 (up to 3), SHIFT+T10 | Small digit between the goals |
| 6 | T13/T14 score +1, SHIFT+T13/T14 -1 | Confirms the score encoding |
| 7 | Count the score up to 100 | Hundreds digit ("1") |
| 8 | T7 horn, SHIFT+T7 | Horn telegram |
| 9 | T9/T11 timeout home/guest | What does the scoreboard show? |
| 10 | T2 change sport, then goal | Is byte `97` in the score the sport? |
| 11 | T1 clear | Reset telegram |

## 4. XD 280 (red, penalties): separate cable

Needs a second input (e.g. a 5 V USB-to-TTL serial adapter). Start with both lines:

```bash
sudo systemctl stop stadionuhr
.venv/bin/stadionuhr serve --port /dev/serial0 --xd-port /dev/ttyUSB0
```

With only one adapter: measure the cables one after the other and set the markers cleanly.
Check beforehand: same line settings (9600 8N1)?

| No. | Action | Expectation / question |
|---|---|---|
| 1 | Penalty home 2 min with player number | Penalty row shows "2" |
| 2 | Penalty guest 2 min, then 5 min | Second row |
| 3 | Let the clock run until the penalty time is under 1 min | Seconds countdown: does the XD send it or does the scoreboard count? |
| 4 | Clear penalty | |
| 5 | 10 min home and guest | "10 Min" display |
| 6 | 30" key per team | Timeout countdown: where does it appear (main clock, penalty row, points)? |
| 7 | 35", 45", 60" once each | Other countdown lengths |
| 8 | Third penalty for one team | What does the scoreboard show with more than two penalties? |

## 5. Bit-level capture (if the clock bytes are still unclear after step 1)

Record the raw signal with a logic analyzer (PulseView/sigrok) or the USB oscilloscope:
idle, start/stop, set clock, goal, penalty.

## 6. Transmit test (only outside of game operation)

1. Unplug the original control unit.
2. Enable transmitting:
   ```bash
   sudo systemctl stop stadionuhr
   .venv/bin/stadionuhr serve --port /dev/serial0 --enable-tx
   ```
   Note: since 2026-11-22, `--enable-tx` also turns on automatic transmitting. StadionUhr then sends clock and score
   itself (the time of day when there is no game); a replay from the Labor tab is overwritten at the latest by the
   next telegram. For pure replays, turn off the time-of-day display under Admin → System.
3. In the Labor tab, send a freshly captured score (bytes from step 1, not the old ones).
   The scoreboard should show the score.
4. Then send a captured time telegram in the stopped state (replay in the Labor tab).
5. If that works: run the effect `nibble_sweep` once (shows what the scoreboard displays for codes A to E).
6. Start the service passively again (`sudo systemctl start stadionuhr`), plug the original cable back in, check that it works.

## Please send back the results

- The `captures/*.jsonl` files with markers (e.g. commit them to the repo under `captures/`).
- Notes on what the scoreboard showed for each action (photos help).
- Measurements of the line without the console.
