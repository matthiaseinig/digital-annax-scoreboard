"""Issue #399: no timer and no new game on the board ever ends a hockey-online link. A scoresheet that ticked "Für die
nächsten Spiele behalten" reports ``final`` and closes its socket (protocol 4.7, no "kept" signal): the link is parked,
stays up over any gap and is carried on by the next scoresheet. A parked link does not block: a code the operator types
replaces it, "Trennen" ends it, and the relay's retention frees the field. Against the strict local fake relay
(tests/ho_relay_fakes.py); the offers and calls over a parked link are in tests/test_ho_keep_link_399.py.

The gaps are real jumps of ``time.monotonic`` and ``time.time`` (``Clock``), so whatever counts time sees them. The
monotonic clock starts at 5 s, like a freshly booted Pi."""
import time

import pytest
from ho_relay_fakes import FakeRelay, wait_for
from test_horelay_gameinfo_335 import GUEST, HOME, info, team

from stadionuhr.config import Config
from stadionuhr.horelay import RelayError
from stadionuhr.horelay.fields import HoFields
from stadionuhr.horelay.gameinfo import GameInfo
from stadionuhr.journal import Journal, attach
from stadionuhr.state import Scoreboard

MIN = 60.0
HOUR = 3600.0
FAST = {"sample_s": 0.02, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ping_every_s": 30.0,
        "ack_timeout_s": 2.0}
SETTLE_S = 1.3          # longer than one round of anything the relay thread does once a second


class Clock:
    """``time.monotonic`` from 5 s on and ``time.time``, both moved by ``jump``."""

    def __init__(self, monkeypatch):
        mono, wall, self.ahead = time.monotonic, time.time, 0.0
        start = mono()
        monkeypatch.setattr(time, "monotonic", lambda: mono() - start + 5.0 + self.ahead)
        monkeypatch.setattr(time, "time", lambda: wall() + self.ahead)

    def jump(self, seconds: float) -> None:
        time.sleep(SETTLE_S)            # what starts to count at the last event has started
        self.ahead += seconds
        time.sleep(SETTLE_S)


class Pi:
    """One StadionUhr: board, journal and the fields' links on one data folder; ``restart`` is a new process."""

    def __init__(self, tmp_path, fake, clock):
        self.dir, self.fake, self.clock = tmp_path / "data", fake, clock
        self.done = []
        self._boot()

    def _boot(self):
        self.board = Scoreboard()
        self.journal = Journal(self.dir)
        attach(self.board, self.journal)
        self.hf = HoFields(Config(self.dir), self.dir, board=self.board, wallclock=None,
                           clock_running=lambda: self.board.clock.running,
                           relay_kw={"base": self.fake.base, "ws_base": self.fake.ws_base,
                                     "mono": lambda: time.monotonic(), **FAST})
        self.a = self.hf.relay("A")
        self.a.on_done.append(lambda: self.done.append(1))
        self.hf.attach_journal(self.journal)
        self.hf.start()

    def close(self):
        self.hf.close(3.0)
        for f in self.hf.names:
            t = self.hf.relay(f)._thread
            assert t is None or not t.is_alive()

    def restart(self):
        self.close()
        self._boot()
        for f in self.hf.active():
            if self.hf.relay(f).paired:
                self.online(f)

    def online(self, f="A"):
        wait_for(lambda: self.hf.relay(f).status()["state"] == "online", what=f"{f} online")

    def new_link(self):
        link_id, code = self.fake.create_link()
        self.fake.room(link_id).refilled = time.monotonic()       # the default is the unpatched clock
        return link_id, code

    def pair(self, f="A"):
        link_id, code = self.new_link()
        self.hf.pair(f, code)
        self.online(f)
        return link_id

    def mode(self, link_id, mode, f="A"):
        self.fake.host_mode(mode, link_id)
        wait_for(lambda: self.hf.relay(f).outbox.get("host_mode") == mode, what=f"{f} {mode}")

    def park(self, link_id, f="A"):
        """The scorekeeper signs: ``final``, then the kept link's socket closes."""
        self.mode(link_id, "final", f)
        self.fake.host_here(False, link_id)
        wait_for(lambda: self.hf.relay(f).status()["peer"] is False, what=f"{f} host gone")

    def take_over(self, link_id, f="A", mode="pregame"):
        """"Stadionuhr übernehmen" in the next scoresheet: the same link, no code."""
        self.fake.host_here(True, link_id)
        self.mode(link_id, mode, f)

    def new_game(self):
        self.board.reset()

    def start(self):
        self.board.begin_game()
        self.board.start_clock()

    def finish(self):
        self.board.abort_game()
        assert self.board.phase == "final"

    def periods(self, link_id, game):
        """The types host game ``game`` of the link got from this Pi."""
        return [t for g, _e, _s, t, _i in self.fake.stored_games(link_id) if g == game]

    def kept(self, link_id, f="A"):
        rec = self.hf.relay(f).link()
        return (rec is not None and rec["link_id"] == link_id and not rec.get("ending")
                and link_id in self.fake.rooms
                and not [x for x in self.fake.room(link_id).host_frames if x["t"] == "ended"])


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch)


@pytest.fixture
def fake(clock):
    relay = FakeRelay()
    yield relay
    relay.close()


@pytest.fixture
def pi(tmp_path, fake, clock):
    p = Pi(tmp_path, fake, clock)
    yield p
    p.close()


def play(pi, link_id, game):
    """One game on the board with its scoresheet live, up to the board's end."""
    pi.mode(link_id, "live")
    pi.start()
    wait_for(lambda: "period.start" in pi.periods(link_id, game), what=f"period start of host game {game}")
    pi.finish()


# ---- AC1: the gap ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fields", ["A", "AB"])
def test_ac1_a_final_link_survives_two_hours_and_the_next_scoresheet_takes_it_over(pi, fake, clock, fields):
    pi.hf.set_count(len(fields))
    ids = {f: pi.pair(f) for f in fields}
    for f in fields:
        pi.mode(ids[f], "live", f)
    pi.start()
    for f in fields:
        wait_for(lambda: pi.periods(ids[f], 0), what=f"{f} period start")
    pi.finish()
    for f in fields:
        pi.park(ids[f], f)
    clock.jump(2 * HOUR)
    assert all(pi.kept(ids[f], f) for f in fields)
    for f in fields:
        pi.take_over(ids[f], f)
    pi.new_game()
    pi.start()
    for f in fields:
        wait_for(lambda: pi.periods(ids[f], 1) == ["period.start"], what=f"{f} next game on the same link")
    assert all(pi.kept(ids[f], f) for f in fields) and len(fake.redeems) == len(fields)


def test_ac1_final_host_gone_neues_spiel_then_the_takeover_without_a_new_code(pi, fake, clock):
    link = pi.pair()
    play(pi, link, 0)
    pi.park(link)
    clock.jump(11 * MIN)
    pi.new_game()
    clock.jump(11 * MIN)
    assert pi.kept(link)
    pi.take_over(link)
    play(pi, link, 1)
    assert pi.kept(link) and len(fake.redeems) == 1


def test_ac1_a_restart_while_parked_and_a_takeover_while_the_pi_is_offline(pi, fake, clock):
    link = pi.pair()
    play(pi, link, 0)
    pi.park(link)
    pi.restart()
    clock.jump(20 * MIN)
    assert pi.kept(link) and pi.a.parked              # the welcome tells it again: final, host gone
    fake.offline(link)
    wait_for(lambda: pi.a.status()["state"] == "offline", what="offline")
    assert not pi.a.parked                            # what the host does meanwhile is unknown
    fake.room(link).host_present = True
    fake.host_mode("pregame", link)                   # the next scoresheet, unseen by the Pi
    pi.new_game()
    clock.jump(30 * MIN)
    fake.offline(link, False)
    pi.online()
    play(pi, link, 1)
    assert pi.kept(link) and len(fake.redeems) == 1


# ---- AC2: a new game on the board ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("signed", [True, False])
def test_ac2_a_new_game_on_the_board_never_ends_the_link(pi, fake, clock, signed):
    link = pi.pair()
    play(pi, link, 0)
    if signed:
        pi.park(link)
    clock.jump(11 * MIN)
    pi.new_game()
    clock.jump(1 * MIN)
    assert pi.kept(link)
    pi.start()                                        # and its clock runs before any scoresheet took over
    clock.jump(1 * MIN)
    assert pi.kept(link)
    if not signed:
        pi.park(link)
    pi.take_over(link)
    wait_for(lambda: pi.periods(link, 1) == ["period.start"], what="the running game goes to its scoresheet")
    assert pi.kept(link) and len(fake.redeems) == 1


# ---- AC3: several games in one day -----------------------------------------------------------------------------------------
def test_ac3_a_cup_day_four_games_on_one_link(pi, fake, clock):
    """Gaps of 5, 22 and 84 minutes; the board's new game before the signature, between signature and takeover (with a
    restart of the Pi in the gap), and after the takeover."""
    link = pi.pair()
    pi.mode(link, "pregame")
    play(pi, link, 0)

    pi.new_game()                                     # game 2 on the board, game 1 not signed yet
    clock.jump(2 * MIN)
    pi.park(link)
    clock.jump(3 * MIN)
    pi.take_over(link, mode="preparation")
    play(pi, link, 1)

    pi.park(link)
    clock.jump(22 * MIN)
    pi.take_over(link)                                # game 3: the scoresheet first, then the board
    pi.new_game()
    play(pi, link, 2)

    pi.park(link)
    clock.jump(40 * MIN)
    pi.restart()
    pi.new_game()                                     # game 4: signed, the board next, the takeover last
    clock.jump(44 * MIN)
    pi.take_over(link)
    pi.mode(link, "live")
    pi.start()
    wait_for(lambda: pi.periods(link, 3) == ["period.start"], what="period start of game 4")
    for _ in range(4):                                # nothing of games 1 to 3 comes due while game 4 runs
        clock.jump(1 * HOUR)
        assert pi.kept(link) and pi.board.clock.running

    assert len(fake.redeems) == 1 and pi.done == []
    starts = [i for _g, _e, _s, t, i in fake.stored_games(link) if t == "period.start"]
    assert len(starts) == len(set(starts)) == 4       # every game's start once, in its own scoresheet
    assert not fake.room(link).violations


# ---- AC4: a leftover link does not block -----------------------------------------------------------------------------------
def test_ac4_a_typed_code_replaces_a_parked_link(pi, fake, clock):
    old = pi.pair()
    play(pi, old, 0)
    pi.park(old)
    new = pi.pair()
    assert pi.kept(new) and old not in fake.rooms     # the old one ended at the relay: its browser is told too
    pi.mode(new, "live")
    pi.new_game()
    pi.start()
    wait_for(lambda: pi.periods(new, 0) == ["period.start"], what="the new link's game")
    clock.jump(1 * MIN)
    assert pi.kept(new)


def test_ac4_a_wrong_code_costs_the_parked_link_nothing(pi):
    link = pi.pair()
    pi.park(link)
    with pytest.raises(RelayError) as e:
        pi.hf.pair("A", "7KQ2-M9XD")
    assert e.value.code == "code_unknown" and pi.kept(link) and pi.a.parked


@pytest.mark.parametrize("state", ["pregame", "live", "final-host-here", "offline"])
def test_ac4_only_a_parked_link_is_replaced(pi, fake, state):
    link = pi.pair()
    pi.mode(link, "final" if state in ("final-host-here", "offline") else state)
    if state == "offline":
        fake.host_here(False, link)
        fake.offline(link)
        wait_for(lambda: pi.a.status()["state"] == "offline", what="offline")
    _new, code = pi.new_link()
    with pytest.raises(RelayError) as e:
        pi.hf.pair("A", code)
    assert e.value.code == "already_paired" and pi.kept(link) and len(fake.redeems) == 1


def test_ac4_a_takeover_during_the_redeem_keeps_the_link_and_ends_the_new_one(pi, fake):
    link = pi.pair()
    pi.park(link)
    new, code = pi.new_link()
    post = pi.a.http_post

    def slow(*a):
        out = post(*a)
        pi.take_over(link)
        return out
    pi.a.http_post = slow
    with pytest.raises(RelayError) as e:
        pi.hf.pair("A", code)
    assert e.value.code == "already_paired" and pi.kept(link)
    wait_for(lambda: new not in fake.rooms, what="the link not taken ended at the relay")


def test_ac4_the_operator_disconnects_a_parked_link(pi, fake):
    link = pi.pair()
    pi.park(link)
    assert pi.hf.unpair("A")["end_confirmed"] and link not in fake.rooms and not pi.a.paired


@pytest.mark.parametrize("online", [True, False])
def test_ac4_the_relays_retention_frees_the_field(pi, fake, clock, online):
    link = pi.pair()
    play(pi, link, 0)
    pi.park(link)
    if online:
        fake.wipe(link)                               # close 4000
    else:
        fake.offline(link)
        wait_for(lambda: pi.a.status()["state"] == "offline", what="offline")
        fake.rooms.pop(link)
        fake.refuse_links.clear()                     # the reconnect gets 4404
    wait_for(lambda: not pi.a.paired, what="the field is free")
    assert pi.a.status()["state"] == "ended" and pi.a.config.get("ho_relay") is None
    assert pi.kept(pi.pair())


# ---- AC5: the team data ----------------------------------------------------------------------------------------------------
NEXT = (team("EC Musterstadt", "ECM", "#112233", "#ffffff", None), team("EV Beispiel", "EVB", "#445566", "#ffffff", None))


@pytest.fixture
def named(pi, fake):
    """The team data as server.py wires it on field A, on a tk.v3 link."""
    fake.v2 = fake.v3 = True
    gi = GameInfo(None, threaded=False)
    pi.a.game_info_listeners.append(gi.on_frame)
    pi.a.on_done.append(gi.clear)
    return gi


def shown(gi):
    s = gi.summary()
    return s and s["teams"]["home"]["name"]


def parked_with_data(pi, fake, gi):
    link = pi.pair()
    fake.host_game_info(info(7, HOME, GUEST), link_id=link)
    play(pi, link, 0)
    wait_for(lambda: shown(gi) == "EV Füssen", what="the first game's data")
    pi.park(link)
    return link


def test_ac5_no_hook_while_kept_and_the_next_games_data_replaces_the_old(pi, fake, clock, named):
    link = parked_with_data(pi, fake, named)
    clock.jump(2 * HOUR)
    pi.new_game()
    named.on_new_game(paired=pi.a.paired, v3=pi.a.speaks_info())
    clock.jump(1 * MIN)
    assert pi.done == [] and shown(named) == "EV Füssen"
    pi.take_over(link)
    fake.host_game_info(info(1, *NEXT, game="b" * 10), link_id=link)        # a lower rev: another game all the same
    wait_for(lambda: shown(named) == "EC Musterstadt", what="the next game's data")
    assert pi.done == []


@pytest.mark.parametrize("how", ["retention", "disconnect", "code"])
def test_ac5_a_parked_link_that_goes_after_a_new_game_takes_the_old_data_along(pi, fake, named, how):
    """The new game on the board kept the data for the link's next scoresheet; that one never comes."""
    link = parked_with_data(pi, fake, named)
    pi.new_game()
    named.on_new_game(paired=pi.a.paired, v3=pi.a.speaks_info())
    assert shown(named) == "EV Füssen"
    if how == "retention":
        fake.wipe(link)
    elif how == "disconnect":
        pi.hf.unpair("A")
    else:
        pi.pair()
    wait_for(lambda: pi.done == [1], what="the hook")
    assert shown(named) is None


def test_ac5_the_usual_end_by_hockey_online_leaves_the_data_to_the_board(pi, fake, named):
    """Not kept: the host ends the link seconds after the final, the board still shows that game."""
    link = pi.pair()
    fake.host_game_info(info(7, HOME, GUEST), link_id=link)
    play(pi, link, 0)
    pi.mode(link, "final")
    fake.end_by_host(link)
    wait_for(lambda: not pi.a.paired, what="ended")
    time.sleep(0.2)
    assert pi.done == [] and shown(named) == "EV Füssen"
