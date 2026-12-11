"""Hockeydata teams per league (stadionuhr/hdindex.py), the dominant colour of a crest, and the transport. Fakes only."""
import json
import threading
from email import utils as email_utils
from http import client as http_client

import pytest
from hd_fakes import SCHEDULE, STANDINGS, Net, envelope, ok, png, red_on_white

from stadionuhr import crests, hdindex
from stadionuhr.hdindex import HdError, HdHttp, HdIndex, Resp

KEY = "test-key-not-real"
BAYERNLIGA = next(d["id"] for d in HdIndex(key="").search_leagues("bayernliga"))


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def index(tmp_path=None, net=None, key=KEY, **kw):
    return HdIndex(None if tmp_path is None else tmp_path / "hd-teams.json", key=key, http=net or Net(), clock=kw.pop("clock", Clock()),
                   logo_dir=None if tmp_path is None else tmp_path / "hd-logos", **kw)


def hd_net(**routes):
    return Net({"/Standings?": envelope(STANDINGS), "/Schedule?": envelope(SCHEDULE), **routes})


# ---- catalogue ---------------------------------------------------------------------------------------------

def test_league_catalogue_is_bundled_and_searchable_offline():
    ix = HdIndex(key="", http=Net())
    assert len(ix._div) == 285
    labels = [d["label"] for d in ix.search_leagues("bayernliga")]
    assert labels and all("bayernliga" in x.lower() for x in labels)
    assert [d["label"] for d in ix.search_leagues("Landesliga bayern")]
    assert ix.search_leagues("zzzzzz") == [] and len(ix.search_leagues("")) == 60


# ---- league load, long and short names, cache ------------------------------------------------------------------

def test_league_imports_long_and_short_names_and_never_invents_a_short_name():
    net = hd_net()
    r = index(net=net).league(BAYERNLIGA)
    by = {t["id"]: t for t in r["teams"]}
    assert by[11] == {"id": 11, "name": "EHC Klostersee Grafing Wölfe", "short": "EHK"}
    assert by[13] == {"id": 13, "name": "TEV Miesbach", "short": ""} and len(r["teams"]) == 3       # duplicate id dropped
    assert r["cached"] is False and len(net.calls) == 1


def test_request_shape_key_referer_and_headers():
    net = hd_net()
    index(net=net).league(BAYERNLIGA)
    url, headers = net.calls[0]
    assert url.startswith("https://api.hockeydata.net/data/ebel/Standings?")
    for part in (f"apiKey={KEY}", "sport=icehockey", f"divisionId={BAYERNLIGA}", "lang=de", "referer=deb-online.live", "timestamp="):
        assert part in url
    assert headers == {"Accept": "application/json", "Referer": "deb-online.live"}


def test_schedule_is_the_fallback_when_standings_has_no_rows():
    net = hd_net(**{"/Standings?": envelope({"rows": []})})
    r = index(net=net).league(BAYERNLIGA)
    assert [t["short"] for t in r["teams"]] == ["EVF", "SCR"] or {t["name"] for t in r["teams"]} == {"EV Füssen", "SC Riessersee"}
    assert [c[0].split("/")[-1].split("?")[0] for c in net.calls] == ["Standings", "Schedule"]


def test_cached_league_makes_no_request_at_any_age_until_refreshed(tmp_path):
    net, clock = hd_net(), Clock()
    ix = index(tmp_path, net, clock=clock)
    ix.league(BAYERNLIGA)
    clock.t += 10 * 365 * 86400                                   # ten years: no expiry, no refetch
    r = ix.league(BAYERNLIGA)
    assert r["cached"] is True and len(net.calls) == 1
    again = index(tmp_path, net, clock=clock)                      # and after a restart
    assert again.league(BAYERNLIGA)["cached"] is True and len(net.calls) == 1
    r = again.league(BAYERNLIGA, refresh=True)                     # only "Liste aktualisieren" fetches again
    assert r["cached"] is False and len(net.calls) == 2 and r["fetched_at"] == clock.t


def test_cache_file_is_written_atomically_with_both_names(tmp_path):
    index(tmp_path, hd_net()).league(BAYERNLIGA)
    raw = json.loads((tmp_path / "hd-teams.json").read_text(encoding="utf-8"))
    assert {t["short"] for t in raw["leagues"][str(BAYERNLIGA)]["teams"]} == {"EHK", "ESV", ""}
    assert [p.name for p in tmp_path.iterdir() if p.is_file()] == ["hd-teams.json"]


def test_cache_cap_is_100_leagues_least_recently_used_goes_first(tmp_path, monkeypatch):
    assert hdindex.MAX_LEAGUES == 100
    monkeypatch.setattr(hdindex, "MAX_LEAGUES", 3)
    clock = Clock()
    ix = index(tmp_path, hd_net(), clock=clock)
    ids = [d["id"] for d in ix.search_leagues("")][:5]
    for i in ids[:3]:
        clock.t += 1
        ix.league(i)
    clock.t += 1
    ix.league(ids[0])                                              # opened again: now the youngest
    clock.t += 1
    ix.league(ids[3])
    clock.t += 1
    ix.league(ids[4])
    assert sorted(ix._leagues) == sorted(str(i) for i in (ids[0], ids[3], ids[4]))
    assert sorted(json.loads((tmp_path / "hd-teams.json").read_text())["leagues"]) == sorted(ix._leagues)


def test_a_failed_load_serves_nothing_for_a_new_league_and_the_error_for_a_refresh():
    net = hd_net(**{"/Standings?": Resp(502, None, b""), "/Schedule?": Resp(502, None, b"")})   # both sources fail
    ix = index(net=net)
    with pytest.raises(HdError):
        ix.league(BAYERNLIGA)
    with pytest.raises(HdError) as e:
        ix.league(99999999)
    assert e.value.status == 404


# ---- backends ------------------------------------------------------------------------------------------------

def test_without_a_key_the_keyless_hockey_online_route_is_used():
    net = Net({"/standings": ok({"divisionId": 1, "rows": [
        {"team": {"id": 5, "name": "EV Füssen", "shortName": "EVF", "logo": "/logos/team/5.png"}},
        {"team": {"id": 6, "name": "TEV Miesbach", "shortName": "TEV Miesbach", "logo": "/logos/team/6.png"}}]})})
    r = index(net=net, key="", ho_base="https://ho.example").league(BAYERNLIGA)
    assert net.calls[0][0] == f"https://ho.example/api/hd/v1/divisions/{BAYERNLIGA}/standings"
    assert [(t["name"], t["short"]) for t in r["teams"]] == [("EV Füssen", "EVF"), ("TEV Miesbach", "")]


@pytest.mark.parametrize("rejection", [Resp(401, None, b""), Resp(403, None, b""), envelope(None, status=3, msg="x"),
                                       envelope(None, status=0, msg="Invalid ApiKey")])
def test_a_rejected_key_falls_back_to_hockey_online_and_is_not_sent_again(rejection):
    net = Net({"api.hockeydata.net": rejection, "ho.example/api/hd/v1/divisions": ok({"rows": [
        {"team": {"id": 5, "name": "EV Füssen", "shortName": "EVF"}}]})})
    ix = index(net=net, ho_base="https://ho.example")
    assert [t["name"] for t in ix.league(BAYERNLIGA)["teams"]] == ["EV Füssen"]
    assert ix.key_rejected is True
    n = len(net.calls)
    ix.league(BAYERNLIGA, refresh=True)
    assert all("api.hockeydata.net" not in c[0] for c in net.calls[n:])


def test_key_comes_from_the_environment_and_is_empty_by_default(monkeypatch):
    monkeypatch.delenv("STADIONUHR_HD_KEY", raising=False)
    assert hdindex.HOCKEYDATA_API_KEY == "" and HdIndex(http=Net()).key == ""
    monkeypatch.setenv("STADIONUHR_HD_KEY", "from-env")
    assert HdIndex(http=Net()).key == "from-env"


def test_429_and_5xx_stop_and_retry_after_is_respected():
    clock = Clock()
    net = hd_net(**{"/Standings?": Resp(429, 120.0, b"")})
    ix = index(net=net, clock=clock)
    with pytest.raises(HdError) as e:
        ix.league(BAYERNLIGA)
    assert e.value.status == 429 and e.value.retry_after == 120.0 and len(net.calls) == 1
    clock.t += 60
    with pytest.raises(HdError):                                   # still inside Retry-After: nothing is sent
        ix.league(BAYERNLIGA)
    assert len(net.calls) == 1
    clock.t += 61
    net.routes["/Standings?"] = envelope(STANDINGS)
    assert ix.league(BAYERNLIGA)["teams"] and len(net.calls) == 2
    net.routes.update({"/Standings?": Resp(503, None, b""), "/Schedule?": Resp(503, None, b"")})
    with pytest.raises(HdError) as e:                              # a 5xx without Retry-After blocks nothing (#247)
        ix.league(BAYERNLIGA, refresh=True)
    assert e.value.status == 502 and ix.blocked_until < clock.t
    net.routes["/Standings?"] = Resp(503, 30.0, b"")               # with Retry-After it is an explicit overload
    with pytest.raises(HdError) as e:
        ix.league(BAYERNLIGA, refresh=True)
    assert e.value.status == 502 and ix.blocked_until == clock.t + 30.0


# ---- search over the cache ---------------------------------------------------------------------------------------

def test_cached_teams_are_found_with_their_league_and_exact_short_name_first():
    ix = index(net=hd_net())
    ix.league(BAYERNLIGA)
    rows = ix.search("esv")
    assert rows[0]["short"] == "ESV" and BAYERNLIGA and rows[0]["leagues"] == [ix.league_info(BAYERNLIGA)["label"]]
    assert [r["name"] for r in ix.search("kloster")] == ["EHC Klostersee Grafing Wölfe"]
    assert [r["name"] for r in ix.search("woelfe")] == ["EHC Klostersee Grafing Wölfe"]
    assert ix.search("") == [] and ix.team(13)["name"] == "TEV Miesbach" and ix.team(1) is None


# ---- logos -------------------------------------------------------------------------------------------------------

def test_logo_is_fetched_once_and_a_tiny_placeholder_means_no_logo(tmp_path):
    good = red_on_white()
    net = Net({"/11.png": Resp(200, None, good), "/12.png": Resp(200, None, b"\x89PNG\r\n\x1a\n" + b"x" * 87),
               "/13.png": Resp(404, None, b"")})
    ix = index(tmp_path, net)
    assert ix.logo(11) == good and ix.logo(11) == good
    assert ix.logo(12) is None and ix.logo(12) is None and ix.logo(13) is None and ix.logo(13) is None
    assert len(net.calls) == 3                                      # one request per team, "none" is cached too
    assert net.calls[0][0] == "https://api.hockeydata.net/img/icehockey/ebel/team-logos/11.png"
    assert index(tmp_path, Net()).logo(11) == good                   # survives a restart, no request
    assert ix.logo(0) is None and ix.logo(10**10) is None


def test_logo_cache_is_capped(tmp_path, monkeypatch):
    assert hdindex.MAX_LOGOS == 300
    monkeypatch.setattr(hdindex, "MAX_LOGOS", 3)
    good = red_on_white()
    ix = index(tmp_path, Net({".png": Resp(200, None, good)}))
    for i in range(1, 7):
        ix.logo(i)
    assert len(list((tmp_path / "hd-logos").iterdir())) == 3


def test_logo_without_a_key_comes_from_hockey_online():
    good = red_on_white()
    net = Net({"/logos/team/7.png": Resp(200, None, good)})
    assert index(net=net, key="", ho_base="https://ho.example").logo(7) == good
    assert net.calls[0][0] == "https://ho.example/logos/team/7.png"


# ---- transport -----------------------------------------------------------------------------------------------------

class FakeResp:
    def __init__(self, status=200, body=b"{}", headers=None):
        self.status, self.body, self.headers, self.pos = status, body, headers or {}, 0

    def getheader(self, k):
        return self.headers.get(k)

    def read(self, n):
        c = self.body[self.pos:self.pos + n]
        self.pos += len(c)
        return c

    def close(self):
        pass


def resolver(table):
    def r(host, port, type=0):
        return [(2, 1, 6, "", (table[host], port))]
    return r


def test_transport_checks_host_allowlist_public_address_no_redirect_and_size():
    calls = []

    def connect(scheme, host, ip, port, path, left, **kw):
        calls.append((scheme, host, ip, port, path, kw))
        return FakeResp(302, headers={"Location": "https://evil.example/"}) if "redir" in path else FakeResp(body=b"x" * 50)
    http = HdHttp({"api.hockeydata.net"}, resolver=resolver({"api.hockeydata.net": "93.184.216.34", "evil.example": "93.184.216.35"}),
                  connect=connect)
    assert http("https://api.hockeydata.net/data/x?a=1", {"Referer": "r"}, 100).body == b"x" * 50
    assert calls[0][2:] == ("93.184.216.34", 443, "/data/x?a=1", {"headers": {"Referer": "r"}})
    assert http("https://api.hockeydata.net/redir", None, 100).status == 302            # not followed
    with pytest.raises(HdError):
        http("https://evil.example/", None, 100)                                          # not allowlisted
    with pytest.raises(HdError):
        http("ftp://api.hockeydata.net/", None, 100)
    with pytest.raises(HdError):
        http("https://api.hockeydata.net/data/x", None, 10)                               # body over the cap
    loop = HdHttp({"api.hockeydata.net"}, resolver=resolver({"api.hockeydata.net": "127.0.0.1"}), connect=connect)
    with pytest.raises(HdError):
        loop("https://api.hockeydata.net/", None, 100)                                    # private address refused
    assert len(calls) == 3
    assert all(c[1] == "api.hockeydata.net" for c in calls)             # evil.example (a public address) was never contacted


# ---- dominant colour of a crest ---------------------------------------------------------------------------------

def test_red_crest_on_white_gives_red():
    c = crests.dominant_color(red_on_white())
    r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
    assert (r, g, b) == (200, 16, 46)


def test_transparent_background_and_white_ring_are_ignored():
    def px(x, y):
        if 6 <= x < 14 and 6 <= y < 14:
            return (10, 60, 200, 255)                              # blue core
        if x < 3:
            return (255, 255, 255, 255)                            # white border
        return (200, 16, 46, 0)                                    # transparent "red": must not count
    c = crests.dominant_color(png(20, 20, px))
    assert c == "#0a3cc8"


def test_weighted_by_pixel_count_and_black_text_ignored():
    def px(x, y):
        if y < 3:
            return (0, 0, 0, 255)
        return (20, 150, 60, 255) if x < 14 else (230, 190, 0, 255)
    assert crests.dominant_color(png(20, 20, px)) == "#14963c"


def test_all_grey_all_white_all_transparent_or_not_a_png_fall_back_to_none():
    assert crests.dominant_color(png(8, 8, lambda x, y: (128, 128, 128, 255))) is None
    assert crests.dominant_color(png(8, 8, lambda x, y: (255, 255, 255, 255))) is None
    assert crests.dominant_color(png(8, 8, lambda x, y: (200, 0, 0, 0))) is None
    assert crests.dominant_color(png(8, 8, lambda x, y: (v := (x * 30) % 256, v, v), ctype=2)) is None
    assert crests.dominant_color(b"<svg xmlns='http://www.w3.org/2000/svg'/>") is None
    assert crests.dominant_color(b"\x89PNG\r\n\x1a\n" + b"junk") is None


def test_rgb_png_without_alpha_is_read_too():
    assert crests.dominant_color(png(8, 8, lambda x, y: (200, 16, 46), ctype=2)) == "#c8102e"


# ---- hostile PNGs: memory and CPU stay bounded ------------------------------------------------------------------

def _chunk(kind: bytes, body: bytes) -> bytes:
    import struct
    import zlib
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _hostile(w, h, ctype, depth, rows, *, plte=b"", total=None):
    """A PNG whose IDAT inflates to ``rows(w, h)`` raw bytes, streamed into the compressor so the test itself stays small."""
    import struct
    import zlib
    z, parts = zlib.compressobj(9), []
    for block in rows(w, h):
        parts.append(z.compress(block))
    parts.append(z.flush())
    out = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0))
    if plte:
        out += _chunk(b"PLTE", plte)
    return out + _chunk(b"IDAT", b"".join(parts)) + _chunk(b"IEND", b"")


def _red_paeth(w, h):
    """All red RGBA: the first row is Sub (one red pixel), the rest Paeth with zero residuals."""
    stride = w * 4
    yield b"\x01" + bytes((200, 16, 46, 255)) + bytes(stride - 4)
    row = b"\x04" + bytes(stride)
    for _ in range(h - 1):
        yield row


def _zeros(row_bytes):
    def rows(w, h):
        for _ in range(h):
            yield bytes(row_bytes)
    return rows


def _measure(png_bytes):
    """(result, peak bytes under tracemalloc, seconds without it: tracemalloc slows the loops down several times)."""
    import time
    import tracemalloc
    t0 = time.perf_counter()
    result = crests.dominant_color(png_bytes)
    dt = time.perf_counter() - t0
    tracemalloc.start()
    try:
        crests.dominant_color(png_bytes)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return result, peak, dt


def _bounded(png_bytes, *, must_be_none=False):
    result, peak, dt = _measure(png_bytes)
    assert result is None or (result.startswith("#") and len(result) == 7)
    assert peak < 32 * 1024 * 1024, peak
    assert dt < 1.0, dt
    if must_be_none:
        assert result is None
    return result


def test_hostile_one_by_four_million_rgba_rows_is_refused():
    _bounded(_hostile(1, 4_000_000, 6, 8, _zeros(5)), must_be_none=True)


def test_hostile_2000_by_2000_paeth_is_refused():
    _bounded(_hostile(2000, 2000, 6, 8, _red_paeth), must_be_none=True)


def test_hostile_zlib_bomb_under_a_small_header_is_refused():
    def bomb(w, h):
        for _ in range(100):
            yield bytes(1024 * 1024)                    # 100 MB of zeros from a ~100 KB stream
    _bounded(_hostile(10, 10, 6, 8, bomb), must_be_none=True)


def test_raw_size_cap_stops_a_paeth_image_that_is_within_the_pixel_cap():
    """1024 x 1024 RGBA is 1 M pixels (allowed) but 4 MB of filtered rows: too much unfiltering for a Pi."""
    assert crests.MAX_PIXELS >= 1024 * 1024
    _bounded(_hostile(1024, 1024, 6, 8, _red_paeth), must_be_none=True)


def test_pixel_cap_stops_a_one_bit_image_with_more_than_a_million_pixels():
    w, h = 8, 140_000                                   # 1.12 M pixels but only 280 KB of rows: the raw cap does not apply
    assert w * h > crests.MAX_PIXELS and 2 * h <= crests.MAX_RAW

    def rows(w, h):
        for _ in range(h // 1000):
            yield b"\x00\x00" * 1000                    # filter none, palette index 0 (red)
    _bounded(_hostile(w, h, 3, 1, rows, plte=b"\xc8\x10\x2e"), must_be_none=True)


def test_largest_allowed_paeth_image_is_still_read_within_the_time_budget():
    side = int((crests.MAX_RAW // 4) ** 0.5) - 1
    c = _bounded(_hostile(side, side, 6, 8, _red_paeth))
    assert c == "#c8102e"


# ---- review fixes: transport -------------------------------------------------------------------------------------

def _http(connect, hosts=("api.hockeydata.net",)):
    return HdHttp(set(hosts), resolver=resolver({h: "93.184.216.34" for h in hosts}), connect=connect)


def test_an_empty_host_in_the_allowlist_is_ignored():
    http = _http(lambda *a, **k: FakeResp(body=b"x"), hosts=("api.hockeydata.net", ""))
    assert "" not in http.hosts
    with pytest.raises(HdError):
        http("http:///data", None, 100)


@pytest.mark.parametrize("exc", [http_client.BadStatusLine("x"), http_client.LineTooLong("header line"),
                                 http_client.IncompleteRead(b"ab", 5), http_client.RemoteDisconnected("gone")])
def test_http_protocol_errors_while_connecting_or_reading_are_a_502_hd_error(exc):
    def connect(*a, **k):
        raise exc
    with pytest.raises(HdError) as e:
        _http(connect)("https://api.hockeydata.net/x", None, 100)
    assert e.value.status == 502

    class Broken(FakeResp):
        def read(self, n):
            raise exc
    with pytest.raises(HdError) as e:
        _http(lambda *a, **k: Broken())("https://api.hockeydata.net/x", None, 100)
    assert e.value.status == 502


def test_retry_after_is_capped_at_15_minutes_and_the_http_date_form_is_read():
    now = 1_700_000_000.0
    assert hdindex.MAX_RETRY_S == 900.0
    assert hdindex.parse_retry_after("120", now) == 120.0
    assert hdindex.parse_retry_after("86400", now) == 900.0
    date = email_utils.formatdate(now + 300, usegmt=True)
    assert hdindex.parse_retry_after(date, now) == 300.0
    assert hdindex.parse_retry_after(email_utils.formatdate(now + 10**7, usegmt=True), now) == 900.0
    assert hdindex.parse_retry_after(email_utils.formatdate(now - 50, usegmt=True), now) == 0.0
    assert hdindex.parse_retry_after("soon", now) is None and hdindex.parse_retry_after(None, now) is None
    assert hdindex.parse_retry_after("", now) is None
    got = _http(lambda *a, **k: FakeResp(429, headers={"Retry-After": "999999"}))("https://api.hockeydata.net/x", None, 100)
    assert got.retry_after == 900.0


def test_a_huge_retry_after_from_any_transport_blocks_for_at_most_15_minutes():
    clock = Clock()
    ix = index(net=hd_net(**{"/Standings?": Resp(429, 10**9, b"")}), clock=clock)
    with pytest.raises(HdError) as e:
        ix.league(BAYERNLIGA)
    assert e.value.status == 429 and e.value.retry_after == 900.0
    clock.t += 901
    ix.http.routes["/Standings?"] = envelope(STANDINGS)
    assert ix.league(BAYERNLIGA)["teams"]


# ---- review fixes: logos -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer", [Resp(401, None, b""), Resp(403, None, b""), Resp(200, None, b"<html>" + b"x" * 400),
                                    Resp(500, None, b""), Resp(429, 5.0, b"")])
def test_only_a_404_or_a_tiny_body_means_no_logo_anything_else_is_retried_later(tmp_path, answer):
    ix = index(tmp_path, Net({"/11.png": answer}))
    with pytest.raises(HdError):
        ix.logo(11)
    assert not list((tmp_path / "hd-logos").glob("*.none")) and not list((tmp_path / "hd-logos").glob("*.png"))


def test_261_a_failed_logo_is_not_requested_again_within_the_window_but_after_it(tmp_path):
    clock = Clock()
    net = Net({"/11.png": Resp(502, None, b"")})
    ix = index(tmp_path, net, clock=clock)
    for _ in range(3):
        with pytest.raises(HdError) as e:
            ix.logo(11)
        assert e.value.status == 502
    assert len(net.calls) == 1                                       # one upstream request for three renders
    clock.t += hdindex.LOGO_FAIL_S + 1
    with pytest.raises(HdError):
        ix.logo(11)
    assert len(net.calls) == 2                                       # retried after the window


def test_261_a_success_clears_the_failure_and_a_404_is_still_the_none_marker(tmp_path):
    clock = Clock()
    answers = [Resp(502, None, b""), Resp(200, None, red_on_white())]
    net = Net({"/11.png": lambda: answers.pop(0), "/12.png": Resp(404, None, b"")})
    ix = index(tmp_path, net, clock=clock)
    with pytest.raises(HdError):
        ix.logo(11)
    clock.t += hdindex.LOGO_FAIL_S + 1
    assert ix.logo(11)                                               # success after the window
    assert url_failed(ix) == {}                                      # nothing remembered as failed any more
    assert ix.logo(12) is None and ix.logo(12) is None and len(net.calls) == 3
    assert (tmp_path / "hd-logos" / "12.none").exists() and url_failed(ix) == {}


def url_failed(ix):
    return dict(ix._logo_failed)


def test_a_404_and_a_tiny_body_write_the_none_marker(tmp_path):
    ix = index(tmp_path, Net({"/11.png": Resp(404, None, b""), "/12.png": Resp(200, None, b"\x89PNG" + b"x" * 90)}))
    assert ix.logo(11) is None and ix.logo(12) is None
    assert {p.name for p in (tmp_path / "hd-logos").iterdir()} == {"11.none", "12.none"}


def test_refreshing_a_league_clears_the_no_logo_markers_of_its_teams(tmp_path):
    good = red_on_white()
    net = hd_net(**{"/11.png": Resp(404, None, b""), "/12.png": Resp(404, None, b""), "/99.png": Resp(404, None, b"")})
    ix = index(tmp_path, net)
    ix.league(BAYERNLIGA)
    assert ix.logo(11) is None and ix.logo(12) is None and ix.logo(99) is None
    net.routes["/11.png"] = Resp(200, None, good)
    assert ix.logo(11) is None                                       # cached "none" until the operator refreshes
    ix.league(BAYERNLIGA, refresh=True)
    assert not (tmp_path / "hd-logos" / "11.none").exists() and not (tmp_path / "hd-logos" / "12.none").exists()
    assert (tmp_path / "hd-logos" / "99.none").exists()              # not a team of that league
    assert ix.logo(11) == good


def test_a_timeout_counts_as_a_failure_for_the_back_off(tmp_path):
    def timeout():
        raise TimeoutError("timed out")
    clock = Clock()
    net = Net({"/11.png": timeout, "/12.png": Resp(200, None, red_on_white())})
    ix = index(tmp_path, net, clock=clock)
    with pytest.raises(HdError):
        ix.logo(11)
    with pytest.raises(HdError) as e:
        ix.logo(12)                                                  # stopped before the next request
    assert e.value.status == 429 and len(net.calls) == 1
    clock.t += hdindex.DEFAULT_RETRY_S + 1
    assert ix.logo(12)


def test_the_transport_timeout_is_a_back_off_failure_too():
    def connect(*a, **k):
        raise TimeoutError("timed out")
    ix = HdIndex(key=KEY, http=_http(connect), clock=Clock())
    with pytest.raises(HdError):
        ix.logo(11)
    with pytest.raises(HdError) as e:
        ix.logo(12)
    assert e.value.status == 429


class Gate:
    """A route that blocks until released, and says when it was reached."""

    def __init__(self, resp):
        self.resp, self.reached, self.release, self.calls = resp, threading.Event(), threading.Event(), 0

    def __call__(self):
        self.calls += 1
        self.reached.set()
        assert self.release.wait(10)
        return self.resp


def test_a_slow_logo_request_blocks_neither_other_logos_nor_the_same_logo_twice(tmp_path):
    good = red_on_white()
    gate = Gate(Resp(200, None, good))
    ix = index(tmp_path, Net({"/11.png": gate, "/12.png": Resp(200, None, good)}))
    out = {}
    t1 = threading.Thread(target=lambda: out.__setitem__("a", ix.logo(11)))
    t1.start()
    assert gate.reached.wait(5)
    got = []
    t2 = threading.Thread(target=lambda: got.append(ix.logo(12)))
    t2.start()
    t2.join(2)
    assert not t2.is_alive() and got == [good]                       # another id is served while 11 is in flight
    t3 = threading.Thread(target=lambda: out.__setitem__("b", ix.logo(11)))
    t3.start()                                                       # the same id waits for the first request
    gate.release.set()
    t1.join(5)
    t3.join(5)
    assert out == {"a": good, "b": good} and gate.calls == 1


# ---- review fixes: the league fetch does not hold the lock ---------------------------------------------------------

def test_search_returns_while_a_league_fetch_is_blocked_and_a_second_open_waits_for_the_first():
    gate = Gate(envelope(STANDINGS))
    ix = index(net=Net({"/Standings?": gate}))
    ix._leagues["5"] = {"fetched_at": 1.0, "used_at": 1.0, "teams": [{"id": 31, "name": "EV Füssen", "short": "EVF"}]}
    res = []
    t1 = threading.Thread(target=lambda: res.append(ix.league(BAYERNLIGA)))
    t1.start()
    assert gate.reached.wait(5)
    found = []
    s = threading.Thread(target=lambda: found.append((ix.search("fuss"), ix.team(31), ix.search_leagues("bayern"))))
    s.start()
    s.join(2)
    assert not s.is_alive() and found[0][0][0]["id"] == 31 and found[0][1]["id"] == 31
    t2 = threading.Thread(target=lambda: res.append(ix.league(BAYERNLIGA)))
    t2.start()
    gate.release.set()
    t1.join(5)
    t2.join(5)
    assert len(res) == 2 and res[0]["teams"] == res[1]["teams"] and gate.calls == 1
    assert ix.league(BAYERNLIGA)["cached"] is True


# ---- review 2: hung servers on a real socket, waiters of a failed leader, Retry-After without a zone -----------------

import socketserver
import time


class _Hung(socketserver.BaseRequestHandler):
    """Loopback server that never completes an answer: "silent" accepts and says nothing, "drip-status" sends the status
    line one byte every 50 ms, "drip-headers" sends the status line and then one header byte every 50 ms. All stop when
    the test sets ``server.stop``."""

    def handle(self):
        self.request.recv(4096)
        try:
            if self.server.mode == "drip-status":
                for ch in b"HTTP/1.1 200 OK\r\n\r\n":
                    if self.server.stop.wait(0.05):
                        break
                    self.request.sendall(bytes([ch]))
            elif self.server.mode == "drip-headers":
                self.request.sendall(b"HTTP/1.1 200 OK\r\n")
                while not self.server.stop.wait(0.05):
                    self.request.sendall(b"X")
            else:
                self.server.stop.wait(10)
        except OSError:
            pass


def _within(fn, timeout=5.0):
    """Runs ``fn`` in a thread; fails by assertion (not by hanging) when it does not finish in time."""
    out = {}

    def run():
        try:
            out["value"] = fn()
        except BaseException as e:  # noqa: BLE001
            out["error"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    assert not t.is_alive(), "did not finish in time"
    return out


@pytest.mark.parametrize("mode", ["silent", "drip-status", "drip-headers"])
def test_a_hung_server_on_a_real_socket_is_a_timeout_and_engages_the_back_off(monkeypatch, mode):
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Hung)
    srv.daemon_threads, srv.mode, srv.stop = True, mode, threading.Event()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    monkeypatch.setattr(hdindex, "REQUEST_TIMEOUT", 0.4)

    def connect(scheme, host, ip, _port, path, timeout_left, **kw):     # loopback only, behind the public-IP check
        return crests.real_connect("http", host, "127.0.0.1", port, path, timeout_left, **kw)
    http = HdHttp({"hd.test"}, resolver=resolver({"hd.test": "93.184.216.34"}), connect=connect)
    clock = Clock()
    ix = HdIndex(key="", ho_base="http://hd.test", http=http, clock=clock)
    try:
        first = _within(lambda: ix.league(BAYERNLIGA))
        second = _within(lambda: ix.league(BAYERNLIGA))
    finally:
        srv.stop.set()
        srv.shutdown()
        srv.server_close()
    assert isinstance(first.get("error"), hdindex.HdTimeout), first
    assert ix.blocked_until == clock.t + hdindex.DEFAULT_RETRY_S
    assert isinstance(second.get("error"), HdError) and second["error"].status == 429     # no request before Retry-After


class _SpyFlight(hdindex._Flight):
    """A flight whose ``done.wait`` says that a waiter has joined."""
    joined = threading.Event()

    def __init__(self):
        super().__init__()
        joined = self.joined

        class Done(threading.Event):
            def wait(self, timeout=None):
                joined.set()
                return super().wait(timeout)
        self.done = Done()


@pytest.mark.parametrize("what", ["league", "logo"])
@pytest.mark.parametrize("boom", [RuntimeError("boom"), KeyboardInterrupt(), HdError(502, "kaputt")])
def test_a_waiter_of_a_failed_leader_gets_an_error_never_none(monkeypatch, tmp_path, what, boom):
    monkeypatch.setattr(_SpyFlight, "joined", threading.Event())
    monkeypatch.setattr(hdindex, "_Flight", _SpyFlight)
    entered, release, calls = threading.Event(), threading.Event(), []

    def net(url, headers=None, max_bytes=0):
        calls.append(url)
        entered.set()
        assert release.wait(5)
        raise boom
    ix = index(tmp_path, net)
    call = (lambda: ix.league(BAYERNLIGA)) if what == "league" else (lambda: ix.logo(11))
    leader = threading.Thread(target=lambda: _within(call), daemon=True)
    leader.start()
    assert entered.wait(5)
    waiter = {}
    t = threading.Thread(target=lambda: waiter.update(_within(call)), daemon=True)
    t.start()
    assert _SpyFlight.joined.wait(5)                     # the second caller waits on the first one's flight
    release.set()
    t.join(6)
    leader.join(6)
    assert not t.is_alive() and not leader.is_alive()
    assert "value" not in waiter and isinstance(waiter["error"], HdError), waiter
    if isinstance(boom, HdError):
        assert waiter["error"] is boom
    else:
        assert waiter["error"].__cause__ is boom
    assert len(calls) == 1


def test_a_refresh_that_joins_an_open_in_flight_still_clears_the_no_logo_markers(monkeypatch, tmp_path):
    monkeypatch.setattr(_SpyFlight, "joined", threading.Event())
    monkeypatch.setattr(hdindex, "_Flight", _SpyFlight)
    gate = Gate(envelope(STANDINGS))
    ix = index(tmp_path, Net({"/Standings?": gate}))
    (tmp_path / "hd-logos").mkdir()
    for tid in (11, 12, 99):
        (tmp_path / "hd-logos" / f"{tid}.none").write_bytes(b"")
    opener = threading.Thread(target=lambda: _within(lambda: ix.league(BAYERNLIGA)), daemon=True)
    opener.start()                                       # a plain open, not a refresh, is the leader
    assert gate.reached.wait(5)
    got = {}
    t = threading.Thread(target=lambda: got.update(_within(lambda: ix.league(BAYERNLIGA, refresh=True))), daemon=True)
    t.start()
    assert _SpyFlight.joined.wait(5)
    gate.release.set()
    t.join(6)
    opener.join(6)
    assert not t.is_alive() and "value" in got and gate.calls == 1
    assert not (tmp_path / "hd-logos" / "11.none").exists() and not (tmp_path / "hd-logos" / "12.none").exists()
    assert (tmp_path / "hd-logos" / "99.none").exists()


def test_a_retry_after_date_without_a_zone_is_utc_whatever_the_local_zone(monkeypatch):
    monkeypatch.setenv("TZ", "Pacific/Kiritimati")         # UTC+14: a local reading would be off by 14 hours
    time.tzset()
    try:
        now = email_utils.parsedate_to_datetime("Wed, 21 Oct 2026 07:28:00 +0000").timestamp()
        assert hdindex.parse_retry_after("Wed, 21 Oct 2026 07:30:00 -0000", now) == 120.0
        assert hdindex.parse_retry_after("Wed, 21 Oct 2026 07:30:00", now) == 120.0
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


# ---- final round: truncated bodies and damaged cached logos --------------------------------------------------------

class _Short(socketserver.BaseRequestHandler):
    """Declares 407 bytes, sends 203 and closes."""

    def handle(self):
        self.request.recv(4096)
        try:
            self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 407\r\nConnection: close\r\n\r\n" + b"x" * 203)
        except OSError:
            pass


def test_a_body_shorter_than_the_declared_content_length_is_an_hd_error_and_never_cached(tmp_path):
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Short)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def connect(scheme, host, ip, _port, path, timeout_left, **kw):
        return crests.real_connect("http", host, "127.0.0.1", port, path, timeout_left, **kw)
    http = HdHttp({"hd.test"}, resolver=resolver({"hd.test": "93.184.216.34"}), connect=connect)
    ix = HdIndex(tmp_path / "hd-teams.json", key="", ho_base="http://hd.test", http=http, clock=Clock(),
                 logo_dir=tmp_path / "hd-logos")
    try:
        with pytest.raises(HdError) as e:
            http("http://hd.test/logos/team/11.png")
        assert e.value.status == 502
        with pytest.raises(HdError):
            ix.logo(11)
        with pytest.raises(HdError):
            ix.league(BAYERNLIGA)
    finally:
        srv.shutdown()
        srv.server_close()
    assert not list((tmp_path / "hd-logos").glob("*")) and not (tmp_path / "hd-teams.json").exists()


@pytest.mark.parametrize("damage", [lambda b: b[:-5], lambda b: b[:60], lambda b: b[:-12] + b"\0" * 12])
def test_a_cached_logo_that_is_not_a_complete_png_is_deleted_and_fetched_again(tmp_path, damage):
    good = red_on_white()
    net = Net({"/11.png": Resp(200, None, good)})
    ix = index(tmp_path, net)
    assert ix.logo(11) == good
    (tmp_path / "hd-logos" / "11.png").write_bytes(damage(good))
    assert ix.logo(11) == good and len(net.calls) == 2                       # the damaged file was not served
    assert (tmp_path / "hd-logos" / "11.png").read_bytes() == good


def test_a_damaged_cached_logo_is_deleted_even_when_the_refetch_fails(tmp_path):
    good = red_on_white()
    ix = index(tmp_path, Net({"/11.png": Resp(200, None, good)}))
    ix.logo(11)
    (tmp_path / "hd-logos" / "11.png").write_bytes(good[:-5])
    ix2 = index(tmp_path, Net({"/11.png": Resp(503, None, b"")}))
    with pytest.raises(HdError):
        ix2.logo(11)
    assert not (tmp_path / "hd-logos" / "11.png").exists()


# ---- final round: the deadline wrapper's error branch, without TLS ---------------------------------------------------

class _FakeResp:
    status = 200

    def __init__(self, exc):
        self.exc = exc

    def isclosed(self):                       # http.client.HTTPResponse: the body is not complete yet
        return False

    def read1(self, n):
        raise self.exc


class _FakeSock:
    def settimeout(self, t):
        pass


def _wrapped(exc, *, cut):
    fired, wd = threading.Event(), threading.Timer(60, lambda: None)
    resp = _FakeResp(exc)
    if cut:
        orig = resp.read1

        def read1(n):
            fired.set()                       # the watchdog cut the connection while the read was blocked
            return orig(n)
        resp.read1 = read1
    return crests._DeadlineResponse(resp, _FakeSock(), time.monotonic() + 60, wd, fired)


import ssl


@pytest.mark.parametrize("exc", [ssl.SSLError("EOF occurred in violation of protocol"), OSError("reset"),
                                 http_client.IncompleteRead(b"")])
def test_a_read_error_after_the_watchdog_cut_the_socket_is_a_timeout_before_it_is_the_original_error(exc):
    with pytest.raises(TimeoutError):
        _wrapped(exc, cut=True).read(10)
    with pytest.raises(type(exc)):                     # no cut: the real error is not disguised
        _wrapped(exc, cut=False).read(10)
