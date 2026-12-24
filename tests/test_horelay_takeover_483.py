"""#483: the two seeds of the signed-sheets walk (tests/test_horelay_walk_433.py) that failed its takeover check.

Seed 57 (a product fix): game 2 begins while the scoresheet of game 1 is still open, the scoresheet is signed and the host rejects what
it got of game 2 as Final (a result, not the relay's nack). Resumed while the scoresheet is still signed, game 2 was held apart from it
(``holds_game`` counted only the nack ``refused``/``final``), so what it wrote then was refused as ``apart`` and never reached the next
scoresheet, though that takeover gave it game 2. A rejection as Final in the host's current game is the same refusal: the next takeover
decides the game (#442 x #451 i1), it is not held apart.

Seed 73 (the walk's check corrected): game 2 begins while the scoresheet of game 1 is still open and that scoresheet keeps one goal of
game 2 (stored, not refused). Nothing then proves that game 2 is not the signed scoresheet's (Outbox._provably_not: it holds a goal of
it, and the fake host applies nothing that would say more): what the signed one refused of game 2 stays and is counted, it does not go
to the next scoresheet. With every entry of game 2 refused, game 2 is proven and they go."""
import time

import pytest
from ho_relay_fakes import wait_for
from test_horelay_next_sheet_proof_451 import Clock, board, goal
from test_horelay_restart_anchor import QUIET_S, clock_site, fake, synced  # noqa: F401  (fixtures)
from test_stored_game_recheck_442 import host_next_game

from stadionuhr.horelay.outbox import copy_id, number_of


def game_2_rejected_and_resumed(site, fake, code, signed):  # noqa: F811
    """Game 1 on the clock and on scoresheet 1, applied; "Neues Spiel" while that scoresheet is open: game 2, a goal. Scoresheet 1 is
    signed or not (``signed``), the host rejects what it got of game 2 with ``code``; the clock restarts and resumes game 2."""
    fake.v2 = fake.takes_game = True
    link = site.pair("A")
    site.online("A")
    host_next_game(site, fake, "live", link)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    time.sleep(0.05)
    site.ok("/api/clock/stop")
    relay = site.fields.relay("A")
    wait_for(lambda: relay.status()["pending"] == 0 and fake.stored(link), what="game 1 on the scoresheet")
    for r in fake.stored(link):
        fake.host_result(r["id"], "applied", link_id=link)
    taken = len(fake.stored(link))
    site.ok("/api/reset")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/score", {"team": "home", "delta": 1})
    site.ok("/api/clock/stop")
    site.engine.autosave(force=True)
    wait_for(lambda: relay.status()["pending"] == 0 and len(fake.stored(link)) > taken + 1, what="game 2 on the open scoresheet")
    two = fake.stored(link)[taken:]
    if signed:
        host_next_game(site, fake, "final", link)
    for r in two:
        fake.host_result(r["id"], "rejected", code, link_id=link)
    wait_for(lambda: all(relay.outbox.entry(r["id"])["state"] == "rejected" for r in two), what=f"game 2 rejected as {code}")
    site.restart()
    site.online("A")
    synced(site, "A")
    site.ok("/api/game/restore", {"id": site.c.get("/api/game/saved").json()["id"]})
    return link, site.fields.relay("A")


def test_483_ac1_seed_57_a_game_the_signed_scoresheet_rejected_as_final_is_not_held_apart_when_resumed(clock_site, fake):  # noqa: F811
    site = clock_site
    link, relay = game_2_rejected_and_resumed(site, fake, "final", signed=True)
    assert relay.status()["apart"] is False, "the next takeover decides game 2: it is not held apart from that decision"
    site.ok("/api/penalty/add", {"team": "home", "minutes": 2, "number": 17})
    pen = [e for e in relay.outbox.entries() if e["type"] == "penalty.start"]
    assert [e["code"] for e in pen] != ["apart"], "what game 2 writes after the resume is decided at the takeover"
    host_next_game(site, fake, "pregame", link)                  # the next scoresheet takes the link over
    site.ok("/api/clock/start")                                  # game 2 plays on: what it entered before goes there
    wait_for(lambda: any(r["type"] == "penalty.start" for r in fake.stored(link)), what="game 2's penalty on the next scoresheet")
    wait_for(lambda: relay.status()["pending"] == 0, what="all of game 2 sent")
    goals = [r for r in fake.stored(link) if r["type"] == "goal.mark"]
    assert len(goals) == 2, "game 2's goal again, under a new id, on the next scoresheet"
    assert relay.status()["lost"] == 0


@pytest.mark.parametrize("keeps_a_goal", [True, False], ids=["one-goal-kept", "all-refused"])
def test_483_ac1_seed_73_a_goal_the_signed_scoresheet_keeps_holds_back_what_it_refused_of_that_game(keeps_a_goal):
    k = Clock(True, acked_game_1=False)
    for e in (k.put("period.start", {"period": 1, "gs": 0}), k.put("goal.mark", goal())):
        k.store(e)                                               # game 1 on scoresheet 1, no result from the host yet
    two = [k.put("period.start", {"period": 1, "gs": 0}, epoch=2), k.put("goal.mark", goal(8), epoch=2),
           k.put("goal.mark", goal(9), epoch=2)]
    for e in two:
        k.store(e)                                               # game 2 begun before the signature
    frames = [{**two[0], "number": 2}]
    k.final(board(2, frames=frames))
    refused = two if not keeps_a_goal else [two[0], two[2]]
    for e in refused:
        k.ob.on_result(e["id"], "rejected", "final")
    k.ob.on_host_mode("pregame", pi_game=board(2, frames=frames))   # the next scoresheet, game 2 on the board and in play
    queued = {e["id"] for e in k.ob.queued()}
    assert copy_id(two[0]["id"], 1) in queued, "game 2's period start goes as before #451"
    if keeps_a_goal:
        assert copy_id(two[2]["id"], 1) not in queued and k.ob.lost(2) == 1, "not proven another game's: stays and is counted"
    else:
        assert {copy_id(e["id"], 1) for e in two[1:]} <= queued and k.ob.lost(2) == 0, "proven another game's: it goes"
    assert all(number_of(e) == 2 for e in k.ob.queued())


@pytest.mark.parametrize("code", ["locked", "no-game", "final"], ids=["locked", "no-game", "final-not-seen"])
def test_483_ac1_seed_57_a_game_rejected_by_a_live_scoresheet_stays_apart_when_resumed(clock_site, fake, code):  # noqa: F811
    """Only a rejection as Final while this clock sees the scoresheet Final is the signed scoresheet's refusal that the next takeover
    decides. ``locked`` (the entry locked, the sheet taken over or reloaded elsewhere, a booth view) and ``no-game`` (no report loaded)
    come from a scoresheet that is still live, and so does ``final`` that this clock never saw the mode of (signed and withdrawn while it
    was away), here game 1's: game 2 resumed is not its game and stays apart, nothing it writes goes there."""
    site = clock_site
    link, relay = game_2_rejected_and_resumed(site, fake, code, signed=False)
    assert relay.status()["apart"] is True
    before = len(fake.stored(link))
    site.ok("/api/score", {"team": "guest", "delta": 1})
    site.engine.autosave(force=True)
    time.sleep(QUIET_S)
    assert fake.stored(link)[before:] == [], "game 2's goal went to game 1's live scoresheet"
