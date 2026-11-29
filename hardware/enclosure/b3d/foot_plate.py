"""Foot plate (Fussplatte with cheeks): plate_part / foot_plate_print of enclosure.scad (T system). v8.0: the socket pod above
zt / behind y_r is the separate part kfv_box (b3d/kfv_box.py); the plate is printed upside down.

plate_solid = skirts + plate_body. The top edge chamfer (1 mm) of the outer shell and of the pod is the hull of two
offset slices in OpenSCAD; here it is a real 1 x 45 degree chamfer, which is the same solid.
"""
import math

from build123d import Axis, chamfer

from b3d import params as P
from b3d.scadlib import (box, circle2, cube, cyl, d2, diff, ext, hull2, i2, inter, mx, off2, poly2, px, rect2, rot, rrect2,
                         text2, tr, u2, union, xcyl, xf)


# ---------------------------------------------------------------- outline
def plan2d(o=0.0):
    """translate([-bx+R_c, box_y0+R_c]) offset(r=R_c-o) square(...): rounded rectangle inset by o"""
    return rrect2(-P.bx + o, P.bx - o, P.box_y0 + o, P.y_r - o, P.R_c - o)


def _zslab(face, z0, z1):
    return xf(ext(face, z1 - z0), tr(0, 0, z0))


def _chamfered_prism(face, z0, z1, c):
    """linear_extrude z0..z1 with the top edge chamfered by c (= the hull of the two slices in enclosure.scad)."""
    s = _zslab(face, z0, z1)
    top = s.faces().sort_by(Axis.Z)[-1]
    return chamfer(top.edges(), c)


def fp_outer():
    prof = poly2([(P.box_y0, P.zb), (P.y_r, P.zb), (P.y_r, P.zt), (P.front_y(P.zt), P.zt)])
    return inter(_chamfered_prism(plan2d(0), P.zb, P.zt, P.cham), px(-P.bx, P.bx, prof))


def fp_cavity():
    b = P.beta
    prof = poly2([(P.y_in(P.zb - 1) + 0.01 - 1 / math.tan(math.radians(b)), P.zb - 1), (P.y_r - P.fp_wall, P.zb - 1),
                  (P.y_r - P.fp_wall, P.z_ceil), (P.y_in(P.z_ceil), P.z_ceil)])
    return inter(px(-P.bx + P.fp_wall, P.bx - P.fp_wall, prof), _zslab(plan2d(P.fp_wall), P.zb - 1, P.z_ceil))


# ---------------------------------------------------------------- steel pockets
def crush_ribs():
    out = []
    h = P.z_ceil - P.z_fl + 0.01
    ty = poly2([(-P.cr_base / 2, -0.01), (P.cr_base / 2, -0.01), (P.cr_tip / 2, P.cr_y), (-P.cr_tip / 2, P.cr_y)])
    tx = poly2([(0.01, -P.cr_base / 2), (0.01, P.cr_base / 2), (-P.cr_x, P.cr_tip / 2), (-P.cr_x, -P.cr_tip / 2)])
    for k in range(P.bar_n):
        for x in P.cr_xs:
            out.append(xf(ext(ty, h), tr(x, P.row_y[k], P.z_fl)))
        for dy in (8.6, 20.6, 32.6):
            out.append(xf(ext(tx, h), tr(P.pk_x[1], P.row_y[k] + dy, P.z_fl)))
    return out


def xs_frame():
    return xf(cube(P.xs_px[1] + P.fr_t + P.bx - P.fp_wall + 0.01, P.xs_py[1] - P.xs_py[0] + 2 * P.fr_t, P.z_ceil - P.z_fl + 0.01),
              tr(-P.bx + P.fp_wall - 0.01, P.xs_py[0] - P.fr_t, P.z_fl))


def xs_pocket():
    return xf(cube(P.xs_px[1] - P.xs_px[0], P.xs_py[1] - P.xs_py[0], P.z_ceil - P.z_fl + 1.01), tr(P.xs_px[0], P.xs_py[0], P.z_fl - 1))


def xs_ribs():
    h = P.z_ceil - P.z_fl + 0.01
    tx = poly2([(0.01, -P.cr_base / 2), (0.01, P.cr_base / 2), (-P.cr_y, P.cr_tip / 2), (-P.cr_y, -P.cr_tip / 2)])
    ty = poly2([(-P.cr_base / 2, -0.01), (P.cr_base / 2, -0.01), (P.cr_tip / 2, P.cr_x), (-P.cr_tip / 2, P.cr_x)])
    out = [xf(ext(tx, h), tr(P.xs_px[1], P.xs_py[0] + dy, P.z_fl)) for dy in (15, 37.5, 60)]
    out += [xf(ext(ty, h), tr(P.xs_px[0] + dx, P.xs_py[0], P.z_fl)) for dx in (6.4, 13.2, 20.0)]
    return out


def pockets():
    # v8.0: from zb - 1 (v7.9: z_fl - 1 left a 1.2 slab under row 3 inside the pod)
    return [xf(cube(P.pk_x[1] - P.pk_x[0], P.pk_d, P.z_ceil - P.zb + 1.01), tr(P.pk_x[0], P.row_y[k], P.zb - 1)) for k in range(P.bar_n)]


def steel_frame():
    h = P.z_ceil - P.z_fl + 0.01
    re = P.row_end(P.bar_n - 1)
    out = [xf(cube(P.pk_x[1] - P.pk_x[0] - 12, P.row_y[0] - P.y_cov + 0.01, h), tr(P.pk_x[0] + 6, P.y_cov, P.z_fl)),
           xf(cube(P.pk_x[1] - P.pk_x[0], re - P.row_y[0], h), tr(P.pk_x[0], P.row_y[0], P.z_fl)),
           xf(cube(P.pk_x[1] - P.pk_x[0] - 12, P.rib_t + 0.01, h), tr(P.pk_x[0] + 6, re - 0.01, P.z_fl))]
    for x in (P.pk_x[0] - P.fr_t, P.pk_x[1]):
        out.append(xf(cube(P.fr_t, re - 2.6 - P.row_y[0] - 5, h), tr(x, P.row_y[0] + 5, P.z_fl)))
    return out


# ---------------------------------------------------------------- screws, bosses
def boss_at(p, d=7):
    return xf(cyl(P.z_ceil - P.z_fl + 0.01, d=d), tr(p[0], p[1], P.z_fl))


def rail_bosses():
    out = []
    for s in (-1, 1):
        for y in P.rail_ins_y:
            z0 = 10.5 if y == P.rail_ins_y[1] else P.z_fl
            out.append(xf(cyl(P.z_ceil - z0 + 0.01, d=7), tr(s * P.rl_ins_x, y, z0)))
    return out


def rail_holes():
    out = []
    for s in (-1, 1):
        for y in P.rail_ins_y:
            out.append(xf(cyl(P.zt, d=P.m3_d), tr(s * P.rl_ins_x, y, P.zb - 1)))
            out.append(xf(cyl((10.5 if y == P.rail_ins_y[1] else P.z_fl + 3) - P.zb + 1, d=6.2), tr(s * P.rl_ins_x, y, P.zb - 1)))
    return out


def cover_holes_fp():
    return [xf(cyl(P.ins_len3 + 0.1, d=P.ins_d3), tr(p[0], p[1], P.z_fl - 0.1)) for p in P.cov_scr]


# ---------------------------------------------------------------- socket pod (KFV 60)
def pod_outer():
    return _chamfered_prism(rrect2(-P.pod_x, P.pod_x, P.pod_y0, P.y_rp, 4), P.zb, P.pod_zt, 1)


def pod_cavity():
    y0 = P.row_y[2] + P.pk_d + P.rib_t + 1
    return xf(cube(2 * P.pod_x - 6, P.y_rp - P.pod_wall - y0, P.pod_zt - 2.5 - P.zb + 1), tr(-P.pod_x + 3, y0, P.zb - 1))


def kfv_cuts():
    out = []
    for s in (-1, 1):
        m = (tr(s * P.kfv_x, P.y_rp - P.pod_wall - 1, P.kfv_z), rot(-90, 0, 0))
        out.append(xf(cyl(P.pod_wall + 2, d=P.kfv_hole), *m))
        out.append(xf(cube(P.kfv_key_w, P.kfv_key_r - 8.5, P.pod_wall + 2), *m, tr(-P.kfv_key_w / 2, -P.kfv_key_r, 0)))
    return out


def pod_gate():
    return xf(cube(4.2, 7.2, 12.5 - P.zb + 1), tr(-P.pod_x - 1, P.pod_gate_y - 3.6, P.zb - 1))


def fl_slot():
    """v8.2 passage of the box floor under the front wall of the opening (y 177.1..179.45, up to z_fl)"""
    y0 = P.row_y[2] + P.pk_d - 0.1
    return box(-(P.fl_x + 0.2), P.fl_x + 0.2, y0, P.pod_y_open + 0.05, P.zb - 1, P.z_fl)


def rear_exit():
    out = [xf(cube(P.rex_x[1] - P.rex_x[0], P.fp_wall + 6, P.z_fl + P.rex_h - P.zb + 1), tr(P.rex_x[0], P.y_r - P.fp_wall - 5, P.zb - 1))]
    if P.net_cable:   # v7.9: Austritt hinten links (Netzwerk)
        out.append(xf(cube(P.rex_l[1] - P.rex_l[0], P.fp_wall + 6, P.z_fl + P.rex_h - P.zb + 1), tr(P.rex_l[0], P.y_r - P.fp_wall - 5, P.zb - 1)))
    return out


def front_notch():
    # hull of two thin boxes with the same x and z extent = one box over the joint y range
    y0 = P.front_y(P.zb - 1) - 2
    y1 = P.y_in(P.zt) + 7 + 0.01
    out = [box(P.ws_x[0], P.ws_x[1], y0, y1, P.zb - 1, P.zb - 1 + P.zt + 2)]
    if P.net_cable: out.append(box(P.ws_l[0], P.ws_l[1], y0, P.ws_yb + 0.01, P.zb - 1, P.zb - 1 + P.zt + 2))     # v7.9 Kerbe links
    if P.uc_mode == "base": out.append(box(P.ws_r[0], P.ws_r[1], y0, P.ws_yb + 0.01, P.zb - 1, P.zb - 1 + P.zt + 2))   # v7.9 Kerbe rechts
    return out


def tie_staples():
    """v7.9 Binderbuegel in der Bucht (enclosure.scad tie_staples): Rippen vom Bett (skirt_z) bis zur Decke, Steg dazwischen, im Plattenprofil beschnitten"""
    parts = []
    if P.uc_mode == "base":
        parts += [box(x, x + 1.5, 12, 30.1, P.skirt_z, P.z_ceil + 0.01) for x in (94.5, 99)] + [box(95.9, 99.1, 28.5, 30.1, 6.5, 8.5)]
    if P.net_cable:
        x0 = -P.bx + P.fp_wall - 0.5
        parts += [box(x0, -104, y, y + 1.5, P.skirt_z, P.z_ceil + 0.01) for y in (34, 38.5)] + [box(-105.6, -104.0, 35.4, 38.6, 6.6, 8.6)]
    if not parts:
        return []
    prof = poly2([(P.front_y(P.skirt_z), P.skirt_z), (P.y_r, P.skirt_z), (P.y_r, P.z_ceil + 0.01), (P.front_y(P.z_ceil + 0.01), P.z_ceil + 0.01)])
    return inter(union(parts), px(-P.bx, P.bx, prof))


# ---------------------------------------------------------------- cheeks
def swept2d():
    """offset(delta=cl_gap) of the union of the display rim rectangles swept over a_min-1..a_max+1 (step 2).
    The mitred offset of the union equals the union of the rectangles grown by cl_gap."""
    g = P.cl_gap
    rects = []
    a = P.a_min - 1
    while a <= P.a_max + 1 + 1e-9:
        r = rect2(-P.u_p - g, P.d_p - P.rim_d - g, -P.u_p + P.glass_h + g, P.d_p + 1 + g)
        rects.append(xf(r, tr(0, P.zp, 0), rot(0, 0, a)))
        a += 2
    return u2(rects)


def cheek2d():
    h = hull2(circle2(0, P.zp, P.cheek_Rp), rect2(P.front_y(P.zt) + 2, P.zt - 0.01, P.front_y(P.zt) + 3, P.zt),
              rect2(P.front_y(P.zb) + 2, P.zb, P.front_y(P.zb) + 3, P.zb + 0.01))
    return i2(d2(h, swept2d()), rect2(-50, 0.3, 350, 200.3))


def cheek2dr():
    """offset(r=cheek_R) offset(delta=-cheek_R) cheek2d()"""
    return off2(off2(cheek2d(), -P.cheek_R, delta=True), P.cheek_R)


def cheek2dc():
    """v8.0: cheek2dr clipped flat at zt (lies on the bed with the plate top in the upside-down print)"""
    return i2(cheek2dr(), rect2(-50, 0, 350, P.zt))


def cheek_solid(s, c2d=None):
    c2d = cheek2dc() if c2d is None else c2d
    body = px(P.cheek_x0, P.cheek_x0 + P.cheek_t + 3, c2d)   # v8.0: rim 3 is solid (v7.9: ring around a recess)
    body = diff(body, xf(xcyl(P.cheek_x0 - 1, P.cheek_x0 + P.cheek_t + 5, P.m5_d, P.m5_d), tr(0, 0, P.zp)))
    return body if s > 0 else mx(body)


# ---------------------------------------------------------------- rails pockets, engravings
def rail_pockets():
    b = xf(cube(P.rl_xc - P.rl_x0 + 2 * P.rl_pk, P.rl_y1 - P.rl_y0 + 2 * P.rl_pk, P.rl_seat + 1),
           tr(P.rl_x0 - P.rl_pk, P.rl_y0 - P.rl_pk, P.zt - P.rl_seat))
    return [b, mx(b)]


def tie_blocks():
    """v8.0 Binderbloecke in der Bucht (enclosure.scad tie_blocks)"""
    out = []
    for x0, x1, y0, y1, zb_, zt_ in P.tbk:
        blk = box(x0, x1, y0, y1, zb_, P.z_ceil + 0.01)
        xc = (x0 + x1) / 2
        out.append(diff(blk, box(xc - 1.6, xc + 1.6, y0 - 1, y1 + 1, zt_, zt_ + 1.6)))
    return out


def tie_relief():
    return box(-53.4, -49.8, P.y_cov - 0.1, P.row_y[0] + 0.05, P.z_fl - 0.01, P.z_ceil + 0.01)


def plate_env():
    """hull of the plate: y <= y_r, z <= zt (v8.0)"""
    return box(-200, 200, -100, P.y_r, P.zb - 50, P.zt)


def engr_pod():
    out = []
    for sx, t in ((-1, "XP"), (1, "XD")):
        out.append(xf(ext(text2(t, 4), P.eng_d + 0.4), tr(sx * (P.kfv_x + P.kfv_flange / 2 + 7), P.y_rp - P.eng_d, P.kfv_z), rot(90, 0, 180)))
    return out


def scr_posts():
    """v8.1 posts of the KFV box screws (x +-31.5..39.5, y 179.0..186.4, z 12.5..zt), insert holes from the top"""
    out = []
    for s in (-1, 1):
        b = box(P.scr_px[0], P.scr_px[1], P.scr_py[0], P.scr_py[1], P.scr_pz, P.zt)
        out.append(b if s > 0 else mx(b))
    return out


def scr_post_holes():
    return [xf(cyl(P.scr_ins_h + 0.1, d=P.ins_d3), tr(s * P.scr_x, P.scr_y, P.zt - P.scr_ins_h)) for s in (-1, 1)]


def skirts():
    z0, z1 = P.skirt_z, P.zb + 0.01
    ring = d2(plan2d(0), plan2d(P.fp_wall), rect2(-P.bx - 1, P.foot_xy[0][1] - P.foot_d, P.bx + 1, P.foot_xy[0][1] - P.foot_d + 400))
    s = _zslab(ring, z0, z1)
    prof = poly2([(P.front_y(P.skirt_z) - 0.01, P.skirt_z), (P.y_r, P.skirt_z), (P.y_r, P.zb + 0.02), (P.front_y(P.zb + 0.02), P.zb + 0.02)])
    return inter(s, px(-P.bx, P.bx, prof))


def plate_body():
    shell = diff(fp_outer(), fp_cavity())
    frame = diff(union(steel_frame()), pockets())
    xsf = diff(xs_frame(), xs_pocket())
    body = union(shell, frame, crush_ribs(), xsf, xs_ribs(), rail_bosses(), [boss_at(p) for p in P.cov_scr], inter(pod_outer(), plate_env()),
                 cheek_solid(1), cheek_solid(-1))
    pk = diff(union(pockets()), crush_ribs())
    xpk = diff(xs_pocket(), xs_ribs())
    cuts = [rail_pockets(), rail_holes(), cover_holes_fp(), rear_exit(), front_notch(), tie_relief(), pk, xpk, pod_cavity(), pod_gate(), fl_slot(),
            box(-200, 200, -100, 300, P.zb - 50, P.zb)]
    return union(diff(body, cuts), diff(union(scr_posts()), scr_post_holes()))   # v8.1: posts after the opening cut


def solid():
    """plate_part (the print part, without the KFV box)"""
    return union(skirts(), plate_body(), tie_staples(), tie_blocks())


def print_pose(s=None):
    """v8.0: upside down, top (z = zt, with the flat cheek tops) on the bed: translate([0,0,zt]) rotate([180,0,0])"""
    s = solid() if s is None else s
    return xf(s, tr(0, 0, P.zt), rot(180, 0, 0))
