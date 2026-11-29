#!/usr/bin/env python3
"""Number and publish a StadionUhr release (issue #76). Dry run by default: nothing is written, tagged or pushed.

    python3 scripts/release.py                 show the next version, the release notes and every command
    python3 scripts/release.py --apply         do it
    python3 scripts/release.py --major         vX.Y -> v(X+1).0 instead of vX.(Y+1)

Numbering (stadionuhr/selfupdate.py ``next_release``): the first release is v1.1, every release after it bumps the
minor number ("one release per batch of work"), ``--major`` starts the next major number. The number comes from the
tags on the remote (``git ls-remote --tags``), not from local tags.

Repository: ``--repo owner/name``, default the same setting the devices use to find releases
(``selfupdate.release_repo``: /etc/stadionuhr/update.conf, else STADIONUHR_RELEASE_REPO, else
matthiaseinig/digital-annax-scoreboard). The git remote (``--remote``, default origin) must be that repository, so
the tag is pushed where the release is made and where the devices look.

With ``--apply``, from a clean checkout of main that equals the remote's main:
  1. write the number to stadionuhr/VERSION (the app shows it as the installed release) and commit
     "chore: release vX.Y",
  2. tag that commit (annotated tag vX.Y),
  3. push the commit to main and the tag in one atomic push (both or neither),
  4. create the GitHub release with ``gh release create --verify-tag``, notes listing the pull requests merged since
     the previous release tag.
A failure before or during the push undoes steps 1 and 2 locally (the release commit and the tag are removed). If
the release cannot be created after the push, the tag is on the remote without a release: run the script again, it
finds that tag and creates its release instead of numbering a new one.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from stadionuhr.selfupdate import (  # noqa: E402
    NUMBERED_TAG_RE, SLUG_RE, latest_numbered_tag, next_release, release_repo, slug_from_url)

VERSION_PATH = Path("stadionuhr") / "VERSION"
PR_LIMIT = 1000
SSH_URL_RE = re.compile(r"^(?:git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?\Z")


class ReleaseError(Exception):
    pass


Runner = Callable[[list[str]], str]


def make_runner(cwd: Path) -> Runner:
    def run(args: list[str]) -> str:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)
        if p.returncode != 0:
            raise ReleaseError(f"{' '.join(args)} failed ({p.returncode}): {(p.stderr or p.stdout).strip()}")
        return p.stdout
    return run


@dataclass
class Plan:
    version: str
    previous: str | None
    prs: list[dict]
    notes: str
    repo: str
    publish_only: bool = False          # the tag is on the remote already, only its GitHub release is missing
    problems: list[str] = field(default_factory=list)

    @property
    def number(self) -> str:
        return self.version[1:]


# ---- facts ---------------------------------------------------------------------------------------------------------
def remote_slug(run: Runner, remote: str) -> str | None:
    """owner/repo of the remote's configured URL (as written in the config, https or ssh), or None."""
    try:
        url = run(["git", "config", "--get", f"remote.{remote}.url"]).strip()
    except ReleaseError:
        return None
    m = SSH_URL_RE.match(url)
    return m.group(1) if m else slug_from_url(url)


def remote_tags(run: Runner, remote: str) -> list[str]:
    """The release-numbered tags on the remote."""
    out = run(["git", "ls-remote", "--tags", remote, "refs/tags/v*"])
    names = set()
    for line in out.splitlines():
        _sha, _, ref = line.partition("\t")
        name = ref.removeprefix("refs/tags/").removesuffix("^{}")
        if NUMBERED_TAG_RE.match(name):
            names.add(name)
    return sorted(names)


def release_exists(run: Runner, tag: str, repo: str) -> bool:
    try:
        run(["gh", "release", "view", tag, "--repo", repo, "--json", "tagName"])
        return True
    except ReleaseError as e:
        if "release not found" in str(e).lower():
            return False
        raise   # auth or network: we cannot tell, so we do not guess


def merged_prs(run: Runner, commits: set[str], repo: str) -> list[dict]:
    """Merged pull requests whose merge commit is one of ``commits`` (the batch of this release)."""
    args = ["gh", "pr", "list", "--state", "merged", "--base", "main", "--limit", str(PR_LIMIT),
            "--json", "number,title,url,mergeCommit", "--repo", repo]
    prs = json.loads(run(args) or "[]")
    keep = [p for p in prs if isinstance(p, dict) and ((p.get("mergeCommit") or {}).get("oid") in commits)]
    return sorted(keep, key=lambda p: int(p.get("number", 0)))


def render_notes(version: str, previous: str | None, prs: list[dict]) -> str:
    head = f"StadionUhr {version}"
    since = f"Changes since {previous}:" if previous else "Changes in this first numbered release:"
    lines = [f"- {p.get('title', '').strip()} (#{p.get('number')})" for p in prs]
    if not lines:
        lines = ["- Maintenance (no pull requests in this batch)."]
    return "\n".join([head, "", since, "", *lines, ""])


def batch(run: Runner, previous: str | None, until: str) -> set[str]:
    rev_range = f"refs/tags/{previous}..{until}" if previous else until
    return set(run(["git", "rev-list", rev_range]).split())


# ---- plan ----------------------------------------------------------------------------------------------------------
def make_plan(run: Runner, major: bool, repo: str, remote: str) -> Plan:
    problems = []
    origin = remote_slug(run, remote)
    if origin is None or origin.lower() != repo.lower():
        problems.append(f"remote {remote} is {origin or 'not a GitHub repository'}, releases go to {repo}: "
                        f"pass --repo {origin} or --remote <name of the {repo} remote>" if origin else
                        f"remote {remote} is not a GitHub repository, releases go to {repo}")
    tags = remote_tags(run, remote)
    latest = latest_numbered_tag(tags)

    if latest and not release_exists(run, latest, repo):
        # an earlier --apply pushed the tag but could not create the release: finish that one first
        previous = latest_numbered_tag([t for t in tags if t != latest and _key(t) < _key(latest)])
        prs = merged_prs(run, batch(run, previous, f"refs/tags/{latest}"), repo)
        return Plan(latest, previous, prs, render_notes(latest, previous, prs), repo, True, problems)

    version = next_release(tags, major=major)
    commits = batch(run, latest, "HEAD")
    if not commits:
        problems.append(f"nothing to release: no commit since {latest}")
    if run(["git", "status", "--porcelain", "--untracked-files=no"]).strip():
        problems.append("the working tree has uncommitted changes")
    head = run(["git", "rev-parse", "HEAD"]).strip()
    try:
        main = run(["git", "rev-parse", f"refs/remotes/{remote}/main"]).strip()
    except ReleaseError:
        main = ""
    if head != main:
        problems.append(f"HEAD is not {remote}/main (check out main and pull first)")
    prs = merged_prs(run, commits, repo)
    return Plan(version, latest, prs, render_notes(version, latest, prs), repo, False, problems)


def _key(tag: str) -> tuple[int, ...]:
    return tuple(int(x) for x in tag[1:].split("."))


def gh_create(plan: Plan, notes_file: str) -> list[str]:
    return ["gh", "release", "create", plan.version, "--title", plan.version, "--notes-file", notes_file,
            "--verify-tag", "--repo", plan.repo]


def commands(plan: Plan, remote: str, notes_file: str) -> list[list[str]]:
    if plan.publish_only:
        return [gh_create(plan, notes_file)]
    return [
        ["git", "add", "--", str(VERSION_PATH)],
        ["git", "commit", "-m", f"chore: release {plan.version}", "--", str(VERSION_PATH)],
        ["git", "tag", "-a", plan.version, "-m", f"StadionUhr {plan.version}"],
        ["git", "push", "--atomic", remote, "HEAD:refs/heads/main", f"refs/tags/{plan.version}"],
        gh_create(plan, notes_file),
    ]


# ---- apply ---------------------------------------------------------------------------------------------------------
def _undo(run: Runner, steps: list[list[str]], out) -> None:
    for cmd in steps:
        out("undo $ " + shlex.join(cmd))
        try:
            run(cmd)
        except ReleaseError as e:
            out(f"undo failed: {e}")


def apply(plan: Plan, run: Runner, cwd: Path, remote: str, out=print) -> None:
    if plan.problems:
        raise ReleaseError("refused: " + "; ".join(plan.problems))
    with tempfile.TemporaryDirectory(prefix="stadionuhr-release-") as tmp:
        notes_file = str(Path(tmp) / "notes.md")
        Path(notes_file).write_text(plan.notes, encoding="utf-8")
        cmds = commands(plan, remote, notes_file)
        if not plan.publish_only:
            _publish_new(plan, run, cwd, cmds[:-1], out)
        out("$ " + shlex.join(cmds[-1]))
        try:
            run(cmds[-1])
        except ReleaseError as e:
            raise ReleaseError(f"{e}\nThe tag {plan.version} is on the remote without a GitHub release. Run "
                               "scripts/release.py --apply again: it creates the release for that tag.") from e
    out(f"Released {plan.version}.")


def _publish_new(plan: Plan, run: Runner, cwd: Path, cmds: list[list[str]], out) -> None:
    """VERSION, commit, tag, atomic push. Any failure up to and including the push is undone locally."""
    orig = run(["git", "rev-parse", "HEAD"]).strip()
    add, commit, tag, push = cmds
    (cwd / VERSION_PATH).write_text(plan.number + "\n", encoding="utf-8")
    undo: list[list[str]] = [["git", "checkout", orig, "--", str(VERSION_PATH)]]
    for cmd in (add, commit, tag, push):
        out("$ " + shlex.join(cmd))
        try:
            run(cmd)
        except ReleaseError as e:
            _undo(run, list(reversed(undo)), out)
            raise ReleaseError(f"{e}\nNothing was published; the local release commit and tag were undone.") from e
        if cmd is commit:
            undo = [["git", "reset", "-q", "--keep", orig]]
        elif cmd is tag:
            undo.append(["git", "tag", "-d", plan.version])


# ---- main ----------------------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None, run: Runner | None = None, cwd: Path = ROOT, out=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="really commit, tag, push and publish (default: dry run)")
    ap.add_argument("--major", action="store_true", help="bump the major number: vX.Y -> v(X+1).0")
    ap.add_argument("--repo", help="GitHub repository owner/name (default: the repository the devices check)")
    ap.add_argument("--remote", default="origin", help="git remote of that repository (default: origin)")
    ap.add_argument("--no-fetch", action="store_true", help="do not fetch the remote's main and tags first")
    a = ap.parse_args(argv)
    repo = a.repo or release_repo()[0]
    if not repo or not SLUG_RE.match(repo):
        out(f"bad or missing repository: {repo!r} (pass --repo owner/name)")
        return 2
    run = run or make_runner(cwd)
    try:
        if not a.no_fetch:
            run(["git", "fetch", "--quiet", "--tags", a.remote, "main"])
        plan = make_plan(run, a.major, repo, a.remote)
        if plan.publish_only:
            out(f"Tag {plan.version} is on the remote without a GitHub release: create its release "
                f"(previous: {plan.previous or 'none'}, repository {repo})")
        else:
            out(f"Next release: {plan.version} (previous: {plan.previous or 'none'}, repository {repo})")
        out("")
        out(plan.notes)
        for p in plan.problems:
            out(f"PROBLEM: {p}")
        if not a.apply:
            out("Dry run. With --apply these commands run:")
            if not plan.publish_only:
                out(f"  write {VERSION_PATH}: {plan.number}")
            for cmd in commands(plan, a.remote, "<notes file>"):
                out("  $ " + shlex.join(cmd))
            return 1 if plan.problems else 0
        apply(plan, run, cwd, a.remote, out)
        return 0
    except ReleaseError as e:
        out(str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
