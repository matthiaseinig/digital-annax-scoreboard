"""#475: the way back from 1.9.9 to 1.9.7 (docs/UPDATING.md) with a game of a tournament mode of one period stored. 1.9.7 has no
such modes: it offers the stored game and resumes it as "DEB Standard 3×20" (the drill of 2026-12-22, log 09). 1.9.7 cannot change,
so the version that is left does it: at its shutdown, with a version on the card that has no such modes (the checkout of the way
back is done before the restart), the stored game is set aside (``game.rollback.json``), and 1.9.7 offers nothing it cannot play.
The next start of 1.9.9 or later puts it back: in game.json, or, when 1.9.7 stored a game of its own meanwhile, as the replaced
game."""
import json

import pytest
from fastapi.testclient import TestClient

from stadionuhr import resume
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


class Site:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.start()

    def start(self):
        self.engine = Engine(MockTransport(), Scoreboard())
        self.c = TestClient(create_app(self.engine, self.tmp / "cap", data_dir=self.tmp / "data"), client=("127.0.0.1", 5000))
        self.c.__enter__()

    def stop(self):
        self.c.__exit__(None, None, None)

    def state(self):
        return self.c.get("/api/state").json()


@pytest.fixture
def card(tmp_path, monkeypatch):
    """The VERSION file of the checkout on the card (what starts after the restart)."""
    v = tmp_path / "VERSION-on-card"
    v.write_text("1.9.9\n")
    monkeypatch.setattr(resume, "VERSION_FILE", v)
    return v


@pytest.fixture
def one_site(tmp_path, card):
    s = Site(tmp_path)
    yield s
    s.stop()


def tournament_game(site):
    for path, payload in (("/api/preset", {"key": "CUP_1X20_RUN"}), ("/api/pregame/begin", {}),
                          ("/api/score", {"team": "home", "delta": 1}), ("/api/clock/start", {})):
        site.c.post(path, json=payload).raise_for_status()
    site.c.post("/api/clock/stop").raise_for_status()
    return site.tmp / "data"


def test_475_ac1_the_way_back_to_197_sets_a_stored_tournament_game_aside(one_site, card):
    data = tournament_game(one_site)
    card.write_text("1.9.7\n")                       # git checkout --detach v1.9.7, then the restart
    one_site.stop()
    assert not (data / "game.json").exists()         # 1.9.7 offers nothing
    held = json.loads((data / resume.ROLLBACK).read_text())
    assert held["preset"] == "CUP_1X20_RUN" and held["home"]["score"] == 1
    one_site.start()                                 # (for the fixture's stop)


@pytest.mark.parametrize("on_card", ["1.9.8", "1.9.9", "1.10", "garbage"])
def test_475_ac1_a_version_with_these_modes_or_an_unknown_one_leaves_the_game_where_it_is(one_site, card, on_card):
    data = tournament_game(one_site)
    card.write_text(on_card + "\n")
    one_site.stop()
    assert json.loads((data / "game.json").read_text())["preset"] == "CUP_1X20_RUN"
    assert not (data / resume.ROLLBACK).exists()
    one_site.start()


def test_475_ac1_a_game_of_another_mode_stays_for_197(one_site, card):
    data = one_site.tmp / "data"
    one_site.c.post("/api/pregame/begin").raise_for_status()
    one_site.c.post("/api/score", json={"team": "guest", "delta": 2}).raise_for_status()
    card.write_text("1.9.7\n")
    one_site.stop()
    assert json.loads((data / "game.json").read_text())["guest"]["score"] == 2 and not (data / resume.ROLLBACK).exists()
    one_site.start()


def test_475_ac2_the_next_start_of_this_version_offers_the_tournament_game_again(one_site, card):
    data = tournament_game(one_site)
    card.write_text("1.9.7\n")
    one_site.stop()
    held = (data / resume.ROLLBACK).read_bytes()
    card.write_text("1.9.9\n")                       # forward again (1.9.7 ran meanwhile and stored nothing)
    one_site.start()
    assert (data / "game.json").read_bytes() == held and not (data / resume.ROLLBACK).exists()
    g = one_site.c.get("/api/game/saved").json()
    assert (g["preset"], g["home"]) == ("CUP_1X20_RUN", 1)
    assert one_site.c.post("/api/game/restore", json={}).status_code == 200
    s = one_site.state()
    assert s["preset"] == "CUP_1X20_RUN" and s["home"]["score"] == 1


def test_475_ac2_a_game_197_stored_meanwhile_stays_and_the_tournament_game_is_the_replaced_one(one_site, card):
    data = tournament_game(one_site)
    card.write_text("1.9.7\n")
    one_site.stop()
    held = (data / resume.ROLLBACK).read_bytes()
    other = {**json.loads(held), "preset": "DEB_SENIOR", "saved_at": json.loads(held)["saved_at"] + 60}
    other.pop("game_no", None)                       # 1.9.7 writes no number
    other["home"] = {**other["home"], "score": 6}
    (data / "game.json").write_text(json.dumps(other))
    one_site.start()
    assert json.loads((data / "game.json").read_text())["home"]["score"] == 6
    assert (data / "game.replaced.json").read_bytes() == held and not (data / resume.ROLLBACK).exists()


def test_475_ac2_a_held_game_with_no_free_place_stays_held(one_site, card):
    data = tournament_game(one_site)
    card.write_text("1.9.7\n")
    one_site.stop()
    held = (data / resume.ROLLBACK).read_bytes()
    (data / "game.json").write_bytes(held.replace(b'"CUP_1X20_RUN"', b'"DEB_SENIOR"'))
    (data / "game.replaced.json").write_bytes(held.replace(b'"CUP_1X20_RUN"', b'"DEB_U15"'))
    one_site.start()
    assert (data / resume.ROLLBACK).read_bytes() == held        # nothing is overwritten, nothing deleted


def game_of_197(held: bytes, home: int = 6) -> dict:
    """The game 1.9.7 stored while the tournament game was set aside: another mode, no game number (1.9.7 writes none), saved later."""
    d = json.loads(held)
    other = {**d, "preset": "DEB_SENIOR", "saved_at": d["saved_at"] + 60, "home": {**d["home"], "score": home}}
    other.pop("game_no", None)
    return other


def test_475_ac2_a_stale_replaced_game_does_not_keep_the_tournament_game_held(one_site, card):
    """A replaced game older than 4 hours is never offered any more: it is no place taken. It goes to the discarded copy (as the
    engine's own look at stale saves does), and the tournament game takes its place, so the next way back can set it aside again."""
    from stadionuhr.engine import boot_id
    data = tournament_game(one_site)
    card.write_text("1.9.7\n")
    one_site.stop()
    held = (data / resume.ROLLBACK).read_bytes()
    (data / "game.json").write_text(json.dumps(game_of_197(held)))
    old = {**game_of_197(held, home=4), "preset": "DEB_U15"}
    (data / "game.replaced.json").write_text(json.dumps(old))
    (data / "game.ages.json").write_text(json.dumps({Engine.save_id(old): {"boot": boot_id(), "mono": 0.0, "s": 5 * 3600.0}}))
    one_site.start()
    assert (data / "game.replaced.json").read_bytes() == held and not (data / resume.ROLLBACK).exists()
    assert json.loads((data / "game.discarded.json").read_text())["preset"] == "DEB_U15"
    assert json.loads((data / "game.json").read_text())["home"]["score"] == 6
