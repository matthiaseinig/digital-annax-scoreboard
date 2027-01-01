"""#442, the findings of the second independent check of PR #453 (g1 to g5), each pinned where it was found.

g1: a mode picked for a 0:0 game whose clock ran holds the anchor like "Neues Spiel" (the mode put a fresh clock in before its reset).
g2: "Vorheriges Spiel fortsetzen" with a linked scoresheet of another game: the saved card's teams win, and nothing of the resumed
    game goes to that sheet; the panel says so. With its own sheet the frames are the ones of before.
g3: a stored game is asked about once (Eisdisco over a game in progress excepted: test_442_ac2_no_anchor_...); the answer "new
    game" holds for good (the game stays on the card without a question), and the age limit runs also without a synchronised
    clock.
g4: in a practice nothing asks; in Eisdisco an action of the game asks as anywhere else (the third check, h1 in
    test_stored_game_check3_442.py): GameGuard.question(), the card and the routes agree.
g5: the route list sees bound methods of holders, lambdas over them and the board as a default argument."""
import datetime
import json
import time

import pytest
from ho_relay_fakes import wait_for
from test_horelay_gameinfo_335 import info, team
from test_horelay_restart_anchor import (  # noqa: F401  (fixtures)
    QUIET_S,
    anchors,
    clock_site,
    fake,
    mid_period,
    site,
    synced,
)
from test_practice_save_229 import ok
from test_stored_game_442 import offer, play, read, score, start, stored  # noqa: F401  (a fixture)

from stadionuhr.engine import SAVED_MAX_AGE_S
from stadionuhr.horelay.clockfeed import STOPPED_TOLERANCE_MS, read_clock
from stadionuhr.horelay.outbox import number_of
from stadionuhr.wallclock import TZ, WallClock


def held(engine) -> bool:
    return engine.guard.on_offer.__self__.held()


# ---- g1: a mode picked for a 0:0 game whose clock ran ---------------------------------------------------------------------
def begun_and_ran(c, engine):
    ok(c, "/api/pregame/begin")
    ok(c, "/api/clock/start")
    time.sleep(0.05)
    ok(c, "/api/clock/stop")
    engine.autosave(force=True)


@pytest.mark.parametrize("path,body", [("/api/preset", {"key": "DEB_SENIOR"}), ("/api/reset", {})])
def test_442_g1_a_mode_for_a_0_0_game_whose_clock_ran_holds_the_anchor(tmp_path, path, body):
    engine, c = start(tmp_path)
    c.answers = True
    with c:
        begun_and_ran(c, engine)
        assert not held(engine)
        ok(c, path, body)
        engine.autosave(force=True)
        o = engine.offered()
        assert o is not None and (o.game["home"]["score"], o.game["guest"]["score"]) == (0, 0) and engine.board.pregame_active
        assert held(engine), "a game is offered and the board shows another one: no anchor of it"


def taken(fake, link, gs) -> bool:
    """The last anchor the Pi sent is the one the relay holds, at ``gs``: nothing of it is left to send again."""
    sent, held_by_relay = anchors(fake, link), fake.room(link).anchor
    return bool(sent) and held_by_relay is not None and held_by_relay["rev"] == sent[-1]["rev"] and held_by_relay["gsMs"] == gs


@pytest.mark.parametrize("how", ["preset", "reset", "preset_after_goal"])
def test_442_g1_no_anchor_of_the_fresh_board_after_a_mode_reaches_the_sheet(site, fake, how):  # noqa: F811
    link = site.pair("A")
    site.online("A")
    gs = mid_period(site)
    if how == "preset_after_goal":
        site.ok("/api/score", {"team": "home", "delta": 1})
    # the relay took the last anchor sent, and it is the real time: one it refused (anchor-time after a stall) or dropped
    # (rate) goes again with the next rev, and that re-send of the real time must not land after the count below (#522)
    wait_for(lambda: taken(fake, link, gs), what="mid-period anchor taken by the relay")
    synced(site, "A")
    time.sleep(QUIET_S)
    before = len(anchors(fake, link))
    r = site.c.post("/api/preset", json={"key": "FRIENDLY"}) if how.startswith("preset") else site.c.post("/api/reset", json={})
    assert r.status_code == 200, r.text
    time.sleep(QUIET_S * 2)
    assert site.c.get("/api/game/saved").json()["clock"] == "07:30"
    assert anchors(fake, link)[before:] == [], "an anchor of the fresh board went to the scoresheet"
    assert fake.room(link).anchor["gsMs"] == gs


# ---- g4: a practice asks nothing, Eisdisco asks as anywhere else ---------------------------------------------------------
def code(r) -> str | None:
    d = r.json().get("detail") if r.status_code == 409 else None
    return d.get("code") if isinstance(d, dict) else None


def test_442_g4_in_a_practice_the_question_the_card_and_the_routes_agree(stored):  # noqa: F811
    engine, c, _no, _ = stored
    assert engine.guard.question()[1] is not None
    ok(c, "/api/practice/start")
    game, confirm = engine.guard.question()
    assert (game["home"], game["guest"], confirm) == (2, 1, None), "a practice is never asked about"
    assert c.get("/api/game/saved").json()["confirm"] is None
    for path in ("/api/pregame/start", "/api/pregame/begin", "/api/clock/start"):
        assert c.post(path, json={}).status_code == 200, path
    ok(c, "/api/clock/stop")
    ok(c, "/api/ho/test/end")                                   # the practice is over: the game is asked about again
    assert engine.guard.question()[1] is not None and c.get("/api/game/saved").json()["confirm"] is not None
    assert code(c.post("/api/pregame/begin", json={})) == "stored_game"


@pytest.mark.parametrize("kind", ["disco", "free"])
def test_442_g4_in_eisdisco_the_question_the_card_and_the_routes_agree(stored, kind):  # noqa: F811
    """Eisdisco starts no game by itself, but an action of the game in it does: it asks what the card says (owner decision on
    the third check: the plain refusal of before left an operator unable to begin a game there)."""
    engine, c, _no, _ = stored
    ok(c, "/api/disco", {"active": True, "kind": kind})
    game, confirm = engine.guard.question()
    assert (game["home"], game["guest"]) == (2, 1) and confirm is not None
    assert c.get("/api/game/saved").json()["confirm"] == confirm
    r = c.post("/api/clock/start", json={})
    assert r.status_code == 409 and code(r) is None, "the clock's start is refused by the mode itself"
    r = c.post("/api/period/next", json={})
    assert code(r) == "stored_game" and r.json()["detail"]["confirm"] == confirm
    assert engine.board.is_pristine()
    ok(c, "/api/disco", {"active": False})
    assert engine.guard.question()[1] == confirm
    assert code(c.post("/api/pregame/begin", json={})) == "stored_game"


# ---- g3: asked about once; the age limit without a synchronised clock ----------------------------------------------------
class Operator:
    """The panel's question logic (start.js askReset, core.js answering a 409), counting every question it meets."""

    def __init__(self, data):
        self.data, self.q = data, []
        self.up()

    def up(self):
        self.engine, self.c = start(self.data)
        self.c.__enter__()

    def restart(self):
        self.c.__exit__(None, None, None)
        self.up()

    def st(self):
        return self.c.get("/api/state").json()

    def send(self, path, body=None):
        body = dict(body or {})
        for _ in range(4):
            r = self.c.post(path, json=body)
            d = r.json().get("detail") if r.status_code == 409 else None
            if isinstance(d, dict) and d.get("confirm") and d.get("code") in ("stored_game", "game_begun"):
                g = d["game"]
                self.q.append(("SERVER " + d["code"], f'{g["home"]}:{g["guest"]}'))
                body["confirm"] = ",".join(x for x in (body.get("confirm"), d["confirm"]) if x)
                continue
            assert r.status_code < 400, (path, r.status_code, r.text[:300])
            return r

    def ask_reset(self, path, body):
        st, body = self.st(), dict(body)
        cd = st["pregame"]["countdown"]["state"] if st["pregame"].get("active") else None
        if not ((st.get("pristine") and (not cd or cd == "ready")) or (st["phase"] == "final" and st.get("final_reason") == "end_game")):
            self.q.append(("PANEL", f'{st["home"]["score"]}:{st["guest"]["score"]}'))
            if st.get("game_token"):
                body["confirm"] = st["game_token"]
        return self.send(path, body)

    def save(self):
        self.engine.autosave(force=True)

    def game(self, preset, home, guest, end):
        self.ask_reset("/api/preset", {"key": preset})
        self.send("/api/pregame/start")
        self.save()
        for path in ("/api/pregame/begin", "/api/clock/start", "/api/clock/stop"):
            self.send(path)
        self.save()
        self.send("/api/score", {"team": "home", "value": home})
        self.send("/api/score", {"team": "guest", "value": guest})
        self.save()
        self.send("/api/period", {"value": self.st()["periods"]})
        self.send("/api/clock", {"seconds": 0.05})
        if end == "end_game":
            self.send("/api/game/end")
        elif end == "horn":
            self.send("/api/period/end")
        elif end == "shootout":
            self.send("/api/period/end")
            self.send("/api/game/shootout")
            self.send("/api/shootout/attempt", {"team": "home", "scored": True})
            self.send("/api/shootout/finish", {"winner": "home"})
        elif end == "overtime":
            self.send("/api/period/end")
            self.send("/api/game/overtime", {"minutes": 5})
            self.send("/api/clock/start")
            self.send("/api/score", {"team": "home", "delta": 1})
        self.save()

    def mode(self, kind):
        self.ask_reset("/api/disco", {"active": True, "kind": kind})
        self.send("/api/disco", {"active": False})


# what main (e3a05e07) asks in that evening, counted by the same Operator (the checker's evening.py)
EVENING_ON_MAIN = {False: 3, True: 3}


@pytest.mark.parametrize("tie", [False, True])
def test_442_g3_an_evening_asks_as_often_as_main(tmp_path, tie):
    o = Operator(tmp_path)
    o.game("HOBBY_2X30", 2, 2 if tie else 1, "horn")      # a tie at the horn in a mode with an overtime is not over
    o.mode("disco")
    o.game("DEB_SENIOR", 4, 1, "end_game")
    o.mode("free")
    o.game("FRIENDLY", 2, 2, "shootout")
    o.game("DEB_SENIOR", 3, 3, "overtime")
    o.restart()
    o.game("DEB_U15", 1, 0, "horn")
    o.mode("disco")
    o.game("FRIENDLY_SHORT", 5, 0, "end_game")
    o.ask_reset("/api/reset", {})
    # the tie is asked about once: by the Eisdisco's question; "Eisdisco" over it was the answer, as on main
    assert [x for x in o.q if x[0] == "SERVER stored_game"] == [], o.q
    assert len(o.q) == EVENING_ON_MAIN[tie], o.q
    o.c.__exit__(None, None, None)


def test_442_g3_the_answer_holds_across_restarts_and_days_without_a_synchronised_clock(tmp_path):
    """The checker's p_nosync: a clock that is never synchronised, a restart and a game every day."""
    days = [0]

    def unsynced(engine):
        engine.wallclock = WallClock(now=lambda: datetime.datetime.now(TZ) + datetime.timedelta(days=days[0]),
                                     synced=lambda: False, ttl=0)
    o = Operator(tmp_path)
    unsynced(o.engine)
    o.game("DEB_SENIOR", 2, 1, "none")
    o.restart()
    unsynced(o.engine)
    asked = {}
    for day in range(1, 6):
        days[0], o.q = day, []
        o.send("/api/pregame/begin")
        o.send("/api/clock/start")
        o.send("/api/clock/stop")
        o.send("/api/score", {"team": "home", "value": day})
        o.send("/api/game/end")
        o.save()
        o.send("/api/reset")
        asked[day] = [x for x in o.q if x[0] == "SERVER stored_game"]
        o.restart()
        unsynced(o.engine)
    assert asked == {1: [("SERVER stored_game", "2:1")], 2: [], 3: [], 4: [], 5: []}
    card = o.c.get("/api/game/saved").json()
    assert (card["home"], card["guest"], card["replaced"], card["confirm"]) == (2, 1, True, None), "still there, unasked"
    o.c.__exit__(None, None, None)


class Mono:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def booted(engine, mono, boot):
    engine.wallclock = WallClock(synced=lambda: False, ttl=0)
    engine.monotonic, engine.boot_id = mono, boot


def test_442_g3_the_age_limit_runs_without_a_synchronised_clock(tmp_path):
    mono = Mono()
    engine, c = start(tmp_path)
    booted(engine, mono, "boot-1")
    with c:
        play(c, engine, 2, 1)
    engine, c = start(tmp_path)                            # a restart of the service: the same boot
    booted(engine, mono, "boot-1")
    with c:
        mono.t += SAVED_MAX_AGE_S - 60
        assert offer(c) == (2, 1, False) and engine.guard.question()[1] is not None
        mono.t += 120
        assert offer(c) is None and engine.offered() is None
        assert engine.guard.question() == (None, None)
        assert score(read(engine, "game.discarded.json")) == (2, 1), "the way back by hand"


def test_442_g3_the_age_carries_across_a_power_cut(tmp_path):
    """The time the clock was off is not known: it counts as nothing, what was counted before it stays."""
    mono = Mono()
    engine, c = start(tmp_path)
    booted(engine, mono, "boot-1")
    with c:
        play(c, engine, 2, 1)
    engine, c = start(tmp_path)
    booted(engine, mono, "boot-1")
    with c:
        mono.t += 3 * 3600
        assert offer(c) == (2, 1, False)                   # looked at: three hours counted
    mono.t = 5.0                                           # the power went: another boot, its clock starts again
    engine, c = start(tmp_path)
    booted(engine, mono, "boot-2")
    with c:
        assert offer(c) == (2, 1, False)
        mono.t += 3600 - 60
        assert offer(c) == (2, 1, False)
        mono.t += 120
        assert offer(c) is None


def test_442_g3_a_save_never_looked_at_before_the_power_cut_counts_from_the_first_look(tmp_path):
    mono = Mono()
    engine, c = start(tmp_path)
    booted(engine, mono, "boot-1")
    with c:
        play(c, engine, 2, 1)
    mono.t = 5.0
    engine, c = start(tmp_path)
    booted(engine, mono, "boot-2")
    with c:
        assert offer(c) == (2, 1, False)
        mono.t += SAVED_MAX_AGE_S - 60
        assert offer(c) == (2, 1, False), "a game interrupted by the power cut stays offered after it"
        mono.t += 120
        assert offer(c) is None


# ---- g2: "Vorheriges Spiel fortsetzen" and a linked scoresheet of another game ----------------------------------------------
GAME_A, GAME_B, GAME_C = (f"{x * 8}-0000-4000-8000-00000000000{x}" for x in "abc")


def board_teams(c):
    s = c.get("/api/state").json()
    return s["home"]["name"], s["guest"]["name"], s["home"]["score"], s["guest"]["score"]


def frames(fake, link, since=0):  # noqa: F811
    return [json.loads(f) for f in fake.room(link).pi_frames[since:]]


def host_next_game(site, fake, mode, link):  # noqa: F811
    fake.host_mode(mode, link)
    wait_for(lambda: site.fields.relay("A").outbox.get("host_mode") == mode, what=f"host mode {mode}")


def none_queued(fake, link, relay) -> bool:  # noqa: F811
    """Every anchor revision given out is on the relay: none is left in the paced send queue (#587)."""
    taken_ = fake.room(link).anchor
    return taken_ is not None and taken_["rev"] == relay.outbox.get("rev")


def holds_last_anchor(fake, link, relay, gs) -> bool:  # noqa: F811
    """The relay holds the last anchor the sampler made, of the clock stopped at ``gs``. ``_anchor_named`` has no public
    reader; it tells whether the sampler has read the clock as it stands."""
    made = relay._anchor_named
    if made is None or made.running or abs(made.gs_ms - gs) >= STOPPED_TOLERANCE_MS or not none_queued(fake, link, relay):
        return False
    taken_ = fake.room(link).anchor
    return (taken_["running"], taken_["gsMs"]) == (False, made.gs_ms)


def interrupted_a(site, fake):  # noqa: F811
    """Paired; the sheet holds game A (its teams over tk.v3), A is played to 2:1 at 7:30 and interrupted by "Neues Spiel"."""
    c = site.c
    fake.v2 = fake.v3 = True
    link = site.pair("A")
    site.online("A")
    wait_for(lambda: fake.room(link).version == 3, what="tk.v3")
    host_next_game(site, fake, "live", link)
    fake.host_game_info(info(1, team("EV Nordstadt", "EVN", "#c8102e", "#ffffff"), team("EC Suedhafen", "ECS", "#08255a", "#ffffff"),
                             game=GAME_A))
    wait_for(lambda: board_teams(c)[0] == "EV Nordstadt", what="the teams of A")
    no = play(c, site.engine, 2, 1)
    ok(c, "/api/clock/start")
    ok(c, "/api/clock/stop")
    ok(c, "/api/clock", {"seconds": 450.0})
    site.engine.autosave(force=True)
    relay = site.fields.relay("A")
    wait_for(lambda: relay.outbox.game_number() == no, what="the sheet took an entry of A")
    gs = read_clock(site.engine.board).gs_ms
    wait_for(lambda: holds_last_anchor(fake, link, relay, gs), what="A's last anchor")
    wait_for(lambda: relay.status()["pending"] == 0, what="the sheet took A's entries")
    site.ok("/api/reset")                                      # A interrupted
    return link, no, gs


def test_442_g2_the_resumed_game_never_goes_to_the_sheet_of_another_game(clock_site, fake):  # noqa: F811
    """A interrupted, B played (the scorer opened B on the tablet), the tablet opened C, then A is resumed: the board shows A's
    teams, and no anchor, entry or clock-info of A goes to the sheet of C. The relay status says so (the panel's chip)."""
    site, c = clock_site, clock_site.c  # noqa: F811
    link, no_a, _gs_a = interrupted_a(site, fake)
    relay = site.fields.relay("A")
    host_next_game(site, fake, "preparation", link)            # the scorer opens B
    fake.host_game_info(info(2, team("SC Weststadt", "SCW", "#00aa00", "#ffffff"), team("TSV Ostheim", "TSV", "#aa00aa", "#ffffff"),
                             game=GAME_B))
    wait_for(lambda: board_teams(c)[0] == "SC Weststadt", what="the teams of B")
    play(c, site.engine, 3, 0, clock=900.0)
    host_next_game(site, fake, "live", link)
    site.ok("/api/game/end")
    site.engine.autosave(force=True)
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "preparation", link)            # the scorer opens C
    fake.host_game_info(info(3, team("ERC Suedstadt", "ERC", "#0000aa", "#ffffff"), team("HC Nordheim", "HCN", "#aaaa00", "#ffffff"),
                             game=GAME_C))
    wait_for(lambda: board_teams(c)[0] == "ERC Suedstadt", what="the teams of C")
    site.ok("/api/reset")
    card = c.get("/api/game/saved").json()
    assert (card["home"], card["guest"], card.get("replaced")) == (2, 1, True)
    assert relay.outbox.game_number() != no_a
    synced(site, "A")
    time.sleep(QUIET_S)
    # an anchor of the boards in between can still wait in the send queue: it must not land after the count
    wait_for(lambda: none_queued(fake, link, relay), what="no anchor left to send")
    before = len(fake.room(link).pi_frames)
    site.ok("/api/game/restore", {"id": card["id"]})
    assert board_teams(c) == ("EV Nordstadt", "EC Suedhafen", 2, 1), "the saved card's teams win"
    assert relay.status()["apart"] is True
    site.ok("/api/clock/start")
    time.sleep(0.3)
    site.ok("/api/period/end")
    site.ok("/api/score", {"team": "home", "delta": 1})
    fake.host_game_info(info(4, team("ERC Suedstadt", "ERC", "#0000aa", "#ffffff"), team("HC Nordheim II", "HCN", "#aaaa00", "#ffffff"),
                             game=GAME_C))                    # a new revision of C's teams
    time.sleep(QUIET_S * 2)
    sent = [m for m in frames(fake, link, before) if m.get("t") in ("anchor", "entry", "clock-info")]
    assert sent == [], f"the resumed game went to the sheet of another game: {sent[:4]}"
    assert board_teams(c)[:2] == ("EV Nordstadt", "EC Suedhafen"), "C's teams never come over the resumed game"
    assert relay.status()["apart"] is True
    ok(c, "/api/reset", {"confirm": c.get("/api/state").json()["game_token"]})
    ok(c, "/api/pregame/begin")                               # a new game: the link is the board's again
    assert relay.status()["apart"] is False


def test_442_g2_a_game_info_of_another_host_game_keeps_the_resumed_game_apart(clock_site, fake):  # noqa: F811
    """The checker's T1: the host reports no mode change, only tk.v3 game-info of B and then of C (the tablet opened them). By
    the outbox alone the host game still holds A's entries (#433 would send A there with its own number); the game-info says
    the sheet is C's now: nothing of A goes there."""
    site, c = clock_site, clock_site.c  # noqa: F811
    link, no_a, _gs_a = interrupted_a(site, fake)
    relay = site.fields.relay("A")
    fake.host_game_info(info(2, team("SC Weststadt", "SCW", "#00aa00", "#ffffff"), team("TSV Ostheim", "TSV", "#aa00aa", "#ffffff"),
                             game=GAME_B))
    wait_for(lambda: board_teams(c)[0] == "SC Weststadt", what="the teams of B")
    play(c, site.engine, 3, 0, clock=900.0)
    site.ok("/api/game/end")
    site.engine.autosave(force=True)
    fake.host_game_info(info(3, team("ERC Suedstadt", "ERC", "#0000aa", "#ffffff"), team("HC Nordheim", "HCN", "#aaaa00", "#ffffff"),
                             game=GAME_C))
    wait_for(lambda: board_teams(c)[0] == "ERC Suedstadt", what="the teams of C")
    site.ok("/api/reset")
    card = c.get("/api/game/saved").json()
    assert relay.outbox.holds_game(no_a), "by the outbox alone the sheet would still be A's"
    synced(site, "A")
    time.sleep(QUIET_S)
    # an anchor of the boards in between can still wait in the send queue: it must not land after the count
    wait_for(lambda: none_queued(fake, link, relay), what="no anchor left to send")
    before = len(fake.room(link).pi_frames)
    site.ok("/api/game/restore", {"id": card["id"]})
    assert board_teams(c) == ("EV Nordstadt", "EC Suedhafen", 2, 1)
    assert relay.status()["apart"] is True
    site.ok("/api/clock/start")
    time.sleep(0.3)
    site.ok("/api/period/end")
    time.sleep(QUIET_S * 2)
    # B's own last entry may still go out (it is B's, to the host game B's entries went to); nothing that is A's
    sent = [m for m in frames(fake, link, before) if m.get("t") in ("anchor", "clock-info")
            or m.get("t") == "entry" and number_of(relay.outbox.entry(m["id"]) or {}) in (no_a, None)]
    assert sent == [], f"the resumed game went to the sheet of C: {sent[:4]}"
    # C's game-info while A is apart does not make C A's sheet: A interrupted once more and resumed is still apart
    fake.host_game_info(info(4, team("ERC Suedstadt", "ERC", "#0000aa", "#ffffff"), team("HC Nordheim II", "HCN", "#aaaa00", "#ffffff"),
                             game=GAME_C))
    time.sleep(QUIET_S)
    ok(c, "/api/reset", {"confirm": c.get("/api/state").json()["game_token"]})
    card = c.get("/api/game/saved").json()
    site.ok("/api/game/restore", {"id": card["id"]})
    assert board_teams(c)[:2] == ("EV Nordstadt", "EC Suedhafen") and relay.status()["apart"] is True


def test_442_g2_with_its_own_sheet_the_resumed_game_sends_as_before(clock_site, fake):  # noqa: F811
    """A interrupted and resumed while the sheet still holds A: it is linked as on main, anchor and entries go out."""
    site, c = clock_site, clock_site.c  # noqa: F811
    link, _no_a, gs_a = interrupted_a(site, fake)
    relay = site.fields.relay("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    before = len(fake.room(link).pi_frames)
    site.ok("/api/game/restore")
    assert board_teams(c) == ("EV Nordstadt", "EC Suedhafen", 2, 1) and relay.status()["apart"] is False
    # the sheet's clock is A's: sent anew, or (nothing changed for it since A's last anchor) still the one it has
    wait_for(lambda: abs(anchors(fake, link)[-1]["gsMs"] - gs_a) < 1000, what="the resumed game's clock on the sheet")
    site.ok("/api/clock/start")
    wait_for(lambda: any(m.get("t") == "anchor" and m["anchor"]["running"] for m in frames(fake, link, before)),
             what="the resumed game's running clock")
    site.ok("/api/period/end")
    wait_for(lambda: any(m.get("t") == "entry" and m["type"] == "period.end" for m in frames(fake, link, before)), what="period.end")


def test_442_g2_a_relay_that_cannot_tell_keeps_the_resumed_game_unlinked(tmp_path):
    """No game of the host's sheet is known (an outbox of an older version): the resumed game stays unlinked."""
    from stadionuhr.horelay.service import SECTION, HoRelay

    class Config:
        gen = "g1"

        def get(self, k):
            return {"link_id": "a" * 22, "token": "t" * 43, "gen": self.gen} if k == SECTION else None

    class Journal:
        game, epoch, local = 7, 7, False
        listeners = []  # noqa: RUF012

        def since(self, seq):
            return []

        def mark(self):
            return 7, 0

        def on_board(self):                                  # the status counts what is missing of it (#452)
            return 7
    config = Config()
    relay = HoRelay(config, tmp_path)
    if not relay.paired:
        pytest.skip("the fake link record does not fit the link format")
    relay._journal = Journal()
    relay.outbox.set_game_journal(None)
    relay.resumed()
    assert relay.apart() and relay.status()["apart"] is True
    relay.outbox.set_game_journal(7, 7)
    assert relay.apart(), "X moved by an ack is no new host game"
    config.gen = "g2"                                        # the link made anew while the resumed game is on the board
    assert not relay.apart(), "a link made in the resumed game is its sheet"
