# Remote control over a WebRTC data channel (prototype)

Goal: a browser (later the hockey-online web app, served over HTTPS) talks to the Pi directly on the local network
with low latency. A cloud server is only needed to exchange the SDP offer and answer (signaling), and later as a
relay fallback. Data channel only, no audio or video. Code: `stadionuhr/remote/`. Not wired into `server.py` yet.

## Install

```
pip install -e ".[remote]"          # aiortc
```

Bookworm also ships `python3-aiortc` 1.4.0 (arm64 included) with aioice 0.8.0 (it has the mDNS resolver) and av 10.
The install script keeps its venv on `--system-site-packages`, so the apt route works as well. Without aiortc the
package imports fine; only `mount_remote` and `remote.peer` need it. Tests skip cleanly when it is missing.

## Wiring

```python
from stadionuhr.remote import mount_remote
hub = mount_remote(app, engine)          # adds POST /api/remote/offer, closes peers on shutdown
hub.token                                # random pairing token (secrets.token_urlsafe(16)), show it as QR
```

Options: `token=`, `ice_servers=()` (default none: host candidates only, no STUN lookup on an offline Pi),
`max_peers=4`, `auth_timeout_s=10`. Test runner: `tests/remote_runner.py` (monkeypatches `create_app` and calls the CLI).

## Signaling

| Implementation | Where | Use |
|---|---|---|
| `http_router(hub)` | `POST /api/remote/offer` `{"sdp","type":"offer"}` returns `{"sdp","type":"answer","peer"}` | LAN tests from localhost or an `http://` page |
| `RelaySignaling(hub, transport)` | Pi dials out via a `RelayTransport` (connect, recv, send, close) | hockey-online relay (does not exist yet) |
| `InMemoryRelay` | tests | fake relay, `relay.pi` is the Pi side, `request_answer(sdp)` is the browser side |

Relay frames: browser to Pi `{"type":"offer","session":id,"sdp":...}`; Pi to browser `{"type":"answer","session":id,"sdp":...}`
or `{"type":"error","session":id,"error":...}`. Non-trickle ICE: all candidates are inside the SDP, one round trip.

The HTTP route is unauthenticated on purpose (the token is checked on the channel). An unpaired caller can hold at
most `max_peers` connections for `auth_timeout_s` each. An HTTPS page cannot POST to the Pi's plain `http://` address
(mixed content), which is exactly why the relay exists; the HTTP route is for the Pi's own page and tests.

## Message protocol (version 1)

JSON text frames, at most 4096 bytes. The first frame must be `auth`; anything else gets one refusal and the channel is closed.

| Direction | Message | Reply |
|---|---|---|
| client to Pi | `{"type":"auth","token":"..."}` | `{"type":"auth","ok":true,"proto":1}` then a state push; wrong token: `{"type":"auth","ok":false,"error":...}` and close |
| client to Pi | `{"type":"cmd","id":"7","cmd":"stop","args":{...}}` | `{"type":"ack","id":"7","ok":true}` or `{"type":"ack","id":"7","ok":false,"error":"..."}` |
| client to Pi | `{"type":"ping","t":<any>}` | `{"type":"pong","t":<same>}` |
| Pi to client | `{"type":"state","state":{...}}` | sent on change (identical snapshots are skipped, the engine republishes every 200 ms); `state` is exactly `engine.state()`, the same as the `/ws` WebSocket |
| Pi to client | `{"type":"horn",...}` | the board's horn events, as on `/ws` |

Token comparison is constant time. A refused command keeps the channel open. Commands (same board methods the HTTP endpoints call):

| cmd | args |
|---|---|
| `start` | none (`POST /api/clock/start`) |
| `stop` | optional `at_game_time` (mm:ss or seconds): stop, then show that time (see open question) |
| `set_clock` | `display` (mm:ss) or `seconds` |
| `goal` | `team` (home, guest, heim, gast) and `delta` (-99..99) or `value` (0..99) |
| `penalty_add` | `team`, `minutes` (default 2, max 10), optional `number` 0..99, `double`, `name` (40 chars) |
| `penalty_edit` | `team`, `slot` 0..1 or `pid` `[a, b]` (a running or waiting penalty, from the state's `queued_penalties[].pid`; exactly one of them), optional `remaining` (mm:ss or seconds, 0 clears), `adjust` (+-600 s), `number` with `set_number`, `hold`, `name` (`POST /api/penalty/edit`; a `pid` that is gone is refused) |
| `penalty_clear` | `team`, optional `slot` 0..1 or `pid` `[a, b]` (not both); neither ends the running penalty with the least time (`POST /api/penalty/clear`) |

`start`, `set_clock` and `stop` with `at_game_time` are refused with `code: "stored_game"` and a `confirm` in the ack while an unfinished game
is still offered (#442, [API.md](API.md#the-question-before-a-game-is-replaced)): ask, then send the command again with `confirm` in `args`.
`penalty_edit` is refused before "Spiel beginnen", as on the panel.

Ack ordering: the ack is sent first, then a state push if the snapshot changed.

## Findings

### Chrome mDNS host candidates

Chrome hides its LAN address as `<uuid>.local`. aioice (0.8.0 in Bookworm, 0.13.0 tested) has an mDNS resolver and
tries it; in the test sandbox there is no multicast and no responder, so it logs `Remote candidate "...local" could
not be resolved`. The connection still came up: the Pi's SDP carries its real IP, the browser's connectivity checks
reach it, and the Pi learns the browser's address as a peer-reflexive candidate (log: `Discovered peer reflexive
candidate`). So the answerer flow works without mDNS as long as the browser can reach the Pi's IP, which is the LAN case.
Not verified here: a real LAN where Chrome answers the Pi's mDNS query (needs multicast between the two). Fallback if a
network breaks both (client isolation): `hub.create_offer()` / `accept_answer()` make the Pi the offerer; tested in
process.

Page detail: Chromium's ICE gathering did not reach `complete` in the sandbox, so `remote-test.html` waits at most 1.5 s.

### Measurements (x86-64 sandbox, Python 3.13, aiortc 1.16.0, localhost; Pi 3 will be several times slower)

| What | Value |
|---|---|
| RTT browser to Pi, data channel, 200 pings | min 0.6 to 0.7 ms, p50 0.9 to 1.0 ms, p95 1.6 to 3.0 ms, max 3 to 12 ms |
| Server RSS, no remote | about 51 MB |
| Server RSS, remote mounted, no peer | about 93 MB (aiortc, av, cryptography imports) |
| Server RSS, one open channel | about 99.6 MB (+7 MB per peer connection) |
| CPU, one idle channel, clock stopped | about 0.6 percent of one core |
| CPU, one channel, clock running | about 0.9 percent of one core |
| Startup to first API answer | 0.55 s plain, 0.68 to 0.86 s with remote (`import aiortc` 0.23 s warm) |
| Connect time | not measured separately (page waits up to 1.5 s for ICE gathering before posting the offer) |

Pi 3 estimate (not measured, no hardware): RSS fits in 1 GB (about 100 MB for the app). Import time on a Pi 3 is
typically 4 to 8 times slower than here, so expect 1.5 to 3 s extra at startup; the idle CPU is dominated by the
engine, not by the channel. DTLS handshake costs on a Cortex-A53 are the part worth measuring on the device.

### Pi 3 dependencies (Bookworm 64-bit, Python 3.11)

`pip download --only-binary=:all:` for aarch64, cp311 succeeded for the whole tree: aiortc 1.16 (pure), aioice
(pure), av 18.1.1 (34 MB wheel, manylinux_2_28), cryptography 50.0.2 (abi3, manylinux_2_28), pylibsrtp 1.0.0 (abi3,
manylinux_2_26), cffi, google-crc32c, pyee, pyopenssl, dnspython, ifaddr. Bookworm glibc is 2.36, so the manylinux
tags are fine. `av` is a hard import of aiortc even for data-channel-only use (34 MB wheel; the 42 MB RSS step from importing aiortc was not split per dependency).
A 32-bit OS would lack the `av` wheel and need a compile; stay on 64-bit. Debian alternative: python3-aiortc 1.4.0-2,
python3-aioice 0.8.0, python3-av 10.0.0, python3-pylibsrtp 0.8.0, python3-cryptography 38.0.4 (all arm64); the code
uses only long-stable aiortc API, but it was only run against 1.16 here.

## Tests

* `tests/test_remote_commands.py`: protocol and dispatcher, no aiortc.
* `tests/test_remote_webrtc.py`: two aiortc peers in one process (state, commands, auth, deadline, offerer mode, relay).
* `tests/remote_browser_check.mjs`: Chromium (Playwright) against a running server started with `tests/remote_runner.py`.

```
REMOTE_TOKEN=tok123 PYTHONPATH=. python3 tests/remote_runner.py serve --mock --http-port 8096 --host 127.0.0.1 --data /tmp/su-data --no-log &
node tests/remote_browser_check.mjs 8096 tok123      # then stop the server
```

Test page: `/static/remote-test.html?token=...&auto=1`.

## Open questions

* `stop` with `at_game_time`: the board has no game-time rewind, so this stops and sets the displayed clock; penalty
  clocks are not rolled back (same as `POST /api/clock`). Is that the intended meaning, or must penalties follow?
* Authorization: the pairing token gives full operator rights. Should it map onto the existing viewer/operator roles
  and the paired-device list in `auth.py`, and be revocable from `/api/remote/revoke`?
* Relay trust: the relay sees SDP, including the DTLS fingerprint. Pin the fingerprint inside the QR so a malicious relay cannot swap it?

## Team names and crests from hockey-online

When the panel is linked to a hockey-online game, hockey-online provides the team names and crests. The manual
crest picker stays as the fallback for games without hockey-online.

1. On link and on every game change, hockey-online sends per side: team id, display name, short name and the crest
   bytes (PNG from its `/logos/team/{teamId}.png` proxy, or none). The Pi never fetches from hockeydata itself.
2. The Pi stores the crest in its crest library under a stable key (`ho-team-<teamId>`), so the same team is reused
   offline later and the library cap never drops a crest that is set.
3. hockey-online is the source while linked: its values replace the manual ones on each sync. A manual change on the
   panel while linked is overwritten at the next sync (the panel shows "von hockey-online").
4. No crest from hockey-online (404): keep the current crest if it is a hockey-online one for that team id,
   otherwise show none. The upload size and SVG rules of the URL path apply to received bytes too.
