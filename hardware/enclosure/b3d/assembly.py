"""Assembly of v8.1 (assembly() of enclosure.scad at alpha 50): print parts in their installed pose plus display, Pi,
steel bars, KFV 60 sockets, rubber feet, pivot screws, UGREEN adapter, plugs and cables (cable_paths.scad).
Also the print layout (all print parts in print pose, side by side) for the 3MF.

Every entry is (name, shape, rgb); the names become the part names in the assembly STEP and the 3MF objects.
"""
import math

from build123d import Compound, Plane, Solid, Vector

from b3d import params as P
from b3d import cables
from b3d import coupons, foot_cover, foot_plate, hatch, kfv_box, rueckwand, strut, strut_bracket, strut_rail_l, strut_rail_r
from b3d.scadlib import box, bxd, circle2, cube, cyl, diff, ext, hull2, mat, rot, tr, union, xf

COL_DISP = (0.17, 0.17, 0.18); COL_BASE = (0.52, 0.53, 0.56); COL_COVER = (0.45, 0.46, 0.5); COL_ORANGE = (0.95, 0.5, 0.1)
COL_STEEL = (0.25, 0.45, 0.9); COL_RAIL = (0.95, 0.75, 0.2); COL_HATCH = (0.93, 0.9, 0.75); COL_RUBBER = (0.03, 0.03, 0.03)


def dpose_m(a=P.alpha):
    """dpose(a) = translate([0,0,zp]) rotate([a,0,0]) translate([0,-u_p,d_p])"""
    return tr(0, 0, P.zp) @ rot(a, 0, 0) @ tr(0, -P.u_p, P.d_p)


def dpose(shape, a=P.alpha):
    return xf(shape, dpose_m(a))


# ---------------------------------------------------------------- tubes (hull of spheres along a polyline)
def tube(pts, dia, min_seg=0.05):
    """Cable as cylinders between consecutive points plus spheres at the joints (= hull of the spheres pairwise)."""
    q = [Vector(*pts[0])]
    for p in pts[1:]:
        v = Vector(*p)
        if (v - q[-1]).length > min_seg:
            q.append(v)
    r = dia / 2
    solids = []
    for i in range(len(q) - 1):
        d = q[i + 1] - q[i]
        solids.append(Solid.make_cylinder(r, d.length, plane=_plane(q[i], d)))
    for v in q:
        solids.append(xf(Solid.make_sphere(r), tr(v.X, v.Y, v.Z)))
    return Compound(solids)


def _plane(origin, direction):
    return Plane(origin=origin, z_dir=direction.normalized())


def tubeD(pts, dia):
    """tubeD(P): D-system points (x, u, d) -> local (x, u, -d)"""
    return tube([(p[0], p[1], -p[2]) for p in pts], dia)


# ---------------------------------------------------------------- display, Pi, plugs (D system)
def display_model():
    return [("display_glass", box(P.xg - P.glass_w / 2, P.xg + P.glass_w / 2, 0, P.glass_h, -P.glass_t, 0), (0.02, 0.025, 0.04)),
            ("display_active_area", xf(cube(217.18, 135.96, 0.06), tr(P.xg - 217.18 / 2, (P.glass_h - 135.96) / 2, -P.glass_t - 0.05)), (0.05, 0.09, 0.16)),
            ("display_module", xf(cube(P.plate_w, P.plate_h, P.mod_t - P.glass_t), tr(-P.plate_w / 2, P.plate_y0, -P.mod_t)), (0.25, 0.25, 0.28)),
            ("display_back_plate", xf(cube(P.plate_w, P.plate_h, 0.4), tr(-P.plate_w / 2, P.plate_y0, -P.mod_t - 0.01)), (0.75, 0.75, 0.8))]


PI_XF = mat([[-1, 0, 0, P.pi_x1], [0, 1, 0, P.pi_u0], [0, 0, -1, -P.pi_d0]])


def pi_model():
    pcb, h = P.pi_pcb, P.pi_h
    metal = [xf(cube(21, 16, h - pcb - 3), tr(64, 2, pcb)), xf(cube(19, 15, h - pcb), tr(66, 20, pcb)),
             xf(cube(19, 15, h - pcb), tr(66, 37, pcb)),
             xf(cube(9, 8, 3.2), tr(11.2 - 4.5, -1, pcb)), xf(cube(7, 7, 3), tr(26 - 3.5, -1, pcb)), xf(cube(7, 7, 3), tr(39.5 - 3.5, -1, pcb))]
    hs = [xf(cube(14, 14, 8), tr(22, 19, pcb + 3)), xf(cube(10, 10, 6), tr(38, 21, pcb + 1)), xf(cube(10, 10, 6), tr(9, 9, pcb + 1)),
          xf(cube(10, 10, 6), tr(52, 38, pcb + 1))]
    items = [("pi_pcb", cube(P.pi_l, P.pi_w, pcb), (0.1, 0.55, 0.25)),
             ("pi_ports", Compound(metal), (0.8, 0.8, 0.85)),
             ("pi_soc", xf(cube(14, 14, 3), tr(22, 19, pcb)), (0.5, 0.5, 0.5)),
             ("pi_gpio_header", xf(cube(51, 5, 8.5), tr(7, 50.5, pcb)), (0.1, 0.1, 0.1)),
             ("pi_audio_jack", xf(cyl(6, d=6.5), tr(53.5, 3, pcb + 3), rot(90, 0, 0)), (0.15, 0.15, 0.6)),
             ("pi_heatsinks", Compound(hs), (0.7, 0.72, 0.78))]
    return [(n, xf(s, PI_XF), c) for n, s, c in items]


def standoffs_model():
    return Compound([xf(cyl(P.standoff, d=5, fn=6), tr(x, u, -P.pi_d0)) for x in P.pi_hx for u in P.pi_hu])


def ribbon_model():
    return xf(cube(P.dsi_x - P.pi_x1 + 3, 10, 0.6), tr(P.pi_x1 + 1, P.dsi_u - 5, -(P.mod_t + 3)))


def ugreen_body(data):
    def stadium(w, h):
        return hull2(circle2(-(w - h) / 2, 0, h / 2), circle2((w - h) / 2, 0, h / 2))
    body = xf(ext(stadium(P.ad_w, P.ad_h), P.ad_l), tr(P.ug_x0, P.ug_u, -P.ug_d), rot(0, 90, 0))
    plug = xf(cyl(P.ug_plug_l, d=P.ug_plug_d), tr(P.ug_x1, P.ug_u, -P.ug_d), rot(0, 90, 0))
    return [("ugreen_adapter", body, (0.2, 0.2, 0.25)), ("ugreen_audio_plug", plug, (0.1, 0.1, 0.12)),
            ("ugreen_usb_cable", tubeD(cables.ug_usb_pts(data), 3), (0.2, 0.2, 0.25))]


def cab_plugs_model():
    ad, psu = P.uc_ad, P.uc_psu
    items = [("usb_c_adapter", bxd(*ad), (0.12, 0.12, 0.14)), ("usb_c_psu_plug", bxd(*psu), (0.2, 0.2, 0.24))]
    if P.net_cable:
        items.append(("rj45_plug", bxd(P.pi_x0 - P.rj_l, P.pi_x0, P.rj_u - P.rj_w / 2, P.rj_u + P.rj_w / 2, P.rj_d - P.rj_h / 2, P.rj_d + P.rj_h / 2), (0.2, 0.4, 0.2)))
    hdr_top = P.pi_d0 + P.pi_pcb + 8.5
    def kbox(x0, x1, u0, u1, h=7.0):
        return xf(cube(x1 - x0, u1 - u0, h), tr(x0, u0, -(hdr_top + h)))
    items.append(("board_interface", kbox(0, 20, 88.5, 108.5), (0.1, 0.7, 0.25)))
    items.append(("board_connectors", Compound([kbox(-3.5, 6, 78.5, 88.5), kbox(20, 32, 93.5, 103.5)]), (0.95, 0.5, 0.1)))
    dpw_end = (60, 64, 12.5)
    for k, nm, c in ((0, "display_power_5v", (0.95, 0.1, 0.1)), (1, "display_power_gnd", (0.02, 0.02, 0.02))):
        pts = [(22, 97 + 2 * k, 29.4), (34, 97 + 2 * k, 29.4), (48, 97 + 2 * k, 29.4), (52, 75 + 2 * k, 16), (dpw_end[0], dpw_end[1] + 2 * k, dpw_end[2])]
        items.append((nm, tubeD(pts, 1.6), c))
    return items


# ---------------------------------------------------------------- base hardware (T system)
def weights_model():
    bars = [xf(cube(P.bar_l, P.bar_w, P.bar_t), tr(P.pk_x[0] + 0.1, P.row_y[k] + P.pk_d - P.bar_w - 0.1, P.z_fl + 0.1)) for k in range(P.bar_n)]
    out = [(f"steel_40x12x175_row{k + 1}", b, COL_STEEL) for k, b in enumerate(bars)]
    if P.xs_on:
        out.append(("steel_25x12x72_left", xf(cube(P.xs_w, P.xs_l, P.xs_t), tr(P.xs_px[0] + 0.1, P.xs_py[1] - P.xs_l - 0.1, P.z_fl + 0.1)), COL_STEEL))
    return out


def kfv_model():
    out = []
    for s, nm in ((-1, "XP"), (1, "XD")):
        m = (tr(s * P.kfv_x, P.y_rp, P.kfv_z), rot(-90, 0, 0))
        body = union(cyl(2, d=P.kfv_flange), xf(cyl(P.kfv_reserve - 2 - P.pod_wall + 0.01, d=18), tr(0, 0, -P.kfv_reserve + 2)),
                     xf(cyl(3, d=24 / math.cos(math.radians(30)), fn=6), tr(0, 0, -P.pod_wall - 3)))
        out.append((f"kfv60_{nm}", xf(body, *m), (0.75, 0.75, 0.78)))
        out.append((f"annax_plug_{nm}", xf(union(xf(cyl(55, d=17), tr(0, 0, 2)), xf(cyl(40, d=8), tr(0, 0, 57))), *m), (0.08, 0.08, 0.1)))
    return out


def kfv_screws_model():
    """v8.1: 2 x M3 x 12 cap head (head 5.5 x 3 on the counterbore floor) and brass inserts M3 x 4 in the posts"""
    out = []
    for s in (-1, 1):
        x = s * P.scr_x
        out.append((f"kfv_screw_m3x12_{'r' if s > 0 else 'l'}",
                    union(xf(cyl(3.0, d=5.5), tr(x, P.scr_y, P.pod_zt - P.scr_cb_h)), xf(cyl(12.01, d=3.0), tr(x, P.scr_y, P.pod_zt - P.scr_cb_h - 12))),
                    (0.75, 0.75, 0.78)))
        ins = diff(cyl(P.ins_len3, d=4.4), xf(cyl(P.ins_len3 + 2, d=3.0), tr(0, 0, -1)))
        out.append((f"kfv_insert_m3_{'r' if s > 0 else 'l'}", xf(ins, tr(x, P.scr_y, P.zt - P.ins_len3)), (0.85, 0.7, 0.2)))
    return out


def fl_screws_model():
    """v8.2: 2 x M3 x 6 countersunk (head 5.6 flush with z zb) and brass inserts M3 x 4 in the box bosses"""
    out = []
    for s in (-1, 1):
        n = 'r' if s > 0 else 'l'
        out.append((f"floor_screw_m3x6_{n}", union(xf(cyl(1.3, d1=5.6, d2=3.0), tr(s * P.fl_sx, P.fl_sy, P.zb)), xf(cyl(6, d=3.0), tr(s * P.fl_sx, P.fl_sy, P.zb))), (0.75, 0.75, 0.78)))
        ins = diff(cyl(P.ins_len3, d=4.4), xf(cyl(P.ins_len3 + 2, d=3.0), tr(0, 0, -1)))
        out.append((f"floor_insert_m3_{n}", xf(ins, tr(s * P.fl_sx, P.fl_sy, P.z_fl)), (0.85, 0.7, 0.2)))
    return out


def bumpers_model():
    return Compound([xf(cyl(P.zb + P.foot_rec, d=P.foot_d), tr(p[0], p[1], 0)) for p in P.foot_xy])


def disp_bumpers_model():
    b = [xf(cyl(P.bump_h, d=P.bump_d), tr(x, P.Fu, -P.Fd), rot(180 - P.fa, 0, 0), tr(0, 0, -P.bump_rec)) for x in P.bump_x]
    return dpose(Compound(b))


def screws_model():
    out = []
    for s in (-1, 1):
        sc = union(cyl(1.6, d=15), xf(cyl(3, d=9.5), tr(0, 0, 1.6)))
        out.append(xf(sc, tr(s * (P.cheek_x0 + P.cheek_t + 3), 0, P.zp), rot(0, s * 90, 0)))
    return Compound(out)


# ---------------------------------------------------------------- top level
def print_parts(solids=None):
    """{name: shape in print pose} for the 9 print parts and the 3 v8.1 coupons (solids: optional dict of prebuilt asm-pose solids)"""
    s = solids or {}
    mods = {"foot_plate": foot_plate, "kfv_box": kfv_box, "foot_cover": foot_cover, "hatch": hatch, "rueckwand": rueckwand, "strut": strut,
            "strut_bracket": strut_bracket, "strut_rail_l": strut_rail_l, "strut_rail_r": strut_rail_r}
    out = {n: m.print_pose(s.get(n)) for n, m in mods.items()}
    plate = s.get("foot_plate") if s.get("foot_plate") is not None else foot_plate.solid()
    out["cheek_coupon"] = coupons.cheek_coupon(plate)
    out["kfv_coupon"] = coupons.kfv_coupon(plate, s.get("kfv_box"))
    out["fit_coupon"] = coupons.fit_coupon(plate, s.get("strut_rail_r"))
    return out


def asm_solids():
    """asm-pose solids of the print parts (the *_asm parts of export_stl.sh), local systems as in enclosure.scad"""
    return {"foot_plate": foot_plate.solid(), "kfv_box": kfv_box.solid(), "foot_cover": foot_cover.solid(), "hatch": hatch.solid(), "rueckwand": rueckwand.solid(),
            "strut": strut.solid(), "strut_bracket": strut_bracket.solid(), "strut_rail_l": strut_rail_l.solid(),
            "strut_rail_r": strut_rail_r.solid()}


def assembly(solids=None, a=P.alpha):
    """[(name, shape, rgb)] of assembly() in enclosure.scad (installed pose, table system)."""
    s = solids or asm_solids()
    data = cables.load()
    items = [("foot_plate", s["foot_plate"], COL_BASE), ("kfv_box", s["kfv_box"], COL_RAIL), ("foot_cover", s["foot_cover"], COL_COVER),
             ("strut_rail_r", s["strut_rail_r"], COL_RAIL), ("strut_rail_l", s["strut_rail_l"], COL_RAIL)]
    items += weights_model() + kfv_model() + kfv_screws_model() + fl_screws_model()
    items += [("rueckwand", dpose(s["rueckwand"], a), COL_DISP), ("strut_bracket", dpose(s["strut_bracket"], a), COL_ORANGE)]
    dev = display_model() + pi_model() + [("pi_standoffs", standoffs_model(), (0.85, 0.7, 0.2)), ("dsi_ribbon", ribbon_model(), (1, 0.5, 0))]
    if not P.net_cable:
        dev.append(("hatch", s["hatch"], COL_HATCH))
    dev += ugreen_body(data) + cab_plugs_model()
    items += [(n, dpose(sh, a), c) for n, sh, c in dev]
    items += [("display_bumpers", disp_bumpers_model(), COL_RUBBER), ("rubber_feet", bumpers_model(), COL_RUBBER),
              ("pivot_screws_m5", screws_model(), (0.75, 0.75, 0.78))]
    for n, (pts, dia, col) in cables.table_paths(a, data).items():
        items.append((n, tube(pts, dia), col))
    items.append(("strut", s["strut"], COL_ORANGE))
    return items


PRINT_COLORS = {"foot_plate": COL_BASE, "kfv_box": COL_RAIL, "foot_cover": COL_COVER, "hatch": COL_HATCH, "rueckwand": COL_DISP, "strut": COL_ORANGE,
                "strut_bracket": COL_ORANGE, "strut_rail_l": COL_RAIL, "strut_rail_r": COL_RAIL,
                "cheek_coupon": (0.3, 0.75, 0.45), "kfv_coupon": (0.3, 0.75, 0.45), "fit_coupon": (0.3, 0.75, 0.45)}
COUPONS = ("cheek_coupon", "kfv_coupon", "fit_coupon")


PLATE_USABLE = 250.0     # usable edge of a 256 x 256 bed (Bambu X1 / P1S / A1), parts are placed inside 0..250 and shifted by PLATE_OFFSET
PLATE_OFFSET = 3.0
PLATE_GAP = 5.0


def plate_layout(prints, usable=PLATE_USABLE, gap=PLATE_GAP):
    """v8.1: the coupons go on a plate of their own (the last one), the other parts are packed as before."""
    main = {n: sh for n, sh in prints.items() if n not in COUPONS}
    cp = {n: sh for n, sh in prints.items() if n in COUPONS}
    return _pack(main, usable, gap) + (_pack(cp, usable, gap) if cp else [])


def _pack(prints, usable=PLATE_USABLE, gap=PLATE_GAP):
    """Shelf packing of the print parts (bounding boxes, rotated about z by 90 degrees when that makes x >= y, first fit by
    decreasing y extent). Returns [[(name, shape, rgb), ...], ...] one list per plate; each part sits on z = 0, inside
    0..usable in x and y, at least `gap` from every other part. Deterministic."""
    items = []
    for n, sh in prints.items():
        bb = sh.bounding_box()
        rz = 0 if bb.size.X >= bb.size.Y else 90
        if rz:
            sh = xf(sh, rot(0, 0, 90))
            bb = sh.bounding_box()
        items.append((n, sh, bb.size.X, bb.size.Y, bb))
    items.sort(key=lambda t: (-t[3], t[0]))
    plates = []                 # each plate: list of rows [y0, height, x_used, [placed]]
    for n, sh, w, h, bb in items:
        if w > usable or h > usable:
            raise RuntimeError(f"{n}: {w:.1f} x {h:.1f} does not fit {usable} x {usable}")
        spot = None
        for pl in plates:
            for row in pl:
                if row[2] + w <= usable and h <= row[1]:
                    spot = (pl, row); break
            if spot:
                break
            y0 = pl[-1][0] + pl[-1][1] + gap
            if y0 + h <= usable:
                row = [y0, h, 0.0, []]; pl.append(row); spot = (pl, row); break
        if spot is None:
            row = [0.0, h, 0.0, []]; plates.append([row]); spot = (plates[-1], row)
        pl, row = spot
        x0 = row[2]
        row[3].append((n, xf(sh, tr(PLATE_OFFSET + x0 - bb.min.X, PLATE_OFFSET + row[0] - bb.min.Y, -bb.min.Z)), PRINT_COLORS[n]))
        row[2] = x0 + w + gap
    return [[p for row in pl for p in row[3]] for pl in plates]
