English | [Deutsch](schematics.de.md)

# ANNAX and Telenorma circuit diagrams: sheet by sheet summary

A summary of 17 circuit diagram sheets of the ANNAX scoreboard electronics made by Telenorma (Telefonbau und Normalzeit): the CAS
control boards, the input station boards for the ANNAX 280XP game clock panel and the 280XD penalty time panel, the display
blocks and the power supply. A full redraw of every schematic is not practical, so each sheet is given as a short description with
the parts and signals that could be read. Block drawings and key facts are redrawn; whatever could not be read is marked
**unreadable in source**. The sheets are for the older ANNAX 220 family; the 280 series uses related boards.

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware.

| Sheet | Drawing number and title | Subject |
|---|---|---|
| 1 | 306-40.0203.6300, ANNAX 220 K Blockschaltbild Anzeige | block diagram of the display |
| 2 | 325-4.0203.6300, ANNAX 220 K Anschlußbelegung | connections, see [connections.md](connections.md) |
| 3 | 11.3887, Maßbild ANNAX 220 C | housing dimensions, see [mechanical-dimensions.md](mechanical-dimensions.md) |
| 4 | ANNAX 220 L Anschaltung XD-XS (Aug. 1979) | connection of XD and XS, see [connections.md](connections.md) |
| 5, 6 | ANNAX 220 DL Blockadressierung | display versions and addressing, see [display-groups.md](display-groups.md) |
| 7 | Sz 11.2182, Eingabe XD Tastenfeld CAS-XD | key matrix and penalty digits of the XD input station |
| 8 | Sz 11.2148, ANNAX 220 Eingabesteuerung CAS-EX | input station controller schematic |
| 9 | Bp 11.2148, Eingabesteuerung CAS-EX | component layout and solder side of that board |
| 10 | Sz 11.2121, Mikroprozessorsystem 1, MPS1-CPU | microprocessor central unit |
| 11 | Sz 11.2156, MPS1 Stromversorgung und Interface | power supply and interface of the microprocessor system |
| 12 | Sz 11.2142, Computergesteuertes Anzeige-System CAS-S4 | interface card for the penalty times |
| 13 | Bp 11.2124, Anzeigeblock Punktanzeige PA-L | component layout of the point display block |
| 14 | Sz 11.2131, Segmentanzeige SA-L | schematic of the segment display block |
| 15 | Bp 11.2131, Anzeigeblock Segmentanzeige SA-L | component layout of that block |
| 16 | Sz 11.3518, Netzteil NT3A / NT10A | power supply |
| 17 | Alphanumerisches Anzeigesystem ANNAX, Eingabe XD (June 1979) | description page of the XD input station and the 220 D displays |

## Sheet 1: block diagram of the ANNAX 220 K display

The CAS-S3 and the CAS-A3 board, the power supply NT/8A (handwritten: "Netzteil 8 Ampere +24 V") and rows of display modules.
The CAS-S3 terminals are +24V, 0V, L1, L2, DP, DN, UP, UM, HP, HM and the row address a, b (Zeilenadresse).

![Block diagram of the ANNAX 220 K](images/block-220k.svg)

*Redrawn from ANNAX 220 K block diagram 306-40.0203.6300 for documentation and repair.*

Legend of the sheet: x1 interference suppression kit for display and lighting only when needed (Entstörsatz, nur bei Bedarf);
1 start/stop display add-on, 2 timeout display add-on, 4 lighting add-on (Zusatzeinrichtung); * horizontal address
(Horizontaladresse); 24 pin ribbon cable with plug. The mounting note reads "Mittig zur unteren Montageschiene, der oberen Zeile befestigen. Befestigungslöcher der Beleuchtung verwenden!" (read as: fix it centred on the lower mounting rail of the upper row; use the lighting's mounting holes). Handwritten (blue): PA = point display, SA = segment display, SEG = display segment.

## Sheet 7: XD input station key field CAS-XD (Strafzeit)

* Key matrix: eight rows R0 to R7 and four columns C0 to C3, plus the SHIFT line (SH). The keys are drawn as T1 to T29; which key sits
  where is partly unreadable in source. Handwritten marks read "T10 = 1", "T11 = 2" and "T12 = 3".
* Display drivers: JC1, JC3, JC4 and JC6 are UDN2981 (source drivers), JC2 and JC5 are 4515, JC7 is a 4511 (BCD to 7 segment).
* Displays: A1 is a TIL 702 (the legend writes "7-SEG Anzeigen") with the segments a to g, and A2 to A5 and A21 to A32 are further
  7-segment displays, each with a 100 ohm resistor (32 x 100 ohm).
* Connector: ribbon plug 2 carries the bus, with pins up to 50: D16 to D1, C0 to C3, R7 to R0, SH (pin 36), 0 V (pin 50), +5 V (pin 49) and B0 to B3.
  Ribbon plug 1 has only PC1 (pin 21) and the e, f and g lines (pins 32 and 30). The 50 pin count is inferred from pin 50 on plug 2; the sheet does not state it. Pull-ups 2 x 68k and 68k.

## Sheet 8 and 9: CAS-EX input station controller

The same board serves several input stations; a bridge table on the sheet says which jumpers are needed:

| Input station | Jumpers |
|---|---|
| ANNAX XD | Br1 (A-B) and Br2 |
| ANNAX XF | none |
| ANNAX XP | Br1 (A-C) and Br3 |
| ANNAX XA | none |
| ANNAX XT | none |

The schematic shows the microprocessor system MPS1-CPU (96 pin connector) and MPS1-SI (64 pin connector) joined by 34 pin ribbon
connectors, 5 V logic, a 24 V input, the data pair DP/DN with the lines ST/SP and ST, the key lines R0 to R7, C0 to C7, SH, CNTL,
A0 to A3 and D1 to D16, BCD decoders (4511, 4514, 74LS42) and ULN2003 drivers. Handwritten: "Spielzeit" (game time).
Component layout (sheet 9): UART/USART 8251 (JC1), 8255 (JC2), 8155 (JC3), CPU 8085 (JC4), 8212 (JC5), EPROMs 2716 (JC6, JC7),
RAM 2114 (JC10 to JC13), 8279 (JC17), 4514 (JC25), a DC/DC converter SMR 51.5-7 and a 1000 uF 35 V capacitor; handwritten "R40
fehlt" (R40 missing). The solder side is shown as a mirrored track layout.

## Sheet 10 and 11: microprocessor system MPS1

* **MPS1-CPU:** 8085 microprocessor with ROM/RAM and I/O devices, address and data bus on the 34 pin ribbon connector. The legend of the sheet lists the devices: JC1 8251, JC2 8255, JC3 8155, JC4 8085 (the CPU), JC5 8212, JC6 and JC7 2716 (alternatively 2758),
  JC8 LS138, JC14 LS153, JC9 LS04 and JC10 to JC13 2114. The CPU crystal Q1 is 6.144 MHz.
* **MPS1-SI (power supply and interface):** a DC/DC converter SMR 51.5-7, a 78M12 regulator, 4566 and 4520 counters, an **8279**
  keyboard and display controller (JC3) with the lines RL0 to RL7, SHIFT, CNTL, RS0 to RS3, A0 to A3 and B0 to B3, a ULN2003 driver
  and an optocoupler **6N137** (JC2) fed by a BCY59 transistor stage with 270 ohm and 120 ohm resistors from the lines RP and RN.

## Sheet 12: CAS-S4 interface card for the penalty times

Handwritten title: "Interface Karte Strafzeiten". The card has a UART (handwritten: "UART RCVR XMTR"), a 1.8432 MHz crystal with
a 4007 and counters as baud rate source, an optocoupler (JC1, listed as 4371 in the parts legend of the sheet; not a 6N137) behind terminal 1 (DP, DN), terminals 1 to 3, a 24 pin and a 14 pin
ribbon holder and decoders marked SF, HU, ETX and ZA. ETX is the end character (0x03) that [PROTOCOL.md](../PROTOCOL.md) also reports. HU is probably
"Hupe" (horn). The meaning of SF and ZA is unreadable in source. The outputs are the horizontal address HA to HF, A to D and V.

## Sheets 13 to 15: display blocks

* **Point display PA-L (Bp 11.2124):** 15 lamps in a 3 x 5 matrix, ICs 4028 (JC1, JC2), 4075 (JC4), 4011 (JC5, JC7), 4049 (JC6), 4001 (JC3),
  a TIP130 power transistor, a ZPD12 zener, switches S1 and S2 (28 V 0.1 A), +24 V supply. Handwritten: "Start/Stop Anzeige".
* **Segment display SA-L (Sz 11.2131, Bp 11.2131):** seven lamps (7 x 28 V 0.1 A) driven by a TIP130 (T1). Two 4028 decoders (JC1, JC2)
  compare the lines HA to HF with the address set on the switches S1 and S2; a 4013 (JC3) and a 4001 (JC4) form the set/clear logic.
  The supply is +24 V with +12 V made by a 1.2 k resistor and a ZPD12 zener. Truth table of the sheet (input B, A):

| B | A | Function |
|---|---|---|
| L | L | Löschen (clear) |
| L | H | Setzen (set) |
| H | L | Löschen (clear) |
| H | H | Löschen (clear) |

Both blocks use a 24 pin ribbon plug with 0V, +24V, A to F, HA to HF and V. All resistors not marked are 0.1 W.

## Sheet 16: power supply NT3A / NT10A

Mains 200 V or 240 V, 50 Hz (terminals R, Mp, SL) to a transformer UI 75a-11 (UI 60a-21), fuse T 1.25 A (T 0.63 A), bridge E1110 (F1210),
fuse M10 A (M4A) and a 4700 uF 40 V capacitor (2200 uF 40 V) to the output +24 V and 0 V (28 V to 20 V). Values in brackets are for the
NT 3A, those without brackets for the NT 10A. The housing is of protection class II (schutzisoliertes Kunststoffgehäuse).

## Sheet 17: XD input station description page

The page "Alphanumerisches Anzeigesystem ANNAX, Eingabe XD" (June 1979, sheet 1) shows the XD panel with the groups for Disziplinarzeiten,
Strafzeiten, Auszeiten and Satzanzeigen, and the display versions I to III of the 220 D (see [display-groups.md](display-groups.md)). Behind the drawing
a typed description is visible but unreadable in source.

## What this means for the StadionUhr

Both receiving boards that could be read feed the data pair through series resistors into the LED of an optocoupler (a 6N137 on the MPS1-SI, a part
listed as 4371 on the CAS-S4). That is how a current loop style input looks, not a high impedance RS-485 receiver. The sheets do not state the signal level, so
this is a pointer and not a result: it matters for the open point "RS-485 versus a current loop" in [HARDWARE.md](../HARDWARE.md). Measure before you build.
