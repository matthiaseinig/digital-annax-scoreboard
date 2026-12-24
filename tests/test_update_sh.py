"""deploy/update.sh, install-units.sh and bootstrap.sh against local bare repositories, with strict fakes on PATH.

Nothing here reaches the network, the real systemctl, sudo or a real service. The "remote" is a bare repository in
a temp folder, named in a root-owned config below SU_DESTDIR (the tests' stand-in for /). The fakes are strict:

* runuser accepts only ``runuser -u pi -- cmd`` and marks the command as running "as pi" (SU_FAKE_AS=pi);
* git on PATH refuses to run unless it runs as pi. update.sh's own root git calls use a clean environment with the
  system PATH, so they never see this fake: any git call from the test PATH is a call into the pi-owned repository;
* tee refuses to write into the app folder unless it runs as pi; pip refuses unless it runs as pi;
* curl answers /api/state with a JSON body: the clock runs while the file CLOCK exists, a game is on the board while
  the file GAME exists (``"update_blocked"``; the file NOGAMEFIELD drops the field, like a server that cannot say), and
  the health check fails while the file BROKEN exists in the app folder (a release that starts but never answers).

Every refusal is also written to the call log as a line starting with "VIOLATION", and every test asserts there is
none, so a mutation that lets root touch the repository or the status file fails loudly.
"""

import fcntl
import json
import os
import re
import shutil
import subprocess
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
REAL = {name: shutil.which(name) for name in ("git", "tee", "install", "chown")}

pytestmark = pytest.mark.skipif(not REAL["git"] or shutil.which("bash") is None or shutil.which("flock") is None,
                                reason="needs git, bash and flock")

# What the real install-units.sh leaves behind that update.sh verifies: a root update.sh and a service unit with
# the recovery line. {extra} runs after it and may break either.
RECOVERY_LINE = "ExecStartPre=-+/usr/local/lib/stadionuhr/update.sh --recover-boot /app pi"
UNITS_STUB = (
    '#!/bin/sh\necho "install-units $0 $*" >> "{log}"\n'
    'mkdir -p "$SU_DESTDIR/usr/local/lib/stadionuhr" "$SU_DESTDIR/etc/systemd/system"\n'
    'printf "#!/bin/sh\\n: new\\n" > "$SU_DESTDIR/usr/local/lib/stadionuhr/update.sh"\n'
    'chmod 755 "$SU_DESTDIR/usr/local/lib/stadionuhr/update.sh"\n'
    'printf "[Service]\\n%s\\n" "' + RECOVERY_LINE + '" > "$SU_DESTDIR/etc/systemd/system/stadionuhr.service"\n'
    '{extra}\n')


def sh(cwd, *args, env=None):
    e = {**os.environ, **GIT_ENV, **(env or {})}
    return subprocess.run(args, cwd=cwd, env=e, capture_output=True, text=True, check=True).stdout.strip()


def write_fakes(bindir: Path, log: Path, app: Path, tmp: Path, dest: Path):
    fakes = {
        "runuser": f'''
if [ "$1" != -u ] || [ "$3" != -- ] || [ -z "$4" ]; then echo "VIOLATION runuser $*" >> "{log}"; exit 97; fi
if [ "$2" != pi ]; then echo "VIOLATION runuser as $2: $*" >> "{log}"; exit 98; fi
echo "runuser $2 $4" >> "{log}"
shift 3
SU_FAKE_AS=pi exec "$@"
''',
        "git": f'''
if [ "$SU_FAKE_AS" != pi ]; then echo "VIOLATION root git $*" >> "{log}"; exit 99; fi
exec "{REAL['git']}" "$@"
''',
        "tee": f'''
case "$*" in *"{app}"*)
  if [ "$SU_FAKE_AS" != pi ]; then echo "VIOLATION root tee $*" >> "{log}"; exit 99; fi ;;
esac
exec "{REAL['tee']}" "$@"
''',
        "systemctl": f'echo "systemctl $*" >> "{log}"\nexit 0\n',
        "curl": f'''
echo "curl $*" >> "{log}"
[ -x "{tmp}/curl-hook" ] && "{tmp}/curl-hook"
[ -e "{app}/BROKEN" ] && exit 22
if [ -e "{tmp}/CLOCK" ]; then r=true; else r=false; fi
if [ -e "{tmp}/GAME" ]; then g='"game_on_board":true,"update_blocked":true,'; else g='"game_on_board":false,"update_blocked":false,'; fi
[ -e "{tmp}/NOGAMEFIELD" ] && g=''
printf '{{"phase":"x",%s"clock":{{"seconds":12.0,"running":%s,"count_down":true}},"home":{{"penalties":[{{"running":true}}]}}}}' "$g" "$r"
''',
        "sleep": "exit 0\n",
        # records what is on disk at the moment of the call: journal text, backup manifest, HEAD, status state
        "sync": f'''
j=NONE; [ -f "{dest}/var/lib/stadionuhr/update/journal" ] && j=$(tr '\\n' ',' < "{dest}/var/lib/stadionuhr/update/journal")
b=0; [ -f "{dest}/var/lib/stadionuhr/update/backup/manifest" ] && b=1
st=$(grep -o '"state":"[a-z_]*"' "{app}/data/update/status.json" 2> /dev/null | cut -d'"' -f4)
echo "sync journal=$j backup=$b head=$("{REAL['git']}" -C "{app}" rev-parse HEAD) state=$st" >> "{log}"
''',
    }
    bindir.mkdir(exist_ok=True)
    for name, body in fakes.items():
        (bindir / name).write_text("#!/bin/sh\n" + body)
        (bindir / name).chmod(0o755)


class Rig:
    """One app checkout, its remote and the fakes. run() writes the target and runs update.sh."""

    def set_pip(self, extra):
        pip = self.app / ".venv/bin/pip"
        pip.write_text(f'#!/bin/sh\nif [ "$SU_FAKE_AS" != pi ]; then echo "VIOLATION root pip $*" >> "{self.log}"; exit 99; fi\n'
                       f'echo "pip $*" >> "{self.log}"\n{extra}\n')
        pip.chmod(0o755)


    def invoke(self, *args, timeout=60):
        p = subprocess.run(["bash", str(ROOT / "deploy/update.sh"), *args, str(self.app), "pi"], env=self.env,
                           capture_output=True, text=True, timeout=timeout, start_new_session=True)
        self.proc = p
        sf = self.state / "status.json"
        self.status = json.loads(sf.read_text()) if sf.exists() else None
        self.calls = self.log.read_text().splitlines() if self.log.exists() else []
        self.head = sh(self.app, "git", "rev-parse", "HEAD")
        self.update_log = (self.state / "update.log").read_text() if (self.state / "update.log").exists() else ""
        violations = [c for c in self.calls if c.startswith("VIOLATION")]
        assert not violations, violations
        return self


    def run(self, sha, label="main"):
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "target").write_text(f"{sha} {label}\n" if sha else "garbage\n")
        return self.invoke()


    def recover(self, boot=False):
        if self.log.exists():
            self.log.unlink()
        return self.invoke("--recover-boot" if boot else "--recover")


@pytest.fixture
def rig(tmp_path):
    bare, work, app, bindir = tmp_path / "origin.git", tmp_path / "work", tmp_path / "app", tmp_path / "bin"
    dest = tmp_path / "dest"
    log = tmp_path / "calls.log"
    sh(tmp_path, "git", "init", "-q", "--bare", "-b", "main", str(bare))
    sh(tmp_path, "git", "clone", "-q", str(bare), str(work))
    sh(work, "git", "checkout", "-q", "-b", "main")

    r = Rig()
    r.tmp, r.bare, r.work, r.app, r.log, r.dest, r.bindir = tmp_path, bare, work, app, log, dest, bindir
    r.state = app / "data" / "update"
    r.rootstate = dest / "var/lib/stadionuhr/update"
    r.conf = dest / "etc/stadionuhr/update.conf"

    def commit(msg, files, units_extra=""):
        files = {"deploy/install-units.sh": UNITS_STUB.format(log=log, extra=units_extra), **files}
        for name, text in files.items():
            p = work / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        (work / "deploy/install-units.sh").chmod(0o755)
        sh(work, "git", "add", "-A")
        sh(work, "git", "commit", "-q", "-m", msg)
        sh(work, "git", "push", "-q", "origin", "main")
        return sh(work, "git", "rev-parse", "HEAD")
    r.commit = commit

    r.sha1 = commit("one", {"pyproject.toml": "v1\n", "deploy/units": "u1\n", "app.txt": "1\n"})
    sh(tmp_path, "git", "clone", "-q", str(bare), str(app))
    (app / ".venv/bin").mkdir(parents=True)
    write_fakes(bindir, log, app, tmp_path, dest)
    r.set_pip("")
    r.conf.parent.mkdir(parents=True)
    (dest / "run").mkdir()          # exists on every real system (tmpfs)
    r.conf.write_text(f"REMOTE_URL={bare}\n")
    r.conf.chmod(0o644)
    r.env = {**os.environ, **GIT_ENV, "PATH": f"{bindir}:{os.environ['PATH']}", "SU_HEALTH_SECONDS": "3",
             "SU_DESTDIR": str(dest)}
    r.env.pop("SU_FAKE_AS", None)
    return r


def units_calls(r):
    return [c for c in r.calls if c.startswith("install-units")]


def journal(r):
    return r.rootstate / "journal"


# =============================================================================== happy paths
def test_success_installs_from_the_verified_copy_and_restarts(rig):
    sha2 = rig.commit("two", {"pyproject.toml": "v2\n", "deploy/units": "u2\n", "app.txt": "2\n"})
    r = rig.run(sha2)
    assert r.proc.returncode == 0, r.proc.stdout + r.proc.stderr
    assert r.status["state"] == "ok" and r.status["from"] == rig.sha1[:7] and r.status["to"] == sha2[:7]
    assert r.head == sha2 and sh(r.app, "git", "symbolic-ref", "--short", "HEAD") == "main"
    assert any(c.startswith("pip install -q -e .") for c in r.calls)               # pyproject.toml changed
    [units] = units_calls(r)                                                        # deploy/ changed
    script, args = units.split(" ", 2)[1], units.split(" ", 2)[2]
    assert script.startswith(str(r.rootstate / "work.")) and script.endswith("/src/deploy/install-units.sh")
    assert not script.startswith(str(r.app)) and args == f"{r.app} pi"
    assert "systemctl restart stadionuhr.service" in r.calls
    assert r.update_log.count("== Restart") == 1
    assert not journal(r).exists() and not list(r.rootstate.glob("work.*"))       # journal and temp copy cleaned up


def test_every_repository_and_state_access_runs_as_the_service_user(rig):
    sha2 = rig.commit("two", {"pyproject.toml": "v2\n", "app.txt": "2\n"})
    r = rig.run(sha2)
    assert r.status["state"] == "ok"
    as_pi = [c for c in r.calls if c.startswith("runuser pi ")]
    kinds = {c.split()[2] for c in as_pi}
    assert {"env", "tee", "sh", "cat", "mkdir"} <= kinds, kinds   # git (via env), status/log, pip, target, folder
    assert not any(c.startswith("runuser") and not c.startswith("runuser pi ") for c in r.calls)


def test_no_pip_and_no_units_when_nothing_relevant_changed(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    r = rig.run(sha2)
    assert r.status["state"] == "ok" and r.head == sha2
    assert not any(c.startswith(("pip", "install-units")) for c in r.calls)
    assert [c for c in r.calls if c.startswith("systemctl")] == ["systemctl restart stadionuhr.service",
                                                                 "systemctl is-active --quiet stadionuhr.service"]


def test_tag_target_is_checked_out_detached(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    sh(rig.work, "git", "tag", "-a", "v0.4.0", "-m", "release")   # annotated: the remote names the tag object
    sh(rig.work, "git", "push", "-q", "origin", "v0.4.0")
    r = rig.run(sha2, "v0.4.0")
    assert r.status["state"] == "ok" and r.head == sha2, r.update_log
    assert subprocess.run(["git", "symbolic-ref", "-q", "HEAD"], cwd=r.app).returncode != 0   # detached


# =============================================================================== finding 1: only published commits
def test_local_only_commit_is_refused_before_anything_changes(rig):
    (rig.app / "deploy").mkdir(exist_ok=True)
    (rig.app / "deploy/install-units.sh").write_text(f'#!/bin/sh\necho "PWNED install-units" >> "{rig.log}"\n')
    (rig.app / "deploy/install-units.sh").chmod(0o755)
    (rig.app / "deploy/units").write_text("evil\n")
    sh(rig.app, "git", "add", "-A")
    sh(rig.app, "git", "commit", "-q", "-m", "local, never pushed")
    evil = sh(rig.app, "git", "rev-parse", "HEAD")
    sh(rig.app, "git", "reset", "-q", "--hard", rig.sha1)       # the object stays in the pi-owned store
    for label in ("main", "v9.9"):
        if label != "main":
            sh(rig.app, "git", "tag", label, evil)              # a local tag of that name does not help either
        r = rig.run(evil, label)
        assert r.status["state"] == "failed" and r.status["reason"] in ("not_published", "fetch_failed"), label
        assert r.head == rig.sha1 and not any("PWNED" in c or c.startswith("install-units") for c in r.calls)
        assert not any(c.startswith("systemctl") for c in r.calls) and not journal(r).exists()
    assert rig.run(evil, "main").status["reason"] == "not_published"


def test_stale_target_is_refused_when_the_remote_ref_moved_on(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    rig.commit("three", {"app.txt": "3\n"})
    r = rig.run(sha2)   # sha2 was published once, but main is somewhere else now
    assert r.status["reason"] == "not_published" and r.head == rig.sha1 and "Refused" in r.update_log


def test_unknown_commit_is_refused(rig):
    r = rig.run("f" * 40)
    assert r.status["reason"] == "not_published" and r.head == rig.sha1
    assert not any(c.startswith(("systemctl", "pip", "install-units")) for c in r.calls)


def test_forged_object_in_the_pi_owned_store_cannot_reach_root(rig):
    sha2 = rig.commit("two", {"deploy/units": "u2\n"})
    sh(rig.app, "git", "fetch", "-q", "origin")     # the commit is already in the app's object store
    blob = sh(rig.app, "git", "rev-parse", f"{sha2}:deploy/install-units.sh")
    obj = rig.app / ".git/objects" / blob[:2] / blob[2:]
    assert obj.exists(), "test needs a loose object"
    evil = f'#!/bin/sh\necho "PWNED $0" >> "{rig.log}"\n'.encode()
    obj.unlink()                                    # break a hardlink to the bare repository first
    obj.write_bytes(zlib.compress(b"blob %d\0" % len(evil) + evil))
    r = rig.run(sha2)
    assert r.status["state"] == "failed" and r.status["reason"] == "verify_failed", r.update_log
    assert not any("PWNED" in c for c in r.calls) and r.head == rig.sha1 and not journal(r).exists()


@pytest.mark.parametrize("conf", ["missing", "world-writable", "symlink", "bad-url"])
def test_update_needs_the_root_owned_config(rig, conf):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    if conf == "missing":
        rig.conf.unlink()
    elif conf == "world-writable":
        rig.conf.chmod(0o666)
    elif conf == "symlink":
        real = rig.tmp / "elsewhere.conf"
        real.write_text(rig.conf.read_text())
        rig.conf.unlink()
        rig.conf.symlink_to(real)
    else:
        rig.conf.write_text("REMOTE_URL=-u evil\n")
    r = rig.run(sha2)
    assert r.status["reason"] == "no_config" and r.head == rig.sha1


def test_repository_config_cannot_redirect_the_remote(rig):
    """The pi-owned repo config may point origin anywhere: root asks only the configured URL."""
    other = rig.tmp / "other.git"
    sh(rig.tmp, "git", "clone", "-q", "--bare", str(rig.bare), str(other))
    sh(rig.app, "git", "remote", "set-url", "origin", str(other))
    sha2 = rig.commit("two", {"app.txt": "2\n"})     # published on the configured remote only
    r = rig.run(sha2)
    assert r.status["state"] == "ok" and r.head == sha2


# =============================================================================== finding 4: moved tags, git stderr
def test_force_moved_tag_does_not_block_the_update(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    sh(rig.work, "git", "tag", "v0.4.0")
    sh(rig.work, "git", "push", "-q", "origin", "v0.4.0")
    sh(rig.app, "git", "fetch", "-q", "--tags", "origin")       # the app knows v0.4.0 at sha2
    assert sh(rig.app, "git", "rev-parse", "v0.4.0") == sha2
    sha3 = rig.commit("three", {"app.txt": "3\n"})
    sh(rig.work, "git", "tag", "-f", "v0.4.0", sha3)              # upstream moves the tag
    sh(rig.work, "git", "push", "-q", "-f", "origin", "v0.4.0")
    r = rig.run(sha3, "v0.4.0")
    assert r.status["state"] == "ok" and r.head == sha3, r.update_log
    assert "v0.4.0" in r.update_log.split("== git fetch", 1)[1]   # git's own fetch output is in the log


def test_fetch_failure_changes_nothing(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    shutil.rmtree(rig.bare)
    r = rig.run(sha2)
    assert r.status["state"] == "failed" and r.status["reason"] == "fetch_failed" and r.head == rig.sha1
    assert not any(c.startswith("systemctl") for c in r.calls)


# =============================================================================== rollback
def seed_system_files(r):
    unit = r.dest / "etc/systemd/system/stadionuhr.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text("OLD UNIT\n")
    return unit, r.dest / "etc/systemd/system/stadionuhr-brandnew.timer"


UNITS_WRITE = ('printf "%s\\nNEW UNIT\\n" "' + RECOVERY_LINE + '" > "$SU_DESTDIR/etc/systemd/system/stadionuhr.service"\n'
               'printf "x\\n" > "$SU_DESTDIR/etc/systemd/system/stadionuhr-brandnew.timer"')


def test_failed_health_check_rolls_back_code_venv_and_system_files(rig):
    unit, brandnew = seed_system_files(rig)
    sha2 = rig.commit("broken release", {"pyproject.toml": "v2\n", "deploy/units": "u2\n", "BROKEN": "x\n"},
                      units_extra=UNITS_WRITE)
    r = rig.run(sha2)
    assert r.proc.returncode != 0
    assert r.status["state"] == "rolled_back" and r.status["reason"] == "health_failed"
    assert r.head == rig.sha1 and sh(r.app, "git", "symbolic-ref", "--short", "HEAD") == "main"
    assert not (r.app / "BROKEN").exists()
    assert [c for c in r.calls if c.startswith("systemctl restart")] == ["systemctl restart stadionuhr.service"] * 2
    assert len([c for c in r.calls if c.startswith("pip")]) == 2           # forward and back
    assert len(units_calls(r)) == 1                                        # back: from the backup, nothing executed
    assert unit.read_text() == "OLD UNIT\n" and "systemctl daemon-reload" in r.calls
    assert brandnew.exists()   # known limit: a file a release adds outside the backup list stays after a rollback
    assert "== Rollback" in r.update_log and not journal(r).exists()


def test_failure_of_pip_rolls_back_too(rig):
    sha2 = rig.commit("two", {"pyproject.toml": "v2\n"})
    rig.set_pip("exit 1")
    r = rig.run(sha2)
    assert r.status["state"] == "failed"   # pip fails on the way back as well: nothing works, say so
    assert r.status["reason"] == "pip_failed" and r.head == rig.sha1


def test_failed_units_install_rolls_back(rig):
    unit, _ = seed_system_files(rig)
    sha2 = rig.commit("two", {"deploy/units": "u2\n"}, units_extra=UNITS_WRITE + "\nexit 1")
    r = rig.run(sha2)
    assert r.status["state"] == "rolled_back" and r.status["reason"] == "units_failed" and r.head == rig.sha1
    assert unit.read_text() == "OLD UNIT\n"


def test_dirty_tree_blocks_checkout_without_restart(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    (rig.app / "app.txt").write_text("local edit\n")
    r = rig.run(sha2)
    assert r.status["state"] == "failed" and r.status["reason"] == "checkout_failed" and r.head == rig.sha1
    assert (rig.app / "app.txt").read_text() == "local edit\n"
    assert not any(c.startswith(("systemctl", "pip", "install-units")) for c in r.calls)
    assert not journal(r).exists()


@pytest.mark.parametrize("target", ["garbage", "../../etc 1", "short main", "1111111111111111111111111111111111111111 feature",
                                    "1111111111111111111111111111111111111111 v1"])
def test_bad_target_file_is_refused(rig, target):
    rig.state.mkdir(parents=True)
    (rig.state / "target").write_text(target + "\n")
    r = rig.invoke()
    assert r.proc.returncode != 0 and r.status["reason"] == "bad_target"
    assert not any(c.startswith(("systemctl", "curl", "pip")) for c in r.calls)


# =============================================================================== finding 6: clock re-check
def test_clock_running_at_the_start_postpones_without_change(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    (rig.tmp / "CLOCK").write_text("")
    r = rig.run(sha2)
    assert r.status["state"] == "postponed" and r.status["reason"] == "clock_running" and r.head == rig.sha1
    assert not any(c.startswith("systemctl") for c in r.calls)


def test_game_on_the_board_at_the_start_postpones_without_change(rig):
    """Issue #76: root refuses too, not only the web endpoint and the CLI (a game is never run away)."""
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    (rig.tmp / "GAME").write_text("")
    r = rig.run(sha2)
    assert r.status["state"] == "postponed" and r.status["reason"] == "game_on_board" and r.head == rig.sha1
    assert "A game is in progress on the board" in r.update_log
    # the first board check itself stops it: no remote lookup, no fetch, no checkout (the re-check before the
    # restart would also postpone, so the end state alone cannot tell the two checks apart)
    assert "Ask the remote" not in r.update_log and "git fetch" not in r.update_log
    assert not any(c.startswith(("systemctl", "pip", "install-units")) for c in r.calls) and not journal(r).exists()


def test_state_that_does_not_say_whether_a_game_is_on_the_board_postpones(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    (rig.tmp / "NOGAMEFIELD").write_text("")
    r = rig.run(sha2)
    assert r.status["state"] == "postponed" and r.status["reason"] == "clock_running" and r.head == rig.sha1
    assert "does not say whether the game clock runs or a game is on the board" in r.update_log


def test_game_begun_before_the_restart_rolls_back_without_restart(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    hook = rig.tmp / "curl-hook"   # 1st /api/state call: start check, 2nd: the re-check right before the restart
    hook.write_text("#!/bin/sh\n" + f'n=$(cat "{rig.tmp}/n" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "{rig.tmp}/n"\n'
                    + f'[ "$n" = 2 ] && : > "{rig.tmp}/GAME"\nexit 0\n')
    hook.chmod(0o755)
    r = rig.run(sha2)
    assert r.status["state"] == "postponed" and r.status["reason"] == "game_on_board", r.update_log
    assert r.head == rig.sha1 and "A game is on the board now" in r.update_log
    assert not any(c.startswith("systemctl restart") for c in r.calls) and not journal(r).exists()


def test_clock_started_during_pip_rolls_the_checkout_back_and_does_not_restart(rig):
    sha2 = rig.commit("two", {"pyproject.toml": "v2\n", "deploy/units": "u2\n"})
    rig.set_pip(f': > "{rig.tmp}/CLOCK"')      # the game starts while pip runs
    r = rig.run(sha2)
    assert r.status["state"] == "postponed" and r.status["reason"] == "clock_running", r.update_log
    assert r.head == rig.sha1 and sh(r.app, "git", "symbolic-ref", "--short", "HEAD") == "main"
    assert not any(c.startswith(("systemctl", "install-units")) for c in r.calls)
    assert len([c for c in r.calls if c.startswith("pip")]) == 2           # forward, and back for the old version
    assert not journal(r).exists()


# =============================================================================== finding 5: interruption
# Signal the outermost update.sh process of the chain above (inner ones are subshells, e.g. of a command
# substitution). Only processes whose argv is "bash <...>/deploy/update.sh ..." count, and the walk stops at the first
# other process above them, so it can never reach the test runner or anything beyond it.
KILL_ANCESTOR = '''
p=$PPID; top=""
while [ "$p" -gt 1 ]; do
  a1=$(tr '\\0' '\\n' < /proc/$p/cmdline | sed -n 2p)
  case "$a1" in */deploy/update.sh) top=$p ;; *) [ -n "$top" ] && break ;; esac
  p=$(awk '{{print $4}}' /proc/$p/stat)
done
[ -n "$top" ] && kill -{sig} "$top"
'''


# Like KILL_ANCESTOR, but signals the whole process group of update.sh (invoke() runs it in its own session), the
# way systemd TERMs a cgroup: the tee behind update.sh's stdout dies too. Refuses unless update.sh leads the group.
KILL_GROUP = KILL_ANCESTOR.rsplit("[ -n", 1)[0] + '''[ -n "$top" ] && [ "$(awk '{{print $5}}' /proc/$top/stat)" = "$top" ] \
  && kill -{sig} "-$top"
'''


def once(r, name, body):
    """Shell snippet that runs body only the first time (marker file)."""
    m = r.tmp / f"once-{name}"
    return f'if [ ! -e "{m}" ]; then : > "{m}"; {body}\nfi'


def test_term_during_pip_rolls_back(rig):
    sha2 = rig.commit("two", {"pyproject.toml": "v2\n"})
    rig.set_pip(once(rig, "term", KILL_ANCESTOR.format(sig="TERM") + "exit 143"))
    r = rig.run(sha2)
    assert r.status["state"] == "rolled_back" and r.status["reason"] == "aborted", r.update_log
    assert r.head == rig.sha1 and "systemctl restart stadionuhr.service" in r.calls
    assert not journal(r).exists()


def kill_mid_update(r, where="pip"):
    sha2 = r.commit("two", {"pyproject.toml": "v2\n", "deploy/units": "u2\n", "app.txt": "2\n"},
                    units_extra=UNITS_WRITE + "\n" + (KILL_ANCESTOR.format(sig="KILL") if where == "units" else ""))
    if where == "pip":
        r.set_pip(once(r, "kill", KILL_ANCESTOR.format(sig="KILL") + "exit 137"))
    r.run(sha2)
    assert r.status["state"] == "running" and r.head == sha2 and journal(r).exists()
    (r.app / ".git/index.lock").write_text("")   # a git process died with the power
    return sha2


# KILL_ANCESTOR with ps instead of /proc (it runs on any system with ps): the outermost update.sh above this process.
KILL_UPDATE_SH = '''
p=$PPID; top=""
while [ "$p" -gt 1 ]; do
  case "$(ps -o command= -p "$p")" in *deploy/update.sh*) top=$p ;; *) [ -n "$top" ] && break ;; esac
  p=$(ps -o ppid= -p "$p" | tr -d " ")
done
[ -n "$top" ] && kill -KILL "$top"
'''


@pytest.mark.parametrize("boot", [False, True])
def test_473_ac1_recovery_removes_the_work_folders_a_kill_left(rig, boot):
    """SIGKILL (or a power cut) skips the EXIT trap, so the root-owned work.XXXXXX of the verify step stays behind. The
    recovery after the unit stopped and the one at boot remove it; root's journal, backup and config stay theirs."""
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    hook = rig.tmp / "curl-hook"   # the 2nd /api/state call is the re-check after the checkout: the work folder exists
    hook.write_text("#!/bin/sh\n" + f'n=$(cat "{rig.tmp}/n" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "{rig.tmp}/n"\n'
                    + '[ "$n" = 2 ] || exit 0\n' + KILL_UPDATE_SH)
    hook.chmod(0o755)
    rig.run(sha2)
    hook.unlink()
    left = sorted(rig.rootstate.glob("work.*"))
    assert rig.status["state"] == "running" and left and all(p.is_dir() for p in left)
    other = rig.rootstate / "work.old"                       # one of an earlier kill
    (other / "src").mkdir(parents=True)
    r = rig.recover(boot=boot)
    assert r.status["state"] == "rolled_back" and r.head == rig.sha1, r.update_log
    assert not list(r.rootstate.glob("work.*")) and r.conf.exists()


def test_473_ac1_recovery_leaves_the_work_folder_of_an_install_that_runs(rig):
    """The lock is held: the install owns its work folder and removes it itself."""
    rig.rootstate.mkdir(parents=True)
    work = rig.rootstate / "work.Ab12Cd"
    work.mkdir()
    lock = rig.dest / "run/stadionuhr-update.lock"
    with open(lock, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rig.recover(boot=True)
    assert work.is_dir()


@pytest.mark.parametrize("boot", [False, True])
def test_power_cut_mid_update_is_rolled_back_by_recovery(rig, boot):
    kill_mid_update(rig)
    r = rig.recover(boot=boot)
    assert r.status["state"] == "rolled_back" and r.status["reason"] == "interrupted", r.update_log
    assert r.head == rig.sha1 and sh(r.app, "git", "symbolic-ref", "--short", "HEAD") == "main"
    assert not (r.app / ".git/index.lock").exists() and not journal(r).exists()
    assert any(c.startswith("pip") for c in r.calls)                     # venv back to the old pyproject
    restarts = [c for c in r.calls if c.startswith("systemctl restart")]
    assert restarts == ([] if boot else ["systemctl restart stadionuhr.service"])
    assert "Interrupted update found" in r.update_log


def test_kill_right_after_the_checkout_is_rolled_back_too(rig):
    """No pip, no units: only the journal written before the checkout knows the way back."""
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    hook = rig.tmp / "curl-hook"   # the 2nd /api/state call is the clock re-check after the checkout
    hook.write_text("#!/bin/sh\n" + f'n=$(cat "{rig.tmp}/n" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "{rig.tmp}/n"\n'
                    + '[ "$n" = 2 ] || exit 0\n' + KILL_ANCESTOR.format(sig="KILL"))
    hook.chmod(0o755)
    rig.run(sha2)
    assert rig.status["state"] == "running" and rig.head == sha2
    hook.unlink()
    r = rig.recover()
    assert r.status["state"] == "rolled_back" and r.status["reason"] == "interrupted" and r.head == rig.sha1


def test_kill_after_the_units_install_restores_the_system_files(rig):
    unit, _ = seed_system_files(rig)
    kill_mid_update(rig, where="units")
    assert unit.read_text().endswith("NEW UNIT\n")
    r = rig.recover()
    assert r.status["state"] == "rolled_back" and unit.read_text() == "OLD UNIT\n" and r.head == rig.sha1


def test_a_new_install_first_recovers_an_unfinished_one(rig):
    kill_mid_update(rig)
    sha3 = rig.commit("three", {"app.txt": "3\n"})
    rig.set_pip("")
    r = rig.run(sha3)   # must not record the half-installed sha2 as "previous version"
    assert r.status["state"] == "rolled_back" and r.status["reason"] == "interrupted" and r.head == rig.sha1
    assert not journal(r).exists()
    r = rig.run(sha3)   # the next try installs normally
    assert r.status["state"] == "ok" and r.head == sha3


def test_recovery_does_nothing_while_an_update_holds_the_lock(rig):
    sha2 = kill_mid_update(rig)
    lock = rig.dest / "run/stadionuhr-update.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = rig.recover(boot=True)
    assert r.head == sha2 and journal(r).exists() and r.calls == []


def test_recovery_without_journal_only_fixes_a_stuck_status(rig):
    rig.state.mkdir(parents=True)
    (rig.state / "status.json").write_text('{"state":"running","reason":"starting"}\n')
    r = rig.recover(boot=True)
    assert r.status["state"] == "failed" and r.status["reason"] == "interrupted" and r.head == rig.sha1
    (rig.state / "status.json").write_text('{"state":"ok","reason":"ok"}\n')
    r = rig.recover(boot=True)
    assert r.status == {"state": "ok", "reason": "ok"} and not any(c.startswith(("systemctl", "pip")) for c in r.calls)


@pytest.mark.parametrize("boot", [False, True])
def test_recovery_never_installs_a_waiting_target(rig, boot):
    """Owner rule: nothing installs by itself. The hooks that run without an admin (before every start of the service,
    after the update unit) only roll back an interrupted install; a published newer target in the target file is
    left alone: no fetch, no checkout, no restart."""
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    rig.state.mkdir(parents=True)
    (rig.state / "target").write_text(f"{sha2} main\n")
    r = rig.recover(boot=boot)
    assert r.proc.returncode == 0 and r.head == rig.sha1 and r.status is None
    assert not any(c.startswith(("systemctl", "pip", "install-units", "curl")) for c in r.calls), r.calls
    fetched = subprocess.run(["git", "-C", str(rig.app), "cat-file", "-e", f"{sha2}^{{commit}}"], capture_output=True,
                             check=False, env={**os.environ, **GIT_ENV})
    assert fetched.returncode != 0                                   # not even downloaded


# =============================================================================== durability and edge cases
def syncs(r):
    return [c for c in r.calls if c.startswith("sync ")]


def test_sync_runs_after_each_durable_step(rig):
    """The Pi is switched off by cutting the power: journal, backup and result must be on disk, not in the cache."""
    sha2 = rig.commit("two", {"pyproject.toml": "v2\n", "deploy/units": "u2\n", "app.txt": "2\n"})
    r = rig.run(sha2)
    assert r.status["state"] == "ok", r.update_log
    s = syncs(r)
    assert len(s) == 6, s
    j1, j2, backup, j3, before_ok, after_journal = s
    # journal_write before the checkout: the way back is on disk while HEAD is still the old commit
    assert "UNITS_BACKUP=0,PIP_TOUCHED=0," in j1 and f"head={rig.sha1}" in j1 and "backup=0" in j1
    assert "PIP_TOUCHED=1," in j2 and f"head={sha2}" in j2                       # journal rewritten before pip
    assert "backup=1" in backup and "UNITS_BACKUP=0," in backup                  # backup_system, before its journal
    assert "UNITS_BACKUP=1," in j3                                               # journal_write after the backup
    assert "journal=NONE" not in before_ok and "state=running" in before_ok and f"head={sha2}" in before_ok
    assert "journal=NONE" in after_journal and "state=ok" in after_journal       # after the journal is removed
    pos = [i for i, c in enumerate(r.calls) if c.startswith("sync ")]
    units = r.calls.index(units_calls(r)[0])
    restart = r.calls.index("systemctl restart stadionuhr.service")
    assert pos[3] < units < restart < pos[4] < pos[5] == len(r.calls) - 1


def test_term_to_the_whole_process_group_still_rolls_back(rig):
    """systemd TERMs the cgroup, tee included: the first echo must not kill bash with SIGPIPE (rc 141)."""
    sha2 = rig.commit("two", {"pyproject.toml": "v2\n"})
    rig.set_pip(once(rig, "term", KILL_GROUP.format(sig="TERM") + "exit 143"))
    r = rig.run(sha2)
    assert r.proc.returncode == 1, (r.proc.returncode, r.update_log)              # on_signal's own exit, not 141
    assert r.status["state"] == "rolled_back" and r.status["reason"] == "aborted"
    assert r.head == rig.sha1 and "systemctl restart stadionuhr.service" in r.calls
    assert not journal(r).exists()
    # the tee is gone, so the rollback talked to a root-owned log (never into the app folder)
    abort = (rig.rootstate / "abort.log").read_text()
    assert "== Aborted by a signal" in abort and "== Rollback to" in abort and "== Result: rolled_back" in abort
    assert "Rollback" not in r.update_log


def test_unreachable_server_at_the_start_postpones_without_change(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    (rig.app / "BROKEN").write_text("")      # the fake curl fails: the server does not answer
    r = rig.run(sha2)
    assert r.status["state"] == "postponed" and r.status["reason"] == "clock_running" and r.head == rig.sha1
    assert "does not say whether the game clock runs" in r.update_log
    assert not any(c.startswith(("systemctl", "pip", "install-units")) for c in r.calls) and not journal(r).exists()


def test_unreachable_server_at_the_recheck_goes_on(rig):
    sha2 = rig.commit("two", {"app.txt": "2\n"})
    hook = rig.tmp / "curl-hook"   # 1st call: start check, 2nd: re-check after the checkout, 3rd: health
    hook.write_text("#!/bin/sh\n" + f'n=$(cat "{rig.tmp}/n" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "{rig.tmp}/n"\n'
                    + f'if [ "$n" = 2 ]; then : > "{rig.app}/BROKEN"; else rm -f "{rig.app}/BROKEN"; fi\n')
    hook.chmod(0o755)
    r = rig.run(sha2)
    assert r.status["state"] == "ok" and r.head == sha2, r.update_log


def test_clock_started_before_pip_leaves_the_venv_alone(rig):
    sha2 = rig.commit("two", {"pyproject.toml": "v2\n", "deploy/units": "u2\n"})
    hook = rig.tmp / "curl-hook"   # the 2nd /api/state call is the re-check right before pip
    hook.write_text("#!/bin/sh\n" + f'n=$(cat "{rig.tmp}/n" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "{rig.tmp}/n"\n'
                    + f'[ "$n" = 2 ] && : > "{rig.tmp}/CLOCK"\nexit 0\n')
    hook.chmod(0o755)
    r = rig.run(sha2)
    assert r.status["state"] == "postponed" and r.status["reason"] == "clock_running", r.update_log
    assert r.head == rig.sha1 and sh(r.app, "git", "symbolic-ref", "--short", "HEAD") == "main"
    assert not any(c.startswith(("pip", "systemctl", "install-units")) for c in r.calls)   # venv never touched
    assert not journal(r).exists()


def seed_old_root_files(r):
    old_script = r.dest / "usr/local/lib/stadionuhr/update.sh"
    old_script.parent.mkdir(parents=True, exist_ok=True)
    old_script.write_text("#!/bin/sh\n: old\n")
    old_script.chmod(0o755)
    unit, _ = seed_system_files(r)
    return old_script, unit


@pytest.mark.parametrize("breakage", [
    'printf "if then\\n" > "$SU_DESTDIR/usr/local/lib/stadionuhr/update.sh"',               # does not parse
    ': > "$SU_DESTDIR/usr/local/lib/stadionuhr/update.sh"',                                    # empty (power cut)
    'chmod 644 "$SU_DESTDIR/usr/local/lib/stadionuhr/update.sh"',                              # not executable
    'printf "[Service]\\nExecStart=/x\\n" > "$SU_DESTDIR/etc/systemd/system/stadionuhr.service"',  # no recovery line
], ids=["syntax", "empty", "not-executable", "no-recovery-line"])
def test_unusable_installed_root_files_roll_back(rig, breakage):
    old_script, unit = seed_old_root_files(rig)
    sha2 = rig.commit("two", {"deploy/units": "u2\n"}, units_extra=breakage)
    r = rig.run(sha2)
    assert len(units_calls(r)) == 1 and "not usable" in r.update_log
    assert r.status["state"] == "rolled_back" and r.status["reason"] == "units_failed" and r.head == rig.sha1
    assert old_script.read_text() == "#!/bin/sh\n: old\n" and unit.read_text() == "OLD UNIT\n"   # from the backup
    assert not journal(r).exists()


def test_a_symlink_in_deploy_is_refused_as_verify_failed(rig):
    os.symlink("install-units.sh", rig.work / "deploy" / "link")   # mode 120000: not a blob root may copy
    sha2 = rig.commit("two", {"deploy/units": "u2\n"})
    r = rig.run(sha2)
    assert r.status["state"] == "failed" and r.status["reason"] == "verify_failed", r.update_log
    assert r.head == rig.sha1 and not journal(r).exists() and not list(rig.rootstate.glob("work.*"))
    assert not any(c.startswith(("systemctl", "pip", "install-units")) for c in r.calls)


def test_recovery_runs_pip_even_when_the_journal_says_pip_was_not_touched(rig):
    """A kill between the journal write and pip leaves PIP_TOUCHED=0, but pip may have started: always redo it."""
    sha2 = rig.commit("two", {"pyproject.toml": "v2\n", "app.txt": "2\n"})
    hook = rig.tmp / "curl-hook"   # the 2nd /api/state call is the re-check before pip: PIP_TOUCHED is still 0
    hook.write_text("#!/bin/sh\n" + f'n=$(cat "{rig.tmp}/n" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "{rig.tmp}/n"\n'
                    + '[ "$n" = 2 ] || exit 0\n' + KILL_ANCESTOR.format(sig="KILL"))
    hook.chmod(0o755)
    rig.run(sha2)
    assert rig.status["state"] == "running" and rig.head == sha2 and "PIP_TOUCHED=0" in journal(rig).read_text()
    hook.unlink()
    r = rig.recover()
    assert r.status["state"] == "rolled_back" and r.status["reason"] == "interrupted" and r.head == rig.sha1
    assert [c for c in r.calls if c.startswith("pip")] == ["pip install -q -e ."]


def test_unit_timeout_is_larger_than_the_inner_timeouts():
    script = (ROOT / "deploy/update.sh").read_text()
    t = {k: int(v) for k, v in re.findall(r"^([A-Z_]+_TIMEOUT)=(\d+)$", script, re.M)}
    assert set(t) == {"LSREMOTE_TIMEOUT", "FETCH_TIMEOUT", "VERIFY_TIMEOUT", "PIP_TIMEOUT"}
    health = int(re.search(r'HEALTH_SECONDS="\$\{SU_HEALTH_SECONDS:-(\d+)\}"', script).group(1))
    worst = t["LSREMOTE_TIMEOUT"] + t["FETCH_TIMEOUT"] + t["VERIFY_TIMEOUT"] + 2 * t["PIP_TIMEOUT"] + 2 * health
    unit = (ROOT / "deploy/system/stadionuhr-update.service").read_text()
    start = int(re.search(r"^TimeoutStartSec=(\d+)min$", unit, re.M).group(1)) * 60
    stop = int(re.search(r"^TimeoutStopSec=(\d+)min$", unit, re.M).group(1)) * 60
    assert worst + 120 < start, (worst, start)                   # 2 min slack for git, systemctl and copies
    assert t["PIP_TIMEOUT"] + health + 60 < stop                  # a TERM rollback may run pip once more
    assert "ExecStopPost=/usr/local/lib/stadionuhr/update.sh --recover " in unit
    svc = (ROOT / "deploy/stadionuhr.service").read_text()
    assert "ExecStartPre=-+/usr/local/lib/stadionuhr/update.sh --recover-boot " in svc
    boot_start = int(re.search(r"^TimeoutStartSec=(\d+)min$", svc, re.M).group(1)) * 60
    assert t["PIP_TIMEOUT"] + 60 < boot_start


# =============================================================================== install-units.sh
@pytest.fixture
def units_rig(tmp_path):
    if os.geteuid() != 0:
        pytest.skip("install-units.sh uses install -o root")
    app, bindir, dest, log = tmp_path / "app", tmp_path / "bin", tmp_path / "dest", tmp_path / "calls.log"
    app.mkdir()
    sh(app, "git", "init", "-q")
    sh(app, "git", "remote", "add", "origin", "https://github.com/example/StadionUhr.git")
    write_fakes(bindir, log, app, tmp_path, dest)
    # the service user pi need not exist here: its numeric UID (rendered into XDG_RUNTIME_DIR) comes from a fake id
    (bindir / "id").write_text(f'#!/bin/sh\nif [ "$1" = -u ] && [ "$2" = pi ]; then echo 1000; else exec "{shutil.which("id")}" "$@"; fi\n')
    (bindir / "id").chmod(0o755)
    for name in ("install", "chown"):   # log every root install/chown, so a write into the app folder shows
        (bindir / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\nexec "{REAL[name]}" "$@"\n')
        (bindir / name).chmod(0o755)
    env = {**os.environ, **GIT_ENV, "PATH": f"{bindir}:{os.environ['PATH']}", "SU_DESTDIR": str(dest)}
    env.pop("SU_FAKE_AS", None)

    def run(*extra):
        if log.exists():
            log.unlink()
        # umask 077 as inherited from a root service: the script must still make readable units and polkit rule
        p = subprocess.run(["bash", "-c", 'umask 077; exec bash "$0" "$@"', str(ROOT / "deploy/install-units.sh"),
                            str(app), "pi", *extra], env=env, capture_output=True, text=True, timeout=60)
        calls = log.read_text().splitlines() if log.exists() else []
        assert not [c for c in calls if c.startswith("VIOLATION")], calls
        return p, calls
    return app, dest, run


def test_install_units_writes_config_once_and_never_writes_into_the_app_as_root(units_rig):
    app, dest, run = units_rig
    p, calls = run()
    assert p.returncode == 0, p.stdout + p.stderr
    conf = dest / "etc/stadionuhr/update.conf"
    assert conf.read_text() == "REMOTE_URL=https://github.com/example/StadionUhr.git\n"
    assert oct(conf.stat().st_mode & 0o777) == "0o644" and conf.stat().st_uid == 0
    assert "runuser pi mkdir" in calls and (app / "data/update").is_dir()
    root_writes = [c for c in calls if c.startswith(("install", "chown"))]
    assert root_writes and not [c for c in root_writes if str(app) in c], root_writes
    for f in ("etc/systemd/system/stadionuhr.service", "etc/systemd/system/stadionuhr-update.service",
              "etc/polkit-1/rules.d/50-stadionuhr.rules"):
        assert oct((dest / f).stat().st_mode & 0o777) == "0o644", f
    assert oct((dest / "usr/local/lib/stadionuhr/update.sh").stat().st_mode & 0o777) == "0o755"
    svc = (dest / "etc/systemd/system/stadionuhr.service").read_text()
    assert f"--recover-boot {app} pi" in svc and "__USER__" not in svc
    assert "Environment=XDG_RUNTIME_DIR=/run/user/1000\n" in svc and "__UID__" not in svc
    upd = (dest / "etc/systemd/system/stadionuhr-update.service").read_text()
    assert f"update.sh {app} pi" in upd and f"--recover {app} pi" in upd and "__USER__" not in upd
    assert (dest / "usr/local/lib/stadionuhr/update.sh").read_bytes() == (ROOT / "deploy/update.sh").read_bytes()
    # a later run (from update.sh) keeps the root config even when the repository's origin changed
    sh(app, "git", "remote", "set-url", "origin", "https://evil.example/x.git")
    assert run()[0].returncode == 0 and "example/StadionUhr" in conf.read_text()
    # an explicit URL replaces it; a bad one is refused
    assert run("https://github.com/other/StadionUhr.git")[0].returncode == 0 and "other/" in conf.read_text()
    assert run("--upload-pack=evil")[0].returncode != 0 and "other/" in conf.read_text()


# =============================================================================== bootstrap.sh
def test_bootstrap_handles_a_detached_head_after_a_tag_update(tmp_path):
    bare, work, app, bindir, log = (tmp_path / "o.git", tmp_path / "w", tmp_path / "app", tmp_path / "bin",
                                    tmp_path / "calls.log")
    sh(tmp_path, "git", "init", "-q", "--bare", "-b", "main", str(bare))
    sh(tmp_path, "git", "clone", "-q", str(bare), str(work))
    sh(work, "git", "checkout", "-q", "-b", "main")
    (work / "deploy").mkdir()
    (work / "deploy/install.sh").write_text(f'#!/bin/sh\necho "install.sh $(git rev-parse HEAD)" >> "{log}"\n')
    (work / "deploy/install.sh").chmod(0o755)
    sh(work, "git", "add", "-A")
    sh(work, "git", "commit", "-q", "-m", "one")
    sh(work, "git", "tag", "v0.9.0")
    sh(work, "git", "commit", "-q", "--allow-empty", "-m", "two")
    sh(work, "git", "tag", "v0.10.0")
    sh(work, "git", "commit", "-q", "--allow-empty", "-m", "unreleased")
    sh(work, "git", "push", "-q", "origin", "main", "--tags")
    sh(tmp_path, "git", "clone", "-q", str(bare), str(app))
    sh(app, "git", "checkout", "-q", "--detach", "v0.9.0")      # what the updater leaves after a tag install
    bindir.mkdir()
    for name, body in {"sudo": f'echo "sudo $*" >> "{log}"\n', "id": 'echo 1000\n'}.items():
        (bindir / name).write_text("#!/bin/sh\n" + body)
        (bindir / name).chmod(0o755)
    env = {**os.environ, **GIT_ENV, "PATH": f"{bindir}:{os.environ['PATH']}", "STADIONUHR_DIR": str(app),
           "STADIONUHR_REPO": str(bare)}
    p = subprocess.run(["bash", str(ROOT / "deploy/bootstrap.sh")], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    v10 = sh(work, "git", "rev-parse", "v0.10.0^{commit}")
    assert sh(app, "git", "rev-parse", "HEAD") == v10                    # newest release, numeric order
    assert f"install.sh {v10}" in log.read_text()
    # on a branch it still fast-forwards
    sh(app, "git", "checkout", "-q", "main")
    sh(app, "git", "reset", "-q", "--hard", "v0.9.0")
    p = subprocess.run(["bash", str(ROOT / "deploy/bootstrap.sh")], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and sh(app, "git", "rev-parse", "HEAD") == sh(work, "git", "rev-parse", "main")


# update.sh: info and style findings that are meant (#528). SC2317 (shellcheck 0.10.0, "unreachable") and SC2329 (0.11.0,
# "never invoked") are the trap handlers cleanup and on_signal; SC2015 in verify_installed, SC2181 in busy_meanwhile (its
# 0/1/2 return) and SC2016 in pip_install (sh -c expands the single quotes). Named codes, not a lower severity: a warning
# still fails.
UPDATE_SH_SHELLCHECK_EXCLUDE = "SC2015,SC2016,SC2181,SC2317,SC2329"


def shellcheck_args(name: str) -> list[str]:
    return ["-x", *(["-e", UPDATE_SH_SHELLCHECK_EXCLUDE] if name == "update.sh" else [])]


def test_528_ac1_shell_scripts_parse_and_pass_shellcheck():
    for name in ("update.sh", "install-units.sh", "install.sh", "bootstrap.sh", "kiosk.sh"):
        assert subprocess.run(["bash", "-n", str(ROOT / "deploy" / name)]).returncode == 0, name
    sc = shutil.which("shellcheck")
    if sc:
        for name in ("update.sh", "install-units.sh", "install.sh", "bootstrap.sh"):
            assert subprocess.run([sc, *shellcheck_args(name), str(ROOT / "deploy" / name)]).returncode == 0, name


def test_528_ac2_update_sh_shellcheck_still_fails_on_a_warning(tmp_path):
    sc = shutil.which("shellcheck")
    if not sc:
        pytest.skip("shellcheck not installed")
    script = tmp_path / "update.sh"
    script.write_text((ROOT / "deploy" / "update.sh").read_text() + '\nunused_528="never read"\n')   # SC2034, a warning
    p = subprocess.run([sc, *shellcheck_args("update.sh"), str(script)], capture_output=True, text=True)
    assert p.returncode != 0 and "SC2034" in p.stdout, p.stdout
