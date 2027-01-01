"""#578: right after the anchor hold ends, the anchor sampled before it does not go out: not at a sender kick and not on a new session
before the first sample after the release. End to end against the strict local fake relay (tests/ho_relay_fakes.py)."""
import threading
import time

import pytest
from ho_relay_fakes import wait_for
from test_anchor_hold_525 import taken
from test_horelay_restart_anchor import QUIET_S, anchors, fake, mid_period, site, synced  # noqa: F401  (fixtures)

from stadionuhr.horelay.clockfeed import read_clock


@pytest.mark.parametrize("kick", ["kick", "reconnect"])
@pytest.mark.parametrize("takes_game", [False, True])
def test_578_ac1_no_anchor_from_before_the_hold_goes_to_the_next_host_game(site, fake, takes_game, kick):  # noqa: F811
    fake.takes_game = takes_game
    link = site.pair("A")
    site.online("A")
    gs = mid_period(site)
    wait_for(lambda: taken(fake, link, gs), what="game G's anchor taken by the relay")
    synced(site, "A")
    r = site.c.post("/api/preset", json={"key": "FRIENDLY"})       # G stays offered: the hold is on
    assert r.status_code == 200, r.text
    time.sleep(QUIET_S)
    fake.host_mode("final", link)
    fake.host_mode("preparation", link)                             # the host opens H meanwhile
    time.sleep(QUIET_S)
    relay = site.fields.relay("A")
    skip = threading.Event()
    sample = relay._sample_once
    relay._sample_once = lambda: None if skip.is_set() else sample()
    skip.set()
    time.sleep(0.1)
    before = len(anchors(fake, link))
    site.ok("/api/pregame/begin")                                   # "Spiel beginnen": the hold ends
    if kick == "kick":
        relay._poke(anchor_changed=True)                            # what a refused or dropped anchor does
    else:
        connects = fake.room(link).connects
        fake.drop_pi(link)
        wait_for(lambda: fake.room(link).connects > connects, what="reconnect")
        synced(site, "A")
    time.sleep(QUIET_S * 2)
    early = anchors(fake, link)[before:]
    skip.clear()
    relay.resample()
    now = read_clock(site.engine.board).gs_ms
    wait_for(lambda: taken(fake, link, now), what="the board's own anchor after the release")
    assert not early, f"an anchor from before the hold went to the next host game: {early}"
    assert all(a["gsMs"] == now for a in anchors(fake, link)[before:]), anchors(fake, link)[before:]
