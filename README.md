# StadionUhr: a Raspberry Pi scoreboard controller for ANNAX XP 280 / XD 280 boards

StadionUhr replaces the two ANNAX controllers of an ice rink scoreboard, the XP 280 (clock, score, horn) and the XD 280
(penalties), with one Raspberry Pi and a 10.1 inch touch panel in a 3D-printed housing. It drives the original board over
the same RS-485 telegrams, runs the whole game offline (clock, periods, penalties, timeouts, horns), plays the hall music,
switches the show lights and the hall light, and can act as the timekeeper device of the online scoresheet app
[hockey-online](https://hockeyonline.app). Everything you need to build and run one is in this repository: the software,
the ANNAX protocol, the wiring, the printable enclosure and the install guide.

![The StadionUhr panel during a game](docs/screenshots/spiel.png)

*The operator panel during a game, with two fictional teams.*

**Priority 1: the scoreboard must not be damaged or disturbed in game operation.** The StadionUhr is meant to replace the
original controllers, not to run beside them: unplug the original controller before the StadionUhr sends, and never
put two transmitters on one line. Read [docs/HARDWARE.md](docs/HARDWARE.md) before you connect anything to an ANNAX cable.

## Kurz auf Deutsch

Die StadionUhr ist ein Raspberry Pi 4 mit 10,1-Zoll-Touch-Display, der die beiden ANNAX-Steuergeräte einer Eishalle
ersetzt: XP 280 (Spielzeit, Spielstand, Hupe) und XD 280 (Strafzeiten). Sie spricht dieselben Telegramme (RS-485,
9600 Baud 8N1) wie die Originale und läuft komplett ohne Internet. Dazu kommen Musik (Soundboard, Eisdisco, Freier Lauf,
Eiskunstlauf, Training), Hallenlicht (Daslight und Shelly), eine Trainer-Handy-Seite, der Eisplan aus dem Kalender und die
Anbindung an [hockey-online](https://hockeyonline.app), bei der die StadionUhr das Zeitnehmer-Gerät ist. Updates
installiert ein Admin per Fingertipp am Panel. Die Oberfläche ist standardmäßig deutsch, Englisch ist wählbar.

* Aufbau: Hardware und 3D-Gehäuse in [docs/HARDWARE.md](docs/HARDWARE.md) (Stückliste, Verdrahtung, Druckdateien), die
  ausführlichen deutschen Gehäuse-Notizen in [hardware/enclosure/README.md](hardware/enclosure/README.md).
* Installation: [docs/INSTALL.md](docs/INSTALL.md) (englisch), die deutsche Anleitung ist
  [docs/INSTALL.de.md](docs/INSTALL.de.md).
* Bedienung und Notfall: [docs/NOTFALL.md](docs/NOTFALL.md), [docs/guides/zeitnehmer.html](docs/guides/zeitnehmer.html).
* Alle Dokumente mit Sprache: [docs/README.md](docs/README.md).

## Features

**Game clock and penalties on the ANNAX board**

* Presets for seniors (DEB standard), Bayernliga, U20 to U7 (the youth classes), friendlies, Hobby and training; all
  values are editable and custom modes can be saved.
* Three periods plus overtime and shootout, with the end horn rules, intermission countdown and 30 second timeouts.
* Penalties are locked to the game clock: a 2:00 penalty entered at 0:33 ends at 2:33. Two rows per team, 2+2 in one row,
  a 2+10 chaining rule, two 10-minute lamps per team, power-play goal release with manual override, powerplay badge.
* Tenths of a second in the last minute when the clock counts down. The board shows exactly what the controllers would.
* Pregame hub (warm-up countdown or time of day on the board), idle clock, and a game autosave that survives a power cut.

**Music and Eisdisco modes**

* Offline soundboard for the hall mixer: tiles, playlists, event music for goals, penalties, timeouts and period ends, and
  a MUSIK STOPP button that always wins. Optional Bluetooth: the Pi becomes a speaker a phone can play to.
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
  from hockey-online and reports the game clock and the period starts and ends. See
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
    Pi -- "RS-485, 9600 8N1<br/>via interface board" --> Board["ANNAX scoreboard<br/>XP 280 and XD 280 inputs"]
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
| Scoreboard link | RS-485 interface board (MAX485), XP 280 line on `/dev/serial0` (GPIO14), XD 280 line on `/dev/ttyAMA3` (UART3, GPIO4), 9600 8N1, send only |
| Sockets | Two Lumberg KFV 60 for the ANNAX plugs |
| Audio | UGREEN USB audio adapter to the hall mixer |
| Power | Official USB-C supply, 5 V 3 A |
| Housing | 3D printed in PLA (Bambu A1), weighted with steel flat bars, tilts 40 to 65 degrees; about 3.2 kg |

![Wiring overview](docs/wiring.svg)

| | |
|---|---|
| ![Rear view](hardware/enclosure/renders/rear_34.png) Rear view with rails, strut, socket capsule and cables | ![Exploded view](hardware/enclosure/renders/exploded.png) Exploded view |

The parts list, the wiring, the printable parts, the print settings and the assembly steps are in
[docs/HARDWARE.md](docs/HARDWARE.md). The serial protocol is in [docs/PROTOCOL.md](docs/PROTOCOL.md).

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

[fishbach](https://github.com/fishbach): measured and decoded the ANNAX XP/XD 280 protocol and designed and built the RS-485 interface circuit board.

## Related

Works together with [hockey-online](https://hockeyonline.app), the online scorekeeping app: the StadionUhr connects as its timekeeper device.

## Third-party licenses

The fonts in `stadionuhr/web/panel/fonts/` (Archivo, Big Shoulders Display) are under the SIL Open Font License 1.1; the licence texts sit next to the files (`OFL-*.txt`). Python dependencies keep their own licences (see their packages). The ANNAX name belongs to its owner; this project is independent and not affiliated with the manufacturer.

## License

MIT, see [LICENSE](LICENSE).
