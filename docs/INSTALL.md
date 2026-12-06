English | [Deutsch](INSTALL.de.md)

# Installation guide: from an empty SD card to a running board

This is the one complete install guide. It takes you from a shopping list through a blank microSD card to a StadionUhr that
boots straight into the touch panel and drives your ANNAX scoreboard. It takes about an hour, most of it waiting for
downloads. Build the hardware first ([HARDWARE.md](HARDWARE.md)); the software can be installed and tested on the Pi before
it ever sees a scoreboard.

**Safety first.** The StadionUhr sends to the scoreboard from every start of the service. Do not connect it to the ANNAX
cables while the original controller is still plugged in: two transmitters must never be active on one line. Install and
test with the Pi on your desk, connect the board last ([CONNECTING.md](CONNECTING.md)).

Related guides: [UPDATING.md](UPDATING.md) (new versions, rollback), [CONNECTING.md](CONNECTING.md) (scoreboard, lights,
speakers, phones, hockey-online, Eisplan), [SCREENS.md](SCREENS.md) (every screen of the app).

Contents:
[1. What to buy](#1-what-to-buy) |
[2. Flash the SD card](#2-flash-the-sd-card) |
[3. First boot](#3-first-boot) |
[4. Display settings](#4-display-settings-configtxt) |
[5. Bootstrap: get the code and install](#5-bootstrap-get-the-code-and-install) |
[6. Kiosk](#6-kiosk-the-panel-at-boot) |
[7. Boot splash](#7-boot-splash-with-your-club-logo) |
[8. First start and Admin](#8-first-start-and-admin) |
[9. Wi-Fi at home and at the rink](#9-wi-fi-at-home-and-at-the-rink) |
[10. Club logo](#10-club-logo) |
[11. Connect the scoreboard](#11-connect-the-scoreboard) |
[12. Shutting down](#12-shutting-down-from-the-panel) |
[13. Optional extras](#13-optional-extras) |
[14. Troubleshooting](#14-troubleshooting)

## 1. What to buy

The full parts list with example products is in [HARDWARE.md](HARDWARE.md#parts-list-bom). For the software you need at
least this on the desk:

* A **Raspberry Pi 4 Model B**, 4 GB, with the official USB-C supply (5 V 3 A).
* The **Waveshare 10.1-DSI-TOUCH-A** touch display with its DSI ribbon cable. Its power cable goes to the interface board,
  which passes the 5 V through; the display is not plugged onto the Pi's GPIO header. The board gets 5 V from header pins 2 and 4 and ground from pins 6 (display) and 9 (communication) as described in [HARDWARE.md](HARDWARE.md#wiring).
* The **interface board** (a two-transistor stage on perfboard, one transistor each for XP and XD) with the two panel sockets, and a **USB audio adapter**
  for the music. For a first test the Pi, the display and the interface board are enough.
* A **microSD card**, 16 GB or more, from a name brand (the Pi is switched off by cutting the power, so a good card matters),
  and a card reader.
* A computer with [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
* The Wi-Fi name and password of the network at the rink, or a LAN cable.
* For the rink, optional: a Windows laptop with Daslight 5 for the show lights, a Shelly relay for the hall light, a phone
  for Bluetooth music. See [CONNECTING.md](CONNECTING.md).

## 2. Flash the SD card

1. Open Raspberry Pi Imager. Choose the device **Raspberry Pi 4**.
2. Choose the operating system **Raspberry Pi OS (64-bit)**, the Debian 13 "Trixie" release with the desktop (the kiosk
   needs the desktop session, labwc). Debian 12 "Bookworm" also works with kernel 6.12 or newer.
3. Choose your SD card as the storage.
4. When the Imager offers **OS customisation**, choose **Edit settings** and fill in:
   * **Hostname**: for example `stadionuhr`. The Pi will be reachable as `http://stadionuhr.local:8080`.
   * **Username and password**: for example the user `pi`. Any user works; the installer registers the service for the
     user that runs it. Choose a password you can keep.
   * **Wi-Fi**: the name (SSID), password and country of the network you are on now (home or rink). More networks can be
     added later ([section 9](#9-wi-fi-at-home-and-at-the-rink)).
   * **Services**: enable **SSH** (password authentication), so you can log in from your computer.
   * **Locale**: your time zone and keyboard layout.
5. Write the card.

## 3. First boot

Put the card in the Pi, connect the display (DSI ribbon) and power, and wait for the first boot (a few minutes). From your
computer, log in:

```bash
ssh pi@stadionuhr.local
```

Use your own user and hostname. If the name does not resolve, look up the Pi's IP address in your router. Without a
screen on the Pi you can also reach the panel through an SSH tunnel (`ssh -L 8080:localhost:8080 pi@<pi-address>`, then open
`http://localhost:8080`): a browser on `localhost` of the Pi counts as the panel and may operate.

## 4. Display settings (config.txt)

The Waveshare 10.1-DSI-TOUCH-A is a portrait panel (800 x 1280). The driver is already part of the Raspberry Pi OS kernel,
nothing needs downloading. It only has to be switched on. Edit the boot configuration:

```bash
sudo nano /boot/firmware/config.txt
```

Under the `[all]` section at the end of the file, make sure these two lines exist:

```
[all]
dtoverlay=vc4-kms-v3d
dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a
```

`vc4-kms-v3d` is the graphics driver (usually already there) and the panel overlay needs it. The Pi 4 has one DSI connector
(DSI1), which is the default; the option `dsi0` selects DSI0 on the Pi 5 and the Compute Module. Save, then reboot:

```bash
sudo reboot
```

The desktop now appears on the panel, in portrait. The software rotates it to landscape later ([section 8](#8-first-start-and-admin)).

`deploy/install.sh` does not edit these lines; it only prints a hint when it does not find the panel overlay. It does edit
three other lines: `enable_uart=1` for the XP line, `dtoverlay=uart3` for the XD line and `core_freq_min=500` (the XP line's baud rate follows the core clock, which must not drop when the Pi is idle) (a backup is saved as
`config.txt.stadionuhr.bak`).

## 5. Bootstrap: get the code and install

The repository is public, so cloning needs no login. One command clones it into `~/StadionUhr` and starts the installer. Run
it as your normal user, **not** with `sudo`:

```bash
curl -fsSL https://raw.githubusercontent.com/matthiaseinig/digital-annax-scoreboard/main/deploy/bootstrap.sh | bash
```

`deploy/bootstrap.sh` installs `git` and `curl`, clones the repository (or, when `~/StadionUhr` already exists, brings it up
to date: a fast-forward on a branch, or the newest release tag when the checkout sits on a tag), and runs `deploy/install.sh`.
`STADIONUHR_DIR` and `STADIONUHR_REPO` select another folder or repository.

Or step by step:

```bash
cd ~
git clone https://github.com/matthiaseinig/digital-annax-scoreboard.git StadionUhr
cd StadionUhr
./deploy/install.sh
```

What `install.sh` does (it is safe to run again):

| Step | What |
|---|---|
| Packages | `python3-venv`, `python3-pip`, `git`, `curl`, `mpv` (music), `pulseaudio-utils`, `python3-mutagen`, GPIO helpers |
| Python | a virtual environment `.venv` in the repository, the project installed into it |
| Permissions | adds your user to the `dialout`, `gpio` and `audio` groups, enables lingering so the audio session runs without a login |
| Serial ports | sets `enable_uart=1`, `dtoverlay=uart3` and `core_freq_min=500` in `config.txt` (XP on `/dev/serial0`, XD on `/dev/ttyAMA3`) |
| Time | enables `systemd-timesyncd` (NTP): the Pi has no battery clock, the board shows the time of day only once the system clock is synchronised |
| Name | makes sure `avahi-daemon` runs, so `http://<hostname>.local` works |
| Service | installs the systemd service `stadionuhr` (starts at every boot), the polkit rule (Wi-Fi, the update and log sync units, power-off and restart), the update units and the network helper |

At the end it prints the address of the panel, for example `http://192.168.1.50:8080`. Reboot once so the group rights and the
UART overlay take effect:

```bash
sudo reboot
```

Check that the service runs and both serial ports exist:

```bash
systemctl status stadionuhr
journalctl -u stadionuhr -f      # live log, kept in RAM
ls -l /dev/serial0 /dev/ttyAMA3  # both ports must exist after the reboot
```

The log is kept in RAM; every 2 minutes the new lines are copied to `/var/log/stadionuhr/stadionuhr.log` on the card, so the
card sees as few writes as possible. Recording the telegrams (`--log` in `/etc/systemd/system/stadionuhr.service`) is off in
game operation; for measuring use the signal assistant ([SIGNAL-ASSISTANT.md](SIGNAL-ASSISTANT.md)).

From a laptop in the same network open `http://<pi-address>:8080`. A laptop first sees only the live board. The touch panel
itself, and devices paired through Admin > Fernbedienung (remote control, a QR code), can operate it.

## 6. Kiosk: the panel at boot

To make the Pi boot straight into the full-screen panel, run once as your user:

```bash
cd ~/StadionUhr
./deploy/kiosk.sh
sudo reboot
```

`kiosk.sh` writes the Chromium kiosk launcher and the autostart entry, hides the mouse pointer and the translate bar,
installs `wlopm` (display off after the screensaver) and `wlr-randr` (rotation), and maps the touch input to the DSI output
(`<touch mapToOutput="DSI-1"/>` in `~/.config/labwc/rc.xml`; another output: `TOUCH_OUTPUT=HDMI-A-1 ./deploy/kiosk.sh`). It
is safe to run again. To undo it: `./deploy/kiosk.sh --remove`.

What the kiosk does for a clean start:

* It opens `/panel?kiosk=1`; with this parameter the panel hides the mouse pointer. A Chromium policy file
  (`/etc/chromium/policies/managed/stadionuhr-kiosk.json`) switches off the translate bar and the password manager. Check on
  the Pi with `chrome://policy`.
* The compositor gets an invisible cursor theme from its first frame (`~/.icons/stadionuhr-none`, set in
  `~/.config/labwc/environment`) and Chromium a black browser theme, so the start shows no pointer and no white frame.
* Chromium starts at once on a local loading page ("Wird geladen" with running dots, your logo) that polls the server every
  0.5 s and opens the panel as soon as it answers.
* The saved rotation is applied before Chromium starts. The display switches off after the screensaver (default 30
  minutes; a touch wakes it).
* Every step of the launcher is in the journal: `journalctl -b -t stadionuhr-kiosk -o short-monotonic`. To check a start
  on the Pi, film it and run `./deploy/boot-report.sh > boot-report.txt` (read-only).

## 7. Boot splash with your club logo

Without this step the Pi shows the firmware rainbow, kernel text, the Raspberry Pi Plymouth splash and briefly the desktop
before the panel. `deploy/splash.sh` replaces them with black and your logo, already rotated. Do it after you set the rotation
([section 8](#8-first-start-and-admin)):

```bash
cd ~/StadionUhr
sudo ./deploy/splash.sh
sudo reboot
```

Options:

| Option | Meaning |
|---|---|
| `--rotate 0\|90\|180\|270` | rotate the logo (default: the rotation saved in Admin). The splash is painted on the portrait panel, so a landscape setup needs 90 or 270 |
| `--sense cw` | the logo starts upside down: turn the other way (remembered; `--sense ccw` restores the default) |
| `--logo FILE` | use this PNG or SVG file (SVG needs `rsvg-convert`) (default: the logo uploaded in Admin, then the neutral default logo) |
| `--text "Wird geladen"` | the loading text under the logo (at most 24 characters, remembered; `--no-text` removes it) |
| `--remove` | undo everything the script added (`sudo ./deploy/splash.sh --remove && sudo reboot`) |

What the script changes (each run replaces only its own changes, a second run changes nothing):

1. `/boot/firmware/config.txt`: `disable_splash=1` in a marked block (no rainbow).
2. `/boot/firmware/cmdline.txt` (stays ONE line): adds what is missing of `quiet splash loglevel=3 logo.nologo
   vt.global_cursor_default=0 consoleblank=0 plymouth.ignore-serial-consoles`. It aborts without touching the file when the
   line has no `root=` or is more than one line.
3. A Plymouth theme `stadionuhr`: black, the logo in the middle (at most 60 % of the short side), and the loading text with
   running dots. With an initramfs (the default on Bookworm and Trixie) the script rebuilds it (about a minute) and checks
   the result with `lsinitramfs`.
4. The desktop before Chromium: lines for the wallpaper (`pcmanfm`) and the taskbar (`wf-panel-pi`) in
   `/etc/xdg/labwc/autostart` are skipped for a user who has `~/.config/stadionuhr/no-desktop` (written by `kiosk.sh`).
   After a `sudo apt full-upgrade` that replaced this file, run the splash script again.
5. The panel driver chain in the initramfs (a marked block in `/etc/initramfs-tools/modules`) and `DeviceTimeout=15` in
   `/etc/plymouth/plymouthd.conf`, so the splash does not show twice.

Copies of the changed files from before the first run are in `/var/lib/stadionuhr/splash/*.orig` (root only, for a manual
restore). A logo you upload later in Admin only reaches the splash when you run the script again. `--remove` takes out only
what the script added; later changes by `install.sh`, `raspi-config` or apt stay.

## 8. First start and Admin

On the panel, the start page offers the game modes (Standard, youth, friendly, Hobby, training) and the music modes. Every
screen is explained in [SCREENS.md](SCREENS.md).

![Start page](screenshots/start.png)

Open **Mehr** (More), then **Admin**. The default admin PIN is **0000**; the panel reminds you to change it. Change it now
under Admin > System (this also closes all other admin sessions).

![Admin page](screenshots/admin.png)

**Rotate the display to landscape.** The panel is physically portrait. Admin > **System**, in the logo card, **Bildschirm
drehen** (rotate screen): choose **90 degrees** or **270 degrees**, whichever puts the picture upright for your mounting. The
touch input rotates with it once `kiosk.sh` has run and the Pi has been restarted once; later changes need no reboot. If you
used the splash script, run it again afterwards so the logo is rotated correctly.

**Other settings you will touch:**

| Where | What |
|---|---|
| Admin > System | PIN, "An die Tafel senden" (the Pi sends to the scoreboard from every start; this switch turns it off until the next start), version, club logo, screensaver, venue, Eisplan, hockeydata key |
| Admin > WLAN | Wi-Fi, fixed address (the Update card is under Admin > System, [UPDATING.md](UPDATING.md)) |
| Admin > Licht | Daslight laptop, light roles, Shelly hall light |
| Admin > Sounds | sound library, tiles, playlists, event music ([SOUND.md](SOUND.md)) |
| Admin > Fernbedienung | QR code to pair a phone as an operator |
| Admin > API-Zugriff | API tokens for scripts ([API.md](API.md)) |
| Admin > Notfall-Zugang | print the emergency sheet (below) |

**The clock on the board.** The Pi has no battery clock. The board shows the time of day (when no game runs) only once the
system clock is synchronised, so the Pi needs a network after every start. Check with `timedatectl` (`System clock
synchronized: yes`). Without a network the board shows 0:00 and Admin > System says "Uhrzeit nicht synchronisiert".

**Print the emergency sheet** (Admin > Notfall-Zugang > "Notfall-Blatt erzeugen"). If the touch panel ever fails, the printed
sheet turns any phone, tablet or laptop on the hall Wi-Fi into an operator (game, music, light, modes; settings still need the
PIN). Pair a laptop with a printer first (Admin > Fernbedienung, or the SSH tunnel above), generate the sheet, optionally
enter the Wi-Fi name and password (then a Wi-Fi QR code is added; both stay in the browser and are not sent to the Pi), print
it on A4 or A5 and keep it in the timekeeper's booth. The code is shown only once; a new sheet makes the old one invalid. The
sheet names the Pi by `http://<hostname>.local:8080` and by its current IP address. The club's instructions are in
[NOTFALL.md](NOTFALL.md).

## 9. Wi-Fi at home and at the rink

**Add Wi-Fi networks ahead of time.** The Pi can remember several networks, so you can set up at home and arrive at the rink
with the rink network already known. Add the rink network while you are still at home, either:

* in the terminal, with the text menu of NetworkManager:

  ```bash
  sudo nmtui
  ```

  choose **Edit a connection** > **Add** > **Wi-Fi**, enter the rink SSID and password, save; or
* on the panel under Admin > **WLAN**, tap **Netzwerke suchen** and pick the network (it works for WPA2, WPA3, WPA
  Enterprise (PEAP) and hidden networks via **Verstecktes Netzwerk**, but only a network in range can be scanned, so the
  terminal is the way to add the rink network from home). **Vergessen** deletes a saved network.

A new network is created as a provisional profile and only replaces an older one of the same name once it has connected, so a
typo in the password never costs you the working network. If you switch Wi-Fi off, or join another network, from a device
that is connected through that Wi-Fi, the panel asks for a confirmation first, because the connection may drop. The password
is handed to NetworkManager only; the app does not store or log it.

![Wi-Fi page](screenshots/admin-wlan-update.png)

**A fixed address.** The Shelly hall light calls the StadionUhr by address, and the emergency sheet prints it, so the Pi should
keep the same address. Admin > WLAN > card **Feste Adresse** (middle of the page above):

* **Diese Adresse behalten** fixes the address the Pi currently has from DHCP.
* **Adresse eingeben** takes an address from a private network (for example `192.168.1.50`), prefix, gateway and DNS.
* **Zurück zu DHCP** (back to DHCP) restores automatic addressing.

Every change is provisional: a second device must reach the StadionUhr at the new address within 90 seconds, and the gateway
must answer, otherwise the old setting returns by itself (a systemd timer does this, even if the app crashes, and
`stadionuhr-netpin-boot.service` does it after a power cut). On the touch panel a QR code appears; scan it with a phone on the
rink network. A laptop that started the change confirms automatically. A laptop paired under the old address must be paired
again under the new one. Better still, also reserve the address for the Pi in your router. While the game clock runs, no
change is possible. If the card says "Das Netzwerk-Hilfsprogramm ist nicht eingerichtet", run
`sudo ./deploy/install-units.sh "$(pwd)" "$(whoami)"` in the repository folder.

Security notes for the Wi-Fi card: polkit cannot limit rights to single connections, so the rule installed by `install.sh`
lets the service user create, change and delete any NetworkManager connection (the app itself only touches Wi-Fi profiles).
For WPA Enterprise without a CA certificate and domain of the login server the Pi does not verify the server; the API
accepts `ca_cert` and `domain_suffix` for that (the fields are not in the panel yet). Whether `nmcli` takes the password over
`passwd-file` reliably on the Pi is not verified on hardware.

## 10. Club logo

The app ships with a neutral default logo. Upload your club logo under Admin > **System** > **Vereinslogo
(Bildschirmschoner)**: a PNG or SVG of up to 2 MB. The screensaver and the boot splash use it. Run
`sudo ./deploy/splash.sh` again afterwards to put it on the boot splash.

The screensaver (black with the moving logo, after 10 minutes idle by default) protects the display from burn-in; a touch
wakes it and does not press anything underneath.

![Screensaver](screenshots/bildschirmschoner.png)

Team crests for the two teams of a game are separate: they come from the team library or from hockey-online.

## 11. Connect the scoreboard

When everything above works on your desk:

1. Switch the Pi off. Unplug the **original ANNAX controller** (XP 280, and XD 280 if you use it).
2. Plug the ANNAX cables into the XP and XD sockets of the housing (XP for clock and score, XD for penalties). The housing's
   engraving names them.
3. Power up. The StadionUhr sends from every start. Start a mode and a game; the board should show the clock, score and
   penalties. Test the horn.
4. If the board shows nothing, check DP (socket pin 4) and DN (socket pin 5) of each line and the troubleshooting list below.

To go back to the original controller, switch the Pi off, unplug the StadionUhr and plug the controller back in. The wiring
(pins, the interface board, the diagram) and everything else you can connect is in [CONNECTING.md](CONNECTING.md); the
procedure for a first test with another person is in [TEST-AM-PI.md](TEST-AM-PI.md).

## 12. Shutting down from the panel

The power button in the top bar (right of the clock; on a small screen at the top of the start page) opens a dialog with
**Neu starten** (restart) and **Herunterfahren** (shut down), so the Pi can be restarted, or switched off cleanly before the power
is cut. Each needs a press-and-hold of 1.5 seconds; with a game on the board (or a running clock) a switch must be turned on
first. The server saves the game, writes the log to the card (`stadionuhr-logsync.service`, a failure does not stop it), then runs
`systemctl poweroff` or `systemctl reboot`. Every open panel shows "Wird heruntergefahren" (shutting down) or "Wird neu gestartet"
(restarting). After **Herunterfahren** wait until the screen is black before you cut the power; during a restart leave the power
on. A game that was on the board is resumed with **Fortsetzen** afterwards. Both are refused while an update is installing.

* Only the panel itself (the Pi's own screen) and a browser with the PIN-unlocked admin area may do it. Trainer phones, paired
  remotes without the PIN, API tokens and other websites are refused (the button is hidden for them).
* The polkit rule from `install.sh` lets the service user power off and restart the Pi (`org.freedesktop.login1.power-off` and
  `org.freedesktop.login1.reboot`, nothing more of logind) and start `stadionuhr-logsync.service`. An update from the panel
  installs the current rule. After a manual `git pull` run `install.sh` again, otherwise the panel reports that it did not work.
* Both fail (the panel says so and goes back to normal) while another user, or root, has a login session on the Pi, for
  example an open SSH session. Log out there and try again. The reason is in `journalctl -u stadionuhr -e` ("poweroff
  refused" or "reboot refused").

## 13. Optional extras

* **Show lights and hall light** (Daslight, Shelly): [CONNECTING.md](CONNECTING.md#4-show-lights-daslight-and-hall-light-shelly)
  and [LIGHTS.md](LIGHTS.md).
* **Bluetooth speaker** (the Pi plays music from a phone): run `./deploy/bluetooth.sh` once, then see
  [CONNECTING.md](CONNECTING.md#5-bluetooth-the-pi-as-a-speaker). Not verified on hardware.
* **Faster boot:** `sudo ./deploy/fast-boot.sh --dry-run` shows which services it would switch off (`NetworkManager-wait-online`,
  `cups`, `cups-browsed`, `ModemManager`; `bluetooth` only with `--bluetooth`, never when you use the Bluetooth speaker).
  `sudo ./deploy/fast-boot.sh` does it, `--restore` undoes exactly that. SSH, Raspberry Pi Connect, NetworkManager and the
  `stadionuhr` service are never touched. Measure before and after with `systemd-analyze`.
* **Record unknown controllers:** the signal assistant, [SIGNAL-ASSISTANT.md](SIGNAL-ASSISTANT.md). It needs the receive
  wiring; in game operation the Pi only sends.
* **A USB-to-TTL serial adapter (5 V level) on the XD line:** [CONNECTING.md](CONNECTING.md#1-the-annax-scoreboard-lines-xp-and-xd).

## 14. Troubleshooting

| Problem | What to check |
|---|---|
| The panel stays black | The two `dtoverlay` lines of [section 4](#4-display-settings-configtxt), the DSI ribbon (the Pi 4 has one DSI connector), and `uname -r`: Bookworm needs kernel 6.12 or newer (`sudo apt full-upgrade`) |
| The picture is in portrait | Admin > System > logo card > Bildschirm drehen > 90 or 270 degrees |
| Touch does not match the picture | Run `./deploy/kiosk.sh` and reboot once; then rotate again |
| The logo is upside down at boot | `sudo ./deploy/splash.sh --sense cw` |
| The splash shows twice | Run `sudo ./deploy/splash.sh` again (it adds the panel driver chain to the initramfs, [section 7](#7-boot-splash-with-your-club-logo), item 5) |
| `/dev/ttyAMA3` does not exist | Reboot after `install.sh` (the `uart3` overlay needs it), then `ls /dev/ttyAMA*` |
| The service does not start | `journalctl -u stadionuhr -n 50 --no-pager`. A serial port can be used by one program at a time: stop any other script that holds it |
| The log says the XD port is missing | The service only warns. For a USB-to-TTL serial adapter on the XD line see [CONNECTING.md](CONNECTING.md#1-the-annax-scoreboard-lines-xp-and-xd) |
| `http://<hostname>.local:8080` does not open | Some Android devices do not resolve `.local`: use the IP address (printed by the installer and on the emergency sheet), and a fixed address |
| The board shows 0:00 instead of the time of day | The Pi has no battery clock: it needs network for NTP. Check `timedatectl` (`System clock synchronized: yes`) |
| The board shows nothing | The original controller is still on the line, DP or DN is connected wrong, or "An die Tafel senden" is off (Admin > System). Check `journalctl -u stadionuhr -f` |
| Clone fails | `git clone` needs a connection to GitHub. The repository is public and needs no login |
| The update is refused | The game clock is running, a game is in progress on the board or a tie awaits overtime (finish it first), the Pi cannot reach GitHub, or there are local changes in `~/StadionUhr`. See [UPDATING.md](UPDATING.md) |
| No sound, panel says "Kein Audio-Player (mpv) installiert" | `sudo apt install mpv` (the installer does this), and check the USB audio adapter. See [SOUND.md](SOUND.md) |
| Wi-Fi networks cannot be changed from the panel | `install.sh` installs the polkit rule that lets the service change Wi-Fi profiles (NetworkManager itself is part of Raspberry Pi OS); run it again |

To try the software without a Pi or a scoreboard, run it on a Mac or PC in mock mode, see [../CONTRIBUTING.md](../CONTRIBUTING.md).
