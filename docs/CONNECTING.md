English | [Deutsch](CONNECTING.de.md)

# Connecting everything: scoreboard, display, lights, speakers, phones, hockey-online, Eisplan

One page for everything the StadionUhr connects to. Install the software first ([INSTALL.md](INSTALL.md)). All addresses,
names and keys below are placeholders: replace `192.168.1.50`, `<hostname>`, `<token>` and the feed address with your own.
Where something was not tested on a real device it says **not verified on hardware**.

![Everything that connects to the StadionUhr](connecting-network.svg)

Contents:
[1. The ANNAX scoreboard lines (XP and XD)](#1-the-annax-scoreboard-lines-xp-and-xd) |
[Garbage on the scoreboard or an unexpected horn](#garbage-on-the-scoreboard-or-an-unexpected-horn) |
[2. The display](#2-the-display) |
[3. Audio out to the hall mixer](#3-audio-out-to-the-hall-mixer) |
[4. Show lights (Daslight) and hall light (Shelly)](#4-show-lights-daslight-and-hall-light-shelly) |
[5. Bluetooth: the Pi as a speaker](#5-bluetooth-the-pi-as-a-speaker) |
[6. Phones: operator, trainer page, emergency sheet](#6-phones-operator-trainer-page-emergency-sheet) |
[7. hockey-online](#7-hockey-online) |
[8. Eisplan (ice schedule)](#8-eisplan-ice-schedule) |
[9. Scripts and the API](#9-scripts-and-the-api)

## 1. The ANNAX scoreboard lines (XP and XD)

The ANNAX scoreboard is driven by two serial lines, 9600 baud 8N1, a 5 V TTL UART (measured by Christian Fischbach (fishbach)). The transistor stage on the interface board drives the 5 V TTL line from the Pi's 3.3 V TX:

| Line | Carries | Pi pin (physical header pin) | Device in the software |
|---|---|---|---|
| **XP** (XP 280) | clock, score, period, horn | pin 8, GPIO14 (TX) | `/dev/serial0` |
| **XD** (XD 280) | penalties | pin 7, GPIO4 (UART3 TX) | `/dev/ttyAMA3` |

The pins are those of [HARDWARE.md](HARDWARE.md#wiring); the signal itself is described in [PROTOCOL.md](PROTOCOL.md). The Pi
never drives an ANNAX wire directly: an interface board (a two-transistor stage on perfboard, one transistor per line) sits between the 3.3 V pins and the
two panel sockets, which take the ANNAX plugs.

![Wiring: Pi header, interface board, ANNAX sockets](connecting-wiring.svg)

| Header pin | Signal | Goes to |
|---|---|---|
| 2 and 4 | 5 V | 5 V for the display and for the communication (interface board); the two pins are bridged on the board |
| 6 | GND | ground for the display |
| 9 | GND | ground for the communication (interface board) |
| 8 | GPIO14 (TX) | transistor stage of the XP line |
| 7 | GPIO4 (UART3 TX) | transistor stage of the XD line |

The communication has its own ground pin (9), separate from the display ground (6), on purpose: current swings from the display must not disturb the interface electronics. For +5 V that was not easy to separate, so pins 2 and 4 are bridged on the board. This was designed by Christian Fischbach (fishbach).

**Send only.** In game operation the Pi never receives. The interface board is a transmit-only transistor stage, so no GPIO is needed
for direction control. This also means the signal assistant and the telegram recording do not work with this board; for
recording you need a separate receiver (see [SIGNAL-ASSISTANT.md](SIGNAL-ASSISTANT.md)).

**Software side.** `deploy/install.sh` sets `enable_uart=1` (XP on the mini UART, `/dev/serial0`) and `dtoverlay=uart3` (XD on
`/dev/ttyAMA3`) in `/boot/firmware/config.txt` and needs one reboot. Check with `ls -l /dev/serial0 /dev/ttyAMA3`. The service
is started as `stadionuhr serve --port /dev/serial0 --xd-port /dev/ttyAMA3`.

**Variant: a USB-to-TTL serial adapter (5 V level) on the XD line** (recommended when you cannot use UART3; galvanically isolated is better, and it
needs no wiring on the Pi header). Use the fixed name of the adapter in `/etc/systemd/system/stadionuhr.service`:

```
ExecStart=... serve --port /dev/serial0 --xd-port /dev/serial/by-id/usb-<adapter> --no-log
```

then `sudo systemctl daemon-reload && sudo systemctl restart stadionuhr`. If the XD port is missing the service only warns.

**Connect it safely.**

1. Switch the Pi off. Unplug the **original controller** (XP 280, and XD 280 if you use it): two transmitters must never be
   active on one line. **Never connect a Pi GPIO directly to an ANNAX line.**
2. Plug the ANNAX cables into the sockets engraved XP and XD.
3. Power up. The service sends from every start. The switch **An die Tafel senden** (Admin > System) turns sending off until the
   next start.
4. Start a game: the board shows the clock, score and penalties. Test the horn. If nothing arrives, check DP (socket pin 4) and DN (socket pin 5) of each line
   of each line, that the original controller is unplugged, and `journalctl -u stadionuhr -f`.

The KFV pin numbering is an open
point listed in [HARDWARE.md](HARDWARE.md#open-points). Transmit was verified on both lines on a real board; the connector pin
numbering is not covered by this page. A first test with a second person: [TEST-AM-PI.md](TEST-AM-PI.md). Going back to the
original controller: switch the Pi off, unplug the StadionUhr, plug the controller back in.

### Garbage on the scoreboard or an unexpected horn

Random segments on the board, or a horn nobody pressed, mean the board reads noise or wrong bits: the wiring is the first
suspect, the software the last (the encoder sends the same bytes as the reference script). Work through these steps in order and
stop at the first one that fixes it. Never run two things on one line: unplug the original controller first.

1. **Pi checks** (SSH or a terminal on the Pi):
   - `ls -l /dev/serial0` points to the UART of the XP line (`ttyS0` or `ttyAMA0`). For XD: `ls -l /dev/ttyAMA3`.
   - `cat /proc/cmdline` must not contain `console=serial0,115200` or `console=ttyS0,...`: a serial console would write
     boot text onto the XP line. Remove it with `sudo raspi-config` (Interface Options, Serial Port: login shell **No**).
   - `systemctl status serial-getty@ttyS0.service` must be inactive or disabled
     (`sudo systemctl disable --now serial-getty@ttyS0.service`).
   - `pinctrl get 4,14` must show exactly this (with `dtoverlay=uart3`):
     ```
      4: a4    pn | hi // GPIO4 = TXD3
     14: a5    pn | hi // GPIO14 = TXD1
     ```
     `hi` is the correct idle level of a UART output (the line idles high). `ip` or `no` instead of `a4` / `a5` means the pin is
     not a UART output.
   - `stty -F /dev/serial0` must show `speed 9600 baud`, `cs8`, `-parenb`, `-cstopb` (9600 8N1). Same for `/dev/ttyAMA3`.
2. **Line test.** It sends fixed telegrams and nothing else, so what the board shows depends on the wire only.
   - In the panel: **Mehr > Admin (PIN) > System > Leitungstest**. Choose XP, XD or both and press **Test starten**. Normal sending
     pauses while it runs and resumes after **Stopp**, when you leave the page, after 5 minutes or after a restart. It does not
     start while a game is on the board or the clock runs, and it never sends the horn.
   - From a shell, without the app: `sudo systemctl stop stadionuhr`, then `python3 tools/line_test.py` (`--xp-only`,
     `--xd-only`; Ctrl+C stops), then `sudo systemctl start stadionuhr`. The script refuses to start while the service runs.
   - **XP only:** the board shows the score **12 : 10** and period **1**, steady (telegram `62 3f 31 32 3f 31 30 31 3f 3f 20 03`
     every 2 s). The same bytes as the app's encoder makes for 12 : 10, period 1.
   - **XD only:** a real penalty pair from the app's encoder every 2 s: `67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03` (home, row 1 = 2,
     a 2:00 minor) and `68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03` (guest dark), 14 ms apart. The XD board shows **one home penalty row
     with a 2** (two minutes), steady, not counting down; the guest side is dark. The wire has no player number, so no 12 appears.
     (`tools/line_test.py --reference` sends the original XD bytes of the reference script instead, `62 3f 3f 41 ...`: not a
     valid telegram, its picture is unknown; use it only to compare.)
   - **Both:** XP first, the XD pair 1 s later. If XP alone is right and both is not, look at the XD cable.
   - Garbage, flicker or a horn during the test: the problem is on the line, continue with step 3. A steady, correct picture means
     the wiring is fine and the cause is elsewhere (another transmitter on the line, the original controller still plugged in).
3. **Fuse and plug.** Check that the board's fuse is not switched off. Then turn the 2-pin Dupont plug on the interface board
   (J3 for XP, J4 for XD) around by 180 degrees and run the line test again. **DN is the header pin nearer J1**, DP the one
   further away ([interface-board.md](interface-board.md)). A reversed pair gives garbage or a horn.
4. **Socket pin numbers.** At the board's socket the line is **pin 4 = DP** and **pin 5 = DN**. A cable on the wrong pins, or a
   cable end swapped, gives the same symptoms. Do not touch the pin with +24 V.
5. **Multimeter.** With the Pi on and no telegram running (service stopped, line test not running), the voltage from DP to
   DN is about **+5 V** at idle. Around 0 V, or a negative value, means a reversed pair, a missing 5 V or a broken wire. During
   the line test the voltage drops in short bursts.

Still wrong after step 5: send a photo of the board, `journalctl -u stadionuhr -n 50` and the line test result to the project
maintainers (GitHub Issues).

## 2. The display

The Waveshare 10.1-DSI-TOUCH-A connects with its **DSI ribbon** to the Pi's DSI connector (the Pi 4 has one, DSI1). Its power
cable goes to the **interface board**, which passes the 5 V through; it is not plugged onto the Pi's header. The display's 5 V comes from pins 2 and 4 and its ground from pin 6, through the board. The
panel is a portrait display (800 x 1280), so the software rotates it:

1. `/boot/firmware/config.txt`, section `[all]`: `dtoverlay=vc4-kms-v3d` and
   `dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a`, then reboot ([INSTALL.md](INSTALL.md#4-display-settings-configtxt)).
2. Run `./deploy/kiosk.sh` once and reboot: the panel opens full screen at boot and the touch input follows the rotation.
3. Admin > System > logo card > **Bildschirm drehen** > 90 or 270 degrees.

A **second screen** (an HDMI monitor or TV as a big scoreboard) shows the same board: on the panel open **Mehr > Anzeige**, or open
`http://<hostname>.local:8080/panel#board` in a browser on that screen and tap **Vollbild** (full screen). A browser that is not
paired sees only the live board, which is exactly right for a viewer screen.

## 3. Audio out to the hall mixer

The music and the horn sounds play from the Pi through the **USB audio adapter** (3.5 mm jack, then a 3.5 mm to RCA cable to the
mixer). The panel picks the adapter as the output device (Admin > Sounds > **Ausgabe**); the service needs `mpv` and a running
PipeWire session (the installer enables lingering for this). Check with Admin > Sounds, the test tone, or `POST
/api/sound/test_tone`. Details: [SOUND.md](SOUND.md). Not verified on hardware: the sound process on a real Pi is listed under
"What must be verified on the Pi" in that document.

## 4. Show lights (Daslight) and hall light (Shelly)

Both are optional and need the Pi on the same network as the lights. More detail, the rules and the protocol: [LIGHTS.md](LIGHTS.md).

**Daslight (show lights).** The Pi is one more remote for the Daslight 5 laptop, like the phone app. The laptop stays.

1. Put the Pi and the Daslight laptop in the same subnet (Daslight opens its remote port only on its own address). Give the
   laptop a DHCP reservation, for example `192.168.1.20`.
2. Admin > **Licht** > **Daslight-PC**: tap **Suchen**, pick your laptop (or type its IP address) and **Speichern**.
3. Under **Zuordnung** assign the Touch buttons of your show to the roles goal celebration (**Torjubel**), **Tor Links**, **Tor Rechts**,
   **Mitte** and **Strafbank Heim**, and use **Test** per role. Add the entrance cues under **Einlauf-Tasten**.
4. Switch on **Licht-Automatik** for each game on the Licht page (it is opt-in per game).

![Daslight setup in Admin > Licht](screenshots/admin-licht.png)

**Shelly (hall light).** A Shelly relay behind the wall switch in the speaker booth lets the panel switch the hall light (on the
entrance and goal cues). It is local HTTP only, no cloud, no account.

1. Wire the Shelly behind the wall switch (a qualified electrician for mains wiring). The wall switch keeps working.
2. Join the Shelly to the rink Wi-Fi and give it a fixed address (a DHCP reservation, or a static IP in the Shelly).
3. Admin > Licht > **Hallenlicht (Shelly)**: enter the IP address (for example `192.168.1.60`), the generation (Shelly 1 or 1PM is
   Gen 1; Plus, Pro and newer is Gen 2 and up), the channel (0 for a single-channel relay) and the password if the Shelly has
   one. Save, then **Testen**.
4. Set up the webhook so a press of the wall switch shows on the panel at once: in the same card create the webhook address
   (shown once, `http://192.168.1.50:8080/api/light/hall/hook/<secret>`) and enter it as an action (Gen 1) or webhook (Gen 2 and
   up) in the Shelly. See [LIGHTS.md](LIGHTS.md#webhook-from-the-shelly). The Pi itself should keep a fixed address
   ([INSTALL.md](INSTALL.md#9-wi-fi-at-home-and-at-the-rink)), because the Shelly calls it by address.

Not verified on hardware: the Daslight protocol and the Shelly calls were developed against a simulator and the documented
interfaces; follow the rink test in [LIGHTS.md](LIGHTS.md#rink-test-first-time-in-the-hall) the first time in the hall.

## 5. Bluetooth: the Pi as a speaker

The Pi can be a **Bluetooth speaker** (A2DP sink, visible as **Stadion**): a phone connects and its music plays through the same
output into the arena, with the game rules applied (muted while the clock runs, ducked under horns).
Not verified on hardware: the tests use a strict fake of BlueZ.

1. Once, on the Pi: `cd ~/StadionUhr && ./deploy/bluetooth.sh`. It installs BlueZ, the PipeWire Bluetooth plugin and
   `python3-dbus-next`, sets the name `Stadion`, and adds the service user to the group `bluetooth`. Run it again after an
   update. `--remove` takes the audio rule out again.
2. Pair at the **panel only**: Musik > **Bluetooth / Handy** > **Neues Handy koppeln**. The Pi is visible for 2 minutes. On the
   phone choose "Stadion"; compare the six digits the panel shows with the phone, tap **Annehmen** (accept) at the panel and
   "Pair" on the phone.
3. Later the phone reconnects by itself, or from the panel with **Verbinden**. One phone at a time. **Trennen** (disconnect) and
   **Entfernen** (remove, deletes the pairing) are in the same box.
4. Play music on the phone. Back, play/pause and forward work from the panel when the phone offers AVRCP; title and artist show.

A Bluetooth speaker as an **output** (the Pi playing to a speaker over Bluetooth) is not part of the panel: use the USB audio
adapter and cable ([section 3](#3-audio-out-to-the-hall-mixer)), or a mixer or amplifier with its own Bluetooth input. Details and
troubleshooting: [SOUND.md](SOUND.md#bluetooth-optional).

## 6. Phones: operator, trainer page, emergency sheet

Anyone on the rink network can open `http://<hostname>.local:8080` (or the IP address) and sees the **live board**. Operating
needs pairing, always started at the panel:

* **Operator phone or tablet** (timekeeper, music): Admin (PIN) > **Fernbedienung** shows a QR code. Scan it with the phone
  camera; the device may then operate the game. Each code works once. The list **Gekoppelte Geräte** shows the paired devices,
  **Alle trennen** removes them all. A laptop under another address (for example after a fixed address change) is paired again.

  ![Pairing phones in Admin > Fernbedienung](screenshots/admin-fernbedienung.png)

* **Trainer phone:** on the panel (or an operator phone) use **Trainer-Handy koppeln**: a QR code, valid once and for 10 minutes,
  needs no PIN. The phone opens the trainer page: it starts only **Training**, **Freier Lauf** and **Eiskunstlauf** from an
  untouched board, controls the music (playlists, volume, own playlists) and the hall light, and nothing else. A running game
  blocks it. The page can be installed as a home-screen app, and it stays paired. The trainer page is shown in
  [SCREENS.md](SCREENS.md#trainer-phone).
* **Ice master page** (`#eismeister`, Mehr > **Eismeister**): the phone page for music, free skate, ice disco, horn and light,
  for paired phones. Admin > Fernbedienung also offers a fixed **Eismeister-Link** (a bookmark) for the ice master's computer;
  whoever knows it can operate the system, so do not hand it on.
* **Emergency sheet:** Admin > **Notfall-Zugang** > **Notfall-Blatt erzeugen**. If the touch panel ever fails, the printed sheet
  (a QR code, optionally with the Wi-Fi QR code) turns any phone, tablet or laptop on the hall Wi-Fi into an operator. Keep it in
  the timekeeper's booth. See [NOTFALL.md](NOTFALL.md).

Paired devices are revoked in Admin > Fernbedienung. `.local` names do not resolve on some Android devices: use the IP address
printed on the sheet, and give the Pi a fixed address.

## 7. hockey-online

[hockey-online](https://hockeyonline.app) is a separate, online scorekeeping app. The StadionUhr works without it. When both are
used, they are connected in two ways, both started by the timekeeper at the panel:

1. **Read channel.** The StadionUhr reads the game from hockey-online's public routes with plain HTTPS GET requests: teams,
   colours, crests, lineups and the live events. It never writes anything over this channel. On the pregame page tap the
   **HockeyOnline** button, enter the link of the game's live page or the game id (the sheet **Spiel verbinden**), and tap **Verbinden**.
2. **Relay link as the timekeeper device.** The scorekeeper shows a **link code** in hockey-online (eight characters, shown as
   `XXXX-XXXX`, valid 10 minutes, single use). Type it into the eight boxes of **Remote-Punktrichter** in the same sheet (two groups of four with a fixed dash between them; the dash is never typed, and a pasted code with any kind of dash fills the boxes too). The StadionUhr then reports the game clock, the
   period starts and ends, goals, penalties, timeouts and goalkeeper changes to the scorekeeper's app over one WebSocket. **Stadionuhr trennen** disconnects.
   After the final hockey-online ends the link by itself, seconds after the last entry got its answer. When the
   scorekeeper ticked **Für die nächsten Spiele behalten**, the link stays instead and waits: the next scoresheet on that
   computer takes it over with **Stadionuhr übernehmen**, without a new code, however long the gap is. The StadionUhr never
   ends a link by itself, neither after a time nor for a **Neues Spiel** or another preset on the board. (The one
   exception: a link made by an offer whose scoresheet is not final yet, see below.)
   A link that waits like this, or was left behind because the scorekeeper closed the browser too early, does not block the
   next game: the StadionUhr lists the venue's games (it offers none by itself), one tap offers a game, and the scorekeeper's
   accept replaces the old link. To type a new code in the sheet, tap **Trennen** first. A forgotten link ends
   at hockey-online, at most 24 hours after the final, and the field is free again. A scoresheet that was never set to
   Final keeps its link: tap **Trennen**.

Needs only an outgoing internet connection (HTTPS and WebSocket); nothing connects in. The Pi stores the link token in its
configuration file (mode 0600), never logs it and never shows it. If the relay is not reachable, results are kept and resent. Full
data flow, reliability and test games: [ARCHITECTURE.md](ARCHITECTURE.md#connection-to-hockey-online). The routes for scripts
are in [API.md](API.md). Not verified on hardware: the relay link was developed against the documented protocol; test it with a
test game before a real one.

**Enrolling the StadionUhr as a hockey-online device (once).** For league games with a seat, hockey-online can link the
StadionUhr without a code per game (hockey-online's device offers, D151, described below). For
that the StadionUhr is registered once: the hockey-online operator runs a script that binds the device to this rink's venue
and prints a one-time **enrollment code** (16 characters, valid 24 hours, single use). In **Admin > System >
HockeyOnline-Gerät** (PIN required) type the code and tap **Anmelden**. The card then shows the name the operator gave the
device and the venues hockey-online bound it to. The device token is stored like the link token (configuration
file, mode 0600, never logged or shown, in a backup only with secrets). **Gerät abmelden** signs the device out at hockey-online
and deletes the token here; if hockey-online already blocked the device, the token is deleted here too. If the answer to
**Anmelden** is lost (no answer after the code was sent), the code may be used up: ask the operator for a new one. If
hockey-online cannot be reached when signing out, the card offers **Nur hier entfernen**: the token goes from the Pi, but the device stays enrolled at hockey-online
until the operator blocks it. Without enrollment nothing changes: the code per game always works.

**Link without a code (offers).** An enrolled StadionUhr offers itself to the matching hockey-online game; nobody types a
code. It looks for the game when you adopt an Eisplan entry or tap **Start** in the Eisplan column of the Start page, when a
mode tile switches to a game mode, when the pregame page opens, and by itself every 10 seconds (#322: no tap needed, pregame
and during the game). It compares the two teams and the start time with today's games at this rink (the **Spielort** and the
venue names the device was enrolled with, the watched leagues in Admin > Datenquellen, the same list as **Heute in ...**) and needs
a synchronised clock. The pregame shows a dialog over the top of its middle column, **Spiel auf Hockey Online gefunden im
<Stadion>**; it is not modal and leaves the setup row and **Spiel beginnen** free. Once the game began the dialog never opens by
itself: a small **HO** mark beside the strength chip shows that something is pending (blue: a game found, yellow: waiting for the
scorekeeper, red: declined), and a tap on it opens the dialog while the clock is stopped. While the clock runs the mark cannot be
tapped, and an open dialog closes at once when the clock starts (main loop decisions after the review of PR #346).

- **The venue's game:** one strong match of the two teams, or (owner decision 2026-12-12) the venue's game offers itself at
  once. In the pregame (or before the first period) that is, at the device's venue: a live game that started within the last
  30 minutes (the scorekeeper often starts on hockey-online first); else the game scheduled next within 90 minutes (a live game
  that started longer ago loses to it: at a changeover the previous game may still be live on HockeyData; two scheduled games
  within 15 minutes of each other are no clear game); else a live game that started within the last 4 hours. Once a period was
  played, only the live game the board's teams match. A dismissed or declined game never blocks the next one; the dialog reads **Wartet auf den Punktrichter** with
  **Abbrechen** (withdraws the offer; not offered again by itself) and **Code eingeben**. The scorekeeper accepts in the
  hockey-online app with one click (the app shows the device name and the venue). Then the dialog closes, the pregame card reads
  **Verbunden mit dem Punktrichter**, and the StadionUhr is linked exactly as after a typed code (nothing from before the link is
  sent). Offer early: the link only carries what happens after it.
- **The game the scorekeeper opened (#382, no typing):** when a scorekeeper opens a game of this venue in hockey-online (pregame or
  live), the clock hears of it within about a minute (it asks hockey-online which games are open for this device; nothing to
  type, no game id). With exactly one such game, one field set up, the field free and the board fresh (the pregame, or no
  period played yet) the offer goes out at once: **Angeboten: A gegen B, 10:30**. In every other case (two or more games, a game
  already running on the board, several fields) the games wait as large buttons at the top of the HockeyOnline sheet and in the
  dialog, **HockeyOnline wartet: A gegen B, 10:30**, and one tap offers the game (with several fields one button per field; a game
  names its field when the scorekeeper chose one). Never offered by itself: a game that was declined, taken or closed with
  **Abbrechen** (also after a restart, with a wrong time too). In doubt the game waits for that one tap as well (#402): while
  another game is linked that is neither final nor of a past day, when the scorekeeper chose another field than this clock's,
  while the list of **Spiel suchen** is open, while the clock is not synchronised, and for a game that was already played on
  this clock. After a code the clock often does not know which game it was: then the games the scorekeepers have open right
  after it, and for 12 hours every game that is live or had started by then, wait for one tap. A game the scorekeeper's app
  last showed more than 10 minutes ago is ignored. A game hockey-online refuses does not hold back the board's own game. A
  hockey-online without this function (it answers 404) costs one request every 10 minutes. When the old game on
  the board is final or of a past day, the offered game replaces it and the board takes its teams, but never over names you
  typed; a game that is running or still to come is never replaced. When the clock starts, or a score, a penalty or a name
  changes while the game is being read, nothing is taken over. Typing a code, a link or a game id (**Spiel verbinden**) moved into the fold **Weitere Optionen** of the
  HockeyOnline sheet.
- **Several games, no clear one:** the dialog lists them, each with **Stadionuhr verbinden** (one tap offers it). **Abbrechen**
  closes the dialog for these games (nothing is sent; they are neither listed nor offered by themselves again).
- **Declined by the scorekeeper:** **Punktrichter hat abgelehnt** with **Erneut anbieten** (a new offer) and **Abbrechen**.
- **Mit Hockey Online verbinden** in the Modus menu (**Spielmodus ändern**, also while the game runs) reads the schedule again (at
  most once every 30 seconds) and offers the venue's game, or lists the games; a dismissed or declined game is only listed, a tap
  offers it. The clock, the score and the mode stay.
- **Team names:** an offer nobody tapped (the 10 second look, the venue's game) never changes the board's names: hockey-online's
  teams are taken only by a tap, or in the pregame over the default names (**Heim**/**Gast**) and over the names a finished or
  past linked game put there. Once a period was played, no
  offer touches the names.
- **No game at all, or a clock that is not synchronised:** no dialog. Use the code path (**Code eingeben**, or the sheet).
- **Refused by hockey-online:** the pregame card says why (the venue does not fit this device, the game is not within 90 minutes
  before its start, hockey-online cannot verify the game, too many offers today, another device was linked). **Mit Code verbinden**
  stays possible. **Spiel suchen** (also in the HockeyOnline sheet) lists the games again. The 10 second look does not post a
  refused game again for 5 minutes (one that did not get through: 1 minute).
- **More than one field (Anzahl Felder 2 or 3, hockey-online D156):** the offers are per field. Nothing is offered by itself (the
  board's teams name no field's game); the dialog lists the games with one button per free field (**Feld B**), and each offer
  names its field. A field with a link, an open offer or an ending link is not free; a game offered on one field is not listed for
  another. A field whose link waits for the next scoresheet is free for one tap. **Neues Spiel** withdraws the open offers and ends no link; a field that falls away withdraws its offer. A
  hockey-online without per-field offers refuses them: then the fields use the code for 10 minutes (one field keeps working
  as before).

The schedule is read at most every 15 minutes, and every minute only while a field is free and a game at the venue is expected
(starting within 90 minutes, or live); the 10 second look itself uses the stored list and sends nothing. An open offer is asked
every 10 seconds; with two or three fields each is asked every 16 or 24 seconds (at most 7.5 requests a minute), and a
**Retry-After** of hockey-online holds the next request back.

While an offer is open the StadionUhr asks hockey-online every 10 seconds (an offer lives at most 2 hours); the link is handed over
once. If that answer is lost, or the offer is gone, the card just disappears and the code path works as before. A reset or a new game
withdraws the offer and ends a link that came from an offer (like **Stadionuhr trennen**), but only while that scoresheet is not final in hockey-online (the new game would otherwise write into the old scoresheet): sign it first when the link is meant to stay. Once it is final the link stays, like one made by a code; setting up another game from the Eisplan, a Start tap or a mode tile does the same, also without a reset: the old offer is withdrawn,
or the old link ended, before the new game is offered. A link that arrives just after a new game began, or while a code link is on, is ended at the relay right
away, and pairing with a code withdraws an open offer. While the relay is offline the end waits for the connection, and the new game is offered once it went through. A game the scorekeeper declined, or whose link ended or got lost, is not offered again by itself; the StadionUhr remembers this and its link
for two days, also across a restart. The game is also read (teams, lineups) by its id, like **Verbinden** in the sheet does, unless the
operator linked a game already (a tap on a game in the list replaces it; a read link whose game is final or of a past day, Berlin time, is stale and yields to an automatic offer on a fresh board; a game of a coming day stays); when the offer's game is over, that read link goes too. Operators and admins only; a viewer or a
trainer phone never triggers an offer. Test and practice games are never offered. Not verified on hardware or against the real
hockey-online: tested against a local fake of its routes.

## 8. Eisplan (ice schedule)

The Eisplan shows today's ice schedule (training, games, public skating) from an **ICS calendar feed** and offers entries to
adopt into a game or mode. It needs a public `https` calendar address (an iCal link of your club's calendar); the Pi refreshes it a
few times a day and keeps the last good copy for offline use.

1. In your calendar service create the iCal (ICS) link of the ice calendar. **Treat it as a secret**: such links usually contain a
   private key.
2. Admin > **System** > card **Eisplan**: paste the address, for example `https://example.invalid/calendar/<secret>.ics`, and save.
   The address is never shown again after saving; **Entfernen** deletes it.
3. The panel shows **Eisplan heute** (today's schedule) on the pregame page, the full day view on the **Eisplan** tab, and the rest of today and tomorrow in the Eisplan column of the start page. Entries can be taken over into the game with **Aus dem Eisplan übernehmen**; on the start page one tap on a slot starts the mode of its age group, like the mode tile; a game of today is taken over with both teams and the planned start when the board is untouched.

Rules: host names only (no IP addresses), public addresses only (names that resolve to private or loopback addresses are
refused). A broken entry in the feed is skipped without failing the refresh. A configuration backup without secrets keeps the
current address; a restore that imports secrets replaces it, so set the address again afterwards. The feed format, aliases of club
names and the refresh rules are in [EISPLAN-ANALYSE.md](EISPLAN-ANALYSE.md).

## 9. Scripts and the API

Scripts, and Claude on your own computer, use **API tokens**: Admin > **API-Zugriff** > name the token > **Erstellen**. The token is
shown once; copy it. A token can do everything the admin can, without the PIN, so keep it private and revoke it (**Widerrufen**) when it
is no longer needed. **Sicherung herunterladen** downloads the configuration as a ZIP (without PIN and tokens).

![API tokens page](screenshots/admin-api.png)

```bash
export STADIONUHR_URL=http://192.168.1.50:8080
export STADIONUHR_TOKEN=<token>
curl -H "Authorization: Bearer $STADIONUHR_TOKEN" $STADIONUHR_URL/api/admin/state
```

Every route is in [API.md](API.md). An API token cannot start an update or shut the Pi down.
