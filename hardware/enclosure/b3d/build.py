#!/usr/bin/env python3
"""Single entry point of the build123d port of the StadionUhr enclosure v8.2: regenerates everything in b3d/out/ (v8.1: 9 print parts + 3 test coupons).

  out/step/<part>.step        print parts in print pose (STEP AP214, mm)
  out/stl/<part>.stl          same, binary STL (pose identical to ../stl/<part>.stl of OpenSCAD)
  out/asm_pose/<n>_asm.stl    installed-pose parts as ../stl/asm_pose (input of stability.py)
  out/assembly_v8_2.step      assembly at alpha 50 with named, coloured parts (display, Pi, steel, cables, ...)
  out/print_plate_<n>.3mf     the 9 print parts (plates 1 to 3) and the 3 coupons (plate 4) arranged on 256 x 256 mm plates (one 3MF per plate, separate named objects, print pose)

Run: python b3d/build.py   (from hardware/enclosure; any cwd works)
"""
import os
import shutil
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import ctypes  # noqa: E402
import tempfile  # noqa: E402

import trimesh  # noqa: E402
from build123d import Color, Compound, export_step, export_stl  # noqa: E402
from lib3mf import Lib3MF  # noqa: E402

from b3d import assembly as A  # noqa: E402
from b3d.meshfix import split_line_contacts  # noqa: E402  (also used by ../plates_v9.py)

OUT = os.path.join(HERE, "out")
STL_TOL, STL_ANG = 0.01, 0.1            # mm, rad (about 63 facets per circle; the OpenSCAD reference uses 36-gons)
MF_TOL, MF_ANG = 0.01, 0.1              # 3MF tessellation
STAMP = "2026-11-22T00:00:00"           # fixed STEP header time: a rebuild gives identical files
ASM_NAMES = {"rueckwand": "rueckwand_asm", "foot_plate": "plate_asm", "foot_cover": "cover_asm", "strut": "strut_asm",
             "strut_bracket": "bracket_asm", "strut_rail_r": "rail_r_asm", "strut_rail_l": "rail_l_asm"}


def labelled(name, shape, rgb):
    s = shape if not isinstance(shape, list) else Compound(shape)
    s.label = name
    s.color = Color(*rgb)
    return s


def write_3mf(items, path):
    """One 3MF with a separate, named and coloured mesh object per print part (lib3mf). Each mesh must be closed and
    consistently oriented (checked with trimesh before writing)."""
    w = Lib3MF.Wrapper()
    model = w.CreateModel()
    model.SetUnit(Lib3MF.ModelUnit.MilliMeter)
    cg = model.AddColorGroup()
    tmp = tempfile.mkdtemp(prefix="b3d_3mf_")
    try:
        for n, s, rgb in items:
            p = os.path.join(tmp, n + ".stl")
            export_stl(s, p, tolerance=MF_TOL, angular_tolerance=MF_ANG)
            m = trimesh.load(p, force="mesh")
            m.merge_vertices()
            if len(trimesh.grouping.group_rows(m.edges_sorted, require_count=1)) or not m.is_winding_consistent:
                raise RuntimeError(f"3MF: mesh of {n} is not closed / oriented")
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
            obj.SetUUID(str(uuid.uuid5(uuid.NAMESPACE_URL, "stadionuhr/v8.2/object/" + n)))     # fixed ids: reproducible file
            model.AddBuildItem(obj, w.GetIdentityTransform()).SetUUID(str(uuid.uuid5(uuid.NAMESPACE_URL, "stadionuhr/v8.2/item/" + n)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    model.SetBuildUUID(str(uuid.uuid5(uuid.NAMESPACE_URL, "stadionuhr/v8.2/build")))
    model.QueryWriter("3mf").WriteToFile(path)


def main():
    t0 = time.time()
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    for d in ("step", "stl", "asm_pose"):
        os.makedirs(os.path.join(OUT, d))
    times = {}
    solids = {}
    for n, fn in (("foot_plate", A.foot_plate.solid), ("kfv_box", A.kfv_box.solid), ("foot_cover", A.foot_cover.solid), ("hatch", A.hatch.solid),
                  ("rueckwand", A.rueckwand.solid), ("strut", A.strut.solid), ("strut_bracket", A.strut_bracket.solid),
                  ("strut_rail_l", A.strut_rail_l.solid), ("strut_rail_r", A.strut_rail_r.solid)):
        t = time.time()
        solids[n] = fn()
        if not solids[n].is_valid:
            raise RuntimeError(f"{n}: OpenCascade reports an invalid solid")
        times[n] = time.time() - t
    prints = A.print_parts(solids)
    for n, s in prints.items():
        labelled(n, s, A.PRINT_COLORS[n])
        export_step(s, os.path.join(OUT, "step", n + ".step"), write_pcurves=False, timestamp=STAMP)
        export_stl(s, os.path.join(OUT, "stl", n + ".stl"), tolerance=STL_TOL, angular_tolerance=STL_ANG)
    asm_src = dict(solids, foot_plate=solids["foot_plate"].fuse(solids["kfv_box"]))   # v8.1: plate_asm = plate + screwed KFV box (as plate_solid)
    for n, a in ASM_NAMES.items():
        # ASCII like ../stl/asm_pose: stability.py parses the "vertex" lines
        export_stl(asm_src[n], os.path.join(OUT, "asm_pose", a + ".stl"), tolerance=STL_TOL, angular_tolerance=STL_ANG, ascii_format=True)
    t = time.time()
    asm = Compound(children=[labelled(n, s, c) for n, s, c in A.assembly(solids)])
    asm.label = "StadionUhr_enclosure_v8_2_alpha50"
    export_step(asm, os.path.join(OUT, "assembly_v8_2.step"), write_pcurves=False, timestamp=STAMP)
    times["assembly"] = time.time() - t
    t = time.time()
    for i, plate in enumerate(A.plate_layout(prints), 1):
        write_3mf(plate, os.path.join(OUT, f"print_plate_{i}.3mf"))
    times["3mf"] = time.time() - t
    total = time.time() - t0
    size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(OUT) for f in fs)
    print("built: " + ", ".join(f"{k} {v:.1f}s" for k, v in times.items()))
    print(f"outputs in {OUT}: {size / 1e6:.1f} MB, total {total:.1f} s")


if __name__ == "__main__":
    main()
