"""Upstream failures of one league (#247 review): a 5xx on a league's standings falls back to its schedule and blocks
no other league; only a 429 or an explicit Retry-After holds every request. 401/403 means a key problem only on
hockeydata. Fakes only, no network."""
import pytest
from hd_fakes import Net, ok

from stadionuhr import hdindex
from stadionuhr.hdindex import HdError, HdIndex, Resp

HO = "https://ho.example"


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def leagues(n=2):
    ix = HdIndex(key="", http=Net())
    return [d["id"] for d in ix.search_leagues("")[:n]]


def ho_index(net, clock=None, key=""):
    return HdIndex(key=key, http=net, ho_base=HO, clock=clock or Clock())


def team(tid, name, short):
    return {"id": tid, "name": name, "shortName": short}


def ho_schedule(*pairs):
    return ok({"data": {"divisionId": 1, "games": [
        {"id": "x", "home": team(*h), "away": team(*a)} for h, a in pairs]}, "meta": {}})


SCHEDULE = ho_schedule(((1, "EV Füssen", "EVF"), (2, "ESC Dorfen", "ESC")))


def test_a_5xx_on_the_standings_falls_back_to_the_schedule_of_that_league():
    a, _ = leagues()
    net = Net({f"/divisions/{a}/standings": Resp(502, None, b""), f"/divisions/{a}/schedule": SCHEDULE})
    ix = ho_index(net)
    r = ix.league(a)
    assert [t["name"] for t in r["teams"]] == ["ESC Dorfen", "EV Füssen"]
    assert ix.blocked_until == 0.0 and len(net.calls) == 2


def test_a_5xx_of_one_league_does_not_block_another_league():
    a, b = leagues()
    net = Net({f"/divisions/{a}/": Resp(502, None, b""),
               f"/divisions/{b}/standings": ok({"data": {"rows": [{"team": team(7, "EC Peiting", "ECP")}]}, "meta": {}})})
    ix = ho_index(net)
    with pytest.raises(HdError) as e:                  # standings and schedule both 502: that league fails
        ix.league(a)
    assert e.value.status == 502 and e.value.message == hdindex.MSG_DOWN.format(server="hockey-online", status=502)
    assert [t["name"] for t in ix.league(b)["teams"]] == ["EC Peiting"]


def test_a_5xx_with_retry_after_is_an_explicit_overload_and_blocks():
    a, b = leagues()
    clock = Clock()
    net = Net({f"/divisions/{a}/": Resp(503, 30.0, b""), f"/divisions/{b}/schedule": SCHEDULE})
    ix = ho_index(net, clock)
    with pytest.raises(HdError):
        ix.league(a)
    assert ix.blocked_until == clock.t + 30.0 and len(net.calls) == 1    # no schedule request while overloaded
    with pytest.raises(HdError) as e:
        ix.league(b)
    assert e.value.status == 429 and len(net.calls) == 1


def test_a_429_still_blocks_every_league():
    a, b = leagues()
    clock = Clock()
    net = Net({f"/divisions/{a}/standings": Resp(429, None, b""), f"/divisions/{b}/schedule": SCHEDULE})
    ix = ho_index(net, clock)
    with pytest.raises(HdError) as e:
        ix.league(a)
    assert e.value.status == 429 and ix.blocked_until == clock.t + hdindex.DEFAULT_RETRY_S and len(net.calls) == 1
    with pytest.raises(HdError) as e:
        ix.league(b)
    assert e.value.status == 429 and len(net.calls) == 1


def test_a_5xx_on_hockeydata_standings_also_falls_back_to_its_schedule():
    a, _ = leagues()
    sched = ok({"statusId": 1, "data": {"rows": [{"homeTeamId": 1, "homeTeamLongName": "EV Füssen",
                                                  "awayTeamId": 2, "awayTeamLongName": "ESC Dorfen"}]}})
    net = Net({"/Standings?": Resp(500, None, b""), "/Schedule?": sched})
    ix = ho_index(net, key="test-key-not-real")
    assert len(ix.league(a)["teams"]) == 2 and ix.blocked_until == 0.0


# ---- 401/403: a key problem only on hockeydata ------------------------------------------------------------------------

@pytest.mark.parametrize("status", [401, 403])
def test_401_403_from_hockey_online_names_the_service_and_the_status(status):
    a, _ = leagues()
    net = Net({"/divisions/": Resp(status, None, b"")})
    with pytest.raises(HdError) as e:
        ho_index(net).league(a)
    assert e.value.message == hdindex.MSG_STATUS.format(server="hockey-online", status=status)
    assert len(net.calls) == 1


@pytest.mark.parametrize("status", [401, 403])
def test_401_403_from_hockeydata_is_still_a_rejected_key(status):
    a, _ = leagues()
    net = Net({"/Standings?": Resp(status, None, b""), "/divisions/": SCHEDULE})
    ix = ho_index(net, key="test-key-not-real")
    assert len(ix.league(a)["teams"]) == 2 and ix.key_rejected is True


# ---- a schedule without a games list --------------------------------------------------------------------------------

@pytest.mark.parametrize("games", [None, "x", {"a": 1}, 3])
def test_a_schedule_whose_games_is_not_a_list_has_no_teams(games):
    a, _ = leagues()
    net = Net({"/standings": ok({"data": {"rows": []}, "meta": {}}),
               "/schedule": ok({"data": {"games": games}, "meta": {}})})
    with pytest.raises(HdError) as e:
        ho_index(net).league(a)
    assert e.value.status == 404 and e.value.message == "Diese Liga hat keine Mannschaften"
