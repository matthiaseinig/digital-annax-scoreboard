"""#525: the anchor hold around a mode and the resume ("Spiel fortsetzen"), end to end against the strict local fake relay.

H2: the sampler looks at the hold and reads the board in one hold of the board lock. A mode sets the hold in ``GameGuard._leaves``
under that lock, before the board is reset: a sample that saw no hold never reads the fresh board, so no anchor of it (gs 0)
waits in the relay to go out at the first sender kick after the resume, before the resample.

H1 (the part after the resume): an anchor of the real time the relay refused (anchor-time, after a stall) or dropped (rate) right
before a mode goes to its sheet while the hold is on (#526, D20: tests/test_anchor_hold_526.py). One that could not go then (the link
dropped, the host moved on) goes at the resume: the resample after the resume finds the clock where it was (no change, no kick), so
the first sample after the hold kicks the sender, and it goes at the resume and not with the next ping, up to 30 s later."""
import asyncio
import json
import sys
import threading
import time

import pytest
from ho_relay_fakes import wait_for
from test_horelay_restart_anchor import QUIET_S, anchors, fake, mid_period, site, synced  # noqa: F401

from stadionuhr.horelay.clockfeed import read_clock

GATE_S = 1.0        # how long the sampler waits, between the look at the hold and its read, for the mode to be applied


def taken(fake, link, gs) -> bool:  # noqa: F811
    sent, room = anchors(fake, link), fake.room(link)
    return bool(sent) and room.anchor is not None and room.anchor["rev"] == sent[-1]["rev"] and room.anchor["gsMs"] == gs


def stall_after_the_look(relay):
    """The next sample of ``relay`` that finds no hold waits there (up to GATE_S) until ``applied`` is set: a mode that comes now
    lands between the sampler's look at the hold and its read of the board. Returns (reached, applied)."""
    reached, applied, armed, real = threading.Event(), threading.Event(), [True], relay._held

    def held(session):
        out = real(session)
        if not out and armed[0] and sys._getframe(1).f_code.co_name == "_sample_once":
            armed[0] = False
            reached.set()
            applied.wait(GATE_S)
        return out
    relay._held = held
    return reached, applied


@pytest.mark.parametrize("takes_game", [False, True])
def test_525_h2_a_mode_between_the_samplers_look_and_read_leaves_no_fresh_anchor(site, fake, takes_game):  # noqa: F811
    fake.takes_game = takes_game
    link = site.pair("A")
    site.online("A")
    gs = mid_period(site)
    wait_for(lambda: taken(fake, link, gs), what="mid-period anchor taken by the relay")
    synced(site, "A")
    time.sleep(QUIET_S)
    relay = site.fields.relay("A")
    reached, applied = stall_after_the_look(relay)
    assert reached.wait(5), "the sampler never looked at the hold"
    r = site.c.post("/api/preset", json={"key": "FRIENDLY"})
    applied.set()
    assert r.status_code == 200, r.text
    time.sleep(QUIET_S * 2)
    before = len(anchors(fake, link))
    assert site.c.get("/api/game/saved").json()["clock"] == "07:30"
    assert fake.room(link).anchor["gsMs"] == gs
    # the resume, and a sender kick (a pong, an entry) before the sampler has looked at the board again
    skip = threading.Event()
    sample = relay._sample_once
    relay._sample_once = lambda: None if skip.is_set() else sample()
    skip.set()
    site.ok("/api/game/restore")                            # "Spiel fortsetzen": the hold ends, the sampler is woken
    relay._poke()
    time.sleep(QUIET_S)
    early = anchors(fake, link)[before:]
    skip.clear()
    relay.resample()
    wait_for(lambda: taken(fake, link, gs), what="the real time taken by the relay after the resume")
    assert [a["gsMs"] for a in early] in ([], [gs]), f"an anchor of the fresh board went out at the resume: {early}"
    assert all(a["gsMs"] == gs for a in anchors(fake, link)[before:]), anchors(fake, link)[before:]


def late_pong(fake):
    """The pong of the next ping waits until the returned event is set (a stalled network): the estimate stays unknown."""
    gate, armed, real = threading.Event(), [True], fake._message

    async def slow(room, conn, frame):
        if armed[0] and json.loads(frame).get("t") == "ping":
            armed[0] = False
            while not gate.is_set():
                await asyncio.sleep(0.01)
        return await real(room, conn, frame)
    fake._message = slow
    return gate


def test_525_h1_a_refused_anchor_of_the_real_time_goes_at_the_resume(site, fake):  # noqa: F811
    link = site.pair("A")
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    # stop only once the sampler saw it run (#570): a start and a stop between two samples are no change to it, the relay then
    # keeps the anchor from before them, a few ms off the board, or takes the stop's only after the next refusal was set
    wait_for(lambda: (fake.room(link).anchor or {}).get("running"), what="the start taken by the relay")
    site.ok("/api/clock/stop")
    stopped = read_clock(site.engine.board).gs_ms
    wait_for(lambda: taken(fake, link, stopped) and not fake.room(link).anchor["running"], what="the stop taken by the relay")
    gate = late_pong(fake)
    fake.room(link).refuse_anchors = 1                      # the next anchor, the real time, is refused once
    length = site.engine.board.clock.period_length
    site.ok("/api/clock", {"seconds": length - 450.0 if site.engine.board.clock.count_down else 450.0})
    gs = read_clock(site.engine.board).gs_ms
    nacked = lambda: [o for o in fake.room(link).pi_sent if o.get("t") == "nack" and o.get("code") == "anchor-time"]  # noqa: E731
    wait_for(nacked, what="the real time refused")
    refused = nacked()[0]["rev"]
    assert [a["gsMs"] for a in anchors(fake, link) if a["rev"] == refused] == [gs]
    r = site.c.post("/api/preset", json={"key": "FRIENDLY"})
    assert r.status_code == 200, r.text
    gate.set()                                              # the estimate comes back while the hold is on
    synced(site, "A")
    # #526 (D20): the real time goes while the hold is on, the sheet does not run from 0:00 during the mode
    wait_for(lambda: fake.room(link).anchor["gsMs"] == gs, timeout=3.0, what="the real time on the sheet during the hold")
    assert site.engine.guard.on_offer.__self__.held()
    assert site.c.get("/api/game/saved").json()["clock"] == "07:30"
    site.ok("/api/game/restore")                            # "Spiel fortsetzen"
    wait_for(lambda: fake.room(link).anchor["gsMs"] == gs, timeout=3.0, what="the real time on the sheet at the resume")
    assert all(a["gsMs"] == gs for a in anchors(fake, link) if a["rev"] >= refused), anchors(fake, link)
