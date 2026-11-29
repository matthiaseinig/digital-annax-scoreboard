"""Rueckwand (Pi housing behind the display): rw_solid / rueckwand_print of enclosure.scad (D system: x, u, z = -d).

v7.8 fixes of two model bugs (v7.7 reproduced them on purpose, scad and port are fixed together):
  * hub_cuts(): the M5 bore of the left hub was xcyl(-61, -79.2, ...), a cylinder with negative height (empty in
    OpenSCAD 2021.01), so the left pivot hub had the nut pocket but no bore. Now the arguments are ordered min, max.
  * housing_labels(): the engraving sat at z -35.7..-34.7 inside the back wall (z -36.3..-33.8): closed voids 0.6 under
    the surface. Now it opens to the outer rear face (z -hd), 0.8 deep: z -hd-0.2 .. -hd+0.8.
"""
import math

from build123d import Face, Wire, loft

from b3d import params as P
from b3d.scadlib import (bxd, circle2, cube, cyl, d2, diff, ext, inter, mx, ngon, off2, poly2, px, rect2, rot, rrect2,
                         text2, tr, u2, union, xcyl, xf, zext)


def outline():
    return rrect2(P.cov_x0, P.cov_x1, P.cov_u0, P.cov_u1, 4)


def h_plan(off=0.0):
    """offset(delta=-off) of the union of the lower band and the narrower upper housing (both axis-aligned rectangles:
    the mitred inward offset of their union is the union of the shrunk rectangles)."""
    a = rect2(-P.h_xl + off, P.h_u0 + off, P.h_xr - off, P.band_top - off)
    b = rect2(-P.h_xl_up + off, P.h_u0 + off, P.h_xr_up - off, P.h_u0 + 300 - off)
    return u2(a, b)


def prof2d():
    return poly2([(p[0], -p[1]) for p in P.H_prof])


def prof_ext():
    pts = [(P.h_u0, -(P.d_pl - 6))] + [(p[0], -p[1]) for p in P.H_prof[1:]] + [(P.h_top_front, -(P.d_pl - 6))]
    return poly2(pts)


def h_outer():
    return inter(px(-P.h_xl - 1, P.h_xr + 1, prof2d()), zext(0, 60, h_plan(0)))


def h_cavity():
    return inter(px(-P.h_xl - 1, P.h_xr + 1, off2(prof_ext(), -P.wall, delta=True)), zext(0, 60, h_plan(P.wall)))


def cover_plate():
    o = outline()
    parts = [zext(P.d_pl, P.d_pl + P.cov_t, o),
             zext(P.d_pl + P.cov_t - 0.01, P.rim_d, d2(o, off2(o, -P.wall, delta=True)))]
    parts += [xf(cyl(P.rim_d - P.d_pl, d=9), tr(x, u, -P.rim_d)) for x in P.hx for u in P.hy]
    ribs = u2([rect2(P.cov_x0 + 1, u - 1, P.cov_x1 - 1, u + 1) for u in (45, 100)])
    parts.append(zext(P.d_pl + P.cov_t - 0.01, P.rim_d, ribs))
    return union(parts)


def corner_cuts():
    out = []
    for x in P.hx:
        for u in P.hy:
            out.append(xf(cyl(P.rim_d + 1 - (P.d_pl + P.cov_t) + 0.01, d=P.cs_head_d + 0.2), tr(x, u, -P.rim_d - 1)))
            out.append(xf(cyl(1.2, d1=P.cs_head_d, d2=2.8), tr(x, u, -(P.d_pl + P.cov_t))))
            out.append(xf(cyl(P.cov_t + 1, d=2.8), tr(x, u, -(P.d_pl + P.cov_t))))
    return out


def hub_prof(u, d, r):
    """hull(circle r at (u,-d), square [2r, 0.01] at (u-r, -d_pl)) = circle + rectangle down to the tangents"""
    return u2(circle2(u, -d, r), rect2(u - r, -d, u + r, -P.d_pl + 0.01))


def hubs():
    hp = hub_prof(P.u_p, P.d_p, P.lug_r)
    return [px(P.pivot_x_in, P.h_xr + P.piv_pad, hp), px(-P.h_xl - P.piv_pad, -P.pivot_x_in, hp)]


def hub_rings():
    out = []
    for s in (-1, 1):
        x0 = P.h_xr + P.piv_pad - 0.01 if s > 0 else -(P.h_xr + P.piv_pad + 0.5)
        x1 = P.h_xr + P.piv_pad + 0.5 if s > 0 else -(P.h_xr + P.piv_pad - 0.01)
        out.append(xf(xcyl(x0, x1, 11, 11), tr(0, P.u_p, -P.d_p)))
    return out


def hub_cuts():
    out = []
    for s in (-1, 1):
        xa, xb = s * (P.pivot_x_in - 1), s * (P.h_xr + P.piv_pad + 1)
        out.append(xf(xcyl(min(xa, xb), max(xa, xb), P.m5_d, P.m5_d), tr(0, P.u_p, -P.d_p)))   # v7.8: min, max (s = -1 was empty)
        out.append(xf(cyl(P.nut5_h + 1, d=P.nut5_af / math.cos(math.radians(30)), fn=6),
                      tr(s * P.pivot_x_in - (1 if s > 0 else -1) * 0.01, P.u_p, -P.d_p), rot(0, 90 if s > 0 else -90, 0)))
    return out


def clip_block(x, u, d):
    blk = xf(cube(8, 8, 10), tr(-4, -4, -5))
    hole = xf(cyl(10, d=3.6), tr(0, 0, -5))      # ax == "d"
    return xf(diff(blk, hole), tr(x, u, -d))


def clips():
    return [clip_block(73.5 - 4, 70, 22)]


def bracket_bosses():
    return [xf(cyl(4.01, d=8), tr(x, u, -(P.hd - P.wall + 0.01))) for x in (-P.br_x, P.br_x) for u in P.br_us]


def bracket_holes():
    out = []
    for x in (-P.br_x, P.br_x):
        for u in P.br_us:
            out.append(xf(cyl(4.01, d=P.ins_d3), tr(x, u, -(P.hd - P.wall))))
            out.append(xf(cyl(4, d=P.m3_d), tr(x, u, -(P.hd + 1))))
    return out


def ug_pocket():
    xa = P.ug_x0 - P.ug_clr - P.ug_sx - P.ug_wl; xb = P.ug_x1 + P.ug_clr + P.ug_sx + 1.8
    d0, d1 = 11.2, P.hd - P.wall + 0.5
    return [bxd(xa, -55, 5, P.ug_pu0, d0, d1),
            bxd(-26, xb, 5, P.ug_pu0, d0, d1),
            bxd(xa, xb, P.ug_pu0 - 2.8, P.ug_pu0, d0, d1),
            bxd(xa, xb, P.ug_pu1, P.ug_pu1 + 2.8, d0, d1),
            bxd(xa, xa + P.ug_wl, P.ug_pu0 - 0.01, P.ug_u - 4.4, d0, d1),
            bxd(xa, xa + P.ug_wl, P.ug_u + 4.4, P.ug_pu1 + 0.01, d0, d1),
            bxd(P.ug_x1 + P.ug_clr + P.ug_sx, xb, P.ug_pu0 - 0.01, P.ug_pu1 + 0.01, d0, d1)]


def ug_cuts():
    return [xf(cube(40, 13, P.ug_d + 6.5 - 5), tr(P.ug_x1, P.ug_u - 6.5, -(P.ug_d + 6.5))),
            bxd(P.ug_xu - 1.9, P.ug_xu + 1.9, 36, 64.5, 12.4, 17),
            bxd(P.ug_xu - 1.9, -60, 56, 66, 12.4, 17)]


def _cmod(a, b):
    return int(math.fmod(a, b))       # OpenSCAD % keeps the sign of the dividend


def hexfield2d(x0, x1, u0, u1, ex=()):
    af, p = P.vx_af, P.vx_p
    hexes = []
    for i in range(-2, 41):
        for j in range(-2, 41):
            x = x0 + p * 0.866 * j
            u = u0 + p * i + _cmod(j, 2) * p / 2
            if not (x0 + af / 2 <= x <= x1 - af / 2 and u0 + af / 2 <= u <= u1 - af / 2):
                continue
            if any(e[0] - af < x < e[1] + af and e[2] - af < u < e[3] + af for e in ex):
                continue
            hexes.append(xf(ngon(af / math.cos(math.radians(30)) / 2, 6), tr(x, u, 0)))
    return hexes


def vents():
    hs = hexfield2d(-36, 40, 52, 99, [[-38, -22, 92, 98]]) + hexfield2d(-58, -17, 9, 19) + hexfield2d(46, 70, 9, 19)
    return [xf(ext(h, P.wall + 2), tr(0, 0, -(P.hd + 1))) for h in hs]


def bump_cuts():
    return [xf(cyl(2, d=P.bump_d + 0.4), tr(x, P.Fu, -P.Fd), rot(180 - P.fa, 0, 0), tr(0, 0, -P.bump_rec)) for x in P.bump_x]


def cab_window():
    return xf(ext(rrect2(P.ho_x[0], P.ho_x[1], P.ho_u[0], P.ho_u[1], 2), P.wall + 1.6), tr(0, 0, -(P.hd + 1)))


def _xrect(x, u0, u1, d0, d1):
    """planar rectangle at constant x in the D system (z = -d)"""
    return Face(Wire.make_polygon([(x, u0, -d0), (x, u1, -d0), (x, u1, -d1), (x, u0, -d1)], close=True))


def win_cut(w, cd0, cd1, xin, cu):
    """hull(outer slab widened by [cu+0.5, cu+0.5, cd0+0.5, cd1+0.5], inner slab at the nominal size) + straight part.
    The hull of the two 0.01 thick slabs is the outer slab plus a ruled loft from it to the far face of the inner slab."""
    xo = P.wx_o
    big = (w[0] - cu - 0.5, w[1] + cu + 0.5, w[2] - cd0 - 0.5, w[3] + cd1 + 0.5)
    slab = bxd(xo - 0.5, xo - 0.49, big[0], big[1], big[2], big[3])
    fr = loft([_xrect(xo - 0.49, *big), _xrect(xo + cu + 0.01, w[0], w[1], w[2], w[3])], ruled=True)
    straight = bxd(xo + cu, xin, w[0], w[1], w[2], w[3])
    return [slab, fr, straight]


def win_cuts():
    return win_cut(P.win_eth, P.win_ch, P.win_ch, P.wx_o + P.wall + 0.5, P.win_ch) + win_cut(P.win_usb, 0.25, 0, -42, 0.5)


def uc_corner_cut():
    """v7.9: Steckerfenster in der rechten Seitenwand und Kabelschlitz bis zur Hinterseite (enclosure.scad uc_corner_cut)"""
    return [bxd(P.h_xr - P.wall - 1, P.h_xr + 1, P.uc_sc - P.uc_psu_hw - 0.6, P.uc_sc + P.uc_psu_hw + 0.6, P.uc_dc - P.uc_psu_ht - 0.6, P.uc_dc + P.uc_psu_ht + 0.6),
            bxd(71, P.h_xr + 1, P.uc_sc - 3.2, P.uc_sc + 3.2, 22, P.hd + 1)]


def tie_lugs():
    out = []
    if P.net_cable: out.append(bxd(-73.5, -65.5, 38, 43, P.hd - 0.01, P.hd + 4.5))
    if P.uc_mode == "base": out.append(bxd(64, 70, 33.5, 40.5, P.hd - 0.01, P.hd + 3.2))
    return out


def tie_lug_cuts():
    out = []
    if P.net_cable: out.append(bxd(-74, -65, 39, 42, P.hd + 0.9, P.hd + 2.5))
    if P.uc_mode == "base": out.append(bxd(63.5, 70.5, 35.5, 38.5, P.hd + 0.8, P.hd + 2.4))
    return out


def uc_notch():
    if P.uc_mode == "base":
        return uc_corner_cut()
    x0 = P.h_xr - P.wall - 1 if P.uc_dir > 0 else -(P.h_xr + 1)
    return xf(cube(P.wall + 2, P.cab_dia[0] + 1.5, P.cab_dia[0] + 1),
              tr(x0, P.uc_sc - (P.cab_dia[0] + 1.5) / 2, -(P.uc_dc + (P.cab_dia[0] + 1) / 2)))


def hatch_rails():
    hs = P.hs_x; w = P.wx_o
    return [bxd(hs[0], hs[1], 47.99, 49.4, 14.0, P.hd),
            bxd(hs[0], w + 0.01, 65.9, 67.4, 14.0, P.hd),
            bxd(hs[0], hs[1], 63.5, 65.91, 14.0, P.hd)]


def housing_labels():
    out = []
    for x, u, t in P.lbl_pos:
        out.append(xf(mx(ext(text2(t, 4), 1)), tr(x, u, -P.hd - 0.2)))
    return out


def ug_hooks():
    """v8.0 Haltenasen fuer das UGREEN-USB-Kabel ueber der Rinne (enclosure.scad ug_hooks)"""
    x, b = P.ug_xu, P.cov_t + P.d_pl - 0.1
    u0, u1 = P.ugh_u
    d0, d1 = P.ugh_d
    return [bxd(x - 1.9 - 2.0, x - 1.9 + 0.01, u0, u0 + 2, b, d1), bxd(x - 1.9, x - 0.8, u0, u0 + 2, d0, d1),
            bxd(x + 1.9 - 0.01, x + 1.9 + 2.0, u1, u1 + 2, b, d1), bxd(x + 0.8, x + 1.9, u1, u1 + 2, d0, d1)]


def solid():
    shell = diff(union(cover_plate(), h_outer()), h_cavity())
    body = union(hatch_rails(), shell, hubs(), hub_rings(), clips(), bracket_bosses(), tie_lugs(), ug_pocket())
    cuts = [hub_cuts(), corner_cuts(), bracket_holes(), housing_labels(), vents(), cab_window(), win_cuts(), uc_notch(), tie_lug_cuts()]
    if P.bump_on:
        cuts.append(bump_cuts())
    cuts.append(ug_cuts())
    return union(diff(body, cuts), ug_hooks())   # v8.0: rw_solid = rw_body + ug_hooks


def print_pose(s=None):
    """front (cover plate) on the bed; the 0.01 overlap of the cover plate below z 0 is cut off (as enclosure.scad)"""
    s = solid() if s is None else s
    return diff(xf(s, tr(0, P.cov_u1, -P.d_pl), rot(180, 0, 0)), xf(cube(1000, 1000, 50), tr(-500, -500, -50)))
