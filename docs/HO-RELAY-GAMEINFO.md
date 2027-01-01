# hockey-online relay: game info and clock info (proposal, protocol tk.v3)

Status: **proposal** of the StadionUhr side (issue #335), for hockey-online #1943, 2026-12-12. Additive to hockey-online
`docs/architecture/tk-relay-protocol.md` (v1 and v2, main c4e8b438). Nothing in v1 or v2 changes. Test vectors for both
sides: [`ho-relay-gameinfo-vectors.json`](ho-relay-gameinfo-vectors.json).

Goal: once a StadionUhr is linked to a hockey-online game, the clock shows the game's team names, team colours, crests
and player names, and later changes on hockey-online reach the clock without a new pairing. In the other direction the
StadionUhr tells hockey-online how its clock counts (#1943: the host takes the clock direction from the clock).

## 1. Principle

* **Additive and optional.** A new subprotocol `tk.v3` carries three new message types. A relay, host or Pi that does not
  speak v3 never sends or receives them; every v1 and v2 rule stays as it is.
* **Advisory display data, never game data.** Game info changes nothing in the game, the journal, the entries or the
  results. The host stays the only writer of the game (D144); the Pi only shows what it gets.
* **Latest wins.** The relay keeps only the latest game info (with its rosters) and the latest clock info, like the clock
  anchor (4.3): no entry, no seq, no result, no event log.

## 2. Negotiation

The client offers `tk.v3, tk.v2, tk.v1` (the host before its `tk.host.<token>`; the Pi next to its `Authorization`). The
relay selects `tk.v3` only while a switch (proposed: `TK_RELAY_V3` = `"on"`) is on, else v2 or v1 as today. The welcome
says it: `{"t":"welcome","v":3,...}`. v3 is v2 plus the messages of section 3: every v2 entry type is allowed on a v3
socket.

* The relay forwards a host's `game-info` and `roster` only to a v3 Pi, and a Pi's `clock-info` only to a v3 host. To an
  older peer it sends nothing new: an older Pi or host keeps working unchanged.
* A v1 or v2 socket that sends a v3 type gets `error bad-frame` as today (unknown `t`).

## 3. Messages

All three are text frames of one JSON object, at most 4,096 bytes UTF-8 (the existing frame limit in both directions to
the Pi). Every key below is required and checked; a receiver **ignores keys it does not know** (like every other
frame of the protocol), so a later version can add keys. A sender sends exactly the keys below.

### 3.1 `game-info` (host to relay to Pi)

```json
{"t":"game-info","rev":1797000000000,"game":"6f1c2a3e-4b5d-4e6f-8a7b-9c0d1e2f3a4b",
 "home":{"name":"EV Füssen","short":"EVF","bg":"#c8102e","ink":"#ffffff","logo":"/logos/team/62649.png"},
 "guest":{"name":"ESV Türkheim","short":"ESVT","bg":"#08255a","ink":"#ffffff","logo":null},
 "rosters":2}
```

| Key | Value |
|---|---|
| `rev` | integer 1 to 2^53 - 1. Increases with every change of this message or of a roster of the game. Proposed: the host's `Date.now()` of the change (monotonic across a reload or another browser taking the link over). |
| `game` | string 1 to 64 of `[A-Za-z0-9_-]`: the hockey-online game this info belongs to. **The host sends the game's HockeyData uuid, else its public id** (the 22 characters of `/api/live/v1/<publicId>`), never another local id: the Pi uses the data only for the game it reads by that id. A uuid is compared without case, a public id exactly. (The Pi also takes the live snapshot's `gameId`, so an older host still works.) A carried link (4.7, #1896) sends a new `game` for the next game. |
| `home`, `guest` | a team, below. `home` and `guest` as in the v2 entries (the host maps them to A and B). |
| `rosters` | integer 0 to 16: how many `roster` frames of this `rev` follow (0: no lineup known). |

A team is an object with these keys:

| Key | Value |
|---|---|
| `name` | string, 1 to 48 characters once cleaned: the full team name. **Cleaning** (every name and short name, team and player): control, format, bidi, private-use and other C* characters removed, every run of whitespace one space, trimmed; empty after that is refused. |
| `short` | string, 1 to 12 characters once cleaned, or null: the short name or abbreviation (the clock's board shows at most 5). |
| `bg` | `"#rrggbb"` (hex digits in either case; the Pi lower-cases) or null: the team's colour (jersey or primary). |
| `ink` | `"#rrggbb"` or null: a text colour readable on `bg`. Advisory: the clock checks the contrast itself (WCAG AA 4.5:1) and picks its own ink when it fails. |
| `logo` | null or a **path** on the hockey-online origin the link was made at, PNG only: `/logos/team/<1 to 9 digits>.png` or `/logos/up/<1 to 9 digits>/<64 hex>.png` (the routes the StadionUhr P1 reader already uses). Matched in full (a trailing newline or anything after `.png` is refused). Never an absolute URL, never SVG. |

### 3.2 `roster` (host to relay to Pi)

```json
{"t":"roster","rev":1797000000000,"team":"home","part":1,"parts":1,
 "players":[{"n":1,"name":"Max Keller","pos":"G"},{"n":17,"name":"Lukas Brandl","pos":"F"},{"n":4,"name":"Jonas Weiß","pos":"D"}]}
```

| Key | Value |
|---|---|
| `rev` | the `rev` of the `game-info` it belongs to. |
| `team` | `"home"` or `"guest"`. |
| `part`, `parts` | integers, 1 <= `part` <= `parts` <= 8: a team's lineup split over frames so each stays under 4,096 bytes. |
| `players` | 0 to 40 players, each `{n, name, pos}`: `n` the jersey integer 0 to 99 (unique within the team over all parts), `name` 1 to 60 characters once cleaned, `pos` `"G"`, `"D"`, `"F"` or null. |

The sum of `parts` over both teams equals the `rosters` of the game info. A team without a lineup sends no roster frame:
once every announced frame of a revision has come, a team none of them named has no lineup any more (the Pi drops the
old one).

### 3.3 `clock-info` (Pi to relay to host)

```json
{"t":"clock-info","rev":42,"dir":"down","periodS":1200}
```

| Key | Value |
|---|---|
| `rev` | integer 1 to 2^31: increases with every new clock info (the Pi's anchor counter, which survives restarts). Latest wins at the relay: a `rev` not higher than the stored one is ignored. |
| `dir` | `"up"` or `"down"`: how the StadionUhr shows the period time. |
| `periodS` | integer 60 to 3600: the regular period length in seconds. |

Sent once after each v3 welcome and whenever either value changes. Game time on the wire stays counting up (`gs`,
`gsMs`); `dir` only says how the clock shows it.

## 4. Relay rules (proposal)

1. `game-info`, `roster`: host only (else `error role`); `clock-info`: Pi only. Shape wrong: `error invalid`.
2. The relay stores the latest `game-info` and the `roster` frames of the same `rev`. A `game-info` with another `game`,
   or the same `game` and a higher `rev`, replaces the stored one and drops its rosters. A `game-info` with the same
   `game` and a `rev` not higher than the stored one is ignored (not stored, not forwarded). A `roster` whose `rev` is not
   the stored game info's is ignored.
3. Forwarding: each stored frame goes to a connected v3 Pi at once. Right after a v3 Pi's `welcome` the relay sends the
   stored `game-info`, then its `roster` frames in the order stored. Rows: one for the game info and one per roster
   frame, replaced in place (proposed: one row each, keyed by kind and part).
4. `clock-info`: stored when its `rev` is higher (else ignored), forwarded to a connected v3 host, and sent to a v3 host
   right after its `welcome`.
5. Budgets: each frame is one incoming message (1 unit, section 6 of the protocol). A typical game sends 3 frames per
   revision (game info and two rosters) and fewer than 10 revisions, about 30 units. The host debounces: at most one
   revision every 10 seconds; it sends the current revision after each (re)connect and on a change, nothing else.
6. Never logged (names are personal data of the players); the wipe of the link (4.7, section 6) deletes them.

## 5. Host (hockey-online) behaviour

* After a v3 welcome: send the current `game-info` and its `roster` frames; again after every change of team names,
  colours, logos or the lineup (debounced, section 4).
* Teams: the game's names, the colour the team wears in this game as `bg` and its readable ink as `ink`, the logo path
  of the team (`teamLogoUrl` or the uploaded logo path), never a full URL.
* Rosters: the game's lineup per team (dressed players and goalkeepers), jersey and display name.
* `clock-info`: apply `dir` as the game's clock direction (#1943; the scorekeeper's own choice stays possible).

## 6. StadionUhr (Pi) behaviour

Implemented in `stadionuhr/horelay/gameinfo.py` (issue #335):

* Offers `tk.v3, tk.v2, tk.v1`; reads `v` from the welcome. On v1 or v2 nothing in this document happens.
* Checks every known key strictly (section 3, unknown keys ignored); a frame whose known keys do not fit is dropped
  whole, never half trusted.
* Keeps the latest game info (with the rosters of its `rev`) on the card (`<data>/ho-relay/gameinfo.json`), so it
  survives a restart and the link's end: the last known data stays until the next game. It is over when a game info of
  another `game` arrives, when the clock starts a new game while no v3 link is on (no link, or a v1 or v2 link that never
  sends game info), or when the P1 reader links another game (the data is used only for its own `game`: a P1 game copy
  whose uuid (also its snapshot's `gameGuid`), public id or snapshot `gameId` is not that `game` never gets the relay's
  names).
* Team heads: when the team part of a side changes (name, short, colour or logo; not on a roster change and not on a
  resend of the same data), the side takes name, short name (cut to 5), colour and crest. An operator's later edit stays
  until hockey-online changes that team again.
* Crests: only the `logo` path (section 3.1), fetched from the clock's hockey-online origin (`ho_base`, the
  allowlisted host the P1 reader uses: https, a public address, no redirects, at most 1 MB), PNG checked on the bytes
  (signature, IHDR, IEND, at most 2048 x 2048 and 4 megapixels), kept in the clock's crest library (the offline cache):
  a cached path is asked again after a day, a failed fetch is not repeated for 15 minutes, an offline clock keeps the
  cached crest. The logo is part of the team: when hockey-online changes a team (its name, short name, colour or
  logo), the side's crest follows hockey-online again. Without a `logo` the side's crest is removed (never another team's
  crest under the new name, never a crest hockey-online dropped); with one, hockey-online's crest goes back on (from the
  cache). A crest the operator sets on the clock stays until hockey-online changes that team again. A crest that arrives
  after a newer revision came is not applied.
* Player names: next to the number in the Verlauf, the goal scorer sheet and the penalty rows. Where the P1 reader's
  game copy has a lineup for the side, its names win.
* Multi-field mode (more than one field paired): the board takes no team data (the frames are kept, nothing applied).
  Neither over a resumed game held apart from the sheet (#442): whether the board takes team data is asked again right
  before every name and crest goes on, also after a crest download, and once more under the board lock (#589); what was
  held back goes on once the sheet's teams may come again.
* Sends `clock-info` on v3 (count direction of the clock, regular period length).

## 7. What does not change

The pairing (3.1, 3.2, 9), the tokens, the entries (4.2, 4.2a), the anchor (4.3), results, mode, time, end, close codes,
retention and the caps. A v3 relay with an older host or an older Pi behaves exactly like a v2 relay for them.
