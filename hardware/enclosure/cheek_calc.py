#!/usr/bin/env python3
"""v8.1 Handrechnung der Wange (Pivot-Lager) unter 10 N am oberen Glasrand, PLA und PETG. Statisch, 2D (Schnitt y-z), Zahlen siehe README v8.1.
Kraefte: Eigengewicht der Displaygruppe, 10 N am oberen Glasrand in vier Richtungen (wie stability.py), Strebenkraft aus dem Momentengleichgewicht um die
Drehachse; Pivot-Reaktion = -(Last + Gewicht + Strebenkraft); je Wange die Haelfte mal 1.5 (ungleiche Verteilung, wie Faktor 1.2 beim Haken, hier mehr).
Wangenmasse (Schnitt x = 85, aus b3d/out/stl/foot_plate.stl): Ligament ueber der Bohrung z 13.2..19.0 (5.8), unter der Bohrung z 2.5..7.8 (5.3), Wurzel an der
Vorderflaeche bei y 19.5: z 7.2..19 (11.8), Bohrung Ø5.4 bei y 0, z 10.5; Wangendicke an der Bohrung 8 (x 79.9..87.9) plus 3 Randwulst, gerechnet mit 8.
Aufruf: python3 cheek_calc.py   (braucht numpy; liest stl/asm_pose ueber stability.py)"""
import math
import sys

import numpy as np

import stability as S

zp = S.zp
F_TOP = 10.0
T_ARM, B = 8.0, 8.0            # Dicke der Wange (Rechnung), Bohrung Ø5.4 (Bolzen Ø5)
D_HOLE, D_BOLT = 5.4, 5.0
H_UP, H_LOW, H_ROOT, L_ARM = 5.8, 5.3, 11.8, 19.5
SHARE = 0.5 * 1.5               # je Wange: Haelfte der Pivot-Reaktion, mal 1.5 fuer ungleiche Verteilung
E_PLA, E_PETG = 2500.0, 1800.0  # MPa, gedruckt (Annahme)
# zulaessige Spannungen (Annahmen, halbe Festigkeit eines Druckteils mit 4 Wandlinien, durch die Probedrucke zu belegen): in der Lage / quer zu den Lagen (Z) / Schub quer zu den Lagen
ALLOW = {'PLA': dict(inplane=25.0, z=10.0, shear_z=8.0, E=E_PLA), 'PETG': dict(inplane=20.0, z=12.0, shear_z=9.0, E=E_PETG)}


def pivot_loads(F=F_TOP):
    out = []
    for a in (40, 45, 50, 55, 60, 65):
        disp, _ = S.bodies(a, [])
        Wm = sum(mm for _, mm, _ in disp) * S.g
        cg = np.array([sum(mm * p[0] for _, mm, p in disp), sum(mm * p[1] for _, mm, p in disp)]) / sum(mm for _, mm, _ in disp)
        T = np.array([S.Yd(S.glass_h, 0, a), S.Zd(S.glass_h, 0, a)])
        nx, nz = -math.sin(math.radians(a)), math.cos(math.radians(a))
        hy, hz = S.Yd(S.st_uh, S.st_dh, a), S.Zd(S.st_uh, S.st_dh, a)
        fy = hy + math.sqrt(S.st_L ** 2 - (S.zl_foot - hz) ** 2)
        H = np.array([hy, hz]); e = (np.array([fy, S.zl_foot]) - H) / np.linalg.norm(np.array([fy, S.zl_foot]) - H)
        P0 = np.array([0.0, zp])
        cr = lambda r, v: r[0] * v[1] - r[1] * v[0]
        for nm, u in (('Druck auf Glas', (-nx, -nz)), ('Zug am Glas', (nx, nz)), ('10 N nach unten', (0, -1)), ('10 N nach oben', (0, 1))):
            f = F * np.array(u); w = np.array([0, -Wm])
            s = -(cr(T - P0, f) + cr(cg - P0, w)) / cr(H - P0, e)
            R = -(f + w + s * e)                    # Kraft des Pivots auf das Display
            out.append((a, nm, s, float(np.linalg.norm(R)), -R))   # -R: Kraft auf die Wangen (zusammen)
    return out, Wm


def main():
    loads, Wm = pivot_loads()
    worst = max(loads, key=lambda t: t[3])
    a, nm, s, Rt, Fc = worst
    Rc = Rt * SHARE
    print(f'Gewicht Displaygruppe {Wm:.2f} N. Pivot-Reaktion beider Wangen zusammen, 10 N am Glasrand, alle Winkel und Richtungen: groesster Wert {Rt:.1f} N ({nm}, {a} Grad, Strebenkraft {s:.1f} N, Kraft auf die Wangen y {Fc[0]:.1f} z {Fc[1]:.1f} N)')
    print('  je Winkel (groesste ueber vier Richtungen): ' + ', '.join(f'{x} Grad {max(t[3] for t in loads if t[0] == x):.1f} N' for x in (40, 45, 50, 55, 60, 65)))
    print(f'  je Wange: nominell {Rt / 2:.1f} N, mit Faktor 1.5 (ungleiche Verteilung) {Rc:.1f} N = Pruefwert am Probedruck')
    print(f'  Handling: ganzes Geraet (Basis 3.4 kg) am Display angehoben: {3.4 * 9.81:.0f} N, je Wange {3.4 * 9.81 / 2:.1f} N (nur zur Einordnung)')
    print()
    for mat, al in ALLOW.items():
        print(f'--- {mat}: zulaessig in der Lage {al["inplane"]:.0f} MPa, quer zu den Lagen {al["z"]:.0f} MPa, Schub quer {al["shear_z"]:.0f} MPa, E {al["E"]:.0f} MPa')
        rows = []
        # 1 Pressung Bolzen / Bohrung
        sb = Rc / (D_BOLT * T_ARM); rows.append(('Lochleibung Ø5 x 8 (zulaessig 2 x in der Lage)', sb, al['inplane'] * 2, 'MPa'))
        # 2 Ligament ueber der Bohrung: Schub (Ausreissen, 2 Schnittflaechen quer zu den Lagen) und Biegung (Balken, Spannweite Bohrung + 2 h)
        for nmx, h in (('ueber der Bohrung', H_UP), ('unter der Bohrung', H_LOW)):
            tau = Rc / (2 * h * T_ARM)
            span = D_HOLE + 2 * h; M = Rc * span / 4; W = T_ARM * h * h / 6; sg = M / W
            rows.append((f'Ligament {nmx} (h {h}): Schub quer zu den Lagen', tau, al['shear_z'], 'MPa'))
            rows.append((f'Ligament {nmx}: Biegung in der Lage (M {M:.0f} Nmm, W {W:.1f} mm3)', sg, al['inplane'], 'MPa'))
        # 3 Wurzel an der Vorderflaeche (Kragarm L 19.5): Biegung, Schub
        M = Rc * L_ARM; W = T_ARM * H_ROOT ** 2 / 6
        rows.append((f'Wurzel Kragarm L {L_ARM}: Biegung in der Lage (M {M:.0f} Nmm, W {W:.0f} mm3)', M / W, al['inplane'], 'MPa'))
        rows.append(('Wurzel: Schub 1.5 V / A (A 8 x 11.8)', 1.5 * Rc / (T_ARM * H_ROOT), al['shear_z'], 'MPa'))
        # 4 Deckenhaut als Zugband (Kraftpaar M / 16.5, Haut 1.5 x 11)
        T_ = M / 16.5; rows.append((f'Deckenhaut 1.5 x 11 als Zugband (Kraftpaar {T_:.1f} N)', T_ / (1.5 * 11), al['inplane'], 'MPa'))
        # 5 Durchbiegung an der Bohrung (Kragarm, Wurzel starr, Untergrenze)
        I = T_ARM * H_ROOT ** 3 / 12; dl = Rc * L_ARM ** 3 / (3 * al['E'] * I)
        for r, v, lim, u in rows:
            print(f'  {r:78s} {v:6.2f} {u}  zulaessig {lim:5.1f}  Sicherheit {lim / v:6.1f}')
        print(f'  Durchbiegung an der Bohrung (Kragarm, Wurzel starr): {dl:.3f} mm')
    print()
    print(f'Probedruck cheek_coupon: Pruefwert je Wange {Rc:.1f} N (nominell {Rt / 2:.1f} N). Vorschlag: 2.5 kg = {2.5 * 9.81:.1f} N (2 x Pruefwert) 60 s halten, dann 5 kg = {5 * 9.81:.1f} N (4 x Pruefwert) 60 s.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
