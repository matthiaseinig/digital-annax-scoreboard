"""Parameters of the StadionUhr / AnnaxBridge enclosure v7.8, mirrored from ../enclosure.scad (mm, degrees).

Names follow enclosure.scad so a value can be traced 1:1. Only the parameters the print parts and the
assembly need are carried over (view-only switches such as xray or cab_stub are left out).
Coordinate systems (as in enclosure.scad):
  T (table): X across (right = right seen from the front), Y to the rear, Z up, table plane z = 0.
  D (display / rueckwand): x across, u along the glass (0 = lower glass edge), d = depth behind the glass front,
    modelled locally as (x, u, z = -d). The pivot sits in T at (Y = 0, Z = zp), in D at (u_p, d_p).
"""
import math

# ---------------- switches (defaults of enclosure.scad) ----------------
alpha = 50.0               # display tilt to the table (40..65)
audio = "ugreen"
uc_mode = "base"   # v7.9: Netzteil unter der Platte (Adapterlage wie "side")
uc_dir = 1
net_cable = True
xs_on = True
bump_on = True
a_min, a_max = 40.0, 65.0

wall = 2.5; tol = 0.2; bed = 256

# ---------------- display ----------------
glass_w = 239; glass_h = 147; glass_t = 1.1; mod_t = 10.8
plate_w = 230.70; plate_h = 145.10; plate_y0 = (glass_h - plate_h) / 2
xg = -3.52
hole_dx = 218.10; hole_dy = 133.00
hx = [-hole_dx / 2, hole_dx / 2]; hy = [plate_y0 + 6.05, plate_y0 + 6.05 + hole_dy]
margin = 3
cs_head_d = 5.2
pi_hx = [39.02, -18.98]; pi_hu = [49.0, 98.0]
dsi_x = 68.25; dsi_u = 54.2

# ---------------- rueckwand ----------------
d_pl = 11.0; cov_t = 3; rim_d = 16; hd = 36.3
h_xr = 76; h_xl = 76; h_xl_up = 54; h_xr_up = 76
band_top = 48; h_u0 = 3
h_top_rear = 124; h_top_front = 144
pi_l = 85; pi_w = 56; pi_pcb = 1.6; pi_h = 17; standoff = 5
pi_d0 = mod_t + standoff
pi_u0 = pi_hu[0] - 3.5
pi_x1 = 42.5; pi_x0 = pi_x1 - pi_l

R_f = 9.5; bump_out = 1.0; R_t = R_f + bump_out; zp = R_t
u_p = 13; d_p = 26
a_m = (a_min + a_max) / 2
bump_x = [-55, 55]
bump_d = 8; bump_h = 1.5; bump_rec = 0.5
lug_r = 8; m5_d = 5.4; nut5_af = 8.4; nut5_h = 5.6
pivot_x_in = 62; piv_pad = 2.2

# ---------------- pi, board, plugs ----------------
ins_d = 4.1
m3_d = 3.4; csk_d = 6.0; csk_h = (csk_d - m3_d) / 2
ad_w = 18; ad_h = 13; ad_l = 42; ad_col_l = 0.5

# ---------------- v7 foot plate ----------------
fp_w = 239; bx = fp_w / 2; zb = 2.5; fc_t = 2.2; z_fl = zb + fc_t
bar_w = 40; bar_t = 12; bar_l = 175; bar_n = 3
bar_lmax = 177.5; bar_wmax = 41.0; bar_tmax = 12.6; pk_slack = 0.2
cr_y = 0.8; cr_x = 1.6; cr_base = 2.0; cr_tip = 0.6
skin = 1.5; z_ceil = z_fl + 0.1 + bar_tmax + 0.1; zt = z_ceil + skin
fp_wall = 2.5; fr_t = 1.6; rib_t = 1.2
y_f0 = 10; beta = 40
pk_d = bar_wmax + pk_slack
row_y = [45, 45 + pk_d + 7.4, 45 + 2 * pk_d + 7.4 + rib_t]
pk_x = [-74.6, -74.6 + bar_lmax + 0.5]
y_cov = row_y[0] - 0.8; y_covz = 56
y_r = row_y[2] + pk_d + 9.8; box_y0 = y_f0
zoneL = [-bx + fp_wall, pk_x[0] - fr_t]; zoneR = [pk_x[1] + fr_t, bx - fp_wall]
kfv_hole = 18.1; kfv_key_w = 2.9; kfv_key_r = 9.6; kfv_flange = 20; kfv_clear = 28; kfv_reserve = 30
kfv_x = 20; kfv_z = 14.5
pod_x = 44.5; pod_y0 = 172; pod_wire = 10; pod_wall = 2.5
pod_yi = row_y[2] + pk_d + rib_t + pod_wire
y_rp = pod_yi + kfv_reserve + pod_wall; pod_zt = kfv_z + kfv_clear / 2 + 2.5
ws_x = [-9, 40.5]
ws_l = [-79.4, -63.5]; ws_r = [63, 82.0]; ws_yb = 43.5   # v7.9: Kerben Netzwerk (links) / Netzteil (rechts)
rex_l = [-91.2, -81.2]                                  # v7.9: Austritt hinten links
rex_x = [zoneR[0], zoneR[1]]; rex_h = 8
foot_d = 13; foot_h = 4; foot_rec = 1.5; foot_rec_d = 13.5
foot_xy = [[-106, 62], [106, 62], [-106, y_r - 10], [106, y_r - 10]]
cheek_x0 = 79.9; cheek_t = 8
cl_gap = 1.5
rail_ins_y = [row_y[0] + pk_d + 3.7, y_r - 6]
xs_w = 25; xs_t = 12; xs_l = 72; xs_wmax = 26.0; xs_lmax = 74.5
xs_px = [zoneL[0] + 0.6, zoneL[0] + 0.6 + 26.4]
xs_py = [99.1, 99.1 + 75.0]

# ---------------- USB-C plug (uc_mode "side") ----------------
uc_face = pi_u0 - 1
uc_cx = pi_x1 - 11.2; uc_dc = pi_d0 + pi_pcb + 1.6
uc_s_l = 15; uc_s_w = 12; uc_s_t = 8; uc_s_off = 7.5
uc_sc = uc_face - uc_s_off
uc_psu_l = 25; uc_psu_hw = 5.1; uc_psu_ht = 4   # v8.3: Netzteilstecker 25 (19 + 5 Knickschutz) x 10.2 x 8 (gemessen)
uc_ad = [uc_cx - uc_s_w / 2, uc_cx + uc_s_w / 2, uc_face - uc_s_l, uc_face, uc_dc - uc_s_t / 2, uc_dc + uc_s_t / 2]
uc_psu = ([uc_cx + uc_s_w / 2, uc_cx + uc_s_w / 2 + uc_psu_l, uc_sc - uc_psu_hw, uc_sc + uc_psu_hw, uc_dc - uc_psu_ht, uc_dc + uc_psu_ht] if uc_dir > 0
          else [uc_cx - uc_s_w / 2 - uc_psu_l, uc_cx - uc_s_w / 2, uc_sc - uc_psu_hw, uc_sc + uc_psu_hw, uc_dc - uc_psu_ht, uc_dc + uc_psu_ht])
uc_cab_x = uc_cx + uc_dir * (uc_s_w / 2 + uc_psu_l)
uc_cab_d = uc_dc
uc_cab_dia = 4.0
cab_x = [uc_cab_x, 13.5, 4]
cab_u = [uc_sc, 26.334, 29.5]
cab_d = [uc_cab_d, hd, hd]
cab_dia = [uc_cab_dia, 4.0, 5.0]

# ---------------- strut, rails ----------------
st_uh = 111; st_dh = 47.1; st_L = 80; st_t = 90; foot_pin_r = 3; st_rh = 3.9
hk_t = 3.0; hk_w = 7.0
fin_s0 = -1.5; fin_s1 = 2.0
sl_w = 3.6; sl_s0 = -1.8; sl_wall = 2.5
sl_ch = 0.6
rl_x0 = 45.3; rl_x1 = 52.3; rl_xc = 54.3
rl_y0 = rail_ins_y[0] - 3.5; rl_y1 = rail_ins_y[1] + 3.5
rl_ins_y = rail_ins_y; rl_ins_x = (rl_x0 + rl_x1) / 2
rl_seat = 0.5; rl_top_h = 5.5
rl_pk = 0.2

# ---------------- derived ----------------
def _s(a): return math.sin(math.radians(a))
def _c(a): return math.cos(math.radians(a))
def _t(a): return math.tan(math.radians(a))


def Yd(u, d, a=alpha): return (u - u_p) * _c(a) + (d - d_p) * _s(a)
def Zd(u, d, a=alpha): return zp + (u - u_p) * _s(a) - (d - d_p) * _c(a)


ztl = zt; rl_top = zt + rl_top_h; rl_bot = zt - rl_seat


def front_y(z): return box_y0 + max(0.0, z - zb) / _t(beta)


assert 2 * bx <= bed and y_r - y_f0 + 30 <= bed

fa = a_m
Fu = u_p - R_f * _s(fa); Fd = d_p + R_f * _c(fa)
tu = _c(fa); td = _s(fa)
fs = 4.7
H_prof = [[h_u0, d_pl], [Fu - fs * tu, Fd - fs * td], [Fu + fs * tu, Fd + fs * td], [14, hd], [h_top_rear, hd],
          [h_top_front, rim_d], [h_top_front, d_pl]]

zl_foot = zt + foot_pin_r
def st_hy(a): return Yd(st_uh, st_dh, a)
def st_hz(a): return Zd(st_uh, st_dh, a)
def st_fy(a): return st_hy(a) + math.sqrt(st_L * st_L - (zl_foot - st_hz(a)) ** 2)


st_a = [a_min + 5 * i for i in range(int((a_max - a_min) / 5) + 1)]   # 40, 45, ..., 65


def hk_Ay(a): return (st_fy(a) - st_hy(a)) / st_L
def hk_Az(a): return (zl_foot - st_hz(a)) / st_L
def hk_pt(a, t, s): return (st_fy(a) + t * hk_Ay(a) - s * hk_Az(a), zl_foot + t * hk_Az(a) + s * hk_Ay(a))
def hk_top_s(a, t): return (zt + rl_top_h - zl_foot - t * hk_Az(a)) / hk_Ay(a)


# ---------------- rueckwand details ----------------
cov_x0 = xg - glass_w / 2 + margin; cov_x1 = xg + glass_w / 2 - margin
cov_u0 = margin; cov_u1 = glass_h - margin
ear_t = 5
ug_u = 27.5; ug_d = 23; ug_x0 = -61; ug_x1 = ug_x0 + ad_l
ug_plug_l = 22; ug_plug_d = 6.5; ug_R = 15; ug_xv = ug_x1 + ug_plug_l + ug_R
ug_ucR = 10; ug_xu = ug_x0 - ad_col_l - ug_ucR
ug_clr = 0.2; ug_wl = 1.2; ug_sx = 0.8
ug_pu0 = ug_u - ad_h / 2 - ug_clr; ug_pu1 = ug_u + ad_h / 2 + ug_clr
ug_dx = 19.8
plug_d = 10
vx_af = 3.5; vx_web = 1.3; vx_p = vx_af + vx_web
ho_x = [-7, 25]; ho_u = [15.5, 36]
wx_o = -h_xl_up
win_eth = [48.6, 62.4, 15.1, 32.1]
win_usb = [69.5, 102.5, 14.25, 35.0]
win_ch = 1.0
hs_x = [wx_o - 4.4, wx_o - 2.4]
hatch_u = [48.3, 65.7]; hatch_d = [14.2, 38.0]; hatch_t = 2.0
rj_u = 55.5; rj_d = 23.6; rj_l = 21; rj_w = 11.7; rj_h = 14
lbl_pos = []   # v8.0 (Eigner): nur XP / XD bleiben graviert (vorher USB, AUDIO, 5V, GPIO)

# ---------------- foot plate details ----------------
R_c = 6; cham = 1
ins_len3 = 4; ins_d3 = 4.1
def y_in(z): return front_y(z) + fp_wall / _s(beta)
def row_end(k): return row_y[k] + pk_d
cr_xs = [pk_x[0] + 20 + i * 34 for i in range(5)]
cov_scr = [[-30, rail_ins_y[0]], [30, rail_ins_y[0]], [75, rail_ins_y[0]], [75, rail_ins_y[1]], [-112, 95],
           [-112, rail_ins_y[1]], [-95, rail_ins_y[0] + 0], [95, rail_ins_y[0]]]
pod_gate_y = row_y[2] + pk_d + rib_t + 3.4
# v8.0
tbk = [[47, 55, 35.6, 41.6, 13.0, 14.6], [-55.6, -47.6, 38.0, 43.0, 11.0, 13.0]]   # Binderbloecke: x0, x1, y0, y1, Unterkante, Tunnel unten
kb_gap = 0.2; kb_tg = 1.6; kb_tz = [13.5, zt + 1.5]                                   # KFV-Kapsel: Spiel, Fuehrungsrippe Dicke, z
pod_y_open = row_y[2] + pk_d + rib_t + 1                                               # Vorderkante des Kapselinnenraums (y 179.4)
ugh_u = [48.8, 52.8]; ugh_d = [16.7, 18.3]                                             # Haltenasen UGREEN-Kabel
skirt_z = 0.8
cheek_Rp = zp - 0.5
cheek_R = 6

# v8.1: KFV box screwed (2 x M3 x 12 from above): plate posts with inserts, box pads, engraving depth
scr_x = 35.5; scr_y = 182.7
scr_px = [31.5, 39.5]; scr_py = [179.0, 186.4]; scr_pz = 12.5
scr_ins_h = ins_len3 + 0.5
scr_cb_d = 6.2; scr_cb_h = 3.2
scr_yA = (scr_py[1] + pod_y_open - 0.5) / 2
scr_zA = zt + scr_py[1] - scr_yA
eng_d = 0.8
# v8.2: box floor (cover under the KFV box), 2 x M3 x 6 from below into bosses of the box
fl_x = pod_x - 3 - kb_gap; fl_xw = pod_x - 0.1; fl_y0 = pod_y0 - 0.2; fl_ys = y_r + 0.2; fl_y1 = y_rp - pod_wall - 0.2
fl_ny0 = y_rp - pod_wall - 3.2; fl_gx0 = -(pod_x + 0.8); fl_gy0 = pod_gate_y - 3.4; fl_gy1 = pod_gate_y + 3.4
fl_sx = 38; fl_sy = 195
fl_bx0 = 34.3; fl_bz = 11.5; fl_ins_h = ins_len3 + 0.6
fl_bpoly = [(fl_bx0, 191), (pod_x - 2.9, 191), (pod_x - 2.9, 198 + (pod_x - 2.9 - fl_bx0)), (fl_bx0, 198)]
# v8.1 test coupons (windows into the real parts, see enclosure.scad)
cc_x = [70.9, 93.9]; cc_y1 = 62; cc_blk = [61, 80]
kc_x = [28, 44.5]; kc_post_y = [173, 187.2]; kc_box_y = [171, 190]
fc_chk_y = [-11, 14]; fc_pk_x = [42.1, 57.5]; fc_pk_y = [82, 110]; fc_rail_len = 22

# ---------------- bracket ----------------
br_u = [104, 119]; br_w = 52; br_t = 3.5; br_x = 35; br_us = [108, 116]

# ---------------- print poses ----------------
st_th = math.degrees(math.atan2(-hk_Az(alpha), hk_Ay(alpha))) - math.degrees(math.asin((st_rh - foot_pin_r) / st_L))

# ---------------- materials (stability.py) ----------------
RHO_PLA = 1.24e-3     # g/mm3
FILL = 0.85           # effective fill factor used by stability.py

# engraving font (OpenSCAD: "Liberation Sans:style=Bold"); OpenSCAD text size s equals an OCCT font size s/0.72
FONT = "Liberation Sans"
FONT_SCALE = 1 / 0.72

# ---------------- v7.9: Netzteil-Eckausschnitt, Binderoesen (Rueckwand), Binderbuegel (Platte) ----------------
pw_xr = 77.5; pw_R = 15; pw_a = 5
