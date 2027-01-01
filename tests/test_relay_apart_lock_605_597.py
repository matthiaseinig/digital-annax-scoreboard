"""#605, #597: the hold of a resumed game held apart (``HoRelay.apart``, #442) and the board lock.

- #605 AC1: an ``apart()`` without the board lock, between the two halves of the hold ``resumed()`` sets, never ends the hold.
- #597 AC1, AC2: the clock-info and the game info wait for no config (or outbox) file under the board lock while a field is apart,
  as the sampler does not (#533). The outbox half of AC2 (``on_sheet``) is pinned in tests/test_relay_locks_625.py."""
import threading

import pytest
from test_horelay_restart_anchor import QUIET_S
from test_sampler_lock_533 import LIMIT, Journal, apart_relay, board_wait_during_a_write

from stadionuhr import config as config_mod
from stadionuhr.horelay import outbox as outbox_mod

# a write already in its fsync when the call begins, or one that begins once the files were asked (``_apart_look``: the link
# record twice and the outbox once): whatever is asked after that, under the board lock, would wait for it


def test_605_ac1_an_apart_without_the_board_lock_inside_resumed_keeps_the_hold(tmp_path, monkeypatch):
    """The first resume (no host game noted yet): scoresheet 2 is in force, game 7 was on scoresheet 1, so it is held apart. Between
    the hold's number and its host game another thread asks ``apart()`` without the board lock (gameinfo.py ``enabled``)."""
    relay, _config, board = apart_relay(tmp_path)
    relay._apart, relay._apart_host = None, ()
    relay.outbox.set_game_journal(7, 7)
    relay.outbox.note_sheet(7, "S1")
    relay._info_game = "S2"
    real, other = relay._host_game, []

    def host_game():
        if threading.current_thread() is threading.main_thread() and not other:
            other.append(threading.Thread(target=relay.apart, daemon=True))
            other[0].start()
            other[0].join(QUIET_S)                    # it decides now, or waits for the board lock this thread holds
        return real()
    monkeypatch.setattr(relay, "_host_game", host_game)
    with board.lock:
        relay.resumed()
    other[0].join(LIMIT)
    assert not other[0].is_alive()
    assert relay._apart == 7 and relay.apart(), "the hold ended for good: the sheet's teams go over the resumed game"


@pytest.mark.parametrize("which,skip", [("config", 0), ("config", 2), ("outbox", 0), ("outbox", 1)])
def test_597_ac1_the_clock_info_never_holds_the_board_lock_across_a_write_while_apart(tmp_path, monkeypatch, which, skip):
    relay, config, board = apart_relay(tmp_path)
    got_info = []
    relay._sample_once = lambda: got_info.append(relay._clock_info())      # the thread the helper watches
    if which == "config":
        got, waited = board_wait_during_a_write(relay, board, config, monkeypatch, config_mod,
                                                lambda: config.set("language", "de"), skip=skip)
    else:
        got, waited = board_wait_during_a_write(relay, board, relay.outbox, monkeypatch, outbox_mod,
                                                lambda: relay.outbox.set_last_stop(1), skip=skip)
    assert got, f"the board lock was held across a {which} write while the field is apart: waited {waited * 1000:.0f} ms"
    assert got_info == [None], "no clock-info of a game held apart"


class Read(Journal):
    """Also what the game info reads of the journal (``HoRelay._pi_game``)."""
    begun = True

    def top(self):
        return self.game


@pytest.mark.parametrize("skip", [0, 2])
def test_597_ac2_the_game_info_never_holds_the_board_lock_across_a_config_write_while_apart(tmp_path, monkeypatch, skip):
    relay, config, board = apart_relay(tmp_path)
    relay._journal = Read()
    relay.outbox.on_sheet("S1")                   # another one is named now: ``on_sheet`` asks for the Pi's game, held apart or not
    done = []

    def game_info():
        relay._on_game_info({"t": "game-info", "game": "S2"})
        done.append(True)
    relay._sample_once = game_info                  # the thread the helper watches
    got, waited = board_wait_during_a_write(relay, board, config, monkeypatch, config_mod,
                                            lambda: config.set("language", "de"), skip=skip)
    assert got, f"the board lock was held across a config write while the field is apart: waited {waited * 1000:.0f} ms"
    assert done and relay.apart()
