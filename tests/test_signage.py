"""The signage link (docs/SIGNAGE.md): pairing with the hockey-signage screens on the rink network and switching them by mode.

The screens are a fake on 127.0.0.1 (signage_fakes.py): nothing reaches another network. Covers the address allow list, the
pairing and its failures, the token as a secret (mode 0600, never in a log, an answer or a backup without secrets), the mode
names sent, DELETE on leaving, the refresh timer, and that a dead or slow screen never holds up the engine."""
import json
import logging
import os
import re
import stat
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from signage_fakes import CODE, MODES, FakeScreen

from stadionuhr import backup as backup_mod
from stadionuhr import signage
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.signage import Client, SignageError, parse_address
from stadionuhr.signage_link import SignageLink
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)
WEB = Path(__file__).resolve().parents[1] / "stadionuhr" / "web"
DASHES = (chr(0x2014), chr(0x2013))


def wait_for(cond, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not cond():
        time.sleep(0.01)
    return cond()


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def screens():
    made = []

    def make(**kw):
        s = FakeScreen(**kw)
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


def lan_client(screen=None, timeout=signage.TIMEOUT_S):
    return Client(port=screen.port if screen else signage.PORT, allow_loopback=True, timeout=timeout)


def by_host(table, timeouts=None):
    """A client per screen: the fake screens listen on different ports of 127.0.0.1, the records carry LAN addresses."""
    def pick(host):
        return Client(port=table[host].port, allow_loopback=True, resolver=lambda h: ["127.0.0.1"],
                      timeout=(timeouts or {}).get(host, signage.TIMEOUT_S))
    return pick


def make_link(tmp_path, mode, screen=None, clock=None, **kw):
    cfg = Config(tmp_path / "data")
    link = SignageLink(cfg, lambda: mode[0], client=lan_client(screen, kw.pop("timeout", signage.TIMEOUT_S)),
                       clock=clock or time.monotonic, allow_loopback=True, **kw)
    return cfg, link


def pair(link, screen, name="Eingang", host="127.0.0.1"):
    screen.code = CODE
    return link.pair(host, CODE, name)


# ---- the address allow list -------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,host", [
    ("192.168.1.50", "192.168.1.50"), ("10.0.0.7", "10.0.0.7"), ("172.16.5.5", "172.16.5.5"),
    ("172.31.255.1", "172.31.255.1"), ("169.254.3.4", "169.254.3.4"), ("rink-screen.local", "rink-screen.local"),
    ("Screen.LOCAL", "screen.local"), ("http://192.168.1.50:8080", "192.168.1.50"), ("192.168.1.50:8080", "192.168.1.50"),
    ("http://screen.local:8080/", "screen.local"), ("  192.168.1.50  ", "192.168.1.50"),
])
def test_private_lan_addresses_are_accepted(text, host):
    assert parse_address(text) == host


@pytest.mark.parametrize("text", [
    "8.8.8.8", "172.32.0.1", "172.15.0.1", "192.169.0.1", "100.64.0.1", "0.0.0.0", "127.0.0.1", "169.253.0.1",
    "https://192.168.1.50", "192.168.1.50:80", "192.168.1.50:8081", "http://192.168.1.50:80", "192.168.1.50:",
    "192.168.1.50/x", "http://192.168.1.50:8080/path", "http://192.168.1.50:8080/?x=1", "http://192.168.1.50:8080#a",
    "user@192.168.1.50", "user:pw@192.168.1.50:8080", "ftp://192.168.1.50", "example.com", "screen.local.evil.com",
    "0x0a000001", "010.0.0.1", "192.168.1", "192.168.1.256", "3232235777", "[::1]", "::1", "fe80::1", "",
    " ", "a b.local", ".local", "a..local", "-a.local", "screen.local:9090", "192.168.1.50\n", "localhost",
])
def test_everything_else_is_refused(text):
    assert parse_address(text) is None


def test_loopback_is_accepted_only_where_a_test_asks_for_it():
    assert parse_address("127.0.0.1") is None
    assert parse_address("127.0.0.1", allow_loopback=True) == "127.0.0.1"


def test_a_local_name_that_resolves_off_the_lan_is_never_contacted(monkeypatch, screens):
    s = screens()
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 8080))])
    c = Client(port=s.port, allow_loopback=True)
    with pytest.raises(SignageError) as e:
        c.put_mode("screen.local", "t" * 43, "game")
    assert e.value.code == "not_local" and s.requests == []


def test_a_local_name_is_resolved_once_and_the_connection_goes_to_the_checked_address(monkeypatch, screens):
    s = screens()
    calls = []

    def fake(host, *a, **k):
        calls.append(host)
        return [(2, 1, 6, "", ("127.0.0.1", s.port))]
    monkeypatch.setattr("socket.getaddrinfo", fake)
    s.tokens["t" * 43] = "id"
    Client(port=s.port, allow_loopback=True).put_mode("screen.local", "t" * 43, "game")
    assert calls.count("screen.local") == 1 and s.mode == "game"     # the connect itself gets the checked address
    assert s.requests[0]["host"].startswith("screen.local")


def test_a_redirect_is_not_followed(screens):
    s = screens(redirect=True)
    s.tokens["t" * 43] = "id"
    with pytest.raises(SignageError) as e:
        lan_client(s).put_mode("127.0.0.1", "t" * 43, "game")
    assert e.value.code == "failed"
    assert [r["path"] for r in s.requests] == ["/lan/v1/mode"]          # /lan/v1/state was never asked


def test_a_trickling_screen_is_cut_off_at_the_total_deadline(screens):
    s = screens(trickle=0.1)
    s.tokens["t" * 43] = "id"
    c = lan_client(s, timeout=0.5)
    t0 = time.monotonic()
    with pytest.raises(SignageError) as e:
        c.put_mode("127.0.0.1", "t" * 43, "game")
    assert e.value.code == "unreachable" and time.monotonic() - t0 < 1.3


def test_a_name_lookup_that_hangs_is_cut_off_at_the_deadline():
    c = Client(allow_loopback=True, timeout=0.3, resolver=lambda h: time.sleep(5) or ["10.0.0.1"])
    t0 = time.monotonic()
    with pytest.raises(SignageError) as e:
        c.put_mode("screen.local", "t" * 43, "game")
    assert e.value.code == "unreachable" and time.monotonic() - t0 < 1.0


def test_the_lookup_and_the_call_share_one_deadline(screens):
    s = screens(delay=2.0)
    s.tokens["t" * 43] = "id"
    c = Client(port=s.port, allow_loopback=True, timeout=0.6, resolver=lambda h: time.sleep(0.4) or ["127.0.0.1"])
    t0 = time.monotonic()
    with pytest.raises(SignageError):
        c.put_mode("screen.local", "t" * 43, "game")
    assert time.monotonic() - t0 < 1.0


# ---- pairing ----------------------------------------------------------------------------------------------------
def test_pairing_stores_the_token_in_config_with_mode_0600(tmp_path, screens):
    s = screens()
    mode = ["idle"]
    cfg, link = make_link(tmp_path, mode, s)
    rec = pair(link, s, "Eingang")
    assert rec["name"] == "Eingang" and rec["host"] == "127.0.0.1" and rec["token_id"] in s.tokens.values()
    assert "token" not in rec and not any(t in json.dumps(rec) for t in s.tokens)
    assert s.calls("POST", "/lan/v1/pair")[0]["body"] == {"code": CODE, "name": signage.CLIENT_NAME}
    (token,) = s.tokens
    stored = json.loads((tmp_path / "data" / "config.json").read_text())["signage"]["screens"][0]
    assert stored["token"] == token and stored["token_id"] == rec["token_id"]
    assert stat.S_IMODE(os.stat(tmp_path / "data" / "config.json").st_mode) == 0o600
    assert all(token not in json.dumps(x) for x in link.list())


@pytest.mark.parametrize("code,bad", [("", True), ("ABC", True), ("ABCD234", True), ("ABCD23456", True), ("ABCD-345", True),
                                      ("ABCD234!", True), ("ABCD0345", True), ("ABCD1345", True), ("ABCDI345", True),
                                      ("ABCDL345", True), ("ABCDO345", True), ("ABCD2345", False), ("abcd2345", False),
                                      ("ABCD 2345", False), ("abcd-2345", False), (" A B-C D2345 ", False)])
def test_the_code_follows_the_agents_alphabet(tmp_path, screens, code, bad):
    """Like the agent's lan.py: ABCDEFGHJKMNPQRSTUVWXYZ23456789, upper or lower case, spaces and hyphens ignored, 8 characters."""
    s = screens()
    _, link = make_link(tmp_path, ["idle"], s)
    if bad:
        with pytest.raises(SignageError) as e:
            link.pair("127.0.0.1", code, "X")
        assert e.value.code == "bad_code" and s.requests == []
    else:
        link.pair("127.0.0.1", code, "X")
        assert s.calls("POST", "/lan/v1/pair")[0]["body"]["code"] == "ABCD2345"      # sent normalised


def test_the_screens_409_says_to_remove_old_pairings(tmp_path, screens):
    s = screens()
    _, link = make_link(tmp_path, ["idle"], s)
    s.pair_status = 409
    with pytest.raises(SignageError) as e:
        link.pair("127.0.0.1", CODE, "X")
    assert e.value.code == "screen_full" and link.list() == []


def test_a_wrong_or_used_code_is_refused_and_nothing_is_stored(tmp_path, screens):
    s = screens()
    cfg, link = make_link(tmp_path, ["idle"], s)
    with pytest.raises(SignageError) as e:
        link.pair("127.0.0.1", "ZZZZ9999", "X")
    assert e.value.code == "bad_code"
    rec = pair(link, s)
    assert len(cfg.get("signage")["screens"]) == 1
    link.unpair(rec["id"])
    with pytest.raises(SignageError) as e:
        link.pair("127.0.0.1", CODE, "Y")               # single use: the fake forgot it
    assert e.value.code == "bad_code" and link.list() == []


def test_pairing_failures_have_fixed_codes(tmp_path, screens):
    s = screens()
    _, link = make_link(tmp_path, ["idle"], s)
    with pytest.raises(SignageError) as e:
        link.pair("8.8.8.8", CODE, "X")
    assert e.value.code == "bad_address"
    s.status_next = 429
    with pytest.raises(SignageError) as e:
        link.pair("127.0.0.1", CODE, "X")
    assert e.value.code == "rate_limited"
    s.garbage_pair = True
    with pytest.raises(SignageError) as e:
        link.pair("127.0.0.1", CODE, "X")
    assert e.value.code == "failed"
    s.garbage_pair, s.fail_next = False, 1
    with pytest.raises(SignageError) as e:
        link.pair("127.0.0.1", CODE, "X")
    assert e.value.code == "failed" and link.list() == []
    dead = FakeScreen()
    port = dead.port
    dead.close()
    cfg = Config(tmp_path / "d2")
    gone = SignageLink(cfg, lambda: "idle", client=Client(port=port, allow_loopback=True, timeout=0.5), allow_loopback=True)
    with pytest.raises(SignageError) as e:
        gone.pair("127.0.0.1", CODE, "X")
    assert e.value.code == "unreachable" and gone.list() == []


def test_a_screen_is_paired_once_and_at_most_eight(tmp_path, screens):
    s = screens()
    cfg, link = make_link(tmp_path, ["idle"], s)
    pair(link, s)
    s.code = CODE
    with pytest.raises(SignageError) as e:
        link.pair("127.0.0.1", CODE, "Zwei")
    assert e.value.code == "duplicate"
    cfg.set("signage", {"screens": [{"id": f"{i:08x}", "name": f"S{i}", "host": f"10.0.0.{i + 1}", "token_id": "a",
                                     "token": "t" * 43, "paired_at": 1} for i in range(signage.MAX_SCREENS)]})
    with pytest.raises(SignageError) as e:
        link.pair("10.9.9.9", CODE, "Neun")
    assert e.value.code == "too_many"


def test_unpair_releases_the_screen_first_and_then_removes_the_token(tmp_path, screens):
    s = screens()
    mode = ["game"]
    cfg, link = make_link(tmp_path, mode, s)
    rec = pair(link, s)
    link.tick()
    (token,) = s.tokens
    assert s.mode == "game"
    assert link.unpair(rec["id"]) is True and link.unpair(rec["id"]) is False
    assert s.mode is None and s.calls("DELETE")[-1]["token"] == token          # the screen is not left on our scene
    assert link.list() == [] and token not in (tmp_path / "data" / "config.json").read_text()


def test_unpair_still_removes_the_token_when_the_screen_does_not_answer(tmp_path, screens):
    s = screens()
    cfg, link = make_link(tmp_path, ["game"], s, timeout=0.3)
    rec = pair(link, s)
    s.delay = 2.0
    t0 = time.monotonic()
    assert link.unpair(rec["id"]) is True
    assert time.monotonic() - t0 < 1.5 and link.list() == []


def test_a_clean_shutdown_releases_every_screen_within_a_bound(tmp_path, screens):
    a, b = screens(), screens()
    mode = ["game"]
    cfg, link = make_link(tmp_path, mode)
    link.client = by_host({"10.0.0.1": a, "10.0.0.2": b}, {"10.0.0.1": 0.3})
    for s, host, name in ((a, "10.0.0.1", "A"), (b, "10.0.0.2", "B")):
        s.code = CODE
        link.pair(host, CODE, name)
    link.tick()
    assert a.mode == "game" and b.mode == "game"
    a.delay = 2.0                                                  # one screen is gone, the other must still be released
    t0 = time.monotonic()
    link.close()
    assert b.mode is None and time.monotonic() - t0 < signage.SHUTDOWN_S + 1.0
    assert len(b.calls("DELETE")) == 1


def test_a_shutdown_sends_nothing_to_a_screen_that_was_never_switched(tmp_path, screens):
    s = screens()
    _, link = make_link(tmp_path, ["idle"], s)
    pair(link, s)
    link.close()
    assert s.calls("PUT") == [] and s.calls("DELETE") == []


def test_every_put_carries_minutes_so_a_switched_off_clock_releases_the_screens(tmp_path, screens):
    s = screens()
    mode = ["game"]
    _, link = make_link(tmp_path, mode, s)
    pair(link, s)
    link.tick()
    assert signage.MODE_MINUTES == 25 and signage.MODE_MINUTES > signage.REFRESH_S / 60
    assert s.calls("PUT")[-1]["body"] == {"mode": "game", "minutes": 25} and s.minutes == 25


def test_a_mode_the_screen_does_not_know_releases_it(tmp_path, screens):
    s = screens()
    mode = ["game"]
    _, link = make_link(tmp_path, mode, s)
    pair(link, s)
    link.tick()
    assert s.mode == "game"
    s.modes.discard("eisdisco")
    mode[0] = "eisdisco"
    link.tick()
    assert s.mode is None and s.calls("DELETE")                    # back on its own plan, not stuck on "game"
    assert link.list()[0]["code"] == "unmapped"


# ---- the mode names ---------------------------------------------------------------------------------------------
def make_engine():
    return Engine(MockTransport(), Scoreboard(), auto_send=False)


def test_the_modes_sent_are_stable_lower_case_names():
    assert signage.MODES == MODES == ("game", "pregame", "eisdisco", "freier-lauf", "eiskunstlauf", "training")
    assert signage.IDLE == "idle"
    assert all(re.fullmatch(r"[a-z]+(-[a-z]+)*", m) for m in signage.MODES + (signage.IDLE,))


def test_mode_name_follows_the_engine():
    e = make_engine()
    assert signage.mode_name(e) == "idle"                      # the start page: a fresh game, the clock before the game
    e.board.set_pregame("countdown")
    assert signage.mode_name(e) == "pregame"
    e.board.set_pregame("clock")
    assert signage.mode_name(e) == "idle"
    e.board.begin_game()
    assert signage.mode_name(e) == "game"                      # "Spiel beginnen": the game is on the board
    e2 = make_engine()
    e2.board.begin_game()
    e2.board.goal("home")
    assert signage.mode_name(e2) == "game"
    for kind, name in (("disco", "eisdisco"), ("free", "freier-lauf"), ("figure", "eiskunstlauf"), ("training", "training")):
        e3 = make_engine()
        e3.disco, e3.disco_kind = True, kind
        assert signage.mode_name(e3) == name
    e3.disco_kind = "unknown"
    assert signage.mode_name(e3) == "eisdisco"


# ---- #460: leftovers of the check of #458 ---------------------------------------------------------------------------
def test_460_ac1_an_idle_clock_releases_only_a_screen_it_switched_and_does_not_repeat(tmp_path, screens):
    s = screens()
    mode = ["idle"]
    clock = Clock()
    _, link = make_link(tmp_path, mode, s, clock=clock)
    pair(link, s)
    s.mode = "game"                                   # another clock's scene on the screen
    link.tick()
    clock.t += signage.REFRESH_S + 1
    link.tick()
    assert s.calls("DELETE") == [] and s.mode == "game"
    assert link.list()[0]["state"] == "ok"
    mode[0] = "game"
    link.tick()
    mode[0] = "idle"
    link.tick()
    assert len(s.calls("DELETE")) == 1 and s.mode is None            # ours: released once
    clock.t += signage.REFRESH_S + 1
    link.tick()
    clock.t += signage.REFRESH_S + 1
    link.tick()
    assert len(s.calls("DELETE")) == 1                              # and not again every 10 minutes


def test_460_ac1_a_restarted_clock_leaves_what_it_does_not_know_to_the_lease(tmp_path, screens):
    s = screens()
    cfg, link = make_link(tmp_path, ["game"], s)
    pair(link, s)
    link.tick()
    assert s.minutes == signage.MODE_MINUTES
    again = SignageLink(cfg, lambda: "idle", client=lan_client(s), allow_loopback=True)   # a restart: no memory of the PUT
    again.tick()
    again.close()
    assert s.calls("DELETE") == [] and s.mode == "game"            # the 25 minute lease ends it, no clock takes it away


def test_460_ac1_removing_and_closing_release_a_screen_the_clock_switched_but_not_others(tmp_path, screens):
    a, b = screens(), screens()
    cfg, link = make_link(tmp_path, ["idle"])
    link.client = by_host({"10.0.0.1": a, "10.0.0.2": b})
    ids = {}
    for s, host in ((a, "10.0.0.1"), (b, "10.0.0.2")):
        s.code = CODE
        ids[host] = link.pair(host, CODE, host)["id"]
    link.tick()
    b.mode = "game"
    assert link.unpair(ids["10.0.0.2"]) and b.calls("DELETE") == [] and b.mode == "game"


def test_460_ac4_a_failed_thread_start_does_not_leave_the_screen_busy(tmp_path, screens, monkeypatch):
    s = screens()
    _, link = make_link(tmp_path, ["game"], s)
    pair(link, s)
    real = threading.Thread.start
    fail = [True]

    def start(self):
        if self.name == "signage-push" and fail[0]:
            fail[0] = False
            raise RuntimeError("can't start new thread")
        return real(self)
    monkeypatch.setattr(threading.Thread, "start", start)
    link.tick()
    assert s.calls("PUT") == []
    link.tick()
    assert s.mode == "game"


@pytest.mark.parametrize("bad", [["a"], {"a": 1}, 7])
def test_460_ac5_a_damaged_screen_id_breaks_neither_the_list_nor_the_shutdown(tmp_path, screens, bad):
    s = screens()
    cfg, link = make_link(tmp_path, ["game"], s)
    good = pair(link, s)
    link.tick()
    cfg.update("signage", lambda v: {**v, "screens": [{**v["screens"][0], "id": bad, "host": "10.9.9.9"}, *v["screens"]]}, {})
    assert [r["id"] for r in link.list()] == [good["id"]]
    link.tick()
    link.close()
    assert s.mode is None                                             # the good screen was still released


def test_460_ac6_a_screen_removed_during_a_mode_change_is_not_left_on_the_scene(tmp_path, screens):
    s = screens()
    _, link = make_link(tmp_path, ["game"], s)
    rec = pair(link, s)
    s.put_delay = 0.6                                                 # the PUT is applied only after the removal
    t = threading.Thread(target=link.tick)
    t.start()
    assert wait_for(lambda: s.calls("PUT"))
    assert link.unpair(rec["id"]) is True
    t.join(5)
    assert wait_for(lambda: s.mode is None and len(s.calls("DELETE")) >= 1, 3)
    time.sleep(0.8)
    assert s.mode is None


def test_460_ac7_a_name_with_one_public_answer_among_private_ones_is_never_contacted(screens):
    s = screens()
    for answer in (["127.0.0.1", "8.8.8.8"], ["8.8.8.8", "127.0.0.1"]):
        c = Client(port=s.port, allow_loopback=True, resolver=lambda h, a=answer: a)
        with pytest.raises(SignageError) as e:
            c.pair("rink-screen.local", CODE)
        assert e.value.code == "not_local"
    assert s.requests == []


# ---- sending ----------------------------------------------------------------------------------------------------
def test_a_mode_change_is_put_to_every_screen_with_its_own_token_and_idle_deletes(tmp_path, screens):
    a, b = screens(), screens()
    mode = ["idle"]
    cfg, link = make_link(tmp_path, mode)
    link.client = by_host({"10.0.0.1": a, "10.0.0.2": b})
    for s, host, name in ((a, "10.0.0.1", "A"), (b, "10.0.0.2", "B")):
        s.code = CODE
        link.pair(host, CODE, name)
    mode[0] = "game"
    link.tick()
    assert a.mode == "game" and b.mode == "game"
    assert a.calls("PUT")[-1]["token"] in a.tokens and b.calls("PUT")[-1]["token"] in b.tokens
    assert a.calls("PUT")[-1]["body"] == {"mode": "game", "minutes": signage.MODE_MINUTES}
    assert a.calls("PUT")[-1]["token"] not in b.tokens
    assert a.calls("PUT")[-1]["host"].startswith("10.0.0.1:")
    mode[0] = "idle"
    link.tick()
    assert a.mode is None and b.mode is None and a.calls("DELETE") and b.calls("DELETE")
    assert all(r["state"] == "ok" and r["action"] == "clear" for r in link.list())


def test_every_mode_name_is_sent_as_it_is(tmp_path, screens):
    s = screens()
    mode = ["idle"]
    _, link = make_link(tmp_path, mode, s)
    pair(link, s)
    for m in signage.MODES:
        mode[0] = m
        link.tick()
        assert s.mode == m
    assert [r["body"]["mode"] for r in s.calls("PUT")] == list(signage.MODES)


def test_nothing_is_sent_again_while_the_mode_is_the_same(tmp_path, screens):
    s = screens()
    mode = ["game"]
    _, link = make_link(tmp_path, mode, s)
    pair(link, s)
    link.tick()
    link.tick()
    link.tick()
    assert len(s.calls("PUT")) == 1


def test_the_modes_that_release_the_screens_are_configurable(tmp_path, screens):
    s = screens()
    mode = ["training"]
    cfg, link = make_link(tmp_path, mode, s)
    pair(link, s)
    link.tick()
    assert s.mode == "training"
    cfg.update("signage", lambda v: {**v, "release": ["idle", "training"]}, {})
    link.tick()
    assert s.mode is None                                      # the next tick sees the new setting
    mode[0] = "game"
    link.tick()
    assert s.mode == "game"


def test_release_takes_only_the_six_modes_and_idle(tmp_path, screens):
    cfg, link = make_link(tmp_path, ["idle"])
    cfg.set("signage", {"release": ["idle", "training", "bogus", 5, "Game"]})
    assert link.release() == ["idle", "training"]
    cfg.set("signage", {"release": "idle"})
    assert link.release() == ["idle"]
    model = backup_mod._config_model()
    base = {"screens": [], "release": ["idle", *signage.MODES]}
    model.model_validate({"pin": cfg.snapshot()["pin"], "signage": base})
    with pytest.raises(Exception):
        model.model_validate({"pin": cfg.snapshot()["pin"], "signage": {"release": ["idle", "bogus"]}})


def test_startup_sends_the_current_mode_and_a_pair_does_too(tmp_path, screens):
    s = screens()
    mode = ["game"]
    _, link = make_link(tmp_path, mode, s, poll_s=0.01)
    pair(link, s)
    link.start()
    try:
        assert wait_for(lambda: s.mode == "game")
    finally:
        link.close()


def test_the_refresh_timer_sends_again_every_ten_minutes(tmp_path, screens):
    s = screens()
    mode = ["game"]
    clock = Clock()
    _, link = make_link(tmp_path, mode, s, clock=clock)
    assert signage.REFRESH_S == 600
    pair(link, s)
    link.tick()
    assert len(s.calls("PUT")) == 1
    clock.t += signage.REFRESH_S - 1
    link.tick()
    assert len(s.calls("PUT")) == 1
    clock.t += 1
    s.mode = None                                              # the screen rebooted and forgot
    link.tick()
    assert len(s.calls("PUT")) == 2 and s.mode == "game"
    clock.t += signage.REFRESH_S
    mode[0] = "idle"
    link.tick()
    clock.t += signage.REFRESH_S
    link.tick()
    assert len(s.calls("DELETE")) == 1                         # a released screen is not released again (#460 AC1)


def test_a_screen_that_was_down_gets_the_mode_when_it_is_back(tmp_path, screens):
    s = screens()
    mode = ["game"]
    clock = Clock()
    _, link = make_link(tmp_path, mode, s, clock=clock)
    pair(link, s)
    s.fail_next = 1
    link.tick()
    (row,) = link.list()
    assert row["state"] == "error" and row["code"] == "failed" and s.mode is None
    link.tick()
    assert s.mode is None                                      # not again at once
    clock.t += signage.RETRY_S
    link.tick()
    assert s.mode == "game" and link.list()[0]["state"] == "ok"


def test_send_now_sends_again_at_once(tmp_path, screens):
    s = screens()
    _, link = make_link(tmp_path, ["game"], s)
    rec = pair(link, s)
    link.tick()
    s.mode = None
    assert link.send_now("nope") is False
    assert link.send_now(rec["id"]) is True
    link.tick()
    assert s.mode == "game" and len(s.calls("PUT")) == 2
    assert link.send_now() is True
    link.tick()
    assert len(s.calls("PUT")) == 3


def test_status_per_screen_has_fixed_codes(tmp_path, screens):
    s = screens()
    mode = ["game"]
    clock = Clock()
    _, link = make_link(tmp_path, mode, s, clock=clock)
    pair(link, s)
    (token,) = s.tokens
    assert link.list()[0]["state"] == "new"
    link.tick()
    row = link.list()[0]
    assert row["state"] == "ok" and row["code"] is None and row["mode"] == "game" and row["action"] == "set" and row["at"]
    s.tokens.clear()                                           # the screen forgot the pairing
    mode[0] = "pregame"
    link.tick()
    assert link.list()[0]["state"] == "error" and link.list()[0]["code"] == "rejected"
    s.tokens[token] = "id"
    s.modes.discard("eisdisco")                                # not in the signage modeMap
    mode[0] = "eisdisco"
    link.tick()
    assert link.list()[0]["code"] == "unmapped"
    s.status_next = 429
    mode[0] = "training"
    link.tick()
    assert link.list()[0]["code"] == "rate_limited"
    clock.t += signage.RETRY_S
    link.tick()
    assert link.list()[0]["state"] == "ok" and s.mode == "training"


# ---- the token is a secret --------------------------------------------------------------------------------------
def test_the_token_never_reaches_a_log(tmp_path, screens, caplog):
    caplog.set_level(logging.DEBUG)
    s = screens()
    mode = ["game"]
    clock = Clock()
    cfg, link = make_link(tmp_path, mode, s, clock=clock)
    pair(link, s)
    (token,) = s.tokens
    link.tick()
    s.tokens.clear()
    mode[0] = "idle"
    link.tick()                                                # a rejected token
    s.tokens[token] = "id"
    s.fail_next = 2
    clock.t += signage.RETRY_S
    link.tick()
    s.status_next = 429
    clock.t += signage.RETRY_S
    link.tick()
    dead = FakeScreen()
    port = dead.port
    dead.close()
    link.client = Client(port=port, allow_loopback=True, timeout=0.3)
    mode[0] = "game"
    link.tick()                                                # unreachable
    assert wait_for(lambda: link.list()[0]["code"] == "unreachable")
    assert token not in caplog.text and token[:12] not in caplog.text
    assert "Bearer" not in caplog.text


def test_the_token_is_not_in_a_plain_backup_and_comes_back_with_secrets(tmp_path, screens):
    assert "signage" in backup_mod.SECRET_TOP
    cfg = Config(tmp_path / "data")
    cfg.set("signage", {"screens": [{"id": "0a1b2c3d", "name": "Eingang", "host": "192.168.1.50", "token_id": "abcd1234",
                                     "token": "T" * 43, "paired_at": 1700000000}], "release": ["idle"]})
    assert "signage" not in backup_mod.public_config(cfg.snapshot())
    model = backup_mod._config_model()
    model.model_validate(cfg.snapshot())
    bad = cfg.snapshot()
    bad["signage"]["screens"][0]["host"] = "8.8.8.8 evil"
    with pytest.raises(Exception):
        model.model_validate(bad)


# ---- the clock is never held up ---------------------------------------------------------------------------------
def test_the_timeout_is_two_seconds():
    assert signage.TIMEOUT_S == 2.0 and Client().timeout == 2.0


def test_a_slow_screen_is_cut_off_at_the_timeout_and_never_blocks_the_engine(tmp_path, screens):
    slow = screens()
    engine = make_engine()
    cfg, link = make_link(tmp_path, ["game"], slow, timeout=0.4)
    pair(link, slow)
    slow.delay = 3.0
    link.mode_fn = lambda: signage.mode_name(engine)
    engine.board.begin_game()
    link.poll_s = 0.01
    link.start()
    try:
        assert wait_for(lambda: len(slow.requests) >= 2)       # pairing plus the first push is in flight
        worst = 0.0
        for _ in range(50):                                    # the scoreboard keeps working while the screen hangs
            t0 = time.monotonic()
            engine.board.goal("home")
            engine.state()
            worst = max(worst, time.monotonic() - t0)
        assert worst < 0.2
        assert wait_for(lambda: link.list()[0]["state"] == "error", 3.0)
        assert link.list()[0]["code"] == "unreachable"
    finally:
        link.close()


def test_a_slow_pair_call_returns_within_the_timeout(tmp_path, screens):
    s = screens(delay=2.0)
    _, link = make_link(tmp_path, ["idle"], s, timeout=0.3)
    t0 = time.monotonic()
    with pytest.raises(SignageError) as e:
        link.pair("127.0.0.1", CODE, "X")
    assert e.value.code == "unreachable" and time.monotonic() - t0 < 1.5


def test_a_dead_screen_does_not_delay_the_others(tmp_path, screens):
    slow, fast = screens(), screens()
    mode = ["idle"]
    cfg, link = make_link(tmp_path, mode)
    link.client = by_host({"10.0.0.1": slow, "10.0.0.2": fast}, {"10.0.0.1": 0.5})
    for s, host, name in ((slow, "10.0.0.1", "Langsam"), (fast, "10.0.0.2", "Schnell")):
        s.code = CODE
        link.pair(host, CODE, name)
    slow.delay = 2.0
    mode[0] = "game"
    t0 = time.monotonic()
    link.tick()
    assert fast.mode == "game" and time.monotonic() - t0 < 1.5
    rows = {r["name"]: r for r in link.list()}
    assert rows["Schnell"]["state"] == "ok" and rows["Langsam"]["code"] == "unreachable"


def test_the_engine_never_calls_the_link():
    src = (Path(signage.__file__).parent / "engine.py").read_text("utf-8")
    assert "signage" not in src


# ---- the API and the admin card ---------------------------------------------------------------------------------
@pytest.fixture
def rig(tmp_path, screens):
    s = screens()
    app = create_app(Engine(MockTransport(), Scoreboard(), auto_send=False), tmp_path / "captures", data_dir=tmp_path / "data")
    app.state.signage.client, app.state.signage.allow_loopback = lan_client(s), True
    clients = []

    def client(host=LOCAL, admin=False):
        c = TestClient(app, client=host)
        c.__enter__()
        clients.append(c)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    yield client, app, s, tmp_path / "data"
    for c in clients:
        c.__exit__(None, None, None)


def test_api_pair_list_send_and_remove(rig):
    client, app, s, data = rig
    admin = client(admin=True)
    assert admin.get("/api/signage").json()["screens"] == []
    r = admin.post("/api/signage/screens", json={"address": "127.0.0.1", "code": CODE, "name": "Eingang"})
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["name"] == "Eingang" and "token" not in rec
    state = admin.get("/api/signage").json()
    assert [x["id"] for x in state["screens"]] == [rec["id"]]
    assert state["modes"] == list(signage.MODES) and state["release"] == ["idle"] and state["mode"] == "idle"
    assert s.tokens and all(t not in admin.get("/api/signage").text for t in s.tokens)
    assert admin.post("/api/signage/send", json={}).json() == {"ok": True}
    assert admin.post("/api/signage/send", json={"id": "00000000"}).status_code == 404
    assert admin.delete(f"/api/signage/screens/{rec['id']}").status_code == 200
    assert admin.delete(f"/api/signage/screens/{rec['id']}").status_code == 404
    assert admin.get("/api/signage").json()["screens"] == []


def test_api_is_for_the_pin_session_only(rig):
    client, app, s, _ = rig
    viewer, op, admin = client(OTHER), client(), client(admin=True)
    token = admin.post("/api/admin/tokens", json={"name": "skript"}).json()["token"]
    bearer = client(OTHER)
    bearer.headers["Authorization"] = f"Bearer {token}"
    body = {"address": "127.0.0.1", "code": CODE, "name": "X"}
    for method, path, kw in (("post", "/api/signage/screens", {"json": body}), ("post", "/api/signage/send", {"json": {}}),
                             ("delete", "/api/signage/screens/0a1b2c3d", {})):
        assert getattr(viewer, method)(path, **kw).status_code == 401, path
        assert getattr(op, method)(path, **kw).status_code == 401, path
        assert getattr(bearer, method)(path, **kw).status_code == 403, path
        r = getattr(admin, method)(path, headers={"Origin": "https://evil.example"}, **kw)
        assert r.status_code == 403, path
    assert viewer.get("/api/signage").status_code == 401 and op.get("/api/signage").status_code == 401
    assert bearer.get("/api/signage").status_code == 200       # a read is fine with a token
    assert s.requests == [] and app.state.signage.list() == []


@pytest.mark.parametrize("body,code", [
    ({"address": "8.8.8.8", "code": CODE, "name": "X"}, "bad_address"),
    ({"address": "https://10.20.30.40", "code": CODE, "name": "X"}, "bad_address"),
    ({"address": "127.0.0.1", "code": "short", "name": "X"}, "bad_code"),
    ({"address": "127.0.0.1", "code": CODE, "name": ""}, "bad_name"),
    ({"address": "127.0.0.1", "code": CODE, "name": "x" * 41}, "bad_name"),
    ({"address": "127.0.0.1", "code": CODE}, "bad_body"),
    ({"address": "127.0.0.1", "code": CODE, "name": "X", "extra": 1}, "bad_body"),
    ({"address": 5, "code": CODE, "name": "X"}, "bad_body"),
])
def test_api_refusals_are_fixed_sentences_that_never_echo_the_input(rig, body, code):
    client, *_ = rig
    admin = client(admin=True)
    body = {k: (v + "SECRETECHO" if k == "name" and isinstance(v, str) and v and code != "bad_name" else v) for k, v in body.items()}
    r = admin.post("/api/signage/screens", json=body)
    assert r.status_code in (400, 422), r.text
    assert r.json()["detail"]["code"] == code
    assert "SECRETECHO" not in r.text and CODE not in r.text and "8.8.8.8" not in r.text and "10.20.30.40" not in r.text


def test_api_refuses_a_broken_body_without_echo(rig):
    client, *_ = rig
    admin = client(admin=True)
    for raw, ctype in ((b'{"code": "' + CODE.encode(), "application/json"), (b"x" * 5000, "application/json"),
                       (json.dumps({"code": CODE}).encode(), "text/plain"), (b'["' + CODE.encode() + b'"]', "application/json")):
        r = admin.post("/api/signage/screens", content=raw, headers={"Content-Type": ctype})
        assert r.status_code in (400, 422) and r.json()["detail"]["code"] == "bad_body" and CODE not in r.text


def test_api_pair_failure_answers_a_german_sentence(rig):
    client, app, s, _ = rig
    admin = client(admin=True)
    r = admin.post("/api/signage/screens", json={"address": "127.0.0.1", "code": "WRONG123", "name": "X"})
    d = r.json()["detail"]
    assert r.status_code == 422 and d["code"] == "bad_code" and "WRONG123" not in r.text
    assert d["message"] and d["message"][0].isupper()


def test_api_secrets_do_not_show_up_anywhere_else(rig):
    client, app, s, data = rig
    admin, op = client(admin=True), client()
    admin.post("/api/signage/screens", json={"address": "127.0.0.1", "code": CODE, "name": "Eingang"})
    (token,) = s.tokens
    everything = [admin.get("/api/signage").text, admin.get("/api/admin/state").text, admin.get("/api/config").text,
                  op.get("/api/config").text, op.get("/api/state").text, admin.get("/api/backup").content.decode("latin-1")]
    for text in everything:
        assert token not in text
    full = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content
    import io
    import zipfile
    cfg = json.loads(zipfile.ZipFile(io.BytesIO(full)).read("config.json"))
    assert cfg["signage"]["screens"][0]["token"] == token


def test_the_server_starts_and_stops_the_link_with_the_app(tmp_path, screens):
    s = screens()
    app = create_app(Engine(MockTransport(), Scoreboard(), auto_send=False), tmp_path / "captures", data_dir=tmp_path / "data")
    link = app.state.signage
    link.client, link.allow_loopback = lan_client(s), True
    with TestClient(app, client=LOCAL) as c:
        assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        link.poll_s = 0.01
        assert c.post("/api/signage/screens", json={"address": "127.0.0.1", "code": CODE, "name": "X"}).status_code == 200
        assert link._thread is not None and link._thread.is_alive()
    assert link._thread is None or not link._thread.is_alive()
    assert not [t for t in threading.enumerate() if t.name == "signage-link"]


def test_panel_card_texts_exist_in_both_languages_without_dashes():
    de = json.loads((WEB / "i18n" / "de.json").read_text("utf-8"))
    en = json.loads((WEB / "i18n" / "en.json").read_text("utf-8"))
    assert set(de) == set(en)
    src = (WEB / "panel" / "admin-signage.js").read_text("utf-8")
    keys = set(re.findall(r"\bt\('([a-zA-Z0-9_.]+)'", src)) | set(re.findall(r"'(signage\.[a-zA-Z0-9_.]+)'", src))
    assert keys and not sorted(k for k in keys if not k.endswith(".") and k not in de)
    for code in ("bad_address", "bad_code", "bad_name", "bad_body", "unreachable", "not_local", "rate_limited", "failed",
                 "duplicate", "too_many", "screen_full", "write_failed", "session"):
        assert f"signage.err.{code}" in de
    for code in ("rejected", "unmapped", "unreachable", "not_local", "rate_limited", "failed"):
        assert f"signage.status.{code}" in de
    for k in [k for k in de if k.startswith("signage.")]:
        assert not any(d in de[k] or d in en[k] for d in DASHES), k
    assert not any(d in src for d in DASHES)
    admin_js = (WEB / "panel" / "admin.js").read_text("utf-8")
    assert "signageCard" in admin_js and "admin-signage.js" in admin_js


def test_the_files_written_have_no_em_or_en_dashes():
    root = Path(signage.__file__).parent
    for p in (root / "signage.py", root / "signage_link.py", root / "api_signage.py", Path(__file__),
              Path(__file__).with_name("signage_fakes.py")):
        assert not any(d in p.read_text("utf-8") for d in DASHES), p
