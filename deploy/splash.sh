#!/usr/bin/env bash
# Boot splash without Raspberry Pi branding: the club logo on black, already turned for the panel (issue #40).
# For Raspberry Pi OS Trixie or Bookworm (Pi 4). Needs root; started without it, it runs itself again with sudo.
#
#   sudo deploy/splash.sh [--logo FILE] [--rotate 0|90|180|270] [--sense ccw|cw] [--text "..." | --no-text]
#                                                                  install or update (safe to repeat)
#   sudo deploy/splash.sh --remove                                 undo what this script added
#
# What it changes (docs/INSTALL.md#7-boot-splash-with-your-club-logo):
#   1. config.txt: disable_splash=1 in a managed block (no firmware rainbow).
#   2. cmdline.txt (ONE line, tokens only added, never dropped): quiet splash loglevel=3 logo.nologo
#      vt.global_cursor_default=0 consoleblank=0 plymouth.ignore-serial-consoles, each only when missing.
#   3. Plymouth theme "stadionuhr" (script module, like Pi OS's own "pix"): black, the logo centred, pre-rotated, and
#      under it a loading text with animated dots (issue #43, below).
#   4. /etc/xdg/labwc/autostart: the Pi desktop (pcmanfm) and taskbar (wf-panel-pi) lines are skipped for a user that
#      has ~/.config/stadionuhr/no-desktop (deploy/kiosk.sh writes that file, kiosk.sh --remove deletes it). Pi OS
#      starts labwc with -m (labwc-pi), which runs the system autostart AND the user's, so a user autostart cannot
#      replace the system one.
#   5. /etc/initramfs-tools/modules (issue #55): the display chain of the Waveshare DSI panel in a managed block (i2c,
#      the panel's regulator, the panel driver, vc4), only the modules the kernel has. Pi OS builds its initramfs with
#      MODULES=dep, which takes vc4 at most: vc4 only becomes a DRM device once the DSI panel is attached
#      (vc4_dsi_host_attach), and the panel needs the regulator on the i2c mux, so the panel came up late from the root
#      file system (6.9 s) and the splash showed twice. Loaded from the initramfs, the panel is there before Plymouth.
#   6. /etc/plymouth/plymouthd.conf: DeviceTimeout in a managed block at the end of [Daemon] (after the Theme= line that
#      plymouth-set-default-theme writes), so Plymouth waits longer for the DRM device before it falls back to the
#      firmware framebuffer (Plymouth 24.004 ignores frame buffers until the timeout; the default is 8 s).
# --remove never puts whole files back: it takes out only what this script added, from the file as it is now (the managed
# blocks, the cmdline tokens recorded in $STATE/cmdline.added, the autostart guards). Edits other tools made in between
# (install.sh, raspi-config, an apt upgrade, the panel overlay) stay. Copies of the files from before the first install are
# kept in $STATE/*.orig (root only) for recovery by hand; nothing restores them automatically.
#
# Logo, first found: --logo FILE, the logo uploaded in the app (data dir logo.png, then logo.svg), the neutral default logo
# stadionuhr/web/panel/default-logo.png. A logo uploaded later only reaches the splash when this script runs again.
#
# Rotation: the default is the app's saved display_rotation (data dir config.json) with the app's own rule: missing or
# invalid means 0 (stadionuhr/server.py saved_rotation), with a hint to set it first. Plymouth draws on the
# panel's native portrait framebuffer, the desktop is turned by wlr-randr. A wlr-randr transform of N degrees turns the
# picture N degrees counter-clockwise (Wayland wl_output.transform; Pi OS's screen settings call 90 "Left", like xrandr
# --rotate left), so the logo is turned N degrees counter-clockwise too. Logo upside down at boot (90 and 270 swapped):
# run again with --sense cw. That choice is remembered in $STATE/sense for later runs (a new logo, another rotation);
# --sense ccw goes back to the default.
#
# Loading text (issue #43): "Wird geladen" with one, two, three dots, under the logo. Three pictures loading-1.png to
# loading-3.png are made here, turned exactly like the logo and set at the same distance below it in the turned picture;
# the theme script swaps them about twice a second. --text "..." changes the words (remembered in $STATE/text, like
# --sense), --no-text turns the text off (remembered in $STATE/notext until the next --text). Font: DejaVu Sans from
# fonts-dejavu-core (installed when missing). The text must not contain % or a backslash and must not start with @
# (ImageMagick reads those as commands).
#
# Test overrides (never set them on the Pi): SPLASH_DESTDIR (stand-in for /), SPLASH_DATA_DIR, SPLASH_PYTHON,
# SPLASH_IMAGE_TOOL (pil or magick), SPLASH_KERNEL (instead of uname -r), SPLASH_FONT (instead of DejaVu Sans),
# SPLASH_HOMES (instead of $D/home, where the kiosk loading pages are looked for).
# Setup version (issue #168): the in-app update never runs this script, so when it finishes it writes deploy/splash.version (the
# number in the release) to $DATA/setup-splash.version (readable by the app); Admin > System tells when that is older than the release's.
set -euo pipefail
set -f   # no pathname expansion: kernel command line tokens are split as words below

D="${SPLASH_DESTDIR:-}"
if [ "$(id -u)" != 0 ] && [ -z "$D" ]; then
  exec sudo bash "$0" "$@"
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA="${SPLASH_DATA_DIR:-$REPO/data}"
SETUP_MARKER="$DATA/setup-splash.version"
DEFAULT_LOGO="$REPO/stadionuhr/web/panel/default-logo.png"
PY="${SPLASH_PYTHON:-python3}"
THEME=stadionuhr
THEME_REL="/usr/share/plymouth/themes/$THEME"
THEME_DIR="$D$THEME_REL"
STATE="$D/var/lib/stadionuhr/splash"
FONT="${SPLASH_FONT:-/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf}"
DEFAULT_TEXT="Wird geladen"
TEXT_PX=44   # text height in pixels, for an 800x1280 panel turned to landscape
TEXT_GAP=40  # pixels between the logo and the text
AUTOSTART="$D/etc/xdg/labwc/autostart"
BEGIN="# >>> stadionuhr splash (managed by deploy/splash.sh) >>>"
END="# <<< stadionuhr splash <<<"
TOKENS="quiet splash loglevel=3 logo.nologo vt.global_cursor_default=0 consoleblank=0 plymouth.ignore-serial-consoles"
# shellcheck disable=SC2016  # $HOME is expanded later, by the shell that runs the autostart for the user
GUARD='[ -e "$HOME/.config/stadionuhr/no-desktop" ] || '
GUARD_TAG=" # stadionuhr: off for the kiosk user (deploy/splash.sh)"
INITRAMFS_MODULES="$D/etc/initramfs-tools/modules"
PLYMOUTHD_CONF="$D/etc/plymouth/plymouthd.conf"
# Load order: the i2c buses and the mux the panel's controller sits on (i2c_csi_dsi on a Pi 4), its regulator (power,
# reset and backlight of the panel), the panel, then vc4. modprobe pulls in what they depend on (drm helpers, backlight).
DISPLAY_MODULES="i2c_bcm2835 i2c_brcmstb i2c_mux_pinctrl waveshare_panel_regulator panel_waveshare_dsi_v2 vc4"
DEVICE_TIMEOUT=15   # seconds; the panel came up 6.9 s after boot from the root file system (issue #55)

say() { printf '%s\n' "$*"; }
die() { printf 'splash.sh: %s\n' "$*" >&2; exit 1; }

BOOT="$D/boot/firmware"
[ -f "$BOOT/cmdline.txt" ] || [ ! -f "$D/boot/cmdline.txt" ] || BOOT="$D/boot"   # before Bookworm: /boot
CONFIG="$BOOT/config.txt"
CMDLINE="$BOOT/cmdline.txt"

# ---- files ---------------------------------------------------------------------------------------------------------

# Write stdin to FILE atomically: a temp file in the same folder, then one rename (also on the FAT boot partition).
write_atomic() { # file
  local file="$1" tmp
  tmp="$(mktemp "$(dirname "$file")/.splash.XXXXXX")"
  cat > "$tmp"
  chmod 644 "$tmp"
  sync
  mv -f "$tmp" "$file"
  sync
}

state_dir() { mkdir -p "$STATE"; chmod 700 "$STATE"; }

# Copy FILE once per install to $STATE/NAME.orig: for recovery by hand only, never restored by this script.
backup_once() { # file name
  state_dir
  [ -e "$STATE/$2.orig" ] || [ ! -f "$1" ] || cp -p "$1" "$STATE/$2.orig"
}

# ---- 1. config.txt ---------------------------------------------------------------------------------------------------

# config.txt without the managed block. Lines another tool appended after the block were in its [all] section: they
# keep that context (an "[all]" line in the block's place), so they never fall into an earlier [cm4] or [pi5] section.
strip_block() {
  awk -v b="$BEGIN" -v e="$END" '
    $0 == b { skip = 1; next }
    skip { if ($0 == e) { skip = 0; after = 1 }; next }
    after && $0 !~ /^[[:space:]]*(#|$)/ { if ($0 !~ /^[[:space:]]*\[/) print "[all]"; after = 0 }
    { print }' "$1"
}

# The managed block must be whole: BEGIN and END once each, END after BEGIN. A block damaged by hand would make
# strip_block drop every line after BEGIN (UART, panel overlay), so such a file is never touched.
block_ok() { # file
  awk -v b="$BEGIN" -v e="$END" '
    $0 == b { nb++; if (open) bad = 1; open = 1 }
    $0 == e { ne++; if (!open) bad = 1; open = 0 }
    END { exit (bad || open || nb > 1 || ne > 1) ? 1 : 0 }' "$1"
}

config_install() {
  [ -f "$CONFIG" ] || { say "No $CONFIG: firmware rainbow left as it is."; return 0; }
  if ! block_ok "$CONFIG"; then
    say "WARNING: the stadionuhr splash block in $CONFIG is damaged (a marker line is missing or doubled): not touched. Fix it by hand, then run again."
    return 0
  fi
  local new
  new="$(strip_block "$CONFIG"; printf '%s\n[all]\ndisable_splash=1\n%s\n' "$BEGIN" "$END")"
  if [ "$new" = "$(cat "$CONFIG")" ]; then say "config.txt: disable_splash=1 already set."; return 0; fi
  backup_once "$CONFIG" config.txt
  printf '%s\n' "$new" | write_atomic "$CONFIG"
  say "config.txt: disable_splash=1 (managed block at the end)."
}

config_remove() {
  [ -f "$CONFIG" ] || return 0
  if ! block_ok "$CONFIG"; then
    say "WARNING: the stadionuhr splash block in $CONFIG is damaged (a marker line is missing or doubled): not touched. Remove it by hand."
  elif grep -qxF "$BEGIN" "$CONFIG"; then
    strip_block "$CONFIG" | write_atomic "$CONFIG"
    say "config.txt: managed block removed, the rest of the file is kept."
  else
    say "config.txt: nothing to undo."
  fi
}

# ---- 2. cmdline.txt --------------------------------------------------------------------------------------------------

# The firmware reads ONE line. Refuse anything else, so a broken file is never made worse.
cmdline_read() { # file -> the line on stdout
  local f="$1" nl
  [ -s "$f" ] || die "$f is missing or empty: not touched."
  nl="$(tr -cd '\n' < "$f" | wc -c | tr -d ' ')"
  if [ "$nl" -gt 1 ] || { [ "$nl" = 1 ] && [ -n "$(tail -c 1 "$f")" ]; }; then
    die "$f has more than one line: not touched. Join it into one line by hand first."
  fi
  if tr -d '\n' < "$f" | grep -q "$(printf '\r')"; then die "$f has a carriage return (CRLF): not touched."; fi
  tr -d '\n' < "$f"
}

# The kernel's own tokens: everything before the first "--" (what follows goes to init), split on any blank (space, tab).
kernel_part() { # line
  local t out=""
  for t in $1; do
    [ "$t" = "--" ] && break
    out="${out:+$out }$t"
  done
  printf '%s' "$out"
}

cmdline_valid() { # line: a root= token for the kernel
  local t
  for t in $(kernel_part "$1"); do
    case "$t" in root=?*) return 0 ;; esac
  done
  return 1
}

# Write LINE to cmdline.txt, keeping whether the file ended with a newline. Validated before anything is written.
cmdline_write() { # line
  local line="$1"
  cmdline_valid "$line" || die "refusing to write cmdline.txt without root= or empty: $line"
  case "$line" in *$'\n'*|*$'\r'*) die "refusing to write cmdline.txt with a line break" ;; esac
  if [ -n "$(tail -c 1 "$CMDLINE")" ]; then printf '%s' "$line"; else printf '%s\n' "$line"; fi | write_atomic "$CMDLINE"
}

has_exact() { # line token, kernel part only
  local t
  for t in $(kernel_part "$1"); do [ "$t" = "$2" ] && return 0; done
  return 1
}

has_token() { # line token, kernel part only: a flag is present as itself, key=value when the key is there with any value
  local key="${2%%=*}" t
  for t in $(kernel_part "$1"); do
    [ "$t" = "$2" ] && return 0
    case "$2" in *=*) [ "${t%%=*}" = "$key" ] && return 0 ;; esac
  done
  return 1
}

# LINE with TOKENS added before a "--" (what follows "--" goes to init), else at the end.
add_tokens() { # line tokens
  local line="$1" add="$2" out="" t done=0
  if ! is_in "$line" "--"; then printf '%s %s' "$line" "$add"; return 0; fi
  for t in $line; do
    if [ "$t" = "--" ] && [ "$done" = 0 ]; then out="${out:+$out }$add"; done=1; fi
    out="${out:+$out }$t"
  done
  printf '%s' "$out"
}

cmdline_install() {
  [ -f "$CMDLINE" ] || { say "No $CMDLINE: kernel console left as it is."; return 0; }
  local line add="" t
  line="$(cmdline_read "$CMDLINE")"
  cmdline_valid "$line" || die "$CMDLINE has no root= token: not touched."
  for t in $TOKENS; do
    if ! has_token "$line" "$t"; then
      add="${add:+$add }$t"
    elif ! has_exact "$line" "$t"; then   # key=value present with another value: kept as it is
      say "cmdline.txt: kept the existing ${t%%=*}= value."
    fi
  done
  if [ -z "$add" ]; then say "cmdline.txt: quiet boot already set."; return 0; fi
  backup_once "$CMDLINE" cmdline.txt
  # recorded first (root only), so --remove knows exactly which tokens are ours even if the write below is cut short
  for t in $add; do grep -qxF "$t" "$STATE/cmdline.added" 2>/dev/null || printf '%s\n' "$t" >> "$STATE/cmdline.added"; done
  cmdline_write "$(add_tokens "$line" "$add")"
  say "cmdline.txt: added $add"
}

# --remove: take out one copy of each token this script added (from the kernel part), keep everything else.
cmdline_remove() {
  [ -f "$CMDLINE" ] || return 0
  if [ ! -s "$STATE/cmdline.added" ]; then say "cmdline.txt: nothing to undo."; return 0; fi
  local line out="" t taken="" dd=0
  line="$(cmdline_read "$CMDLINE")"
  for t in $line; do
    [ "$t" = "--" ] && dd=1
    if [ "$dd" = 0 ] && is_in "$TOKENS" "$t" && grep -qxF -- "$t" "$STATE/cmdline.added" && ! is_in "$taken" "$t"; then
      taken="${taken:+$taken }$t"
    else
      out="${out:+$out }$t"
    fi
  done
  if [ -n "$taken" ]; then
    cmdline_write "$out"
    say "cmdline.txt: took out $taken, the other tokens are kept."
  else
    say "cmdline.txt: nothing to undo."
  fi
  rm -f "$STATE/cmdline.added"
}

is_in() { local t; for t in $1; do [ "$t" = "$2" ] && return 0; done; return 1; } # words word

# ---- 3. logo and Plymouth theme --------------------------------------------------------------------------------------

saved_rotation() { # the app's display_rotation from config.json, empty when missing or invalid (the app then uses 0)
  [ -r "$DATA/config.json" ] || return 0
  "$PY" -c 'import json,sys
try:
    v = json.load(open(sys.argv[1], encoding="utf-8")).get("display_rotation")
except Exception:
    v = None
print(v if type(v) is int and v in (0, 90, 180, 270) else "")' "$DATA/config.json" 2>/dev/null || true
}

pick_logo() { # --logo, the uploaded logo (server.py logo_path: png, then svg), the neutral default logo
  if [ -n "$LOGO" ]; then printf '%s' "$LOGO"; return 0; fi
  local f
  for f in "$DATA/logo.png" "$DATA/logo.svg" "$DEFAULT_LOGO"; do
    [ -f "$f" ] && { printf '%s' "$f"; return 0; }
  done
  die "no logo found (looked for $DATA/logo.png, $DATA/logo.svg, $DEFAULT_LOGO)"
}

have_pil() { "$PY" -c 'import PIL.Image' >/dev/null 2>&1; }
magick_cmd() { command -v magick || command -v convert || true; }

image_tool() {
  case "${SPLASH_IMAGE_TOOL:-}" in pil|magick) printf '%s' "$SPLASH_IMAGE_TOOL"; return 0 ;; esac
  if have_pil; then printf pil; return 0; fi
  if [ -n "$(magick_cmd)" ]; then printf magick; return 0; fi
  say "Installing python3-pil to turn the logo ..." >&2
  apt-get install -y python3-pil >/dev/null 2>&1 || die "neither Pillow nor ImageMagick found: sudo apt install python3-pil"
  have_pil || die "python3-pil installed but $PY cannot import it"
  printf pil
}

# An SVG logo becomes a PNG first (rsvg-convert from librsvg2-bin, else ImageMagick). Prints the PNG path or nothing.
svg_to_png() { # svg out
  command -v rsvg-convert >/dev/null 2>&1 || apt-get install -y librsvg2-bin >/dev/null 2>&1 || true
  if command -v rsvg-convert >/dev/null 2>&1 && rsvg-convert -w 1024 -a -o "$2" "$1" 2>/dev/null; then printf '%s' "$2"; return 0; fi
  local m; m="$(magick_cmd)"
  if [ -n "$m" ] && "$m" -background none "$1" -resize '1024x1024>' "PNG32:$2" 2>/dev/null; then printf '%s' "$2"; fi
}

# SRC (png) turned DEG degrees counter-clockwise, at most 1024 px, as an RGBA PNG at DST.
turn_logo() { # tool src dst deg_ccw
  local tool="$1"; shift
  if [ "$tool" = pil ]; then
    "$PY" - "$1" "$2" "$3" <<'PY'
import sys
from PIL import Image
src, dst, deg = sys.argv[1], sys.argv[2], int(sys.argv[3]) % 360
im = Image.open(src).convert("RGBA")
im.thumbnail((1024, 1024))
T = getattr(Image, "Transpose", Image)          # Pillow >= 9.1, else the old constants
turn = {90: T.ROTATE_90, 180: T.ROTATE_180, 270: T.ROTATE_270}  # all counter-clockwise
if deg:
    im = im.transpose(turn[deg])
im.save(dst, "PNG")
PY
  else
    # ImageMagick turns clockwise
    # (no time stamps in the PNG: an unchanged logo must give the same file, else every run rebuilds the initramfs)
    "$(magick_cmd)" "$1" -background none -resize '1024x1024>' -rotate "$(( (360 - $3) % 360 ))" -strip \
      -define png:exclude-chunks=date,time "PNG32:$2"
  fi
}

ensure_font() { # 0 = FONT is there, 1 = not (after one try to install fonts-dejavu-core)
  [ -f "$FONT" ] && return 0
  say "Installing fonts-dejavu-core for the loading text ..." >&2
  apt-get install -y fonts-dejavu-core >/dev/null 2>&1 || true
  [ -f "$FONT" ]
}

# The three loading pictures loading-1.png .. loading-3.png in DIR: TEXT plus 1, 2, 3 dots, light grey on transparent,
# all the same size (the box is as wide as the text with three dots and the words stay left in it, so nothing jumps),
# turned DEG degrees counter-clockwise exactly like the logo.
turn_text() { # tool text dir deg_ccw
  if [ "$1" = pil ]; then
    "$PY" - "$2" "$3" "$4" "$FONT" "$TEXT_PX" <<'PY'
import sys
from PIL import Image, ImageDraw, ImageFont
text, out, deg, font, px = sys.argv[1], sys.argv[2], int(sys.argv[3]) % 360, sys.argv[4], int(sys.argv[5])
f = ImageFont.truetype(font, px)
asc, desc = f.getmetrics()
w, h = int(f.getbbox(text + "...")[2]) + 4, asc + desc + 4
T = getattr(Image, "Transpose", Image)
turn = {90: T.ROTATE_90, 180: T.ROTATE_180, 270: T.ROTATE_270}  # all counter-clockwise
for k in (1, 2, 3):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((2, 2), text + "." * k, font=f, fill=(230, 230, 230, 255))
    if deg:
        im = im.transpose(turn[deg])
    im.save(out + "/loading-%d.png" % k, "PNG")
PY
  else
    local m size k dots=""
    m="$(magick_cmd)"
    size="$("$m" -background none -font "$FONT" -pointsize "$TEXT_PX" "label:$2..." -format '%wx%h' info:)" || return 1
    for k in 1 2 3; do
      dots="$dots."
      # ImageMagick turns clockwise; no time stamps, so an unchanged text gives the same file
      "$m" -background none -fill '#e6e6e6' -font "$FONT" -pointsize "$TEXT_PX" "label:$2$dots" \
        -gravity NorthWest -extent "$size" -bordercolor none -border 2 -rotate "$(( (360 - $4) % 360 ))" -strip \
        -define png:exclude-chunks=date,time "PNG32:$3/loading-$k.png" || return 1
    done
  fi
}

# Where the text goes, as a direction away from the logo's centre in the TURNED picture (the framebuffer). Under the logo
# in landscape is down; turning the picture DEG degrees counter-clockwise turns that to: 0 down, 90 right, 180 up, 270 left.
# Prints "DX DY AXIS": the unit direction and the size (Height or Width) of a picture along it.
text_direction() { # deg_ccw
  case "$1" in
    0) printf '%s' '0 1 Height' ;;
    90) printf '%s' '1 0 Width' ;;
    180) printf '%s' '0 -1 Height' ;;
    270) printf '%s' '-1 0 Width' ;;
  esac
}

write_theme() { # logo.png (and loading-1..3.png when $3 is set) already in a temp folder $1; $2 is the turn in degrees
  cat > "$1/$THEME.plymouth" <<EOF
[Plymouth Theme]
Name=StadionUhr
Description=Club logo on black, turned for the panel (deploy/splash.sh)
ModuleName=script

[script]
ImageDir=$THEME_REL
ScriptFile=$THEME_REL/$THEME.script
EOF
  cat > "$1/$THEME.script" <<'EOF'
Window.SetBackgroundTopColor(0, 0, 0);
Window.SetBackgroundBottomColor(0, 0, 0);
logo = Image("logo.png");
side = Math.Min(Window.GetWidth(), Window.GetHeight());
f = side * 0.6 / Math.Max(logo.GetWidth(), logo.GetHeight());
if (f < 1) {
  logo = logo.Scale(Math.Int(logo.GetWidth() * f), Math.Int(logo.GetHeight() * f));
}
sprite = Sprite(logo);
sprite.SetX(Window.GetX() + Window.GetWidth() / 2 - logo.GetWidth() / 2);
sprite.SetY(Window.GetY() + Window.GetHeight() / 2 - logo.GetHeight() / 2);
EOF
  [ -n "$3" ] || return 0
  local dx dy axis
  read -r dx dy axis <<< "$(text_direction "$2")"
  cat >> "$1/$THEME.script" <<EOF
frames[0] = Image("loading-1.png");
frames[1] = Image("loading-2.png");
frames[2] = Image("loading-3.png");
loading = Sprite(frames[0]);
dist = logo.Get$axis() / 2 + $TEXT_GAP + frames[0].Get$axis() / 2;
loading.SetX(Window.GetX() + Window.GetWidth() / 2 + ($dx) * dist - frames[0].GetWidth() / 2);
loading.SetY(Window.GetY() + Window.GetHeight() / 2 + ($dy) * dist - frames[0].GetHeight() / 2);
tick = 0;
shown = 0;
fun refresh() {
  global.tick = global.tick + 1;
  if (global.tick >= 75) {
    global.tick = 0;
  }
  n = Math.Int(global.tick / 25);
  if (n != global.shown) {
    global.loading.SetImage(global.frames[n]);
    global.shown = n;
  }
}
Plymouth.SetRefreshFunction(refresh);
EOF
}

# The same logo for the kiosk loading page (issue #69): deploy/kiosk.sh puts loading.html and the logo into
# ~/.local/share/stadionuhr/kiosk of the kiosk user (the one with ~/.config/stadionuhr/no-desktop). Every such page
# found gets the logo used here, through deploy/kiosk/kiosk-logo.py run AS THAT USER (root never writes into a home;
# the bytes come on stdin). Best effort: a failure is reported and changes nothing else.
kiosk_logo_refresh() { # logo file (png; an svg logo arrives here already converted)
  local helper="$REPO/deploy/kiosk/kiosk-logo.py" marker home dir owner markers
  [ -f "$helper" ] || return 0
  set +f
  markers=("${SPLASH_HOMES:-$D/home}"/*/.config/stadionuhr/no-desktop)
  set -f
  for marker in "${markers[@]}"; do
    [ -e "$marker" ] || continue
    home="${marker%/.config/stadionuhr/no-desktop}"
    dir="$home/.local/share/stadionuhr/kiosk"
    [ -f "$dir/loading.html" ] || continue
    if [ "$(id -u)" = 0 ] && [ -z "$D" ]; then
      owner="$(stat -c %U "$home" 2>/dev/null || true)"
      [ -n "$owner" ] && [ "$owner" != root ] || { say "Kiosk loading page in $home: owner unknown, logo not copied."; continue; }
      # shellcheck disable=SC2094  # the logo is only read (stdin); the helper writes into the page folder
      runuser -u "$owner" -- env KIOSK_FONT="$FONT" "$PY" "$helper" "$dir" "$1" < "$1" \
        || say "Warning: kiosk loading page logo in $dir not refreshed."
    else
      # shellcheck disable=SC2094  # same: stdin only
      KIOSK_FONT="$FONT" "$PY" "$helper" "$dir" "$1" < "$1" || say "Warning: kiosk loading page logo in $dir not refreshed."
    fi
  done
}

uses_initramfs() { # Pi OS loads one when config.txt has auto_initramfs=1 or an initramfs line
  [ -f "$CONFIG" ] && grep -qE '^[[:space:]]*(auto_initramfs=1|initramfs[[:space:]])' "$CONFIG"
}

# The initramfs the firmware loads for this kernel (Pi OS copies it to the boot partition), else Debian's initrd.img.
initramfs_file() {
  local k f=""
  k="$(kernel_version)"
  case "$k" in *-2712) f=initramfs_2712 ;; *-v8) f=initramfs8 ;; *-v7l) f=initramfs7l ;; *-v7) f=initramfs7 ;; esac
  if [ -n "$f" ] && [ -f "$BOOT/$f" ]; then printf '%s' "$BOOT/$f"
  elif [ -f "$D/boot/initrd.img-$k" ]; then printf '%s' "$D/boot/initrd.img-$k"
  fi
}

# After a rebuild: are the theme NAME and the display modules of our block (vc4 first of all) really in the initramfs
# the firmware loads? 0 = yes or not checkable, 1 = something is missing.
check_initramfs() { # name
  local f list rc=0 want have m missing=""
  command -v lsinitramfs >/dev/null 2>&1 || { say "lsinitramfs not found: the initramfs was not checked."; return 0; }
  f="$(initramfs_file)"
  [ -n "$f" ] || { say "No initramfs found for kernel $(kernel_version): not checked."; return 0; }
  list="$(lsinitramfs "$f" 2>/dev/null || true)"
  case "$list" in
    *"plymouth/themes/$1/$1.plymouth"*) say "initramfs $f: theme $1 is in it." ;;
    *plymouth*) say "ERROR: initramfs $f has Plymouth but not the theme $1. Run sudo ./deploy/splash.sh again."
                rc=1 ;;
    *) say "initramfs $f has no Plymouth: the splash starts from the root file system, the theme there is enough." ;;
  esac
  want="$(listed_modules | tr '\n' ' ')"
  want="${want% }"
  if [ -n "$want" ] && [ -n "$list" ]; then
    have="$(printf '%s\n' "$list" | ko_names)"
    for m in $want; do is_in "$have" "$m" || missing="${missing:+$missing }$m"; done
    if [ -n "$missing" ]; then
      say "ERROR: initramfs $f lacks the display modules $missing (listed in $INITRAMFS_MODULES): the panel still comes" \
          "up late and the splash shows twice. Look at: lsinitramfs $f | grep -E 'vc4|waveshare'; then run sudo ./deploy/splash.sh again."
      rc=1
    else
      say "initramfs $f: display driver in it ($want)."
    fi
  fi
  return "$rc"
}

# Make NAME the Plymouth theme; with an initramfs also rebuild it (Plymouth may start from there). A marker stays until
# the rebuild worked and the theme is in it, so the next run rebuilds again instead of saying "up to date".
set_theme() { # name; 0 = done, 1 = failed (the caller reports it, the other steps still run)
  if uses_initramfs && command -v update-initramfs >/dev/null 2>&1; then
    state_dir
    : > "$STATE/initramfs.pending"
    say "Plymouth theme $1, rebuilding the initramfs (takes a minute) ..."
    if ! plymouth-set-default-theme -R "$1"; then
      say "ERROR: plymouth-set-default-theme -R $1 failed. Run sudo update-initramfs -u, read its output, then run this script again."
      return 1
    fi
    check_initramfs "$1" || return 1
    rm -f "$STATE/initramfs.pending"
  else
    plymouth-set-default-theme "$1" || { say "ERROR: plymouth-set-default-theme $1 failed."; return 1; }
  fi
}

theme_install() {
  if ! command -v plymouth-set-default-theme >/dev/null 2>&1; then
    say "Installing plymouth ..."
    apt-get install -y plymouth >/dev/null || die "plymouth could not be installed"
  fi
  plymouthd_install   # before the rebuild below: the initramfs gets a copy of plymouthd.conf
  local m found=0
  set +f
  for m in "$D"/usr/lib/*/plymouth/script.so "$D"/usr/lib/plymouth/script.so; do [ -f "$m" ] && found=1; done
  set -f
  [ "$found" = 1 ] || say "Warning: Plymouth's script module (script.so) not found: the theme may fall back to text."
  local logo rot deg tmp src tool
  logo="$(pick_logo)"; [ -r "$logo" ] || die "logo $logo not readable"
  rot="$ROTATE"
  if [ -z "$rot" ]; then
    rot="$(saved_rotation)"
    if [ -z "$rot" ]; then
      rot=0
      say "No panel rotation saved in the app (or not valid): using 0 like the app. Set Admin > Bildschirm drehen first," \
          "then run splash.sh again, or pass --rotate."
    fi
  fi
  local sense="$SENSE"
  [ -n "$sense" ] || sense="$(cat "$STATE/sense" 2>/dev/null || true)"
  case "$sense" in cw) deg=$(( (360 - rot) % 360 )) ;; *) sense=ccw; deg="$rot" ;; esac
  tool="$(image_tool)"
  tmp="$WORK"
  src="$logo"
  case "$logo" in
    *.svg|*.SVG) src="$(svg_to_png "$logo" "$tmp/src.png")"
                 if [ -z "$src" ]; then say "SVG logo $logo could not be converted: using $DEFAULT_LOGO."; src="$DEFAULT_LOGO"; fi ;;
  esac
  turn_logo "$tool" "$src" "$tmp/logo.png" "$deg" || die "could not turn the logo $src"
  [ -s "$tmp/logo.png" ] || die "turning the logo gave no picture"
  kiosk_logo_refresh "$src"   # the kiosk loading page gets the same (unturned) logo
  local label="" text_note="no loading text" k
  if [ "$NOTEXT" = 1 ]; then :
  elif [ -n "$TEXT" ]; then label="$TEXT"
  elif [ -e "$STATE/notext" ]; then :
  else label="$(cat "$STATE/text" 2>/dev/null || true)"; [ -n "$label" ] && text_ok "$label" || label="$DEFAULT_TEXT"
  fi
  if [ -n "$label" ]; then
    if ensure_font && turn_text "$tool" "$label" "$tmp" "$deg"; then
      for k in 1 2 3; do [ -s "$tmp/loading-$k.png" ] || label=""; done
      [ -z "$label" ] || text_note="loading text \"$label\""
    else
      say "Warning: no loading text (font $FONT missing or the text could not be drawn): the logo alone is shown."
      label=""
      rm -f "$tmp"/loading-?.png
    fi
  fi
  write_theme "$tmp" "$deg" "$label"
  local changed=0 f files=("$THEME.plymouth" "$THEME.script" logo.png)
  [ -z "$label" ] || files+=(loading-1.png loading-2.png loading-3.png)
  for f in "${files[@]}"; do cmp -s "$tmp/$f" "$THEME_DIR/$f" || changed=1; done
  for f in loading-1.png loading-2.png loading-3.png; do   # pictures of an earlier run that are no longer wanted
    if [ -z "$label" ] && [ -e "$THEME_DIR/$f" ]; then changed=1; rm -f "$THEME_DIR/$f"; fi
  done
  mkdir -p "$THEME_DIR"
  for f in "${files[@]}"; do cp "$tmp/$f" "$THEME_DIR/"; chmod 644 "$THEME_DIR/$f"; done
  local current; current="$(plymouth-set-default-theme 2>/dev/null || true)"
  state_dir
  if [ -n "$SENSE" ]; then printf '%s\n' "$SENSE" > "$STATE/sense"; fi
  if [ "$NOTEXT" = 1 ]; then : > "$STATE/notext"; elif [ -n "$TEXT" ]; then printf '%s\n' "$TEXT" > "$STATE/text"; rm -f "$STATE/notext"; fi
  if [ ! -s "$STATE/plymouth.theme" ] && [ "$current" != "$THEME" ]; then printf '%s\n' "${current:-pix}" > "$STATE/plymouth.theme"; fi
  if [ "$changed" = 1 ] || [ "$current" != "$THEME" ] || [ -e "$STATE/initramfs.pending" ]; then
    if ! set_theme "$THEME"; then THEME_FAILED=1; return 0; fi
    say "Plymouth: theme $THEME, logo $logo turned $deg degrees counter-clockwise (panel rotation $rot, sense $sense, $text_note)."
  else
    say "Plymouth: theme $THEME already up to date (logo $logo, panel rotation $rot, sense $sense, $text_note)."
  fi
}

theme_remove() {
  local prev current
  prev="$(cat "$STATE/plymouth.theme" 2>/dev/null || true)"
  if ! command -v plymouth-set-default-theme >/dev/null 2>&1; then
    # plymouth uninstalled: no theme to reset; a pending initramfs rebuild (our module lines are gone) is done directly
    if [ -e "$STATE/initramfs.pending" ] && command -v update-initramfs >/dev/null 2>&1; then
      update-initramfs -u || say "Warning: update-initramfs -u failed; run it again by hand."
    fi
    say "Plymouth is not installed: no boot theme to reset."
  else
    current="$(plymouth-set-default-theme 2>/dev/null || true)"
    if [ "$current" = "$THEME" ]; then
      if ! set_theme "${prev:-pix}"; then THEME_FAILED=1; return 0; fi
      say "Plymouth: theme ${prev:-pix} again."
    elif [ -e "$STATE/initramfs.pending" ]; then
      # a theme the user chose since stays; only the initramfs is rebuilt (without our module lines)
      if ! set_theme "${current:-pix}"; then THEME_FAILED=1; return 0; fi
      say "Plymouth: initramfs rebuilt, theme ${current:-pix} kept."
    fi
  fi
  if [ -d "$THEME_DIR" ]; then rm -rf "$THEME_DIR"; say "Plymouth: theme $THEME deleted."; fi
  rm -f "$STATE/plymouth.theme" "$STATE/sense" "$STATE/text" "$STATE/notext" "$STATE/initramfs.pending"
}

# ---- 4. desktop and taskbar before Chromium --------------------------------------------------------------------------

guard_lines() { # the system autostart with the desktop and taskbar lines skipped for the kiosk user
  awk -v g="$GUARD" -v tag="$GUARD_TAG" '
    /^[[:space:]]*#/ || index($0, g) { print; next }
    /wf-panel-pi/ || /pcmanfm-pi/ || (/pcmanfm/ && /--desktop/) { print g $0 tag; next }
    { print }' "$AUTOSTART"
}

unguard_lines() {
  awk -v g="$GUARD" -v tag="$GUARD_TAG" '
    index($0, g) == 1 { $0 = substr($0, length(g) + 1); n = length($0) - length(tag)
                        if (n >= 0 && substr($0, n + 1) == tag) $0 = substr($0, 1, n) }
    { print }' "$AUTOSTART"
}

desktop_install() {
  if [ ! -f "$AUTOSTART" ]; then say "No $AUTOSTART (not labwc): desktop and taskbar left as they are."; return 0; fi
  local new; new="$(guard_lines)"
  if [ "$new" = "$(cat "$AUTOSTART")" ]; then
    say "labwc autostart: desktop and taskbar already skipped for the kiosk user."
  else
    backup_once "$AUTOSTART" labwc-autostart
    printf '%s\n' "$new" | write_atomic "$AUTOSTART"
    say "labwc autostart: no Pi wallpaper and no taskbar for a user with ~/.config/stadionuhr/no-desktop (deploy/kiosk.sh)."
  fi
  local home=""
  if [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != root ]; then home="$(getent passwd "$SUDO_USER" 2>/dev/null | cut -d: -f6 || true)"; fi
  if [ -n "$home" ] && [ ! -e "$home/.config/stadionuhr/no-desktop" ]; then
    say "Note: run ./deploy/kiosk.sh once more as $SUDO_USER, it marks that user's desktop as kiosk-only."
  fi
}

desktop_remove() {
  [ -f "$AUTOSTART" ] || return 0
  if grep -qF "$GUARD" "$AUTOSTART"; then
    unguard_lines | write_atomic "$AUTOSTART"
    say "labwc autostart: desktop and taskbar lines back to their own text, the rest of the file is kept."
  else
    say "labwc autostart: nothing to undo."
  fi
}

# ---- 5. display driver in the initramfs, 6. Plymouth's device timeout -----------------------------------------------

kernel_version() { printf '%s' "${SPLASH_KERNEL:-$(uname -r)}"; }

# FILE without the managed block (no section handling: for the modules file and plymouthd.conf).
strip_plain() { # file
  awk -v b="$BEGIN" -v e="$END" '$0 == b { skip = 1; next } skip { if ($0 == e) skip = 0; next } { print }' "$1"
}

# Module names (dashes as underscores) of the .ko files in a list of paths on stdin (modules.dep, lsinitramfs).
ko_names() {
  awk -F: '{ n = $1; sub(/.*\//, "", n) } n ~ /\.ko(\.[a-z0-9]+)?$/ { sub(/\.ko(\..*)?$/, "", n); gsub(/-/, "_", n); print n }'
}

# The DISPLAY_MODULES this kernel has as loadable modules (modules.dep), in that order. Built-in ones need no entry.
display_modules() {
  local dep have m out=""
  dep="$D/lib/modules/$(kernel_version)/modules.dep"
  [ -r "$dep" ] || return 0
  have="$(ko_names < "$dep")"
  for m in $DISPLAY_MODULES; do is_in "$have" "$m" && out="${out:+$out }$m"; done
  printf '%s' "$out"
}

# The modules in our block of the initramfs modules file (what the rebuild check looks for).
listed_modules() {
  [ -f "$INITRAMFS_MODULES" ] || return 0
  awk -v b="$BEGIN" -v e="$END" '$0 == e { s = 0 } s && $1 !~ /^#/ && NF { print $1 } $0 == b { s = 1 }' "$INITRAMFS_MODULES"
}

# A changed modules file or plymouthd.conf (the plymouth hook copies it) only counts after a rebuild: the theme step
# rebuilds while this marker is there, and drops it once the rebuild and the check worked.
mark_rebuild() {
  if uses_initramfs && command -v update-initramfs >/dev/null 2>&1; then state_dir; : > "$STATE/initramfs.pending"; fi
}

modules_install() {
  local f="$INITRAMFS_MODULES" mods add="" m base new
  if ! uses_initramfs; then say "initramfs modules: this Pi boots without an initramfs (config.txt): nothing to add."; return 0; fi
  if [ ! -d "${f%/*}" ]; then say "initramfs modules: no ${f%/*} (initramfs-tools): nothing added."; return 0; fi
  if [ -f "$f" ] && ! block_ok "$f"; then
    say "WARNING: the stadionuhr splash block in $f is damaged (a marker line is missing or doubled): not touched. Fix it by hand, then run again."
    return 0
  fi
  mods="$(display_modules)"
  if [ -z "$mods" ]; then
    say "initramfs modules: none of $DISPLAY_MODULES found for kernel $(kernel_version): not changed."
    return 0
  fi
  base="$( if [ -f "$f" ]; then strip_plain "$f"; fi )"
  for m in $mods; do   # a module already listed by someone else is not listed twice
    printf '%s\n' "$base" | awk -v m="$m" '$1 == m { found = 1 } END { exit !found }' || add="${add:+$add }$m"
  done
  if [ -n "$add" ]; then
    new="$( if [ -n "$base" ]; then printf '%s\n' "$base"; fi; printf '%s\n' "$BEGIN"; for m in $add; do printf '%s\n' "$m"; done; printf '%s' "$END")"
  else
    new="$base"
  fi
  if [ -f "$f" ] && [ "$new" = "$(cat "$f")" ]; then say "initramfs modules: display driver already listed ($mods)."; return 0; fi
  backup_once "$f" initramfs-modules
  [ -f "$f" ] || : > "$STATE/initramfs-modules.created"
  printf '%s\n' "$new" | write_atomic "$f"
  mark_rebuild
  say "initramfs modules: ${add:-nothing of ours, all already listed} (managed block in $f); the initramfs is rebuilt."
}

modules_remove() {
  local f="$INITRAMFS_MODULES"
  [ -f "$f" ] || return 0
  if ! block_ok "$f"; then
    say "WARNING: the stadionuhr splash block in $f is damaged (a marker line is missing or doubled): not touched. Remove it by hand."
  elif grep -qxF "$BEGIN" "$f"; then
    if [ -e "$STATE/initramfs-modules.created" ] && [ -z "$(strip_plain "$f" | tr -d '[:space:]')" ]; then
      rm -f "$f"
    else
      strip_plain "$f" | write_atomic "$f"
    fi
    mark_rebuild
    say "initramfs modules: managed block removed, the rest of the file is kept."
  fi
  rm -f "$STATE/initramfs-modules.created"
}

# plymouthd.conf with our block at the end of the [Daemon] section: plymouth-set-default-theme puts Theme= right after
# the [Daemon] line, so the block always stays below it and a rerun finds the same file. No [Daemon] yet: one is added.
plymouthd_wanted() { # stdin: the file without our block
  awk -v b="$BEGIN" -v e="$END" -v t="DeviceTimeout=$DEVICE_TIMEOUT" '
    function blk() { print b; print t; print e; done = 1 }
    !done && insec && /^[[:space:]]*\[/ { blk() }
    { print }
    !done && /^\[Daemon\]/ { insec = 1 }
    END { if (!done) { if (!insec) print "[Daemon]"; blk() } }'
}

plymouthd_install() {
  local f="$PLYMOUTHD_CONF" base new kept=0
  if [ ! -d "${f%/*}" ]; then say "plymouthd.conf: no ${f%/*}: DeviceTimeout not set."; return 0; fi
  if [ -f "$f" ] && ! block_ok "$f"; then
    say "WARNING: the stadionuhr splash block in $f is damaged (a marker line is missing or doubled): not touched. Fix it by hand, then run again."
    return 0
  fi
  base="$( if [ -f "$f" ]; then strip_plain "$f"; fi )"
  if printf '%s\n' "$base" | grep -qE '^[[:space:]]*DeviceTimeout[[:space:]]*='; then
    new="$base" kept=1   # set by someone else: kept as it is, ours not added
    say "plymouthd.conf: kept the existing DeviceTimeout."
  elif [ -n "$base" ]; then
    new="$(printf '%s\n' "$base" | plymouthd_wanted)"
  else
    new="$(plymouthd_wanted < /dev/null)"
  fi
  if [ -f "$f" ] && [ "$new" = "$(cat "$f")" ]; then
    [ "$kept" = 1 ] || say "plymouthd.conf: DeviceTimeout already set."
    return 0
  fi
  backup_once "$f" plymouthd.conf
  printf '%s\n' "$new" | write_atomic "$f"
  mark_rebuild
  if [ "$kept" = 0 ]; then
    say "plymouthd.conf: DeviceTimeout=$DEVICE_TIMEOUT (managed block in [Daemon]): Plymouth waits for the panel's DRM device."
  fi
}

plymouthd_remove() {
  local f="$PLYMOUTHD_CONF"
  [ -f "$f" ] || return 0
  if ! block_ok "$f"; then
    say "WARNING: the stadionuhr splash block in $f is damaged (a marker line is missing or doubled): not touched. Remove it by hand."
  elif grep -qxF "$BEGIN" "$f"; then
    strip_plain "$f" | write_atomic "$f"
    mark_rebuild
    say "plymouthd.conf: managed block removed, the rest of the file is kept."
  fi
}

# ---- main ----------------------------------------------------------------------------------------------------------

LOGO="" ROTATE="" SENSE="" TEXT="" NOTEXT=0 MODE=install
while [ $# -gt 0 ]; do
  case "$1" in
    --logo) [ $# -ge 2 ] || die "--logo needs a file"; LOGO="$2"; shift 2 ;;
    --rotate) [ $# -ge 2 ] || die "--rotate needs 0, 90, 180 or 270"; ROTATE="$2"; shift 2 ;;
    --sense) [ $# -ge 2 ] || die "--sense needs ccw or cw"; SENSE="$2"; shift 2 ;;
    --text) [ $# -ge 2 ] && [ -n "$2" ] || die "--text needs the words (--no-text turns the text off)"; TEXT="$2"; shift 2 ;;
    --no-text) NOTEXT=1; shift ;;
    --remove) MODE=remove; shift ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) die "unknown argument $1 (see --help)" ;;
  esac
done
case "$ROTATE" in ""|0|90|180|270) ;; *) die "--rotate must be 0, 90, 180 or 270" ;; esac
case "$SENSE" in ""|ccw|cw) ;; *) die "--sense must be ccw or cw" ;; esac
[ -z "$LOGO" ] || [ -f "$LOGO" ] || die "logo $LOGO not found"
[ "$NOTEXT" = 0 ] || [ -z "$TEXT" ] || die "--text and --no-text exclude each other"
# The text is drawn into a picture (never into the .script or a shell line); this keeps ImageMagick's "@file" and
# escape syntax out and keeps it on screen (24 characters at 44 px fit the 1280 px landscape width).
text_ok() { # text
  case "$1" in *[[:cntrl:]]*|*%*|*\\*|@*) return 1 ;; esac
  [ "${#1}" -le 24 ]
}
[ -z "$TEXT" ] || text_ok "$TEXT" || die "--text: at most 24 characters, no control characters, % or backslash, not starting with @"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# Plymouth last: a failed theme or initramfs step never skips the others; it is reported and the exit code is 1.
THEME_FAILED=0
if [ "$MODE" = remove ]; then
  config_remove
  cmdline_remove
  desktop_remove
  modules_remove
  plymouthd_remove
  theme_remove
  rm -f "$STATE/installed" "$SETUP_MARKER"
  if [ "$THEME_FAILED" = 1 ]; then
    say "Boot splash removed except the Plymouth theme (see the ERROR above): fix that, then run --remove again."
    exit 1
  fi
  for f in config.txt cmdline.txt labwc-autostart initramfs-modules plymouthd.conf; do
    if [ -e "$STATE/$f.orig" ]; then say "Copy from before the first install kept for recovery by hand: $STATE/$f.orig"; fi
  done
  rmdir "$STATE" 2>/dev/null || true
  say "Boot splash removed. Reboot to see the Raspberry Pi splash again: sudo reboot"
else
  state_dir
  if [ ! -e "$STATE/installed" ]; then    # a new install: fresh recovery copies
    rm -f "$STATE/config.txt.orig" "$STATE/cmdline.txt.orig" "$STATE/labwc-autostart.orig" \
          "$STATE/initramfs-modules.orig" "$STATE/plymouthd.conf.orig"
    : > "$STATE/installed"
  fi
  config_install
  cmdline_install
  desktop_install
  modules_install
  theme_install
  if [ "$THEME_FAILED" = 1 ]; then
    say "Boot splash installed EXCEPT the Plymouth theme (see the ERROR above). Run sudo ./deploy/splash.sh again."
    exit 1
  fi
  if mkdir -p "$DATA" 2>/dev/null && cp "$REPO/deploy/splash.version" "$SETUP_MARKER" 2>/dev/null && chmod 644 "$SETUP_MARKER"; then :; else
    say "Could not write $SETUP_MARKER: Admin > System may keep saying that the splash setup is old."
  fi
  say "Boot splash installed. Reboot to see it: sudo reboot"
fi
