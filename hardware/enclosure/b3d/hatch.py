"""Ethernet hatch (Klappe, only printed without the network cable): hatch_solid / hatch_print of enclosure.scad."""
from b3d import params as P
from b3d.scadlib import bxd, rot, tr, union, xf


def solid(rib=True):
    w = P.wx_o
    parts = [bxd(w - 0.2 - P.hatch_t, w - 0.2, P.hatch_u[0], P.hatch_u[1], P.hatch_d[0], P.hatch_d[1])]
    if rib:   # friction ribs (0.1 squeeze) against sliding out
        parts += [bxd(w - 0.2, w + 0.1, u, u + 1, 22, 32) for u in (53, 60)]
    # grip ribs at the end
    parts += [bxd(w - 0.2 - P.hatch_t - 0.8, w - 0.2 - P.hatch_t + 0.01, P.hatch_u[0] + 3, P.hatch_u[1] - 3, d, d + 0.8)
              for d in (34.5, 36, 37.5)]
    return union(parts)


def print_pose(s=None):
    """flat, back (friction ribs 0.3) on the bed, grip ribs up"""
    s = solid() if s is None else s
    return xf(s, tr(P.hatch_d[1], -P.hatch_u[0], P.wx_o + 0.1), rot(0, 90, 0))
