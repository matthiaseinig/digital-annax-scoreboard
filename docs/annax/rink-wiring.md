English | [Deutsch](rink-wiring.de.md)

# Rink wiring of an ANNAX scoreboard: Verteiler 1, diode plugs XD and XS, the cable plug

How the ANNAX ice hockey scoreboard and stadium clock of one rink (with Telenorma electronics) is wired to its control panels: the distribution box
**Verteiler 1** in the timekeeper booth (Zeitnehmerhäuschen), the diode plugs **XD** (penalty time, the ANNAX 280XD panel) and **XS**
(game time), the two clock feed cables and the round **ANZEIGE/BOARD** cable plug. Recreated from the owner's handwritten
wiring notes; the notes themselves are not published. Where the handwriting is unclear the text says so.

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware.

## The two feeder cables

Two cables run from the booth to the scoreboard, told apart by colour and by tally strokes marked on the wires:

| Cable | For | Wire | Meaning | Tally strokes |
|---|---|---|---|---|
| ROT (red) | XD, penalty time | red | +24 V | 1 dash |
| ROT | XD | SW (black) | 0 V | tally unclear in source |
| ROT | XD | | DN | 1 and 1 |
| ROT | XD | | DP | 2 and 2 |
| GELB (yellow) | XS, game time | | "+26 V" as written, most likely +24 V | 1 dash |
| GELB | XS | | 0 V | several strokes, count unclear in source |
| GELB | XS | | DN | 1 and 1 |
| GELB | XS | | DP | 2 and 2 |

The "+26 V" on the yellow cable is unclear in source: the manuals give 24 V, so a slip of the pen is likely.

## Verteiler 1 (distribution box 1)

![Verteiler 1: the six cores of the diode plugs XD and XS, joined to the red and yellow clock feed cables](images/verteiler-1-xd-xs.svg)

*Redrawn from the owner's handwritten Verteiler 1 notes for documentation and repair.*

The six cores of each diode plug (Diodenstecker):

| Pin | Core | XD signal | XS signal |
|---|---|---|---|
| 1 | Rosa (pink; "Braun" crossed out on the XD sheet) | +24 V | +24 V |
| 2 | Weiß (white) | "DN ES" and "DN/XS", unclear in source | not used (N/A) |
| 3 | Braun (brown) | "3/XS", unclear in source | ST/SP, noted "3/XD" |
| 4 | Grün (green) | DP | DP |
| 5 | Gelb (yellow) | DN | DN |
| 6 | Grau (grey) | 0 V (the label is unclear in source) | 0 V |

* The XD cores go to the red feed cable ("Zuleitung Uhr, Rot"), the XS cores to the yellow one ("Zuleitung Uhr, Gelb").
* Pin 3 is noted "3/XS" on the XD sheet and "3/XD" on the XS sheet. As read, the start/stop line ST/SP is shared between XD and XS.
* On the XD sheet DP is joined to a red core with 2 strokes, DN with 1 stroke and pin 6 with strokes that are unclear in source.
* On the XS sheet DP goes to the yellow cable with 2 strokes (GELB II), DN with 1 stroke (GELB I) and pin 6 with several strokes that are
  unclear in source; pin 3 (ST/SP, "3/XD") is not routed to the yellow cable. The pin, core and signal columns are reliable, the stroke counts less so.
* Splices are marked in the source by circled crosses.

## The XD connector sketch

![XD connector sketch with the core colours, next to its mirror image](images/xd-connector-solder-side.svg)

*Redrawn from the owner's hand sketch "XD-Anschluss" for documentation and repair.*

A hand sketch "XD-Anschluss, Lötseite unten" shows a round connector with **five pins** on a circle and a key notch at the bottom. There is **no
centre pin** in the sketch. The colours are Gelb at the top, Grün upper right, Rot lower right, Braun lower left and Grau upper left.

"Lötseite unten" is ambiguous: it can mean that the solder side is seen with the key at the bottom, or that the solder side faces down, which would
make the sketch the mating face. The sketch does not say which. The drawing therefore shows the sketch as drawn and, next to it, its mirror image
(left and right swapped, key still at the bottom). The five pins of the sketch also do not match the six pin pinout of [connections.md](connections.md)
(five pins on a ring plus pin 6 in the centre); whether the diode plug is a different connector is unclear in source.

How these colours map to the pin numbers of [connections.md](connections.md) is **unclear in source**: only Grün (DP) agrees with the colours of the
Verteiler sheet. The sketch has a Rot where the sheets have Rosa and Weiß. Do not rely on the colours; check each core with a meter.

## The cable plug (ANZEIGE/BOARD)

![Side view of the ANNAX cable plug with knurled coupling rings and a grey cable](images/annax-cable-plug-side-knurled-coupling-ring.jpg)

![Pin face of the ANNAX cable plug: five outer pins and one centre pin, a key in the shell](images/annax-cable-plug-pin-face-6-pole.jpg)

* The plug is a round metal connector with a knurled threaded coupling ring (two knurled rings are visible) and a grey cable with a
  black sleeve. The pin face shows **six pins**: five outer pins on an arc of about 240 degrees, spaced about 60 degrees apart, and one
  centre pin, and a key tab in the metal shell. That fits the pinout of [connections.md](connections.md) (pins 1 to 5 around, 6 in the centre).
  The owner's estimate of a 7 pole connector does not match: six pins are visible (likely, from one photo).
* The type: a round DIN style connector (pins on a 240 degree arc plus centre pin) with a screw coupling, in the style of Tuchel or
  Binder metal connectors. Likely, not certain: a moulded round emblem sits next to the lower left pin; it resembles a logo but is not legible
  enough to name the maker.
* **Mirror relationship:** the plug face in the photo is what you see when you look at the plug from the front. The pinout drawing in
  [connections.md](connections.md) is seen from the solder side, which is the back, so it is mirrored. With the key at the bottom, the solder side
  of the plug has pin 1 at the lower left and pin 5 at the lower right; the face has pin 1 at the lower right and pin 5 at the lower left.
* The photo was taken with the key at the right; turn it by 90 degrees clockwise to put the key at the bottom. The pin numbers are
  not printed on the insert (unreadable in source).

## Cross-check

* DN and DP match the data pair of [PROTOCOL.md](../PROTOCOL.md). The wiring notes do not say which wire is A or B.
* The XP side (game clock) and the XD side (penalty time) are two separate lines in [PROTOCOL.md](../PROTOCOL.md). Here the XD cable is called ROT and the XS
  cable GELB; the XS is the game time input of the 220 L system, which corresponds to the XP of the 280 series. That correspondence is an inference.
* [HARDWARE.md](../HARDWARE.md) says "ANNAX plugs are about 55 mm long". The photo does not allow a length to be read.
