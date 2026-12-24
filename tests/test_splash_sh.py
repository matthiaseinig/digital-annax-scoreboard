"""deploy/splash.sh (boot splash, issue #40) against fake /boot/firmware, /etc and Plymouth files below SPLASH_DESTDIR.

Nothing here touches the real system: SPLASH_DESTDIR stands in for /, and plymouth-set-default-theme, update-initramfs,
lsinitramfs, apt-get and sudo are strict fakes on PATH that log their calls (apt-get and sudo also log a VIOLATION, every test
asserts there is none). The logo is turned by a copying fake ``magick`` unless a test is about the picture itself; those
run the real ImageMagick or Pillow and check the pixel size and where a marker pixel ended up.
"""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPLASH = ROOT / "deploy" / "splash.sh"
KIOSK = ROOT / "deploy" / "kiosk.sh"
DEFAULT_LOGO = ROOT / "stadionuhr" / "web" / "panel" / "default-logo.png"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

CMDLINE = ("console=serial0,115200 console=tty1 root=PARTUUID=4e639091-02 rootfstype=ext4 fsck.repair=yes rootwait "
           "quiet splash plymouth.ignore-serial-consoles cfg80211.ieee80211_regdom=DE\n")
CONFIG = "# For more options and information see\ndtparam=audio=on\ncamera_auto_detect=1\nauto_initramfs=1\n" \
         "dtoverlay=vc4-kms-v3d\nmax_framebuffers=2\n\n[cm4]\notg_mode=1\n\n[all]\n" \
         "dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a\nenable_uart=1\ndtoverlay=uart3\n"
AUTOSTART = ("/usr/bin/lwrespawn /usr/bin/pcmanfm-pi &\n/usr/bin/lwrespawn /usr/bin/wf-panel-pi &\n"
             "/usr/bin/kanshi &\n/usr/bin/lxsession-xdg-autostart\n")
ADDED = ["loglevel=3", "logo.nologo", "vt.global_cursor_default=0", "consoleblank=0"]
KERNEL = "6.12.47+rpt-rpi-v8"
# /etc/initramfs-tools/modules as initramfs-tools ships it
MODULES = ("# List of modules that you want to include in your initramfs.\n# They will be loaded at boot time in the order below.\n"
           "#\n# Syntax:  module_name [args ...]\n#\n# You must run update-initramfs(8) to effect this change.\n#\n"
           "# Examples:\n#\n# raid1\n# sd_mod\n")
# modules.dep of the kernel: file names with dashes, module names with underscores
KERNEL_MODULES = ["kernel/drivers/i2c/busses/i2c-bcm2835.ko.xz", "kernel/drivers/i2c/busses/i2c-brcmstb.ko.xz",
                  "kernel/drivers/i2c/muxes/i2c-mux-pinctrl.ko.xz", "kernel/drivers/i2c/i2c-mux.ko.xz",
                  "kernel/drivers/regulator/waveshare-panel-regulator.ko.xz",
                  "kernel/drivers/gpu/drm/panel/panel-waveshare-dsi-v2.ko.xz",
                  "kernel/drivers/gpu/drm/panel/panel-waveshare-dsi.ko.xz", "kernel/drivers/gpu/drm/vc4/vc4.ko.xz",
                  "kernel/drivers/gpu/drm/v3d/v3d.ko.xz", "kernel/drivers/gpu/drm/drm.ko.xz"]
DISPLAY = ["i2c_bcm2835", "i2c_brcmstb", "i2c_mux_pinctrl", "waveshare_panel_regulator", "panel_waveshare_dsi_v2", "vc4"]
# /etc/plymouth/plymouthd.conf as Pi OS has it: Debian's comments, then what plymouth-set-default-theme pix wrote
PLYMOUTHD = "# Administrator customizations go in this file\n#[Daemon]\n#Theme=ceratopsian\n#ShowDelay=0\n[Daemon]\nTheme=pix\n"
BEGIN, END = "# >>> stadionuhr splash (managed by deploy/splash.sh) >>>", "# <<< stadionuhr splash <<<"

RED, BLUE = (255, 0, 0, 255), (0, 0, 255, 255)

REAL_MAGICK = shutil.which("magick") or shutil.which("convert")
FONT = next((f for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
                         "/Library/Fonts/Arial Unicode.ttf") if os.path.exists(f)), None)


# ---- tiny PNG codec (RGBA, 8 bit), so the tests need neither Pillow nor ImageMagick to look at a picture -------------

def png_write(path: Path, w: int, h: int, pixel) -> None:
    raw = b"".join(b"\0" + b"".join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def png_read(path: Path):
    """(width, height, rows of RGBA tuples) of an 8 bit RGBA or RGB, non-interlaced PNG."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    pos, idat, ihdr = 8, b"", None
    while pos < len(data):
        n = struct.unpack(">I", data[pos:pos + 4])[0]
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + n
    w, h, depth, ctype, _, _, interlace = ihdr
    assert depth == 8 and ctype in (2, 6) and interlace == 0, ihdr
    bpp = 4 if ctype == 6 else 3
    raw, stride, prev, rows, i = zlib.decompress(idat), w * bpp, bytearray(w * bpp), [], 0
    for _ in range(h):
        f, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b, c = prev[x], prev[x - bpp] if x >= bpp else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + b) & 255
            elif f == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([tuple(line[x:x + bpp]) + ((255,) if bpp == 3 else ()) for x in range(0, stride, bpp)])
        prev = line
    return w, h, rows


def marker_logo(path: Path) -> Path:
    """40 x 20 landscape logo, blue, with a red 4 x 4 marker in its top left corner."""
    png_write(path, 40, 20, lambda x, y: RED if x < 4 and y < 4 else BLUE)
    return path


def red_corner(path: Path) -> str:
    w, h, rows = png_read(path)
    corners = {"top-left": rows[1][1], "top-right": rows[1][w - 2], "bottom-left": rows[h - 2][1],
               "bottom-right": rows[h - 2][w - 2]}
    reds = [k for k, v in corners.items() if v[0] > 200 and v[2] < 60]
    assert len(reds) == 1, corners
    return reds[0]


# ---- the fake system -----------------------------------------------------------------------------------------------

class Pi:
    def __init__(self, tmp: Path, *, config=CONFIG, cmdline=CMDLINE, autostart=AUTOSTART, fake_magick=True,
                 modules=MODULES, kernel_modules=KERNEL_MODULES, plymouthd=PLYMOUTHD):
        self.tmp, self.dest, self.log = tmp, tmp / "root", tmp / "calls.log"
        self.boot = self.dest / "boot" / "firmware"
        self.boot.mkdir(parents=True)
        self.data = tmp / "data"
        self.data.mkdir()
        if config is not None:
            (self.boot / "config.txt").write_text(config)
        if cmdline is not None:
            (self.boot / "cmdline.txt").write_text(cmdline)
        if autostart is not None:
            (self.dest / "etc" / "xdg" / "labwc").mkdir(parents=True)
            self.autostart.write_text(autostart)
        mod = self.dest / "usr" / "lib" / "aarch64-linux-gnu" / "plymouth"
        mod.mkdir(parents=True)
        (mod / "script.so").write_bytes(b"")
        (tmp / "theme").write_text("pix\n")
        self.modules.parent.mkdir(parents=True)
        if modules is not None:
            self.modules.write_text(modules)
        dep = self.dest / "lib" / "modules" / KERNEL / "modules.dep"
        dep.parent.mkdir(parents=True)
        dep.write_text("".join(f"{m}:\n" for m in kernel_modules))
        self.plymouthd.parent.mkdir(parents=True)
        if plymouthd is not None:
            self.plymouthd.write_text(plymouthd)
        (self.boot / "initramfs8").write_bytes(b"fake")      # what the firmware loads for a -v8 kernel (Pi 4)
        self.initramfs = tmp / "initramfs-list"              # what the fake lsinitramfs lists
        self.initramfs.write_text("usr/sbin/plymouthd\nusr/share/plymouth/themes/pix/pix.plymouth\n")
        self.bin = tmp / "bin"
        self.bin.mkdir()
        fakes = {
            # -R fails while the file fail-R exists; a rebuild puts the theme into the initramfs list unless the file
            # theme-not-in-initramfs exists, and the modules of /etc/initramfs-tools/modules unless
            # modules-not-in-initramfs exists. Like the real one, it rewrites Theme= in plymouthd.conf: every Theme=
            # line out, Theme=NAME right after [Daemon] (added at the end when missing).
            "plymouth-set-default-theme": f'''
if [ $# = 0 ]; then cat "{tmp}/theme"; exit 0; fi
echo "plymouth-set-default-theme $*" >> "{self.log}"
if [ "$1" = -R ] && [ -e "{tmp}/fail-R" ]; then echo "$2" > "{tmp}/theme"; echo "update-initramfs: failed" >&2; exit 1; fi
conf="{self.plymouthd}"
for a in "$@"; do case "$a" in -*) ;; *) echo "$a" > "{tmp}/theme"
  if [ -f "$conf" ]; then
    grep -q '^[[]Daemon[]]' "$conf" || echo '[Daemon]' >> "$conf"
    awk -v t="$a" '/^Theme[[:blank:]]*=/ {{ next }} {{ print }} /^[[]Daemon[]]/ {{ print "Theme=" t }}' "$conf" > "$conf.new"
    mv "$conf.new" "$conf"
  fi
  if [ "$1" = -R ] && [ ! -e "{tmp}/theme-not-in-initramfs" ]; then
    echo "usr/share/plymouth/themes/$a/$a.plymouth" >> "{self.initramfs}"; fi ;; esac; done
if [ "$1" = -R ] && [ -f "{self.modules}" ] && [ ! -e "{tmp}/modules-not-in-initramfs" ]; then
  grep -v '^#' "{self.modules}" | while read -r m rest; do
    [ -n "$m" ] && echo "usr/lib/modules/{KERNEL}/kernel/drivers/$(echo "$m" | tr _ -).ko.xz" >> "{self.initramfs}"
  done
fi
''',
            "lsinitramfs": f'''
[ "$1" = "{self.boot}/initramfs8" ] || {{ echo "VIOLATION lsinitramfs $*" >> "{self.log}"; exit 1; }}
cat "{self.initramfs}"
''',
            "update-initramfs": f'echo "update-initramfs $*" >> "{self.log}"\n',
            # only the font package may be asked for (and it fails, so a missing font stays missing)
            "apt-get": f'case "$*" in "install -y fonts-dejavu-core") echo "apt-get $*" >> "{self.log}" ;; '
                       f'*) echo "VIOLATION apt-get $*" >> "{self.log}" ;; esac\nexit 1\n',
            "sudo": f'echo "VIOLATION sudo $*" >> "{self.log}"\nexit 1\n',
        }
        if fake_magick:
            # the logo is only copied; the loading text (first argument is not a file) goes to the real ImageMagick, or
            # to a stand-in picture when there is none
            png_write(tmp / "text-standin.png", 8, 4, lambda x, y: BLUE)
            fakes["magick"] = (f'for a in "$@"; do last="$a"; done\n'
                               f'if [ -f "$1" ]; then cp "$1" "${{last#PNG32:}}"; exit 0; fi\n'
                               + (f'exec "{REAL_MAGICK}" "$@"\n' if REAL_MAGICK else
                                  f'case "$*" in *info:*) echo 100x40 ;; *) cp "{tmp}/text-standin.png" "${{last#PNG32:}}" ;; esac\n'))
        for name, body in fakes.items():
            p = self.bin / name
            p.write_text("#!/bin/sh\n" + body)
            p.chmod(0o755)

    @property
    def cmdline(self) -> Path:
        return self.boot / "cmdline.txt"

    @property
    def config(self) -> Path:
        return self.boot / "config.txt"

    @property
    def autostart(self) -> Path:
        return self.dest / "etc" / "xdg" / "labwc" / "autostart"

    @property
    def modules(self) -> Path:
        return self.dest / "etc" / "initramfs-tools" / "modules"

    @property
    def plymouthd(self) -> Path:
        return self.dest / "etc" / "plymouth" / "plymouthd.conf"

    @property
    def theme_dir(self) -> Path:
        return self.dest / "usr" / "share" / "plymouth" / "themes" / "stadionuhr"

    @property
    def state(self) -> Path:
        return self.dest / "var" / "lib" / "stadionuhr" / "splash"

    def run(self, *args, ok=True, **env):
        e = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "SPLASH_DESTDIR": str(self.dest),
             "SPLASH_DATA_DIR": str(self.data), "SPLASH_IMAGE_TOOL": "magick", "SPLASH_KERNEL": KERNEL,
             **env}
        e.pop("SUDO_USER", None)
        if FONT:
            e.setdefault("SPLASH_FONT", FONT)
        elif not {"--text", "--no-text"} & set(args):
            args = (*args, "--no-text")             # no font on this machine: the text tests are skipped
        p = subprocess.run(["bash", str(SPLASH), *args], env=e, capture_output=True, text=True, timeout=60)
        if ok:
            assert p.returncode == 0, p.stdout + p.stderr
        assert "VIOLATION" not in self.calls()
        return p

    def calls(self) -> str:
        return self.log.read_text() if self.log.exists() else ""

    def snapshot(self):
        files = [self.config, self.cmdline, self.autostart, self.modules, self.plymouthd,
                 *sorted(self.theme_dir.glob("*"))]
        return {str(f): f.read_bytes() for f in files if f.exists()}


def tokens(line: str) -> list:
    return line.split()


# ---- install, idempotence, remove ------------------------------------------------------------------------------------

def test_install_changes_all_four_places(tmp_path):
    pi = Pi(tmp_path)
    out = pi.run().stdout
    cfg = pi.config.read_text()
    assert cfg.startswith(CONFIG) and cfg.endswith(
        "# >>> stadionuhr splash (managed by deploy/splash.sh) >>>\n[all]\ndisable_splash=1\n# <<< stadionuhr splash <<<\n")
    line = pi.cmdline.read_text()
    assert line.count("\n") == 1 and line.endswith("\n")                       # still ONE line, newline kept
    assert tokens(line) == tokens(CMDLINE) + ADDED                             # nothing dropped, order kept
    for f in ("stadionuhr.plymouth", "stadionuhr.script", "logo.png"):
        assert (pi.theme_dir / f).stat().st_size > 0
    plym = (pi.theme_dir / "stadionuhr.plymouth").read_text()
    assert "ModuleName=script" in plym and "ImageDir=/usr/share/plymouth/themes/stadionuhr" in plym
    assert str(pi.dest) not in plym                                            # paths for the Pi, not the test root
    script = (pi.theme_dir / "stadionuhr.script").read_text()
    assert "#" not in script and "//" not in script and "/*" not in script     # no comments in the Plymouth script
    assert "plymouth-set-default-theme -R stadionuhr" in pi.calls()           # auto_initramfs=1: rebuilt
    assert (tmp_path / "theme").read_text().strip() == "stadionuhr"
    auto = pi.autostart.read_text().splitlines()
    assert auto[0].startswith('[ -e "$HOME/.config/stadionuhr/no-desktop" ] || /usr/bin/lwrespawn /usr/bin/pcmanfm-pi &')
    assert auto[1].startswith('[ -e "$HOME/.config/stadionuhr/no-desktop" ] || /usr/bin/lwrespawn /usr/bin/wf-panel-pi &')
    assert auto[2:] == ["/usr/bin/kanshi &", "/usr/bin/lxsession-xdg-autostart"]
    assert (pi.state / "cmdline.txt.orig").read_text() == CMDLINE             # recovery copies
    assert (pi.state / "config.txt.orig").read_text() == CONFIG
    assert (pi.state / "labwc-autostart.orig").read_text() == AUTOSTART
    assert (pi.state / "cmdline.added").read_text().split() == ADDED          # only what was missing
    assert (pi.state / "plymouth.theme").read_text().strip() == "pix"
    assert not (pi.state / "initramfs.pending").exists() and "theme stadionuhr is in it" in out
    assert oct(pi.state.stat().st_mode & 0o777) == "0o700"
    assert "Boot splash installed" in out


def test_second_run_changes_nothing(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    before, calls = pi.snapshot(), pi.calls()
    backups = {f.name: f.read_bytes() for f in pi.state.iterdir()}
    out = pi.run().stdout
    assert pi.snapshot() == before
    assert pi.calls() == calls                                                 # no second initramfs rebuild
    assert {f.name: f.read_bytes() for f in pi.state.iterdir()} == backups     # backups taken once
    assert "already set" in out and "already up to date" in out and "already skipped" in out
    assert "Warning" not in out and "ERROR" not in out


def test_remove_takes_out_only_our_additions(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    out = pi.run("--remove").stdout
    assert pi.config.read_text() == CONFIG
    assert pi.cmdline.read_text() == CMDLINE
    assert pi.autostart.read_text() == AUTOSTART
    assert not pi.theme_dir.exists()
    assert pi.modules.read_text() == MODULES and pi.plymouthd.read_text() == PLYMOUTHD
    assert sorted(f.name for f in pi.state.iterdir()) == ["cmdline.txt.orig", "config.txt.orig", "initramfs-modules.orig",
                                                           "labwc-autostart.orig", "plymouthd.conf.orig"]   # copies only
    assert (tmp_path / "theme").read_text().strip() == "pix"
    assert pi.calls().splitlines()[-1] == "plymouth-set-default-theme -R pix"
    assert "original restored" not in out and "recovery by hand" in out
    again = pi.run("--remove").stdout                                          # nothing left: still fine
    assert "nothing to undo" in again and pi.cmdline.read_text() == CMDLINE


def test_a_new_install_after_remove_takes_fresh_recovery_copies(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    pi.run("--remove")
    pi.config.write_text(CONFIG + "dtparam=i2c_arm=on\n")
    pi.run()
    assert (pi.state / "config.txt.orig").read_text() == CONFIG + "dtparam=i2c_arm=on\n"


# Install, another tool edits the file, a rerun of splash.sh, then --remove: the other tool's edit must survive.

def test_scenario_config_edits_survive_rerun_and_remove(tmp_path):
    """install.sh appends enable_uart=1 and dtoverlay=uart3; the panel overlay goes in by hand."""
    base = CONFIG.replace("enable_uart=1\ndtoverlay=uart3\n", "").replace(
        "dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a\n", "")
    pi = Pi(tmp_path, config=base)
    pi.run()
    pi.config.write_text(pi.config.read_text().replace("[all]\n", "[all]\ndtoverlay=vc4-kms-dsi-waveshare-panel-v2,"
                                                         "10_1_inch_a\n", 1) + "enable_uart=1\ndtoverlay=uart3\n")
    pi.run()
    pi.run("--remove")
    text = pi.config.read_text()
    assert "dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a" in text
    assert "enable_uart=1\ndtoverlay=uart3" in text and "disable_splash" not in text and "stadionuhr" not in text


def test_lines_appended_after_our_block_keep_the_all_section(tmp_path):
    """The block is [all]; lines appended after it must not fall into an earlier [cm4] section when it goes."""
    cfg = "dtoverlay=vc4-kms-v3d\n[cm4]\notg_mode=1\n"
    pi = Pi(tmp_path, config=cfg)
    pi.run()
    pi.config.write_text(pi.config.read_text() + "enable_uart=1\n")
    pi.run()                                                                   # rerun: block moves to the end again
    assert pi.config.read_text().startswith(cfg + "[all]\nenable_uart=1\n")
    pi.run("--remove")
    assert pi.config.read_text() == cfg + "[all]\nenable_uart=1\n"


def test_scenario_cmdline_edit_survives_rerun_and_remove(tmp_path):
    """raspi-config do_serial_cons (deploy/install.sh) takes the serial console out after splash.sh ran."""
    pi = Pi(tmp_path)
    pi.run()
    pi.cmdline.write_text(pi.cmdline.read_text().replace("console=serial0,115200 ", ""))
    pi.run()
    pi.run("--remove")
    assert tokens(pi.cmdline.read_text()) == [t for t in tokens(CMDLINE) if t != "console=serial0,115200"]
    assert pi.cmdline.read_text().count("\n") == 1


def test_scenario_autostart_replaced_by_apt_survives_rerun_and_remove(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    upgraded = AUTOSTART.replace("/usr/bin/kanshi &\n", "/usr/bin/kanshi &\n/usr/bin/squeekboard-pi &\n")
    pi.autostart.write_text(upgraded)                                          # the package's new version
    pi.run()
    assert pi.autostart.read_text().count("no-desktop") == 2
    pi.run("--remove")
    assert pi.autostart.read_text() == upgraded


def test_scenario_all_three_files_edited(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    pi.config.write_text(pi.config.read_text() + "dtparam=i2c_arm=on\n")
    pi.cmdline.write_text(pi.cmdline.read_text().replace(" rootwait", " rootwait usbcore.autosuspend=-1"))
    pi.autostart.write_text(pi.autostart.read_text() + "/usr/bin/extra &\n")
    pi.run()
    pi.run("--remove")
    assert pi.config.read_text() == CONFIG + "[all]\ndtparam=i2c_arm=on\n"
    assert tokens(pi.cmdline.read_text()) == tokens(CMDLINE.replace(" rootwait", " rootwait usbcore.autosuspend=-1"))
    assert pi.autostart.read_text() == AUTOSTART + "/usr/bin/extra &\n"


def test_tokens_that_were_there_before_stay_on_remove(tmp_path):
    pi = Pi(tmp_path)                                  # CMDLINE already has quiet, splash, plymouth.ignore-serial-consoles
    pi.run()
    pi.run("--remove")
    t = tokens(pi.cmdline.read_text())
    assert {"quiet", "splash", "plymouth.ignore-serial-consoles"} <= set(t) and t == tokens(CMDLINE)


def test_cmdline_without_newline_and_with_init_arguments(tmp_path):
    line = "console=tty1 root=/dev/mmcblk0p2 rootwait -- single"
    pi = Pi(tmp_path, cmdline=line)
    pi.run()
    text = pi.cmdline.read_text()
    assert "\n" not in text                                                    # no newline added
    t = tokens(text)
    assert t[-2:] == ["--", "single"] and t.index("quiet") < t.index("--")    # ours before "--" (init's arguments)
    assert set(ADDED + ["quiet", "splash", "plymouth.ignore-serial-consoles"]) <= set(t)
    pi.run("--remove")
    assert pi.cmdline.read_text() == line


def test_quiet_after_double_dash_is_for_init_not_the_kernel(tmp_path):
    line = "console=tty1 root=/dev/mmcblk0p2 rootwait -- quiet splash\n"
    pi = Pi(tmp_path, cmdline=line)
    pi.run()
    t = tokens(pi.cmdline.read_text())
    kernel = t[:t.index("--")]
    assert "quiet" in kernel and "splash" in kernel and t[t.index("--"):] == ["--", "quiet", "splash"]
    pi.run("--remove")
    assert tokens(pi.cmdline.read_text()) == tokens(line)


def test_tabs_between_tokens_are_fine(tmp_path):
    line = "console=tty1\troot=/dev/mmcblk0p2\trootwait\n"
    pi = Pi(tmp_path, cmdline=line)
    pi.run()
    text = pi.cmdline.read_text()
    assert text.count("\n") == 1 and "logo.nologo" in text and "root=/dev/mmcblk0p2" in text
    pi.run("--remove")
    assert tokens(pi.cmdline.read_text()) == tokens(line) and pi.cmdline.read_text().count("\n") == 1


def test_existing_loglevel_is_kept_not_doubled(tmp_path):
    pi = Pi(tmp_path, cmdline=CMDLINE.replace(" rootwait", " rootwait loglevel=7"))
    out = pi.run().stdout
    t = tokens(pi.cmdline.read_text())
    assert t.count("loglevel=7") == 1 and not any(x == "loglevel=3" for x in t)
    assert "kept the existing loglevel= value" in out


@pytest.mark.parametrize("bad", ["", "console=tty1 rootwait quiet\n", "root=/dev/sda2\nquiet\n", "root=/dev/sda2\r\n",
                                 "root=/dev/sda2 quiet\n\n", "rootwait -- root=/dev/sda2\n"])
def test_a_broken_cmdline_is_never_touched(tmp_path, bad):
    pi = Pi(tmp_path, cmdline=bad)
    p = pi.run(ok=False)
    assert p.returncode != 0 and "not touched" in p.stderr
    assert pi.cmdline.read_bytes() == bad.encode()


def test_without_initramfs_the_theme_is_set_without_rebuild(tmp_path):
    pi = Pi(tmp_path, config=CONFIG.replace("auto_initramfs=1\n", ""))
    pi.run()
    assert "plymouth-set-default-theme stadionuhr" in pi.calls() and "-R" not in pi.calls()


def test_failed_rebuild_is_retried_and_does_not_skip_the_desktop(tmp_path):
    pi = Pi(tmp_path)
    (tmp_path / "fail-R").write_text("")
    p = pi.run(ok=False)
    assert p.returncode == 1 and "ERROR: plymouth-set-default-theme -R stadionuhr failed" in p.stdout
    assert "EXCEPT the Plymouth theme" in p.stdout
    assert pi.autostart.read_text().count("no-desktop") == 2                   # the desktop step still ran
    assert (pi.state / "initramfs.pending").exists()
    (tmp_path / "fail-R").unlink()
    out = pi.run().stdout                                                      # nothing changed, but it rebuilds
    assert "already up to date" not in out and pi.calls().count("-R stadionuhr") == 2
    assert not (pi.state / "initramfs.pending").exists()
    assert "already up to date" in pi.run().stdout


def test_a_theme_step_that_stops_never_skips_the_desktop(tmp_path):
    pi = Pi(tmp_path)
    (pi.bin / "magick").write_text("#!/bin/sh\nexit 1\n")
    p = pi.run(ok=False)
    assert p.returncode != 0 and "could not turn the logo" in p.stderr
    assert pi.autostart.read_text().count("no-desktop") == 2


def test_theme_missing_from_the_initramfs_is_reported(tmp_path):
    pi = Pi(tmp_path)
    (tmp_path / "theme-not-in-initramfs").write_text("")
    p = pi.run(ok=False)
    assert p.returncode == 1 and "has Plymouth but not the theme stadionuhr" in p.stdout
    assert (pi.state / "initramfs.pending").exists()


def test_initramfs_without_plymouth_is_fine(tmp_path):
    pi = Pi(tmp_path)
    pi.initramfs.write_text("usr/lib/modules/x\n")
    (tmp_path / "theme-not-in-initramfs").write_text("")
    assert "has no Plymouth" in pi.run().stdout
    assert not (pi.state / "initramfs.pending").exists()


def test_failed_rebuild_on_remove_is_reported_and_retried(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    (tmp_path / "fail-R").write_text("")
    p = pi.run("--remove", ok=False)
    assert p.returncode == 1 and "except the Plymouth theme" in p.stdout
    assert pi.config.read_text() == CONFIG and pi.autostart.read_text() == AUTOSTART
    (tmp_path / "fail-R").unlink()
    pi.run("--remove")
    assert (tmp_path / "theme").read_text().strip() == "pix" and not pi.theme_dir.exists()


# ---- display driver in the initramfs, Plymouth's device timeout (issue #55) ------------------------------------------

def block(lines) -> str:
    return "\n".join([BEGIN, *lines, END]) + "\n"


def test_display_modules_block_is_written_once_and_removed_alone(tmp_path):
    pi = Pi(tmp_path)
    out = pi.run().stdout
    assert pi.modules.read_text() == MODULES + block(DISPLAY)                   # load order: i2c, regulator, panel, vc4
    assert "plymouth-set-default-theme -R stadionuhr" in pi.calls()
    assert "display driver in it (" + " ".join(DISPLAY) + ")" in out
    assert (pi.state / "initramfs-modules.orig").read_text() == MODULES
    calls = pi.calls()
    out = pi.run().stdout
    assert pi.modules.read_text() == MODULES + block(DISPLAY) and pi.calls() == calls   # no second rebuild
    assert "display driver already listed" in out
    pi.modules.write_text(pi.modules.read_text() + "dm_crypt\n")              # another tool adds a line after ours
    pi.run()                                                                   # the block moves to the end again
    assert pi.modules.read_text() == MODULES + "dm_crypt\n" + block(DISPLAY)
    pi.run("--remove")
    assert pi.modules.read_text() == MODULES + "dm_crypt\n"
    assert pi.calls().splitlines()[-1] == "plymouth-set-default-theme -R pix"   # rebuilt without them


def test_only_modules_the_kernel_has_are_listed(tmp_path):
    have = [m for m in KERNEL_MODULES if "waveshare-panel-regulator" not in m and "brcmstb" not in m]
    pi = Pi(tmp_path, kernel_modules=have)
    pi.run()
    listed = [x for x in DISPLAY if x not in ("waveshare_panel_regulator", "i2c_brcmstb")]
    assert pi.modules.read_text() == MODULES + block(listed)


def test_a_kernel_without_any_of_them_leaves_the_modules_file_alone(tmp_path):
    pi = Pi(tmp_path, kernel_modules=["kernel/drivers/gpu/drm/drm.ko.xz"])
    out = pi.run().stdout
    assert pi.modules.read_text() == MODULES and "not changed" in out and "ERROR" not in out


def test_a_new_kernel_module_updates_the_block_and_rebuilds(tmp_path):
    pi = Pi(tmp_path, kernel_modules=[m for m in KERNEL_MODULES if "panel-waveshare-dsi-v2" not in m])
    pi.run()
    assert "panel_waveshare_dsi_v2" not in pi.modules.read_text()
    (pi.dest / "lib" / "modules" / KERNEL / "modules.dep").write_text("".join(f"{m}:\n" for m in KERNEL_MODULES))
    pi.run()
    assert pi.modules.read_text() == MODULES + block(DISPLAY) and pi.calls().count("-R stadionuhr") == 2


def test_a_module_listed_by_someone_else_is_not_doubled_and_stays(tmp_path):
    pi = Pi(tmp_path, modules=MODULES + "vc4\n")
    pi.run()
    text = pi.modules.read_text()
    assert text == MODULES + "vc4\n" + block(DISPLAY[:-1])
    pi.run("--remove")
    assert pi.modules.read_text() == MODULES + "vc4\n"


def test_a_missing_modules_file_is_created_and_removed_again(tmp_path):
    pi = Pi(tmp_path, modules=None)
    pi.run()
    assert pi.modules.read_text() == block(DISPLAY)
    pi.run("--remove")
    assert not pi.modules.exists()


def test_without_initramfs_no_modules_are_added(tmp_path):
    pi = Pi(tmp_path, config=CONFIG.replace("auto_initramfs=1\n", ""))
    out = pi.run().stdout
    assert pi.modules.read_text() == MODULES and "without an initramfs" in out
    assert not (pi.state / "initramfs.pending").exists()


def test_rebuild_check_looks_for_vc4(tmp_path):
    pi = Pi(tmp_path)
    (tmp_path / "modules-not-in-initramfs").write_text("")
    p = pi.run(ok=False)
    assert p.returncode == 1 and "theme stadionuhr is in it" in p.stdout
    assert "ERROR: initramfs " + str(pi.boot / "initramfs8") + " lacks the display modules" in p.stdout
    assert "vc4" in p.stdout.split("lacks the display modules", 1)[1].split("(", 1)[0]
    assert (pi.state / "initramfs.pending").exists()                           # the next run rebuilds again
    (tmp_path / "modules-not-in-initramfs").unlink()
    out = pi.run().stdout
    assert "display driver in it" in out and not (pi.state / "initramfs.pending").exists()


def test_rebuild_check_finds_vc4_under_its_file_name(tmp_path):
    """lsinitramfs lists files (panel-waveshare-dsi-v2.ko.xz), the block lists module names (panel_waveshare_dsi_v2)."""
    pi = Pi(tmp_path)
    (tmp_path / "modules-not-in-initramfs").write_text("")
    pi.initramfs.write_text(pi.initramfs.read_text() + "".join(f"usr/lib/modules/{KERNEL}/{m}\n" for m in KERNEL_MODULES))
    assert "display driver in it" in pi.run().stdout


def test_a_damaged_modules_block_is_never_touched(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    damaged = pi.modules.read_text().replace(END + "\n", "") + "dm_crypt\n"
    pi.modules.write_text(damaged)
    assert "damaged" in pi.run().stdout and pi.modules.read_text() == damaged
    assert "damaged" in pi.run("--remove").stdout and pi.modules.read_text() == damaged


def test_plymouthd_block_sits_under_the_theme_line(tmp_path):
    pi = Pi(tmp_path)
    out = pi.run().stdout
    text = pi.plymouthd.read_text()
    assert text == PLYMOUTHD.replace("Theme=pix\n", "Theme=stadionuhr\n" + block(["DeviceTimeout=15"]))
    assert "DeviceTimeout=15" in out
    before, calls = pi.snapshot(), pi.calls()
    out = pi.run().stdout                                                        # stable after set-default-theme
    assert pi.snapshot() == before and pi.calls() == calls and "DeviceTimeout already set" in out
    pi.run("--remove")
    assert pi.plymouthd.read_text() == PLYMOUTHD


def test_plymouthd_block_stays_in_the_daemon_section(tmp_path):
    conf = "[Daemon]\nTheme=pix\nShowDelay=0\n\n[Other]\nKey=1\n"
    pi = Pi(tmp_path, plymouthd=conf)
    pi.run()
    text = pi.plymouthd.read_text()
    assert text == "[Daemon]\nTheme=stadionuhr\nShowDelay=0\n\n" + block(["DeviceTimeout=15"]) + "[Other]\nKey=1\n"
    calls = pi.calls()
    pi.run()
    assert pi.plymouthd.read_text() == text and pi.calls() == calls
    pi.run("--remove")
    assert pi.plymouthd.read_text() == conf


def test_plymouthd_conf_without_daemon_section_gets_one(tmp_path):
    pi = Pi(tmp_path, plymouthd="# Administrator customizations go in this file\n")
    pi.run()
    assert pi.plymouthd.read_text() == ("# Administrator customizations go in this file\n[Daemon]\nTheme=stadionuhr\n"
                                        + block(["DeviceTimeout=15"]))
    pi.run("--remove")                                       # the [Daemon] line stays, plymouth-set-default-theme needs it
    assert pi.plymouthd.read_text() == "# Administrator customizations go in this file\n[Daemon]\nTheme=pix\n"


def test_an_existing_device_timeout_is_kept(tmp_path):
    conf = PLYMOUTHD + "DeviceTimeout=30\n"
    pi = Pi(tmp_path, plymouthd=conf)
    out = pi.run().stdout
    assert pi.plymouthd.read_text() == conf.replace("Theme=pix", "Theme=stadionuhr")
    assert "kept the existing DeviceTimeout" in out and BEGIN not in pi.plymouthd.read_text()


def test_plymouthd_change_alone_triggers_a_rebuild(tmp_path):
    """The plymouth hook copies plymouthd.conf into the initramfs: a new DeviceTimeout needs a rebuild."""
    pi = Pi(tmp_path)
    pi.run()
    pi.plymouthd.write_text(pi.plymouthd.read_text().replace("DeviceTimeout=15", "DeviceTimeout=9"))
    out = pi.run().stdout
    assert "DeviceTimeout=15" in pi.plymouthd.read_text() and pi.calls().count("-R stadionuhr") == 2
    assert "already up to date" not in out


def test_no_cmdline_token_for_plymouth_devices(tmp_path):
    """plymouth.use-simpledrm would make Plymouth use simpledrm at once (the opposite); the Pi kernel has none anyway."""
    pi = Pi(tmp_path)
    pi.run()
    assert not any(t.startswith("plymouth.use-simpledrm") for t in tokens(pi.cmdline.read_text()))


def test_old_boot_layout_and_no_labwc(tmp_path):
    """Before Bookworm the boot files are in /boot; without labwc's autostart that step only says so."""
    pi = Pi(tmp_path, config=None, cmdline=None, autostart=None)
    (pi.dest / "boot" / "cmdline.txt").write_text(CMDLINE)
    (pi.dest / "boot" / "config.txt").write_text(CONFIG)
    out = pi.run().stdout
    assert "disable_splash=1" in (pi.dest / "boot" / "config.txt").read_text()
    assert "logo.nologo" in (pi.dest / "boot" / "cmdline.txt").read_text()
    assert "not labwc" in out


# ---- desktop phase -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("marker", [False, True])
def test_guarded_autostart_skips_desktop_and_taskbar_only_for_the_kiosk_user(tmp_path, marker):
    pi = Pi(tmp_path, autostart=AUTOSTART.replace("&\n/usr/bin/lwrespawn /usr/bin/wf", "&\n# comment pcmanfm --desktop\n"
                                                                                         "/usr/bin/lwrespawn /usr/bin/wf"))
    pi.run()
    home = tmp_path / "home"
    (home / ".config" / "stadionuhr").mkdir(parents=True)
    if marker:
        (home / ".config" / "stadionuhr" / "no-desktop").write_text("x")
    script = pi.autostart.read_text()
    assert "# comment pcmanfm --desktop\n" in script                           # comments stay as they are
    script = script.replace("/usr/bin/lwrespawn /usr/bin/", "echo started ").replace("/usr/bin/", "echo started ")
    p = subprocess.run(["sh", "-c", script + "\nwait"], env={**os.environ, "HOME": str(home)}, capture_output=True,
                       text=True, timeout=10)
    assert p.returncode == 0, p.stderr
    started = sorted(p.stdout.split("\n"))
    assert ("started pcmanfm-pi" in started) is not marker and ("started wf-panel-pi" in started) is not marker
    assert "started kanshi" in started and "started lxsession-xdg-autostart" in started


def test_bookworm_desktop_line_is_guarded_too(tmp_path):
    pi = Pi(tmp_path, autostart="/usr/bin/lwrespawn /usr/bin/pcmanfm --desktop --profile LXDE-pi &\n"
                                "/usr/bin/lwrespawn /usr/bin/wf-panel-pi &\n/usr/bin/kanshi &\n")
    pi.run()
    lines = pi.autostart.read_text().splitlines()
    assert all(x.startswith("[ -e ") for x in lines[:2]) and lines[2] == "/usr/bin/kanshi &"


def test_remove_after_an_autostart_edit_unguards_the_lines_only(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    pi.autostart.write_text(pi.autostart.read_text() + "/usr/bin/squeekboard &\n")
    pi.run("--remove")
    assert pi.autostart.read_text() == AUTOSTART + "/usr/bin/squeekboard &\n"


def test_kiosk_remove_deletes_the_no_desktop_marker(tmp_path):
    home = tmp_path / "home"
    marker = home / ".config" / "stadionuhr" / "no-desktop"
    marker.parent.mkdir(parents=True)
    marker.write_text("x")
    p = subprocess.run(["bash", str(KIOSK), "--remove"], env={**os.environ, "HOME": str(home)}, capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert not marker.exists() and "normal desktop" in p.stdout


def test_kiosk_install_writes_the_marker():
    text = KIOSK.read_text()
    assert 'NO_DESKTOP="$HOME/.config/stadionuhr/no-desktop"' in text
    assert text.index('> "$NO_DESKTOP"') > text.index('set_block "$LABWC_AUTOSTART" "$LAUNCHER &"')
    assert "--password-store=basic" in text                                    # PR #41 flag kept


# ---- logo choice and rotation --------------------------------------------------------------------------------------

def test_logo_order_uploaded_png_then_svg_then_default(tmp_path):
    pi = Pi(tmp_path)
    out = pi.run().stdout
    assert f"logo {DEFAULT_LOGO}" in out
    assert (pi.theme_dir / "logo.png").read_bytes() == DEFAULT_LOGO.read_bytes()   # fake magick copies
    marker_logo(pi.data / "logo.png")
    out = pi.run().stdout
    assert f"logo {pi.data / 'logo.png'}" in out and "already up to date" not in out
    assert (pi.theme_dir / "logo.png").read_bytes() == (pi.data / "logo.png").read_bytes()
    own = marker_logo(tmp_path / "own.png")
    assert f"logo {own}" in pi.run("--logo", str(own)).stdout


def test_unconvertible_svg_falls_back_to_the_default_logo(tmp_path):
    pi = Pi(tmp_path)
    (pi.data / "logo.svg").write_text("<svg/>")
    (pi.bin / "rsvg-convert").write_text("#!/bin/sh\nexit 1\n")
    (pi.bin / "rsvg-convert").chmod(0o755)
    (pi.bin / "magick").write_text('#!/bin/sh\ncase "$*" in *.svg*) exit 1 ;; esac\n'
                                   'src="$1"; for a in "$@"; do last="$a"; done; cp "$src" "${last#PNG32:}"\n')
    out = pi.run().stdout
    assert "could not be converted" in out
    assert (pi.theme_dir / "logo.png").read_bytes() == DEFAULT_LOGO.read_bytes()


HINT = "Set Admin > Bildschirm drehen first"


def test_rotation_default_follows_the_app_rule(tmp_path):
    """stadionuhr/server.py saved_rotation: missing or invalid means 0."""
    pi = Pi(tmp_path)
    out = pi.run().stdout
    assert "panel rotation 0," in out and HINT in out                          # no config: 0, with the hint
    (pi.data / "config.json").write_text(json.dumps({"pin": "x"}))
    out = pi.run().stdout
    assert "panel rotation 0," in out and HINT in out                          # no display_rotation saved
    for bad in (45, True, "90", None):
        (pi.data / "config.json").write_text(json.dumps({"display_rotation": bad}))
        out = pi.run().stdout
        assert "panel rotation 0," in out and HINT in out, bad                # invalid value: 0, like the app
    (pi.data / "config.json").write_text("{broken")
    assert HINT in pi.run().stdout
    (pi.data / "config.json").write_text(json.dumps({"display_rotation": 90}))
    out = pi.run().stdout
    assert "panel rotation 90," in out and HINT not in out
    (pi.data / "config.json").write_text(json.dumps({"display_rotation": 0}))
    out = pi.run().stdout
    assert "panel rotation 0," in out and HINT not in out                      # 0 saved on purpose: no hint
    out = pi.run("--rotate", "180").stdout
    assert "panel rotation 180," in out and HINT not in out


def test_bad_arguments_are_refused(tmp_path):
    pi = Pi(tmp_path)
    for args in (["--rotate", "45"], ["--logo", str(tmp_path / "missing.png")], ["--bogus"], ["--sense", "left"]):
        p = pi.run(*args, ok=False)
        assert p.returncode != 0
    assert pi.cmdline.read_text() == CMDLINE


def _pil_python():
    for py in (os.environ.get("SPLASH_TEST_PIL_PYTHON"), sys.executable, shutil.which("python3")):
        if py and subprocess.run([py, "-c", "import PIL.Image"], capture_output=True).returncode == 0:
            return py
    return None


TOOLS = [pytest.param("magick", marks=pytest.mark.skipif(not (shutil.which("magick") or shutil.which("convert")),
                                                          reason="needs ImageMagick")),
         pytest.param("pil", marks=pytest.mark.skipif(_pil_python() is None, reason="needs Pillow"))]

# wlr-randr transform N turns the picture N degrees counter-clockwise: the logo's top left corner ends up here.
CORNER = {0: "top-left", 90: "bottom-left", 180: "bottom-right", 270: "top-right"}


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_logo_is_turned_counter_clockwise_like_wlr_randr(tmp_path, tool, rot):
    pi = Pi(tmp_path, fake_magick=False)
    logo = marker_logo(tmp_path / "logo.png")
    env = {"SPLASH_IMAGE_TOOL": tool}
    if tool == "pil":
        env["SPLASH_PYTHON"] = _pil_python()
    pi.run("--logo", str(logo), "--rotate", str(rot), **env)
    w, h, _ = png_read(pi.theme_dir / "logo.png")
    assert (w, h) == ((40, 20) if rot in (0, 180) else (20, 40))
    assert red_corner(pi.theme_dir / "logo.png") == CORNER[rot]


@pytest.mark.parametrize("tool", TOOLS)
def test_sense_cw_flips_the_direction_and_is_remembered(tmp_path, tool):
    pi = Pi(tmp_path, fake_magick=False)
    logo = marker_logo(tmp_path / "logo.png")
    env = {"SPLASH_IMAGE_TOOL": tool}
    if tool == "pil":
        env["SPLASH_PYTHON"] = _pil_python()
    pi.run("--logo", str(logo), "--rotate", "270", "--sense", "cw", **env)
    assert red_corner(pi.theme_dir / "logo.png") == CORNER[90]
    out = pi.run("--logo", str(logo), "--rotate", "270", **env).stdout          # a later run without --sense
    assert red_corner(pi.theme_dir / "logo.png") == CORNER[90] and "already up to date" in out
    pi.run("--logo", str(logo), "--rotate", "270", "--sense", "ccw", **env)
    assert red_corner(pi.theme_dir / "logo.png") == CORNER[270]
    pi.run("--remove", **env)
    assert not (pi.state / "sense").exists()                                   # forgotten with the theme


@pytest.mark.parametrize("tool", TOOLS)
def test_real_logo_twice_gives_the_same_file(tmp_path, tool):
    """No time stamps in the turned PNG: a second run must not rebuild the initramfs again."""
    pi = Pi(tmp_path, fake_magick=False)
    env = {"SPLASH_IMAGE_TOOL": tool}
    if tool == "pil":
        env["SPLASH_PYTHON"] = _pil_python()
    pi.run(**env)
    calls = pi.calls()
    assert "already up to date" in pi.run(**env).stdout and pi.calls() == calls
    w, h, _ = png_read(pi.theme_dir / "logo.png")
    assert (w, h) == (640, 640)


@pytest.mark.parametrize("tool", TOOLS)
def test_big_logo_is_scaled_down_to_1024(tmp_path, tool):
    pi = Pi(tmp_path, fake_magick=False)
    big = tmp_path / "big.png"
    png_write(big, 1600, 800, lambda x, y: BLUE)
    env = {"SPLASH_IMAGE_TOOL": tool}
    if tool == "pil":
        env["SPLASH_PYTHON"] = _pil_python()
    pi.run("--logo", str(big), "--rotate", "270", **env)
    w, h, _ = png_read(pi.theme_dir / "logo.png")
    assert (w, h) == (512, 1024)


def test_script_parses_and_passes_shellcheck():
    assert subprocess.run(["bash", "-n", str(SPLASH)]).returncode == 0
    sc = shutil.which("shellcheck")
    if not sc:
        pytest.skip("shellcheck not installed (bash -n passed)")
    # SC2015 (a && b || c, info): 0.10.0 (Debian) reports it on lines where c is meant to run for both, 0.11.0 does not (#474)
    for script in (SPLASH, KIOSK):
        assert subprocess.run([sc, "-x", "-e", "SC2015", str(script)]).returncode == 0, script.name


def test_a_damaged_block_never_eats_the_rest_of_config_txt(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    end = "# <<< stadionuhr splash <<<"
    text = pi.config.read_text()
    assert end in text
    damaged = text.replace(end + "\n", "") + "enable_uart=1\ndtoverlay=uart3\n"
    pi.config.write_text(damaged)
    p = pi.run()
    assert "damaged" in p.stdout and pi.config.read_text() == damaged
    p = pi.run("--remove")
    assert "damaged" in p.stdout and "enable_uart=1" in pi.config.read_text()


def test_remove_only_ever_takes_out_its_own_token_names(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    added = pi.state / "cmdline.added"
    added.write_text(added.read_text() + "rootwait\nconsole=tty1\nconsole=serial0,115200\n")
    pi.run("--remove")
    t = tokens(pi.cmdline.read_text())
    assert "rootwait" in t and "console=tty1" in t


# ---- loading text with animated dots (issue #43) ---------------------------------------------------------------------

needs_font = pytest.mark.skipif(FONT is None, reason="needs a TrueType font")
FRAMES = ["loading-1.png", "loading-2.png", "loading-3.png"]
# the text is rendered in landscape, left to right, then turned like the logo: the dots (landscape right end) land here
DOTS_END = {0: "right", 90: "top", 180: "left", 270: "bottom"}
# under the logo in landscape, as a direction in the turned picture: (dx, dy) of the text centre from the logo centre
UNDER = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}


def _env(tool):
    return {"SPLASH_IMAGE_TOOL": tool, **({"SPLASH_PYTHON": _pil_python()} if tool == "pil" else {})}


def _diff_centre(a: Path, b: Path):
    """(x, y) centre of the pixels that differ between two same-sized pictures, as fractions of width and height."""
    _, _, ra = png_read(a)
    _, _, rb = png_read(b)
    pts = [(x, y) for y, row in enumerate(ra) for x, px in enumerate(row) if px != rb[y][x]]
    assert pts
    return sum(p[0] for p in pts) / len(pts) / len(ra[0]), sum(p[1] for p in pts) / len(pts) / len(ra)


@needs_font
@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_three_loading_frames_are_turned_like_the_logo(tmp_path, tool, rot):
    pi = Pi(tmp_path, fake_magick=False)
    pi.run("--logo", str(marker_logo(tmp_path / "logo.png")), "--rotate", str(rot), **_env(tool))
    sizes = [png_read(pi.theme_dir / f)[:2] for f in FRAMES]
    assert len(set(sizes)) == 1                                                # same box: the text does not jump
    w, h = sizes[0]
    assert (w > h) == (rot in (0, 180)) and max(w, h) > 150 and min(w, h) > 30  # landscape text, turned like the logo
    assert any(px[3] == 0 for row in png_read(pi.theme_dir / FRAMES[0])[2] for px in row)    # transparent background
    fx, fy = _diff_centre(pi.theme_dir / FRAMES[0], pi.theme_dir / FRAMES[2])  # where the extra dots are
    where = {0: fx > 0.6, 180: fx < 0.4, 90: fy < 0.4, 270: fy > 0.6}[rot]    # only the axis of the text line counts
    assert where, (DOTS_END[rot], fx, fy)


@needs_font
@pytest.mark.parametrize("tool", TOOLS)
def test_the_words_stay_put_while_the_dots_grow(tmp_path, tool):
    pi = Pi(tmp_path, fake_magick=False)
    pi.run("--logo", str(marker_logo(tmp_path / "logo.png")), "--rotate", "0", **_env(tool))
    _, _, one = png_read(pi.theme_dir / FRAMES[0])
    _, _, three = png_read(pi.theme_dir / FRAMES[2])
    ink = [[px[3] > 0 for px in row] for row in one]
    last = max(x for x in range(len(ink[0])) if any(r[x] for r in ink))        # right end of the one dot picture
    cut = last - 40                                                            # left of every dot: only the words
    assert [r[:cut] for r in one] == [r[:cut] for r in three]
    assert sum(px[3] > 0 for row in three for px in row) > sum(px[3] > 0 for row in one for px in row)


@needs_font
@pytest.mark.parametrize("sense", ["ccw", "cw"])
@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_script_puts_the_text_under_the_logo_in_the_turned_picture(tmp_path, rot, sense):
    pi = Pi(tmp_path)
    pi.run("--logo", str(marker_logo(tmp_path / "logo.png")), "--rotate", str(rot), "--sense", sense)
    script = (pi.theme_dir / "stadionuhr.script").read_text()
    deg = rot if sense == "ccw" else (360 - rot) % 360
    dx, dy = UNDER[deg]
    axis = "Height" if deg in (0, 180) else "Width"
    assert f"dist = logo.Get{axis}() / 2 + 40 + frames[0].Get{axis}() / 2;" in script
    assert f"+ ({dx}) * dist - frames[0].GetWidth() / 2);" in script
    assert f"+ ({dy}) * dist - frames[0].GetHeight() / 2);" in script


@needs_font
def test_the_script_cycles_the_frames_with_supported_calls_only(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    script = (pi.theme_dir / "stadionuhr.script").read_text()
    for f in FRAMES:
        assert f'Image("{f}")' in script and (pi.theme_dir / f).stat().st_size > 0
    assert "Plymouth.SetRefreshFunction(refresh);" in script and "SetImage(" in script
    assert "tick / 25" in script and "tick >= 75" in script                    # a frame about every 0.5 s at 50 Hz
    assert "#" not in script and "//" not in script and "/*" not in script     # no comments
    functions = {"Window.SetBackgroundTopColor", "Window.SetBackgroundBottomColor", "Window.GetWidth", "Window.GetHeight",
                 "Window.GetX", "Window.GetY", "Math.Min", "Math.Max", "Math.Int", "Image", "Sprite",
                 "Plymouth.SetRefreshFunction"}
    methods = {"GetWidth", "GetHeight", "Scale", "SetX", "SetY", "SetImage"}
    for call in re.findall(r"(?<![\w.])((?:[A-Z]\w*\.)?[A-Z]\w*)\(", script):
        assert call in functions, call
    for call in re.findall(r"(?<![\w.])([a-z]\w*(?:\[\w+\])?)\.([A-Za-z]\w*)\(", script):
        assert call[1] in methods, call


@needs_font
@pytest.mark.skipif(REAL_MAGICK is None, reason="needs ImageMagick: the stand-in picture is the same for every text")
def test_text_option_is_used_and_remembered(tmp_path):
    pi = Pi(tmp_path)
    out = pi.run("--text", "Bitte warten").stdout
    assert 'loading text "Bitte warten"' in out and (pi.state / "text").read_text() == "Bitte warten\n"
    first = (pi.theme_dir / "loading-3.png").read_bytes()
    out = pi.run().stdout                                                       # a later run keeps it
    assert 'loading text "Bitte warten"' in out and "already up to date" in out
    assert (pi.theme_dir / "loading-3.png").read_bytes() == first
    pi.run("--text", "Wird geladen")
    assert (pi.theme_dir / "loading-3.png").read_bytes() != first
    pi.run("--text", "Bitte warten")
    pi.run("--remove")
    assert not (pi.state / "text").exists()
    assert 'loading text "Wird geladen"' in pi.run().stdout                      # the default after a remove


@needs_font
def test_no_text_removes_the_frames_and_is_remembered(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    assert all((pi.theme_dir / f).exists() for f in FRAMES)
    out = pi.run("--no-text").stdout
    assert "no loading text" in out and not any((pi.theme_dir / f).exists() for f in FRAMES)
    script = (pi.theme_dir / "stadionuhr.script").read_text()
    assert "loading" not in script and "SetRefreshFunction" not in script and "sprite.SetY" in script
    assert pi.calls().splitlines()[-1] == "plymouth-set-default-theme -R stadionuhr"   # rebuilt without the frames
    before, calls = pi.snapshot(), pi.calls()
    out = pi.run().stdout                                                       # remembered
    assert "no loading text" in out and "already up to date" in out and pi.snapshot() == before and pi.calls() == calls
    pi.run("--text", "Hallo")                                                   # --text turns it on again
    assert all((pi.theme_dir / f).exists() for f in FRAMES)
    pi.run("--no-text")
    pi.run("--remove")
    assert 'loading text "Wird geladen"' in pi.run().stdout


@needs_font
@pytest.mark.parametrize("tool", TOOLS)
def test_same_arguments_twice_change_nothing_with_text(tmp_path, tool):
    pi = Pi(tmp_path, fake_magick=False)
    args = ("--logo", str(marker_logo(tmp_path / "logo.png")), "--rotate", "270", "--text", "Moment")
    pi.run(*args, **_env(tool))
    before, calls = pi.snapshot(), pi.calls()
    state = {f.name: f.read_bytes() for f in pi.state.iterdir()}
    out = pi.run(*args, **_env(tool)).stdout
    assert "already up to date" in out and pi.snapshot() == before and pi.calls() == calls
    assert {f.name: f.read_bytes() for f in pi.state.iterdir()} == state


@pytest.mark.parametrize("bad", [("--text", ""), ("--text", "50% off"), ("--text", "a\\nb"), ("--text", "@file"),
                                 ("--text", "x" * 41), ("--text", "a\nb"), ("--text", "Hi", "--no-text"), ("--text",)])
def test_bad_text_arguments_are_refused(tmp_path, bad):
    pi = Pi(tmp_path)
    assert pi.run(*bad, ok=False).returncode != 0
    assert pi.cmdline.read_text() == CMDLINE and not pi.theme_dir.exists()


def test_a_missing_font_is_installed_then_the_text_is_skipped_with_a_warning(tmp_path):
    pi = Pi(tmp_path)
    p = pi.run("--text", "Hallo", SPLASH_FONT=str(tmp_path / "nofont.ttf"))
    assert "apt-get install -y fonts-dejavu-core" in pi.calls()
    assert "Warning: no loading text" in p.stdout
    assert not (pi.theme_dir / "loading-1.png").exists() and (pi.theme_dir / "logo.png").exists()
    assert "loading" not in (pi.theme_dir / "stadionuhr.script").read_text()


def test_the_script_names_the_dejavu_package_and_font():
    text = SPLASH.read_text()
    assert "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf" in text and "fonts-dejavu-core" in text


def test_remove_keeps_a_theme_the_user_picked_since(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    (tmp_path / "theme").write_text("spinner\n")                    # the user switched theme by hand
    pi.run("--remove")
    assert (tmp_path / "theme").read_text().strip() == "spinner"
    assert not (pi.state / "initramfs.pending").exists()


def test_remove_finishes_when_plymouth_was_uninstalled(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    (pi.bin / "plymouth-set-default-theme").unlink()
    p = pi.run("--remove")
    assert p.returncode == 0 and "not installed" in p.stdout
    assert not (pi.state / "initramfs.pending").exists()


def test_splash_refreshes_the_logo_of_a_kiosk_loading_page(tmp_path):
    """Issue #69: a user with no-desktop and an installed loading page gets the splash's logo (run for real)."""
    pi = Pi(tmp_path)
    home = pi.dest / "home" / "pi"
    page = home / ".local" / "share" / "stadionuhr" / "kiosk"
    page.mkdir(parents=True)
    (page / "loading.html").write_text("<html></html>")
    (page / "logo.png").write_bytes(b"old")
    (home / ".config" / "stadionuhr").mkdir(parents=True)
    (home / ".config" / "stadionuhr" / "no-desktop").touch()
    other = pi.dest / "home" / "other" / ".local" / "share" / "stadionuhr" / "kiosk"   # no marker: left alone
    other.mkdir(parents=True)
    (other / "loading.html").write_text("x")
    logo = marker_logo(tmp_path / "club.png")
    pi.run("--logo", str(logo), "--rotate", "0")
    assert (page / "logo.png").read_bytes() == logo.read_bytes()
    assert not (other / "logo.png").exists()


def test_root_refreshes_the_kiosk_logo_as_the_page_owner_through_runuser(tmp_path):
    """The root branch of kiosk_logo_refresh (real splash.sh function, fake id, stat and runuser)."""
    text = SPLASH.read_text()
    start = text.index("kiosk_logo_refresh() {")
    func = text[start:text.index("\n}\n", start) + 3]
    homes = tmp_path / "homes"
    page = homes / "pi" / ".local" / "share" / "stadionuhr" / "kiosk"
    page.mkdir(parents=True)
    (page / "loading.html").write_text("x")
    (homes / "pi" / ".config" / "stadionuhr").mkdir(parents=True)
    (homes / "pi" / ".config" / "stadionuhr" / "no-desktop").touch()
    logo = marker_logo(tmp_path / "club.png")
    bin_ = tmp_path / "fbin"
    bin_.mkdir()
    log = tmp_path / "runuser.log"
    for name, body in {"id": "echo 0", "stat": "echo pi",
                       "runuser": f'echo "$*" >> "{log}"\nshift 3\nexec "$@"'}.items():
        (bin_ / name).write_text("#!/bin/sh\n" + body + "\n")
        (bin_ / name).chmod(0o755)
    script = (f'set -f\nsay() {{ echo "$*"; }}\nD=""\nREPO="{ROOT}"\nPY="{sys.executable}"\nFONT=/none\n'
              f'{func}\nkiosk_logo_refresh "{logo}"\n')
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "SPLASH_HOMES": str(homes)})
    assert p.returncode == 0, p.stdout + p.stderr
    assert log.read_text().startswith("-u pi -- env ")
    assert (page / "logo.png").read_bytes() == logo.read_bytes()


# ---- the setup version marker (issue #168): the in-app update never runs this script, Admin > System compares the marker ----
def test_install_writes_the_setup_version_of_the_release(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    marker = pi.data / "setup-splash.version"
    assert marker.read_text() == (ROOT / "deploy" / "splash.version").read_text()
    assert oct(marker.stat().st_mode & 0o777) == "0o644"          # the app (another user than root) reads it


def test_remove_deletes_the_setup_version(tmp_path):
    pi = Pi(tmp_path)
    pi.run()
    assert (pi.data / "setup-splash.version").exists()
    pi.run("--remove")
    assert not (pi.data / "setup-splash.version").exists()
