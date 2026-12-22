"""#442 x #451, #452: where "Spiel fortsetzen" (a resumed game held apart from a scoresheet that is not its own, PR #453) meets the next
scoresheet (a game goes there only when it provably is not the signed one's, PR #454).

i1: a game begun after the signature, the clock restarts, the game is resumed while the scoresheet is still signed: the signed
    scoresheet refused what it got of it as Final, and the next takeover decides where the game goes (Outbox._next_game). It is not
    held apart, so what it writes after the resume reaches the outbox and goes to the next scoresheet with the rest (held apart, it
    never reached the outbox: neither sent nor shown). Found by the signed-sheets walk, seed 4.
i2: a resumed game held apart from the scoresheet of another game: nothing it writes goes there, but it is counted. The next
    scoresheet that opens with it on the board is its own from then on (#442 h3), unless the one before had it: then it stays apart.
i4: the same rule when a game is resumed again: a game the last takeover left with the scoresheet before is held apart, after "Neues
    Spiel" and after a restart, without any tk.v3 game-info; its own scoresheet, opened again, links it.
i3: pruning (Outbox._prune, a cup runs two days) never changes what "Spiel fortsetzen" reads (holds_game, sheet_of, made_for), also
    for the number a restore of a backup gave up (``before``)."""
import time

import pytest
from ho_relay_fakes import wait_for
from test_horelay_next_sheet_proof_451 import board, goal
from test_horelay_restart_anchor import QUIET_S, clock_site, fake, synced  # noqa: F401  (fixtures)
from test_stored_game_442 import read
from test_stored_game_recheck_442 import frames, host_next_game

from stadionuhr.horelay.outbox import Outbox, number_of
from stadionuhr.horelay.ulid import new_entry_id


def game_1_signed(site, fake):  # noqa: F811
    """Paired (v2, the relay takes the number), game 1 on the clock and on the scoresheet, applied, then signed."""
    fake.v2 = fake.takes_game = True
    link = site.pair("A")
    site.online("A")
    host_next_game(site, fake, "live", link)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    time.sleep(0.05)
    site.ok("/api/clock/stop")
    relay = site.fields.relay("A")
    wait_for(lambda: relay.status()["pending"] == 0 and fake.stored(link), what="game 1 on the scoresheet")
    for r in fake.stored(link):
        fake.host_result(r["id"], "applied", link_id=link)
    host_next_game(site, fake, "final", link)
    return link


def test_451_442_i1_a_game_begun_after_the_signature_and_resumed_after_a_restart_goes_to_the_next_scoresheet(clock_site, fake):  # noqa: F811
    site = clock_site
    link = game_1_signed(site, fake)
    site.ok("/api/reset")                                         # "Neues Spiel" after the signature: game 2
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    time.sleep(0.05)
    site.ok("/api/clock/stop")
    site.engine.autosave(force=True)
    no_2 = read(site.engine)["game_no"]
    relay = site.fields.relay("A")
    wait_for(lambda: any(e["state"] == "refused" and e["code"] == "final" for e in relay.outbox.entries()),
             what="game 2's period start refused by the signed scoresheet")
    site.restart()
    site.online("A")
    synced(site, "A")
    relay = site.fields.relay("A")
    card = site.c.get("/api/game/saved").json()
    site.ok("/api/game/restore", {"id": card["id"]})
    assert relay.status()["apart"] is False, "the next takeover decides game 2: it is not held apart from that decision"
    site.ok("/api/penalty/add", {"team": "home", "minutes": 2, "number": 17})
    pen = [e for e in relay.outbox.entries() if e["type"] == "penalty.start"]
    assert [number_of(e) for e in pen] == [no_2], "what game 2 writes after the resume is in the outbox (sent or shown)"
    host_next_game(site, fake, "pregame", link)                  # the next scoresheet takes the link over
    site.ok("/api/clock/start")                                  # game 2 plays on: what it entered before goes there
    wait_for(lambda: any(r["type"] == "penalty.start" for r in fake.stored(link)), what="game 2's penalty on the next scoresheet")
    wait_for(lambda: relay.status()["pending"] == 0, what="all of game 2 sent")
    assert relay.status()["lost"] == 0


def a_held_apart(site, fake):  # noqa: F811
    from test_stored_game_check3_442 import a_apart_with_modes
    return a_apart_with_modes(site, fake)


@pytest.mark.parametrize("numbered", [False, True], ids=["no-number", "number"])
def test_451_442_i2_a_resumed_game_held_apart_across_a_takeover(clock_site, fake, numbered):  # noqa: F811
    site = clock_site
    fake.takes_game = numbered
    link, no_a = a_held_apart(site, fake)                        # A resumed apart from C's sheet (the host in preparation)
    relay = site.fields.relay("A")
    before = len(fake.room(link).pi_frames)
    site.ok("/api/clock/start")
    time.sleep(0.3)
    site.ok("/api/period/end")
    site.ok("/api/score", {"team": "home", "delta": 1})
    site.engine.autosave(force=True)
    time.sleep(QUIET_S)
    assert relay.status()["apart"] is True
    written = [m for m in frames(fake, link, before) if m.get("t") == "entry"
               and number_of(relay.outbox.entry(m["id"]) or {}) in (no_a, None)]
    assert written == [], f"A went to C's sheet while apart: {written[:4]}"
    apart = [e for e in relay.outbox.entries() if e["code"] == "apart"]
    assert {number_of(e) for e in apart} == {no_a} and "goal.mark" in {e["type"] for e in apart}
    lost = relay.status()["lost"]
    assert lost >= sum(e["type"] == "goal.mark" for e in apart), "what A writes while apart is counted"
    at = len(fake.room(link).pi_frames)
    for mode in ("live", "final", "pregame"):                    # C signed, the next scoresheet takes over with A on the board
        host_next_game(site, fake, mode, link)
    site.ok("/api/clock/start")
    time.sleep(0.2)
    site.ok("/api/clock/stop")
    site.ok("/api/score", {"team": "home", "delta": 1})
    site.engine.autosave(force=True)
    goal = [e for e in relay.outbox.entries() if e["type"] == "goal.mark"][-1]
    wait_for(lambda: goal["id"] in {r["id"] for r in fake.stored(link)}, what="A's goal on the scoresheet that opened with it on the board")
    assert relay.status()["apart"] is False
    sent = {m["id"] for m in frames(fake, link, at) if m.get("t") == "entry"}
    assert not sent & {e["id"] for e in apart}, "what A wrote while apart was another scoresheet's time: it stays, counted"


@pytest.mark.parametrize("signed_had_it", [False, True], ids=["goes", "stays"])
def test_451_442_i2_apart_ends_at_a_takeover_unless_the_scoresheet_before_had_the_game(tmp_path, signed_had_it):
    """The rule at its seam (HoRelay.apart, Outbox.stayed): game 7 resumed apart from C's sheet (tk.v3 named another sheet for it), the
    host opens its next game with 7 on the board. Unplayed there, 7 goes to the new sheet: apart ends. Acknowledged by the sheet before
    (the signed one's), it stays: the outbox refuses its entries, and it stays apart."""
    from stadionuhr.horelay.service import SECTION, HoRelay

    class Config:
        def get(self, k):
            return {"link_id": "a" * 22, "token": "t" * 43, "gen": "g1"} if k == SECTION else None

    class Journal:
        game, epoch, local = 7, 7, False
        listeners = []  # noqa: RUF012

        def since(self, seq):
            return []

        def mark(self):
            return 7, 0

        def on_board(self):
            return 7
    relay = HoRelay(Config(), tmp_path)
    if not relay.paired:
        pytest.skip("the fake link record does not fit the link format")
    relay._journal, ob = Journal(), relay.outbox
    ob.set_game_journal(5, 5)
    ob.on_welcome(0, 0, 2, True)
    ob.on_host_mode("live")
    if signed_had_it:
        e = ob.append(new_entry_id(), "period.start", {"period": 1, "gs": 0}, journal=(7, 1), number=7)
        assert ob.on_ack(e["id"], e["epoch"], e["seq"], 5)
    ob.note_sheet(7, "sheet-A")
    relay._info_game = "sheet-C"
    relay.resumed()
    assert relay.apart()
    ob.on_host_mode("final")
    ob.on_host_mode("pregame", pi_game=(7, [], 7))
    assert ob.stayed(7) is signed_had_it
    assert relay.apart() is signed_had_it
    assert relay.status()["apart"] is signed_had_it


def play_on(site):
    site.ok("/api/clock/start")
    time.sleep(0.2)
    site.ok("/api/clock/stop")
    site.ok("/api/score", {"team": "home", "delta": 1})
    site.engine.autosave(force=True)
    time.sleep(QUIET_S * 2)


def give_up_and_resume(site, how):
    """The game on the board leaves it ("Neues Spiel", or a restart) and comes back with "Spiel fortsetzen". The relay after it."""
    if how == "new-game":
        site.ok("/api/reset", {"confirm": site.c.get("/api/state").json()["game_token"]})
    else:
        site.restart()
        site.online("A")
        synced(site, "A")
    time.sleep(QUIET_S)
    site.ok("/api/game/restore", {"id": site.c.get("/api/game/saved").json()["id"]})
    return site.fields.relay("A")


@pytest.mark.parametrize("how", ["new-game", "restart"])
@pytest.mark.parametrize("numbered", [False, True], ids=["no-number", "number"])
def test_451_442_i4_a_game_left_with_the_sheet_before_is_held_apart_when_resumed_again(clock_site, fake, numbered, how):  # noqa: F811
    """No tk.v3: A held apart, a takeover leaves it with the scoresheet before, then it leaves the board and is resumed. After "Neues
    Spiel" it writes in a later journal epoch, which the outbox would even send: A's goal stood on the new scoresheet. What it writes
    while apart is counted. One more takeover with A on the board leaves it apart, too; only for a relay without the number a later
    journal epoch is another game, so there A goes on with that scoresheet, as before #451."""
    from test_stored_game_check3_442 import a_live_then_restart, built_after
    site = clock_site
    fake.takes_game = numbered
    link, no_a = a_live_then_restart(site, fake, v3=False)
    for mode in ("final", "preparation"):
        host_next_game(site, fake, mode, link)
    time.sleep(QUIET_S)
    site.ok("/api/game/restore", {"id": site.c.get("/api/game/saved").json()["id"]})
    assert site.fields.relay("A").status()["apart"] is True
    play_on(site)
    for mode in ("live", "final", "pregame"):                    # the next scoresheet takes over with A on the board
        host_next_game(site, fake, mode, link)
    assert site.fields.relay("A").status()["apart"] is True
    relay = give_up_and_resume(site, how)
    before, rev0, lost = len(fake.room(link).pi_frames), relay.outbox.get("rev"), relay.status()["lost"]
    n0 = max(e["n"] for e in relay.outbox.entries())

    def nothing_of_a():
        sent = [m for m in frames(fake, link, before) if built_after(m, rev0)]
        assert sent == [], f"A went to a scoresheet that is not its own: {sent[:4]}"
        assert {e["code"] for e in relay.outbox.entries() if number_of(e) == no_a and e["n"] > n0} == {"apart"}
        assert relay.status()["apart"] is True
    assert relay.status()["apart"] is True, "resumed again, A is still not the new scoresheet's game"
    play_on(site)
    nothing_of_a()
    assert relay.status()["lost"] > lost, "the goal A scored while apart is counted"
    for mode in ("live", "final", "pregame"):                    # and one more takeover with A on the board
        host_next_game(site, fake, mode, link)
    play_on(site)
    if numbered or how == "restart":
        nothing_of_a()
    else:
        assert relay.status()["apart"] is False


@pytest.mark.parametrize("how", ["new-game", "restart"])
def test_451_442_i4_the_next_sheets_game_info_does_not_make_it_the_left_games_own(clock_site, fake, how):  # noqa: F811
    """tk.v3: A linked and signed, the scorer opens C with A still on the board (the game-info names C), then A is resumed by
    mistake. C was noted as A's sheet, so A was linked to it."""
    from test_stored_game_check3_442 import C_T, GAME_C, a_live_then_restart, info
    site = clock_site
    fake.takes_game = True
    link, _no_a = a_live_then_restart(site, fake)
    site.ok("/api/game/restore", {"id": site.c.get("/api/game/saved").json()["id"]})
    for mode in ("final", "preparation"):
        host_next_game(site, fake, mode, link)
    fake.host_game_info(info(5, *C_T, game=GAME_C))
    wait_for(lambda: site.fields.relay("A")._info_game == GAME_C, what="game-info C")
    time.sleep(QUIET_S)
    assert give_up_and_resume(site, how).status()["apart"] is True


def test_451_442_i4_its_own_sheet_opened_again_links_the_resumed_game(clock_site, fake):  # noqa: F811
    """A's signature withdrawn (Final, then live, the game-info names A's sheet as before), "Neues Spiel" by accident, A resumed."""
    from test_stored_game_check3_442 import A_T, GAME_A, a_live_then_restart, info
    site = clock_site
    fake.takes_game = True
    link, no_a = a_live_then_restart(site, fake)
    site.ok("/api/game/restore", {"id": site.c.get("/api/game/saved").json()["id"]})
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "live", link)
    fake.host_game_info(info(5, *A_T, game=GAME_A))
    time.sleep(QUIET_S)
    relay = give_up_and_resume(site, "new-game")
    assert relay.status()["apart"] is False
    play_on(site)
    wait_for(lambda: any(e["type"] == "goal.mark" and number_of(e) == no_a and e["state"] == "stored" and e["jepoch"] > 1
                         for e in relay.outbox.entries()), what="A's goal on its own scoresheet")


# ---- i3: pruning and what "Spiel fortsetzen" reads -------------------------------------------------------------------------------
def evidence(ob: Outbox, numbers, links) -> tuple:
    return (tuple(ob.holds_game(n) for n in numbers), tuple(ob.sheet_of(n) for n in numbers), tuple(ob.made_for(x) for x in links))


@pytest.mark.parametrize("restored", [False, True], ids=["evening", "restored-backup"])
def test_451_442_i3_pruning_never_changes_what_a_resume_reads(monkeypatch, restored):
    """A cup day on two outboxes fed alike, one of them never pruned: after every takeover and every entry what holds_game, sheet_of and
    made_for say is the same in both, while the pruned one did drop entries. With a restored backup (``restored``) game 4 is written
    again under number 40 (journal.py take_over), its old number is ``before``."""
    obs = [Outbox(None), Outbox(None)]
    monkeypatch.setattr(obs[1], "_prune", lambda: None)
    numbers, links = range(42), ["L" * 22, "M" * 22, None]
    seq: dict[int, int] = {}

    def each(fn):
        for ob in obs:
            fn(ob)
        assert evidence(obs[0], numbers, links) == evidence(obs[1], numbers, links)

    def put(type_, body, epoch, number):
        seq[epoch] = seq.get(epoch, 0) + 1
        eid = new_entry_id()
        each(lambda ob: ob.append(eid, type_, body, journal=(epoch, seq[epoch]), number=number))
        return eid

    def store(eid, result):
        for ob in obs:
            e = ob.entry(eid)
            ob._relay = getattr(ob, "_relay", [0, 0])
            if e["epoch"] > ob._relay[0]:
                ob._relay = [e["epoch"], 0]
            ob._relay[1] += 1
            assert ob.on_ack(eid, *ob._relay, 5)
            ob.on_result(eid, result, None)
        assert evidence(obs[0], numbers, links) == evidence(obs[1], numbers, links)

    each(lambda ob: ob.set_link(links[0]))
    each(lambda ob: ob.set_game_journal(1, 1))
    each(lambda ob: ob.on_welcome(0, 0, 2, True))
    each(lambda ob: ob.on_host_mode("live", pi_game=board(1)))
    plays = [*range(1, 9), *([4, 40] if restored else [9])]
    for i, g in enumerate(plays):
        epoch = 4 if g == 40 else g
        if i:
            each(lambda ob, e=epoch, n=g: ob.on_host_mode("pregame", pi_game=board(e, now=n, blank=True)))
            each(lambda ob, e=epoch, n=g: ob.on_host_mode("live", pi_game=board(e, now=n)))
        each(lambda ob, n=g: ob.note_sheet(n, f"sheet-{n}"))
        for k in range(12):
            eid = put("goal.mark" if k else "period.start", goal(k) if k else {"period": 1, "gs": 0}, epoch, g)
            store(eid, "applied")
        if g != plays[-1]:
            each(lambda ob, e=epoch, n=g: ob.on_host_mode("final", pi_game=board(e, now=n)))
    assert len(obs[0].entries()) < len(obs[1].entries()), "the cup day pruned nothing: the comparison proves nothing"
    if restored:                                                 # (resumed(before=4) asks for both numbers)
        assert obs[0].holds_game(40) and obs[0].sheet_of(4) == "sheet-4" and obs[0].made_for(links[0])
    # a withdrawn signature: game 21 begun after the signature (the signed scoresheet refused it as Final), "Neues Spiel" 22, then the
    # host goes live again. Game 21 went and waits (``wait``), the takeover pruned: "Spiel fortsetzen" of 21 still finds it there
    each(lambda ob: ob.on_host_mode("final", pi_game=board(plays[-1] if plays[-1] != 40 else 4, now=plays[-1])))
    late = [put("period.start", {"period": 1, "gs": 0}, 21, 21), put("goal.mark", goal(3), 21, 21)]
    each(lambda ob: [ob.on_nack(i, "final") for i in late])
    each(lambda ob: ob.on_host_mode("live", pi_game=board(22, now=22, frames=[{**obs[1].entry(late[0]), "number": 21}])))
    assert all("wait" in obs[0].entry(i) for i in late[1:]) and obs[0].game_number() == 22
    assert obs[0].holds_game(21), "a game waiting for the next scoresheet is not held apart from it"
