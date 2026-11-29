"""hockey-online P1 (read only): references, strict reading, game copy, library writer and read cadence
(stadionuhr/ho). Strict fake server, no network."""
import hashlib
import json

import pytest

from stadionuhr import teams
from stadionuhr.ho import parse
from stadionuhr.ho.client import HoClient, HoError, HoResp
from stadionuhr.ho.service import Hooks, HoService
from tests.ho_fakes import BASE, GAME_UUID, PUBLIC_ID, FakeHo, player, report, snapshot


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeHooks(Hooks):
    def __init__(self, library=None):
        self.library, self.crests, self.applied, self.running, self.pushes = library, {}, [], False, 0

    def store_crest(self, data):
        cid = hashlib.sha256(data).hexdigest()[:16]
        new = cid not in self.crests
        self.crests[cid] = data
        return cid, new

    def apply_sides(self, copy, clubs):
        self.applied.append((copy["teams"], clubs))

    def clock_running(self):
        return self.running

    def changed(self):
        self.pushes += 1


def rig(tmp_path, *, library=True, fake=None):
    fake = fake or FakeHo()
    clock = Clock()
    lib = teams.TeamLibrary(tmp_path / "teams.json") if library else None
    hooks = FakeHooks(lib)
    svc = HoService(tmp_path, client=HoClient(BASE, http=fake, clock=clock), hooks=hooks, clock=clock,
                    wall=lambda: 1_795_000_000.0)
    return svc, fake, hooks, clock


# ---- references and strict reading ----------------------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    (PUBLIC_ID, {"public_id": PUBLIC_ID}),
    (GAME_UUID.upper(), {"uuid": GAME_UUID}),
    (f"https://my.hockeyonline.app/live/{PUBLIC_ID}", {"public_id": PUBLIC_ID}),
    (f"https://deb-online.live/game/{GAME_UUID}/report", {"uuid": GAME_UUID}),
    (f"  {PUBLIC_ID}  ", {"public_id": PUBLIC_ID}),
])
def test_references(text, want):
    assert parse.parse_ref(text) == want


@pytest.mark.parametrize("text", ["", "abc", "x" * 23, "https://my.hockeyonline.app/live/short", "../../etc/passwd"])
def test_bad_references_are_refused(text):
    with pytest.raises(ValueError):
        parse.parse_ref(text)


def test_untrusted_snapshot_fields_are_cleaned():
    body = snapshot(home={"name": "EV\x00 Nord\u200bstadt\n" + "x" * 80, "short": "NORDSTADT-LANG", "bg": "red",
                          "colorsChosen": True, "logo": "/logos/up/5/" + "a" * 64 + ".jpg"},
                    away={"name": 7, "short": None, "bg": "#0B2A5B", "colorsChosen": False, "logo": "https://evil/x.png"},
                    goals=[{"id": "g1", "side": "away", "time": 312, "period": "1", "scorer": player(1, "A", "B", 9),
                            "score": "0:1"}, {"side": "nowhere", "time": 5}, {"side": "home", "time": "12"}])
    live = parse.read_live(body)
    h, g = live["teams"]["home"], live["teams"]["guest"]
    assert h["name"].startswith("EV Nordstadt") and len(h["name"]) == parse.NAME_MAX
    assert h["short"] == "NORDSTADT-LA" and h["color"] is None and h["logo"] is None      # jpg upload: no crest
    assert g == {"name": "", "short": "", "color": None, "logo": None, "hd_id": None}     # colours not chosen: none
    assert [e["side"] for e in live["events"]] == ["guest"] and live["events"][0]["n"] == 9


def test_a_wrong_answer_is_bad_answer():
    for bad in (None, [], {"snapshot": {"v": 2}}, {"snapshot": "x"}):
        with pytest.raises(HoError) as e:
            parse.read_live(bad)
        assert e.value.code == "bad_answer"
    with pytest.raises(HoError):
        parse.read_report({"kind": "other", "header": {}})


def _png(w=64, h=64, pad=300):
    """Signature, an IHDR chunk declaring w x h, filler and IEND (crest_ok checks the header, never decodes)."""
    import struct
    import zlib
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    chunk = struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    return b"\x89PNG\r\n\x1a\n" + chunk + b"x" * pad + b"\x00\x00\x00\x00IEND\xaeB`\x82"


@pytest.mark.parametrize("data,ok", [
    (_png(), True),
    (_png(pad=60), False),                                                                # placeholder size
    (b"\xff\xd8\xff\xe0" + b"x" * 400, False),                                           # a JPEG
    (_png()[:-12], False),                                                                # cut off: no IEND
    (_png(pad=1024 * 1024), False),                                                       # over 1 MB
    (b"\x89PNG\r\n\x1a\n" + b"x" * 300 + b"\x00\x00\x00\x00IEND\xaeB`\x82", False),      # no IHDR first
    (_png(2048, 1024), True),                                                             # 2 megapixels, sides <= 2048
    (_png(2049, 16), False),                                                              # a side over 2048
    (_png(16, 4096), False),
    (_png(2048, 2048), False),                                                            # 4.2 megapixels
    (_png(0, 64), False),                                                                 # no pixels
    (_png(0xFFFFFFFF, 0xFFFFFFFF), False),                                                # a decompression bomb header
])
def test_crests_are_checked_from_the_bytes(data, ok):
    assert parse.crest_ok(data) is ok


# ---- link, game copy, restart ---------------------------------------------------------------------------------------
def test_link_by_public_id_writes_the_copy_and_the_library(tmp_path):
    svc, fake, hooks, _ = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot(guid=GAME_UUID)
    fake.games[GAME_UUID] = report()
    st = svc.link({"public_id": PUBLIC_ID})
    assert st["linked"] and not st["live"] and st["teams"]["home"]["players"] == 2 and st["teams"]["home"]["goalies"] == 1
    assert st["teams"]["home"]["crest"] and st["teams"]["guest"]["crest"]
    copy = json.loads((tmp_path / "ho" / f"p_{PUBLIC_ID}" / "game.json").read_text())
    assert copy["teams"]["home"]["name"] == "EV Nordstadt" and copy["teams"]["home"]["hd_id"] == "11"
    assert copy["lineups"]["home"][0] == {"n": 30, "name": "Jan Müller", "goalie": True, "starting": True, "pos": "G"}
    assert "etags" in copy and "etags" not in svc.game()
    lib = hooks.library
    home = lib.get(lib.key_for("EV Nordstadt"))
    guest = lib.get(lib.key_for("EC Südhafen"))
    assert home["short"] == "NORD" and home["color"] == "#c8102e" and home["crest"] and home["ho_team_id"] == "11"
    assert guest["color_away"] == "#0b2a5b"                      # the guest's game colour is its away jersey
    assert set(home["ho"]) == {"short", "crest", "color_home"} and home["manual"] == []
    assert hooks.applied and set(hooks.applied[-1][1]) == {"home", "guest"}
    assert fake.count("/logos/team/") == 2


def test_a_game_that_is_not_published_is_refused_and_nothing_changes(tmp_path):
    svc, _fake, hooks, _ = rig(tmp_path)
    with pytest.raises(HoError) as e:
        svc.link({"public_id": PUBLIC_ID})
    assert e.value.code == "not_found" and svc.status() == {"linked": False}
    assert not (tmp_path / "ho" / "current.json").exists() and hooks.library.all() == []


def test_the_link_survives_a_restart(tmp_path):
    svc, fake, _, _ = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    again, _, _, _ = rig(tmp_path, fake=fake)
    st = again.status()
    assert st["linked"] and st["teams"]["guest"]["name"] == "EC Südhafen" and st["polling"]
    again.unlink()
    assert not (tmp_path / "ho" / "current.json").exists()
    assert rig(tmp_path, fake=fake)[0].status() == {"linked": False}


def test_manual_fields_are_never_overwritten(tmp_path):
    svc, fake, hooks, _ = rig(tmp_path)
    lib = hooks.library
    e = lib.create("EV Nordstadt", short="EVN", color="#00aa00", manual=["short"], color_custom=True)
    lib.update(e["id"], crest="0123456789abcdef", manual_add=("crest",))
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    e = lib.get(e["id"])
    assert (e["short"], e["color"], e["crest"]) == ("EVN", "#00aa00", "0123456789abcdef")
    assert e["ho_team_id"] == "11" and e["ho"] == []
    lib.clear_manual(e["id"], "short")
    svc.refresh()
    e = lib.get(e["id"])
    assert e["short"] == "NORD" and e["ho"] == ["short"] and e["color"] == "#00aa00"


def test_a_long_short_name_stays_in_the_copy_and_never_in_the_library(tmp_path):
    svc, fake, hooks, _ = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot(home={"name": "EV Nordstadt", "short": "NORDSTADT", "bg": "#c8102e",
                                          "colorsChosen": True, "logo": "/logos/team/11.png"})
    svc.link({"public_id": PUBLIC_ID})
    assert svc.game()["teams"]["home"]["short"] == "NORDSTADT"
    assert hooks.library.get(hooks.library.key_for("EV Nordstadt"))["short"] == "NORDS"


def test_a_test_game_never_writes_the_library(tmp_path):
    svc, fake, hooks, _ = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID}, test="manual-test")
    assert hooks.library.all() == [] and svc.status()["test"] == "manual-test"
    assert (tmp_path / "ho" / "test" / f"p_{PUBLIC_ID}" / "game.json").exists()


def test_a_refused_crest_leaves_the_team_without_one(tmp_path):
    fake = FakeHo()
    fake.logos = {11: b"\xff\xd8\xff" + b"x" * 500, 12: b"tiny"}
    svc, _, hooks, _ = rig(tmp_path, fake=fake)
    fake.live[PUBLIC_ID] = snapshot()
    st = svc.link({"public_id": PUBLIC_ID})
    assert st["teams"]["home"]["crest_status"] == "refused" and st["teams"]["guest"]["crest_status"] == "refused"
    assert hooks.crests == {} and all(e["crest"] is None for e in hooks.library.all())


def test_link_by_uuid_reads_the_league_game(tmp_path):
    svc, fake, _hooks, _ = rig(tmp_path)
    fake.games[GAME_UUID] = report(state="live")
    st = svc.link({"uuid": GAME_UUID})
    assert st["live"] and st["state"] == "live" and st["teams"]["home"]["short"] == "NOR"
    assert fake.count("/api/live/") == 0


# ---- cadence and budget ---------------------------------------------------------------------------------------------
def test_etag_reads_send_if_none_match_and_304_changes_nothing(tmp_path):
    svc, fake, hooks, clock = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    pushes = hooks.pushes
    clock.t += 30
    svc.poll_once()
    url, headers = fake.calls[-1]
    assert "/api/live/v1/" in url and headers.get("If-None-Match", "").startswith('W/"')
    assert hooks.pushes == pushes                                # 304: nothing changed, nothing pushed


def test_a_429_stops_every_read_until_retry_after(tmp_path):
    svc, fake, _, clock = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    n = len(fake.calls)
    fake.fail = [HoResp(429, None, 120.0, b"")]
    clock.t += 30
    svc.poll_once()
    assert svc.status()["error"] == "busy" and len(fake.calls) == n + 1
    for _ in range(3):
        clock.t += 30
        svc.poll_once()
    assert len(fake.calls) == n + 1                              # nothing sent before Retry-After
    clock.t += 60
    svc.poll_once()
    assert len(fake.calls) == n + 2 and svc.status()["error"] is None


def test_a_429_of_a_schedule_request_backs_off_schedules_only(tmp_path):
    svc, fake, _, clock = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    fake.fail = [HoResp(429, None, 120.0, b"")]
    with pytest.raises(HoError) as e:
        svc.client.schedule(5)
    assert e.value.code == "busy"
    n = len(fake.calls)
    with pytest.raises(HoError) as e:
        svc.client.schedule(5)
    assert e.value.blocked and len(fake.calls) == n               # schedules wait for Retry-After
    clock.t += 30
    svc.poll_once()
    assert len(fake.calls) == n + 1 and svc.status()["error"] is None     # the linked game's snapshot is read
    fake.fail = [HoResp(429, None, 120.0, b"")]
    clock.t += 30
    svc.poll_once()
    assert svc.status()["error"] == "busy"                         # a 429 of the snapshot still holds every kind
    with pytest.raises(HoError) as e:
        svc.client.schedule(6)
    assert e.value.blocked


def test_an_unknown_player_reads_the_report_at_most_once_a_minute(tmp_path):
    svc, fake, _, clock = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot(guid=GAME_UUID, phase="running")
    fake.games[GAME_UUID] = report(state="live")
    svc.link({"public_id": PUBLIC_ID})
    reads = fake.count("/api/hd/v1/games/")
    fake.live[PUBLIC_ID] = snapshot(guid=GAME_UUID, phase="running", seq=2,
                                    goals=[{"id": "g9", "side": "home", "time": 100, "period": "1",
                                            "scorer": player(9, "Neu", "Spieler", 88), "score": "1:0"}])
    for _ in range(5):
        clock.t += 10
        svc.poll_once()
    assert fake.count("/api/hd/v1/games/") == reads + 1


def test_final_stops_polling(tmp_path):
    svc, fake, _, clock = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot(phase="running")
    svc.link({"public_id": PUBLIC_ID})
    fake.live[PUBLIC_ID] = snapshot(phase="final", seq=9)
    clock.t += 30
    assert svc.poll_once() is None and svc.status()["final"]
    n = len(fake.calls)
    clock.t += 3600
    svc.poll_once()
    assert len(fake.calls) == n


def test_request_budget_of_a_simulated_game(tmp_path):
    """About 700 requests per game (30 min pregame, 60 min running clock, 75 min stopped and
    breaks). Pinned so a cadence change that costs more is seen."""
    svc, fake, hooks, clock = rig(tmp_path)
    fake.live[PUBLIC_ID] = snapshot(guid=GAME_UUID)
    fake.games[GAME_UUID] = report()
    svc.link({"public_id": PUBLIC_ID})
    seq = 1

    def run(minutes, running):
        nonlocal seq
        hooks.running = running
        end = clock.t + minutes * 60
        while clock.t < end:
            clock.t += 1
            if int(clock.t) % 20 == 0:                           # the scorekeeper's device posts often
                seq += 1
                fake.live[PUBLIC_ID] = snapshot(guid=GAME_UUID, phase="running" if running else "intermission", seq=seq)
            svc.poll_once()
    run(30, False)
    for _ in range(3):
        run(20, True)
        run(5, False)
    run(15, False)
    run(15, False)
    total = len(fake.calls)
    assert 450 <= total <= 750, total
    assert fake.count("/api/hd/v1/games/") <= 40


# ---- a crest that keeps failing -------------------------------------------------------------------------------------
def _failing_crest(fake, mode):
    """The transport of ``fake`` with crest 11 failing for good: an oversize body (what HoHttp raises past
    MAX_CREST_BYTES) or a 503."""
    def http(url, headers=None, max_bytes=0):
        if "/logos/team/11" in url:
            fake.calls.append((url, {}))
            if mode == "oversize":
                raise HoError("bad_answer", "Antwort zu groß")
            return HoResp(503, None, None, b"")
        return fake(url, headers, max_bytes)
    return http


@pytest.mark.parametrize("mode", ["oversize", "5xx"])
def test_a_crest_that_keeps_failing_stays_in_the_request_budget(tmp_path, mode):
    fake = FakeHo()
    fake.live[PUBLIC_ID] = snapshot(phase="running")
    clock = Clock()
    hooks = FakeHooks(None)
    hooks.running = True
    svc = HoService(tmp_path, client=HoClient(BASE, http=_failing_crest(fake, mode), clock=clock), hooks=hooks,
                    clock=clock, wall=lambda: 1_795_000_000.0)
    st = svc.link({"public_id": PUBLIC_ID})
    assert st["teams"]["home"]["crest_status"] == "error" and st["crest_error"]   # shown briefly
    snaps = fake.count("/api/live/v1/")
    for _ in range(3600):                                         # one hour with the clock running
        clock.t += 1
        svc.poll_once()
    assert fake.count("/logos/team/11") <= 1 + 4                  # the link, then at most every 15 minutes
    assert fake.count("/api/live/v1/") - snaps >= 350             # the snapshot cadence (10 s) never waits for the crest
    assert svc.status()["teams"]["guest"]["crest_status"] == "ok"  # the other crest is not held back for good
    clock.t += 61
    assert svc.status()["crest_error"] is None                    # "briefly": gone a minute after the last try
    n = fake.count("/logos/team/11")
    svc.refresh()                                                 # "Aktualisieren" tries the crest at once
    assert fake.count("/logos/team/11") == n + 1


def test_a_5xx_on_a_crest_never_blocks_the_snapshot(tmp_path):
    fake = FakeHo()
    fake.live[PUBLIC_ID] = snapshot(phase="running")
    clock = Clock()
    client = HoClient(BASE, http=_failing_crest(fake, "5xx"), clock=clock)
    svc = HoService(tmp_path, client=client, hooks=FakeHooks(None), clock=clock, wall=lambda: 1_795_000_000.0)
    svc.link({"public_id": PUBLIC_ID})
    clock.t += 10
    status, _, _ = client.snapshot(PUBLIC_ID)
    assert status in (200, 304)
    with pytest.raises(HoError):                                   # the crest route itself backs off
        client.crest("/logos/team/11.png")
    assert fake.count("/logos/team/11") == 1


# ---- aliases of a confirmed link --------------------------------
def test_a_link_adds_the_ho_long_name_but_never_the_short_name_as_an_alias_of_a_club_found_by_id(tmp_path):
    svc, fake, hooks, _ = rig(tmp_path)
    lib = hooks.library
    e = lib.create("Nordstadt Wölfe", short="NWO", ho_team_id="11", aliases=["Hand"])
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    assert lib.get(e["id"])["aliases"] == ["Hand", "EV Nordstadt"]                       # NORD (the short name) is not
    svc.refresh()
    assert lib.get(e["id"])["aliases"] == ["Hand", "EV Nordstadt"]                       # nothing is added twice
    assert [c["name"] for c in lib.all() if c["id"] == e["id"]] == ["Nordstadt Wölfe"]


def test_a_club_found_only_by_the_short_name_gets_no_alias(tmp_path):
    """The short-name fallback of find_hd is a guess; only an id, the name, an abbreviation or an alias confirm."""
    svc, fake, hooks, _ = rig(tmp_path)
    lib = hooks.library
    e = lib.create("Nordstadt Wölfe", abbr="NORD")
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    assert lib.get(e["id"])["aliases"] == [] and lib.get(e["id"])["ho_team_id"] == "11"


def test_a_club_found_by_its_abbreviation_or_alias_text_gets_the_long_name(tmp_path):
    svc, fake, hooks, _ = rig(tmp_path)
    lib = hooks.library
    e = lib.create("Nordstadt Wölfe", aliases=["EV Nordstadt"])
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    assert lib.get(e["id"])["aliases"] == ["EV Nordstadt"]                               # found by the alias: no repeat


def test_a_link_never_moves_an_alias_another_club_owns_and_a_new_club_gets_none(tmp_path):
    svc, fake, hooks, _ = rig(tmp_path)
    lib = hooks.library
    mine = lib.create("Nordstadt Wölfe", ho_team_id="11")
    lib.create("Rivalen", aliases=["EV Nordstadt"])
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    assert lib.get(mine["id"])["aliases"] == []
    south = lib.get(lib.key_for("EC Südhafen"))
    assert south["aliases"] == []


def test_a_test_link_adds_no_alias(tmp_path):
    svc, fake, hooks, _ = rig(tmp_path)
    mine = hooks.library.create("Nordstadt Wölfe", ho_team_id="11")
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID}, test="manual-test")
    assert hooks.library.get(mine["id"])["aliases"] == []


def test_a_background_poll_adds_no_alias_only_connect_and_refresh_do(tmp_path):
    svc, fake, hooks, clock = rig(tmp_path)
    lib = hooks.library
    mine = lib.create("Nordstadt Wölfe", ho_team_id="11")
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    lib.update(mine["id"], aliases=[])
    fake.live[PUBLIC_ID] = snapshot(seq=2, home={"name": "EV Nordstadt", "short": "NORX", "bg": "#c8102e", "fg": "#ffffff",
                                                 "colorsChosen": True, "logo": "/logos/team/11.png"})
    clock.t += 30
    svc.poll_once()
    assert svc.game()["teams"]["home"]["short"] == "NORX" and lib.get(mine["id"])["aliases"] == []
    svc.refresh()
    assert lib.get(mine["id"])["aliases"] == ["EV Nordstadt"]


def test_an_id_filled_by_a_guess_confirms_nothing_until_the_user_confirms_the_club(tmp_path):
    """A club linked by the short-name guess carries ``id_guessed``: the next connect or refresh finds it by that id and
    still adds no alias; a confirmation (the editor's save) clears the flag and the next refresh adds it."""
    svc, fake, hooks, _ = rig(tmp_path)
    lib = hooks.library
    e = lib.create("Nordstadt Wölfe", abbr="NORD")
    fake.live[PUBLIC_ID] = snapshot()
    svc.link({"public_id": PUBLIC_ID})
    assert lib.get(e["id"])["ho_team_id"] == "11" and lib.get(e["id"])["id_guessed"] is True
    svc.refresh()
    assert lib.get(e["id"])["aliases"] == []
    lib.update(e["id"], id_guessed=False)
    svc.refresh()
    assert lib.get(e["id"])["aliases"] == ["EV Nordstadt"]
