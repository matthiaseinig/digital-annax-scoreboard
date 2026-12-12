"""#318: the XD 280 gets the penalty telegrams once per second while any penalty runs or waits, as the original
controller does (captures/2026-11-21_xd280.md), not only on change. A row in whole minutes ("2") does not change for up
to a minute, so a third penalty that moves up into a freed row was one single telegram: a lost one left the board on
the old picture while the panel showed the moved-up penalty. Driven through Engine.step with its own clock reads; the
frames are the ones the step hands to the XD queue."""
import pytest

from stadionuhr import engine as engine_mod
from stadionuhr import protocol
from stadionuhr import state as state_mod
from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

STEP = 0.05          # the engine's step


class Clock:
    t = 1000.0

    def monotonic(self):
        return self.t

    sleep = staticmethod(lambda s: None)
    time = staticmethod(lambda: 0.0)


@pytest.fixture
def rig(monkeypatch):
    ft = Clock()
    monkeypatch.setattr(state_mod, "time", ft)
    monkeypatch.setattr(engine_mod, "time", ft)
    b = Scoreboard()
    b.begin_game()
    e = Engine(MockTransport(), b, auto_send=True, extra_lines={"xd": MockTransport()})
    sent: list[tuple[float, bytes]] = []             # (monotonic instant, frame) of every XD frame the step queued
    submit = e._submit

    def capture(line, frames, *a, **k):
        if line == "xd":
            sent.extend((ft.t, f) for f in frames)
        return submit(line, frames, *a, **k)

    e._submit = capture
    yield b, e, ft, sent
    e.close()


def run(e, ft, seconds):
    for _ in range(round(seconds / STEP)):
        ft.t = round(ft.t + STEP, 6)
        e.step()


def side(sent, head, since):
    return [(t, f) for t, f in sent if f[:1] == head and t > since]


def promotion(sent, team):
    """When the moved-up penalty first went out: the first "2" after row 1 showed its last second ("1"); 2 s left
    and 2 min left are the same row digit, so the frame alone does not tell them apart."""
    last = protocol.encode_penalties(team, "1", "2")
    promoted = protocol.encode_penalties(team, "2", "2")
    t1 = next(t for t, f in sent if f == last)
    return next(t for t, f in sent if f == promoted and t > t1)


def three(b, team, first, second):
    """Three minors of ``team``: two run (``first`` and ``second`` seconds left), the third waits."""
    for n in (11, 12, 13):
        b.add_penalty(team, 2, n)
    b.edit_penalty(team, 0, remaining=first)
    b.edit_penalty(team, 1, remaining=second)
    assert [q.number for q in b.team(team).queue] == [13]


def test_ac1_after_a_promotion_the_board_gets_the_moved_up_penalty_every_second(rig):
    b, e, ft, sent = rig
    three(b, "home", 3, 90)
    b.start_clock()
    e.step()
    run(e, ft, 3.5)                                   # #11 expires at 3 s, #13 moves up into row 1
    assert [p.number for p in b.home.penalties] == [13, 12]
    promoted = protocol.encode_penalties("home", "2", "2")
    t0 = promotion(sent, "home")
    run(e, ft, 25)                                    # both rows stay in whole minutes ("2", "2") all the time
    frames = side(sent, b"g", t0)
    assert frames and all(f == promoted for _, f in frames)
    times = [t0] + [t for t, _ in frames]
    assert max(b2 - a for a, b2 in zip(times, times[1:])) <= 1.0 + 1e-6     # never a second without the picture
    assert times[-1] > ft.t - 1.0 - 1e-6


def test_ac2_a_lost_promotion_telegram_is_repaired_within_one_second(rig):
    b, e, ft, sent = rig
    three(b, "home", 3, 90)
    b.start_clock()
    e.step()
    run(e, ft, 3.5)
    promoted = protocol.encode_penalties("home", "2", "2")
    t0 = promotion(sent, "home")    # say this one never reached the board
    run(e, ft, 1.2)
    again = [t for t, f in side(sent, b"g", t0) if f == promoted]
    assert again and again[0] - t0 <= 1.0 + 1e-6      # the same picture again, so board and panel agree within 1 s


def test_ac3_a_power_play_goal_promotion_of_the_guest_repeats_too(rig):
    b, e, ft, sent = rig
    three(b, "guest", 50, 90)
    b.start_clock()
    e.step()
    run(e, ft, 2)
    b.goal("home")                                    # 5 on 3: ends the shortest guest minor, #13 moves up
    assert [p.number for p in b.guest.penalties] == [13, 12]
    run(e, ft, 0.1)
    promoted = protocol.encode_penalties("guest", "2", "2")
    t0 = next(t for t, f in sent if f == promoted)
    run(e, ft, 5)
    times = [t0] + [t for t, f in side(sent, b"h", t0) if f == promoted]
    assert len(times) >= 5
    assert max(b2 - a for a, b2 in zip(times, times[1:])) <= 1.0 + 1e-6


def test_no_penalty_left_the_clearing_telegram_goes_once_and_the_repeat_stops(rig):
    b, e, ft, sent = rig
    b.add_penalty("home", 2, 7)
    b.edit_penalty("home", 0, remaining=2)
    b.start_clock()
    e.step()
    run(e, ft, 2.5)                                   # it expired
    assert not b.home.penalties[0].active
    blank = protocol.encode_penalties("home", "", "")
    t0 = next(t for t, f in sent if f == blank)
    run(e, ft, 5)
    assert side(sent, b"g", t0) == []
