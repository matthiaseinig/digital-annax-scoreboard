"""The HockeyOnline game matcher (stadionuhr/ho/match.py): pure, fixtures only."""
import pytest

from stadionuhr.eisplan.aliases import AliasTable
from stadionuhr.ho.match import AUTO, CHOOSE, NONE, PROPOSE, UNSYNCED, WINDOW_MS, LocalTeam, match_game

MIN = 60_000
REF = 1_795_458_600_000                      # the faceoff, epoch ms
HOME = LocalTeam("ESV Türkheim", ho_team_id="101", aliases=("ESVT",))
GUEST = LocalTeam("EC Südhafen", ho_team_id="12")


def team(hd_id, name, short=""):
    return {"name": name, "short": short, "color": None, "logo": None, "hd_id": str(hd_id) if hd_id else None}


def row(uuid="a" * 8 + "-0000-0000-0000-000000000001", *, home=(101, "ESV Türkheim"), guest=(12, "EC Südhafen"),
        offset=0, state="scheduled", league="Bayernliga"):
    return {"uuid": uuid, "date": "2026-11-23", "time": "19:30", "start_utc": REF + offset * MIN,
            "venue": "Eisstadion Türkheim", "state": state, "league": league,
            "home": team(*home), "guest": team(*guest)}


def run(rows, **kw):
    kw.setdefault("synced", True)
    return match_game(rows, kw.pop("home", HOME), kw.pop("guest", GUEST), kw.pop("ref", REF), **kw)


def test_one_strong_match_is_auto():
    r = run([row()])
    assert r.kind == AUTO and r.candidate.strong and not r.candidate.swapped
    assert r.candidate.reasons == ("home: id", "guest: id")


def test_names_without_ids_match_strong():
    r = run([row(home=(None, "ESV Türkheim"), guest=(None, "ec suedhafen"))], home=LocalTeam("ESV Türkheim"),
            guest=LocalTeam("EC Südhafen"))
    assert r.kind == AUTO and r.candidate.reasons == ("home: name", "guest: name")


def test_one_team_only_is_a_proposal():
    r = run([row(guest=(99, "EHC Fremd"))])
    assert r.kind == PROPOSE and not r.candidate.strong and r.candidate.reasons == ("home: id",)


def test_no_team_match_is_a_proposal():
    r = run([row(home=(7, "A"), guest=(8, "B"))])
    assert r.kind == PROPOSE and r.candidate.reasons == ()


def test_youth_and_adults_one_evening_picks_the_right_one():
    youth = row("y" * 8 + "-0000-0000-0000-000000000002", home=(55, "ESV Türkheim U13"), guest=(56, "EC Fremd U13"),
                offset=-45, league="U13")
    r = run([youth, row()])
    assert r.kind == AUTO and r.candidate.game["league"] == "Bayernliga"


def test_two_strong_games_the_operator_chooses():
    a, b = row("a" * 8 + "-0000-0000-0000-000000000001", offset=30), row("b" * 8 + "-0000-0000-0000-000000000002", offset=-10)
    r = run([a, b])
    assert r.kind == CHOOSE and [c.game["uuid"] for c in r.candidates] == [b["uuid"], a["uuid"]]


def test_two_weak_games_the_operator_chooses():
    r = run([row(guest=(9, "X")), row("c" * 8 + "-0000-0000-0000-000000000003", home=(8, "Y"), guest=(9, "X"))])
    assert r.kind == CHOOSE and len(r.candidates) == 2


def test_swapped_sides_flagged():
    r = run([row(home=(12, "EC Südhafen"), guest=(101, "ESV Türkheim"))])
    assert r.kind == AUTO and r.candidate.swapped and r.candidate.strong


def test_same_side_is_not_flagged_swapped():
    assert not run([row()]).candidate.swapped


@pytest.mark.parametrize("shift,kind", [(60, AUTO), (-60, AUTO), (90, AUTO), (91, NONE), (120, NONE), (-120, NONE)])
def test_faceoff_shifted(shift, kind):
    assert run([row(offset=shift)]).kind == kind


def test_window_constant_is_90_minutes():
    assert WINDOW_MS == 90 * MIN


def test_final_games_excluded():
    assert run([row(state="final")]).kind == NONE


def test_live_game_in_window_is_auto():
    assert run([row(state="live", offset=-30)]).kind == AUTO


def test_live_game_outside_window_is_a_candidate_but_never_auto():
    r = run([row(state="live", offset=-200)])
    assert r.kind == PROPOSE and not r.candidate.in_window and r.candidate.delta_ms == -200 * MIN


def test_live_game_bounded_both_ways():
    assert run([row(state="live", offset=-240)]).kind == PROPOSE
    assert run([row(state="live", offset=-241)]).kind == NONE
    assert run([row(state="live", offset=90)]).kind == AUTO
    assert run([row(state="live", offset=91)]).kind == NONE


def test_live_game_without_start_time_included_scheduled_not():
    live, sched = row(state="live"), row("d" * 8 + "-0000-0000-0000-000000000004")
    live["start_utc"] = sched["start_utc"] = None
    assert run([live]).kind == PROPOSE
    assert run([sched]).kind == NONE


def test_unknown_state_follows_the_window():
    assert run([row(state="unknown")]).kind == AUTO
    assert run([row(state="unknown", offset=200)]).kind == NONE


def test_no_candidates():
    assert run([]).kind == NONE and run([]).candidates == ()


def test_unsynced_clock_gives_no_proposals():
    r = run([row()], synced=False)
    assert r.kind == UNSYNCED and r.candidates == () and r.candidate is None


def test_confirmed_local_id_the_row_cannot_confirm_is_weak():
    r = run([row(home=(None, "ESV Türkheim"), guest=(None, "EC Südhafen"))])
    assert r.kind == PROPOSE and r.candidate.reasons == ("home: weak", "guest: weak")


def test_aliases_and_short_names_are_weak():
    home = LocalTeam("Türkheim", aliases=("TUR",))
    r = run([row(home=(None, "TUR"), guest=(None, "x", "EC SÜDHAFEN"))], home=home, guest=LocalTeam("EC Südhafen"))
    assert r.kind == PROPOSE and r.candidate.reasons == ("home: weak", "guest: weak") and not r.candidate.strong


def test_club_table_match_is_weak_never_strong():
    clubs = AliasTable()._index()
    home = LocalTeam("ESV Türkheim")
    r = run([row(home=(None, "ESVT"), guest=(12, "EC Südhafen"))], home=home, clubs=clubs)
    assert r.kind == PROPOSE and r.candidate.reasons == ("home: weak", "guest: id") and not r.candidate.strong
    assert run([row(home=(None, "ESVT"), guest=(12, "EC Südhafen"))], home=home).candidate.reasons == ("guest: id",)


def test_any_other_matching_candidate_makes_it_choose_and_all_are_returned():
    other = row("f" * 8 + "-0000-0000-0000-000000000009", guest=(99, "Fremd"), offset=10)
    nomatch = row("e" * 8 + "-0000-0000-0000-000000000008", home=(7, "A"), guest=(8, "B"))
    assert run([row(), other]).kind == CHOOSE
    r = run([row(), nomatch])
    assert r.kind == AUTO and len(r.candidates) == 2 and r.candidate.strong


def test_age_suffix_veto():
    assert run([row(home=(None, "ESV Türkheim U15"), guest=(None, "EC Südhafen U15"))],
               home=LocalTeam("ESV Türkheim"), guest=LocalTeam("EC Südhafen")).kind == PROPOSE


def test_id_beats_name_a_conflicting_id_is_no_match():
    r = run([row(guest=(77, "EC Südhafen"))])
    assert r.kind == PROPOSE and r.candidate.reasons == ("home: id",)


def test_guessed_id_is_weak_unless_the_names_are_equal():
    guest = LocalTeam("EC Südhafen", ho_team_id="12", id_guessed=True)
    r = run([row(guest=(77, "EC Südhafen"))], guest=guest)
    assert r.kind == AUTO and r.candidate.reasons == ("home: id", "guest: name")
    r = run([row(guest=(12, "Anderer Name"))], guest=guest)
    assert r.kind == PROPOSE and r.candidate.reasons == ("home: id", "guest: weak") and not r.candidate.strong


def test_input_rows_unchanged():
    rows = [row(), row("e" * 8 + "-0000-0000-0000-000000000005", offset=500)]
    before = [dict(r) for r in rows]
    run(rows)
    assert rows == before
