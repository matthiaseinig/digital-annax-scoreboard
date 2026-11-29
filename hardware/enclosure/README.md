English | [Deutsch](README.de.md)

# StadionUhr housing, layout v9 (round 13)

The 3D-printed housing of the StadionUhr: a weighted foot plate with the display tilting on a pivot (40 to 65 degrees),
a back panel that carries the Raspberry Pi 4 and the interface board, and a glass ring that holds the Waveshare
10.1-DSI-TOUCH-A. The model is parametric OpenSCAD (`enclosure.scad` plus `enclosure_v9.scad`, units mm); the committed
STL and 3MF files are generated from it. This page describes only the current design. Everything older is in
[DESIGN-LOG.md](DESIGN-LOG.md) (German, historical).

Build it: [bill of materials](../../docs/build/BOM.md), [printing](../../docs/build/PRINTING.md),
[assembly](../../docs/build/ASSEMBLY.md). Short parts list and wiring: [docs/HARDWARE.md](../../docs/HARDWARE.md).

## Parts and plates

Print files are in `stl/v9/plates/` (one 3MF per 256 x 256 mm bed, every part already in print orientation, no brim).

| Part | STL | Plate file |
|---|---|---|
| Foot plate with cheeks (upside down) | `stl/foot_plate.stl` | `print_plate_v9_1.3mf` |
| KFV box (socket capsule) | `stl/kfv_box.stl` | `print_plate_v9_1.3mf` |
| Left lid | `stl/v9/lid_v9.stl` | `print_plate_v9_1.3mf`, alone: `print_plate_v9_lid.3mf` |
| Rails, left and right | `stl/strut_rail_l.stl`, `stl/strut_rail_r.stl` | `print_plate_v9_1.3mf` |
| Foot cover | `stl/foot_cover.stl` | `print_plate_v9_2.3mf`, alone: `print_plate_v9_1b_foot_cover.3mf` |
| Strut bracket | `stl/v9/strut_bracket_v9.stl` | `print_plate_v9_2.3mf`, alone: `print_plate_v9_bracket.3mf` |
| Strut (with break-off support) | `stl/strut.stl` | `print_plate_v9_3.3mf` |
| Glass ring | `stl/v9/glass_frame_v9.stl` | `print_plate_v9_4.3mf` |
| Back panel (tree supports) | `stl/v9/rueckwand_v9.stl` | `print_plate_v9_5.3mf` |
| Test coupons: fit, cheek, KFV (optional, print first) | `stl/fit_coupon.stl`, `stl/cheek_coupon.stl`, `stl/kfv_coupon.stl` | `print_plate_v9_6.3mf` |

`stl/asm_pose/` and `stl/v9/asm_pose/` hold the same parts in their installed pose; only `stability.py` reads them.

## Hardware in short

* 21 brass heat-set inserts M3 x 4: foot plate 10, KFV box 2, rails 4, strut bracket 4, back panel 1.
* Screws: foot cover and KFV floor M3 x 5/6 countersunk (10), KFV box from above M3 x 12 (2), rails M3 x 12 rear (2) and
  M3 x 14 front (2), strut bracket M3 x 8 button head (4), left lid M3 x 6 countersunk (1), display corners M2.5 x 6 (4).
* Feet: 4 large rubber feet, diameter 12 mm, and 5 small self-adhesive pads, diameter 8 mm. No brim on any plate.
* Steel ballast, pivot screws and the rest: see [BOM.md](../../docs/build/BOM.md).

## Regenerate the files

Needs OpenSCAD 2026.10.11 or newer (the export uses the CGAL backend when the installed version has it) and Python 3
with `tools/requirements.txt` (`python3 -m venv .venv && .venv/bin/pip install -r tools/requirements.txt`).

| Command (in this folder) | Result |
|---|---|
| `./export_stl.sh v9` | the v9 parts and their installed poses in `stl/v9/` |
| `./export_stl.sh` | the v9 parts plus the foot parts (`foot_plate`, `kfv_box`, `foot_cover`, `strut`, rails, coupons) in `stl/` |
| `python3 plates_v9.py` | the 3MF plates in `stl/v9/plates/` from the STL files |
| `./render.sh v9 [view ...]` | PNG views in `renders/v9/` (set `RENDER_OUT` for another folder) |
| `python3 cable_v9.py` | rewrites `cable_paths_v9.scad` (cable routes, with clearance checks at 40 to 65 degrees) |

The older layout `v8.7` is still selectable in the model (`-D 'layout="v8.7"'`, `./export_stl.sh v8.7`), but its output
files are no longer committed.

## Checks

| Tool | What it checks |
|---|---|
| `./csg_checks.sh v9` | collision checks of the v9 set (empty result = no collision; `ctrl_` entries are controls that must hit). `./csg_checks.sh list name[+gx][@alpha] ...` runs single checks. Needs numpy |
| `python3 cable_v9.py` | cable routes: radii, table, plate, housing, wire spacing |
| `python3 stability.py` | tipping and sliding with 10 N at the top glass edge, pivot and strut loads; uses `hook_check.py` |
| `python3 cheek_calc.py`, `python3 box_floor_calc.py` | hand calculations for the cheek and the KFV box floor |
| `python3 tools/support_check.py [v9]` | which faces need support at the printer's overhang limit, and unsupported islands (`islands`) |
| `python3 tools/trap_check.py <print-pose.stl>` | closed air pockets that a support could not stand on |

`tools/meshfix.py` is a helper of `plates_v9.py`. Further scripts in this folder (`cable_check.py`, `ug_check.py`, `uc_*`) belong to older
layouts and are kept for the design log.

## Round 14: second tie anchor, M2.5 x 6 corner screws (issue #153)

**Tie anchor.** The foot plate has two tie blocks in front of the centre notch. The block at x -55.6..-47.6 had a slot through the rib behind it (`tie_relief`, 3.6 mm wide), the block at x 47..55 had none, so the tie could hardly be pushed behind the audio cable. `tie_relief()` now cuts behind both blocks (x 49.2..52.8 is new). The cover is byte-identical, the slots stay inside the plate (floor cover, top skin), cables clear. Only `stl/foot_plate.stl`, `stl/asm_pose/plate_asm.stl` and `print_plate_v9_1.3mf` changed. Details and checks: [DESIGN-LOG.md](DESIGN-LOG.md), round 14.

**Workaround for the printed plate** (the foot plate is frozen, the fix is for the published model): from the bay side cut a slot 3.6 mm wide (x 49.2..52.8) from the floor (z 4.7) up to z 13 into the 0.8 mm rib wall (y 44.2..45.0) behind the block at x 47..55 (the left block in a photo from below, front edge at the bottom). Or drill a 4 mm hole at x 51.0, z 9 and file the edges flat. Do not cut deeper than the wall, the steel pocket is behind it. Derived from the model, not tested on a print.

**Corner screws:** M2.5 x 6 countersunk (x 8 was too long, the display stood proud on the owner's build).

## Links

* Build guide: [BOM](../../docs/build/BOM.md), [printing](../../docs/build/PRINTING.md), [assembly](../../docs/build/ASSEMBLY.md)
* [docs/HARDWARE.md](../../docs/HARDWARE.md): device specs, wiring, housing summary
* [DESIGN-LOG.md](DESIGN-LOG.md): the German design log, rounds 1 to 13 and older layouts (historical)
