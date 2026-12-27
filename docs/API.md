English | [Deutsch](API.de.md)

# StadionUhr API for scripts and Claude (super admin)

With an **API token** the operator controls the StadionUhr from their own computer on the rink network: no touch panel,
no SSH, no PIN entry on every call. A token operates and configures the rink like the admin (upload and play songs,
playlists and event music, lights, game modes, backup and restore without secrets). It applies to the single request
only and needs no cookies. It never changes or reads credentials (see below).

* **Create a token:** panel, Mehr (more) > Admin (PIN) > **API-Zugriff** (API access) > enter a name > Erstellen
  (create). The token (`su_...`, 256 bits of randomness) is shown **exactly once**: copy it immediately. The StadionUhr
  stores only a salted hash; a lost token cannot be shown again, only revoked and recreated.
* **Revoke:** on the same page, takes effect at once. The list shows for each token when it was created and last used.
* **Use:** send the header `Authorization: Bearer <token>` with every request. Tokens in the URL (`?token=...`) are
  rejected (400) so they never end up in logs or the browser history, also in upper or lower case and
  percent-encoded (`su%5F...`, `SU%5f...`, `su%255F...`); in the log these forms are masked to `su_***` as well.
* **Security:** treat it like a password. Do not put it in chats, tickets or files in git; keep it in an environment
  variable or a password manager on your computer. A wrong token gives 401; after 10 failed attempts in 60 s the
  address is blocked for 60 s (429). Tokens appear in no log (they are masked to `su_***`). Every write request with a
  token writes one log line `api write <method> <path> token=<name> status=<code>`, without content.
* **Credentials only with the PIN:** everything that concerns security works only from the admin area unlocked with
  the PIN (cookie), never with a token (403): unlocking the admin area, changing the PIN (which also needs the current
  PIN), creating and revoking tokens, pairing phones (pairing link and QR code), creating or disabling the emergency
  sheet, changing the address in the pairing link (`public_url`) and revoking pairings, downloading a backup with
  secrets (`secrets=1`) and restoring secrets. A restore with a token never takes over the PIN, tokens, paired devices
  or `public_url` from the file, whatever it contains; it keeps the current ones. Everything else works with the token.
* The panel itself (touch screen, paired phones, cookies) works unchanged.

## Getting started as the operator

```sh
# 1. Create a token in the panel (Admin > API-Zugriff), then on your computer:
export STADIONUHR_URL=http://192.168.1.50:8080      # the address from Admin > System
export STADIONUHR_TOKEN=su_...                        # the copied token

# 2. Everything at a glance: game state, settings, modes, sound, lights, tokens
curl -s -H "Authorization: Bearer $STADIONUHR_TOKEN" $STADIONUHR_URL/api/admin/state

# 3. Upload a song
curl -s -H "Authorization: Bearer $STADIONUHR_TOKEN" -F "files=@Einlauf.mp3" $STADIONUHR_URL/api/sound/library/upload

# 4. Download a backup
curl -s -H "Authorization: Bearer $STADIONUHR_TOKEN" -o backup.zip $STADIONUHR_URL/api/backup
```

### Command line `stadionuhr-api`

Ships in the package (standard library only), reads `STADIONUHR_URL` and `STADIONUHR_TOKEN` from the environment and
prints JSON. Without installing: `python -m stadionuhr.apiclient ...` in the repository.

```sh
stadionuhr-api state
stadionuhr-api songs list
stadionuhr-api songs upload Einlauf.mp3 Torhymne.mp3
stadionuhr-api songs play song            # a tile ID, or a sound ID (32 hex characters)
stadionuhr-api songs stop
stadionuhr-api playlist list
stadionuhr-api playlist set tor-heim --add-sounds <sound-id> --shuffle on
stadionuhr-api playlist play einlauf
stadionuhr-api event set goal_home tor-heim --auto on
stadionuhr-api lights get
stadionuhr-api lights set '{"auto": true, "times": {"celebration_s": 12}}'
stadionuhr-api presets list
stadionuhr-api music sync musik.json      # songs, playlists, start points, events from one settings file (below)
stadionuhr-api music sync musik.json --dry-run   # the same plan, nothing is changed
stadionuhr-api backup                     # stadionuhr-backup.zip; --media includes all audio files
stadionuhr-api restore stadionuhr-backup.zip
stadionuhr-api call GET /api/sound/status # any other endpoint
```

Exit code 0 on success, 1 on an HTTP error (`HTTP <code>: <detail>` on stderr), 2 when the URL or token is missing, a settings file is not usable or
contains characters that are not allowed in a request (fixed message, the value is never printed), 3 when `music sync` refuses to change the device. The client does not
follow redirects (3xx), so the token never reaches another host; they end as an HTTP error.
It ignores the proxy variables of the environment (`http_proxy`, `all_proxy` ...): the request goes directly to
`STADIONUHR_URL`, the token never travels through a proxy.

### Music sync (`stadionuhr-api music sync`)

Puts the whole music of a club on the device from one settings file (JSON) and sends only what is new or changed. Run it from
any computer that reaches the device; the songs stay on that computer's disk and never go into a repository.

```sh
export STADIONUHR_URL=http://192.168.1.20:8080 STADIONUHR_TOKEN=su_...
stadionuhr-api music sync /path/to/Settings/musik.json --dry-run     # read the plan first
stadionuhr-api music sync /path/to/Settings/musik.json
```

The settings file:

| Key | Meaning |
|---|---|
| `ziel_lautheit` | target loudness in LUFS (optional) |
| `listen` | `[{name, spielstart, reihenfolge, stopp_beim_bully, gruppe?}]`: a playlist each. The order of the list is the order the pickers show (`rank` on the board); `gruppe` (`Spiel`, `Eisdisco`, `Weitere` or `Eigene`, optional, default `Eigene`) is its heading there (docs/SOUND.md "Playlist picker"). `spielstart` true: its songs start at their `spielstart_s` (and end at `ende_s`), otherwise at 0. `reihenfolge`: `fest` (cycle) or `zufall` (shuffle). `stopp_beim_bully`: the song fades at the faceoff (`stop_at_faceoff`). The names `Eisdisco` and `Freier Lauf` are the app's own lists (ids `eisdisco`, `freierlauf`); the list `Effekte` makes effect tiles (horns, sirens), not songs |
| `songs` | `[{id, datei, titel, spielstart_s, ende_s, laenge_s, lautheit, listen: [names]}]`. `datei` is relative to the folder above the settings file. A song in several playlists gets one tile per playlist (each with its own start point) but is sent once |
| `ereignisse` | `{event name: {liste, automatisch, verzoegerung_s?, nachwuchs_liste?}}`. Names: Tor Heim, Tor Gast, Strafe Heim, Strafe Gast, Unterbrechung, Pause (also Auszeit Heim, Auszeit Gast, Drittelbeginn, Drittelende). `verzoegerung_s` (0 to 30) belongs to Unterbrechung only: it sets the sound setting `stoppage_delay_s` (the pause before the stoppage music starts); other events refuse it; when it is missing the setting is left alone. `nachwuchs_liste` (issue #425) is the list a youth game plays at that event instead of `liste` (board field `youth_playlist_id`, see docs/SOUND.md); it must name a list of the file (not Eisdisco, Freier Lauf or Effekte), else the file is refused, and a missing one clears it on the device. `Spielende Sieg` and `Spielende Niederlage` have no counterpart on the board yet: they are reported as "not applied" |

What it does, in this order:

1. **Checks the whole file** before anything is sent and lists every problem at once (exit code 2): a missing file or song file,
   a start behind the end or behind the song's length, an unknown playlist or event, a duplicate id, a `verzoegerung_s` outside
   Unterbrechung.
2. **Recognises songs by their content**, not by name: the device keeps a SHA-256 per library sound (`sha256` in
   `GET /api/sound/library`). A song that is already on the device, whoever uploaded it and under whatever name, is reused;
   two songs of the file with the same content are sent once. The device hashes files from before this feature in the
   background after its start; the sync waits for that as long as it makes progress (and shows how far it is), gives up after
   60 seconds without progress, and refuses rather than guess. An entry whose file is gone from the device (`file_missing` in the
   listing) cannot be hashed and is skipped with a warning.
3. **Refuses** (exit code 3, nothing changed) while the game clock runs or a game is on the board, when the free space does not
   cover the files plus the 500 MB the device keeps free, when a board or library limit would be exceeded, or when a start or end
   point would be refused by the device. A `--dry-run` prints the same plan in any case and says what a real run would refuse.
4. **Uploads** only the missing songs, one file per request (file name `ms-<title>.<ext>`), with progress. Before every file it
   checks the board again: when the clock starts or a game appears, the upload stops (exit code 3) and the next run continues.
   Every song the device took is written into the ownership record at once, so an interrupted run leaves a harmless library with
   some songs already in; the next run sees them by content and sends the rest.
5. **Writes the board once** (`PUT /api/sound/board`, so the automatic copy in `<data>/backups` holds the state before), sets
   `stoppage_delay_s` when the file has a different value, then removes the songs of the file that are gone.
6. Prints a short summary. A second run without changes sends nothing (`no changes`).

What the sync owns is an explicit record on the device (`GET` and `PUT /api/sound/sync-record`, admin; the file
`<data>/music-sync.json`): the ids of the tiles, playlists and library sounds the sync made. Only recorded items are ever changed
or removed, never a guess from a name or an id prefix. Songs, tiles and playlists that disappeared from the file are removed;
everything else (other tiles, lists, sounds, events, a tile the editor made in a synced list, a hand upload named `ms-...`, a tile id
`ms-...`) is never changed or removed. A device without a record owns nothing: a tile or list that matches the settings exactly
is adopted into the record, anything else with an id the sync wants is the owner's and the sync takes the next free id
(`...-2`); sounds are never adopted, so a hand upload with the same content is reused but stays yours. In a list the owner's tiles
come first, in their order, and the synced tiles after them; the app's own lists (Eisdisco, Freier Lauf) keep their name, mode and
repeat setting. A list whose id is exactly one the sync plans (a restored backup, a lost record) is adopted with the owner's tiles in
it: they stay, untouched, in their place (behind the synced ones when they were behind them). The record is part of a backup; a
restore brings back the record of the backup, and a backup without one (made before it existed) leaves the device owning nothing, so
a stale record can never name the owner's content in the restored board.

One sync at a time: before it changes anything the run takes a lease in the record (`lease` with an expiry in device time, five
minutes, refreshed by every write and while it waits for the hashes, given back at the end). A second run, and every other write to
the record, is refused (409 `locked`) until the lease is back or has expired; a crashed run therefore blocks for at most five
minutes. A lease that ends more than ten minutes from now is stale (the clock went back after a power cut). A run whose lease is gone (a restore with
the record replaced it) stops at its next write with a clear message and writes nothing over the restored board (409 `lease_lost`).
The sync removes only sounds its record names: a crash can leave at most one unrecorded copy of a song, and it stays, like every sound
the owner uploaded.
Loudness: `lautheit` and `ziel_lautheit` give the tile gain, which can only lower the volume. mpv applies its volume cubed, so the
gain for a song that is `d` dB too loud is `10 ** (-d / 60)`. The token is only read from the environment and never printed.

### With Claude

Claude (Claude Code on your own computer on the rink network) needs only the two environment variables in its shell and
this file. Example task: *"Read docs/API.md. STADIONUHR_URL and STADIONUHR_TOKEN are set. Upload the MP3s from
~/Musik/Einlauf, create a playlist Einlauf and bind it to period_start."* Claude then uses `stadionuhr-api`
or `curl` with `-H "Authorization: Bearer $STADIONUHR_TOKEN"`. Never copy the token itself into the chat: Claude reads it
from the environment. For a task of limited duration, create a separate token and revoke it afterwards.

The complete, machine-readable reference: `GET /openapi.json` (with a token) and the Swagger page `/docs` (in the browser
with the admin area unlocked; the page loads Swagger UI from the internet, without internet it stays empty, `openapi.json`
still works). For spectators on the rink network `/docs`, `/redoc` and `/openapi.json` are blocked (401).

## Endpoint reference

Roles: *public* (anyone on the LAN), *trainer* (a phone paired with the trainer QR, issue #29: only the routes marked
*trainer* below, everything else, public routes included, is 403 `trainer_forbidden`), *operator* (panel, paired phone),
*admin* (PIN-unlocked admin area or an API token),
*admin session* (the PIN-unlocked admin area only). A token operates and configures the rink, but it never changes or
reads security credentials: every *admin session* route answers 403 to a token. These are `POST /api/admin/unlock`
(a request with a token never opens an admin session), `POST /api/admin/pin`, `POST /api/admin/tokens`,
`DELETE /api/admin/tokens/{id}`, `GET /api/remote`, `GET /api/remote/qr.svg`, `POST /api/remote/revoke`,
`POST /api/override` and `POST /api/override/disable` (the emergency sheet pairs devices),
`GET`/`POST /api/eismeister/link` and `POST /api/eismeister/link/revoke` (the permanent Eismeister link, issue #66),
`POST /api/eismeister/pairing` (a one-time operator pairing QR),
`POST /api/system/net/static`, `/dhcp`, `/reset` and `/revert` (the Pi's own address),
`POST /api/config` when it changes `public_url` (the host of the pairing link), and `GET /api/backup` /
`POST /api/restore` with `secrets=1`. A query string carrying a token (by name, or a value shaped like a token in any
case, percent-encoded at any depth) is 400. Errors are JSON
`{"detail": ...}`; the sound, light and backup routes answer `{"detail": {"code": "...", "message": "<German text>"}}`.

### Tokens and overview

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/admin/tokens` | admin | `[{id, name, created_at, last_used_at}]`, never a token or hash |
| POST | `/api/admin/tokens` | admin session (PIN), not a token | `{name}` (1 to 40 chars) → `{id, name, created_at, last_used_at, token}`; the only time the token is shown. At most 20 tokens (409) |
| DELETE | `/api/admin/tokens/{id}` | admin session (PIN), not a token | revoke, 404 if unknown |
| POST | `/api/admin/pin` | admin session (PIN), not a token | `{current, new, repeat?}`: `new` 4 to 8 digits, `repeat` (optional) must equal `new` (422); a wrong `current` is 403 and counts towards the unlock lockout (5 in 30 s, then 429); every other admin session is closed; one audit log line with the client address, never a PIN |
| GET | `/api/system/net` | admin | `{interface, type, connection, method, address, prefix, gateway, dns, pending, last, available, error, simulated, rollback_s}`; `pending.state`: applying, applied, stuck (the old settings did not come back), then once failed, confirmed, expired, reverted or reset; `last`: the latest finished change (matched by `id`) |
| POST | `/api/system/net/static` | admin session (PIN), not a token | `{keep: true}` (pin the current DHCP lease) or `{address, prefix, gateway, dns: [..]}` (private IPv4, prefix 8 to 30, gateway in the subnet, 1 to 3 DNS) → 202 `{id, token, kind, address, deadline, rollback_s, confirm_urls, same_origin}`; rolled back after `rollback_s` (90) unless confirmed; 409 `pending` while a change waits or is stuck; 409 `clock_running` while the game clock runs |
| POST | `/api/system/net/dhcp` | admin session (PIN), not a token | back to DHCP, same 202 answer and rollback; 409 `clock_running` |
| POST | `/api/system/net/reset` | admin session (PIN), not a token | "Zurück zu DHCP" (back to DHCP) while a change is pending or stuck: DHCP at once, no timer → `{reset, up}`; 410 `not_pending` otherwise; 409 `clock_running` |
| POST | `/api/system/net/revert` | admin session (PIN), not a token | "Rückgängig" (undo): restore the old settings now (pending or stuck) → `{rolled_back, fallback?}`; `fallback: "dhcp"` when the saved settings were unreadable; 502 `restore_failed` when NetworkManager refused (the settings were NOT restored) |
| POST | `/api/system/net/confirm` | public, one-time token | body: the token (text/plain or `{token}`), at most 512 bytes (413 `too_large`), 60 requests per minute and client address (429 `too_many`); never from the Pi itself (403 `self_confirm`: loopback or one of its own addresses); a static change counts only when the request reaches the new address (409 `wrong_address`); the gateway must answer (409 `gateway_unreachable`); 410 after the deadline, or with the real error of a failed change; a second confirm of a kept change answers 200 again; answers with `Access-Control-Allow-Origin: *` |
| GET | `/net-keep` | public | the page a phone opens from the touch panel's QR code (`/net-keep#<token>`): sends the token from the fragment |
| GET | `/api/remote`, `/api/remote/qr.svg` | admin session (PIN), not a token | the one-time pairing link (`{url, expires_at, devices}`) and its QR code |
| POST | `/api/remote/revoke` | admin session (PIN), not a token | `{id}` revokes one paired device, `{}` all |
| GET | `/api/admin/state` | admin | `{state, config, custom_presets, presets, devices, tokens, sound, lights: {status, config}}` |
| GET | `/api/session` | public, trainer | `{role, ...}`; with a token `role` is `admin`; a trainer gets `role: "trainer"` and `own_playlists` |
| GET | `/openapi.json`, `/docs`, `/redoc` | admin | the generated reference; declares the `bearerAuth` scheme |

### Game

All game routes of the panel take the token too, for example `GET /api/state` (public), `POST /api/clock/start`,
`/api/clock/stop`, `/api/score` `{team: "home"|"guest", delta}`, `/api/penalty/add`, `/api/preset` `{key}`,
`/api/period/next`, `/api/reset`. See `/openapi.json` for bodies.

#### The question before a game is replaced

A request that would replace a game is answered 409 until it names that game (#442, [SPEC.md](SPEC.md)):
`{"detail": {"code": "stored_game"|"game_begun", "message": "...", "confirm": "stored:0f3a..."|"game:17", "game": {...}}}`. Show `game`
(fields as in `GET /api/game/saved`), ask, and send the same request again with `confirm` in its JSON body. A `confirm` that names another
game than the one at stake now is answered 409 again; two names are joined with a comma. Nothing changes with a 409.

* `game_begun`: a game that has begun is on the board. `/api/preset` (without `keep` or `midgame`), `/api/reset`, `/api/disco` with `active: true`,
  `/api/game/restore`. The state carries its name as `game_token` (`null`: none), so a client that asks first can send it at once.
* `shootout_open` (Celtics Cup, #394): a tied knockout game of U13, U20 or U15 ended without its shootout (also after "Spiel beenden", and
  from its save while the board shows nothing begun after a restart or a power cut) and this request would leave it: every route that
  takes the board (`/api/reset`, `/api/preset`, `/api/disco` and the like; `/api/cup/load` asks the same in its own words, below). It comes
  before `game_begun`; `confirm` is `shootout:<game number>`, and once answered that game is not asked about again. A group game, the U11,
  a game the shootout decided and an unfinished shootout (`game_begun`) do not ask.
* `stored_game`: an unfinished game is offered for "Spiel fortsetzen" (also the replaced one, "Vorheriges Spiel fortsetzen") and the next game would
  take its place. `/api/pregame/start`,
  `/api/pregame/pause` (in the automatic warm-up), `/api/pregame/begin`, `/api/clock` with a time, `/api/clock/start`, `/api/clock/toggle`,
  `/api/period`, `/api/period/next`, `/api/period/end`, `/api/intermission`, `/api/game/end`, `/api/game/overtime`, `/api/game/shootout`. Only while
  nothing has happened on the board, and one answer counts for one next game. `GET /api/game/saved` has the name as `confirm`; `/api/eisplan/adopt`, `/api/preset` and `/api/reset` take it too, then
  "Spiel beginnen" asks nothing more.

With nothing at stake every route works as before, without `confirm`. A route that asks in a dialog of its own reads the offered game and its
`confirm` in the process with `GameGuard.question()` (`stadionuhr/gameguard.py`), which never answers 409 and changes nothing.

`POST /api/period/undo-end` reopens the period that just ended: the final after a period end (`final_reason` `period_end`; 409 after
"Spiel beenden", a shootout, a sudden-death goal or an abort) or, since #378, the break after a middle period's end (409 in a break inside a
period and while a period runs). The clock stays stopped. An optional body `{display: "mm:ss"}` or `{seconds}` (the time as the clock shows
it, like `POST /api/clock`) corrects the time in the same step under one hold of the board lock, the penalties following the corrected game
time; a bad `display` is a 400 and changes nothing. The journal writes one `period.reopen`; the Verlauf then hides that period's end (and the
game end written with it), the real end follows as an entry of its own.

`POST /api/pregame` sets what the board shows before the game (operator or token): `{mode?: "clock"|"countdown", seconds?}`. `seconds`
(1 to 3600, #420) is the time of the countdown: standing it is ready at it, running it goes on from there. Old clients may send
`minutes` (1 to 60) instead, 409 while a countdown runs; both together are a 422. `POST /api/pregame/start`, `/pause` and `/reset` work the
countdown, `/begin` is "Spiel beginnen", `/back` returns from it. 409 outside the pregame.

A game taken over with `POST /api/eisplan/adopt` `{date, start, title}` whose entry has a planned start runs the time before it by itself
(#420, [SPEC.md](SPEC.md) 4.11): warm-up from 30 to 15 minutes before it, one 2 s horn, then the panel counts down to the start while the board
shows the time of day, and from 1 minute before the start (or "Spiel beginnen") the starting time. The state then has `pregame.auto` `{phase: "before"|"warmup"|"start"|"over"|null, opens_at, horn_at, start_at, shows_start_at, board}`
(epoch ms; `board`: the clock digits of the board as text; else `auto: null`) and `pregame.countdown` `{state, kind: "warmup"|"start", remaining, length, display}`. `seconds` moves the planned
start by the same amount; `/pause`, `/reset` and `mode: "clock"` end the sequence, taking the entry over again switches it on. A game that
has not begun 60 minutes after the planned start ends it too (`auto: null`, `update_blocked` false). The panel calls this for a game of today
tapped in the Eisplan column of the Start page (#437) as well as for **Aus dem Eisplan übernehmen**; the server answers both the same way.

The WebSocket event `{"type": "horn", "pattern", "reason"}` tells the devices which horn to play (#424): `pattern` `short` is one blast (end of a break,
end of a regular period but the last, shift horn, timeout end), `end` three blasts (the game ends: last regular period, overtime, sudden death goal,
shootout; every period end in a mode with the shift horn), `warn` 3 s, `warmup` 2 s, `long` 1.5 s. `POST /api/horn {pattern}` is unchanged.

`POST /api/penalty/add` takes an optional `slot` (0 or 1, integer): the minor goes exactly on that penalty clock; 409 when it is taken, 400 for a 10.

`POST /api/game/abort` ("Spiel abbrechen", #207, #233; operator or token, same origin) ends the running game at once as
aborted and then removes it. 409 when no game runs (pregame, or a mode without a game) or the game is already over; a refused
abort changes nothing. First the abort (#207): the clock stops, no horn, `final_reason` `aborted`; the journal writes the
`period.end` of a live period and a `game.end` with `{reason: "aborted"}` (its Verlauf row carries `reason`), and hockey-online
gets what a normal end sends (the period end: the relay protocol has no reason field and takes no `game.end`); the entry is in
the relay outbox before anything is cleared. Then the game is removed (#233): the same clear as `POST /api/reset` ("Neues
Spiel": a fresh game in its pregame, the idle board with the time of day, a new journal epoch, a test game ends, the
hockey-online game link ends) and the stored game is discarded like `DELETE /api/game/saved` (`game.json` becomes
`game.discarded.json`), so `GET /api/game/saved` answers `null`. Aborting a practice leaves the stored game alone (a practice is
never saved, so that one is a real game, #229). Unlike `/api/reset` the abort keeps "Tafel nicht ansteuern"
(`board_mute`) as it was. Abort and board reset are one step under the board lock (no final frames, no "final" broadcast). The
answer is the state of the fresh game; once the abort is taken the clear always finishes, and a step that failed is named in
`warnings` `[{code, message}]` (`journal_error`: a test game whose journal could not end on the card: its band stays; `POST /api/ho/test/end` clears the board, so only while no game is on it;
`abort_incomplete`: another step, see the log). The aborted game's journal stays on the card (`journal/<epoch>.jsonl`);
`/api/history` and `/api/journal` show the new game.

`/api/penalty/edit` and `/api/penalty/clear` name the penalty by `slot` (0, 1: the board's rows) or by `pid` (#121): the
stable id `[a, b]` of a penalty from the state's `home.queued_penalties[].pid` (the waiting penalties in queue order, the
panel's third row "Reserve", which the board does not show). Give one of them, not both (400; `/api/penalty/clear` with
neither ends the running penalty with the least time, as before). A `pid` that is not there any more (it ended) is a 409. A
waiting penalty takes the same fields as a slot (`number`/`set_number`, `remaining`, `adjust`, `hold`, `name`); its time does
not count until it moves into a free slot, and an edit of the time changes only the remaining time, exactly like a slot edit (the penalty's `length`, which decides whether a power-play goal releases it, stays; it starts with the edited remaining time when it moves up); time 0 or a
clear removes it from the queue (a 2+2 with both minors). Such an edit is recorded like a slot edit, so a clock set back
before it undoes it and a set forward does it again.

### Sound (docs/SOUND.md)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/sound/library` | operator, trainer | `{sounds: [{id, name, ext, size, duration_ms, title, artist, album, added_at, used_by: [tile ids]}], free_bytes}` |
| POST | `/api/sound/library/upload` | operator, trainer | multipart, field `files` (repeatable). mp3, ogg, wav, m4a, flac by magic bytes; 50 MB per file, 50 files and 256 MB per request → `{added, rejected}` |
| POST | `/api/sound/library/zip` | operator | multipart, field `file`, a ZIP of audio files (300 MB) |
| PATCH | `/api/sound/library/{id}` | operator | `{name}` |
| DELETE | `/api/sound/library/{id}` | admin | 409 `in_use` with `usages` while a tile uses it |
| GET | `/api/sound/library/{id}/file` | operator | the audio file |
| POST | `/api/sound/library/{id}/play` | operator | plays the first tile that uses the sound (music tiles first); 409 `no_tile` when none does |
| POST | `/api/sound/play` | operator | `{tile_id}` |
| POST | `/api/sound/stop` | operator, trainer (layer `music` only) | `{layer: music|effects|all}` |
| POST | `/api/sound/play_event` | operator | `{event}` |
| POST | `/api/sound/volume` | operator, trainer | `{master?, music?, mode?}` 0..1; a trainer tags only `training`, `free`, `figure` or "" |
| GET | `/api/sound/status` | operator, trainer | snapshot: playing, locked, volume, Spotify |
| GET/PUT | `/api/sound/board` | operator / admin | the whole board (tiles, playlists, events), PUT replaces it (2 MB; at most 1000 tiles, 100 playlists, 500 entries in one playlist); every write keeps a copy in `<data>/backups` |
| GET | `/api/sound/playlists` | operator, trainer | list |
| POST | `/api/sound/playlists` | operator, trainer | `{name}`; a trainer's list is its own. 409 `too_many` for a trainer at 5 own lists per phone, at 20 trainer lists in total, or when the list would leave fewer than 20 of the board's 100 playlist slots free for the operators; ids an operator deleted or a board restore dropped do not count |
| POST | `/api/sound/playlists/{id}/clone` | operator, trainer (the copy is the trainer's own; same 409 `too_many` limits as creating) | no body; a copy of any list as an ordinary list named `<name> (Kopie)`, written in one step; 404 `not_found`; 422 `too_many` at the list or tile limit |
| PUT | `/api/sound/playlists/{id}` | operator, trainer (own lists only, else 403; 409 `in_use` when bound to a game event; 404 `not_found` when the list is gone, which also ends the ownership) | `{name?, tile_ids?, add_sound_ids?, shuffle?, repeat?}` |
| DELETE | `/api/sound/playlists/{id}` | operator, trainer (own lists only; 409 `in_use` when bound to a game event; 404 `not_found` when already gone) | whoever deletes a list, no trainer owns it afterwards |
| PUT | `/api/sound/events/{event}` | operator | `{playlist_id or null, auto?, youth_playlist_id?}` (the list a youth game plays instead, `null` clears, issue #425); events: `goal_home`, `goal_guest`, `penalty_home`, `penalty_guest`, `timeout_home`, `timeout_guest`, `period_start`, `period_end`, `game_end`, `intermission`, `stoppage` |
| POST | `/api/sound/player/play` | operator, trainer (no USB queue) | `{playlist_id}` or a USB queue; `/player/pause`, `/player/next`, `/player/prev` |
| GET/PUT | `/api/sound/settings` | admin | output device, duck level, stoppage delay |
| GET | `/api/sound/backups`, POST `/api/sound/backups/restore` | admin | the automatic board copies |
| GET/PUT | `/api/sound/sync-record` | admin | what the music sync made: `{v: 1, tiles, playlists, sounds}` (ids), see "Music sync"; 422 `bad_record` |

### Lights (docs/LIGHTS.md)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/light/config` | operator | settings plus roles, default labels, time limits |
| PUT | `/api/light/config` | operator (`auto`, `home_starts_left`) / admin (the rest) | partial: `pc`, `mapping`, `times`, `ot_side`, `home_celebration`, `home_goal_light`, `guest_goal_light`, `presets`, `scenes`, `entrance` |
| GET | `/api/light/status`, `/api/light/buttons` | operator | connection, project, buttons |
| POST | `/api/light/press` | operator | `{uuid or role, on?}` |
| POST | `/api/light/off`, `/api/light/reconnect` | operator | |
| POST | `/api/light/discover`, `/api/light/test` | admin | |
| GET, POST | `/api/light/hall` | operator, trainer | the hall light (Shelly): status; POST `{on}` switches it |

### Trainer phone (issue #29, stadionuhr/trainer.py)

A trainer's writes (except its own playlists) answer 409 `trainer_busy` while a game, Eisdisco, Gott-Modus or a test game
holds the board; Gott-Modus and a test game also while Training, Freier Lauf or Eiskunstlauf runs. `own_playlists` in
`GET /api/session` lists only the trainer's lists that are still on the board. Pages for a trainer: `/` and `/panel` redirect to `/trainer`; the `/panel/` and `/i18n/` assets load.

Home-screen app (issue #75): the trainer page links a manifest and icons, so it can be added to the home screen. iOS
standalone apps keep their own cookies, so each trainer device owns an app link `/t/app/<token>` (random 256 bit, only the hash
is on the device record, revoked with the device in Admin > Fernbedienung); the manifest's `start_url` is that link, which
pairs the installed app as the same device. Pairing again gives a new device and a new link. No service worker: nothing is cached offline.

| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/api/trainer/pairing` | operator login (403 for a trainer and an API token), same origin | a fresh one-time QR: `{url, expires_at, qr}` (`qr`: SVG), 10 minutes, `no-store` |
| GET | `/t/{token}` | public, one-time token | pairs the phone as trainer (cookie `su_op`), 303 to `/trainer`; 410 when expired or used |
| GET | `/e/{token}` | public, secret token | the permanent Eismeister link (issue #66, Admin > Fernbedienung): pairs the browser as an operator device (`via: "eismeister"`, never admin, cookie `su_op`), 303 to `/panel#eismeister`; 404 for a wrong token, 429 after 5 wrong ones per address; `no-store`, no referrer, masked in the access log. Not an API token (`Authorization: Bearer` takes `su_` tokens only) |
| POST | `/api/eismeister/link` | PIN-unlocked admin (403 for a token), same origin | creates or replaces the link: `{url, qr, active, info, devices, revoked}`, the only response with the token (256 bit, only a salted HMAC is stored); the old link's devices are revoked |
| GET | `/api/eismeister/link` | PIN-unlocked admin | `{active, info, devices}`, never the token |
| POST | `/api/eismeister/link/revoke` | PIN-unlocked admin, same origin | removes the link and the devices it paired |
| POST | `/api/eismeister/pairing` | PIN-unlocked admin (403 for a token and a trainer, 401 otherwise), same origin | a one-time operator pairing QR `{url, expires_at, qr}` (the `/r/` code), 10 minutes, `no-store` ("Gerät koppeln" (pair device) > Eismeister (ice rink attendant); the dialog asks for the PIN first) |
| GET | `/trainer` | public page | the trainer page (a viewer sees how to pair). A trainer phone paired before #75 gets its app link cookie `su_app` here, once |
| GET | `/t/app/{token}` | the app link token of one trainer device (issue #75) | the home-screen app's start URL: sets `su_op` (and `su_app`) to that token, same device record and role trainer, 303 to `/trainer`; 410 for an unknown token or a revoked device. `no-store`, `no-referrer`; the token is masked in the access log (`/t/app/***`) and never returned by the API (the device list shows only `app_link: true`) |
| GET | `/trainer/manifest.webmanifest` | public | the web app manifest (`application/manifest+json`, `no-store`, standalone, icons under `/panel/pwa/`). `start_url` is `/t/app/<token>` only when the request has a trainer cookie and an `su_app` cookie that is that device's token, else `/trainer` |
| GET | `/e/app/{token}` | the app link token of one Eismeister or paired operator device (issue #75) | the Eismeister home-screen app's start URL: sets `su_op` (and `su_app`) to that token, same device record, never admin, 303 to `/panel#eismeister` (an Eismeister-link device) or `/panel` (a plain operator device); 410 for an unknown token, a revoked device or a replaced or revoked Eismeister link. A browser holding the cookie of another device gets a confirm page (`strict-origin`, `frame-ancestors 'none'`) whose button POSTs the same path. `no-store`, `no-referrer`; masked in the access log (`/e/app/***`), never returned by the API (the device list shows only `app_link: true`) |
| POST | `/e/app/{token}` | the app link token, same origin | the confirmed switch of the confirm page: as the GET, 410 for a bad token |
| POST | `/api/eismeister/app` | operator (a paired device cookie; 401 viewer, 403 trainer, 403 cross-origin), no API token | called once per page load by the panel (app.js, any page): makes the device's app link on first use and sets `su_app` (a fresh max-age on every call). `{app: bool}`, never the token; `{app: false}` for the board's own panel and for an emergency device |
| GET | `/eismeister/manifest.webmanifest` | public | the web app manifest of the panel app (name `StadionUhr`, id `/panel`; linked from `panel.html` with `crossorigin="use-credentials"`; `no-store`, standalone, same icons). `start_url` is `/e/app/<token>` only when the request has an operator device cookie and an `su_app` cookie that is that device's token, else `/panel`. The modes (Freier Lauf, Eiskunstlauf, Training, Eisdisco) are started with the existing `POST /api/disco`; an operator device may already do that, so nothing new is needed there |
| POST | `/api/trainer/training` | trainer only (401 viewer, 403 operator, admin and API token) | "Training starten": starts Training only on an idle board (no mode, no game, nothing touched, not Gott-Modus or a test game), else 409 `trainer_busy` with the reason in `message`. Returns the state |
| POST | `/api/disco` | operator, trainer | `{active, kind}`; a trainer: `training`, `free`, `figure` only (403), starts only from an untouched board (409 `trainer_busy`) |
| GET | `/api/state`, WebSocket `/ws` | public, trainer | the state (`clock.elapsed` is rounded to a tenth, `clock.elapsed_exact` is not); the first `/ws` message (`{type: "state", state, build}`) also names the build of the panel files, a page of another build reloads itself; a trainer's `horn_hold` is answered `horn_hold_ended` (`operator`) |

### The clock in the state

`state.clock` carries `display` (what the board shows), `seconds`, `elapsed` (both to 0.1 s), `running`, `count_down`, `period_length`, `tenths_active` (the
clock is in its last minute and shows hundredths) and `remaining`: the time left in the period in seconds, rounded down to the millisecond, whatever the
counting direction (issue #423). The panel counts the hundredths of the last minute on its own between two state messages (about five a second) from
`remaining` and a local monotonic clock; every message corrects it, a stop shows `display` exactly, and without a message for one second it stops.
The scoreboard line is not affected.

### Game modes (presets)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/presets` | public | built-in and custom |
| GET, PUT | `/api/mode-memory` | operator, trainer (PUT: a playlist for `training`, `free` or `figure` only) | what the running mode remembers (`{mode, playlist, volume}`); PUT `{playlist}` or `{scene}` (one of them, optional `mode` = the mode the panel is in, "" none) stores a pick; the volume route takes the same optional `mode`. Restored at the next mode start (docs/SPEC.md 4.9) |
| GET | `/api/presets/custom`, `/api/presets/custom/{key}` | operator | |
| POST | `/api/presets/custom` | operator | create (`key` omitted) or replace (`key` of a custom mode): `{label, periods, period_minutes, intermission_minutes?, ..., intermission_warning_s? (0 to 600, default 0: the 3 s horn that many seconds before the intermission ends), horns?: {period_end, intermission_end, timeout_end}}`; `horns` is kept with the mode, returned by GET and applied when it starts (a mode saved without it, like every built-in mode, turns all three on; every mode change sets the switches) |
| DELETE | `/api/presets/custom/{key}` | operator | |
| GET/POST | `/api/config` | operator / admin | language, default preset, screensaver (`screensaver_minutes`, 0..120, 0 = off), display rotation (`display_rotation`, exactly 0, 90, 180 or 270, default 0; turns the panel picture with `wlr-randr`; every save applies it again, the answer carries `warnings: ["display_rotation_not_applied"]` when the session was not reachable, the value is saved and retried), display off (`display_off_minutes`, integer 0..240, default 30, 0 = never), idle clock, TX. Changing `public_url` (the host of the pairing link) needs the admin session (403 for a token); sending the current value is allowed |
| POST | `/api/display` | kiosk itself or PIN-unlocked admin area | `{on: bool}`: switch the local panel display (DPMS via `wlopm`, else the backlight). Idempotent. 200 `{supported, ok, on, method}` (`supported: false` on a machine without a display, nothing is run); 502 `display_failed` when the switch failed; 403 for a paired phone, an API token or another site. The server also switches the display on at every start |
| POST | `/api/display/rotation` | kiosk itself or PIN-unlocked admin area | no body: apply the saved `display_rotation` now (called by the kiosk launcher before Chromium starts). 200 `{display_rotation, applied}`; 403 like `/api/display` |

### hockey-online relay link (stadionuhr/horelay, slice P2a)

The StadionUhr as the remote timekeeper of [hockey-online](https://hockeyonline.app) (a separate app): it connects as the timekeeper device through a relay.
While paired (and not during a practice, #441) it sends the P1 journal's period start and end entries (with the journal's `suj_` ids) and the clock anchor; when the relay speaks tk.v2 (the Pi offers `tk.v2, tk.v1`; the welcome's `v` says which) also goals, penalties, timeouts and goalkeeper changes (`goal.mark`, `goal.revoke`, `penalty.start`, `penalty.correct`, `penalty.end`, `timeout`, `goalie.change`; hockey-online docs/architecture/tk-relay-protocol.md 4.2a). On a tk.v1 relay these wait in the outbox. A `goal.revoke` goes out only when the board really took that goal back (it names the goal the board removed; nothing removed, as for a goal of an earlier period or a typed score, sends nothing). A `penalty.correct` carries `target`, `gs` (the game second of the edit), `number` (when changed) and `rowEnds` (when the time changed): the ends the board shows after the edit in game seconds, one value for a single row or a 2+2 in its second minor, two (end of minor 1, end of minor 2) for a 2+2 in its first minor; a resend is byte-identical (stored with the journal entry). A waiting penalty (the reserve row, edited by `pid`) sends the same: `penalty.correct` with `number` and `penalty.end`, both by the `target` of its `penalty.start`; it has no row end yet, so a time edit while it waits sends no `rowEnds` (and nothing when the time is all that changed). A correction, end or revoke of something the link never carried is not sent. Not sent to hockey-online at all (they stay local): the "undo release" banner (`penalty.unrelease`), the goalkeeper change's 10 s undo, the Verlauf's time, team and number corrections and deletes (`row.correct`, `row.delete`), the scorer and assists, the 10-minute rows (`misconduct.*`; a 2+10 goes as one `penalty.start` of kind 2+10), a typed score, a timeout cancel, a timeout taken back (`timeout.undo`, #370: the relay protocol tk.v2 has no retract for a timeout; a `timeout` that went out stays at hockey-online and is deleted there by hand, and one still waiting in the outbox goes out as well), the reopen of a period that ended (`period.reopen`, "Uhr korrigieren", #378: tk.v2 has no reopen frame; the corrected time reaches hockey-online in the clock anchor and the period's real end goes as one more `period.end`, which today's host answers `merged` because its period is ended already; the missing frame is requested on hockey-online#1947) and `penalty.set`. A restart or a restored game forgets which `penalty.start` a running penalty belongs to: its later edits and ends are not sent (a warning is logged once). Not paired it does nothing. Test games may use it. The panel's HockeyOnline sheet pairs and disconnects (section "Remote-Punktrichter").
The Pi offers `tk.v3, tk.v2, tk.v1`. On a tk.v3 session (a proposal for hockey-online #1943: docs/HO-RELAY-GAMEINFO.md, issue #335) the host's `game-info` and `roster` frames put the team names, colours and crests on the board (field A with one field only, and only when hockey-online changed that team) and name the players next to their numbers in the Verlauf, the scorer sheet (`/api/roster/{side}` when the hockey-online game copy has no lineup) and the penalty rows; the Pi sends `clock-info` (counting direction, period length). The data stays on the card (`<data>/ho-relay/gameinfo.json`) after the link ends, until the next game (a new game with no v3 link on, a game info of another game, or a hockey-online link of another game in the HockeyOnline sheet); it never names the players of another game. `/api/state` carries `ho_info`: `{rev, game, players_rev, teams: {home, guest: {name, short}}, players: {home, guest}}` or null (no player names).
The game number (#419, hockey-online docs/architecture/tk-relay-protocol.md 4.2b): when the welcome of a session ends with `"game": true`, on any protocol version, every entry carries `game` as the last key of its `body` and every anchor as its last key. It is a whole number from 1 (`game` of the journal entry, else its epoch): an entry keeps the number of the game it was written in, also from the backlog, in a higher relay epoch and as a copy for the next scoresheet; an anchor has the number of the game its clock was read in and goes out before the first entry of that game. A new game sends an anchor also when the clock already stood at 0:00. "Spiel fortsetzen" brings back the number the game had, also after a new game or a practice in between, so the number may fall (#433); the next new game gets one never used before, also on a spare device that was set up from a backup. Every field sends the same one. The flag counts for that session only; without it nothing is added and the frames are those of 1.9.7.

| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/api/ho/relay/pair` | operator login (403 for an API token), same origin | `{code}` (the scorekeeper's 8-character code, `XXXX-XXXX`; spaces, any hyphen or Unicode dash and zero-width characters are ignored); answers the status. 422 `bad_code`/`bad_body`, 404 `code_unknown`, 409 `already_paired` (not for a parked link, which the code replaces, #399), 429 `rate_limited`, 503 `unreachable`/`relay_off` |
| POST | `/api/ho/relay/unpair` | operator login (403 for an API token), same origin | "Stadionuhr trennen": the status plus `end_confirmed` / `end_pending` (offline: sent once reachable); a link made by a code that the relay never answered, or one parked as `wrong_link`, is dropped locally (both false); a link that came by an offer is ended at the relay also before its first welcome (the end goes out on its next connection, #367); when that end has not reached the relay within 60 s or by the next new game, or at a second "Stadionuhr trennen", the link is dropped locally all the same, so a network that never lets the socket through does not hold the clock |
| GET | `/api/ho/relay/status` | operator | `state` (unpaired, connecting, online, offline, ending, ended, wrong_link: three welcomes named another link, no more connects until paired again or unpaired; the token stays), `pending` (entries not delivered yet), `lost` (entries nothing sends any more that are missing on a scoresheet: of the game on the board, of every game since the last takeover, and of a resumed game held apart, #452), `refused` (what the relay or the host refused besides those, not what only stayed with a signed scoresheet), scorekeeper online, mode, clock sync, entries with their state. Never the token |

#### Multi-field mode (stadionuhr/horelay/fields.py, issue #217)

One StadionUhr can feed up to three hockey-online scoresheets at once, one link per field (A, B, C). Field A is the link
above: `/api/ho/relay/*`, the device offers and config section `ho_relay` all mean field A, so with one field (the default,
`ho_fields` missing in config.json) nothing changes. Fields B and C have sections `ho_relay_b` and `ho_relay_c` (backup
secrets) and outboxes of their own. Every paired field gets every period start and end, each with ids of its own.

While more than one field is paired, `/api/state` shows `multi_field: {"on": true, "count": n}`: the game-event keys
(goals, penalties, timeouts, the Verlauf, goalkeepers, shootout) answer 409 `{"code": "multi_field", "message": "Bei
mehreren Feldern am Spielbericht erfassen"}` (also the remote commands), the board shows only the time (score, period and
penalties dark), and only period start and end go to hockey-online. The gate turns on at once and off only while the clock
is stopped. With more than one field set up, "Neues Spiel" opens no relay epoch (each scoresheet opens its next game) and
the device offers stay off (offers are field A only). `count` is the number of fields set up.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/ho/fields` | operator | `{count, max, multi, fields: [{field, paired, state, since, peer_mode, open_entries, free, lost}]}` (`lost` as in the relay status) for the fields set up (and any field whose link is still ending). Never a token |
| POST | `/api/ho/fields/count` | operator login (403 for an API token), same origin | `{count}` (1 to 3), "Anzahl Felder"; answers the fields status. 409 `clock_running` (only with the clock stopped), 422 `bad_count`/`bad_body`. Fields that fall away are unpaired and withdraw their device offers (#322: offers no longer hold the count) |
| POST | `/api/ho/fields/{A,B,C}/pair` | operator login (403 for an API token), same origin | `{code}` as `/api/ho/relay/pair`, for that field; answers the field's link status. 409 `field_off` (field not set up), 409 `link_in_use` (another field holds that link), 404 `bad_field` |
| POST | `/api/ho/fields/{A,B,C}/unpair` | operator login (403 for an API token), same origin | as `/api/ho/relay/unpair`, for that field |

### hockey-online device enrollment (stadionuhr/horelay/device.py, issue #194)

The StadionUhr enrolled once as a hockey-online device (hockey-online tk-relay-protocol section 9.3, D151): the one-time
enrollment code of the operator's script is redeemed with `POST /api/tk/v1/devices/enroll`; the device token is stored in
`config.json` section `ho_device` (mode 0600, a backup secret), never logged and never returned. "Gerät abmelden" calls
`DELETE /api/tk/v1/devices/self`. Failures answer `{"detail": {"code", "message"}}` with fixed texts that never quote the
code or the token.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/ho/device` | admin (a token may read it) | `{enrolled, label, venue: [..], enrolled_at}`: the owner's label and the venue names from hockey-online's answer. Never the token or the device id |
| POST | `/api/ho/device/enroll` | admin session (PIN; 403 for an API token), same origin | `{code}` (16 characters, `XXXX-XXXX-XXXX-XXXX`, at most 1 KB of JSON; the Pi sends no label, hockey-online keeps the owner's); answers the status. 422 `bad_code`/`bad_body`, 404 `code_unknown` (hockey-online's one answer for a wrong, used, expired or revoked code), 409 `already_enrolled`, 429 `rate_limited` (hockey-online's budgets, or 5 attempts a minute and 20 an hour on this Pi; `Retry-After`), 502 `bad_answer` (a 201 that does not fit), 503 `maybe_used` (sent, no answer: a lost 201 cannot be repeated, ask for a new code), `unreachable` (never sent), `offers_off`, `unavailable` |
| POST | `/api/ho/device/revoke` | admin session (PIN; 403 for an API token), same origin | "Gerät abmelden": no body, or `{"local_only": true}` to drop the token here without asking hockey-online. The status plus `revoked`: `server` (204), `already` (401 `unauthorized`: unknown or revoked there already, final), `local`, or null (nothing enrolled). Any other failure keeps the token: 503 `unreachable`/`offers_off`/`unavailable`/`base_not_allowed`, 429 `rate_limited` |

### hockey-online offers (stadionuhr/horelay/offer.py, issue #196)

An enrolled StadionUhr offers itself to the hockey-online game that matches the game on the board (hockey-online tk-relay-protocol
section 9, D151): `POST /api/tk/v1/offers` with the device token, a poll of `GET /api/tk/v1/offers/<id>` every 10 s while the offer is open
(at most 2 hours), and `DELETE` to withdraw. When the scorekeeper accepts, the collected link (once) goes to the relay like the answer of a
typed code. The matcher is `stadionuhr/ho/match.py`. The status is also `state.ho_offer`: `{enrolled, phase, decision, offer, candidates, refused,
linked, calls}`; `phase` is `off`, `idle`, `propose`, `choose`, `offered`, `waiting`, `linked` or `refused`. It carries the candidate games (public
schedule data) and never a token. `calls` (#382, always there, usually `[]`) are the games a scorekeeper has open in hockey-online at this
venue that wait for one tap, each `{uuid, home, guest, time, league, venue, field, seen_at}` (`field`: the field the call names, else
`null`); `pick` takes their `uuid` like a candidate's. They come from `GET /api/tk/v1/devices/self/calls` (hockey-online section 9.12,
pending), polled every `pollS` seconds (20 to 300, default 60) only while a field is free; 404, 401 and 403 mean no calls for 10 minutes,
a malformed number in the answer means no calls until the next poll. One call and a free field on a fresh board is offered at once (`offer.via` is
`call`) unless it could be the wrong game (#402, [CONNECTING.md](CONNECTING.md#7-hockey-online)); a call with a `seenAt` older than 10 minutes is ignored. Failures answer `{"detail": {"code", "message"}}`.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/ho/offer` | operator (a token may read it) | the status |
| POST | `/api/ho/offer/check` | operator login (403 for an API token), same origin | `{trigger: "eisplan" \| "mode" \| "pregame" \| "search", reference_ms?}`: match the game and, on one strong match, offer it (`search` only lists); `reference_ms` is the Eisplan faceoff or start. Answers the status. Nothing happens, and nothing is sent, while not enrolled, in a test or practice game, in a disco mode, while a link exists, or for 10 minutes after hockey-online answered `offers-off` |
| POST | `/api/ho/offer/pick` | operator login (403 for an API token), same origin | `{uuid, field?}` of a candidate of the status; with more than one field `field` (`A`, `B`, `C`) is needed (409 `field_needed`, 409 `field_off` for a field that is not set up); 409 `not_candidate`, 409 `busy` |
| POST | `/api/ho/offer/another` | operator login (403 for an API token), same origin | "Anderes Spiel": withdraws the open offer (that game is not offered by itself again) and lists the candidates |
| POST | `/api/ho/offer/dismiss` | operator login (403 for an API token), same origin | `{field?}`. "Nicht anbieten" / "Abbrechen": withdraws the open offer (not offered by itself again), or closes the dialog's games (neither listed nor offered by themselves again); with `field` only that field's offer or refusal |
| POST | `/api/ho/offer/again` | operator login (403 for an API token), same origin | `{field?}`. "Erneut anbieten": offers the game the scorekeeper declined again (a new offer); 409 `not_candidate`, 409 `busy` |
| POST | `/api/ho/offer/connect` | operator login (403 for an API token), same origin | "Mit Hockey Online verbinden" (Modus menu, #322): reads the schedule again (at most once every 30 s) and offers the venue's game or lists the games (a dismissed or declined game only in the list); never touches the clock. Answers the status. `pick` refuses a game linked on another field: 409 `other_field` |

A reset or a new game withdraws the offer and ends a link an offer made until its scoresheet is final (no route needed; from then on the link stays, #399). Every trigger is sent in every phase: a
`check` whose game is not the offered or linked one (an Eisplan adopt, a Start tap or a mode tile; the match, else the board's teams)
withdraws that offer or ends that link first, and the read link the offers made for that game goes too (one linked by hand
stays); while that end waits for the relay, the trigger runs once it went through. A code pairing (`/api/ho/relay/pair`)
withdraws the open offer; a link collected but not taken (already paired, a failed write) is ended at the relay. The link an
offer made, its read link and the games not to offer again by themselves are kept in the config section `ho_offer` (at most 32 games, two days; a
backup secret like `ho_relay`).

### hockeydata key (stadionuhr/api_hdkey.py)

The API key of the team search. Precedence: the key set in Admin > System, else the environment variable
`STADIONUHR_HD_KEY`, else the key built into the code. Write-only: no route returns it, and no refusal quotes the body.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/hd/key` | admin | `{source: "admin" \| "env" \| "builtin" \| null, last4, rejected}`; `last4` only for a key of 12 or more characters |
| POST | `/api/hd/key` | admin session (403 for a token), same origin | JSON, at most 1 KB: `{"key": "<8 to 128 printable ASCII, no spaces>"}` sets or replaces, `""` or `null` removes (whitespace only is `bad_key`); 422 `bad_body` / `bad_key`; 500 `write_failed` (config.json not writable) |
| POST | `/api/hd/key/test` | admin session, same origin | one Standings request with the current key, at most every 10 s: `{ok, code: ok \| rejected \| no_key \| busy \| unreachable \| too_soon, source}` |

### Signage screens (stadionuhr/api_signage.py)

Pairing with the hockey-signage screens and the status per screen ([SIGNAGE.md](SIGNAGE.md)). No route returns a token, and no
refusal quotes the body (it holds the one-time code).

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/signage` | admin | `{screens: [{id, name, host, url, token_id, paired_at, state: new \| ok \| error, code, mode, action: set \| clear, at}], mode, release, modes}`; `code` is one of `rejected`, `unmapped`, `unreachable`, `not_local`, `rate_limited`, `failed` |
| POST | `/api/signage/screens` | admin session (403 for a token), same origin | JSON, at most 1 KB: `{"address", "code", "name"}` pairs a screen (one call to the screen, 2 s) and answers its record; 422 `bad_body` / `bad_address` / `bad_code` / `bad_name`; 409 `duplicate` / `too_many` / `screen_full`; 429 `rate_limited`; 502 `unreachable` / `not_local` / `failed`; 500 `write_failed` |
| DELETE | `/api/signage/screens/{id}` | admin session, same origin | removes the screen and its token from this device; first calls the screen (`DELETE /lan/v1/mode`, best effort, 2 s) when this clock had switched it; 404 `not_found` |
| POST | `/api/signage/send` | admin session, same origin | `{}` or `{"id"}`: send the current mode now (in the background); 404 `not_found` |

### Shutdown (issue #72, stadionuhr/api_system.py)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/system/line-test` | admin | Line test status `{running, line, elapsed_s, remaining_s, sent, last_stop, error, lines, blocked, period_s, offset_s, max_s}`; a poll while it runs counts as "the page is open" (no poll for 12 s ends the test) |
| POST | `/api/system/line-test/start` | admin, same origin | `{"line": "xp" or "xd" or "both"}`: pauses the normal sending and sends fixed reference telegrams every 2 s (XP `62 3f 31 32 3f 31 30 31 3f 3f 20 03`, XD pair `67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03` + `68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03` (home penalty 2:00 standing, guest dark), never the horn). 400 `bad_line`; 409 `game_on_board` / `clock_running` / `board_muted` / `tx_off` / `no_line` / `running` / `shutdown` |
| POST | `/api/system/line-test/stop` | admin, same origin | ends the test, normal sending resumes (it also ends after 5 minutes, on a game on the board, and is never active after a restart) |
| GET | `/api/system/shutdown` | operator | `{allowed, state, game_on_board, clock_running}`; `allowed` is true only for the panel itself (trusted host) or a PIN-unlocked admin session; `state`: `idle`, `saving`, `powering_off`, `failed` |
| POST | `/api/system/shutdown` | the panel itself or an admin session; never a trainer, a paired remote without the PIN, an API token (403 `not_allowed`), same origin | `{"confirm": true, "force"?: true}` (400 `not_confirmed` without `confirm`). Autosave, `sync`, log sync (`stadionuhr-logsync.service`, failure ignored), then `systemctl poweroff` 3 s later. 409 `clock_running` / `game_on_board` unless `force` is true; 409 `update_running` (never overridden); 202 `{started, state, action}`. A second call while it runs answers 202 again, with the `action` that really runs |
| POST | `/api/system/restart` | like the shutdown | the same body, checks, refusals and save, then `systemctl reboot` (issue #163). A route of its own, so a server without it answers 404 and never powers off instead |

`GET /api/state` carries `shutdown`: `null`, `"saving"` or `"powering_off"` (every panel shows the black "Wird heruntergefahren" or "Wird neu gestartet" screen,
the screensaver gives way and the display is switched on), `"failed"` after a power-off or restart that did not work (the panels drop the screen and say so).
`shutdown_action` says which of the two it is: `"poweroff"`, `"restart"`, or `null` when there was none.
`POST /api/system/update/install` answers 409 `shutting_down` while a shutdown or restart runs.

### Test mode (issue #223, stadionuhr/testmode.py, stadionuhr/api_testmode.py)

On-site troubleshooting without a measuring adapter: while the test mode is on, the device sends nothing by itself (idle
clock, clock, score and penalty telegrams, automatic, shift and period-end horns, held horn, Gott-Modus rhythms, line test,
raw, score and saved-command sends, effects). The only serial writes are the explicit sends below. The state is kept in
`config.json` (key `test_mode`: `active`, `line`, `baud`, `parity`, `since`), so a restart in test mode stays silent until a
test send. It is state of this device, not configuration: a backup leaves it out, and a restore keeps the device's own value
(see "Backup and restore"). Refusals are `{"detail": {"code", "message"}}`.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/test` | admin | `{active, since, line, baud, parity, bauds, parities, lines, repeating, log}`: `line` `"XP"` or `"XD"`, `bauds` `[1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]`, `parities` `["N", "E", "O"]`, `lines` the lines that are set up, `log` the last 50 sends, newest first |
| POST | `/api/test/enter` | admin, same origin | `{}`: test mode on (line XP, the configured baud and parity), a running line test, rhythm or effect ends, every horn ends (held horn leases, the manual horn: a long blast already on the wire is cut within 50 ms) and a write already on a line finishes (at most 2 s): once it answered, not one more byte reaches a line. 409 `clock_running` while the game clock runs. Answers the state |
| POST | `/api/test/leave` | admin, same origin | `{"confirm": true}` (400 `confirm` without it): a repeat ends, every line gets its configured baud and parity back (the values it had at enter), TX on, the board gets the current state again. Answers the state. 409 `restore_failed` (`"Leitungseinstellungen konnten nicht zurückgesetzt werden. Testmodus bleibt an."`) when a port refuses its settings: the test mode stays on and nothing is sent by itself; leave again |
| POST | `/api/test/settings` | admin, same origin | `{"line"?, "baud"?, "parity"?}`: the baud and parity apply to the chosen line only (the other line keeps its configured values). A repeat ends. 409 `test_mode_off`; 400 `bad_line` / `no_line` / `bad_baud` / `bad_parity` |
| POST | `/api/test/send` | admin, same origin | `{"kind", ...}`, written on the chosen line with its test baud and parity; answers `{entry, state}`. Kinds: `pattern` (the line test telegram of that line: XP `62 3f 31 32 3f 31 30 31 3f 3f 20 03`, XD the pair `67 ...` + `68 ...`; `"repeat": true` repeats it every 2 s until `/api/test/stop`, another send, a settings change, leaving, or 5 minutes), `digits` `{"time": "MM:SS"}` (a time telegram with those four digits), `segments` (every digit 8 and every lamp: XP time and score, XD both penalty rows), `blank` (everything off: XP the T1 clear pair, XD both penalty telegrams empty), `score` `{"home": 0..99, "away": 0..99}` (period digit dark), `penalty` (the line test penalty pair), `hex` `{"hex": "..."}` (1 to 64 bytes), `horn` `{"confirm": true}` (one short `f` stream of 0.5 s, then nothing; 400 `confirm` without it), `board` (the board editor, issue #235, see below). 409 `test_mode_off`; 400 `bad_kind` / `bad_time` / `bad_score` / `bad_hex` / `bad_repeat` / `bad_board` / `bad_char` / `experimental`. A serial error is an entry with `ok` false and HTTP 200 |
| POST | `/api/test/stop` | admin, same origin | ends a repeat, sends nothing. Answers the state |

`board` `{"kind": "board", "time": [4], "score": [home10, home1, guest10, guest1, period], "pen": {"home": [[a, b], [c, d]], "guest": [[a, b], [c, d]]}, "lamps": {"home": [bool, bool], "guest": [bool, bool]}, "experimental": true|false}`
sends the whole board with one request: the time telegram and the score telegram on XP, the home and the guest penalty
telegram on XD (when XD is not set up they are left out and the log entry says so). Four telegrams, one log
entry per line (XP, XD) with the hex of its telegrams. Every cell is `0..9`, `null` (blank, the measured encoders:
`encode_time_digits`, `encode_score_digits`, `encode_penalty_digits`) or, only with `"experimental": true`, a one character
string (a **Versuch** character): any printable ASCII `0x20..0x7E` except the header bytes `a b e f g h`, placed as is into
that digit's byte position (time `[1..4]`, score home `[2][3]`, guest `[5][6]`, period `[7]`, penalty rows `[5][6]` and
`[9][10]`). `":" ";" "<" "=" ">"` are the raw nibbles 0xA..0xE that `nibble_sweep` uses. Never a control byte: 0x03 or any
other byte below 0x20 or above 0x7E is 400 `bad_char`, a raw character without `"experimental": true` is 400 `experimental`,
a wrong shape (lengths, a number outside 0..9, a non-boolean lamp) is 400 `bad_board`; nothing is written then.
For `board` the telegrams of the line that is not the chosen test line go out with that line's configured baud and parity (the test baud and parity apply to the chosen line only). The log gets one entry per line, each with its own line, baud and parity; if a write fails, the telegrams not written are marked `(nicht gesendet)` in that entry's `hex`, and a line that was not reached gets a failed entry. The answer carries `entry` (the last) and `entries` (all).

A log entry is `{t, kind, line, baud, parity, hex, decoded, ok, error}` (`t` ISO time in UTC; a send of several telegrams
joins `hex` and `decoded` with ` | `; a horn stream reads `66 03 (xN)`). A repeat adds an entry only when it fails (and
then ends).

While the test mode is on, `GET /api/state` (and the WebSocket state) carries `test_mode: {"active": true}`, and the normal
sending routes answer 409 `{"code": "test_mode", "message": "Testmodus aktiv: senden nur auf der Testseite"}`:
`/api/horn`, `/api/horn/hold` (a press; a release still works), `/api/send/raw`, `/api/send/score`, `/api/board/clear`, `/api/board/time` (#258: the time of day on the cleared board while no game is in progress, else 409 `game_on`, `idle_clock_off` or `clock_not_synced`),
`/api/effects/play`, `/api/commands/{id}/send`, `/api/god/rhythm/play`, `/api/system/line-test/start`. A held horn press
over the WebSocket ends with `{"type": "horn_hold_ended", "reason": "test_mode"}`. Game actions (clock, goals, remote
commands) still change the game; the board only gets them after leaving.

### Saved game (Start page "Spiel fortsetzen", resume game)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/game/saved` | operator | the autosave summary: `home`, `guest` (goals), `home_name`, `home_short`, `guest_name`, `guest_short` (stored in the save; an older save falls back to the current names), `period`, `periods`, `phase`, `clock`, `preset`, `preset_label`, `saved_at` (epoch s of the last activity), `id` (names this save, for DELETE and restore), `on_board` (a game is on the board), `confirm` (what "Spiel beginnen" will ask for, else `null`, #442), `replaced: true` when it is the game that another one replaced last (`game.replaced.json`, offered while no unfinished game is stored after it); `null` when nothing is offered, also when the stored game is over (which game is offered: [SPEC.md](SPEC.md) 4.6). 404 and the save is moved to `game.discarded.json` when its last activity is more than 4 h ago (`SAVED_MAX_AGE_S`), only if all of these hold: the clock is synchronised now, the saved time is not in the future (a save written without a synchronised clock, `saved_synced` not true, gets `aged_from` at the first look with one and ages from there), and no game is on the board (a paused game is in use) |
| DELETE | `/api/game/saved` | operator or API token, same origin (not a trainer) | "Verwerfen": moves the autosave to `game.discarded.json` (one file, an older one is overwritten; no UI to get it back). Body `{id, live}` (#233): what the question showed, `id` of GET and `live` = its `on_board`; no body = `live: false`, no id. `live: false` and no game on the board: the file goes and the board gets its idle telegrams again (only the time of day). No board reset: no new journal epoch, a test game and its link stay; a fresh game begun but not started goes back into the pregame like `POST /api/pregame/back`, the pregame itself (mode, countdown, offers) is not touched -> `{discarded, cleared: false}`. `live: true` and the game on the board is the stored game, unchanged since that autosave (owner decision 2026-12-08): removed like `POST /api/game/abort` (a running game is aborted first, so the journal and hockey-online get its end; then the clear of "Neues Spiel", "Tafel nicht ansteuern" kept, a running line test ends first) -> `{discarded, cleared: true, warnings?}` (`warnings` as for the abort). 409 `{code: "changed", reason, message}` and nothing changes when a game is on the board and `live` is false (`live`), `live` is true and no game is on the board (`gone`), the `id` does not name the stored game or it is gone (`saved`), or the game on the board is not the stored one or changed since its autosave (`unsaved`); `message` is German for API clients, the panel shows its own text per `reason`. Checked under the board lock in the same hold as the change; abort, discard and `POST /api/game/restore` run one at a time. 404 without a save and without an id |
| POST | `/api/game/restore` | operator | loads the autosave (404 without one, or when it is discarded as stale, see above). Body `{id?, confirm?}` (#442): 409 `changed` when `id` is not the game offered now, 409 `game_begun` while another game is on the board; a practice that is still on ends, and the game runs on a real journal again (#229). The teams of the save come back with it (names, short names, colours, crests; a linked hockey-online sheet that sets others wins); the team library is not touched. `/api/history` then shows the resumed game, its rows from before the resume too, and no row of a game in between; `journal.game` in the state names it (#445) |

### Celtics Cup 2026 (issue #394, stadionuhr/cup.py, stadionuhr/api_cup.py)

The four tournaments of the Celtics Cup 2026 (U13, U20 on 28.12., U11, U15 on 29.12.) with everything predefined: the plan, the
teams with their crests and the mode of each game come with the app (`stadionuhr/data/celticscup2026.json`, crests in
`stadionuhr/web/panel/cup/`, both made from the tournament document of hockey-online by `scripts/cup_snapshot.py`, read only, no
network), so it all works without internet. Online the panel's cup pages refresh the plan and the results from the two public
files `https://live.hockeyonline.club/v1/production/esvt/celticscup2026.doc.json` and `.json` (https only, one fixed host, no
redirects, size limits, checked completely before they replace anything; a failed or odd answer keeps the last good data; at most
once a minute in all, and only while a cup page is open, or on 28. and 29.12. a view of the Eisplan). Player names in the answers are never read or kept. Settings and the
game loaded last are in `cup.json`, the last good public copy in `cup-feed.json` (both in the data folder); nothing of it is in
`config.json`; `game.json` only names the slot of a cup game (`cup_slot`). Rules and modes: docs/SPEC.md 4.12; the pages: docs/DESIGN-PANEL.md 3.1b.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/cup` | operator | `{name, today, hidden, show, on_board, feed: {checked_at, failed}, divisions}`: `show` is false when the tile is switched off or from 2026-12-31 on; `on_board` is the slot whose game is on the board (loaded here, no new game since, and the board really carries it in its mode: not a finished game after a restart). `divisions` are `u13`, `u20`, `u11`, `u15` in this order, each `{id, name, date, today, clock, clock_fixed, games, next, teams, slots}`: `clock` is `"stop"` or `"running"` (U11: always `"running"`, `clock_fixed` true), `next` the slot to play next (or null; a loaded slot whose clock never ran stays the next one when another mode took its place), `teams` `[{id, name, short, logo}]`, `slots` in order `[{id, date, start, end, preset, minutes, fields, games}]` with `games` `[{id, no, rink, stage, label, status, score, shootout, home, away}]`; `stage` is `group`, `placement`, `semifinal` or `final`, `status` `scheduled`, `live` or `final`, `home` / `away` `{team, source}` (`team` null until the team is certain, then `source` is the text `{de, en}`, for example "1. der Tabelle"). `days` (#549 AC3, AC4) are the days of the cup in order, `[{date, today, divisions, breaks}]`: `divisions` the class ids of the day, `breaks` `[{id, division?, date, start, end, label}]` in order (Eisbereitung, Siegerehrung, Kabinenwechsel, Skills; `label` `{de, en}`; `division` only when it belongs to one class), from the feed's `kind: "break"` items and the bundled copy. A U11 game the clock counted (the U11 store, `cup-results.json`, #476 and #550) carries `counted` `{home, away, source?}` (`source` `panel` or `ho` when the store says who counted); the panel shows it while `score` is null. Never touches the network |
| POST | `/api/cup/refresh` | operator, same origin | `{}`: reads the two public files (at most once a minute in all) and answers as the GET; `feed.failed` holds the reason when the read gave nothing to trust, `feed.checked_at` the time (epoch s) of the last good one |
| POST | `/api/cup/load` | operator, same origin | `{slot, home?, away?, confirm?}`: loads a slot through the normal "Neues Spiel" path (a hockey-online link stays or ends exactly as there; links and the number of fields are not touched), then its mode and both teams; answers the state. `home` / `away` are team ids of the class for a slot with one game and win over the automatic entry (not for the U11). Refusals change nothing. Its own come first: 409 `test_running` (end the test game or practice first), 409 `confirm_needed` `{game: {home, guest, start}, confirm}` (a game waits with its warm-up, planned or running, also while it is only in its file after a restart without the time; `start` in epoch ms, null for a countdown by hand; send `confirm` back after the question, another warm-up since asks again), 409 `confirm_needed` `{shootout: true, game: {home, guest, score: [h, g]}, confirm}` (a tied knockout game of U13, U20 or U15 that ended without its shootout, also after "Spiel beenden" and from its save after a restart; a group game asks nothing; `shootout_open` above), 409 `teams_open` (a side is not certain: send `home` and `away`), 404 `unknown_slot`, 422 `bad_team` (two different teams of this class). Then the guard of every route: 409 `game_begun`, 409 `stored_game` (above; tokens joined with a comma) |
| POST | `/api/cup/clock` | operator, same origin | `{division, clock: "stop" \| "running"}`: how the next games of U13, U20 or U15 are timed (default `running`); the game on the board keeps its mode. 422 `fixed_clock` for U11 |
| POST | `/api/cup/settings` | admin, same origin | `{hidden}`: the tile on the start page |
| POST | `/api/cup/call` | operator, same origin | `{id, answer: "declined"}`: "Nein" to a call of the tournament console (AC21): it is not asked again and the console is told; nothing else changes. Answers the state; 404 `unknown_call`. "Laden" is `POST /api/cup/load` with the call's `slot` |
| POST | `/api/cup/connect` | operator, same origin | `{slot}`: "Mit Spielbericht verbinden" (#549 AC2): the game whose fixture is offered once it is on the board (see below), `slot: null` cancels the choice and withdraws its offer. Answers the state; 404 `unknown_slot`, 422 `time_only` (U11) |
| POST | `/api/cup/connect-all` | operator, same origin | `{on}` (a boolean): "Turnier mit HockeyOnline verbinden" (#607): on, every U13, U15 and U20 game put on the board (a load, "Nächstes Spiel", the console's "Laden", "Spiel fortsetzen", the restore after a restart) is offered as if `connect` had chosen it; off, an open offer of a game not chosen is withdrawn and the choice by game counts again. Kept in `cup.json`; off by default and off while the cup tile is off. Answers as `GET /api/cup`, whose `connect_all` is the switch as it works now; 422 for anything but a boolean |
| POST | `/api/cup/reset` | operator, same origin | `{slot}`: resets a played game (#549 AC7): its saved games (the archive; its stored game goes as "Verwerfen" sends it, so `GET /api/game/saved` no longer offers it), its counted U11 scores, its signed scoresheet mark and a pick of it (`connect`) are removed, so it can be played and connected again (nothing is offered until it is chosen again). When it was the game loaded last, `next` is worked out from the plan as if it had never been loaded; a reset of an earlier game leaves `next` as it is. Answers `{cup, archive}` as the two GETs; 404 `unknown_slot`, 409 `on_board` (the game is on the board: load another first), 409 `busy` (U11 scores still going out) |
| POST | `/api/cup/reset-all` | operator, same origin | `{pin}`: "Testlauf zurücksetzen" (#549 AC7): the same for every game of the cup, the whole archive and every pick included; needs the admin PIN (403 wrong, 429 after too many). 409 `on_board` while a cup game is on the board |
| POST | `/api/cup/fields/{field}/score` | operator, same origin | `{side: "home" \| "away", delta: 1 \| -1, request_id, game?}` (#550): one goal more or less for one side of the game on field `field` (`"1"` to `"3"`, the plan's `rink`) of the U11 slot on the board, kept with the results of the U11 on the card (`cup-results.json`, beside the games of #476). `request_id` (8 to 64 of `A-Za-z0-9_-`, new for every step) counts once: the same id again answers as now and counts nothing, also after a restart (the last 256 ids are kept); the same id for another step is 409 `request_reused`. `game`, when given, must be the game on that field now (409 `other_game`: a step meant for the slot before never lands on the next). 404 `unknown_field` (no game on that field in the slot), 409 `no_slot` (no U11 slot on the board), `busy` (its result is on its way), `has_result` (somebody else's result is stored). Answers `{field, game, home, away, phase}`. Nothing of it reaches the board. The Spiel page of a U11 slot calls it, for live scores being off, stale or out of reach; `app.state.cup_field_step` is the same step without HTTP. The authoritative score of the scorer phones comes from hockey-online (owner rule 2026-12-26, tk-relay-protocol 9.15 `GET /api/tk/v1/devices/self/cup-live`): an absolute score per cup game with hockey-online's rev, put into the same store without a route (`app.state.cup_score_state`, stadionuhr/api_cup_results.py); a newer rev replaces the panel's score, an older one is ignored. The poller is stadionuhr/horelay/cup_live.py (#554): an enrolled clock with the cup tile on polls while a U11 slot is on the board or within the window of a U11 day (30 min before its first game to 60 min after its last), as often as hockey-online's `pollS` says; rev 0, `on` false, a 404 or 405, no answer and a game no longer listed keep the score, and a hand change stands until a higher rev. `state()["cup"]["results"]` rows carry `source`: `ho` or `panel`; with a U11 slot on the board `state()["cup_live"]` is `{phase}`: `waiting`, `live`, `off`, `offline`, `revoked` or `not_enrolled` |
| POST | `/api/cup/results/score` | operator, same origin | `{game, side, delta: 1 \| -1, shootout?, request_id?}`: the same step by game id, for the U11 results page (#476); `request_id` as above (#550) |
| GET | `/api/cup/archive` | operator | `{games, error}`: the games of the cup played on this clock (AC22), oldest first, without their entries: `[{key, slot, division, division_name, stage, label, nos, games, time_only, teams, status, score, shootout, started_at, ended_at, saved_at}]`. `key` is `<slot>-<game number>` (`u13-g1-7`); `status` `open` (on the board), `finished`, `aborted` ("Spiel abbrechen"), `interrupted` (left before its end: the next game, "Neues Spiel", a restart), `discarded` ("Verwerfen" of the stored game); `teams` `{home, guest}` each `{name, short}`; `score` `{home, guest}`; `shootout` `{home: [bool], guest: [bool], winner}` or null. `error`: `write`, `full` or `truncated` while the last write failed, else null |
| GET | `/api/cup/archive/{key}` | operator | one game with `by_period` `[{period, home, guest}]`, `periods_exact`, `period_s`, `times_ok`, `skipped` (journal lines it could not read), its journal `entries` (player names left out) and `rows`: goals, penalties, time-outs, goalie changes and period marks in order with the corrections applied (`{period, clock, tod, kind, type, team, number, assists, minutes, penalty, score, reason}`). 404 `unknown_game` |
| GET | `/api/cup/archive/{key}.json`, `/api/cup/archive/{key}.csv` | operator | the game as a download (the panel has no download key since #549 AC6: the route stays); the CSV has one line per row (`;`, UTF-8 with BOM) and a last line with the score |
| GET | `/api/cup/archive/all.json`, `/api/cup/archive/all.csv` | operator | every game of the tournament as one download |
| DELETE | `/api/cup/archive/{key}` | admin, same origin | removes one game (the Admin card asks first); answers as the list. Nothing else ever deletes a game |

While the game on the board was loaded from the cup, `state()["cup"]` is `{slot, next, division, division_name, tournament, stage, label, games, nos, penalty_stop, effective_end, shootout, epoch}`; the key is absent otherwise and ends with the next new game; `POST /api/game/restore` of that stored game brings it back, also out of a practice. `tournament` is the slug of the tournament in hockey-online (`celticscup2026`) and `games` its fixtures, `[{id, no, rink, home, away}]` as in `GET /api/cup`: `id` (`u13-g1`) never changes and names the game together with the class and the slug. `slot` is the id of the first game of the slot, `next` the slot after it (or null): "Nächstes Spiel" sends that id, so a repeated request never skips a game. `nos` are the numbers of its games in the class; `penalty_stop` is true for U13, U20 and U15 (the operator stops the clock for a penalty: the penalty dialog says so). `effective_end` is true in the final of U13, U20 and U15 with running time (the panel reminds at 2:00 left, it never stops the clock); `shootout` is `"panel"` for a knockout game of U13, U20, U15 (a tie is decided on the shootout page), `"sheet"` for the U11 (on the scoresheet), else null. The modes are `CUP_1X20_STOP` and `CUP_1X20_RUN`, for the U20 `CUP_U20_1X20_STOP` and `CUP_U20_1X20_RUN` (1 x 20 min, no time-outs, no overtime, no shift horn; they are not in `GET /api/presets`) and the existing `U11_TURNIER_GRUPPE` and `U11_TURNIER_PLATZ`.

**The scoresheet is connected by hand (U13, U15, U20; AC15 to AC18, #549 AC1 and AC2, stadionuhr/horelay/cup_offer.py, hockey-online protocol 9.12):** a cup game on the board is never offered by itself, unless the tournament switch is on (`POST /api/cup/connect-all`, #607): then every game of U13, U15 and U20 on the board counts as chosen, with every rule below (U11 never, a signed scoresheet not again, the game before ends first, a restart polls the stored offer first, a fixture refused with 409 not again). "Mit Spielbericht verbinden" (`POST /api/cup/connect` with the slot) chooses the game; the clock then offers its fixture with its device token (`POST /api/tk/v1/offers` with `cup: {club, slug, fixtureId}`) while that game is on the board, polls the offer every 10 s and takes the link the fixture's scoresheet made: no code. A game chosen ahead of the board is offered once it is loaded, never before; the choice stays until another `connect` replaces it or `slot: null` withdraws it (other games, "Neues Spiel" and a restart in between keep it), and it is offered only while its game is on the board. U11 is time only: it cannot be chosen (422 `time_only`) and nothing is offered. A load of another game, a reset or a mode first withdraws the offer (kept in `ho-relay/cup-offer.json` until hockey-online confirmed it, also across a restart) and ends a link made for an earlier fixture once its entries went out (at most 8 s); a link made for the game on the board is never ended. After a restart with the game on the board the stored offer is polled first. A scoresheet signed on this clock is not offered again unless the public copy shows the fixture planned again (a test run thrown away). A game ended by "Spiel abbrechen" counts as not played: it is the next one again. `state()["cup"]["link"]` is `{fixture, phase, note, warn, wanted}` for U13, U15 and U20: `wanted` the fixture chosen (or null); `phase` `idle` (nothing chosen for the game on the board), `connected`, `code` (a link by code holds the field), `offered`, `connecting` or `off`; `note` why not (`not_enrolled`, `revoked`, `old_server` (a hockey-online without the fixture offers: the code is used), `offers_off`, `quota`, `refused`, `final`, `stopped`, `budget`, `test`, `disco`, `fields`) or `offline`; `warn` is true once the game's clock ran without a connected scoresheet. The clock never waits for any of it; the code stays one tap away.

**The console calls the clock (AC21, hockey-online protocol 9.13, #2084):** unless the cup tile is switched off, the clock reads the calls of the tournament console with its device token (`GET /api/tk/v1/devices/self/cup-calls`, every `pollS` of the answer: 15 s from 27 to 29 December, 300 s before, 3600 s otherwise; after a failed read at least 60 s; 404, as on hockey-online without the route, is no calls, logged once, again after 10 minutes; 401 stops). The league route `/api/tk/v1/devices/self/calls` is unchanged. Calls reach only a clock enrolled with the rink's venue ("Türkheim - Sieben-Schwaben Stadion"). While a call for a fixture of this cup waits, `state()["cup_call"]` is `{id, slot, division, division_name, nos, label, games, teams, pick, time_only}` (`teams` the call's teams as named by the plan, `pick` their ids when they differ from the plan's, sent with the load); the panel asks "HockeyOnline: U13, Spiel 3 laden?" on every page. "Laden" is the normal `POST /api/cup/load` with all its questions; once the game is on the board the call is answered `loaded` (also when it was loaded by hand), and the automatic link above takes over; a U11 slot loads as time only. "Nein" answers `declined`; an answer that does not get through is sent again until the call expires, and the question is never asked again. No answer changes nothing: the question goes at the call's `expiresAt` (counted from the server's `serverNow`), or 2 minutes after the clock last read it. The call itself never touches the board, the clock or the horn (stadionuhr/horelay/offer_client.py `cup_calls`, `answer_cup_call`; stadionuhr/horelay/cup_offer.py).

**Time only (U11):** while a U11 slot is on the board, `state()["time_only"]` is true (absent otherwise). The routes that enter goals, penalties and other game events answer 409 `multi_field`, as with several paired fields; the board has neutral names. Nothing of the game reaches a scoresheet, also with a link on, as in a practice (#441): no entry, no anchor, no clock info, no offer of a game; its journal entries carry `"local": true` and its save `"time_only": "yes"`. The link stays and goes on with the next game.

**After a restart** the game loaded last is on the board again, at its start, in the mode, with the teams and colours it was loaded with, also when a stored game is offered; the guard asks about that one as everywhere (`POST /api/pregame/begin`, a clock start). It ends when the operator picks a mode, takes over another game or resumes another one, and from 2026-12-31 on.

**Eisplan:** on 28. and 29.12.2026 the entries of `GET /api/eisplan` hold the games of the cup, one per slot, in place of the feed's entries for them (docs/SPEC.md 4.12), also without a feed. Such an entry has `type` `"cup"`, `mode_kind` `"game"`, `mode`, `faceoff` null and `cup: {slot, division, division_name, nos, label, games}`. It is loaded with `POST /api/cup/load` and its `cup.slot`; `POST /api/eisplan/adopt` answers 409 `cup_game` for it.

**Games played (AC22):** every game of the cup played on this clock, U11 slots included, is kept in `<data>/cup-archive/<slot>-<number>.json`: tournament, class, numbers, fields, teams, score and score per period, shootout, its journal entries (goals and penalties with game time and number as entered, corrections, time-outs, period marks, the clock's runs), start and end time and status. The journal keeps only its last 60 games; this file is never removed by the clock, only with `DELETE` above. A thread of its own writes it once a second while the game's journal grows (every entry is already on the card through the journal, so a power cut loses nothing the journal has; at start an open game is read again from the journal), when the game leaves the board and at shutdown. It never takes the board's lock and never waits on the board; a failed write (a full card) is `state()["cup_archive"]` `{error}` (absent while writing works), the game goes on and it is tried again. A journal line it cannot read is skipped and counted, a pass that fails never ends the thread (and a thread that ended is started again), and a kept game whose journal is not on this card (a backup, a pruned journal) keeps its entries and score; an open one becomes `interrupted`. Bounded: at most 5000 entries per game (beyond that `truncated`) and 500 games; a busy U13 game is about 40 KB, a cup day about 1 MB. Player names are not kept and not logged. The relay sends exactly what it sent before.

### Backup and restore

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/backup` | admin; with `secrets=1` admin session (PIN) | a ZIP, streamed. `?media=1` adds `sounds/index.json` and every audio file. `?secrets=1&confirm=export-secrets` adds the secret sections (403 for a token) |
| POST | `/api/restore` | admin; with `secrets=1` admin session (PIN) | body: the ZIP (`Content-Type: application/zip`, at most 1 GiB). `?secrets=1&confirm=export-secrets` imports secret sections from a bundle that has them (403 for a token). `?confirm_tx_on_start=1` is needed when the bundle switches `tx_on_start` on |

The ZIP holds `manifest.json` (format `stadionuhr-backup`, version 1, created, flags, size and SHA-256 of every member; `game_top`:
the highest game number given so far, #433, optional: the restored device goes on above it)
and only these members: `config.json`, `soundboard.json` (tiles, playlists, event bindings), `music-sync.json` (the ids the music sync made),
`sound-settings.json` (output device, duck level, stoppage delay, volume), `lights-settings.json`, `lights-owned.json`, `teams.json` (team
library), `crests/<id>.png|svg`, `logo.png|svg`, `cup-archive/<slot>-<number>.json` (the games of the cup, AC22) and, with media, `sounds/index.json` and `sounds/<id>.<ext>`. Custom game
modes are part of `config.json`.

**Secrets** are never exported by default. They are exactly the listed top-level sections of `config.json`: `pin` (the
admin PIN hash), `api_tokens` (token hashes), `devices` (paired devices with their token hashes), and the reserved
names `override`, `override_code`, `override_pin`, plus `hd_key` (the hockeydata key set in Admin; an older
`hockeydata_key` is restored as `hd_key`), `shelly_pass`, `eisplan`, `ho_relay` (the hockey-online relay link with its
pi token) and `ho_device` (the hockey-online device enrollment with its device token) and `signage` (the paired signage screens with their tokens). Nothing else is secret, whatever its
name or content says: custom modes named "Salt Lake Cup", "Token Turnier" or "Hash" are normal configuration and are
exported and restored like any other mode (also as `default_preset`). Spotify
credentials, a hockeydata key from the environment variable or the code, and `game.json` (the running game) are never part of a backup.

**Restore** is refused while the game clock runs (409 `clock_running`). Before anything changes, every member is
checked: names from the list only (exact match: no paths, no `..`, no trailing newline, no symlinks, no duplicates),
size limits, every member readable (a bad CRC, an encrypted member, an unknown compression method or a local header
name that differs from the directory is 422), the manifest checksums, the JSON shape, PNG/SVG and audio magic bytes, safe
SVG, `teams.json` against the team routes (every entry an object with a name of 1 to 48 characters, a short name of
at most 5, a `#rrggbb` colour, a crest id or null, boolean flags, a number for `used_at`, no other fields, at most 200
entries), and `config.json` against the same limits as the routes that write it (`/api/config`, custom modes, teams,
and the secret records): an unknown section, a value out of range or a `default_preset` that names no mode is 422. A failed
check is 422 `bad_backup` (413 `too_large`) and nothing is touched. A `config.json` from before 2026-11-23 may still carry
`tx_on_start`: it is accepted and ignored (TX is always on, there is no switch and no confirmation). The test mode
(`test_mode`, issue #223) is state of this device: a backup leaves it out, a bundle that still has it is checked against
its shape and ignored, and the restore keeps the device's own value (a device in test mode stays in it, also after a
restart). Then the game clock is held stopped until the restore is done (`POST /api/clock/start`,
`/api/clock/toggle` and the remote start command answer 409), the current state is saved automatically to
`<data>/backups/config-<UTC>.zip` (with secrets, it stays on the Pi; the newest 10 are kept) and the sections are
applied through their owners: missing audio files are added (new ids, the board is rewired to them; existing sounds are
never deleted), the board, sound settings, light settings, team library, crests (added), logo, the games of the cup (added: a game that is here is never replaced or removed, so a restore of an older backup keeps the newer games), then `config.json`.
Secret sections of the current config are kept unless the request comes from the PIN-unlocked admin area, says
`secrets=1&confirm=export-secrets` and the bundle carries them; a token restore always keeps them. `public_url` is
applied only by a restore from the PIN-unlocked admin area; a token restore keeps the current value (or its absence)
and names it in `kept`. If a step fails, the automatic backup is applied again store by store, with the rights of the
failed restore: its secrets come back only if the failed restore imported secrets (a token revoked or a PIN changed
while a token restore ran stays revoked or changed), its `public_url` only if it came from the admin area. What the
automatic backup did not have is removed (a team library file that
did not exist, crests and audio files the failed restore added). The answer is 500 `restore_failed` with
`rolled_back` (true only if every store came back) and `not_rolled_back` (the stores that did not, e.g. `["lights"]`).
`lights-owned.json` is not restored (runtime state of the Daslight buttons).

Answer: `{ok, auto_backup, changed: {media?, soundboard, sound_settings, lights, teams, crests, logo, config}, config_keys,
secrets: "kept"|"imported"|"none", kept, media: {added, present, rejected}|null, skipped, warnings,
restart_recommended}`. `kept` lists the `config.json` sections of the bundle that this restore was not allowed to apply
and that differ from the current value (secret sections without `secrets=1`, `public_url` with a token). `restart_recommended` is true when `default_preset` changed (it is read at start).

```sh
curl -s -H "Authorization: Bearer $STADIONUHR_TOKEN" -H "Content-Type: application/zip" \
     --data-binary @backup.zip $STADIONUHR_URL/api/restore
```
