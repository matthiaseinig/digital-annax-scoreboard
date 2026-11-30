English | [Deutsch](reverse-engineering.de.md)

# How the ANNAX serial protocol was reverse engineered

The ANNAX 280XP game clock panel and the 280XD penalty time panel talk to the Telenorma scoreboard over a serial data pair. This page
tells how that protocol was analysed with a USB oscilloscope, a Raspberry Pi and a breadboard prototype, so that you can repeat it on
your own ANNAX or similar ice hockey scoreboard. The result is in [PROTOCOL.md](../PROTOCOL.md); the recorded telegrams are in
[../../captures/](../../captures/). This page describes the method. Signal levels were not transcribed from the screenshots (see below).

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware. Working on live scoreboard
> electronics can damage it: you do this at your own risk.

## The bench

![The bench: a USB oscilloscope on a laptop, a Raspberry Pi with the interface board, a breadboard prototype with an 8 pin IC, a lab power supply and the round ANNAX plug](images/reverse-engineering-bench-usb-oscilloscope-pi-breadboard.jpg)

The photo shows a USB oscilloscope with its probe on the plug, the oscilloscope software on a laptop, a Raspberry Pi 4 with the
[interface board](../interface-board.md) and twisted pairs, a breadboard prototype with an 8 pin IC and jumper wires, a lab power supply and the round ANNAX plug.
The laptop screen was blurred for privacy except the trace itself. What can be read: the vertical axis is divided in steps of 1.6 V (legible in the published image: a partial top label, 0 mV, -1.6 V, -3.2 V and -4.8 V) and the time axis is labelled 0.0 to 20.0 ms. The photo is taken at an angle, so no exact voltage levels or timings are read from it. The owner keeps the original photo.
The trace shows bursts of pulses with idle time between them, which is what a telegram train looks like.

![The finished interface board plugged on the Pi header, with two twisted pairs](images/interface-board-on-raspberry-pi-gpio-component-side.jpg)

## Method

1. **Find the lines.** The plug has +24 V, 0 V, two data wires DN and DP and a start/stop wire (see [connections.md](connections.md)). Only the data wires carry the
   telegrams. Keep the 24 V away from everything else.
2. **Look at the signal with the oscilloscope.** Check the idle level, the voltage swing and the bit width (the line is a 5 V TTL UART, measured by Christian Fischbach (fishbach)). The bit width of 104 microseconds gives 9600 baud. Take the first measurement with the original controller
   connected and sending and the probe on one data wire against 0 V.
3. **Capture bytes.** Receive the line with a 5 V USB-to-TTL serial adapter (see
   [SIGNAL-ASSISTANT.md](../SIGNAL-ASSISTANT.md), section 1 for the wiring, in German). Log the hex bytes with timestamps. The settings that worked are 9600 baud, 8N1.
4. **History: polarity of the early captures.** The line is a 5 V TTL UART, so there is no polarity to fix on it. The first capture ([2026-11-19](../../captures/2026-11-19_daten2.md)) went through a MAX485 receiver with its inputs swapped and gave
   inverted bits; the corrected capture is [2026-11-21_ascii_korrekte_polaritaet.md](../../captures/2026-11-21_ascii_korrekte_polaritaet.md).
5. **Decode the frames.** Each telegram starts with one lower case letter and ends with ETX (0x03). Digits are ASCII; `?` is an empty digit.
6. **Press one key at a time.** Record the telegrams while you press single keys a few seconds apart, with the clock stopped where possible, and note what
   the board shows. The "Labor" tab and the marks of the signal assistant are made for this ([SIGNAL-ASSISTANT.md](../SIGNAL-ASSISTANT.md)).
7. **Prove it by transmitting.** With the original controller unplugged, send the captured telegram from the Pi and see whether the board shows it. This was done on
   2026-11-21 on both lines ([PROTOCOL.md](../PROTOCOL.md)).
8. **Prototype the transmitter.** A breadboard with an 8 pin IC and a few resistors, jumper wires and the round plug were probably used for the first transmit tests before the
   small interface board was built (inferred from the photos). The IC type is unreadable in the photo.

## Cautions

* Never connect two transmitters to one line, and never connect a Pi pin to the +24 V pin.
* Use an isolated oscilloscope if you can; a grounded laptop and a grounded probe on a data wire can create a ground loop.
* The documents do not give the signal level; it was later measured as a 5 V TTL UART by Christian Fischbach (fishbach). The two input boards that could be read use an optocoupler input (see [schematics.md](schematics.md)), so measure the real swing before you design a transmitter.

## Staged approach and safety plan

The first measurement plan (October 2026, before the protocol was known) set the rules that still hold when you work on live scoreboard electronics. It treated everything as an unverified hypothesis until measured: the plug family, the pin numbering of a round plug (never guess it from an arbitrary front view), and the electrical standard and direction of the data. The label and the plug alone did not prove the electrical standard (it turned out to be a 5 V TTL UART).

1. **Stage A, mechanical pass-through.** A male plug and a matching female plug, confirmed against the data sheet, wired 1:1, with a labelled, touch-protected test point on every wire. No extra electronics, no terminating resistor, no connection to USB ground. The original cable run must stay directly pluggable at any time.
2. **Stage B, passive capture.** Only after voltage range, common-mode potential, signal shape and direction are known: connect high impedance, galvanically isolated measuring equipment only. A Raspberry Pi gets data only through an isolated front end dimensioned for the measured levels (a Pi is not a measuring instrument for unknown industrial levels).
3. **Stage C, active control.** Only after a documented protocol analysis and separate tests outside a game. The own controller must be fully detachable in case of a fault, and no two drivers may be active on one line without proven bus arbitration.

Further rules:

* Do not short, bridge, terminate or connect unknown pins to a Pi GPIO.
* No resistance or continuity measurement on a powered system or one powered from outside.
* Before every live measurement check the type of voltage and the maximum possible voltage, and use suitable instruments and a qualified person.
* Galvanic isolation does not protect against wrong levels, wrong wiring or overload; design the input stage for the values actually measured.
* Never make the adapter a single point of failure in a live game: test outside games first, then remove it and show that the original connection works.

Test the original system without the adapter first and keep photos and videos of the displays. Record single actions, each one repeated several times: start, stop, game time 20:00, change by one minute and by one second, period, home goal +1, guest goal +1, home and guest penalty (for example 2 minutes), delete penalty, horn. Note whether the board counts down itself or receives time telegrams continuously. The key list of the XP 280 manual (T2 sport, T3 up/down, T4 normal time, T5 minutes, T6 seconds, T7 horn, T8/T12 serve, T9/T11 timeout, T10 period, T13/T14 result, T15 start/stop) describes operating functions, not the bus protocol.

Acceptance criteria for any adapter: the original system works unchanged with the adapter removed; the passive adapter changes no level or function; reading does not disturb the clock, the penalty displays or the horn, also in long operation; if the Pi fails or is unplugged the board keeps working and the original cable can be restored at once; active control is built only after a separate risk analysis.

Background that is not a circuit diagram: a historical forum discussion of the ANNAX 280 XP mentions a modified serial current interface and control logic possibly inside the scoreboard. Treat it as a hint only. Original ANNAX service documents, the confirmed contact assignment, levels, frame format and direction remain open apart from what [PROTOCOL.md](../PROTOCOL.md) and the captures show.
