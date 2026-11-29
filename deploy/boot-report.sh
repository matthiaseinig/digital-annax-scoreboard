#!/usr/bin/env bash
# Boot report for the seamless-start check (issue #101): everything about the last boot that decides what the panel
# shows between the Plymouth splash and the panel, in one text to send along with the boot video.
# Read-only: it changes nothing. Run it on the Pi as the kiosk user, right after a reboot, once the panel is up:
#
#   ./deploy/boot-report.sh > boot-report.txt
#
# What the sections answer (docs/INSTALL.md#13-optional-extras, "Faster boot"):
#   lightdm and Plymouth  who quit Plymouth, when, with or without --retain-splash, on which VT (black after the splash)
#   kiosk launcher        uptime of every launcher step: rotation, swaybg, browser theme, Chromium start
#   pointer and theme     invisible pointer theme loaded by labwc, black browser theme in the Chromium profile
#   rotation              current outputs and a kanshi profile that could turn the panel as well
# Root-only logs are read with "sudo -n" (no password prompt); without it the report says so and goes on.
# Test overrides (never set them on the Pi): BOOTREPORT_ROOT (stand-in for /).
set -u

R="${BOOTREPORT_ROOT:-}"
section() { printf '\n==== %s ====\n' "$*"; }
run() { # command... : print it, then its output (or why there is none)
  printf -- '$ %s\n' "$*"
  if command -v "$1" >/dev/null 2>&1; then "$@" 2>&1 | head -n 80; else echo "($1 not installed)"; fi
}
show() { # file
  if [ -r "$1" ]; then printf -- '--- %s\n' "$1"; head -n 80 "$1"
  elif [ -e "$1" ]; then printf -- '--- %s (not readable, trying sudo -n)\n' "$1"; sudo -n head -n 80 "$1" 2>&1 || true
  else printf -- '--- %s (missing)\n' "$1"; fi
}

section "system"
run uname -r
show "$R/proc/cmdline"
run dpkg-query -W -f '${Package} ${Version}\n' lightdm plymouth labwc chromium chromium-browser swaybg wlr-randr python3-pil
run systemd-analyze
run systemd-analyze critical-chain graphical.target

section "lightdm and Plymouth"
lightdm_log="$R/var/log/lightdm/lightdm.log"
if [ -r "$lightdm_log" ]; then
  grep -n -i -E 'plymouth|VT [0-9]|minimum|Starting local|wayland|session' "$lightdm_log" | head -n 60
else
  sudo -n grep -n -i -E 'plymouth|VT [0-9]|minimum|Starting local|wayland|session' "$lightdm_log" 2>&1 | head -n 60 \
    || echo "($lightdm_log not readable without sudo: run sudo grep -i plymouth $lightdm_log)"
fi
for f in "$R"/etc/lightdm/lightdm.conf "$R"/etc/lightdm/lightdm.conf.d/*.conf "$R"/usr/share/lightdm/lightdm.conf.d/*.conf; do
  [ -f "$f" ] && grep -H -n -E '^[[:space:]]*(minimum-vt|autologin-session|user-session|autologin-user)' "$f"
done
run journalctl -b -o short-monotonic --no-pager -u plymouth-start.service -u plymouth-quit.service \
  -u plymouth-quit-wait.service -u lightdm.service -u getty@tty1.service
run plymouth --version

section "kiosk launcher (uptime of every step)"
run journalctl -b -o short-monotonic --no-pager -t stadionuhr-kiosk
run journalctl -b -o short-monotonic --no-pager -u stadionuhr.service -n 15

section "pointer and browser theme"
show "$HOME/.config/labwc/environment"
if [ -f "$HOME/.icons/stadionuhr-none/cursors/default" ]; then
  echo "invisible pointer theme: $(find "$HOME/.icons/stadionuhr-none/cursors" | wc -l | tr -d ' ') entries"
else
  echo "invisible pointer theme: missing (run ./deploy/kiosk.sh)"
fi
prefs="${XDG_CONFIG_HOME:-$HOME/.config}/chromium/Default/Preferences"
if command -v python3 >/dev/null 2>&1 && [ -r "$prefs" ]; then
  python3 -c 'import json, sys
try:
    print("Chromium theme:", json.load(open(sys.argv[1], encoding="utf-8")).get("extensions", {}).get("theme"))
except Exception as e:
    print("Chromium theme: unreadable", type(e).__name__)' "$prefs"
else
  echo "Chromium theme: no profile at $prefs"
fi
run ls -la "$HOME/.local/share/stadionuhr/kiosk"

section "rotation"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
run wlr-randr
show "$HOME/.config/kanshi/config"
show "$HOME/.config/labwc/autostart"
show "$R/etc/xdg/labwc/autostart"
exit 0
