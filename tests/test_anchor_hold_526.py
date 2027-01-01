"""#526 (owner decision D20): the real game's own anchor, refused (anchor-time) or dropped (rate) by the relay right before
"Neues Spiel" or a mode, reaches that game's scoresheet while the anchor hold is on. Nothing else goes during the hold.

How (server.py ``AnchorHold``, gameguard.py, horelay/service.py ``_kept``):
- The hold that a game's leaving put on names that game: ``GameGuard._leaves`` runs under the board lock in the step of the reset
  and hands the journal number of the game on the board to ``AnchorHold.hold``; a token (the hold's generation, that number).
- Only ``GameGuard.replaces`` confirms its own token, after ``keep_stored`` and under the save lock, and only when the offered
  game (``Engine.offered``) is that number. Every other hold (startup, "Zurück ins Pregame", the abort of a mistaken game, a hold
  put on while one is on) is never confirmed: nothing kept goes there (fail closed). A release ends it all (a new generation),
  and "Verwerfen" of the offered game withdraws it.
- The relay stamps its last sample that read the board (the hold's generation, the journal number, the host game, the welcomed
  session) and sends the anchor of that sample only while the confirmed token is of the very next hold and of that number, on
  that session, to that host game. A frame of it that waited for the pacer goes only if that is still so.

The end-to-end tests run against the strict local fake relay (tests/ho_relay_fakes.py). The sender's answers are read through
``Looks`` (what ``_anchor_for`` gave the sender, and whether an estimate was there): a test that says "nothing goes" waits for the
sender's look after the event and checks that it got nothing."""
import asyncio
import json
import sys
import threading

import pytest
from ho_relay_fakes import wait_for
from test_anchor_hold_525 import taken
from test_horelay_gameinfo_335 import info, team
from test_horelay_restart_anchor import anchors, clock_site, fake, site, synced  # noqa: F401  (fixtures)
from test_stored_game_442 import play
from test_stored_game_recheck_442 import GAME_B, GAME_C, board_teams, host_next_game, interrupted_a, none_queued

from stadionuhr.horelay.clockfeed import read_clock
from stadionuhr.server import AnchorHold

SEVEN_30 = 450.0
LATE = ("refused", "refused_late", "dropped_late")


def held(site) -> bool:
    return site.engine.guard.on_offer.__self__.held()


def hold_of(site) -> AnchorHold:
    return site.engine.guard.on_offer.__self__


def on_board(site) -> int | None:
    return site.engine.guard.journal.on_board()


class Looks:
    """What ``relay._anchor_for`` gave the sender, each with whether a server-offset estimate was there (then the sender sends
    what it got, when the anchor is due)."""

    def __init__(self, relay):
        self.seen: list = []
        real = relay._anchor_for

        def look(session):
            a = real(session)
            self.seen.append((a, relay.estimator.best is not None))
            return a
        relay._anchor_for = look

    def mark(self) -> int:
        return len(self.seen)

    def synced_after(self, i: int, what: str):
        """The first look after ``i`` with an estimate: what the sender could send then."""
        return wait_for(lambda: next((x for x in self.seen[i:] if x[1]), None), what=what)[0]


def set_clock(site, seconds: float) -> int:
    length = site.engine.board.clock.period_length
    site.ok("/api/clock", {"seconds": length - seconds if site.engine.board.clock.count_down else seconds})
    return read_clock(site.engine.board).gs_ms


def stopped_game(site, fake, link) -> None:
    """A game begun, its clock ran and stands; the relay took the stop. Stopped only once the relay saw the clock run (#570)."""
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    wait_for(lambda: (fake.room(link).anchor or {}).get("running"), what="the start taken by the relay")
    site.ok("/api/clock/stop")
    stopped = read_clock(site.engine.board).gs_ms
    wait_for(lambda: taken(fake, link, stopped) and not fake.room(link).anchor["running"], what="the stop taken by the relay")


def deferred(fake, pick, answer) -> threading.Event:
    """Frames ``pick`` chooses reach the relay, and their answer (``answer(frame)``) comes only once the returned event is set. The
    relay goes on with every other frame meanwhile (nothing waits behind them)."""
    gate, real = threading.Event(), fake._message

    async def later(room, m):
        while not gate.is_set():
            await asyncio.sleep(0.01)
        await fake._send_pi(room, answer(m))

    async def slow(room, conn, frame):
        m = json.loads(frame)
        if not gate.is_set() and pick(m):
            room.pi_frames.append(frame)
            room.wire.append((room.connects, frame))
            asyncio.ensure_future(later(room, m))
            return None
        return await real(room, conn, frame)
    fake._message = slow
    return gate


def late_pong(fake) -> threading.Event:
    """Every pong waits until the returned event is set (a stalled network): the estimate stays unknown."""
    return deferred(fake, lambda m: m.get("t") == "ping", lambda m: {"t": "pong", "c": m["c"], "s": fake.now_ms()})


def late_answer(fake, how: str) -> threading.Event:
    """The next anchor reaches the relay, and its answer comes only once the returned event is set: ``refused_late`` an anchor-time
    refusal, ``dropped_late`` the rate error (the relay dropped it)."""
    armed = [True]

    def pick(m):
        if armed[0] and m.get("t") == "anchor":
            armed[0] = False
            return True
        return False

    def answer(m):
        if how == "refused_late":
            return {"t": "nack", "id": None, "seq": None, "code": "anchor-time", "rev": m["anchor"]["rev"]}
        return {"t": "error", "code": "rate"}
    return deferred(fake, pick, answer)


def pending(site, fake, link, how: str, seconds: float = SEVEN_30) -> tuple[int, threading.Event]:
    """The clock of the game on the board is set to ``seconds`` and stands; the relay has not taken that anchor: ``refused`` (it
    refused it, the new estimate waits: a stalled network), ``refused_late`` / ``dropped_late`` (the answer is on its way). Returns
    its gs and the event that lets the answer (or the estimate) come."""
    if how == "refused":
        gate = late_pong(fake)
        fake.room(link).refuse_anchors = 1
    else:
        gate = late_answer(fake, how)
    gs = set_clock(site, seconds)
    if how == "refused":
        wait_for(lambda: [o for o in fake.room(link).pi_sent if o.get("t") == "nack" and o.get("code") == "anchor-time"],
                 what="the anchor refused")
    wait_for(lambda: anchors(fake, link) and anchors(fake, link)[-1]["gsMs"] == gs, what="the anchor at the relay")
    return gs, gate


def mode(site) -> None:
    r = site.c.post("/api/preset", json={"key": "FRIENDLY"})
    assert r.status_code == 200, r.text
    assert held(site), "a game is offered and the board shows another one"


def linked(site, fake, takes_game: bool = False) -> str:
    fake.takes_game = takes_game
    link = site.pair("A")
    site.online("A")
    synced(site, "A")
    return link


def nothing_goes(site, fake, link, looks: Looks, since: int, what: str) -> None:
    """The sender looks once more (what a refused or dropped anchor does) and gets nothing; no anchor went since ``since``."""
    i = looks.mark()
    site.fields.relay("A")._poke(anchor_changed=True)
    assert looks.synced_after(i, what=f"the sender's look ({what})") is None, what
    assert anchors(fake, link)[since:] == [], f"{what}: {anchors(fake, link)[since:]}"


# ---- the hold's token (server.py AnchorHold) ----------------------------------------------------------------------------------
def test_526_ac2_a_token_is_confirmed_only_for_its_own_game_in_its_own_hold():
    woken: list = []
    h = AnchorHold(lambda: None, kept=lambda: woken.append(1))
    tok = h.hold(7)
    assert h.state() == (True, tok[0], None) and tok[1] == 7
    h.confirm(tok, 8)                                   # another game is offered: not this one's
    assert h.state()[2] is None and woken == []
    assert h.hold(9) is None, "a hold that is on already names no other game"
    h.confirm(tok, 7)
    assert h.state() == (True, tok[0], tok) and woken == [1]
    h.release()
    assert h.state() == (False, tok[0] + 1, None), "the release forgets the confirmed game"
    again = h.hold(7)
    h.confirm(tok, 7)                                   # the token of the hold before
    assert h.state() == (True, again[0], None), "a token of another hold is never confirmed"


def test_526_ac2_holds_that_name_no_game_are_never_confirmed():
    h = AnchorHold(lambda: None)
    assert h.hold() is None and h.state()[2] is None      # startup, "Zurück ins Pregame"
    h.release()
    tok = h.hold(None)                                     # the fresh board after a restart has no number
    assert tok is None and h.state()[2] is None


def test_526_ac2_verwerfen_withdraws_the_confirmed_game():
    h = AnchorHold(lambda: None)
    tok = h.hold(3)
    h.confirm(tok, 3)
    h.revoke()
    assert h.state() == (True, tok[0], None)
    h.confirm(tok, 3)
    assert h.state()[2] is None, "withdrawn for the rest of this hold"


# ---- AC1: the real time goes while the hold is on -------------------------------------------------------------------------------
@pytest.mark.parametrize("how", LATE)
@pytest.mark.parametrize("takes_game", [False, True])
def test_526_ac1_the_refused_or_dropped_real_time_reaches_its_sheet_while_the_hold_is_on(site, fake, takes_game, how):  # noqa: F811
    link = linked(site, fake, takes_game)
    stopped_game(site, fake, link)
    gs, gate = pending(site, fake, link, how)
    g = on_board(site)
    before = len(anchors(fake, link))
    mode(site)
    gate.set()
    wait_for(lambda: fake.room(link).anchor["gsMs"] == gs, timeout=3.0, what="the real time on its sheet during the hold")
    assert held(site)
    assert site.engine.offered().game["game_no"] == g
    assert all(a["gsMs"] == gs for a in anchors(fake, link)[before:]), anchors(fake, link)[before:]
    if takes_game:
        assert fake.room(link).anchor["game"] == g, "the anchor names the real game"


def test_526_ac1_the_real_time_goes_once_its_save_made_it_the_offered_game(site, fake):  # noqa: F811
    """The estimate comes back before the save of the game that left is written: nothing goes then, and the confirmation wakes
    the sender (no waiting for the next ping, 30 s later)."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    gs, gate = pending(site, fake, link, "refused")
    reached, go, real, out = threading.Event(), threading.Event(), site.engine.keep_stored, []

    def keep_stored(payload):
        reached.set()
        assert go.wait(8)
        return real(payload)
    site.engine.keep_stored = keep_stored
    looks = Looks(relay)
    t = threading.Thread(target=lambda: out.append(site.c.post("/api/preset", json={"key": "FRIENDLY"})))
    t.start()
    assert reached.wait(8), "the mode never came to the save"
    assert held(site)
    i = looks.mark()
    gate.set()
    assert looks.synced_after(i, what="the sender's look after the estimate") is None, "nothing goes before the save"
    quiet(site, fake, link)
    j = looks.mark()
    go.set()
    t.join(10)
    assert out and out[0].status_code == 200, out
    wait_for(lambda: len(looks.seen) > j, timeout=3.0, what="the sender woken by the confirmation")
    wait_for(lambda: fake.room(link).anchor["gsMs"] == gs, timeout=3.0, what="the real time once the save is written")
    assert held(site)


# ---- AC2: nothing of another board goes ------------------------------------------------------------------------------------------
def test_526_ac2_a_begun_boards_anchor_never_goes_when_the_hold_comes_on_again(site, fake):  # noqa: F811
    """G offered, B begun ("Spiel beginnen" ends the hold) and put back ("Zurück ins Pregame" puts it on again): B's anchor,
    refused right before, does not go to G's sheet. (A relay that takes the number gets B's anchor under B's own number through
    the #433 "played" exit, as on main: not a kept anchor.)"""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    gs = set_clock(site, SEVEN_30)
    wait_for(lambda: taken(fake, link, gs), what="G's real time taken")
    mode(site)
    gate = late_pong(fake)
    fake.room(link).refuse_anchors = 1
    site.ok("/api/pregame/begin")                           # B begun: the hold ends, B's anchor is refused
    wait_for(lambda: [o for o in fake.room(link).pi_sent if o.get("t") == "nack" and o.get("code") == "anchor-time"],
             what="B's anchor refused")
    since = len(anchors(fake, link))
    looks = Looks(relay)
    site.ok("/api/pregame/back")                            # the hold is on again
    assert held(site)
    i = looks.mark()
    gate.set()
    assert looks.synced_after(i, what="the sender's look after the estimate") is None
    nothing_goes(site, fake, link, looks, since, "B's anchor went to G's sheet")
    assert fake.room(link).anchor["gsMs"] == gs


@pytest.mark.parametrize("how", ["abort", "verwerfen_live"])
def test_526_ac2_a_mistaken_games_anchor_never_goes_when_its_removal_puts_the_hold_on(site, fake, how):  # noqa: F811
    """G offered, H begun by mistake and played; "Spiel abbrechen" (or "Verwerfen" of H while live) puts the hold on for G again:
    H's refused anchor never goes to G's sheet."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    gs = set_clock(site, SEVEN_30)
    wait_for(lambda: taken(fake, link, gs), what="G's real time taken")
    g = on_board(site)
    mode(site)
    stopped_game(site, fake, link)                          # H: "Spiel beginnen" ends the hold
    assert not held(site)
    gs_h, gate = pending(site, fake, link, "refused", seconds=180.0)
    since = len(anchors(fake, link))
    looks = Looks(relay)
    if how == "abort":
        site.ok("/api/game/abort")
    else:
        site.engine.autosave(force=True)
        r = site.c.request("DELETE", "/api/game/saved", json={"id": site.engine.saved_summary()["id"], "live": True})
        assert r.status_code == 200, r.text
    assert held(site) and site.engine.offered().game["game_no"] == g
    i = looks.mark()
    gate.set()
    assert looks.synced_after(i, what="the sender's look after the estimate") is None
    nothing_goes(site, fake, link, looks, since, "the mistaken game's anchor went to G's sheet")
    assert fake.room(link).anchor["gsMs"] != gs_h


def test_526_ac2_the_kept_anchor_never_goes_once_its_game_is_discarded(site, fake):  # noqa: F811
    """F offered, G played and left by a mode (F is the replaced game now); "Verwerfen" of G during the hold: F is offered, and
    G's refused time does not go any more."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)                          # F
    f_gs = set_clock(site, 300.0)
    wait_for(lambda: taken(fake, link, f_gs), what="F's time taken")
    f = on_board(site)
    mode(site)
    stopped_game(site, fake, link)                          # G: "Spiel beginnen" ends the hold
    gs, gate = pending(site, fake, link, "refused")
    g = on_board(site)
    mode(site)
    o = site.engine.offered()
    assert o.game["game_no"] == g != f
    since = len(anchors(fake, link))
    looks = Looks(relay)
    r = site.c.request("DELETE", "/api/game/saved", json={"id": o.id, "live": False})
    assert r.status_code == 200 and r.json()["discarded"], r.text
    assert held(site) and site.engine.offered().game["game_no"] == f
    i = looks.mark()
    gate.set()
    assert looks.synced_after(i, what="the sender's look after the estimate") is None
    nothing_goes(site, fake, link, looks, since, "the discarded game's time went during F's hold")
    assert fake.room(link).anchor["gsMs"] != gs


def frozen(relay) -> threading.Event:
    """While the returned event is set, the sampler of ``relay`` samples nothing (a stalled relay thread)."""
    skip, sample = threading.Event(), relay._sample_once
    relay._sample_once = lambda: None if skip.is_set() else sample()
    return skip


def test_526_ac2_an_anchor_from_before_an_earlier_hold_never_goes(site, fake):  # noqa: F811
    """The relay sampled G at 5:00 (refused) and then nothing more: a mode, "Spiel fortsetzen", G on to 7:30 and a mode again.
    Its 5:00 is of the hold before, not of this one: it never goes (G stands at 7:30)."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    gs_5, gate = pending(site, fake, link, "refused", seconds=300.0)
    skip = frozen(relay)
    skip.set()
    mode(site)
    site.ok("/api/game/restore")                            # "Spiel fortsetzen": the hold ends
    assert not held(site)
    set_clock(site, SEVEN_30)
    since = len(anchors(fake, link))
    looks = Looks(relay)
    mode(site)
    skip.clear()
    i = looks.mark()
    gate.set()
    assert looks.synced_after(i, what="the sender's look after the estimate") is None
    nothing_goes(site, fake, link, looks, since, "G's 5:00 from the hold before went while G stands at 7:30")
    assert fake.room(link).anchor["gsMs"] != gs_5


def test_526_ac2_an_anchor_of_a_game_that_left_without_a_hold_never_goes(site, fake):  # noqa: F811
    """The relay sampled X (its last anchor refused, then X is over) and then nothing more: "Neues Spiel" (nothing is offered, no hold), Y played to
    7:30, a mode. The hold names Y; X's anchor never goes."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    _gs, gate = pending(site, fake, link, "refused")        # X's last anchor is refused
    site.ok("/api/game/end")                                # X is over
    skip = frozen(relay)
    skip.set()
    site.ok("/api/reset")
    assert not held(site), "nothing is offered"
    site.ok("/api/pregame/begin")                           # Y
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    set_clock(site, SEVEN_30)
    since = len(anchors(fake, link))
    looks = Looks(relay)
    mode(site)
    skip.clear()
    i = looks.mark()
    gate.set()
    assert looks.synced_after(i, what="the sender's look after the estimate") is None
    nothing_goes(site, fake, link, looks, since, "X's anchor went to the sheet during Y's hold")


# ---- AC3: nothing of a game held apart --------------------------------------------------------------------------------------------
def test_526_ac3_a_mode_over_a_game_held_apart_sends_nothing_of_it(clock_site, fake):  # noqa: F811
    """A resumed apart (the tablet opened C meanwhile), then a mode: A is the offered game of the new hold, and nothing (no anchor of
    A, none of the boards before it) goes to C's sheet."""
    site, c = clock_site, clock_site.c  # noqa: F811
    link, _no_a, _gs_a = interrupted_a(site, fake)
    relay = site.fields.relay("A")
    host_next_game(site, fake, "preparation", link)
    fake.host_game_info(info(2, team("SC Weststadt", "SCW", "#00aa00", "#ffffff"), team("TSV Ostheim", "TSV", "#aa00aa", "#ffffff"),
                             game=GAME_B))
    wait_for(lambda: board_teams(c)[0] == "SC Weststadt", what="the teams of B")
    play(c, site.engine, 3, 0, clock=900.0)
    host_next_game(site, fake, "live", link)
    site.ok("/api/game/end")
    site.engine.autosave(force=True)
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "preparation", link)
    fake.host_game_info(info(3, team("ERC Suedstadt", "ERC", "#0000aa", "#ffffff"), team("HC Nordheim", "HCN", "#aaaa00", "#ffffff"),
                             game=GAME_C))
    wait_for(lambda: board_teams(c)[0] == "ERC Suedstadt", what="the teams of C")
    site.ok("/api/reset")
    card = c.get("/api/game/saved").json()
    synced(site, "A")
    # an anchor of the boards in between can still wait in the send queue (test_442_g2): it must not land after the count
    wait_for(lambda: none_queued(fake, link, relay), what="no anchor left to send")
    since = len(anchors(fake, link))
    site.ok("/api/game/restore", {"id": card["id"]})
    assert relay.status()["apart"] is True
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    a = on_board(site)
    looks = Looks(relay)
    mode(site)
    assert site.engine.offered().game["game_no"] == a
    nothing_goes(site, fake, link, looks, since, "an anchor went to C's sheet after a mode over the game held apart")


# ---- AC4: only to the host game and on the connection it was sampled on -----------------------------------------------------------
@pytest.mark.parametrize("takes_game", [False, True])
def test_526_ac4_the_kept_anchor_never_goes_once_the_host_opened_its_next_game(site, fake, takes_game):  # noqa: F811
    link = linked(site, fake, takes_game)
    relay = site.fields.relay("A")
    host_next_game(site, fake, "live", link)
    stopped_game(site, fake, link)
    gs, gate = pending(site, fake, link, "refused")
    mode(site)
    game = relay.outbox.get("game")
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "preparation", link)         # the scorer opens H
    assert relay.outbox.get("game") != game
    since = len(anchors(fake, link))
    looks = Looks(relay)
    i = looks.mark()
    gate.set()
    assert looks.synced_after(i, what="the sender's look after the estimate") is None
    nothing_goes(site, fake, link, looks, since, "G's time went to H's sheet")


def test_526_ac4_the_kept_anchor_never_goes_after_a_link_gap(site, fake):  # noqa: F811
    """After a gap the relay's welcome cannot say whether the host is still on G (D26): the kept anchor is dropped."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    _gs, gate = pending(site, fake, link, "refused")
    mode(site)
    since = len(anchors(fake, link))
    looks = Looks(relay)
    connects = fake.room(link).connects
    fake.drop_pi(link)
    gate.set()
    wait_for(lambda: fake.room(link).connects > connects, what="reconnect")
    i = looks.mark()
    synced(site, "A")
    assert looks.synced_after(i, what="the sender's look on the new connection") is None
    nothing_goes(site, fake, link, looks, since, "the kept anchor went after a link gap")


def late_welcome(fake) -> threading.Event:
    """The welcome of the next connection waits until the returned event is set (a slow relay)."""
    gate, armed, real = threading.Event(), [True], fake._send_pi

    async def slow(room, obj):
        if armed[0] and obj.get("t") == "welcome":
            armed[0] = False
            while not gate.is_set():
                await asyncio.sleep(0.01)
        return await real(room, obj)
    fake._send_pi = slow
    return gate


def test_526_ac4_an_anchor_sampled_before_the_welcome_is_never_kept(site, fake):  # noqa: F811
    """The connection is open but not welcomed when the relay samples G at 7:30 and the mode comes: it was sampled across a gap."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    gate = late_welcome(fake)
    connects = fake.room(link).connects
    fake.drop_pi(link)
    wait_for(lambda: fake.room(link).connects > connects, what="the new connection")
    wait_for(lambda: relay._session is not None and not relay._session.welcomed, what="a session without its welcome")
    gs = set_clock(site, SEVEN_30)
    wait_for(lambda: relay._anchor is not None and relay._anchor.gs_ms == gs, what="G at 7:30 sampled")
    since = len(anchors(fake, link))
    looks = Looks(relay)
    mode(site)
    gate.set()
    i = looks.mark()
    synced(site, "A")
    assert looks.synced_after(i, what="the sender's look after the welcome") is None
    nothing_goes(site, fake, link, looks, since, "an anchor sampled before the welcome went during the hold")


def stalled_pacer(relay) -> tuple[threading.Event, threading.Event]:
    """The next anchor frame of the current session waits for the pacer until ``go`` is set; ``reached``: it waits there."""
    reached, go, armed = threading.Event(), threading.Event(), [True]
    pacer = relay._session.pacer
    real = pacer.take

    async def take():
        if armed[0] and sys._getframe(2).f_code.co_name == "_send_anchor":
            armed[0] = False
            reached.set()
            while not go.is_set():
                await asyncio.sleep(0.01)
        return await real()
    pacer.take = take
    return reached, go


@pytest.mark.parametrize("takes_game", [False, True])
def test_526_ac4_a_kept_frame_that_waited_for_the_pacer_never_goes_to_the_next_host_game(site, fake, takes_game):  # noqa: F811
    link = linked(site, fake, takes_game)
    relay = site.fields.relay("A")
    host_next_game(site, fake, "live", link)
    stopped_game(site, fake, link)
    gs, gate = pending(site, fake, link, "refused")
    mode(site)
    reached, go = stalled_pacer(relay)
    since = len(anchors(fake, link))
    gate.set()
    assert reached.wait(8), "the kept anchor never went for the pacer"
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "preparation", link)         # the scorer opens H while the frame waits
    looks = Looks(relay)
    go.set()
    nothing_goes(site, fake, link, looks, since, "G's time went to H's sheet after the pacer")
    assert all(a["gsMs"] != gs for a in anchors(fake, link)[since:])


def test_526_ac1_a_kept_frame_held_by_the_pacer_at_the_resume_goes_as_the_live_anchor(site, fake):  # noqa: F811
    """The kept frame waits for the pacer and "Spiel fortsetzen" comes meanwhile: it does not go as kept, it stays due, and the
    resumed game's own anchor (the same 7:30) reaches the sheet right after the resume (#525)."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    gs, gate = pending(site, fake, link, "refused")
    mode(site)
    reached, go = stalled_pacer(relay)
    gate.set()
    assert reached.wait(8), "the kept anchor never went for the pacer"
    site.ok("/api/game/restore")                            # "Spiel fortsetzen": the hold ends while the frame waits
    assert not held(site)
    wait_for(lambda: not relay._was_held, what="the first sample after the hold")
    go.set()
    wait_for(lambda: fake.room(link).anchor["gsMs"] == gs, timeout=3.0, what="the real time on the sheet after the resume")


def test_526_ac2_a_game_whose_save_did_not_land_leaves_nothing_kept(site, fake):  # noqa: F811
    """The mode's save of the game that left did not land and nothing is offered: the mode goes through, nothing is confirmed,
    and the hold ends (nothing to resume)."""
    link = linked(site, fake)
    stopped_game(site, fake, link)
    pending(site, fake, link, "refused")
    confirmed = []
    hold = hold_of(site)
    real = hold.confirm
    hold.confirm = lambda token, offered: (confirmed.append((token, offered)), real(token, offered))
    site.engine.guard.on_kept = hold.confirm

    def lost(payload):
        site.engine.autosave_path.unlink(missing_ok=True)   # a card that took nothing
    site.engine.keep_stored = lost
    r = site.c.post("/api/preset", json={"key": "FRIENDLY"})
    assert r.status_code == 200, r.text
    assert site.engine.offered() is None and not held(site)
    assert [o for _t, o in confirmed] == [None] and hold.state()[2] is None



def test_526_ac2_no_anchor_yet_gives_nothing_kept(tmp_path):
    """The relay's own contract, at its lowest seam: a stamp that fits the confirmed hold but no anchor made yet (a new link before
    its first clock read) gives the sender nothing, and no error."""
    from stadionuhr.horelay.service import HoRelay

    class Session:
        takes_game = False

    class Config:
        def get(self, k, default=None):
            return default
    relay = HoRelay(Config(), tmp_path, hold_state=lambda: (True, 1, (1, 7)))
    session = Session()
    relay._stamp = 0, 7, relay._host_game(), session
    relay._anchor = relay._anchor_named = None
    assert relay._kept(session, relay._hold_state()) is None


def quiet(site, fake, link) -> None:
    """The relay sends the Pi nothing more on its own: the first five pings of the connection are answered, every entry is taken,
    nothing is in flight, and the Pi has read it all (each frame from the relay kicks the sender; the next ping is 30 s away)."""
    relay, room = site.fields.relay("A"), fake.room(link)
    session = relay._session
    pings = lambda now=False: sum(json.loads(f).get("t") == "ping" for c, f in room.wire if not now or c == room.connects)  # noqa: E731
    # every ping of every connection answered with a pong (a deferred one goes to the socket of now) or dropped for the rate,
    # five of them on this connection
    answers = lambda: sum(o.get("t") == "pong" or (o.get("t") == "error" and o.get("code") == "rate" and "id" not in o)  # noqa: E731
                          for o in room.pi_sent)
    answered = lambda: pings(True) >= 5 and answers() >= pings()  # noqa: E731
    wait_for(lambda: answered() and relay.status()["pending"] == 0 and not session.inflight, what="the relay quiet")
    for here in (False, True):                  # a frame after the last pong: once the Pi has read it, it has read them all
        fake.host_here(here, link)
        wait_for(lambda: relay._st["peer"] is here, what="the Pi read the peer frame")


def test_526_ac1_after_a_link_gap_in_the_hold_the_real_time_goes_at_the_resume(site, fake):  # noqa: F811
    """The kept anchor is dropped after a link gap (D26), so G's 7:30 reaches the sheet only with "Spiel fortsetzen". The resume
    finds the clock where it stood (no change, no kick): the first sample after the hold kicks the sender (#525), not the next ping
    30 s later."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    gs, gate = pending(site, fake, link, "refused")
    mode(site)
    connects = fake.room(link).connects
    fake.drop_pi(link)
    gate.set()
    wait_for(lambda: fake.room(link).connects > connects, what="reconnect")
    synced(site, "A")
    quiet(site, fake, link)
    assert fake.room(link).anchor["gsMs"] != gs, "the kept anchor never goes after a gap"
    site.ok("/api/game/restore")                            # "Spiel fortsetzen"
    assert not held(site)
    wait_for(lambda: fake.room(link).anchor["gsMs"] == gs, timeout=3.0, what="the real time on the sheet at the resume")


def test_526_ac4_a_kept_frame_held_by_the_pacer_never_goes_once_another_game_has_its_anchor(site, fake):  # noqa: F811
    """G's kept frame waits for the pacer; "Spiel beginnen" of H ends the hold and the next sample makes H's own anchor. G's 7:30
    never goes then, and H's anchor reaches the sheet."""
    link = linked(site, fake)
    relay = site.fields.relay("A")
    stopped_game(site, fake, link)
    gs, gate = pending(site, fake, link, "refused")
    mode(site)
    reached, go = stalled_pacer(relay)
    since = len(anchors(fake, link))
    gate.set()
    assert reached.wait(8), "the kept anchor never went for the pacer"
    site.ok("/api/pregame/begin")                           # H: the hold ends while G's frame waits
    assert not held(site)
    h = read_clock(site.engine.board).gs_ms
    wait_for(lambda: not relay._was_held and relay._anchor is not None and relay._anchor.gs_ms == h, what="H's own anchor")
    go.set()
    wait_for(lambda: taken(fake, link, h), timeout=3.0, what="H's anchor on the sheet")
    assert all(a["gsMs"] != gs for a in anchors(fake, link)[since:]), f"G's kept frame went after H began: {anchors(fake, link)[since:]}"
