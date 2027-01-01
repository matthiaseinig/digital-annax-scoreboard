English | [Deutsch](ARCHITECTURE.de.md)

# Architecture

How the StadionUhr is put together: the hardware chain from the Raspberry Pi to the ANNAX scoreboard, the software
that runs on the Pi, and how it talks to [hockey-online](https://hockeyonline.app). For the build see
[HARDWARE.md](HARDWARE.md) and [INSTALL.md](INSTALL.md); for the bytes on the wire see [PROTOCOL.md](PROTOCOL.md).

Contents: [Overview](#overview) | [Components](#components) | [Game data flow](#game-data-flow) |
[Processes and files](#processes-and-files) | [Access and safety](#access-and-safety) |
[Connection to hockey-online](#connection-to-hockey-online)

## Overview

```mermaid
flowchart LR
    subgraph Pi["Raspberry Pi 4"]
        direction TB
        subgraph Server["stadionuhr (FastAPI, port 8080)"]
            direction TB
            Engine["engine and state<br/>clock, penalties, horns"]
            Journal["journal<br/>(game events)"]
            Api["HTTP API and WebSocket"]
            Engine --> Journal
            Engine --- Api
        end
        Sound["sound worker<br/>(mpv, own process)"]
        Kiosk["Chromium kiosk<br/>touch panel"]
        Updater["updater<br/>(systemd unit)"]
        Server <--> Sound
        Kiosk <--> Api
    end
    Panel["Pi touch display<br/>Waveshare 10.1 DSI"] --- Kiosk
    Phone["phones and laptops<br/>on the rink network"] <--> Api
    Server -- "/dev/serial0 (mini UART)<br/>UART3 /dev/ttyAMA3" --> Board["Interface board<br/>(two-transistor stage)"]
    Board -- "XP wire" --> XP["ANNAX XP 280 input<br/>clock, score, period"]
    Board -- "XD wire" --> XD["ANNAX XD 280 input<br/>penalties"]
    Sound -- "USB audio, RCA" --> Mixer["hall mixer"]
    Server -- "LAN" --> Daslight["Daslight laptop<br/>show lights"]
    Server -- "LAN, HTTP" --> Shelly["Shelly relay<br/>hall light"]
    Server -- "HTTPS, ICS" --> Eisplan["Eisplan<br/>calendar feed"]
    Server -- "HTTPS GET, WebSocket" --> HO["hockey-online<br/>and its relay"]
    Updater -- "git ls-remote" --> GitHub["GitHub<br/>release tags"]
```

The Pi is the only thing that writes to the scoreboard. Everything else (the panel, phones, light, sound, hockey-online)
talks to the Pi, never to the board. The ANNAX board is a plain display: all game logic lives in the controller, so the
StadionUhr holds the whole game state itself and sends finished time, score and penalty values.

## Components

| Component | What it does | Code |
|---|---|---|
| **Raspberry Pi 4 (4 GB)** | Runs everything below on Raspberry Pi OS (64-bit, Trixie). No internet is needed in game operation | `deploy/` |
| **Interface board** | A two-transistor stage on perfboard between the Pi's 3.3 V UART pins and the ANNAX wires. Send only in game operation. Designed and built by [fishbach](https://github.com/fishbach) | [HARDWARE.md](HARDWARE.md) |
| **ANNAX XP 280 input (main board)** | The scoreboard's clock, score, period and horn input. A telegram per change, 9600 8N1 ASCII | [PROTOCOL.md](PROTOCOL.md) |
| **ANNAX XD 280 input (penalty board)** | The scoreboard's penalty rows (two per team) and the two "10 Min" lamps per team, on its own cable | [PROTOCOL.md](PROTOCOL.md) |
| **Touch panel** | The Waveshare 10.1 inch DSI display, rotated to landscape, 1280 x 800. It is the operator's screen | `stadionuhr/web/panel/` |
| **Chromium kiosk** | Chromium in full screen on the desktop session (labwc) opens `http://localhost:8080/panel?kiosk=1` at boot. The panel is plain JavaScript, no build step | `deploy/kiosk.sh` |
| **FastAPI server** | The one Python process `stadionuhr serve`: serial lines, game engine, HTTP API, WebSocket, roles and PIN, all the services below. Documented API: [API.md](API.md) | `stadionuhr/server.py` |
| **Engine and state** | The game: clock, periods, intermission, overtime, shootout, penalties (locked to the game clock), timeouts, horns, presets. It decides what the board shows and sends the telegrams | `engine.py`, `state.py`, `presets.py`, `protocol.py`, `transport.py` |
| **Time before the game** | Warm-up, horn and the countdown to the planned start of a game from the Eisplan, worked out from that start and the time of day only (#420) | `stadionuhr/warmup.py`, [SPEC.md](SPEC.md) 4.11 |
| **Journal** | An append-only file with one line per game action in game seconds (the Spielverlauf). It works without hockey-online and feeds the relay | `journal.py` |
| **Sound worker (mpv)** | A separate process that plays music and effects through the USB audio adapter, so a slow or broken sound can never hold up the board. One mpv per voice. MUSIK STOPP is decided by the server and acknowledged by the worker | `stadionuhr/sound/`, [SOUND.md](SOUND.md) |
| **Lights** | Daslight: the Pi is one more remote of the Daslight 5 laptop on the LAN (goal lights, entrance cues). Shelly: a relay for the hall light, local HTTP, with a webhook back to the Pi | `stadionuhr/lights/`, [LIGHTS.md](LIGHTS.md) |
| **Eisplan** | The rink's ice schedule from a private Google Calendar ICS feed: what is on the ice now and next, with a suggested mode and teams. Parsed in an isolated child process | `stadionuhr/eisplan/`, [EISPLAN-ANALYSE.md](EISPLAN-ANALYSE.md) |
| **Signage link** | Pairs with the hockey-signage screens on the rink network and switches them by mode over their LAN API (http, port 8080, private addresses only). One background thread with 2 s timeouts; the game never waits for a screen | `stadionuhr/signage.py`, `stadionuhr/signage_link.py`, [SIGNAGE.md](SIGNAGE.md) |
| **hockey-online link and relay** | Read-only game data from hockey-online, and the relay link as the timekeeper device. See below | `stadionuhr/ho/`, `stadionuhr/horelay/` |
| **Updater** | A systemd timer checks GitHub for a newer release tag every 6 hours; an admin installs it from the panel; a failed update rolls back by itself | `stadionuhr/updater.py`, `deploy/update.sh` |
| **Trainer phone page** | A phone paired with a trainer QR code may only control music and the main hall light | `stadionuhr/trainer.py` |

## Game data flow

```mermaid
sequenceDiagram
    participant Op as Operator (panel or phone)
    participant S as StadionUhr server
    participant B as ANNAX board
    participant J as Journal
    Op->>S: start clock, goal, penalty, timeout
    S->>S: engine updates the game state
    S->>B: telegrams on XP (a, b, e, f) and XD (g, h)
    S->>J: one line per action, in game seconds
    S-->>Op: new state over WebSocket
```

Operators act on the panel or on a paired phone. The engine owns the one game state and every change goes through it. After
a change it sends the matching telegrams (the clock once per second while it runs, the score on each change, the penalty
rows on each change and every second while the clock runs). A game autosave lets a power cut resume the game.

## Processes and files

| Process | Started by | Notes |
|---|---|---|
| `stadionuhr serve` | systemd (`stadionuhr.service`), at every boot | Runs as your user; an update that was interrupted is rolled back before the start |
| sound worker | the server, in its own process group | Ends when the server ends; no mpv outlives it |
| Chromium | the desktop autostart written by `deploy/kiosk.sh` | Opens the panel |
| update installer | `stadionuhr-update.service`, started by the server | Runs as root, restarts the server |

Data (`--data`, default `./data` in the repository folder): `config.json` (settings, PIN hash, paired devices), the team and
crest library, sound library and board, the game autosave, `journal/` (one file per game), `ho/` (copies of linked
hockey-online games), `ho-relay/outbox.json` (the relay outbox). Captures of the serial lines are off in game operation.

## Access and safety

* Roles: viewer (anyone on the LAN, read only), trainer (a paired phone: music and hall light only), operator (the panel
  itself, a paired phone), admin (operator plus settings, behind the admin PIN). See [SPEC.md](SPEC.md) section 5.2.
* The software is passive until sending is switched on; the service switches it on at every start, so connect the Pi to
  the board only when the original controller is unplugged.
* Never a Pi GPIO directly on an ANNAX line; the interface board is the only path.
* hockey-online data is untrusted input: the host is allow-listed, redirects are not followed, bodies are size-capped and
  every field is read strictly. The game on the clock never waits for a network call.

## Connection to hockey-online

[hockey-online](https://hockeyonline.app) is a separate, online scorekeeping app. The StadionUhr works without it. When both
are used, they are connected in two ways, both started by the timekeeper at the panel (the "HockeyOnline: Nicht verbunden"
button on the pregame page, which opens the connect sheet):

1. **Read channel.** The StadionUhr reads the game from hockey-online's public routes with plain HTTPS GET requests: the
   teams, their colours and crests, the lineups and the live events. It never writes anything over this channel.
2. **Relay link as the timekeeper device.** The StadionUhr pairs with a game through a relay (a small Cloudflare Worker of
   hockey-online) with a link code, and then acts as the **timekeeper device** of that game: it reports the game clock
   and the period starts and ends to the scorekeeper's app, in real time, over one WebSocket. A StadionUhr enrolled as a
   device (Admin > System) can get this link without a code: it offers itself to the matched game (`horelay/offer.py`,
   the matcher `ho/match.py`), polls its open offer every 10 s, and hands the link the scorekeeper's accept produced to the
   relay exactly like a typed code ([CONNECTING.md](CONNECTING.md#7-hockey-online)). The game a scorekeeper opens in
   hockey-online at this venue ("calls", #382, hockey-online relay protocol section 9.12) reaches the clock too: the offers'
   10 s tick polls `GET /api/tk/v1/devices/self/calls` (`horelay/offer_calls.py`, `pollS` 20 to 300 s, default 60 s; no
   poll while a link (but a parked one, below) or an open offer holds every field; 404, 401 and 403 mean no calls and a 10 minute back-off, so a host
   without the route costs one request every 10 minutes). Exactly one call, one field set up, the field free and the board
   fresh (the pregame or no period played): the offer goes out at once. Any other case waits in the status for one tap
   (`state.ho_offer.calls`), and so does a call that could be the wrong game (#402): another game is linked that is neither
   final nor of a past day, the call names another field, a **Spiel suchen** list is open, the clock is not synchronised, or
   the game was (or may have been) played on this clock over a code. A call seen more than 10 minutes ago is ignored. The
   team names come from the read client by uuid, never from the calls answer. A read link of a game that is final or of a
   past day is replaced by the offered game, so the board takes that game's teams, but never over names someone typed. The
   read link of a running or a coming game and a board in use are never touched, and nothing is applied when the board
   changed while the game was read (`offer_read_link` in `server.py`).

**The end of a link (#399).** hockey-online ends a link seconds after the final, or keeps it for the next games ("Für die
nächsten Spiele behalten"): then it reports `final` and closes its socket, with no other signal. The StadionUhr cannot tell that
from a browser closed too early, so a link that is `final` with the host gone is **parked** (`HoRelay.parked`): no timer and no
new game on the board ends it, and the next scoresheet takes it over (a new epoch, `Outbox.on_host_mode`). A parked link does not
block: its field counts as free for a tap, but nothing is offered over it by itself. A typed code (`POST
/api/ho/relay/pair`) or an accepted offer ends it at the relay and takes its place (`_make_room`). A forgotten one ends by the
relay's retention (24 hours after the final). While the StadionUhr is offline no link counts as parked, because the next
scoresheet may have taken it over unseen. The old game's tk.v3 team data stays with the kept link until the next scoresheet
sends its own; it goes with the link when that ends after a new game began on the board (`on_done`).

```mermaid
flowchart LR
    SU["StadionUhr<br/>(timekeeper device)"]
    Relay["Relay<br/>Cloudflare Worker"]
    App["hockey-online<br/>scorekeeper app"]
    Pub["hockey-online<br/>public game routes"]
    SU -- "HTTPS GET<br/>read channel" --> Pub
    SU -- "WebSocket tk.v2 or tk.v1<br/>anchor and journal entries" --> Relay
    Relay -- "acks, results, mode,<br/>scorekeeper online" --> SU
    Relay <--> App
```

### Pairing with a link code

1. The scorekeeper shows a **link code** for the timekeeper device in hockey-online. It is eight
   characters of letters and digits, shown as `XXXX-XXXX` (for example `7KQ2-M9XD`), valid for 10 minutes, single use.
2. The timekeeper types it in the HockeyOnline sheet of the panel (the same one that links the game).
   Typing is forgiving: case, spaces, hyphens, any Unicode dash and zero-width characters do not matter, and `O`, `I` and `L` are read as `0`, `1`, `1`.
3. The StadionUhr redeems the code at the relay (`POST /api/tk/v1/redeem`). The relay answers with a link id and a token.
   The Pi keeps them in its configuration file (mode 0600, only in a backup if you export secrets); the token is never
   logged and never shown.
4. The Pi opens the WebSocket to the link with the token. The relay answers with a `welcome` that says whether the
   scorekeeper's app is online, the game's mode (preparation, pregame, live, final), how many entries the relay already
   holds, and the current clock anchor.
5. **Disconnect** ("Stadionuhr trennen") sends `end` to the relay and drops the token. If the relay is not reachable the
   end is kept and sent as soon as it is.

Not paired, the relay code does nothing: no thread, no network, no file writes.

### Which data flows when

| When | Direction | What |
|---|---|---|
| **On connect** (linking a game) | hockey-online to StadionUhr, read channel | The **teams** (name, short name), their **colours** (only when the scorekeeper chose them), the **crests** (PNG logos, fetched once per game and team with an ETag), the game **setup** (number and length of periods, intermission length), the **lineups** (player numbers, names, goalies, starting players) and the venue and start time. The sides on the board take the teams only at link time and at "Aktualisieren", never from a background read, so an operator's edit during the game is never undone |
| **Before the game** | StadionUhr to hockey-online, relay | After the welcome the clock anchor (see below) is sent once, so the app knows the state of the clock before the first face-off |
| **During the game: clock start and stop** | StadionUhr to hockey-online, relay | The **clock anchor**: whether the clock runs, the game seconds at that moment (in milliseconds), and the time of the last stop. A new anchor goes out on every start, stop, clock set, period change and after every reconnect, and for a new game also when the clock already stood at 0:00 (only to a relay that takes the game number) |
| **During the game: period start and end** | StadionUhr to hockey-online, relay | A **journal entry** `period.start` (the first clock start of each period) or `period.end` (every end of a live period, whatever action ended it; an early end by "Drittel beenden" or "Nächstes Drittel" is stamped at the period's nominal end, #206), with the period number, the **game seconds** and, if the Pi's clock is synchronised, the wall clock time as `HH:mm` |
| **During the game: goals, penalties, timeouts, goalie changes** | StadionUhr to hockey-online, relay (tk.v2) | Written to the **journal** with their game seconds the moment the timekeeper acts, and sent as journal entries when the relay speaks tk.v2: `goal.mark` (a goal without a scorer; `ends` names the `penalty.start` the goal released on the Pi), `goal.revoke` (names the goal taken back), `penalty.start` (kinds 2, 2+2, 2+10, 5, 10; 5+SD goes as 5; the number or null; whether it queued), `penalty.correct` (a live edit of the number or the end), `penalty.end` (a penalty ended by hand; a natural expiry is not sent), `timeout` and `goalie.change`. A correction, end or revoke of something that never went out is not sent. The Pi offers tk.v2 then tk.v1 and reads the welcome's `v`; on a tk.v1 relay only the period entries go out and the v2 entries wait in the outbox (state "lokal") until a later v2 welcome, in order, with the same ids and bodies. Local edits in the Verlauf (corrections, deletions, scorer) are not sent yet. The scorekeeper's goals, penalties and goalie changes come the other way: they are part of the live reading from hockey-online and show in the panel's **Verlauf** next to the local rows (marked "HockeyOnline" or "nur lokal") |
| **During the game: results** | hockey-online to StadionUhr, relay | For every journal entry the relay sends an acknowledgement (`stored`) and later the host's result: `waiting`, `applied`, `merged`, `rejected` (with a code) or `superseded`. The panel shows the state per entry. Also: whether the scorekeeper's app is online, and the game's mode |
| **At the end** | both | hockey-online's phase turns `final`; the read channel stops polling once it has read that answer. The journal records `game.end`. Entries of the next game that the signed scoresheet refused go to the next scoresheet (below) |

How often the read channel asks: the live snapshot every 10 seconds while the StadionUhr clock runs, every 30 seconds
otherwise, every 60 seconds while the game is not yet published; the league game (lineups) at link and every 5
minutes; crests once per game and team. A refused read (429, 5xx, timeout) backs off, and the clock never waits for it.
That is about 700 requests per game.

### The event journal and what the relay gets from it

The journal (`journal.py`) is a local, append-only file in JSON Lines, one line per game action, flushed to the card before
the action returns:

```json
{"id": "suj_01JDZ3W6Q8K5M2R7T9V4X1Y3B6", "epoch": 3, "seq": 17, "type": "penalty.start", "period": 2,
 "elapsed": 754.6, "gs": 1954, "wall": "2026-11-23T19:42:10.123Z", "wall_ok": true, "by": "pi",
 "body": {"team": "guest", "minutes": 2, "number": 17}}
```

* `id`: `suj_` plus a ULID. It becomes the event id at hockey-online, so a resend never creates a second event.
* `epoch`: every reset of the board ("Neues Spiel", a mode, a practice) starts the next epoch at `seq` 1. It only ever rises;
  `seq` has no gaps within an epoch.
* `game`: the number of the game the entry belongs to, written only when it is not the epoch (#433). Hockey-online gets it with
  every entry and every clock anchor, once the relay's `welcome` says it takes it (`"game": true`, #419), and tells the
  games of one link apart by it alone. A new game takes its epoch as its number. "Spiel fortsetzen" brings back the number the
  game had, also after an accidental "Neues Spiel"; what was entered in between keeps its own. The epoch stays meanwhile: it
  names the file and orders the entries, so it cannot go back. After a restart with nothing to resume (or after
  "Verwerfen") the fresh board is a new game with a new number. No number is given twice, also after a power cut.
* After every restore of a backup that carries a link or a number, the next new game starts far above every number known: 1000
  plus a random distance of up to 4 million (2^22). So a device with an old backup, or two spares with the same one, do not
  meet: with 500 numbers each in a season the chance is 1 in 4000. A running game keeps its number when its link stays; with
  the link of another device it becomes a new game for hockey-online. A restore that fails leaves the number as it was.
* Numbers up to 2^30 are valid, whatever file they come from; above that they are damage and ignored. Normal use never gets there:
  that is 255 restores with the widest distance, about 510 on average, so 12 to 25 seasons with 20 restores each.
* Damage in the journal never stops the start. A damaged line is completed where the rest of the file says what it was (the file
  name is the epoch), else left out; a pointer or file that cannot be read starts a new epoch above every number known.
* The anchor of the game on the board goes out before the first entry of that game, on every connection: the latest anchor says
  which game the clock plays. Entries of an earlier game may go at any time. Only an anchor that does not get through for
  10 seconds lets an entry go first, so no goal is ever held back for good.
* `gs`: game seconds as hockey-online counts them, counting up over all periods (overtime counts on after the regular
  periods). `elapsed` is the time played in the period.
* `wall_ok`: false while the Pi's clock is not synchronised; then no wall clock time goes out.
* Entries from before the pairing are never sent.

### Reliability: idempotent resends, reconnect and reconcile

* **Durable outbox.** Every entry for the relay is written to `ho-relay/outbox.json` (atomic, mode 0600) with its
  delivery state: queued, stored, then the host's result. It survives a restart and a power cut. At start the Pi queues
  the journal entries after its journal mark again; the id makes this harmless.
* **Idempotent resends.** The id of an entry never changes, so sending it twice stores it once. The relay can ask for a
  resend (`resend` from a sequence number); the Pi also resends an entry that got no answer within 10 seconds.
* **The next scoresheet (#451, #452).** A signed scoresheet (`final`) takes nothing more. When the next one takes the link over
  (the mode leaves `final`, or goes back from `live`), the game on the board goes on with it: its periods and everything entered
  from then on go there, unless it is the game the signed scoresheet had: the earliest one it was sent and held in any form
  (taken, waiting or superseded; a refusal as Final proves nothing). No other game goes by itself: a horn test, a false start or a
  game on paper has no scoresheet, so what it entered stays and is counted until the next takeover. It goes only when that game is
  resumed and plays on.

  What the game on the board entered before the takeover (goals, penalties) goes only when it provably is not the signed
  scoresheet's, and only once it is in play: its clock runs at the takeover, or it starts again (or something but a period end is
  entered). With a standing clock it may be a test or a game that is over; until then it waits and is counted. Wrong goals on a
  scoresheet are worse than missing goals that are shown. The proof is one of two:
  * its game number differs from a game the signed scoresheet took entries of (a period it merged proves no game);
  * the game began after this clock itself saw the scoresheet Final: on a blank board, or after a "Neues Spiel" (a spare clock with
    a restored backup, a code typed late). A game the board held without a number (a restored backup) proves nothing by this.

  What goes, in the journal's order: one entry the relay never stored (refused `final`, or not sent yet) with its own id; one it
  stored and the signed scoresheet then refused (`superseded`, `rejected` with `final`) with a new id, because the relay answers a
  stored id as a duplicate for good (corrections, ends and revokes name the new id from then on; the ids follow from the old id, so
  a restart or a power cut in the middle sends nothing twice); the period entries as copies, as before. A correction whose entry
  stayed with the signed scoresheet stays, too. While the scoresheet is Final, a correction or revoke of an entry it refused waits
  here with that entry, so it never reaches the next scoresheet first.

  "Spiel fortsetzen" follows the same rule: a game that was on the board at the takeover belongs to the scoresheet that took over.
  So does one not resumed yet after a restart, if the scoresheet before was Final when it began or had taken an earlier game; if
  that one was open and empty when the game began, it was the game's own. A game the signed scoresheet had is held apart from the
  next one; what it enters then is not sent, but counted.

  Everything else stays where it is and is counted (`lost`, `refused`): the panel's relay chip shows a mark with the count ("!3")
  first, at every width, and the notice first in its line. Not counted is what only closes the signed game (its period end, a
  period reopened, a penalty cleared), nor a period of a game that is not on the board (a false start). The game info (tk.v3) names the
  scoresheet: another one in the same game took the link over while this clock was away, so what was acknowledged before proves
  nothing; without it such a takeover cannot be seen. The game info comes after the mode, so a takeover after an outage is decided
  with what this clock knew before it.

  `final` followed by `live` may be the signed scoresheet open again (a withdrawn signature) as well as the next one, live already.
  Then only the period copies go, as before; the rest waits, refused as Final, and is counted. So does a result that comes only
  now (a link drop over the signature: an entry of game 2 the signed scoresheet refuses as Final late), and so does every correction,
  end or revoke naming something that waits, whatever state that one is in. The game info naming another scoresheet sends it, each
  entry before what names it; otherwise the next takeover decides it like everything the signed scoresheet refused.

  The outbox file stays small over a two-day tournament: at each takeover what scoresheets applied or merged two takeovers ago leaves it
  (with whatever names it or is named by it, only all of it), one entry per game number stays. Nothing that is refused, waits or
  is not answered yet leaves it. With more than one field only the period entries
  go, decided as before, and a field that is `final` sits the round out (spec 2.9.6). A relay without the number gets what
  e3a05e07 sent where the proof would need the number (two games in one journal epoch), the periods of the game on the board also in
  a break, and the rest is shown.
* **Flow control.** At most 4 entries in flight, paced at 4 frames per second (the relay allows a burst of 5 and 5 per
  second). A frame is at most 4096 bytes.
* **Reconnect.** After a drop the Pi reconnects with a back-off of 1, 2, 5, 10, then 30 seconds. A link that stayed up
  for a minute starts the back-off again. It does not reconnect after a final close (ended, replaced by another socket,
  daily budget, bad token, gone); three welcomes that name another link park the link until it is paired again.
* **Reconcile.** The `welcome` of every connection says which epoch the relay is in and its last sequence number. The Pi
  renumbers its queued entries so they continue exactly where the relay stands, never dropping one, then sends the anchor
  again and asks for the results it missed (`pull`, in pages of 25).
* **The StadionUhr time wins.** The game clock lives on the StadionUhr. The relay has no message that sets the Pi's clock;
  it only acknowledges and reports results. hockey-online follows the anchor and the entries the Pi sends, and where the
  host merges or replaces an entry, the Pi shows that result, but it never changes its own clock because of it.
* **Clock sync.** The Pi pings the relay (five pings one second apart, then every 30 seconds) and estimates the server
  time with the smallest round trip of the last eight samples. An anchor is projected to the server time with that
  estimate and must fall within 2 seconds of the relay's time; if the relay refuses it, the Pi measures again and retries.

### Sequence of one game

```mermaid
sequenceDiagram
    participant Sc as Scorekeeper app (hockey-online)
    participant R as Relay
    participant P as StadionUhr
    participant Pub as hockey-online public routes
    participant Op as Timekeeper (panel)
    Note over Sc,P: Pairing
    Sc->>R: ask for a link code
    R-->>Sc: code XXXX-XXXX (10 minutes, once)
    Sc-->>Op: scorekeeper reads the code out
    Op->>P: type the code in the HockeyOnline sheet
    P->>R: redeem code
    R-->>P: link id and token
    P->>R: WebSocket with token
    R-->>P: welcome (epoch, last seq, mode, scorekeeper online)
    P->>R: ping and pong (clock sync)
    P->>R: anchor (clock stopped, 0:00)
    Note over P,Pub: Read channel (HTTPS GET)
    P->>Pub: teams, colours, crests, lineups, live events
    Pub-->>P: game data
    Note over Op,Sc: Live game
    Op->>P: start clock
    P->>R: anchor (running, game seconds)
    P->>R: entry period.start (id, epoch, seq, period, gs)
    R-->>P: ack stored
    R-->>P: result applied
    Op->>P: goal, penalty, timeout, goalie change
    P->>P: journal line with game seconds
    Op->>P: stop clock
    P->>R: anchor (stopped, last stop)
    Note over P,R: Connection drops
    P-xR: socket closes
    P->>R: reconnect after 1 s
    R-->>P: welcome (epoch, last seq)
    P->>R: renumbered entries and the anchor again
    P->>R: pull results from the last seq
    R-->>P: results
    Note over Op,Sc: Game end
    Op->>P: period end, end game
    P->>R: entry period.end (id, epoch, seq, period, gs)
    R-->>P: ack stored, result applied
    R-->>P: mode final
    P->>R: disconnect (Stadionuhr trennen)
    R-->>P: ended
```

### Test games

The HockeyOnline sheet can also link a hockey-online **test game**, and the panel has a practice mode ("Übung"). Test games
use the relay the same way, but their journal and game copy are deleted when the test ends, so a test never leaves a
trace in a real game. A practice has nothing to do with a scoresheet: while one is on the board, no entry, no clock anchor and
no `clock-info` goes out on any link, with one field or several (#441); the link goes on with the game after it.

A practice is never autosaved: while one is on the board, `game.json` stays byte for byte as it is, so a real game that
waits for "Spiel fortsetzen" survives the practice, its end, a restart or a power cut in it. "Spiel fortsetzen" ends a
practice that is still on and brings back the real game. A restart or a power cut ends the practice, with its journal: the
panel is out of practice mode, and a game begun then is a real one. "Tafel nicht ansteuern" stays on over the restart, the
power cut and "Spiel abbrechen" of the practice (#518): the new epoch is muted on the card in the one save that starts it, and
the journal pointer says the mute is a practice's (`practice_mute`, written only then; a pointer without it is one of 2.0.1 and older).

"Tafel nicht ansteuern" ends with exactly these actions: the switch itself; "Neues Spiel"; a game mode; Eisdisco, Freier Lauf
or Training; a new practice; "Testspiel beenden" or any other end of a running test or practice
game ("Spiel fortsetzen" over it, linking a hockey-online game while it runs). A practice's mute also ends when a real game is
resumed or begins: "Spiel fortsetzen", "Spiel beginnen" or the first start of its game clock (owner decision D21), whether the
card took the pointer of the practice's end or not. Nothing else ends it: not "Spiel abbrechen", not "Verwerfen" of the game
on the board, not a restart or a power cut, and a game's own mute stays when that game is resumed or the next one begins.
A mute the operator sets by hand while no practice is on the board is always the game's own, also while the journal of a
practice whose end the card refused once is still the one on the card (the pointer says so then with `own_mute`), and
"Spiel fortsetzen" that ends that journal on the way keeps it (#541).

Only the restart of an update
brings a practice back as a practice ([UPDATING.md](UPDATING.md#what-an-update-does)). Version 1.9.7 and older did not write down
whether the game was a practice: after the first update from there the practice mode is off and the game on the board is a real
one, saved as usual. A game of that marker that is not the stored one is not restored, the stored one stays and is offered.

No other game replaces a game unasked (#442). Every route that puts something else on the board, or makes the game on the board the
one to store, runs its change inside the guard (`stadionuhr/gameguard.py`): check and change in one hold, in the lock order save
lock, team library, board, offers. Under the guard lies a net without a question: the first save of the next game moves a played
game from `game.json` to `game.replaced.json` (`Engine._make_room_locked`). Which game is offered is one function, `Engine.offered`
([SPEC.md](SPEC.md) 4.6); the guard, the card, the anchor hold and the age limit go by it. `GameGuard.question()` reads it without a 409,
for a dialog that asks more than this. The teams of a save are in `stadionuhr/gameteams.py`, their crest pictures in `game-teams/`. A seeded
random test (`tests/test_stored_game_model_442.py`) plays evenings with restarts and power cuts against a model of its own. `tests/test_guarded_routes_442.py` lists every route that
can reach the board; a new one fails there until it is guarded or says why it needs no question.
