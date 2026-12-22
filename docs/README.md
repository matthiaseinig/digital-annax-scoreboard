English | [Deutsch](README.de.md)

# Documentation index

Start with the [project README](../README.md) for what the StadionUhr is. This page lists every document, with one line
each. The user documents are bilingual: English is the primary version (`X.md`) and each has a full German twin (`X.de.md`),
linked in the "Deutsch" column and by the language switch on line 1 of every file. The technical reference documents
(protocol, specification, hardware, design notes) are English only. The screenshots are shared by both languages.

## Build and run it

| Document | Deutsch | What it is |
|---|---|---|
| [INSTALL.md](INSTALL.md) | [INSTALL.de.md](INSTALL.de.md) | The one complete install guide: what to buy, flashing the SD card, first boot, bootstrap, kiosk, boot splash, Admin, Wi-Fi at home and at the rink, fixed address, shutdown, troubleshooting |
| [UPDATING.md](UPDATING.md) | [UPDATING.de.md](UPDATING.de.md) | How updates arrive (release check every 6 hours, the admin page, `stadionuhr update`), rollback and recovery, how to read the installed version, making a release |
| [CONNECTING.md](CONNECTING.md) | [CONNECTING.de.md](CONNECTING.de.md) | Everything the StadionUhr connects to, with wiring diagrams: ANNAX XP and XD lines, display, audio, Daslight and Shelly lights, Bluetooth, phones and the trainer page, hockey-online, Eisplan, API tokens |
| [SCREENS.md](SCREENS.md) | [SCREENS.de.md](SCREENS.de.md) | Screen-by-screen guide to the app with every screenshot, the controls and typical workflows |
| [build/BOM.md](build/BOM.md) | [build/BOM.de.md](build/BOM.de.md) | Build it yourself, part 1: the bill of materials with rough prices and the total, screws, inserts, filament weights |
| [build/PRINTING.md](build/PRINTING.md) | [build/PRINTING.de.md](build/PRINTING.de.md) | Build it yourself, part 2: the print plates with a render of each on the bed, settings, supports |
| [build/ASSEMBLY.md](build/ASSEMBLY.md) | [build/ASSEMBLY.de.md](build/ASSEMBLY.de.md) | Build it yourself, part 3: the 15 assembly steps with parts, screws, renders and photos, and the fixes for the first v9 print |
| [HARDWARE.md](HARDWARE.md) | | Device specs, parts list, wiring (GPIO pins, UARTs), and the 3D-printed housing: parts, print settings, assembly, checks |
| [ARCHITECTURE.md](ARCHITECTURE.md) | [ARCHITECTURE.de.md](ARCHITECTURE.de.md) | Components and data flow with diagrams, and the connection to hockey-online (pairing, which data flows when, journal, reconnect) |
| [PROTOCOL.md](PROTOCOL.md) | | The ANNAX XP 280 and XD 280 serial protocol: 9600 8N1 5 V TTL UART, telegram layout, example walkthrough, captured frames |
| [SPEC.md](SPEC.md) | | The full specification: game rules and modes, teams, horns, Eisdisco, pregame, roles and access, software modules |
| [DESIGN-PANEL.md](DESIGN-PANEL.md) | | Design of the touch panel: pages, sizes, behaviour |

## Operate it

| Document | Deutsch | What it is |
|---|---|---|
| [NOTFALL.md](NOTFALL.md) | [NOTFALL.de.md](NOTFALL.de.md) | For the club: what to do when the touch display fails (the emergency sheet) |
| [guides/zeitnehmer.html](guides/zeitnehmer.html) | [guides/zeitnehmer.de.html](guides/zeitnehmer.de.html) | Handout for the timekeeper (open in a browser, prints on one A4 page) |
| [guides/punktrichter.html](guides/punktrichter.html) | [guides/punktrichter.de.html](guides/punktrichter.de.html) | Handout for the scorekeeper (open in a browser, prints on one A4 page) |
| [SOUND.md](SOUND.md) | [SOUND.de.md](SOUND.de.md) | Offline soundboard: library, tiles, playlists, event music, Bluetooth, checks on the Pi |
| [LIGHTS.md](LIGHTS.md) | [LIGHTS.de.md](LIGHTS.de.md) | Daslight show lights and the Shelly hall light: setup, rules, protocol, API |
| [SIGNAGE.md](SIGNAGE.md) | [SIGNAGE.de.md](SIGNAGE.de.md) | Pairing with the hockey-signage screens on the rink network and switching them by mode: the mode names sent, when, which addresses are allowed, status |
| [EISPLAN-ANALYSE.md](EISPLAN-ANALYSE.md) | | The Eisplan feed (ice schedule from an ICS calendar): format analysis and rules |

## Integrate and extend it

| Document | Deutsch | What it is |
|---|---|---|
| [API.md](API.md) | [API.de.md](API.de.md) | The HTTP API for scripts: roles, API tokens, every route, the hockey-online relay routes |
| [HO-RELAY-GAMEINFO.md](HO-RELAY-GAMEINFO.md) | | Proposal for the hockey-online relay protocol tk.v3: game info (team names, colours, crests, players) to the clock and clock info back, with test vectors in [ho-relay-gameinfo-vectors.json](ho-relay-gameinfo-vectors.json) |
| [REMOTE-WEBRTC.md](REMOTE-WEBRTC.md) | | Prototype of a remote control over a WebRTC data channel (not wired in yet) |
| [SIGNAL-ASSISTANT.md](SIGNAL-ASSISTANT.md) | [SIGNAL-ASSISTANT.de.md](SIGNAL-ASSISTANT.de.md) | The signal assistant: record other controllers and unknown keys, ZIP export |

## Test notes

| Document | Deutsch | What it is |
|---|---|---|
| [TEST-AM-PI.md](TEST-AM-PI.md) | [TEST-AM-PI.de.md](TEST-AM-PI.de.md) | Short guide for a first test with the Pi at the scoreboard |
| [TESTPLAN.md](TESTPLAN.md) | [TESTPLAN.de.md](TESTPLAN.de.md) | Test plan for a session at the rink: decode all commands, first transmit test |
| [INSTALL-PI.md](INSTALL-PI.md) | | A redirect: the old Raspberry Pi install guide was merged into [INSTALL.md](INSTALL.md) |

## Hardware design (German)

| Document | Language | What it is |
|---|---|---|
| [../hardware/enclosure/README.md](../hardware/enclosure/README.md) | English, German: [README.de.md](../hardware/enclosure/README.de.md) | The current housing (v9, round 13): parts and plate files, how to regenerate them, the checks. [HARDWARE.md](HARDWARE.md) is the summary |
| [../hardware/enclosure/DESIGN-LOG.md](../hardware/enclosure/DESIGN-LOG.md) | German | The design log of the housing, rounds 1 to 13 with every measurement and check, kept as history |

## Reference material

| Item | What it is |
|---|---|
| [annax/README.md](annax/README.md) | Reference about the original ANNAX 280XP / 280XD and Telenorma CAS-S3 scoreboard hardware: photos, key charts, plug pinout, wiring, schematics, reverse engineering (English, with a German version, `.de.md`) |
| [build/README.md](build/README.md) | Build gallery: photos of the electronics, the 3D printing, the steel ballast, the heat-set inserts, the socket box and the cable routing (English, with a German version, `.de.md`) |
| [interface-board.md](interface-board.md) | Build guide for the Pi interface board: GPIO pins, parts, schematic, test (English, German: [interface-board.de.md](interface-board.de.md)) |
| [../captures/](../captures/) | Recorded telegrams of the real controllers (German notes), the evidence for [PROTOCOL.md](PROTOCOL.md) |
| [wiring.svg](wiring.svg) | Wiring overview of the Pi, the interface board and the ANNAX sockets |
| [connecting-wiring.svg](connecting-wiring.svg), [connecting-network.svg](connecting-network.svg) | The diagrams of [CONNECTING.md](CONNECTING.md): the pin wiring, and everything that connects to the StadionUhr |
| [photos/](photos/) | Photos of the ANNAX board and controllers |
| [screenshots/](screenshots/) | The screenshot gallery used by the README and these docs (regenerate with `scripts/screenshots.mjs`) |
| [panel/](panel/) | Older panel screenshots used during the panel design (various sizes and themes) |

## Keeping the docs up to date

Every pull request that changes behaviour updates the document it affects, in both languages: change `X.md` and `X.de.md`
together, and keep the language switch on line 1. The screenshots are regenerated by a script, and a test checks that every
link in the Markdown files and the guides resolves, that every `X.de.md` has its English twin with the same headings and a
language switch, and that no em or en dashes appear. See [../CONTRIBUTING.md](../CONTRIBUTING.md).

`tests/test_docs_links.py` fails when a relative link or image in a tracked `.md` file or a guide does not resolve, when a link to
a heading has no such heading, or when a file in `docs/` is missing from the docs index:

```bash
PYTHONPATH=. python -m pytest -q -p no:cacheprovider tests/test_docs_links.py
```

## Screenshots

The gallery in `docs/screenshots/` is generated, not drawn by hand. After a change to the panel, regenerate it:

```bash
NODE_PATH=$(npm root -g) PYTHON=.venv/bin/python node scripts/screenshots.mjs
```

The script starts the mock server on a free port with an empty data folder, opens each page with Playwright at 1280 x 800
(the trainer phone page at 390 x 844), device scale 1, and writes PNG files. It captures the game screens and the admin pages
shown in [SCREENS.md](SCREENS.md), including the API token page and the update page (with a fictional newer release faked in the
browser, because the mock server has no GitHub). Options: `--only start,spiel` for some pages, `--out DIR` for another folder,
`--url http://127.0.0.1:PORT` to use a server you started. It stops what it starts, rewrites any IP address on a page to
`192.168.1.50`, uses the fictional teams and the neutral default logo, and fails when a file is over 400 KB. Look at the result
before you commit it, and commit only the screenshots that changed.

## Commits and pull requests

* Conventional commit messages: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`.
* Keep a pull request to one subject. State which docs you updated.
