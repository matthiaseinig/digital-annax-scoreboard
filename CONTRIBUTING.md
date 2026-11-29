# Contributing

Thanks for helping. This page says how to run the project without hardware, how to test, and how the documentation is
kept up to date.

**Safety rule for everything that sends:** the software can transmit to a real ANNAX scoreboard. Develop in mock mode, and
only connect a real board with the original controller unplugged ([docs/HARDWARE.md](docs/HARDWARE.md)).

## Run it without hardware

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
stadionuhr serve --mock
```

Open `http://localhost:8080/panel`. In mock mode the telegrams loop back and nothing is sent. Add `?mock=1` to the panel URL
to try pages whose backends are faked (admin, Wi-Fi, sound).

## Tests

```bash
PYTHONPATH=. python -m pytest -q -p no:cacheprovider tests/test_something.py   # targeted files
PYTHONPATH=. python -m pytest -q -p no:cacheprovider                           # the whole suite
```

* Run the tests for the files you changed. Run the whole suite before a large change.
* The panel has browser checks in `tests/*.mjs` (Playwright). Run one with `node tests/layout_audit.mjs`; it starts a mock
  server on a free port itself. It needs `playwright` and its Chromium (`npm i -g playwright`, or set `NODE_PATH`).
* No test may reach the network, a real serial port or real cloud credentials. Use the fakes in `tests/`.
* Stop every server, browser and watcher you start.

## The docs rule

**Every pull request that changes behaviour updates the document it affects**, in the same pull request:

| You change | Update |
|---|---|
| Wiring, parts, the housing | [docs/HARDWARE.md](docs/HARDWARE.md) (and the German design notes in `hardware/enclosure/`) |
| Install steps, scripts in `deploy/`, Admin settings | [docs/INSTALL.md](docs/INSTALL.md) (and its German twin [docs/INSTALL.de.md](docs/INSTALL.de.md); update, connecting and screens: [UPDATING.md](docs/UPDATING.md), [CONNECTING.md](docs/CONNECTING.md), [SCREENS.md](docs/SCREENS.md)) |
| Telegrams, serial settings | [docs/PROTOCOL.md](docs/PROTOCOL.md) |
| Components, the hockey-online link, the relay protocol | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| HTTP routes | [docs/API.md](docs/API.md) |
| Game rules, modes, roles | [docs/SPEC.md](docs/SPEC.md) |
| Lights, sound, Eisplan | [docs/LIGHTS.md](docs/LIGHTS.md), [docs/SOUND.md](docs/SOUND.md), [docs/EISPLAN-ANALYSE.md](docs/EISPLAN-ANALYSE.md) |
| A new document | add it to [docs/README.md](docs/README.md) with its language |
| Anything the README promises | [README.md](README.md) |

The user docs are bilingual. English is primary (`X.md`), and every guide in `docs/` has a full German twin `X.de.md` next to it; line 1 of each file is the language switch (`English | [Deutsch](X.de.md)` and `[English](X.md) | Deutsch`). Change both in the same pull request. Screenshots are shared. New documents are written in English first; add them to [docs/README.md](docs/README.md).

Style: plain sentences, no em dashes or en dashes (use a comma, colon, parentheses or a period), only fictional teams
(EV Nordstadt, EC Südhafen) and example addresses such as `192.168.1.50` in docs and screenshots. No club crests, no real
names or private addresses.

`tests/test_docs_links.py` fails when a relative link or image in a tracked `.md` file does not resolve, when a link to a
heading has no such heading, or when a file in `docs/` is missing from the docs index:

```bash
PYTHONPATH=. python -m pytest -q -p no:cacheprovider tests/test_docs_links.py
```

## Screenshots

The gallery in `docs/screenshots/` is generated, not drawn by hand. After a change to the panel, regenerate it:

```bash
NODE_PATH=$(npm root -g) PYTHON=.venv/bin/python node scripts/screenshots.mjs
```

The script starts the mock server on a free port with an empty data folder, opens each page with Playwright at 1280 x 800
(the trainer phone page at 390 x 844), device scale 1, and writes PNG files. Options: `--only start,spiel` for some pages,
`--out DIR` for another folder, `--url http://127.0.0.1:PORT` to use a server you started. It stops what it starts, rewrites
any IP address on a page to `192.168.1.50`, uses the fictional teams and the neutral default logo, and fails when a file is
over 400 KB. Look at the result before you commit it, and commit only the screenshots that changed.

## Commits and pull requests

* Conventional commit messages: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`.
* Keep a pull request to one subject. State which docs you updated.
* Do not commit generated build output or caches.

## License

By contributing you agree that your contribution is licensed under the MIT license of this project ([LICENSE](LICENSE)).
