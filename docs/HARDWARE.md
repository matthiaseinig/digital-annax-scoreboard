# Hardware: parts, wiring and the 3D-printed housing

This page lists everything you need to build one StadionUhr: the electronics, the wiring to the ANNAX board, and the
3D-printed housing with its steel ballast. For the software install see [INSTALL.md](INSTALL.md), for the signal on the
wire see [PROTOCOL.md](PROTOCOL.md), for how the pieces fit together see [ARCHITECTURE.md](ARCHITECTURE.md).

**Priority 1: the scoreboard must not be damaged or disturbed in game operation.** Read the wiring section before you
connect anything to an ANNAX cable.

Contents: [Device specs](#device-specs), [Parts list](#parts-list-bom), [Wiring](#wiring),
[The 3D-printed housing](#the-3d-printed-housing), [Checks and sources](#checks-and-sources).

## Device specs

| Part | Spec |
|---|---|
| Computer | Raspberry Pi 4 Model B, 4 GB, 64-bit Raspberry Pi OS (Trixie) |
| Display | Waveshare 10.1-DSI-TOUCH-A: 10.1 inch capacitive touch, 800 x 1280 panel on DSI. The panel is a portrait display; the software rotates it to 1280 x 800 landscape (Admin > System, logo card, "Bildschirm drehen", 90 or 270 degrees) |
| Scoreboard link | 9600 baud 8N1, 5 V TTL UART, send only. XP 280 line on `/dev/serial0` (GPIO14, header pin 8), XD 280 line on `/dev/ttyAMA3` (UART3, GPIO4, header pin 7) |
| Interface board | Two-transistor stage on perfboard (one transistor per line) between the Pi pins and the ANNAX wires, 5 V from the Pi; built by Christian Fischbach, see [interface-board.md](interface-board.md) |
| Sockets | Two Lumberg KFV 60 panel sockets (XP and XD) in the rear capsule of the housing |
| Audio | UGREEN USB audio adapter, 3.5 mm to RCA out to the hall mixer |
| Power | Official Raspberry Pi USB-C supply, 5 V 3 A; the display is powered through the interface board (5 V pass-through), not from the Pi header |
| Network | Wi-Fi or Ethernet (optional thin patch cable through the housing) |
| Housing | 3D printed in PLA (Bambu A1), steel flat bars as ballast, tilts 40 to 65 degrees |
| Size | Foot plate 239 mm wide and 196.6 mm deep, 18.2 mm high (the foot cover is 233.6 x 204.1 mm); the socket capsule reaches 221 mm behind the pivot axis (about 278 mm with the ANNAX plugs in) |
| Mass | about 3.2 kg complete (about 2.1 kg of it steel) |

## Parts list (BOM)

Example products are what the reference build used or what fits; any equivalent part works. "Qty" is per StadionUhr.

### Electronics

| Part | Example product | Qty | Notes |
|---|---|---|---|
| Single board computer | Raspberry Pi 4 Model B, 4 GB | 1 | The housing is modelled for the Pi 4 |
| Touch display | Waveshare 10.1-DSI-TOUCH-A (with its DSI ribbon) | 1 | DSI connector, no HDMI. Its power cable plugs into the interface board, which passes the 5 V through |
| Interface board | Two-transistor stage on perfboard, one transistor per line (XP and XD), plugs onto the Pi header, 5 V | 1 | The reference board was designed and built by Christian Fischbach ([fishbach](https://github.com/fishbach)); see [interface-board.md](interface-board.md) and the photos in the [build gallery](build/README.md). It is not a MAX485 board; the transistor stage on the interface board drives the 5 V TTL line from the Pi's 3.3 V TX. Check DP (socket pin 4) and DN (socket pin 5) of the two lines (a wrong connection gives no or garbled data) |
| Panel sockets | Lumberg KFV 60 (for example from Reichelt), with M18 x 0.75 nut | 2 | One for XP, one for XD. The ANNAX plugs fit these |
| Socket cables | Twisted pair, 45 cm, with a 2-pin Dupont plug at the board end | 2 | One pair per socket: red/white for XD, yellow/white for XP. Soldered to the KFV solder cups; the Dupont plug goes onto the interface board (see the [build gallery](build/README.md#electronics)) |
| USB audio adapter | UGREEN USB audio adapter | 1 | Plugs into a Pi USB-A port; 3.5 mm jack to a cinch cable for the mixer |
| Audio cable | 3.5 mm to RCA, 1.5 m | 1 | To the hall mixer |
| Power supply | Official Raspberry Pi USB-C supply, 5.1 V 3 A, fixed cable | 1 | A straight plug with strain relief; the cable runs through the middle of the housing and under the plate |
| microSD card | Any good microSD card, 16 GB or more | 1 | Buy a name brand. The Pi is switched off by cutting power, so logging is kept off the card as far as possible |
| Network cable (optional) | Thin round patch cable, 3 mm, 5 m | 1 | Only if you want Ethernet |

### Housing hardware

Layout v9, design round 13. The complete list with prices, screw lengths and where each screw goes is in the
[bill of materials](build/BOM.md); this table is the short version. "Qty" is per StadionUhr.

| Part | Qty | Notes |
|---|---|---|
| Steel flat bar S235 40 x 12 mm, cut to 175 mm (plus or minus 2 mm), deburred, zinc sprayed | 3 | Ballast, 659 g each, sits in pockets in the foot plate |
| Steel flat bar S235 25 x 12 mm, cut to 72 mm, zinc sprayed | 1 | 170 g, left side zone. About 2.1 kg of steel in total |
| Pivot screw M5 x 30 with washer 15 mm, sliding washer M5 (10 x 1 mm), nyloc nut M5 | 2 each | The hinge of the display, one per side |
| Strut bolt M4 x 120, washer M4, nyloc nut M4 | 1 each | Buy 120 mm, cut to about 108 mm, deburr |
| Brass heat-set inserts M3 x 4 (hole 4.1 mm) | 21 | Foot plate 10, KFV box 2, rails 4, strut bracket 4, back panel 1. Set with a soldering iron at 220 to 230 degrees |
| Countersunk screw M3 x 5 or x 6 (ISO 10642) | 10 | Foot cover 8 into the foot plate, KFV box floor 2 |
| Screw M3 x 12 | 2 | KFV box, from above |
| Screw M3 x 12 (rear) and M3 x 14 (front) | 2 each | Rails |
| Button head screw M3 x 8 (ISO 7380) | 4 | Strut bracket onto the back panel. Not M3 x 12: the tip would reach the interface board |
| Countersunk screw M3 x 6 | 1 | Left lid into its screw block |
| Countersunk screw M2.5 x 6 | 4 | Back panel to the display corners, from behind |
| Pi mounting: M2.5 screws as supplied with the display | 4 | The Pi sits on the four bolts of the display |
| Rubber feet, 12 mm diameter x 4.25 mm | 4 | Large feet in the corner recesses of the foot cover. Friction against the table (coefficient 0.7 or more) matters for stability |
| Self-adhesive rubber pads, 8 mm diameter | 5 | Small pads on the marks of the flat underside of the cover |
| Display buffers, 8 x 1.5 mm, self-adhesive | 2 | In the recesses of the back panel |
| Cable ties 2.5 x 100 mm | 10 | Strain relief at the tie points |
| CA gel or 2 component epoxy, sandpaper 240, isopropanol | 1 set | Glues the glass ring to the back panel; no solvent glue |

### 3D printing

| Item | Notes |
|---|---|
| Filament | PLA, one spool is enough (about 500 g for plates 1 to 5). Print the test coupons in the same material as the parts |
| Printer | Any printer with a 250 x 250 mm bed or bigger. The largest parts are the back panel and the glass ring, 243.9 x 150.7 mm. Reference printer: Bambu Lab A1 |
| Tools | Soldering iron (inserts), hex keys 2.5 mm, pliers or tweezers (tree supports of the back panel) |


## Wiring

![Wiring overview](wiring.svg)

The picture is [wiring.svg](wiring.svg). Pin numbers are physical header pins on the Pi 4.

### Raspberry Pi header

| Header pin | GPIO | Use |
|---|---|---|
| 2 and 4 | 5 V | 5 V for the display and for the communication (interface board); bridged on the board |
| 6 | GND | ground for the display |
| 9 | GND | ground for the communication (interface board) |
| 8 | GPIO14 (TX) | XP line, `/dev/serial0` |
| 7 | GPIO4 (UART3 TX) | XD line, `/dev/ttyAMA3` |

The display also needs its DSI ribbon cable to the Pi's DSI connector (the Pi 4 has one, DSI1).

* **XP 280 line**: GPIO14 (TX). `deploy/install.sh` sets `enable_uart=1` and leaves the Bluetooth where it is, so on the
  Pi 4 `/dev/serial0` is the mini UART (`/dev/ttyS0`). The software always opens `/dev/serial0`; 9600 baud works on it.
* **XD 280 line**: the Pi has no second UART on the header by default. `deploy/install.sh` adds `dtoverlay=uart3` to
  `/boot/firmware/config.txt`, which gives `/dev/ttyAMA3` on GPIO4 (header pin 7). The overlay needs a reboot.
* **Send only**: in game operation the Pi never receives. The interface board is a transmit-only transistor stage, so no GPIO
  is needed for direction control. Receiving was used only for the captures (see [PROTOCOL.md](PROTOCOL.md)).

### Display power and the 5 V pin

The display's power cable (5 V and GND) plugs into the interface board, which passes the 5 V through. It does **not**
plug onto the Pi header directly. The 5 V for the display and for the communication comes from header pins 2 and 4 (bridged on
the board), the display ground from pin 6 and the communication ground from pin 9. The communication has its own ground pin on
purpose: current swings from the display must not disturb the interface electronics. For +5 V that was not easy to separate,
so pins 2 and 4 are bridged. This was designed by Christian Fischbach (fishbach). The Pi's USB-C supply has to carry the Pi, the
display and the board (5 V 3 A is enough).

The 3D model of the housing follows this (since v7.5; v8.7, issue #65, removed the display plug entries on header pins 2 and 6 from the model; the display still takes 5 V from pins 2 and 4 and ground from pin 6 through the board): the
display power cable (red 5 V, black GND) starts at the interface board's connector and runs over the Pi edge to the power input
next to the DSI socket. The route is checked against the rear wall, the Pi with its heat sink, the DSI ribbon, the UGREEN adapter
and the display; the printed parts are unchanged. The position of the input on the display is still an assumption to verify on the
real display.

### Interface board and the ANNAX sockets

A build guide for the small Pi interface board (layout, parts, GPIO pins, test) is in [interface-board.md](interface-board.md). The original ANNAX hardware, including the socket pinout, is documented in [annax/README.md](annax/README.md).

* The board is a two-transistor stage between the Pi's 3.3 V TX pins and the ANNAX wires (one transistor per line), used send
  only, 9600 baud 8N1. It plugs directly onto header pins 1 to 10. See the open points below.
* Two separate twisted pairs (XP yellow/white, XD red/white), each ending in a 2-pin Dupont plug on the board, run to the two
  Lumberg KFV 60 sockets in the rear capsule, XP on one, XD on the other, as engraved on the capsule.
* The ANNAX cables of the original controllers plug into these sockets (the ANNAX plugs are about 55 mm long).
* **Never connect a Pi GPIO directly to an ANNAX line.** Two transmitters must never be active on one line at the same
  time: unplug the original controller before the StadionUhr sends. The service sends from every start; the switch "An die
  Tafel senden" (Admin, System) turns it off until the next start.
* Background: [annax/connections.md](annax/connections.md) (plug pinout and photos) and [annax/reverse-engineering.md](annax/reverse-engineering.md) (measurement method and safety plan).

### Open points

These are not settled in the documentation yet: the idle level with no controller connected,
the KFV pin numbering and real KFV depth, and where the pin header sits on the interface board (the housing model
assumes the front edge). Transmit was verified on both lines on a real board on 2026-11-21.

## The 3D-printed housing

The housing is a flat, weighted foot plate with the display tilting on a pivot. It is designed in OpenSCAD (layout v9,
design round 13), and every part is checked against the others by script (see [Checks and sources](#checks-and-sources)).
What it contains and how to regenerate the files: [../hardware/enclosure/README.md](../hardware/enclosure/README.md)
(German: [README.de.md](../hardware/enclosure/README.de.md)). How to print and assemble it: [Printing](build/PRINTING.md),
[Assembly](build/ASSEMBLY.md). The German design log with every measurement is
[DESIGN-LOG.md](../hardware/enclosure/DESIGN-LOG.md) (historical).

### Design summary

* **Display module with a back panel.** The printed back panel (`rueckwand_v9`) carries the Raspberry Pi, the interface
  board, the UGREEN adapter and the cables, and screws to the display corners. A printed glass ring is glued to it and
  holds the glass. A left lid closes the port field. The back panel has honeycomb vents and an opening for the cables.
* **Foot plate with cheeks and pivot.** The foot plate is 239 mm wide (the width of the glass). Two cheeks (side walls)
  are part of the plate; the display hangs between them on one M5 pivot screw per side with sliding washers and a nyloc
  nut. The plate is closed at the bottom by a printed cover on four large rubber feet and five small pads.
* **Ballast.** Pockets in the plate take three steel flat bars (40 x 12 x 175 mm) and one smaller bar (25 x 12 x 72 mm),
  together about 2.1 kg, so that the board does not move when someone touches the glass or pulls a cable.
* **Adjustable angle, 40 to 65 degrees.** A printed strut on a replaceable bracket hooks into notched side rails on the
  plate. The notches set the tilt, 40 to 65 degrees in steps of 5 degrees; the display swings on the M5 pivot. The
  strut bolt is M4.
* **KFV capsule.** The two ANNAX sockets (Lumberg KFV 60) sit in a printed capsule behind the plate, engraved XP and XD,
  with the nuts inside. The capsule is screwed on (two M3 from the top, two from below through the cover) so it can be
  taken off for service. The ANNAX plugs go in from behind.
* **Cable routing.** All cables leave the back panel through its middle opening and run through the middle notch of the
  plate into a front bay under the plate, lying on the cover. A script checks the clearance of every cable bend at 40 to
  65 degrees (`cable_v9.py`).

| | |
|---|---|
| ![Front view](images/stadionuhr-v9-front-34.png) Front, display tilted | ![Rear view with the left lid](../hardware/enclosure/renders/v9/rear_left_lid.png) Rear: rails, strut, capsule and cables |
| ![Exploded view](../hardware/enclosure/renders/v9/exploded.png) Exploded view of the display group | |

More renders are in [../hardware/enclosure/renders/v9](../hardware/enclosure/renders/v9) and in the
[build guide](build/README.md).

### Parts to print

The print files are the 3MF plates in [../hardware/enclosure/stl/v9/plates](../hardware/enclosure/stl/v9/plates), one per
256 x 256 mm bed with every part already in print orientation; the STL files they come from are in
[../hardware/enclosure/stl](../hardware/enclosure/stl) and [stl/v9](../hardware/enclosure/stl/v9). Which part is on which
plate, the orientation of each part and the weights are in [Printing](build/PRINTING.md). In short: plate 1 foot plate,
KFV box, left lid and the two rails; plate 2 foot cover and strut bracket; plate 3 strut; plate 4 glass ring; plate 5
back panel; plate 6 the three test coupons. Three more plates reprint one part each: foot cover, left lid, strut bracket.

### Print settings

| Setting | Value |
|---|---|
| Printer, profile | Bambu Lab A1, bed 256 x 256 mm |
| Material | PLA (PETG works if you print the coupons in it too) |
| Layer height | 0.2 mm |
| Walls | 4 wall loops |
| Infill | 15 % gyroid |
| Brim | None, on no plate |
| Supports | Off, except the back panel (tree supports inside). The strut has a built-in break-off support under its fins |

The support settings of the back panel and the other details are in [Printing](build/PRINTING.md). Print the three test
coupons (plate 6) before the big parts, with the same material and profile; the pass criteria are in the German design
notes ("Probedrucke" in [DESIGN-LOG.md](../hardware/enclosure/DESIGN-LOG.md)).

### Assembly

The step-by-step assembly, with the screws for each step, is in [Assembly](build/ASSEMBLY.md). The bill of materials is
in [BOM](build/BOM.md). After assembly follow [INSTALL.md](INSTALL.md) for the software.

Service: pull the ANNAX plugs, remove the foot cover (eight plus two screws) to reach the steel and the capsule floor,
then the two top screws of the capsule; lift the capsule straight up.

### Checks and sources

| What | Where |
|---|---|
| Parametric model (OpenSCAD) | `hardware/enclosure/enclosure.scad` and `enclosure_v9.scad` (all parts and assembled poses). Reference version: OpenSCAD 2026.10.11 with the CGAL backend |
| STL export, 3MF plates | `hardware/enclosure/export_stl.sh` (stops on any OpenSCAD error), `plates_v9.py` |
| Renders | `hardware/enclosure/render.sh v9` |
| Volume checks | `hardware/enclosure/csg_checks.sh v9` (boolean checks: parts must not collide, controls must hit) |
| Cable clearances | `python3 cable_v9.py` (writes `cable_paths_v9.scad`) |
| Stability | `python3 stability.py` (tipping and sliding; result in `stability_result.txt`) |
| Print support check | `python3 tools/support_check.py`, `python3 tools/trap_check.py` |
| Hand calculations | `cheek_calc.py`, `box_floor_calc.py`, `hook_check.py` |

The design log of all rounds, `hardware/enclosure/DESIGN-LOG.md`, is history; older layouts (up to v8.7) are described
there and in the Git history.

### Open points of the housing

* Real depth and pin numbering of the Lumberg KFV 60 (the model assumes a plug length of 55 mm).
* The position of the pin header on the interface board (the model assumes the front edge).
* The coefficient of friction of the rubber feet (0.7) is a datasheet value; test it on your table.
* The network cable and plug sizes in the model are assumptions, not measurements.
