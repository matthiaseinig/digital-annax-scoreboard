# Eisplan feed: analysis (2026-11-23)

Basis for issue #19. Source: the club's Google Calendar ICS feed, downloaded by the club, analysed once. The feed URL
contains a private token and is not stored in the repo; it goes into Admin as a secret.

## Format facts

- Google Calendar export, `X-WR-TIMEZONE:Europe/Berlin`, 1.4 MB, **4,443 VEVENTs from 2016 to 2027** (about 400 per
  season). The Pi needs only a window (today, the next days), so parse streaming and drop everything outside it.
- Times:
  - 2,560 entries have UTC (`...Z`) start times;
  - 1,836 have `TZID=Europe/Berlin`;
  - 27 are all-day entries (`VALUE=DATE`);
  - 20 use other zones (Brussels, Belgrade), with VTIMEZONE blocks included.
  
  The parser must handle all four and convert to Europe/Berlin.
- **Recurrence is common:**
  - 773 `RRULE`s (weekly training slots), 911 `EXDATE`s;
  - 1,089 overridden instances (`RECURRENCE-ID`).
  
  Expansion with exceptions is required (python-dateutil `rrulestr` or `recurring_ical_events`).
- Escaped commas (`\,`) and folded lines occur in titles. `DESCRIPTION` is rarely set, sometimes holds a Google Meet
  link or class names; `LOCATION` almost never. Do not show descriptions on the board.
- Titles contain personal names (teachers, renters): never in logs. design decision: the Eisplan is
  visible without login with all details, so `GET /api/eisplan` and `GET /api/eisplan/status` are public (they never
  expose the feed address). The public status shows: configured, "set" and the host (never the URL), last fetch and
  last attempt, the error text (a fixed, redacted reason without any part of the address), the window, the counts
  (events, skipped), stale, truncated and the next retry time. `POST /api/eisplan/refresh` stays operator,
  `POST /api/eisplan/config` stays PIN-session only.

## Entry types and title patterns (season 2025/26)

| Pattern (examples) | Meaning | Suggest |
|---|---|---|
| `Spieltermin: <Klasse> ESVT - <Gegner> Spielbeginn: HH:MM` (also `(Spielbeginn: HH:MM)`), classes U9, U11, U11B, U11C, U13, U15, U17, U20, Senioren | League home game, faceoff time in the title | Game mode of the class, home ESVT, guest from the alias table, pregame countdown to the faceoff time |
| `FS-Spieltermin: ...` | Same, other league / friendly series | as above |
| `Spieltermin: <Klasse> ESVT (Turnier - A\, B\, C) Spielbeginn: ...`, `Spieltermin: U11 Turnier (ESVT\,EVBW\,Musterdorf\,Ulm)`, `U13 Endturnier`, `LTP-Turnier` | Youth tournament day | Youth mode, later tournament mode (#18) with the listed teams |
| `Penalty Cup: <Team A> - <Team B>`, `Celtics Cup`, `Blocker Celtics Cup`, `Hobby Cup` | Club cups (hobby) | Cup/hobby mode, teams from the title |
| `Vorbereitungsspiel Senioren ...` | Friendly | Senior mode |
| `... PlayOff VF`, `PlayOff Halbfinale`, `(Achtelfinale / Abstieg)` | Playoff games | Senior mode with OT/SO rules of the playoffs |
| `Ausweichtermin ...` | Reserve slot | Nothing (or "possible game") |
| `Öffentlicher Lauf`, `Publikumslauf` | Public skating | Freier Lauf |
| `Schlittschuhnacht` | Ice disco | Eisdisco |
| `Eiskunstlauf ...`, `Eiskunstlauf - Training`, `Eislaufschule ...` | Figure skating and skating school (music, no game clock) | Eiskunstlauf (issue #20) |
| `<Klasse> Training`, `Torwarttraining` (a title with "Training") | Training (music, no game clock) | Training (#244) |
| `Eistanz`, school and club rentals | Rentals | Nothing; idle clock |

## Club aliases seen

ESVT = ESV Türkheim (home), EVBW / Bad Wörishofen, Musterdorf (also "Musterdorf 1b"), Kaufbeuren, Burgau, Senden/MM,
Königsbrunn, Pfronten (also "EV Pfronten"), Ulm (also "Ulm/Burgau"), Lindau, Lechbruck, Schongau, Sonthofen, Würzburg,
Oberstdorf, Fürstenfeldbruck (also "EV Fürstenfeldbruck"), Ravensburg (also "EV Ravensburg"), Reichersbeuern
("SC Reichersbeuern"), Augsburg, Kempten, Peißenberg, Dachau, Waldkraiburg, Inzell ("DEC Inzell Frillensee"),
München/Germering, Memmingen (MM). The club's "ERZiel Echtbruck" is most likely **Lechbruck** (ERC Lechbruck), which
appears often; there is also "TSV Ettringen" as an ice rental.

**Decision (2026-11-23): aliases live on the club in the team library.** Each club keeps its official
hockeydata abbreviation (e.g. Türkheim = `TUR`) plus a list of aliases used elsewhere (`ESVT`, "ESV Türkheim", ...).
Every matched game teaches the library: when an Eisplan title, a hockey-online game or a manual pick links a text to a
club, the text is added as an alias (with a confirmation on first use), so matching, crests and colours get better game
by game.

So the parser needs:
- an alias table (abbreviation and spelling variants to club), editable in Admin and seeded from the team library;
- the "/" in "Ulm/Burgau" and "Senden/MM" marks joint teams: keep the text as the team name and map it if an alias
  exists.

## Refresh (club rule)

- The current day: at display start and at least 4 times a day.
- Future days: once a day.
- One summary log line per refresh (counts only). Keep the last good copy for offline use. No conditional GET
  (implementation decision): every download is complete, so the window (yesterday to 60 days ahead) is always
  recomputed from the feed itself; at one download every 6 hours the saving would be small.
- Note: Google refused the download from the cloud container ("automated queries"); from the rink network this is not
  expected, but the Pi must back off (hours, not minutes) on a refusal.

## Feed address, backup and restore (implementation, stadionuhr/eisplan)

- The address must be a public https address with a host name: IP literals are refused when it is saved, and every
  connection (also after a redirect) is refused when the name resolves to a loopback, private, link-local or other
  non-public address. The status then shows "the feed address is not allowed".
- Saving the same address again changes nothing (plan, cache and back-off stay). After a change, the next download
  waits for the one-minute gap after the last one.
- The address is a secret section of config.json (`eisplan` in `SECRET_TOP`, backup.py). A restore that imports
  secrets replaces all secret sections with those of the bundle, so restoring a secrets bundle made before the
  Eisplan was set up (or without it) **removes the feed address**, like the PIN, API tokens and paired devices of that
  bundle replace the current ones. This is intended: set the address again in Admin afterwards. A restore without
  secrets keeps the current address. Whenever the address changes or disappears, the plan of the old feed is no longer
  shown.
- One malformed entry in the feed (no start, broken repeat rule or exception date) is left out and counted in the
  status (`skipped`); it never fails the refresh. A repeat rule that would never end or never match (an interval of 0
  or above 1000, more than 10000 repeats, a day like 30 February or 31 April, an out-of-range position, more than 1000
  extra or exception dates) counts as malformed. A broken moved instance (RECURRENCE-ID) drops only itself; the series
  keeps its regular date; the same holds for a moved instance with a broken exception or extra date. More than 5000
  entries in the window or more than 10000 series in the feed fails the refresh (the last good plan stays). When the 20
  second parse deadline hits (for example after several slow series), the events of the series read so far are kept and
  the status shows `truncated: true`; only if not even one series was read does the refresh fail.
- The feed is parsed in a separate child process (stadionuhr/eisplan/isolate.py and child.py) that gets only the
  downloaded bytes (no address, no environment). It is killed after 30 seconds; on the Pi (Linux) it also runs with a
  256 MB address-space limit. A series that takes more than 2 seconds on its own is left out like a malformed one. If
  the child is killed (time, or more than 16 MB of output, which kills it at once) the status shows "the feed could not
  be read in time"; if it exits with an error it shows "the feed reader failed to start". The last good plan stays and
  the usual back-off applies. Shutting the server down kills a running child. The extra cost is a new Python process
  per download (about 0.1 s on a Mac, every 6 hours).
- Addresses with control characters are refused when saved. The name lookup counts against the overall 60 second
  download limit (at most two lookups at once). IPv6 answers that carry an IPv4 address (IPv4-mapped, NAT64
  64:ff9b::/96) are judged by that IPv4 address; IPv4-compatible, IPv4-translated (::ffff:0:0:0/96), 6to4 and Teredo
  answers are refused.
