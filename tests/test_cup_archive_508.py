"""#508: the U11 scores counted on the panel (#476), and whether each was sent, in the saved cup games and the CSV/JSON downloads.
The passes of the archive's thread are made by hand here too (``tick``); hockey-online is the fake of 9.14."""
import csv
import io
import json

from test_cup_auto_link_394 import wait
from test_cup_results_app_476 import S1, S2, site  # noqa: F401 - the fixture

from stadionuhr import cuparchive


def saved(site, slot):      # noqa: F811
    site.app.state.cup.archive.tick()
    return next(g for g in site.c.get("/api/cup/archive").json()["games"] if g["slot"] == slot)


def lines(site, key):      # noqa: F811
    text = site.c.get(f"/api/cup/archive/{key}.csv").content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text), delimiter=";"))


def counted_and_sent(site):      # noqa: F811
    """Slot 1 played; game 1 sent, game 2 refused (a helper's QR result is there), game 3 counted and not sent; sent only after the
    next slot took the board."""
    site.load(S1[0])
    site.play()
    site.goals(S1[0], 3, 2), site.goals(S1[1], 0, 1), site.goals(S1[2], 1, 1)
    site.over()
    site.load(S2[0])
    site.server.qr_result(S1[1], 4, 4)
    site.send(S1[0]), site.send(S1[1])
    wait(lambda: site.game(S1[0])["phase"] == "sent" and site.game(S1[1])["phase"] == "other")


def test_508_ac1_a_saved_u11_game_shows_the_counted_score_of_each_game_and_whether_it_was_sent(site):      # noqa: F811
    counted_and_sent(site)
    g = saved(site, S1[0])
    assert [(x["no"], x["score"]["home"], x["score"]["away"], x["state"], x["reason"]) for x in g["u11"]] == [
        (1, 3, 2, "sent", None), (2, 0, 1, "refused", "has_result"), (3, 1, 1, "open", None)]
    assert g["u11"][0]["sent"]["score"] == {"home": 3, "away": 2} and g["u11"][1]["other"]["score"] == {"home": 4, "away": 4}
    assert all(x["home"]["name"] and x["away"]["name"] for x in g["u11"])
    site.goals(S1[0], 1, 0)                                   # corrected on the panel, long after the slot left the board
    assert saved(site, S1[0])["u11"][0] | {"state": "changed", "score": {"home": 4, "away": 2}} == saved(site, S1[0])["u11"][0]
    site.restart()
    assert [x["state"] for x in saved(site, S1[0])["u11"]] == ["changed", "refused", "open"]


def test_508_ac2_the_csv_and_json_downloads_carry_the_same(site):      # noqa: F811
    counted_and_sent(site)
    g = saved(site, S1[0])
    one = json.loads(site.c.get(f"/api/cup/archive/{g['key']}.json").content)
    whole = json.loads(site.c.get("/api/cup/archive/all.json").content)
    assert one["u11"] == g["u11"] == next(x for x in whole["games"] if x["key"] == g["key"])["u11"]
    head, *rows = lines(site, g["key"])
    assert head == [*cuparchive.CSV_HEAD, *cuparchive.CSV_U11]
    got = [dict(zip(head, r)) for r in rows]
    assert [(r["numbers"], r["score"], r["sent"], r["sent_score"], r["reason"]) for r in got if r["event"] == "u11.result"] == [
        ("1", "3:2", "sent", "3:2", ""), ("2", "0:1", "refused", "", "has_result"), ("3", "1:1", "open", "", "")]
    assert [r["score"] for r in got if r["event"] == "final"] == [""]
    assert "u11.result" in site.c.get("/api/cup/archive/all.csv").content.decode("utf-8-sig")


def test_508_ac3_other_classes_are_unchanged_and_a_slot_without_counted_scores_stays_time_only(site):      # noqa: F811
    site.load("u13-g1")
    site.play()
    assert site.c.post("/api/period/end", json={}).status_code == 200
    u13 = saved(site, "u13-g1")
    before = lines(site, u13["key"])
    assert "u11" not in u13 and before[0] == list(cuparchive.CSV_HEAD)
    site.load(S1[0])
    site.play()
    site.goals(S1[0], 1, 0)
    assert "u11" in saved(site, S1[0])
    site.ask("score", game=S1[0], side="home", delta=-1)              # a slip of the finger, taken back
    g = saved(site, S1[0])
    assert g["time_only"] is True and "u11" not in g
    assert lines(site, g["key"])[0] == list(cuparchive.CSV_HEAD)
    site.over()                                                        # played to its end, nothing counted: still time only
    assert "u11" not in saved(site, S1[0])
    site.goals(S1[2], 0, 2)
    assert "u11" in saved(site, S1[0]) and "u11" not in saved(site, "u13-g1")
    assert lines(site, u13["key"]) == before


def test_508_ac4_no_code_address_is_stored_or_downloaded(site):      # noqa: F811
    site.load(S1[0])
    site.play()
    site.goals(S1[0], 2, 1)
    site.over()
    url = site.ask("code", game=S1[0])["url"]
    assert "#" in url
    secret = url.split("#", 1)[1]
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")
    key = saved(site, S1[0])["key"]
    texts = [p.read_text("utf-8") for p in (site.tmp / "data" / "cup-archive").glob("*.json")]
    texts += [site.c.get(f"/api/cup/archive{x}").content.decode("utf-8-sig")
              for x in ("", f"/{key}", f"/{key}.csv", f"/{key}.json", "/all.csv", "/all.json")]
    assert texts[0] and '"u11"' in texts[0]
    assert len(secret) > 8 and not [t for t in texts if secret in t or url.split("#")[0] in t]
