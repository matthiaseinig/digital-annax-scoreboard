"""scripts/release.py (issue #76): numbering from the remote's tags, notes from merged pull requests, dry run by
default, the apply path with its undo after a failed push, and the recovery of a tag pushed without a release.

A throwaway repository whose origin is configured as ``https://github.com/owner/board.git`` and rewritten by
``url.<bare>.insteadOf`` to a local bare repository, and a fake ``gh`` that keeps its releases in a file. Nothing
reaches GitHub."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release_script", ROOT / "scripts" / "release.py")
release = importlib.util.module_from_spec(spec)
sys.modules["release_script"] = release   # dataclasses look the module up while the class is made
spec.loader.exec_module(release)

FAKE_GH = """#!{python}
import json, os, sys
log = os.environ["FAKE_GH_LOG"]
rels = os.environ["FAKE_GH_RELEASES"]
args = sys.argv[1:]
entry = {{"args": args}}
known = open(rels, encoding="utf-8").read().split() if os.path.exists(rels) else []
if args[:2] == ["release", "create"]:
    entry["notes"] = open(args[args.index("--notes-file") + 1], encoding="utf-8").read()
with open(log, "a", encoding="utf-8") as f:
    f.write(json.dumps(entry) + "\\n")
if args[:2] == ["pr", "list"]:
    print(open(os.environ["FAKE_GH_PRS"], encoding="utf-8").read())
elif args[:2] == ["release", "view"]:
    if args[2] not in known:
        sys.stderr.write("release not found\\n")
        sys.exit(1)
elif args[:2] == ["release", "create"]:
    if os.path.exists(os.environ["FAKE_GH_FAIL"]):
        sys.stderr.write("HTTP 502: Bad Gateway\\n")
        sys.exit(1)
    with open(rels, "a", encoding="utf-8") as f:
        f.write(args[2] + "\\n")
"""
GITHUB_URL = "https://github.com/owner/board.git"


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A clone of a local bare remote with two merged-PR commits on main; ``gh`` is a recording fake."""
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": os.devnull,
                 "GIT_CONFIG_NOSYSTEM": "1"}.items():
        monkeypatch.setenv(k, v)
    remote = tmp_path / "remote.git"
    sh(tmp_path, "git", "init", "-q", "--bare", "-b", "main", str(remote))
    work = tmp_path / "work"
    sh(tmp_path, "git", "clone", "-q", str(remote), str(work))
    sh(work, "git", "checkout", "-q", "-b", "main")
    # origin reads as the GitHub repository; git itself talks to the local bare repository
    sh(work, "git", "config", f"url.{remote}.insteadOf", GITHUB_URL)
    sh(work, "git", "remote", "set-url", "origin", GITHUB_URL)
    (work / "stadionuhr").mkdir()
    (work / "stadionuhr" / "VERSION").write_text("0.3.0\n")
    sh(work, "git", "add", ".")
    sh(work, "git", "commit", "-q", "-m", "init")
    first = sh(work, "git", "rev-parse", "HEAD").strip()
    (work / "a.txt").write_text("a")
    sh(work, "git", "add", ".")
    sh(work, "git", "commit", "-q", "-m", "feat: a (#5)")
    second = sh(work, "git", "rev-parse", "HEAD").strip()
    sh(work, "git", "push", "-q", "origin", "main")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable))
    gh.chmod(0o755)
    prs = tmp_path / "prs.json"
    prs.write_text(json.dumps([
        {"number": 5, "title": "Admin update card", "url": "u5", "mergeCommit": {"oid": second}},
        {"number": 3, "title": "Initial", "url": "u3", "mergeCommit": {"oid": first}},
        {"number": 2, "title": "Old, before the last tag", "url": "u2", "mergeCommit": {"oid": "f" * 40}},
    ]))
    log = tmp_path / "gh.log"
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_LOG", str(log))
    monkeypatch.setenv("FAKE_GH_PRS", str(prs))
    monkeypatch.setenv("FAKE_GH_RELEASES", str(tmp_path / "releases.txt"))
    monkeypatch.setenv("FAKE_GH_FAIL", str(tmp_path / "GH_FAIL"))
    # the default repository is the devices' setting; never the host's /etc/stadionuhr/update.conf here
    monkeypatch.setattr(release, "release_repo", lambda: ("owner/board", "env"))
    return {"work": work, "remote": remote, "log": log, "first": first, "second": second, "tmp": tmp_path}


def run_main(repo, *argv):
    out = []
    rc = release.main(list(argv), cwd=repo["work"], out=out.append)
    return rc, "\n".join(out)


def gh_calls(repo):
    if not repo["log"].exists():
        return []
    return [json.loads(line) for line in repo["log"].read_text().splitlines()]


def test_dry_run_is_the_default_and_changes_nothing(repo):
    work = repo["work"]
    before = sh(work, "git", "rev-parse", "HEAD")
    rc, out = run_main(repo)
    assert rc == 0, out
    assert "Next release: v1.1 (previous: none," in out and "Dry run" in out
    assert "- Initial (#3)" in out and "- Admin update card (#5)" in out and "#2" not in out
    assert "git push --atomic origin HEAD:refs/heads/main refs/tags/v1.1" in out
    assert sh(work, "git", "tag", "--list") == "" and sh(work, "git", "rev-parse", "HEAD") == before
    assert (work / "stadionuhr" / "VERSION").read_text() == "0.3.0\n"
    assert sh(work, "git", "ls-remote", "--tags", "origin") == ""
    assert [c["args"][:2] for c in gh_calls(repo)] == [["pr", "list"]]   # read only (no tag yet: nothing to view)
    assert "repository owner/board" in out


def test_apply_commits_the_version_tags_pushes_and_publishes(repo):
    work, remote = repo["work"], repo["remote"]
    rc, out = run_main(repo, "--apply")
    assert rc == 0, out
    assert (work / "stadionuhr" / "VERSION").read_text() == "1.1\n"
    assert sh(work, "git", "log", "-1", "--format=%s") == "chore: release v1.1\n"
    assert sh(work, "git", "status", "--porcelain") == ""
    head = sh(work, "git", "rev-parse", "HEAD").strip()
    assert sh(remote, "git", "rev-parse", "main").strip() == head
    assert sh(remote, "git", "rev-parse", "v1.1^{commit}").strip() == head
    assert sh(remote, "git", "cat-file", "-t", "v1.1").strip() == "tag"              # annotated
    assert sh(remote, "git", "show", "v1.1:stadionuhr/VERSION") == "1.1\n"            # the tag carries the number
    rel = [c for c in gh_calls(repo) if c["args"][:2] == ["release", "create"]]
    assert len(rel) == 1
    args = rel[0]["args"]
    assert args[2] == "v1.1" and "--verify-tag" in args and args[args.index("--repo") + 1] == "owner/board"
    assert "- Initial (#3)" in rel[0]["notes"] and "- Admin update card (#5)" in rel[0]["notes"]


def test_second_release_bumps_the_minor_and_lists_only_the_new_batch(repo):
    work = repo["work"]
    assert run_main(repo, "--apply")[0] == 0
    (work / "b.txt").write_text("b")
    sh(work, "git", "add", ".")
    sh(work, "git", "commit", "-q", "-m", "feat: b (#7)")
    third = sh(work, "git", "rev-parse", "HEAD").strip()
    sh(work, "git", "push", "-q", "origin", "main")
    prs = json.loads(Path(os.environ["FAKE_GH_PRS"]).read_text())
    prs.append({"number": 7, "title": "Next thing", "url": "u7", "mergeCommit": {"oid": third}})
    Path(os.environ["FAKE_GH_PRS"]).write_text(json.dumps(prs))
    rc, out = run_main(repo)
    assert rc == 0 and "Next release: v1.2 (previous: v1.1," in out
    assert "- Next thing (#7)" in out and "#5" not in out and "#3" not in out
    rc, out = run_main(repo, "--major")
    assert "Next release: v2.0 (previous: v1.1," in out


@pytest.mark.parametrize("spoil,problem", [
    ("dirty", "uncommitted changes"),
    ("ahead", "is not origin/main"),
])
def test_apply_refuses_an_unclean_state_and_changes_nothing(repo, spoil, problem):
    work = repo["work"]
    if spoil == "dirty":
        (work / "a.txt").write_text("changed")
    else:
        (work / "c.txt").write_text("c")
        sh(work, "git", "add", ".")
        sh(work, "git", "commit", "-q", "-m", "local only")
    rc, out = run_main(repo, "--apply")
    assert rc == 1 and problem in out and "refused" in out
    assert sh(work, "git", "tag", "--list") == "" and sh(repo["remote"], "git", "tag", "--list") == ""
    assert not [c for c in gh_calls(repo) if c["args"][:2] == ["release", "create"]]


def test_nothing_to_release_right_after_a_release(repo):
    assert run_main(repo, "--apply")[0] == 0
    rc, out = run_main(repo, "--apply")
    assert rc == 1 and "nothing to release" in out


def test_bad_repo_argument_is_refused(repo):
    assert run_main(repo, "--repo", "a/b; rm -rf /")[0] == 2
    assert gh_calls(repo) == []


def test_numbering_follows_the_remote_tags_not_local_ones(repo):
    work = repo["work"]
    sh(work, "git", "tag", "v1.7")                      # a local tag nobody pushed does not count
    rc, out = run_main(repo)
    assert "Next release: v1.1" in out, out
    sh(work, "git", "tag", "-d", "v1.7")
    sh(repo["remote"], "git", "tag", "v1.4", repo["first"])          # a tag on the remote does (with its release)
    Path(os.environ["FAKE_GH_RELEASES"]).write_text("v1.4\n")
    rc, out = run_main(repo)
    assert "Next release: v1.5 (previous: v1.4" in out and "- Admin update card (#5)" in out and "#3" not in out


def test_failed_push_undoes_the_release_commit_and_the_tag(repo):
    work, remote = repo["work"], repo["remote"]
    before = sh(work, "git", "rev-parse", "HEAD")
    hook = remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho rejected by test >&2\nexit 1\n")
    hook.chmod(0o755)
    rc, out = run_main(repo, "--apply")
    assert rc == 1 and "Nothing was published" in out, out
    assert sh(work, "git", "rev-parse", "HEAD") == before                     # the release commit is gone
    assert sh(work, "git", "tag", "--list") == ""                             # and the tag
    assert (work / "stadionuhr" / "VERSION").read_text() == "0.3.0\n" and sh(work, "git", "status", "--porcelain") == ""
    assert sh(remote, "git", "tag", "--list") == ""
    assert not [c for c in gh_calls(repo) if c["args"][:2] == ["release", "create"]]
    hook.unlink()                                                             # the next try starts clean
    rc, out = run_main(repo, "--apply")
    assert rc == 0 and "Released v1.1." in out, out


def test_failed_release_after_the_push_is_created_by_the_next_run(repo):
    fail = repo["tmp"] / "GH_FAIL"
    fail.write_text("")
    rc, out = run_main(repo, "--apply")
    assert rc == 1 and "without a GitHub release" in out, out
    assert sh(repo["remote"], "git", "tag", "--list") == "v1.1\n"            # pushed
    fail.unlink()
    rc, out = run_main(repo)                                                  # dry run says what it will do
    assert rc == 0 and "Tag v1.1 is on the remote without a GitHub release" in out, out
    assert "git push" not in out and "write stadionuhr/VERSION" not in out
    rc, out = run_main(repo, "--apply")
    assert rc == 0 and "Released v1.1." in out, out
    creates = [c for c in gh_calls(repo) if c["args"][:2] == ["release", "create"]]
    assert [c["args"][2] for c in creates] == ["v1.1", "v1.1"]                # the failed one, then the retry
    assert "- Initial (#3)" in creates[-1]["notes"] and "- Admin update card (#5)" in creates[-1]["notes"]
    assert sh(repo["remote"], "git", "tag", "--list") == "v1.1\n"            # no v1.2 was numbered
    rc, out = run_main(repo, "--apply")
    assert rc == 1 and "nothing to release" in out


def test_releases_go_to_the_repository_of_the_remote(repo):
    rc, out = run_main(repo, "--repo", "someone/else")
    assert rc == 1 and "remote origin is owner/board, releases go to someone/else" in out, out
    rc, out = run_main(repo, "--apply", "--repo", "someone/else")
    assert rc == 1 and "refused" in out and sh(repo["remote"], "git", "tag", "--list") == ""


def test_default_repository_is_the_devices_setting(repo, monkeypatch):
    monkeypatch.setattr(release, "release_repo", lambda: ("matthiaseinig/digital-annax-scoreboard", "default"))
    rc, out = run_main(repo)
    assert rc == 1 and "releases go to matthiaseinig/digital-annax-scoreboard" in out


def test_ssh_remote_url_is_understood(repo):
    sh(repo["work"], "git", "config", f"url.{repo['remote']}.insteadOf", "git@github.com:owner/board.git")
    sh(repo["work"], "git", "remote", "set-url", "origin", "git@github.com:owner/board.git")
    rc, out = run_main(repo)
    assert rc == 0 and "Next release: v1.1" in out, out
