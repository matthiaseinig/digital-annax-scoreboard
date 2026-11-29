English | [Deutsch](control-panel-280xp.de.md)

# ANNAX 280XP game clock control panel (Bedientasten Eingabe XP)

The **ANNAX 280XP** is the game clock control panel of an ANNAX ice hockey scoreboard and stadium clock, built by Telenorma. The timekeeper
uses it to start and stop the clock, set the time, score and period, and sound the horn. It carries the Telenorma logo
("TN Telenorma, Made in West Germany") and works on 24 V DC. It sends the clock, score, period and horn telegrams that
[PROTOCOL.md](../PROTOCOL.md) describes (the "XP 280" line). This page is about the panel itself.

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware.

![ANNAX 280XP game clock control panel in its black carrying case, with the key chart "Bedientasten Eingabe XP" in the lid](images/annax-280xp-game-clock-control-panel-with-key-chart.jpg)

The panel sits in a black carrying case. The lid holds the printed key chart "Bedientasten Eingabe XP" with the Telenorma
logo, the type "ANNAX 280XP", the fields Fabr. Nr. and A-Nr. (both empty on this unit), "Betriebsspannung 24 V" (operating
voltage 24 V DC), "Made in West-Germany" and the number 37373.4 A3.

## Front panel

* Left strip: the round display connector **ANZEIGE/BOARD** (the cable to the scoreboard) with a **START/STOP** button below it.
* Middle: a row of four keys, a small LCD with sport icons, the letters A and B and clock symbols, the keys **MIN** and
  **SEC**, a lower row of five keys (the two outer ones are arrows), and two white keys marked **HEIM** (home) and **GAST** (guest).
* Right strip: **SHIFT**, the horn key, the green **START** and red **STOP** lamps and the large start/stop key.

## Key chart

| Key | German label | English | Remark |
|---|---|---|---|
| T1 | Löschen | Clear | |
| T2 | Sportart | Sport mode | |
| T3 | Vorwärts/Rückwärts | Count up/down | |
| T4 | Normalzeit | Time of day | see the note in [README.md](README.md) |
| T5 | Minuten | Minutes (MIN) | |
| T6 | Sekunden | Seconds (SEC) | |
| T7 | Hupe | Horn | |
| T8 | Aufschlag HEIM | Serve home | |
| T9 | Auszeit HEIM | Timeout home | |
| T10 | Spielabschnitt | Period | |
| T11 | Auszeit GAST | Timeout guest | |
| T12 | Aufschlag GAST | Serve guest | |
| T13 | Ergebnis HEIM | Score home | |
| T14 | Ergebnis GAST | Score guest | |
| T15 | Start/Stop | Start/stop | with the START and STOP lamps |
| SHIFT | SHIFT | Second function | combined with another key |

The key chart is redrawn here, with the German labels in brackets:

![Key layout of the ANNAX 280XP with keys T1 to T15 (Bedientasten Eingabe XP)](images/key-layout-280xp.svg)

*Redrawn from the key chart in the lid of the ANNAX 280XP carrying case for documentation and repair.*

## Connector

The display connector is the round 6 pin connector described in [connections.md](connections.md). On the older 220 K the pins
are +24 V (1), stop (2), start (3), data DRP (4), data DRN (5) and 0 V (6).

## Notes

* The 280XP has no keys for penalties and the 10 Min lamps. Those come from the [280XD](penalty-panel-280xd.md).
* How the keys map to telegrams is in [PROTOCOL.md](../PROTOCOL.md).
