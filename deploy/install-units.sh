#!/usr/bin/env bash
# Install the systemd units, the polkit rule, the update script and its root-owned config, the static-IP helper
# with its sudoers line. Idempotent, needs root.
#   sudo ./deploy/install-units.sh <app dir> <user> [<remote url>]
# Called by install.sh (from the working tree, by the admin) and by update.sh (from a root-owned copy of deploy/
# extracted from a verified, published commit). It reads every file from the folder it lives in, never from the
# app's working tree, and it never writes into the app folder as root (the data folder is made by the user).
#
# Remote URL for updates: written once to /etc/stadionuhr/update.conf (root-owned). An existing config is kept; the
# third argument replaces it. On the first install without an argument it is taken from the repository's origin
# (the admin runs this install by hand, so that is the moment the origin is trusted). update.sh never reads the
# repository config.
set -euo pipefail
umask 022   # unit files and the polkit rule must be readable (polkitd is not root)

APP="${1:?usage: install-units.sh APPDIR USER [REMOTE_URL]}"
APPUSER="${2:?usage: install-units.sh APPDIR USER [REMOTE_URL]}"
NEW_URL="${3:-}"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESTDIR="${SU_DESTDIR:-}"   # tests only
UNITS="$DESTDIR/etc/systemd/system"
CONF="$DESTDIR/etc/stadionuhr/update.conf"
URL_RE='^(https://[A-Za-z0-9._~%/:@+-]+|/[A-Za-z0-9._/+-]+)$'

[[ "$APP" =~ ^/[A-Za-z0-9._/-]+$ && "$APP" != *..* ]] || { echo "app dir must be an absolute plain path" >&2; exit 2; }
[[ "$APPUSER" =~ ^[a-z_][a-z0-9_-]*$ ]] || { echo "bad user name" >&2; exit 2; }
# Numeric UID of the service user: its PipeWire lives in /run/user/<uid> (systemd's %U in a system unit is root's 0).
APPUID="$(id -u "$APPUSER")" || { echo "no such user: $APPUSER" >&2; exit 2; }
[[ "$APPUID" =~ ^[0-9]+$ ]] || { echo "bad uid for $APPUSER: $APPUID" >&2; exit 2; }

# The units are written for /home/pi/StadionUhr and user pi.
render() { sed "s#/home/pi/StadionUhr#$APP#g; s#User=pi#User=$APPUSER#; s#^ExecStart=\(.*\) pi\$#ExecStart=\1 $APPUSER#; s#__USER__#$APPUSER#g; s#__UID__#$APPUID#g" "$1"; }

echo "== Log in RAM, written to the SD card every 2 minutes"
# The Pi is switched off by cutting the power: no constant log writes to the SD card.
install -D -m 644 "$SRC/system/journald-stadionuhr.conf" "$DESTDIR/etc/systemd/journald.conf.d/stadionuhr.conf"
install -D -m 644 "$SRC/system/stadionuhr-logsync.service" "$UNITS/stadionuhr-logsync.service"
install -m 644 "$SRC/system/stadionuhr-logsync.timer" "$UNITS/stadionuhr-logsync.timer"
install -D -m 644 "$SRC/system/logrotate-stadionuhr" "$DESTDIR/etc/logrotate.d/stadionuhr"
systemctl restart systemd-journald

echo "== Service, update, recovery and version check"
render "$SRC/stadionuhr.service" > "$UNITS/stadionuhr.service"
render "$SRC/system/stadionuhr-update.service" > "$UNITS/stadionuhr-update.service"
render "$SRC/system/stadionuhr-update-check.service" > "$UNITS/stadionuhr-update-check.service"
install -m 644 "$SRC/system/stadionuhr-update-check.timer" "$UNITS/stadionuhr-update-check.timer"
# The update script runs as root: installed from this folder (the admin's checkout on a manual install, a verified
# copy on an update), root-owned, so the service user can start the unit but cannot change what it runs.
install -D -m 755 -o root -g root "$SRC/update.sh" "$DESTDIR/usr/local/lib/stadionuhr/update.sh.new"
mv -f "$DESTDIR/usr/local/lib/stadionuhr/update.sh.new" "$DESTDIR/usr/local/lib/stadionuhr/update.sh"
install -d -m 700 -o root -g root "$DESTDIR/var/lib/stadionuhr/update"

echo "== Remote for updates (root-owned config)"
if [ -z "$NEW_URL" ] && [ ! -f "$CONF" ]; then
  NEW_URL="$(runuser -u "$APPUSER" -- git -C "$APP" remote get-url origin || true)"
  if [[ ! "$NEW_URL" =~ $URL_RE ]]; then
    echo "   WARNING: origin '$NEW_URL' is not an https URL. Updates stay off until you run:" >&2
    echo "   sudo $SRC/install-units.sh $APP $APPUSER https://github.com/<owner>/<repo>.git" >&2
    NEW_URL=""
  fi
fi
if [ -n "$NEW_URL" ]; then
  [[ "$NEW_URL" =~ $URL_RE ]] || { echo "remote URL not accepted: $NEW_URL" >&2; exit 2; }
  install -d -m 755 -o root -g root "$(dirname "$CONF")"
  printf 'REMOTE_URL=%s\n' "$NEW_URL" > "$CONF.new"
  chown root:root "$CONF.new"
  chmod 644 "$CONF.new"
  mv -f "$CONF.new" "$CONF"
fi
[ -f "$CONF" ] && echo "   $(cat "$CONF")"

# State of the updater (check result, target, status, log): made by the service user itself. Root never creates or
# chowns anything inside the app folder, so a symlink planted there cannot redirect a root write.
runuser -u "$APPUSER" -- mkdir -p "$APP/data/update"

echo "== Permissions: start the update unit, change NetworkManager connections and the Wi-Fi radio"
install -d -m 755 "$DESTDIR/etc/polkit-1/rules.d"
render "$SRC/system/50-stadionuhr.rules" > "$DESTDIR/etc/polkit-1/rules.d/50-stadionuhr.rules"
chmod 644 "$DESTDIR/etc/polkit-1/rules.d/50-stadionuhr.rules"

echo "== Static IP address: root helper, its sudoers line and the boot-time rollback (docs/INSTALL.md#9-wi-fi-at-home-and-at-the-rink)"
# Root-owned copy, like update.sh: the service user may run it through sudo but cannot change what it runs.
install -D -m 755 -o root -g root "$SRC/netpin-helper" "$DESTDIR/usr/local/lib/stadionuhr/netpin-helper.new"
mv -f "$DESTDIR/usr/local/lib/stadionuhr/netpin-helper.new" "$DESTDIR/usr/local/lib/stadionuhr/netpin-helper"
install -m 644 "$SRC/system/stadionuhr-netpin-boot.service" "$UNITS/stadionuhr-netpin-boot.service"
# A broken file in sudoers.d breaks sudo for everyone: write a temporary file, check it with visudo, then rename.
[ -d "$DESTDIR/etc/sudoers.d" ] || install -d -m 750 "$DESTDIR/etc/sudoers.d"
SUDOERS="$DESTDIR/etc/sudoers.d/stadionuhr-netpin"
render "$SRC/system/sudoers-stadionuhr-netpin" > "$SUDOERS.new"
chmod 440 "$SUDOERS.new"
if command -v visudo >/dev/null && visudo -cqf "$SUDOERS.new"; then
  mv -f "$SUDOERS.new" "$SUDOERS"
else
  rm -f "$SUDOERS.new"
  echo "   WARNING: sudoers line not installed (visudo missing or refused it): the static address stays off" >&2
fi

# Spotify Connect is gone (Bluetooth replaces it): take out what the old deploy/spotify.sh installed, so a librespot
# that MUSIK STOPP no longer reaches cannot start at boot. The app removes its cached credentials (data/spotify).
if [ -e "$UNITS/stadionuhr-spotify.service" ] || [ -e "$DESTDIR/etc/polkit-1/rules.d/51-stadionuhr-spotify.rules" ]; then
  echo "== Removing the old Spotify Connect service"
  systemctl disable --now stadionuhr-spotify.service || true
  rm -f "$UNITS/stadionuhr-spotify.service" "$DESTDIR/etc/polkit-1/rules.d/51-stadionuhr-spotify.rules"
fi

systemctl daemon-reload
systemctl enable stadionuhr-logsync.timer stadionuhr-update-check.timer stadionuhr-netpin-boot.service stadionuhr.service
systemctl start stadionuhr-logsync.timer stadionuhr-update-check.timer
