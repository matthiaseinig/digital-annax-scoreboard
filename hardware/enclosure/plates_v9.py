#!/usr/bin/env python3
"""Print plates (3MF) for the v9 set (#115) from the OpenSCAD STLs, without the build123d port (it has no v9 parts).

Inputs (print pose, from ./export_stl.sh): stl/v9/{rueckwand_v9, lid_v9, glass_frame_v9}.stl (round 9: no side cover any more) and the base parts
stl/{foot_plate, kfv_box, foot_cover, strut, strut_rail_l, strut_rail_r}.stl, the v9 strut bracket stl/v9/strut_bracket_v9.stl (round 13),
coupons stl/{cheek,kfv,fit}_coupon.stl.
Output: stl/v9/plates/print_plate_v9_<n>.3mf, one 3MF per 256 x 256 bed, one named and coloured mesh object per part, every part on z = 0.
Packing as the former build123d port did (shelf packing of the bounding boxes, rotated 90 degrees about z when that makes x >= y,
5 mm gap, coupons on a plate of their own), but with 244 x 244 usable (6 mm edge margin all round; no brim since 2026-11-29: PLA Basic on textured PEI, Bambu A1; if the strut lifts, add a brim on that part only) and
every plate's footprint centred on the 256 x 256 bed. The ring (glass_frame_v9) and the back panel (rueckwand_v9) each get a plate of their own.
Plus print_plate_v9_1b_foot_cover.3mf: the foot cover alone (reprint of just that part, same pose as on plate 2, centred; the foot plate is frozen),
print_plate_v9_lid.3mf: the left lid alone (round 13 reprint, fits the printed round-12 back panel) and print_plate_v9_bracket.3mf:
the strut bracket alone (round 13 reprint). Line contacts (edges with 4 triangles) are split by tools/meshfix.py, so every
object is manifold. STEP is not produced.
Run: python3 plates_v9.py   (needs numpy, trimesh, lib3mf; any cwd)
"""
import ctypes
import os
import sys
import uuid

import numpy as np
import trimesh
from lib3mf import Lib3MF

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "tools"))
from meshfix import split_line_contacts  # noqa: E402

OUT = os.path.join(HERE, "stl", "v9", "plates")
BED, USABLE, GAP = 256.0, 244.0, 5.0           # bed, packing area (6 mm margin all round, no brim), gap between parts
# fixed assignment of the shared parts to plates 1..3 (round 10: the foot cover got larger, free shelf packing would have moved it to plate 1 and the printed foot plate to plate 2)
SHARED_PLATES = [{"foot_plate", "kfv_box", "lid_v9", "strut_rail_l", "strut_rail_r"}, {"foot_cover", "strut_bracket"}, {"strut"}]
COL_DISP, COL_BASE, COL_COVER = (0.17, 0.17, 0.18), (0.52, 0.53, 0.56), (0.45, 0.46, 0.5)
COL_ORANGE, COL_RAIL, COL_CPN = (0.95, 0.5, 0.1), (0.95, 0.75, 0.2), (0.3, 0.75, 0.45)
PARTS = [("rueckwand_v9", "v9/rueckwand_v9", COL_DISP), ("glass_frame_v9", "v9/glass_frame_v9", (0.26, 0.26, 0.29)),
         ("lid_v9", "v9/lid_v9", (0.30, 0.45, 0.75)),
         ("foot_plate", "foot_plate", COL_BASE), ("kfv_box", "kfv_box", COL_RAIL), ("foot_cover", "foot_cover", COL_COVER),
         ("strut", "strut", COL_ORANGE), ("strut_bracket", "v9/strut_bracket_v9", COL_ORANGE),
         ("strut_rail_l", "strut_rail_l", COL_RAIL), ("strut_rail_r", "strut_rail_r", COL_RAIL)]
ALONE = ("glass_frame_v9", "rueckwand_v9")
COUPONS = [("cheek_coupon", "cheek_coupon", COL_CPN), ("kfv_coupon", "kfv_coupon", COL_CPN), ("fit_coupon", "fit_coupon", COL_CPN)]


def load(rel):
    m = trimesh.load(os.path.join(HERE, "stl", rel + ".stl"), force="mesh")
    m.merge_vertices()
    if len(trimesh.grouping.group_rows(m.edges_sorted, require_count=1)) or not m.is_winding_consistent:
        raise RuntimeError(f"{rel}: mesh is not closed / oriented")
    if m.bounds[0][2] < -0.01 or m.bounds[0][2] > 0.01:
        raise RuntimeError(f"{rel}: not on the bed (z min {m.bounds[0][2]:.3f}): print pose expected")
    return m


def pack(items):
    """[(name, mesh, rgb)] -> [[(name, mesh placed, rgb), ...] per plate]; deterministic."""
    prep = []
    for n, m, c in items:
        ext = m.extents
        if ext[0] < ext[1]:
            m = m.copy(); m.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 0, 1]))
            ext = m.extents
        if ext[0] > USABLE or ext[1] > USABLE:
            raise RuntimeError(f"{n}: {ext[0]:.1f} x {ext[1]:.1f} does not fit {USABLE} x {USABLE}")
        prep.append((n, m, c, ext[0], ext[1]))
    prep.sort(key=lambda t: (-t[4], t[0]))
    plates = []                                   # plate: list of rows [y0, height, x_used, [placed]]
    for n, m, c, w, h in prep:
        spot = None
        for pl in plates:
            for row in pl:
                if row[2] + w <= USABLE and h <= row[1]:
                    spot = row; break
            if spot is None:
                y0 = pl[-1][0] + pl[-1][1] + GAP
                if y0 + h <= USABLE:
                    spot = [y0, h, 0.0, []]; pl.append(spot)
            if spot is not None:
                break
        if spot is None:
            spot = [0.0, h, 0.0, []]; plates.append([spot])
        lo = m.bounds[0]
        placed = m.copy(); placed.apply_translation([spot[2] - lo[0], spot[0] - lo[1], -lo[2]])
        spot[3].append((n, placed, c))
        spot[2] += w + GAP
    out = []
    for pl in plates:                              # centre the footprint of each plate on the bed
        items_pl = [p for row in pl for p in row[3]]
        lo = np.min([m.bounds[0] for _, m, _ in items_pl], axis=0); hi = np.max([m.bounds[1] for _, m, _ in items_pl], axis=0)
        sh = [(BED - (hi[0] - lo[0])) / 2 - lo[0], (BED - (hi[1] - lo[1])) / 2 - lo[1], 0.0]
        out.append([(n, m.copy().apply_translation(sh), c) for n, m, c in items_pl])
    return out


def write_3mf(items, path):
    w = Lib3MF.Wrapper()
    model = w.CreateModel()
    model.SetUnit(Lib3MF.ModelUnit.MilliMeter)
    cg = model.AddColorGroup()
    for n, m, rgb in items:
        m = split_line_contacts(m)
        obj = model.AddMeshObject()
        obj.SetName(n)
        verts = [Lib3MF.Position((ctypes.c_float * 3)(*map(float, v))) for v in m.vertices]
        tris = [Lib3MF.Triangle((ctypes.c_uint * 3)(*map(int, f))) for f in m.faces]
        obj.SetGeometry(verts, tris)
        cid = cg.AddColor(w.RGBAToColor(*(int(round(255 * c)) for c in rgb), 255))
        obj.SetObjectLevelProperty(cg.GetResourceID(), cid)
        if not obj.IsManifoldAndOriented():
            raise RuntimeError(f"3MF: mesh of {n} is not manifold")
        obj.SetUUID(str(uuid.uuid5(uuid.NAMESPACE_URL, "stadionuhr/v9/object/" + n)))
        model.AddBuildItem(obj, w.GetIdentityTransform()).SetUUID(str(uuid.uuid5(uuid.NAMESPACE_URL, "stadionuhr/v9/item/" + n)))
    model.SetBuildUUID(str(uuid.uuid5(uuid.NAMESPACE_URL, "stadionuhr/v9/build/" + os.path.basename(path))))
    model.QueryWriter("3mf").WriteToFile(path)


def main():
    os.makedirs(OUT, exist_ok=True)
    for f in os.listdir(OUT):
        if f.startswith("print_plate_v9_") and f.endswith(".3mf"):
            os.remove(os.path.join(OUT, f))
    shared = [(n, load(r), c) for n, r, c in PARTS if n not in ALONE]
    assert sorted(n for g in SHARED_PLATES for n in g) == sorted(n for n, _, _ in shared), "SHARED_PLATES must list every shared part once"
    alone = [[(n, load(r), c)] for n, r, c in PARTS if n in ALONE]     # ring and back panel: big, nothing next to them
    plates = [pk for g in SHARED_PLATES for pk in pack([x for x in shared if x[0] in g])] + [pk for a in sorted(alone, key=lambda a: a[0][0] != "glass_frame_v9") for pk in pack(a)] + pack([(n, load(r), c) for n, r, c in COUPONS])
    fc = [(n, m, c) for n, m, c in shared if n == "foot_cover"]
    lid = [(n, m, c) for n, m, c in shared if n == "lid_v9"]
    br = [(n, m, c) for n, m, c in shared if n == "strut_bracket"]
    plates_extra = [("print_plate_v9_1b_foot_cover.3mf", pack(fc)[0]),   # foot cover alone (reprint; the foot plate is frozen)
                    ("print_plate_v9_lid.3mf", pack(lid)[0]),            # round 13: left lid alone (reprint that fits the printed round-12 back panel)
                    ("print_plate_v9_bracket.3mf", pack(br)[0])]         # round 13: strut bracket alone (reprint, screw heads clear of the strut)
    for name, pl in plates_extra:
        write_3mf(pl, os.path.join(OUT, name))
        print(f"{name}: {pl[0][0]} alone")
    for i, pl in enumerate(plates, 1):
        path = os.path.join(OUT, f"print_plate_v9_{i}.3mf")
        write_3mf(pl, path)
        lo = np.min([m.bounds[0] for _, m, _ in pl], axis=0); hi = np.max([m.bounds[1] for _, m, _ in pl], axis=0)
        print(f"plate {i}: {', '.join(n for n, _, _ in pl)}; footprint x {lo[0]:.1f}..{hi[0]:.1f} y {lo[1]:.1f}..{hi[1]:.1f}, height {hi[2]:.1f} "
              f"-> {os.path.relpath(path, HERE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
