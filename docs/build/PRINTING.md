English | [Deutsch](PRINTING.de.md)

# Printing the parts

Which plates to print, what is on each plate, and the settings. The printer used for the first build is a Bambu Lab A1
(bed 256 x 256 mm) with PLA Basic on a textured PEI plate. Any printer with a bed of 250 x 250 mm or more works. The largest part is
243.9 x 150.7 mm (the back panel and the glass ring), and plate 1 fills the bed almost completely (footprint 240 x 242 mm).

Next: [Bill of materials](BOM.md) (filament and cost), [Assembly](ASSEMBLY.md), [photo gallery](README.md).

> The plate files and the design notes belong to housing version **v9** (design rounds 10 to 13, issue #115 and #147). The
> v9 plates are in [hardware/enclosure/stl/v9/plates](../../hardware/enclosure/stl/v9/plates); the German design notes with
> every measurement are in [hardware/enclosure/README.md](../../hardware/enclosure/README.md). Older files (v8.x:
> `stl/rueckwand.stl`, `stl/hatch.stl`, `b3d/out/print_plate_*.3mf`) are history: do not print them.

## Settings for every plate

| Setting | Value |
|---|---|
| Layer height | 0.2 mm |
| Walls | 4 wall loops |
| Infill | 15 % gyroid |
| Brim | **none, on no plate** |
| Elephant foot compensation | 0.15 mm (matters most for the glass ring, which lies with its visible edge on the bed) |
| Supports | none, except the back panel (plate 5, tree supports, below). The strut carries a built-in break-off support |
| Material | PLA. Print the test coupons in the same material as the parts |

Each 3MF holds every part as a named object, already in print orientation, centered on the 256 x 256 bed with a 6 mm
margin all round. Open the plate, check the settings above, slice, print. If a plate does not fit your bed, print the parts one
by one: the orientation of each part is in the table below.

## The plates

| File | Contents | Part sizes (mm) | PLA estimate |
|---|---|---|---|
| `print_plate_v9_1.3mf` | foot plate with cheeks, KFV box, left lid, two rails | 239.0 x 196.6 x 18.2; 89.0 x 28.5 x 48.9; 50.2 x 22.2 x 79.1; 2 x 98.1 x 6.0 x 9.0 | 190 g |
| `print_plate_v9_2.3mf` | foot cover, strut bracket | 233.6 x 204.1 x 2.2; 104.0 x 15.0 x 15.8 | 105 g |
| `print_plate_v9_3.3mf` | strut | 104.0 x 86.9 x 7.8 | 55 g |
| `print_plate_v9_4.3mf` | glass ring (display frame) | 243.9 x 150.7 x 13.4 | 23 g |
| `print_plate_v9_5.3mf` | back panel | 243.9 x 150.7 x 25.3 | 130 g, plus tree supports |
| `print_plate_v9_6.3mf` | test coupons: fit, cheek, KFV (optional, print first) | 70.7 x 28.0 x 23.0; 89.6 x 23.0 x 18.2; 48.3 x 16.5 x 18.0 | 32 g |
| `print_plate_v9_1b_foot_cover.3mf` | foot cover alone (reprint) | 233.6 x 204.1 x 2.2 | 97 g |
| `print_plate_v9_lid.3mf` | left lid alone (reprint) | 50.2 x 22.2 x 79.1 | 10 g |
| `print_plate_v9_bracket.3mf` | strut bracket alone (reprint) | 104.0 x 15.0 x 15.8 | 8 g |

The weights are estimates from the part volume (volume x 1.24 g/cm3 x 0.85 for the walls and infill); see
[BOM.md](BOM.md#filament). The slicer values and the print times are unconfirmed, except the back panel (below). The full set
(plates 1 to 5) is about 500 g, one spool.

Plates 1b, lid and bracket are reprint plates: the same parts as on plates 1 and 2, alone, so you can reprint one part. The
renders below show each plate as it lies on the Bambu bed (256 x 256 mm outline), seen from the top front at an angle.

### Plate 1: foot plate, KFV box, left lid, rails

![Plate 1 on the bed: foot plate, KFV box, left lid and the two rails](images/plates/plate-1.png)

* **Foot plate:** upside down, so the top face and the edges of the cheeks lie on the bed and the steel pockets point up
  (as in the render). No supports. The ceilings of the two rail pockets are short bridges (9 mm); nothing else needs support.
* **KFV box:** back face on the bed, the round socket holes horizontal. No supports.
* **Left lid:** lower edge on the bed. No supports.
* **Rails:** on their side, the cap down. No supports.

### Plate 2: foot cover and strut bracket

![Plate 2 on the bed: the foot cover and the strut bracket](images/plates/plate-2.png)

* **Foot cover:** top face on the bed, so the underside (feet side) is the last layer. The five small foot marks (diameter
  8.6 mm, 0.2 mm deep) are a single-layer hole in the last layer. No supports.
* **Strut bracket:** plate face down. No supports.

### Plate 3: strut

![Plate 3 on the bed: the strut](images/plates/plate-3.png)

Flat. The strut has a **built-in break-off support** under its two fins. Do not add slicer supports. Break the support off
after the print.

### Plate 4: glass ring

![Plate 4 on the bed: the glass ring](images/plates/plate-4.png)

The **visible front edge lies on the bed**, the glue flange with its tongue points up. No supports (the 55 degree slope is part
of the ring). No brim, elephant foot compensation 0.15: a brim left a burr on the glass ring face.

### Plate 5: back panel (the one with supports)

![Plate 5 on the bed: the back panel](images/plates/plate-5.png)

The front side (the glue face to the ring) lies on the bed, so the back of the panel is a ceiling about 22.8 mm above the bed.
This plate needs **tree supports**:

* Support type **tree (auto)**.
* **"On build plate only" off.** The supports stand on the inner floor of the panel and come out through the open front.
* No brim.
* Earlier notes in [HARDWARE.md](../HARDWARE.md#print-settings) suggest a threshold of 30 degrees, 2 interface layers, interface spacing 0.1 mm and a Z distance of 0.2 mm as a starting point. Whether the first print used exactly these is unconfirmed.

The panel has no closed hollow any more (round 13, checked with `b3d/trap_check.py`): the supports can be reached and pulled.

Time: the owner's printer showed about **7 h 38 min** left at 2 % on the first layers (A1 with AMS lite, nozzle 220 degrees,
bed 65 degrees); the total is therefore a little under 8 hours (unconfirmed). 126 layers in all.

### Plate 6: test coupons (optional)

![Plate 6 on the bed: the three test coupons](images/plates/plate-6.png)

Print these before the big parts, same material and profile. They check the pivot gap, the cheek and the insert pull-out.
The pass criteria are in the German design notes ("Probedrucke"). Print times from the notes: `cheek_coupon` about 1 h 10, `kfv_coupon`
about 40 min, `fit_coupon` about 1 h 30. The owner printed them for the first build.

### Reprint plates

| Foot cover alone | Left lid alone | Strut bracket alone |
|---|---|---|
| ![Foot cover alone](images/plates/plate-1b_foot_cover.png) | ![Left lid alone](images/plates/plate-lid.png) | ![Strut bracket alone](images/plates/plate-bracket.png) |

## Photos of the real prints

![The back panel printing on a Bambu Lab A1, first layers](images/printing-back-panel-first-layers-bambu-a1.jpg)

*Back panel, first layers: 2 %, about 7 h 38 min left, 220 degrees nozzle, 65 degrees bed.*

![The back panel mid-print with tree supports](images/printing-back-panel-tree-supports-midway.jpg)

*Mid-print: the outer wall is up, inside a field of tree support trunks.*

![Close-up of the support field](images/printing-back-panel-support-field-closeup.jpg)

*Close-up: how much support the back panel needs.*

![The back panel at 90 percent](images/printing-back-panel-90-percent.jpg)

*At 90 % (layer 118 of 126): the inner face with both honeycomb vent fields.*

![The back panel after support removal and the holder cut-off](images/back-panel-inside-cleaned.jpg)

*The back panel (first v9 print, round 12) after support removal: hook strip, screw block, vents and bracket bosses. The
UGREEN box was cut off by the owner, see "Fixes for the first v9 print" in [ASSEMBLY.md](ASSEMBLY.md#fixes-for-the-first-v9-print).*

Finished parts: the [glass ring](images/printed-glass-ring.jpg), the foot plate from the
[cavity side](images/printed-foot-plate-cavity-side.jpg) and the [top side](images/printed-foot-plate-top-side.jpg), the KFV box
[outside](images/printed-kfv-box-outside.jpg) and [inside](images/printed-kfv-box-inside.jpg), the
[strut parts](images/printed-strut-parts.jpg).

## Removing the supports

* **Back panel:** pull the tree supports out from the edges with narrow pliers or tweezers, then scrape off the remains with a scalpel.
  **Do not sand the inside:** the Pi, the board and the cables sit there and the dimensions count. Work gently around the thin
  bracket bosses and the hook strip: on the first (round 12) print a 2.0 mm rail of the UGREEN box broke off while the supports
  were removed; the box is gone in the new back panel.
* **Strut:** snap the break-off support from under the fins and clean the edge with a scalpel.
* **Everything else:** needs none.

## Which part is for which step

The [assembly guide](ASSEMBLY.md) says in every step which printed part it uses. The overview render (it shows the shell only: display, glass ring, back panel and left lid; the foot, the strut bracket and the strut are not in it):

![The shell, exploded](images/renders/render-exploded-shell.png)
