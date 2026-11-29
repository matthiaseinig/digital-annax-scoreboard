#!/usr/bin/env python3
"""Support assessment of the print parts in print pose (v8.0), from the STLs (default ../stl, OpenSCAD reference).

Per part: bed contact (downward faces on z = 0), overhangs steeper than 45 degrees from vertical (face normal
n_z < -cos 45, not on the bed) and flat downward faces (n_z < -0.999, bridges or flat overhangs).
Faces are grouped into connected regions (shared edges). For each region:
  * slanted overhang: area, z range, steepest angle from vertical;
  * flat region: area, z, span = 2 x largest inscribed radius of the region (raster 0.2 mm, distance transform),
    i.e. the bridge length if the region is anchored on its whole outline (a cantilever edge makes it worse: listed
    regions are checked by hand in README v8.0).
Regions below 2 mm2 (facets of horizontal holes, text) are counted but not listed. Bambu Studio generates support only
below its threshold angle (default 30 degrees from horizontal = 60 from vertical); the 45-degree rule here is stricter.
Island / floating-start detector (islands(), run with the argument "islands"): slices each part every 0.2 mm (oriented cut segments,
nonzero winding rule, robust at edges shared by touching bodies) and reports, for the region of layer n that grows more than 45 degrees
beyond layer n-1 (more than 0.2 mm per 0.2 mm layer):
  * air: a polygon that is not fully supported and rests on less than 0.4 mm of layer n-1 (thin walls that stand fully on the
    layer below are fine);
  * ledge: a one-sided overhang (part of the region outside the convex hull of its anchor line: cantilever, lip, start from a side
    wall) reaching more than 1.0 mm, of any width; "reach" = distance of that part from layer n-1, "whole" = reach of the whole region;
  * bridge: a two-sided overhang (bridge, ceiling of a hole) with a half span ("reach") above 2.5 mm; smaller ones are not listed;
  * slope (v9 round 9): a one-sided overhang that stays below the ledge limit in every single layer but grows steeper than 45 degrees over
    consecutive layers (e.g. a staircase of 0.6 mm per 0.2 mm layer). The one-sided overhang regions of consecutive layers are chained when they
    touch; a chain is reported when its summed reach exceeds the 45-degree line (0.2 per layer) by more than LEDGE_REACH; "reach" = summed reach,
    "whole" = that excess.
Needs shapely, rtree and networkx. Run: python tools/support_check.py islands [v9 | stl dir]; synthetic self-test: islands-selftest (exit 1 on failure)
Run: python tools/support_check.py [v9 | v8.7 | stl dir]   (default v9; prints a table; exit 0, it is an assessment, not a gate)
"""
import os
import sys

import numpy as np
import trimesh
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
ENC = os.path.dirname(HERE)
PARTS_V87 = ["foot_plate", "kfv_box", "foot_cover", "hatch", "rueckwand", "strut", "strut_bracket", "strut_rail_l", "strut_rail_r", "cheek_coupon", "kfv_coupon", "fit_coupon"]
# v9 (Standard seit 2026-11-27, #115): die vier v9-Teile aus stl/v9/ statt Rueckwand und Klappe, Sockelteile unveraendert aus stl/
# v9 Runde 9 (2026-11-28): der Seitenloch-Deckel entfaellt (Netzteil nur noch durch die Mitte)
PARTS_V9 = ["v9/rueckwand_v9", "v9/lid_v9", "v9/glass_frame_v9", "foot_plate", "kfv_box", "foot_cover", "strut", "v9/strut_bracket_v9",
            "strut_rail_l", "strut_rail_r", "cheek_coupon", "kfv_coupon", "fit_coupon"]
COS45 = np.cos(np.radians(45)) + 0.002      # exactly 45 degrees (1 mm edge chamfers) counts as printable
MIN_AREA = 2.0


def regions(m, mask):
    idx = np.nonzero(mask)[0]
    if len(idx) == 0:
        return []
    sel = set(idx.tolist())
    adj = m.face_adjacency
    keep = np.array([a in sel and b in sel for a, b in adj]) if len(adj) else np.zeros(0, bool)
    g = trimesh.graph.connected_components(adj[keep], nodes=idx, min_len=1) if keep.any() else [[i] for i in idx]
    return [np.asarray(c) for c in g]


def span_flat(m, faces, res=0.2):
    tri = m.triangles[faces][:, :, :2]
    lo = tri.reshape(-1, 2).min(0) - 2 * res
    hi = tri.reshape(-1, 2).max(0) + 2 * res
    nx, ny = (np.ceil((hi - lo) / res)).astype(int) + 1
    if nx * ny > 6e6:
        res *= np.sqrt(nx * ny / 6e6)
        nx, ny = (np.ceil((hi - lo) / res)).astype(int) + 1
    xs = lo[0] + res * np.arange(nx)
    ys = lo[1] + res * np.arange(ny)
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    pts = np.stack([X.ravel(), Y.ravel()], 1)
    inside = np.zeros(len(pts), bool)
    for t in tri:
        a, b, c = t
        v0, v1 = c - a, b - a
        d00, d01, d11 = v0 @ v0, v0 @ v1, v1 @ v1
        den = d00 * d11 - d01 * d01
        if abs(den) < 1e-12:
            continue
        bb0, bb1 = t.min(0), t.max(0)
        cand = np.nonzero((pts[:, 0] >= bb0[0] - res) & (pts[:, 0] <= bb1[0] + res) & (pts[:, 1] >= bb0[1] - res) & (pts[:, 1] <= bb1[1] + res))[0]
        if len(cand) == 0:
            continue
        v2 = pts[cand] - a
        d20, d21 = v2 @ v0, v2 @ v1
        u = (d11 * d20 - d01 * d21) / den
        v = (d00 * d21 - d01 * d20) / den
        inside[cand[(u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9)]] = True
    grid = inside.reshape(nx, ny)
    if not grid.any():
        return 0.0
    return 2 * float(ndimage.distance_transform_edt(grid).max()) * res


def assess(path):
    m = trimesh.load(path, force="mesh")
    m.merge_vertices()
    n = m.face_normals
    zc = m.triangles_center[:, 2]
    zmin = m.bounds[0][2]
    on_bed = zc < zmin + 0.005
    down = n[:, 2] < -0.999
    contact = float(m.area_faces[down & on_bed].sum())
    flat = down & ~on_bed
    slant = (n[:, 2] < -COS45) & ~down & ~on_bed
    out = dict(contact=contact, height=float(m.bounds[1][2] - zmin), flat=[], slant=[], small_area=0.0, small_n=0)
    for c in regions(m, flat):
        a = float(m.area_faces[c].sum())
        if a < MIN_AREA:
            out["small_area"] += a; out["small_n"] += 1; continue
        bb = m.triangles[c].reshape(-1, 3)
        out["flat"].append(dict(area=a, z=float(zc[c].mean()), span=span_flat(m, c), x=(bb[:, 0].min(), bb[:, 0].max()), y=(bb[:, 1].min(), bb[:, 1].max())))
    for c in regions(m, slant):
        a = float(m.area_faces[c].sum())
        if a < MIN_AREA:
            out["small_area"] += a; out["small_n"] += 1; continue
        ang = float(np.degrees(np.arccos(np.clip(-n[c, 2], -1, 1))).min())   # angle of the face to the horizontal
        bb = m.triangles[c].reshape(-1, 3)
        out["slant"].append(dict(area=a, z=(float(bb[:, 2].min()), float(bb[:, 2].max())), from_vertical=90 - ang,
                                 x=(bb[:, 0].min(), bb[:, 0].max()), y=(bb[:, 1].min(), bb[:, 1].max())))
    out["flat"].sort(key=lambda r: -r["span"])
    out["slant"].sort(key=lambda r: -r["area"])
    return out


LAYER = 0.2
MIN_OVERLAP = 0.4     # a polygon that is not fully supported must rest on at least 0.4 mm of the layer below
LEDGE_REACH = 1.0     # a one-sided overhang reaching more than 1.0 mm beyond the layer below is a "ledge" (any width; v9.1: was "wider than 2 mm")
BRIDGE_REACH = 2.5    # a two-sided overhang (bridge, hole ceiling) is listed when its half span exceeds 2.5 mm (span 5 mm); smaller ones are counted
MIN_ISLAND = 0.05     # mm2, ignore numeric slivers
GRID = 1e-5           # snap section points so both copies of a shared mesh edge meet


def _section(m, z):
    """Layer region at height z by the nonzero winding rule of the oriented cut segments (v9.1).
    trimesh's polygons_full assembles closed loops and nests them by containment; at edges shared by more than two faces
    (touching bodies, the CSG output of rueckwand_v9) the loops come out differently from layer to layer, holes turn into
    solids and back, and the next layer reported "air". Here every cut face contributes one segment, oriented by its face
    normal (material on the left); the arrangement of all segments is polygonized and a face is solid when its winding
    number is positive. Overlapping or touching shells are united, loop assembly does not matter."""
    import shapely
    from shapely.ops import polygonize, unary_union
    segs, fi = trimesh.intersections.mesh_plane(m, plane_normal=[0, 0, 1], plane_origin=[0, 0, z], return_faces=True)
    if len(segs) == 0:
        return shapely.geometry.Polygon()
    p = np.round(np.asarray(segs)[:, :, :2] / GRID) * GRID
    d = p[:, 1] - p[:, 0]
    keep = np.abs(d).sum(1) > 0
    p, d, n2 = p[keep], d[keep], m.face_normals[fi[keep]][:, :2]
    flip = (d[:, 1] * n2[:, 0] - d[:, 0] * n2[:, 1]) < 0          # outward normal must lie to the right of the direction
    p[flip] = p[flip][:, ::-1]
    faces = list(polygonize(unary_union(shapely.MultiLineString([tuple(map(tuple, q)) for q in p]))))
    if not faces:
        return shapely.geometry.Polygon()
    q = np.array([f.representative_point().coords[0] for f in faces])
    a, b = p[:, 0], p[:, 1]
    solid = []
    for k in range(0, len(q), 256):                                  # winding number of each face point (ray to +x)
        Q = q[k:k + 256, None, :]
        up = (a[None, :, 1] <= Q[..., 1]) & (b[None, :, 1] > Q[..., 1])
        dn = (a[None, :, 1] > Q[..., 1]) & (b[None, :, 1] <= Q[..., 1])
        with np.errstate(divide="ignore", invalid="ignore"):
            xi = a[None, :, 0] + (Q[..., 1] - a[None, :, 1]) * (b[None, :, 0] - a[None, :, 0]) / (b[None, :, 1] - a[None, :, 1])
        right = xi > Q[..., 0]
        solid += list(((up & right).sum(1) - (dn & right).sum(1)) > 0)
    return unary_union([f for f, s_ in zip(faces, solid) if s_]).buffer(0)


def _layers(m, h=LAYER):
    z0, z1 = m.bounds[0][2], m.bounds[1][2]
    zs = np.arange(z0 + h / 2 + 0.013, z1, h)   # small offset: slices must not coincide with horizontal faces at multiples of 0.1
    return [(float(z), _section(m, z)) for z in zs]


def _reach(g, prev):
    """Largest distance of the region g from the layer below (outline points every 0.25 mm and the pole of inaccessibility)."""
    import shapely
    from shapely.geometry import Point
    from shapely.ops import polylabel
    pts = []
    for p in getattr(g, "geoms", [g]):
        if p.is_empty:
            continue
        for ring in [p.exterior] + list(p.interiors):
            pts += list(shapely.segmentize(ring, 0.25).coords)
        pts.append(polylabel(p, 0.05).coords[0])
    return max((prev.distance(Point(c)) for c in pts), default=0.0)


def _one_sided(g, prev):
    """True when g hangs from one side only: the part of g outside the convex hull of its anchor line (contact zone as in _classify, but the hull
    grown by 0.05 instead of 0.3) is not empty. Used for the slope chains, where every single step is small; a step of less than about 0.32 mm
    per layer (58 degrees) never counts, a two-sided ceiling never does."""
    from shapely.geometry import MultiPoint
    contact = g.boundary.intersection(prev.buffer(LAYER + 0.07))
    pts = [c for part in getattr(contact, "geoms", [contact]) if not part.is_empty for c in part.coords]
    if not pts:
        return True
    return g.difference(MultiPoint(pts).convex_hull.buffer(0.05)).area >= MIN_ISLAND


def _classify(g, prev):
    """Overhang region g (more than 45 degrees beyond prev) -> (kind, free reach, whole reach). "ledge" when the part of g outside
    the convex hull of its anchor line (one-sided: cantilever, lip, start from a side wall) reaches more than LEDGE_REACH,
    else "bridge" (anchored on opposite sides: bridge, ceiling of a hole; whole reach = half span). The part within 0.3 mm
    of the hull counts as anchored."""
    from shapely.geometry import MultiPoint
    contact = g.boundary.intersection(prev.buffer(LAYER + 0.07))
    pts = [c for part in getattr(contact, "geoms", [contact]) if not part.is_empty for c in part.coords]
    free = g if not pts else g.difference(MultiPoint(pts).convex_hull.buffer(0.3))
    free_reach = _reach(free, prev) if not free.is_empty and free.area >= MIN_ISLAND else 0.0
    whole = _reach(g, prev)
    return ("ledge" if free_reach > LEDGE_REACH else "bridge"), free_reach, whole


def islands(path, mesh=None):
    """List of findings for one STL in print pose: dict(kind, z0, z1, area, b = bounds, reach, whole), kind "air" (starts on less
    than 0.4 mm of the layer below), "ledge" (one-sided part reaching more than LEDGE_REACH; whole = reach of the whole region,
    e.g. the bridge it hangs from) or "bridge" (two-sided, half span above BRIDGE_REACH). Consecutive layers are merged."""
    m = mesh if mesh is not None else trimesh.load(path, force="mesh")
    lay = _layers(m)
    runs = []
    chains = []            # slope chains: dict(g, z0, z1, n, reach, b), extended while each layer has a touching one-sided overhang
    for i in range(1, len(lay)):
        z, cur = lay[i]
        prev = lay[i - 1][1]
        if cur.is_empty:
            continue
        found = []
        air = []
        for g in getattr(cur, "geoms", [cur]):
            if g.area < MIN_ISLAND:
                continue
            if not prev.is_empty and g.difference(prev.buffer(0.02)).area < max(MIN_ISLAND, 0.02 * g.area):
                continue                                              # fully supported (also walls thinner than 0.4 mm)
            sup = g.intersection(prev) if not prev.is_empty else prev
            if sup.is_empty or sup.buffer(-MIN_OVERLAP / 2).is_empty:
                found.append(("air", g, 0.0, 0.0)); air.append(g)
        if not prev.is_empty:
            rest = cur.difference(prev.buffer(LAYER + 0.02))
            for g in air:
                rest = rest.difference(g.buffer(0.01))
            for g in getattr(rest, "geoms", [rest]):
                if g.is_empty or g.area < MIN_ISLAND:
                    continue
                kind, free_reach, whole = _classify(g, prev)
                if kind == "ledge":
                    found.append((kind, g, free_reach, whole))
                elif whole > BRIDGE_REACH:
                    found.append((kind, g, whole, whole))
                elif _one_sided(g, prev):
                    for ch in chains:
                        if abs(ch["z1"] - lay[i - 1][0]) < 1e-6 and ch["g"].buffer(LAYER + 0.07).intersects(g):
                            ch.update(g=g, z1=z, n=ch["n"] + 1, reach=ch["reach"] + whole,
                                      b=(min(ch["b"][0], g.bounds[0]), min(ch["b"][1], g.bounds[1]), max(ch["b"][2], g.bounds[2]), max(ch["b"][3], g.bounds[3])))
                            break
                    else:
                        chains.append(dict(g=g, z0=z, z1=z, n=1, reach=whole, b=g.bounds))
        for kind, g, reach, whole in found:
            c = g.centroid
            for r in runs:
                if r["kind"] == kind and abs(r["z1"] - z) < LAYER * 1.5 and abs(r["cx"] - c.x) < 2 and abs(r["cy"] - c.y) < 2:
                    r["z1"] = z; r["area"] = max(r["area"], g.area); r["reach"] = max(r["reach"], reach); r["whole"] = max(r["whole"], whole)
                    r["b"] = (min(r["b"][0], g.bounds[0]), min(r["b"][1], g.bounds[1]), max(r["b"][2], g.bounds[2]), max(r["b"][3], g.bounds[3]))
                    r["cx"], r["cy"] = c.x, c.y
                    break
            else:
                runs.append(dict(kind=kind, z0=z, z1=z, area=g.area, cx=c.x, cy=c.y, b=g.bounds, reach=reach, whole=whole))
    for ch in chains:
        excess = ch["reach"] - LAYER * ch["n"]
        if excess > LEDGE_REACH:
            runs.append(dict(kind="slope", z0=ch["z0"], z1=ch["z1"], area=ch["g"].area, cx=0.0, cy=0.0, b=ch["b"], reach=ch["reach"], whole=excess))
    return runs


def _box(x0, y0, z0, x1, y1, z1):
    return trimesh.creation.box(bounds=[[x0, y0, z0], [x1, y1, z1]])


def selftest():
    """Synthetic parts (boxes concatenated, overlapping or touching like CSG output); exit 1 on a wrong verdict."""
    from shapely.geometry import Polygon
    C = trimesh.util.concatenate
    tower = _box(0, 0, 0, 5, 5, 10)
    ring = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)], [[(3.2, 3.2), (3.2, 6.8), (6.8, 6.8), (6.8, 3.2)]])
    cases = [
        # name, mesh, expected kinds (set), required ledge reach range
        ("cantilever 1.8 x 20, anchored on its 1.8 end", C([tower, _box(4.9, 0, 6, 25, 1.8, 8)]), {"ledge"}, (19, 21)),
        ("lip 1.8 deep along a 20 mm wall", C([_box(0, 0, 0, 20, 5, 10), _box(0, 4.9, 6, 20, 6.8, 8)]), {"ledge"}, (1.6, 2.0)),
        ("lip 0.6 deep (below LEDGE_REACH)", C([_box(0, 0, 0, 20, 5, 10), _box(0, 4.9, 6, 20, 5.6, 8)]), set(), None),
        ("thin wall 0.3, fully supported", _box(0, 0, 0, 20, 0.3, 5), set(), None),
        ("thin wall 0.3 on a 0.3 wall, touching shells", C([_box(0, 0, 0, 20, 0.3, 2.5), _box(0, 0, 2.5, 20, 0.3, 5)]), set(), None),
        ("45 degree staircase (0.2 per 0.2 layer)", C([_box(0, 0, 0.2 * k, 5 + 0.2 * k, 5, 0.2 * k + 0.2) for k in range(25)]), set(), None),
        ("steep staircase 30 layers x 0.6 (72 degrees, each step below LEDGE_REACH)", C([_box(0, 0, 0.2 * k, 5 + 0.6 * k, 5, 0.2 * k + 0.2) for k in range(30)]), {"slope"}, None),
        ("staircase 3 layers x 0.45 on a tower (63 degrees, 0.75 beyond the 45-degree line: below LEDGE_REACH)",
         C([tower] + [_box(0, 0, 10 + 0.2 * (k - 1), 5 + 0.45 * k, 5, 10 + 0.2 * k) for k in range(1, 4)]), set(), None),
        ("staircase 8 layers x 0.45 on a tower (2.0 beyond the 45-degree line)",
         C([tower] + [_box(0, 0, 10 + 0.2 * (k - 1), 5 + 0.45 * k, 5, 10 + 0.2 * k) for k in range(1, 9)]), {"slope"}, None),
        ("bridge 10 mm between two pillars", C([_box(0, 0, 0, 3, 3, 5), _box(13, 0, 0, 16, 3, 5), _box(0, 0, 5, 16, 3, 6)]), {"bridge"}, None),
        ("ceiling of a square hole 3.6 (small, counted only)", C([trimesh.creation.extrude_polygon(ring, 3), _box(0, 0, 3, 10, 10, 6)]), set(), None),
        ("island starting in air", C([tower, _box(10, 0, 3, 14, 4, 6)]), {"air"}, None),
        ("touching bodies sharing an edge only (non-manifold)", C([_box(0, 0, 0, 5, 5, 6), _box(5, 5, 0, 10, 10, 6)]), set(), None),
        ("frame of four touching bars with a pad touching the inner wall", C([_box(0, 0, 0, 10, 2, 6), _box(0, 8, 0, 10, 10, 6), _box(0, 2, 0, 2, 8, 6),
                                                                            _box(8, 2, 0, 10, 8, 6), _box(2, 2, 0, 4, 4, 6)]), set(), None),
    ]
    bad = 0
    for name, mesh, want, rng in cases:
        r = islands(None, mesh=mesh)
        kinds = {x["kind"] for x in r}
        ok = kinds == want
        if ok and rng:
            lr = max(x["reach"] for x in r if x["kind"] == "ledge")
            ok = rng[0] <= lr <= rng[1]
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}: " + (", ".join(f"{x['kind']} z {x['z0']:.2f} reach {x['reach']:.1f}" for x in r) or "no findings"))
    print(f"selftest: {len(cases) - bad} / {len(cases)} ok")
    return 1 if bad else 0


def main_islands(arg=None):
    parts = PARTS_V9
    d = arg if arg not in (None, "v9") else os.path.join(ENC, "stl")
    total = 0
    for p in parts:
        f = os.path.join(d, p + ".stl")
        if not os.path.exists(f):
            print(f"{p}: no STL"); continue
        r = islands(f)
        total += len(r)
        print(f"== {p}: {len(r)} findings")
        for x in r:
            b = x["b"]
            extra = f" (whole {x['whole']:4.1f})" if x["kind"] == "ledge" and x["whole"] > x["reach"] + 0.5 else (f" (beyond 45 deg {x['whole']:4.1f})" if x["kind"] == "slope" else "")
            print(f"   {x['kind']:6s} z {x['z0']:6.2f}..{x['z1']:6.2f}  max area {x['area']:7.2f}  reach {x['reach']:5.1f}{extra}  x {b[0]:7.1f}..{b[2]:7.1f}  y {b[1]:7.1f}..{b[3]:7.1f}")
    print(f"\ntotal findings: {total} (air: starts on < 0.4 mm; ledge: one-sided overhang > {LEDGE_REACH} mm; bridge: two-sided, half span > {BRIDGE_REACH} mm; "
          f"slope: one-sided steps chained over layers, more than {LEDGE_REACH} mm beyond 45 degrees)")
    return 0


def main(arg=None):
    """arg: None or "v9" (Standard), "v8.7" (alter Satz), or an STL directory (v8.7 part names, as before)."""
    parts = PARTS_V9 if arg in (None, "v9") else PARTS_V87
    d = arg if arg not in (None, "v9", "v8.7") else os.path.join(ENC, "stl")
    for p in parts:
        f = os.path.join(d, p + ".stl")
        if not os.path.exists(f):
            print(f"{p}: no STL"); continue
        r = assess(f)
        big = [x for x in r["flat"] if x["span"] > 10]
        print(f"\n== {p}: height {r['height']:.1f}, bed contact {r['contact']:.0f} mm2; flat downward regions {len(r['flat'])} "
              f"(span > 10 mm: {len(big)}), overhangs > 45 deg {len(r['slant'])} ({sum(x['area'] for x in r['slant']):.0f} mm2); "
              f"small facets {r['small_n']} ({r['small_area']:.0f} mm2)")
        for x in r["flat"][:8]:
            print(f"   flat   z {x['z']:6.2f}  area {x['area']:7.1f}  span {x['span']:5.1f}  x {x['x'][0]:7.1f}..{x['x'][1]:7.1f}  y {x['y'][0]:7.1f}..{x['y'][1]:7.1f}")
        for x in r["slant"][:8]:
            print(f"   slant  z {x['z'][0]:5.1f}..{x['z'][1]:5.1f}  area {x['area']:7.1f}  max {x['from_vertical']:4.1f} deg from vertical  "
                  f"x {x['x'][0]:7.1f}..{x['x'][1]:7.1f}  y {x['y'][0]:7.1f}..{x['y'][1]:7.1f}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "islands-selftest":
        sys.exit(selftest())
    if len(sys.argv) > 1 and sys.argv[1] == "islands":
        sys.exit(main_islands(sys.argv[2] if len(sys.argv) > 2 else None))
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
