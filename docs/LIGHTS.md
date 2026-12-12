English | [Deutsch](LIGHTS.de.md)

# Licht: Daslight control from the Pi

The Pi switches the rink's show lights through the Daslight 5 laptop, together with the music: on a goal the goal song
(the sound event playlists, docs/SOUND.md) and the goal light start from the same scoreboard snapshot.

Design decisions (2026-11-22):

* The laptop with Daslight 5 stays. The Pi does **not** replace it: it is one more remote, like the Daslight Remote app
  on the phones. The laptop's own Touch page and the phones keep working as before and are the fallback.
* Goal lights follow the side rule below; all times are configurable; a master switch "Licht automatisch" and a switch
  per game preset decide whether the rules run at all.
* The Licht page offers the entrance cues, "Licht aus" and every Touch button of the live show. The Hallenlicht button
  (a Shelly relay, not Daslight: section "Hall light (Shelly)") is in the top bar of every page (issue #52).

Background: the protocol analysis of the Daslight Remote, the rink lighting rules and the Daslight report of 2026-11-22
(the captures are summarised in the tables below).

## Setup

1. The Pi joins the rink network (Wi-Fi or LAN, docs/INSTALL.md). It must be in the **same subnet** as the Daslight
   laptop: Daslight opens its remote port only on its own address in the client's subnet. Ask for a DHCP reservation
   for the laptop (for example 192.168.1.20, "the rink laptop").
2. Daslight 5 runs the game show (`20261010_erste_neu`) with its Touch page. No Daslight setting has to change: the
   Pi talks the same protocol as the phone app. Windows may ask once to allow Daslight on the network (private).
3. Admin area > "Licht" (admin PIN; the Licht page has a link to it). Setup is not on the operator's Licht page:
   * **Daslight-PC**: "Suchen" lists every Daslight that answers; tap it. Or type the IP address and "Speichern".
   * **Zuordnung**: Torjubel, Tor Links, Tor Rechts, Mitte and Strafbank Heim show the Touch button they use. Without a choice the role is
     matched by the button's name. A picked button is stored with its uuid and its label; if the show is saved
     again with new uuids, the label finds it again. **Test** per role: switches the button on, confirms it through
     Daslight, and switches it off after 3 s.
   * **Einlauf-Tasten** (config key `scenes`, admin write only, at most 12): the buttons of the operator's Licht page,
     in this order, each with its own display name, picked from the show's Touch buttons; add, remove, move up and
     down. Default: an intro button and two entrance buttons (matched by their show names; a duplicate button with a
     typo in its name is not a default). A scene finds its button by uuid, else by its show name (only if exactly
     one button has it). "Licht aus" is always there.
   * **Regeln und Zeiten**, **Spielmodi**: see below.
4. Operator (no PIN): the master switch "Licht-Automatik" (only on the Licht page and in the game; not on the start page, because picking a mode starts a new game and switches it off), the side flip
   "Heim spielt im 1. Drittel links/rechts" per game, the rink picture, the Einlauf buttons, "Licht aus" and the
   full list of the show's buttons. The switch is **opt-in per game**: off on a fresh
   install, and switched off again by every new game (below), so it is switched on for each game.

Config writes: every key is type checked; `null` or a wrong type is refused (400 / 422) and changes nothing.

## Rules

The two goal lights are the Touch buttons "Tor Links" (end Wertach) and "Tor Rechts" (end Waldstr.), same bank in
Daslight, so at most one runs. Left and right are seen from the scorekeeper's seat.

**Strafbank Heim** (role `bench_home`, default button name "Strafbank Heim") is the light of the home penalty bench. It is
**manual only**: no rule, goal or penalty switches it. On the operator's Licht page it is a small lamp at the near rink
edge, halfway between the left blue line and the centre line; a tap switches the mapped Touch button on or off
(confirmed through Daslight like the other buttons) and the lamp shows its state. Without a mapped button the lamp is still drawn, dimmed, and a tap
shows the hint to create the button; while Daslight is offline it is drawn grey and a tap says so (#245). The bench light stays on until someone switches it off: the rules, the Pi's
reconnect cleanup and the limit of three Pi scenes never touch it (a tap on a lit bench light does not count as a Pi scene).
"Licht aus" does switch it off when the Pi lit it (a bench light the operator lit in Daslight stays on).

| Period | Home defends | Home goal lights | Guest goal lights |
| --- | --- | --- | --- |
| 1 | left | Tor Rechts | Tor Links |
| 2 | right | Tor Links | Tor Rechts |
| 3 | left | Tor Rechts | Tor Links |
| Overtime | like period 3 (setting: switched) | Tor Rechts | Tor Links |

* "Heim spielt im 1. Drittel rechts" flips every row. Generally: the start side in odd periods, the other side in even
  ones; overtime like the last regular period, or switched (setting "Verlängerung"). Overtime is
  `overtime.active` or a period above the preset's period count.
* **Home goal**: "Torjubel" for the hold time (default 8 s), then the goal light of the scored goal until the next
  faceoff (the next clock start), at most 60 s, then off. **Guest goal**: the goal light only (default on).
* A new goal replaces a running sequence (its light goes off first). A faceoff during the Torjubel ends everything.
  A goal taken back (score minus one) switches its light off at once.
* No automatic rules: master switch off; **Eisdisco** (the board's Eisdisco mode; public skating "Freier Lauf" runs in
  it, there is no separate mode); the **shootout** (StadionUhr scores only the winner's single goal, open question
  below); a **preset switched off** (the Celtics senior modes DEB Standard, Bayernliga and the friendlies use the light by default since issue #243; every other mode, incl. custom ones, is off unless the admin switched it on under Admin > Licht > Spielmodi; an explicit switch, on or off, always wins and the admin switch shows the effective state).
* The blocks are checked again before **every** automatic press, so Eisdisco, the shootout, a preset switched off or
  the master switch turned off during the Torjubel hold also stop the goal light that would follow it.
* Settings: Torjubel 1 to 60 s (8), goal light cap 5 to 300 s (60), "Heimtor: Torjubel", "Heimtor: danach Torlicht",
  "Gasttor: Torlicht", "Verlängerung" (like the last period, or switched).
* **Home win** (issue #349, owner 2026-12-12): when the game is over with a home win (once per game, docs/SOUND.md "Game end"),
  "Torjubel" for 5 s, then off; no goal light after it. Only with "Heimtor: Torjubel" on and the same blocks as a goal (so not
  once the board shows the time of day after the game: with a postgame delay of 0 there is no win light). A Torjubel already
  running from a sudden-death or shootout goal of the same moment stays on and ends 5 s after the game end. A loss or a tie
  lights nothing.
* Penalties, timeouts and intermissions switch nothing: the show has no Touch button for them (open
  questions).

### Remembered scene per mode (offered, never pressed)

Every mode (Eisdisco, Freier Lauf, Eiskunstlauf, each game mode) remembers the Licht page scene button the operator switched on last
(config `mode_memory`, `scene`, issue #20). Starting the mode never presses it: the panel offers one tap "Licht wie letztes Mal:
<Szene>" on the mode's page, hidden while Daslight is offline, the scene is gone from the show or already on. This keeps the opt-in
rule below and the per-mode memory rule.

### Opt-in per game

design decision: light automation is switched on per game by the operator.

* "Licht automatisch" is off on a fresh install (`lights-settings.json` absent: `auto` false).
* A **new game** switches it off and ends a running goal sequence (its light goes off; only the Pi's own buttons are
  switched, an Einlauf scene started from the Licht page keeps running). A new game is an explicit signal, never
  read off the board: the endpoints that start one call `LightService.new_game()`, which is "Neues Spiel"
  (`POST /api/reset`) and a preset pick (`POST /api/preset`, which resets the board). The switch goes off at once in
  the request (settings lock and one small file write, never a Daslight round trip); the light worker ends the
  sequence on its next step.
* Not a new game, the switch stays as it was: a period change, a clock corrected back to 0:00 (a false start), a goal
  corrected to 0 before the faceoff, Eisdisco and Freier Lauf (entering or leaving them), a restart of the Pi or of
  the service (the persisted switch is kept, even though the first board after the start is a fresh one), and
  "Spiel wiederherstellen" (`POST /api/game/restore`). Switching it on before the first faceoff of the new game keeps
  it on for that game.
* Why no board inference: the board has no game id, and a reset board, a corrected board and the board before a
  restore look the same (the first two designs inferred it from the board shape and were rejected twice: once the
  real snapshot's penalty rows made the detection never fire, and a working one would switch off on a false start).
* Daslight not connected: nothing happens, silently. No press, nothing queued and nothing replayed after the
  reconnect, no error beyond the status (connection chip, and the counter of skipped light events).

### Music and light together

The sound process and the light worker both run the same `EventDetector` (stadionuhr/sound/events.py) on the same
snapshots the engine publishes, so the goal song and the goal light start from one snapshot, independently: a
missing laptop never delays the song, and MUSIK STOPP (the sound lock) does not touch the lights. The lights keep their
own switch ("Licht automatisch"); the sound lock semantics are unchanged.

### Light check (issue #243)

Before the Eisdisco starts, and before "Spiel beginnen" while a Daslight PC is configured and the game's mode uses the light (the admin's per-mode switch, else the Celtics senior modes: DEB Standard, Bayernliga, the friendlies; youth, Hobby and Training do not), whether the Licht-Automatik is on or not, a checklist opens (`lightcheck.js`). It never blocks: "Starten" is always enabled, "Starten" switches the Licht-Automatik on for this game (the Eisdisco simply starts), "Ohne Licht starten" leaves it off. Without a configured Daslight PC nothing opens. The Eismeister page's "Eisdisco" button runs the same check (#285); a trainer phone cannot start the Eisdisco (only Training, Freier Lauf and Eiskunstlauf), so it needs none. The check is client-side only: the server never enforces it, as it never blocks. The Licht page has a "Licht-Check" button that runs the same list without starting anything.

1. Daslight PC on and Daslight open: connected, else the hint of the diagnosis ("Zuerst Daslight neu starten").
2. Right show loaded: the loaded show name against the expected one (`expected_show`, admin setting per mode, defaults `20261010_erste_neu` for games and `Eisdisco`). Letter case, a ".dvc" suffix and a trailing "*" do not count (`rules.show_matches`). A wrong show says which is loaded and which is expected; no show name from Daslight is "nicht prüfbar", never a failure. `/api/light/status` carries it as `show_check` (`expected`, `loaded`, `match` per mode: true, false or null).
3. Buttons found: a game checks Torjubel, Tor Links, Tor Rechts, Mitte and Strafbank Heim; the Eisdisco checks the roles with a picked button. Missing ones get the hint of the role mapping.
4. Short test: "Licht testen" switches one found button on, and back after about 2 s, through the normal press path (`POST /api/light/press`); it is locked in the Testmodus like the other keys that send. "Licht geht" ticks the step.

## Safety

* **The Pi is never the only control.** The laptop and the phones work in parallel; last press wins.
* **Ownership.** The Pi switches off only buttons it switched on itself (the set is kept in `lights-owned.json`, so
  also after a Pi restart). When Daslight shows such a button off (the operator switched it off), the Pi gives it up
  and will not touch it again. "Licht aus" switches off exactly the Pi's buttons, never the operator's.
* **The operator's scene is never adopted.** Right before every automatic on-press the light worker re-reads
  `show.json` (one round trip, the driver's socket timeouts); a failed re-read counts as offline and nothing is
  pressed. A button that fresh state reports on (from the laptop or a phone) is not pressed by the rules and not
  taken over, also when the operator lit it a moment before the end of the Torjubel hold, inside the 3 s poll
  window: a home goal while the operator runs "Tor Rechts" or "Torjubel" leaves it alone, and the faceoff or the end
  of the hold does not switch it off. A manual
  `POST /api/light/press {on: true}` on a button that is already on is sent but does not make it the Pi's either.
* **Goal light bank.** "Tor Links" and "Tor Rechts" share a bank: lighting one makes Daslight switch the other off.
  While the operator's goal light is on (judged on the same re-read), no automatic press lights the other goal (the
  operator's light wins; the skip is logged). The Pi's own goal light is replaced as the rules say.
* **Known trade-off: ownership across a blind spot.** The Pi sees Daslight only through the 3 s poll (pushes were
  never observed). If the operator switches a Pi-owned button off and on again inside one poll window, or while the
  Pi is offline or restarting, the Pi cannot tell and still treats it as its own: it switches it off at the end of
  the sequence or in the reconnect cleanup. Kept deliberately: dropping ownership after every offline gap would leave
  a Pi scene (the strobe "Torjubel Neu" included) on for good after a network blip, which the reconnect cleanup
  exists to prevent (a toggle left on loops forever). Still open.
* **Never late.** A goal that cannot be lit within 2 s of its snapshot, or that arrived while Daslight was not
  connected, is dropped and counted ("N Licht-Ereignisse ausgelassen"); it is never replayed later, also not after a
  reconnect ("Neu verbinden" included). "Neu verbinden" and a new Daslight address end a running goal sequence like
  going offline does: no goal light after the hold from the next session; the Pi's Torjubel, and any other Pi-owned scene such as an Einlauf scene started from the Licht page, goes off in the cleanup
  after the connect. The age is taken from the clock right before each press, not once per worker step, so a slow
  reconnect or a blocked send in front of it counts. The goal light after the Torjubel is held to the
  same rule against the end of the hold: a worker more than 2 s late drops it and ends the sequence. Switching off is
  never "late".
* **Offline.** No answer within the socket timeouts: status "Daslight nicht erreichbar", a warning on the Licht page,
  the Spiel page icon turns yellow. Reconnect every 3 s for the first minute, then every 15 s. After the reconnect the
  Pi switches off only what it had switched on and Daslight still shows on (a toggle left on loops forever).
* **Isolation.** The engine listener only appends the snapshot to a bounded queue (64) and wakes the worker: no lock,
  no I/O. One worker thread does everything else, with socket timeouts of 1 to 3 s. A worker that falls behind makes
  the detector resync (no guessing). Nothing here can block the board, the clock or the sound.
* **Limits.** At most 3 Pi-owned scenes for automatic presses (the DVC FUN may run Daslight in Express mode, which
  warns at 4), at most 10 presses per second. Switching off one of the Pi's own scenes is exempt from that limit
  (a refused off-press is not retried, so the scene would stay on).
* **Photosensitivity.** "Torjubel Neu" is a strobe (Curve FX Strobe, moving heads at strobe 255). Keep the hold short;
  the club confirms it is acceptable for spectators (open question).
* **Tests never leave the machine.** The simulator binds 127.0.0.1 only; every test runs against it on ephemeral
  ports. Discovery on real networks runs only from the admin's "Suchen" and the rink test CLI.

## Protocol (Daslight Remote, "Touch")

Ported from hockey-online's Daslight analyser (codecs, session, press
then confirm). Golden tests use the bytes captured at the rink on 2026-10-18 (`tests/fixtures/daslight/`).

| Fact | Implemented in | Evidence |
| --- | --- | --- |
| Probe to UDP 2430: `Daslight`, u16 0, u32 LE 18 (14 bytes), as the phone app sends it | `touch.build_probe` | capture-confirmed (phone app probe, byte for byte) |
| Bytes 8-9 of the probe are ignored (the analyser's `C8 00` was answered too) | | capture-confirmed |
| Reply: 58 bytes, `Daslight`, u16 0x00C9, name at 10..20 (10 bytes), TCP port at 56 | `touch.parse_discovery` | capture-confirmed (name field and port 2431; the PC name in the captured frame was replaced with `DAYSLIGHT1`) |
| Reply goes to the sender's address and source port | `driver.probe`, `discover` | inferred (disassembly) |
| Daslight opens TCP 2431 for a client only after its probe; the Pi connects even if the reply is lost | `TouchDriver.connect` | inferred (disassembly); the simulator enforces it |
| TCP frame: 48-byte header, `Daslight`, opcode 0x1F request / 0x20 response, 32-byte name, byte 42 "more", u16 length at 44 | `touch.build_request`, `FrameAssembler` | capture-confirmed (request and the 7623/7624-byte responses in 1 and 3 segments) |
| `show.json`: pages, controls with `uuid`, `label`, `type: button`, `mode: toggle`, `state: "on"/"off"`, grid position | `touch.buttons` | capture-confirmed (rink show, 7 buttons) |
| Qt JSON style (4 spaces, sorted keys, final newline) | simulator | capture-confirmed (the simulator reproduces the captured file byte for byte) |
| Press: `update.json` with compact `{"controls":[{"uuid":...,"state":"on"}]}`, value style mirrored from the show | `touch.build_button_update` | **inferred**: never exercised at the rink |
| Daslight pushes `update.json` on changes | applied when it arrives | **inferred, not observed** (none in about 95 minutes); so the state is polled |
| Poll `show.json` (every 3 s), confirm a press by re-reading it 0.8 s later | `LightService._poll` | pattern from analyser 1.2.3 (5 s poll, 0.8 s confirm) |
| Keep-alive: the probe again every 20 s | `TouchDriver.keepalive` | like the official app and the analyser; whether Daslight needs it is unknown |
| No authentication, no encryption | | capture-confirmed |

### show.json variants (issue #236)

Daslight's `QDasJsonControl::writeShow` has two output styles. Remote JSON version 1 and 2 (the rink capture, and the
only one the analysed build 25.0905.165.111 uses: `initServer` constructs it with 2 and nothing calls
`setRemoteVersion`) write `uuid` and `state`; version 3 writes `uid` instead of `uuid` and `stateBoolean` instead of
`state` (the branch at 0x10035ebb9). `update.json` is read by `uuid` in every version. The Pi reads both styles and
presses with `uuid` and the show's state key. The control type is compared without letter case. Pages and controls
are a flat list in the binary (`generateShowFile` loops pages, then their controls), so nested controls are not read
as buttons; the diagnosis counts them (`outside`, problem `format`) so a new format shows up instead of an empty list.
Large answers (over 64 KiB, several chunks, any TCP segmentation) are reassembled (tests).

Daslight reports no version of its own: the discovery reply carries the PC name and TCP port only, show.json the
project name, fixtures and pages. The admin diagnosis therefore shows the JSON style, not a Daslight version.

### Diagnosis and capture (Admin > Licht, issue #236)

The Daslight card shows the connection and, when it is not online, the reason (the driver's error, for example
"keine Antwort auf show.json"). Online it lists what Daslight reports: PC name and address, the show name, the Touch
pages, the controls by type, the Touch buttons and the JSON style (`diag` in `GET /api/light/status`). When the
connection works but no button comes back, a German hint says what to do: restart Daslight first, then check the
TOUCH page (buttons linked to scenes, show saved). Buttons sharing a name (the Eisdisco show's two "Schaltfläche")
get their own hint, and every role whose button the live show lacks names the button to add on the TOUCH page. The
mapping lists are captioned "Schaltflächen der TOUCH-Seite in Daslight (live)": they are read from Daslight, nothing
is stored on the Pi but the pick. A button's page name is shown only when the show has more than one Touch page;
the rink's page really is called "Seite 2 (2)" in Daslight.

"Mitschnitt herunterladen" (`GET /api/light/capture`, admin) downloads a JSON file with the last discovery replies,
the probe reply of the session and the last show.json exactly as Daslight sent it (as text, or as base64 only when it is not
UTF-8; byte count, chunks, SHA-256), plus the diagnosis read from it. It is kept also when the session failed (an
unreadable show.json). The Pi holds at most 4 MiB of answers being assembled, all partial files and unread bytes together
(the rink show is 7.6 KB), assembles at most 4 files at once and keeps only `show.json` and `update.json` (frames of other
names are dropped): a peer that keeps sending "more" frames, under one name or many, is cut off with "Daslight schickt eine zu große Antwort", and nothing above that size is kept. Nothing
secret is in it: Daslight has no login, and no setting, PIN, token or Shelly data is included.

Role mapping across shows: a role is stored with the picked uuid and its label. Another show (the Eisdisco show)
does not change it: the role is "fehlt" there unless that show has one button of the same name, and back in the game
show the stored uuid finds it again (tested).

### Drivers

`stadionuhr/lights/driver.py` defines the interface every driver implements (`connect`, `close`, `buttons`, `refresh`,
`press`, `keepalive`, `connected`, `project`, `remote_name`). `TouchDriver` is the only one today. An OSC driver
(Daslight's OSC input on UDP 7000, learned addresses, optional feedback on 7001) fits the same interface: ids become
OSC addresses, `press` sends 1.0 or 0.0, `buttons` comes from the configured addresses, confirmation needs OSC feedback.
The service takes the driver from a factory, so adding it is a settings change, not a rewrite.

## API

Same roles as the rest (`stadionuhr/api_light.py`). Errors: `{"detail": {"code", "message"}}`.

| Route | Role | What |
| --- | --- | --- |
| `GET /api/light/status` | operator | connection, show, buttons with state and ownership, roles, side view, running sequence, counters |
| `GET /api/light/buttons` | operator | the live show's Touch buttons |
| `POST /api/light/press` `{uuid}` or `{role}`, optional `on` (default: toggle) | operator | press, wait for Daslight's confirmation (`confirmed` / `unconfirmed`) |
| `POST /api/light/off` | operator | switch off everything the Pi switched on |
| `POST /api/light/reconnect` | operator | reconnect now |
| `GET /api/light/config` | operator | the settings |
| `PUT /api/light/config` | operator: `auto`, `home_starts_left`; admin: `pc`, `mapping`, `times`, `ot_side`, `home_celebration`, `home_goal_light`, `guest_goal_light`, `presets`, `scenes`, `entrance` (the pregame Einlauf: `song`, `scene`, `hall_off`), `shelly` (`host`, `gen`, `channel`, write-only `password`) | change settings (`times` take JSON numbers only: "9" and true are refused); while a Shelly password is set, `shelly.host` and `shelly.gen` change only from the PIN-unlocked admin area (403 `shelly_needs_session` for an API token) |
| `POST /api/light/discover` | admin | probe the local networks, list the Daslight PCs that answer |
| `GET /api/light/capture` | admin | download the capture: raw discovery and probe replies, show.json byte for byte, diagnosis |
| `POST /api/light/test` `{role}` | admin | the role's button on, confirm, off after 3 s |
| `POST /api/light/hall` `{on: true|false}` | operator | switch the hall light (Shelly); 409 `shelly_unconfigured`, 503 `shelly_unreachable` / `shelly_busy`, 502 `shelly_auth` / `shelly_bad_response` / `shelly_not_local` |
| `POST /api/light/hall/test` | admin | read the Shelly now (reachable, login, generation, channel); switches nothing; `ok`, `state` |
| `GET /api/light/hall` | operator | the hall light alone (`configured`, `state`, `live`); cached like the status |
| `POST /api/light/hall/webhook` | admin | a new webhook secret; answers the full URL for the Shelly once (`url`, `path`); the old URL stops working; 409 `shelly_unconfigured` |
| `DELETE /api/light/hall/webhook` | admin | remove the webhook secret |
| `GET` or `POST /api/light/hall/hook/<secret>` | none (the Shelly) | the Shelly's webhook: 202 accepted, 403 `hook_refused`, 429 `hook_limited`; see "Webhook from the Shelly" |

The engine state carries a small `lights` object (`configured`, `connection`, `auto`, `block`, `owned`, `warning`)
for the Spiel page icon, and `hall_light` (`configured`, `state`: `on`, `off`, `unreachable`, `unknown` or
`unconfigured`, `live`) for the hall light buttons: the last known state, no request to the relay. The config answer
carries `hall_hook` (`set`, `live`, `age_s`), never the secret. Files in the data folder: `lights-settings.json`, `lights-owned.json` (no secrets).

## Development: simulator and `serve --mock`

`stadionuhr/lights/sim.py` is a Python port of hockey-online's Touch simulator: discovery plus TCP on **127.0.0.1
only**, the rink's Touch page, `update.json` applied, optional pushes, and fault switches (`refuse`, `stall`,
`ignore_presses`, `mute_udp`, `drop_clients()`, `set_state()` for an operator press, `set_project()`,
`remove_button()`).

* `python -m stadionuhr serve --mock` starts it on ephemeral loopback ports and points the light service at it; the
  Licht page says "Simulator". Nothing leaves the machine.
* Shows: `--show rink` (default), `--show eisdisco` (one page, two buttons named "Schaltfläche" that start no scene,
  like Eisdisco.dvc), `--show empty` (a Touch page without controls), or a show.json file; `--json-version 3` serves
  Daslight's version 3 style. In tests `set_show()` switches the loaded show.
* By hand: `python -m stadionuhr.lights.sim --discovery-port 12430 --tcp-port 12431`, then
  `python3 tools/daslight_rink_test.py --host 127.0.0.1 --discovery-port 12430 --tcp-port 12431 --button Torjubel --press`.

Tests: `tests/test_lights_codec.py` (golden bytes), `test_lights_driver.py` (session, confirm, faults),
`test_lights_rules.py` (all periods, overtime, home and guest, flip, cap, presets), `test_lights_service.py` (fake clock
against the simulator: timelines, faceoff cut, offline drop, late drop, reconnect cleanup, ownership, the operator's
scenes and the goal light bank, blocks during the hold, rate limit, opt-in per game, isolation),
`test_lights_api.py` (roles, validation, the full path through the worker), `test_lights_shelly.py` (the Shelly against a strict fake on 127.0.0.1: both generations, logins and the digest downgrade, the 2.5 s deadline, retry, DNS, address checks, lock timeout, cache, secret handling, the host move rules, the joint write of password and settings), `test_lights_hallhook.py` (the webhook: sender address, secret, forwarding headers, rate limit, the fresh read, the state push, polling stops, the secret never stored or logged, Testen only reads), `test_hall_ui.py` and `hall_button_check.mjs` (the hall light button in the top bar and its poll rule), `test_lights_rink_cli.py`.

## Hall light (Shelly)

design decision: the hall light is a separate wall switch in the speaker booth, so it is **not** a Daslight
role any more (the old `hall_light` role and its mapping are gone; an old mapping in a settings file is dropped on load).
A Shelly relay behind that switch is controlled over the rink network, local HTTP only, no cloud, no account, no
subscription: **cost 0 EUR**, and nothing to pay or renew.

* Settings (Admin, Licht, "Hallenlicht (Shelly)"; admin keys of `PUT /api/light/config`, key `shelly`): `host` (design
  decision 2026-11-23 evening: the **fixed IP address of the Shelly**, entered by the club; there is no search or
  discovery. The API also takes a plain host name, but the webhook needs the IP. Never a URL: no `http://`, port or path; only RFC 1918, link-local
  169.254/16 and loopback count as the LAN, everything else, `0.0.0.0/8`, `240/4`, `198.18/15`, `100.64/10` and the
  documentation ranges included, is refused), `gen`
  (1 = Gen1 such as Shelly 1 or 1PM, 2 = Plus, Pro and newer), `channel` (0 to 3), and an optional `password`.
* Addresses: digits and dots are read strictly (`192.168.010.5` is refused). Any other numeric form the C library takes
  as an address (`0x0a000001`, `0x8.0x8.2056`) is normalised to its dotted form (stored as `10.0.0.1`) and checked
  like one, so a public address cannot hide as a "host name". A host name is looked up once per request and every
  address it resolves to must be on the rink LAN, else nothing is contacted (`shelly_not_local`); the request goes to
  the checked address, never to the name again.
* Requests: Gen1 `GET /relay/<ch>?turn=on|off`, status `GET /relay/<ch>` (HTTP Basic, user `admin`); Gen2+ RPC
  `GET /rpc/Switch.Set?id=<ch>&on=true|false`, status `GET /rpc/Switch.GetStatus?id=<ch>` (digest login, user `admin`,
  SHA-256 with qop `auth` only: an MD5, qop-less or Basic challenge is not answered, and a Gen2+ relay never gets
  Basic). The password goes on the wire as UTF-8. **2.5 s per operation in total**: the wait for a request in flight,
  the name lookup, the retry and the digest round trip all count, a relay that trickles its answer is cut at the
  deadline (each socket operation at most 2 s). One retry after a connection error or a 5xx while time is left, never
  after a timeout, a DNS error or a refused login.
* The password is a secret: stored in `config.json` as `shelly_pass` (next to the PIN hash, listed in `backup.SECRET_TOP`:
  in a backup only with `secrets=1` and the confirmation, a token restore keeps the current one), never in
  `lights-settings.json`, never returned (the config answer says `shelly.password_set`), never logged. An API token has
  admin rights like for the other light settings, but cannot read it back.
* The password belongs to the relay it was entered for: while one is set, `host` and `gen` change only from the
  PIN-unlocked admin area (an API token gets 403 `shelly_needs_session`; it could otherwise point the relay at its own
  device, or at the Basic login, and receive the password). A new host drops the password unless the same save brings a
  new one. A restore follows the same rule: a token restore keeps the current host and generation while a password is
  set (reported in `skipped`), a restore that moves the host drops the password (one with `secrets=1` brings the
  bundle's own). Password and settings are saved together: a failed write of either leaves both as they were (temp
  file and `os.replace` for each file, the password put back if the settings write fails). A restore that moved the
  host and then fails brings back the host and the password together in its rollback.
* Known limit: the password (`config.json`) and the settings (`lights-settings.json`) are two files, written one after
  the other (the password first). A power cut exactly between the two writes can leave the new password with the old
  settings: after a host change that cleared the password, the old relay without a password (its login is refused,
  "Testen" says so); after a save with a new password, the old relay with the new password. Neither reaches another
  device. Fix: enter the password again.
* A refused `PUT /api/light/config` (422) never echoes what was sent: the body is validated in the route, the answer
  lists only `type`, `loc` and `msg` of each error (FastAPI's own answer would carry the value, and this body can
  carry the password).
* Isolation: the Shelly runs in the thread of the API request (thread pool), never on the light worker, the engine or the
  event loop, one request to the relay at a time (the lock is taken with a timeout: a request that cannot get it within
  its 2.5 s answers `shelly_busy`, never waits forever). A slow or dead Shelly delays only its own request by at most
  2.5 s.
* Cost in requests: no timer, no background poll. The status in `GET /api/light/status` and `GET /api/light/hall`
  (`state`: `on`, `off`, `unreachable`, `unconfigured`) is read only while a page polls it and cached 3 s (10 s after a
  failure): an open panel page (the top bar's button, the Licht or Vor-dem-Spiel page) makes at most one request to the relay per 3 s, an unreachable relay one
  attempt per 10 s. While webhooks arrive (below) the relay is not polled at all, apart from one safety read per 2 min
  while a page asks. A tap is one request. Pinned by `tests/test_lights_shelly.py` and `tests/test_lights_hallhook.py`
  (request counts).
* Use: the Hallenlicht toggle of the Vor-dem-Spiel page, the Hallenlicht button in the top bar of every page (also on the
  start page before the mode pick: the hall light is not part of a game; one component, `web/panel/hall.js`, the same look
  as the pregame toggle, the trainer phone has its own), and the Einlauf step "Hallenlicht aus" (`entrance.hall_off`). The Einlauf starts the song first, then switches the hall light, then the
  scene: a slow relay never delays the music. Not set up: the buttons are disabled with "Shelly nicht eingerichtet" and the
  Einlauf skips the step silently (`entrance_result.hall = {ok: false, code: "unconfigured"}`). A configured but
  unreachable relay never stops the song or the scene; its reason (`message`) comes back in `entrance_result.hall` and the
  panel mentions it once. The Einlauf stop leaves the hall light as it is. Works with Daslight offline.
* "Testen" (Admin) only checks reachability: it reads the relay and shows an, aus,
  nicht erreichbar (or the login or response problem); it never switches the light (the hint under the button says so).
  To see it switch, use the Hallenlicht button in the top bar.

Setup steps for the club:

1. Wire the Shelly behind the wall switch in the speaker booth (a qualified electrician for mains wiring); the wall
   switch stays and keeps working as the manual override.
2. Shelly app (or the Shelly's own Wi-Fi page `192.168.33.1` after power on): join the rink Wi-Fi. The cloud and
   Bluetooth can stay off.
3. Give it a fixed address: a DHCP reservation on the router or a static IP in the Shelly's own settings. The
   StadionUhr does not search for it.
4. If the Shelly has a login (user `admin`), its password goes into the password field below; without one, leave it
   empty.
5. Admin, Licht, "Hallenlicht (Shelly)": enter the fixed IP address, pick the generation (Shelly 1 or 1PM = Gen1,
   "Plus", "Pro" or "Gen3" in the name = Gen2 and newer) and the channel (0 for a one-channel relay), the password if
   there is one, press Speichern, then Testen: it must say an or aus (it only reads, nothing switches).
6. Set up the webhook ("Webhook from the Shelly", below), so a press on the wall switch shows on the panels at once.

### Webhook from the Shelly

design decision: the Shelly calls the StadionUhr on every change of the relay, so a press on the wall
switch shows on every panel at once (`stadionuhr/lights/hallhook.py`).

* Endpoint: `GET` or `POST /api/light/hall/hook/<secret>` (Gen1 Actions call with GET; Gen2 and Gen3 Webhooks with GET,
  or POST with a body). Answers 202 at once; the read follows in the background, after the Shelly has its answer.
* No login is possible, so a call counts only when **all** of this holds, else 403 `hook_refused` (one answer for every
  reason, so it tells a caller nothing):
  * it comes from the Shelly's stored address: the socket's peer address (an IPv4-mapped IPv6 address counts as its
    IPv4 address) equals the stored IP. A Shelly stored by name is never accepted (a name cannot be compared);
  * it carries no forwarding header (`X-Forwarded-For`, `Forwarded`, `X-Real-IP`): uvicorn takes the peer from
    `X-Forwarded-For` for a loopback connection, and a Shelly never sends one;
  * the path carries the secret: 32 random bytes (43 URL-safe characters), made in Admin > Licht, shown once as the full
    URL, compared in constant time. Only its SHA-256 is stored (`shelly_hook` in `config.json`, a backup secret like
    the password: in a backup only with `secrets=1`). "Neue Adresse erzeugen" makes a new secret (the old URL stops
    working at once), "Webhook entfernen" deletes it.
* Rate limit: accepted calls 5 at once, then 1 per second; refused calls have their own bucket (10, then 1 per second),
  so a guessing loop cannot starve the real Shelly. Over the limit: 429 `hook_limited`, nothing else happens.
* The payload is a hint only and is never read: an accepted call reads the relay again with the hardened client (the
  2.5 s deadline and the lock above). One read runs at a time; calls during a read make at most one more read after it,
  so a flood costs the relay at most one read per accepted call and usually far fewer. A webhook never switches.
* Push: the fresh state lands in the cache; every engine state push (at least every 0.2 s, the WebSocket) carries it as
  `hall_light`, so every panel shows it within a fraction of a second.
* Polling stops: after an accepted webhook the relay counts as reporting its own changes (`live`) for 30 minutes from
  the last webhook. Meanwhile a page's status read reaches the relay at most once per 2 min (a safety read in case a
  webhook got lost), and the buttons of the start and Modus page do not poll at all (they take the state push; only a
  relay that was not reachable is asked again, every 3 s, until it answers). Without
  webhooks those buttons poll `GET /api/light/hall` every 3 s, only while they are on screen and the tab is visible.
  A change of the Shelly settings forgets `live` (another device).
* The secret is never logged: the module logs only the reason of a refusal (at most once per 30 s per reason), and
  uvicorn's access log masks every run of 32 or more URL-safe characters (`auth.redact_override`).
* The StadionUhr needs a fixed address too, or the Shelly loses it.

Setup of the webhook (after the Shelly answers "an" or "aus" to Testen):

1. Admin, Licht, "Hallenlicht (Shelly)", "Webhook-Adresse erzeugen". The dialog shows the full URL once, for example
   `http://192.168.1.50:8080/api/light/hall/hook/<token>`, with the address the StadionUhr has in the Shelly's
   network. Copy it (on a laptop or phone in the rink network, that is where the Shelly's web page opens).
2. Open the Shelly's own web page: `http://<IP of the Shelly>` in a browser in the rink network (with the Shelly's login
   if it has one).
3. **Gen1** (Shelly 1, 1PM): Actions (I/O URL actions): at "Output switched ON URL" and "Output switched OFF URL"
   paste the URL, tick enabled, save. Both are needed (on and off).
4. **Gen2 and Gen3** (Plus, Pro, Shelly 1 Gen3, Pro 1, and the like): Actions (on some firmware "Webhooks"), create an
   action for the event "switch on" (`switch.on`, channel 0 or the one set in the StadionUhr) with the URL, and a second
   one for "switch off" (`switch.off`) with the same URL, save. Alternative over the Shelly's RPC from a laptop:
   `curl -X POST http://<IP of the Shelly>/rpc -d '{"id":1,"method":"Webhook.Create","params":{"cid":0,"enable":true,"event":"switch.on","name":"stadionuhr-on","urls":["<URL>"]}}'`
   and the same with `switch.off` (with a Shelly login add `--digest -u admin:<password>`).
5. Press the wall switch: within a second the Hallenlicht buttons follow and the admin card says "aktiv".
6. If the panel does not follow: check the Shelly's IP is the one stored, that the StadionUhr's address in the URL is
   still right (after a new address of the Pi: "Neue Adresse erzeugen" and paste again), and the journal for
   `shelly: webhook refused (<reason>)` (`peer`: wrong sender, `secret`: old or wrong URL, `host_name`: the Shelly is
   stored by name, `forwarded`: a proxy in between).

## Rink test (first time in the hall)

`tools/daslight_rink_test.py` runs on the Pi (or any laptop with Python 3 and this repository). It is **read-only
unless `--press` is given**.

1. `python3 tools/daslight_rink_test.py` discovers on every local network and lists each Daslight that answers, then
   (if exactly one) connects and lists the 7 Touch buttons with state and uuid. Expect the name of the rink laptop and the
   rink's show.
2. `... --host 192.168.1.20 --button Torjubel` shows the exact `update.json` a press would send. Nothing is sent.
3. With the operator watching the lights and the laptop: `... --host 192.168.1.20 --button Torjubel --press`
   switches it on, re-reads `show.json` to confirm, holds 3 s (`--hold`), switches it back off and confirms again.
   This settles the main open point (does Daslight accept a client's `update.json`?). A button that is ON is refused
   unless `--allow-on`. Exit code 3 means a press was not confirmed.
4. `... --watch 120` then prints every button change for two minutes: press buttons on the laptop and the phone to see
   whether the Pi follows (poll) and whether Daslight pushes (the push count at the end).
5. If the press is refused or ignored: the OSC driver is the fallback (Daslight: Settings, OSC Input; learn one
   address per scene). Report back before building it.
6. Then the full path: Licht page, Einrichtung, Suchen, Test per role; pull the laptop's network cable while a goal
   light is on and plug it back: the Pi switches its button off after the reconnect.

## Open questions

1. **Press acceptance** (`update.json` from a client) was never exercised at the rink: the rink test step 3 settles it.
2. **Strobe and photosensitivity**: Torjubel Neu strobes. Open question for the club: is it acceptable for spectators, and for how long
   (default 8 s)?
3. **Missing Touch buttons**: there is no Touch button for faceoff/bully ("Sprechen Bulli" exists as a scene),
   intermission, game end, "Alles aus" (exists as a scene) or the house light. Adding Touch buttons in Daslight makes
   them pressable from the Licht page at once (every show button is listed); automatic rules for them need a decision by the club.
4. **Eisdisco show**: ice disco is a separate show file (`Eisdisco.dvc`) whose two Touch buttons have no shortcuts, so
   nothing in it is remote-triggerable. Its scenes need Touch shortcuts (or move into the game show). The Licht page
   follows whatever show is loaded. The Pi lists the two buttons (both still named "Schaltfläche"), and the
   diagnosis asks for unique names and a scene per button.
5. **Shootout lighting**: no automatic light in the shootout today (StadionUhr has no per-attempt event).
6. **Hall light** is decided (2026-11-23): a Shelly relay, see "Hall light (Shelly)". Open: dimming is not planned (a relay only switches).
7. **Push and keep-alive**: does Daslight push changes to a remote, and does it need the 20 s probe? (rink test step 4)
8. **Another Daslight on the LAN** (the analyser laptop ran Nicolaudie software): the Pi connects only to the stored
   address, never to "the first reply".
9. **A second remote client.** Does Daslight accept the phone app (or a second phone) while the Pi holds its TCP 2431
   session? The phones are the fallback and must never be locked out. To check at the rink: Pi connected, then open
   the Daslight Remote app on a phone, press a button there, and confirm both the phone and the Pi (`--watch`) keep
   working. If Daslight takes only one client, the Pi must not hold the session permanently (connect per press) or
   the plan changes; report back before the first game.
10. **Ownership after a blind spot** (Safety, known trade-off): should the Pi give up its buttons after any offline
    gap (never switching off on reconnect), accepting that a Pi scene may stay on after a network blip? Today it
    switches off what it owned and Daslight still shows on.
11. **Stale remote server (issue #236).** At the rink on 2026-12-08 Daslight was found but no button came back
    until Daslight was restarted. Why is not known; the diagnosis and the capture download exist to record it
    the next time (before restarting Daslight: "Mitschnitt herunterladen").
