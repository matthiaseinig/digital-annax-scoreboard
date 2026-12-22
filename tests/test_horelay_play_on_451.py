"""The game on the board goes on with the scoresheet that is open (#451, #452): the last check's sequences (its F1, F2, F3) on the real
server, read off the scoresheets (ho_cup_day.py), with and without the game number and the game info (tk.v3).

F1, F3: the signed scoresheet is no proof against the next game (it took nothing of its own game over the link, or it took a goal of the
        next one). What was entered before the takeover then stays and is counted; from the takeover on everything arrives.
F2:     the next game ran under the signed scoresheet, the clock restarts, the next scoresheet opens before "Spiel fortsetzen": it is the
        resumed game's scoresheet, not one of another game."""
import pytest
from ho_cup_day import Day

from stadionuhr.horelay.outbox import Outbox

VARIANTS = [pytest.param(n, v, id=f"{'number' if n else 'no-number'}-{'v3' if v else 'v2'}") for n in (True, False) for v in (True, False)]


@pytest.fixture
def day(request):
    d = Day(*request.param)
    yield d
    d.close()


def variants(fn, fields="A"):
    return pytest.mark.parametrize("day", [pytest.param((*p.values, fields), id=p.id) for p in VARIANTS], indirect=True)(fn)


def three_fields(fn):
    return variants(fn, "ABC")


def game_1(d: Day) -> None:
    """Game 1 on the clock and on scoresheet 1, over, not signed."""
    d.new_game()
    d.open(1)
    d.pair()
    d.begin(1)
    d.goal()
    d.to("live")
    d.goal()
    d.settle()
    d.end()
    d.settle()


def by_hand(d: Day, k: int) -> None:
    """Scoresheet k is kept by hand: nothing the clock sends goes into it by itself."""
    d.open_["A"].hand, d.open_["A"].no = True, d.number()


def plays_on(d: Day, k: int, gone: list[int]) -> None:
    """Scoresheet k is open and game k on the board: all it scores now arrives, also after a restart. ``gone``: the goals from before
    the takeover, which stay. Each of them is counted, unless another scoresheet has it."""
    d.to("live")
    d.goal()
    d.goal()
    assert d.missing(k) == gone
    assert [r for r in d.sheets[k, "A"].rows if r["type"] == "period.start"], "the period start of the game"
    assert d.has_the_clock()
    lost = d.relay().status()["lost"]
    d.restart()
    d.goal()
    assert d.missing(k) == gone and d.has_the_clock()
    assert d.relay().status()["lost"] == lost
    elsewhere = {r["id"] for (n, _), s in d.sheets.items() if n != k for r in s.rows}
    assert lost >= len([i for i in gone if d.goals[k][i] not in elsewhere])


# ---- F1: the signed scoresheet took nothing of its own game over the link -------------------------------------------------------------
@variants
@pytest.mark.parametrize("first, back", [(False, "while it is signed"), (True, "while it is signed"), (False, "after the next one opened")])
def test_451_f1_after_an_outage_over_a_whole_game_the_next_one_arrives(day, first, back):
    """The link is down for all of game k (its scoresheet kept by hand and signed), game k + 1 begins, the link comes back."""
    d, k = day, 1 if first else 2
    if first:
        d.new_game()
        d.open(1)
        d.pair()
    else:
        game_1(d)
        d.sign()
        d.new_game()
        d.open(2)
    d.to("live")
    d.settle()
    d.drop()
    d.begin(k)
    d.goal()
    by_hand(d, k)
    d.end()
    d.sign()
    d.new_game()
    d.begin(k + 1)
    d.goal()
    if back == "while it is signed":
        d.up()
        d.settle()
        d.open(k + 1)
    else:
        d.open(k + 1)
        d.up()
    d.settle()
    plays_on(d, k + 1, gone=[0])


@variants
def test_451_f1_the_clock_restarts_in_the_outage(day):
    d = day
    game_1(d)
    d.sign()
    d.new_game()
    d.open(2)
    d.to("live")
    d.settle()
    d.drop()
    d.begin(2)
    d.goal()
    d.restart()
    d.goal()
    d.open_["A"].hand = True
    d.end()
    d.sign()
    d.new_game()
    d.begin(3)
    d.goal()
    d.up()
    d.settle()
    d.open(3)
    d.settle()
    plays_on(d, 3, gone=[0])


@variants
def test_451_f1_a_scoresheet_kept_by_hand_with_the_link_up(day):
    """"Hier von Hand weiter" on scoresheet 2: all of game 2 waits there; game 3 begins before the signature. No outage."""
    d = day
    game_1(d)
    d.sign()
    d.new_game()
    d.open(2)
    d.open_["A"].hand, d.open_["A"].no = True, 99
    d.to("live")
    d.begin(2)
    d.goal()
    d.settle()
    d.end()
    d.settle()
    d.new_game()
    d.begin(3)
    d.goal()
    d.settle()
    d.sign()
    d.open(3)
    d.settle()
    plays_on(d, 3, gone=[0])


@variants
def test_451_f1_the_code_typed_after_a_game_kept_by_hand(day):
    """Scoresheet 1 is filled by hand, the code typed after game 1, game 2 begins before the signature. All the clock ever sent to
    scoresheet 1 is game 2: for the clock that is its scoresheet, as before #451. Nothing arrives, all of it is counted."""
    d = day
    d.new_game()
    d.begin(1)
    d.goal()
    d.end()
    d.open(1)
    d.pair()
    by_hand(d, 1)
    d.to("live")
    d.settle()
    d.new_game()
    d.begin(2)
    d.goal()
    d.settle()
    d.sign()
    d.open(2)
    d.settle()
    d.to("live")
    d.goal()
    assert d.missing(2) == [0, 1] and d.has_the_clock()
    before = d.relay().status()["lost"]
    d.restart()
    d.goal()
    d.settle()
    st = d.relay().status()
    assert st["lost"] == before + 1 >= 2
    assert st["apart"] is not d.fake.takes_game          # without the number scoresheet 1 took game 2: its own, held apart from the next


# ---- F3 --------------------------------------------------------------------------------------------------------------------------------
@variants
def test_451_f3_one_goal_tapped_onto_the_signed_scoresheet_costs_that_goal_only(day):
    """Scoresheet 1, not signed yet, gets the goal of game 2 by a tap ("gehoert zu diesem Spiel"); on scoresheet 2 the question whose
    number that is is answered with a tap, too."""
    d = day
    game_1(d)
    d.new_game()
    d.begin(2)
    d.goal()
    d.settle()
    d.open_["A"].no = d.number()
    d.settle()
    d.sign()
    d.open(2)
    d.settle()
    d.open_["A"].no, d.open_["A"].taken = d.number(), {}
    d.settle()
    plays_on(d, 2, gone=[0])


# ---- F2: the next scoresheet opens between the restart and "Spiel fortsetzen" ----------------------------------------------------------
@variants
@pytest.mark.parametrize("scored", [True, False], ids=["with-a-goal", "period-start-only"])
def test_451_f2_the_next_scoresheet_opens_before_the_running_game_is_resumed(day, scored):
    d = day
    game_1(d)
    d.sign()
    d.new_game()
    d.begin(2)
    if scored:
        d.goal()
    d.settle()
    d.restart(resume=False)
    d.open(2)
    d.settle()
    d.resume()
    plays_on(d, 2, gone=[])


@variants
def test_451_f2_the_same_with_scoresheet_1_signed_after_the_restart(day):
    """Without the number scoresheet 1 took the goal; it is there."""
    d = day
    game_1(d)
    d.new_game()
    d.begin(2)
    d.goal()
    d.settle()
    d.restart(resume=False)
    d.sign()
    d.open(2)
    d.settle()
    d.resume()
    d.to("live")
    d.goal()
    d.goal()
    assert d.missing(2) == ([] if d.fake.takes_game else [0]) and d.has_the_clock()


@variants
def test_451_f2_neues_spiel_by_accident_while_the_next_scoresheet_opens(day):
    """Game 2 is not on the board at the takeover: its first goal waits, counted, and goes when "Spiel fortsetzen" brings it back."""
    d = day
    game_1(d)
    d.sign()
    d.new_game()
    d.begin(2)
    d.goal()
    d.settle()
    d.site.engine.autosave(force=True)
    d.new_game()
    d.open(2)
    d.settle()
    assert d.relay().status()["lost"] == 1
    d.resume()
    d.goal()
    d.to("live")
    d.goal()
    assert d.missing(2) == [] and d.has_the_clock() and d.relay().status()["lost"] == 0


@three_fields
def test_451_f2_three_fields_each_follows_the_resumed_game(day):
    """rnd3, seeds 7 and 21: the fields' scoresheets change one after the other around the restart."""
    d = day
    d.new_game()
    for f in "ABC":
        d.open(1, f)
        d.pair(f)
    d.begin(1)
    for f in "ABC":
        d.to("live", f)
    d.settle()
    d.end()
    for f in "ABC":
        d.sign(f)
    d.open(2, "A")                                       # field A before "Neues Spiel", B in game 2, C between the restart and the resume
    d.new_game()
    d.begin(2)
    d.settle()
    d.open(2, "B")
    d.settle()
    d.restart(resume=False)
    d.open(2, "C")
    d.settle()
    d.resume()
    for f in "ABC":
        d.to("live", f)
    d.settle()
    assert {f: d.has_the_clock(f) for f in "ABC"} == dict.fromkeys("ABC", True)
    assert all(any(r["type"] == "period.start" for r in d.sheets[2, f].rows) for f in "ABC")


@variants
def test_451_f2_a_withdrawn_signature_and_a_restart_keep_the_scoresheet(day):
    """Scoresheet 1 is signed by mistake in game 1 and opened again, the clock restarts, game 1 is resumed: the scoresheet still follows
    its clock. (What game 1 scores after the reopening does not go out, as before #451: counted.)"""
    d = day
    d.new_game()
    d.open(1)
    d.pair()
    d.begin(1)
    d.goal()
    d.to("live")
    d.settle()
    d.sign()
    d.open_["A"].signed = False
    d.taken["A"].clear()
    d.to("live")
    d.name("A")
    d.settle()
    d.goal()
    assert d.missing(1) == [1] and d.has_the_clock()
    d.restart()
    d.goal()
    assert d.missing(1) == [1, 2] and d.has_the_clock()
    assert d.relay().status()["lost"] == 2


def test_451_f2_a_scoresheet_already_final_is_not_noted_as_the_games_own():
    """The game info names it while a game begun after its signature is on the board: no evidence for "Spiel fortsetzen"."""
    ob = Outbox(None)
    ob.on_host_mode("live")
    ob.note_sheet(1, "S1")
    ob.on_host_mode("final")
    ob.note_sheet(2, "S1")
    assert (ob.sheet_of(1), ob.sheet_of(2)) == ("S1", None)


def goals_on(d: Day) -> list[dict]:
    return [r for r in d.open_["A"].rows if r["type"] == "goal.mark"]


# ---- a game without a scoresheet of its own ---------------------------------------------------------------------------------------------
@variants
@pytest.mark.parametrize("what", ["horn test with goals", "false start", "paper game", "paper game still on the board",
                                  "paper game ended after the takeover", "live after the face-off"])
def test_451_f1_a_game_without_a_scoresheet_never_goes_to_the_next_one(day, what):
    """Scoresheet 1 is signed; a game nobody opened a scoresheet for (902) is played or only started; scoresheet 3 opens. It gets its own
    game whole and nothing of 902. The goals of 902 are counted until the next takeover, a false start is no loss."""
    d = day
    game_1(d)
    d.sign()
    d.new_game()
    d.begin(902)
    stray = 0 if what == "false start" else 2
    for _ in range(stray):
        d.goal()
    d.settle()
    on_board = what in ("paper game still on the board", "paper game ended after the takeover")
    if what == "paper game ended after the takeover":
        d.site.ok("/api/clock/stop")
    elif what.startswith("paper"):
        d.end()
        d.settle()
    if not on_board:
        d.new_game()
    d.open(3)
    if what != "live after the face-off":
        d.to("live")                                     # before "Spiel beginnen": an empty scoresheet goes with the number it sees
    d.settle()
    if what == "paper game ended after the takeover":
        d.end()                                          # no sign that it is played on
        d.settle()
    if on_board:                                         # the clock stands: without the number its periods go, as before #451, no goal does
        assert not (d.open_["A"].rows if d.fake.takes_game else goals_on(d)) and d.relay().status()["lost"] >= stray
        d.new_game()
    else:
        assert not d.open_["A"].rows and d.relay().status()["lost"] == stray
    d.begin(3)
    d.goal()
    d.to("live")
    d.settle()
    d.goal()
    assert d.missing(3) == [] and d.has_the_clock() and d.relay().status()["lost"] == stray
    d.end()
    d.settle()
    d.sign()
    d.new_game()
    d.open(4)
    d.begin(4)
    d.goal()
    d.to("live")
    assert d.missing(4) == [] and d.relay().status()["lost"] == 0


@variants
def test_451_f1_a_goal_from_a_stoppage_goes_when_the_clock_runs_again(day):
    """Scoresheet 2 opens while the clock of game 2 stands after its goal: for the clock that may be a test. The goal is counted until the
    game plays on, and is on the scoresheet then."""
    d = day
    game_1(d)
    d.sign()
    d.new_game()
    d.begin(2)
    d.site.ok("/api/clock/stop")
    d.goal()
    d.settle()
    d.open(2)
    d.to("live")
    d.settle()
    assert d.relay().status()["lost"] >= 1 and not goals_on(d)
    d.site.ok("/api/clock/start")
    assert d.missing(2) == [] and d.relay().status()["lost"] == 0
    d.goal()
    assert d.missing(2) == [] and d.has_the_clock()


# ---- the signed scoresheet's game is the earliest it held, in any form -------------------------------------------------------------------
def tap(d: Day) -> None:
    """"Hier eintragen": the newest waiting goal goes onto the open scoresheet, whose number stays."""
    waiting = [r for _, r in sorted(d.room().entries.items()) if r["status"] == "waiting" and r["type"] == "goal.mark"]
    if waiting:                                          # (without the number the scoresheet took it already)
        d.open_["A"].rows.append(waiting[-1])
        d.fake.host_result(waiting[-1]["id"], "applied", None, d.links["A"])
    d.settle()


@variants
@pytest.mark.parametrize("how", ["one goal tapped", "all of it tapped", "signed on another device"])
def test_451_f2_game_1_waits_on_a_scoresheet_kept_by_hand_and_game_2_reaches_the_next(day, how):
    """Game 1 only waits on scoresheet 1 (kept by hand). Then it takes a goal of game 2 by a tap, or game 2 begins while its browser is
    closed and it is signed elsewhere. It held game 1, so game 2 goes on with scoresheet 2: at most the goal scoresheet 1 took stays."""
    d = day
    d.new_game()
    d.open(1)
    d.pair()
    d.open_["A"].hand, d.open_["A"].no = True, 99
    d.to("live")
    d.begin(1)
    d.goal()
    d.goal()
    d.settle()
    d.end()
    d.settle()
    signed = d.open_["A"]
    if how == "signed on another device":
        d.open_["A"] = None
        d.fake.host_here(False, d.links["A"])
    d.new_game()
    d.begin(2)
    d.goal()
    d.settle()
    if how == "one goal tapped":
        tap(d)
    elif how == "all of it tapped":
        signed.no = d.number()
        d.settle()
    if how == "signed on another device":
        d.to("final")
        signed.signed = True
        d.fake.host_here(True, d.links["A"])
    else:
        d.sign()
    d.open(2)
    d.settle()
    if how == "all of it tapped":
        d.open_["A"].no, d.open_["A"].taken = d.number(), {}
        d.settle()
    plays_on(d, 2, gone=[] if how == "signed on another device" else [0])


# ---- an old game resumed by mistake ------------------------------------------------------------------------------------------------------
@variants
@pytest.mark.parametrize("scored", [True, False], ids=["with-a-goal", "resumed-only"])
def test_451_f3_an_old_game_resumed_by_mistake_stays_off_the_next_scoresheet(day, scored):
    """Scoresheet 1 was open and empty when game 1 began, then the link was down for all of it and it was signed: its own scoresheet, though
    it took nothing. The clock restarts, scoresheet 2 opens, "Spiel fortsetzen" brings game 1 back: held apart. Then game 2."""
    d = day
    d.new_game()
    d.open(1)
    d.pair()
    d.to("live")
    d.settle()
    d.new_game()
    d.drop()
    d.begin(1)
    d.goal()
    d.goal()
    d.open_["A"].hand = True
    d.end()
    d.sign()
    d.restart(resume=False)
    d.up()
    d.settle()
    d.open(2)
    d.settle()
    d.resume()
    if scored:
        d.goal()
    d.to("live")
    d.settle()
    assert d.relay().status()["apart"] and not d.open_["A"].rows
    d.new_game()
    d.begin(2)
    d.goal()
    plays_on(d, 2, gone=[])


# ---- what is held apart is counted -----------------------------------------------------------------------------------------------------
@variants
def test_451_c_a_resumed_game_held_apart_is_counted(day):
    """Game 1 has its own scoresheet with its goals; the clock restarts, scoresheet 2 opens, game 1 is resumed: nothing of it goes to
    scoresheet 2, and the count says so."""
    d = day
    d.new_game()
    d.open(1)
    d.pair()
    d.begin(1)
    d.goal()
    d.to("live")
    d.settle()
    d.restart(resume=False)
    d.sign()
    d.open(2)
    d.settle()
    d.resume()
    d.goal()
    d.goal()
    d.settle()
    st = d.relay().status()
    assert st["apart"] is True and st["lost"] == 2
    assert not [r for r in d.sheets[2, "A"].rows if r["type"] == "goal.mark"]
