"""Strut (Strebe, 80): strut_solid / strut_print of enclosure.scad (solid plate 90 wide, edge fins in the rail slots)."""
from b3d import params as P
from b3d.scadlib import circle2, diff, hull2, mat, px, rect2, rot, tr, union, xcyl, xf


def hk_pose(a):
    """multmatrix of hk_pose(a): 2D (t, s) -> (Y, Z) in the strut direction at the foot."""
    return mat([[P.hk_Ay(a), -P.hk_Az(a), 0, P.st_fy(a)], [P.hk_Az(a), P.hk_Ay(a), 0, P.zl_foot], [0, 0, 1, 0]])


def solid(a=P.alpha):
    prof = hull2(circle2(P.st_hy(a), P.st_hz(a), P.st_rh), circle2(P.st_fy(a), P.zl_foot, P.foot_pin_r))
    body = px(-P.st_t / 2, P.st_t / 2, prof)
    fin2d = xf(rect2(-P.hk_t / 2, P.fin_s0, P.hk_t / 2, P.fin_s1), hk_pose(a))
    fins = [px(P.st_t / 2 - 0.01, P.rl_x1 - 0.3, fin2d), px(-(P.rl_x1 - 0.3), -(P.st_t / 2 - 0.01), fin2d)]
    hole = xf(xcyl(-P.st_t / 2 - 1, P.st_t / 2 + 1, 4.4, 4.4), tr(0, P.st_hy(a), P.st_hz(a)))
    return diff(union(body, fins), hole)


def print_pose(s=None):
    s = solid() if s is None else s
    return xf(s, tr(0, 0, P.st_rh), rot(P.st_th, 0, 0), tr(0, -P.st_hy(P.alpha), -P.st_hz(P.alpha)))
