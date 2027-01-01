English | [Deutsch](SOUND.de.md)

# Soundboard (offline) on the Pi

Server-side music and effects for the arena: the Pi plays through the USB audio adapter into the arena mixing desk,
without internet. Operation later in the panel (separate UI lane); this document is the contract for it.

* Playback: `mpv` (one process per sound, JSON IPC), two layers: **music** (one song, a new one fades out the old one) and **effects** (play on top of the music).
* Library: `data/sounds/` (upload from laptop or phone, ZIP, USB stick).
* Board: tiles, playlists, event assignment, as its own JSON (`data/soundboard.json`), import from hockey-online.
* Rules: goal, penalty, timeout, period start and end, game end, intermission, stoppage, clock start/stop.
* **No MUSIK STOPP any more** (issue #372, owner 2026-12-13): the Pause key only pauses, also in a running game; the next clock stop starts the
  stoppage music, the clock start ends it. `POST /api/sound/lock` and `/unlock` answer **410 `removed`** and change nothing; a lock saved before
  (by an older version, before a restart or an update) is lifted at the start. The lock machinery below ("MUSIK STOPP") stays inside the server,
  but nothing sets it.
* Optional: Bluetooth (the Pi as a Bluetooth speaker for a phone, `deploy/bluetooth.sh`, see "Bluetooth").

## Installation

`./deploy/install.sh` installs `mpv`, `pulseaudio-utils` (provides `pactl`) and `python3-mutagen`, adds the user to the
`audio` group and enables `loginctl enable-linger`, so that the user's PipeWire session also runs without a login.
The unit sets `XDG_RUNTIME_DIR=/run/user/<uid>` with the **numeric UID of the service user**, which `install-units.sh` fills in during installation
(placeholder `__UID__` in `deploy/stadionuhr.service`). That way `mpv`
and `pactl` reach the PipeWire socket of that user. The systemd placeholder `%U` does not work for this: in a system unit it is
the UID of the service manager (root, 0), i.e. `/run/user/0`, where no PipeWire session of the user runs. After an update without a
rewritten unit: run `sudo ./deploy/install-units.sh <app> <user>` once by hand. Then log out and back in or reboot (group `audio`).

Output device: choose it in the admin area (`GET /api/sound/devices`, `PUT /api/sound/settings`), format `pipewire/<sink-name>` or
`alsa/<name>`; empty = default device. A new device applies to the next sound, not to sounds already playing. Check with **Testton** (test tone).

Data (everything under `--data`): `sounds/` (files + `index.json`), `soundboard.json`, `soundboard-rotation.json`;
volume, output device and ducking are stored in `sound-settings.json` (`{"sound": {...}}`), which only
the sound process writes (see "Isolation"). On first start it takes over whatever was stored under `sound` in `config.json` until then (read only;
`config.json` belongs to the server process, two writers of the same file would overwrite each other's changes).
All writes are atomic (temp file, fsync, rename).

## Tile (track)

| Field | Meaning |
|---|---|
| `id` | `[A-Za-z0-9_-]{1,64}`, unique |
| `label`, `color`, `icon` | Display: `color` from red, orange, yellow, green, teal, blue, indigo, purple, pink, grey; `icon` from horn, megaphone, music, goal, penalty, timeout, goalie, period or `null` |
| `sound_id` | Library entry (32 hex) or `null` (tile without sound, is skipped) |
| `start_ms`, `end_ms` | Excerpt; `end_ms: null` = until the end |
| `fade_in_ms`, `fade_out_ms` | 0 to 10000. `fade_out_ms` applies before the end, when replaced by a new song, at the faceoff (see below) and when stopping |
| `gain` | 0 to 1, in addition to master and music volume |
| `loop` | repeats the excerpt until stopped |
| `kind` | `song` (music layer) or `effect` (effect layer) |
| `music_bed` | What an effect does to the music: `pause` (music pauses, then continues), `duck` (quieter, level = `duck_level`), `none` |
| `stop_at_faceoff` | fades out when the clock starts outside a period of the game (Eisdisco, Freier Lauf, Training); in a period every music stops anyway (issue #324) |

## Limits of the board

| Limit | Value | Why it is safe |
|---|---|---|
| tiles | 1000 | one song in several playlists needs one tile per playlist (each with its own start point); about 550 tiles carry 250 songs |
| playlists | 100 | 20 for trainers, the 16 of the music sync, the app's own lists and at least 20 for hand-made ones; trainers keep 20 free for the operators |
| entries in one playlist | 500 | the Eisdisco list can carry every song of the library |
| board JSON | 2 MB | checked on every write and restore; it is the only bound on the entries of all playlists together (there is no separate cap, so every board the earlier versions accepted still loads); 557 tiles and 16 playlists are 270 KB |
| library | 1000 sounds, 50 MB each | unchanged; the library index grows by one SHA-256 (64 characters) per sound |

The board lives in memory and is checked in linear time (about 2 ms for 1000 tiles). The rotation state holds at most one id list
per playlist (below 200 KB for 15 full lists). Every board write keeps the previous file in `<data>/backups` (the last 20, so at
most about 40 MB at the worst case, in practice 5 MB). The admin page Sounds keeps every tab below 3000 elements with 730 tiles, 320 songs and
16 playlists (before issue #183 it was 16,000 elements on the playlist page, because each playlist offered every tile to add): long lists
(playlist entries, library, tiles, the USB files, the add sheet) render only the rows on the screen, and a playlist or event change
is one small call (`PUT /api/sound/playlists/{id}`, `PUT /api/sound/events/{event}`) instead of the whole board. The sound process
exchanges the board as one frame of at most 4 MB (requests) and 32 MB (answers); nothing else carries the tile list.

## Playlist and events

```json
{"format": "stadionuhr-soundboard", "v": 1, "updated_at": 0,
 "tiles": [ ... ],
 "playlists": [{"id": "tor-heim", "name": "Tor Heim", "tile_ids": ["t1", "t2"], "mode": "cycle"}],
 "events": {"goal_home": {"playlist_id": "tor-heim", "auto": true, "lead_id": "sirene", "combo": "together", "gap_ms": 300}, "...": {}}}
```

* `mode`: `cycle` (in order, round and round) or `shuffle` (random, none twice until all have been played). The position is remembered **per playlist** and survives restart and editing (`soundboard-rotation.json`, tile IDs).
* Events: `goal_home`, `goal_guest`, `penalty_home`, `penalty_guest`, `timeout_home`, `timeout_guest`, `period_start`, `period_end`, `game_end` (Spielende), `intermission` (background music), `stoppage` (music while the clock is stopped during play), and since issue #349 `game_win` (Sieg: the song of a home win), `postgame` (background music after the game) and `pregame` (background music before the first faceoff). See "Game end" below.
* `auto` (default): on for `goal_*`, `penalty_*`, `period_end`, `game_win`, `postgame`; off for the rest. `auto: false` means: only by hand via `play_event`.
* **Shuffle and repeat by default (issue #349):** the lists bound to `intermission`, `stoppage`, `pregame` and `postgame` shuffle and repeat unless the operator chose otherwise. A list gets the default when it is bound to one of these events (`PUT /api/sound/events/{event}` with a new `playlist_id`), and once on the first start after the update for the lists an existing board binds to them (a `soundboard.json` saved before #349, recognised by the missing new events; also a restored backup of such a board). The operator's own choice wins: once shuffle or repeat of a list was set (`PUT /api/sound/playlists/{id}` with `shuffle` or `repeat`), the list carries `"order_set": true` and keeps its order when it is bound again. A whole board written with `PUT /api/sound/board` (the board editor, the music sync, an import) keeps the order it names.
* Missing parts are not guessed: an event without a playlist plays nothing; tiles without a sound are skipped.

### Lead-in sound (goal combination) and start time

* `lead_id` (default `null`): an **effect tile** that runs first at the event (e.g. DJ horn); the playlist song follows. `combo`: `after` (default: the song starts when the lead-in has ended) or `together` (the song starts with the lead-in and is quieter while it runs: the lead-in ducks the music, even if its tile would otherwise pause it). `gap_ms` (0 to 2000, default 0): pause between the two (with `after` after the end of the lead-in, with `together` after its start). The lead-in always runs once (no loop). A lead-in without a sound file is skipped, the song plays alone; the lead-in is only played before a **song** (an effect tile in the playlist plays alone).
* The combination's song follows all rules of an event song: **MUSIK STOPP** discards it (also during the pause, and it does not start after unlocking either), a stopped lead-in (manually, faceoff with `stop_at_faceoff`) does not start it, for `stoppage` and `intermission` it only starts if the situation still holds (a timeout or the faceoff discards it), and a song with `stop_at_faceoff` no longer starts after the faceoff. Background music (`stoppage`, `intermission`) plays the lead-in only before the first song, not before every following one.
* Shuffle (`mode: shuffle`) belongs to the **playlist**: the switch in the event row writes it into the event's playlist (if several events share the playlist, it applies to all; the row points this out).
* Start time of a song: `start_ms` of the tile (and `end_ms`, `fade_out_ms`) applies everywhere the tile runs: event, combination, playlist player, tapping. When saving the board (`PUT /api/sound/board`) the server checks tiles that are new or whose sound, start or end has changed: start `0 <= start_ms < length`, `start_ms < end_ms <= length`; otherwise 422 `bad_offset`. Old boards with a tile outside the length load unchanged and stay editable.
* A **running combination counts as a running event song** while its lead-in plays and during the pause after it: background music (stoppage, intermission) waits until after the song, and every further event queues up behind it (except a goal of the other team, which cancels it). A queued second goal combination is protected in the same way when it moves up. If the operator plays music themselves (tapping a tile, player Play), a waiting combination lapses. The end of the lead-in is recognized by its voice, not by the event: an older lead-in of the same event does not start the song too early. The song starts in the tick after the mixer loop, never in the middle of it.
* If a tile stops being an effect (tile kind changed, `PUT /api/sound/board`), or disappears with a playlist change, the server clears the `lead_id` of the events (instead of rejecting with 422) and remembers a one-time notice (`lead_binding_cleared`, admin page Sound). A tile ID that does not exist remains an error (422).
* `PUT /api/sound/events/{event}` additionally accepts `lead_id` (`null` clears), `combo`, `gap_ms` and `youth_playlist_id` (`null` clears); whatever is missing stays.

### Youth games: a list of their own per event (issue #425)

* `youth_playlist_id` (optional, absent when not set, so a board without youth lists is the same file as before): the list this event plays in a **youth game** instead of `playlist_id`. Every other game plays `playlist_id`. The automatic event and the key (`play_event`, the Musik tab) take the same list, and each list keeps its own place (`soundboard-rotation.json`).
* A youth game is decided by the game mode of the running game alone (the `preset` of the engine snapshot, `sound/events.py` `youth_game`): the built-in modes U17, U15, U13, U11 Freundschaftsspiel, U11 Kleinfeld, U9 (32 min), U9 (27 min), U7, U11 Turnier Gruppe and U11 Turnier Platzierung, and the two 1×20 tournament modes without "U20" (Turnier 1×20 Stoppzeit and durchlaufend). U20 (also its 1×20 modes), senior modes (DEB Standard, Bayernliga), Freundschaftsspiel (also kurz), Hobby, Training and every **custom mode** (`CUSTOM_*`: it states no age class) are no youth game, and before the first snapshot there is none either. A mode change in the pregame switches the lists at once; a restart keeps them (the board file holds them).
* No youth list, an empty one, or one without a playable song: the event plays `playlist_id` as before. An event with a youth list but no normal list plays the youth list in a youth game and nothing otherwise.
* `PUT /api/sound/events/{event}` refuses a list that does not exist (404) and the Eisdisco, Freier Lauf, Eiskunstlauf and Training lists (409 `bad_binding`). Deleting a list clears it from the events that used it as their youth list. A board with a `youth_playlist_id` that names no playlist is refused (422); on one of the app's own lists it is dropped. The previous release reads such a board and plays the normal list.
* The panel (Admin, Sounds, Ereignisse and "Playlisten für Ereignisse") shows a second picker "Nachwuchsspiele" under each event with "(wie oben)" for none; a list used as a youth list counts as bound to the event.

## Rules

The events come from the state snapshots of the game score (no change to `state.py` or `engine.py`): the sound listens to
the same events that the panel also receives via WebSocket (at least every 0.2 s, immediately on every change). The first
snapshot after start plays nothing.

| Observed | Effect |
|---|---|
| Goal counter rises (home/guest) | `goal_home` / `goal_guest`: next tile of the playlist |
| A penalty is **newly** added (running, waiting, 2+2 as one, 10 min) | `penalty_home` / `penalty_guest`; not when a penalty only comes back (revoking the release by a goal, `undo_release`) or moves up from the queue |
| Timeout begins | `timeout_home` / `timeout_guest` |
| Timeout is running (snapshot `timeout.active`, from start to end or cancel via `/api/timeout/cancel`) | **Timeout hold**, see below: music off, nothing starts by itself; the timeout jingle (`timeout_home` / `timeout_guest`) plays |
| Clock starts | in a period of the game (phase game, no Eisdisco, Freier Lauf or Training): **every music** stops at once, without a fade (owner 2026-12-19, #392: neither 1.5 s nor the tile's own `fade_out_ms`), however it was started (auto event, Musik page, playlist row, search, tile), and nothing waiting (queued event songs, a lead-in combo's song, background music) follows; effects play on. The phone's Bluetooth stream goes to 0 in one step too (no 1.5 s ramp, issue #392); that is no MUSIK STOPP (no lock, the phone is not paused) and it comes back by the normal rules, with its ramp, at the next clock stop. While the game clock runs, music started by hand (tile, Play, Next, Prev, search, a manual event song) is refused with 409 `clock_running` (issue #324: the game clock has priority). The start also resets the music to the normal game mode (issue #339): no manual state of the Musik tab survives it (the player's source and its place in the list, a search song's follow-up, the operator's pause), so the next clock stop in the period starts the stoppage music and the Musik tab acts as if nobody had touched it; MUSIK STOPP is no such state and stays until MUSIK START. Otherwise (Eisdisco and its modes): all tiles with `stop_at_faceoff` and the intermission/stoppage music fade out (`fade_out_ms`, otherwise 1.5 s); then `period_start`, if the clock has run from 0:00 (first start of a period) or if Start was pressed during the intermission (next period and running clock in one step) |
| Clock stops during play (time > 0, period not over, no timeout) | `stoppage`: music of the playlist; when a track ends, the next one follows as long as the stoppage lasts |
| Period ends | `period_end` |
| Intermission begins (time runs) | `intermission`: music, one track after the other |
| Intermission ends (time expired or clock starts) | the intermission music fades out |
| Last period ends | `period_end` (only if caused by the end of a period) |
| The game is over (once per game, see "Game end") | home win: `game_win`, otherwise `game_end`; then `postgame` |

Pregame and postgame phases (docs/SPEC.md 4.11) trigger nothing else: the warm-up countdown is not the game clock (no `clock_start`, no `period_start`,
no stoppage music, its horn at 0:00 is just a horn event), and the board's switch to the time of day after the game plays nothing.
In both phases, music runs through the player with a simple pause, never MUSIK STOPP. The `pregame` list has no automatic start: `play_event`
plays it by hand, and it goes on one song after the other while the pregame lasts.

### Game end: win song, then the postgame list (issue #349)

Owner decision 2026-12-12 (building on #167 point 3).

* **When:** once per game, when the game is over for good: phase `final` for any reason but an abort (`aborted`, #207, plays nothing), and no
  tie that still waits for its decision. That is the end of the last period with a decided score, a sudden-death goal, the end of the shootout, or
  "Spiel beenden" (#331: final with reason `end_game`, also on a tie). A tied end of the last period plays nothing yet (overtime, a shootout or
  "Spiel beenden" follow); a later "Spiel beenden" of a decided final changes only its reason and plays nothing again.
* **Home win** (home score above guest score; the shootout winner's goal is in the score):
  1. the **Torjubel** light (role `celebration`, the same as on a home goal, docs/LIGHTS.md) for 5 s, then off (no goal light: no faceoff
     follows). Only when the light runs automatically for this game and "Heimtor: Torjubel" is on, with the same blocks as a goal. A Torjubel that
     already runs from a sudden-death or shootout goal of the same moment stays on and ends 5 s after the game end.
     At the same moment the **scoreboard** shows its own Torjubel (the `celebrate` effect of the lab page) once in full (about 7 s), then exactly the final score
     again (issue #354, the engine, from the same game end). Only on a board the engine drives anyway: not with "Tafel nicht ansteuern", in the
     test mode or the line test, in Eisdisco, multi-field mode or Gott-Modus, and never over a lab effect that is playing. An undo of the period
     end (or a new game) while it runs ends it at once.
  2. the **win song**: the next song of the list bound to `game_win` (Sieg). It is an event song: it waits behind a running goal song (a
     sudden-death goal), and it replaces the song of `period_end` that the end of the last period started a moment before. A board without a win
     list (or with `auto` off for it) plays the `game_end` list instead, as before.
  3. the **postgame list** (`postgame`): background music, it waits for the win song and then plays one song after the other while the game is
     final (also once the board shows the time of day), until a new game, an Eisdisco or the operator's own music.
* **Home loss, or a tie ended with "Spiel beenden"**: no light, no win song. The `game_end` list plays if one is bound (a board from before #349;
  none by default), then, or at once, the postgame list.
* **MUSIK STOPP** holds as everywhere: under the lock nothing starts, and MUSIK START does not start the win song or the postgame list later.
* **Reopened (#378):** "Uhr korrigieren" after a period end (the old "Drittelende rückgängig") or taking back the sudden-death goal plays and
  lights nothing itself, and it arms the game end again: the next real end plays it once, with the outcome it has then (the board state
  carries `reopens`, which only these two actions raise). So a game whose clock ran out at a missed whistle gets its win song, light and
  board Torjubel at the real end too (they played once at the wrong end already).
* **Never twice otherwise:** restoring or importing a finished
  game (a jump), and a restart or update of the sound process in the postgame (its first snapshot is already final) play nothing and light
  nothing. Only a new game (the untouched board or the pregame) or a reopen (above) arms the game end again.
* Both the sound process and the light service detect this in their own `EventDetector` (`sound/events.py`, `game_end`, `outcome`) from the same
  snapshots.

A new song replaces the running one (which fades out with its `fade_out_ms`, otherwise 0.8 s). Effects run on top of the music; `music_bed` decides between pause and ducking.
At most **4 effects** at the same time (loops count); a fifth fades out the oldest in 0.15 s.

### Event songs are not cut off (operator decision)

An **event song** is a song (music layer) that an automatic event has started (goal, penalty, timeout, period start, period end, game end),
not the background music (`stoppage`, `intermission`, `postgame`, `pregame`).

* **Background music never interrupts a running event song.** If the stoppage or intermission music comes due while one is running, it waits and starts
  when the song ends, but only if its situation still holds: stoppage (clock stopped within the period) or intermission respectively. If the clock has started in the meantime, it is dropped.
* **A second event song queues up behind the first** (e.g. `game_end` or `game_win` right after the sudden-death goal, a second goal of the same team), at most 2 waiting.
  Exception: a **goal of the other team** cuts it off (the event of the running song belongs to one team, the goal to the other; events without a team such as
  `period_end` are not cut off), and the **win song** (`game_win`) cuts the song of `period_end` (issue #349: at the end of the last period the win song comes first).
* **Background music an event song replaces comes back.** If the stoppage music already plays when an event song (goal, penalty,
  period end, timeout) starts (always the case with `stoppage_delay_s` 0 and a goal entered a few seconds after the clock stopped),
  the event song replaces it, and the stoppage music follows after the song as long as the clock is still stopped within the period
  (the faceoff drops it). Music the operator starts meanwhile (tapping a tile, the player's Play, Next or Prev, the phone's
  Bluetooth controls) takes over: nothing waits behind it, as with Stopp and MUSIK STOPP.
* Effects (goal horn as an effect) are not affected, they play immediately.
* At the faceoff, waiting songs with `stop_at_faceoff` are dropped; **Stopp** (music or all) and **MUSIK STOPP** discard everything waiting.
* What the operator triggers by hand (`play`, `play_event`) plays immediately and replaces as before.

### Timeout: music off (operator decision)

When a timeout begins (home or guest), the music fades out in 0.4 s and no music starts any more until the timeout is over.

* **What stops:** the whole music layer (player, playlist, USB, event songs, background music; waiting songs and the stoppage music are dropped) and the
  phone's Bluetooth stream (ramp to 0, not abrupt). Effects (horn) remain allowed. Like the clock start, the timeout resets the music to the normal game mode (issue #339): whatever was done on the Musik tab before, after the timeout the next clock start and stop work as usual.
* **Timeout jingle:** whatever is bound to `timeout_home` / `timeout_guest` keeps playing (announcement, not background music), effect or song. It opens nothing else.
* **Locked during the timeout:** `player/play`, `/next`, `/prev`, `disco` calls, `play` of a song and `play_event` (except the timeout events) answer with **423** and
  code `timeout` ("Auszeit: Die Musik bleibt aus." / "Timeout: the music stays off."); no automatic music (`stoppage`, goal, penalty, period, follow-up track of a track that ends).
* **End:** with the end of the timeout (expiry, cancel `/api/timeout/cancel`, a running timeout taken back with `/api/timeout/undo` (#370, the same as a cancel), clock start) the hold is over. **The game goes on in its normal mode**
  (owner decision 2026-12-12, issue #339; it replaces the earlier rule "nothing restarts by itself"): if the timeout runs out or is cancelled while the clock
  still stands inside the period, the stoppage music starts as in any stoppage (after `stoppage_delay_s`, from the next song of its playlist). If the
  timeout ends with the clock start, the music stays off (the game clock has priority, issue #324). Nothing that played before the timeout resumes, and
  MUSIK STOPP still wins. A timeout jingle that is still running then is faded out (0.4 s) with the end of the timeout: it plays at most until the end of the timeout.
* **MUSIK STOPP before the timeout:** the music halted by it is discarded when the timeout begins. MUSIK START during the timeout does not resume it, and afterwards
  nothing continues either (only the timeout jingle may continue).
* **Bluetooth stream after the timeout (issue #345):** no special rule. During the timeout it is muted (ramp to 0); once the timeout is over (cancel, expiry, undo) the normal rules of external music apply: with the clock stopped it plays again, unless own music (the stoppage music that starts after `stoppage_delay_s`) or an effect with `music_bed: pause` plays; it is silent while the clock runs. The earlier rule "silent until the clock runs again" is gone.
* **Preview:** previewing via the Pi (tile editor, `preview`) remains allowed during the timeout (effect layer, only while the clock is stopped, as usual).
* **Not MUSIK STOPP:** the hold is not the stored lock (which belongs to the server, is stored and needs MUSIK START), but follows the snapshot in the
  sound process; a restart of the process in the middle of the timeout holds again immediately. It uses the same **sequence number** as MUSIK STOPP and the same checks in `_start`
  (before and after the voice starts): a playback that was at the gate before the timeout does not start a voice. MUSIK STOPP applies in addition and has priority (`locked`).
* **Display:** `sound.timeout_hold` in the status; the bar on the game page shows "Auszeit: Musik aus" (timeout: music off) (`sound.timeoutShort`).
* Eisdisco and Freier Lauf have no timeout; the hold never occurs there.

### Jumps of the game state (restore, import, reset, mode)

`POST /api/game/restore`, a reset or a mode change make goals and penalties jump; this is not game action and plays nothing.
The snapshot has no game ID and no restore counter (and `state.py` stays unchanged), so a jump is recognized by its shape, while
the clock is stopped: something is added (goal or penalty) and at the same time something that no single operation changes together: a team more than one goal, both
teams one goal, a score decreases, the time has shifted by more than 1 s while the clock is stopped, the period changes other than "next period",
a different mode. Likewise a period change into an intermission or into game end without a goal or penalty (restored intermission). On a jump only the
fade-outs remain (clock start, end of intermission), otherwise nothing plays; one log line.
Limit: if the restored state differs from the current one by exactly one goal or one penalty and nothing else (same time, same period),
that one event plays. A reset plays nothing anyway (everything decreases). Exact detection would only work with a counter in the snapshot (change to `state.py`).

### MUSIK STOPP

**Since issue #372 (owner 2026-12-13) there is no MUSIK STOPP / MUSIK START in the user interface and no route for it**: `POST /api/sound/lock`
and `POST /api/sound/unlock` answer **410** `{"detail": {"code": "removed", "message": "..."}}` (operator only, as before: a viewer gets 401, a
trainer phone 403) and change nothing. The Pause key pauses only the current song (`/player/pause`); the next clock stop starts the stoppage music
(issue #339: the clock start ends every manual music state, the user pause included), the clock start ends it (issue #324). At every start the
server lifts a lock saved before (`sound-lock.json`, or `sound` `locked` in `sound-settings.json` / `config.json` of older versions) and writes
`{"locked": false}` (so an older version started after a rollback is not locked either; a failed write is logged, the lock is off anyway): no
clock stays silent. The machinery described below stays in `sound/client.py`, `sound/daemon.py` and `sound/service.py` (only
`SoundClient.request("lock")` reaches it, the tests use it); `locked` in the snapshot is therefore always `false`.

The lock has **exactly one owner: the server** (`sound/client.py`). The sound process never decides or stores it; it only applies
what the server tells it.

1. The server takes a mutex (the same one for MUSIK STOPP, MUSIK START and starting a sound process), sets the lock in memory (it applies
   from now on: the panel shows it immediately, `play`, `play_event`, `test_tone` and `preview` are already rejected by the server with 423), increments a
   **sequence number**, hands the new state to the storage thread and queues the command `lock` with state and sequence number. Then it releases the
   mutex (it never waits under the mutex).
2. In the sound process the reader immediately sets the lock flag on a newer sequence number (automatic events play nothing from then on); the rest is
   done by **one** lock thread, which works through the commands in the order of the server and only applies the **newest** sequence number (an older one, or
   one behind which a newer one is already waiting, is answered with `stale` and not executed). It sends **every voice at the same time** (one thread
   per mpv, own IPC connection and own lock per voice) volume 0 and pause, directly at the player and not via the sound worker (which may be stuck
   in the IPC of a hanging voice). A voice that does not confirm this **within 150 ms** is ended with SIGKILL (then waiting at most
   0.1 s for the process to end). Silence thus never depends on a voice answering.
3. Then the sound process acknowledges to the server ("still", silent) and queues the mixer's bookkeeping and the muting of the Bluetooth stream with priority.
4. If the acknowledgement does not arrive within 0.35 s (the whole sound process hangs), the sound process answers with an error, or it dies beforehand, the
   server kills its **whole process group** (sound process and all mpv) and starts a new, locked process. Even then it is silent after
   at most about 0.36 s. Because the phone's Bluetooth stream (PipeWire) does not run in this process group, the server additionally mutes it with `pactl`
   (`silence_bluetooth_streams`, on its own thread, never in the asyncio loop, at most one at a time). The same applies if no
   sound process is running at the moment or it is still starting (nobody could mute it otherwise).
5. A sound process that is still starting when the button is pressed (no `hello` yet) is not waited for and not killed; so it does not count for the
   interval between restarts either. Every process starts with the state that the server read at start under the mutex (`--locked`, `--seq`), and
   **after every `hello` the server immediately sends the current state** (reconciliation; before that no game-state snapshots go to the process). A
   process that was started just before MUSIK STOPP thus still ends up locked.

MUSIK START works the same way (mutex, state, sequence number, command `unlock`); the server waits at most 2 s for `resumed` and then answers anyway
`{"ok": true, "locked": false, "resumed": false}`: the command stays queued and is applied as soon as the process reads it (commands about the
lock are never discarded, only overtaken by newer ones; if applying fails in the process, it is restarted, unlocked). With quick
switching, the **last** key press therefore always wins, in the server, in the sound process and in the file.

The lock is stored **only by the server** in `data/sound-lock.json` (`{"locked": true}`; temp file, fsync, rename) on its own
thread, which always writes the newest state; the mutex is not held meanwhile, so silence and the next key press never wait for the
SD card. If the file is missing, the lock that older versions had stored in `sound-settings.json` (or `config.json`) under `sound` applies once;
a `locked` stored there is otherwise no longer considered. If `sound-lock.json` is unreadable, "not locked" applies (with a
log line, as before with the settings). The response waits at most 1 s for the write: if it fails (storage full, read-only
file system), the lock stays active anyway (the in-memory value applies), there is a log line and the response
`{"ok": true, "locked": true, "persisted": false, "warning": "..."}` (status 200); after a restart of the service it would then be gone. If the
write takes longer, the server answers after 1 s without a warning (it has long been silent). The same applies to MUSIK START.

The lock (formerly `POST /api/sound/lock`, button **MUSIK STOPP**): **hard cut** (no fade-out any more): effects are silent immediately and are ended;
the **music is muted and paused, track and position are kept** (no ticker needed, mpv stays paused; a killed hanging voice is
gone); the Bluetooth stream is muted immediately (on the level thread).
While locked: `play`, `play_event`, `test_tone` answer **423 `locked`**, automatic events and background music play nothing.
The lock persists across clock start and intermissions until it is unlocked (formerly `POST /api/sound/unlock`, button **MUSIK START**); a restart
of the service lifts it (issue #372).
`unlock` `{"resume": true}` (default, body may be missing): the paused music continues from the remembered position, with a 1 s fade-in
(`{"ok", "locked": false, "resumed": bool}`); `resume: false` discards it. If nothing was paused, it only unlocks; otherwise unlocking starts nothing by itself, with one exception (owner decision 2026-12-12,
issue #339): in a stoppage (clock stopped inside the period, no timeout) MUSIK START with nothing to resume starts the stoppage music at once, without
the stoppage delay. If it resumes a held event song (a goal song) in a stoppage, the stoppage music follows that song when it ends, as after any goal song (issue #345). The lock itself stays over clock start and clock stop; only MUSIK START lifts it.
A clock start (faceoff) ends a paused tile with `stop_at_faceoff` or intermission music as usual. After a restart of the service the paused music and the lock are gone.
There is no built-in "horn" special case (the rink horn is attached to the scoreboard, not to the sound).

## API

Roles as in the rest of the app: **Bediener** (operator: panel at the Pi, paired devices) and **Admin** (PIN unlocks). Viewers get 401.
Errors: HTTP status and `{"detail": {"code": "<code>", "message": "<German text>"}}` (request errors of the validation: standard 422 of FastAPI).
Numbers that are out of range are rejected by the input with 422 (volume 0 to 1).

### Operator

| Call | Response |
|---|---|
| `GET /api/sound/status` | the `sound` block below |
| `POST /api/sound/play` `{"tile_id"}` | `{"ok": true, "tile_id"}`; 404 `not_found`, 409 `no_sound`, 423 `locked`, 503 `unavailable`/`player_failed` |
| `POST /api/sound/play_event` `{"event"}` | `{"ok": true, "event", "tile_id"}` (ignores `auto`); 422 `bad_event`, 409 `nothing_to_play`, 423, 503 |
| `POST /api/sound/stop` `{"layer": "music"\|"effects"\|"all"}` (default `all`) | `{"ok": true, "stopped": n}`; fades out (music 0.6 s or `fade_out_ms`), does not lock |
| `POST /api/sound/lock`, `POST /api/sound/unlock` | **410** `removed` (issue #372: MUSIK STOPP is gone; nothing changes) |
| `POST /api/sound/volume` `{"master"?, "music"?}` (0 to 1) | `{"master", "music"}`; applies immediately, stays stored |
| `GET /api/sound/board` | the board (schema above) |
| `GET /api/sound/library` | `{"sounds": [{"id", "name", "ext", "size", "duration_ms", "added_at", "used_by": [tile_id]}], "free_bytes"}` |
| `GET /api/sound/library/{id}/file` | the file (preview in the browser) |
| `GET /api/sound/library/{id}/cover` | the stored cover (JPEG or PNG, cached for a day); 404 `not_found` without one, see [Song covers](#song-covers) |
| `GET/PUT /api/sound/disco`, `POST /api/sound/disco/play`, `/pause`, `/next` | Eisdisco playlist and playback (older route), see "Eisdisco" |
| `GET /api/sound/playlists`, `POST /api/sound/playlists` `{"name"}`, `POST /api/sound/playlists/{id}/clone`, `PUT/DELETE /api/sound/playlists/{id}` | playlists, see "Music and playlists" |
| `PUT /api/sound/events/{event}` `{"playlist_id", "auto"?, "youth_playlist_id"?}` | bind an event to a playlist (operator, no PIN: Musik, "Playlisten für Ereignisse"; issue #350); 409 `bad_binding` for `eisdisco` |
| `POST /api/sound/player/play` `{"playlist_id"?, "usb"?, "tile_id"?}` or `{"sound_id"}` (alone), `/pause`, `/next`, `/prev` | the music player, see "Music and playlists" |
| `GET /api/sound/external`, `POST /api/sound/external/{prev\|playpause\|next}` | external source, see "External devices" |
| `GET /api/sound/bluetooth`, `POST /api/sound/bluetooth/pairing` `{"on"}`, `POST /api/sound/bluetooth/confirm` `{"id", "accept"}` | Bluetooth: status with known devices, pairing on/off, answer to the pairing request, see "Bluetooth" |
| `POST /api/sound/bluetooth/devices/{adresse}/connect` / `disconnect`, `DELETE /api/sound/bluetooth/devices/{adresse}` | Bluetooth: connect, disconnect, remove (the panel asks before removing) |
| `POST /api/sound/library/upload`, `/library/zip`, `PATCH /api/sound/library/{id}` | as described below under Admin, for every operator since 2026-11-22 |
| `GET /api/sound/usb`, `GET /api/sound/usb/files`, `POST /api/sound/usb/import` | likewise; `files` carries `title`, `artist`, `album` (ID3) |

### Admin

| Call | Response |
|---|---|
| `GET /api/sound/backups`, `POST /api/sound/backups/restore` `{"name"}` | the board backups (newest first) and restoring one, see "Backups" |
| `GET /api/sound/sync-record`, `PUT /api/sound/sync-record` | the ownership record of the music sync (`{v: 1, tiles, playlists, sounds}`: ids of what `stadionuhr-api music sync` made; docs/API.md), kept in `<data>/music-sync.json`; the answer also has `now` (device time) and, while a sync runs, its `lease`; a `PUT` with `lease: {id, ttl_s, hold?}` takes, refreshes (with `hold` only while the caller still holds it, else 409 `lease_lost`) or (ttl 0) gives back the lease, any other write while it is held is 409 `locked`; 422 `bad_record`. An entry in `GET /api/sound/library` without `sha256` and whose file is gone carries `file_missing: true` |
| `GET /api/sound/notices`, `POST /api/sound/notices/dismiss` | one-time notices (an old binding of an event to Eisdisco was cleared) and dismissing them, see "Own tiles" |
| `POST /api/sound/library/upload` (multipart, field `files`, several; **operator**) | `{"added": [entry], "rejected": [{"name", "reason"}]}`, status 200 even on partial rejection |
| `POST /api/sound/library/zip` (multipart, field `file`) | as above; files in the ZIP are checked individually and stored flat (paths in the ZIP are never used) |
| `PATCH /api/sound/library/{id}` `{"name"}` | the entry |
| `DELETE /api/sound/library/{id}` | `{"ok": true}`; **409 `in_use`** with `detail.usages: [{"tile_id", "label"}]` as long as tiles use the sound |
| `GET /api/sound/usb` | `{"volumes": [{"path", "label", "free_bytes"}]}` (mounted volumes under `/media/*` and `/run/media/*`) |
| `GET /api/sound/usb/files?volume=<path>` | `{"files": [{"path", "size"}]}` (audio by extension, up to 3 levels deep, at most 500) |
| `POST /api/sound/usb/import` `{"volume", "paths": [relative]}` | as upload (type is checked against the magic bytes); 404 `unknown_volume` |
| `PUT /api/sound/board` (body = board JSON) | the stored board; 422 `bad_board`, 413 `too_large` (2 MB) |
| `POST /api/sound/board/import` `{"export": <hockey-online file as object or text>, "dry_run": false}` | `{"applied", "board", "report"}` |
| `GET/PUT /api/sound/settings` `{"output_device"?, "duck_level"?, "stoppage_delay_s"? (0 to 30)}` | `{"output_device", "duck_level", "stoppage_delay_s", "volume"}` |
| `GET /api/sound/devices` | `{"devices": [{"name", "device"}]}` (from `pactl list short sinks`) |
| `POST /api/sound/test_tone` (operator too) | `{"ok": true}`: 3 s sine 440 Hz through the same output device |
| `POST /api/sound/preview` `{"tile_id"}` | **Preview via the Pi** (tile editor): the tile's excerpt (`start_ms` to `end_ms`, its fades) at half level on the effect layer without effect on the music, never looped; a new preview replaces the old one, the faceoff ends it. `{"ok": true, "tile_id"}`; **409 `clock_running`** while the game clock runs, 423 `locked`, 404, 409 `no_sound`, 503 |
| `POST /api/sound/preview/stop` | `{"ok": true, "stopped": n}`: preview off (0.3 s) |

Uploads: the role is checked **before** reading the body (no `File()` parameter, `stadionuhr/upload.py`), `Content-Length` is mandatory (411) and
limited: loose files 256 MB and 50 files per request, ZIP 300 MB (413 `too_large`, even if the header lies: counting happens while reading); only
`multipart/form-data` (415). Board JSON: at most 2 MB and 64 levels deep, otherwise 422 `bad_board` (never 500); infinite numbers from `1e999` count
as not a number in the import.

Upload checks (per file): type only by the **magic bytes** (mp3, ogg, wav, m4a, flac; the extension does not count), at most **50 MB**,
rejection if **less than 500 MB** of free storage (507 `disk_full`), name is sanitized (no path, no control characters), stored
as `<uuid>.<ext>`, original name only in the index. Title, artist, album and track number (`sound/meta.py`) are stored by the index as `title`, `artist`,
`album`, `track`; without a tag `title` stays empty and the display takes the name (which a rename changes). Sources, each read bounded:
MP3 only via the small ID3 reader `sound/tags.py` (v2.2 to v2.4, otherwise v1/v1.1; at most 200 frame headers and 64 KB per tag, cover images are
skipped; the ID3 parser of `mutagen` needs about 5 s per MB for a tag made of tiny frames); FLAC, OGG and M4A via `mutagen`
(dependency in `pyproject.toml`, on the Pi `python3-mutagen`) on a copy of the first 256 KB (for OGG plus the last 64 KB, for FLAC only
STREAMINFO and VORBIS_COMMENT, cover never read); on upload finally `ffprobe` (format tags and tags of the first audio stream, for OGG the Vorbis comments are on the stream; only `-protocol_whitelist file`, demuxer chosen by magic
bytes, at most 10 s), if installed: this catches up M4A with `moov` behind the first 256 KB and OGG after a large picture; not at start. Without `mutagen` everything keeps working: MP3 tags and FLAC length come without a library, the rest from `ffprobe` or stays empty.
At start the library only reads files that are new in the index or have changed (stamp `sig`: mtime and size), without `ffprobe`,
for at most 5 s (the rest at the next start; the hello to the server is due after 15 s) and saves the index every second meanwhile;
entries with tags but without a stamp (from before this version or from a backup) keep their tags and only get the stamp. USB listings read
only with `sound/tags.py` (no `mutagen`, no `ffprobe`). Length: `wave` (WAV), MP3 frame headers (`mutagen` MPEGInfo, tag skipped),
FLAC STREAMINFO, `mutagen` on the copy (OGG, M4A), otherwise `ffprobe`, otherwise `null`. Backups carry `title`, `artist`, `album`, `track`. Every library entry also carries `sha256`, the SHA-256 of the file's content (hex): computed while an upload is stored, for older files in the background after the start (a low-priority thread that reads one file at a time and saves the index every second; the start itself reads nothing for it), dropped when a file changes behind the library's back. The music sync (docs/API.md) recognises songs by it.
ZIP: at most 300 MB, 200 files, 500 MB unpacked, compression ratio 100 (from 1 MB), no symlinks, no encrypted entries, entries
with `..` or an absolute path are rejected. Reasons in `rejected[].reason`: `bad_type`, `too_large`, `disk_full`, `library_full`, `unsafe_path`,
`symlink`, `encrypted`, `zip_bomb`, `bad_zip`, `unreadable`. Whole-ZIP errors: 413 `zip_too_many`, `zip_too_large`, `too_large`; 415 `bad_zip`.

### Snapshot (WebSocket and `GET /api/state`)

The state that the panel receives anyway additionally has:

```json
"sound": {
  "available": true,
  "locked": false,
  "music": {"playing": true, "paused": false, "held": false, "tile_id": "t1", "name": "Torlied", "pos_ms": 4200, "dur_ms": 31000},
  "effects": [{"tile_id": "t9", "name": "Sirene", "pos_ms": 300, "dur_ms": 3000}],
  "volume": {"master": 0.8, "music": 1.0},
  "bluetooth": {"available": true, "pairing": false, "pair_remaining_s": null, "connected": true, "playing": true,
                "request": null, "busy": false, "error": null, "rev": 17},
  "error": null
}
```

* `timeout_hold`: `true` while a timeout is running (music off, see "Timeout: music off"); `locked` is the internal MUSIK STOPP, always `false` since issue #372 (kept for older clients).
* `available`: `mpv` is installed. `music.held` is `true` after MUSIK STOPP: `playing: false`, `paused: true`, `tile_id`, `name`, `pos_ms`, `dur_ms` stay set (display "paused at 1:23"). `music.playing` is `false` with `null` fields when nothing is playing (during fade-out the old song no longer counts). `pos_ms` and `dur_ms` refer to the excerpt played (from `start_ms`), `null` while unknown.
* `locked` changes immediately (the game state is republished), `pos_ms` about every 0.2 s in the snapshot. Remote access (WebRTC data channel,
  `remote/commands.py`) sends the state only on change; the positions (`music.pos_ms`, `effects[].pos_ms`) do not count as a change there and
  are sent at most once per second (otherwise, while music runs, the whole state every 0.2 s).
* Preview appears in `effects` with `"preview": true`.
* `bluetooth` carries **no names and addresses** (every viewer sees the snapshot): only switches, the identifier of an open pairing request
  (`request`) and `rev`, which rises on every change of the details; the panel then fetches the details via `GET /api/sound/external` (operator).
* `error`: `null` or `player_failed` (mpv does not start).

## Music and playlists (operator decision 2026-11-22)

**Rights:** Every operator (without admin PIN) may create, rename, change and delete any playlist, including the Eisdisco playlist, upload tracks and
take them from the USB stick into the library. Admin remains only for deleting sounds from the library, the board as a whole (`PUT /api/sound/board`,
import) and the system settings (output, restoring backups). Binding the game events to playlists is open to operators too (issue #350):
the Musik page has the key "Playlisten für Ereignisse" in the list's header (`#sound/events`), one row per event the server knows
(`board.events`, in its order, so new events appear without a panel change): the playlist or "Nichts", Automatisch, Zufall and Wiederholen of
that playlist (they belong to the playlist, so every event on it shares them), the lead-in sound. Each change is one call (`PUT /events/{event}`
or `PUT /playlists/{id}`) and is stored at once in `soundboard.json` (it survives a restart and an update). Admin, Sounds, Ereignisse shows the
same rows plus the stoppage delay (admin only). Who may change it: operator and admin; a viewer (guest, display) gets 401, a trainer phone 403
(`tests/test_event_playlists_350.py`).

* **Playlists:** `GET /api/sound/playlists` returns every playlist as `{"id", "name", "tracks": [{"tile_id", "sound_id", "name", "title", "artist",
  "duration_ms", "cover", "missing"}], "shuffle", "repeat", "bound": [event]}`; the Eisdisco playlist and the Freier Lauf playlist are always in it, at the very front in this order (empty until they are changed for the first time).
  `POST` `{"name"}` creates one (ID `pl` + 8 hex), `PUT /{id}` `{"name"?, "tile_ids"?, "add_sound_ids"?, "shuffle"?, "repeat"?}` renames,
  reorders or removes (`tile_ids`: a selection of the own entries in new order, otherwise 409 `bad_tiles`), appends library tracks (one new
  tile each, unless the playlist already plays that sound) and sets shuffle and repeat. `DELETE /{id}` deletes; an event that pointed to it is without music afterwards.
* **Duplicate (issue #447):** `POST /api/sound/playlists/{id}/clone` (no body) makes a new ordinary list from any list, mode lists included (the
  Eisdisco, Freier Lauf, Eiskunstlauf and Training lists too, also while still empty), and answers with its view. The sound process writes it in **one**
  board write under its data lock, so two devices never produce a half copy. The copy is named `<name> (Kopie)`, then `<name> (Kopie 2)`, `(Kopie 3)` ... while
  that name is taken (case ignored, cut so the name stays within 60 characters). It has the same entries in the same order, shuffle and repeat, and **a tile of its own for every
  entry** (same sound, label, start, end, fade, gain: a copy with a new ID and `"origin": "playlist:<new id>"`), so removing, adding, sorting or changing a start point in one list never
  touches the other, and deleting the source leaves the copy whole. No audio file is copied (the tiles name the same library sounds). The copy has no event and no
  youth binding (nothing plays differently until it is chosen), no `rank` and no `group` (it sorts under "Eigene"), and it is no part of the music sync record, so a sync leaves it as any list made on the clock.
  Errors: 404 `not_found`; 422 `too_many` with the message "Es gibt schon 100 Playlists: zum Duplizieren zuerst eine löschen." at the list limit, or when the tiles would pass 1000. Rights as for `POST /playlists`: operator and admin; a trainer phone may copy any list and the copy is its own (it counts against its 5 lists, the 20 in total and the 20 slots kept free, 409 `too_many`). The panel offers "Duplizieren" (Duplicate) where a list is edited (Musik tab, Admin Sounds Playlists, trainer phone "Meine Playlists" editor); after the copy the name dialog is open ("Name der Kopie"), and cancelling it keeps `<name> (Kopie)`.
* **Own tiles:** A playlist creates tiles for library tracks and notes that on the tile: `"origin": "playlist:<id>"`. It only deletes such
  tiles, and only if no playlist contains them any more; ownership is never decided by the ID (an admin tile `tore-tusch` in the
  playlist `tore` or `disco-x` in Eisdisco is foreign and stays). New IDs: `disco-<12 characters of the sound ID>` or `<at most 40 characters of the
  playlist ID>-<12 characters>`, with `-2`, `-3` ... on a collision, so always at most 64 characters. **Old boards** (without `origin`): a tile that the
  earlier Eisdisco editor created (ID exactly `disco-` plus the first 12 characters of its own sound ID, possibly `-<n>`) and that only the
  Eisdisco playlist contains counts as its own; every other one stays foreign. A playlist change never changes an event binding. No event
  may point to `eisdisco`: `normalize_board` clears such a binding, `PUT /events` rejects it. If loading, `PUT /board` or restoring
  a backup clears such a binding, the sound process remembers a one-time notice ("Ereignis Tor Heim war an Eisdisco gebunden und wurde
  gelöst", i.e. "event Tor Heim (goal home) was bound to Eisdisco and has been cleared"), which the admin page Sound shows at the top until it is dismissed with "Verstanden" (understood) (`GET /api/sound/notices`, `POST /api/sound/notices/dismiss`,
  admin; stored in `<data>/sound-notices.json`; the cleaned board is saved once on loading, so the notice arises only once).
* **The Musik (music) page** is the central player, usable at any time (for example for free skating during a game): choose the source (playlists, USB stick if
  inserted, "Bluetooth / Handy" (phone)), the playback bar, a scrollable playlist, "Aus der Bibliothek" (from the library) with search
  (title, artist, file name; umlauts folded: "Arzte", "Aerzte" and "Ärzte" find the same) and the playlist management (create, rename, delete; reached from the
  playlist picker, see below). In normal mode a tap on a song plays it (`POST /player/play` with `tile_id`); there are no sort or delete keys. "Bearbeiten"
  (edit) opens the edit mode: a drag handle (touch and mouse, pointer events) and a delete key per song, the numbers follow the order at once;
  "Verwerfen" (discard) restores the list, "Speichern" (save) sends the new order once (`PUT /playlists/{id}` with `tile_ids`). Nothing changes on the device before "Speichern".
  "Speichern" first reads the list again and merges: the order and deletions of the edit mode for the songs still on the device, songs another panel added meanwhile appended at the
  end, songs another panel removed dropped; then one `PUT`. If that fails, the edit mode stays open with the draft and the reason is shown. A list that comes from the settings file
  (it has a stored `rank`) shows a hint in the edit mode: a new order is put back by the next music sync, because the settings file is the source.
  The playlists of the game events (goal, penalty, faceoff ...) are listed too, in the group Spiel (issue #179); binding them is "Playlisten für Ereignisse" (see Rights above). The earlier tile wall of the
  events has been removed from the Musik page.
* **Volume:** Exactly one control, the master volume, in the header bar (speaker button with percent; a tap opens the crescendo wedge, which closes after 4 s or on a tap beside it). The Eismeister (ice master) page uses the same header button (issue #50); the trainer phone has the same button in its Musik card (issue #75). On the music pages (Musik, Eisdisco, Freier Lauf, Eiskunstlauf, Training) there is no control of its own. The music level
  (songs against effects) is a setting under Mehr, Sound, Ausgabe (More, Sound, Output). A state from the server never overwrites a value that the finger is currently setting:
  while dragging, during the debounce time and until the server confirms the value sent (at most 1.5 s) the own value applies, the last one is always what is sent.

### Playlist picker (issue #179)

Every place that picks a playlist (Musik, the music modes Eisdisco, Freier Lauf, Eiskunstlauf and Training, the Eismeister page, the pregame hub and the trainer
phone) uses one touch picker instead of the native dropdown (`playlist-picker.js`): a button with the current list; a tap opens a sheet with rows of at least
70 px, the current list marked with a tick, the number of songs on every row, group headings and "Playlists verwalten" (manage) at the bottom
(on the trainer phone it leads to "Meine Playlists"). Playlists are listed in a **stored order**, not alphabetically:

* The board keeps two optional fields per playlist: `rank` (0 to 9999, the place of the list in the settings file) and `group` (`spiel`, `eisdisco`,
  `weitere`, `eigene`), checked by `normalize_board`, kept by every playlist edit, by backups and by `PUT /board`; `GET /playlists` returns both (`null` when absent).
* The music sync (`stadionuhr-api music sync`) writes them from the settings file: `rank` is the position of the list in `listen`, `group` the optional
  `gruppe` of the list (`Spiel`, `Eisdisco`, `Weitere` or `Eigene`, any case; anything else is a settings error). A list without `gruppe` gets no group on the
  device, so it counts as `spiel` when it is bound to a game event and as `eigene` otherwise. The names `Eisdisco`, `Freier Lauf`, `Eiskunstlauf` and `Training` are the app's own lists (ids
  `eisdisco`, `freierlauf`, `eiskunstlauf`, `training`), so a sync never makes a second list of the same name; they cannot be bound to a game event.
* Order in the picker: group `spiel` (the headings are "Spiel", "Eisdisco", "Weitere", "Eigene"), then `eisdisco`, `weitere`, `eigene`. A list bound to a game event
  without a `group` counts as `spiel` (so the grouping is right before the settings file carries `gruppe`), every other list without one as `eigene`. Inside a group the lists
  with a `rank` by rank, then the lists bound to game events in game order (goal home, goal guest, penalty home, penalty guest, timeouts, period start and end, stoppage, intermission), then the rest alphabetically (German collation, numbers natural, `byName`). The owner's own lists and the app's own lists that the
  file does not name therefore come last, alphabetically. With one group only the headings are left out. The pickers of the Musik page, the music modes, the Eismeister page and the pregame hub list every playlist, also the ones bound to game events
  (group `spiel`, in their stored order), so the owner can pick and play Unterbrechung, Pause, Tor Gast and the others by hand; a list played from the player uses its tiles'
  start points as in the game. The app's own lists (Eisdisco, Freier Lauf, Eiskunstlauf, Training) still cannot be bound to an event.

### Play during the game (issue #179)

While a game is on the board, Play (the top bar's key and the Musik page's own key) does not start the selected list:
in phase `game` (not before or after the game, not Eisdisco) it plays the list **bound to the `stoppage` event** (Unterbrechung, with its start points) while the period runs
or the clock is stopped in play, and the list bound to the **`intermission` event** (Pause, full songs) in an intermission. The lists are found by the event bindings
(`bound` of `GET /playlists`), never by name; without a binding the selected list plays. A USB queue or phone the operator chose stays. Elsewhere (before the game, after it, Eisdisco,
no game) Play plays the selected list, or resumes the current source where no player is shown. The tooltip and aria label of the key name the list it starts ("Abspielen: Unterbrechung").
The shootout counts as the game (stoppage list). If the bound list has no playable song (every tile without a file), the selected list plays and the key's label says so
("Abspielen: Musik (Unterbrechung hat keinen spielbaren Titel)"). The bindings are read at the tap, so a changed binding applies at once. The tiles keep their start points (`start_ms`, `end_ms`); nothing about them changes.

### Playback bar (the same everywhere)

Back, Play/Pause (one button, icon Play or Pause, without text), Forward, Shuffle, Repeat; "Läuft gerade" (now playing) takes the free space
(source, title, artist, time, progress). The mapping of Play/Pause (`player-math.js`, `playAction`, operator decision
2026-11-22, owner decision 2026-12-13 for issue #372):

| Situation | Button shows | Press does |
|---|---|---|
| Music audible (everywhere: a **running game** too, period intermission, before the game, game end, penalty shootout, Eisdisco, no game) | Pause | simple pause (`/player/pause`); in a game the next clock stop starts the stoppage music |
| otherwise | Play | resume or start the chosen source (`/player/play`) |

Until issue #372 the key was MUSIK STOPP (`/lock`) while the game was running and MUSIK START (`/unlock`) under the lock; both are gone. An older
server that still reports `locked` changes nothing: the key shows Play and plays, it never unlocks.

"Before the game" means: the server reports the pregame phase (`pregame.active`, docs/SPEC.md 4.11: a fresh game until the first start of the
game clock or "Spiel beginnen" (begin game); also with a warm-up penalty or a goal before the opening faceoff), or first period, clock at 0:00 and never run, 0:0,
no running penalty. "Game end" is the postgame phase (phase `final`, even if the board already shows the time of day). "Music audible" means: a song of the music layer runs and the
operator has not paused it (`sound.music.playing` and not `sound.music.user_paused`); the button then shows Pause, no matter whether it comes from the player, a
playlist of an event or the background music. **Effects never change the button**: a horn or a short jingle runs on top, and even an
effect with bed "Pause" that briefly halts the song (`music.paused`) leaves the button on Pause. The home page has the same key in its small bar
(instead of the former MUSIK STOPP button); it is a simple pause everywhere.

The internal lock stays with the server (own state with sequence numbers, locked calls; nothing sets it since issue #372): `player/play`, `/next`,
`/prev` (and the `disco` calls) would be rejected by the client in the server with **423** under it; `pause` always works. There is no MUSIK STOPP key on
any page: the Spiel page's strip has the plain Play/Pause in every phase, in the slot where MUSIK STOPP was in a running game (the same size, issue #372).

### The player

`POST /api/sound/player/play` `{"playlist_id"?}` resumes a paused track of the same source, does nothing while one is running, and otherwise starts
the next track of the playlist (409 `nothing_to_play`); a different `playlist_id` switches the playlist. With `tile_id` (and `playlist_id`) that song of the list starts
now, whatever plays or is paused, and the list goes on after it; the song counts as played for the repeat-off pass and the shuffle round (a tap on a row; 409 `bad_tile` when the song is not in the list). `/next` replaces the running track, `/prev`
plays the previous track of the playback (in order it then continues behind it), without a previous one the running one from the start. Both crossfade: the running song fades out (its `fade_out_ms`, otherwise 0.8 s) while the new one fades in over the same time; a second press during a crossfade ends the song that was still fading out at once and fades out the newest one from its current level, so at most two songs sound. A track that ends by itself is not crossfaded. The snapshot carries
`sound.player`: `{"source": "playlist"|"usb"|null, "playlist_id", "volume", "tile_id", "title", "playing", "paused"}`.

**Musik search (issue #257).** The Musik page has a search button right of the playlist picker. It opens the full-screen keyboard (osk.js `openSearch`; a dialog with a
native field where the on-screen keyboard is off) with a live results area: every song of the library (not only the selected list), title, artist and file name, accents and
case ignored, at most 30 hits, debounced; an empty query shows nothing, no hit shows "Keine Treffer". The library comes from `GET /api/sound/library`, the search runs in the panel.
A hit has two keys: Play = `POST /api/sound/player/play` `{"sound_id"}` (alone, 422 with any other field; 404 unknown id, 409 `nothing_to_play` for a missing file, 423 under MUSIK STOPP and
in a timeout) and "Zur Playlist hinzufügen" = `PUT /playlists/{id}` `add_sound_ids` on the selected list (a song already on it is not added again). Play starts the song through
the normal player path outside every playlist: its tile id is `once-<sound id>`, so no list row is highlighted, and no list is changed (event lists included). The source, the history and
the pass stay as they were: when the song ends the playlist goes on with the tile that followed the one before (nothing follows when the player had no music before); Next
leaves it for that tile, Prev starts it again. Nothing of it is stored: after a restart there is no such song.

* **Repeat off:** One pass plays every track exactly once. It is the set of tracks it has not played yet (no anchor, no
  counter): in order the next of these from the position of the rotation, with shuffle a random one of them. A track without a file is used up and
  skipped, it neither lengthens nor shortens the pass. If a track is removed during the pass (also the one it began with), the
  others still play once each; a newly added track joins the running pass. If repeat is switched off during playback,
  the running track counts towards the new pass.
* When a track ends by itself, the next one follows, never under MUSIK STOPP. An event song replaces player music like any music (priority as before);
  effects run on top. **Pause** is the operator's pause (`Mixer.user_paused`, in the snapshot `music.user_paused`), any new music cancels it.
* **MUSIK STOPP against a track that is just starting:** Every lock increments a sequence number. A playback notes this number at the gate (the check of the
  lock); immediately before the voice starts (and once more right after), `_start` checks lock and number. If MUSIK STOPP came
  in between (also lock and immediate unlock), nothing starts (423), a voice that has already started is ended immediately. The slow
  USB accesses (finding the stick under `/media`, checking the paths) run before the gate in the caller's thread, never on the sound worker; the worker only checks
  per track whether the stick is still mounted, and resolves the path (no ID3 reading: the panel shows title and artist from the file list,
  the snapshot gives the file name).

### USB stick as a source

If a stick is mounted (same detection as the USB import), Musik and Eisdisco offer "USB-Stick" as a source: the music files of the stick with
title and artist (ID3), search, a tap plays from that track. `POST /api/sound/player/play` `{"usb": {"volume", "paths": [relative], "shuffle"?,
"repeat"?}}` plays the files **directly from the stick**, without copying them (at most 500; paths outside the stick are discarded, only such paths: 400
`unsafe_path`; likewise 400 for a NUL character, invalid UTF-8, a path over 1024 bytes or a name over 255 bytes). Outside means: `..`, an
absolute path, a symlink to a file or a folder symlink that points out of the stick; this is checked on selecting and once more before every track
(the stick may have changed in the meantime). Only regular files are played, listed or read: FIFOs, devices and sockets
are skipped by the file list without opening them. A missing file is skipped; if the stick is gone, playback ends quietly (`sound.error:
"usb_gone"`, no crash). **Pause and then Play** resumes the same queue at the same place (same queue: same stick,
same paths, same shuffle; the panel sends it again). **Play after the end** of a USB queue (repeat off) or without
a source plays the USB queue again from the start, never the Eisdisco playlist. MUSIK STOPP and priority apply as with any music. "In die
Bibliothek" (into the library) takes over the files shown (operator). Playlists contain only library tracks. The ID3 reader reads at most 200 frame headers and
64 KB per file and stops as soon as title, artist and album are found (a prepared 16 MB tag thus costs under 50 ms).

### External devices

"Bluetooth / Handy" (Musik and Eisdisco) switches the source to external: the playlist disappears, the bar shows the external "Läuft gerade" (now playing)
(title and artist, if known) with the same controls (the volume is in the header bar), and below it is the Bluetooth box (see "Bluetooth").
Contract: `GET /api/sound/external` returns `{"source": "bluetooth"|null, "available": {"bluetooth"},
"now_playing": {"title", "artist"}|null, "controls": bool, "playing": bool, "bluetooth": <Bluetooth status>}`;
`POST /api/sound/external/{prev|playpause|next}` controls as long as `controls` is true, otherwise 501 `not_supported`; under MUSIK STOPP only pause
is allowed (otherwise 423 `locked`). A connected Bluetooth phone is the source (AVRCP delivers title, artist and control); without a phone
`source` is `null` and the buttons are off. (Spotify Connect directly on the Pi no longer exists: music from the phone comes via Bluetooth.)

### Song covers

A song's embedded picture is shown everywhere a song is shown (the player, the track list, the strip on the Spiel page, the Eismeister page, the
pregame). Without a picture a neutral music note shows; the square keeps its size, so nothing moves when the picture arrives.

- **Sources** (`sound/tags.py`, `sound/meta.py`, no library and no external tool): MP3 (ID3 `APIC`, v2.2 `PIC`), FLAC (`PICTURE` block), M4A (`covr` atom). The
  same bounded reading as the tags: at most 200 frame, block or atom headers, everything else is seeked past; one picture of at most **8 MB**
  (a larger one is skipped unread); compressed or encrypted frames are skipped; the type comes from the **magic bytes** (JPEG or PNG only), never from the
  declared mime type; every declared length is checked against the tag. OGG and WAV have no cover.
- **Storing** (`sound/library.py`, `make_cover`): scaled down once to at most **512 px** on the long side with Pillow (decoded within a pixel limit,
  JPEG at one eighth of its size at most; a bomb or broken picture is "no cover"; an opaque PNG becomes a JPEG, metadata is dropped). Pillow is a project dependency (`pyproject.toml`; wheels exist for arm64 with Python 3.11 and 3.13). Without it
  a picture is kept as it is up to 300 KB, otherwise dropped. Stored next to the sound as `<id>.cover.jpg` or `.png`; the index entry's `cover` is that
  extension, or `""` for a song without a picture. Deleting the sound deletes the cover; a changed file loses its cover and gets a new one.
- **When**: on upload, and for existing files in the low-priority background pass after the start (after the hashing; one file at a time, 50 ms rest between two,
  the index saved every second; a song without the `cover` key has not been looked at yet; it is never looked at twice). About 100 to 300 ms per song on a Pi,
  so 250 songs take one to two minutes in the background.
- **Serving**: `GET /api/sound/library/{id}/cover` (operator; `Cache-Control: private, max-age=86400`, `ETag`; 404 without a cover). The `sound.music` block of the status
  names the playing sound (`sound_id`, and `cover`: whether it has a picture); the library list and the tracks of a playlist carry `cover` as well.
  A trainer phone may read this route (and nothing else of the library besides its list); an unpaired viewer may not and shows the placeholder.
- **Backups and the music sync**: nothing extra. A backup with audio carries the files, and the picture is inside them; a restore stores each file through the
  upload and so derives the cover again. The music sync (`musicsync.py`) uploads files and needs nothing: the device derives the cover.

### Backups

Before every write of the board (every playlist, tile or event change, import, restore) the sound process copies the previous
`soundboard.json` to `<data>/backups/soundboard-<sequence number, 8 digits>-<UTC timestamp>.json` and keeps the last **20**. The order is the
sequence number (the next one is the largest existing plus 1), never the clock time: if the clock goes backwards (no NTP after start), the oldest
is still dropped and never the newest. The timestamp comes from a single clock reading. `GET /api/sound/backups`
(admin) lists them (`name`, `size`, `saved_at`), `POST /api/sound/backups/restore` `{"name"}` (admin) brings a state back (checked like any board;
the current state is itself backed up beforehand). Panel: Mehr, Sound, Ausgabe, "Sicherungen der Playlists" (More, Sound, Output, "Playlist backups").

### After a restart

The server keeps Eisdisco only in memory: after a restart the board shows the time of day again (idle), the panel opens the Modus (mode) page, and an
open Eisdisco page jumps back there. Playlists, library and volume stay stored. MUSIK STOPP stays across the
restart as before (the server owns the lock).

## Eisdisco

The **Eisdisco** (ice disco) mode (docs/SPEC.md 4.9) has a page of its own: top left "Beenden" (end; button with stop icon), the horn, the volume and the arena light are in the
header bar (left of the clock, on every page). From 760 px width two columns (issue #50): left (about 40 %) "Beenden", hints and the playback bar with the keys at the bottom left
(the bar always stays fully visible, the hint area above it scrolls on a low window); on the right the source with playlist choice (default: the playlist `eisdisco`),
the scrollable playlist with drag to sort and "Aus der Bibliothek" (from the library). Narrower than 760 px one column. Freier Lauf, Eiskunstlauf and Training have the same layout. No MUSIK STOPP button; Play/Pause here is a simple pause.

* **Board:** the time of day, score empty, no penalties, never the game clock. Without a synchronized clock: 0:00 and empty score. No game telegram and
  no automatic horn (period end, intermission or timeout end) reaches the board; the horn by hand works. A start of the game clock is rejected with 409
  (HTTP, also "toggle", and remote access).
* **Entering and leaving:** `POST /api/disco {"active": true}` sets a fresh game and switches Eisdisco on; `{"active": false}` leaves it. If the
  desired state is already there, the call changes nothing (leaving outside Eisdisco never resets a running game).
* **Playlist `eisdisco`:** tiles `disco-<12 hex of the sound ID>` (song, `music_bed: pause`, no `stop_at_faceoff`, 1.5 s fade-out). The older route
  `GET/PUT /api/sound/disco` `{"sound_ids", "shuffle"?, "repeat"?}` and `POST /api/sound/disco/play|pause|next` remains and runs via the player.

### Eiskunstlauf

The **Eiskunstlauf** (figure skating) mode (figure skating and skating school, docs/SPEC.md 4.9) is Eisdisco with `kind: "figure"`: no game time, only music, the board shows the time of day. Its page
`#figure` is the Eisdisco page with its own title and "Beenden". The playlist `eiskunstlauf` (name "Eiskunstlauf") behaves like `freierlauf`: always offered
(third in the list), no event may point to it, without a chosen source the player plays it as long as `disco: {active: true, kind: "figure"}` applies.

### Training

The **Training** mode (issue #29, docs/SPEC.md 4.9) is Eisdisco with `kind: "training"`: no game time, only music, the board shows the time of day. Its page `#training`
is the Eisdisco page with its own title, "Beenden" and "Trainer-Handy koppeln" (pair trainer phone). The playlist `training` (name "Training") behaves like `eiskunstlauf`: always
offered (fourth in the list), no event may point to it, without a chosen source the player plays it as long as `disco: {active: true, kind: "training"}` applies.
A **trainer phone** (role `trainer`, docs/SPEC.md 5.2) operates music and arena light from `/trainer`: player, volume, every playlist for playing, creating its own playlists,
changing and deleting them (only the ones it created itself, never the mode lists; at most 5 per phone, 20 for all trainer phones together, and always 20 of the 60 playlist slots kept free for the panel, docs/SPEC.md 5.2), uploading tracks. It can neither trigger nor release MUSIK STOPP; playing stays 423 under it.

**Remembering per mode:** The playlist and volume of each mode are remembered (`GET/PUT /api/mode-memory`, configuration section `mode_memory`, part of the backup) and restored at the next start
of the mode: the volume is set, the playlist only preselected. It never starts music and never cancels MUSIK STOPP.
If music is already playing (that of the old mode, warm-up music), the volume stays unchanged. The control names its mode (home page: none, nothing is remembered).
The light scene is also remembered, but only offered (docs/LIGHTS.md).

### Freier Lauf

The **Freier Lauf** (free skate; public session, docs/SPEC.md 4.9) mode is Eisdisco with `kind: "free"`: the same mechanism, without show and without light. Its page `#free` is the
Eisdisco page with its own title and "Beenden" (Play/Pause, playlist choice; volume and horn in the header bar; no MUSIK STOPP button, pause is a simple pause).

* **Playlist `freierlauf`** (name "Freier Lauf"): like `eisdisco` always offered (empty until it is changed for the first time) and editable on the Musik page like any playlist
  (create, rename, tracks, shuffle, repeat, delete). Own tiles `freierlauf-<12 hex of the sound ID>` (`origin: playlist:freierlauf`). No event
  may point to it (`PUT /events` rejects with 409 `bad_binding`, `normalize_board` clears such a binding without a notice).
* **Default source:** Without a chosen source (`POST /player/play` without `playlist_id`, `POST /disco/play`) the player plays the playlist `freierlauf` as long as the
  snapshot shows `disco: {active: true, kind: "free"}`, otherwise `eisdisco`. The page chooses `freierlauf` first and does not overwrite the playlist
  remembered on the Musik page.
* **Entering and leaving:** `POST /api/disco {"active": true, "kind": "free"}`; leaving as with Eisdisco (`{"active": false}`, the page stops the music).
  Switching between the kinds (changing `kind` while one is running) leaves the fresh game in place; the tile stops the music of the old page.

## Import from hockey-online

The admin page offers the import (Sounds > Weitere Werkzeuge) only when the StadionUhr is connected to hockey-online (`GET /api/ho/relay/status`
says `paired`); the API itself is unchanged.

`POST /api/sound/board/import` reads the export file (`format: "hockeyonline-soundboard"`, board `v` 1, 2 or 3, also the bare board).
The file contains **no sound files and no file names** (the sounds stay in the browser). Matching to the library is by **original file name**
(case does not matter, with or without extension); tried in turn are `track.fileName`, `track.name`, the tile label, the `soundId`.
Playlist songs (there Spotify links) become tiles "artist - title" and are matched with the same name comparison. Tip: name the files like the tile
or "artist - title.mp3" and upload first, then import. `dry_run: true` only shows the report.

| Hockey | Here |
|---|---|
| Tile: `look`/`color`, `icon`, `startMs`, `endMs`, `fadeInMs`, `fadeOutMs`, `gain`, `loop`, `kind`, `musicBed`, `stopAtFaceoff` | fields of the same name; game-situation look becomes the color (goal red, penalty orange, timeout blue, goalie teal, period indigo) |
| Playlist (`songs`, `shuffle`) | Playlist (`tile_ids`, `mode` `shuffle`/`cycle`); disabled songs are dropped |
| `chains` A/B: `goal`, `penalty`, `timeout` (A = home, B = guest) | `goal_home` etc.: the tile's playlist, otherwise a playlist with this one tile |
| Tile with preset `periodStart`, `periodEnd`, `intermission` | `period_start`, `period_end`, `intermission` |

Report: `matched` (tile, sound, by what), `unmatched` (`no_match`, `no_sound`, `builtin_horn`), `dropped` (hidden or unreadable tiles),
`notes` (not taken over: follow-up tile `steps`/`then`, "do not repeat"), `counts`. Built-in horns of hockey-online do not exist here.

## Bluetooth (optional)

The Pi is a **Bluetooth speaker** (A2DP sink) with the name **Stadion**: a phone connects and its music plays through the same
output into the arena. It is set up once with `./deploy/bluetooth.sh` (see [INSTALL.md](INSTALL.md)); pairing and connecting a phone: [CONNECTING.md](CONNECTING.md); everything is operated at the panel
(Musik, "Bluetooth / Handy"). Without the script, without `python3-dbus-next` or without an adapter, Bluetooth is simply off (`available: false` with a reason).
Not verified on hardware: the tests use a strict fake of BlueZ, see "What must be verified on the Pi".

**Structure**

* System: BlueZ (`bluetoothd`) with PipeWire/WirePlumber (`libspa-0.2-bluetooth`). `deploy/system/51-stadionuhr-bluetooth.lua` allows only the role
  `a2dp_sink` (no headset or call profiles), runs without a logged-in seat (`with-logind = false`, the service user only has linger) and turns the
  phone's stream into a playback stream on the default output (`bluez5.media-source-role = playback`: a sink input that `pactl` can control).
  `/etc/bluetooth/main.conf`: `Name = Stadion`, `Class = 0x240414` (audio/speaker), `DiscoverableTimeout`/`PairableTimeout = 120`,
  `AlwaysPairable = false`, `AutoEnable = true`. `config.txt` stays untouched: Bluetooth stays on UART0, the XP line on `/dev/serial0` (no `disable-bt`).
* Service: `sound/bluetooth.py` (control) and `sound/bluetooth_dbus.py` (BlueZ via **D-Bus with dbus-next**, an asyncio loop on its own
  thread `sound-bt-dbus`; no `bluetoothctl`). All BlueZ calls run on the thread `sound-bluetooth` with a time limit (5 s, connecting 20 s), the
  level (`pactl`) on `sound-bt-level`. The sound worker and the engine never call BlueZ or `pactl`: the worker only passes on the target level.
  API calls wait at most 1.5 s for the Bluetooth thread and then answer `{"ok": true, "pending": true}` (the action continues, the
  snapshot shows the result); connecting answers like that after 0.2 s, `busy` shows "Verbinde ..." (connecting ...). BlueZ signals (property changed, device new)
  wake the thread immediately; otherwise it polls every 10 s (connected or while pairing every second: title, play state, countdown).

**Pairing (only at the panel)**

* "Neues Handy koppeln" (pair new phone) makes the Pi visible and pairable for **2 minutes** (countdown, "Abbrechen" (cancel)); after that, after a successful
  pairing or after a restart it is invisible and not pairable again. Outside this window the agent rejects every request immediately.
* The app is the Bluetooth agent (capability `DisplayYesNo`): a phone gets **numeric comparison**. In a dialog the panel shows the phone's name and the six digits that the phone
  also shows, with **Annehmen/Ablehnen** (accept/reject); on the phone only tap "Pair", type nothing. If the phone cannot show a number ("just works"), the panel only asks
  Accept/Reject. A request that nobody answers for 30 s is rejected; if the phone cancels, the dialog closes. PIN pairing (old devices) does not exist.
  The dialog appears on every page of the panel, once.
* An accepted and paired phone becomes **trusted**: it reconnects by itself later, and from the panel with
  "Verbinden" (connect).

**Known devices**

* The list shows every paired phone with name, "Verbunden" (connected) or "Zuletzt <date time>" (last) (or "Noch nie verbunden" (never connected)), connected ones first, then
  the most recently connected. The app remembers "last connected" in `data/bluetooth.json` (written only on a change; at most 50 devices, a currently paired one always stays in the list, only old history is trimmed); BlueZ
  is the truth about the pairings.
* **Connect** (from the Pi): only one phone at a time; another connected one is disconnected first. **Disconnect**. **Remove** (with confirmation prompt):
  deletes the pairing in BlueZ and the entry; the phone has to be paired again afterwards.
* Rights: everything for **operators**, also Remove (operator: removing at the display is allowed; the panel asks first). Viewers get 401.

**Sound: external music layer**

* The phone's stream follows the **master and music volume** (target = master x music) and the rules of external music: **muted on MUSIK STOPP**
  (immediately, without ramp, on the level thread, never behind a slow BlueZ call), muted while the game clock runs and as long as own music or
  an effect with `music_bed: pause` runs, at `duck_level` under effects with `duck`; otherwise full music volume. Ramp 1.5 s in 5 % steps;
  a new stream (phone reconnected) is picked up within 2 s, while with MUSIK STOPP within 0.5 s and muted immediately. The lock is read immediately before
  every `pactl`. A new stream gets the current target immediately (no ramp from an old level); every 2 s (one `pactl list`, as long as a phone is connected;
  without a phone no `pactl`) the level is set anew on every stream, so that the phone's volume keys do not change the arena.
* **MUSIK STOPP** additionally sends AVRCP **Pause** to the phone; **MUSIK START** (with `resume`, default) sends **Play** if MUSIK STOPP had
  paused it. If MUSIK STOPP fails in the sound process (no acknowledgement within 0.35 s), the server mutes the
  Bluetooth stream with `pactl` (it is outside the process group); the new, locked sound process keeps it muted.
* **One music source at a time:** If the player starts its own music (playlist, USB, Next/Back), the phone gets AVRCP **Pause** (and is muted anyway
  as long as own music runs). Event songs and effects do not pause the phone, they only mute or lower it (afterwards it comes back
  by itself). If the phone plays while own music runs, it stays muted until the own music ends: own music has priority.
* Control (AVRCP): Back, Play/Pause, Forward via the bar; title and artist from `org.bluez.MediaPlayer1` (`Track`), the play state
  (`Status`) as `bluetooth.playing` in the snapshot. If the phone has no AVRCP player, "Steuerung am Handy" (control on the phone) is shown and the buttons are off.

**Troubleshooting**

| Panel shows | Cause, remedy |
|---|---|
| "Nicht eingerichtet" (not set up) | `deploy/bluetooth.sh` never ran (the sound process then has no Bluetooth connection at all) |
| "python3-dbus-next fehlt" (missing) | `sudo apt install python3-dbus-next`; the venv uses the system packages (`--system-site-packages`) |
| "Der Bluetooth-Dienst (BlueZ) antwortet nicht" (the Bluetooth service (BlueZ) does not respond) | `systemctl status bluetooth`; service user not in the group `bluetooth` (D-Bus rule of BlueZ): `groups`, then restart the service; the app retries every minute |
| "Kein Bluetooth-Adapter gefunden" (no Bluetooth adapter found) | `rfkill list` (blocked: `sudo rfkill unblock bluetooth`), `bluetoothctl list`; `dtoverlay=disable-bt` in `config.txt` turns it off |
| Phone does not find "Stadion" | Pairing started at the panel? Visible for only 2 minutes. Another agent (desktop Bluetooth applet) can intercept requests: the app registers as default agent, an applet started later overrides that |
| Connected, but no sound | Does `pactl list sink-inputs` show a stream with `api.bluez5.*`? Otherwise check the WirePlumber rule (`systemctl --user restart wireplumber`), `bluez5.media-source-role`; game clock runs or own music plays (then the phone is deliberately muted); MUSIK STOPP active |
| Name is "raspberrypi" | the app sets the name (alias) at start; `main.conf` `Name` only applies without an alias |

## Isolation: the sound never holds up the scoreboard

Nothing in the sound (a regex, a large JSON, a hanging mpv IPC, a hanging player, a slow SD card, a `systemctl restart`) may hold up the
asyncio loop that sends the telegrams or hold the GIL of the server process. That is why the whole soundboard service runs in its
**own operating-system process**:

```
Server process (uvicorn, engine, telegrams)           Sound process (python -m stadionuhr.sound.daemon)
  sound/client.py  -- Unix socket pair, frames -->      sound/daemon.py
   - Engine listener: snapshot into a deque              - Reader: snapshot -> EventDetector (immediately, in order)
   - Write thread: JSON, send                            - Ping immediately; MUSIK STOPP/START: one lock thread;
   - Read thread: replies, sound snapshot                  operator commands: one operator thread; admin: pool (4)
   - Watchdog: ping, restart, kill process group         - SoundService: worker, mixer, mpv (one process group), Bluetooth,
   - MUSIK STOPP: sole owner (mutex,                       board/library (JSON only here), rules
     sequence number, sound-lock.json on own thread)     - Pusher: sound snapshot on change (at most every 0.1 s)
  api_sound.py: thin requests
```

* **Start**: the server starts the process with the lifespan (`subprocess`, own session and thus own process group, one end of a
  `socketpair` as `--fd`). The sound process imports the service; the server imports only `sound/client.py`, `sound/proto.py`, `sound/errors.py`.
* **Wire** (`sound/proto.py`): frames of a 12-byte header (length of JSON, length of binary part, number of file descriptors), JSON header, binary part;
  file descriptors (uploads) as `SCM_RIGHTS`. Both sides read with upper limits (server: header 256 KB, binary part 32 MB); more is a
  protocol error and ends the process (restart).
* **Engine snapshots**: the listener appends the **complete** snapshot to a bounded deque (64) and returns: no lock, no I/O,
  no JSON in the asyncio loop. A write thread serializes and sends. If the deque is full (sound process not reading), the oldest
  is dropped and the next one carries `resync`: the detector then takes it as a new baseline and keeps only the fade-outs (`clock_start`,
  `intermission_end`), instead of guessing. In the sound process the detector runs on **every** snapshot immediately on arrival; only events go to
  the worker. How late the worker is thus changes nothing about what is detected (a new penalty that the worker only sees 2 s later
  plays anyway).
* **`snapshot()`** (in `engine.state()`, `GET /api/sound/status`): the `sound` block last sent by the sound process, without lock and without
  a request; `locked` is always the server's state (the value in the block sent is ignored). As long as no process answers:
  `available: false`, `error: "starting"` or `"restarting"` respectively.
* **Operator commands first**: in the sound process `play`, `play_event`, `stop`, `volume`, `test_tone` (and `status`) run on **a dedicated
  operator thread**, MUSIK STOPP/START on the lock thread, everything else (uploads, board, settings, Bluetooth management, USB, preview) in the
  admin pool (4 threads). Four slow admin requests thus delay neither `play` nor `stop` nor MUSIK STOPP.
* **Deadline instead of later**: every request carries a deadline (`dl`, `time.monotonic`, the same clock in both processes) shortly before its time limit
  (0.1 s before, for short time limits a quarter of it). The write thread no longer sends an expired request, the sound process
  discards one that has expired when its thread starts, and the sound worker begins no action after the deadline. A request that was answered with
  **503** thus **never starts later** (for example a `play` that waited behind a hanging process). A command thus never begins after its deadline; one that began in the last 0.1 s before it, however, may still run to the end after the 503. Commands about the lock
  have no deadline.
* **API calls**: request/response with a time limit (2 s, then **503 `busy`**; uploads 300 s, board 10 s, devices 6 s). Small bodies are checked
  by the server (pydantic). **Board JSON is parsed only by the sound process**: the server reads the body streamed with a hard limit (413 as soon as 2 MB
  are exceeded, nothing read in full before) and passes the bytes on. There: `json.loads` (C) and an iterative depth check (64 levels),
  linear; errors are 422 `bad_board` (2 MB of hostile JSON in about 10 ms). Uploads are still parsed by the server (role before the body, limit while
  reading, `upload.py`) and it passes the open files on as descriptors (nothing is copied). Responses come back as finished JSON and
  go unchanged into the HTTP response; the server parses no board and no library list.
* **Watchdog**: ping every 0.5 s; no answer for 2 s (or no `hello` within 15 s after start), process ended, connection gone, or worker
  in one step for 15 s: the **whole process group** is ended with SIGKILL (the mpv voices are in the same group and fall silent with it) and
  a new process is started, the first immediately, further ones within a minute with 0.5, 1, 2, 4, 8 s spacing. None of this runs in the
  asyncio loop. A new process starts with the server's lock state (`--locked`, `--seq`) and gets the current one after `hello`.
* **Shutdown** (`close()` in the lifespan): the server closes only the send direction of the socket (`shutdown`; never blocks and wakes a
  write thread stuck in a full socket), waits 1 s for the process to end and then kills the whole process group; `close()` returns in
  any case after at most about 2 s (budget: up to 2 s, `CLOSE_BUDGET_S`; even if the process is reading nothing at the moment and a 3 MB frame is half sent).
* **End of the sound process** (connection gone, so also when the server crashes, or a fatal error): it sends all other processes of its
  group (the mpv voices) SIGTERM, after 0.3 s SIGKILL, then closes the service (at most 0.6 s) and ends. No mpv voice survives it, even
  without systemd.
* **In the sound process** as before: a worker thread owns the mixer and does the running mpv IPC (IPC time limit 0.3 s per call, lock per
  voice); Bluetooth on its own threads (`sound-bluetooth`, `sound-bt-level`); board, rotation and library with their own small locks. A failing
  automatic event does not cost the others of the same snapshot; without a player automatic events are not even attempted.
* **Direct mode** (tests only): `create_app(..., sound=SoundService(...))` drives the same service in the server process via `LocalSound`
  (the same request table `SoundService.handle`).

* **Deliberate behavior changes** compared with the version in the server process: board bodies (`PUT /api/sound/board`, `POST /api/sound/board/import`)
  must be **UTF-8** (optionally with BOM); other encodings are 422 `bad_board`. `dry_run` on import must be a real JSON boolean
  (`true`/`false`; `"true"`, `1` or `null` are 422). Both are intended.

Measured in `tests/test_sound_process.py` and `tests/test_sound_lock.py` (real sound process, fake player, laptop): the asyncio loop with the real `Engine.run`
has at most about 1 ms gap (limit in the test 20 ms) while the sound process computes 1 s of pure Python, rejects 2 MB of hostile JSON, all
voices hang and the process afterwards stands completely still (SIGSTOP); MUSIK STOPP with a hanging voice: silent after about 150 ms (the hanging one
killed, the others silent after 1 ms); MUSIK STOPP with a hanging process: response and dead process group after about 0.35 s, new process locked;
slow saving (2 s): silent after 1 ms. `tests/test_sound_isolation.py` measures the same properties for the threads in the sound process.

## Costs and logs

No log per request or per tick. One line per state change: MUSIK STOPP on/off (with the number of muted and killed voices),
pairing window open/closed, player error (once), jump of the game state, lost snapshots (`resync`), start and restart of the
sound process (with reason). The sound process writes to stderr (journald of the unit). Background:
The watchdog sends a ping every 0.5 s over the local socket (2 small frames per second, no file, no network); every engine snapshot (every
0.2 s and on change) goes once over the socket; the pusher sends the `sound` block only on change, at most 10 times per second (only while
music runs, the positions change). The second process costs memory (see below). Further:
The worker ticks (50 ms) only while a sound runs, a stoppage timer runs or a song is waiting; without work it ends after 5 s and restarts at the next
change. Without a phone and without sound, the sound costs
only one comparison per game-state snapshot (unchanged snapshots do not wake the worker).
`mpv` is started per sound and ended afterwards; `pactl` calls only with a connected phone (see Bluetooth).
Bluetooth: without a connected phone one D-Bus call (`GetManagedObjects`) per 10 s, otherwise only on BlueZ signals; connected one per second and one
`pactl list` per 2 s. One log line per event (pairing on/off, request, connected/disconnected, removed), none per query.

## What must be verified on the Pi (not in the tests; not verified on hardware)

The tests run without `mpv`, `pactl`, `systemctl` and network (strict fakes). To check on the Pi 4:

1. `mpv` plays through the USB device (`--audio-device=pipewire/<sink>` and `alsa/...`), the service reaches PipeWire via `XDG_RUNTIME_DIR=/run/user/<uid>` (linger!);
   `systemctl cat stadionuhr.service` shows the numeric UID (not `0`, not `__UID__`).
2. Test tone audible; volume and fade curves without crackling (volume is set every 50 ms); excerpt `--start`/`--end` and `--loop-file` together (does it repeat from `start_ms`?).
3. MUSIK STOPP: time until silence with the real device (the sink's buffer latency adds to it); whether the sound process's acknowledgement under load (two sounds, a
   board upload) reliably stays under 0.35 s (otherwise the process is killed unnecessarily: it is silent anyway, the held music is then gone and the Bluetooth stream muted).
8. Sound process: memory (RSS) of the second Python process on the Pi 4 (on the laptop, x86-64, Python 3.13: about 21 MB RSS, of which 11 MB anonymous), start time until `hello` from the SD card (limit
   15 s), restart after `kill -9` while music runs (mpv falls silent with the process group), `systemctl stop stadionuhr` ends both processes.
4. CPU load with two sounds plus ducking, start latency of a goal (mpv start on the Pi) until the sound; if needed measure latency and decide whether effects have to be preloaded.
6. USB stick: mount point under `/media/<user>/<name>` (desktop automount) or Lite without automount (then `/media/*` is empty; see open decisions).
7. Upload of large files (50 MB) over WLAN from the phone, memory use of the service meanwhile.
9. Bluetooth (the tests use a strict fake of BlueZ and a private D-Bus, never the real adapter): pairing with iPhone and Android
   (numeric comparison: does the dialog appear, do the digits match, does the phone connect after "Annehmen" and later by itself?), "just works" devices;
   whether the stream appears in `pactl --format=json list sink-inputs` with `api.bluez5.*`/`device.api = bluez5` (otherwise level and MUSIK STOPP only take effect
   via AVRCP pause); time from MUSIK STOPP to silence over Bluetooth; latency and codec (SBC/AAC, `pactl list cards`), dropouts with WLAN and Bluetooth
   at the same time (one radio chip); AVRCP title and control per phone (iOS usually delivers `Track` only after Play); range in the arena; behavior with a
   desktop Bluetooth applet (second agent); `bluetoothd` after restart (visibility off, name Stadion).

## Open decisions

* Pi OS Lite does not mount USB sticks by itself: `udisks2`/`usbmount` or a mount hint in the installation is needed.
* The `stoppage` track starts `stoppage_delay_s` (default 3 s, 0 to 30) after the clock stops; if the clock starts earlier, nothing starts playing. A goal song still running then is
  not replaced (decided, see "Event songs are not cut off").
* "Goal of the other team" is read narrowly: only a goal cuts off, and only a song of an event of the other team (goal, penalty, timeout). A shorthanded goal
  during the own penalty song therefore waits; wanted differently?
* A follow-up sound of a tile (hockey-online `steps`: siren, then goal song) does not exist here yet; workaround today: two tiles, the siren as an effect with `music_bed: none`, the goal song in the playlist.
