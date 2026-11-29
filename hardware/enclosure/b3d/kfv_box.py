"""v8.1 KFV-Kapsel `kfv_box` (separate print part, screwed to the foot plate with 2 x M3 x 12 from above; v8.0: glued): kfv_box_solid / kfv_box_print of
enclosure.scad (T system). Part = the socket pod outside the plate hull (y > y_r or z > zt), minus the pod cavity, plus two
guide ribs (x +-39.7..41.3, z 13.5..20.5, 0.2 play to the plate opening) and the 45 degree chamfer at the front of the cavity
ceiling; v8.1: two triangular pads under the chamfer (bearing on the plate posts) with screw holes and counterbores;
KFV cut-outs and the XP / XD engraving (0.8 deep) on the rear face. Printed rear face down."""
from b3d import params as P
from b3d.foot_plate import engr_pod, kfv_cuts, plate_env, pod_cavity, pod_outer
from b3d.scadlib import box, cyl, diff, ext, mx, poly2, px, rot, tr, union, xf


def kfv_ribs():
    out = []
    xi = P.pod_x - 3                              # inner face of the side wall (41.5)
    y0, y1 = P.pod_y_open + P.kb_gap, P.y_rp - P.pod_wall + 0.01
    for s in (-1, 1):
        parts = [box(xi - P.kb_gap - P.kb_tg, xi - P.kb_gap, y0, y1, P.kb_tz[0], P.kb_tz[1]),
                 box(xi - P.kb_gap - 0.01, xi + 0.01, y0, y1, P.zt, P.kb_tz[1]),
                 box(xi - P.kb_gap - 0.01, xi + 0.01, P.y_r, y1, P.kb_tz[0], P.zt + 0.01)]
        for b in parts:
            out.append(b if s > 0 else mx(b))
    return out


def kfv_chamfer():
    zc = P.pod_zt - 2.5
    prof = poly2([(P.pod_y_open - 0.01, P.zt + 0.5), (P.pod_yi, zc + 0.01), (P.pod_y_open - 0.01, zc + 0.01)])   # counter-clockwise (extrudes to +x)
    return px(-(P.pod_x - 3) - 0.01, P.pod_x - 3 + 0.01, prof)


def scr_pads():
    """v8.1 triangular prism (y, z) per side, x 31.5..39.5: bottom z = zt (bearing on the plate post), rear edge 45 degrees"""
    prof = poly2([(P.pod_y_open - 0.01, P.zt), (P.scr_py[1], P.zt), (P.scr_yA, P.scr_zA), (P.scr_yA - 0.1, P.scr_zA + 0.1),
                  (P.pod_y_open - 0.01, P.zt + 0.7)])
    pad = px(P.scr_px[0], P.scr_px[1], prof)
    return [pad, mx(pad)]


def scr_box_holes():
    out = []
    for s in (-1, 1):
        out.append(xf(cyl(P.pod_zt - P.zt + 1, d=P.m3_d), tr(s * P.scr_x, P.scr_y, P.zt - 0.5)))
        out.append(xf(cyl(P.scr_cb_h + 1, d=P.scr_cb_d), tr(s * P.scr_x, P.scr_y, P.pod_zt - P.scr_cb_h)))
    return out


def fl_bosses():
    """v8.2 bosses for the floor screws: plan polygon with a 45 degree rear edge, z z_fl..fl_bz"""
    b = xf(ext(poly2(P.fl_bpoly), P.fl_bz - P.z_fl), tr(0, 0, P.z_fl))
    return [b, mx(b)]


def fl_boss_holes():
    return [xf(cyl(P.fl_ins_h + 0.1, d=P.ins_d3), tr(s * P.fl_sx, P.fl_sy, P.z_fl - 0.1)) for s in (-1, 1)]


def solid():
    # v8.2: side walls set back 2.2 at the bottom (they stand on the floor), floor bosses with insert holes
    shell = diff(pod_outer(), plate_env(), pod_cavity(), box(-200, 200, P.y_r, P.y_rp - P.pod_wall, P.zb - 1, P.z_fl))
    return diff(union(shell, kfv_ribs(), kfv_chamfer(), scr_pads(), fl_bosses()), kfv_cuts(), engr_pod(), scr_box_holes(), fl_boss_holes())


def print_pose(s=None):
    """rear face (y = y_rp) on the bed: translate([0,0,y_rp]) rotate([-90,0,0])"""
    s = solid() if s is None else s
    return xf(s, tr(0, 0, P.y_rp), rot(-90, 0, 0))
