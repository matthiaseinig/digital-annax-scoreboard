English | [Deutsch](README.de.md)

# ANNAX and Telenorma ice hockey scoreboard hardware: reference

This section documents the original **ANNAX** scoreboard and stadium clock hardware that the StadionUhr replaces: the
**ANNAX 280XP** game clock control panel, the **ANNAX 280XD** penalty time panel (Strafzeit), and the **Telenorma CAS-S3**
board inside the scoreboard (the maker's plate reads "TN Telenorma, Made in West Germany"). It is written for club
technicians and makers who run an ice hockey scoreboard with this older equipment and want to understand it, repair it or
drive it from their own hardware. German names are kept where they are labels on the device, written like this:
"Strafzeit (penalty time)", "Löschen (clear)".

> **Disclaimer.** StadionUhr is an independent community project. It is not affiliated with, endorsed by, or supported by
> ANNAX or Telenorma (or their successors). Trademarks belong to their owners, and the names are used only to identify
> compatible hardware.

Everything here was recreated from the owner's own photos and from the owner's paper copies of manufacturer documents and
hand notes. The scans and handwritten notes themselves are not published: tables, text and diagrams were rewritten and
redrawn. Where the source could not be read, the text says **"unreadable in source"** or **"unclear in source"** instead of
guessing. The documents are for older models of the same family (ANNAX 220 DE/DS, 220 K, 220 L, 220 D, 270 D1) next to
the 280 series in the photos, so details can differ on a particular board.

## Index

| Page | What it covers |
|---|---|
| [control-panel-280xp.md](control-panel-280xp.md) | ANNAX 280XP game clock control panel: photo, key chart T1 to T15, key layout drawing |
| [penalty-panel-280xd.md](penalty-panel-280xd.md) | ANNAX 280XD penalty time panel (Strafzeit): photo, keys, program switch, how it works |
| [cas-s3-board.md](cas-s3-board.md) | Telenorma CAS-S3 board: photos of both sides, connectors, parts, layout drawing |
| [connections.md](connections.md) | System overview, plug pinout, cable lengths, wiring of the 220 DE/DS, 220 K and 220 L, horn relay |
| [display-groups.md](display-groups.md) | Display groups, versions I to III, horizontal address of display blocks |
| [schematics.md](schematics.md) | Sheet by sheet summary of 17 circuit diagram pages: boards, parts, signals, power supply |
| [mechanical-dimensions.md](mechanical-dimensions.md) | Housing dimension drawing of the ANNAX 220 C display |
| [rink-wiring.md](rink-wiring.md) | Wiring of one rink: distribution box Verteiler 1, diode plugs XD and XS, the cable plug |
| [reverse-engineering.md](reverse-engineering.md) | How the serial protocol was analysed (oscilloscope, breadboard), to repeat it on your own board |
| [../interface-board.md](../interface-board.md) | Build guide for the Raspberry Pi interface board |

Related documents: [PROTOCOL.md](../PROTOCOL.md) (the serial protocol), [HARDWARE.md](../HARDWARE.md) (parts and wiring of the StadionUhr),
[../../captures/](../../captures/) (recorded telegrams) and [reverse-engineering.md](reverse-engineering.md) (method and safety plan).

## Cross-check with PROTOCOL.md

The key names and numbers match [PROTOCOL.md](../PROTOCOL.md), with these differences that were left as they are:

* PROTOCOL.md explains the key T4 "Normalzeit" as "standard period length". The company name Telenorma stands for
  "Telefonbau und Normalzeit", and the CAS-A3 board is called "Normalzeitkarte", so "Normalzeit" most likely means the
  time of day (standard time) here. The key chart only gives the word.
* PROTOCOL.md lists the minute keys of the XD 280 as 2, 3, 4, 5, 10. The photo shows 2', 3', 5' and 10' (no 4').
* DN and DP in these documents are the data line and its reference as the drawings name them. The line is a 5 V TTL UART (not RS-485), measured by Christian Fischbach (fishbach).
* HARDWARE.md lists the pin numbering of the ANNAX socket as an open point. The connector pinout is in [connections.md](connections.md).
