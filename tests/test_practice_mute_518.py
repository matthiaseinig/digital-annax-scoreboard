"""#518 (owner decision D18): a muted practice stays muted across a power cut and a restart, the same as a game since #503. A
restart still ends the practice (#397: its journal, its label), but the fresh board keeps "Tafel nicht ansteuern": the new
real epoch is muted in the one pointer save that starts it (Journal.keeping_mute). "Neues Spiel", a mode, a new practice
and "Testspiel beenden" still end the mute, before and after a restart."""
import json
import shutil

import pytest
from test_abort_game_233 import PowerCuts, boot, make, play
from test_practice_save_229 import app, ok, pointer_fails, practise, waiting  # noqa: F401 (a fixture)

from stadionuhr import protocol
from stadionuhr.journal import Journal


def pointer(card) -> dict:
    return json.loads((card / "journal" / "current.json").read_text("utf-8"))


def muted_practice(engine, c, *, mute=True):
    """A practice under way on the board (its clock runs, a goal, a penalty), muted when ``mute`` (inside ``with c``)."""
    assert c.post("/api/practice/start").json()["journal"]["test"] == "practice"
    play(c)
    if mute:
        c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
    assert engine.board_mute is mute and c.get("/api/state").json()["board_mute"] is mute


# ---- AC1: a power cut anywhere in the abort of a muted practice ----------------------------------------------------
def test_518_ac1_a_power_cut_anywhere_in_a_muted_practice_abort_keeps_the_board_dark(tmp_path, monkeypatch):
    card = tmp_path / "card"
    card.mkdir()
    engine, _t, c = make(card)
    cuts = PowerCuts(card, monkeypatch)
    with c:
        muted_practice(engine, c)
        cuts.cut()                                     # a cut right before the abort: the practice's own pointer
        cuts.armed = True
        r = c.post("/api/game/abort")                  # "Spiel abbrechen"
        cuts.armed = False
        assert r.status_code == 200, r.text
        assert engine.board_mute is True and r.json()["board_mute"] is True and r.json()["journal"]["test"] is None
        cuts.cut()                                     # and a cut after the abort
    kinds = [pointer(cut)["test"] for cut in cuts.cuts]
    assert kinds[0] == "practice" and kinds[-1] is None and len(cuts.cuts) > 2   # before, at every save and after it
    assert all(pointer(cut)["board_mute"] is True for cut in cuts.cuts)
    for cut in cuts.cuts:
        assert boot(cut) == (True, True, []), cut.name  # muted after the restart, nothing reaches the board
        assert pointer(cut)["test"] is None, cut.name  # the practice ended at the start all the same (#397)


# ---- AC2: a restart during a muted practice ---------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["clean restart", "power cut"])
def test_518_ac2_a_restart_during_a_muted_practice_boots_muted(tmp_path, how):
    card = tmp_path / "card"
    card.mkdir()
    engine, _t, c = make(card)
    with c:
        muted_practice(engine, c)
        if how == "power cut":                         # the card as it is while the practice runs
            cut = tmp_path / "cut"
            shutil.copytree(card, cut)
    card = cut if how == "power cut" else card
    assert pointer(card) == {**pointer(card), "test": "practice", "board_mute": True}
    assert boot(card) == (True, True, [])              # the practice ended (#397) and the board stays dark
    assert pointer(card)["test"] is None and pointer(card)["board_mute"] is True    # on the card, in the new epoch
    assert boot(card) == (True, True, [])              # and after the next restart too


def test_518_ac2_a_power_cut_anywhere_in_the_start_that_ends_a_muted_practice_keeps_the_board_dark(tmp_path, monkeypatch):
    card = tmp_path / "card"
    card.mkdir()
    engine, _t, c = make(card)
    with c:
        muted_practice(engine, c)
    cuts = PowerCuts(card, monkeypatch)
    cuts.armed = True
    assert boot(card) == (True, True, [])              # the start ends the practice (#397) ...
    cuts.armed = False
    assert [pointer(cut)["test"] for cut in cuts.cuts][-1] is None          # ... with the new epoch's pointer save
    for cut in cuts.cuts:                              # a cut right after each pointer save of that start
        assert pointer(cut)["board_mute"] is True, cut.name
        assert boot(cut) == (True, True, []), cut.name


def test_518_ac2_an_unmuted_practice_boots_unmuted(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        muted_practice(engine, c, mute=False)
    mute, state_mute, sent = boot(tmp_path)
    assert (mute, state_mute) == (False, False) and protocol.encode_time_of_day(19, 45) in sent


# ---- every new game still ends the mute ---------------------------------------------------------------------------
ENDS = {"Neues Spiel": ("/api/reset", {}), "mode": ("/api/preset", {"key": "FRIENDLY"}),
        "Eisdisco": ("/api/disco", {"active": True, "kind": "disco"}), "practice": ("/api/practice/start", {}),
        "Freier Lauf": ("/api/disco", {"active": True, "kind": "free"}),
        "Training": ("/api/disco", {"active": True, "kind": "training"})}


@pytest.mark.parametrize("how", list(ENDS))
def test_518_c1_after_the_restart_every_new_game_ends_the_mute(tmp_path, how):
    engine, _t, c = make(tmp_path)
    with c:
        muted_practice(engine, c)
    engine, _t, c = make(tmp_path)
    with c:
        assert engine.board_mute is True
        path, body = ENDS[how]
        s = c.post(path, json=body)
        assert s.status_code == 200, s.text
        assert s.json()["board_mute"] is False and engine.board_mute is False
        assert c.get("/api/state").json()["board_mute"] is False
    assert pointer(tmp_path)["board_mute"] is False
    mute, state_mute, sent = boot(tmp_path)
    assert (mute, state_mute) == (False, False)
    if how in ("Neues Spiel", "mode"):
        assert protocol.encode_time_of_day(19, 45) in sent             # lit after a restart too


@pytest.mark.parametrize("how", ["Testspiel beenden", *(k for k in ENDS if k != "practice")])  # (no practice over a running one)
def test_518_c2_a_running_muted_practice_still_ends_its_mute_with_every_new_game(tmp_path, how):
    engine, _t, c = make(tmp_path)
    with c:
        muted_practice(engine, c)
        path, body = ENDS.get(how, ("/api/ho/test/end", {}))
        s = c.post(path, json=body)
        assert s.status_code == 200, s.text
        assert s.json()["board_mute"] is False and engine.board_mute is False
    assert pointer(tmp_path)["board_mute"] is False and boot(tmp_path)[:2] == (False, False)


# ---- D21: a real game resumed or begun ends a practice's mute, with a restart or without one --------------------------
# (owner decision 2026-12-25 on #518). The journal pointer says the mute is a practice's ("practice_mute"), so the rule is
# the same whether the card took the start's pointer or not, and after a power cut anywhere in the abort of the practice.
CARDS = ["takes it", "no pointer", "broken end"]
REAL = {"Spiel fortsetzen": ("/api/game/restore", None), "Spiel beginnen": ("/api/pregame/begin", None),
        "faceoff": ("/api/clock/start", None)}       # the first start of the clock begins the game without "Spiel beginnen"


def restart_muted_practice(data, monkeypatch, card):
    """A muted practice on ``data``, then the start of the clock on that card (``card``: the start's end of the practice is
    on it, the card takes no pointer then, or a file step of that end fails). Returns (engine, client), entered."""
    engine, c = app(data)
    with c:
        practise(c, engine)
        ok(c, "/api/ho/board-mute", {"on": True})
    with monkeypatch.context() as m:
        if card == "no pointer":
            pointer_fails(m)
        elif card == "broken end":
            def broken(*_a, **_k):
                raise RuntimeError("end failed")
            m.setattr("stadionuhr.ho.service.HoService.end_test", broken)
        engine, c = app(data)
        c.__enter__()
    assert engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True      # D18: still dark
    return engine, c


def lit(engine, c, data):
    assert engine.board_mute is False and c.get("/api/state").json()["board_mute"] is False
    assert pointer(data)["board_mute"] is False and "practice_mute" not in pointer(data)


@pytest.mark.parametrize("card", CARDS)
@pytest.mark.parametrize("how", list(REAL))
def test_518_d21_a_real_game_resumed_or_begun_after_the_restart_ends_the_practice_mute(
        waiting, monkeypatch, how, card):  # noqa: F811
    data, _stored = waiting
    engine, c = restart_muted_practice(data, monkeypatch, card)
    try:
        ok(c, *REAL[how])
        lit(engine, c, data)
    finally:
        c.__exit__(None, None, None)
    engine, c = app(data)
    with c:
        assert engine.board_mute is False and c.get("/api/state").json()["board_mute"] is False     # lit after a restart too


@pytest.mark.parametrize("how", list(REAL))
def test_518_d21_without_a_restart_a_real_game_after_the_muted_practice_abort_ends_its_mute(waiting, how):  # noqa: F811
    data, _stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        ok(c, "/api/ho/board-mute", {"on": True})
        assert ok(c, "/api/game/abort")["board_mute"] is True            # #503: the abort keeps it
        assert pointer(data)["practice_mute"] is True and pointer(data)["test"] is None
        ok(c, *REAL[how])
        lit(engine, c, data)


def test_518_d21_a_power_cut_anywhere_in_the_muted_practice_abort_then_spiel_beginnen_lights_the_board(tmp_path, monkeypatch):
    card = tmp_path / "card"
    card.mkdir()
    engine, _t, c = make(card)
    cuts = PowerCuts(card, monkeypatch)
    with c:
        muted_practice(engine, c)
        cuts.cut()
        cuts.armed = True
        c.post("/api/game/abort").raise_for_status()
        cuts.armed = False
        cuts.cut()
    for cut in cuts.cuts:
        engine, _t, c = make(cut)
        with c:
            assert engine.board_mute is True, cut.name
            c.post("/api/pregame/begin").raise_for_status()
            assert engine.board_mute is False and c.get("/api/state").json()["board_mute"] is False, cut.name


# ---- what the practice rule leaves alone ------------------------------------------------------------------------------
def test_518_d21_spiel_beginnen_of_the_practice_itself_keeps_its_mute(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        assert c.post("/api/practice/start").json()["journal"]["test"] == "practice"
        c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
        assert c.post("/api/pregame/begin").json()["board_mute"] is True
        assert c.post("/api/clock/start").json()["board_mute"] is True and engine.board_mute is True


@pytest.mark.parametrize("how", ["Spiel beginnen", "faceoff"])
def test_518_d21_a_real_games_own_mute_stays_through_the_abort_and_the_next_game_begun(tmp_path, how):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
        assert c.post("/api/game/abort").json()["board_mute"] is True and "practice_mute" not in pointer(tmp_path)
        assert c.post(REAL[how][0]).json()["board_mute"] is True and engine.board_mute is True       # as since #503


def test_518_d21_a_real_games_own_mute_stays_through_a_restart_and_spiel_fortsetzen(waiting):  # noqa: F811
    data, _stored = waiting
    engine, c = app(data)
    with c:
        ok(c, "/api/ho/board-mute", {"on": True})
    engine, c = app(data)
    with c:
        assert ok(c, "/api/game/restore")["board_mute"] is True and engine.board_mute is True


def test_518_d21_the_operators_own_mute_after_the_restart_stays_when_a_game_begins(waiting, monkeypatch):  # noqa: F811
    data, _stored = waiting
    engine, c = restart_muted_practice(data, monkeypatch, "takes it")
    try:
        ok(c, "/api/ho/board-mute", {"on": False})
        ok(c, "/api/ho/board-mute", {"on": True})            # muted again by hand: this game's mute now
        assert "practice_mute" not in pointer(data)
        assert ok(c, "/api/pregame/begin")["board_mute"] is True and engine.board_mute is True
    finally:
        c.__exit__(None, None, None)


# The practice's journal stays on the card when the card refused its end once (the start after a restart, or "Spiel abbrechen"):
# the journal says "practice" for the rest of the real game. The operator's own mute of that game, set by hand once the practice
# left the board, is never a practice's: no game begun or clock started ends it, also after a power cut (round-2 verifier, #537).
def dark(engine, c, r):
    assert r["board_mute"] is True and engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True


def mute_by_hand(c, engine, data, card):
    """The operator turns the mute off and on by hand, on a card that takes the pointer or not (``card``)."""
    with pytest.MonkeyPatch.context() as m:
        if card == "no pointer":
            pointer_fails(m)
        ok(c, "/api/ho/board-mute", {"on": False})
        assert engine.board_mute is False
        ok(c, "/api/ho/board-mute", {"on": True})
    assert engine.board_mute is True and c.get("/api/state").json()["journal"]["test"] == "practice"    # the stale journal
    if card == "takes it":
        assert pointer(data) == {**pointer(data), "test": "practice", "board_mute": True, "own_mute": True}


def begin_or_start_stays_dark(engine, c, how):
    dark(engine, c, ok(c, REAL[how][0]))
    if how == "faceoff":                             # and every later clock start
        ok(c, "/api/clock/stop")
        dark(engine, c, ok(c, "/api/clock/start"))


@pytest.mark.parametrize("card", ["takes it", "no pointer"])
@pytest.mark.parametrize("how", ["Spiel beginnen", "faceoff"])
def test_518_d21_the_operators_own_mute_stays_after_a_restart_that_could_not_end_the_practice(
        waiting, monkeypatch, tmp_path_factory, how, card):  # noqa: F811
    data, _stored = waiting
    engine, c = restart_muted_practice(data, monkeypatch, "no pointer")
    try:
        assert c.get("/api/state").json()["journal"]["test"] == "practice"
        mute_by_hand(c, engine, data, card)
        if card == "takes it":
            cut = tmp_path_factory.mktemp("cut") / "card"
            shutil.copytree(data, cut)                # a power cut right after the operator's mute
        begin_or_start_stays_dark(engine, c, how)
    finally:
        c.__exit__(None, None, None)
    if card == "takes it":
        engine, c = app(cut)                         # the start now ends the practice's journal, the mute stays the game's
        with c:
            assert engine.board_mute is True and c.get("/api/state").json()["journal"]["test"] is None
            assert "practice_mute" not in pointer(cut) and "own_mute" not in pointer(cut)    # the format of 1.9.9 again
            begin_or_start_stays_dark(engine, c, how)


def test_518_d21_the_operators_own_mute_stays_through_spiel_fortsetzen_that_could_not_end_the_practice(
        waiting, monkeypatch):  # noqa: F811
    data, _stored = waiting
    engine, c = restart_muted_practice(data, monkeypatch, "no pointer")
    try:
        mute_by_hand(c, engine, data, "takes it")
        with monkeypatch.context() as m:
            pointer_fails(m)                         # the card refuses the practice's end again: the journal stays
            r = ok(c, "/api/game/restore")
        assert r["journal"]["test"] == "practice" and r["home"]["score"] == 2
        dark(engine, c, r)                           # as on main: a practice's end that did not happen ends no mute
    finally:
        c.__exit__(None, None, None)


@pytest.mark.parametrize("card", ["takes it", "no pointer"])
@pytest.mark.parametrize("how", ["Spiel beginnen", "faceoff"])
def test_518_d21_the_operators_own_mute_stays_after_an_abort_that_could_not_end_the_practice(
        waiting, monkeypatch, how, card):  # noqa: F811
    data, _stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        ok(c, "/api/ho/board-mute", {"on": True})
        with monkeypatch.context() as m:
            pointer_fails(m)
            r = ok(c, "/api/game/abort")             # "Spiel abbrechen": the card refuses the practice's end
        assert "journal_error" in [w["code"] for w in r["warnings"]] and r["journal"]["test"] == "practice"
        dark(engine, c, r)
        mute_by_hand(c, engine, data, card)
        begin_or_start_stays_dark(engine, c, how)
        if how == "faceoff":                         # the real game runs: its abort, refused by the card again, keeps it too
            with monkeypatch.context() as m:
                pointer_fails(m)
                r = ok(c, "/api/game/abort")
            assert r["journal"]["test"] == "practice"
            dark(engine, c, r)
            dark(engine, c, ok(c, "/api/pregame/begin"))


# ---- #541: "Spiel fortsetzen" keeps the operator's own mute, also when it ends a stale practice journal on the way ------------
# The stale journal comes from a start after a restart or a "Spiel abbrechen" the card refused; the card takes the pointer again
# when the operator mutes by hand and resumes. Without a stale journal the mute stayed on main already (the guard row "none").
STALE = ["restart", "abort", "none"]


def own_mute_then_stored_game_waits(data, monkeypatch, stale):
    """The stored real game waits for "Spiel fortsetzen", the operator muted the board by hand. Returns (engine, client), entered."""
    if stale == "restart":
        engine, c = restart_muted_practice(data, monkeypatch, "no pointer")
    else:
        engine, c = app(data)
        c.__enter__()
        if stale == "abort":
            practise(c, engine)
            ok(c, "/api/ho/board-mute", {"on": True})
            with monkeypatch.context() as m:
                pointer_fails(m)
                assert ok(c, "/api/game/abort")["journal"]["test"] == "practice"     # the card refuses the practice's end
    if stale == "none":
        ok(c, "/api/ho/board-mute", {"on": True})
        assert c.get("/api/state").json()["journal"]["test"] is None and engine.board_mute is True
    else:
        mute_by_hand(c, engine, data, "takes it")     # the operator's own mute, on the stale practice journal
    return engine, c


@pytest.mark.parametrize("stale", STALE)
def test_541_ac1_spiel_fortsetzen_keeps_the_operators_own_mute(waiting, monkeypatch, stale):  # noqa: F811
    data, _stored = waiting
    engine, c = own_mute_then_stored_game_waits(data, monkeypatch, stale)
    try:
        r = ok(c, "/api/game/restore")
        assert r["journal"]["test"] is None and r["home"]["score"] == 2      # the stale journal ended, the real game is back
        dark(engine, c, r)
        assert pointer(data)["board_mute"] is True                           # on the card, as the game's own mute:
        assert "practice_mute" not in pointer(data) and "own_mute" not in pointer(data)     # the format of 1.9.9
    finally:
        c.__exit__(None, None, None)
    engine, c = app(data)
    with c:                                          # the game's own mute: a restart keeps it, the faceoff does not end it
        assert engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True
        dark(engine, c, ok(c, "/api/clock/start"))


@pytest.mark.parametrize("stale", ["restart", "abort"])
def test_541_ac1_a_power_cut_anywhere_in_spiel_fortsetzen_over_a_stale_practice_keeps_the_own_mute(
        waiting, monkeypatch, tmp_path_factory, stale):  # noqa: F811
    data, _stored = waiting
    card = tmp_path_factory.mktemp("p541") / "card"
    shutil.copytree(data, card)
    engine, c = own_mute_then_stored_game_waits(card, monkeypatch, stale)
    cuts = PowerCuts(card, monkeypatch)
    try:
        cuts.cut()                                     # right before "Spiel fortsetzen": the stale journal, own_mute
        cuts.armed = True
        r = ok(c, "/api/game/restore")
        cuts.armed = False
        dark(engine, c, r)
        cuts.cut()                                     # and after it
    finally:
        c.__exit__(None, None, None)
    kinds = [pointer(cut)["test"] for cut in cuts.cuts]
    assert kinds[0] == "practice" and kinds[-1] is None and len(cuts.cuts) > 2   # before, at every save and after it
    for cut in cuts.cuts:
        assert boot(cut) == (True, True, []), cut.name  # muted after the restart, nothing reaches the board


def practices_mute_then_stored_game_waits(data, monkeypatch, where):
    """The stored real game waits for "Spiel fortsetzen" under a practice's mute: on a stale journal (after a restart, or a
    "Spiel abbrechen" the card refused) or in the practice still running. Returns (engine, client), entered."""
    if where == "stale after restart":
        engine, c = restart_muted_practice(data, monkeypatch, "no pointer")
    else:
        engine, c = app(data)
        c.__enter__()
        practise(c, engine)
        ok(c, "/api/ho/board-mute", {"on": True})
        if where == "stale after refused abort":
            with monkeypatch.context() as m:
                pointer_fails(m)
                assert ok(c, "/api/game/abort")["journal"]["test"] == "practice"
    assert engine.board_mute is True and c.get("/api/state").json()["journal"]["test"] == "practice"
    assert "own_mute" not in pointer(data)            # a practice's mute, not the operator's own
    return engine, c


@pytest.mark.parametrize("where", ["stale after restart", "stale after refused abort", "running practice"])
def test_541_ac1_a_power_cut_anywhere_in_spiel_fortsetzen_after_the_first_save_lights_a_practices_mute(
        waiting, monkeypatch, tmp_path_factory, where):  # noqa: F811
    """The other side of #541 (D21): a practice's mute ends with "Spiel fortsetzen" in the pointer save that ends the practice's
    journal, so no power cut after it boots the resumed game dark (round-1 verifier on #537)."""
    data, _stored = waiting
    card = tmp_path_factory.mktemp("p541l") / "card"
    shutil.copytree(data, card)
    engine, c = practices_mute_then_stored_game_waits(card, monkeypatch, where)
    cuts = PowerCuts(card, monkeypatch)
    try:
        cuts.cut()                                     # right before "Spiel fortsetzen": the practice's journal, muted
        cuts.armed = True
        r = ok(c, "/api/game/restore")
        cuts.armed = False
        assert r["board_mute"] is False and engine.board_mute is False and r["journal"]["test"] is None
        cuts.cut()                                     # and after it
    finally:
        c.__exit__(None, None, None)
    assert pointer(cuts.cuts[0])["test"] == "practice" and len(cuts.cuts) > 2
    for cut in cuts.cuts[1:]:                          # at every pointer save of the restore and after it
        assert pointer(cut) == {**pointer(cut), "test": None, "board_mute": False}, cut.name
        assert "practice_mute" not in pointer(cut), cut.name
        assert boot(cut)[:2] == (False, False), cut.name     # lit after the restart


# ---- the pointer on the card (stored data) ----------------------------------------------------------------------------
def write_pointer(tmp_path, cur):
    (tmp_path / "journal").mkdir(parents=True, exist_ok=True)
    (tmp_path / "journal" / "current.json").write_text(json.dumps(cur), "utf-8")


@pytest.mark.parametrize("cur, muted, of_practice", [
    ({"epoch": 7, "test": None, "board_mute": True}, True, False),                          # written by 1.9.9 and older
    ({"epoch": 7, "test": None, "board_mute": False}, False, False),
    ({"epoch": 7, "test": None, "board_mute": True, "practice_mute": True}, True, True),
    ({"epoch": 7, "test": None, "board_mute": False, "practice_mute": True}, False, False),   # not muted: no practice's mute
    ({"epoch": 7, "test": None, "board_mute": True, "practice_mute": "yes"}, True, False),   # only true says so
    ({"epoch": 7, "test": "practice", "board_mute": True}, True, True),                      # a practice's own journal
    ({"epoch": 7, "test": "practice", "board_mute": True, "own_mute": True}, True, False),   # the operator's, after the practice
    ({"epoch": 7, "test": "practice", "board_mute": True, "own_mute": "yes"}, True, True),   # only true says so
    ({"epoch": 7, "test": None, "board_mute": True, "practice_mute": True, "own_mute": True}, True, False),  # the operator's wins
])
def test_518_d21_the_pointer_says_whether_the_mute_is_a_practices(tmp_path, cur, muted, of_practice):
    write_pointer(tmp_path, cur)
    j = Journal(tmp_path)
    assert (j.board_mute, j.practice_mute) == (muted, of_practice)
    assert j.epoch == 7 and j.on_board() == 7          # the new field is no damage: the number of the game holds


def test_518_d21_only_a_practices_mute_writes_the_field(tmp_path):
    write_pointer(tmp_path, {"epoch": 7, "test": None, "board_mute": True})
    j = Journal(tmp_path)
    j.set_board_mute(False)
    j.set_board_mute(True)
    assert pointer(tmp_path) == {"epoch": 7, "test": None, "board_mute": True}               # the format of 1.9.9
