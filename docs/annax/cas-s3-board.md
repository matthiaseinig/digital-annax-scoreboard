English | [Deutsch](cas-s3-board.de.md)

# Telenorma CAS-S3 board (scoreboard control board)

The **Telenorma CAS-S3** is a control board from inside an ANNAX ice hockey scoreboard and stadium clock. It receives the data
from the control panels (the [ANNAX 280XP](control-panel-280xp.md) and [280XD](penalty-panel-280xd.md)) and drives the lamps
of the clock and the score. The board in the photos carries the type CAS-S3 and the number **11.2134 Dv 2 A.4**; the solder side
reads Dv.1 A4. A second board, the CAS-A3 (Normalzeitkarte, key arrangement NM, NH, Lö on the front), is plugged to it.

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware.

![Telenorma CAS-S3 board, component side, with the UART, CMOS logic, 2200 uF capacitor and terminal blocks](images/telenorma-cas-s3-board-component-side.jpg)

![Telenorma CAS-S3 board, solder side, with a bodge wire](images/telenorma-cas-s3-board-solder-side.jpg)

## What is on the board

| Item | Detail |
|---|---|
| Label | "Tastenanordnung auf CAS-A3" with NM, NH, Lö (key arrangement on the CAS-A3) |
| Ribbon headers | two, marked "Zeit" (time) and "Zeile Ergebnis" (score row) |
| Edge connector | 64 pin, to the CAS-A3 (Normalzeitkarte, standard time board) |
| UART | Intersil IM6402 |
| Logic | Motorola MC14xxx CMOS (MC14050, MC14078, MC14071, MC14511, MC14011, MC14013 and others) and an RCA CD4049 |
| Optocoupler | HP 6N139 (8 pin, next to the 2200 uF capacitor) |
| Capacitor | 2200 uF 40 V electrolytic (Elko) |
| Terminal blocks | Kl1 to Kl3, marked HM, HP, UM, UP, DN, DP, 24V, 0V |
| Jumper headers | St1 and St3 marked +24V / 0V / +24V; St2 (on the left, next to St1 on the right) marked L1 / L2 / NF3 (rotated print, reading approximate) |
| Bodge wire | one wire link (Drahtbrücke) on the solder side |

The terminals are the same as in the connection drawing of the 220 K: **Kl.1** connects the input station (control panel),
**Kl.2** takes the clock or minute pulse and **Kl.3** drives the horn (+24 V, maximum 2 A). See [connections.md](connections.md).

![Layout of the CAS-S3 board, component side](images/cas-s3-board-layout.svg)

*Redrawn from the owner's photo of a Telenorma CAS-S3 board for documentation and repair.*

## Notes

* The IM6402 is a UART, which fits the serial telegram of [PROTOCOL.md](../PROTOCOL.md). The board that receives the penalty
  data is the CAS-S4 (see [schematics.md](schematics.md), sheet 12).
* The jumper functions of St1 to St3 and the meaning of the individual IC positions are unclear in source. St2 is not a 24V / 0V header like St1 and St3.
