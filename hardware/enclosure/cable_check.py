#!/usr/bin/env python3
"""Kabelweg v7 (Fussplatte): alle Kabel verlassen das Pi-Gehaeuse durch das Kabelfenster hinten unten (d = 36.3, hinter der
Drehachsenebene), fallen im Spalt Gehaeuse/Platte durch die Kerbe der Plattenvorderflaeche in die Frontbucht (unten offen,
z ab 0), laufen dort quer zu den Seitenzonen und in den Zonen nach hinten:
  rechts: USB-C (5V) und Audio bis zu den Austritten in der Hinterwand;
  links : Kabel der Platine (XP/XD) zu den Kupplungen.
v7.5: USB-C-Adapter ueber die schmale Seite (Stecker 25 gerade nach +x durch die Kerbe der rechten Wand), Kabel (Ø6, R 30) hinter dem Display ueber die Wange und seitlich neben der Platte auf den Tisch; Varianten plug90 und wide (Huellkurve) zum Vergleich.
Jeder Weg ist ein 3D-Polygonzug mit Rundungen R (je Kabel, kleinster Biegeradius per Konstruktion), je Winkel 40..65.
Prueft: Biegeradius, Freiraum zu Tisch/Boden/Decke/Vorderwand, Abstand der Kabel untereinander, Laengenspanne (Schlupf).
v7.7: optionales Netzwerkkabel (UniFi-Patchkabel Ø3, RJ45-Stecker 11.7 x 14 x 30 samt Knickschutz): vom Pi-RJ45 gerade nach -x durch Fenster A, hinter dem Display ueber die linke Wange und das Plattendach, ab x -124 45-Grad-S-Bogen R 15 neben der Plattenkante auf den Tisch (gespiegelt zum USB-C-Weg, Pruefung nc_bad).
v7.9: Netzteil (Ø3.8) und Netzwerk (Ø3) unter der Platte, Austritt hinten rechts / links (Abschnitt v7.9 unten, Tabellen pw_tab, nc_tab); der seitliche
Netzwerkweg v7.7 (nc_corners) und der seitliche USB-C-Weg v7.5 (usb_corners, 'side') bleiben nur als Vergleich im Code.
Schreibt cable_paths.scad (Tabellen fuer enclosure.scad; enclosure.scad prueft per assert die Austrittspunkte).
Aufruf: python3 cable_check.py"""
import math, os
zp, u_p, d_p, hd = 10.5, 13.0, 26.0, 36.3
ALPHAS = [40 + 2.5*i for i in range(11)]
R_FIL = 10.5                                   # Biegeradius (Forderung >= 10)
# ---- Fussplatte (wie enclosure.scad) ----
ZB, Z_FL, Z_CEIL, ZT = 2.5, 4.7, 17.5, 19.0    # Unterkante, Boden (Deckel oben), Deckenunterseite, Oberkante
Y_F0, BETA, WALL = 10.0, 40.0, 2.5
Y_COVER = 44.2; Y_COVER_Z = 56.0                                  # ab hier Deckel (Boden z 4.7); davor Frontbucht unten offen (Tisch z 0)
NOTCH_X, NOTCH_Z1 = (-9.0, 40.5), 19.0         # Kerbe in der Vorderflaeche
ZONE_R, ZONE_L = (105.0, 117.0), (-117.0, -76.2)
PK_X = (-74.6, 103.4)                            # Stahltaschen x
STEEL_Y1 = 178.4                                # Ende Reihe 3 mit Rippe
ROW_Y0 = 45.0                                   # erste Tasche vorn; die Rahmenwaende links/rechts beginnen erst hier (Ecken frei fuer die Kabelboegen)
Y_R = 187.0
def front_y(z): return Y_F0 + (z-ZB)/math.tan(math.radians(BETA))
def inner_y(z): return front_y(z) + WALL/math.sin(math.radians(BETA))
def T(u, d, a):
    a = math.radians(a); return ((u-u_p)*math.cos(a)+(d-d_p)*math.sin(a), zp+(u-u_p)*math.sin(a)-(d-d_p)*math.cos(a))
# ---- v7.5 USB-C-Bauformen (wie enclosure.scad uc_*): Austritt des Kabels (x, u), Achse in d ----
PI_X1, PI_U0, PI_D0, PI_PCB = 42.5, 45.5, 15.8, 1.6
UC_FACE = PI_U0 - 1; UC_CX = PI_X1 - 11.2; UC_DC = PI_D0 + PI_PCB + 1.6
UC = {'side':  dict(x=UC_CX + 6 + 25, u=UC_FACE - 7.5, d=UC_DC, dia=6.0, R=30.0),     # Adapter ueber die schmale Seite, Netzteilstecker 25 gerade nach +x
      'plug90': dict(x=UC_CX + 6,      u=UC_FACE - 9.0, d=UC_DC, dia=4.5, R=25.0),    # Kabel mit angewinkeltem Stecker 12 x 7 x 18, Kabel Ø4.5 tritt bei x +6 aus
      'wide':  dict(x=UC_CX,          u=UC_FACE - 7.0, d=PI_D0 + PI_PCB + 0.2 + 14 + 25, dia=6.0, R=30.0)}   # v7.4: Adapter ueber die breite Flaeche, Kabel zeigt senkrecht zur Platine
X_OUT, Z_TAB, BX_SIDE = 124.0, 4.2, 119.5      # Kabel verlaesst die Platte seitlich: R-Bogen ab x 124 nach unten auf den Tisch (Mitte z 4.2)
# ---- v7.7 Netzwerkkabel (wie enclosure.scad rj_*, nc_*): Steckerende x pi_x0 - 30, u 55.5, d 23.6, Kabel Ø3, R >= 15 ----
PI_L = 85.0
NC = dict(x=PI_X1 - PI_L - 30.0, u=55.5, d=23.6, dia=3.0, R=15.0, z_tab=2.7)     # z_tab: Mitte auf dem Tisch (1.2 ueber dem aufliegenden Kabel, Regel z >= r + 1)
RJ_BOX = (PI_X1 - PI_L - 30.0, PI_X1 - PI_L, 55.5 - 5.85, 55.5 + 5.85, 23.6 - 7.0, 23.6 + 7.0)   # Stecker (x0, x1, u0, u1, d0, d1)
STICK_U, STICK_D = [90.0, 90.0, 73.0], [21.25, 28.95, 28.95]                       # Sticks im Fenster B (50 lang), Stapel hinten unten/oben, vorn oben
XS_X, XS_Y = (-116.4, -90.0), (99.1, 174.1)                                        # Tasche Zusatzstahl links (Rahmen 1.6)
def nc_corners(a):
    y0, z0 = T(NC['u'], NC['d'], a); drop = z0 - NC['z_tab']
    return [(NC['x'], y0, z0), (-X_OUT, y0, z0), (-(X_OUT + drop), y0, NC['z_tab']), (-(X_OUT + drop + 40.0), y0, NC['z_tab'])]
def nc_poly(a): return fillet(nc_corners(a), NC['R'])
def to_D(p, a):
    ar = math.radians(a); x, y, z = p
    return (x, u_p + y*math.cos(ar) + (z-zp)*math.sin(ar), d_p + y*math.sin(ar) - (z-zp)*math.cos(ar))
def box_dist(p, b):
    return math.sqrt(sum(max(lo - c, 0, c - hi)**2 for c, lo, hi in zip(p, b[0::2], b[1::2])))
def nc_bad(P, a):
    """Freiraum des Netzwerkkabels (Ø3): Tisch, Platte/Wange (Dach z 19), Anzeige und Rueckwand-Rand (d < 17), Strebe/Schienen, Stahl (Taschen und Zusatzstahl), Stecker-Quader RJ45 und Sticks, UGREEN-USB-Kabel."""
    r = NC['dia']/2; bad = []; ug = ug_usb_tab()
    for p in seg_pts(P, 0.5):
        x, y, z = p; ax = abs(x)
        if z < r + 1.0: bad.append(('Tisch', p))
        if 76 <= ax <= BX_SIDE + r and z - r < ZT + 1.0 and z > 6: bad.append(('Platte', p))
        if ax <= 54.3 + r + 1.0 and y > 80 and z - r < 50: bad.append(('Strebe', p))
        pu, pd = to_D(p, a)[1:]
        if 76 <= ax <= 124 and pd - r < rim_d + 1.0 and pu > -5: bad.append(('Anzeige/Rand', p))
        if z - r < Z_CEIL and box_dist((x, y), (PK_X[0]-r, PK_X[1]+r, ROW_Y0-r, STEEL_Y1+r)) == 0: bad.append(('Stahl', p))
        if z - r < Z_CEIL and box_dist((x, y), (XS_X[0]-r, XS_X[1]+r, XS_Y[0]-r, XS_Y[1]+r)) == 0: bad.append(('Stahl links', p))
        D = to_D(p, a)
        for su, sd in zip(STICK_U, STICK_D):
            if box_dist(D, (-42.5-50, -42.5, su-10.5, su+10.5, sd-5, sd+5)) < r + 1.0: bad.append(('Stick', p))
        for q in ug:
            if math.dist(D, (q[0], q[1], q[2])) < r + 1.5 + 0.5: bad.append(('UGREEN', p)); break
    return bad
rim_d = 16.0
# ---- Kabel: Austritt (x, u, Neigung), Durchmesser, Querlauf (y, z), Spur ----
# Reihenfolge je Seite: das aeussere Kabel biegt zuerst ab (kleineres y), das zweite laeuft dahinter oder darueber
CAB = {
  'usbc':  dict(x=UC['side']['x'], u=UC['side']['u'], d=UC_DC, tilt=0.0, dia=6.0, R=30.0, side=+1, yq=0, zq=0, lane=0, end='side'),
  'audio': dict(x=13.5, u=26.334, d=hd, tilt=-5.0, dia=4.0, R=10.5, a=7.5, side=+1, yq=38.6, zq=9.5, lane=108.5, end='rear'),
  'board': dict(x=4.0,  u=29.5,   d=hd, tilt=0.0,  dia=5.0, R=10.5, side=-1, yq=40.5, zq=8.0, lane=-80.0, end='split'),   # v7.9: Spur -82 -> -80 (Platz fuer das Netzwerkkabel bei -86.2)
}
POD_Y, SPLIT_X = 181.8, -8.0                   # Querlauf hinter Reihe 3 (Rippe bis 178.4, Wand ab 184.5), Teilung vor den Buchsen
KFV_X, KFV_Z, KFV_Y0 = 20.0, 14.5, 188.4      # Buchsenmitten, Loetseite der KFV 60
SPLIT_Y = 68.0                                  # Platinenkabel teilt sich in XP / XD
LANE_XP, LANE_XD, CPL_Y0 = -106.4, -82.7, 104.0
def v_add(a, b, s=1.0): return tuple(x+s*y for x, y in zip(a, b))
def v_sub(a, b): return tuple(x-y for x, y in zip(a, b))
def v_len(a): return math.sqrt(sum(x*x for x in a))
def v_unit(a): l = v_len(a); return tuple(x/l for x in a)
def fillet(P, R, step=0.8):
    """Polygonzug mit Kreisrundungen R an den inneren Ecken. Liefert dichte Punkte; prueft, dass die Tangentenlaengen passen."""
    out = [P[0]]; prev_t = 0.0
    for i in range(1, len(P)-1):
        a, b, c = P[i-1], P[i], P[i+1]
        u1, u2 = v_unit(v_sub(b, a)), v_unit(v_sub(c, b))
        cosang = max(-1, min(1, sum(x*y for x, y in zip(u1, u2)))); th = math.acos(cosang)
        if th < 1e-4: out.append(b); prev_t = 0; continue
        t = R*math.tan(th/2)
        assert t + prev_t <= v_len(v_sub(b, a)) + 1e-6, f'Rundung passt nicht (Segment {i}: {t+prev_t:.1f} > {v_len(v_sub(b, a)):.1f})'
        assert t <= v_len(v_sub(c, b)) + 1e-6, f'Rundung passt nicht nach Ecke {i}'
        p1, p2 = v_add(b, u1, -t), v_add(b, u2, t)
        bis = v_unit(v_sub(u2, u1)); cen = v_add(b, bis, R/math.cos(th/2))
        r1, r2 = v_sub(p1, cen), v_sub(p2, cen)
        n = max(2, math.ceil(R*th/step))
        out.append(p1)
        for k in range(1, n):   # slerp zwischen r1 und r2
            s = k/n; w1, w2 = math.sin((1-s)*th)/math.sin(th), math.sin(s*th)/math.sin(th)
            out.append(tuple(cen[j] + w1*r1[j] + w2*r2[j] for j in range(3)))
        out.append(p2); prev_t = t
    out.append(P[-1]); return out
def plen(P): return sum(v_len(v_sub(P[i+1], P[i])) for i in range(len(P)-1))
def rmin(P):
    r = 1e9
    for a, b, c in zip(P, P[1:], P[2:]):
        ab, bc, ac = v_len(v_sub(b, a)), v_len(v_sub(c, b)), v_len(v_sub(c, a)); s = (ab+bc+ac)/2
        A = max(s*(s-ab)*(s-bc)*(s-ac), 0)**0.5
        if A > 1e-9: r = min(r, ab*bc*ac/(4*A))
    return r
def corners(k, a):
    c = CAB[k]; y0, z0 = T(c['u'], c['d'], a); th = math.radians(a-90+c['tilt'])
    n = (0.0, math.cos(th), math.sin(th)); X0 = (c['x'], y0, z0)
    A = v_add(X0, n, c.get('a', 5.0))                                           # gerade aus dem Fenster (Stecker/Knickschutz)
    s = c['side']; xq_end = c['lane']
    zl = (Z_FL if True else 0) + c['dia']/2 + 0.3                   # in der Zone auf dem Deckel
    P = [X0, A, (c['x'], c['yq'], c['zq']), (xq_end, c['yq'], c['zq'])]
    if c['end'] == 'side': return usb_corners('side', a)
    if c['end'] == 'free':   # USB-C v7.4: Hüllkurve des Kabels hinter dem 25er Stecker: 35 gerade, R 30 zur Seite (x+), 70 weiter; KEIN Weg zur Austrittszone, siehe README/Bericht
        M = v_add(X0, n, 35.0)
        return [X0, M, (M[0]+70.0, M[1], M[2])]
    if c['end'] == 'rear':
        P += [(xq_end, 50.0, zl), (xq_end, Y_R + 12, zl)]
    else:   # Platinenkabel (4 Adern) zur KFV-Kapsel: Zone links bis hinter Reihe 3, dann quer (unter dem kurzen Schienenboss) zur Teilung
        P += [(xq_end, POD_Y, zl), (SPLIT_X, POD_Y, zl)]
    return P
def usb_corners(mode, a):
    """USB-C-Weg: Stecker/Adapter-Ende, gerade nach +x durch die Kerbe der rechten Wand, hinter dem Display ueber Wange und Platte,
    ab x 124 (hinter der Plattenkante 119.5) 45-Grad-S-Bogen auf den Tisch, 40 gerade. 'wide': nur die Huellkurve des senkrechten Kabels (kein Weg)."""
    c = UC[mode]; y0, z0 = T(c['u'], c['d'], a)
    if mode == 'wide':
        th = math.radians(a-90); n = (0.0, math.cos(th), math.sin(th)); X0 = (c['x'], y0, z0); M = v_add(X0, n, 35.0)
        return [X0, M, (M[0]+70.0, M[1], M[2])]
    drop = z0 - Z_TAB
    return [(c['x'], y0, z0), (X_OUT, y0, z0), (X_OUT + drop, y0, Z_TAB), (X_OUT + drop + 40.0, y0, Z_TAB)]
def usb_poly(mode, a): return fillet(usb_corners(mode, a), UC[mode]['R'])
def side_bad(P, r, a):
    """Freiraum des seitlichen Wegs: Tisch, Platte/Wange (Dach z 19, Wange bis x 90.9), Anzeige (Modul hinter d 11)."""
    bad = []
    for p in seg_pts(P, 0.5):
        x, y, z = p
        if z < r + 1.0: bad.append(('Tisch', p))
        if 76 <= x <= BX_SIDE + r and z - r < ZT + 1.0 and z > 6: bad.append(('Platte', p))
        ar = math.radians(a); u = u_p + y*math.cos(ar) + (z-zp)*math.sin(ar); d = d_p + y*math.sin(ar) - (z-zp)*math.cos(ar)
        if 76 <= x <= 118 and d - r < 11.0 + 1.0 and u > -5: bad.append(('Anzeige', p))
    return bad
def path(k, a): return fillet(corners(k, a), CAB[k]['R'])
def ug_usb_tab():
    """UGREEN-USB-Kabel (Ø3, D-System): Kabelabgang (x -61.5, u 27.5, d 23), Viertelkreis R10 nach +u auf Linie x -71.5, dabei weich nach d 14.2 (Rinne in der Deckplatte, vor dem RJ45-Weg d 16.6..), dann schraeg zum Stecker (x -50.5, u 73, d 21.3)."""
    xc, u0, dc0, dc1, R = -61.5, 27.5, 23.0, 15.0, 10.0
    arc = [(xc - R*math.sin(math.radians(90*i/10)), u0 + R*(1-math.cos(math.radians(90*i/10)))) for i in range(1, 11)]
    line = [(-71.5, u0 + R + k*2.0) for k in range(1, 8)]                  # u 39.5 .. 51.5
    R2, uc2 = 21.0, 52.0                                                    # Plan-Viertelkreis R 21 um (-50.5, 52) zum Stecker (x -50.5, u 73)
    arc2 = [(-50.5 - R2*math.cos(math.radians(9*i)), uc2 + R2*math.sin(math.radians(9*i))) for i in range(1, 11)]
    pl = [(xc, u0)] + arc + line + arc2; L = [0.0]
    for p, q in zip(pl, pl[1:]): L.append(L[-1] + math.hypot(q[0]-p[0], q[1]-p[1]))
    s0, s1 = 0.0, 15.7 + 12.5                                         # Abstieg nach d 14.2 bis u etwa 48; d bleibt bis u 61.5 (RJ45 d 16.6..), steigt dann zum Stecker (d 21.3)
    sA = L[len(arc) + len(line) + 3]                                       # Beginn des Anstiegs auf dem Bogen 2 (u 61.5 bei 27 Grad)
    sB = L[-1]
    def sm(s_, a_, b_): t = min(1.0, max(0.0, (s_-a_)/(b_-a_))); return t*t*t*(10 - 15*t + 6*t*t)
    pts = [(p[0], p[1], dc0 + (dc1-dc0)*sm(s_, s0, s1) + (21.3-dc1)*sm(s_, sA, sB)) for p, s_ in zip(pl, L)]
    return pts
def branches():
    z = Z_FL + CAB['board']['dia']/2 + 0.3   # Aderpaare (Ø3) von der Teilung zu den Loetkelchen, Rundung R 4
    xp = fillet([(SPLIT_X, POD_Y, z), (-15, POD_Y, z), (-KFV_X, 183.0, KFV_Z), (-KFV_X, KFV_Y0, KFV_Z)], 4.0, 0.4)
    xd = fillet([(SPLIT_X, POD_Y, z), (13, POD_Y, z), (KFV_X, 183.0, KFV_Z), (KFV_X, KFV_Y0, KFV_Z)], 4.0, 0.4)
    return xp, xd
def seg_pts(P, step=0.5):
    out = []
    for a, b in zip(P, P[1:]):
        n = max(1, math.ceil(v_len(v_sub(b, a))/step)); out += [v_add(a, v_sub(b, a), i/n) for i in range(n)]
    return out + [P[-1]]
def clearance_ok(k, P):
    r = CAB[k]['dia']/2; bad = []
    for p in seg_pts(P, 0.5):
        x, y, z = p
        if z < r + 1.0: bad.append(('Tisch', p))
        ycov = Y_COVER_Z if (x > ZONE_R[0]-r or x < ZONE_L[1]+r) else Y_COVER
        if y >= ycov - r and z < Z_FL + r - 0.05: bad.append(('Deckel', p))
        inside = y > inner_y(min(z+r, ZT)) - r
        in_notch = NOTCH_X[0] + r <= x <= NOTCH_X[1] - r
        if y > front_y(z) - r and not inside and not in_notch: bad.append(('Vorderwand', p))
        if NOTCH_Z1 < ZT and in_notch and front_y(z) - r < y < inner_y(z) + r and z + r > NOTCH_Z1: bad.append(('Kerbe oben', p))
        if False: pass
        elif inside and z + r > Z_CEIL and not (in_notch and y < inner_y(ZT) + 1): bad.append(('Decke', p))
        dmin = min(math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)) for x0, x1, y0, y1 in ((PK_X[0]+6, PK_X[1]-6, Y_COVER, STEEL_Y1), (PK_X[0]+0.2, PK_X[1]-0.2, ROW_Y0+0.2, STEEL_Y1-1.4), (PK_X[0]-1.6, PK_X[0], ROW_Y0+5, STEEL_Y1-3.8), (PK_X[1], PK_X[1]+1.6, ROW_Y0+5, STEEL_Y1-3.8), (-117.0, XS_X[1]+1.6, XS_Y[0]-1.6, XS_Y[1]+1.6)))
        if z - r < Z_CEIL and dmin < r: bad.append(('Stahlzone', p))   # Abstand zum Rahmen der Stahlzone (Rechteck ab Y_COVER) im Grundriss
        for x0, x1, y0, y1, z0 in TIE_BLOCKS:   # v8.0 Binderbloecke: Kabel muss 0.3 Luft haben (Binder liegt dazwischen nicht, er geht durch den Tunnel)
            if math.sqrt(max(x0 - x, 0, x - x1)**2 + max(y0 - y, 0, y - y1)**2 + max(z0 - z, 0)**2) < r + 0.3: bad.append(('Binderblock', p))
    return bad
def mindist(P, Q):
    Q2 = seg_pts(Q, 1.0); best = 1e9
    for p in seg_pts(P, 1.0):
        for q in Q2:
            d = (p[0]-q[0])**2+(p[1]-q[1])**2+(p[2]-q[2])**2
            if d < best: best = d
    return best**0.5

# =====================================================================================================================
# v7.9 (Eigner 2026-11-22): Netzteil- und Netzwerkkabel laufen wie das Audiokabel UNTER der Platte und hinten heraus,
# Netzwerk links, Netzteil rechts. Je Kabel: ein am Gehaeuse festes Stueck (D-System, Ecken mit Radius), ein Binder am Gehaeuse,
# ein freies Stueck (Schlaufe, nimmt die Neigung 40..65 auf) durch eine eigene Kerbe der Plattenvorderflaeche in die Frontbucht,
# ein Binder an einem Pfosten in der Bucht, dann in der Seitenzone auf dem Deckel nach hinten zum Austritt.
#  Netzwerk (UniFi Ø3): Steckerkoerper 21 starr (11.7 x 14), Knickschutz biegt direkt dahinter um 90 Grad (Mittellinie R 6, Bogen 9.4),
#    Richtung nach hinten (+d, 12 Grad nach -u geneigt); danach R >= 15 um die Schulter des unteren Bandes nach unten (-u) hinter
#    der Rueckwand, Binderoese bei u 38.5..44.5, frei durch die linke Kerbe (x -79.4..-63.5), in der Bucht nach links (x -101.5),
#    S-Bogen auf die Spur x -86.2 (zwischen Zusatzstahl und Platinenkabel), Austritt hinten links.
#  Netzteil (Ø4.0, gerader Stecker 25 x 10.2 x 8, 90-Grad-Adapter ueber die schmale Seite, Buchse nach rechts wie v7.5): Stecker bis
#    x 62.3 im Gehaeuse, R 15 nach hinten (+d), durch den Eckausschnitt hinten rechts (x 72..76), Binderoese daneben, frei durch die
#    rechte Kerbe (x 63..82.0), schraeg in die Bucht, Spur x 113.5 aussen neben dem Audiokabel, Austritt hinten rechts (wie Audio).
R79 = 15.0                                           # kleinster Biegeradius beider Kabel (Forderung >= 15)
NOTCH79 = [(-9.0, 40.5, 29.66 + 2.5/math.sin(math.radians(40)) + 7.0), (-79.4, -63.5, 43.5), (63.0, 82.0, 43.5)]   # Kerben: Mitte (Audio, Platine), links (Netzwerk), rechts (Netzteil); x0, x1, y hinten
REX79 = [(105.0, 117.0, 12.7), (-91.2, -81.2, 12.7)]  # Austritte hinten (x0, x1, Oberkante z)
NET79 = dict(dia=3.0, plug=(-63.5, 55.5, 23.6), body=21.0, Rb=6.0, beta=12.0, L=14.5, uE=38.0, B=(-69.5, 19.0, 3.4), XC=-101.5, lane=-86.2,
             tie_h=(-69.5, 41.5), tie_p=(-106.0, 37.0))
PWR79 = dict(dia=4.0, plug_end=(62.3, 37.0, 19.0), xr=77.5, a=5.0, B=(80.0, 35.5, 4.5), C=(97.2, 33.0, 3.5), lane=113.5, tie_p=(97.0, 33.0))   # v8.3: Stecker Lp 25 (gemessen), Kabel Ø4.0
BOSS79 = [(-30, 89.9), (30, 89.9), (75, 89.9), (75, 181), (-112, 95), (-112, 181), (-95, 89.9), (95, 89.9), (-48.8, 89.9), (48.8, 89.9)]
CHEEK_YZ = [(0.5, 0.5), (13, 2.5), (32.66, 19), (-3.1, 19), (-5.46, 17.01), (-7.64, 14.23), (-9.93, 9.32), (-9.5, 7.4),
            (-8.4, 5.05), (-6.7, 3.07), (-4.5, 1.6), (-2.1, 0.72), (0, 0.5)]          # Wangenprofil (y, z) aus cheek2d (enclosure.scad), Rundung R 6 vernachlaessigt (sicher)
H_PROF79 = [(3, 11), (2.6, 28.05), (8.32, 35.5), (14, 36.3), (124, 36.3), (144, 16), (144, 11)]
TIE_POSTS = [(-117.5, -104.0, 34.0, 40.0), (94.5, 100.5, 12.0, 30.1)]                    # Binderpfosten in der Bucht (x0, x1, y0, y1), z 0.8 bis Decke
TIE_BLOCKS = [(47, 55, 35.6, 41.6, 13.0), (-55.6, -47.6, 38.0, 43.0, 11.0)]               # v8.0 Binderbloecke unter der Decke (x0, x1, y0, y1, Unterkante) fuer Audio und Platinenkabel
def PT79(x, u, d, a): y, z = T(u, d, a); return (x, y, z)
def _in_poly(pt, poly):
    x, y = pt; c = False
    for i in range(len(poly)):
        x1, y1 = poly[i]; x2, y2 = poly[(i+1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < x1 + (y-y1)*(x2-x1)/(y2-y1): c = not c
    return c
def in_plate79(q):
    """Fussplatte (T-System) mit Wangen, Schienen, Kapsel, Stahl, Deckel, Bossen, Binderpfosten; Kerben und Austritte offen. Rueckgabe: Name des Teils oder None."""
    x, y, z = q; ax = abs(x)
    if 79.9 <= ax <= 90.9 and _in_poly((y, z), CHEEK_YZ) and not (x > 0 and NOTCH79[2][0] <= x <= NOTCH79[2][1] and 8.0 <= y <= NOTCH79[2][2]): return 'Wange'   # v8.3: rechte Kerbe (bis x 82) schneidet die Wange ab y 8.0 ab
    if 90.9 <= ax <= 95.6 and math.hypot(y, z - zp) <= 7.5: return 'Schraube M5'
    if 45.3 <= ax <= 54.3 and 85.6 <= y <= 182.1 and 18.5 <= z <= 24.5: return 'Schiene'
    if z < 0: return 'Tisch'
    if 31.5 <= ax <= 39.5 and 179.0 <= y <= 186.4 and 12.5 <= z <= ZT: return 'Schraubpfosten'   # v8.1: Pfosten der KFV-Schrauben (Einsatz M3, z 12.5..19)
    if 31.5 <= ax <= 39.5 and 179.4 <= y <= 186.4 and ZT <= z <= ZT + 186.4 - y and z <= ZT + 0.5 + y - 179.4: return 'Kapselpad'   # v8.1: Pad unter der Fase der Kapsel
    if ax <= 44.5 and 172 <= y <= 220.9 and ZB <= z <= 31 and not (ax <= 41.5 and 179.6 <= y <= 218.4 and z <= 28.5): return 'Kapsel'
    for x0, x1, y0, y1 in TIE_POSTS:
        if x0 <= x <= x1 and y0 <= y <= y1 and 0.8 <= z <= Z_CEIL: return 'Binderpfosten'
    for x0, x1, y0, y1, z0 in TIE_BLOCKS:
        if x0 <= x <= x1 and y0 <= y <= y1 and z0 <= z <= Z_CEIL: return 'Binderblock'
    if z < ZB or z > ZT or ax > BX_SIDE or y < front_y(z) or y > Y_R: return None
    for n0, n1, yb in NOTCH79:
        if n0 <= x <= n1 and y <= yb: return None
    if z >= Z_CEIL: return 'Decke'
    if y < inner_y(z): return 'Vorderwand'
    if ax > 117: return 'Seitenwand'
    if y > Y_R - WALL:
        return None if any(r0 <= x <= r1 and z <= rz for r0, r1, rz in REX79) else 'Rueckwand'
    zone = x < ZONE_L[1] + 0.2 or x > ZONE_R[0] - 0.2
    if z < Z_FL and y >= (Y_COVER_Z if zone else Y_COVER): return 'Deckel'
    if PK_X[0] <= x <= PK_X[1] and ROW_Y0 <= y <= STEEL_Y1 + 1.2: return 'Stahl'
    if (PK_X[0]-1.6 <= x <= PK_X[0] or PK_X[1] <= x <= PK_X[1]+1.6) and ROW_Y0+5 <= y <= STEEL_Y1-6.2: return 'Rahmen'
    if PK_X[0]+6 <= x <= PK_X[1]-6 and Y_COVER <= y <= ROW_Y0: return 'Rahmen'
    if -117 <= x <= XS_X[1]+1.6 and XS_Y[0]-1.6 <= y <= XS_Y[1]+1.6: return 'Zusatzstahl'
    if z >= Z_FL and any(math.hypot(x-bx_, y-by_) <= 3.5 for bx_, by_ in BOSS79): return 'Boss'
    if z >= 10.5 and any(math.hypot(x-bx_, y-181) <= 3.5 for bx_ in (-48.8, 48.8)): return 'Boss'
    return None
def in_housing79(q, cut=()):
    """Rueckwand (D-System): Gehaeuse (Grundriss und Profil), Rand der Deckplatte, Nabenpads, Klappenschienen, Sticks. cut: Quader, die offen sind."""
    x, u, d = q
    if any(c[0] <= x <= c[1] and c[2] <= u <= c[3] and c[4] <= d <= c[5] for c in cut): return None
    if -120.02 <= x <= 112.98 and 3 <= u <= 144 and 11 <= d <= 16: return 'Rand'
    if ((abs(x) <= 76 and 3 <= u <= 48) or (-54 <= x <= 76 and u >= 3)) and _in_poly((u, d), H_PROF79): return 'Gehaeuse'
    if 76 <= abs(x) <= 78.7 and (u-13)**2 + (d-26)**2 <= 64: return 'Nabe'
    if -58.4 <= x <= -54 and (47.99 <= u <= 49.4 or 63.5 <= u <= 67.4) and 14 <= d <= 36.3: return 'Klappenschiene'
    if -92.5 <= x <= -42.5 and 79.5 <= u <= 100.5 and 16.25 <= d <= 33.95: return 'Stick'
    return None
SPH79 = [(0, 0, 0)] + [(math.cos(t)*math.cos(p), math.sin(t)*math.cos(p), math.sin(p)) for p in (-1.2, -0.6, 0, 0.6, 1.2) for t in [k*math.pi/4 for k in range(8)]] + [(0, 0, 1), (0, 0, -1)]
def hit79(p, rr, fn, r=0.0, **kw):
    """Kugel (Radius rr = Kabelradius r + Luft) um p gegen Teil fn; auf dem Deckel zaehlt nur der Kabelradius (Kabel liegt mit 0.3 Luft auf)."""
    for s in SPH79:
        h = fn((p[0]+rr*s[0], p[1]+rr*s[1], p[2]+rr*s[2]), **kw)
        if h == 'Deckel':
            if p[2] - r < Z_FL + 0.25: return h
            continue
        if h: return h
    return None
def fillet_r(P, Rs, step=0.6):
    """wie fillet, aber Radius je Ecke (Rs[i] fuer Ecke i)."""
    out = [P[0]]; prev_t = 0.0
    for i in range(1, len(P)-1):
        a, b, c = P[i-1], P[i], P[i+1]; R = Rs[i]
        u1, u2 = v_unit(v_sub(b, a)), v_unit(v_sub(c, b))
        th = math.acos(max(-1, min(1, sum(x*y for x, y in zip(u1, u2)))))
        if th < 1e-4: out.append(b); prev_t = 0; continue
        t = R*math.tan(th/2)
        assert t + prev_t <= v_len(v_sub(b, a)) + 1e-6, f'Rundung passt nicht (Ecke {i}: {t+prev_t:.2f} > {v_len(v_sub(b, a)):.2f})'
        assert i < len(P)-2 or t <= v_len(v_sub(c, b)) + 1e-6, f'Rundung passt nicht nach Ecke {i}'
        p1, p2 = v_add(b, u1, -t), v_add(b, u2, t)
        bis = v_unit(v_sub(u2, u1)); cen = v_add(b, bis, R/math.cos(th/2)); r1, r2 = v_sub(p1, cen), v_sub(p2, cen)
        n = max(2, math.ceil(R*th/step)); out.append(p1)
        for k in range(1, n):
            s = k/n; w1, w2 = math.sin((1-s)*th)/math.sin(th), math.sin(s*th)/math.sin(th)
            out.append(tuple(cen[j] + w1*r1[j] + w2*r2[j] for j in range(3)))
        out.append(p2); prev_t = t
    out.append(P[-1]); return out
def net79_D():
    """Am Gehaeuse festes Stueck (D-System): Steckerende, Ecke Knickschutz (R 6), Ecke an der Schulter (R 15), Ende E (Beginn der Schlaufe)."""
    c = NET79; b = math.radians(c['beta']); x, u0, d0 = c['plug']
    C1 = (x - c['Rb'], u0, d0); C2 = (C1[0], u0 - (c['Rb'] + c['L'])*math.sin(b), d0 + (c['Rb'] + c['L'])*math.cos(b))
    return [c['plug'], C1, C2, (C1[0], c['uE'], C2[2])], [0, c['Rb'], R79, R79]
def net79_corners(a):
    c = NET79; D, Rs = net79_D(); zl = Z_FL + c['dia']/2 + 0.3
    P = [PT79(*q, a) for q in D] + [c['B'], (c['XC'], c['B'][1], c['B'][2]), (c['XC'], 50.0, zl), (c['lane'], 80.0, zl), (c['lane'], Y_R + 12, zl)]
    return P, Rs + [R79]*5 + [0], len(D)
def pwr79_D():
    c = PWR79; x0, u, d = c['plug_end']
    return [c['plug_end'], (c['xr'], u, d), (c['xr'], u, d + R79 + c['a'])], [0, R79, R79]
def pwr79_corners(a):
    c = PWR79; D, Rs = pwr79_D(); zl = Z_FL + c['dia']/2 + 0.3; L = c['lane']
    P = [PT79(*q, a) for q in D] + [c['B'], c['C'], (L, c['C'][1], c['C'][2]), (L, 50.0, zl), (L, Y_R + 12, zl)]
    return P, Rs + [R79]*4 + [0], len(D)
def path79(k, a):
    P, Rs, nD = (net79_corners if k == 'net' else pwr79_corners)(a); return fillet_r(P, Rs)
def bad79(k, P, a, clr=0.5):
    """Freiraumfehler eines v7.9-Kabels: Tisch (z >= r + 1), Platte (inkl. Wangen, Schienen, Pfosten), Gehaeuse aussen (Teil am Gehaeuse ausser dem Weg im Gehaeuse beim Netzteil)."""
    r = (NET79 if k == 'net' else PWR79)['dia']/2; bad = []
    cut = [] if k == 'net' else [(50.0, 80.0, 32.0, 42.0, 14.0, 40.0)]     # Netzteil: Weg im Gehaeuse und Eckausschnitt (CSG prueft dort die echte Wand)
    for p in seg_pts(P, 0.5):
        if p[2] < r + 1.0: bad.append(('Tisch', p)); continue
        h = hit79(p, r + clr, in_plate79, r=r)
        if h: bad.append((h, p)); continue
        if p[1] < 60 and p[2] > 2:
            h = hit79(to_D(p, a), r + clr, in_housing79, r=r, cut=cut)
            if h: bad.append((h, p))
    return bad
def near_idx(P, xy): return min(range(len(P)), key=lambda i: math.hypot(P[i][0]-xy[0], P[i][1]-xy[1]))
def v79_report(rows):
    """Prueft beide v7.9-Kabel ueber 40..65 Grad, gibt ok und die Tabellen zurueck."""
    ok = True; out = {}
    for k, nm in (('net', 'Netzwerk (UniFi Ø3)'), ('pwr', 'Netzteil USB-C (Ø4.0)')):
        c = NET79 if k == 'net' else PWR79; r = c['dia']/2
        L = {a: path79(k, a) for a in ALPHAS}; out[k] = L
        rr = min(rmin([p for p in L[a] if k == 'pwr' or p[0] <= -69.49]) for a in ALPHAS); bad = [(a, b) for a in ALPHAS for b in bad79(k, L[a], a)]   # Netzwerk: Radius ab Ende des Knickschutzes (x -69.5); bad = [(a, b) for a in ALPHAS for b in bad79(k, L[a], a)]
        lens = [plen(L[a]) for a in ALPHAS]
        # Schlaufe: Laenge zwischen Binder am Gehaeuse (Ende des festen Stuecks) und Binder am Pfosten in der Bucht
        nD = (net79_corners if k == 'net' else pwr79_corners)(40)[2]
        sl = []
        for a in ALPHAS:
            P = L[a]; E = PT79(*(net79_D() if k == 'net' else pwr79_D())[0][nD-1], a)
            i0 = min(range(len(P)), key=lambda i: math.dist(P[i], E)); i1 = near_idx(P, c['tie_p'])
            sl.append(plen(P[i0:i1+1]))
        print(f"  {nm}: kleinster Radius {rr:.1f}{' (ab dem Knickschutz, dieser R %.0f)' % NET79['Rb'] if k == 'net' else ''}, Laenge Steckerende bis 12 hinter der Platte 40/52.5/65 = {lens[0]:.0f}/{lens[5]:.0f}/{lens[-1]:.0f} mm, "
              f"Schlaufe (Binder Gehaeuse bis Binder Bucht) {min(sl):.0f}..{max(sl):.0f} mm (Spanne {max(sl)-min(sl):.1f}), Freiraumfehler {len(bad)}")
        for a, b in bad[:4]: print('     FEHLER', a, b[0], tuple(round(v, 1) for v in b[1]))
        ok &= rr >= R79 - 1e-6 and not bad
        # kleinste Abstaende (Oberflaeche) ueber alle Winkel
        def gap(fn):
            return min(fn(p, a) for a in ALPHAS for p in seg_pts(L[a], 0.6)) - r
        g_t = min(p[2] for a in ALPHAS for p in seg_pts(L[a], 0.5)) - r
        g_cab = min(mindist(L[a], rows[q][a]) - r - CAB[q]['dia']/2 for a in (40, 52.5, 65) for q in ('audio', 'board'))
        g_lane = (min(c['lane'] - r - (XS_X[1] + 1.6), (CAB['board']['lane'] - CAB['board']['dia']/2) - (c['lane'] + r)) if k == 'net'
                  else min(117.0 - (c['lane'] + r), (c['lane'] - r) - (CAB['audio']['lane'] + CAB['audio']['dia']/2)))
        print(f"     tiefster Punkt (Unterseite) z {g_t:.1f}, Abstand zu Audio/Platinenkabel {g_cab:.1f}, Spur x {c['lane']}: Luft zu {'Zusatzstahl / Platinenkabel' if k == 'net' else 'Seitenwand / Audio'} {g_lane:.1f}")
        ok &= g_cab >= 0.5
    g_np = min(mindist(out['net'][a], out['pwr'][a]) for a in (40, 52.5, 65)) - 3.4
    print(f"     Abstand Netzwerk - Netzteil {g_np:.1f}")
    return ok and g_np >= 0.5, out
if __name__ == '__main__':
    print(f'Kabelweg v7.9: Rundungen R je Kabel (USB-C seitlich 30 nur Vergleich, Netzteil und Netzwerk unter der Platte 15, sonst {R_FIL}), Frontbucht unten offen bis y {Y_COVER}, Kerbe x {NOTCH_X} bis z {NOTCH_Z1}')
    rows = {}; ok = True
    for k in CAB:
        L = {a: path(k, a) for a in ALPHAS}; rows[k] = L
        ls = [plen(L[a]) for a in ALPHAS]; rr = min(rmin(L[a]) for a in ALPHAS)
        bad = [(a, b) for a in ALPHAS for b in (side_bad(L[a], CAB[k]['dia']/2, a) if k == 'usbc' else clearance_ok(k, L[a]))]
        print(f"  {k:6s} Austritt x {CAB[k]['x']:6.1f} u {CAB[k]['u']:.1f}, Querlauf y {CAB[k]['yq']} z {CAB[k]['zq']}, Spur x {CAB[k]['lane']}: "
              f"Laenge 40/52.5/65 = {ls[0]:.0f}/{ls[5]:.0f}/{ls[-1]:.0f} mm (Spanne {max(ls)-min(ls):.1f}), kleinster Radius {rr:.1f}, Freiraumfehler {len(bad)}")
        for a, b in bad[:4]: print('     FEHLER', a, b[0], tuple(round(v, 1) for v in b[1]))
        ok &= (rr >= CAB[k]['R'] - 1e-6) and not bad
    print('  v7.9: Netzwerk und Netzteil unter der Platte (je Kabel: Teil am Gehaeuse, Binder, Schlaufe durch die eigene Kerbe, Binderpfosten in der Bucht, Seitenzone, Austritt hinten)')
    ok79, v79 = v79_report(rows); ok &= ok79
    keys = list(CAB)
    print('  Abstand der Kabel (Oberflaeche zu Oberflaeche, kleinster Wert ueber 40..65 Grad):')
    for i in range(len(keys)):
        for j in range(i+1, len(keys)):
            a_, b_ = keys[i], keys[j]
            g = min(mindist(rows[a_][a], rows[b_][a]) for a in (40, 52.5, 65)) - (CAB[a_]['dia']+CAB[b_]['dia'])/2
            print(f'     {a_:6s} - {b_:6s}: {g:5.1f} mm'); ok &= g >= 0.5
    # v7.5 Vergleich der Bauformen (USB-C): Weg seitlich ueber die rechte Wange auf den Tisch; 'wide' (v7.4) nur Huellkurve
    uc_rows = {}
    for m in ('plug90', 'wide'):
        uc_rows[m] = [usb_poly(m, a) for a in ALPHAS]
    for m in ('side', 'plug90'):
        r = UC[m]['dia']/2; Ls = [usb_poly(m, a) for a in ALPHAS]; bad = [(a, b) for a, P in zip(ALPHAS, Ls) for b in side_bad(P, r, a)]
        lens = [plen(P) for P in Ls]
        print(f"  USB-C {m:6s}: Ø{UC[m]['dia']}, R {UC[m]['R']:.0f}: kleinster Radius {min(rmin(P) for P in Ls):.1f}, Laenge 40/52.5/65 = {lens[0]:.0f}/{lens[5]:.0f}/{lens[-1]:.0f} (Spanne {max(lens)-min(lens):.1f}), Freiraumfehler {len(bad)}")
        for a, b in bad[:4]: print('     FEHLER', a, b[0], tuple(round(v, 1) for v in b[1]))
        ok &= not bad and min(rmin(P) for P in Ls) >= UC[m]['R'] - 1e-6
    ug = ug_usb_tab(); ugf = [p for p in ug]
    print(f"  UGREEN-USB-Kabel (Ø3): {len(ug)} Punkte, Laenge {plen(ug):.1f} mm (verfuegbar 70), kleinster Radius {rmin(ug):.1f} (Forderung >= 8)")
    ok &= rmin(ug) >= 8.0 and plen(ug) <= 70.0
    xp, xd = branches()
    lb = plen(rows['board'][52.5])
    print(f'  Platinenkabel (4 Adern, Ø5): bis zur Teilung {lb:.0f} mm (+ im Gehaeuse, siehe enclosure.scad cab_D(3), ca. 75), Aderpaare XP {plen(xp):.0f} / XD {plen(xd):.0f} mm bis zu den Loetkelchen der KFV 60 (y {KFV_Y0})')
    def post_gap(pts, r):   # v8.1 Schraubpfosten der KFV-Kapsel (x +-31.5..39.5, y 179.0..186.4, z 12.5..19): Luft von der Kabeloberflaeche
        best = 1e9
        for x, y, z in seg_pts(pts, 0.5):
            for sg in (-1, 1):
                x0, x1 = sorted((sg*31.5, sg*39.5))
                best = min(best, math.sqrt(max(x0-x, 0, x-x1)**2 + max(179.0-y, 0, y-186.4)**2 + max(12.5-z, 0, z-19.0)**2) - r)
        return best
    gaps = {'Platinenkabel': min(post_gap(rows['board'][a], 2.5) for a in ALPHAS), 'Audio': min(post_gap(rows['audio'][a], 3.0) for a in ALPHAS),
            'Aderpaar XP': post_gap(xp, 2.0), 'Aderpaar XD': post_gap(xd, 2.0)}
    print('  v8.1 Schraubpfosten der KFV-Kapsel (x +-31.5..39.5, y 179.0..186.4, z 12.5..19), Luft zur Kabeloberflaeche: ' + ', '.join(f'{k} {v:.1f}' for k, v in gaps.items()) + ' mm (Forderung >= 0.3)')
    ok &= min(gaps.values()) >= 0.3
    print('  Laengenausgleich: v8.0 Audio und Platinenkabel je ein Binder am Binderblock in der Bucht (bei 65 Grad festziehen, die Spanne liegt als Bogen zwischen Kabelfenster und Block); v7.9 Netzteil und Netzwerk: je ein Binder an der Oese der Rueckwand und am Buegel in der Bucht, dazwischen die Schlaufe (Spanne oben)')
    assert ok, 'Kabelpruefung fehlgeschlagen'
    def f3(p): return '[%.2f,%.2f,%.2f]' % p
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cable_paths.scad'), 'w') as fh:
        fh.write('// erzeugt von cable_check.py, nicht von Hand aendern. Wege im Tischsystem ab Kabelfenster: [alpha, USB-C, Audio, USB-A, Platine]\n')
        fh.write('cab_span_tab = [\n')
        for a in ALPHAS:
            fh.write('  [%g,\n' % a + ',\n'.join('    [%s]' % ','.join(f3(p) for p in rows[k][a]) for k in ('usbc', 'audio', 'board')) + '],\n')
        fh.write('];\n')
        for nm, rr_ in (('uc_tab_p90', uc_rows['plug90']), ('uc_tab_wide', uc_rows['wide'])):
            fh.write('%s = [\n' % nm + ',\n'.join('  [%s]' % ','.join(f3(p) for p in P) for P in rr_) + '\n];\n')
        for nm, k in (('nc_tab', 'net'), ('pw_tab', 'pwr')):   # v7.9: ganzer Weg ab Steckerende (Netzwerk: Ende des starren Steckerkoerpers, Netzteil: Ende des Netzteilsteckers)
            fh.write('%s = [\n' % nm + ',\n'.join('  [%s]' % ','.join(f3(p) for p in v79[k][a]) for a in ALPHAS) + '\n];\n')
        fh.write('ug_usb_tab = [%s];\n' % ','.join(f3(p) for p in ug))
        fh.write('brd_xp_pts = [%s];\nbrd_xd_pts = [%s];\n' % (','.join(f3(p) for p in xp), ','.join(f3(p) for p in xd)))
    print('cable_paths.scad geschrieben (%d Winkel)' % len(ALPHAS))
