#!/usr/bin/env python3
"""Geometric parity of the build123d port against the OpenSCAD reference STLs (same print pose).

For each of the 12 print parts (9 parts + 3 v8.1 test coupons): volume difference (< 0.5 %), bounding box (each face within 0.1 mm) and the volume
of the symmetric difference (A xor B, mesh booleans with manifold3d) as a share of the reference volume (< 1 %).
Extra gate (stricter than the volume shares): the two-way surface deviation, sampled at 1 point per mm2 (at most 50000) on each
surface and measured to the other mesh, must stay <= 0.25 mm. Expected sources: OpenSCAD 36-gon facets (<= 0.03 mm)
and the engraving text layout (OCCT vs FreeType/HarfBuzz, <= about 0.2 mm). Reason: a whole missing M5 bore in the
rueckwand changes the xor volume by only 0.22 % but moves the surface by 5 mm.
Also checks the stability inputs: mass per part (volume x PLA 1.24 g/cm3 x fill 0.85, as stability.py) from the
build123d assembly-pose STLs against the OpenSCAD ones in ../stl/asm_pose (within 1 %), and reruns stability.py
on the build123d STLs to compare its result lines.

Also runs print_checks.py (print pose, bed contact, plate layout).

Run after build.py:  python b3d/parity.py   (exit 1 if any check fails)
"""
import os
import subprocess
import shutil
import sys
import tempfile

import numpy as np
import trimesh
import manifold3d as mf

HERE = os.path.dirname(os.path.abspath(__file__))
ENC = os.path.dirname(HERE)
OUT = os.path.join(HERE, "out")
sys.path.insert(0, ENC)
from b3d import params as P  # noqa: E402

PARTS = ["foot_plate", "kfv_box", "foot_cover", "hatch", "rueckwand", "strut", "strut_bracket", "strut_rail_l", "strut_rail_r",
         "cheek_coupon", "kfv_coupon", "fit_coupon"]
ASM = ["rueckwand_asm", "plate_asm", "cover_asm", "strut_asm", "bracket_asm", "rail_r_asm", "rail_l_asm"]
TOL_VOL, TOL_BBOX, TOL_XOR, TOL_MASS, TOL_DEV = 0.5, 0.1, 1.0, 1.0, 0.25


def load(path):
    m = trimesh.load(path, force="mesh")
    m.merge_vertices()
    return m


def to_manifold(m):
    mesh = mf.Mesh(vert_properties=np.asarray(m.vertices, dtype=np.float32), tri_verts=np.asarray(m.faces, dtype=np.uint32))
    man = mf.Manifold(mesh)
    if man.status() != mf.Error.NoError:
        raise RuntimeError(f"manifold3d rejects mesh: {man.status()}")
    return man


def xor_volume(a, b):
    """volume(A xor B) = V(A - B) + V(B - A), mesh booleans in manifold3d."""
    ma, mb = to_manifold(a), to_manifold(b)
    return (ma - mb).volume() + (mb - ma).volume(), ma.volume(), mb.volume()


def compare(name, ours, ref):
    a, b = load(ours), load(ref)
    va, vb = a.volume, b.volume
    dvol = 100 * abs(va - vb) / vb
    dbb = float(np.abs(a.bounds - b.bounds).max())
    try:
        x, mva, mvb = xor_volume(a, b)
        method = "manifold"
    except RuntimeError as e:
        x, method = sample_xor(a, b), f"points 0.25 ({e})"
    dx = 100 * x / vb
    dev = max(surface_dev(a, b), surface_dev(b, a))
    ok = dvol < TOL_VOL and dbb <= TOL_BBOX and dx < TOL_XOR and dev <= TOL_DEV
    return dict(name=name, v_ours=va, v_ref=vb, dvol=dvol, dbb=dbb, xor=x, dx=dx, dev=dev, ok=ok, method=method)


def surface_dev(a, b, per_mm2=1.0, cap=50000):
    """largest distance from points sampled on the surface of a to the surface of b (deterministic seed)"""
    n = int(min(cap, max(2000, a.area * per_mm2)))
    pts, _ = trimesh.sample.sample_surface(a, n, seed=7)
    _, d, _ = trimesh.proximity.closest_point(b, pts)
    return float(d.max())


def sample_xor(a, b, step=0.25):
    """Fallback: grid points at 0.25 mm in the joint bounding box, contains() on both meshes."""
    lo = np.minimum(a.bounds[0], b.bounds[0]); hi = np.maximum(a.bounds[1], b.bounds[1])
    axes = [np.arange(lo[i] + step / 2, hi[i], step) for i in range(3)]
    n = 0
    for z in axes[2]:
        g = np.stack(np.meshgrid(axes[0], axes[1], [z], indexing="ij"), -1).reshape(-1, 3)
        n += int(np.count_nonzero(a.contains(g) != b.contains(g)))
    return n * step ** 3


def stability_check():
    """Masses from asm-pose volumes and a rerun of stability.py on the build123d STLs."""
    rows, ok = [], True
    for n in ASM:
        va = load(os.path.join(OUT, "asm_pose", n + ".stl")).volume
        vb = load(os.path.join(ENC, "stl", "asm_pose", n + ".stl")).volume
        ma, mb = va * P.RHO_PLA * P.FILL, vb * P.RHO_PLA * P.FILL
        d = 100 * abs(ma - mb) / mb
        ok &= d < TOL_MASS
        rows.append((n, ma, mb, d))
    tmp = tempfile.mkdtemp(prefix="b3d_stab_")
    try:
        for f in ("stability.py", "hook_check.py"):
            shutil.copy(os.path.join(ENC, f), tmp)
        shutil.copytree(os.path.join(OUT, "asm_pose"), os.path.join(tmp, "stl", "asm_pose"))
        ours = subprocess.run([sys.executable, "stability.py"], cwd=tmp, capture_output=True, text=True)
        ref = subprocess.run([sys.executable, "stability.py"], cwd=ENC, capture_output=True, text=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok &= ours.returncode == 0 and ref.returncode == 0
    key = [l for l in ours.stdout.splitlines() if l.startswith(("Gewaehlt", "Mit Gummifuessen", "Kleinste Reserve"))]
    key_ref = [l for l in ref.stdout.splitlines() if l.startswith(("Gewaehlt", "Mit Gummifuessen", "Kleinste Reserve"))]
    same = ours.returncode == 0 and ref.returncode == 0 and len(key) == 3 and key == key_ref
    return rows, key, key_ref, ok and same, ours.stderr + ref.stderr


def main():
    allok = True
    print(f"{'part':14s} {'V b3d mm3':>12s} {'V scad mm3':>12s} {'dV %':>7s} {'bbox mm':>8s} {'xor mm3':>9s} {'xor %':>7s} {'dev mm':>7s}  result")
    for n in PARTS:
        r = compare(n, os.path.join(OUT, "stl", n + ".stl"), os.path.join(ENC, "stl", n + ".stl"))
        allok &= r["ok"]
        print(f"{n:14s} {r['v_ours']:12.1f} {r['v_ref']:12.1f} {r['dvol']:7.3f} {r['dbb']:8.4f} {r['xor']:9.1f} {r['dx']:7.3f} {r['dev']:7.3f}  "
              f"{'PASS' if r['ok'] else 'FAIL'} ({r['method']})")
    print(f"limits: dV < {TOL_VOL} %, bbox <= {TOL_BBOX} mm, xor < {TOL_XOR} % of the OpenSCAD volume, surface deviation <= {TOL_DEV} mm")
    rows, key, key_ref, sok, err = stability_check()
    print(f"\n{'asm part':14s} {'V x 1.24 g':>10s} {'m b3d g':>9s} {'m scad g':>9s} {'d %':>6s}   (stability.py: volume x {P.RHO_PLA*1000:.2f} g/cm3 x fill {P.FILL})")
    for n, ma, mb, d in rows:
        print(f"{n:14s} {ma / P.FILL:10.1f} {ma:9.1f} {mb:9.1f} {d:6.3f}")
    print("stability.py on build123d STLs:")
    for l in key:
        print("  " + l)
    print("stability.py result lines identical to the OpenSCAD run: " + ("yes" if sok else "NO"))
    if err.strip():
        print(err)
    allok &= sok
    from b3d import print_checks
    print("\nprint pose checks (print_checks.py):")
    allok &= print_checks.main() == 0
    print("\nPARITY " + ("PASS" if allok else "FAIL"))
    return 0 if allok else 1


if __name__ == "__main__":
    sys.exit(main())
