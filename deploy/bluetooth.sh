#!/usr/bin/env bash
# Optional: Bluetooth audio for the StadionUhr soundboard (docs/SOUND.md, section Bluetooth). Not part of install.sh.
# The Pi becomes a Bluetooth speaker ("Stadion", A2DP sink) for phones; pairing, connecting and removing phones is
# done on the panel (Musik, "Bluetooth"). Installs BlueZ, PipeWire's Bluetooth plugin and python3-dbus-next, sets the
# BlueZ name, class and timeouts in /etc/bluetooth/main.conf, the WirePlumber rule (A2DP sink only) and adds the service
# user to the group "bluetooth" (BlueZ's D-Bus policy). Idempotent: run it again after an update.
#   ./deploy/bluetooth.sh                      install
#   ./deploy/bluetooth.sh --remove             remove the WirePlumber rule again (packages, main.conf and pairings stay)
#   ./deploy/bluetooth.sh --print-config       print the WirePlumber rule and the main.conf keys (no sudo, no changes)
#   ./deploy/bluetooth.sh --edit-main-conf F   set the keys in the file F only (used by the install, with sudo)
# Run from the repository folder as the normal user (uses sudo). Needs network access (apt) for the install.
# Never touches /boot/firmware/config.txt: Bluetooth stays on UART0 and the XP line on /dev/serial0 (no disable-bt).
set -euo pipefail

cd "$(dirname "$0")/.."
APP="$(pwd)"
SRC="$APP/deploy/system"
WP_DIR=/etc/wireplumber/bluetooth.lua.d
WP_RULE="$WP_DIR/51-stadionuhr-bluetooth.lua"
MAIN_CONF=/etc/bluetooth/main.conf

# [section] key=value. Class 0x240414: service classes Audio and Rendering, major Audio/Video, minor Loudspeaker.
# The timeouts are BlueZ's own safety net for the app's 2-minute pairing mode (the app also switches it off).
KEYS=(
  "General Name Stadion"
  "General Class 0x240414"
  "General DiscoverableTimeout 120"
  "General PairableTimeout 120"
  "General AlwaysPairable false"
  "General JustWorksRepairing never"
  "Policy AutoEnable true"
)

edit_main_conf() {
  local file="$1"
  [ -f "$file" ] || : > "$file"
  python3 - "$file" "${KEYS[@]}" <<'PY'
import re, sys
path, specs = sys.argv[1], [s.split(" ", 2) for s in sys.argv[2:]]
lines = open(path, encoding="utf-8").read().splitlines()
for sect, key, value in specs:
    want = f"{key} = {value}"
    start = next((i for i, l in enumerate(lines) if l.strip() == f"[{sect}]"), None)
    if start is None:
        lines += ["", f"[{sect}]", want]
        continue
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^\s*\[", lines[i])), len(lines))
    hit = next((i for i in range(start + 1, end) if re.match(rf"^\s*{key}\s*=", lines[i])), None)
    if hit is not None:
        lines[hit] = want
        continue
    commented = next((i for i in range(start + 1, end) if re.match(rf"^\s*#\s*{key}\s*=", lines[i])), None)
    lines.insert(commented + 1 if commented is not None else start + 1, want)
open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY
}

case "${1:-}" in
  --print-config)
    echo "# $WP_RULE"
    cat "$SRC/51-stadionuhr-bluetooth.lua"
    echo "# $MAIN_CONF"
    for k in "${KEYS[@]}"; do read -r s n v <<<"$k"; echo "[$s] $n = $v"; done
    exit 0 ;;
  --edit-main-conf)
    [ -n "${2:-}" ] || { echo "usage: $0 --edit-main-conf FILE" >&2; exit 2; }
    edit_main_conf "$2"
    exit 0 ;;
  --remove)
    sudo rm -f "$WP_RULE"
    systemctl --user restart wireplumber 2>/dev/null || echo "Restart WirePlumber or reboot to apply."
    echo "Removed the WirePlumber rule. Packages, $MAIN_CONF and the pairings stay (the panel removes phones)."
    exit 0 ;;
  "") ;;
  *) echo "unknown option: $1" >&2; exit 2 ;;
esac

APPUSER="$(whoami)"
[[ "$APPUSER" =~ ^[a-z_][a-z0-9_-]*$ ]] || { echo "bad user name" >&2; exit 2; }
[ "$(id -u)" -ne 0 ] || { echo "run as the normal user, not root (the script uses sudo)" >&2; exit 2; }

echo "== Packages (BlueZ, PipeWire's Bluetooth plugin, dbus-next for the app)"
sudo apt-get update -qq
sudo apt-get install -y -qq bluez libspa-0.2-bluetooth python3-dbus-next pulseaudio-utils

echo "== BlueZ: name Stadion, class loudspeaker, pairing only from the panel"
sudo cp -n "$MAIN_CONF" "$MAIN_CONF.stadionuhr.bak" 2>/dev/null || true
sudo bash "$APP/deploy/bluetooth.sh" --edit-main-conf "$MAIN_CONF"
sudo rfkill unblock bluetooth 2>/dev/null || true
sudo systemctl enable bluetooth >/dev/null 2>&1 || true
sudo systemctl restart bluetooth

echo "== WirePlumber: A2DP sink only, the phone plays to the default output"
sudo install -d -m 755 "$WP_DIR"
sudo install -m 644 "$SRC/51-stadionuhr-bluetooth.lua" "$WP_RULE"

echo "== Service user in the group bluetooth (BlueZ's D-Bus policy)"
sudo usermod -aG bluetooth "$APPUSER"

# The user's WirePlumber picks the rule up on restart; the app (sound process) opens BlueZ by itself within a minute.
XDG_RUNTIME_DIR="/run/user/$(id -u)" systemctl --user restart wireplumber 2>/dev/null \
  || echo "WirePlumber not restarted (no user session): reboot once."
sudo systemctl restart stadionuhr 2>/dev/null || true

echo "Done. On the panel: Musik, Bluetooth, \"Neues Handy koppeln\" (2 minutes), then pick \"Stadion\" on the phone."
echo "The group change needs a restart of the service (done) or a reboot if the panel shows \"Bluetooth nicht verfügbar\"."
