English | [Deutsch](penalty-panel-280xd.de.md)

# ANNAX 280XD penalty time panel (Strafzeit)

The **ANNAX 280XD** ("STRAFZEIT", penalty time) is the second control panel of an ANNAX ice hockey scoreboard and stadium
clock. The scorekeeper enters the penalty times of the home (HEIM) and guest (GAST) teams on it, and the panel shows the
running times on its own red 7-segment displays. It is made by Telenorma and sits in the same black case type as the
[280XP game clock panel](control-panel-280xp.md). It sends the penalty and 10 Min telegrams of the "XD 280" line described
in [PROTOCOL.md](../PROTOCOL.md).

> StadionUhr is an independent community project, not affiliated with, endorsed by, or supported by ANNAX or Telenorma (or
> their successors). Trademarks belong to their owners; the names only identify compatible hardware.

![ANNAX 280XD penalty time panel (Strafzeit) in its black case](images/annax-280xd-strafzeit-penalty-time-control-panel.jpg)

## Front panel

* Connector **ANZEIGE BOARD**, labelled "XD 280", top left.
* **SHIFT** key (T1).
* **Programmschalter B (program switch B)** with the label "Sportart": Handball, Basketball, Volleyball, Eishockey (ice hockey),
  Tennis, Manuell ST, Manuell SP, Extern. A small red lamp (program lamp C) sits beside it.
* Eight time keys: **30"**, **35"**, **45"**, **60"**, **2'**, **3'**, **5'**, **10'**, and the star key `*` (T10).
* Two penalty columns **HEIM/HOME** and **GAST/GUEST**, each with 4 rows; every row has two 2-digit red 7-segment displays (4 digits per row), and four selection
  keys per team: T16 to T19 for home, T12 to T15 for guest.
* Numeric keypad 0 to 9 with **SP** (space) and `>` (move one place right).

![Layout of the ANNAX 280XD with SHIFT, program switch, time keys, penalty groups and keypad](images/key-layout-280xd.svg)

*Redrawn from the owner's photo of the ANNAX 280XD and the ANNAX 270 D1 manual drawing for documentation and repair.*

## How it works

The text comes from the manual of the older ANNAX 270 D1, which has the same layout. Newer panels can differ.

| Element | Function (English) | German original term |
|---|---|---|
| SHIFT, T1 | pressed together with another key it changes the function | SHIFT-Taste |
| Time keys, T2 to T9 | write the chosen time into the display group marked by the position dot, unless a time is already running there | Zeitauswahltaste |
| Star key, T10 | activates the program after the program switch was turned, the program lamp lights | Einschreibetaste |
| Keypad, T11 | with handball and ice hockey only the two left digits of a group can be written, with volleyball, tennis and manual all four; a position dot marks the next digit; SP clears the marked digit; `>` moves the dot right | Numerische Tastatur |
| Group keys, T12 to T19 | select one of the eight display groups, the position dot of the left control lamp lights; selecting a new group clears the dot of the previous one | Anzeigegruppenauswahltasten |
| Program switch B | a program can only be changed while no display group runs a time | Programmschalter B |
| Program lamp C | lit while a program is active; if the switch is turned, the lamp goes out and the program that was activated first stays in action | Programmlampe C |

**Ways to show a time** (Zeitdarstellungen):

1. First enter the player number, then press a time key: the time is shown as two digits of minutes and switches to a
   seconds count in the last minute. With the "10 Minuten Disziplinarzeit" (10 minute misconduct) in display groups 3 and 4 a
   player number must not be entered.
2. After choosing the display group and pressing the time key, a four digit display of minutes and seconds appears.

In all program positions the time runs backwards (down); only "Manuell" runs forwards. After a time has run out the panel stops
automatically, and a running time cannot be overwritten. See [display-groups.md](display-groups.md) for the groups.

## Notes on the key numbers

The photo shows the tags T6, T8 and T9 under the time keys and T10 next to the star key. The 270 D1 drawing numbers the eight
time keys T2 to T9 (30", 35", 45", 60" on the first row and 2', 3', 5', 10' on the second row) and the keypad T11. That
assignment is taken from the 270 D1 drawing and was not checked on a 280XD.
