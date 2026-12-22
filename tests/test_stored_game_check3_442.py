"""#442, the findings of the third independent check of PR #453 (h1 to h6), each pinned where it was found.

h1: in Eisdisco, Freier Lauf, Eiskunstlauf and Training an action that begins a game over a waiting stored game asks the normal
    stored-game question (the one "Spiel beginnen" asks elsewhere, once); the stored game never leaves the card unasked, and
    GameGuard.question(), the card and the routes agree.
h2: after a restart, what the relay learnt while the stored game was not on the board (the host's next game, its game-info) is no
    proof that the sheet is that game's: "Spiel fortsetzen" keeps it apart then, and what was learnt while it was on the board
    survives the restart.
h3: a resumed game held apart is linked again when the host's tk.v3 game-info names the host game its entries went to before.
h4: the next game after a game held apart shows the sheet's teams again.
h5: a remote command that meets the question gets an ack with the code, also in a mode.
h6: two stale saves at once: the discarded copy keeps the game with more played in it."""
import json
import logging
import time

import pytest
from ho_relay_fakes import wait_for
from test_horelay_gameinfo_335 import info, team
from test_horelay_restart_anchor import QUIET_S, clock_site, fake, synced  # noqa: F401  (fixtures)
from test_practice_save_229 import ok
from test_stored_game_442 import offer, play, read, score, start, stored  # noqa: F401  (a fixture)
from test_stored_game_recheck_442 import (
    GAME_A,
    GAME_B,
    GAME_C,
    Mono,
    board_teams,
    booted,
    frames,
    host_next_game,
    interrupted_a,
)

from stadionuhr.engine import SAVED_MAX_AGE_S
from stadionuhr.horelay.outbox import number_of
from stadionuhr.remote.commands import CommandError, Dispatcher, Session

A_T = (team("EV Nordstadt", "EVN", "#c8102e", "#ffffff"), team("EC Suedhafen", "ECS", "#08255a", "#ffffff"))
B_T = (team("SC Weststadt", "SCW", "#00aa00", "#ffffff"), team("TSV Ostheim", "TSV", "#aa00aa", "#ffffff"))
C_T = (team("ERC Suedstadt", "ERC", "#0000aa", "#ffffff"), team("HC Nordheim", "HCN", "#aaaa00", "#ffffff"))
KINDS = ["disco", "free", "figure", "training"]


def code(r) -> str | None:
    d = r.json().get("detail") if r.status_code == 409 else None
    return d.get("code") if isinstance(d, dict) else None


# ---- h1: a mode and a waiting stored game ----------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("path,body", [("/api/pregame/begin", {}), ("/api/period", {"value": 2}), ("/api/period/next", {}),
                                       ("/api/period/end", {}), ("/api/intermission", {"minutes": 5}),
                                       ("/api/clock", {"seconds": 100})])
def test_442_h1_in_a_mode_an_action_of_the_game_asks_the_stored_game_question(stored, kind, path, body):  # noqa: F811
    engine, c, _no, _ = stored
    ok(c, "/api/disco", {"active": True, "kind": kind})
    game, confirm = engine.guard.question()
    assert (game["home"], game["guest"]) == (2, 1) and confirm is not None, "the mode asks like any other way into a game"
    assert c.get("/api/game/saved").json()["confirm"] == confirm, "the card and the question agree"
    r = c.post(path, json=body)
    assert r.status_code == 409 and code(r) == "stored_game", (path, r.status_code, r.text[:200])
    assert r.json()["detail"]["confirm"] == confirm, "the route asks what the card says"
    assert engine.board.is_pristine(), "unanswered: the board's game did not begin"
    o = engine.offered()
    assert (o.game["home"]["score"], o.game["guest"]["score"], o.at_stake) == (2, 1, True), "still offered and asked about"
    ok(c, path, {**body, "confirm": confirm})
    engine.autosave(force=True)
    kept = [score(read(engine, n)) for n in ("game.json", "game.replaced.json")]
    assert (2, 1) in kept, f"answered: the stored game stays on the card ({kept})"
    assert engine.guard.question()[1] is None, "asked once"


@pytest.mark.parametrize("kind", KINDS)
def test_442_h1_in_a_mode_the_way_to_a_game_is_never_blocked(stored, kind):  # noqa: F811
    """The checker's #433 case: in a mode, "Spiel beginnen" over the stored game asks and then begins (no plain refusal)."""
    engine, c, _no, _ = stored
    ok(c, "/api/disco", {"active": True, "kind": kind})
    r = c.post("/api/pregame/begin", json={})
    assert code(r) == "stored_game", r.text[:200]
    ok(c, "/api/pregame/begin", {"confirm": r.json()["detail"]["confirm"]})
    assert not engine.board.pregame_active
    assert offer(c) is not None


def test_442_h1_with_nothing_stored_a_mode_asks_nothing(tmp_path):
    engine, c = start(tmp_path)
    with c:
        ok(c, "/api/disco", {"active": True, "kind": "free"})
        assert engine.guard.question() == (None, None)
        for path, body in (("/api/period", {"value": 2}), ("/api/clock", {"seconds": 100}), ("/api/pregame/begin", {})):
            assert c.post(path, json=body).status_code == 200, path


# ---- h5: the remote command meets the question -------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["disco", "training"])
def test_442_h5_a_remote_command_in_a_mode_gets_an_ack_with_the_question(stored, kind):  # noqa: F811
    engine, c, _no, _ = stored
    ok(c, "/api/disco", {"active": True, "kind": kind})
    disp = Dispatcher(engine)
    with pytest.raises(CommandError) as err:
        disp.run("set_clock", {"seconds": 100})
    assert err.value.code == "stored_game" and err.value.confirm, "the remote gets the guard's question"
    sent: list[str] = []
    s = Session(engine, disp, "tok", sent.append, lambda: None)
    s.on_message(json.dumps({"type": "auth", "token": "tok"}))
    for cmd, args in (("set_clock", {"seconds": 100}), ("stop", {"at_game_time": "05:00"})):
        n = len(sent)
        s.on_message(json.dumps({"type": "cmd", "id": cmd, "cmd": cmd, "args": args}))
        acks = [m for m in map(json.loads, sent[n:]) if m.get("type") == "ack"]
        assert acks and acks[0]["ok"] is False and acks[0]["code"] == "stored_game" and acks[0]["confirm"], (cmd, acks)
    s.on_message(json.dumps({"type": "cmd", "id": "y", "cmd": "set_clock", "args": {"seconds": 100, "confirm": err.value.confirm}}))
    assert next(m for m in map(json.loads, sent) if m.get("id") == "y")["ok"] is True


# ---- h6: two stale saves at once ------------------------------------------------------------------------------------------------
def test_442_h6_two_stale_saves_the_copy_keeps_the_game_with_more_played(tmp_path, caplog):
    mono = Mono()
    engine, c = start(tmp_path)
    booted(engine, mono, "b1")
    with c:
        play(c, engine, 2, 1, clock=450.0)                        # A: 2:1, half a period played
    engine, c = start(tmp_path)
    booted(engine, mono, "b1")
    with c:
        r = c.post("/api/pregame/begin", json={})
        ok(c, "/api/pregame/begin", {"confirm": r.json()["detail"]["confirm"]})
        ok(c, "/api/clock/start")
        ok(c, "/api/clock/stop")
        ok(c, "/api/score", {"team": "guest", "value": 4})       # B: 0:4, a few seconds played
        engine.autosave(force=True)
        ok(c, "/api/reset", {"confirm": c.get("/api/state").json()["game_token"]})
        assert score(read(engine, "game.replaced.json")) == (2, 1) and score(read(engine)) == (0, 4)
        mono.t += SAVED_MAX_AGE_S + 60
        with caplog.at_level(logging.WARNING, logger="stadionuhr.engine"):
            assert c.get("/api/game/saved").status_code == 404
        assert read(engine) is None and read(engine, "game.replaced.json") is None
        assert score(read(engine, "game.discarded.json")) == (2, 1), "the game with more played in it is the way back"
        assert any("0:4" in m for m in caplog.messages), f"the other one is not lost silently: {caplog.messages}"


# ---- h2: what was learnt while the stored game was not on the board ------------------------------------------------------------
def a_live_then_restart(site, fake, v3=True):  # noqa: F811
    """Game A live on its own sheet (host live, tk.v3 game-info of A), 2:1, all taken; the clock restarts with A stored."""
    fake.v2, fake.v3 = True, v3
    link = site.pair("A")
    site.online("A")
    wait_for(lambda: fake.room(link).version == (3 if v3 else 2), what="the link's version")
    host_next_game(site, fake, "live", link)
    if v3:
        fake.host_game_info(info(1, *A_T, game=GAME_A))
        wait_for(lambda: board_teams(site.c)[0] == "EV Nordstadt", what="teams A")
    no_a = play(site.c, site.engine, 2, 1)
    ok(site.c, "/api/clock/start")
    ok(site.c, "/api/clock/stop")
    ok(site.c, "/api/clock", {"seconds": 450.0})
    site.engine.autosave(force=True)
    relay = site.fields.relay("A")
    wait_for(lambda: relay.status()["pending"] == 0, what="A's entries taken")
    site.restart()
    site.online("A")
    synced(site, "A")
    return link, no_a


def built_after(m, rev0) -> bool:
    """A frame of the resumed game: an entry, or an anchor or clock-info built after the resume (its rev is above the one of
    that moment). One built before it (the idle board's, the pacer holds frames back up to half a second) is not."""
    if m.get("t") == "anchor":
        return m["anchor"]["rev"] > rev0
    if m.get("t") == "clock-info":
        return m["rev"] > rev0
    return m.get("t") == "entry"


def resume_and_play(site, fake, link, end=False):  # noqa: F811
    card = site.c.get("/api/game/saved").json()
    before = len(fake.room(link).pi_frames)
    site.ok("/api/game/restore", {"id": card["id"]})
    relay = site.fields.relay("A")
    apart, rev0 = relay.status()["apart"], relay.outbox.get("rev")
    if end:
        site.ok("/api/game/end")
    else:
        site.ok("/api/clock/start")
        time.sleep(0.3)
        site.ok("/api/period/end")
        site.ok("/api/score", {"team": "home", "delta": 1})
    site.engine.autosave(force=True)
    time.sleep(QUIET_S * 2)
    return apart, [m for m in frames(fake, link, before) if built_after(m, rev0)]


@pytest.mark.parametrize("end", [False, True])
def test_442_h2_after_a_restart_the_next_sheet_is_not_the_stored_games(clock_site, fake, end):  # noqa: F811
    """The checker's P5 and P5b: the scorer closes A's sheet and opens C while the clock is restarted, then A is resumed."""
    site = clock_site
    link, _no_a = a_live_then_restart(site, fake)
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "preparation", link)            # the scorer opens game C
    fake.host_game_info(info(2, *C_T, game=GAME_C))
    wait_for(lambda: site.fields.relay("A")._info_game == GAME_C, what="game-info C")
    time.sleep(QUIET_S)
    apart, sent = resume_and_play(site, fake, link, end)
    assert apart is True and sent == [], f"A's clock and entries go to C's sheet: {sent[:4]}"


def test_442_h2_without_game_info_the_host_s_next_game_after_a_restart_is_no_proof(clock_site, fake):  # noqa: F811
    """A v2 host (modes only): the host opened its next game while the board was idle after the restart."""
    site = clock_site
    link, _no_a = a_live_then_restart(site, fake, v3=False)
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "preparation", link)
    time.sleep(QUIET_S)
    apart, sent = resume_and_play(site, fake, link)
    assert apart is True and sent == [], f"A's clock and entries go to the host's next game: {sent[:4]}"


@pytest.mark.parametrize("v3", [True, False])
def test_442_h2_after_a_restart_with_its_own_sheet_the_resumed_game_sends(clock_site, fake, v3):  # noqa: F811
    """Nothing changed on the host while the clock restarted: A's own sheet, linked as before."""
    site = clock_site
    link, _no_a = a_live_then_restart(site, fake, v3=v3)
    time.sleep(QUIET_S)
    before = len(fake.room(link).pi_frames)
    apart, _sent = resume_and_play(site, fake, link)
    assert apart is False
    wait_for(lambda: any(m.get("t") == "entry" and m["type"] == "period.end" for m in frames(fake, link, before)),
             what="the resumed game's period end on its own sheet")


def test_442_h2_a_game_held_apart_stays_apart_across_a_restart(clock_site, fake):  # noqa: F811
    """The checker's P3 (only tk.v3 game-info, no host mode): A resumed apart, the power goes, A resumed again."""
    site, c = clock_site, clock_site.c
    link, no_a, _gs = interrupted_a(site, fake)
    relay = site.fields.relay("A")
    fake.host_game_info(info(2, *B_T, game=GAME_B))
    wait_for(lambda: board_teams(c)[0] == "SC Weststadt", what="teams B")
    play(c, site.engine, 3, 0, clock=900.0)
    site.ok("/api/game/end")
    site.engine.autosave(force=True)
    fake.host_game_info(info(3, *C_T, game=GAME_C))
    wait_for(lambda: board_teams(c)[0] == "ERC Suedstadt", what="teams C")
    site.ok("/api/reset")
    card = c.get("/api/game/saved").json()
    synced(site, "A")
    time.sleep(QUIET_S)
    site.ok("/api/game/restore", {"id": card["id"]})
    assert relay.status()["apart"] is True
    site.ok("/api/clock/start")
    time.sleep(0.3)
    site.ok("/api/clock/stop")
    site.engine.autosave(force=True)
    site.restart()
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    relay = site.fields.relay("A")
    card = c.get("/api/game/saved").json()
    before = len(fake.room(link).pi_frames)
    site.ok("/api/game/restore", {"id": card["id"]})
    assert relay.status()["apart"] is True
    rev0 = relay.outbox.get("rev")
    site.ok("/api/clock/start")
    time.sleep(0.3)
    site.ok("/api/period/end")
    time.sleep(QUIET_S * 2)
    sent = [m for m in frames(fake, link, before) if built_after(m, rev0)
            and (m.get("t") != "entry" or number_of(relay.outbox.entry(m["id"]) or {}) in (no_a, None))]
    assert sent == [], f"after a restart A goes to C's sheet: {sent[:4]}"


# ---- h3, h4: the end of the apart state ------------------------------------------------------------------------------------------
def a_apart_with_modes(site, fake):  # noqa: F811
    c = site.c
    link, no_a, _gs = interrupted_a(site, fake)
    host_next_game(site, fake, "preparation", link)
    fake.host_game_info(info(2, *B_T, game=GAME_B))
    wait_for(lambda: board_teams(c)[0] == "SC Weststadt", what="teams B")
    play(c, site.engine, 3, 0, clock=900.0)
    host_next_game(site, fake, "live", link)
    site.ok("/api/game/end")
    site.engine.autosave(force=True)
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "preparation", link)
    fake.host_game_info(info(3, *C_T, game=GAME_C))
    wait_for(lambda: board_teams(c)[0] == "ERC Suedstadt", what="teams C")
    site.ok("/api/reset")
    card = c.get("/api/game/saved").json()
    synced(site, "A")
    time.sleep(QUIET_S)
    site.ok("/api/game/restore", {"id": card["id"]})
    assert site.fields.relay("A").status()["apart"] is True
    return link, no_a


@pytest.mark.parametrize("restart", [False, True])
def test_442_h3_the_scorer_reopens_a_s_sheet_and_a_is_linked_again(clock_site, fake, restart):  # noqa: F811
    """The checker's P2: the tablet names A's host game again (game-info of A): A's own sheet, the chip clears, A sends."""
    site = clock_site
    link, _no_a = a_apart_with_modes(site, fake)
    if restart:
        site.ok("/api/clock/start")
        time.sleep(0.2)
        site.ok("/api/clock/stop")
        site.engine.autosave(force=True)
        site.restart()
        site.online("A")
        synced(site, "A")
        site.ok("/api/game/restore", {"id": site.c.get("/api/game/saved").json()["id"]})
    relay = site.fields.relay("A")
    assert relay.status()["apart"] is True
    host_next_game(site, fake, "live", link)
    fake.host_game_info(info(5, *A_T, game=GAME_A))
    wait_for(lambda: relay.status()["apart"] is False, what="A linked again")
    before = len(fake.room(link).pi_frames)
    site.ok("/api/clock/start")
    time.sleep(0.3)
    site.ok("/api/clock/stop")
    site.ok("/api/score", {"team": "home", "delta": 1})
    wait_for(lambda: any(m.get("t") == "entry" and m["type"] == "goal.mark" for m in frames(fake, link, before)),
             what="A's goal on its own sheet")
    assert any(m.get("t") == "anchor" for m in frames(fake, link, before))


def test_442_h3_a_game_info_of_another_game_keeps_it_apart(clock_site, fake):  # noqa: F811
    site = clock_site
    a_apart_with_modes(site, fake)
    fake.host_game_info(info(5, *B_T, game=GAME_B))
    time.sleep(QUIET_S)
    assert site.fields.relay("A").status()["apart"] is True


def test_442_h4_after_a_game_held_apart_the_next_game_shows_the_sheet_s_teams(clock_site, fake):  # noqa: F811
    """The checker's P2b: the operator begins the next game, the sheet (C) holds it."""
    site, c = clock_site, clock_site.c
    a_apart_with_modes(site, fake)
    assert board_teams(c)[:2] == ("EV Nordstadt", "EC Suedhafen")
    ok(c, "/api/reset", {"confirm": c.get("/api/state").json()["game_token"]})
    ok(c, "/api/pregame/begin")
    assert site.fields.relay("A").status()["apart"] is False
    wait_for(lambda: board_teams(c)[:2] == ("ERC Suedstadt", "HC Nordheim"), what="the sheet's teams for the next game")
