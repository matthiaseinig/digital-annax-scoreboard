English | [Deutsch](connections.de.md)

# ANNAX scoreboard connections: plug pinout, cables and wiring

How the control panels (ANNAX 280XP and 280XD input stations) connect to an ANNAX ice hockey scoreboard and stadium clock with
Telenorma CAS boards: the round 6 pin connector, the cable lengths, and the wiring drawings of the 220 DE/DS, 220 K and
220 L displays. The pages come from the installation manuals of these older models and apply to the 280 series as far as the
connector and the data pair are concerned. Redrawn; the German terms are kept in brackets.

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware.

## System overview

Two displays, home (Heim) and guest (Gast), each with its own 220 V feed for lighting and for the system. The data link runs
from the home display to the guest display. The sockets for the two input stations, XP (game clock) and XD (penalty time), sit
on the line from the home display (source: installation manual 220 DE/DS, section 5.2.1 "Übersicht - Verbindungen").

![System overview: home and guest display, sockets for the input stations XP and XD](images/system-overview.svg)

*Redrawn from the ANNAX 220 DE/DS installation manual, section 5.2.1 (Übersicht - Verbindungen), for documentation and repair.*

## Plug pinout

![Round 6 pin connector, socket and plug, seen from the solder side](images/connector-pinout-6pin.svg)

*Redrawn from the ANNAX 220 DE/DS (sheet 25) and 220 K (sheet 20) connection pages for documentation and repair.*

Seen from the solder side (auf die Lötseite gesehen). Five pins sit on a ring, pin 6 is in the centre, **M** is the shield.

| Pin | 220 DE/DS and 220 L | 220 K | Meaning |
|---|---|---|---|
| 1 | +24 V | +24 V | supply of the input station |
| 2 | not used | Stop (special version) | |
| 3 | ST/SP | Start (special version) | start/stop line |
| 4 | DP | DRP | data, positive wire of the pair |
| 5 | DN | DRN | data, negative wire of the pair |
| 6 | 0 V | 0 V | ground |
| M | Masse (shield) | Masse (shield) | |

* **Pin 1 carries +24 V.** The ANNAX panels run on 24 V DC ("Betriebsspannung 24 V"). A StadionUhr interface must never connect a
  Raspberry Pi pin to pin 1 or to the shield.
* DP and DN are the data line and its reference as the drawings name them. The line is a 5 V TTL UART (not RS-485), measured by Christian Fischbach (fishbach); see [reverse-engineering.md](reverse-engineering.md).
* A hand sketch on one scan (next to the 270 D1 text) is headed "Belegung Anschlußbuchse am XP (auch XD u.a.)" (pin assignment of the connection socket on the XP, also XD and others),
  so it shows a **socket**. Assumption: the sketch shows the socket's mating face, not its solder side. It shows a round connector with the key at the top. "plus" points to the upper right outer pin and "minus" to the centre pin; "24 V" is
  written beside it. The sketch has no pin numbers. A socket seen from its mating face has the same pin layout as the matching plug seen from the solder side. Turned so
  that the key is at the bottom, the plus pin is the lower left one, which is pin 1 in the plug drawing above, and the centre pin is pin 6. That gives pin 1 = +24 V
  and pin 6 = 0 V. The pin numbers come from the position, not from the sketch, so this is a plausibility check and not a confirmation.
* The plug itself is shown in [rink-wiring.md](rink-wiring.md). The input cable is 5 m long ("Eingabekabel 5m").

Another table on the 220 K sheet lists the **start/stop input** of an input station: 1 free, 2 0 V, 3 Stop, 4 Start (plug and
socket seen from the solder side).

## Cable lengths

Source tables on the 220 DE/DS and 220 K sheets (conductor cross section 0.6 mm per core; "2 x 0,6" is a pair; "n x (2 x 0,6)"
is n pairs in parallel):

| Distance (Entfernung) | Data line (Datenleitung) | Supply voltage (Versorgungsspannung) |
|---|---|---|
| 100 m | 2 x 0.6 | 2 x 0.6 |
| 200 m | 2 x 0.6 | 2 x (2 x 0.6) |
| 300 m | 2 x 0.6 | 3 x (2 x 0.6) |
| 400 m | 2 x 0.6 | 4 x (2 x 0.6) |
| 500 m | 2 x 0.6 | 5 x (2 x 0.6) |

So the data pair stays one pair over the whole range, while the 24 V supply needs more parallel conductors as the cable grows.
Cables 1 and 2 on the 220 K sheet are telecom cable type I-Y(St)Y, 2 x 2 x 0.6.

## ANNAX 220 DE/DS (CAS-S5), sheet 25 of the manual

* The display board is called CAS-S5, "Anzeigetafel HEIM/GAST". Terminal **Kl.1** is the "Anschluss Eingabestation" (input station):
  DN, DP, +24 V, 0 V.
* Two sockets: "Anschlussdose DE/DS" for the display and "Anschlussdose Eingabestation XP" for the control panel. The XD
  input station has its own socket (handwritten "Kabel 2").
* The data of the guest display ("Von der Anzeige GAST": DN, DP) runs to the same cable. Mains: 220 V~ / 50 Hz for the display
  (Anzeige) and for the lighting (Beleuchtung).

## ANNAX 220 K (CAS-S3), sheet 20 of the manual

![ANNAX 220 K wiring: CAS-S3 terminals Kl.1 to Kl.3, horn relay, minute pulse and input station socket](images/wiring-220k-cas-s3.svg)

*Redrawn from the ANNAX 220 K connection drawing 325-4.0203.6300 for documentation and repair.*

* **Kl.1** input station (0V, +24V, DP, DN), **Kl.2** clock pulse (UM, UP; "Uhrentakt, Minutenimpuls"), **Kl.3** horn (HM, HP,
  +24 V, max 2 A). The shield is fixed to the housing ("Abschirmung am Gehäuse befestigt").
* **Horn:** the output drives a relay ("Anschalterelais" / "Hupenrelais") that switches the horn. The relay is Eberle type
  10.004 BV 001. The horn contacts are marked Mp, Sl, R.
* **Minute pulse** (Uhrentakt, Minutenimpuls): a pulse output for an external clock.
* Handwritten wire colours next to the pin table (cable 1, the XP cable): pin 1 "blau" followed by a second word that is
  unreadable in source, pin 3 "ws" (white), pin 4 "gelb" (yellow), pin 5 "ws/gelb" (white and yellow), pin 6 "rot" (red). Pin 2
  has no note. These colours belong to one cable of the owner and are not a standard.
* Warning (Achtung) in the source: never plug a circuit board or ribbon cable while the unit is powered.

## ANNAX 220 L, connection of XD and XS (August 1979)

The older **220 L** system uses an input station XS (Spielzeit, game time) and XD (Strafzeit, penalty time), both on one
"Anschlussdose" with two sockets. One display has the boards **CAS S3** (game time, game state, timeout points, result, serve;
unit "220 SEL") and two penalty displays ("220 DEL", board **CAS S4**). Each unit has its own 24 V supply (NT 24V, one marked
"N.T. 36A") and a terminal distributor (Klemmverteiler 1, 2, 3) that joins +V and -V. Data lines and "0V, +24V" run from the
sockets to the boards, mains is 220 V / 50 Hz through a fuse.

Both sockets carry the pins +24 V, 0 V, DP, DN and ST/SP. A pin labelled "DN ES" on the XD plug is unclear in source. Handwritten
wire colours (sw/gr, grün, rosa, gelb) are only partly readable and are not transcribed.

### Diode socket sketch on the 220 L sheet

![Diode socket seen from above, pins 1 to 6, with plus on pin 1 and minus on pin 6](images/diode-socket-220l.svg)

*Redrawn from a hand sketch on the ANNAX 220 L sheet "Anschaltung XD-XS" for documentation and repair.*

A handwritten sketch on the 220 L sheet is captioned "Diodenbuchse von oben gesehen, auf Eingabe-Panel" (diode socket seen from above, on the input panel).
It shows a round socket with five pins on a circle and pin 6 in the centre, without a key:

| Pin | Position in the sketch | Marked |
|---|---|---|
| 1 | upper right | + (plus) |
| 2 | lower right | no label |
| 3 | bottom | no label |
| 4 | lower left | no label |
| 5 | upper left | no label |
| 6 | centre | - (minus) |

The list beside the sketch reads "1 = +", "2 =", "3 =", "4 =", "5 =", "6 = -", with only 1 and 6 filled in. That agrees with +24 V on pin 1 and 0 V on pin 6 in the pinout
above. Because no key is drawn, the orientation cannot be tied to a real socket.

## Cross-check

* [HARDWARE.md](../HARDWARE.md) lists the pin numbering of the ANNAX socket (Lumberg KFV 60) as open. The pinout above is the first
  source: 1 +24 V, 3 ST/SP, 4 DP, 5 DN, 6 0 V. Check with a meter before connecting.
* The data pair carries the telegram of [PROTOCOL.md](../PROTOCOL.md): 9600 baud, 8N1. The documents here give no baud rate.
