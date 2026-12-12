"""Self-update from GitHub releases (issue #76): version numbers, the release source, the releases API client, the
updater's use of it and the guards of the install endpoint.

No test reaches the network or git: the API goes through an injected fake ``fetch`` (and tests/conftest.py blocks
the default one), git and systemctl through a strict fake runner.
"""

import json
import urllib.error

import pytest
from fastapi.testclient import TestClient

from stadionuhr import __version__, api_system, selfupdate as su
from stadionuhr import updater as up
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

SHA1, SHA2 = "1" * 40, "2" * 40
SLUG = "owner/repo"
REL_URL = f"https://api.github.com/repos/{SLUG}/releases/latest"
UNIT_STATE = ["systemctl", "show", "--property=ActiveState", "--value", "stadionuhr-update.service"]
START_UNIT = ["systemctl", "start", "--no-block", "stadionuhr-update.service"]


# =============================================================================== version numbers
@pytest.mark.parametrize("text,parsed", [
    ("v1.1", (1, 1)), ("1.1", (1, 1)), ("1.1.0", (1, 1)), ("v2.0", (2,)), ("0.3.0", (0, 3)), (" v10.2 ", (10, 2)),
    ("main", None), ("0+unknown", None), ("v1.1-rc1", None), ("", None), (None, None), ("v", None), ("1..2", None),
])
def test_parse_version(text, parsed):
    assert su.parse_version(text) == parsed


@pytest.mark.parametrize("a,b,result", [
    ("1.1", "v1.2", -1), ("v1.10", "v1.9", 1), ("1.1", "v1.1", 0), ("1.1.0", "v1.1", 0), ("0.3.0", "v1.1", -1),
    ("2.0", "v1.99", 1), ("0+unknown", "v1.1", None), ("1.1", "main", None),
])
def test_compare_versions_is_numeric_not_textual(a, b, result):
    assert su.compare_versions(a, b) == result


@pytest.mark.parametrize("tags,major,nxt", [
    ([], False, "v1.1"),
    ([], True, "v1.1"),                                     # the very first release is v1.1 whatever the flag
    (["v1.1"], False, "v1.2"),
    (["v1.1", "v1.2", "v1.10", "v1.9"], False, "v1.11"),    # numeric, not text order
    (["v1.4"], True, "v2.0"),
    (["v2.0", "v1.7"], False, "v2.1"),
    (["v0.3", "v0.9.1"], False, "v1.1"),                    # older numbering below v1.1: start at v1.1
    (["v1.2.3"], False, "v1.3"),                            # a patch tag counts with its first two numbers
    (["foo", "v1.1-rc1", "release-3", "vx.y"], False, "v1.1"),
])
def test_next_release(tags, major, nxt):
    assert su.next_release(tags, major=major) == nxt


def test_latest_numbered_tag():
    assert su.latest_numbered_tag(["v1.9", "v1.10", "junk", "v1.2"]) == "v1.10"
    assert su.latest_numbered_tag(["junk"]) is None


def test_version_file_is_read_and_validated(tmp_path):
    f = tmp_path / "VERSION"
    f.write_text("1.4\n")
    assert su.read_version_file(f) == "1.4"
    f.write_text("v1.4; rm -rf /\n")
    assert su.read_version_file(f) == su.UNKNOWN_VERSION
    assert su.read_version_file(tmp_path / "missing") == su.UNKNOWN_VERSION


def test_package_version_comes_from_the_version_file():
    assert __version__ == su.read_version_file(su.VERSION_FILE) != su.UNKNOWN_VERSION


# =============================================================================== which repository
@pytest.mark.parametrize("url,slug", [
    ("https://github.com/matthiaseinig/StadionUhr.git", "matthiaseinig/StadionUhr"),
    ("https://github.com/o/digital-annax-scoreboard", "o/digital-annax-scoreboard"),
    ("https://github.com/o/r/", "o/r"),
    ("git@github.com:o/r.git", None),
    ("https://gitlab.com/o/r.git", None),
    ("https://github.com/o/r/../x", None),
    ("https://github.com/o", None),
    ("/srv/mirror/stadionuhr.git", None),
    (None, None),
])
def test_slug_from_url(url, slug):
    assert su.slug_from_url(url) == slug


def test_release_repo_prefers_the_root_config_then_env_then_default(tmp_path):
    conf = tmp_path / "update.conf"
    assert su.release_repo(conf, env={}) == (su.DEFAULT_REPO, "default")
    assert su.release_repo(conf, env={su.REPO_ENV: "fork/scoreboard"}) == ("fork/scoreboard", "env")
    assert su.release_repo(conf, env={su.REPO_ENV: "bad slug/../x"}) == (su.DEFAULT_REPO, "default")
    conf.write_text("REMOTE_URL=https://github.com/club/board.git\n")
    assert su.release_repo(conf, env={su.REPO_ENV: "fork/scoreboard"}) == ("club/board", "conf")
    conf.write_text("REMOTE_URL=/srv/mirror/stadionuhr.git\n")   # root installs from a mirror: GitHub is not asked
    assert su.release_repo(conf, env={}) == (None, "conf_not_github")


# =============================================================================== releases API client
class FakeFetch:
    """Answers by URL; records every request with its headers."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers), timeout))
        status, body = self.answers.get(url, (404, b""))
        return su.HttpResult(status, body if isinstance(body, bytes) else json.dumps(body).encode())


def release_doc(tag="v1.2", **kw):
    return {"tag_name": tag, "name": f"StadionUhr {tag}", "html_url": f"https://github.com/{SLUG}/releases/tag/{tag}",
            "published_at": "2026-11-20T10:00:00Z", "body": "* #70 Admin update card", "draft": False,
            "prerelease": False, **kw}


def api_ok(tag="v1.2", sha=SHA2, **kw):
    return FakeFetch({REL_URL: (200, release_doc(tag, **kw)),
                      f"https://api.github.com/repos/{SLUG}/commits/{tag}": (200, (sha + "\n").encode())})


def test_latest_release_reads_tag_commit_and_notes_without_a_token():
    fetch = api_ok()
    rel = su.latest_release(SLUG, fetch)
    assert rel == {"ref": "v1.2", "kind": "release", "sha": SHA2, "commit": SHA2[:7], "name": "StadionUhr v1.2",
                   "url": f"https://github.com/{SLUG}/releases/tag/v1.2", "published_at": "2026-11-20T10:00:00Z",
                   "notes": "* #70 Admin update card"}
    assert [c[0] for c in fetch.calls] == [REL_URL, f"https://api.github.com/repos/{SLUG}/commits/v1.2"]
    for _url, headers, timeout in fetch.calls:
        assert "Authorization" not in headers and headers["User-Agent"] and 0 < timeout <= 30
    assert fetch.calls[1][1]["Accept"] == "application/vnd.github.sha"


@pytest.mark.parametrize("status,code", [(404, "no_release"), (403, "rate_limited"), (429, "rate_limited"),
                                         (0, "network"), (500, "bad_answer")])
def test_latest_release_failures_are_codes(status, code):
    with pytest.raises(su.ReleaseUnavailable) as e:
        su.latest_release(SLUG, FakeFetch({REL_URL: (status, b"")}))
    assert e.value.code == code


@pytest.mark.parametrize("doc", [
    release_doc("v1.2; reboot"), release_doc("main"), release_doc("../../x"), release_doc("v1.2", draft=True),
    release_doc("v1.2", prerelease=True), ["not", "a", "dict"], {"name": "no tag"},
])
def test_latest_release_rejects_a_bad_tag_before_it_reaches_a_url(doc):
    fetch = FakeFetch({REL_URL: (200, doc)})
    with pytest.raises(su.ReleaseUnavailable) as e:
        su.latest_release(SLUG, fetch)
    assert e.value.code == "bad_answer" and len(fetch.calls) == 1   # the commit URL is never built


def test_latest_release_rejects_a_bad_commit_answer_and_junk_json():
    with pytest.raises(su.ReleaseUnavailable):
        su.latest_release(SLUG, api_ok(sha="not-a-sha"))
    with pytest.raises(su.ReleaseUnavailable):
        su.latest_release(SLUG, FakeFetch({REL_URL: (200, b"{not json")}))
    with pytest.raises(su.ReleaseUnavailable):
        su.latest_release("../etc", FakeFetch({}))


def test_release_fields_are_bounded_and_foreign_links_dropped():
    rel = su.parse_release(release_doc(body="x" * 10_000, name="", html_url="https://evil.example/r"))
    assert len(rel["notes"]) == su.NOTES_MAX and rel["name"] == "v1.2" and rel["url"] is None


def test_http_get_only_talks_to_the_github_api_and_never_raises(monkeypatch):
    def unexpected(req, timeout):
        raise AssertionError("must not open a connection")
    monkeypatch.setattr(su.urllib.request, "urlopen", unexpected)
    assert su.http_get("https://evil.example/x", {}, 1).error == "refused url"
    assert su.http_get("https://api.github.com.evil.example/x", {}, 1).error == "refused url"

    def boom(req, timeout):
        raise urllib.error.URLError("no route")
    monkeypatch.setattr(su.urllib.request, "urlopen", boom)
    res = su.http_get(REL_URL, {"Accept": "x"}, 1)
    assert res.status == 0 and "no route" in res.error

    def http404(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
    monkeypatch.setattr(su.urllib.request, "urlopen", http404)
    assert su.http_get(REL_URL, {}, 1).status == 404

    def timeout_(req, timeout):
        raise TimeoutError("timed out")
    monkeypatch.setattr(su.urllib.request, "urlopen", timeout_)
    assert su.http_get(REL_URL, {}, 1).status == 0


# =============================================================================== the updater with releases
class StrictRunner:
    def __init__(self):
        self.queue, self.calls = [], []

    def expect(self, args, rc=0, out="", err=""):
        self.queue.append((list(args), rc, out, err))
        return self

    def __call__(self, args, timeout):
        self.calls.append(list(args))
        assert self.queue, f"unexpected call {args}"
        want, rc, out, err = self.queue.pop(0)
        assert list(args) == want, f"\n got  {args}\n want {want}"
        return up.Result(rc, out, err)

    def done(self):
        assert not self.queue, f"expected calls not made: {self.queue}"


def git(repo, *a):
    return ["git", "-C", str(repo), *a]


def make(tmp_path, fetch, version="1.1", slug=SLUG):
    run = StrictRunner()
    u = up.Updater(repo=tmp_path / "repo", state_dir=tmp_path / "state", run=run, clock=lambda: 1000.0,
                   version=version, fetch=fetch, release_repo=lambda: (slug, "conf"))
    return u, run


def test_check_uses_the_release_and_never_lists_remote_tags(tmp_path):
    u, run = make(tmp_path, api_ok())
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    snap = u.check()
    run.done()
    assert snap["available"] is True and snap["source"] == "release" and snap["repo"] == SLUG
    assert snap["latest"]["ref"] == "v1.2" and snap["latest"]["notes"] and snap["current"] == {"version": "1.1",
                                                                                              "commit": SHA1[:7]}
    stored = json.loads(u.check_file.read_text())
    assert stored["latest"]["sha"] == SHA2 and stored["source"] == "release"


def test_check_falls_back_to_git_tags_without_a_release(tmp_path):
    u, run = make(tmp_path, FakeFetch({}))   # 404: no release yet, or a private repository
    run.expect(git(u.repo, "ls-remote", "--tags", "origin", "refs/tags/v*"), out=f"{SHA2}\trefs/tags/v1.2\n")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    snap = u.check()
    run.done()
    assert snap["source"] == "git" and snap["latest"]["kind"] == "tag" and snap["available"] is True
    assert json.loads(u.check_file.read_text())["release_error"] == "no_release"


def test_check_without_a_github_remote_does_not_ask_github(tmp_path):
    fetch = api_ok()
    u, run = make(tmp_path, fetch, slug=None)
    run.expect(git(u.repo, "ls-remote", "--tags", "origin", "refs/tags/v*"), out="")
    run.expect(git(u.repo, "ls-remote", "origin", "refs/heads/main"), out=f"{SHA2}\trefs/heads/main\n")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    assert u.check()["latest"]["ref"] == "main" and fetch.calls == []
    run.done()


def test_check_up_to_date_when_the_release_is_installed(tmp_path):
    u, run = make(tmp_path, api_ok(), version="1.2")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=0)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA2 + "\n")
    assert u.check()["available"] is False
    run.done()


def test_an_older_release_is_never_offered(tmp_path):
    u, run = make(tmp_path, api_ok(tag="v1.2"), version="1.3")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)   # not in HEAD, but older
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    assert u.check()["available"] is False
    run.done()


def test_the_default_updater_uses_the_blocked_default_fetch(tmp_path, no_github_api):
    run = StrictRunner()
    u = up.Updater(repo=tmp_path / "repo", state_dir=tmp_path / "state", run=run, clock=lambda: 1.0,
                   release_repo=lambda: (SLUG, "default"))
    run.expect(git(u.repo, "ls-remote", "--tags", "origin", "refs/tags/v*"), rc=128, err="Could not resolve host")
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    assert u.check()["error"] == "network" and no_github_api == [REL_URL]


def seed(u, sha=SHA2, ref="v1.2"):
    u.state_dir.mkdir(parents=True, exist_ok=True)
    u.check_file.write_text(json.dumps({"checked_at": 5.0, "error": None, "source": "release",
                                        "latest": {"ref": ref, "kind": "release", "sha": sha, "commit": sha[:7]}}))


def test_install_refused_while_a_game_is_on_the_board_touches_nothing(tmp_path):
    u, run = make(tmp_path, FakeFetch({}))
    seed(u)
    with pytest.raises(up.UpdateRefused) as e:
        u.start_install(clock_running=False, game_on_board=True, prepare=lambda latest: pytest.fail("armed"))
    assert e.value.code == "game_on_board" and "Spiel" in str(e.value)
    assert run.calls == [] and not u.target_file.exists()


def test_install_of_a_release_writes_the_exact_tag_target(tmp_path):
    u, run = make(tmp_path, FakeFetch({}))
    seed(u)
    run.expect(UNIT_STATE, out="inactive\n")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    run.expect(START_UNIT)
    assert u.start_install(clock_running=False, game_on_board=False)["started"] is True
    run.done()
    assert u.target_file.read_text() == f"{SHA2} v1.2\n"


# =============================================================================== endpoint guards
@pytest.fixture
def rig(tmp_path, monkeypatch):
    run = StrictRunner()
    updater = up.Updater(repo=tmp_path / "repo", state_dir=tmp_path / "state", run=run, clock=lambda: 1000.0,
                         version="1.1", fetch=FakeFetch({}), release_repo=lambda: (SLUG, "conf"))
    monkeypatch.setattr(api_system, "Updater", lambda: updater)
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "cap", data_dir=tmp_path / "data")
    return TestClient(app, client=("127.0.0.1", 5555)), run, updater, engine


def unlock(c):
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200


def expect_start(run, updater):
    run.expect(UNIT_STATE, out="inactive\n")
    run.expect(git(updater.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(updater.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    run.expect(START_UNIT)


def test_state_tells_the_admin_page_about_a_game_on_the_board(rig):
    c, run, updater, engine = rig
    seed(updater)
    run.expect(git(updater.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(updater.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    assert c.get("/api/system/update").json()["game_on_board"] is False
    engine.board.home.score = 1
    engine.board.touch()
    run.expect(git(updater.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    body = c.get("/api/system/update").json()
    assert body["game_on_board"] is True and body["available"] is True and body["source"] == "release"


def test_install_endpoint_refuses_a_game_on_the_board(rig):
    c, run, updater, engine = rig
    unlock(c)
    seed(updater)
    engine.board.home.score = 1
    engine.board.touch()
    r = c.post("/api/system/update/install")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "game_on_board"
    assert run.calls == [] and not updater.target_file.exists()


def test_install_endpoint_starts_the_unit_from_the_admin_session(rig):
    c, run, updater, _engine = rig
    unlock(c)
    seed(updater)
    expect_start(run, updater)
    r = c.post("/api/system/update/install")
    run.done()
    assert r.status_code == 202 and r.json()["target"]["ref"] == "v1.2"


def test_install_endpoint_refuses_an_api_token(rig):
    c, run, updater, _engine = rig
    unlock(c)
    tok = c.post("/api/admin/tokens", json={"name": "ci"})
    assert tok.status_code in (200, 201), tok.text
    secret = tok.json()["token"]
    seed(updater)
    bare = TestClient(c.app, client=("192.168.1.50", 1))
    run.expect(UNIT_STATE, out="inactive\n")      # a token is an admin: it may read the status ...
    assert bare.get("/api/system/update/status", headers={"Authorization": f"Bearer {secret}"}).status_code == 200
    r = bare.post("/api/system/update/install", headers={"Authorization": f"Bearer {secret}"})
    assert r.status_code == 403                    # ... but never hand a version to root
    assert not updater.target_file.exists() and START_UNIT not in run.calls


def test_install_endpoint_refuses_another_site(rig):
    c, run, updater, _engine = rig
    unlock(c)
    seed(updater)
    r = c.post("/api/system/update/install", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and run.calls == [] and not updater.target_file.exists()


def test_install_endpoint_needs_the_pin_even_on_the_panel_itself(rig):
    c, run, updater, _engine = rig
    seed(updater)
    assert c.post("/api/system/update/install").status_code == 401
    assert run.calls == []


# =============================================================================== hostile answers (verifier, PR #79)
HUGE = "v" + "1" * 5000 + ".1"


def test_huge_number_parts_are_no_version_and_no_tag():
    assert su.parse_version(HUGE) is None and su.parse_version("1" * 5000) is None
    assert not su.RELEASE_REF_RE.match(HUGE) and not up.TAG_RE.match(HUGE)
    assert su.next_release([HUGE, "v1.3"]) == "v1.4" and su.latest_numbered_tag([HUGE]) is None
    assert su.parse_version("v9999.9999") == (9999, 9999) and su.parse_version("v10000.1") is None


@pytest.mark.parametrize("text", ["v1.2\n", "v1.2\r\n", "v1.2 ", "v1.2\nv9.9"])
def test_a_trailing_newline_is_no_tag(text):
    assert not su.RELEASE_REF_RE.match(text) and not up.TAG_RE.match(text)
    with pytest.raises(su.ReleaseUnavailable):
        su.parse_release(release_doc(text))


def test_slug_and_sha_reject_a_trailing_newline():
    assert not su.SLUG_RE.match("o/r\n") and not su.SHA_RE.match(SHA1 + "\n") and not up.SHA_RE.match(SHA1 + "\n")
    assert su.slug_from_url("https://github.com/o/r.git\n") == "o/r"          # read from a file: stripped first
    assert su.release_repo("/nonexistent", env={su.REPO_ENV: "o/r\n"}) == ("o/r", "env")   # stripped, then checked


def test_a_huge_release_tag_from_the_api_is_a_failed_check_not_an_error(tmp_path):
    u, run = make(tmp_path, FakeFetch({REL_URL: (200, release_doc(HUGE))}))
    run.expect(git(u.repo, "ls-remote", "--tags", "origin", "refs/tags/v*"),
               out=f"{SHA2}\trefs/tags/{HUGE}\n{SHA2}\trefs/tags/v1.2\n")   # and a huge tag on the remote is skipped
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    snap = u.check()
    run.done()
    assert snap["source"] == "git" and snap["latest"]["ref"] == "v1.2"


def test_a_huge_ref_in_check_json_does_not_break_the_state_endpoint(rig):
    c, run, updater, _engine = rig
    seed(updater, ref=HUGE)
    run.expect(git(updater.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(updater.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    r = c.get("/api/system/update")
    assert r.status_code == 200 and r.json()["latest"]["ref"] == HUGE


def test_deeply_nested_json_is_a_failed_check(tmp_path):
    nested = b"[" * 200_000 + b"]" * 200_000
    with pytest.raises(su.ReleaseUnavailable) as e:
        su.latest_release(SLUG, FakeFetch({REL_URL: (200, nested)}))
    assert e.value.code == "bad_answer"
    u, run = make(tmp_path, FakeFetch({REL_URL: (200, nested)}))
    run.expect(git(u.repo, "ls-remote", "--tags", "origin", "refs/tags/v*"), out="")
    run.expect(git(u.repo, "ls-remote", "origin", "refs/heads/main"), out="")
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    assert u.check()["error"] == "git"
    u.check_file.write_bytes(nested)                                       # a check.json someone broke
    assert u.snapshot()["latest"] is None


def test_the_status_poll_keeps_the_admin_session_alive_only_while_an_install_runs(rig, monkeypatch):
    c, _run, updater, _engine = rig
    now = [1000.0]
    c.app.state.auth.clock = lambda: now[0]
    unlock(c)
    monkeypatch.setattr(updater, "install_running", lambda: True)
    for _ in range(480):                                   # two hours of the panel's progress poll, longer than any install
        now[0] += 15
        r = c.get("/api/system/update/status")
        assert r.status_code == 200 and r.json()["installing"] is True
    assert c.get("/api/session").json()["role"] == "admin"      # the progress view is not lost
    monkeypatch.setattr(updater, "install_running", lambda: False)
    for _ in range(60):                                    # the install is over: polls alone no longer extend it
        now[0] += 15
        c.get("/api/system/update/status")
    assert c.get("/api/session").json()["role"] == "operator"


def test_engine_game_blocks_update_only_until_the_game_is_final():
    e = Engine(MockTransport(), Scoreboard())
    assert not e.game_blocks_update() and not e.game_on_board()
    e.board.begin_game()
    e.board.home.score = 1
    e.board.touch()
    assert e.game_blocks_update() and e.game_on_board()
    e.board.clock.start()
    try:
        assert e.game_blocks_update() and e.state()["update_blocked"] is True
    finally:
        e.board.clock.stop()
    assert e.game_blocks_update()                    # paused, still a game in progress
    e.board.end_game()
    assert e.game_on_board() and not e.game_blocks_update()
    assert e.state()["game_on_board"] is True and e.state()["update_blocked"] is False


def test_engine_aborted_and_period_end_finals_do_not_block_update():
    e = Engine(MockTransport(), Scoreboard())
    e.board.begin_game()
    e.board.home.score = 1
    e.board.touch()
    e.board.clock.start()
    e.board.clock.stop()
    e.board.abort_game()
    assert e.board.final_reason == "aborted" and e.game_on_board() and not e.game_blocks_update()
    e2 = Engine(MockTransport(), Scoreboard())
    e2.board.begin_game()
    e2.board.home.score = 1
    e2.board.touch()
    e2.board._finish("period_end")
    assert e2.board.final_reason == "period_end" and e2.game_on_board() and not e2.game_blocks_update()


def test_final_game_allows_the_update_endpoints(rig):
    c, run, updater, engine = rig
    unlock(c)
    seed(updater)
    engine.board.home.score = 1
    engine.board.touch()
    engine.board.end_game()
    expect_start(run, updater)
    r = c.post("/api/system/update/install")
    run.done()
    assert r.status_code == 202 and r.json()["target"]["ref"] == "v1.2"


def test_state_view_of_a_final_game_is_not_blocking(rig):
    c, run, updater, engine = rig
    seed(updater)
    run.expect(git(updater.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(updater.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    engine.board.home.score = 1
    engine.board.touch()
    engine.board.end_game()
    body = c.get("/api/system/update").json()
    assert body["game_on_board"] is False and body["available"] is True


def test_paused_game_still_blocks_the_update_endpoints(rig):
    c, run, updater, engine = rig
    unlock(c)
    seed(updater)
    engine.board.home.score = 1
    engine.board.touch()
    r = c.post("/api/system/update/install")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "game_on_board"
    assert run.calls == [] and not updater.target_file.exists()


def test_running_clock_blocks_the_update_endpoint(rig):
    c, run, updater, engine = rig
    unlock(c)
    seed(updater)
    engine.board.begin_game()
    engine.board.clock.start()
    try:
        r = c.post("/api/system/update/install")
    finally:
        engine.board.clock.stop()
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running"
    assert run.calls == [] and not updater.target_file.exists()


def test_tied_period_end_final_still_blocks_update():
    """Tied after a period end: overtime or a shootout may follow, so the game is not over yet."""
    e = Engine(MockTransport(), Scoreboard())
    e.board.begin_game()
    e.board.home.score = e.board.guest.score = 1
    e.board.touch()
    e.board._finish("period_end")
    assert e.board.decision_pending and e.game_on_board() and e.game_blocks_update()
    assert e.state()["update_blocked"] is True
    e.board.end_game()    # an explicit "Spiel beenden" decides the tie: a real end
    assert e.board.final_reason == "end_game" and not e.board.decision_pending
    assert e.game_on_board() and not e.game_blocks_update() and e.state()["update_blocked"] is False


def test_end_game_on_a_tied_final_records_a_real_end_without_a_horn():
    b = Scoreboard()
    b.begin_game()
    b.home.score = b.guest.score = 1
    b._finish("period_end", now=1.0)
    v = b.version
    horns = []
    b.horn = lambda *a, **kw: horns.append(a)
    b.end_game()
    assert b.phase == "final" and b.final_reason == "end_game" and not b.decision_pending
    assert b.final_at > 1.0 and b.version != v and horns == []
    with pytest.raises(ValueError):
        b.start_overtime()                      # no overtime after an explicit end
    r, at, ver = b.final_reason, b.final_at, b.version
    b.end_game()                                # any other final keeps its state: a no-op
    assert (b.final_reason, b.final_at, b.version) == (r, at, ver)
    e = Engine(MockTransport(), Scoreboard())
    a = e.board
    a.begin_game()
    a.home.score = 2
    a._finish("period_end")
    assert not e.game_blocks_update()
    a.end_game()
    assert a.final_reason == "end_game"        # decided by the score: "Spiel beenden" ends it for good too (#331)
    assert not e.game_blocks_update()          # and the update gate stays open


@pytest.mark.parametrize("preset,blocks", [("DEB_SENIOR", True), ("DEB_U13", False), ("TRAINING", False)])
def test_tied_final_blocks_only_in_a_mode_with_an_overtime(preset, blocks):
    e = Engine(MockTransport(), Scoreboard(preset=preset))
    e.board.begin_game()
    e.board.home.score = e.board.guest.score = 1
    e.board.touch()
    e.board._finish("period_end")
    assert e.board.decision_pending and e.game_on_board()
    assert e.game_blocks_update() is blocks and e.state()["update_blocked"] is blocks


def test_tied_final_with_a_null_overtime_does_not_crash_the_gate():
    """A hand-edited custom mode may carry ``"overtime_minutes": null``: the gate treats it as no overtime."""
    import dataclasses
    e = Engine(MockTransport(), Scoreboard(preset="DEB_SENIOR"))
    e.board.begin_game()
    e.board.home.score = e.board.guest.score = 1
    e.board.touch()
    e.board._finish("period_end")
    e.board.preset = dataclasses.replace(e.board.preset, overtime_minutes=None)
    assert e.board.decision_pending
    assert e.game_blocks_update() is False and e.state()["update_blocked"] is False
