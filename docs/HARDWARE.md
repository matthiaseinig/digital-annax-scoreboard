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
| Scoreboard link | 9600 baud 8N1, RS-485, send only. XP 280 line on `/dev/serial0` (GPIO14, header pin 8), XD 280 line on `/dev/ttyAMA3` (UART3, GPIO4, header pin 7) |
| Interface board | RS-485 line drivers (MAX485) between the Pi pins and the ANNAX wires, 5 V from the Pi |
| Sockets | Two Lumberg KFV 60 panel sockets (XP and XD) in the rear capsule of the housing |
| Audio | UGREEN USB audio adapter, 3.5 mm to RCA out to the hall mixer |
| Power | Official Raspberry Pi USB-C supply, 5 V 3 A; the display is powered through the interface board (5 V pass-through), not from the Pi header |
| Network | Wi-Fi or Ethernet (optional thin patch cable through the housing) |
| Housing | 3D printed in PLA (Bambu A1), steel flat bars as ballast, tilts 40 to 65 degrees |
| Size | Foot plate 239 mm wide and 177 mm deep, 19 mm high; the socket capsule reaches 221 mm behind the pivot axis (about 278 mm with the ANNAX plugs in) |
| Mass | about 3.2 kg complete (about 2.1 kg of it steel) |

## Parts list (BOM)

Example products are what the reference build used or what fits; any equivalent part works. "Qty" is per StadionUhr.

### Electronics

| Part | Example product | Qty | Notes |
|---|---|---|---|
| Single board computer | Raspberry Pi 4 Model B, 4 GB | 1 | The housing is modelled for the Pi 4 |
| Touch display | Waveshare 10.1-DSI-TOUCH-A (with its DSI ribbon) | 1 | DSI connector, no HDMI. Its power cable plugs into the interface board, which passes the 5 V through |
| RS-485 interface board | MAX485 line driver board with two channels (XP and XD), 5 V | 1 | The reference board is a custom PCB designed by [fishbach](https://github.com/fishbach). Any send-only MAX485 stage with A and B outputs does the same job. Check A/B polarity (swapped wires invert the bits) |
| Pin cable | 5-way ribbon, 30 cm, 90 degree Dupont plugs | 1 | Header pins 4, 7, 8, 9, 14 to the interface board |
| Panel sockets | Lumberg KFV 60 (for example from Reichelt), with M18 x 0.75 nut | 2 | One for XP, one for XD. The ANNAX plugs fit these |
| Board cable | Round 4-core cable, 4 to 5 mm diameter, 45 cm | 1 | Interface board to the two sockets (solder cups) |
| USB audio adapter | UGREEN USB audio adapter | 1 | Plugs into a Pi USB-A port; 3.5 mm jack to a cinch cable for the mixer |
| Audio cable | 3.5 mm to RCA, 1.5 m | 1 | To the hall mixer |
| Power supply | Official Raspberry Pi USB-C supply, 5.1 V 3 A, 1.5 m | 1 | A straight plug with strain relief; the cable runs under the plate |
| USB-C 90 degree adapter | USB-C angled adapter, socket on the side ("left/right" type) | 1 | Max 15 mm long plus 7 mm tongue, 12 mm wide, 8 mm thick. See the enclosure notes |
| microSD card | Any good microSD card, 16 GB or more | 1 | Buy a name brand. The Pi is switched off by cutting power, so logging is kept off the card as far as possible |
| Network cable (optional) | Thin round patch cable, 3 mm, 5 m | 1 | Only if you want Ethernet; without it print the `hatch` cover |

### Housing hardware

| Part | Example product | Qty | Notes |
|---|---|---|---|
| Steel flat bar S235 40 x 12 mm | Raw steel, cut to 175 mm (plus or minus 2 mm), deburred, zinc spray | 3 | Ballast, 659 g each, sits in pockets in the foot plate |
| Steel flat bar S235 25 x 12 mm | Raw steel, cut to 72 mm, zinc spray | 1 | 170 g, left side zone |
| Zinc spray | Any cold galvanizing spray | 1 can | For cut edges and surfaces of the four steel bars |
| Pivot screw M5 x 30 with washer 15 mm, sliding washer M5 (10 x 1 mm), nyloc nut M5 | Standard hardware | 2 each | The hinge of the display, one per side |
| Strut bolt M4 x 120, washer M4, nyloc nut M4 | Standard hardware | 1 each | Buy 120 mm, cut to about 108 mm, deburr |
| Countersunk screw M3 x 6 (ISO 10642) | Standard hardware | 10 | Eight for the bottom cover, two for the capsule floor |
| Cheese head screw M3 x 12 (ISO 4762) | Standard hardware | 4 | Two for the rails (rear), two for the socket capsule |
| Cheese head screw M3 x 14 | Standard hardware | 2 | Rails, front |
| Screw M3 x 8 | Standard hardware | 4 | Strut bracket |
| Brass heat-set inserts M3 x 4 (hole 4.1 mm) | Heat-set threaded inserts | 20 | Foot plate 10, capsule 2, rails 4, bracket 4. Set with a soldering iron at 220 to 230 degrees |
| Pi mounting: standoffs M2.5 x 5 and screws M2.5 x 6 | Standard hardware | 4 each | Also 4 countersunk M2.5 x 6 for the rear wall |
| Rubber feet, self-adhesive, 13 x 4 mm, Shore A 50 to 60 | Silicone or rubber feet | 4 | Friction against the table (coefficient 0.7 or more) matters for stability. They sit in recesses of the cover |
| Display buffers, 8 x 1.5 mm, self-adhesive | Felt or rubber dots | 2 | In the recesses of the rear wall |
| Cable ties 2.5 x 100 mm | Nylon cable ties | 10 | Six are used for strain relief at the tie points |
| Sandpaper 120, 240, 400 and isopropanol | | 1 set | Optional finish of the visible faces |

### 3D printing

| Item | Notes |
|---|---|
| Filament | PLA, one spool is enough. Print the test coupons in the same material as the parts |
| Printer | Any printer with a 250 x 250 mm bed or bigger. The largest part is 233.6 x 174.0 mm (the bottom cover). Reference printer: Bambu Lab A1 |
| Tools | Soldering iron (inserts), hex keys 2.5 mm, pliers or tweezers (tree supports of the rear wall) |

## Wiring

![Wiring overview](wiring.svg)

The picture is [wiring.svg](wiring.svg). Pin numbers are physical header pins on the Pi 4.

### Raspberry Pi header

| Header pin | GPIO | Use |
|---|---|---|
| 4 | 5 V | 5 V for the interface board (it passes 5 V on to the display) |
| 9 | GND | interface board ground |
| 14 | GND | interface board ground |
| 8 | GPIO14 (TX) | XP line, `/dev/serial0` |
| 7 | GPIO4 (UART3 TX) | XD line, `/dev/ttyAMA3` |

The display also needs its DSI ribbon cable to the Pi's DSI connector (the Pi 4 has one, DSI1).

* **XP 280 line**: GPIO14 (TX). `deploy/install.sh` sets `enable_uart=1` and leaves the Bluetooth where it is, so on the
  Pi 4 `/dev/serial0` is the mini UART (`/dev/ttyS0`). The software always opens `/dev/serial0`; 9600 baud works on it.
* **XD 280 line**: the Pi has no second UART on the header by default. `deploy/install.sh` adds `dtoverlay=uart3` to
  `/boot/firmware/config.txt`, which gives `/dev/ttyAMA3` on GPIO4 (header pin 7). The overlay needs a reboot.
* **Send only**: in game operation the Pi never receives, so DE and RE of the MAX485 are tied to transmit and no GPIO
  is needed for direction control. Receiving was used only for the captures (see [PROTOCOL.md](PROTOCOL.md)).

### Display power and the 5 V pin

The display's power cable (5 V and GND) plugs into the interface board, which passes the 5 V through. It does **not**
connect to the Pi's header pins 2 and 6. The interface board takes its 5 V from header pin 4 and its ground from pins 9 and 14,
so everything the board powers, including the display, draws from pin 4. The Pi's USB-C supply has to carry the Pi, the
display and the board (5 V 3 A is enough).

The 3D model of the housing follows this (since v7.5; v8.7, issue #65, removed the last unused display plug entries on header pins 2 and 6): the
display power cable (red 5 V, black GND) starts at the interface board's connector and runs over the Pi edge to the power input
next to the DSI socket. The route is checked against the rear wall, the Pi with its heat sink, the DSI ribbon, the UGREEN adapter
and the display; the printed parts are unchanged. The position of the input on the display is still an assumption to verify on the
real display.

### Interface board and the ANNAX sockets

A build guide for the small Pi interface board (layout, parts, GPIO pins, test) is in [interface-board.md](interface-board.md). The original ANNAX hardware, including the socket pinout, is documented in [annax/README.md](annax/README.md).

* The board is a line driver between the Pi's 3.3 V TX pins and the ANNAX wires: RS-485 per the measurements, used send
  only, 9600 baud 8N1. See the open points below.
* The board's 4-core cable runs to the two Lumberg KFV 60 sockets in the rear capsule, XP on one, XD on the other, as
  engraved on the capsule.
* The ANNAX cables of the original controllers plug into these sockets (the ANNAX plugs are about 55 mm long).
* **Never connect a Pi GPIO directly to an ANNAX line.** Two transmitters must never be active on one line at the same
  time: unplug the original controller before the StadionUhr sends. The service sends from every start; the switch "An die
  Tafel senden" (Admin, System) turns it off until the next start.
* Background: [annax/connections.md](annax/connections.md) (plug pinout and photos) and [annax/reverse-engineering.md](annax/reverse-engineering.md) (measurement method and safety plan).

### Open points

These are not settled in the documentation yet: the exact electrical level on the ANNAX wire (RS-485 versus a current
loop, per the measurements on the interface board), the idle level, bias and termination with no controller connected,
the KFV pin numbering and real KFV depth, and where the pin header sits on the interface board (the housing model
assumes the front edge). Transmit was verified on both lines on a real board on 2026-11-21.

## The 3D-printed housing

The housing is a flat, weighted foot plate with the display tilting on a pivot. It was designed in OpenSCAD with a
build123d port next to it, and every part was checked against the others by script (see
[Checks and sources](#checks-and-sources)). The full design notes, with all measurements, are in German:
[../hardware/enclosure/README.md](../hardware/enclosure/README.md).

### Design summary

* **Display module with a back housing.** The printed rear wall (`rueckwand`) is the back housing: it carries the
  Raspberry Pi, the interface board, the UGREEN adapter and the cables, and screws to the display. It has honeycomb
  vents and a cable window at the bottom.
* **Foot plate with cheeks and pivot.** The foot plate is 239 mm wide (the width of the glass) and 19 mm high. Two
  cheeks (side walls) are part of the plate; the display hangs between them on one M5 pivot screw per side with sliding
  washers and a nyloc nut. The plate is closed at the bottom by a printed cover.
* **Ballast.** Pockets in the plate take three steel flat bars (40 x 12 x 175 mm) and one smaller bar (25 x 12 x 72 mm),
  together about 2.1 kg, so that the board does not move when someone touches the glass or pulls a cable. Crush ribs hold
  the bars in the pockets.
* **Adjustable angle, 40 to 65 degrees.** A printed strut on a replaceable bracket hooks into notched side rails on the
  plate. The notches set the tilt, 40 to 65 degrees in steps of 5 degrees; the display swings on the M5 pivot. The
  strut bolt is M4.
* **KFV capsule.** The two ANNAX sockets (Lumberg KFV 60) sit in a printed capsule behind the plate, engraved XP and XD,
  with the nuts inside. The capsule is screwed on (two M3 from the top, two from below through the cover) so it can be
  taken off for service. The ANNAX plugs go in from behind.
* **Cable routing.** Cables run under the plate in a front bay, the sides and zones: the power cable leaves at the
  right side, the audio cable at the rear right, the board cable stays on the left and crosses to the capsule, and an
  optional network cable leaves on the left. A script checks the clearance of every cable bend at 40, 52.5 and 65
  degrees (see `cable_check.py`).

| | |
|---|---|
| ![Front view at 40 degrees](../hardware/enclosure/renders/front_34.png) Front, display tilted | ![Rear view with all cables](../hardware/enclosure/renders/rear_34.png) Rear, rails, strut, capsule and cables (x-ray) |
| ![Side view at 40 degrees](../hardware/enclosure/renders/side_40.png) Side at 40 degrees | ![Side view at 65 degrees](../hardware/enclosure/renders/side_65.png) Side at 65 degrees |
| ![Exploded view](../hardware/enclosure/renders/exploded.png) Exploded view | ![Capsule and cover, exploded](../hardware/enclosure/renders/v82_exploded_floor.png) KFV capsule, cover and screws from below |
| ![Cable routes](../hardware/enclosure/renders/cable_route.png) Cable routes under the plate | ![Pi inside the housing](../hardware/enclosure/renders/pi_inside.png) Raspberry Pi inside the rear wall |

Drawings (SVG with a PNG next to each): [side section](../hardware/enclosure/drawings/gehaeuse_v79.svg),
[top section](../hardware/enclosure/drawings/gehaeuse_v79_oben.svg),
[rear view](../hardware/enclosure/drawings/gehaeuse_v79_hinten.svg), and the
[Pi clearance](../hardware/enclosure/drawings/pi_clearance.svg). All renders are in
[../hardware/enclosure/renders](../hardware/enclosure/renders). The renders and drawings show the design from v7.9 to v8.2;
the later versions (up to v8.7) changed only small dimensions (plug, audio and glass overhang); v8.7 only removed the unused display plug on the Pi header, the display power cable route is unchanged since v7.5. See the design notes.

![Side section drawing](../hardware/enclosure/drawings/gehaeuse_v79.png)

### Parts to print

The STL files are in [../hardware/enclosure/stl](../hardware/enclosure/stl). They are generated from `enclosure.scad` by
`export_stl.sh`. The files in the repository were regenerated from the current `enclosure.scad` (the version of the design
notes, v8.7) with OpenSCAD 2026.10.11 and the CGAL backend, so they match it. After you change the model, run
`./export_stl.sh` again. (`stl/asm_pose/` holds assembled-pose exports for the stability script; do not print those.)

| File | Part | Qty | Orientation on the bed | Supports |
|---|---|---|---|---|
| [foot_plate.stl](../hardware/enclosure/stl/foot_plate.stl) | Foot plate with cheeks and steel pockets | 1 | Upside down, top face and cheek edges on the bed | None |
| [foot_cover.stl](../hardware/enclosure/stl/foot_cover.stl) | Bottom cover and capsule floor | 1 | Top face on the bed | None |
| [kfv_box.stl](../hardware/enclosure/stl/kfv_box.stl) | KFV capsule (XP and XD sockets) | 1 | Rear face on the bed, holes vertical | None |
| [rueckwand.stl](../hardware/enclosure/stl/rueckwand.stl) | Rear wall, the housing for the Pi | 1 | Front side (toward the display) on the bed | Tree supports inside, see below |
| [strut.stl](../hardware/enclosure/stl/strut.stl) | Strut, 90 mm wide with two fins | 1 | Flat | None |
| [strut_bracket.stl](../hardware/enclosure/stl/strut_bracket.stl) | Replaceable strut bracket (hinge) | 1 | Flat, plate face down | None |
| [strut_rail_l.stl](../hardware/enclosure/stl/strut_rail_l.stl) | Notched rail, left | 1 | On its side, cap on the bed | None |
| [strut_rail_r.stl](../hardware/enclosure/stl/strut_rail_r.stl) | Notched rail, right | 1 | On its side, cap on the bed | None |
| [hatch.stl](../hardware/enclosure/stl/hatch.stl) | Cover for the network cable window | 1 | On its friction ribs | None |
| [fit_coupon.stl](../hardware/enclosure/stl/fit_coupon.stl) | Test piece: pivot hub, cheek stub, rail pocket, rail stub | 1 | As exported | None |
| [cheek_coupon.stl](../hardware/enclosure/stl/cheek_coupon.stl) | Test piece: cheek with M5 hole | 1 | Upside down | None |
| [kfv_coupon.stl](../hardware/enclosure/stl/kfv_coupon.stl) | Test piece: capsule post and pad | 1 | As exported | None |

The hatch is needed only when you do not run a network cable through the left window. `b3d/build.py` can also write
ready-made 3MF plates (`b3d/out/print_plate_1.3mf` to `print_plate_4.3mf`; the committed ones were not regenerated with the STL files, so run `b3d/build.py` first if you want to use them): plate 1 foot plate, capsule, bracket, rails
and hatch; plate 2 rear wall and strut; plate 3 the cover alone; plate 4 the test coupons.

### Print settings

| Setting | Value |
|---|---|
| Printer, profile | Bambu Lab A1, bed 256 x 256 mm (the largest part is 233.6 x 174.0 mm) |
| Material | PLA (PETG works if you print the coupons in it too) |
| Layer height | 0.2 mm |
| Walls | 4 wall loops |
| Infill | 15 % gyroid |
| Brim | 5 mm |
| Supports | Off, except the rear wall (below) |

**Rear wall supports.** Printed with the display side down, the back of the rear wall is a ceiling 22.8 mm above the
bed. Switch on tree supports (normal or organic), threshold 30 degrees, and set "supports on build plate only" to off:
the supports stand inside the rear wall on its inner floor and come out through the open front. Use 2 interface layers
with an interface spacing of 0.1 mm and a Z distance of 0.2 mm. After printing, pull the supports out from the edges
(narrow pliers or tweezers) and scrape off the remains with a scalpel. Do not sand the inside: the Pi, the board and the
cables sit there and the dimensions count.

**Test coupons first.** Print the three coupons before the big parts, with the same material and profile:

| Coupon | Checks | Print time |
|---|---|---|
| `cheek_coupon` | The cheek and the M5 pivot hole: the M5 x 30 screw slides through by hand, and the cheek holds a hanging load (1 kg, 2.5 kg, 5 kg for 60 s each) without cracking | about 1 h 10 |
| `kfv_coupon` | Insert fit, torque (0.8 Nm), and an axial pull of 150 N for 60 s on the heat-set insert | about 40 min |
| `fit_coupon` | Pivot gap (0.05 to 0.5 mm play), the rail pocket (the rail stub drops in by hand, M3 x 14 pulls it flat) | about 1 h 30 |

The pass criteria are in the German design notes ("Probedrucke").

### Assembly

1. **Inserts and feet.** Set the 20 brass inserts (foot plate 10, capsule 2, rails 4, bracket 4) with a soldering iron
   at 220 to 230 degrees. Stick the rubber feet in the recesses of the cover and the buffers on the rear wall.
2. **Rails.** Lay the two rails in their 0.5 mm pockets in the top of the plate and screw them from below (front M3 x 14,
   rear M3 x 12). Do not glue them: they carry the load of the strut.
3. **Sockets.** Fit the two KFV 60 sockets from behind into the capsule, tighten the M18 nuts from below, and solder the
   4-core board cable to the solder cups (XP and XD as engraved). Put the capsule on the plate and screw it from above
   with two M3 x 12.
4. **Electronics.** Build the Pi, the interface board, the UGREEN adapter and the USB-C adapter into the rear wall. Lay
   the board, audio and power cables through the cable window (the power plug goes in from outside through the plug
   window, before the display goes between the cheeks). Screw the rear wall to the display plate.
5. **Display on the plate.** Put the display with the rear wall between the cheeks and fit the pivot: M5 x 30 with
   washer from outside, sliding washer between the hub and the cheek, nyloc nut in the hub pocket. Fit the strut bracket
   and the strut on the M4 bolt.
6. **Cables under the plate.** Lay the plate on its side. Lay the cables from below through the notch into the front
   bay and the side zones (audio on the right to the rear exit, board cable on the left behind the third bar and across
   to the capsule). Tie them at the tie points with the display at 65 degrees.
7. **Ballast.** Drop the three 175 mm bars into the main pockets and the 72 mm bar into the left side zone (the crush
   ribs hold them).
8. **Cover.** Fit the cover with two M3 x 6 into the capsule bosses first, then eight M3 x 6 into the plate bosses. Mind
   the cables: they sit 0.3 mm above the cover.
9. **ANNAX plugs and audio.** Plug the ANNAX cables into XP and XD from behind and the audio cable into the UGREEN
   adapter. Power up, then follow [INSTALL.md](INSTALL.md) for the software.

Service: pull the ANNAX plugs, remove the cover (eight plus two screws) to reach the steel and the capsule bottom, then
the two top screws of the capsule; lift the capsule straight up.

### Checks and sources

| What | Where |
|---|---|
| Parametric model (OpenSCAD) | `hardware/enclosure/enclosure.scad` (all parts and assembled poses). Reference version: OpenSCAD with the CGAL backend |
| build123d port | `hardware/enclosure/b3d/` (`params.py`, one module per part, `build.py` writes STL, STEP and 3MF plates). Install with `pip install -r b3d/requirements.txt` |
| STL export | `hardware/enclosure/export_stl.sh` (stops on any OpenSCAD error) |
| Renders | `hardware/enclosure/render.sh` |
| Volume checks | `hardware/enclosure/csg_checks.sh` (hundreds of boolean checks: parts must not collide, controls must hit) |
| Cable clearances | `python3 cable_check.py` (writes `cable_paths.scad`) |
| Stability | `python3 stability.py` (tipping and sliding; result in `stability_result.txt`: pull on the glass 1.6 with friction coefficient 0.6) |
| Print support check | `python b3d/support_check.py`, `b3d/print_checks.py` |
| OpenSCAD to build123d parity | `python b3d/parity.py` (volumes agree within 0.1 percent) |
| Hand calculations | `cheek_calc.py`, `box_floor_calc.py`, `plate_sag.py`, `hook_check.py` |

The older notes `README_v3.md` and `README_v4_1.md` and the folders `stl_v2`, `stl_v3`, `renders_v2`, `renders_v3` are history.

### Open points of the housing

* Real depth and pin numbering of the Lumberg KFV 60 (the model assumes a plug length of 55 mm).
* The position of the pin header on the interface board (the model assumes the front edge).
* The coefficient of friction of the rubber feet (0.7) is a datasheet value; test it on your table.
* The network cable and plug sizes in the model are assumptions, not measurements.
