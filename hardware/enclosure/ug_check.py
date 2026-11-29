#!/usr/bin/env python3
"""UGREEN v5.2: Pfadlaengen und Biegeradien (D-System x, u, d), gleiche Zahlen wie enclosure.scad (ug_*). Aufruf: python3 ug_check.py"""
import math
ad_l, ad_col_l = 42, 0.5
ug_u, ug_d, ug_x0 = 27.5, 23.0, -61.0
ug_x1 = ug_x0 + ad_l; ug_plug_l, ug_R, ug_ucR = 26, 15, 10
ug_xv = ug_x1 + ug_plug_l + ug_R; ug_xu = ug_x0 - ad_col_l - ug_ucR; ug_dx = 19.8
rca = [(ug_x1, ug_u, ug_d), (ug_x1+ug_plug_l, ug_u, ug_d)] + [(ug_x1+ug_plug_l+ug_R*math.sin(math.radians(90*i/8)), ug_u-ug_R*(1-math.cos(math.radians(90*i/8))), ug_d+(ug_dx-ug_d)*i/8) for i in range(1, 9)] + [(ug_xv, 2, ug_dx)]
usb = [(ug_x0-ad_col_l, ug_u, ug_d)] + [(ug_x0-ad_col_l-ug_ucR*math.sin(math.radians(90*i/8)), ug_u+ug_ucR*(1-math.cos(math.radians(90*i/8))), ug_d) for i in range(1, 9)] + [(ug_xu, 50, ug_d-0.6), (-66, 62, ug_d-1.2), (-58, 70.5, ug_d-1.7), (-50.5, 73, 21.3)]
L = lambda P: sum(math.dist(P[i], P[i+1]) for i in range(len(P)-1))
def rmin(P):   # kleinster Kruemmungsradius ueber Dreierpunkte (nur Knoten mit Segmentlaenge >= 3)
    r = 1e9
    for a, b, c in zip(P, P[1:], P[2:]):
        ab, bc, ac = math.dist(a, b), math.dist(b, c), math.dist(a, c)
        s = (ab+bc+ac)/2; A = max(s*(s-ab)*(s-bc)*(s-ac), 0)**0.5
        if A > 1e-9 and min(ab, bc) >= 3: r = min(r, ab*bc*ac/(4*A))
    return r
print(f'Koerper x {ug_x0}..{ug_x1}, Kragen bis {ug_x0-ad_col_l}, Klinke bei x = {ug_x1}; senkrechte RCA-Linie x = {ug_xv}; USB-Linie x = {ug_xu}')
print(f'USB-Kabel Kragen -> Stecker: Weg {L(usb):.1f} mm (Kabel 70, Reserve {70-L(usb):.1f}); kleinster Radius {rmin(usb):.1f} mm (Forderung >= 10)')
print(f'Innenwand x = -73.5: Kabel (Radius 1.5) bei x = {ug_xu-1.5:.1f}, Abstand {ug_xu-1.5+73.5:.1f} mm')
print(f'RCA: Stecker {ug_plug_l} + Bogen R{ug_R}: Kabel Ø6 von x = {ug_xv-3} bis {ug_xv+3}')
usbc_x = 31.3; print(f'Abstand RCA-Kante zu USB-C-Kabel-Kante: {usbc_x-2.25-(ug_xv+3):.2f} mm (Forderung >= 3)')
