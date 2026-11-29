"""Right slot rail (Strebenschiene rechts): rail_r_solid / rail_print(1) of enclosure.scad (T system)."""
from b3d import params as P
from b3d.scadlib import cyl, d2, diff, poly2, px, rect2, rot, tr, union, xf
from b3d.strut import hk_pose


def slot2d(a):
    s = xf(rect2(-P.sl_w / 2, P.sl_s0, P.sl_w / 2, P.sl_s0 + 60), hk_pose(a))
    for t in (-1, 1):
        p = P.hk_pt(a, t * P.sl_w / 2, P.hk_top_s(a, t * P.sl_w / 2))
        q = (p[0] + t * P.sl_ch, p[1])
        r = (p[0] - P.sl_ch * (-P.hk_Az(a)), p[1] - P.sl_ch * P.hk_Ay(a))
        tri = poly2([p, q, r] if t > 0 else [p, r, q])
        s = s + tri
    return s


def rail_profile2d():
    base = rect2(P.rl_y0, P.rl_bot, P.rl_y1, P.rl_top)
    return d2(base, [slot2d(a) for a in P.st_a])


def solid():
    body = union(px(P.rl_x0, P.rl_x1, rail_profile2d()), px(P.rl_x1 - 0.01, P.rl_xc, rect2(P.rl_y0, P.rl_bot, P.rl_y1, P.rl_top)))
    holes = [xf(cyl(P.ins_len3 + 0.6, d=P.ins_d3), tr(P.rl_ins_x, y, P.rl_bot - 0.1)) for y in P.rl_ins_y]
    return diff(body, holes)


def print_pose(s=None):
    """on the side, cap on the bed"""
    s = solid() if s is None else s
    return xf(s, tr(-P.rl_bot, -P.rl_y0, P.rl_xc), rot(0, 90, 0))
