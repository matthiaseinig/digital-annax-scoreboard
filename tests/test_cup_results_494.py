"""#494 items 1 and 2, leftovers of the U11 results (#476).

1. A U11 slot counts as played on this clock only once a run of it ended (final). A run ended with "Spiel abbrechen" (as #394 AC18: a
   test run, or a game to be played again), replaced by another load or cut off by a restart is none: before its planned end its
   scores are refused (``not_played``) and it is not counted as a result to send. A slot whose run ended before keeps counting.
2. A result on its way that a build before the ``ran`` flag stored waits on a ``too-early`` as that build did, instead of being refused.
"""
import json
import time

from test_cup_auto_link_394 import wait
from test_cup_results_476 import G1, Rig, ms  # noqa: F401
from test_cup_results_app_476 import S1, S2, U11Site, site  # noqa: F401 - the fixture


def aborted_run(site):      # noqa: F811
    site.load(S1[0])
    site.play()
    site.goals(S1[0], 2, 1)
    settles(site)
    assert site.game(S1[0])["played"] is False                        # a run that goes on is no end
    r = site.c.post("/api/game/abort")
    assert r.status_code == 200, r.text


def test_494_ac1_a_slot_ended_with_spiel_abbrechen_does_not_count_as_played(site):      # noqa: F811
    aborted_run(site)
    wait(lambda: not site.game(S1[0])["played"])
    g = site.game(S1[0])
    assert g["over"] is False and g["score"] == {"home": 2, "away": 1}            # the operator's notes stay
    assert site.send(S1[0], 409) == "not_played"
    assert site.state().get("cup_results", {}).get("open", 0) == 0
    assert site.result_posts() == []
    site.restart()                                                                # also after a restart
    assert site.game(S1[0])["played"] is False and site.send(S1[0], 409) == "not_played"


def test_494_ac1_the_aborted_slot_played_again_to_its_end_counts(site):      # noqa: F811
    aborted_run(site)
    wait(lambda: not site.game(S1[0])["played"])
    site.load(S1[0])
    site.play()
    site.over()
    wait(lambda: site.game(S1[0])["played"])
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")


def test_494_ac1_a_run_that_ended_keeps_counting_when_a_later_run_is_aborted(site):      # noqa: F811
    site.load(S1[0])
    site.play()
    site.over()
    wait(lambda: site.game(S1[0])["played"])
    site.load(S1[0])                                                              # the same slot once more, a run thrown away
    site.play()
    assert site.c.post("/api/game/abort").status_code == 200
    site.c.get("/api/state")
    assert site.game(S1[0])["played"] is True and site.game(S1[0])["over"] is True


def test_494_ac2_a_result_stored_without_the_ran_flag_waits_for_the_window(tmp_path):
    rig = Rig(tmp_path)
    rig.set("07:58")                                                              # HockeyOnline takes results from 08:01
    rig.score(G1, 3, 2)
    rig.send(ran=True)                                                            # confirmed, not tried yet
    card = json.loads(rig.path.read_text(encoding="utf-8"))
    del card["games"][G1]["pending"]["ran"]                                       # as a build before the flag wrote it
    rig.path.write_text(json.dumps(card), encoding="utf-8")
    rig.boot()                                                                    # the update's start
    rig.run()
    w = rig.r.wait(G1)
    assert w is not None and w["code"] == "too_early" and rig.r.get(G1)["pending"] is not None and rig.problem() is None
    rig.run(185, step=1)
    assert rig.r.phase(G1) == "sent"


def confirmed(site, path, body=None):      # noqa: F811
    """The route with the panel's question answered."""
    r = site.c.post(path, json=body or {})
    if r.status_code == 409 and isinstance(r.json().get("detail"), dict) and r.json()["detail"].get("confirm"):
        r = site.c.post(path, json={**(body or {}), "confirm": r.json()["detail"]["confirm"]})
    assert r.status_code == 200, (path, r.text)


def settles(site):      # noqa: F811
    """A few passes of the worker (it ticks every 0.02 s here)."""
    time.sleep(0.3)


def test_494_ac1_a_run_cut_off_by_a_restart_then_a_new_run_aborted_is_not_played(site):      # noqa: F811
    """Repro A of the verifier: run 2 is cut off by a restart, "Spiel beginnen" over the stored game is run 3, which is aborted."""
    site.load(S1[0])
    site.play()
    site.goals(S1[0], 1, 0)
    settles(site)
    site.engine.autosave(force=True)
    site.restart()
    confirmed(site, "/api/pregame/begin")                                         # over the stored game: a new run
    assert site.c.post("/api/clock/start").status_code == 200
    settles(site)
    assert site.c.post("/api/game/abort").status_code == 200
    settles(site)
    assert site.game(S1[0])["played"] is False and site.send(S1[0], 409) == "not_played"


def test_494_ac1_a_run_replaced_by_loading_the_slot_again_then_aborted_is_not_played(site):      # noqa: F811
    """Repro B: run N is replaced by a load of the same slot in the middle of it; the new run is aborted."""
    site.load(S1[0])
    site.play()
    settles(site)
    site.load(S1[0], confirm=site.load(S1[0], status=409)["confirm"])
    site.play()
    settles(site)
    assert site.c.post("/api/game/abort").status_code == 200
    settles(site)
    assert site.game(S1[0])["played"] is False and site.send(S1[0], 409) == "not_played"


def test_494_ac1_a_run_that_ended_counts_also_when_the_next_slot_comes_at_once(site):      # noqa: F811
    """The end is known when the board leaves it, not only at the worker's next pass."""
    site.load(S1[0])
    site.play()
    site.results.close()                                                          # no pass of the worker from here on
    site.over()
    site.load(S2[0])
    assert all(site.results.get(g)["played"] for g in S1)
