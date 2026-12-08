"""The next game across every order of the Pi's and the host's steps (#217): one field and two, online, offline, across
a restart, with the real session's window (entries in flight across a mode change), with lost acks, two next games in a
row, from v1.5.1's data folder and from a welcome without a mode (tests/ho_game_matrix.py).

Per host game N+1 the Pi detected, with X the old host game's Pi game (the earliest Pi game host game N stored; for the
v1.5.1 folder the latest one v1.5.1 sent: it sent several Pi games into one host game) and C the Pi's journal epoch at
the detection: (1) nothing of a Pi game up to X, nor of one between X and C, is ever stored in host game N+1 or later;
(2) host game N+1 gets each Pi game from C on (C only when it is later than X) exactly once and in the journal's order,
starting with its period.start: a prefix of it, the whole of it in the last host game; (3) ids are unique per link; (4)
with one field and the host live from the start, the next host game gets the same (type, period) list as v1.5.1
(b6a8c84) wherever v1.5.1 keeps (1) and (2). Field B's host stays in its game: it gets every entry once, in order.

With the window, an entry the Pi sent before it learned of the next game reaches the relay after the host opened it:
the Pi cannot take it back (the next host game may hold a period.start of Pi game C twice). Those cases keep (3) and
(1) for every entry but those on the wire when the Pi processed that mode frame (exempt in that host game only; X as in
the strict check), and no journal entry twice in one host game unless one of its rows was on the wire then; (2) is not
asserted for them.

Orders the Pi cannot see ("blind"): A offline while its host goes Final and then live again (the welcome carries only
the current mode, live after live), and the first mode the Pi learns without a stored one (v1.5.1's file, a welcome
without a mode) unless the entries refused as Final show the host was Final: it is only stored and starts no next game
(a running game is never thrown away on a guess; a first pregame or preparation also restarts X: the host game opened
unseen). Those cases keep (3), and (1) for the next games the Pi does detect after them (``blind_violations``); the
matrix checks that nothing else is blind (a next game the rule shows is never missed)."""
import json
from pathlib import Path

import pytest
from ho_game_matrix import V151, cases, legacy_folder, more_cases, run_case, v151_run, v151_tree

from stadionuhr.horelay.service import field_entry_id

CASES = cases()
MORE = more_cases()


def case_id(c):
    extra = "".join(f"-{c[k]}" for k in ("link", "start") if k in c)
    return f"{c['setup']}-{'.'.join(c['events'])}-{c['online']}-r{c['restart']}{extra}"


NO_V151 = f"v1.5.1 ({V151}) not reachable: no git history here; set STADIONUHR_V151_TREE to a v1.5.1 tree"


def key(c):
    return json.dumps([c["setup"], c["events"], c["online"], c["restart"]])


class V151Runs:
    """v1.5.1's results of the one-field cases, from a subprocess started at once (it runs while the others do)."""

    def __init__(self, tmp: Path):
        self.tree = v151_tree(tmp)
        self.todo = [c for c in CASES if c["setup"] == "one"]
        self.proc, self._out = None, None
        self.ran = self.compared = 0
        if self.tree is None:
            return
        (tmp / "cases.json").write_text(json.dumps(self.todo))
        self.proc = v151_run(self.tree, str(tmp / "cases.json"))

    def get(self, c):
        if self.proc is None:
            return None
        if self._out is None:
            out, err = self.proc.communicate(timeout=300)
            assert self.proc.returncode == 0, err.decode()[-2000:]
            self._out = {key(c): r for c, r in zip(self.todo, json.loads(out))}
        return self._out[key(c)]


@pytest.fixture(scope="module")
def v151(tmp_path_factory):
    runs = V151Runs(tmp_path_factory.mktemp("v151"))
    yield runs
    if runs.proc is not None and runs.proc.poll() is None:
        runs.proc.kill()
        runs.proc.wait()


@pytest.fixture(scope="module")
def legacy(tmp_path_factory):
    """The data folder v1.5.1 leaves: Pi games 1 and 2 stored in one host game of field A."""
    return legacy_folder(tmp_path_factory.mktemp("legacy"))


def logical(out, field):
    """Entry id on the link -> journal entry id (field ids and copies of them)."""
    m = {field_entry_id(field, j["id"]): j["id"] for j in out["journal"]}
    copies = out["fields"][field]["copies"]
    while any(c not in m and o in m for c, o in copies.items()):
        m.update({c: m[o] for c, o in copies.items() if o in m})
    return m


def host_games(out, field="A"):
    """Per host game: [(journal entry, row)] in store order."""
    jrn = {j["id"]: j for j in out["journal"]}
    ids = logical(out, field)
    v = out["fields"][field]
    return [[(jrn[ids[r["id"]]], r) for r in v["rows"] if r["game"] == g] for g in range(v["game"] + 1)]


def violations(out, weak=False):
    """The invariants (1) and (2) of every next host game the Pi detected (module doc); ``weak``: in-flight cases."""
    games, det = host_games(out), out["fields"]["A"]["det"]
    pi_game = {}
    for j in out["journal"]:
        pi_game.setdefault(j["jepoch"], []).append(j["id"])
    x = out.get("legacy_x") or min((j["jepoch"] for j, _ in games[0]), default=1)
    bad = []
    for n in range(1, len(games)):
        got = games[n]
        c = det[n - 1] if n - 1 < len(det) else x        # the v1.5.1 run detects nothing: C unknown, X+1 on
        lo = c if c > x else x + 1
        if weak:                                        # everything but what was on the wire at the mode frame
            wire = set(out["fields"]["A"]["wire"][n - 1]) if n - 1 < len(out["fields"]["A"]["wire"]) else set()
            late = [(j["type"], j["jepoch"]) for j, r in got if j["jepoch"] < lo and r["id"] not in wire]
            late += [(j["type"], j["jepoch"]) for m in range(n + 1, len(games)) for j, _ in games[m]
                     if j["jepoch"] < lo]
            if late:
                bad.append(f"(1) after the next game {n}: {late}, X {x}, C {c}")
            for jid in sorted({j["id"] for j, _ in got}):       # one logical entry once per host game
                rows = [r["id"] for j, r in got if j["id"] == jid]
                if len(rows) > 1 and not wire.intersection(rows):
                    bad.append(f"host game {n}: entry {jid} twice, none of its rows on the wire")
            x = min((j["jepoch"] for j, _ in got), default=c)
            continue
        if any(j["jepoch"] < lo for j, _ in got):
            bad.append(f"(1) host game {n}: {[(j['type'], j['jepoch']) for j, _ in got]}, X {x}, C {c}")
        for pg in sorted({j["jepoch"] for j, _ in got}):
            ids = [j["id"] for j, _ in got if j["jepoch"] == pg]
            if ids != pi_game[pg][:len(ids)]:
                bad.append(f"(2) host game {n}, Pi game {pg}: not once, in order, from its start")
        if n == len(games) - 1:
            want = [j["id"] for j in out["journal"] if j["jepoch"] >= lo]
            if [j["id"] for j, _ in got] != want:
                bad.append(f"(2) last host game {n}: {[(j['type'], j['jepoch']) for j, _ in got]} != "
                           f"{[(j['type'], j['jepoch']) for j in out['journal'] if j['jepoch'] >= lo]}")
        x = min((j["jepoch"] for j, _ in got), default=c)
    return bad


def blind_violations(out):
    """Invariant (1) for the next host games the Pi did detect after a game it could not see (a first pregame, offline
    Final then live): X is the earliest Pi game stored since the last detection (or since the first mode a pregame or
    preparation rebaselined), C is the journal epoch at the detection."""
    games, a = host_games(out), out["fields"]["A"]
    nv, bad = a["null_view"], []
    rebased = nv is not None and nv["mode"] in ("preparation", "pregame")
    after = {id(r) for r in a["rows"][nv["rows"]:]} if rebased else None
    for i, n in enumerate(a["det_game"]):
        prev = a["det_game"][i - 1] if i else None
        first = prev is None
        pairs = [(j, r) for g in range(prev or 0, n) for j, r in games[g]
                 if not (first and rebased) or id(r) in after]
        x = min((j["jepoch"] for j, _ in pairs), default=a["det"][i - 1] if not first else nv["c"] if rebased else 1)
        if first and not rebased and out.get("legacy_x"):
            x = out["legacy_x"]
        c = a["det"][i]
        lo = c if c > x else x + 1
        late = [(j["type"], j["jepoch"]) for m in range(n, len(games)) for j, _ in games[m] if j["jepoch"] < lo]
        if late:
            bad.append(f"(1) after the next game {n} (blind before): {late}, X {x}, C {c}")
    return bad


def common_checks(c, out):
    host_steps = [e for e in c["events"] if e in ("final", "live", "pregame")]
    a = out["fields"]["A"]
    assert a["game"] == sum(1 for p, m in zip(["live"] + host_steps, host_steps)
                            if (p == "final" and m != "final") or (p == "live" and m == "pregame"))
    assert len(a["det"]) <= a["game"]                                         # never a next game the host did not open
    for v in out["fields"].values():                                         # (3)
        assert len({r["id"] for r in v["rows"]}) == len(v["rows"]) and len(set(v["ids"])) == len(v["ids"])
    if "B" in out["fields"]:                                                 # B's host never left its game
        ids = logical(out, "B")
        assert [ids[r["id"]] for r in out["fields"]["B"]["rows"]] == [j["id"] for j in out["journal"]]


def allowed_blind(c, out):
    """The orders the protocol does not show (module doc)."""
    host_steps = [e for e in c["events"] if e in ("final", "live", "pregame")]
    final_live = c["online"] in ("off", "mid") and any(
        a == "final" and b == "live" for a, b in zip(host_steps, host_steps[1:]))
    nv = out["fields"]["A"]["null_view"]           # the first mode the Pi learned without a stored one
    return final_live or (nv is not None and nv["mode"] != "final" and not nv["detect"])


@pytest.mark.parametrize("c", CASES, ids=[case_id(c) for c in CASES])
def test_the_next_game_in_every_order(c, v151, tmp_path):
    out = run_case(c, tmp_path)
    common_checks(c, out)
    assert out["fields"]["A"]["game"] == 1
    if out["fields"]["A"]["blind"]:                                          # the protocol shows no next game
        assert allowed_blind(c, out)
    else:
        assert violations(out) == []
    old_run = v151.get(c) if c["setup"] == "one" else None
    if c["setup"] == "one":
        v151.ran += 1
    if old_run is not None and not out["fields"]["A"]["blind"] and not violations(old_run):      # (4)
        def tp(o):
            return [(j["type"], j["period"]) for j, _ in host_games(o)[1]]
        assert tp(out) == tp(old_run)
        v151.compared += 1


def test_the_matrix_compared_with_v151(v151):
    """Runs after the matrix (file order): v1.5.1 was there and the comparison covered a good part of it."""
    if v151.ran < len(v151.todo):
        pytest.skip("only part of the matrix ran")
    if v151.proc is None:
        pytest.skip(NO_V151)
    assert v151.compared >= 120


@pytest.mark.parametrize("c", MORE, ids=[case_id(c) for c in MORE])
def test_the_next_game_with_the_window_lost_acks_two_games_and_old_files(c, request, tmp_path):
    legacy = request.getfixturevalue("legacy") if c.get("start") == "legacy" else None   # only these need v1.5.1
    out = run_case(c, tmp_path, legacy)
    common_checks(c, out)
    if out["fields"]["A"]["blind"]:
        assert allowed_blind(c, out)
        if c.get("link") != "window":
            assert blind_violations(out) == []
        return
    assert violations(out, weak=c.get("link") == "window") == []
