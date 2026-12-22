"""#431: a HockeyOnline call offered while a team is saved never hangs the server. The order of the locks is the team library,
then the board, then the offers: saving a team and a trainer phone's mode switch hold the library and go for the offers, so the
offers may not ask for the library with their own lock held. Fictional teams, local fakes only (test_ho_calls_402.py).

- AC1: the two threads step by step. The other request stands at the offers' lock, with the library in its hand, until the
  offer asks for the library; only then it goes on. (The 40 s free run is not part of the suite.)
- AC2, AC3: tests/lock_order.py knows the offers' lock too, and watches in every test (conftest.py)."""
import contextvars
import threading
import types

import pytest
from fastapi.testclient import TestClient
from test_ho_calls_382 import tick
from test_ho_calls_402 import U1, default_names, posted, rig  # noqa: F401 - the fixture

from stadionuhr.horelay.offer import OfferShared
from stadionuhr.state import Scoreboard
from stadionuhr.teams import TeamLibrary

LIMIT = 5.0                    # s: so long a thread waits for the other one before it counts as stuck
other_device = contextvars.ContextVar("other_device", default=False)     # goes with a request into the thread of its route


def while_a_call_is_offered(rig, monkeypatch, request) -> dict:  # noqa: F811
    """The tick offers the one call; once its game is on the read side another device does ``request``. An offers' lock that
    stays taken ends the request with an error after LIMIT, so a wrong order fails here instead of hanging the test.
    Returns ``answer`` (the request's), ``offers`` (the request got that lock) and ``library`` (it held the library then)."""
    library = next(c.cell_contents for c in rig.ho_offers.a._teams.__closure__ if isinstance(c.cell_contents, TeamLibrary))
    offers, a = rig.ho_offers._shared.mu, rig.ho_offers.a
    standing, go_on, seen, threads = threading.Event(), threading.Event(), {}, []

    def offers_wanted():
        if other_device.get() and library.lock._is_owned() and not standing.is_set():
            seen["library"] = True
            standing.set()
            go_on.wait(LIMIT)
            seen["offers"] = offers.real.acquire(timeout=LIMIT)
            if not seen["offers"]:
                raise RuntimeError("the offers stay locked")
            offers.real.release()

    def library_wanted():
        if standing.is_set() and not other_device.get():
            go_on.set()

    def other():
        other_device.set(True)
        try:
            seen["answer"] = request().status_code
        except RuntimeError as e:
            seen["answer"] = str(e)
        finally:
            standing.set()
    real = a._read_side

    def read_side(*args, **kw):
        real(*args, **kw)
        threads.append(threading.Thread(target=other, daemon=True))
        threads[0].start()
        assert standing.wait(LIMIT)
    # the engine loop publishes the state on the event loop: waiting for the library there, it would hold up the other request
    monkeypatch.setattr(rig.engine, "_publish_state", lambda: None)
    monkeypatch.setattr(a, "_read_side", read_side)
    monkeypatch.setattr(offers, "before", offers_wanted)
    monkeypatch.setattr(library.lock, "before", library_wanted)
    rig.offers.set_calls(U1)
    offer = threading.Thread(target=tick, args=(rig,), daemon=True)
    offer.start()
    offer.join(4 * LIMIT)
    for t in threads:
        t.join(4 * LIMIT)
    assert threads and not any(t.is_alive() for t in [offer, *threads]), "a thread is stuck"
    monkeypatch.setattr(offers, "before", None)
    monkeypatch.setattr(library.lock, "before", None)
    return seen


def test_431_ac1_a_call_offered_while_a_team_is_saved(rig, monkeypatch):  # noqa: F811
    default_names(rig)
    seen = while_a_call_is_offered(rig, monkeypatch, lambda: rig.c.post("/api/team/guest", json={"color": "#445566"}))
    assert seen.get("library"), "the save was not at the offers with the library in its hand"
    assert seen["offers"], "the offers' lock is held while the offer waits for the team library"
    assert seen["answer"] == 200 and posted(rig) == [U1]
    st = rig.c.get("/api/state").json()
    assert st["guest"]["color"] == "#445566" and st["ho_offer"]["phase"] == "offered"
    # the offer knows the teams its read side put on the board: they are this game's, so it stays
    assert rig.ho_offers.a._offer["teams"] == [st[s]["name"].casefold() for s in ("home", "guest")] != ["heim", "gast"]
    rig.post("/api/ho/offer/check", {"trigger": "mode"})
    assert rig.status()["phase"] == "offered" and posted(rig) == [U1]


def test_431_ac1_a_call_offered_while_a_trainer_phone_starts_a_mode(rig, monkeypatch):  # noqa: F811
    default_names(rig)
    rig.post("/api/admin/unlock", {"pin": "0000"})
    phone = TestClient(rig.app, client=("192.168.1.60", 4000))
    token = rig.post("/api/trainer/pairing")["url"].rsplit("/t/", 1)[1]
    assert phone.get(f"/t/{token}", follow_redirects=False).status_code == 303
    seen = while_a_call_is_offered(rig, monkeypatch, lambda: phone.post("/api/disco", json={"active": True, "kind": "training"}))
    assert seen.get("library"), "the switch was not at the offers with the library in its hand"
    assert seen["offers"], "the offers' lock is held while the offer waits for the team library"
    assert seen["answer"] == 200
    st = rig.c.get("/api/state").json()
    assert st["disco"]["active"] is True and st["ho_offer"]["phase"] != "offered"         # the mode took the offer back


# ---- AC2, AC3: the guard --------------------------------------------------------------------------------------------------
def locks():
    board, library, shared = Scoreboard(), TeamLibrary.__new__(TeamLibrary), OfferShared()
    library._lock = threading.RLock()
    return types.SimpleNamespace(library=library._lock, board=board.lock, offers=shared.mu, keep=(board, library, shared))


@pytest.mark.parametrize("first, then, said", [
    ("offers", "library", "team library with the offers locked"),
    ("offers", "board", "board with the offers locked"),
    ("board", "library", "team library with the board locked"),
])
def test_431_ac3_the_guard_writes_the_wrong_order_down(team_lock_order, first, then, said):
    x = locks()
    with getattr(x, first), getattr(x, then):
        pass
    seen = list(team_lock_order)
    team_lock_order.clear()              # said here, not by the fixture
    assert len(seen) == 1 and said in seen[0]


def test_431_ac3_the_guard_is_silent_in_the_right_order(team_lock_order):
    x = locks()
    with x.library, x.board, x.offers, x.library, x.board:      # the last two: held already
        pass
    with x.library, x.offers, x.offers:
        pass
    with x.board, x.offers:
        pass
    assert not team_lock_order


def test_431_ac2_the_offers_read_the_teams_without_their_lock(rig, team_lock_order):  # noqa: F811
    """The whole way of a call with nobody else there: the guard names the place, no second thread needed."""
    default_names(rig)
    rig.offers.set_calls(U1)
    tick(rig)
    assert posted(rig) == [U1] and rig.status()["phase"] == "offered"
    seen = sorted(set(team_lock_order))
    team_lock_order.clear()
    assert not seen, "\n".join(seen)
