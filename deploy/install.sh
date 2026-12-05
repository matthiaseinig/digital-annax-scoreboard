#!/usr/bin/env bash
# Install or update StadionUhr on a Raspberry Pi (target: Pi 4, Raspberry Pi OS Trixie or Bookworm).
# Run from the repository folder:  ./deploy/install.sh
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== System packages"
# python3-gpiozero / python3-lgpio: optional GPIO driver enable (--de-pin), not needed for send-only wiring. The venv uses the system copies,
# because the lgpio backend that Raspberry Pi OS ships does not install cleanly with pip.
sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv python3-pip python3-gpiozero python3-lgpio git curl
# Soundboard (docs/SOUND.md): mpv plays, pulseaudio-utils brings pactl (PipeWire sinks, Bluetooth stream level), python3-mutagen reads durations.
sudo apt-get install -y -qq mpv pulseaudio-utils python3-mutagen
# Remote (WebRTC) prototype, optional: Bookworm ships python3-aiortc 1.4.0 (arm64 included), add python3-aiortc to the line above
# and keep the venv on --system-site-packages, or use pip: .venv/bin/pip install -e ".[remote]" (newer aiortc). See docs/REMOTE-WEBRTC.md.

echo "== Python environment"
if [ -d .venv ] && ! grep -q "include-system-site-packages = true" .venv/pyvenv.cfg 2>/dev/null; then
  rm -rf .venv   # older install without system packages
fi
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e ".[dev]"

echo "== Permissions (serial port, GPIO and audio)"
sudo usermod -aG dialout,gpio,audio "$(whoami)"
# The service plays through the user's PipeWire session (XDG_RUNTIME_DIR in the unit): keep that session running without a login.
sudo loginctl enable-linger "$(whoami)"

echo "== Serial ports (XP on GPIO14 = /dev/serial0, XD on UART3 = GPIO4 /dev/ttyAMA3)"
# The UART on GPIO14 must be on and free of the Linux serial console; UART3 needs its overlay. Idempotent; the
# changes take effect after the reboot that install.sh asks for anyway.
CFG=/boot/firmware/config.txt; [ -f "$CFG" ] || CFG=/boot/config.txt
REBOOT_UART=0
if [ -f "$CFG" ]; then
  if command -v raspi-config >/dev/null; then
    sudo raspi-config nonint do_serial_cons 1 || true   # no login console on the UART
    sudo raspi-config nonint do_serial_hw 0 || true     # UART hardware on (enable_uart=1)
  fi
  if ! grep -qE '^[[:space:]]*enable_uart=1' "$CFG"; then
    sudo cp -n "$CFG" "$CFG.stadionuhr.bak"; echo "enable_uart=1" | sudo tee -a "$CFG" >/dev/null; REBOOT_UART=1
  fi
  if ! grep -qE '^[[:space:]]*dtoverlay=uart3([[:space:]]|,|$)' "$CFG"; then
    sudo cp -n "$CFG" "$CFG.stadionuhr.bak"; echo "dtoverlay=uart3" | sudo tee -a "$CFG" >/dev/null; REBOOT_UART=1
  fi
  # The XP line is the mini UART: its baud rate follows the core clock. Keep the core clock from dropping below 500 MHz
  # when idle, so 9600 baud stays exact (the Pi 4 default core_freq is 500; core_freq_min would otherwise allow 200).
  if ! grep -qE '^[[:space:]]*core_freq_min=' "$CFG"; then
    sudo cp -n "$CFG" "$CFG.stadionuhr.bak"; echo "core_freq_min=500" | sudo tee -a "$CFG" >/dev/null; REBOOT_UART=1
  fi
  if ! grep -qE '^[[:space:]]*dtoverlay=vc4-kms-dsi-waveshare-panel' "$CFG"; then
    echo "Hint: with the Waveshare 10.1-DSI-TOUCH-A add dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a under [all] in $CFG by hand (docs/INSTALL.md#4-display-settings-configtxt)."
  fi
else
  echo "No config.txt found: set enable_uart=1 and dtoverlay=uart3 by hand (docs/INSTALL.md#5-bootstrap-get-the-code-and-install)"
fi

echo "== Time sync (the idle clock shows the time of day only while the system clock is synchronised, docs/SPEC.md 4.8)"
# The Pi has no RTC. systemd-timesyncd (NTP) writes /run/systemd/timesync/synchronized (world-readable, dir 0755), which the
# service user reads without any group. Not fatal: without it the board keeps showing 0:00 as before.
sudo systemctl enable --now systemd-timesyncd || echo "systemd-timesyncd could not be enabled: the board shows 0:00 instead of the time of day"

echo "== mDNS (<hostname>.local: the emergency sheet links the Pi by name, docs/SPEC.md 5.2)"
# Raspberry Pi OS normally ships avahi-daemon; install it only when it is missing. Not fatal: the sheet also prints the IP.
if ! dpkg -s avahi-daemon >/dev/null 2>&1; then
  sudo apt-get install -y -qq avahi-daemon || echo "avahi-daemon could not be installed: use the IP address line of the emergency sheet"
fi
sudo systemctl enable --now avahi-daemon || echo "avahi-daemon could not be enabled: http://$(hostname).local will not resolve"

echo "== Units, polkit rule and update script (needs root, see deploy/install-units.sh)"
sudo ./deploy/install-units.sh "$(pwd)" "$(whoami)"
sudo systemctl restart stadionuhr
sleep 2
if systemctl is-active --quiet stadionuhr; then
  echo "StadionUhr running: http://$(hostname -I | awk '{print $1}'):8080 (by name: http://$(hostname).local:8080)"
  echo "Print the emergency sheet now: More > Admin > Notfall-Zugang (docs/INSTALL.md#8-first-start-and-admin)."
  if [ "$REBOOT_UART" = 1 ]; then echo "Serial ports were configured: reboot now (sudo reboot) so /dev/ttyAMA3 exists."; fi
else
  echo "Service did not start. Log:"
  sudo journalctl -u stadionuhr -n 30 --no-pager
  exit 1
fi
