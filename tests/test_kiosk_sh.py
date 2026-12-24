"""deploy/kiosk.sh (issue #54): Chromium policy, ?kiosk=1 launcher URL, curl URLs, pointer hider only on X11.

Nothing touches the real system: HOME and KIOSK_DESTDIR (stands in for /) are temporary, chromium, wlopm, wlr-randr and
raspi-config are fakes on PATH, and sudo and apt-get are strict fakes that log a VIOLATION (every test asserts none).
"""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KIOSK = ROOT / "deploy" / "kiosk.sh"
WEB = ROOT / "stadionuhr" / "web"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

POLICY_REL = Path("etc/chromium/policies/managed/stadionuhr-kiosk.json")


def _fake(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class Kiosk:
    def __init__(self, tmp: Path):
        self.home, self.dest, self.bin = tmp / "home", tmp / "dest", tmp / "bin"
        self.violations = tmp / "violations"
        for d in (self.home, self.dest, self.bin):
            d.mkdir()
        for name in ("chromium", "wlopm", "wlr-randr", "swaybg"):
            _fake(self.bin / name, "exit 0\n")
        for name in ("sudo", "apt-get"):
            _fake(self.bin / name, f'echo "VIOLATION {name} $*" >> "{self.violations}"\nexit 1\n')
        # the dependency checks ask these instead of the host's python3 (Pillow or not) and rsvg-convert
        self.sudo_log = tmp / "sudo.log"
        self.pil = self.bin / "python-with-pil"
        _fake(self.pil, "exit 0\n")
        _fake(self.bin / "rsvg-convert", "exit 0\n")

    def allow_sudo(self) -> None:
        """sudo only logs its call and fails (the script goes on, best effort); no VIOLATION."""
        _fake(self.bin / "sudo", f'echo "$*" >> "{self.sudo_log}"\nexit 1\n')

    def sudo_calls(self) -> str:
        return self.sudo_log.read_text() if self.sudo_log.exists() else ""

    def run(self, *args: str, **env: str):
        e = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.home),
             "KIOSK_DESTDIR": str(self.dest), "XDG_SESSION_TYPE": "wayland",
             "KIOSK_PYTHON": str(self.pil), "KIOSK_RSVG": "rsvg-convert",
             "KIOSK_DATA_DIR": str(self.home / "data"), **env}   # never the repository's data folder: the setup marker goes there
        p = subprocess.run(["bash", str(KIOSK), *args], env=e, capture_output=True, text=True, timeout=60)
        assert not self.violations.exists(), self.violations.read_text()
        return p

    @property
    def policy(self) -> Path:
        return self.dest / POLICY_REL

    @property
    def launcher(self) -> str:
        return (self.home / ".local" / "bin" / "stadionuhr-kiosk").read_text()


@pytest.fixture
def kiosk(tmp_path):
    return Kiosk(tmp_path)


def test_install_writes_the_chromium_policy(kiosk):
    p = kiosk.run()
    assert p.returncode == 0, p.stderr
    assert json.loads(kiosk.policy.read_text()) == {
        "TranslateEnabled": False, "PasswordManagerEnabled": False}


def test_install_twice_keeps_one_identical_policy(kiosk):
    assert kiosk.run().returncode == 0
    first = kiosk.policy.read_text()
    assert kiosk.run().returncode == 0
    assert kiosk.policy.read_text() == first
    assert [f.name for f in kiosk.policy.parent.iterdir()] == ["stadionuhr-kiosk.json"]


def test_install_repairs_a_changed_policy(kiosk):
    assert kiosk.run().returncode == 0
    kiosk.policy.write_text("{}\n")
    assert kiosk.run().returncode == 0
    assert json.loads(kiosk.policy.read_text())["TranslateEnabled"] is False


def test_remove_deletes_the_policy_and_the_launcher(kiosk):
    assert kiosk.run().returncode == 0
    assert kiosk.policy.exists()
    p = kiosk.run("--remove")
    assert p.returncode == 0, p.stderr
    assert not kiosk.policy.exists()
    assert not (kiosk.home / ".local" / "bin" / "stadionuhr-kiosk").exists()


def test_remove_without_a_policy_still_succeeds(kiosk):
    assert kiosk.run("--remove").returncode == 0


def test_launcher_opens_the_panel_with_kiosk_1_and_keeps_the_flags(kiosk):
    assert kiosk.run().returncode == 0
    text = kiosk.launcher
    assert '\\\n  "file://' in text and '/loading.html#http://localhost:8080/panel?kiosk=1"' in text
    for flag in ("--kiosk", "--password-store=basic", "--hide-scrollbars", "--touch-events=enabled",
                 "--disable-features=Translate"):
        assert flag in text


def test_launcher_url_with_another_port_and_an_existing_query(kiosk):
    assert kiosk.run(URL="http://localhost:9090/panel?osk=1").returncode == 0
    assert '/loading.html#http://localhost:9090/panel?osk=1&kiosk=1"' in kiosk.launcher


def test_health_check_and_rotation_curls_do_not_carry_kiosk_param(kiosk):
    assert kiosk.run().returncode == 0
    text = kiosk.launcher
    assert 'curl -fs -o /dev/null "http://localhost:8080/panel" && break' in text
    assert '-X POST -o /dev/null "http://localhost:8080/api/display/rotation"' in text
    curls = [ln for ln in text.splitlines() if ln.lstrip().startswith("curl")]
    assert curls and all("kiosk=1" not in ln for ln in curls)


def test_launcher_is_valid_bash_and_unclutter_only_on_x11(kiosk):
    assert kiosk.run().returncode == 0
    text = kiosk.launcher
    assert subprocess.run(["bash", "-n"], input=text, text=True).returncode == 0
    assert '[ "${XDG_SESSION_TYPE:-}" = "x11" ] && command -v unclutter' in text


def test_install_does_not_install_unclutter_on_wayland(kiosk):
    assert kiosk.run(XDG_SESSION_TYPE="wayland").returncode == 0     # apt-get would log a VIOLATION in run()


def test_panel_html_has_dark_first_style_and_no_translate():
    html = (WEB / "panel.html").read_text()
    head = html[html.index("<head>"):]
    assert 'translate="no"' in html.split(">")[1] or 'translate="no"' in html[:200]
    assert '<meta name="google" content="notranslate">' in html
    style = "<style>html{background:#000;color-scheme:dark}</style>"
    assert style in html
    assert head.index(style) < head.index('rel="stylesheet"')
    assert head.index(style) < head.index("<title>")


def test_panel_marks_kiosk_and_css_hides_the_pointer():
    assert "get('kiosk') === '1'" in (WEB / "panel" / "core.js").read_text()
    assert "html.kiosk, html.kiosk * { cursor: none !important; }" in (WEB / "panel" / "panel.css").read_text()


def test_a_denied_sudo_never_stops_the_kiosk_install(kiosk):
    _fake(kiosk.bin / "sudo", "exit 1\n")                      # sudo refused (no rights or no password)
    p = kiosk.run(KIOSK_DESTDIR="")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "policy not written" in p.stdout
    assert "kiosk=1" in kiosk.launcher


def test_a_url_with_a_fragment_keeps_the_parameter_out_of_the_hash(kiosk):
    assert kiosk.run(URL="http://localhost:8080/panel#game").returncode == 0
    assert "/panel?kiosk=1#game" in kiosk.launcher


# ---- seamless boot (issue #69) ---------------------------------------------------------------------------------------

LOADING = ROOT / "deploy" / "kiosk" / "loading.html"
LOGO_PY = ROOT / "deploy" / "kiosk" / "kiosk-logo.py"


def _page_dir(kiosk) -> Path:
    return kiosk.home / ".local" / "share" / "stadionuhr" / "kiosk"


def test_chromium_starts_at_once_on_the_local_loading_page_in_dark_mode(kiosk):
    assert kiosk.run().returncode == 0
    text = kiosk.launcher
    assert f'"file://{_page_dir(kiosk)}/loading.html#http://localhost:8080/panel?kiosk=1"' in text
    assert "--force-dark-mode" not in text and "--kiosk" in text
    # Chromium never waits for the server: the only curl loop sits in a background subshell
    exec_at = text.index("exec ")
    loop = text.index("seq 1 180")
    assert loop < exec_at and text.index(") >/dev/null 2>&1 &") < exec_at
    assert "seq 1 60" not in text


def test_launcher_turns_the_panel_before_chromium_and_shows_the_logo_wallpaper(kiosk):
    assert kiosk.run().returncode == 0
    text = kiosk.launcher
    assert subprocess.run(["bash", "-n"], input=text, text=True).returncode == 0
    assert text.index("wlr-randr --output") < text.index("swaybg") < text.index("exec ")
    assert "--transform" in text and "display_rotation" in text


def test_install_copies_the_loading_page_and_logo_and_remove_deletes_them(kiosk):
    assert kiosk.run().returncode == 0
    d = _page_dir(kiosk)
    assert (d / "loading.html").read_text() == LOADING.read_text()
    assert (d / "logo.png").is_file()
    assert kiosk.run("--remove").returncode == 0
    assert not d.exists()


def test_the_uploaded_logo_wins_over_the_default(kiosk, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg' width='4' height='4'/>")
    assert kiosk.run(KIOSK_DATA_DIR=str(data)).returncode == 0
    d = _page_dir(kiosk)
    assert (d / "logo.svg").is_file() and not (d / "logo.png").exists()


def test_missing_pillow_triggers_the_apt_install_and_present_pillow_does_not(kiosk, tmp_path):
    kiosk.allow_sudo()
    assert kiosk.run().returncode == 0
    assert "python3-pil" not in kiosk.sudo_calls()
    no_pil = kiosk.bin / "python-without-pil"
    _fake(no_pil, "exit 1\n")
    p = kiosk.run(KIOSK_PYTHON=str(no_pil))
    assert p.returncode == 0
    assert "apt-get install -y python3-pil" in kiosk.sudo_calls()
    assert "python3-pil not installed" in p.stdout


def test_an_svg_logo_installs_librsvg_only_when_rsvg_convert_is_missing(kiosk, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg' width='4' height='4'/>")
    kiosk.allow_sudo()
    assert kiosk.run(KIOSK_DATA_DIR=str(data)).returncode == 0
    assert "librsvg2-bin" not in kiosk.sudo_calls()
    assert kiosk.run(KIOSK_DATA_DIR=str(data), KIOSK_RSVG="no-such-rsvg-convert-xyz").returncode == 0
    assert "apt-get install -y librsvg2-bin" in kiosk.sudo_calls()
    # a png logo needs no rsvg-convert at all
    (data / "logo.png").write_bytes(b"x")
    kiosk.sudo_log.unlink()
    assert kiosk.run(KIOSK_DATA_DIR=str(data), KIOSK_RSVG="no-such-rsvg-convert-xyz").returncode == 0
    assert "librsvg2-bin" not in kiosk.sudo_calls()


def test_the_saved_rotation_rule_matches_the_server(kiosk, tmp_path):
    """The launcher's python one-liner: valid 0/90/180/270 ints only, everything else is 0."""
    assert kiosk.run(KIOSK_DATA_DIR=str(tmp_path)).returncode == 0
    start = kiosk.launcher.index("python3 -c '") + len("python3 -c '")
    code = kiosk.launcher[start:kiosk.launcher.index("' \"", start)]
    for raw, want in (('{"display_rotation": 90}', "90"), ('{"display_rotation": 180}', "180"), ('{"display_rotation": 45}', "0"),
                      ('{"display_rotation": true}', "0"), ('{"display_rotation": "90"}', "0"), ("nope", "0"), (None, "0")):
        cfg = tmp_path / "config.json"
        cfg.unlink(missing_ok=True)
        if raw is not None:
            cfg.write_text(raw)
        out = subprocess.run(["python3", "-c", code, str(cfg)], capture_output=True, text=True).stdout.strip()
        assert out == want, raw


def test_loading_page_is_black_first_polls_and_switches_to_the_panel():
    html = LOADING.read_text()
    assert 'style="background:#000"' in html and "Wird geladen" in html and "cursor: none" in html
    assert "mode: 'no-cors'" in html and "POLL_MS = 500" in html and "location.replace(target)" in html
    assert "HINT_MS = 90000" in html
    assert "<script src" not in html and "http://" not in html.split("<script>")[0].replace("http://www.w3.org", "")


def test_logo_helper_writes_logo_and_never_fails_on_a_bad_picture(tmp_path):
    for name, data in (("logo.png", b"not a picture"), ("logo.svg", b"<svg/>")):
        p = subprocess.run(["python3", str(LOGO_PY), str(tmp_path), name], input=data, capture_output=True, timeout=60)
        assert p.returncode == 0, p.stderr
        assert (tmp_path / name).read_bytes() == data
        assert not (tmp_path / "wallpaper.png").exists()
    assert subprocess.run(["python3", str(LOGO_PY)], capture_output=True).returncode == 2


def _run_launcher(kiosk, tmp_path, with_swaybg: bool):
    """Run the generated launcher against fake tools; returns the files the fakes wrote."""
    assert kiosk.run().returncode == 0
    out = tmp_path / "calls"
    out.mkdir()
    fakes = tmp_path / "launcher-bin"
    fakes.mkdir()
    _fake(kiosk.bin / "chromium", f'echo "$@" > "{out}/chromium"\n')   # the launcher has this path baked in
    _fake(fakes / "wlr-randr", f'if [ $# = 0 ]; then echo "DSI-1 x"; else echo "$@" >> "{out}/randr"; fi\n')
    _fake(fakes / "curl", "exit 0\n")
    _fake(fakes / "timeout", 'shift\nexec "$@"\n')   # not on every machine
    if with_swaybg:
        _fake(fakes / "swaybg", f'echo "$@" > "{out}/swaybg"\n')
    for tool in ("bash", "env", "python3", "awk", "grep", "head", "printf", "cut", "seq", "sleep", "logger", "cat"):
        found = shutil.which(tool)
        if found and not (fakes / tool).exists():
            (fakes / tool).symlink_to(found)
    (_page_dir(kiosk) / "wallpaper.png").write_bytes(b"png")
    e = {"PATH": str(fakes), "HOME": str(kiosk.home), "XDG_SESSION_TYPE": "wayland"}
    p = subprocess.run(["bash", str(kiosk.home / ".local" / "bin" / "stadionuhr-kiosk")], env=e,
                       capture_output=True, text=True, timeout=30)
    return p, out


def test_launcher_starts_chromium_with_and_without_swaybg(kiosk, tmp_path):
    import time
    for have in (True, False):
        sub = tmp_path / f"s{have}"
        sub.mkdir()
        p, out = _run_launcher(kiosk, sub, have)
        assert p.returncode == 0, p.stderr
        assert "loading.html#http://localhost:8080/panel?kiosk=1" in (out / "chromium").read_text()
        assert "--output DSI-1 --transform normal" in (out / "randr").read_text()
        if have:   # swaybg is started in a background subshell: poll for it
            deadline = time.time() + 5
            while not (out / "swaybg").exists() and time.time() < deadline:
                time.sleep(0.05)
        else:
            time.sleep(0.2)
        assert (out / "swaybg").exists() is have


# ---- boot gaps on the Pi (issue #101) --------------------------------------------------------------------------------

CURSOR_PY = ROOT / "deploy" / "kiosk" / "kiosk-cursor.py"
THEME_MANIFEST = ROOT / "deploy" / "kiosk" / "theme" / "manifest.json"
BOOT_REPORT = ROOT / "deploy" / "boot-report.sh"
# labwc src/input/cursor.c: both of its name sets (cursors_xdg, cursors_x11)
LABWC_CURSORS = ("default", "grab", "nw-resize", "n-resize", "ne-resize", "e-resize", "se-resize", "s-resize",
                 "sw-resize", "w-resize", "left_ptr", "grabbing", "top_left_corner", "top_side", "top_right_corner",
                 "right_side", "bottom_right_corner", "bottom_side", "bottom_left_corner", "left_side")
ENV_BLOCK = ["# >>> stadionuhr kiosk (managed by deploy/kiosk.sh) >>>",
             "# The kiosk user gets no visible mouse pointer; ./deploy/kiosk.sh --remove brings it back.",
             "XCURSOR_THEME=stadionuhr-none", "XCURSOR_SIZE=24", "# <<< stadionuhr kiosk <<<"]


def _parse_xcursor(data: bytes):
    """XCursor file: header, table of contents, image chunks. Returns [(nominal, width, height, pixels)]."""
    import struct
    magic, hsize, _version, ntoc = struct.unpack_from("<4sIII", data, 0)
    assert magic == b"Xcur" and hsize == 16 and ntoc >= 1
    images = []
    for i in range(ntoc):
        typ, subtype, pos = struct.unpack_from("<III", data, 16 + 12 * i)
        assert typ == 0xFFFD0002
        chsize, ctype, csub, cver, w, h, xhot, yhot, _delay = struct.unpack_from("<IIIIIIIII", data, pos)
        assert (chsize, ctype, csub, cver) == (36, typ, subtype, 1) and xhot < w and yhot < h
        px = data[pos + 36:pos + 36 + 4 * w * h]
        assert len(px) == 4 * w * h
        images.append((subtype, w, h, px))
    return images


def test_cursor_theme_is_valid_and_fully_transparent(tmp_path):
    p = subprocess.run(["python3", str(CURSOR_PY), str(tmp_path / "icons")], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    theme = tmp_path / "icons" / "stadionuhr-none"
    assert "Name=stadionuhr-none" in (theme / "index.theme").read_text()
    images = _parse_xcursor((theme / "cursors" / "default").read_bytes())
    assert images and all(set(px) == {0} for _n, _w, _h, px in images)    # every ARGB pixel 0: invisible
    for name in LABWC_CURSORS + ("text", "pointer", "xterm", "hand2", "not-allowed"):
        f = theme / "cursors" / name
        assert f.is_file(), name
        assert f.read_bytes() == (theme / "cursors" / "default").read_bytes()
    # safe to run again: the folder is replaced, nothing left over next to it
    assert subprocess.run(["python3", str(CURSOR_PY), str(tmp_path / "icons")], capture_output=True).returncode == 0
    assert sorted(x.name for x in (tmp_path / "icons").iterdir()) == ["stadionuhr-none"]
    assert subprocess.run(["python3", str(CURSOR_PY)], capture_output=True).returncode == 2


def test_install_hides_the_pointer_from_labwcs_first_frame_and_remove_brings_it_back(kiosk):
    env_file = kiosk.home / ".config" / "labwc" / "environment"
    env_file.parent.mkdir(parents=True)
    env_file.write_text("XKB_DEFAULT_LAYOUT=de\nXCURSOR_THEME=PiXflat\n")     # the user's own lines stay
    assert kiosk.run().returncode == 0
    assert kiosk.run().returncode == 0                                          # twice: still one block
    lines = env_file.read_text().splitlines()
    assert lines == ["XKB_DEFAULT_LAYOUT=de", "XCURSOR_THEME=PiXflat", *ENV_BLOCK]
    # labwc's setenv: the last assignment wins, so ours must come after the user's
    assert max(i for i, ln in enumerate(lines) if ln.startswith("XCURSOR_THEME=")) == lines.index(ENV_BLOCK[2])
    assert (kiosk.home / ".icons" / "stadionuhr-none" / "cursors" / "default").is_file()
    assert kiosk.run("--remove").returncode == 0
    assert env_file.read_text().splitlines() == ["XKB_DEFAULT_LAYOUT=de", "XCURSOR_THEME=PiXflat"]
    assert not (kiosk.home / ".icons").exists()


def test_the_browser_theme_is_black():
    theme = json.loads(THEME_MANIFEST.read_text())
    assert theme["manifest_version"] == 3 and "theme" in theme
    colors = theme["theme"]["colors"]
    for key in ("ntp_background", "frame", "toolbar"):      # ntp_background is Chromium's first-frame colour
        assert colors[key] == [0, 0, 0], key


def test_theme_lands_next_to_the_loading_page(kiosk):
    assert kiosk.run().returncode == 0
    assert (_page_dir(kiosk) / "theme" / "manifest.json").read_text() == THEME_MANIFEST.read_text()


def _launcher_env(kiosk, tmp_path, chromium_body: str):
    """Run the generated launcher with fake tools; chromium_body is the fake chromium's script. Returns the calls folder."""
    assert kiosk.run().returncode == 0
    out = tmp_path / "calls"
    out.mkdir()
    fakes = tmp_path / "launcher-bin"
    fakes.mkdir()
    _fake(kiosk.bin / "chromium", chromium_body.replace("@OUT@", str(out)))
    _fake(fakes / "wlr-randr", 'if [ $# = 0 ]; then echo "DSI-1 x"; fi\n')
    _fake(fakes / "curl", "exit 0\n")
    _fake(fakes / "timeout", 'shift\nexec "$@"\n')
    _fake(fakes / "logger", f'echo "$*" >> "{out}/log"\n')
    for tool in ("bash", "env", "python3", "awk", "grep", "head", "printf", "cut", "seq", "sleep", "cat", "mkdir"):
        found = shutil.which(tool)
        if found and not (fakes / tool).exists():
            (fakes / tool).symlink_to(found)
    _rerun_launcher(kiosk, fakes)
    return out


def _rerun_launcher(kiosk, fakes: Path) -> None:
    e = {"PATH": str(fakes), "HOME": str(kiosk.home), "XDG_SESSION_TYPE": "wayland"}
    p = subprocess.run(["bash", str(kiosk.home / ".local" / "bin" / "stadionuhr-kiosk")], env=e,
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr


def _prefs(kiosk) -> Path:
    return kiosk.home / ".config" / "chromium" / "Default" / "Preferences"


# The fake chromium logs every call; a --headless call writes the theme into the profile like the real one does.
INSTALLS_THEME = """echo "$@" >> "@OUT@/chromium"
case " $* " in *" --headless=new "*)
  for a in "$@"; do case "$a" in --user-data-dir=*) d="${a#--user-data-dir=}" ;; --load-extension=*) t="${a#--load-extension=}" ;; esac; done
  mkdir -p "$d/Default"
  printf '{"extensions": {"theme": {"id": "x", "pack": "%s"}}}' "$t" > "$d/Default/Preferences" ;;
esac
"""
IGNORES_THEME = 'echo "$@" >> "@OUT@/chromium"\n'


def test_first_boot_installs_the_theme_headless_then_starts_the_kiosk_with_it(kiosk, tmp_path):
    out = _launcher_env(kiosk, tmp_path, INSTALLS_THEME)
    calls = (out / "chromium").read_text().splitlines()
    theme_dir = _page_dir(kiosk) / "theme"
    assert len(calls) == 2
    assert "--headless=new" in calls[0] and f"--user-data-dir={kiosk.home}/.config/chromium" in calls[0]
    assert f"--load-extension={theme_dir}" in calls[0] and "--kiosk" not in calls[0]
    assert "--kiosk" in calls[1] and f"--load-extension={theme_dir}" in calls[1] and "--headless" not in calls[1]
    log = (out / "log").read_text()
    for step in ("launcher start", "rotation normal on DSI-1", "installing the black browser theme",
                 "black browser theme on", "starting Chromium"):
        assert step in log, step


def test_later_boots_skip_the_headless_install(kiosk, tmp_path):
    assert kiosk.run().returncode == 0
    _prefs(kiosk).parent.mkdir(parents=True)
    _prefs(kiosk).write_text(json.dumps({"extensions": {"theme": {"id": "x", "pack": str(_page_dir(kiosk) / "theme")}}}))
    out = _launcher_env(kiosk, tmp_path, IGNORES_THEME)
    calls = (out / "chromium").read_text().splitlines()
    assert len(calls) == 1 and "--kiosk" in calls[0] and "--load-extension=" in calls[0]


def test_without_the_theme_in_the_profile_chromium_never_gets_it_so_no_undo_bar(kiosk, tmp_path):
    """A theme loaded into a visible window that does not have it yet shows Chromium's "Undo" bar: never do that."""
    out = _launcher_env(kiosk, tmp_path, IGNORES_THEME)      # this Chromium never stores the theme
    calls = (out / "chromium").read_text().splitlines()
    assert "--headless=new" in calls[0]
    assert "--kiosk" in calls[-1] and "--load-extension" not in calls[-1]
    assert "black browser theme not in the profile" in (out / "log").read_text()
    assert (_page_dir(kiosk) / ".theme-install-failed").read_text().strip() == "1"
    for i, bad in enumerate(('{"extensions": {"theme": "nope"}}', "not json",
                             '{"extensions": {"theme": {"pack": "/elsewhere"}}}')):
        _prefs(kiosk).parent.mkdir(parents=True, exist_ok=True)
        _prefs(kiosk).write_text(bad)
        sub = tmp_path / f"bad{i}"
        sub.mkdir()
        out = _launcher_env(kiosk, sub, IGNORES_THEME)
        assert "--load-extension" not in (out / "chromium").read_text().splitlines()[-1], bad


def test_a_symlinked_theme_path_counts_as_installed(kiosk, tmp_path):
    """Real Chromium stores the resolved path in "pack"; with a symlink in the way the plain string compare never matched."""
    real = tmp_path / "realshare"
    real.mkdir()
    (kiosk.home / ".local").mkdir(parents=True)
    (kiosk.home / ".local" / "share").symlink_to(real)
    resolving = INSTALLS_THEME.replace('t="${a#--load-extension=}"', 't="$(cd "${a#--load-extension=}" && pwd -P)"')
    out = _launcher_env(kiosk, tmp_path, resolving)
    stored = json.loads(_prefs(kiosk).read_text())["extensions"]["theme"]["pack"]
    assert stored.startswith(str(real.resolve())) and stored != str(_page_dir(kiosk) / "theme")
    calls = (out / "chromium").read_text().splitlines()
    assert len(calls) == 2 and "--load-extension=" in calls[1] and "--kiosk" in calls[1]
    assert not (_page_dir(kiosk) / ".theme-install-failed").exists()
    _rerun_launcher(kiosk, tmp_path / "launcher-bin")           # next boot: no second headless install
    assert len((out / "chromium").read_text().splitlines()) == 3


def test_a_failed_theme_install_is_tried_once_per_theme_version_and_logged_once(kiosk, tmp_path):
    out = _launcher_env(kiosk, tmp_path, IGNORES_THEME)
    fakes = tmp_path / "launcher-bin"

    def headless() -> int:
        return sum("--headless=new" in ln for ln in (out / "chromium").read_text().splitlines())

    for _ in range(3):
        _rerun_launcher(kiosk, fakes)
    assert headless() == 1
    assert (out / "log").read_text().count("not tried again") == 1
    assert (_page_dir(kiosk) / ".theme-install-failed").read_text().strip() == "1"
    (_page_dir(kiosk) / ".theme-install-failed").write_text("0\n")   # another theme version than the failed one
    _rerun_launcher(kiosk, fakes)
    assert headless() == 2
    assert (out / "log").read_text().count("not tried again") == 2
    assert all("--load-extension" not in ln for ln in (out / "chromium").read_text().splitlines() if "--kiosk" in ln)


def test_launcher_logs_a_missing_swaybg(kiosk, tmp_path):
    out = _launcher_env(kiosk, tmp_path, IGNORES_THEME)      # no swaybg on the launcher's PATH
    assert "no swaybg" in (out / "log").read_text()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file, so the sudo branch never runs")
def test_boot_report_is_read_only_and_never_prompts_for_a_password(tmp_path):
    bin_, home, root = tmp_path / "bin", tmp_path / "home", tmp_path / "root"
    for d in (bin_, home, root):
        d.mkdir()
    calls = tmp_path / "calls"
    for name in ("sudo", "journalctl", "systemd-analyze", "dpkg-query", "wlr-randr", "plymouth", "uname"):
        _fake(bin_ / name, f'echo "{name} $*" >> "{calls}"\necho "{name} output"\n')
    (root / "proc").mkdir()
    (root / "proc" / "cmdline").write_text("quiet splash\n")
    (root / "var" / "log" / "lightdm").mkdir(parents=True)
    log = root / "var" / "log" / "lightdm" / "lightdm.log"
    log.write_text("[+0.10s] DEBUG: Seat seat0: Plymouth is running on VT 1, but this is less than the configured minimum "
                   "of 7 so not replacing it\n[+0.11s] DEBUG: Quitting Plymouth\n")
    for unreadable in (log, root / "proc" / "cmdline"):     # root-only files: boot-report.sh must fall back to sudo -n
        unreadable.chmod(0)
    e = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "HOME": str(home), "BOOTREPORT_ROOT": str(root)}
    p = subprocess.run(["bash", str(BOOT_REPORT)], env=e, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    for title in ("system", "lightdm and Plymouth", "kiosk launcher", "pointer and browser theme", "rotation"):
        assert f"\n==== {title}" in p.stdout, title
    assert "sudo output" in p.stdout                          # the sudo branch ran (the fake sudo prints this)
    assert "journalctl -b -o short-monotonic --no-pager -t stadionuhr-kiosk" in calls.read_text()
    sudo_calls = [ln for ln in calls.read_text().splitlines() if ln.startswith("sudo")]
    assert len(sudo_calls) >= 2 and all(ln.startswith("sudo -n ") for ln in sudo_calls), sudo_calls
    assert "invisible pointer theme: missing" in p.stdout


def test_deploy_scripts_pass_shellcheck():
    sc = shutil.which("shellcheck")
    if not sc:
        pytest.skip("shellcheck not installed")
    # SC2015 (a && b || c, info): 0.10.0 (Debian) reports it on lines where c is meant to run for both, 0.11.0 does not (#474)
    for script in (KIOSK, BOOT_REPORT):
        assert subprocess.run([sc, "-x", "-e", "SC2015", str(script)]).returncode == 0, script.name


# ---- the setup version marker (issue #168): the in-app update never runs this script, Admin > System compares the marker ----
def test_install_writes_the_setup_version_of_the_release(kiosk):
    assert kiosk.run().returncode == 0
    marker = kiosk.home / "data" / "setup-kiosk.version"
    assert marker.read_text() == (ROOT / "deploy" / "kiosk.version").read_text()
    assert kiosk.run().returncode == 0 and marker.read_text() == (ROOT / "deploy" / "kiosk.version").read_text()   # again: same


def test_remove_deletes_the_setup_version(kiosk):
    assert kiosk.run().returncode == 0
    assert (kiosk.home / "data" / "setup-kiosk.version").exists()
    assert kiosk.run("--remove").returncode == 0
    assert not (kiosk.home / "data" / "setup-kiosk.version").exists()


def test_an_unwritable_data_folder_does_not_fail_the_install(kiosk, tmp_path):
    blocker = tmp_path / "file-not-folder"
    blocker.write_text("x")
    p = kiosk.run(KIOSK_DATA_DIR=str(blocker / "data"))
    assert p.returncode == 0, p.stderr
    assert "Could not write" in p.stdout
