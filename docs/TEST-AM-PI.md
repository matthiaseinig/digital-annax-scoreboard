English | [Deutsch](TEST-AM-PI.de.md)

# Testing StadionUhr on the Pi

Quick guide for the first test with the Raspberry Pi 4 at the scoreboard. Takes about 15 minutes.

## What you need

- Raspberry Pi 4 with Raspberry Pi OS 64-bit Trixie (Bookworm legacy also works) and a network connection (LAN or Wi-Fi)
- your interface board on the GPIO header, as in your test script:

| Line | Pi | Port |
|---|---|---|
| XP 280 (clock, score) | GPIO14, pin 8 | `/dev/serial0` (= `/dev/ttyS0`) |
| XD 280 (penalty bench) | GPIO4, pin 7 | `/dev/ttyAMA3` (UART3) |

9600 baud, 8N1, transmit only. This is exactly how StadionUhr is preconfigured.

- for operating it: a screen, keyboard and mouse on the Pi, or a laptop on the same network

## 1. Access to the repository

The repository `<owner>/digital-annax-scoreboard` is public; cloning needs no login.

## 2. Stop your own script

A serial port can only be used by one program at a time. So stop your Python script.

## 3. Install

```bash
cd ~ && git clone https://github.com/<owner>/digital-annax-scoreboard.git StadionUhr && cd StadionUhr && ./deploy/install.sh
```

If the repository is already cloned:

```bash
cd ~/StadionUhr && git checkout main && git pull && ./deploy/install.sh
```

The script installs the packages, sets up the `stadionuhr` service (starts on every boot), enables the UART, removes
the login console from the UART and adds `dtoverlay=uart3` if it is missing. It first makes a backup of `config.txt`
named `config.txt.stadionuhr.bak`. Then:

```bash
sudo reboot
```

## 4. Check

```bash
ls -l /dev/serial0 /dev/ttyAMA3
systemctl status stadionuhr
journalctl -u stadionuhr -n 30
```

If `/dev/ttyAMA3` is missing, the service still runs, just without penalties, and the log shows a warning.

## 4a. Enable the display (only with Waveshare 10.1-DSI-TOUCH-A)

In `/boot/firmware/config.txt` under `[all]`, add the line `dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a`
(the line `dtoverlay=vc4-kms-v3d` must also be there; add it if not). The driver is in the standard kernel
(6.12 or newer), no download needed. The Pi 4 has one DSI connector
(DSI1, the default; `dsi0` selects DSI0 instead). Then `sudo reboot`. The panel starts in portrait orientation:
Admin → **Bildschirm drehen** (rotate screen) → 90° or 270° gives landscape; touch follows after the restart that
`./deploy/kiosk.sh` asks for.

## 4b. Boot screen with club logo (optional)

Instead of the Raspberry Pi splash and the Pi desktop, the Pi shows only the club logo on black at startup, already
rotated. First set Admin > **Bildschirm drehen** in the app (without a saved rotation the script uses 0°), then:

```bash
cd ~/StadionUhr && ./deploy/kiosk.sh && sudo ./deploy/splash.sh && sudo reboot
```

Logo: the one uploaded in the app, otherwise the default logo; use `--logo FILE` for your own. After uploading a new
logo in the app, run the script again. If the logo is upside down at startup: `sudo ./deploy/splash.sh --sense cw`
(this is remembered). Below the logo, "Wird geladen" (loading) runs with dots; other text: `--text "..."`, none:
`--no-text`. To undo: `sudo ./deploy/splash.sh --remove && sudo reboot`. Details:
[INSTALL.md](INSTALL.md) (boot screen section).

The boot screen should appear only once. For that, the script puts the panel driver (vc4 and the Waveshare modules)
into the initramfs and lets Plymouth wait up to 15 s for the panel. Check after the run and a reboot:
`lsinitramfs /boot/firmware/initramfs8 | grep -E 'vc4|waveshare'` shows `vc4.ko.xz`, `panel-waveshare-dsi-v2.ko.xz` and
`waveshare-panel-regulator.ko.xz`, and in `journalctl -b -k | grep -iE 'vc4|waveshare'` vc4 binds the DSI panel well
before Plymouth starts (`journalctl -b -u plymouth-start`). If it still appears twice: send the output of both
commands to the project maintainers.

## 5. Operating

- **On the Pi:** open a browser, `http://localhost:8080`. There you are the operator directly.
- **From a laptop:** `http://<pi-ip>:8080` (`install.sh` shows the IP at the end, or use `hostname -I`, for example
  192.168.1.50). The laptop initially shows only the display. To operate, on the Pi go to **Mehr → Admin →
  Fernbedienung** (More → Admin → Remote control) and scan the QR code or open the link. Without a screen on the Pi
  an SSH tunnel also works:

```bash
ssh -L 8080:localhost:8080 <user>@<pi-ip>
```

  and then open `http://localhost:8080` on the laptop.

The admin PIN is `0000`.

## 6. Transmitting to the scoreboard

The Pi does not transmit after startup by default. To enable transmitting:

1. **Unplug the original control unit.** Never both at the same time on the line.
2. The Pi transmits to the scoreboard after every start. **Mehr → Admin (PIN) → System → An die Tafel senden**
   (send to the scoreboard) turns it off until the next restart and back on (`--auto-send` is not needed either).
   Quick manual test: `stadionuhr serve --port /dev/serial0 --xd-port /dev/ttyAMA3 --enable-tx`.
   With the switch off, the app shows "Senden aus: die Tafel wird nicht angesteuert" (sending off: the scoreboard is
   not being driven). Only connect once the original controller is no longer connected.
3. Test:
   - Game: start and stop the clock, goal home and guest
   - Enter a penalty with a number (penalty bench, XD 280)
   - Idle: without a game the scoreboard shows the time of day (only if the Pi has a network and the clock is synchronized)
4. Afterwards turn transmitting off and plug the original control unit back in.

### Line test (no game, no SSH)

Before the first real game, and whenever the board shows random segments or sounds the horn on its own, run the line test. It sends
fixed telegrams and nothing else: XP the score **12 : 10**, period **1** (`62 3f 31 32 3f 31 30 31 3f 3f 20 03`), XD a real
penalty pair (home 2:00 standing, `67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03`, guest dark), every 2 s (both: XP first, XD 1 s later), never the horn.

- **In the panel:** Admin > System > **Leitungstest**, choose XP, XD or both, **Test starten**. Normal sending pauses and resumes after
  Stopp, leaving the page, 5 minutes or a restart. It does not start while a game is on the board.
- **From a shell** (stop the service first, it holds the ports): `sudo systemctl stop stadionuhr`, `python3 tools/line_test.py`
  (`--xp-only` / `--xd-only`, Ctrl+C stops), `sudo systemctl start stadionuhr`. Based on a test script by Christian Fischbach (fishbach).
- **Expected:** XP only: 12 : 10, period 1, steady. XD only: one home penalty row showing 2 (minutes), steady, guest dark (no player number on the wire); `--reference` sends the reference script's original XD bytes for comparison. Garbage: see
  [CONNECTING.md](CONNECTING.md#garbage-on-the-scoreboard-or-an-unexpected-horn) (turn the Dupont plug: DN is the header pin nearer J1; socket pins 4 = DP, 5 = DN).

## 7. If something does not work

| Observation | Check |
|---|---|
| Service does not start | `journalctl -u stadionuhr -n 50` |
| Scoreboard shows nothing | Transmitting enabled? Original control unit unplugged? `ls -l /dev/serial0` |
| Clock and score work, penalties do not | `ls -l /dev/ttyAMA3`, warning in the log, line `dtoverlay=uart3` in `/boot/firmware/config.txt` |
| Random segments or an unexpected horn | line test (above), then [CONNECTING.md](CONNECTING.md#garbage-on-the-scoreboard-or-an-unexpected-horn) |
| Port busy | is your own script still running? `sudo fuser -v /dev/serial0` |
| Scoreboard shows 0:00 instead of the time of day | Pi has no network or the time is not synchronized: `timedatectl` |
| Boot screen: logo upside down | `sudo ./deploy/splash.sh --sense cw`, then `sudo reboot`; sideways: check the rotation in the app, then run the script again |
| Display wrong way round in the enclosure | Admin > Bildschirm drehen 180°, then check touch at all four corners (if touch is off target: does `~/.config/labwc/rc.xml` have `<touch ... mapToOutput="DSI-1"/>`? Run `./deploy/kiosk.sh`, restart) |
| Translation bar, mouse pointer or white screen in kiosk | run `./deploy/kiosk.sh` again, restart; in Chromium `chrome://policy` must show `TranslateEnabled = false`; the pointer only disappears if the address contains `?kiosk=1` (`cat ~/.local/bin/stadionuhr-kiosk`) |

Please send logs and observations to the project maintainers (GitHub Issues), ideally with a photo of the scoreboard.

More details: [INSTALL.md](INSTALL.md).
