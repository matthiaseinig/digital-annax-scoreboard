"""Left slot rail (Strebenschiene links): rail_l_solid = mirror([1,0,0]) rail_r_solid; rail_print(-1)."""
from b3d import params as P
from b3d import strut_rail_r
from b3d.scadlib import mx, rot, tr, xf


def solid():
    return mx(strut_rail_r.solid())


def print_pose(s=None):
    s = solid() if s is None else s
    return xf(s, tr(P.rl_bot, -P.rl_y0, P.rl_xc), rot(0, -90, 0))
