"""Mesh helpers shared by b3d/build.py (build123d 3MF plates) and ../plates_v9.py (3MF plates from the OpenSCAD STLs).

Only numpy and trimesh, so it can be imported without build123d. Moved unchanged out of build.py (2026-11-27, #115)."""
import math

import numpy as np
import trimesh


def _material_pairs(m, e, fids):
    """Pair the 4 triangles around edge e so that each pair encloses material (sorted by angle around the edge; the
    wedge from triangle i to the next is material when the normal of i points backwards)."""
    a, b = (np.asarray(m.vertices[k], dtype=float) for k in e)
    t = (b - a) / np.linalg.norm(b - a)
    ds = []
    for i in fids:
        c = [m.vertices[k] for k in m.faces[i] if k not in e][0] - a
        d = c - (c @ t) * t
        ds.append(d / np.linalg.norm(d))
    e1 = ds[0]; e2 = np.cross(t, e1)
    order = sorted(range(4), key=lambda k: math.atan2(ds[k] @ e2, ds[k] @ e1))
    pairs = []
    for j, k in enumerate(order):
        nxt = order[(j + 1) % 4]
        if m.face_normals[fids[k]] @ np.cross(t, ds[k]) < 0:
            pairs.append((fids[k], fids[nxt]))
    if len(pairs) != 2 or len({x for p in pairs for x in p}) != 4:
        raise RuntimeError(f"3MF: cannot pair the faces at edge {e}")
    return pairs


def split_line_contacts(m):
    """Make the edges shared by 4 triangles 2-manifold by giving each surface sheet its own copy of the vertices.

    enclosure.scad has a few zero-gap line contacts (bosses tangent to the rear wall of the plate, the two bracket
    bosses touching each other, the rail access holes of the cover tangent to its rear edge). A true cylinder touches
    along a line, so the tessellated mesh has edges with 4 triangles, which slicers report as non-manifold (OpenSCAD's
    36-gons only touch at a vertex). At such an edge the triangles are paired around the edge so that each pair encloses
    a material wedge (the two touching bodies are separated along the line), then every vertex gets one copy per fan
    of triangles connected through shared edges. The geometry is unchanged; only coincident vertices are duplicated."""
    orig = np.asarray(m.faces)           # connectivity is always read from the original faces
    faces = orig.copy()
    verts = list(map(tuple, m.vertices))
    edge_faces = {}
    for i, f in enumerate(orig):
        for k in range(3):
            a, b = int(f[k]), int(f[(k + 1) % 3])
            edge_faces.setdefault((min(a, b), max(a, b)), []).append((i, a < b))
    bad = {e: fs for e, fs in edge_faces.items() if len(fs) > 2}
    if not bad:
        return m
    links = []                            # face pairs joined across an edge
    for e, fs in edge_faces.items():
        if len(fs) == 2:
            links.append((e, fs[0][0], fs[1][0]))
        elif len(fs) == 4:
            links += [(e, p, q) for p, q in _material_pairs(m, e, [i for i, _ in fs])]
        else:
            raise RuntimeError(f"3MF: edge {e} has {len(fs)} faces")
    by_vertex = {}
    for e, p, q in links:
        for v in e:
            by_vertex.setdefault(v, []).append((p, q))
    for v in sorted({v for e in bad for v in e}):
        inc = [int(i) for i in np.nonzero((orig == v).any(axis=1))[0]]
        parent = {i: i for i in inc}

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for p, q in by_vertex.get(v, []):
            parent[find(p)] = find(q)
        fans = {}
        for i in inc:
            fans.setdefault(find(i), []).append(i)
        for fan in sorted(fans.values())[1:]:
            verts.append(verts[v])
            nv = len(verts) - 1
            for i in fan:
                faces[i][orig[i] == v] = nv
    return trimesh.Trimesh(np.array(verts), faces, process=False)
