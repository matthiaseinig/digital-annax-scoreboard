"""Strut bracket (Strebenhalter): bracket_solid / bracket_print of enclosure.scad (D system)."""
import math

from b3d import params as P
from b3d.scadlib import u2, box, circle2, cyl, diff, px, rect2, rot, tr, union, xcyl, xf


def solid():
    hd, bt = P.hd, P.br_t
    parts = [box(-P.br_w, P.br_w, P.br_u[0], P.br_u[1], -(hd + bt), -hd)]
    # ears: hull(circle r 5 at (st_uh, -st_dh), square [10, 0.01] at (st_uh-5, -(hd+br_t-0.5))) = circle + rectangle
    ear2d = u2(circle2(P.st_uh, -P.st_dh, 5), rect2(P.st_uh - 5, -P.st_dh, P.st_uh + 5, -(hd + bt - 0.5) + 0.01))
    for s in (1, -1):
        x0, x1 = (P.st_t / 2 + 0.5, P.st_t / 2 + 0.5 + P.ear_t) if s > 0 else (-(P.st_t / 2 + 0.5 + P.ear_t), -(P.st_t / 2 + 0.5))
        parts.append(px(x0, x1, ear2d))
    z0 = -(hd + bt + 3)
    parts.append(box(-1, 1, P.br_u[0], P.br_u[1], z0, z0 + 3.01))
    for x in (-P.br_w + 2, -P.br_x, P.br_x, P.br_w - 2):
        parts.append(box(x - 1, x + 1, P.br_u[0], P.br_u[1], z0, z0 + 3.01))
    for u in (P.br_u[0] + 1, P.br_u[1] - 1):
        parts.append(box(-P.br_w, P.br_w, u - 1, u + 1, z0, z0 + 3.01))
    cuts = [xf(cyl(bt + 6, d=P.m3_d), tr(x, u, -(hd + bt + 4))) for x in (-P.br_x, P.br_x) for u in P.br_us]
    cuts.append(xf(xcyl(-(P.st_t / 2 + 0.5 + P.ear_t + 1), P.st_t / 2 + 0.5 + P.ear_t + 1, 4.4, 4.4), tr(0, P.st_uh, -P.st_dh)))
    cuts.append(xf(cyl(4, d=7.4 / math.cos(math.radians(30)), fn=6), tr(P.st_t / 2 + 0.5 + P.ear_t - 3.6, P.st_uh, -P.st_dh), rot(0, 90, 0)))
    return diff(union(parts), cuts)


def print_pose(s=None):
    """v7.8: plate face (d = hd) on the bed, ears and ribs point up (v7.7: ribs and ears hung down to z -12.3)"""
    s = solid() if s is None else s
    return xf(s, tr(0, P.br_u[1], -P.hd), rot(180, 0, 0))
