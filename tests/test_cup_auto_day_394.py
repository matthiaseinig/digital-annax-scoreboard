"""Probe of a whole Celtics Cup day (#394 AC15 to AC18) against the fake of tk-relay-protocol 9.12 (tests/ho_cup_offer_fakes.py):
the U13 day with the rehearsal before it, a power cut in the middle of an offer, the spare clock, a lost collect answer, a 429, an
older hockey-online (production 1a446256) for two games, and the U11 day after it. Time is the test's; the oracle is the server's
own record: which link each scoresheet got, every request with its time, and what went out on which link."""
import json

from ho_cup_offer_fakes import FakeClockRelay, FakeCupServer
from test_cup_auto_link_394 import IDS, Clock, Rig, fx

from stadionuhr import cup
from stadionuhr.horelay.cup_offer import POLL_S

U13 = [g["id"] for g in cup.bundled()["schedule"] if g["division"] == "u13"]
U11 = [g["id"] for g in cup.bundled()["schedule"] if g["division"] == "u11"]


def play(rig, fid, *, entries=3, settle=True):
    """A game on a linked clock: entries go out, the scoresheet is signed, its host ends the link 2 s after."""
    for k in range(entries):
        rig.relay.entry("queued", type="goal", n=k)
    rig.run(20 * 60, step=5)
    if settle:
        rig.relay.settle()
    rig.server.final(fid)
    rig.run(2)
    rig.server.end_link(rig.server.link_of(fid), "host")
    rig.run(5 * 60, step=5)


def sheet_links(rig, fid, wait_s=120):
    """The scoresheet asks every 10 s (9.12.4) until it has its link, for at most ``wait_s``; the clock steps meanwhile."""
    for _ in range(int(wait_s / 10)):
        if rig.server.ask(fid)["state"] == "linked" and rig.relay.link() and \
                rig.relay.link()["link_id"] == rig.server.link_of(fid):
            return rig.server.link_of(fid)
        rig.run(10)
    return None


def test_a_whole_cup_day(tmp_path, caplog):
    caplog.set_level("INFO")
    clock = Clock()
    server = FakeCupServer(clock, fixtures=IDS)
    main = Rig(tmp_path, server, clock, name="main")
    links: dict[str, str] = {}

    # the rehearsal the evening before: a real fixture, thrown away, then "Spiel abbrechen"
    main.offers.load(fx(U13[0]), explicit=True)
    test_link = sheet_links(main, U13[0])
    assert test_link
    main.relay.entry("queued", type="goal")
    server.discard(U13[0])
    main.run(15)
    main.offers.load(None)
    main.run(60)
    assert server.counting(U13[0]) == [] and main.phase() == "none"

    for i, fid in enumerate(U13):
        main.offers.load(fx(fid), explicit=True)
        if i == 2:                                            # a power cut while the offer waits
            main.run(1)
            clock.t += 90
            main.boot()
            main.offers.load(fx(fid))                         # the game stands on the board again
            main.offers.start(thread=False)
        if i == 4:                                            # the main clock dies with its offer open: the spare takes over
            main.run(1)
            spare = Rig(tmp_path, server, clock, name="spare")
            spare.offers.load(fx(fid), explicit=True)
            spare.run(1)
            assert server.ask(fid) == {"state": "waiting", "reason": "several-offers"}
            spare.run(61)                                     # the dead clock's offer no longer counts
            links[fid] = sheet_links(spare, fid)
            assert links[fid] and spare.phase() == "connected"
            play(spare, fid)
            main.boot()                                       # the main clock back, its game not on the board any more
            main.offers.start(thread=False)
            main.run(5)
            assert main.reqs()[-1]["method"] == "DELETE"
            continue
        if i == 6:                                            # the answer of the collect is lost
            main.run(1)
            server.ask(fid)
            server.lose_next = True
            main.run(POLL_S + 1)
        if i == 7:                                            # a 429 on a poll
            main.run(1)
            server.fail_next = (429, {"error": "rate-limited"}, {"Retry-After": "60"})
        if i == 8:                                            # an older hockey-online for two games: the code
            server.old = True
        if i == 10:
            server.old = False
        if server.old:
            main.run(60)
            assert main.offers.status()["note"] == "old_server" and main.phase() == "off"
            main.relay.pair_code()                            # the operator types the code
            main.run(5)
            assert main.phase() == "code"
            main.relay.rec = None                             # its scoresheet ends that link after the game
            main.run(5 * 60, step=5)
            continue
        if i == 10:
            main.run(11 * 60, step=5)                         # the new release: asked again after 10 minutes
        links[fid] = sheet_links(main, fid, wait_s=180)
        assert links[fid], fid
        play(main, fid, settle=i != 3)                        # game 4: its entries never settle, the end waits 8 s at most

    # every game that connected got its own link, and the clock never ended the link of the game it had loaded
    assert len(set(links.values())) == len(links) == len(U13) - 2
    assert test_link not in links.values()
    for fid, lid in links.items():
        assert not server.links[lid]["open"]
    sent = {lid for lid, _ in main.relay.sent}
    assert test_link not in sent                               # nothing of the rehearsal went on a real game's link
    assert sum("older" in m for m in caplog.messages) == 1    # said once
    assert server.window_max() <= 20                          # both clocks behind one address
    assert server.window_max(main.device_id) <= 14

    # the U11 day: time only, nothing is offered or sent
    before = len(server.requests)
    for fid in U11[:6]:
        main.offers.load(fx(fid), explicit=True)
        main.run(16 * 60, step=10)
    assert len(server.requests) == before
    posts = [json.loads(r["body"])["cup"]["fixtureId"] for r in server.requests if r["method"] == "POST"]
    assert not any(p.startswith("u11") for p in posts)
    # a game is posted once; again only where 9.12.3 says so: the rehearsal's end by its host, the spare clock, the lost collect
    per = {f: posts.count(f) for f in U13}
    assert per == {f: 1 for f in U13} | {U13[0]: 3, U13[4]: 2, U13[6]: 2}, per
