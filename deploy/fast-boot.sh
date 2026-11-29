#!/usr/bin/env bash
# Optional, opt-in: switch off boot services the StadionUhr does not need, so the Pi gets to the panel sooner (issue #69).
# Not part of install.sh. Nothing happens unless you run it, and --dry-run shows what it would do without changing anything.
#   sudo ./deploy/fast-boot.sh --dry-run        show the plan (needs no root)
#   sudo ./deploy/fast-boot.sh                  disable the services below that exist and are enabled
#   sudo ./deploy/fast-boot.sh --bluetooth      also disable bluetooth.service (ONLY when no Bluetooth speaker is used)
#   sudo ./deploy/fast-boot.sh --restore        enable exactly the services this script disabled earlier
# Services (only those present and enabled are touched; units are disabled, never masked or deleted):
#   NetworkManager-wait-online.service  boot waits for a network; the server answers on localhost without one
#   cups.service, cups.socket, cups-browsed.service   printing, not used
#   ModemManager.service                mobile modems, none connected
#   bluetooth.service                   only with --bluetooth (the Bluetooth speaker, deploy/bluetooth.sh, needs it)
# NEVER touched, the script refuses even when edited to list them: ssh/sshd, rpi-connect*, NetworkManager.service,
# stadionuhr.service, networking and the display/login stack.
# What it disabled is recorded in /var/lib/stadionuhr/fast-boot/disabled, so --restore undoes exactly that.
# Measure before and after: systemd-analyze; systemd-analyze blame | head -20 (docs/INSTALL.md#13-optional-extras).
# Test overrides (never set them on the Pi): FASTBOOT_STATE (state folder), FASTBOOT_SYSTEMCTL (the systemctl to call).
set -euo pipefail

STATE="${FASTBOOT_STATE:-/var/lib/stadionuhr/fast-boot}"
SYSTEMCTL="${FASTBOOT_SYSTEMCTL:-systemctl}"
SERVICES=(NetworkManager-wait-online.service cups.service cups.socket cups-browsed.service ModemManager.service)
BLUETOOTH=0 DRY=0 RESTORE=0

say() { printf '%s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

protected() { # never disable these; a name without a unit suffix means NAME.service
  local u="$1"
  case "$u" in *.*) ;; *) u="$u.service" ;; esac
  case "$u" in
    ssh*|rpi-connect*|NetworkManager.service|NetworkManager|stadionuhr*|networking*|wpa_supplicant*|getty*|lightdm*|display-manager*|greetd*|user@*|dbus*) return 0 ;;
  esac
  return 1
}

for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --bluetooth) BLUETOOTH=1 ;;
    --restore) RESTORE=1 ;;
    -h|--help) sed -n 2,19p "$0"; exit 0 ;;
    *) die "unknown option $a (see --help)" ;;
  esac
done
[ "$BLUETOOTH" = 0 ] || SERVICES+=(bluetooth.service)
for s in "${SERVICES[@]}"; do ! protected "$s" || die "$s is protected and cannot be disabled"; done

if [ "$DRY" = 0 ] && [ "$(id -u)" != 0 ] && [ -z "${FASTBOOT_STATE:-}" ]; then
  exec sudo bash "$0" "$@"
fi

enabled() { [ "$("$SYSTEMCTL" is-enabled "$1" 2>/dev/null || true)" = enabled ]; }

if [ "$RESTORE" = 1 ]; then
  [ -s "$STATE/disabled" ] || { say "Nothing to restore: this script has not disabled anything."; exit 0; }
  failed=""
  while IFS= read -r s; do
    [ -n "$s" ] || continue
    if protected "$s"; then say "skip $s (protected)"; continue; fi
    if [ "$DRY" = 1 ]; then say "would enable $s"; continue; fi
    if "$SYSTEMCTL" enable "$s"; then say "enabled $s"; else say "Warning: could not enable $s (kept in the record)"; failed="$failed$s"$'\n'; fi
  done < "$STATE/disabled"
  if [ "$DRY" = 0 ]; then
    if [ -n "$failed" ]; then printf '%s' "$failed" > "$STATE/disabled"; exit 1; fi
    rm -f "$STATE/disabled"
  fi
  exit 0
fi

changed=0
for s in "${SERVICES[@]}"; do
  if ! enabled "$s"; then say "skip $s (not present or not enabled)"; continue; fi
  if [ "$DRY" = 1 ]; then say "would disable $s"; changed=1; continue; fi
  mkdir -p "$STATE"
  "$SYSTEMCTL" disable "$s" >/dev/null 2>&1 || { say "Warning: could not disable $s"; continue; }
  grep -qxF "$s" "$STATE/disabled" 2>/dev/null || printf '%s\n' "$s" >> "$STATE/disabled"
  say "disabled $s"; changed=1
done
if [ "$changed" = 0 ]; then say "Nothing to do."; elif [ "$DRY" = 1 ]; then say "Dry run: nothing was changed."; else say "Done. Reboot, then compare: systemd-analyze"; fi
