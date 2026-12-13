English | [Deutsch](README.de.md)

# StadionUhr: digital control for ANNAX 280XP / 280XD ice hockey scoreboards

StadionUhr is a Raspberry Pi with a 10.1 inch touch panel that replaces the old ANNAX control panels (the 280XP for clock and score, the 280XD for penalties) of an ice hockey scoreboard.

<table>
  <tr>
    <td align="center" valign="bottom"><img src="docs/annax/images/annax-280xp-game-clock-control-panel-with-key-chart.jpg" alt="The old ANNAX 280XP game clock control panel in its carrying case" height="300"><br><sub><b>Before:</b> ANNAX 280XP (clock, score, horn)</sub></td>
    <td align="center" valign="bottom"><img src="docs/annax/images/annax-280xd-strafzeit-penalty-time-control-panel.jpg" alt="The old ANNAX 280XD penalty time control panel in its carrying case" height="300"><br><sub><b>Before:</b> ANNAX 280XD (penalties)</sub></td>
    <td align="center" valign="bottom"><img src="docs/images/stadionuhr-v9-front-34.png" alt="Render of the new StadionUhr: a tilted touch panel on a weighted foot plate, seen from the front left" height="300"><br><sub><b>Now:</b> the StadionUhr (render of the 3D-printed housing)</sub></td>
  </tr>
</table>

<p align="center"><img src="docs/build/images/stadionuhr-running-angle.jpg" alt="The finished StadionUhr running a game on a table: the touch panel on its foot plate with the strut, showing the game clock at 0:04, a 1:56 penalty and the PAUSE button" width="720"><br><sub>The finished StadionUhr in operation (protective film still on the glass). More photos in the <a href="docs/build/README.md">build gallery</a>.</sub></p>

### Danke, Hotte!

Ohne Hotte gäbe es dieses Projekt nicht. 2009 hat er die alte ANNAX-Anzeigetafel aus Königsbrunn nach Türkheim geholt und für den ESV Türkheim im Sieben-Schwaben-Stadion aufgebaut. Seitdem läuft sie bei jedem Spiel der Celtics.

Als es darum ging, die Anlage zu verstehen, war Hotte entscheidend: Er hat die Schaltpläne und die alten Steuergeräte zur Verfügung gestellt und geduldig erklärt, wie alles aufgebaut ist und zusammenspielt. Ein großer Teil dessen, was in dieser Dokumentation steht, geht auf ihn zurück.

Danke, Hotte, du bist eine echte Keltenlegende! 🏒

*Thank you, Hotte: he brought the ANNAX scoreboard to ESV Türkheim in 2009 and provided the schematics, control units and explanations this project is built on.*

## In use

StadionUhr runs at the Sieben-Schwaben-Stadion in Türkheim for ESV Türkheim. Visitors are welcome to see it and try it; get in touch through [GitHub Issues](https://github.com/matthiaseinig/digital-annax-scoreboard/issues) in this repository.

## What it does

StadionUhr replaces the two ANNAX controllers of an ice rink scoreboard, the XP 280 (clock, score, horn) and the XD 280
(penalties), with one Raspberry Pi in a 3D-printed housing. It drives the original board over the same telegrams (a 5 V TTL UART, 9600 8N1),
runs the whole game offline (clock, periods, penalties, timeouts, horns), plays the hall music, switches the show lights
and the hall light, and can act as the timekeeper device of the online scoresheet app
[hockey-online](https://hockeyonline.app). Everything you need to build and run one is in this repository: the software,
the ANNAX protocol, the wiring, the printable enclosure and the install guide.

![The StadionUhr panel during a game](docs/screenshots/spiel.png)

*The operator panel during a game, with two fictional teams.*

**Priority 1: the scoreboard must not be damaged or disturbed in game operation.** The StadionUhr is meant to replace the
original controllers, not to run beside them: unplug the original controller before the StadionUhr sends, and never
put two transmitters on one line. Read [docs/HARDWARE.md](docs/HARDWARE.md) before you connect anything to an ANNAX cable.

> StadionUhr is an independent community project. It is not affiliated with, endorsed by, or supported by ANNAX or
> Telenorma (or their successors). Trademarks belong to their owners; the names only identify compatible hardware.

## Where to start

* **Build one:** the [build gallery](docs/build/README.md) (photos of the electronics, the printing, the steel ballast and
  the cable routing), the [hardware guide](docs/HARDWARE.md) with parts list, wiring and printable parts, and the
  [interface board guide](docs/interface-board.md).
* **Install the software:** the [install guide](docs/INSTALL.md) (German: [docs/INSTALL.de.md](docs/INSTALL.de.md)).
* **Understand the old scoreboard:** the [ANNAX reference](docs/annax/README.md) (photos, key charts, plug pinout, wiring,
  schematics) and the [serial protocol](docs/PROTOCOL.md).
* **Everything else:** the [documentation index](docs/README.md).
* **Operation and emergency:** [docs/NOTFALL.md](docs/NOTFALL.md) (German) and the [timekeeper guide](docs/guides/zeitnehmer.html).

## Features

**Game clock and penalties on the ANNAX board**

* Presets for seniors (DEB standard), Bayernliga, U20 to U7 (the youth classes), friendlies, Hobby and training; all
  values are editable and custom modes can be saved.
* Three periods plus overtime and shootout, with the end horn rules, intermission countdown and 30 second timeouts.
* Penalties are locked to the game clock: a 2:00 penalty entered at 0:33 ends at 2:33. Two rows per team, 2+2 in one row,
  a 2+10 chaining rule, two 10-minute lamps per team, power-play goal release with manual override, powerplay badge.
* Tenths and hundredths in the last minute of every period: the time left from 59:99 to 0:00, also when the clock counts up (a switch per game, on by default). The board shows exactly what the controllers would.
* Pregame hub (warm-up countdown or time of day on the board), idle clock, and a game autosave that survives a power cut.

**Music and Eisdisco modes**

* Offline soundboard for the hall mixer: tiles, playlists, event music for goals, penalties, timeouts and period ends, and
  a Pause key that only pauses (the next clock stop brings the stoppage music). Optional Bluetooth: the Pi becomes a speaker a phone can play to.
* Eisdisco (time of day on the board, music, no game), Freier Lauf (public skating), Eiskunstlauf and Training modes.
* Sound runs in its own process, so a sound problem can never hold up the board.

**Lights**

* **Daslight**: the Pi is one more remote of the Daslight 5 laptop, for goal lights and entrance cues.
* **Shelly**: a local relay for the hall light, switched from the panel and automatically on cues.

**Trainer phone**

* A phone paired with a trainer QR code gets a small page: start a training mode, play music, switch the hall light. It
  cannot touch the game or any setting.

**Eisplan**

* Reads the rink's ice schedule from a calendar (ICS) feed and shows what is on the ice now and next, with a suggested mode.

**hockey-online integration**

* Pairs with a game through a link code and acts as the timekeeper device: it reads teams, colours, crests and lineups
  from hockey-online and reports the game clock, period starts and ends, goals, penalties, timeouts and goalkeeper changes. See
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#connection-to-hockey-online).

**Operation and updates**

* On-screen keyboard (no keyboard or mouse needed), phones and laptops on the rink network can watch the board, and paired
  phones can operate it. An emergency sheet makes any phone an operator if the display fails.
* **Updates from the panel**: it checks GitHub for a newer release tag, an admin installs it with one tap (refused while
  the clock runs), and a failed update rolls back by itself.
* Wi-Fi setup on the panel, an admin PIN, a club logo for the screensaver and the boot splash.

## Screenshots

All screens were captured at 1280 by 800 (the trainer phone page at 390 by 844) from the panel in mock mode with fictional teams (EV Nordstadt, EC Südhafen).

| | |
|---|---|
| ![Start](docs/screenshots/start.png) **Start**: pick a mode | ![Pregame](docs/screenshots/pregame.png) **Pregame**: setup hub with warm-up countdown, music and light |
| ![Game](docs/screenshots/spiel.png) **Game**: clock, score, penalties, powerplay badge | ![Penalties](docs/screenshots/strafen.png) **Penalties**: two rows plus 10-minute slots per team |
| ![Penalty dialog](docs/screenshots/strafe-bearbeiten.png) **Penalty dialog**: adjust time, number, hold, release | ![Modus](docs/screenshots/modus.png) **Modus**: game settings, horns, teams |
| ![Music](docs/screenshots/musik.png) **Musik**: player, playlists, volume | ![Eisdisco](docs/screenshots/eisdisco.png) **Eisdisco**: music and time of day |
| ![Light](docs/screenshots/licht.png) **Licht**: rink picture, goal lights, hall light | ![Admin](docs/screenshots/admin.png) **Admin**: settings behind the PIN |
| ![Trainer phone](docs/screenshots/trainer-handy.png) **Trainer phone**: music and hall light only | ![Screensaver](docs/screenshots/bildschirmschoner.png) **Screensaver**: protects the display |

The full-screen board view for a second screen:

![Board view](docs/screenshots/anzeige.png)

More screens (team picker, new penalty, system page) are in [docs/screenshots](docs/screenshots).

## How it works

```mermaid
flowchart LR
    Panel["Touch panel and<br/>phones on the LAN"] <--> Pi["Raspberry Pi 4<br/>StadionUhr server<br/>clock, penalties, horns"]
    Pi -- "5 V TTL UART, 9600 8N1<br/>via interface board" --> Board["ANNAX scoreboard<br/>XP 280 and XD 280 inputs"]
    Pi -- "USB audio" --> Mixer["hall mixer"]
    Pi -- "LAN" --> Lights["Daslight laptop<br/>and Shelly hall light"]
    Pi -- "HTTPS, WebSocket" --> HO["hockey-online"]
    Pi -- "ICS feed" --> Eis["Eisplan calendar"]
```

The Pi runs the game itself and sends finished time, score and penalty values to the board as ASCII telegrams. The XP
line carries clock, score, period and horn; the XD line carries the penalty rows. Everything else talks to the Pi, never
to the board. The full picture, with the hockey-online connection and a sequence diagram of a game, is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Hardware at a glance

| Part | What |
|---|---|
| Computer | Raspberry Pi 4 (4 GB), Raspberry Pi OS 64-bit (Trixie) |
| Display | Waveshare 10.1-DSI-TOUCH-A, rotated to 1280 x 800 landscape |
| Scoreboard link | Interface board (a two-transistor stage on perfboard, built by Christian Fischbach, see [docs/interface-board.md](docs/interface-board.md)), XP 280 line on `/dev/serial0` (GPIO14), XD 280 line on `/dev/ttyAMA3` (UART3, GPIO4), 9600 8N1, send only |
| Sockets | Two Lumberg KFV 60 for the ANNAX plugs |
| Audio | UGREEN USB audio adapter to the hall mixer |
| Power | Official USB-C supply, 5 V 3 A |
| Housing | 3D printed in PLA (Bambu A1), weighted with steel flat bars, tilts 40 to 65 degrees; about 3.2 kg |

![Wiring overview](docs/wiring.svg)

| | |
|---|---|
| ![Rear view](hardware/enclosure/renders/v9/rear_left_lid.png) Rear view with rails, strut, socket capsule and cables | ![Exploded view](hardware/enclosure/renders/v9/exploded.png) Exploded view |

Photos of the real parts and the first prints are in the [build gallery](docs/build/README.md). The parts list, the wiring,
the printable parts, the print settings and the assembly steps are in [docs/HARDWARE.md](docs/HARDWARE.md). The serial
protocol is in [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Build it yourself

The full build guide, with lots of pictures, is in English and German:

| Step | Guide |
|---|---|
| What to buy and what it costs (about 200 EUR without the display) | [Bill of materials](docs/build/BOM.md) |
| Which plates to print, with a render of each plate on the bed, and the settings | [Printing](docs/build/PRINTING.md) |
| Step by step, with the screws for each step, renders and the owner's photos | [Assembly](docs/build/ASSEMBLY.md) |
| Photos of the real parts and prints | [Build gallery](docs/build/README.md) |

Deutsch: [Stückliste](docs/build/BOM.de.md), [Drucken](docs/build/PRINTING.de.md), [Zusammenbau](docs/build/ASSEMBLY.de.md).

## Quick install

On a Raspberry Pi 4 with Raspberry Pi OS (64-bit, Trixie) and the display switched on as described in the guide, as your
normal user (not with `sudo`):

```bash
curl -fsSL https://raw.githubusercontent.com/matthiaseinig/digital-annax-scoreboard/main/deploy/bootstrap.sh | bash
sudo reboot
```

That clones the repository to `~/StadionUhr`, installs the packages and the `stadionuhr` service, and prints the address
of the panel (`http://<pi-address>:8080`). For a touch screen that boots into the panel run `./deploy/kiosk.sh` and reboot.
The full guide, from Raspberry Pi Imager to the boot splash, Wi-Fi, lights and updates, is
**[docs/INSTALL.md](docs/INSTALL.md)**.

**Without hardware** (Mac, PC, Linux), to try it or to develop:

```bash
git clone https://github.com/matthiaseinig/digital-annax-scoreboard.git
cd digital-annax-scoreboard
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
stadionuhr serve --mock
```

Open `http://localhost:8080/panel`. In mock mode the telegrams loop back and nothing is sent anywhere. Interactive API
documentation runs at `http://localhost:8080/docs` (it needs an admin session: unlock the admin area in the panel first).

## Documentation

The full index, with the language of every document, is [docs/README.md](docs/README.md).

| Document | What |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | Install guide from an empty SD card to a running board |
| [docs/HARDWARE.md](docs/HARDWARE.md) | Device specs, parts list, wiring and the 3D-printed housing |
| [docs/build/README.md](docs/build/README.md) | Build gallery: photos of the electronics, 3D printing, steel ballast, inserts, socket box and cable routing |
| [docs/annax/README.md](docs/annax/README.md) | Reference for the original ANNAX 280XP / 280XD and Telenorma hardware: photos, key charts, plug pinout, wiring, schematics |
| [docs/interface-board.md](docs/interface-board.md) | Build guide for the interface board between the Pi and the ANNAX wires |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data flow and the connection to hockey-online |
| [docs/PROTOCOL.md](docs/PROTOCOL.md) | The ANNAX XP 280 / XD 280 serial protocol |
| [docs/SPEC.md](docs/SPEC.md) | Game rules, modes and the full specification |
| [docs/DESIGN-PANEL.md](docs/DESIGN-PANEL.md) | Design of the touch panel |
| [docs/LIGHTS.md](docs/LIGHTS.md) | Daslight and Shelly |
| [docs/SOUND.md](docs/SOUND.md) (German) | Soundboard |
| [docs/API.md](docs/API.md) (German) | HTTP API for scripts |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Tests, docs rule, screenshots |

## Status

The protocol is decoded and transmit was verified on a real board on both lines (2026-11-21). Some open points remain
(the exact electrical level on the ANNAX wire, the KFV pin numbering, the sound checks on real hardware); they are listed
in [docs/HARDWARE.md](docs/HARDWARE.md#open-points) and [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Project layout

```
stadionuhr/      Python package: protocol, state, engine, transport, server, sound, lights, hockey-online link, updater
stadionuhr/web/  operator panel (/panel), board view, trainer page
deploy/          install, kiosk, splash, update, systemd units
docs/            documentation, screenshots, wiring
hardware/        enclosure model (OpenSCAD and build123d), STL files, renders, drawings
captures/        recorded telegrams of the real controllers
scripts/         screenshot generator
tests/           test suite
```

## Credits

* **Christian Fischbach** ([fishbach](https://github.com/fishbach)): designed and built the interface board, measured and
  analysed the ANNAX electronics and decoded the protocol, and gave electronics advice throughout.
* **Hotte**: brought the ANNAX scoreboard to ESV Türkheim in 2009, provided the schematics and the old control units, and
  explained how the system works (see [Danke, Hotte!](#danke-hotte) above).
* **[matthiaseinig](https://github.com/matthiaseinig)**: author of the software, the housing and the documentation.

## Related

Works together with [hockey-online](https://hockeyonline.app), the online scorekeeping app: the StadionUhr connects as its timekeeper device.

## Third-party licenses

The fonts in `stadionuhr/web/panel/fonts/` (Archivo, Big Shoulders Display) are under the SIL Open Font License 1.1; the licence texts sit next to the files (`OFL-*.txt`). Python dependencies keep their own licences (see their packages). The ANNAX name belongs to its owner; this project is independent and not affiliated with the manufacturer.

## License

MIT, see [LICENSE](LICENSE).
