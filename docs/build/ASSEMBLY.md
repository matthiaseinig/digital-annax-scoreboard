English | [Deutsch](ASSEMBLY.de.md)

# Assembly guide

Step by step from the printed plates to a finished StadionUhr. Each step lists the parts, the screws and the tools, shows
the render and, where the owner took one, the photo of the real thing.

Before you start: [print the parts](PRINTING.md), [buy the parts](BOM.md), and read the box
[Fixes for the first v9 print](#fixes-for-the-first-v9-print) at the end if you hold prints of the first v9 set. The wiring
and the pinout are in [HARDWARE.md](../HARDWARE.md#wiring), [interface-board.md](../interface-board.md) and the
[ANNAX reference](../annax/connections.md). The German design notes with every measurement are in
[hardware/enclosure/README.md](../../hardware/enclosure/README.md) (rounds 10 to 13).

> **Priority 1: the scoreboard must not be damaged or disturbed in game operation.** Never connect a Pi pin to socket pin 1
> (+24 V) or to the shield, and never let two transmitters drive a line at the same time: unplug the original ANNAX controller
> before the StadionUhr sends.

> This is the design of housing round 13 (issue #147). Everything is taken from the design notes and the owner's real
> build. What is not confirmed on a real device is marked **unconfirmed**.

![The shell with the display, the glass ring and the back panel, exploded](images/renders/render-exploded-shell.png)

*Overview of the shell, exploded: the display module, the glass ring and the back panel; the left lid (blue, right) is pulled out. The render shows no strut bracket, no strut and no foot.*

## Order of the steps

| Step | What | Printed parts |
|---|---|---|
| 1 | Prepare the steel and insert it | foot plate |
| 2 | Set the heat-set inserts | all |
| 3 | Rails | foot plate, rails |
| 4 | KFV socket box | KFV box |
| 5 | Twisted pairs under the Pi | |
| 6 | Interface board, display power lead, Pi, USB-C | |
| 7 | Glass ring onto the back panel | glass ring, back panel |
| 8 | UGREEN adapter with foam tape | back panel |
| 9 | Back panel onto the display | |
| 10 | Plugs from behind, left lid | left lid |
| 11 | Display onto the foot plate: pivot screws | |
| 12 | Strut bracket and strut | strut bracket, strut |
| 13 | Cables in the foot | |
| 14 | Foot cover with its 10 screws, feet | foot cover |
| 15 | Final checks | |

The order is adapted from the design notes ("Montage v9"), it does not follow them exactly. The notes dry-fit and glue the glass ring (here step 7) **before** they prepare the display (here steps 5 and 6); you should do the same, because the dry fit needs the bare display and the glue needs 24 hours to cure. The owner's list put the interface board before the pairs; the notes lay the pairs first, **before the Pi sits on its bolts**, because they run between the sheet and the Pi. That is kept here.

## Tools

Soldering iron with a clean tip, solder, hex keys (2.5 mm for M3), Phillips
screwdriver (countersunk screws), side cutters, pliers or tweezers, scalpel, small file, multimeter, a soft cloth to lay the
display on, a 7 mm drill bit for one of the fixes. For the steel: a hacksaw and a file only if you cut it yourself.

---

> **Do NOT remove the protective film from the display glass until the device is completely assembled and tested.** It protects the glass from scratches, glue and fingerprints during the whole build. Peeling it off is the very last action (step 15).

## Step 1: Prepare the steel and insert it

![Four steel bars, deburred and zinc sprayed: three long and one short](images/steel-ballast-bars-zinc-sprayed.jpg)

**Parts:** 3 flat bars S235 40 x 12 x 175 mm (659 g each) and 1 flat bar 25 x 12 x 72 mm (170 g), about 2.1 kg in all. **Tools:** hacksaw (if cutting), file, cold galvanizing spray.

1. The owner bought the bars pre-cut. If you cut them yourself: 175 mm plus or minus 2 mm and 72 mm.
2. **Deburr** every cut edge with the file, so no burr cuts the printed pocket or a cable.
3. **Zinc spray** the surfaces and cut edges and let them dry.
4. Lay the foot plate with the cavity side up. Drop the three long bars into the three main pockets and the short bar into the small pocket at the top left (seen as in the photo). **Crush ribs** in the pockets hold the bars.

![The foot plate with all four zinc sprayed steel bars in their pockets](images/foot-plate-steel-bars-installed.jpg)

*Foot plate seen from below, all four bars in place, before the cover goes on: three side by side, the short one in the small pocket at the top left.*

![Render of the foot plate from below with the steel pockets](images/renders/render-foot-plate-below.png)

*The same view as a render of the plate alone: the pockets are empty, no steel is drawn. The steel can go in at any time before the cover (step 14); the design notes list it
late, the owner's photo shows it before the cables. Both work (unconfirmed which is easier).*

## Step 2: Set the heat-set inserts

![Foot plate, rails and KFV box with the brass inserts set, flush with the surface](images/foot-plate-kfv-box-rails-heat-set-inserts.jpg)

*Foot plate, rails and KFV box with the inserts set flush. The two empty holes in the middle rib are the larger rail
screw head seats (6.2 mm), not insert holes.*

**Parts:** 21 brass heat-set inserts M3 x 4, hole diameter 4.1 mm. **Tools:** soldering iron at 220 to 230 degrees (PLA), tweezers.

| Part | Inserts | Where |
|---|---|---|
| Foot plate | 10 | 8 for the cover screws, 2 in the posts for the two top screws of the KFV box |
| KFV box | 2 | in the two bosses of the box floor (hole from below) |
| Rails | 4 | 2 in each rail |
| Back panel | 5 | 4 in the bosses of the strut bracket (from the outside, flush), 1 in the screw block at the port field (for the left lid) |
| **Total** | **21** | |

How:

1. Put the insert on the hole, set the iron on it and press **straight** in until the insert is **flush** with the surface. Do not
   push it past the surface.
2. Let it cool about 10 seconds without touching it.
3. Check each one with a screw of the right size before you build on it. A crooked insert is easier to fix now.
4. On the back panel the notes allow two ways for the 4 bracket inserts: pressed in from the **outside**, flush (the owner's way), or from the inside into the pocket of the boss. Use the owner's way.

The brass inserts in the owner's kit are listed as "M3 x 4 x 5"; **the outer diameter is unconfirmed**. The model holes are 4.1 mm. Press one into the
`kfv_coupon` first.

## Step 3: Rails

![Render of the underside without the cover: rails, steel, cables and the KFV box](images/renders/render-below-cover-off.png)

*The base from below with the cover off.*

**Parts:** both rails (the notched strut rails), 4 screws. **Screws:** rear M3 x 12 (2), front M3 x 14 (2, ideal). **Tools:** 2.5 mm hex key.

1. Lay each rail in its **0.5 mm pocket** in the top of the plate.
2. Screw it from below (cavity side) with the head in the 6.2 mm seat in the middle rib: **rear M3 x 12**, **front M3 x 14**.
3. If you have no M3 x 14 (the owner's kits have none): use **M3 x 12 at the front** too. It engages about 2 mm less. **Never M3 x 16**: it bottoms out in the insert hole.
4. **Do not glue the rails.** They carry the load of the strut. Button head screws (ISO 7380) work in place of cheese head.

## Step 4: KFV socket box

![Render of the KFV box with the sockets XD and XP](images/renders/render-kfv-box.png)

**Parts:** KFV box (with 2 inserts), 2 Lumberg KFV 60 sockets with M18 nuts, 2 twisted pairs (red/white for XD, yellow/white for XP, 51 to 51.5 cm: the owner's real pairs, yellow/white XP 51.5 cm, red/white XD 51 cm), 2 two-pin Dupont plugs, heat-shrink. **Screws:** 2 x M3 x 12 (box to plate, later). **Tools:** soldering iron, M18 spanner or the key head (the nuts are 24 mm across the flats), multimeter, superglue.

1. Push each KFV 60 socket from **behind** into its hole of the box (XD on the left, XP on the right, as engraved on the box).
2. Fit the M18 nuts from below. **Turn one flat side of the hex nut down** (toward the cover), not a corner. The round nut pockets in the cover then leave
   a gap of 0.29 mm per side; with a corner down it would be about 4 mm.
3. Tighten the nut (key on the nut flats), then put a **drop of superglue** on the coupling nut thread (the owner's decision: superglue is enough, no thread locker). Which exact face gets the drop is unconfirmed.
4. Solder each twisted pair to **two adjacent outer solder cups** of its socket: the coloured wire (red or yellow) on one pin, white on the next. The owner wired both sockets identically.

![The solder side of both KFV sockets, a pair on two adjacent pins each](images/kfv-sockets-solder-side-wiring.jpg)

*Solder side: in the photo's orientation the coloured wire sits on the left of the two pins, the white wire on the right. The pin numbers are not
legible in the photo.*

> **Which pins (unconfirmed):** per the [ANNAX reference](../annax/connections.md#plug-pinout) the socket carries +24 V on pin 1, 0 V on pin 6 (centre),
> DP on pin 4 and DN on pin 5. The owner's pairs sit on two adjacent outer pins, but **which two is unconfirmed**, and
> which colour goes to which pin is unconfirmed too. If the board does not react, check that both wires of the cable sit on DP (pin 4) and DN (pin 5) as in the pin table, and nothing on pin 1 (+24 V) or pin 6 (0 V) ([troubleshooting](../interface-board.md#test)).
>
> **Mandatory check before the scoreboard is connected:** with the multimeter in continuity mode, check on both sockets that **neither wire of the pair is on
> pin 1 (+24 V) or on pin 6 (0 V)**. Do not plug in an ANNAX plug or connect the scoreboard until this is done.

![The two finished board cables: red/white pair for XD, yellow/white pair for XP](images/kfv-socket-cables-xd-red-xp-yellow.jpg)

*The finished cables: socket at one end, 2 pin Dupont plug at the other, one heat-shrink sleeve near the plug. Red/white = XD (penalty time), yellow/white = XP (game clock).*

5. Fit the Dupont plug onto the other end of each pair. Before you plug in, check that both wires of the cable sit on DP (pin 4) and DN (pin 5) as in the pin table, and nothing on pin 1 (+24 V) or pin 6 (0 V) (a wrong connection gives no or garbled data).

![The KFV box from inside with both sockets wired](images/kfv-box-inside-sockets-wired.jpg)

*From inside: both sockets mounted, a pair on each, and the screw bosses of the box.*

![The KFV box from outside with the labels XD and XP](images/kfv-box-front-xd-xp-labels.jpg)

6. Mount the box on the plate now (the design notes do this in their step 2, with the rails, before the cables): set it from **above**, ribs into the opening, roof on the plate, pads on the posts, and fasten it with **2 x M3 x 12** into the post inserts. Hand tight with the 2.5 mm key, about 0.4 Nm, never above 0.8 Nm (the posts are only 6.5 mm high).

## Step 5: The twisted pairs under the Pi

The pairs lie **between the sheet of the display and the Pi**, so lay them **before the Pi is screwed on its bolts**.

![The display with the Pi 4 and the interface board; the pairs are not yet laid](images/display-back-pi4-with-interface-board.jpg)

*The display with the Pi 4 and the interface board (owner's photo). The pairs are not in this photo, and the Pi is already screwed on: lay the pairs first. They start at the interface board, run along the long Pi edge toward the USB/Ethernet end (left in the photo) and go under the Pi there, as in the route below.*

**Parts:** the two pairs, one **heat-shrink sleeve per pair** (not one common sleeve). **Tools:** heat gun or lighter, side cutters.

Route (from `cable_v9.py`):

1. Start at the interface board's place (top right of the Pi, the end of the GPIO header with pin 1).
2. Run both pairs outside along the **long Pi edge** on the sheet toward the USB/Ethernet end, behind the upper bolt at that end.
3. There, go **under the Pi**, at the rear end of the USB and network sockets downward (toward the USB-C edge), across over the lower bolt up to **before the SoC** (not under the SoC: heat), and out under the lower Pi edge to the centre opening.
4. Lay them flat on the sheet, do not cross them. The socket ends point through the later centre opening toward the foot.
5. A twisted pair is about 2 mm thick (measured), so it slides freely under the Pi (gap of 4.0 mm).

**Christian's advice (relayed by the owner):**

* **Chafing:** the pair must not chafe against the rough **solder side** of the Pi board through vibration. Put a **sleeve of heat-shrink over each pair** along the stretch under the Pi, **one sleeve per pair** (so the pairs can still move against each other). Alternatives: Kapton tape on the Pi's underside, or a guide.
* **Antenna:** keep the pairs as **far as possible from the Wi-Fi and Bluetooth antenna** (the radio module and the PCB antenna of the Pi). Otherwise they can cost signal strength and carry 2.4/5 GHz into the scoreboard wiring. The old system is low-tech and will not break, but avoid it anyway. The owner routes them under the Pi at the USB/Ethernet end. **Unconfirmed:** whether that end is far enough from the antenna has not yet been checked against the official Raspberry Pi mechanical drawing; this is an open check.

## Step 6: Interface board, display power lead, Pi, USB-C

![The back of the display with the Pi 4, the interface board and the power lead](images/display-back-pi4-with-interface-board.jpg)

*The back of the Waveshare 10.1 inch DSI display with the Pi 4 and its heat sinks screwed on, the DSI ribbon, and the interface board on the GPIO header with the red/black display power lead running to it.*

**Parts:** Pi 4 with heat sinks, 4 M2.5 screws (as supplied) on the display bolts, interface board, DSI ribbon, the display's red/black power lead, USB-C power cable. **Tools:** small Phillips screwdriver.

1. Screw the **Pi** onto the **four high bolts** of the display (do not clamp the pairs under it; the gap is 4.0 mm and the pair 2 mm).
2. Plug the **interface board** onto the GPIO header (2 x 5 header, Pi pins 1 to 10).
3. Plug the two Dupont plugs of the pairs onto the board **under the overhang of the board**, parallel to the display, leaving toward -x. XD (red/white) and XP (yellow/white): check against the labels and [interface-board.md](../interface-board.md). **Which header of the board takes the pairs is unconfirmed**: do not assume it, check the board before you plug in.
4. Plug the display's **power lead (red 5 V, black GND)** into the board's header for it and lay it flat on the sheet to the power input next to the DSI socket. **Which header takes the display lead is unconfirmed**: the design notes put the display power on a 3 pin JST on side pins of the board (with a 2 pin socket at the display end), but the board has a 2 x 5 header to the Pi and a 3 pin header, and the owner has not said which is which. The board passes the 5 V through; nothing from the display goes to the Pi header directly. The position of the power input on the display is an assumption of the model (unconfirmed on the real display). Check polarity with the meter.
5. Fit the **DSI ribbon** (Pi DSI1).
6. Plug the **USB-C power cable in now**, while the shell is still open: lay it from the inside through the centre opening in a loop **around Stift 1** (the strain-relief pin of the back panel, not a socket pin), then to the Pi's socket. After the shell is on, you cannot reach it.

![Christian's interface board, component side](images/christian-interface-board-component-side-a.jpg)

*The reference interface board built by Christian Fischbach: two transistors, resistors, a 2 x 5 header to the Pi and a 3 pin header.*

## Step 7: Glass ring onto the back panel

![Render of the rear straight on the shell with the lid](images/renders/render-rear-straight.png)

**Parts:** glass ring (plate 4), back panel (plate 5), CA gel or 2 component epoxy (no solvent glue), P240 paper, isopropanol, a 1 to 2 kg weight.

> **Leave the protective film on the glass.** Keep glue away from the edge of the film (a glue line under the film edge is hard to remove); wipe squeezed-out glue at once.

1. **Dry fit first.** Put the ring on the back panel (the tongue of the **ring** into the groove of the **panel**), insert the display and tighten the 4 corner screws. The glass goes in without force. Measure the glass front **behind** the front edge of the ring: target 0.3 to 0.5 mm. If it is off, print the ring at the other height (the design notes give 12.2 or 12.6). Check the gap glass to ring on both long sides (the design notes: 0.25 and 1.42 mm). Take everything apart again.
2. Sand the glue faces (P240) and degrease with isopropanol.
3. Lay the **ring with its visible front edge down** on a flat plate: tongue and glue face point up.
4. Run a **thin bead on the ring**: on the flange face outside and inside of the tongue and all around the tongue. **Leave the innermost strip of the flange face (1.2 mm wide, at the glass edge) free**, and put **no bead into the groove of the panel** (it lies at the bottom and the glue would run out).
5. Put the back panel on **front side down** (groove over the tongue), weigh it evenly (1 to 2 kg), wipe the glue that squeezes out at the outer chamfer.
6. Cure: CA about 10 minutes hand-firm, 24 hours full; epoxy per its datasheet.

## Step 8: UGREEN adapter with foam tape

![Render of the UGREEN holder seen from the display side: two rails, two cross bars, a stop](images/renders/render-ug-holder-inside.png)

*The new holder is open toward the display: two rails, two cross bars, a stop with a slot for the jack.*

**Parts:** back panel with the ring, UGREEN USB audio adapter, 1.0 mm double-sided **foam tape**. **Tools:** scissors.

Do this **after the glue has cured and before the shell goes on the display**:

1. Lay the back panel with its **front side up**.
2. Stick the **foam tape on the two cross bars**.
3. Press the adapter **from above** (from the display side) between the rails, with its **flat side toward the bars**, and slide the jack socket to the stop (+x). The adapter is modelled 19 mm wide (measured 18.5 to 19).
4. If the tape comes off later, the adapter stays caught between the cross bars and the display in the rails.
5. Lay the **UGREEN USB cable from above** into the slot of the band wall and lead the plug through the window under the lid toward the back.

![Insert of the adapter, 30 mm before the seated position](images/renders/render-ug-insert-1.png)
![Adapter seated, cable in the slot of the band wall](images/renders/render-ug-seated.png)

*Left: the adapter is inserted from the display side. Right: seated, the cable in the slot (yellow is the tape).*

The audio plug is plugged in later (step 10).

## Step 9: Back panel onto the display

**Parts:** display with the Pi (step 6), the glued shell, 4 x M2.5 x 6 countersunk screws (not x 8: too long, the display stood proud on the owner's build), 2 display buffers 8 x 1.5 mm. **Tools:** Phillips screwdriver.

1. Stick the **two display buffers** (8 x 1.5 mm) into the recesses of the back panel.
2. Lay the display **glass down on a soft cloth**.
3. Thread the socket ends of the pairs, the USB-C cable, the audio cable and the network cable through the **centre opening** of the panel **first**.
4. Lower the shell over the display: the glass goes into the ring, the spacers of the display touch the back panel.
5. Screw **4 x M2.5 x 6 countersunk** (not x 8) from behind into the corner spacers, heads flush.

![The back panel fitted on the display](images/back-panel-fitted-on-display-ugreen-cables.jpg)

*The back panel on the display (first v9 print, the owner's workaround after cutting off the UGREEN holder): the Pi shows through the vent fields, the UGREEN adapter lies in the centre opening, the ANNAX pairs exit there and the USB cable loops through the cut slot at the top. The redesigned holder of step 8 replaces this workaround.*

## Step 10: Plugs from behind and the left lid

![The lid inserted from behind, 40 mm before the seat](images/renders/render-lid-insert-1.png)
![The lid seated](images/renders/render-lid-seated.png)

**Parts:** left lid (plate 1), **1 x M3 x 6 countersunk** (M3 x 5 works too). **Tools:** Phillips screwdriver.

1. With the lid off, plug the UGREEN **USB plug into USB 2** of the Pi, and the network cable (if you use it) into the RJ45 port, from behind.
2. Lay each cable from above into its slot of the band wall.
3. Put the **lid straight from behind** onto the display (toward the display), the cables go from the front edge into the slots in the lid floor. There is no tongue and no swivelling: the lid moves in one direction only.
4. Fasten it with **one M3 x 6 countersunk** (or x 5) into the insert of the screw block. **Not M3 x 8:** the tip would hit the bottom of the insert hole 0.9 mm before the head seats. One screw is enough (the lid holds in the plane by the band, the port field and the joint).
5. Plug the **audio jack** from behind through the centre opening: go in vertically 15 mm to the right of the socket, then move to the left and plug in.

![The jack behind the centre opening, plugged](images/renders/render-ug-audio-plugged.png)

*Section: the jack plugged in.*

## Step 11: Display onto the foot plate: pivot screws

![Render of the finished device from the front at 52.5 degrees](images/renders/render-front-34.png)

**Parts:** 2 x M5 x 30 with 15 mm washer, 2 sliding washers M5 (10 x 1 mm), 2 nyloc nuts M5. **Tools:** 8 mm spanner, hex key as needed.

1. Put the display with the shell **between the cheeks** of the foot plate.
2. On each side: M5 x 30 with the washer **from outside**, the **sliding washer between the hub and the cheek**, the **nyloc nut** in the pocket of the hub.
3. Tighten the nyloc nut so that the display swings without play (the design notes give no torque).

![The back panel hinged on the foot plate on its pivot screws](images/back-panel-on-foot-plate-hinged-rails.jpg)

*The back panel hinged on the foot plate (owner's photo, first v9 print, laid flat): the pivot screws sit at the two hubs, the rails and the KFV box are on the foot plate, the strut bracket and the strut are not fitted yet.*

## Step 12: Strut bracket and strut

![Section through the bracket screws at 52.5 degrees: the heads (black) in their seats, the strut blue](images/renders/render-bracket-section.png)

*Section through the screws at 52.5 degrees: heads in the counterbores, clear of the strut.*

**Parts:** strut bracket (plate 2), strut (plate 3), **4 x M3 x 8 button head (ISO 7380)**, strut bolt M4 x 120 (cut to about 108 mm and deburred), washer M4, nyloc nut M4. **Tools:** 2.5 mm hex key, hacksaw, file.

1. Fasten the **bracket to the back panel** with **4 x M3 x 8 button head, no washer**, heads in the 6.5 mm counterbores. The inserts sit flush from outside; 4 threads engage; the tip stays 2.3 mm clear of the interface board. **Not M3 x 12** (the tip would reach the board). **Hand tight.**
2. Break the support off the strut (the fins).
3. Mount the strut on the **M4 bolt** with washer and nyloc nut in the bracket.
4. Hook the strut into the **notched rails**: the notches set the tilt, 40 to 65 degrees in 5 degree steps.

![Render of the rear left: strut in the rails, bracket on the back panel](images/renders/render-rear-left-lid.png)

## Step 13: Cables in the foot

![The foot plate from below with the final cable routing](images/foot-plate-cables-routed-final.jpg)

*The owner's final routing, seen from below (the plate stands with the display at the left): USB-C power cable in the left lane, audio cable and both ANNAX pairs in the right lane, no network cable. The two lanes are interchangeable.*

**Parts:** USB-C power cable, audio cable, network cable (optional), both pairs, cable ties 2.5 x 100 mm. **Tools:** side cutters.

All cables enter and leave through the **centre front notch** of the plate. Lay them **before the cover** and with the display at about 65 degrees for the tie points.

* **USB-C power cable:** left side lane (the former network lane), as in the photo above.
* **Audio cable and both ANNAX pairs:** right side lane, to the KFV sockets at the rear. The two lanes are interchangeable.
* **No network cable** in the owner's build (the device runs on the Wi-Fi of the Pi). If you use one, it takes a lane of its own.
* The cables lie on the cover plate (0.3 mm clear). **All cables fit with the cover on** (the owner confirms).
* **The routing is free.** Without the network cable the audio can go left; the power cable can go left to keep it away from the ANNAX pairs.
* Tie the cables at the tie ribs for strain relief (about 6 ties; the BOM lists 10). **Both tie anchors in front of the centre notch have a pass-through slot through the rib behind the block since round 14.** On a plate printed before that, the block at x 47..55 has none, see the [fix box](#fixes-for-the-first-v9-print).

![Both tie anchors seen from the front: the tie passes through the rib slot on one side, the other side has none](images/foot-plate-tie-ribs-front-view.jpg)

*The two tie anchors of the first print (owner's photo, from below, front edge at the bottom, so +x is at the left): the anchor at the right (x -55.6..-47.6) has a slot through the rib behind its block and takes the tie easily. The anchor at the left (x 47..55) has none, so the tie cannot be pushed behind the cable.*

![The same plate, close to the anchors: the tie passes through the slot in the rib](images/foot-plate-tie-ribs-slot-and-no-slot.jpg)

*The same print from straight below (front edge at the right, +x at the bottom): the tie runs through the slot behind the block at the top (x -55.6..-47.6). The block at the bottom (x 47..55) has no slot.*
* Leave enough length for the display to swing between 40 and 65 degrees. The owner's pairs (51 to 51.5 cm) fit, but the reserve is small: the route needs 491 to 509 mm (design notes), so do not make them shorter. It is not enough to lift the KFV box about 30 mm in service; the notes say to separate the pairs at their coupling for that.

![Render of the cable routes under the plate](images/renders/render-cable-route.png)

*Render of the cable routes in the model, seen from below (the plate is drawn transparent).*

## Step 14: Foot cover with its 10 screws, and the feet

![The exploded KFV box floor: the two box screws and the cover from below](images/renders/render-exploded-kfv-floor.png)

**Parts:** foot cover (plate 2), **10 x M3 x 5 countersunk** (8 plate, 2 box), 4 large feet 12 mm x 4.25, 5 small pads 8 mm. **Tools:** Phillips screwdriver.

1. Put the cover on **from below**, last. The M18 nuts sit in their pockets, flat side down. The cables lie on the cover.
2. First the **2 screws into the floor bosses of the KFV box**, then the **8 screws into the plate inserts**: M3 x 5 countersunk (2.8 mm engaged; the design notes list M3 x 6 with 3.8 mm).
3. **All 10 screws are required: the cover carries the steel.**
4. Stick the **4 large feet** (12 mm diameter, 4.25 mm high) into the **corner recesses** (12.5 mm diameter, 1.5 mm deep). They stand out 2.75 mm.
5. Stick the **5 small pads** (8 mm) on the flat underside in the **0.2 mm round marks** (8.6 mm diameter): one at each side of the middle row and three under the steel. Their height should equal or be slightly less than that of the large feet; leave off one layer of adhesive pad if needed. They are reserve against sagging of the steel.

![The base seen from below with the cover on](images/renders/render-bottom-cover-on.png)

## Step 15: Final checks

![The finished StadionUhr in operation: game screen with the clock running at 0:04, protective film still on](images/stadionuhr-running-angle.jpg)

*The finished device in operation (protective film still on). More photos in the [build gallery](README.md#finished-device).*

![The KFV box with both original ANNAX plugs plugged in](images/kfv-box-annax-plugs-connected.jpg)

*The connection to the scoreboard: both original ANNAX plugs (knurled coupling rings, grey cables) in XD and XP.*

* [ ] All 10 cover screws in, the four large feet and five small pads on, no cable pinched.
* [ ] The display swings smoothly; the strut sits in the notches at 40, 45, ... 65 degrees; the pivot nyloc nuts are tight.
* [ ] The 4 bracket screws are **hand tight, M3 x 8, no washer**; the lid screw is **M3 x 6 or x 5**.
* [ ] The pairs: one sleeve each, away from the Pi's antenna and the solder side of the board (unconfirmed antenna check); the multimeter check from step 4 is done: **neither wire is on pin 1 (+24 V) or pin 6 (0 V)**. This check is mandatory before the scoreboard is connected.
* [ ] The device stands firm on the table (about 3.2 kg, 2.1 kg of it steel).
* [ ] Power the Pi and follow [INSTALL.md](../INSTALL.md); do the [test at the Pi](../TEST-AM-PI.md) **before** you connect the scoreboard.
* [ ] On the scoreboard: **unplug the original controller first**, plug in the XP cable, check the clock, then the XD cable. Do not use the pin with +24 V.
* [ ] **Last action, only now: peel the protective film off the display glass.**

---

## Fixes for the first v9 print

The first v9 set (round 12) printed with errors the owner worked around. Round 13 fixes them in the models; if you hold such prints, do this.

| Problem on the first v9 print | Workaround | New part |
|---|---|---|
| The UGREEN box (floor, rails, lips) is closed; the adapter does not go in, a 2.0 mm rail broke off while pulling the supports | **Cut the UGREEN box off** with side cutters or a saw down to the back panel. **Tape the adapter** with foam tape inside the panel at the same place, jack toward the centre opening | new back panel (plate 5) |
| The long cable slot in the band wall came out closed (the slicer supported it) | **Saw the slot open** to the edge (at 48 mm) | new back panel |
| The left lid cannot be fitted (the printed panel has a 45 degree wall hanging over the joint) | **Reprint the lid** with `print_plate_v9_lid.3mf`. Leave the back panel as it is, **do not cut the hook strip**. Cutting the old lid to fit does not work | lid |
| The screw heads of the bracket sit on the rib and poke into the strut | **Reprint the bracket** (`print_plate_v9_bracket.3mf`): this is the primary fix. Alternative on the old bracket: **counterbore** the four seats with a **7 mm drill**. That is a recommendation from a geometry analysis, **tested in the model, not on a print** Drill each seat through the 3 mm rib until the drill rests flat on the bracket plate, no deeper: only then does the head sit at d 39.8 with 1.75 mm clearance to the strut. A shallower counterbore leaves the head too high. Use M3 x 8 button head afterwards | bracket |
| The tie anchor in front of the centre notch with the block at x 47..55 (left in the underside photo) has no pass-through slot in the rib behind it: the tie cannot be pushed behind the cable | **Cut the slot yourself** in the 0.8 mm rib wall (y 44.2 to 45.0) behind the block: 3.6 mm wide, centred at x 51.0 (x 49.2 to 52.8), from the bay floor (z 4.7) up to z 13. Or **drill a 4 mm hole** at x 51.0, z 9 and file the edges flat. Cut from the bay side and do not go deeper than the wall: the steel pocket is behind it. The cover is not affected. **Alternative without tools:** push the tie tip with flat pliers through the gap behind the cable (about 1.3 mm), or tie only at the other anchor and the ribs. Based on the model geometry (the same slot as at the other block), **not tested on a print** | foot plate (`foot_plate.stl`, plate 1) |
| Display stands proud on the corners | **M2.5 x 6** countersunk instead of x 8 | |
| With the lowered head (new bracket, or the old bracket counterbored) an M3 x 12 reaches the interface board. On the old bracket it cleared the board but hit the strut | **Use M3 x 8** instead of M3 x 12 (button head, no washer) | |

![Inside of the first v9 back panel with the UGREEN adapter and the cables laid](images/back-panel-inside-ugreen-cables-routed.jpg)

*Inside of the first v9 back panel (owner's photo): the UGREEN adapter at the left, a black cable with a plug along the bottom edge, and the two twisted pairs (red/white, yellow/white) running out through the centre opening.*

![The first v9 back panel after the holder was cut off and the supports removed](images/back-panel-inside-cleaned.jpg)

*The back panel of the first v9 print after support removal and the holder cut-off: hook strip, screw block, vents and bracket bosses.*
