English | [Deutsch](display-groups.de.md)

# ANNAX display groups, versions I to III and block addressing

An ANNAX ice hockey scoreboard and stadium clock with Telenorma electronics shows its data in **display groups** (Anzeigegruppen). The ANNAX 280XD
penalty time panel writes into them with the keys T12 to T19. This page describes the four display groups per team, the
three layout versions of the 220 D family and how a display block gets its horizontal address. Source: the 220 D input
station sheet (June 1979), the 270 D1 product information (May 1994) and the 220 DL addressing drawings.

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware.

## Display groups per team

| Group | Content (German original) |
|---|---|
| 1 | Strafzeiten (penalty times), in version I and III the first 10 Min lamp |
| 2 | Strafzeiten (penalty times), in version I and III the second 10 Min lamp |
| 3 | Strafzeit in Wartestellung (penalty time waiting) or Satzergebnisse und Spielernummern (set results and player numbers) |
| 4 | Satzergebnisse und Spielernummern (set results and player numbers) |

The panel sheet also names the uses Disziplinarzeiten (misconduct times), Strafzeiten, Auszeiten (timeouts) and Satzanzeigen (set displays).
On the 280XD, the group keys are home T16 to T19 and guest T12 to T15. PROTOCOL.md uses T16 and T17 (home) and T12 and T13
(guest) for the two 10 Min lamps, which agrees with groups 1 and 2 being the lamps in version III.

The sample on the 270 D1 drawing shows rows in the form "player number, minutes": home 2-10, 9-23, 8-33, 15-5 and guest
15-5, 2-10, 9-23, 12-5. The older June 1979 input station sheet has a different sample: home 2-10, 9-10, 8-2, 15-5 and guest 13-10, 8-10, 7-5,
12-15 (several digits on that sheet are hard to read).

## Versions

![The three display versions of the ANNAX 220 D](images/display-versions-i-ii-iii.svg)

*Redrawn from the ANNAX alphanumeric display system sheet (June 1979, input XD, displays 220 D) for documentation and repair.*

* **Version I:** two 10 MIN lamps (groups 1 and 2) and two groups with minutes and seconds (3 and 4), shown as mm:ss.
* **Version II:** three rows of two two-digit groups with a dash between them (number and time).
* **Version III:** two 10 MIN lamps and two groups of two digits (3 and 4). It is not for volleyball and tennis.

## Horizontal address of the display blocks

In the 220 DL system the display blocks, the segment display block **A22 SEG-L** and the point display block **PA-L**, are
addressed by a horizontal address (Horizontaladresse). It is set with two 8-way switches, S1 and S2, or solder bridges
(on the blocks). The address is a 6 bit binary number on the lines HA to HF, with HA as the least significant bit. The drawing
lists addresses 0 to 16 (16 is 010000).

* Version III uses the addresses 0 and 1 for the two 10 MIN lamps, 4 and 5 and 8 and 9 for the two penalty rows. The handwritten
  labels ("Strafzeit", "2 MIN", "5 MIN") next to the numbers are partly unreadable in source.
* Version I and II list the addresses 0 to 9 and 0 to 11 with the notes "Rückennummer" (player number) and "Strafzeit".
* The position of each switch (x = on or bridged, dot = off) for each address is unreadable in source and is not transcribed.

Handwritten notes on the block diagram of the 220 K explain the module abbreviations: PA = Punktanzeige (point display), SA =
Segmentanzeige (segment display), SEG = Anzeigesegment.
