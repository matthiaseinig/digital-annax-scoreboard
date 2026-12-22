"""#442, finding 11 of the check: "Spiel fortsetzen" brings back the teams of the game, not only its score. Names, short names,
jersey and crest are settings of the clock, so a game in between leaves its own there (stadionuhr/gameteams.py). One test per
source of the change; the saved card wins also over a linked sheet (#442 g2); the team library is never written."""
import hashlib
import json
import time

import pytest
from hd_fakes import png
from ho_fakes import GAME_UUID, PUBLIC_ID, report, snapshot
from ho_relay_fakes import wait_for
from test_horelay_gameinfo_335 import info, team
from test_horelay_restart_anchor import clock_site, fake  # noqa: F401  (fixtures)
from test_practice_save_229 import ok
from test_stored_game_442 import confirmed, offer, play, read, score, start
from test_warmup_420 import TITLE, mono, rink  # noqa: F401  (fixtures)

KEYS = ("name", "short", "color", "jersey", "color_auto")


def crest(r, g, b):
    return png(16, 16, lambda x, y: (r, g, b, 255))


OURS, THEIRS = crest(10, 120, 30), crest(120, 10, 90)


def sides(c):
    """The teams as the panel, the Anzeige and the history show them: all of them read the state. The crest by its picture."""
    s = c.get("/api/state").json()
    out = {"preset": s["preset"]["key"] if isinstance(s["preset"], dict) else s["preset"]}
    for side in ("home", "guest"):
        pic = c.get(s[side]["logo_url"]).content if s[side]["logo_url"] else None
        out[side] = {**{k: s[side][k] for k in KEYS}, "crest": pic and hashlib.sha256(pic).hexdigest()[:16]}
    return out


def upload(c, side, data):
    r = c.post(f"/api/team/{side}/logo", files={"file": ("c.png", data, "image/png")})
    assert r.status_code == 200, r.text


@pytest.fixture
def game(tmp_path):
    """EV Nordstadt against EC Südhafen, 2:1 in HOBBY_2X30, the guest in a colour for this game only, crests set; interrupted by a
    restart. (engine, client, the teams, data folder)."""
    engine, c = start(tmp_path)
    with c:
        ok(c, "/api/preset", {"key": "HOBBY_2X30"})
        ok(c, "/api/team/home", {"name": "EV Nordstadt", "short": "EVN"})
        ok(c, "/api/team/guest", {"name": "EC Südhafen", "short": "ECS"})
        upload(c, "home", OURS)
        ok(c, "/api/team/guest", {"color": "#00aa77", "jersey": "custom"})
        play(c, engine, 2, 1)
        teams = sides(c)
    assert teams["home"]["crest"] and teams["guest"]["crest"] is None and teams["guest"]["jersey"] == "custom"
    engine, c = start(tmp_path)
    with c:
        yield engine, c, teams, tmp_path


def mistaken(c, engine):
    """The other game is played, aborted, and the interrupted one is resumed. The library is not touched by that."""
    confirmed(c, "/api/pregame/begin") if c.get("/api/state").json()["pregame"]["active"] else None
    play(c, engine, 5)
    assert score(read(engine)) == (5, 0)
    ok(c, "/api/game/abort")
    assert offer(c) == (2, 1, False)
    resume(c, engine)


def resume(c, engine):
    library = engine.autosave_path.with_name("teams.json")
    before = library.read_bytes()
    ok(c, "/api/game/restore", {"id": c.get("/api/game/saved").json()["id"]})
    assert (engine.board.home.score, engine.board.guest.score) == (2, 1)
    assert library.read_bytes() == before, "the team library was written"


# ---- one test per source of the change
def test_442_f11_teams_set_by_hand(game):
    engine, c, teams, _ = game
    ok(c, "/api/team/home", {"name": "SC Weststadt", "short": "SCW"})
    ok(c, "/api/team/guest", {"name": "TSV Ostheim", "short": "TSV"})
    upload(c, "home", THEIRS)
    upload(c, "guest", THEIRS)
    assert sides(c)["home"] != teams["home"]
    mistaken(c, engine)
    assert sides(c) == teams


def test_442_f11_another_mode(game):
    """Another mode ends the colour "only for this game"; the mode and that colour come back too."""
    engine, c, teams, _ = game
    ok(c, "/api/preset", {"key": "DEB_SENIOR"})
    now = sides(c)
    assert now["preset"] != teams["preset"]
    ok(c, "/api/team/guest", {"jersey": "home"})
    mistaken(c, engine)
    assert sides(c) == teams


def test_442_f11_a_game_of_the_eisplan(rink):  # noqa: F811
    r = rink(50)
    c, e = r.client, r.e
    r.post("/api/team/home", {"name": "EV Nordstadt", "short": "EVN"})
    r.post("/api/team/guest", {"name": "EC Südhafen", "short": "ECS"})
    upload(c, "home", OURS)
    play(c, e, 2, 1)
    teams = sides(c)
    r.restart(kill=True)
    c, e = r.client, r.e
    r.feed(TITLE)
    assert r.adopt().status_code == 200
    assert sides(c)["home"]["name"] != "EV Nordstadt"
    r.post("/api/pregame/begin")
    play(c, e, 5)
    r.post("/api/game/abort")
    resume(c, e)
    assert sides(c) == teams


def test_442_f11_a_load_that_writes_the_sides_itself(game):
    """As the cup mode does: names and crest straight onto the side, neither in the team library nor in the crest library."""
    engine, c, teams, data = game
    config = c.app.state.config

    def load():
        for side, name in (("home", "Cup Eins"), ("guest", "Cup Zwei")):
            for p in data.glob(f"team-{side}.*"):
                p.unlink()
            (data / f"team-{side}.png").write_bytes(THEIRS)
            config.update("teams", lambda d, s=side, n=name: {**d, s: {"name": n, "short": n[-4:], "jersey": None, "color_custom": True,
                                                                        "logo_v": int(time.time() * 1000) + 1}}, {})
            engine.board.set_team_color(side, "#123456")
    load()
    mistaken(c, engine)
    assert sides(c) == teams
    # and such a game itself comes back with the crest that only its save has
    confirmed(c, "/api/reset", code="game_begun")
    c.request("DELETE", "/api/game/saved", json={"id": c.get("/api/game/saved").json()["id"], "live": False})
    load()
    play(c, engine, 2, 1)
    cup = sides(c)
    confirmed(c, "/api/reset", code="game_begun")
    ok(c, "/api/team/home", {"name": "SC Weststadt"})
    upload(c, "guest", OURS)
    resume(c, engine)
    assert sides(c) == cup and cup["home"]["crest"] == hashlib.sha256(THEIRS).hexdigest()[:16]


# ---- the save
@pytest.mark.parametrize("cut", [True, False])
def test_442_f11_a_team_corrected_during_the_game_is_in_the_save(tmp_path, cut):
    """Nothing but the name changed since the last save, then the power goes: the correction must not be undone."""
    engine, c = start(tmp_path)
    with c:
        play(c, engine, 2, 1, names=("EV Nordstat", "EC Südhafen"))
        ok(c, "/api/team/home", {"name": "EV Nordstadt"})
        engine.autosave()
        if cut:
            engine.autosave_path = None
    engine, c = start(tmp_path)
    with c:
        assert c.get("/api/game/saved").json()["home_name"] == "EV Nordstadt"
        resume(c, engine)
        assert sides(c)["home"]["name"] == "EV Nordstadt"


def rewrite(data, fn):
    p = data / "game.json"
    d = json.loads(p.read_text("utf-8"))
    fn(d)
    p.write_text(json.dumps(d), "utf-8")


def test_442_f11_a_save_of_the_old_version_gives_what_it_has(game):
    """v1.9.7 saved the names and the colours: those come back, the crest stays as it is."""
    engine, c, teams, data = game
    c.__exit__(None, None, None)
    rewrite(data, lambda d: d.pop("teams"))
    engine, c = start(data)
    with c:
        ok(c, "/api/team/home", {"name": "SC Weststadt", "short": "SCW"})
        upload(c, "home", THEIRS)
        resume(c, engine)
        now = sides(c)
        assert [now["home"][k] for k in ("name", "short", "color")] == [teams["home"][k] for k in ("name", "short", "color")]
        assert now["home"]["crest"] == hashlib.sha256(THEIRS).hexdigest()[:16]


@pytest.mark.parametrize("bad", ["no names", "nonsense"])
def test_442_f11_a_save_without_or_with_damaged_teams_still_loads(game, bad):
    engine, c, teams, data = game
    c.__exit__(None, None, None)

    def damage(d):
        if bad == "no names":
            for k in ("teams", "home_name", "home_short", "guest_name", "guest_short"):
                d.pop(k)
        else:
            d["teams"] = {"home": {"name": 7, "short": ["x"], "jersey": "pink", "crest": "../../config"}, "guest": "EC"}
    rewrite(data, damage)
    engine, c = start(data)
    with c:
        resume(c, engine)
        assert sides(c)["home"]["name"] == "EV Nordstadt", "nothing to bring back: it stays"


def test_442_f11_a_crest_that_is_gone_never_leaves_another_teams(game):
    engine, c, teams, data = game
    ok(c, "/api/team/home", {"name": "SC Weststadt"})
    upload(c, "home", THEIRS)
    for p in [*(data / "game-teams").glob("*.png"), *(data / "crests").glob("*")]:
        p.write_bytes(b"cut off") if p.parent.name == "game-teams" else p.unlink()
    resume(c, engine)
    assert sides(c)["home"] == {**teams["home"], "crest": None}


def test_442_f11_only_the_crests_of_saves_are_kept(tmp_path):
    engine, c = start(tmp_path)
    with c:
        play(c, engine, 1)
        for i in range(8):
            upload(c, "home", crest(i, i, i))
            engine.autosave(force=True)
        assert len(list((tmp_path / "game-teams").glob("*.png"))) <= 2, "the one of this save and of the one before it"


def test_442_f11_a_card_that_takes_no_crest_never_costs_the_save_or_the_resume(game, monkeypatch):
    import stadionuhr.gameteams as gt
    engine, c, teams, _ = game

    def full(*a, **kw):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(gt, "atomic_write_bytes", full)
    monkeypatch.setattr(gt.GameTeams, "_put", full)
    resume(c, engine)
    upload(c, "home", THEIRS)
    ok(c, "/api/score", {"team": "home", "delta": 1})
    assert engine.autosave(force=True) and score(read(engine)) == (3, 1)


# ---- a linked sheet
def test_442_g2_the_saved_teams_win_over_a_sheet_linked_since(game):
    """The sheet was linked after the save was made: the resumed game shows its own teams (the saved card wins, #442 g2)."""
    engine, c, teams, _ = game
    ho = c.app.state.ho.client.http
    ho.live[PUBLIC_ID] = snapshot(guid=GAME_UUID)
    ho.games[GAME_UUID] = report()
    r = c.post("/api/ho/game", json={"ref": PUBLIC_ID})
    assert r.status_code == 200, r.text
    sheet = sides(c)
    assert sheet["home"]["name"] == "EV Nordstadt" and sheet["home"]["color"] == "#c8102e" and sheet["home"] != teams["home"]
    ok(c, "/api/team/home", {"name": "SC Weststadt"})
    resume(c, engine)
    assert sides(c) == teams


def test_442_f11_a_correction_in_a_linked_game_comes_back(tmp_path):
    """The sheet says the same as when the game was saved: what the operator corrected in that game stays corrected."""
    engine, c = start(tmp_path)
    with c:
        ho = c.app.state.ho.client.http
        ho.live[PUBLIC_ID] = snapshot(guid=GAME_UUID)
        ho.games[GAME_UUID] = report()
        assert c.post("/api/ho/game", json={"ref": PUBLIC_ID}).status_code == 200
        ok(c, "/api/team/home", {"short": "EVN"})
        ok(c, "/api/pregame/begin", {"override": True})
        play(c, engine, 2, 1)
        teams = sides(c)
    engine, c = start(tmp_path)
    with c:
        assert c.get("/api/state").json()["ho"]["linked"]
        resume(c, engine)
        assert sides(c) == teams and teams["home"]["short"] == "EVN"


def test_442_g2_the_saved_teams_win_over_the_teams_the_relay_sends(clock_site, fake):  # noqa: F811
    site, c = clock_site, clock_site.c
    fake.v2 = fake.v3 = True
    link = site.pair("A")
    site.online("A")
    wait_for(lambda: fake.room(link).version == 3, what="tk.v3")
    play(c, site.engine, 2, 1, names=("EV Nordstadt", "EC Südhafen"))
    site.ok("/api/reset")
    fake.host_game_info(info(1, team("SC Weststadt", "SCW", "#c8102e", "#ffffff"), team("TSV Ostheim", "TSV", "#08255a", "#ffffff")))
    wait_for(lambda: sides(c)["guest"]["name"] == "TSV Ostheim", what="the teams of the sheet")
    site.ok("/api/team/home", {"name": "Verein von Hand"})
    resume(c, site.engine)
    now = sides(c)
    assert (now["home"]["name"], now["guest"]["name"]) == ("EV Nordstadt", "EC Südhafen")


# ---- the value for a dialog of another page (#409)
def test_442_the_question_can_be_read_without_a_409(game):
    engine, c, teams, _ = game
    guard = engine.guard
    s, confirm = guard.question()
    assert (s["home"], s["guest"], s["home_name"]) == (2, 1, "EV Nordstadt")
    assert confirm == c.get("/api/game/saved").json()["confirm"] == f"stored:{s['id']}"
    assert engine.board.is_pristine() and guard.question() == (s, confirm), "reading changes nothing"
    ok(c, "/api/reset", {"confirm": confirm})                    # named with the mode that a dialog of its own asked about
    assert guard.question() == (s, None), "asked already"
    ok(c, "/api/pregame/begin")
    play(c, engine, 1)
    assert guard.question()[1] is None, "a game is on the board"
    ok(c, "/api/game/end")
    ok(c, "/api/reset")
    assert guard.question() == ({**s, "replaced": True}, None), "the answer holds for the game after that too (#442 g3)"
    c.request("DELETE", "/api/game/saved", json={"id": s["id"], "live": False})
    assert guard.question() == (None, None)
