English | [Deutsch](interface-board.de.md)

# Raspberry Pi interface board for the ANNAX scoreboard: build guide

The interface board sits between the Raspberry Pi GPIO header and the wires to the ANNAX 280XP (game clock) and 280XD (penalty time)
inputs of a Telenorma ANNAX ice hockey scoreboard. This page documents the small perfboard build shown in the owner's photos: the
layout, the parts, the GPIO pins, how to solder it and how to test it. It is part of the [ANNAX reference](annax/README.md).

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware.

> **Status: partly unverified.** The photos and the hand drawing show the parts (two TO-92 transistors, two 1 k and two 100 ohm
> resistors, a 2 x 5 header and a 3 pin output header) but not every connection. The schematic below is a reconstruction. This
> is the transistor board built by Christian Fischbach (photos in the [build gallery](build/README.md#electronics)), the reference interface
> board of the StadionUhr; it is not a MAX485 line driver; the line is a 5 V TTL UART. Verify the circuit against your own board and the measured signal level
> before you connect it to a scoreboard.

![The finished perfboard: 2 x 5 socket, two transistors, resistors and the 3 pin output header, component side](annax/images/interface-board-perfboard-finished-component-side.jpg)

## GPIO pins used

The header drawing colours the pins of the 2 x 5 header (pins 1 to 10 of the Pi): red for 5 V, black for GND and teal for the two
transmit lines.

| Header pin | GPIO | Use |
|---|---|---|
| 2 and 4 | 5 V | 5 V for the display and for the communication; the two pins are bridged on the board |
| 6 | GND | ground for the display |
| 9 | GND | ground for the communication |
| 8 | GPIO14 (TX) | XP line, `/dev/serial0` |
| 7 | GPIO4 (UART3 TX) | XD line, `/dev/ttyAMA3` |

The Pi only sends in game operation (9600 baud, 8N1). See [HARDWARE.md](HARDWARE.md) for the enable lines (`enable_uart=1`, `dtoverlay=uart3`).

The line is a 5 V TTL UART, not RS-485 (measured by Christian Fischbach (fishbach), 2026-11-30). The transistor stage on the interface board drives the 5 V TTL line from the Pi's 3.3 V TX for XP and XD.

The communication has its own ground pin (9), separate from the display ground (6), on purpose: current swings from the display must not disturb the interface electronics. For +5 V that was not easy to separate, so pins 2 and 4 are bridged on the board. This was designed by Christian Fischbach (fishbach).

## Schematic (reconstruction, unverified)

![Reconstructed schematic: two transistor stages from the GPIO pins to a 3 pin output header](annax/images/interface-board-schematic.svg)

*Reconstructed from the owner's hand drawing and photos for documentation and repair.*

Per line: GPIO pin, 1 k resistor, base of an NPN transistor (type unknown, a TO-92 part), emitter to GND, collector through a 100 ohm resistor
to the output header. The three output pins are probably the two lines and GND. Unclear in source: the transistor type, the position of the
100 ohm resistors, how the three output pins are assigned. Pins 2 and 4 (5 V, bridged on the board) feed the display and the communication. The ANNAX socket carries +24 V on pin 1: the
board must not connect to that pin.

## Perfboard layout

![Perfboard layout, component side, redrawn from the hand drawing](annax/images/interface-board-perfboard.svg)

*Redrawn from the owner's hand-drawn perfboard layout for documentation and repair.*

The board is about 12 x 7 holes. In the hand drawing the 2 x 5 header sits at the left, with five strips of 4 to 5 holes to its right (red, black, yellow, yellow, black) and a row above
them of red, red and black marks, sitting above the red, black and first yellow strip, with three wires going up. Yellow links run from the right teal header pin (TX) two holes to the right and down to the top of the red strip, and from header rows 2 and 3; a vertical yellow run from row 2 stops above the black strip. Unclear in source: where each yellow link really ends (the vertical run sits in the black strip's column and stops above it). The 3 pin output header sits along the bottom edge next to the 2 x 5 header (taken from the photo of the finished board; the hand drawing does not show it).
The blue ovals of the drawing mark the resistors and transistors; their exact holes are unclear in source. Connections are bare wire on the solder side. Hole positions in the drawing are approximate.

![The finished board on the Pi header, solder side, with bare wire links](annax/images/interface-board-on-raspberry-pi-gpio-solder-side.jpg)

## Parts list

| Qty | Part | Note |
|---|---|---|
| 1 | Perfboard, about 12 x 7 holes | |
| 1 | 2 x 5 header that plugs onto Pi pins 1 to 10 | the photo shows it plugged on the Pi header |
| 2 | NPN transistor, TO-92 | type unknown in the photos; a general purpose small signal type such as BC547 is a suggestion, not confirmed |
| 2 | 1 k resistor | base resistors (as read from the drawing) |
| 2 | 100 ohm resistor | collector side (as read from the drawing) |
| 1 | 3 pin output header | to the cable |
| 1 | cable | two twisted pairs, as in the photos (red/white and yellow/white) |
| | bare wire, heat shrink, solder | |

## Step by step

1. Print or draw the layout on a perfboard sheet and check the part positions against the drawing.
2. Fit and solder the 2 x 5 header and the 3 pin output header.
3. Fit the two transistors (flat side as drawn on your type's datasheet) and solder them.
4. Solder the four resistors. Keep the leads short.
5. Link the 5 V and GND strips to the header pins as in the colour code: red 5 V, black GND.
6. Link each TX pin through its 1 k resistor to a transistor base, the emitters to GND and the collectors through the 100 ohm resistors to the output pins.
7. Check for solder bridges, then check the continuity with a meter before you plug it onto the Pi.
8. Solder the cable to the output header and add heat shrink.

## Test

1. **Power off:** with a meter check that 5 V and GND are not shorted and that each TX pin reaches only its 1 k resistor.
2. **Without the scoreboard:** plug the board onto the Pi, start the software and send a test (see [TEST-AM-PI.md](TEST-AM-PI.md)). Look at the output
   pins with an oscilloscope: you should see bursts of 9600 baud telegrams, no signal when idle.
3. **On the scoreboard:** unplug the original controller first. Connect the XP line, check the clock, then the XD line. Do not connect to the
   socket pin with +24 V.
4. **If nothing shows:** check the data wire and the ground against the pin table above (a wrong connection gives no or garbled data) and the signal level against the measurement.
