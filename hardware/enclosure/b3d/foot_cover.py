"""Bottom cover (Deckel unten): cover_solid / cover_print of enclosure.scad (T system)."""
from b3d import params as P
from b3d.foot_plate import plan2d
from b3d.scadlib import cyl, d2, diff, ext, i2, rect2, rot, rrect2, tr, u2, xf


def cover_plan():
    a = i2(plan2d(P.fp_wall + 0.2), rect2(-P.bx, P.y_cov, P.bx, P.y_cov + P.y_r))
    cuts = [rect2(P.zoneR[0] - 0.2, 0, P.zoneR[0] - 0.2 + 50, P.y_covz),
            rect2(-P.bx - 1, 0, P.zoneL[1] + 0.2, P.y_covz),
            rect2(-P.pod_x - 0.2, P.pod_y0 - 0.2, P.pod_x + 0.2, P.pod_y0 - 0.2 + 100)]
    # v8.2: the cover continues under the KFV box (narrow in the plate, wide under the box walls with the rounded rear corners of the box)
    wide = i2(rect2(-P.fl_xw, P.fl_ys, P.fl_xw, P.fl_y1), rrect2(-P.pod_x + 0.1, P.pod_x - 0.1, P.pod_y0, P.y_rp, 3.9))
    gate = rect2(P.fl_gx0, P.fl_gy0, -P.fl_x + 0.01, P.fl_gy1)   # v8.2b: tab under the cable gate of the left wall
    return u2(d2(a, cuts), rect2(-P.fl_x, P.fl_y0 - 0.01, P.fl_x, P.fl_ys + 0.1), wide, gate)


def solid():
    plate = xf(ext(cover_plan(), P.fc_t), tr(0, 0, P.zb))
    cuts = [xf(cyl(P.foot_rec + 0.01, d=P.foot_rec_d), tr(p[0], p[1], P.zb - 0.01)) for p in P.foot_xy]
    for p in P.cov_scr:
        cuts.append(xf(cyl(P.fc_t + 0.1, d=P.m3_d), tr(p[0], p[1], P.zb - 0.01)))
        cuts.append(xf(cyl(P.csk_h, d1=P.csk_d, d2=P.m3_d), tr(p[0], p[1], P.zb - 0.01)))
    for s in (-1, 1):
        for y in P.rail_ins_y:
            cuts.append(xf(cyl(P.fc_t + 0.1, d=6.4), tr(s * P.rl_ins_x, y, P.zb - 0.01)))
    for s_ in (-1, 1):   # v8.2: screws of the box, nut pockets
        cuts.append(xf(cyl(P.fc_t + 0.1, d=P.m3_d), tr(s_ * P.fl_sx, P.fl_sy, P.zb - 0.01)))
        cuts.append(xf(cyl(P.csk_h, d1=P.csk_d, d2=P.m3_d), tr(s_ * P.fl_sx, P.fl_sy, P.zb - 0.01)))
        cuts.append(xf(cyl(P.fl_y1 - P.fl_ny0 + 1, d=P.kfv_clear), tr(s_ * P.kfv_x, P.fl_ny0, P.kfv_z), rot(-90, 0, 0)))
    return diff(plate, cuts)


def print_pose(s=None):
    """v8.0: top face (z_fl) on the bed, foot recesses and countersinks open upwards: translate([0,0,z_fl]) rotate([180,0,0])"""
    s = solid() if s is None else s
    return xf(s, tr(0, 0, P.z_fl), rot(180, 0, 0))
