English | [Deutsch](interface-board.de.md)

# Raspberry Pi interface board for the ANNAX scoreboard: build guide

The interface board sits between the Raspberry Pi GPIO header and the wires to the ANNAX 280XP (game clock) and 280XD (penalty time)
inputs of a Telenorma ANNAX ice hockey scoreboard. This page documents the small perfboard build shown in the owner's photos: the
schematic, the parts, the GPIO pins, how to solder it and how to test it. It is part of the [ANNAX reference](annax/README.md).

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware.

> The circuit on this page was designed and built by Christian Fischbach (fishbach), who described it in full on 2026-11-30. It is the reference
> interface board of the StadionUhr. It is not a MAX485 line driver; the line is a 5 V TTL UART. Check your finished board with a meter before you
> connect it to a scoreboard. The circuit and the connector pinout are described under [Schematic](#schematic).

![The finished perfboard: 2 x 5 socket, two transistors, resistors and the headers, component side](annax/images/interface-board-perfboard-finished-component-side.jpg)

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

## Schematic

![Schematic: two identical channels, each a BC337 stage from a Pi TX pin to a 2-pin output header](annax/images/interface-board-schematic.svg)

*Circuit: Christian Fischbach (fishbach).*

Two identical channels:

* Pi header pin 8 (GPIO14, TX, XP line) goes through 1 kOhm (R1) to the base of a BC337-16 (Q1). Pin 7 (GPIO4, UART3 TX, XD line) goes through 1 kOhm (R4) to the base of a second BC337-16 (Q2). Any BC337 works: the stage runs saturated, so the gain group does not matter.
* The emitters go to ground at Pi pin 9, the data ground, deliberately separate from the display ground (pin 6).
* The collector goes to DN (ANNAX socket pin 5), with a 1 kOhm pull-up to 5 V (R2, R5). When the Pi TX is high, the transistor conducts and pulls DN low.
* 5 V goes through 100 Ohm (R3, R6) to DP (ANNAX socket pin 4). The series resistor limits the current in case of a short circuit (as stated by Christian Fischbach).
* Pi pins 2, 4 and 6 are looped through to a pin header for the display: pins 2 and 4 are bridged (5 V), pin 6 is the display ground.

The outputs of each channel go to the ANNAX socket and match its pinout: DP is socket pin 4, DN is socket pin 5 (see [connections.md](annax/connections.md)). Nothing is connected to socket pin 1 (+24 V) or pin 6.

Connectors: J1 is a 2 x 5 female socket (2.54 mm) that plugs onto Pi pins 1 to 10. J2 (display power) is a 3-pin right-angle male header. J3 (XP) and J4 (XD) are 2-pin right-angle male headers; the cables end in 2-pin Dupont plugs that go there; XP is the header closer to J1, XD the one further away. On J3 and J4 the pin nearer J1 is DN (collector) and the other pin is DP (5 V via 100 Ohm). On J2 the pin nearest J1 and the middle pin are +5V and the far pin is the display ground. The board has no capacitors and no base pull-down resistors.

![The finished board on the Pi header, solder side, with bare wire links](annax/images/interface-board-on-raspberry-pi-gpio-solder-side.jpg)

## Parts list

| Qty | Part | Note |
|---|---|---|
| 2 | BC337-16, NPN transistor, TO-92 | Q1, Q2; any BC337 works, the stage runs saturated |
| 4 | 1 kOhm resistor | R1 and R4 (base), R2 and R5 (pull-up to 5 V) |
| 2 | 100 Ohm resistor | R3 and R6 (5 V to DP, socket pin 4) |
| 1 | Perfboard, about 12 x 7 holes | |
| 1 | 2 x 5 female socket, 2.54 mm | J1, plugs onto Pi pins 1 to 10 |
| 1 | 3-pin right-angle male header, 2.54 mm | J2, display power |
| 2 | 2-pin right-angle male header, 2.54 mm | J3 (XP) and J4 (XD) |
| 2 | cable with a 2-pin Dupont plug | the two wires go to ANNAX socket pins 4 (DP) and 5 (DN) |
| | bare wire, heat shrink, solder | |

## Step by step

1. Print the schematic and use the board photos (component side and solder side) as a guide for the part positions.
2. Fit and solder J1 (2 x 5 socket), J2 (3-pin header) and J3 and J4 (2-pin headers).
3. Fit the two BC337-16 (flat side as drawn on the datasheet) and solder them.
4. Solder the six resistors: four 1 kOhm, two 100 Ohm. Keep the leads short.
5. Link the 5 V (pins 2 and 4 bridged) and the two grounds to the header pins as in the schematic and the board photos. Keep pin 9 (data ground) separate from pin 6 (display ground).
6. Link each TX pin through its 1 kOhm resistor to a transistor base, the emitters to pin 9, the collectors to DN (socket pin 5) and through a 1 kOhm pull-up to 5 V, and 5 V through a 100 Ohm resistor to DP (socket pin 4).
7. Check for solder bridges, then check the continuity with a meter before you plug it onto the Pi.
8. Plug the cables onto J3 and J4 and add heat shrink where needed.

## Test

1. **Power off:** with a meter check that 5 V and GND are not shorted and that each TX pin reaches only its 1 k resistor.
2. **Without the scoreboard:** plug the board onto the Pi, start the software and send a test (see [TEST-AM-PI.md](TEST-AM-PI.md)). Look at the output
   pins with an oscilloscope: you should see bursts of 9600 baud telegrams, no toggling when idle (a steady level between DP and DN).
3. **On the scoreboard:** unplug the original controller first. Connect the XP line, check the clock, then the XD line. Do not connect to the
   socket pin with +24 V.
4. **If nothing shows:** check DP and DN on socket pins 4 and 5 against the schematic (DN on the header pin nearer J1) and the ANNAX pinout in [connections.md](annax/connections.md); a wrong connection gives no or garbled data.
5. **Garbage or a horn nobody pressed: run the line test** (Admin > System > Leitungstest, or `python3 tools/line_test.py` with the service stopped; `--xp-only`, `--xd-only`).
   Expected: XP only shows the score **12 : 10**, period **1**, steady; XD only shows one home penalty row with a 2 (minutes), steady, guest dark. If not, turn the 2-pin Dupont plug on J3 or J4 around
   (**DN is the header pin nearer J1**), then check the socket pins (4 = DP, 5 = DN). With a meter, DP to DN is about +5 V at idle. The full ordered steps are in
   [CONNECTING.md](CONNECTING.md#garbage-on-the-scoreboard-or-an-unexpected-horn).

## Optional improvements (not on the reference board)

These are suggestions from Christian Fischbach (fishbach). They are not part of the reference board and not drawn in the schematic.

* A protection diode between the output pins (DP and DN) could be added to divert voltages induced on the long cable.
* A capacitor and a pull-down resistor at the transistor base would sharpen the edges. At 9600 baud this is more than needed and is not required.
