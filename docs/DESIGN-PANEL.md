# Design: StadionUhr touch panel

Status: draft 2026-11-21. Target release 0.3.0.

## 1. Goal

A small standalone device: Raspberry Pi plus touch screen, no keyboard, no mouse. It boots straight into the
operator panel, runs the scoreboard fully offline, and can be operated from phones or laptops on the LAN.
Later it links to hockey-online, so official games scored there drive the board automatically.

Principles:

1. **Simple by default.** The game page shows only what a timekeeper needs during a game. Everything else sits
   one level deeper, admin functions behind a PIN.
2. **Offline first.** Every game function works without internet. hockey-online is an optional source.
3. **German by default**, English selectable.
4. **Same look as hockey-online** (colors, typography, timekeeper layout).
5. **Nothing is lost.** Game state autosaves, so a power cut resumes the game.

## 2. Roles and access

| Role | Who | Can do |
|---|---|---|
| Operator | The touch panel itself (requests from localhost), and any device that scanned the remote QR code | Run the game: clock, score, penalties, timeouts, horn, game mode |
| Viewer | Any other device on the LAN | See the live board, nothing else |
| Admin | Operator plus PIN, unlock lasts 10 minutes | Remote QR code, signal assistant, own commands, experimental, system settings |

* The QR code holds a URL with a one-time pairing token. Scanning it gives that device an operator cookie.
  Admin can revoke all paired devices.
* The admin PIN is set on first start (default `0000` until changed, the panel nags until it is changed).

## 3. Screens

Baseline 1280×720 landscape (Raspberry Pi Touch Display 2), scales down to 800×480 and up to desktop.
Never scrolls on the panel. Touch targets at least 56 px. Bottom tab bar on the panel, same layout remotely.

**The top bar rule (issue #67).** Every route and every full-screen view has the top bar, except the screensaver: Home, the tabs,
play/pause, volume, hall light, HUPE (the horn), the clock and the shutdown button, plus the warning chip and the relay chip when they have something to say. This holds
for the board preview ("Anzeige"), the Eismeister page, the God mode, the Admin pages, the signal assistant (lab) and the test game as for
the Spiel page; a new route gets the bar without doing anything, and a route must not hide it (no bare flag, no full-window overlay
outside a dialog). A viewer device gets the bar without the operator controls: the clock and the warning chip, no Home, no tabs, no volume,
hall light or horn. The only exceptions are the screensaver, the shutdown screen and the trainer phone page (`/trainer`, `data-bare`: a page of its own with its own
header and "Beenden"). A page a person can land on outside the panel (an expired pairing link, the emergency sheet's error, "net-keep") is
never a dead end: it has a "Zur Startseite" link to `/panel`. Dialogs keep their own close button and may cover the bar. The volume is the bar's button on every page; no page has an
in-page master volume slider. `tests/layout_audit.mjs` walks every route of `app.js` at 1280x800, 800x480 and 390x844 (and the viewer's board
and Eismeister page) and fails when the bar or one of its controls is missing, hidden, outside the window or covered.

**Top bar design (issue #105).** The page entries (Home, Spiel, Musik, Licht, Eisplan, Modus, Mehr) are flat **tabs**: no corners, no box, the six labelled ones equally
wide (issue #193: Eisplan after Licht; **Mehr** is an icon-only "..." button of its own width, its label is the aria-label and the tooltip; on a phone it leads the second row), the active one marked by a 4 px line along its bottom edge (`.tab.active`). Only real actions are **buttons** (boxed, so they never look
like a tab): play/pause (icon only, left of the volume; the Musik tab's main button's one decision, `playerToggle` and `playerButton` in player.js, in this order (no MUSIK STOPP step since issue #372): a Bluetooth phone, only while the live snapshot says one is connected and no own music is audible (AVRCP play/pause, its play state from the snapshot); then the player: red pauses, green plays, disabled without sound. On the Musik tab, the Eismeister page and the Eisdisco pages (disco, free, figure, training), while their player is shown, that page's own selection counts (the selected playlist, USB queue or phone), so the bar and the page's Play send the same request; anywhere else only the snapshot does, and Play resumes the server's current source (`player/play {}`). While a game is on, the player step plays the list bound to the stoppage event (in play) or the intermission event (in a break) instead of the selected one (issue #179, docs/SOUND.md "Play during the game"), and the key's label names the list it starts. A page releases its player when it is left), volume (the speaker shows an X at 0 %, then one arc up to 33 %, two up to 66 %, three above, live), hall light, HUPE, and the
shutdown button right of the clock (icon only; its dialog offers "Neu starten" beside "Herunterfahren" (issue #163), each with its own hold button, the same permission, save and refusals, and every panel's full-screen message says which of the two runs, `shutdown.js`; up to 900 px wide, the 800x480 fallback and the phones, the bar has no room for it and the Start page header carries it instead). The bar is 78 px high and
its buttons are 60 px (`--tb-btn`), so they have 8 px of air above and below (issue #163; with 70 px it was 3 px, and the pages keep their height). The six labelled tabs are equally wide in every state, also with
the relay chip: the minimum of all six columns is what the widest tab needs for its icon and label (`--tab-min`, measured by `app.js` fitBar). The fit order (issue #193, `app.js` fitBar): the chips compress first (the warning to its icon and a short word, "Offline" / "TX aus", the relay chip to its dot and "HO", the warning to its icon alone), only then the tab labels go to icons, then the hall light button leaves the bar (`bar-minimal`) and last play/pause and the shutdown button (`bar-tight`). So with any single chip every tab keeps its label at 1280 px and play/pause stays at 1280x800 and 800x480 (`tests/topbar_ui_check.mjs` iterates every chip kind, hall light on and off, de and en). A phone's bar has two rows from 390 px wide, three at 360 px. The hall light button shows an LED strip at the top with light shining down
(`icons.js` `hall`, readable at 28 to 34 px), centred in the button: the strip is dark and dim when off, lit with a glow on a yellow face when on; switching it OFF asks first (`confirmDialog`, danger
style, top bar only), switching it on never asks. HUPE inverts its colours (blue face, white icon) for as long as it is held (`.pressed`, set
by `hornButton` for pointer, touch and key, and cleared when the press ends outside the button). When the bar is tight the tab labels go
first (`app.js` fitBar, `tabs-short`), then the warning text, a relay text cut to a letter or two becomes "HO" (`relay-short`), and last (`bar-tight`) play/pause and the shutdown button leave the bar (the shutdown button is then in the Start header); play/pause also leaves a phone under 390 px portrait, but stays in the bar at 800x480. The play button is green when it would play and red when it would stop (`--ok` and `--goal-red` with their on-colours). HUPE is as high as every other bar button (60 px, 55 px up to 900 px wide or 560 px high) and twice as wide (8 px less from 701 to 900 px, so every key fits with the widest time, #410; owner decision #299, 2026-12); it goes back to normal width (#309, #390) up to 700 px wide, while the warning chip shows, and while the relay chip shows, so no key leaves the bar (800x480 with the relay chip, German and English, hall light on and off). It stays apart by its blue edge, tint and label. The bar is rebuilt when the role, the admin unlock or the language changes (`createTopbar.sync` key), so the shutdown button and the labels follow without a reload. Tests:
`tests/topbar_ui_check.mjs` (browser), `tests/topbar_check.mjs` (mounting), `tests/layout_audit.mjs` (scenes "top bar").

**Press feedback (issue #184).** One calm style for every key, tile and tab: while pressed the fill is slightly darker (lighter on the dark theme, `--press-filter`) with a 1 px inset edge (`--shadow-pressed`, `--press-edge`), in 80 ms. No coloured glow, no outer shadow, no shift or scale, and the browser's tap highlight is off. Not part of it, by design: HUPE inverts its colours while held (#105), the shutdown and restart hold buttons show their fill, a selected key keeps its ring, and the hall light's yellow glow is the light's state, not a press. The keyboard focus ring (`:focus-visible`) stays. The play and pause symbols are centred in their key within 0.5 px (the triangle optically). Test: `tests/press_style_check.mjs` (browser, mouse and touch at 1280x800 and 800x480).

**Reload after an update (issue #163, `build-watch.js`).** The server names its build in the first message of every WebSocket connection. A page
that was loaded from another build (the `/panel/v/<build>/` prefix of its own scripts) reloads itself, once per target build
(sessionStorage), and only when the server already serves a page of that build. It waits while the game clock runs, the horn is held, a
dialog is open, the full-screen keyboard (`.osk-full`) is open, a text field has the focus or holds a change the page has not saved, the device
shuts down or restarts, or somebody touched the page in the last 3 seconds. Only a field with the attribute `data-autosave`
(Modus and team dialog: the team names; the Lab step names; the penalty name with the on-screen keyboard; the light scene name and entrance song; the USB and team library search boxes) counts as saved on its `change` event;
every other changed field counts until the page is left or the give-up time (no guessing from button text). The focus and
unsaved waits end after 15 minutes without a touch or key (`?givewait=SECONDS` shortens it for tests; a negative, zero or non-numeric value is ignored), so a forgotten page still updates; an open
keyboard never gives up. The panel, the Eismeister page and the trainer page all do it. A module that does not load (the server went down again
right after the reload): in kiosk mode (`?kiosk=1`) `panel.html` tries again after 1, 2, 4 and 8 seconds (counted in sessionStorage, no retry
without it) and then leaves it to the boot fallback; everywhere else (#103) the page never reloads by itself: the boot hint (panel) or a notice
(`trainer.html`, German or English by the browser language) shows a "Neu laden" / "Reload" button. Tests: `tests/build_reload_check.mjs` (browser, a server swapped under open pages), `tests/test_build_reload.py`.

### 3.1 Start (after boot, after "Neues Spiel")

* "Spiel fortsetzen" if an autosaved game exists.
* Issue #193: two columns of mode tiles, read row by row: BEV Standard (Bayernliga, highlighted; its Varianten hold DEB seniors and the two
  friendlies, Freundschaftsspiel 3×20 and kurz 3×15) | Nachwuchs; the Celtics Cup 2026 while it is shown (3.1b; the tiles after it move on by one); Freier Lauf | Eisdisco; Eiskunstlauf | Hobby 2×30; Training | Training mit
  Wechselhupe; saved own modes; Eigener Modus last. A third column on the right is the **Eisplan** (`start-eisplan.js`): the slots of today that
  have not ended and tomorrow's (time, title, age group, the running one marked). A slot with a suggested mode (the one "Übernehmen" would set,
  `slotStart` in eisplan-math.js: a game mode this clock has, or Freier Lauf, Eisdisco, Eiskunstlauf) has a 70 px **Start** button that
  calls the tiles' own start (`applyPreset` / `enterMode`: the same confirmation, nothing replaced silently while a game is on the board; no
  teams are prefilled, that is the start button of the Eisplan tab and the pregame card). A slot without a mode has no button; without a feed the column
  says "Admin > System > Eisplan"; a failed load says so and is tried again. One column on a phone, the Eisplan below the tiles. Operators and
  admins only (a viewer gets the board). The **Eisplan tab** (after Licht, `eisplan.js`) is the full day view of the pregame card's "Tagesplan" as a page (#244): the day buttons above a
  month calendar (`eisplan-calendar.js`) in a left column of a third of the width (300 px at least), the day's rows on the right in a pane that
  scrolls on its own; below 700 px the rows only, the date button opens the calendar in a dialog. The rows are `eisplan-row.js`, one component for
  the Start column, this page and the dialog (start time large with the end below, bold title, real pills under it, the running row on a light yellow
  ground with a yellow bar, "Als Nächstes" as an outlined pill). The start button says what it starts ("Eisdisco starten", "Celtics-Spiel starten",
  `startNameKey` in eisplan-math.js) and keeps the old adopt flow; an entry that starts nothing has no button.
  Checked by `tests/start_eisplan_193_check.mjs`.
* Training mit Wechselhupe has the typical durations (20, 27, 30, 45 min) as buttons under the tile and a fifth button with a stopwatch
  for any other time (issue #163): a dialog with the duration (1 to 90 min in steps of 1 and 5) and the horn interval (10 to 600 s), then
  "Training starten". Nothing is sent before that. It shares its controls with "Dauer und Hupe" on the Spiel page (`trainingmode.js`).
* Eigener Modus: periods, minutes, intermission, timeouts, timeout length, count direction, shift horn and
  interval, horns on/off. Can be saved under a name and appears as a tile.
* No headline (the Home tab already names the page) and no now-playing card (the top bar has play/pause, the Musik page the
  details; issue #106). The page shows the mode tiles and the Eisplan column and nothing else (#202): no "Zurück zum Spiel" key and no
  Licht-Automatik switch (the Spiel tab leads back to the game, the light automation lives on the Licht page and in the game). Only the red bar may
  stand above them: while a game is on the board or a music mode runs it names it and its key just opens that page (nothing is reloaded);
  "Spiel fortsetzen" with Fortsetzen and Verwerfen is for a saved game that is not on the board; on a narrow window the header row holds the shutdown button.
* All tiles are equally tall (every row as tall as the tallest tile); the Eisplan column is not a tile: its own flat surface with a calendar
  header, rows on a time rail, 55 px start keys.

### 3.1b Celtics Cup 2026 (issue #394, `cup.js`, `cup-game.js`, `cup.css`)

* **The tile.** While `GET /api/cup` answers `show: true` (quiet: a failing call means no tile and nothing else changes) the Start grid has the
  tile right after Young Celtics; without it the grid is as before. It opens `#cup`. The cup logo names it (a dark ground in the colours of the logo,
  the picture `cup/celticscup-tile.png`, larger than the tile and cut by it), the dates stand at the bottom right. Its accessible name
  is "Celtics Cup 2026, 28. und 29.12."; the picture has none, so a screen reader reads it once. The focus ring lies above the picture.
* **The cup page** (`#cup`): four large keys U13, U20 (Mon 28.12.), U11, U15 (Tue 29.12.) with the day and the number of games; the
  classes that play today carry the word "Heute". Back leads to the Start page. Under the title the line "Stand hh:mm" or "Ohne
  Internet: gespeicherter Plan" tells whether the public plan was read.
  Below the classes **"Gespielte Spiele"** (`cup-archive.js`, AC22): per class one row per game kept on the clock, "U13, Spiel 1",
  "ESVT 2:1 EVP" (a U11 slot "Nur Zeit") and its status as a pill (läuft, beendet, abgebrochen, unterbrochen, verworfen), and the keys CSV
  and JSON for the whole tournament. A tap opens the game in a dialog: score, per period, then one line per goal, penalty, time-out, goalie
  change and period mark in order (time of the period, what, team, number as entered with assists, score), and CSV and JSON of the game; on
  a phone the team and the score go under the line. No key on the cup page deletes. The Admin card of the cup lists the same games (each
  opens the dialog), the downloads and "Löschen" per game behind a danger question. From 31.12. (`cup.HIDE_FROM`) the Start page keeps the
  tile while the clock holds games of the cup and the Admin switch does not hide it (#477): its kicker reads "Gespielte Spiele" and it opens
  `#cup/saved`, this list alone (read, download; no class, no load, no delete), with the panel's own role. A failed
  write is one red line in the strips of the Spiel page ("Cup-Spiele: Speichern fehlgeschlagen. Das Spiel läuft weiter ..."); it goes
  when writing works again.
* **A class page** (`#cup/u13` and so on): the slots in order, each a row with the start time, both teams with crests (on a light chip,
  so a dark crest stays readable on the dark theme), the label (Finale and so on) and the score when there is one. A side whose team
  is not certain shows its source text in the panel language ("1. der Tabelle"). The U11 shows one to three games per slot with "Feld 1"
  to "Feld 3". The next slot has a blue ring and "Als Nächstes" and is scrolled into view when the page opens; the slot on the board is
  marked "Auf der Uhr". **One tap on a row loads it** and opens the Spiel page. A game on
  the board and a stored one are asked about by the shared dialogs of every route (#442); a game waiting with its warm-up asks first (a danger
  dialog that names its teams and its start), a test game or practice is ended first. A slot with one game that is not a group game also has the key "Teams wählen": a dialog with the teams of the
  class for home and away (preselected with the automatic entries, two different teams), and a game whose teams are not certain opens
  it by itself. Above the rows the setting "Uhr": the keys Stoppzeit and Durchlaufend (the U11 has none: it only reads Durchlaufend),
  valid from the next game loaded. The U11 page has the key "Ergebnisse" in its head.
* **The U11 results** (`#cup/results`, `cup-results.js`, #476): reached by "Ergebnisse" on the U11
  page ("Ergebnisse (2 offen)" in blue while results of games over on this clock are not at HockeyOnline). The slot on the board first,
  then those with something left to send, the rest behind "Alle U11-Spiele". A game is one line on a panel (field and number, both teams
  with a counter of 55 px keys, "QR-Code"), on a phone the two teams one above the other; a status line under it. During the game the
  counters work and nothing is sent ("Das Spiel läuft: es wird nichts gesendet"). Only a game that was played has "Ergebnis senden" (its slot
  ran on this clock and ended, or its planned end has passed; else "Senden erst nach dem Spiel"); it asks with both teams and the result
  and the clock sends it once; "gespeichert" stands only once HockeyOnline said so. Tries end at the game's closing time (120 minutes after
  its planned end): "Nicht gesendet, bitte an der Konsole eintragen". A result of this clock has "Korrigieren", then
  "Korrektur senden" with a question naming the old result; one by QR code or from the tournament office is shown, without counters, and
  stays. Not sent (no network, an older HockeyOnline, a refusal) is said in words; one still on its way that surely never left has "Nicht
  senden". A level game the plan decides by a shootout shows the shootout counters. "QR-Code" opens the game's code, drawn on the panel (`qr.js`), as large as
  the dialog allows, with teams, field and time; it closes with its key, after 2 minutes and with the page, and its address is never shown
  as text or kept. No code opens by itself. Nothing of it is on the board.
* **The requests.** A cup page asks the server to read the public plan (`POST /api/cup/refresh`, when it opens and every 60 s
  while it is open, stopped when it is left); so do the U11 results page and a view of the Eisplan while it shows a day of the cup. The Start page makes the one GET,
  "Nächstes Spiel" one GET before it loads. Nothing else on the panel talks to the cup routes (the Admin switch uses the last answer, or asks once).
* **The Eisplan on 28. and 29.12.** (Start column, Eisplan page, dialog): one row per slot, "U13, Spiel 1" with the teams below it (a U11 slot one line
  per field, "Feld 1: ESVT - EVP"), and a start button that loads the game like a tap on the cup page. An entry without a mode has no button.
* **During a game** (`cup-game.js`, only for a game loaded from the cup, on the Spiel tab): strips at the top of the page, in the
  flow like the Testspiel band (the page below gives them their room, `.view.has-cup` in `cup.css`; never over a control, also at
  800x480 and 390x844). Before the game a **line** names it ("U13, Spiel 1: ESV Türkheim gegen
  EV Bergdorf"; a U11 slot its numbers), and the team keys show whole short names; a **U11 slot** has a strip with the games on
  the fields ("Feld 1 ESVT gegen EVP", with crests) and "Nur Zeit, kein Spielbericht" before the game. Once it has begun the fields are
  rows of the page instead of home and guest (#550, `fieldScores` in `cup-game.js`): "Feld 1" upright at the left, both teams with crest
  and short name, a minus and a plus of 48 to 72 px per side and the score; on a phone home above away, each on one line. Each row has a
  small badge at its top, "Handy" (the score of the scorer phone at HockeyOnline) or "Panel" (by hand), and one line over the rows says
  whether the phone scores come in, on a red ground when not (#554). No penalty
  rows, timeout, goalie, "Alle Strafen" or "Ergebnisse" key; the strip is gone. Every cup game has its length under the clock
  ("Spielzeit 16:00"); during the game the line over the clock does ("U13, Spiel 1"), on a
  phone with the full teams under the clock. The **penalty dialog** of U13, U20 and U15 has "Uhr bei Strafen anhalten" in its head while the clock
  runs (a phone: a line under the title). The **reminder** "Letzte 2 Minuten: effektive Spielzeit, Uhr bei jedem Pfiff anhalten" shows in the final of
  U13, U20, U15 with running time at 2:00 or less left and has a key to hide it for this game; it never stops the clock. At 800x480 the team slab (48 px)
  and the penalty rows (58 px) are lower under it, so both rows stay whole. At the **end**
  of the game the key "Nächstes Spiel" loads the next game of the class (none left: the cup page); it names that game and is locked while
  it loads, so a double tap never skips one; after a period end with a tie in a
  knockout game of U13, U20, U15 the primary key is "Unentschieden: Penaltyschießen" (the existing shootout page then shows by itself);
  in a U11 knockout game one line says that the shootout is recorded on the scoresheet.
* **Admin:** the system page has a card "Celtics Cup 2026" with the switch "Celtics Cup auf der Startseite zeigen".
* Touch sizes: the keys of the strips are 55 px (70 px from 700 px of height; "Ausblenden" 44 px at 800x480), the rows and the class keys are larger. Tests:
  `tests/cup_394_check.mjs` (browser; no request reaches the network: `POST /api/cup/refresh` is answered by the test) and
  `tests/test_cup_394.py`.

### 3.1a Page headings and dialogs (issue #106)

* **Licht and Mehr have no page heading** (the tab names the page); the content starts at the top. Admin sub views keep theirs.
* **Modal dialogs:** the close X is a 56 px touch target with a heavy glyph and a visible frame. The colour picker also has an
  "Abbrechen" key: it closes the dialog and puts back the colour the dialog opened with (a tap or slider release is saved at once so the
  board shows it live).
* **Licht page:** the hall light (Shelly) has its own button next to the Einlauf keys, with the same rule as the top bar (switching
  OFF asks first, switching on never). "Daslight nicht erreichbar" and an unreachable Shelly are small disconnect icons with their name
  ("Daslight", "Shelly"; the reason is the tooltip) in the top right corner of the rink picture; nothing shows while all is well.
  The "<Team> greift an" arrow sits in the upper half of the ice. Tests: `tests/cleanups_check.mjs`.

* **Laptop window (issue #407).** In every dialog the confirm row (the last child of the dialog body: Übernehmen, Abbrechen, Speichern) stays
  at the bottom edge and only the content above it scrolls (`position: sticky`, from 440 px height; a phone held sideways keeps the old
  scrolling). "Uhr stellen" uses its two-column arrangement (time left, keypad right) up to 700 px high, and up to 830 px high before the
  first start (the extra row "Tafel bis zum Start"), so at 1366x650 and 1366x768 it needs no scrolling. From 1100 px wide and 561 to
  700 px high (1366x650) the Spiel page takes 70 px slab and 56 px penalty rows and Vor dem Spiel drops its hint under "Spiel beginnen",
  so no key is cut off or lies on another. 800x480, 1280x800 (except where a key was cut), 1920x1080 and 390x844 are unchanged.
  Test: `tests/laptop_fit_407_check.mjs`.

### 3.2 Spiel (main page)

Redesign of 2026-11-27 (issue #112), display only: the penalty model, the replay and the board are unchanged.

Layout: team column (name, score keys, three penalty rows, a half-height row with Auszeit and the goalie change (#204; 55 px, the touch floor, since half of 70 px is smaller), Strafe) left and right, the centre column between them from top
to bottom: action row, control row (clock button left, light bulb right), the clock digits, the music strip, START/STOPP.

* Huge start/stop in the center. Space bar works too when a keyboard is attached remotely.
* **Action row** (top of the centre column, fixed places, nothing shifts when a key is pressed or the phase changes): Drittel beenden
  (Nächstes Drittel in the intermission) | Alle Strafen (the Strafen page) | Verlauf | Spielmodus ändern (in a training "Dauer und Hupe";
  the untouched game also "Zurück ins Pregame"). On a phone the four keys are two rows, Alle Strafen and Verlauf on top.
* **Verlauf** is a sub view like Alle Strafen, not a switch: its key sits in the action row; the sub view has the back bar at the top
  (the back button without a frame, the title) over the clock column and the list. The choice is remembered per device
  (`stadionuhr.game.view`). Tests: `tests/gameview_check.mjs`.
* **Control row above the digits:** the clock button (stopwatch, left) opens the manual clock set (dialog with minute and second steppers
  plus ±1 s, no keyboard needed; the old "Uhr stellen" key is gone); the Daslight scene button (light bulb, right, only while Daslight is
  configured) opens the Licht page. There is no "Licht aus" here: the hall light is in the top bar (#105).
* **Music strip:** the now-playing field takes the room; the plain Play/Pause (in every phase; until issue #372 MUSIK STOPP in a running game,
  in the same slot) is an icon only, 70 px wide; its name is the aria-label.
* **Break:** during an intermission the centre says "Pause" and the strength chip ("3:3") is hidden.
* **Penalty rows, three per team:** rows 1 and 2 are the two running penalties of the board; the **10-minute misconducts are square tiles at
  the right end** of rows 1 and 2 (the first misconduct in row 1, the second in row 2, for home and guest alike; the tile carries the lamp,
  the number, the time or "wartet", and opens the 10-min dialog, a free one enters a penalty). A third tile (#249) sits at the right end
  of the reserve row: the first 10 of the reserve list (a third 10 of the team; the board has two lamps per side), "ohne Punkt" while it
  counts without a lamp, "wartet" while its 2 runs, "+n" when more 10s are in the list; a tap opens its edit dialog. The tile lamps follow
  the board's lamp (`lit`: blinking in a 10's last 10 s, dark for 10 s after an expiry). The third row is the **reserve**: it shows
  the waiting penalty. The snapshot carries only the count (`queued`), so the row reads "n wartet" (or "frei"); a tap opens Alle Strafen
  (or the Strafen dialog while nothing waits). At 800x480 three 70 px rows do not fit with the score, Auszeit and Strafe, so the reserve
  is a "+n" badge on the Strafe key there (the waiting minors and majors); the tiles of lamps 1 and 2 stay, and the third 10-min tile
  becomes a chip at the bottom of the Strafe key (#249): the first 10 of the reserve list ("10 #7", "+n" for more) over its state
  ("ohne Punkt" or "wartet"). At 390x844 the third tile scrolls into view above the sticky START key.
* Drittel button changes with the phase: "Drittel beenden" while running, "Nächstes Drittel" in the intermission.
* Hupe: sounds on the board for as long as it is held, like the T7 key (at least 0.3 s, at most 10 s; Space/Enter too). Lease and safety stops: SPEC.md 4.5.
* Undo banner after an automatic penalty release.

### 3.2a Vor dem Spiel (pregame setup hub)

Shown instead of the Spiel page until "Spiel beginnen" (SPEC.md 4.11). Owner feedback 2026-11-23: too many green start
buttons, not everything is a play button, the countdown is its own section, the free space left and right holds the music
and the light. The operator does the whole setup here, lets the music run and plans the Einlauf.

```
 ┌──────────────┬────────────────────────────────────────┬──────────────┐
 │ Musik        │ [HEIM crest]        0:0     [GAST crest]│ Licht   ●    │
 │ now playing  │ ┌────────────────────────────────────┐ │ Lichtsteuer. │
 │ [Playlist ▾] │ │            19:56  Aufwärmen        │ │ Hallenlicht  │
 │ ⏮  ⏯  ⏭     │ │ [Uhrzeit] [Countdown]              │ │ Intro        │
 │ volume wedge │ │ AUFWÄRMEN  Spielbeginn 18:00 Uhr.. │ │ Valhalla ... │
 │              │ │ [Zeit stellen] [PAUSE] [Zurücksetz]│ │ Warriors ... │
 │              │ └────────────────────────────────────┘ │              │
 │ Bluetooth …  │ [HUPE]            [EINLAUF STARTEN]    │              │
 │ [Handy]      │ Spiel einrichten [Mit HockeyOnline ..] │ [Licht aus]  │
 │              │ [        SPIEL BEGINNEN (green)      ] │              │
 └──────────────┴────────────────────────────────────────┴──────────────┘
```

* Colour roles: green only for "Spiel beginnen" (no play icon, hint "Die Spieluhr startest du danach von Hand."); "Countdown
  starten" is blue (neutral); the Einlauf has its own purple accent (`--entrance`); red stays stop, yellow stays penalty and
  "on" (lamps, scenes). The old top-left light icon is gone: the right column is the light control.
* Clock card (#420, `warmup-math.js`): the line under the mode keys names the countdown ("Aufwärmen" or "Bis Spielbeginn") and the planned start;
  before the warm-up it says when it begins by itself, after a tap that ends the sequence "Automatik aus". "Zeit stellen" opens the dialog of "Uhr
  stellen" (one time entry for both, `timeEntry` in dialogs.js) for 0:01 to 60:00; there is no minutes stepper. Up to 900 px wide the three
  keys stay in one row, without icons. Check: `tests/warmup_420_browser_check.mjs`.
* Left column: playlist dropdown right under the now-playing line (changing it while music runs plays the new list), Play/Pause
  is a plain pause (never MUSIK STOPP in pregame), Bluetooth status and a key to the Musik tab for pairing.
* Teams row: a tap on a team opens the team selection (crest, short name). "Mit HockeyOnline verbinden" opens the setup sheet
  (teams with colour, game mode, then a disabled "folgt" HockeyOnline section; nothing fake).
* Einlauf starten: one tap, no confirmation; while it runs the key reads "Einlauf stoppen". Config: Admin, Licht, Einlauf.
* Light data is read every 3 s while the page shows (status and config), nothing in the background otherwise.
* All controls at least 70 px (the page is game-critical), no scrolling at 1280x800.

### 3.3 Strafen ("Alle Strafen")

* The bar with "Zurück" and the automatic release switch is at the **top** (no frame around the back button); on a phone it sticks to the top edge.
* Both teams side by side, three rows each, labelled **Slot 1, Slot 2, Reserve**. The 10-min tile sits next to the slot it belongs to
  (lamp 1 beside Slot 1, lamp 2 beside Slot 2) and follows its player (#203, SPEC 4.3 "Where a 10 sits"): the running 10 of a player whose
  minor runs in Slot 2 sits beside Slot 2; a running 10 without a minor of its own takes the lamp of a free slot, so the board never
  hides it behind another player's 2; a waiting 10 sits beside its player's 2 unless a running 10 needs that lamp; a running 10 keeps its
  lamp (#249). The Reserve row shows the first waiting minor or major; beside it the third 10-min tile (#249) shows the first 10 without a
  lamp ("ohne Punkt" while it counts, "wartet" for a 10 that waits for its call: its 2s, or the first 10 of the call; "+n" for more). A
  third 10 counts there with its running time and takes a lamp 10 s after a lamp's 10 expired, instead of overwriting a running one.
* Add penalty (also from the Reserve row): number keypad for the player, then 2, 2+2, 2+10, 5, 10, 5+SD (match). 2+2 enters two consecutive minors.
* Each slot: time with steppers, ±10 s, Halten, Freigeben.
* Automatic release switch.

### 3.3a Musik (issue #109)

Two columns from 760 px up (`.music-cols` in panel.css, built in sound.js), one third and two thirds:

* **Left, the controls** (never scroll away, the page itself does not scroll): the now-playing card, the transport keys in a grid of three
  (previous, Play/Pause, next; shuffle, repeat, volume); no MUSIK STOPP banner since issue #372. Play/Pause is the shared
  `playerToggle` of player.js (one decision with the top bar, nothing changed). The volume key is the same component as the top bar's
  (volume-button.js) and names the Musik tab's own memory key. Its slider popover opens below the key and above it when the window is too low
  (the key sits at the bottom of the left column); it is always clamped inside the window, so a touch reaches the slider.
* **Right, the playlist card** (the existing `player-panel` of player.js): the source group (Playlists with the picker, USB stick), the
  Bluetooth key (connect a phone), "Aus der Bibliothek", "Bearbeiten" and the list. The list scrolls inside its card. The song that plays
  is highlighted (`.pl-row.playing`) and the list scrolls to it once per song (only the list, never the page, and a manual scroll stays until the next song). This is the shared player.js behaviour, so it holds for every player (Musik, Eismeister, Eisdisco, Freier Lauf, Eiskunstlauf, Training), by owner decision: the current song is highlighted and in view everywhere.
* Fits 1280x800 and 800x480 without scrolling the controls (at 800 px wide the header keys of the list and the source keys are icons only, one row; the Bluetooth box is compact, so a connected phone and its Disconnect key stay whole and the known devices scroll inside their list). On a phone
  (under 760 px) the columns stack, controls first, and the page scrolls as a whole; in landscape on a phone (under 430 px high) the two columns
  scroll as a whole. Test: tests/musik_check.mjs.
* **List modes (issue #179).** Normal mode: a row is a plain tap target that plays the song (no handle, no up or down, no delete key); the number and the song text are at
  least 12 px apart (`.pl-num` margin). "Bearbeiten" switches the card to the edit mode (`.pl-row.editing`): a drag handle (55 px, `touch-action: none`; the move and end
  listeners sit on the window, because moving the row lets go of a pointer captured by its handle) and a delete key (55 px) per row, "Verwerfen" and "Speichern"
  in the card's header, the picker and "Aus der Bibliothek" off; the numbers are renumbered on every move and delete; the list sends nothing before "Speichern", which reads the list
  again, merges (`mergeEdit` in player-math.js) and sends one `PUT`; a failed save keeps the edit mode open. A list of the settings file shows `.pl-sync-hint` (the next sync restores its order).
* **Playlist picker (issue #179).** `playlist-picker.js`: a button (`.pl-picker.plp-btn`) in place of every native playlist select; the sheet (`.pl-sheet`) has rows of
  70 px at least (`.pl-sheet-row`), a tick on the current list, the song count, group headings (`.pl-sheet-group`, only when more than one group is shown) and "Playlists verwalten"
  in its foot. The focus moves to the current row on open and back to the button on close; up, down, Home and End move between the rows; a visible dot and a hidden comma separate the name from the count
  for screen readers. Order and groups: docs/SOUND.md "Playlist picker". Tests: tests/music_ui_check.mjs, tests/sorted_playlists_check.mjs.
* **Spiel tab while a game is on (issue #179).** `.tab.live` (selected colours, `--selected-bg` and `--selected-fg`, and a pulsing `--ok` dot in the corner; the pulse stops under
  `prefers-reduced-motion`) on the Spiel tab on every page while `gameOn` (player-math.js: phase `game` after the pregame, an intermission or the shootout; not Eisdisco, not after the end). The dot and the tab icon stay when the labels collapse; the aria label
  and the tooltip read "Spiel (läuft)". Test: tests/music_ui_check.mjs.

### 3.4 Modus

Current mode, settings of the running game, horns. Changing the mode mid-game asks for confirmation.

### 3.5 Mehr

* Sprache (Deutsch / English).
* Anzeige (fullscreen board view for a second screen, read-only).
* Admin (PIN pad).

### 3.6 Admin (PIN)

* **Fernbedienung:** QR code and URL, list of paired devices, revoke.
* **Signal-Assistent:** guided recording, see section 4.
* **Eigene Befehle:** learned telegrams as buttons, mapping to functions, see section 5.
* **Experimentell:** effects, raw send, capture replay (today's "Labor").
* **System:** transmit on/off (with warning), IP address, version, PIN change, hockey-online link (phase 2),
  export all data.

### 3.7 Phones (issue #74)

The pages a phone uses: the paired remote (Start, Spiel and its pregame hub, Strafen, Musik, Licht, Modus, Mehr, Admin and its sub pages),
the board view (Anzeige), the emergency link pages and the trainer page. The Eismeister page has its own rules and is not part of this
section. Two media-query blocks at the end of `panel.css` do the work; 1280x800 and 800x480 match neither and keep their layout (screenshots
before and after are identical).

* **Portrait** (up to 600 px wide, 360x740, 390x844, 412x915) is **one column that scrolls as a whole**. Start shows one tile per row (the
  "Varianten" chip sits in the tile's corner with the title kept clear of it). Spiel stacks the clock, the two team columns (score, a 70 px "-" and a
  wide "+" key, two penalty rows, Strafe and Auszeit), the clock keys and the music strip. Strafen stacks the two teams.
* **Landscape** (up to 430 px high, 844x390) keeps the three column layout of the panel, but Spiel and Strafen scroll instead of cutting rows off.
* **Thumb reach:** the primary action sticks to the bottom edge: START/STOP on Spiel, "Spiel beginnen" on the pregame hub, "Zurueck" with the
  automatic release switch on Strafen. The page keeps `scroll-padding-bottom` for it, so a control scrolled into view is never under the bar.
  The top bar (HUPE, volume, hall light, clock) stays at the top as everywhere (3, top bar rule).
* **Touch sizes:** as on the panel: 70 px for game-critical controls (goal keys, START, the transport keys, "Beenden"), 55 px for the rest, 8 px between
  neighbours. This holds on a landscape phone (844x390) too: the pages scroll there, so the 70 px keys keep their size (the 55 px relief is only the
  800x480 kiosk's). The music pages and the pregame hub get wider columns for it.
* **Type:** running text is at least 16 px, in dialogs too (the Strafen dialog's keyboard hint is hidden on a phone); short labels (chips, kickers,
  field names) at least 12 px; inputs, selects and pickers 16 px (iOS zooms a focused field below that).
* **No sideways scrolling,** no box wider than the window. Transport keys, playlist picker, light scenes, steppers and the penalty edit keys wrap
  into rows instead of shrinking.
* **Safe areas:** `viewport-fit=cover` in `panel.html`, and the app shell and the dialog layer keep `env(safe-area-inset-*)` free (notch, home bar, the
  side cut-outs of a landscape phone). The emergency pages (`/o/<code>`, `/r/<token>`) have their own viewport meta (`width=device-width, initial-scale=1, viewport-fit=cover`, no `maximum-scale` or `user-scalable`, so pinch zoom works there) and 18 px type.
* **No pinch zoom on the panel** (its viewport has `maximum-scale=1, user-scalable=no`, nothing there needs it; the emergency pages do not forbid zoom) and **no layout jumps:** `tests/layout_audit.mjs` measures the layout shift after a
  phone page is up (at most 0.1).
* **Audits:** `tests/layout_audit.mjs` (scenes "phone ...", `--phone-only` for a quick run), `tests/touch_audit.mjs` (every page and dialog again at the
  four phone sizes) and `tests/overlay_audit.mjs` (scenes "phone-...") walk every phone page at 360x740, 390x844, 412x915 and 844x390.

## 4. Signal assistant (guided recording)

Purpose: record every key and setting of a controller step by step, with what the board showed, and hand the
result to the developer. Works for our ANNAX and for other clubs with unknown controllers.

Flow:

1. Choose the controller: ANNAX XP 280 (Uhr), ANNAX XD 280 (Strafen), or "Anderes Gerät".
   Only one connector is available, so one controller at a time. The assistant says which cable to plug where.
2. The plan lists steps grouped by topic (Grundfunktionen, Uhr, Spielstand, Hupe, then each sport mode:
   Handball, Basketball, Volleyball, Eishockey, Tennis, Manuell). Progress bar, resumable, skip and repeat.
3. Each step: instruction ("Drücke T13 Ergebnis Heim einmal"), **Aufnahme starten**, the operator presses the
   key, **Fertig**. The assistant shows the captured telegrams immediately (count, decoded fields).
   If nothing arrived it says so and offers to repeat.
4. Then the question "Was zeigt die Tafel?" with quick choices and free text. Optional photo from a phone
   (operator device camera upload).
5. "Anderes Gerät" and "Eigener Schritt": name the action freely, record, describe.
6. Export: ZIP with `session.json` (steps, observations, timestamps), `frames.jsonl` (all telegrams with step tags)
   and photos. Downloadable from any admin device. That ZIP is what gets handed over for analysis.

## 5. Own commands (other clubs, unknown protocols)

* Any recorded step can be saved as a command: name, line, telegrams, spacing.
* Commands appear as buttons on an "Eigene Tasten" page.
* A command can be mapped to a function (Hupe, Uhr Start, Uhr Stopp, Drittel +1, ...). The game page then
  replays it for that function. This makes a board usable by replay before its protocol is decoded.

## 6. hockey-online link (phase 2, design only)

* Admin links the device to a venue in hockey-online (pairing code shown on the panel, entered in hockey-online).
* The device polls hockey-online for games at the venue. When a game goes live, the panel offers
  "Spiel aus hockey-online übernehmen". Unofficial games stay local.
* **Linked game:** hockey-online is the source for score, penalties and lineups. The panel is the timekeeper:
  start/stop and clock corrections go back to hockey-online. The device keeps running locally if the
  internet drops and resyncs on reconnect (clock anchors `{running, at, wallMs}` as in hockey-online).
* Needs new endpoints in hockey-online (device pairing, timekeeper commands). To be designed in that repo
  with an advisor pass, since it touches the live event model.

## 7. Kiosk

* Raspberry Pi OS (Bookworm, labwc): systemd service for the backend, Chromium in kiosk mode on
  `http://localhost:8080/panel`, screen blanking off, cursor hidden, on-screen keyboard not needed.
* `deploy/kiosk.sh` installs it.

## 8. API contracts (additions)

All responses JSON. Roles: `op` = operator, `admin` = admin.

### Platform

| Method | Path | Role | Body / result |
|---|---|---|---|
| GET | `/api/session` | any | `{role: "viewer"\|"operator"\|"admin", admin_until, language, pin_is_default}` |
| POST | `/api/admin/unlock` | op | `{pin}` → session |
| POST | `/api/admin/lock` | any | |
| POST | `/api/admin/pin` | admin session (PIN), not an API token | `{current, new}` |
| GET | `/api/remote/qr.svg` | admin session (PIN) | SVG with a fresh pairing URL |
| GET | `/api/remote` | admin session (PIN) | `{url, devices:[{id, name, paired_at, last_seen}]}` |
| POST | `/api/remote/revoke` | admin session (PIN) | `{id}` or `{}` for all |
| GET | `/r/{token}` | any | sets operator cookie, redirects to `/panel` |
| GET/POST | `/api/config` | op / admin | `{language, default_preset, ...}` |
| GET/POST/DELETE | `/api/presets/custom[/{key}]` | op | custom presets, same shape as built-in |
| GET | `/api/game/saved` | op | autosaved game summary or null |
| POST | `/api/game/restore` | op | restore autosave |

Existing game endpoints (`/api/clock*`, `/api/score`, `/api/penalty*`, `/api/timeout*`, `/api/period*`,
`/api/preset`, `/api/settings`, `/api/horn*`, `/api/reset`) need `op`. Lab endpoints (`/api/send/*`,
`/api/effects/*`, `/api/replay`, `/api/captures*`, `/api/mark`) need `admin`.

### Signal assistant

| Method | Path | Body / result |
|---|---|---|
| GET | `/api/lab/plans` | `[{id, controller, line, title:{de,en}, groups:[{id, title, steps:[{id, title, instruction, observe, choices:[...]}]}]}]` (texts `{de,en}`) |
| POST | `/api/lab/sessions` | `{plan_id, line}` → session |
| GET | `/api/lab/sessions`, `/api/lab/sessions/{sid}` | |
| POST | `/api/lab/sessions/{sid}/steps/{step}/start` | opens the capture window for that step |
| POST | `/api/lab/sessions/{sid}/steps/{step}/stop` | closes it, returns `{frames:[decoded], count}` |
| POST | `/api/lab/sessions/{sid}/steps/{step}/observe` | `{choice, text}` |
| POST | `/api/lab/sessions/{sid}/steps/{step}/skip` | |
| POST | `/api/lab/sessions/{sid}/steps/{step}/photo` | multipart image |
| POST | `/api/lab/sessions/{sid}/custom-step` | `{title}` → step |
| GET | `/api/lab/sessions/{sid}/export.zip` | ZIP |

### Own commands

| Method | Path | Body / result |
|---|---|---|
| GET | `/api/commands` | `[{id, name, line, frames:[hex], spacing_ms, function}]` |
| POST | `/api/commands` | create or update |
| POST | `/api/commands/from-step` | `{sid, step, name}` |
| DELETE | `/api/commands/{id}` | |
| POST | `/api/commands/{id}/send` | needs TX enabled |

WebSocket `/ws` adds events `{type:"lab", ...}` for live capture counts.

## 9. Data on the device

`data/` next to the app (configurable with `--data`):

* `config.json`: language, admin PIN hash, custom presets, paired devices, commands, function mapping.
* `game.json`: autosave every 2 s while a game is active (never a practice, #229).
* `warmup.json`: the untouched game from the Eisplan whose time before the game runs by itself (#420); it never replaces `game.json`.
* `game.replaced.json`: the game that another one replaced last (#442), offered again while no unfinished game is stored after it; `game.discarded.json`: the copy of a discarded one.
* `game-teams/`: the crest pictures of the teams in those saves, and what the linked HockeyOnline sheet had set; not part of a backup.
* `sessions/<id>/`: signal assistant sessions (session.json, frames.jsonl, photos).
* `captures/`: free captures as today.

## 10. Rule defaults to confirm

* DEB standard: 3 × 20 min, 15 min intermission, one team timeout of 30 s (IIHF rule 87, adopted by the DEB).
  The owner mentioned 1 minute; the length is one tap to change in Eigener Modus.
