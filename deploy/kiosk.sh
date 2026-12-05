#!/usr/bin/env bash
# Boot the Raspberry Pi straight into the StadionUhr touch panel (Chromium kiosk).
# For Raspberry Pi OS Trixie or Bookworm with labwc (default) or wayfire. Run once as the desktop user, no sudo needed
# except for the package install, raspi-config and the Chromium policy (all best effort). Safe to run again: it replaces its own block, nothing piles up.
#
#   ./deploy/kiosk.sh            install
#   ./deploy/kiosk.sh --remove   take the kiosk autostart out again (one limit: the browser theme stays named in the
#                                Chromium profile's Preferences, "extensions.theme", pointing at the deleted folder; that file
#                                is Chromium's own and is not edited. Chromium then falls back to its default theme. To clear it:
#                                chrome://settings/appearance, "Reset to default")
#
# Start sequence (issue #69), from the labwc autostart: the launcher turns the panel to the saved rotation itself
# (wlr-randr, from the app's config.json, before anything is drawn), shows the logo wallpaper with swaybg, then starts
# Chromium at once (the loading page is black from its first line) on a local loading page (deploy/kiosk/loading.html, copied to
# ~/.local/share/stadionuhr/kiosk/ with the club logo): black, logo, "Wird geladen" with animated dots, like the Plymouth
# splash of deploy/splash.sh. The page asks the server every 500 ms and opens the panel as soon as it answers; after
# 90 s it shows a hint and keeps asking. Faster boot: deploy/fast-boot.sh (opt-in, separate).
#
# Gaps seen on the Pi after #69 (issue #101, docs/INSTALL.md#6-kiosk-the-panel-at-boot):
#   * labwc shows its pointer from its first frame (labwc cursor_init), long before Chromium and the panel's own
#     `cursor: none` exist, and the pointer jumped when the launcher turned the panel. Now labwc loads an invisible
#     cursor theme (deploy/kiosk/kiosk-cursor.py, ~/.icons/stadionuhr-none) through XCURSOR_THEME in a managed block of
#     ~/.config/labwc/environment, which labwc reads before it draws anything.
#   * Chromium maps its window before its first renderer frame and fills it with the browser theme's page background,
#     white by default (--force-dark-mode does not change it). Now the launcher loads a black browser theme
#     (deploy/kiosk/theme, --load-extension). Installing a theme in a visible window shows an "Undo" bar, so the
#     launcher installs it once with a headless Chromium first and passes --load-extension only when the profile
#     already has it (otherwise Chromium starts as before, white first frame but never the bar).
#   * Every step logs to the journal with its uptime (journalctl -b -t stadionuhr-kiosk) for the boot check list.
#
# The backend itself is the systemd service from deploy/install.sh. Use another port with URL=...
# KIOSK_DESTDIR (tests): stands in for / for the Chromium policy file, which is then written without sudo.
# KIOSK_PYTHON, KIOSK_RSVG (tests): the python3 and the rsvg-convert that the dependency check asks about.
# KIOSK_DATA_DIR (tests): the app's data folder (default: data/ in this repository, like the service).
# Setup version (issue #168): the in-app update never runs this script, so when it finishes it writes deploy/kiosk.version (the
# number in the release) to $DATA_DIR/setup-kiosk.version; Admin > System tells when that is older than the release's.
set -euo pipefail

URL="${URL:-http://localhost:8080/panel}"
# The kiosk opens the panel with ?kiosk=1: the panel hides the mouse pointer then (no unclutter under labwc/Wayland).
# (before a #fragment, so the parameter never ends up in the hash route)
URL_BASE="${URL%%#*}"; URL_FRAG=""; [ "$URL_BASE" = "$URL" ] || URL_FRAG="#${URL#*#}"
case "$URL_BASE" in *\?*) KIOSK_URL="$URL_BASE&kiosk=1$URL_FRAG" ;; *) KIOSK_URL="$URL_BASE?kiosk=1$URL_FRAG" ;; esac
# Chromium managed policy (Debian/Raspberry Pi OS chromium reads /etc/chromium/policies/managed): no translate bar, no
# password prompts (the Autofill* policies are deprecated since Chromium 156 and left out). --disable-features=Translate alone does not hide the bar on current Chromium.
POLICY="${KIOSK_DESTDIR:-}/etc/chromium/policies/managed/stadionuhr-kiosk.json"
POLICY_JSON='{
  "TranslateEnabled": false,
  "PasswordManagerEnabled": false
}'
# Run as root, except below KIOSK_DESTDIR (tests).
as_root() { if [ -n "${KIOSK_DESTDIR:-}" ]; then "$@"; else sudo "$@"; fi; }
LAUNCHER="$HOME/.local/bin/stadionuhr-kiosk"
BEGIN="# >>> stadionuhr kiosk (managed by deploy/kiosk.sh) >>>"
END="# <<< stadionuhr kiosk <<<"

# Replace (or remove, with empty text) the managed block in a file.
set_block() { # file text
  local file="$1" text="$2" tmp
  mkdir -p "$(dirname "$file")"
  touch "$file"
  tmp="$(mktemp)"
  awk -v b="$BEGIN" -v e="$END" '$0==b{skip=1} !skip{print} $0==e{skip=0}' "$file" > "$tmp"
  if [ -n "$text" ]; then
    printf '%s\n%s\n%s\n' "$BEGIN" "$text" "$END" >> "$tmp"
  fi
  cat "$tmp" > "$file"
  rm -f "$tmp"
}

KIOSK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$KIOSK_DIR/.." && pwd)"
DATA_DIR="${KIOSK_DATA_DIR:-$REPO/data}"
SETUP_MARKER="$DATA_DIR/setup-kiosk.version"
CONFIG_JSON="$DATA_DIR/config.json"
DEFAULT_LOGO="$REPO/stadionuhr/web/panel/default-logo.png"
# The loading page and its logo (deploy/splash.sh refreshes the logo here for every kiosk user it finds).
PAGE_DIR="$HOME/.local/share/stadionuhr/kiosk"
LABWC_AUTOSTART="$HOME/.config/labwc/autostart"
RC_XML="$HOME/.config/labwc/rc.xml"
WAYFIRE_INI="$HOME/.config/wayfire.ini"
# Kiosk-only desktop: with this file the system labwc autostart, once deploy/splash.sh guarded it, starts neither the Pi
# wallpaper (pcmanfm) nor the taskbar (wf-panel-pi) for this user, so nothing of the Pi desktop shows before Chromium.
NO_DESKTOP="$HOME/.config/stadionuhr/no-desktop"
# Invisible pointer (issue #101): the theme folder in ~/.icons (searched by wlroots, libwayland-cursor and Xcursor
# whatever XDG_DATA_HOME is) and the labwc environment file that names it.
CURSOR_THEME="stadionuhr-none"
CURSOR_DIR="$HOME/.icons/$CURSOR_THEME"
LABWC_ENV="$HOME/.config/labwc/environment"
# Black browser theme (issue #101), next to the loading page.
THEME_DIR="$PAGE_DIR/theme"

if [ "${1:-}" = "--remove" ]; then
  set_block "$LABWC_AUTOSTART" ""
  [ -f "$WAYFIRE_INI" ] && set_block "$WAYFIRE_INI" ""
  [ -f "$LABWC_ENV" ] && set_block "$LABWC_ENV" ""
  rm -rf "$CURSOR_DIR"
  rmdir "$HOME/.icons" 2>/dev/null || true
  rm -f "$LAUNCHER" "$NO_DESKTOP" "$SETUP_MARKER"
  rm -rf "$PAGE_DIR"
  rmdir "$(dirname "$PAGE_DIR")" 2>/dev/null || true
  if [ -e "$POLICY" ]; then as_root rm -f "$POLICY" || echo "Could not remove $POLICY (no sudo): delete it by hand."; fi
  command -v python3 >/dev/null 2>&1 && python3 "$KIOSK_DIR/kiosk-touch.py" remove "$RC_XML" || true
  echo "Kiosk autostart removed, the normal desktop (wallpaper, taskbar) is back after the next login."
  exit 0
fi

# Chromium is called chromium-browser on older images, chromium on Bookworm.
CHROMIUM="$(command -v chromium-browser || command -v chromium || true)"
if [ -z "$CHROMIUM" ]; then
  sudo apt-get update
  sudo apt-get install -y chromium-browser || sudo apt-get install -y chromium
  CHROMIUM="$(command -v chromium-browser || command -v chromium)"
fi
# Chromium policy, only rewritten when it differs (safe to run again).
# Best effort like the other sudo steps: without sudo the kiosk is still installed, only the policy is missing.
if [ "$(cat "$POLICY" 2>/dev/null || true)" != "$POLICY_JSON" ]; then
  if ! { as_root mkdir -p "$(dirname "$POLICY")" \
         && printf '%s\n' "$POLICY_JSON" | as_root tee "$POLICY" >/dev/null \
         && as_root chmod 644 "$POLICY"; }; then
    echo "Chromium policy not written (no sudo): put this into $POLICY by hand:"
    echo "  $POLICY_JSON"
  fi
fi
# The pointer is hidden by the panel itself (?kiosk=1). unclutter only helps an X11 session, so only install it there.
if [ "${XDG_SESSION_TYPE:-}" = "x11" ]; then
  command -v unclutter >/dev/null 2>&1 || sudo apt-get install -y unclutter >/dev/null 2>&1 || true
fi

# Display off after the screensaver (docs/SPEC.md, "Display aus"): the server switches the panel display with DPMS
# through wlopm (the output stays enabled, so touch still reaches Chromium). Without it the backlight is the fallback.
command -v wlopm >/dev/null 2>&1 || sudo apt-get install -y wlopm >/dev/null 2>&1 \
  || echo "wlopm not installed: the display-off setting needs it (sudo apt install wlopm), else only the backlight fallback is tried."

# Display rotation (Admin, "Bildschirm drehen", 0, 90, 180 or 270 degrees): the server turns the picture with wlr-randr.
command -v wlr-randr >/dev/null 2>&1 || sudo apt-get install -y wlr-randr >/dev/null 2>&1 \
  || echo "wlr-randr not installed: the display rotation setting needs it (sudo apt install wlr-randr)."

# Logo wallpaper behind Chromium while it starts (labwc's own background is black: wlroots clears every spot that no
# surface covers to black). Best effort: without swaybg the launcher simply starts no wallpaper.
command -v swaybg >/dev/null 2>&1 || sudo apt-get install -y swaybg >/dev/null 2>&1 \
  || echo "swaybg not installed: Chromium starts on black instead of the logo (sudo apt install swaybg)."
# The wallpaper picture is drawn by deploy/kiosk/kiosk-logo.py with Pillow (and rsvg-convert for an SVG logo); best effort.
"${KIOSK_PYTHON:-python3}" -c 'import PIL' >/dev/null 2>&1 || sudo apt-get install -y python3-pil >/dev/null 2>&1 \
  || echo "python3-pil not installed: no logo wallpaper, Chromium starts on black (sudo apt install python3-pil)."
if [ -f "$DATA_DIR/logo.svg" ] && [ ! -f "$DATA_DIR/logo.png" ]; then
  command -v "${KIOSK_RSVG:-rsvg-convert}" >/dev/null 2>&1 || sudo apt-get install -y librsvg2-bin >/dev/null 2>&1 \
    || echo "librsvg2-bin not installed: an SVG logo gives no wallpaper (sudo apt install librsvg2-bin)."
fi

# Touch follows the output transform: map the touch device to the panel output in labwc's rc.xml
# (labwc-config(5): <touch mapToOutput="..."/>), by deploy/kiosk-touch.py (replaces our managed block, never touches an
# rc.xml with its own <touch>, starts a new file from /etc/xdg/labwc/rc.xml). The server picks the output to rotate at
# runtime (DSI first), rc.xml uses TOUCH_OUTPUT: the DSI output of a running session, else DSI-1. Override with
# TOUCH_OUTPUT=HDMI-A-1 ./deploy/kiosk.sh (letters, digits, - and _ only).
TOUCH_OUTPUT="${TOUCH_OUTPUT:-$(wlr-randr 2>/dev/null | awk '/^DSI/{print $1; exit}' || true)}"
TOUCH_OUTPUT="${TOUCH_OUTPUT:-DSI-1}"
if command -v python3 >/dev/null 2>&1; then
  python3 "$KIOSK_DIR/kiosk-touch.py" install "$RC_XML" "$TOUCH_OUTPUT" || echo "Touch mapping not written: add <touch mapToOutput=\"$TOUCH_OUTPUT\"/> to $RC_XML by hand."
else
  echo "python3 not found: add <touch mapToOutput=\"$TOUCH_OUTPUT\"/> to $RC_XML by hand so touch follows the rotation."
fi

# Loading page and logo (same order as deploy/splash.sh: the uploaded logo.png, logo.svg, else the default logo).
mkdir -p "$PAGE_DIR"
cp "$KIOSK_DIR/kiosk/loading.html" "$PAGE_DIR/.loading.html.tmp"
mv -f "$PAGE_DIR/.loading.html.tmp" "$PAGE_DIR/loading.html"
LOGO=""
for f in "$DATA_DIR/logo.png" "$DATA_DIR/logo.svg" "$DEFAULT_LOGO"; do
  if [ -f "$f" ]; then LOGO="$f"; break; fi
done
if [ -z "$LOGO" ]; then
  echo "No logo found: the loading page shows the text alone."
elif command -v python3 >/dev/null 2>&1; then
  # shellcheck disable=SC2094  # the second argument is only the name (for its extension), the bytes come on stdin
  python3 "$KIOSK_DIR/kiosk/kiosk-logo.py" "$PAGE_DIR" "$LOGO" < "$LOGO" || echo "Logo not copied to $PAGE_DIR."
else
  case "$LOGO" in
    *.svg) cp "$LOGO" "$PAGE_DIR/logo.svg"; rm -f "$PAGE_DIR/logo.png" ;;
    *) cp "$LOGO" "$PAGE_DIR/logo.png"; rm -f "$PAGE_DIR/logo.svg" ;;
  esac
  rm -f "$PAGE_DIR/wallpaper.png"
fi
# Black browser theme for Chromium's first frame (issue #101).
mkdir -p "$THEME_DIR"
cp "$KIOSK_DIR/kiosk/theme/manifest.json" "$THEME_DIR/.manifest.json.tmp"
mv -f "$THEME_DIR/.manifest.json.tmp" "$THEME_DIR/manifest.json"

# Invisible pointer from labwc's first frame (issue #101). labwc reads ~/.config/labwc/environment before it starts its
# outputs and loads the cursor theme from XCURSOR_THEME (setenv, the last line wins, so our block goes at the end).
# Chromium inherits it, so its pointer is invisible too (the panel hides it with ?kiosk=1 anyway).
if command -v python3 >/dev/null 2>&1 && python3 "$KIOSK_DIR/kiosk/kiosk-cursor.py" "$HOME/.icons"; then
  set_block "$LABWC_ENV" "# The kiosk user gets no visible mouse pointer; ./deploy/kiosk.sh --remove brings it back.
XCURSOR_THEME=$CURSOR_THEME
XCURSOR_SIZE=24"
else
  echo "Invisible pointer not installed (python3 missing or kiosk-cursor.py failed): labwc shows its pointer until Chromium starts."
fi

# Launcher (issue #69): rotation, wallpaper, then Chromium at once on the loading page; it never waits for the server.
mkdir -p "$(dirname "$LAUNCHER")"
cat > "$LAUNCHER" <<EOF
#!/usr/bin/env bash
# Written by deploy/kiosk.sh
# Every step goes to the journal with its uptime: journalctl -b -t stadionuhr-kiosk (docs/INSTALL.md#6-kiosk-the-panel-at-boot).
log() { logger -t stadionuhr-kiosk "\$* (uptime \$(cut -d' ' -f1 /proc/uptime 2>/dev/null) s)" 2>/dev/null || true; }
log "launcher start, XCURSOR_THEME=\${XCURSOR_THEME:-unset}"
# 1. The saved panel rotation, before anything is drawn. Same rule as the server (stadionuhr/server.py saved_rotation):
#    display_rotation from config.json; anything but 0, 90, 180 or 270 (missing, malformed, unreadable) means 0.
rot="\$(python3 -c 'import json, sys
try:
    v = json.load(open(sys.argv[1], encoding="utf-8")).get("display_rotation")
except Exception:
    v = None
print(v if type(v) is int and v in (0, 90, 180, 270) else 0)' "$CONFIG_JSON" 2>/dev/null || true)"
case "\$rot" in 90|180|270) transform="\$rot" ;; *) transform=normal ;; esac
# The output the server would pick (stadionuhr/display_rotation.py): the first DSI output, else the first one listed.
if command -v wlr-randr >/dev/null 2>&1; then
  outputs="\$(timeout 5 wlr-randr 2>/dev/null | awk '/^[^[:space:]]/{print \$1}')"
  output="\$(printf '%s\n' "\$outputs" | grep -m1 '^DSI' || printf '%s\n' "\$outputs" | head -n1)"
  if [ -n "\$output" ]; then
    if timeout 5 wlr-randr --output "\$output" --transform "\$transform"; then log "rotation \$transform on \$output"
    else log "wlr-randr --transform \$transform on \$output failed"; fi
  else
    log "wlr-randr listed no output: rotation not applied"
  fi
else
  log "wlr-randr not installed: rotation not applied"
fi
# 2. The logo on black behind Chromium while it starts (deploy/kiosk/kiosk-logo.py made the picture). swaybg is a
#    layer-shell background, so Chromium covers it as soon as it draws.
if ! command -v swaybg >/dev/null 2>&1; then log "no swaybg: black until Chromium draws (sudo apt install swaybg)"
elif [ ! -s "$PAGE_DIR/wallpaper.png" ]; then log "no wallpaper.png: black until Chromium draws (run ./deploy/kiosk.sh again)"
else
  (swaybg -o '*' -i "$PAGE_DIR/wallpaper.png" -m center -c '#000000' >/dev/null 2>&1 &)
  log "swaybg started"
fi
# 3. Backup: once the server answers, ask it to apply the saved rotation too (it also does so at its own start, retried
#    while labwc is not up). In the background, Chromium never waits for it.
(
  for _ in \$(seq 1 180); do
    curl -fs -o /dev/null "$URL" && break
    sleep 1
  done
  curl -fs -m 8 -X POST -o /dev/null "${URL%/panel*}/api/display/rotation" || true
) >/dev/null 2>&1 &
if [ "\${XDG_SESSION_TYPE:-}" = "x11" ] && command -v unclutter >/dev/null 2>&1; then (unclutter --timeout 1 --jitter 5 >/dev/null 2>&1 &); fi
# 4. The black browser theme (issue #101): Chromium paints its window with the theme's page background until the first
#    renderer frame, white without a theme. A theme installed in a visible window shows an "Undo" bar, so it is
#    installed once by a headless Chromium (no window; --user-data-dir is needed, headless otherwise takes a throwaway
#    profile; nothing else runs Chromium this early in the session) and passed with --load-extension only when the profile names it as its theme.
profile="\${XDG_CONFIG_HOME:-\$HOME/.config}/chromium"
theme_ok() { # the profile names our theme folder (real Chromium stores the resolved path, so compare resolved paths)
  python3 -c 'import json, os, sys
try:
    t = json.load(open(sys.argv[1], encoding="utf-8"))["extensions"]["theme"]
    ok = isinstance(t, dict) and isinstance(t.get("pack"), str) and os.path.realpath(t["pack"]) == os.path.realpath(sys.argv[2])
except Exception:
    ok = False
sys.exit(0 if ok else 1)' "\$profile/Default/Preferences" "$THEME_DIR" 2>/dev/null
}
theme=()
if [ -s "$THEME_DIR/manifest.json" ]; then
  # A failed install is remembered per theme version (marker file), so a Chromium that never stores the theme is tried once, not on every boot.
  ver="\$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("version", "0"))' "$THEME_DIR/manifest.json" 2>/dev/null || echo 0)"
  failed="$PAGE_DIR/.theme-install-failed"
  if ! theme_ok && [ "\$(cat "\$failed" 2>/dev/null)" != "\$ver" ]; then
    log "installing the black browser theme (headless, once)"
    timeout 90 "$CHROMIUM" --headless=new --user-data-dir="\$profile" --no-first-run --password-store=basic \\
      --load-extension="$THEME_DIR" --dump-dom about:blank >/dev/null 2>&1 || true
    if ! theme_ok; then
      printf '%s\\n' "\$ver" > "\$failed" 2>/dev/null || true
      log "black browser theme not in the profile after the headless install (version \$ver, not tried again): Chromium's first frame may be white"
    fi
  fi
  if theme_ok; then theme=(--load-extension="$THEME_DIR"); log "black browser theme on"; fi
fi
# 5. Chromium at once on the local loading page; it opens the panel URL after the '#' when the server answers.
log "starting Chromium"
exec "$CHROMIUM" --kiosk --noerrdialogs --disable-infobars \\
  --check-for-update-interval=31536000 --overscroll-history-navigation=0 \\
  --disable-session-crashed-bubble --disable-features=Translate --password-store=basic \\
  --ozone-platform-hint=auto --touch-events=enabled --hide-scrollbars "\${theme[@]}" \\
  "file://$PAGE_DIR/loading.html#$KIOSK_URL"
EOF
chmod +x "$LAUNCHER"

# Autostart for labwc (default on Bookworm) and, if present, wayfire.
set_block "$LABWC_AUTOSTART" "$LAUNCHER &"
mkdir -p "$(dirname "$NO_DESKTOP")"
echo "Written by deploy/kiosk.sh: no Pi wallpaper and taskbar for this user (needs deploy/splash.sh)." > "$NO_DESKTOP"
if [ -f "$WAYFIRE_INI" ] || [ "${XDG_CURRENT_DESKTOP:-}" = "wayfire" ]; then
  # wayfire reads [autostart] entries from wayfire.ini: put ours in a managed block at the end of the file.
  if ! grep -q '^\[autostart\]' "$WAYFIRE_INI" 2>/dev/null; then
    set_block "$WAYFIRE_INI" "[autostart]
stadionuhr_kiosk = $LAUNCHER"
  else
    echo "wayfire.ini already has an [autostart] section: add this line to it by hand:"
    echo "  stadionuhr_kiosk = $LAUNCHER"
  fi
fi

# No screen blanking (writes the setting that the Bookworm desktop reads).
if command -v raspi-config >/dev/null 2>&1; then
  sudo raspi-config nonint do_blanking 1 || true
fi

# The setup version of this run, for Admin > System (a failure to write it only means that the notice stays).
if mkdir -p "$DATA_DIR" 2>/dev/null && cp "$KIOSK_DIR/kiosk.version" "$SETUP_MARKER" 2>/dev/null; then :; else
  echo "Could not write $SETUP_MARKER: Admin > System may keep saying that the kiosk setup is old."
fi

echo "Kiosk installed. After the next login Chromium shows the loading page at once, then $URL. Reboot to try it: sudo reboot"
echo "Faster boot (optional): sudo ./deploy/fast-boot.sh (docs/INSTALL.md#13-optional-extras)."
