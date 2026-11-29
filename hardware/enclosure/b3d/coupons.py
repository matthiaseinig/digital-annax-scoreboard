"""v8.1 test coupons (cheek_coupon, kfv_coupon, fit_coupon): windows into the real parts in their real print pose, as in
enclosure.scad (cheek_coupon_print, kfv_coupon_print, fit_coupon_print). Each coupon is one print part; kfv_coupon and
fit_coupon consist of several bodies side by side (at least 5 mm apart), all support-free.

  cheek_coupon  right cheek (x 79.9..90.9, M5 bore) with front wall, roof and frame of the plate (x 70.9..93.9, y -11..62)
                plus a solid clamping block (y 61..80), plate print pose (top on the bed)
  kfv_coupon    plate piece (front wall of the opening, side wall, post with insert hole) + box piece (roof, chamfer, pad, rib,
                side wall, screw hole with counterbore); plate piece top on the bed, box piece cut face (y 190) on the bed
  fit_coupon    hub piece (tube x 62..78.2 with bearing ring, M5 bore, nut pocket), cheek stub, plate piece with a rail pocket,
                rail stub (end of the rail with insert hole and cap)
"""
import math

from b3d import params as P
from b3d import foot_plate, kfv_box, rueckwand, strut_rail_r
from b3d.scadlib import box, cube, cyl, diff, inter, px, rot, tr, union, xcyl, xf


def _plate_pose(s):
    """translate([0,0,zt]) rotate([180,0,0]): plate top on the bed"""
    return xf(s, tr(0, 0, P.zt), rot(180, 0, 0))


# ---------------------------------------------------------------- cheek coupon
def cheek_coupon_solid(plate=None):
    plate = foot_plate.solid() if plate is None else plate
    win = box(P.cc_x[0], P.cc_x[1], -11, P.cc_y1, -1, P.zt + 1)
    blk = box(P.cc_x[0], P.cc_x[1], P.cc_blk[0], P.cc_blk[1], P.zb, P.zt)
    return union(inter(plate, win), blk)


def cheek_coupon(plate=None):
    return xf(_plate_pose(cheek_coupon_solid(plate)), tr(-P.cc_x[0], P.cc_blk[1], 0))


# ---------------------------------------------------------------- kfv coupon
def kfv_coupon_post_solid(plate=None):
    plate = foot_plate.solid() if plate is None else plate
    return inter(plate, box(P.kc_x[0], P.kc_x[1], P.kc_post_y[0], P.kc_post_y[1], -1, P.zt + 1))


def kfv_coupon_box_solid(kbox=None):
    kbox = kfv_box.solid() if kbox is None else kbox
    return inter(kbox, box(P.kc_x[0], P.kc_x[1], P.kc_box_y[0], P.kc_box_y[1], P.zb - 1, P.pod_zt + 1))


def kfv_coupon(plate=None, kbox=None):
    post = xf(_plate_pose(kfv_coupon_post_solid(plate)), tr(-P.kc_x[0], P.kc_post_y[1], 0))
    bx = xf(kfv_coupon_box_solid(kbox), tr(-P.kc_x[0], 20 - P.zb, -(P.y_rp - P.kc_box_y[1])), tr(0, 0, P.y_rp), rot(-90, 0, 0))
    return union(post, bx)


# ---------------------------------------------------------------- fit coupon
def fit_hub_solid():
    hp = rueckwand.hub_prof(P.u_p, P.d_p, P.lug_r)
    body = union(px(P.pivot_x_in, P.h_xr + P.piv_pad, hp),
                 xf(xcyl(P.h_xr + P.piv_pad - 0.01, P.h_xr + P.piv_pad + 0.5, 11, 11), tr(0, P.u_p, -P.d_p)))
    bore = xf(xcyl(P.pivot_x_in - 1, P.h_xr + P.piv_pad + 1, P.m5_d, P.m5_d), tr(0, P.u_p, -P.d_p))
    nut = xf(cyl(P.nut5_h + 1, d=P.nut5_af / math.cos(math.radians(30)), fn=6), tr(P.pivot_x_in - 0.01, P.u_p, -P.d_p), rot(0, 90, 0), rot(0, 0, 30))
    return diff(body, bore, nut)


def fit_cheek_solid(plate_cheek=None):
    ch = foot_plate.cheek_solid(1) if plate_cheek is None else plate_cheek
    return inter(ch, box(P.cheek_x0 - 1, P.cheek_x0 + P.cheek_t + 4, P.fc_chk_y[0], P.fc_chk_y[1], -1, P.zt + 1))


def fit_pocket_solid(plate=None):
    plate = foot_plate.solid() if plate is None else plate
    return inter(plate, box(P.fc_pk_x[0], P.fc_pk_x[1], P.fc_pk_y[0], P.fc_pk_y[1], -1, P.zt + 1))


def fit_rail_solid(rail=None):
    rail = strut_rail_r.solid() if rail is None else rail
    return inter(rail, box(P.rl_x0 - 1, P.rl_xc + 1, P.rl_y0 - 1, P.rl_y0 + P.fc_rail_len, -1, P.zt + 10))


def fit_coupon(plate=None, rail=None):
    plate_s = foot_plate.solid() if plate is None else plate
    hub = xf(fit_hub_solid(), tr(54 - P.pivot_x_in, P.u_p + P.lug_r, -P.d_pl + 0.01), rot(180, 0, 0))
    rl = xf(fit_rail_solid(rail), tr(42, 0, 0), tr(-P.rl_bot, -P.rl_y0, P.rl_xc), rot(0, 90, 0))
    pk = xf(_plate_pose(fit_pocket_solid(plate_s)), tr(20 - P.fc_pk_x[0], P.fc_pk_y[1], 0))
    ck = xf(_plate_pose(fit_cheek_solid()), tr(-P.cheek_x0, P.fc_chk_y[1], 0))
    return union(hub, rl, pk, ck)
