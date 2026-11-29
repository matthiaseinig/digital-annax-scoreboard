#!/usr/bin/env python3
"""Print-pose checks (v7.8), for the OpenSCAD STLs (../stl) and the build123d STLs (out/stl):

  * every print part: lowest point z == 0 (|z| <= 0.005 mm), so nothing hangs below the bed;
  * bed contact: area of the downward flat faces on the lowest plane (z <= 0.005), must be >= 15 mm2 (the hatch rests on
    its 0.3 mm friction ribs by design, the foot plate on the lower edge of its skirt); the table lists it per part;
  * the rueckwand is one shell (no closed void shells: the v7.7 engraving was 14 voids 0.6 under the surface);
  * the 3MF plates (out/print_plate_<n>.3mf): every part inside 0..250 x 0..250 (plus the 3 mm bed margin: 3..253 on the
    256 mm bed), at least 5 mm between the bounding boxes of any two parts on a plate, min z == 0, all 12 parts present once.

Run:  python b3d/print_checks.py   (exit 1 if a check fails; also run by parity.py)
"""
import glob
import os
import sys
import zipfile
import xml.etree.ElementTree as ET

import numpy as np
import trimesh

HERE = os.path.dirname(os.path.abspath(__file__))
ENC = os.path.dirname(HERE)
sys.path.insert(0, ENC)
from b3d.assembly import PLATE_GAP, PLATE_OFFSET, PLATE_USABLE  # noqa: E402

PARTS = ["foot_plate", "kfv_box", "foot_cover", "hatch", "rueckwand", "strut", "strut_bracket", "strut_rail_l", "strut_rail_r",
         "cheek_coupon", "kfv_coupon", "fit_coupon"]
TOL_Z, MIN_CONTACT = 0.005, 15.0


def part_row(path):
    m = trimesh.load(path, force="mesh")
    m.merge_vertices()
    zmin = float(m.bounds[0][2])
    down = m.face_normals[:, 2] < -0.999
    contact = float(m.area_faces[down & (m.triangles_center[:, 2] < zmin + TOL_Z)].sum())
    shells = len(m.split(only_watertight=False))
    return zmin, contact, shells


def plates_3mf(path):
    """{object name: Trimesh} of a lib3mf-written 3MF (one mesh object per part, identity transforms)"""
    out = {}
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("3D/3dmodel.model"))
    ns = {"m": root.tag.split("}")[0][1:]}
    for obj in root.iterfind(".//m:object", ns):
        v = np.array([[float(x.get(k)) for k in "xyz"] for x in obj.iterfind(".//m:vertex", ns)])
        f = np.array([[int(t.get(k)) for k in ("v1", "v2", "v3")] for t in obj.iterfind(".//m:triangle", ns)])
        out[obj.get("name")] = trimesh.Trimesh(v, f, process=False)
    return out


def main():
    ok = True
    print(f"{'part':14s} | {'scad z min':>10s} {'contact mm2':>11s} {'shells':>6s} | {'b3d z min':>10s} {'contact mm2':>11s} {'shells':>6s} | result")
    for n in PARTS:
        a = part_row(os.path.join(ENC, "stl", n + ".stl"))
        b = part_row(os.path.join(HERE, "out", "stl", n + ".stl"))
        good = all(abs(r[0]) <= TOL_Z and r[1] >= MIN_CONTACT for r in (a, b))
        if n == "rueckwand":
            good &= a[2] == 1 and b[2] == 1
        ok &= good
        print(f"{n:14s} | {a[0]:10.3f} {a[1]:11.1f} {a[2]:6d} | {b[0]:10.3f} {b[1]:11.1f} {b[2]:6d} | {'PASS' if good else 'FAIL'}")
    seen = []
    files = sorted(glob.glob(os.path.join(HERE, "out", "print_plate_*.3mf")))
    print(f"\nplates (usable {PLATE_USABLE:.0f} x {PLATE_USABLE:.0f} on a 256 x 256 bed, margin {PLATE_OFFSET:.0f}, gap >= {PLATE_GAP:.0f}):")
    for fn in files:
        objs = plates_3mf(fn)
        boxes = {n: m.bounds for n, m in objs.items()}
        good = True
        for n, bb in boxes.items():
            inside = (bb[0][:2] >= PLATE_OFFSET - 1e-3).all() and (bb[1][:2] <= PLATE_OFFSET + PLATE_USABLE + 1e-3).all()
            good &= bool(inside) and abs(bb[0][2]) <= TOL_Z
        names = sorted(boxes)
        mingap = 1e9
        for i, p in enumerate(names):
            for q in names[i + 1:]:
                gx = max(boxes[p][0][0] - boxes[q][1][0], boxes[q][0][0] - boxes[p][1][0])
                gy = max(boxes[p][0][1] - boxes[q][1][1], boxes[q][0][1] - boxes[p][1][1])
                mingap = min(mingap, max(gx, gy))
        good &= mingap >= PLATE_GAP - 1e-3
        seen += names
        ext = np.max([bb[1][:2] for bb in boxes.values()], axis=0) - PLATE_OFFSET
        ok &= good
        print(f"  {os.path.basename(fn)}: {', '.join(names)}; extent {ext[0]:.1f} x {ext[1]:.1f}, min gap {mingap if mingap < 1e8 else float('nan'):.1f} mm  {'PASS' if good else 'FAIL'}")
    complete = sorted(seen) == sorted(PARTS)
    ok &= complete
    print(f"  all 12 parts exactly once: {'yes' if complete else 'NO'}")
    print("\nPRINT CHECKS " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
