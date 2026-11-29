"""Cable data for the assembly: reads ../cable_paths.scad (written by ../cable_check.py, not edited here) and builds the
point lists of hk_model() / cab_D() / tubeD() of enclosure.scad.

cable_paths.scad tables (table system T unless noted):
  cab_span_tab[k] = [alpha, USB-C, audio, board]   free run from the cable window, per 2.5 degrees
  nc_tab[k]       network cable from the RJ45 plug end (v7.9: under the plate, exit rear left)
  pw_tab[k]       v7.9 power cable from the USB-C plug end (under the plate, exit rear right)
  ug_usb_tab      UGREEN USB cable inside the housing (D system: x, u, d)
  brd_xp_pts, brd_xd_pts   board cable pairs to the KFV 60 sockets
"""
import ast
import math
import os
import re

from b3d import params as P

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cable_paths.scad")


def load(path=PATH):
    src = open(path, encoding="utf-8").read()
    src = re.sub(r"//[^\n]*", "", src)
    out = {}
    for m in re.finditer(r"(\w+)\s*=\s*(\[.*?\]);", src, re.S):
        out[m.group(1)] = ast.literal_eval(m.group(2))
    return out


def _row(tab, a):
    return tab[max(0, min(len(tab) - 1, round((a - 40) / 2.5)))]


def PT(x, u, d, a=P.alpha):
    return (x, P.Yd(u, d, a), P.Zd(u, d, a))


def cab_D(i):
    """cable start inside the housing (D system), index 0 USB-C, 1 audio, 2 board"""
    if i == 0:
        return [(P.cab_x[0], P.cab_u[0], P.cab_d[0])]
    if i == 1:
        au_t = (0.0, -math.sin(math.radians(5)), math.cos(math.radians(5)))
        pts = []
        for k in range(9):
            f = math.radians(90 * k / 8)
            b = (P.ug_x1 + P.ug_plug_l, P.ug_u, P.ug_d)
            pts.append(tuple(b[j] + 10.5 * (math.sin(f) * (1, 0, 0)[j] + (1 - math.cos(f)) * au_t[j]) for j in range(3)))
        return pts + [(P.cab_x[1], P.cab_u[1], P.hd)]
    return [(1.25, 76, 29.4), (1.25, 72, 30.5), (P.cab_x[2], 46, 31.0), (P.cab_x[2], P.cab_u[2] + 3, 31.0),
            (P.cab_x[2], P.cab_u[2], 32.5), (P.cab_x[2], P.cab_u[2], P.hd)]


def table_paths(a=P.alpha, data=None):
    """{name: (points in T, diameter, rgb)} as hk_model(a) of enclosure.scad (show_uc_cable, net_cable = true)."""
    data = load() if data is None else data
    row = _row(data["cab_span_tab"], a)
    assert abs(row[0] - a) < 0.01, f"cable_paths.scad has no row for alpha {a}"
    cols = [(0.85, 0.1, 0.1), (0.2, 0.3, 0.9), (0.9, 0.8, 0.1)]
    names = ["cable_usb_c", "cable_audio", "cable_board"]
    out = {}
    for i in range(3):
        tail = _row(data["pw_tab"], a) if (i == 0 and P.uc_mode == "base") else row[1 + i]   # v7.9: Netzteil unter der Platte (pw_tab)
        pts = [PT(*p, a=a) for p in cab_D(i)] + [tuple(p) for p in tail]
        out[names[i]] = (pts, P.cab_dia[i], cols[i])
    out["cable_board_xp"] = ([tuple(p) for p in data["brd_xp_pts"]], 4.0, cols[2])
    out["cable_board_xd"] = ([tuple(p) for p in data["brd_xd_pts"]], 4.0, cols[2])
    if P.net_cable:
        out["cable_network"] = ([tuple(p) for p in _row(data["nc_tab"], a)], 3.0, (0.7, 0.3, 0.9))
    return out


def ug_usb_pts(data=None):
    data = load() if data is None else data
    return [tuple(p) for p in data["ug_usb_tab"]]
