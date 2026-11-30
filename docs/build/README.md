English | [Deutsch](README.de.md)

# Build gallery

Photos from building the first StadionUhr: the original ANNAX hardware it replaces, the electronics, the 3D printing, the
steel ballast, the heat-set inserts, the socket box and the cable routing. They are real photos of the first prints and
parts. The finished device is shown first. The [assembly guide](ASSEMBLY.md) uses them next to the renders.

The step by step build guide is here: [bill of materials and cost](BOM.md), [printing](PRINTING.md) (with a render of every plate on the
bed) and [assembly](ASSEMBLY.md). The shorter parts list and the wiring are in [HARDWARE.md](../HARDWARE.md); the design notes of the housing
(German) are in [hardware/enclosure/README.md](../../hardware/enclosure/README.md). The device as a render is on the
[project page](../../README.md).

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma.

Contents: [Finished device](#finished-device), [Original ANNAX hardware](#original-annax-hardware), [Electronics](#electronics), [3D printing](#3d-printing),
[Steel ballast](#steel-ballast), [Heat-set inserts](#heat-set-inserts), [KFV socket box](#kfv-socket-box),
[Cable routing](#cable-routing), [Hardware kits](#hardware-kits).

## Finished device

The finished StadionUhr in operation, with the game screen of the operator panel. The protective film is still on the glass (the green tab at the right edge).

![The finished StadionUhr from the front: game screen with HEIM 0, GAST 1, a 2:00 penalty and the START button (protective film still on)](images/stadionuhr-running-front.jpg)

*The finished StadionUhr in operation, seen from the front (protective film still on).*

![The finished StadionUhr at an angle with the foot plate and the strut: the clock runs at 0:04, the penalty at 1:56, PAUSE button (protective film still on)](images/stadionuhr-running-angle.jpg)

*The finished StadionUhr in operation, at an angle with the foot and the strut: the clock runs at 0:04 (protective film still on).*

## Original ANNAX hardware

What the StadionUhr replaces: the ANNAX 280XP game clock control panel, the 280XD penalty time panel and the plug of the
cable to the scoreboard. All details, key charts, pinouts and schematics are in the [ANNAX reference](../annax/README.md).

![ANNAX 280XP game clock control panel in its carrying case, with the key chart in the lid](../annax/images/annax-280xp-game-clock-control-panel-with-key-chart.jpg)

*ANNAX 280XP game clock control panel with the key chart in the lid ([details](../annax/control-panel-280xp.md)).*

![ANNAX 280XD Strafzeit (penalty time) control panel with red 7-segment penalty displays](../annax/images/annax-280xd-strafzeit-penalty-time-control-panel.jpg)

*ANNAX 280XD penalty time panel (Strafzeit) ([details](../annax/penalty-panel-280xd.md)).*

![ANNAX cable plug with knurled coupling ring, side view](../annax/images/annax-cable-plug-side-knurled-coupling-ring.jpg)

*The original ANNAX cable plug with the knurled coupling ring. The StadionUhr takes these plugs in its two Lumberg KFV sockets ([connections](../annax/connections.md)).*

## Electronics

The interface board was designed and built by Christian Fischbach ([fishbach](https://github.com/fishbach)). It is a
two-transistor stage on perfboard. The circuit, the parts and the build are described in the
[interface board guide](../interface-board.md).

![Christian's interface board, component side: two BC337-16 transistors, resistors, a 2 x 5 socket header and a 3 pin header on perfboard](images/christian-interface-board-component-side-a.jpg)

*Christian's interface board, component side: two transistors, several resistors, the 2 x 5 header that plugs onto the Pi GPIO pins 1 to 10 and the 3 pin header.*

![Christian's interface board from the other side, with the 2 x 5 socket header on the left and the output pins pointing down](images/christian-interface-board-component-side-b.jpg)

*The same board turned around, with two 2 pin headers at the top. The 3 pin header carries the display's red/black power lead; the two 2 pin headers take the two socket cables (the one closer to the 2 x 5 socket is XP, the other XD). On the 2 pin headers the pin nearer the 2 x 5 socket is DN (collector), the other DP (5 V via 100 Ohm); on the 3 pin header the first two pins from the socket are +5V and the third is GND.*

![Christian's interface board, solder side: point-to-point wiring with sleeved bridges](images/christian-interface-board-solder-side.jpg)

*Solder side: point-to-point wiring with sleeved bridges.*

![The back of the Waveshare 10.1 inch display with the Raspberry Pi 4 and the interface board mounted](images/display-back-pi4-with-interface-board.jpg)

*The Pi on the display: the back of the Waveshare 10.1 inch DSI display with the Pi 4 and its heatsinks screwed on, the DSI ribbon to the display, and the interface board on the GPIO header with the red/black display power lead plugged into it.*

![Two finished board cables: a red/white twisted pair and a yellow/white twisted pair, each with a KFV socket at one end and a Dupont plug at the other](images/kfv-socket-cables-xd-red-xp-yellow.jpg)

*The socket cables: each is a twisted pair with a Lumberg KFV socket at one end and a 2 pin Dupont plug (to the interface board) at the other, with one heat-shrink sleeve near the plug. Red/white is XD (penalty time), yellow/white is XP (game clock).*

![The solder side of the two Lumberg KFV sockets with the twisted pairs soldered to two adjacent pins each](images/kfv-sockets-solder-side-wiring.jpg)

*Solder side of the two KFV sockets: each pair is soldered to two adjacent outer pins, both sockets wired the same way.*

## 3D printing

The parts are printed in PLA on a Bambu Lab A1. The settings and the plate layouts are in the
[housing notes](../../hardware/enclosure/README.md) (German).

### On the printer

![The back panel printing on a Bambu Lab A1, first layers, with the printer display showing 2 percent](images/printing-back-panel-first-layers-bambu-a1.jpg)

*The back panel (plate 5) printing on a Bambu Lab A1 with AMS lite, first layers: about 7 h 38 min left, nozzle 220 °C, bed 65 °C.*

![The back panel mid-print: the outer wall is up and a field of tree support trunks grows inside](images/printing-back-panel-tree-supports-midway.jpg)

*The back panel mid-print: the outer wall is already up, and inside a field of tree support trunks grows under the interior features.*

![Close-up of the back panel mid-print with a dense field of tree support tips on the textured plate](images/printing-back-panel-support-field-closeup.jpg)

*Close-up of the support field: a dense field of tree support tips fills the interior, the textured plate shows between them. This is how much support the back panel needs.*

![The back panel at 90 percent, with both honeycomb vent fields visible on the inner face](images/printing-back-panel-90-percent.jpg)

*The back panel at 90 % (layer 118 of 126, 42 min left): the inner face with both honeycomb vent fields.*

### Finished prints

![The back panel fitted on the display: the Pi shows through the vents, the UGREEN adapter lies in the centre opening, the ANNAX pairs and the USB cable exit](images/back-panel-fitted-on-display-ugreen-cables.jpg)

*The back panel fitted on the display (first v9 print, the owner's workaround after cutting off the UGREEN holder; the redesigned holder is open toward the display).*

![The back panel from inside after support removal and the holder cut-off](images/back-panel-inside-cleaned.jpg)

*The back panel from inside after support removal and the holder cut-off: hook strip, screw block, vents and bracket bosses.*

![The printed glass ring (display frame), empty on the table](images/printed-glass-ring.jpg)

*The glass ring (display frame).*

![The printed foot plate seen from the cavity side: three long steel pockets, a small pocket, the row of holes in the middle rib, hinges and the open front notch](images/printed-foot-plate-cavity-side.jpg)

*The foot plate seen from the cavity side: three long steel pockets, a small pocket, the row of holes in the middle rib (inserts for the cover screws; two of them are counterbored seats for the rail screw heads, as the rails are screwed from below), the hinges at the front and the open front notch.*

![The printed foot plate seen from the top side with its textured surface, two strips and the hinges](images/printed-foot-plate-top-side.jpg)

*The foot plate from the other side: the textured PEI surface, the hinges at the top and the open notch.*

![The printed KFV box from outside with two round holes for the ANNAX plug sockets](images/printed-kfv-box-outside.jpg)

*The KFV box, outside: two round holes for the plug sockets, textured face.*

![The printed KFV box from inside with its screw bosses and the two round holes](images/printed-kfv-box-inside.jpg)

*The KFV box, inside: screw bosses and the plug holes.*

![The printed strut parts: two rails with ratchet notches, the strut plate and a strut bracket](images/printed-strut-parts.jpg)

*The strut parts: two rails with ratchet notches, the strut plate with its tabs and a strut bracket.*

## Steel ballast

The foot plate is weighted with four steel flat bars (S235), which makes the device stand firm on the table. Bar sizes and
weights are in [HARDWARE.md](../HARDWARE.md#housing-hardware).

![Four steel bars, deburred and zinc sprayed: three long and one short](images/steel-ballast-bars-zinc-sprayed.jpg)

*The four steel bars, deburred and zinc sprayed: three long (40 x 12 x 175 mm) and one short (25 x 12 x 72 mm).*

![The foot plate seen from the cavity side with all four zinc sprayed steel bars in their pockets](images/foot-plate-steel-bars-installed.jpg)

*All four bars in their pockets in the foot plate, before the cover goes on: three side by side, and the short one in the small pocket at the top left.*

## Heat-set inserts

The threaded holes in the printed parts are brass heat-set inserts, pressed in with a soldering iron.

![The foot plate with the brass inserts set flush, the rails with their inserts and the KFV box with both sockets wired](images/foot-plate-kfv-box-rails-heat-set-inserts.jpg)

*Foot plate, rails and KFV box with the brass inserts set, each flush with the surface. The two empty holes in the middle rib are the larger rail screw head seats (diameter 6.2 mm), not insert holes.*

## KFV socket box

The two Lumberg KFV sockets for the ANNAX plugs sit in a small printed box at the rear of the foot plate. XD is the
penalty time line, XP the game clock line ([connections](../annax/connections.md)).

![Inside of the KFV box with both Lumberg sockets mounted, the red/white pair on the left and the yellow/white pair on the right](images/kfv-box-inside-sockets-wired.jpg)

*The KFV box from inside with both sockets mounted (threaded ring, solder cups): the red/white pair (XD) and the yellow/white pair (XP), each soldered to two adjacent pins, and the screw bosses of the box.*

![Front of the KFV box with two sockets with silver rings and the embossed labels XD and XP](images/kfv-box-front-xd-xp-labels.jpg)

*The KFV box from outside: two sockets with silver rings and the embossed labels XD (left) and XP (right) on the textured face. The key of each 6 pin socket face is visible.*

![The KFV box with both original ANNAX plugs connected, grey cables going down](images/kfv-box-annax-plugs-connected.jpg)

*Both original ANNAX plugs (knurled coupling rings, grey cables) plugged into the box: this is the connection to the scoreboard.*

## Cable routing

![The foot plate seen from below with all cables laid in their lanes: network, USB-C power, audio and both ANNAX pairs](images/cable-routing-foot-plate-all-cables.jpg)

*The real cable routing in the printed foot plate, seen from below. The network cable runs along the left side lane. The USB-C power cable, the audio cable and both ANNAX pairs (red/white XD, yellow/white XP) run along the right side lane up to the KFV sockets at the rear. Everything enters and leaves through the centre front notch. All cables fit with the cover on. The routing is free: without the network cable the audio cable can go on the left, and the power cable can go left to keep it away from the ANNAX pairs.*

## Hardware kits

Assortment boxes of screws and inserts are much cheaper than single parts. These are the three boxes used for the first build.

![Three assortment boxes: countersunk and pan head screws on top, brass heat-set inserts in the middle, button head and socket head screws with nuts and hex keys at the bottom](images/hardware-kits-screws-inserts.jpg)

*Top: countersunk and pan head M2, M2.5 and M3 screws. Middle: a brass heat-set insert assortment (M2 to M5). Bottom: button head and socket head M3, M4 and M5 screws with nuts and hex keys. Which sizes the housing uses is listed in [HARDWARE.md](../HARDWARE.md#housing-hardware).*
