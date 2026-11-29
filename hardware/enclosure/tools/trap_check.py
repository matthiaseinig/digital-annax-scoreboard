#!/usr/bin/env python3
"""Support-removal check (round 13, issue #147): trapped support pockets and thin walls that supports stand on, in print pose.

The part is voxelised from its print-pose STL (slices every DZ, raster DXY in x / y, even-odd fill). An air voxel is "trapped" when
the part has material both below it and above it in the same column: a support there cannot stand on the bed, it stands on the part
(a tree support grows on the part, or the slicer bridges). For each connected trapped region the check reports:
  * volume (mm3) and bounding box (print coordinates);
  * depth: the longest way (through air, 6-neighbourhood) from any voxel of the region to open air (air that is not trapped);
    a support deeper than DEPTH_MAX inside a pocket cannot be reached with pliers (the round-12 UGREEN box: floor on the bed,
    lips and back wall above, one 9.5 mm side opening, about 40 mm deep);
  * thin: area (mm2) of the part's walls thinner than THIN (wall thickness from the 2D distance transform per slice) that touch the
    region, i.e. thin walls the supports stand on or lean against (the round-12 rails 2.0 and lips 1.5 broke when the supports came off).
Gate (exit 1): with --box x0 x1 y0 y1 (print coordinates) only the trapped voxels inside the box count; a region (its part in the box)
with depth > DEPTH_MAX or thin > THIN_AREA fails.
Without --box it is an assessment of the whole part (exit 0), to compare two versions ("must not get worse").
Run: python tools/trap_check.py <print-pose.stl> [--box x0 x1 y0 y1] [--min-vol 50]
Slicing uses manifold3d (robust on STL that are not watertight, e.g. the OpenSCAD CGAL export with line contacts; trimesh sections gave
phantom slices there, round 13 review). Needs numpy, scipy, trimesh, shapely, manifold3d.
"""
import argparse
import sys

import manifold3d
import numpy as np
import shapely
import trimesh
from scipy import ndimage

DXY, DZ = 0.25, 0.4
DEPTH_MAX = 12.0       # mm: deepest support still reachable from an opening
THIN = 2.4             # mm: walls thinner than this may not carry supports (owner, round 13)
THIN_TOL = 0.15        # raster tolerance: walls below THIN - THIN_TOL are counted
THIN_AREA = 4.0        # mm2 of thin wall contact before a region fails


def to_manifold(m):
    """Manifold from a trimesh; a mesh that is not watertight is merged and repaired first (fill holes, consistent normals)."""
    def build(t):
        mesh = manifold3d.Mesh(vert_properties=np.asarray(t.vertices, np.float32), tri_verts=np.asarray(t.faces, np.uint32))
        mesh.merge()
        return manifold3d.Manifold(mesh)
    man = build(m)
    if man.status() != manifold3d.Error.NoError:
        r = m.copy()
        r.merge_vertices()
        trimesh.repair.fix_normals(r)
        trimesh.repair.fill_holes(r)
        man = build(r)
    if man.status() != manifold3d.Error.NoError:
        sys.exit(f"cannot build a manifold from the mesh: {man.status()}")
    return man


def voxelise(path):
    m = trimesh.load(path, force="mesh")
    man = to_manifold(m)
    lo, hi = m.bounds
    xs = np.arange(lo[0] + DXY / 2, hi[0], DXY)
    ys = np.arange(lo[1] + DXY / 2, hi[1], DXY)
    zs = np.arange(lo[2] + DZ / 2, hi[2], DZ)
    gx, gy = np.meshgrid(xs, ys, indexing="xy")
    S = np.zeros((len(zs), len(ys), len(xs)), bool)
    for k, z in enumerate(zs):
        g = shapely.GeometryCollection()
        for e in man.slice(float(z)).to_polygons():
            if len(e) > 2:
                p = shapely.Polygon(np.asarray(e)[:, :2])
                g = g.symmetric_difference(p if p.is_valid else p.buffer(0))
        if g.is_empty:
            continue
        shapely.prepare(g)
        S[k] = shapely.contains_xy(g, gx, gy)
    return S, (xs, ys, zs)


def geodesic_depth(trapped, open_air, limit):
    """steps (voxels, 6-neighbourhood, through trapped air) from open air into the trapped voxels; > limit -> limit + 1."""
    depth = np.full(trapped.shape, np.inf)
    front = ndimage.binary_dilation(open_air) & trapped
    seen = front.copy()
    step = 1
    while front.any() and step <= limit:
        depth[front] = step
        nxt = ndimage.binary_dilation(front) & trapped & ~seen
        seen |= nxt
        front = nxt
        step += 1
    depth[trapped & np.isinf(depth)] = limit + 1      # not reached within the limit (or enclosed)
    return depth


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stl")
    ap.add_argument("--box", nargs=4, type=float, default=None)
    ap.add_argument("--min-vol", type=float, default=50.0)
    a = ap.parse_args()
    S, (xs, ys, zs) = voxelise(a.stl)
    below = np.maximum.accumulate(S, axis=0)
    below = np.concatenate([np.zeros_like(S[:1]), below[:-1]], axis=0)
    above = np.maximum.accumulate(S[::-1], axis=0)[::-1]
    above = np.concatenate([above[1:], np.zeros_like(S[:1])], axis=0)
    trapped = ~S & below & above
    open_air = ~S & ~trapped
    lim = int(np.ceil(60.0 / DXY))
    depth = geodesic_depth(trapped, open_air, lim)
    thin = np.zeros_like(S)
    k = round(THIN / 2 / DXY)
    for i in range(S.shape[0]):
        if S[i].any():
            d = ndimage.distance_transform_edt(S[i]) * DXY
            ridge = ndimage.maximum_filter(d, size=2 * k + 1)
            thin[i] = S[i] & (2 * ridge < THIN - THIN_TOL)
    lab, n = ndimage.label(trapped)
    vvox = DXY * DXY * DZ
    rows, fail = [], 0
    inb = None
    if a.box is not None:
        gx = (xs >= a.box[0]) & (xs <= a.box[1]); gy = (ys >= a.box[2]) & (ys <= a.box[3])
        inb = np.broadcast_to(gy[None, :, None] & gx[None, None, :], S.shape)
    touch = ndimage.binary_dilation(thin) & trapped
    for j, sl in enumerate(ndimage.find_objects(lab), 1):
        reg = lab[sl] == j
        if a.box is not None:          # gate: only the part of the region inside the box counts
            reg = reg & inb[sl]
        vol = reg.sum() * vvox
        if vol < a.min_vol:
            continue
        dmax = float(np.max(depth[sl][reg])) * DXY
        thin_area = float((touch[sl] & reg).sum()) * DXY * DZ
        idx = np.argwhere(reg)
        (k0, i0, h0), (k1, i1, h1) = idx.min(0), idx.max(0)
        x0, x1 = xs[sl[2].start + h0], xs[sl[2].start + h1]
        y0, y1 = ys[sl[1].start + i0], ys[sl[1].start + i1]
        z0, z1 = zs[sl[0].start + k0], zs[sl[0].start + k1]
        inbox = True
        bad = inbox and (dmax > DEPTH_MAX or thin_area > THIN_AREA)
        fail += bad
        rows.append((vol, dmax, thin_area, x0, x1, y0, y1, z0, z1, bad, inbox))
    rows.sort(key=lambda r: -r[1])
    tot = trapped.sum() * vvox
    deep = sum(r[0] for r in rows if r[1] > DEPTH_MAX)
    print(f"{a.stl}: trapped air {tot:.0f} mm3 in {n} regions; listed >= {a.min_vol:.0f} mm3: {len(rows)}; "
          f"deeper than {DEPTH_MAX}: {sum(r[1] > DEPTH_MAX for r in rows)} ({deep:.0f} mm3)")
    for r in rows:
        tag = "FAIL" if r[9] else ("    " if r[10] else " out")
        print(f"  {tag} vol {r[0]:8.0f}  depth {r[1]:5.1f}{'+' if r[1] > 60 else ' '} thin {r[2]:6.1f} mm2  "
              f"x {r[3]:7.1f}..{r[4]:7.1f}  y {r[5]:7.1f}..{r[6]:7.1f}  z {r[7]:5.1f}..{r[8]:5.1f}")
    if a.box is not None:
        print(f"gate box x {a.box[0]}..{a.box[1]} y {a.box[2]}..{a.box[3]}: {'FAIL' if fail else 'PASS'} ({fail} regions)")
        return 1 if fail else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
