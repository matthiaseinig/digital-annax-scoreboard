"""The journal is the one source of period events (relay protocol: the last period.end stamps the game end): a
period.end for every way a live period ends (clock, "Drittel beenden", a sudden-death goal, "Spiel beenden" in the
middle of a period, "Naechstes Drittel" from a running period, an intermission at an expired clock; an early end by
"Drittel beenden" or "Naechstes Drittel" is stamped at the period's nominal end, #206) and a period.start
for the first clock start of every period, also when the clock was set before the faceoff. Exactly once per period end;
a reopened period ("Drittelende rueckgaengig", a sudden-death goal taken back) that ends again ends again."""
from collections import Counter

from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.journal import Journal, attach
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def rig(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    return b, j


def marks(j):
    """(type, period, gs) of the period entries and the game end, in journal order."""
    return [(e["type"], e["body"].get("period", e["period"]), e["gs"]) for e in j.since()
            if e["type"] in ("period.start", "period.end", "game.end")]


def play(b, seconds):
    b.start_clock()
    b.clock.set_elapsed(seconds)
    b.stop_clock()


def test_manual_end_writes_one_period_end_and_a_repeat_in_the_break_none(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    play(b, 600)
    b.end_period()
    b.end_period()                                  # a second tap in the break changes the board: no second end
    assert marks(j) == [("period.start", 1, 0), ("period.end", 1, 1200)]


def test_clock_expiry_ends_the_period_once(tmp_path):
    b, j = rig(tmp_path)
    b.start_clock()
    b.clock.set_elapsed(1200)
    b.tick()
    b.tick()
    b.end_period()
    assert [m[0] for m in marks(j)] == ["period.start", "period.end"]


def test_end_game_in_the_middle_of_a_period_ends_it_at_its_time_before_the_game_end(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    play(b, 300)
    b.end_period()
    play(b, 754.6)                                  # period 2, 12:34 played
    b.end_game()
    assert marks(j)[-2:] == [("period.end", 2, 1954), ("game.end", 2, 1954)]
    assert [e["type"] for e in j.since()][-2:] == ["period.end", "game.end"]


def test_end_game_in_a_break_or_before_the_faceoff_adds_no_period_end(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    play(b, 300)
    b.end_period()
    b.end_game()
    assert [m[0] for m in marks(j)] == ["period.start", "period.end", "game.end"]
    b2, j2 = rig(tmp_path / "pre")
    b2.end_game()                                   # "Spiel beenden" before the first faceoff: no period ran
    assert [m[0] for m in marks(j2)] == ["game.end"]


def test_sudden_death_goal_ends_the_overtime_period(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    for _ in range(3):
        play(b, 10)
        b.end_period()
        if b.phase == "intermission":
            b.next_period()
    b.start_overtime(5)
    b.start_clock()
    b.clock.set_elapsed(42)
    b.goal("guest")                                 # sudden death: the game is over
    types = [e["type"] for e in j.since()]
    assert types[-3:] == ["goal.mark", "period.end", "game.end"]
    assert marks(j)[-3:] == [("period.start", 4, 3600), ("period.end", 4, 3642), ("game.end", 4, 3642)]


def test_next_period_from_a_running_period_ends_it_at_the_nominal_period_end(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    b.start_clock()
    b.clock.set_elapsed(500)
    b.next_period()                                 # POST /api/period/next while period 1 is on
    es = j.since()
    end = next(e for e in es if e["type"] == "period.end")
    assert (end["period"], end["gs"], end["elapsed"], end["body"]) == (1, 1200, 1200.0, {"period": 1})   # (#206)
    assert [e["type"] for e in es][-2:] == ["period.end", "period.next"]
    b.start_clock()
    assert marks(j)[-1] == ("period.start", 2, 1200)


def test_next_period_from_the_break_ends_nothing_twice(tmp_path):
    b, j = rig(tmp_path)
    b.start_clock()
    b.end_period()
    b.next_period()
    b.start_clock()
    assert [m[:2] for m in marks(j)] == [("period.start", 1), ("period.end", 1), ("period.start", 2)]


def test_period_start_also_when_the_clock_was_set_before_the_faceoff(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    b.set_clock_display(b.clock.period_length - 5 if b.clock.count_down else 5)   # 5 s played before the faceoff
    b.start_clock()
    assert marks(j) == [("period.start", 1, 5)]
    b.stop_clock()
    b.start_clock()                                 # a restart in the same period is no new start
    assert len(marks(j)) == 1


def test_intermission_at_an_expired_clock_ends_the_period_and_a_manual_break_does_not(tmp_path):
    b, j = rig(tmp_path)
    b.start_clock()
    b.clock.set_elapsed(300)
    b.start_intermission()                          # a break in the middle of the period: Start resumes it
    b.start_clock()
    assert [m[0] for m in marks(j)] == ["period.start"]
    b.stop_clock()
    b.clock.set_elapsed(1200)
    b.start_intermission()                          # the time is played: that break is the period end
    assert marks(j)[-1] == ("period.end", 1, 1200)


def test_every_period_and_overtime_starts_and_ends_exactly_once_numbered_n_plus_k(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    for _ in range(3):
        b.start_clock()
        b.clock.set_elapsed(1200)
        b.tick()                                    # the clock runs out
        b.end_period()                              # and the operator taps "Drittel beenden" too
        if b.phase == "intermission":
            b.start_clock()                         # START in the break goes to the next period
            b.stop_clock()
    for ot in (4, 5):
        b.start_overtime(5, sudden_death=False)
        b.start_clock()
        b.clock.set_elapsed(300)
        b.tick()
        assert b.period == ot
    m = marks(j)
    starts = Counter(p for t, p, _ in m if t == "period.start")
    ends = Counter(p for t, p, _ in m if t == "period.end")
    assert starts == ends == Counter({1: 1, 2: 1, 3: 1, 4: 1, 5: 1})
    assert [gs for t, p, gs in m if t == "period.start"] == [0, 1200, 2400, 3600, 3900]
    assert [gs for t, p, gs in m if t == "period.end"] == [1200, 2400, 3600, 3900, 4200]


def test_a_reopened_period_that_ends_again_ends_again(tmp_path):
    b, j = rig(tmp_path)
    b.period = 3
    b.start_clock()
    b.end_period()                                  # the last period ended too early (tied 0:0)
    b.undo_period_end()
    b.start_clock()
    b.clock.set_elapsed(1195)
    b.end_period()
    types = [e["type"] for e in j.since()]
    assert types.count("period.end") == 2 and types.count("period.start") == 1
    assert types.index("period.reopen") < len(types) - 1 - types[::-1].index("period.end")


def test_a_sudden_death_goal_taken_back_resumes_and_a_later_goal_ends_again(tmp_path):
    b, j = rig(tmp_path)
    b.period = 3
    b.end_period()
    b.start_overtime(5)
    b.start_clock()
    b.goal("home")
    b.goal("home", -1)                              # the goal is taken back: the overtime goes on
    b.start_clock()
    b.goal("guest")
    ends = [e for e in j.since() if e["type"] == "period.end"]
    assert [e["period"] for e in ends] == [3, 4, 4]
    assert [e["type"] for e in j.since()].count("period.start") == 1     # only the overtime's clock ran


def test_restart_in_the_middle_of_a_period_writes_no_second_start(tmp_path):
    b, j = rig(tmp_path)
    b.start_clock()
    b.clock.set_elapsed(300)
    b.stop_clock()
    j2 = Journal(tmp_path)
    b2 = Scoreboard()
    b2.import_state(b.export_state())
    attach(b2, j2)
    b2.start_clock()
    assert [e["type"] for e in j2.since()].count("period.start") == 1


def test_api_period_next_and_game_end_write_the_period_end(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        c.post("/api/clock/stop").raise_for_status()
        c.post("/api/period/next").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        c.post("/api/clock/stop").raise_for_status()
        c.post("/api/game/end").raise_for_status()
        es = c.get("/api/journal").json()["entries"]
        got = [(e["type"], e["period"]) for e in es if e["type"] in ("period.start", "period.end", "game.end")]
        assert got == [("period.start", 1), ("period.end", 1), ("period.start", 2), ("period.end", 2), ("game.end", 2)]


# ---- a break in the middle of a period (Start resumes it) keeps the period live --------------------------------------
def mid_break(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    b.start_clock()
    b.clock.set_elapsed(754.6)
    b.start_intermission()                          # 12:34 played, a break: Start would resume period 1
    assert b.phase == "intermission" and b.intermission_resumes
    return b, j


def test_period_end_from_a_mid_period_break_ends_the_period(tmp_path):
    b, j = mid_break(tmp_path)
    b.end_period()                                  # "Drittel beenden" in the break
    assert marks(j) == [("period.start", 1, 0), ("period.end", 1, 1200)]
    b.end_period()
    assert len(marks(j)) == 2


def test_game_end_from_a_mid_period_break_ends_the_period_at_its_time_first(tmp_path):
    b, j = mid_break(tmp_path)
    b.end_game()
    assert marks(j)[-2:] == [("period.end", 1, 754), ("game.end", 1, 754)]


def test_next_period_from_a_mid_period_break_ends_it_and_the_start_starts_the_next(tmp_path):
    b, j = mid_break(tmp_path)
    b.next_period()                                 # "Naechstes Drittel" (verlauf.js) during the break
    b.start_clock()
    assert marks(j) == [("period.start", 1, 0), ("period.end", 1, 1200), ("period.start", 2, 1200)]   # (#206)
    end = next(e for e in j.since() if e["type"] == "period.end")
    assert (end["period"], end["elapsed"]) == (1, 1200.0)


def test_resuming_a_mid_period_break_ends_nothing(tmp_path):
    b, j = mid_break(tmp_path)
    b.start_intermission()                          # a repeat in the break
    b.start_clock()
    assert [m[0] for m in marks(j)] == ["period.start"]


def test_an_intermission_request_that_ends_the_game_writes_no_intermission(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    b.period = 3
    b.goal("home")
    b.clock.set_elapsed(1200)                       # the last period's time is played, the clock stands at the end
    b.start_intermission()                          # that request ends the game (state.py start_intermission)
    assert b.phase == "final"
    types = [e["type"] for e in j.since()]
    assert "intermission.start" not in types and types[-2:] == ["period.end", "game.end"]
    b2, j2 = rig(tmp_path / "mid")
    b2.begin_game()
    b2.clock.set_elapsed(1200)
    b2.start_intermission()                         # period 1: a real intermission after the end
    assert [e["type"] for e in j2.since()][-2:] == ["period.end", "intermission.start"]


def test_next_period_that_ends_the_game_from_a_mid_period_break_writes_no_period_next(tmp_path):
    for scored in (True, False):                    # a decided game ends at once; a tied one waits for its decision
        b, j = rig(tmp_path / str(scored))
        b.begin_game()
        b.period = b.periods                        # the last period
        if scored:
            b.goal("home")
        b.start_clock()
        b.clock.set_elapsed(754.6)
        b.start_intermission()                      # a break in the middle of it
        assert b.phase == "intermission" and b.intermission_resumes
        b.next_period()                             # "Naechstes Drittel": there is none, the request ends the game
        assert b.phase == "final"
        types = [e["type"] for e in j.since()]
        assert "period.next" not in types and types.count("period.end") == 1
        assert types[-1] == ("game.end" if scored else "period.end")
