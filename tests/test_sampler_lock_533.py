"""#533: the relay sampler never waits for a config or outbox write while it holds the board lock.

Since #527 the sampler looks at the hold and reads the board in one hold of the board lock (#525). While a field holds a resumed
game apart (``HoRelay.apart``, #442), that look reads the link record (config.json) and the outbox, whose writes hold their own
lock through the fsync. The board lock then waited for the write, and the last-minute sender, which waits at most
``Engine.LAST_MINUTE_LOCK_S`` for it (engine.py ``_lastmin_frame``), skipped a turn.

- AC1: no board-lock wait over ``LAST_MINUTE_LOCK_S`` caused by a config (or outbox) write while a field is apart. The sampler
  asks the files before it takes the board lock (``HoRelay._apart_look``) and decides under it (``_apart_settle``); what it
  sends does not change: a game held apart is held, one whose hold is over is sampled, and a look that is older than a hold set
  since holds for that sample.
- AC2: the discard route ("Verwerfen" while no game is live, server.py ``discard_to_idle``) has no H2 race of #525: it puts a
  begun game back into the pregame in one hold of the board lock and turns the hold on again in a later one. A sample in
  between reads the board of the begun game, which "Zurück ins Pregame" does not change for the clock (an untouched game,
  state.py ``back_to_pregame``): no fresh anchor is made, none goes out, and the resume sends the real time."""
import threading
import time

import pytest
from ho_relay_fakes import wait_for
from test_horelay_restart_anchor import QUIET_S, anchors, fake, site, synced  # noqa: F401  (fixtures)

from stadionuhr import config as config_mod
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.horelay import outbox as outbox_mod
from stadionuhr.horelay.clockfeed import read_clock
from stadionuhr.horelay.service import SECTION, HoRelay
from stadionuhr.state import Scoreboard

LIMIT = 5.0         # s: how long a step waits for another thread before the test fails instead of hanging


class Journal:
    """The journal's part the relay reads: game 7 on the board, a real game (not a practice)."""
    game, epoch, local, played = 7, 7, False, False
    listeners = []  # noqa: RUF012

    def since(self, seq):
        return []

    def mark(self):
        return 7, 0

    def on_board(self):
        return self.game

    def number_on_card(self):
        return self.game


def apart_relay(tmp_path):
    """A paired relay on a real config and a real board whose resumed game 7 is not the sheet's (``apart``, #442)."""
    config = Config(tmp_path / "cfg")
    config.set(SECTION, {"link_id": "a" * 22, "token": "t" * 43, "gen": "g1"})
    board = Scoreboard()
    relay = HoRelay(config, tmp_path, board=board)
    assert relay.paired
    relay._journal = Journal()
    relay.outbox.set_game_journal(None)         # no game of the host's sheet is known: the resumed game stays apart
    with board.lock:
        relay.resumed()
    assert relay.apart()
    return relay, config, board


def gated_write(monkeypatch, module):
    """``atomic_write_json`` of ``module`` waits for ``go`` (a write of the config or the outbox whose fsync takes long): its
    caller holds that file's lock meanwhile. Returns (writing, go)."""
    writing, go, real = threading.Event(), threading.Event(), module.atomic_write_json

    def slow(*a, **k):
        writing.set()
        go.wait(LIMIT)
        return real(*a, **k)
    monkeypatch.setattr(module, "atomic_write_json", slow)
    return writing, go


class Watched:
    """A file's lock that tells (``asked``) when the sampler goes for it. The sampler's first ``skip`` looks at the file pass
    before the write begins (its read of the link record before the board lock, ``_sample_once``); the write begins after them."""

    def __init__(self, real, asked: threading.Event, skip: int, begin):
        self.real, self.asked, self.skip, self.begin = real, asked, skip, begin
        self.sampler: threading.Thread | None = None

    def __enter__(self):
        if threading.current_thread() is self.sampler and self.skip == 0:
            self.asked.set()
        self.real.acquire()
        return self

    def __exit__(self, *_exc) -> None:
        self.real.release()
        if threading.current_thread() is self.sampler and self.skip > 0:
            self.skip -= 1
            if self.skip == 0:
                self.begin()

    def acquire(self, *a, **k):
        if threading.current_thread() is self.sampler and self.skip == 0 and k.get("blocking", True):
            self.asked.set()                         # a wait for the file, not a try (``Outbox.beside``)
        return self.real.acquire(*a, **k)

    def release(self) -> None:
        self.real.release()


def board_wait_during_a_write(relay, board, owner, monkeypatch, module, write, skip: int) -> tuple[bool, float]:
    """A write of ``owner`` (the config or the outbox) is in its fsync while the sampler looks at that file; once the sampler asked
    for its lock, a thread wants the board lock as the last-minute sender does. Returns whether it got it within
    ``LAST_MINUTE_LOCK_S`` and how long it waited."""
    writing, go = gated_write(monkeypatch, module)
    asked = threading.Event()
    writer = threading.Thread(target=write, daemon=True)

    def begin():
        writer.start()
        assert writing.wait(LIMIT), "the write never began"
    owner._lock = watched = Watched(owner._lock, asked, skip, begin)
    if skip == 0:
        begin()
    sampler = threading.Thread(target=relay._sample_once, daemon=True)
    watched.sampler = sampler
    try:
        sampler.start()
        deadline = time.monotonic() + LIMIT
        while not asked.is_set() and sampler.is_alive() and time.monotonic() < deadline:
            asked.wait(0.005)
        assert writing.is_set(), "the write never began"
        t0 = time.monotonic()
        got = board.lock.acquire(timeout=Engine.LAST_MINUTE_LOCK_S)
        waited = time.monotonic() - t0
        if got:
            board.lock.release()
    finally:
        go.set()
        if writer.is_alive():
            writer.join(LIMIT)
        sampler.join(LIMIT)
    assert not writer.is_alive() and not sampler.is_alive()
    return got, waited


@pytest.mark.parametrize("which", ["config", "outbox"])
def test_533_ac1_a_write_while_apart_never_holds_up_the_board_lock(tmp_path, monkeypatch, which):
    relay, config, board = apart_relay(tmp_path)
    if which == "config":
        got, waited = board_wait_during_a_write(relay, board, config, monkeypatch, config_mod,
                                                lambda: config.set("language", "de"), skip=1)
    else:
        got, waited = board_wait_during_a_write(relay, board, relay.outbox, monkeypatch, outbox_mod,
                                                lambda: relay.outbox.set_last_stop(1), skip=0)
    assert got, f"the board lock was held across a {which} write while the field is apart: waited {waited * 1000:.0f} ms"
    assert relay.apart() and relay._was_held, "the sample held the game apart"
    assert relay._tracker is None, "nothing of the game held apart was read"


def test_533_ac1_the_sample_after_the_apart_hold_ends_reads_the_clock(tmp_path):
    relay, config, _board = apart_relay(tmp_path)
    relay._sample_once()
    assert relay._was_held and relay._tracker is None
    config.set(SECTION, {**config.get(SECTION), "gen": "g2"})   # the link made anew while the resumed game is on the board
    relay.outbox.set_game_journal(7, 7)                          # and the host's game holds it: its sheet (#442)
    relay._sample_once()
    assert not relay.apart() and relay._apart is None
    assert relay._tracker is not None and not relay._was_held, "the clock of the game that is the sheet's is sampled again"


def test_533_ac1_another_game_on_the_board_ends_the_apart_hold_at_the_sample(tmp_path):
    relay, _config, _board = apart_relay(tmp_path)
    relay._journal.game = 8                                      # "Neues Spiel": another game took the board
    relay._sample_once()
    assert relay._apart is None and relay._tracker is not None
    assert relay.left_apart(), "the sheet's teams go on the board again (server.py, gameinfo.py reapply)"


def test_533_ac1_a_look_older_than_a_hold_set_since_holds_the_sample(tmp_path, monkeypatch):
    """The sampler's look at the files is older than the board lock it takes after it: the game was resumed (held apart anew)
    in between. That sample holds the game, though the look found the earlier hold over; the next sample looks again."""
    relay, config, board = apart_relay(tmp_path)
    config.set(SECTION, {**config.get(SECTION), "gen": "g2"})    # the link made anew: the hold of game 7 is over ...
    relay.outbox.set_game_journal(7, 7)
    real, sampler = relay.outbox.stayed, []

    def stayed(n):
        out = real(n)
        if threading.current_thread() in sampler and not sampler[1:]:
            sampler.append(True)
            relay.outbox.set_game_journal(None)                  # ... and game 7 is resumed again, apart from the sheet
            with board.lock:
                relay.resumed()
        return out
    monkeypatch.setattr(relay.outbox, "stayed", stayed)
    t = threading.Thread(target=relay._sample_once, daemon=True)
    sampler.append(t)
    t.start()
    t.join(LIMIT)
    assert sampler[1:] == [True], "the sampler looked at the files"
    assert relay._apart == 7 and relay._was_held and relay._tracker is None, "the game resumed since is held apart"
    relay._sample_once()
    assert relay.apart() and relay._tracker is None


# ---- AC2: the discard route ------------------------------------------------------------------------------------------------
def held(engine) -> bool:
    return engine.guard.on_offer.__self__.held()


def taken(fake, link, gs) -> bool:  # noqa: F811
    """The last anchor the Pi sent is the one the relay holds, at ``gs``: nothing of it is left to send again."""
    sent, room = anchors(fake, link), fake.room(link)
    return bool(sent) and room.anchor is not None and room.anchor["rev"] == sent[-1]["rev"] and room.anchor["gsMs"] == gs


def saved_id(site) -> str:  # noqa: F811
    s = site.c.get("/api/game/saved").json()
    assert s is not None
    return s["id"]


def test_533_ac2_a_sample_between_the_discards_board_change_and_its_hold_makes_no_fresh_anchor(site, fake, tmp_path):  # noqa: F811
    link = site.pair("A")
    site.online("A")
    site.ok("/api/pregame/begin")                               # game Y, stopped in the middle of period 1
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    length = site.engine.board.clock.period_length
    site.ok("/api/clock", {"seconds": length - 450.0 if site.engine.board.clock.count_down else 450.0})
    gs_y = read_clock(site.engine.board).gs_ms
    wait_for(lambda: anchors(fake, link) and anchors(fake, link)[-1]["gsMs"] == gs_y, what="Y's anchor")
    assert site.engine.autosave(force=True)
    site.restart()                                              # Y is offered, the hold is on
    site.online("A")
    synced(site, "A")
    y = saved_id(site)
    site.ok("/api/pregame/begin")                               # game X replaces it: Y becomes the replaced game
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    site.ok("/api/clock", {"seconds": length - 300.0 if site.engine.board.clock.count_down else 300.0})
    assert site.engine.autosave(force=True)
    assert (tmp_path / "data" / "game.replaced.json").exists()
    site.restart()                                              # X is offered (game.json), Y is the replaced game
    site.online("A")
    synced(site, "A")
    x = saved_id(site)
    assert x != y and held(site.engine)
    site.ok("/api/pregame/begin")                               # a fresh game G, begun and never started: the hold ends
    assert not held(site.engine)
    relay = site.fields.relay("A")
    wait_for(lambda: taken(fake, link, 0), what="G's anchor taken by the relay")
    time.sleep(QUIET_S)
    gap: dict = {}
    samples = [0]
    sample = relay._sample_once

    def counted():
        sample()
        samples[0] += 1
    relay._sample_once = counted
    real_discard = site.engine.discard_offered_locked

    def discard_offered_locked(o):
        """Between the board change (back into the pregame) and ``hold_again``: the sampler runs here."""
        gap["held"] = held(site.engine)
        gap["pregame"] = site.engine.board.pregame_active
        gap["anchor"], gap["sent"], n = relay._anchor, len(anchors(fake, link)), samples[0]
        wait_for(lambda: samples[0] >= n + 3, what="samples between the board change and the hold")
        time.sleep(QUIET_S)
        gap["anchor_after"], gap["sent_after"] = relay._anchor, len(anchors(fake, link))
        return real_discard(o)
    site.engine.discard_offered_locked = discard_offered_locked
    r = site.c.request("DELETE", "/api/game/saved", json={"id": x, "live": False})
    assert r.status_code == 200 and r.json() == {"discarded": True, "cleared": False}, r.text
    assert gap["pregame"] and not gap["held"], "the samples between read the board back in the pregame, with no hold"
    assert gap["anchor_after"] is gap["anchor"], "a sample between the board change and the hold made a fresh anchor"
    between = anchors(fake, link)[gap["sent"]:gap["sent_after"]]
    assert all((a["gsMs"], a["running"]) == (0, False) for a in between), f"an anchor of another board went out: {between}"
    assert held(site.engine) and saved_id(site) == y, "the replaced game Y is offered: the hold is on again"
    # the resume, and a sender kick before the sampler has looked at the board again (#525 H2)
    before = len(anchors(fake, link))
    skip = threading.Event()
    relay._sample_once = lambda: None if skip.is_set() else counted()
    skip.set()
    site.ok("/api/game/restore", {"id": y})
    relay._poke()
    time.sleep(QUIET_S)
    early = anchors(fake, link)[before:]
    skip.clear()
    relay.resample()
    wait_for(lambda: fake.room(link).anchor["gsMs"] == gs_y, what="Y's real time on the sheet after the resume")
    assert [a["gsMs"] for a in early] in ([], [gs_y]), f"an anchor of another board went out at the resume: {early}"
