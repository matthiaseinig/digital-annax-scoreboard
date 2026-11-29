#!/usr/bin/env python3
"""Strebenfuss v5.1 (Flossen in Schlitzschienen `strut_rail_l/r`): Nachweis im Schnitt y-z (shapely, exakte Polygone).
Spiegelt Parameter und Formeln aus enclosure.scad. Aufruf: python3 hook_check.py   (benoetigt shapely: pip install shapely)
Je Zahn 40..65: (1) Spiel Flosse/Schlitz (Wand, Boden), (2) Schlitzwaende senkrecht zur Strebenachse, (3) Stegdicke zu den Nachbarschlitzen,
(4) Loesen: Drehung um das Gelenk, Flosse kollisionsfrei bis ueber der Schienenoberkante, (5) Zug: Tragfaehigkeit."""
import math
from shapely.geometry import Polygon, box, Point
from shapely.affinity import rotate as sh_rotate
zp, u_p, d_p = 10.5, 13.0, 26.0
zt = 19.0                                   # v7: Oberkante der Fussplatte
st_uh, st_dh, st_L, foot_r = 111.0, 47.1, 80.0, 3.0   # v7: Strebe 80 lang
zl_foot = zt + foot_r                       # Fussmitte: der Fussrund r 3 liegt auf der Huellenoberseite
fin_s0, fin_s1, fin_t, fin_w = -1.5, 2.0, 3.0, 7.0      # Flosse: unten s = -1.5, oben s = +2.0, 3.0 dick (in a), 7 breit (in x)
sl_w, sl_s0, sl_wall = 3.6, -1.8, 2.5       # Schlitz 3.6 breit (Spiel 0.3 je Seite), Boden s = -1.8, Wandoberkante s = +2.5 (Wand laeuft bis zur Schienenoberkante weiter)
rail_top = zt + 5.5; rail_bot = zt - 0.5     # Schiene: Oberkante, Unterkante (v7: 0.5 in der Tasche der Platte)
rail_y0, rail_y1 = 86.4, 184.5                # v7
TEETH = (40, 45, 50, 55, 60, 65)
web_min = 2.4

def Yd(u, d, a): a = math.radians(a); return (u-u_p)*math.cos(a) + (d-d_p)*math.sin(a)
def Zd(u, d, a): a = math.radians(a); return zp + (u-u_p)*math.sin(a) - (d-d_p)*math.cos(a)
def hinge(a): return (Yd(st_uh, st_dh, a), Zd(st_uh, st_dh, a))
def foot(a): hy, hz = hinge(a); return (hy + math.sqrt(st_L**2 - (zl_foot-hz)**2), zl_foot)
def axis(a):
    (hy, hz), (fy, fz) = hinge(a), foot(a); return ((fy-hy)/st_L, (fz-hz)/st_L)
def theta(a): ay, az = axis(a); return math.degrees(math.atan2(-az, ay))
def T(a):
    F, A = foot(a), axis(a)
    return lambda t, s: (F[0] + t*A[0] - s*A[1], F[1] + t*A[1] + s*A[0])
def fin(a):
    f = T(a); return Polygon([f(-fin_t/2, fin_s0), f(fin_t/2, fin_s0), f(fin_t/2, fin_s1), f(-fin_t/2, fin_s1)])
def slot_raw(a, grow=0.0):
    f = T(a); h = sl_w/2 + grow
    return Polygon([f(-h, sl_s0-grow), f(h, sl_s0-grow), f(h, 40), f(-h, 40)])
RAIL = box(rail_y0, rail_bot, rail_y1, rail_top)
def slot(a): return slot_raw(a).intersection(RAIL)
def rail_solid():
    s = RAIL
    for a in TEETH: s = s.difference(slot_raw(a))
    return s

def analyse():
    res = {}; R = rail_solid(); rail_full = RAIL
    for i, a in enumerate(TEETH):
        f = fin(a); F, A = foot(a), axis(a); H = hinge(a)
        # Spiel: Flosse (3.0) gegen Schlitz (3.6) -> Abstand zur Schlitzwand, Boden = Abstand zum Material
        gap = f.distance(R)
        gap_wall = (sl_w - fin_t)/2; gap_floor = fin_s0 - sl_s0
        # Stegdicke zu den Nachbarn (kleinster Abstand der beiden Schlitzflaechen, beschnitten auf die Schiene)
        webs = []
        if i > 0: webs.append(slot(a).distance(slot(TEETH[i-1])))
        if i < len(TEETH)-1: webs.append(slot(a).distance(slot(TEETH[i+1])))
        # Randsteg zur Schienenkante
        edge = min(slot(a).bounds[0]-rail_y0, rail_y1-slot(a).bounds[2])
        # Loesen: Drehung um H, Flosse darf Schiene (Material) nicht schneiden, Ziel: Flosse ganz ueber der Oberkante oder aus dem Schlitz heraus
        worst = 1e9; free = None
        for k in range(0, 1500):
            ang = k*0.05
            pr = sh_rotate(f, ang, origin=H)
            d = pr.distance(R) if not pr.intersects(R) else -pr.intersection(R).area
            worst = min(worst, d if d <= 0 else d)
            if pr.intersects(R) and pr.intersection(R).area > 1e-6: raise SystemExit(f'Kollision beim Loesen Zahn {a} bei {ang:.2f} Grad')
            if pr.bounds[1] >= rail_top + 0.3 or not pr.intersects(rail_full.buffer(0.3)): free = ang; break
        pr = sh_rotate(f, free, origin=H)
        lift = pr.centroid.distance(f.centroid)
        # Zahnwechsel: Flosse gleitet ueber die Schienenoberkante (Boden der Flosse >= rail_top + 0.3 noetig)
        need = rail_top + 0.3 - min(p[1] for p in f.exterior.coords)
        res[a] = dict(theta=theta(a), F=F, H=H, gap_wall=gap_wall, gap_floor=gap_floor, web=min(webs), edge=edge, rel=free, lift=lift, need=need, dist_start=gap,
                      wall_deg=abs(math.degrees(math.atan2(*(0, 1)))))
    return res

def capacity(web=None):
    """Zugtragfaehigkeit (N), zwei Flossen (je Seite eine) teilen sich die Last, Faktor 1.2 fuer ungleiche Verteilung.
    Flosse biegt an der Wurzel (Hebel fin_w/2, Querschnitt s-Hoehe x fin_t, 25 MPa in der Schicht: Strebe liegt beim Druck flach, Schichten senkrecht zu b),
    Stegwand biegt am Schienenboden (Hebel 3 mm, Steg web x 7 breit, 30 MPa in der Schicht: Schiene liegt beim Druck mit der Kappe auf dem Bett, Schichten senkrecht zu x),
    Flaechenpressung 20 MPa auf fin_w x Flossenhoehe."""
    r = None if web is not None else analyse()
    web = web if web is not None else min(q['web'] for q in r.values())
    sh = fin_s1 - fin_s0
    F_fin = 25.0 * (sh*fin_t**2/6) / (fin_w/2)
    F_web = 30.0 * (fin_w*web**2/6) / 3.0
    F_bear = 20.0 * fin_w * sh
    per = min(F_fin, F_web, F_bear)
    return dict(fin=F_fin, web=F_web, bearing=F_bear, total=2*per/1.2)

def main():
    r = analyse()
    print(f'Rast-Nachweis v5.1 (Schlitzschiene, Flosse {fin_t} dick s {fin_s0}..{fin_s1}, Schlitz {sl_w} breit, Boden s {sl_s0}, Fussmitte z {zl_foot}, L {st_L})')
    print(' Zahn | Strebe | Spiel Wand | Spiel Boden | Steg zum Nachbarn | Randsteg | Loesen: Drehung / Hub am Fuss | Hub bis ueber Oberkante')
    for a in TEETH:
        q = r[a]
        print(f'{a:>5} | {q["theta"]:5.1f}  | {q["gap_wall"]:.2f}       | {q["gap_floor"]:.2f}        | {q["web"]:.2f}              | {q["edge"]:.2f}     | {q["rel"]:.2f} Grad / {q["lift"]:.1f} mm | {q["need"]:.1f} mm')
    c = capacity(); print(f'Tragfaehigkeit Zug (2 Flossen, Faktor 1.2): Flosse {c["fin"]:.0f} N, Steg {c["web"]:.0f} N, Pressung {c["bearing"]:.0f} N -> {c["total"]:.0f} N')
    wmin = min(q['web'] for q in r.values())
    assert wmin >= web_min, f'Steg zwischen Nachbarschlitzen {wmin:.2f} < {web_min}'
    assert min(q['edge'] for q in r.values()) >= 3.0, 'Randsteg zu schmal'

if __name__ == '__main__':
    main()
