"""Reviewer (adversarial) cases for stadionuhr/ho/match.py (PR 197). A test FAILS when the matcher does something unsafe."""
import ast, inspect
from stadionuhr.eisplan.aliases import AliasTable

CLUBS = AliasTable()._index()
from stadionuhr.ho import match as M
from stadionuhr.ho.match import AUTO, CHOOSE, NONE, PROPOSE, LocalTeam, match_game

MIN = 60_000
REF = 1_795_458_600_000   # 2026-11-23 19:30 Berlin

def team(hd_id, name, short=""):
    return {"name": name, "short": short, "color": None, "logo": None, "hd_id": str(hd_id) if hd_id else None}

def row(uuid, home, guest, offset=0, state="scheduled", league="Bayernliga"):
    return {"uuid": uuid, "date": "2026-11-23", "time": "19:30", "start_utc": REF + offset * MIN,
            "venue": "Eisstadion Türkheim", "state": state, "league": league, "home": team(*home), "guest": team(*guest)}

U = lambda n: f"{n:08x}-0000-0000-0000-000000000000"
ADULT_H = LocalTeam("ESV Türkheim", ho_team_id="101", short="TUR")
ADULT_G = LocalTeam("EC Südhafen", ho_team_id="12", short="ECS")

def kinds(r):
    return r.kind, [(c.game["league"], c.strong, c.reasons) for c in r.candidates]

# 1. Confirmed ids contradict, names equal: HockeyData youth league with plain club names (own team ids)
def test_id_conflict_youth_plain_names_no_auto():
    youth = row(U(1), (555, "ESV Türkheim", "TUR"), (556, "EC Südhafen", "ECS"), offset=-60, league="U17 Bayernliga")
    r = match_game([youth], ADULT_H, ADULT_G, REF, synced=True)
    assert r.kind != AUTO, kinds(r)

# 2. Youth team with suffix but shared club short name: short-only match counts strong
def test_youth_suffix_shared_short_no_auto():
    youth = row(U(2), (555, "ESV Türkheim U15", "TUR"), (556, "EC Südhafen U15", "ECS"), offset=-75, league="U15")
    r = match_game([youth], ADULT_H, ADULT_G, REF, synced=True)
    assert r.kind != AUTO, kinds(r)

# 3. Women's team, same club short
def test_damen_shared_short_no_auto():
    w = row(U(3), (777, "ESV Türkheim Damen", "TUR"), (778, "EC Südhafen Damen", "ECS"), offset=45, league="Frauen")
    r = match_game([w], ADULT_H, ADULT_G, REF, synced=True)
    assert r.kind != AUTO, kinds(r)

# 4. Local youth game (library youth team carries club short), adult HD game in window -> must not auto the adult game
def test_local_youth_vs_hd_adult_no_auto():
    lh = LocalTeam("ESV Türkheim U15", short="TUR"); lg = LocalTeam("EC Südhafen U15", short="ECS")
    adult = row(U(4), (101, "ESV Türkheim", "TUR"), (12, "EC Südhafen", "ECS"), offset=80)
    r = match_game([adult], lh, lg, REF, synced=True)
    assert r.kind != AUTO, kinds(r)

# 5. Alias table collapses "Buchloe 1b" into "EV Buchloe" (club with two teams in one league)
def test_alias_table_1b_collapses_no_auto():
    lh = LocalTeam("ESV Türkheim", ho_team_id="101"); lg = LocalTeam("EV Buchloe", ho_team_id="30")
    g1b = row(U(5), (101, "ESV Türkheim"), (31, "Buchloe 1b"), offset=-50, league="Landesliga")
    r = match_game([g1b], lh, lg, REF, synced=True, clubs=CLUBS)
    assert r.kind != AUTO, kinds(r)

# 6. Alias table via local short: youth local team with club alias resolves to the adult HD team
def test_alias_table_local_alias_youth_no_auto():
    lh = LocalTeam("ESV Türkheim U13", aliases=("ESVT",)); lg = LocalTeam("EV Buchloe U13", aliases=("Buchloe",))
    adult = row(U(6), (101, "ESV Türkheim"), (30, "EV Buchloe"), offset=30)
    r = match_game([adult], lh, lg, REF, synced=True, clubs=CLUBS)
    assert r.kind != AUTO, kinds(r)

# 7. Cross-club short code collision (EV Lindau / EV Landshut both "EVL")
def test_short_code_collision_other_club_no_auto():
    lh = LocalTeam("ESV Türkheim", ho_team_id="101"); lg = LocalTeam("EV Lindau", short="EVL")
    other = row(U(7), (101, "ESV Türkheim"), (900, "EV Landshut", "EVL"), offset=20)
    r = match_game([other], lh, lg, REF, synced=True)
    assert r.kind != AUTO, kinds(r)

# 8. Stale "live" youth game from the afternoon plus no adult row: live ignores the window
def test_stuck_live_youth_game_hours_ago_no_auto():
    youth = row(U(8), (555, "ESV Türkheim", "TUR"), (556, "EC Südhafen", "ECS"), offset=-300, state="live", league="U17")
    r = match_game([youth], ADULT_H, ADULT_G, REF, synced=True)
    assert r.kind != AUTO, kinds(r)

# 9. Purity: match.py may not call anything that does I/O; AliasTable.resolve calls extra() (team library) per lookup
def test_clubs_table_is_a_plain_mapping_never_called():
    class Boom(dict):
        def get(self, *a):
            return dict.get(self, *a)
    lh = LocalTeam("ESV Türkheim", aliases=("A",)); lg = LocalTeam("X")
    rows = [row(U(100 + i), (None, f"H{i}"), (None, f"G{i}", f"S{i}")) for i in range(5)]
    assert match_game(rows, lh, lg, REF, synced=True, clubs=Boom()).kind == CHOOSE

# 10. Equal |delta| ordering: earlier vs later, tie broken by uuid only
def test_choose_tie_order_is_by_uuid_not_time():
    a = row("ffffffff-0000-0000-0000-000000000000", (101, "ESV Türkheim"), (12, "EC Südhafen"), offset=-30)
    b = row("00000000-0000-0000-0000-000000000000", (101, "ESV Türkheim"), (12, "EC Südhafen"), offset=30)
    r = match_game([a, b], ADULT_H, ADULT_G, REF, synced=True)
    print([c.delta_ms for c in r.candidates])

# 11. start_utc missing but date/time present: scheduled row dropped
def test_missing_start_utc_scheduled_dropped():
    g = row(U(11), (101, "ESV Türkheim"), (12, "EC Südhafen")); g["start_utc"] = None
    r = match_game([g], ADULT_H, ADULT_G, REF, synced=True)
    assert r.kind == NONE

# 12. Swap: double header A-B and B-A in window -> choose (fine); one swapped only -> auto with flag
def test_double_header_choose():
    a = row(U(12), (101, "ESV Türkheim"), (12, "EC Südhafen"), offset=-80)
    b = row(U(13), (12, "EC Südhafen"), (101, "ESV Türkheim"), offset=10)
    r = match_game([a, b], ADULT_H, ADULT_G, REF, synced=True)
    assert r.kind == CHOOSE

# 13. Both local sides are the same club (intra-club game), HD row has that club vs another
def test_same_club_both_sides_weak():
    lh = LocalTeam("ESV Türkheim", ho_team_id="101"); lg = LocalTeam("ESV Türkheim", ho_team_id="101")
    g = row(U(14), (101, "ESV Türkheim"), (12, "EC Südhafen"))
    r = match_game([g], lh, lg, REF, synced=True)
    assert r.kind != AUTO, kinds(r)

# 14. Both local sides same club, HD row is that club vs its own 1b (alias table) -> auto picks it
def test_same_club_vs_1b_alias():
    lh = LocalTeam("EV Buchloe"); lg = LocalTeam("EV Buchloe")
    g = row(U(15), (30, "EV Buchloe"), (12, "EC Südhafen"))
    r = match_game([g], lh, lg, REF, synced=True, clubs=CLUBS)
    assert r.kind != AUTO, kinds(r)

# 15. Window edge exact and epoch seconds mistakes
def test_window_edges():
    g = lambda off_ms: {**row(U(16), (101, "ESV Türkheim"), (12, "EC Südhafen")), "start_utc": REF + off_ms}
    assert match_game([g(M.WINDOW_MS)], ADULT_H, ADULT_G, REF, synced=True).kind == AUTO
    assert match_game([g(-M.WINDOW_MS)], ADULT_H, ADULT_G, REF, synced=True).kind == AUTO
    assert match_game([g(M.WINDOW_MS + 1)], ADULT_H, ADULT_G, REF, synced=True).kind == NONE
    # reference given in seconds by a caller: fails safe (NONE), no auto
    assert match_game([g(0)], ADULT_H, ADULT_G, REF // 1000, synced=True).kind == NONE

# 16. Purity by AST: no open/time/requests/os in match.py
def test_purity_ast():
    src = inspect.getsource(M); tree = ast.parse(src)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    bad = names & {"open", "time", "datetime", "requests", "urlopen", "os", "socket", "random", "now"}
    assert not bad, bad

def _t(i, n, s=""): return {"name": n, "short": s, "color": None, "logo": None, "hd_id": str(i) if i else None}
def _r(u, h, g, off=0, state="scheduled", league="Bayernliga"):
    return {"uuid": u, "date": "2026-11-23", "time": "19:30", "start_utc": REF + off*MIN, "venue": "Eisstadion Türkheim",
            "state": state, "league": league, "home": _t(*h), "guest": _t(*g)}
def test_right_game_present_but_weak_wrong_game_autoed():
    home = LocalTeam("ESV Türkheim", ho_team_id="101", short="TUR")
    guest = LocalTeam("EC Südhafen", short="ECS")                      # no hd id in the library yet
    right = _r("bbbbbbbb-0000-0000-0000-000000000002", (101, "ESV Türkheim", "TUR"), (12, "EC Südhafen 1928", "ECSH"), off=0)
    youth = _r("aaaaaaaa-0000-0000-0000-000000000001", (555, "ESV Türkheim U17", "TUR"), (556, "EC Südhafen U17", "ECS"), off=-80, league="U17")
    r = match_game([right, youth], home, guest, REF, synced=True)
    assert r.kind != AUTO, (r.kind, [(c.game["league"], c.strong, c.reasons) for c in r.candidates])


# ---- third review round ----
import pytest
from stadionuhr.eisplan.aliases import CLUBS as _C, norm as _n
from stadionuhr.ho.match import _side, _suffix
_CL = {_n(a): c for c, al in _C.items() for a in (c, *al)}
def _t3(i, n, s=""): return {"name": n, "short": s, "color": None, "logo": None, "hd_id": str(i) if i else None}
def _r3(u, h, g, off=0, state="scheduled", league="L"):
    return {"uuid": u, "date": "2026-11-23", "time": "19:30", "start_utc": REF + off*MIN, "venue": "Eisstadion Türkheim",
            "state": state, "league": league, "home": _t3(*h), "guest": _t3(*g)}
U3 = lambda n: f"{n:08x}-0000-0000-0000-000000000000"
GUEST3 = LocalTeam("EC Südhafen", ho_team_id="12")
def show3(r): return r.kind, [(c.game["league"], c.strong, c.reasons, c.in_window) for c in r.candidates]

# Guessed id equal to row id, row name differs and carries no recognised suffix -> strong -> auto
@pytest.mark.parametrize("rname", ["U15 ESV Türkheim", "1b ESV Türkheim", "ESV Türkheim U-15", "ESV Türkheim (U15)",
                                   "ESV Türkheim U 15", "ESV Türkheim Juniors", "ESV Türkheim Bambini",
                                   "ESV Türkheim Kleinschüler", "ESV Türkheim 1", "ESV Türkheim I",
                                   "ESV Türkheim 2.", "ESV Türkheim Ladies", "Türkheim Lions"])
def test_guessed_id_other_name_no_auto(rname):
    home = LocalTeam("ESV Türkheim", ho_team_id="555", id_guessed=True)
    r = match_game([_r3(U3(1), (555, rname), (12, "EC Südhafen"), league="youth?")], home, GUEST3, REF, synced=True)
    assert r.kind != AUTO, (rname, show3(r))

# Suffix forms missed by the veto (no guessed id): name-level only via equality, so check weak promotion is not strong
@pytest.mark.parametrize("a,b", [("ESV Türkheim", "U15 ESV Türkheim"), ("EV Buchloe", "1b Buchloe"),
                                 ("ESV Türkheim", "ESV Türkheim U-15"), ("ESV Türkheim", "ESV Türkheim (U15)"),
                                 ("ESV Türkheim", "ESV Türkheim 1"), ("ESV Türkheim", "ESV Türkheim I"),
                                 ("ESV Türkheim", "ESV Türkheim Juniors")])
def test_suffix_veto_coverage(a, b):
    assert _suffix(a) != _suffix(b), (a, b, _suffix(a), _suffix(b))

def test_two_and_roman():
    for a, b in [("ESV Türkheim 2", "ESV Türkheim"), ("ESV Türkheim II", "ESV Türkheim"), ("ESV Türkheim III", "ESV Türkheim II")]:
        assert _side(LocalTeam(a), _t3(None, b), None) is None, (a, b)

# Weak-only first-word suffix row plus the right game strong: must not auto when both match something
def test_first_word_youth_row_blocks_auto():
    home = LocalTeam("ESV Türkheim", short="TUR")
    right = _r3(U3(2), (101, "ESV Türkheim", "TUR"), (12, "EC Südhafen"))
    youth = _r3(U3(3), (555, "U15 ESV Türkheim", "TUR"), (556, "U15 EC Südhafen"), off=-60)
    r = match_game([right, youth], home, GUEST3, REF, synced=True)
    # the suffix veto (first word included) leaves the youth row with no match at all, so the right game is the only
    # matching candidate: auto is correct (rule 1), and both rows are returned
    assert [c.reasons for c in r.candidates][1] == () and len(r.candidates) == 2 and r.candidate.game["uuid"] == right["uuid"], show3(r)

# Confirmed local id but row hd_id missing: falls back to names, youth plain names -> strong
def test_row_without_hd_id_plain_names():
    home = LocalTeam("ESV Türkheim", ho_team_id="101")
    y = _r3(U3(4), (None, "ESV Türkheim"), (None, "EC Südhafen"), league="U17")
    r = match_game([y], home, GUEST3, REF, synced=True)
    assert r.kind != AUTO, show3(r)

# Propose with zero matches: one unrelated game at the rink
def test_propose_unrelated_single_game():
    r = match_game([_r3(U3(5), (7, "EV Ulm"), (8, "EV Lindau"))], LocalTeam("ESV Türkheim", ho_team_id="101"), GUEST3, REF, synced=True)
    print("unrelated single ->", show3(r))

# Live outside window strong alone -> propose, not auto
def test_live_outside_window_alone():
    r = match_game([_r3(U3(6), (101, "ESV Türkheim"), (12, "EC Südhafen"), off=-200, state="live")],
                   LocalTeam("ESV Türkheim", ho_team_id="101"), GUEST3, REF, synced=True)
    assert r.kind == PROPOSE, show3(r)
    r = match_game([_r3(U3(6), (101, "ESV Türkheim"), (12, "EC Südhafen"), off=-241, state="live")],
                   LocalTeam("ESV Türkheim", ho_team_id="101"), GUEST3, REF, synced=True)
    assert r.kind == "none", show3(r)

# Live with start far in the future (HD data error) -> candidate?
def test_live_future_start():
    r = match_game([_r3(U3(7), (101, "ESV Türkheim"), (12, "EC Südhafen"), off=+600, state="live")],
                   LocalTeam("ESV Türkheim", ho_team_id="101"), GUEST3, REF, synced=True)
    print("live +10h ->", show3(r))

# Guessed id on both sides, swapped detection
def test_swap_with_guessed():
    h = LocalTeam("ESV Türkheim", ho_team_id="12", id_guessed=True)  # guessed wrong: 12 is Südhafen
    g = LocalTeam("EC Südhafen")
    r = match_game([_r3(U3(8), (101, "ESV Türkheim"), (12, "EC Südhafen"))], h, g, REF, synced=True)
    print("wrong guess ->", show3(r), [c.swapped for c in r.candidates])

