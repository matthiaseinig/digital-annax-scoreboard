English | [Deutsch](BOM.de.md)

# Bill of materials and cost

Everything you buy to build one StadionUhr, with rough prices, and what the whole thing costs. Prices are rough numbers
(November 2026, euros), not quotes: where the Basis column says owner, they are what the owner of the first build paid or expects to pay; rows marked estimate are estimates, not his figures. The 3D printer is
not included, because it depends on what you already have.

Build guide: [Printing](PRINTING.md), [Assembly](ASSEMBLY.md), [photo gallery](README.md). The shorter parts list with the
wiring is in [HARDWARE.md](../HARDWARE.md). Parts marked "unconfirmed" are not yet checked on a real build.

> Shop links: links to be added (Amazon links without tracking for the Raspberry Pi and the display are still to come). Any equivalent part works, and the prices differ by shop and by day. Where a part has a name
> (Lumberg KFV 60, Waveshare 10.1-DSI-TOUCH-A, UGREEN), it is the part the reference build used.

## Cost summary

| Group | Rough price (EUR) | Basis |
|---|---|---|
| Raspberry Pi 4 Model B, 4 GB | about 120 | owner |
| microSD card, 32 GB | about 8 | estimate, not an owner figure (32 GB is more than enough) |
| Interface board, plugs and small parts | about 30 | owner |
| Steel bars, pre-cut and zinc sprayed | about 20 | owner (bought pre-cut) |
| USB audio adapter | 5 to 10 | owner |
| Filament (PLA Basic) | about 10 to 12 | calculated, see below |
| Display, Waveshare 10.1-DSI-TOUCH-A | price to be added | not yet given |
| Official 5 V 3 A power supply, Lumberg KFV 60 sockets, screws, inserts, feet, foam tape, heat-shrink, cables | not priced yet | small items; the owner's "small parts about 30 EUR" may already cover part of them (unconfirmed) |
| 3D printer | not included | depends on what you have |
| **Total of the priced items** | **about 193 to 200 (without the display)** | owner prices plus the estimated microSD and the calculated filament; add the display price and the unpriced small items |

So the priced parts come to roughly 200 EUR plus the display. The Raspberry Pi is by far the biggest single item.

## Electronics

| Part | Example product | Qty | Rough price | Notes |
|---|---|---|---|---|
| Single board computer | Raspberry Pi 4 Model B, 4 GB | 1 | about 120 EUR | The housing is modelled for the Pi 4 |
| Touch display | Waveshare 10.1-DSI-TOUCH-A with its DSI ribbon | 1 | price to be added | DSI, no HDMI. Its power lead (red/black) plugs into the interface board |
| microSD card | any name brand, 32 GB | 1 | about 8 EUR (estimate) | 16 GB or more is enough |
| Power supply | Official Raspberry Pi USB-C supply, 5.1 V 3 A, fixed cable | 1 | not priced yet | Carries the Pi, the display and the board |
| Interface board | Two-transistor stage on perfboard, built by Christian Fischbach, see [interface-board.md](../interface-board.md) | 1 | within the "about 30 EUR" below | Not a MAX485 board; the transistor stage drives the 5 V TTL line from the Pi's 3.3 V TX. Parts: 2 x BC337-16 (NPN, TO-92; any BC337 works, the stage runs saturated), 4 x 1 kOhm, 2 x 100 Ohm, perfboard, a 2 x 5 female socket for the Pi header (J1), a 3 pin right-angle header for the display power (J2), two 2 pin right-angle headers for the two cable outputs (J3 XP, J4 XD; XP is the one closer to J1). On J3 and J4 the pin nearer J1 is DP, on J2 pins 1 and 2 (from J1) are +5V and pin 3 is GND |
| Interface board, plugs and small parts | perfboard, headers, Dupont plugs, resistors, transistors | set | about 30 EUR | Owner's rough figure for everything small on the electronics side |
| Panel sockets | Lumberg KFV 60 with M18 x 0.75 nut | 2 | not priced yet | One for XD (penalty time), one for XP (game clock). The ANNAX plugs fit these |
| Socket cables | Twisted pair, 51 to 51.5 cm (the owner's real pairs; the route needs 491 to 509 mm, so the reserve is small), with a 2 pin Dupont plug at the board end | 2 | small | Red/white for XD, yellow/white for XP |
| USB audio adapter | UGREEN USB audio adapter (3.5 mm) | 1 | 5 to 10 EUR | Plugs into a Pi USB 2 port |
| Audio cable | 3.5 mm to RCA (cinch), 1.5 m | 1 | small | To the hall mixer |
| Network cable (optional) | Thin round patch cable, about 3 mm, 5 m | 1 | cheap | Only if you want Ethernet |

## Housing hardware

![The four steel bars, deburred and zinc sprayed](images/steel-ballast-bars-zinc-sprayed.jpg)

| Part | Qty | Rough price | Notes |
|---|---|---|---|
| Steel flat bar S235 40 x 12 mm, cut to 175 mm | 3 | together with the next line about 20 EUR | 659 g each. Pre-cut by the supplier (owner) or cut to 175 mm plus or minus 2 mm, then deburr and zinc spray |
| Steel flat bar S235 25 x 12 mm, cut to 72 mm | 1 | (see above) | 170 g. About 2.1 kg of steel in total |
| Cold galvanizing (zinc) spray | 1 can | small | For cut edges and surfaces. Not needed if the bars come already zinc sprayed |
| Pivot screw M5 x 30 with washer 15 mm | 2 | small | One per side |
| Sliding washer M5 (10 x 1 mm) | 2 | small | Between hub and cheek |
| Nyloc nut M5 | 2 | small | In the hub pocket |
| Strut bolt M4 x 120, washer M4, nyloc nut M4 | 1 each | small | Cut to about 108 mm, deburr |
| Rubber feet, large, 12 mm diameter x 4.25 mm | 4 | small | In the corner recesses of the foot cover |
| Rubber pads, small, 8 mm diameter x about 2.75 mm, self-adhesive | 5 | small | On the 0.2 mm marks on the flat underside of the cover |
| Display buffers, 8 x 1.5 mm, self-adhesive | 2 | small | In the recesses of the back panel |
| Double-sided foam tape, 1.0 mm | a strip | small | Holds the UGREEN adapter on two cross bars |
| Heat-shrink tubing | a few cm | small | One sleeve per twisted pair, plus the board cable ends |
| Cable ties 2.5 x 100 mm | 10 | small | Strain relief at the tie points |
| Superglue (cyanoacrylate) | 1 tube | small | The M18 coupling nuts of the sockets (owner's choice) |
| CA gel (gap filling superglue) or 2 component epoxy | 1 | small | Glues the glass ring to the back panel. No solvent glue |
| Sandpaper P240, isopropanol | 1 set | small | Prepares the glue faces |

## Screws, nuts and inserts

Buying assortment kits is much cheaper than single parts. The owner used these three:

![The three assortment boxes used in the first build](images/hardware-kits-screws-inserts.jpg)

* **Countersunk Phillips kit** (Nivithi, 500 pcs): M2 x 4/5/6/8, M2.5 x 4/5/6/8, M3 x 4 and M3 x 5. It has no M3 x 6.
* **Button head (round cup hexagon socket, ISO 7380 style) kit** (JINZEYOU, 840 pcs): M2 x 6/10/20/25, M2.5 x 8/12/16/20,
  M3 x 8/12/16/20, plus M2, M2.5 and M3 nuts. It has no cheese head (ISO 4762) and no M3 x 14.
* **Brass heat-set insert assortment** (middle box in the photo).

**Button head screws (ISO 7380) are fine wherever the design notes say cheese head (ISO 4762):** the head diameter of
5.7 mm fits the 6.2 mm seats.

| Screw | Qty | Where | Notes |
|---|---|---|---|
| M3 x 5 countersunk | 10 | Foot cover: 8 into the foot plate, 2 into the floor of the KFV box | The design notes name M3 x 6 (ISO 10642); the owner uses M3 x 5 (2.8 mm of thread in the insert instead of 3.8 mm). All 10 are required: the cover carries the steel |
| M3 x 6 countersunk (M3 x 5 works too) | 1 | Left lid into the screw block | Not M3 x 8: the tip would hit the bottom of the insert hole |
| M3 x 8 button head (ISO 7380) | 4 | Strut bracket onto the back panel | No washer. Not M3 x 12: the tip would reach the interface board |
| M3 x 12 button head | 4 | Rails, rear, 2; KFV box from above, 2 | Cheese head also fine |
| M3 x 14 | 2 | Rails, front | The ideal length. Not in the owner's kits: use M3 x 12 as the workaround (about 2 mm less thread engaged). Never M3 x 16: it bottoms out in the insert hole |
| M2.5 x 6 countersunk | 4 | Back panel to the corner spacers of the display, from behind, head flush | **Not M2.5 x 8**: too long, the display stood proud on the owner's build |
| M2.5 screws as supplied with the display | 4 | Pi onto the four bolts of the display | The Pi sits on the high bolts (owner confirmed) |
| M5 x 30, M4 x 120 | see above | Pivot and strut | Standard hardware |
| Brass heat-set insert M3 x 4 (hole 4.1 mm) | 21 | Foot plate 10, KFV box 2, rails 4, back panel 5 (1 screw block, 4 bracket bosses) | The design notes count 21 for v9. The outer diameter of the kit's insert is unconfirmed: check it against the test coupon before you buy |

All heights, depths and engagement figures come from the design notes (rounds 10 to 13) and the owner's kits. This page
follows the current model.

## Filament

The plate weights are estimates from the part volumes: the solid volume of each part from the print plates (3MF) times
1.24 g/cm3 PLA, times 0.85 for 4 walls and 15 % gyroid (the same convention as the stability calculation in the design
notes). The tree supports of the back panel and failed attempts are not included. The slicer's own numbers were not
available (unconfirmed): replace these with the slicer figures when you print.

| Plate | Contents | Solid volume (cm3) | PLA, solid (g) | PLA, estimate (g) |
|---|---|---|---|---|
| 1 | foot plate, KFV box, left lid, two rails | 179.8 | 223 | 190 |
| 2 | foot cover, strut bracket | 99.3 | 123 | 105 |
| 3 | strut | 51.9 | 64 | 55 |
| 4 | glass ring | 22.2 | 28 | 23 |
| 5 | back panel | 123.5 | 153 | 130 |
| **Total (plates 1 to 5)** | | **476.7** | **591** | **about 503** |
| 6 (optional) | three test coupons | 30.7 | 38 | 32 |

At about 20 EUR per kg for PLA Basic, 0.5 to 0.6 kg is about **10 to 12 EUR** of filament, plus supports and a spare
for a reprint. A single 1 kg spool is enough. See [PRINTING.md](PRINTING.md) for the plates.

## Tools

Soldering iron (inserts at 220 to 230 degrees, and the sockets), solder, hex keys (2.5 mm for M3, others for the rest),
Phillips screwdriver for the countersunk screws, side cutters, a 7 mm drill bit (only for the fix of the first v9 bracket
print), pliers or tweezers (tree supports), a scalpel, a hacksaw if you cut the steel yourself, a file or deburring tool,
a multimeter. Photos of the real parts are in the [build gallery](README.md).
