#!/usr/bin/env python3
"""Kabelwege v9 (#115): schreibt cable_paths_v9.scad (eingebunden von enclosure_v9.scad). Aufruf: python3 cable_v9.py
Standard v8.7 bleibt unberuehrt (cable_check.py / cable_paths.scad unveraendert).

Runde 9 (Eigner 2026-11-28): alle Kabel durch die Mitte. Der Netzteilweg B (Seitenloch, rechte Kerbe ws_r) entfaellt, in v9 hat die
Fussplatte nur noch die Mittelkerbe ws_x (Seitenkerben ws_l / ws_r zu, in_plate9). Die Schnittstellenplatine ist die echte des Eigners,
die zwei Aderpaare zu XP / XD laufen unter dem Pi am USB/Ethernet-Ende (pairs_D, Tabelle pr9_D) und durch die Mittelöffnung.

USB-C (Eigner 2026-11-27): gerader Stecker 22..24 lang samt Knickschutz (Modell 24, Ende u 20.5), Kabel Ø4.0 (20AWG), statisch verlegt.
  Weg A (ucA_D, pwA_path, Tabelle usbca9_tab): Kehre um Stift 1 vom Steckerende (u 20.5), weiter um Stift 1 (270 Grad), dabei weich
  von d 14.2 auf d 26.17 hinter dem Stecker vorbei, oben Bogen R 10.33 nach +d, Austritt Mittelöffnung x 31.3 u 30.83; aussen R 15 in die
  Mittelkerbe, Bucht y 33.5 auf dem Fussdeckel (z 7.0, Runde 11; bis Runde 10 z 4.0 auf dem Tisch), Spur 113.5. Kabelunterseite >= 2 ueber dem Tisch (Eigner).
Netzwerk (innen, Eigner): RJ45 im Fenster oben links, Kabel unter dem Deckel (v9_lid) vor dem Stick (d 20.5) nach unten, hinter dem
  UGREEN-USB-Kabel durch die Kerbe ins Band, ueber den UGREEN-Lippen (d 29.5) zur Mittelöffnung, Austritt x -4.9 (Ecke x -3, Runde 11), Spur x -84.5 links.
Audio (x 14.5, u 30) wie v9 im Gehaeuse; aussen Wege wie v8.7 (Kerbe Mitte, Bucht, Zonen).
Aderpaare XP / XD (Eigner 2026-11-28): Stecker unter dem Ueberstand der Platine, Abgang nach -x; aussen am Pi-Rand (u 105 / 109.5) auf dem
  Blech nach -x, hinter dem Pi-Bolzen (x -19) unter den Pi (4 mm Spalt Blech .. Pi-Unterseite, Paar mittig bei d 9.0), am hinteren Ende der
  USB/RJ45-Buchsen nach -u, ueber dem unteren Pi-Bolzen nach +x, neben dem SoC (x ab 6.5) vorbei zur Mittelöffnung, dort nach hinten.
  Aussen gebuendelt (4 Adern, Huelle Ø5 wie v8.7) wie das Platinenkabel bisher: Kerbe Mitte, Spur -80, Teilung x -8, Aderpaare zu den KFV.
Pruefungen je Winkel 40..65: Radius, Tisch (z >= r + 1, USB-C r + 2), Platte inkl. Frontbucht mit 0.5 Luft (in_plate9), Gehaeuse aussen,
Abstand der Kabel untereinander >= 0.5, Laengenspanne; Aderpaare: Luft unter dem Pi, Laenge gegen die Kabel des Eigners (510 / 515)."""
import math, os
import cable_check as cc

HD, U_P, D_P, ZP = 36.3, 13.0, 26.0, 10.5
ALPHAS = cc.ALPHAS
CLR = 0.5
# ---- USB-C im Gehaeuse (D): Schlaufe um Stift 1 ----
# Runde 7 (Eigner 2026-11-27): Glasfront bis Abstandshalter 12, Pi-Unterseite 4 ueber dem Blech -> Pi-Unterseite d 11.0 (Runde 6: 15.8), Buchse d 11 + 1.6 + 1.6
PI_D0 = 11.0
UC_X, UC_FACE, UC_DC, UC_L = 31.3, 44.5, PI_D0 + 3.2, 24.0   # Buchse x, Stirnflaeche u, Achse d (14.2), Stecker samt Knickschutz (Eigner 22..24, Modell 24)
UC_T = 5.0                                                 # Ueberspritzung dick (Eigner 2026-11-27: 5, vorher ANNAHME 8)
UC_DIA = 4.0
U_FLOOR = 3.0 + 2.5                                       # Bodeninnenseite
R_S = (cc.PWR79['plug_end'][0] - UC_X) / 3.0              # R 10.33 (Runde 2: Kehre + Gegenbogen des entfallenen Wegs B passten in 31.0), unveraendert
PIN1 = (UC_X + R_S, UC_FACE - UC_L)                       # Stift 1 (Kehre, Kabel aussen herum)
PIN_D = 2 * (R_S - UC_DIA/2 - CLR)                        # Stift Ø15.7 (Kabel liegt mit 0.5 Luft an)
BAY_Y = 33.5                                              # Bucht-Lauf des Netzteilkabels (wie auf main): liegt an den Binderrippen der Platte (Rippenende y 30.1 + Kabelradius 2.0 = 32.1, Kabel stramm gebunden)
PWR9 = dict(cc.PWR79, C=(97.2, BAY_Y, 4.0))               # v8.7-Netzteilkanal ab Punkt C, 0.5 hoeher und 0.5 weiter hinten (Kabelunterseite >= 2 statt 1.5, Eigner)


# ---- USB-C Weg A (Eigner 2026-11-27: Weg durch die Mitte, ohne Umbau des Sockels; seit Runde 9 der einzige) ----
# Kehre und Schlaufe um Stift 1 (270 Grad, Zugentlastung), dabei steigt das Kabel weich (Kosinusrampe) von d 14.2 auf UCA_DTOP
# (hinter dem Stecker vorbei, Stecker bis d 16.7); oben Bogen R UCA_R2 von -x nach +d, Austritt durch die Mittelöffnung bei x 31.3,
# u 30.83 (direkt hinter dem Stecker). Aussen: R 15 in die Mittelkerbe der Platte, in der Frontbucht nach +x auf dem v8.7-Netzteilkanal
# (y 33.5, z 4.0) zu Punkt C, Spur 113.5, Austritt hinten rechts.
UCA_DTOP, UCA_R2, UCA_TURN = 26.17, R_S, 270.0
# Runde 11 (Eigner 2026-11-29, Foto der Fussplatte mit allen Kabeln): der Fussdeckel ist ganz zu, die Kabel liegen in der Bucht auf dem Deckel
# (Mitte z 4.7 + r + 0.3 = 7.0), nicht mehr auf z 4.0 (das war der Tisch der unten offenen Bucht bis v9.1, ein Rest des Modells). Weg je Winkel:
# 45..65 Grad: Austritt, gerades Stueck, Bogen R 15 (E) direkt in die Bucht auf (46, y 33.5, 7.0); 40 / 42.5 Grad (Austritt tief, steil nach unten):
# erst Bogen auf die Waagerechte mit der Richtung psi (Grad von +y nach +x, E), dann Bogen nach +x (F) und schraeg auf den Lauf y 33.5 (Bu), vorbei
# am Audiokabel (dort bei y 40.9 / z 10.4). Bindestelle an den Rippen (x 97.2) und Spur 113.5 auf dem Deckel.
ZL_UC = cc.Z_FL + UC_DIA/2 + 0.3                          # 7.0: Kabelmitte auf dem Deckel
UCA_PSI = {40.0: 43.0, 42.5: 59.0}                        # Winkel mit Waagerechtbogen zuerst: Richtung in der Ebene (Grad von +y nach +x)
UCA_UP = 15.0                                             # 40 / 42.5 Grad: von F (plus Tangente) 15 in x bis Bu
UCA_XB, UCA_STUB = 46.0, {65.0: 10.0}                     # sonst Punkt in der Bucht (46, 33.5, 7.0); bei 65 Grad gerades Stueck 10 (vorbei an der Vorderwand x > 40.5)


def ucA_D():
    P = [(UC_X, UC_FACE - UC_L, UC_DC)]; n = 90
    for i in range(1, n + 1):
        s = i / n; ph = math.radians(180.0 + UCA_TURN * s)
        P.append((PIN1[0] + R_S*math.cos(ph), PIN1[1] + R_S*math.sin(ph), UC_DC + (UCA_DTOP - UC_DC)*(1 - math.cos(math.pi*s))/2))
    x0, u0, d0 = P[-1]
    P += [(x0 - UCA_R2*math.sin(math.radians(3*i)), u0, d0 + UCA_R2*(1 - math.cos(math.radians(3*i)))) for i in range(1, 31)]
    return P


def pwA_path(a):
    c = PWR9; D = ucA_D(); L = c['lane']; R = cc.R79
    X0 = T(D[-1], a); ar = math.radians(a); n = (0.0, math.sin(ar), -math.cos(ar))
    tail = [(97.2, BAY_Y, ZL_UC), (L, BAY_Y, ZL_UC), (L, 50.0, ZL_UC), (L, cc.Y_R + 12, ZL_UC)]
    if a in UCA_PSI:
        ps = math.radians(UCA_PSI[a]); h = (math.sin(ps), math.cos(ps), 0.0)
        t1 = R*math.tan(math.acos(sum(p*q for p, q in zip(n, h)))/2); t2 = R*math.tan(math.radians(90 - UCA_PSI[a])/2)
        E = cc.v_add(X0, n, t1 + 0.05); lf = t1 + t2 + 0.3
        for _ in range(20):   # F so weit, dass die Boegen bei E und F auf die Strecke E-F passen
            F = cc.v_add(E, h, lf); Bu = (F[0] + t2 + UCA_UP, BAY_Y, ZL_UC)   # danach schraeg nach vorn auf den Lauf y 33.5 (vor dem Audiokabel am Binderblock x 47..55)
            tF = R*math.tan(math.acos(max(-1, min(1, sum(p*q for p, q in zip(h, cc.v_unit(cc.v_sub(Bu, F)))))))/2)
            if t1 + tF + 0.1 <= lf: break
            lf = t1 + tF + 0.2
        return cc.fillet_r([X0, E, F, Bu] + tail, [0] + [R]*6 + [0])
    B = (UCA_XB, BAY_Y, ZL_UC); s = UCA_STUB.get(a, 2.0)
    for _ in range(30):   # gerades Stueck mindestens so lang wie die Tangente des Bogens bei E
        E = cc.v_add(X0, n, s); u2 = cc.v_unit(cc.v_sub(B, E))
        t = R*math.tan(math.acos(max(-1, min(1, sum(p*q for p, q in zip(n, u2)))))/2)
        if a in UCA_STUB or t + 0.05 <= s: break
        s = t + 0.1
    return cc.fillet_r([X0, E, B] + tail, [0] + [R]*5 + [0])


# ---- Netzwerk im Gehaeuse (D): Ecken mit R 15 (Knickschutz ab Ende des starren Koerpers x -63.5) ----
NC_DIA, R_NC = 3.0, 15.0
# Runde 7: RJ45-Achse d PI_D0 + 1.6 + 6.75 = 19.35; vor dem Stick (Stick d 19.15..29.15) bei d 17.0 nach unten (Runde 6: 24.15 / 20.5)
# Runde 11: letzte Ecke x -3 statt -5 (Austritt an der Rueckseite x -4.9 statt -6.9): links der Mittelkerbe (x -9) steht die Vorderwand mit der
# Decke z 17.5; mit 2 mm mehr Abstand zur Kante kann das Kabel frueher nach -x abbiegen und bleibt auf dem Deckel (ab 55 Grad) statt 1.5 darunter.
# Nur der letzte Bogen (x > -18) aendert sich; die Schlitze in Rueckwand und Deckel links (v9_wall_slits / v9_lid_slits, x < -54) sind bytegleich.
NC_D_CORNERS = [(-63.5, 91.25, PI_D0 + 8.35), (-85.0, 91.25, 17.0), (-85.0, 60.0, 17.0), (-79.0, 40.0, 29.5), (-3.0, 40.0, 29.5), (-3.0, 40.0, 60.0)]


def nc_D():
    P = cc.fillet_r(NC_D_CORNERS, [0] + [R_NC]*(len(NC_D_CORNERS) - 2) + [0], 0.6)
    return [p for p in P if p[2] <= HD + 1.0]   # bis knapp hinter die Rueckseite (Bogen nach +d laeuft aussen frei weiter)


def au_D():   # wie enclosure_v9.scad v9_au_pts: Klinke x -18..4 (u 30, d 19.2), R 10.5 nach hinten
    P = [(4.0 + 10.5*math.sin(math.radians(9*i)), 30.0, 19.2 + 10.5*(1 - math.cos(math.radians(9*i)))) for i in range(11)]
    return P + [(14.5, 30.0, HD)]


# ---- Aderpaare XP / XD im Gehaeuse (D), Eigner 2026-11-28 ----
# Platine des Eigners (enclosure_v9.scad kb9_*): Stecker der Paare unter dem Ueberstand, parallel zur Anzeige, Kabelabgang nach -x bei x 20.5, d 18.
# Paar = zwei verdrillte Adern, zusammen etwa 2 mm dick (Eigner 2026-11-29, gemessen; vorher irrtuemlich 2 mm je Ader): Modell Huelle Ø2.0. Es gleitet frei unter dem Pi hindurch, auch unter den USB/RJ45-Buchsen, bei festgeschraubtem Pi: die Lage unter dem Pi ist frei (nicht an den 4-mm-Spalt Blech d 7.0 .. Pi-Unterseite d 11.0 gebunden).
# Weg: auf dem Blech aussen am Pi-Rand (u > 101.5, frei von den Loetstiften der GPIO-Leiste und dem Pi-Bolzen x -19 / u 98) nach -x; hinter dem
# Bolzen (x <= -24.5) unter den Pi, am hinteren Ende der USB/RJ45-Buchsen (x -23.7 / -27.2) nach -u (nicht unter den SoC, Eigner: Waerme);
# ueber dem unteren Bolzen (u 49) nach +x bis vor den SoC (x 6.5); nach -u unter dem Pi-Rand (u 45.5) hindurch; bei u 36.75 nach hinten durch die
# Mittelöffnung (ueber Klinke und Audiokabel, rechts vom Netzwerkkabel). Ecken konzentrisch (innen R 5, aussen R 9.5), Mittenabstand 4.5.
METAL_D = PI_D0 - 4.0                       # 7.0 Blech (v9_metal_d)
PR_WIRE = (1.0, 1.0)                        # je Ader etwa 1.0 (Paar verdrillt zusammen 2.0, Eigner 2026-11-29)
PR_DIA = 2.0                                # Huelle eines verdrillten Paars (Eigner 2026-11-29: Paar insgesamt etwa 2 mm)
PR_Z = METAL_D + 2.0                        # 9.0: Mitte des 4-mm-Spalts unter dem Pi
PR_GAP = 4.5
PR_R, PR_RO = 5.0, 9.5                      # innen / aussen
PR_LEN = (510.0, 515.0)                     # Kabellaengen des Eigners (Kupplung Stecker / Buchse); welches Paar welche Laenge hat, ist offen
PR_EXIT_U = 36.75
PR_X = (3.5, -1.0)                          # innerer / aeusserer Weg: Austritt durch die Mittelöffnung
# Der innere (kuerzere) Weg gehoert XD: dessen Aderpaar von der Teilung zur KFV ist 15 mm laenger als das von XP (cable_check.branches)
PAIRS = {
    'XD': ([(20.5, 105.0, 18.0), (14.0, 105.0, 18.0), (8.0, 105.0, PR_Z), (-24.5, 105.0, PR_Z), (-24.5, 58.3, PR_Z), (PR_X[0], 58.3, PR_Z),
            (PR_X[0], PR_EXIT_U, PR_Z), (PR_X[0], PR_EXIT_U, HD)], [0, PR_R, PR_R, PR_R, PR_R, PR_RO, PR_R, 0]),
    'XP': ([(20.5, 109.5, 18.0), (14.0, 109.5, 18.0), (8.0, 109.5, PR_Z), (-29.0, 109.5, PR_Z), (-29.0, 53.8, PR_Z), (PR_X[1], 53.8, PR_Z),
            (PR_X[1], PR_EXIT_U, PR_Z), (PR_X[1], PR_EXIT_U, HD)], [0, PR_R, PR_R, PR_RO, PR_RO, PR_R, PR_R, 0]),
}
PR_BUNDLE = ((PR_X[0] + PR_X[1]) / 2, PR_EXIT_U)   # aussen gebuendelt: Austritt (x 1.25, u 36.75)
PI_UNDER = (-42.5, 42.5, 45.5, 101.5)              # Pi-Grundriss (x0, x1, u0, u1)
SOC = (6.5, 20.5, 65.0, 79.0)                      # SoC-Grundriss (Kuehlkoerper, enclosure_v9.scad Waben-Kommentar)


def pairs_D():
    return {k: cc.fillet_r(P, R, 0.4) for k, (P, R) in PAIRS.items()}


def T(p, a):
    y, z = cc.T(p[1], p[2], a); return (p[0], y, z)


# ---- aussen (T): Austritt durch die Rueckseite (Richtung +d), dann wie cable_check.corners ----
EXT = {
    # name: Austritt (x, u, d), dia, R, gerade a, Querlauf (y, z), Spur, Ende
    'usbca': dict(dia=UC_DIA, R=cc.R79, lane=113.5, end='pwA', zt=2.0),    # Weg A: Mittelöffnung, Mittelkerbe, Bucht y 33.5 auf dem Deckel (z 7.0), Spur 113.5
    'audio': dict(x0=(14.5, 30.0, HD), dia=4.0, R=10.5, a=5.0, xb=17.5, yq=40.9, zq=10.4, lane=108.5, end='rear', zt=1.0, ys=(62.0, 80.0, 38.6),
                  zh=10.4, xh=(38.0, 45.0), zh_tab={}),   # Runde 11: Bucht y 40.9 / z 10.4 (unter dem Binderblock x 47..55, 0.5 Luft), ab x 62 zurueck auf y 38.6 vor der Spur; Abstieg bei x 17.5
    'board': dict(x0=(PR_BUNDLE[0], PR_BUNDLE[1], HD), dia=5.0, R=10.5, a=5.0, xb=-1.0, yq=40.5, zq=8.0, lane=-80.0, end='split', zt=1.0,   # Aderpaare gebuendelt (4 Adern); Runde 11: Abstieg nach x -1 (2.25 links vom Austritt)
                  zh=11.0, xh=(-22.0, -40.0), zh_tab={55.0: 10.5, 57.5: 10.0, 60.0: 9.5, 62.5: 9.5, 65.0: 9.0}),   # Runde 11: in der Bucht bis x -22 hoeher (zh, je Winkel zh_tab, ueber dem Netzwerkkabel), bis x -40 auf z 8.0 (Binderblock x -55.6..-47.6)
    'net':   dict(x0=(-3.0, 40.0, HD), dia=NC_DIA, R=R_NC, lane=-84.5, yq=36.0, end='net', zt=1.0),   # Runde 11: Lauf y 36 auf dem Deckel, Spur -84.5 (Bogen konzentrisch zum Platinenkabel)
}
# Netzwerk aussen je Winkel (Runde 11): Austritt, gerades Stueck s, Bogen R 15 auf die Abstiegsrichtung beta (Grad unter der Waagerechten, in y-z),
# Bogen R 15 nach -x (B), schraeg auf den Lauf y 36 / z 6.5 bei x NET_X2, Spur. beta je Winkel so flach wie es die Vorderwand (x < -9, Decke z 17.5)
# und das Platinenkabel (Abstand >= 0.5) zulassen; bei allen Winkeln liegt das Kabel auf dem Deckel (Unterseite >= 4.95).
NET_TAB = {40.0: (48.0, 0.0), 42.5: (48.5, 0.0), 45.0: (50.5, 0.0), 47.5: (52.5, 0.0), 50.0: (54.0, 0.0), 52.5: (55.0, 0.0),
           55.0: (57.5, 0.0), 57.5: (59.0, 0.0), 60.0: (60.5, 0.0), 62.5: (60.0, 0.0), 65.0: (58.5, 0.0)}
NET_X2 = -32.0


def net_path(a):
    c = EXT['net']; R = c['R']; X0 = T(nc_D()[-1], a); ar = math.radians(a); n = (0.0, math.sin(ar), -math.cos(ar))
    beta, s = NET_TAB[a]; bt = math.radians(beta); u1 = (0.0, math.cos(bt), -math.sin(bt))
    tA = R*math.tan(math.acos(max(-1, min(1, sum(p*q for p, q in zip(n, u1)))))/2)
    zl = cc.Z_FL + c['dia']/2 + 0.3; L = c['lane']; yl = max(50.0, c['yq'] + R + 3.0); B2 = (NET_X2, c['yq'], zl)
    A = cc.v_add(X0, n, tA + 0.05 + s); lb = tA + R + 0.2
    for _ in range(20):   # B so weit unten, dass beide Boegen (bei A und B) auf die Strecke A-B passen
        B = cc.v_add(A, u1, lb); u2 = cc.v_unit(cc.v_sub(B2, B))
        tB = R*math.tan(math.acos(max(-1, min(1, sum(p*q for p, q in zip(u1, u2)))))/2)
        if tA + tB + 0.1 <= lb: break
        lb = tA + tB + 0.2
    return cc.fillet_r([X0, A, B, B2, (L, c['yq'], zl), (L, yl, zl), (L, cc.Y_R + 12, zl)], [0] + [R]*5 + [0])


def ext_corners(k, a, D_end):
    c = EXT[k]; X0 = T(D_end, a); ar = math.radians(a); n = (0.0, math.sin(ar), -math.cos(ar))
    zq = c['zh_tab'].get(a, c['zh']) if 'zh' in c else c['zq']
    B = (c.get('xb', X0[0]), c['yq'], zq); a_ = c['a']
    for _ in range(4):   # gerades Stueck nach dem Austritt mindestens so lang wie die Tangente der ersten Rundung
        A = cc.v_add(X0, n, a_); u2 = cc.v_unit(cc.v_sub(B, A))
        t = c['R']*math.tan(math.acos(max(-1, min(1, sum(p*q for p, q in zip(n, u2)))))/2)
        if t <= a_: break
        a_ = t + 0.2
    zl = cc.Z_FL + c['dia']/2 + 0.3; x = X0[0]; L = c['lane']
    P = [X0, A, B]
    if 'zh' in c: P += [(c['xh'][0], c['yq'], zq), (c['xh'][1], c['yq'], c['zq'])]
    y2 = c['yq']
    if 'ys' in c: y2 = c['ys'][2]; P += [(c['ys'][0], c['yq'], c['zq']), (c['ys'][1], y2, c['zq'])]   # Lauf wechselt auf y2 (vor der Spur)
    P += [(L, y2, c['zq'])]
    yl = max(50.0, y2 + c['R'] + 3.0)
    P += [(L, yl, zl), (L, cc.Y_R + 12, zl)] if c['end'] == 'rear' else [(L, cc.POD_Y, zl), (cc.SPLIT_X, cc.POD_Y, zl)]
    return P


def D_route(k):
    return {'usbca': ucA_D, 'net': nc_D, 'audio': au_D}.get(k, lambda: [(PR_BUNDLE[0], PR_BUNDLE[1], HD - 3.0), (PR_BUNDLE[0], PR_BUNDLE[1], HD)])()


def ext_path(k, a):
    """Freies Stueck vom Austritt (Richtung +d) in die Bucht, danach Ecken mit Rundung R."""
    if EXT[k]['end'] == 'pwA': return pwA_path(a)
    if EXT[k]['end'] == 'net': return net_path(a)
    return cc.fillet(ext_corners(k, a, D_route(k)[-1]), EXT[k]['R'])


OPEN_MID = (-16.0, 44.0, 15.5, 42.0)   # Mittelöffnung (x0, x1, u0, u1)


def housing_hit(p, a, r):
    """aussen: Kugel r + 0.5 gegen die Rueckwand v9 (Profil H_PROF79 fuer |x| <= 76, Mittelöffnung offen; seit Runde 9 kein Seitenloch)."""
    x, u, d = cc.to_D(p, a); rr = r + CLR
    if abs(x) > 76 + rr: return None
    for s in cc.SPH79:
        q = (x + rr*s[0], u + rr*s[1], d + rr*s[2])
        if abs(q[0]) > 76: continue
        if OPEN_MID[0] <= q[0] <= OPEN_MID[1] and OPEN_MID[2] <= q[1] <= OPEN_MID[3]: continue
        if 3 <= q[1] <= 144 and cc._in_poly((q[1], q[2]), cc.H_PROF79): return 'Gehaeuse'
    return None


def closed_notch(q, rr=0.0):
    """Material der in v9 geschlossenen Seitenkerben ws_l / ws_r (Vorderwand und Decke), Kugel rr um q."""
    for s in cc.SPH79 if rr > 0 else [(0, 0, 0)]:
        x, y, z = q[0] + rr*s[0], q[1] + rr*s[1], q[2] + rr*s[2]
        for n0, n1, yb in cc.NOTCH79[1:]:
            if n0 <= x <= n1 and y <= yb and cc.ZB <= z <= cc.ZT and y >= cc.front_y(z) and (z >= cc.Z_CEIL or y < cc.inner_y(z)):
                return True
    return False


def in_plate9(q):
    """Fussplatte v9 (T): wie cable_check.in_plate79, aber die Seitenkerben ws_l / ws_r sind zu (Eigner 2026-11-28) und die rechte Wange
    hat wieder ihre volle Wurzel (8 mm, x 79.9..87.9 ohne den Anschnitt bis x 82.0)."""
    x, y, z = q
    if closed_notch(q): return 'Vorderwand / Decke (Seitenkerbe zu)'
    if 79.9 <= abs(x) <= 90.9 and cc._in_poly((y, z), cc.CHEEK_YZ): return 'Wange'
    return cc.in_plate79(q)


def pair_report(PD, rows):
    """Aderpaare: Radius, Luft unter dem Pi, Laenge bis zu den Loetkelchen der KFV je Winkel gegen die Kabel des Eigners."""
    ok = True
    xp_b, xd_b = cc.branches()
    br = {'XP': cc.plen(xp_b), 'XD': cc.plen(xd_b)}
    ext = [cc.plen(rows['board'][a]) for a in ALPHAS]
    print(f"  Aderpaare XP / XD (Paar verdrillt insgesamt Ø{PR_DIA}), aussen gebuendelt ab (x {PR_BUNDLE[0]}, u {PR_BUNDLE[1]}), "
          f"Teilung x {cc.SPLIT_X}, Aderpaar zur KFV XP {br['XP']:.1f} / XD {br['XD']:.1f} mm:")
    need = {}
    for k, P in PD.items():
        rr = cc.rmin(P); li = cc.plen(P); merge = abs(P[-1][0] - PR_BUNDLE[0])
        under = [p for p in cc.seg_pts(P, 0.5) if PI_UNDER[0] <= p[0] <= PI_UNDER[1] and PI_UNDER[2] <= p[1] <= PI_UNDER[3]]
        soc = min(math.hypot(max(SOC[0] - p[0], 0, p[0] - SOC[1]), max(SOC[2] - p[1], 0, p[1] - SOC[3])) for p in under) - PR_DIA/2
        tot = [li + merge + e + br[k] for e in ext]
        need[k] = max(tot)
        print(f"   {k}: im Gehaeuse {li:.0f} mm (davon unter dem Pi {cc.plen(under):.0f}), kleinster Radius {rr:.1f}, Abstand zum SoC-Grundriss {soc:.1f}; "
              f"gesamt bis zum Loetkelch 40/52.5/65 Grad = {tot[0]:.0f}/{tot[5]:.0f}/{tot[-1]:.0f} mm")
        ok &= rr >= PR_R - 0.05 and soc >= 0.5
    srt = sorted(need.items(), key=lambda kv: kv[1])
    for (k, n), L in zip(srt, PR_LEN):
        print(f"   Laenge: {k} braucht {n:.0f} mm, kuerzeres Kabel dem kuerzeren Weg: {L:.0f} mm -> Reserve {L - n:+.0f} mm")
    gap = PI_D0 - METAL_D
    print(f"   Spalt Blech .. Pi-Unterseite {gap:.1f} (v9_pi_so). Paar insgesamt {PR_DIA:.1f} dick (Eigner: gleitet frei unter dem Pi, auch unter den Buchsen); Luft je Seite (Paar mittig, glatte Pi-Unterseite / unter Loetstiften t):")
    for t in (0.0, 1.5, 2.5):
        print(f"     Paar {PR_DIA:.1f}: {(gap - t - PR_DIA) / 2:+.2f}" + (" (glatt)" if t == 0 else f" (Stifte {t} vorstehend, ANNAHME)"))
    return ok


def check():
    ok = True; rows = {k: {a: ext_path(k, a) for a in ALPHAS} for k in EXT}
    print('Kabelwege v9 (aussen R je Kabel, Frontbucht-Luft 0.5, Seitenkerben zu, Tisch: USB-C Unterseite >= 2, sonst >= 1)')
    for k, c in EXT.items():
        r = c['dia']/2; bad = []
        for a in ALPHAS:
            P = rows[k][a]
            if k == 'board':   # Platinenkabel-Weg v8.7 ab der Mittelkerbe (cable_check.py clearance_ok, Kabel liegt am Binderblock an, Regel 0.3 dort)
                bad += [(a,) + b for b in cc.clearance_ok('board', P)]
            for p in cc.seg_pts(P, 0.5):
                if k != 'board':
                    if p[2] - r < c['zt']: bad.append((a, 'Tisch', p)); continue
                    h = cc.hit79(p, r + CLR, in_plate9, r=r)
                    if h: bad.append((a, h, p)); continue
                elif closed_notch(p, r): bad.append((a, 'Platte (Seitenkerbe zu)', p)); continue
                h = housing_hit(p, a, r)
                if h: bad.append((a, h, p))
        lo = {a: min(p[2] for p in cc.seg_pts(rows[k][a], 0.5)) - r for a in (40, 52.5, 65)}
        rr = min(cc.rmin(rows[k][a]) for a in ALPHAS); ls = [cc.plen(rows[k][a]) for a in ALPHAS]
        print(f"  {k:5s} Austritt x {rows[k][40][0][0]:.1f}: kleinster Radius aussen {rr:.1f} (Forderung {c['R']}), Unterseite tiefster Punkt 40/52.5/65 = "
              f"{lo[40]:.1f}/{lo[52.5]:.1f}/{lo[65]:.1f}, Laenge 40/52.5/65 = {ls[0]:.0f}/{ls[5]:.0f}/{ls[-1]:.0f} (Spanne {max(ls)-min(ls):.1f}), Freiraumfehler {len(bad)}")
        for b in bad[:4]: print('     FEHLER', b[0], b[1], tuple(round(v, 1) for v in b[2]))
        ok &= rr >= c['R'] - 1e-6 and not bad
    ks = list(EXT)
    for i in range(len(ks)):
        for j in range(i + 1, len(ks)):
            g = min(cc.mindist(rows[ks[i]][a], rows[ks[j]][a]) for a in ALPHAS) - (EXT[ks[i]]['dia'] + EXT[ks[j]]['dia'])/2
            print(f'     Abstand {ks[i]:5s} - {ks[j]:5s}: {g:5.1f} mm'); ok &= g >= CLR
    N = nc_D(); rn = cc.rmin(N)
    print(f"  Netzwerk im Gehaeuse: kleinster Radius {rn:.1f} (Forderung {R_NC}), Laenge Steckerende bis Rueckseite {cc.plen(N):.0f} mm")
    ok &= rn >= R_NC - 0.05
    UA = ucA_D(); rua = cc.rmin(UA); uamin = min(p[1] for p in UA) - UC_DIA/2 - U_FLOOR
    plug = (UC_X - 5.1, UC_X + 5.1, UC_FACE - UC_L, UC_FACE, UC_DC - UC_T/2, UC_DC + UC_T/2)
    gpl = min(cc.box_dist(p, plug) for p in UA if p[1] > UC_FACE - UC_L + 1.0) - UC_DIA/2
    xe = UA[-1]; inmid = OPEN_MID[0] + 2.5 <= xe[0] <= OPEN_MID[1] - 2.5 and OPEN_MID[2] + 2.5 <= xe[1] <= OPEN_MID[3] - 2.5
    print(f"  USB-C A im Gehaeuse: {UCA_TURN:.0f}-Grad-Schlaufe R {R_S:.2f} um Stift 1 (x {PIN1[0]:.1f} u {PIN1[1]:.1f}, Ø{PIN_D:.1f}), steigt auf d {UCA_DTOP}, Bogen R {UCA_R2:.2f} nach +d, "
          f"Austritt x {xe[0]:.1f} u {xe[1]:.1f} (Mittelöffnung {'ja' if inmid else 'NEIN'}); kleinster Radius {rua:.2f} ({rua/UC_DIA:.1f} x D), Luft zum Boden {uamin:.2f}, "
          f"Luft zum Stecker {gpl:.2f}, Laenge {cc.plen(UA):.0f} mm")
    ok &= rua >= 10.0 and uamin >= CLR - 0.01 and gpl >= CLR and inmid
    PD = pairs_D()
    for k, P in PD.items():
        xe = P[-1]; ok &= OPEN_MID[0] + 2.5 <= xe[0] <= OPEN_MID[1] - 2.5 and OPEN_MID[2] + 2.5 <= xe[1] <= OPEN_MID[3] - 2.5
    pg = cc.mindist(PD['XP'], PD['XD']) - PR_DIA
    print(f"  Aderpaare untereinander: {pg:.2f} mm")
    ok &= pg >= 0.5 - 0.05
    ok &= pair_report(PD, rows)
    return ok, rows, N, PD


# ---- Rinnen im Fussdeckel (Runde 11, Eigner 2026-11-29): der Deckel ist zu, unten ganz flach, ohne Oeffnung nach aussen ausser Schrauben und Senkungen ----
# Die Kabel liegen in der Bucht auf dem Deckel (Unterseite >= z 4.95, 0.25 Luft wie hit79). Wo ein Weg tiefer liegt (Netzteil bei 40 Grad,
# Netzwerk bei 40 Grad), bekommt die Oberseite eine Rinne ohne Durchbruch: Boden z >= COV_FLOOR (0.8 ueber der Unterseite z 2.5), sonst
# Kabelunterseite - COV_AIR. Je Weg ein Lauf von Punkten [x, y, Boden, halbe Bodenbreite]; enclosure.scad verbindet je zwei Nachbarn mit hull()
# aus Kegelstuempfen mit 45-Grad-Flanken (selbsttragend, der Deckel druckt mit der Oberseite auf dem Bett). Bodenbreite Kabel + 0.2 je Seite;
# jeder Lauf zusaetzlich 1.4 nach -y versetzt (Pruefung v9_ext_cover_tie: Kabel stramm an den Binderrippen).
COV_TOP, COV_AIR, COV_FLOOR, COV_TIE = cc.Z_FL, 0.3, cc.ZB + 0.8, 1.4


def _simplify(run, tol=0.03):
    """Punkte entfernen, die (bei gleichem Boden und gleicher Breite) auf der Verbindung der Nachbarn liegen."""
    out = [run[0]]
    for i in range(1, len(run) - 1):
        a, b, c = out[-1], run[i], run[i + 1]
        dx, dy = c[0] - a[0], c[1] - a[1]; L = math.hypot(dx, dy)
        d = abs(dx * (b[1] - a[1]) - dy * (b[0] - a[0])) / L if L > 1e-9 else math.hypot(b[0] - a[0], b[1] - a[1])
        zl = a[2] + (c[2] - a[2]) * (math.hypot(b[0] - a[0], b[1] - a[1]) / L if L > 1e-9 else 0)
        if not (d < tol and abs(b[2] - zl) < tol and abs(b[3] - a[3]) < 1e-6 and abs(c[3] - b[3]) < 1e-6): out.append(b)
    out.append(run[-1]); return out


def cover_grooves(rows):
    """Laeufe [x, y, Boden z, halbe Bodenbreite] fuer alle Wege, deren Kabelunterseite unter COV_TOP + 0.25 liegt; prueft den Mindestboden."""
    runs, low = [], {}
    for k in EXT:
        r = EXT[k]['dia'] / 2
        for a in ALPHAS:
            run = []
            for p in cc.seg_pts(rows[k][a], 0.5):
                u = p[2] - r
                if u >= COV_TOP + 0.25:
                    if run: runs.append(run)
                    run = []; continue
                low[k] = min(low.get(k, 9), u)
                assert u >= COV_FLOOR + 0.05, f'{k} {a} Grad: Kabelunterseite {u:.2f} unter dem Mindestboden {COV_FLOOR} der Rinne'
                run.append((round(p[0], 2), round(p[1], 2), round(max(COV_FLOOR, u - COV_AIR), 2), r + 0.2))
            if run: runs.append(run)
    out = {}
    for run in runs:
        for dy in (0.0, -COV_TIE):
            rr = _simplify([(x, round(y + dy, 2), z, w) for x, y, z, w in run]) if len(run) > 1 else [(x, round(y + dy, 2), z, w) for x, y, z, w in run]
            out[tuple(rr)] = rr
    return sorted(out.values()), low


def f3(p): return '[%.2f,%.2f,%.2f]' % p


if __name__ == '__main__':
    ok, rows, N, PD = check()
    assert ok, 'Kabelpruefung v9 fehlgeschlagen'
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cable_paths_v9.scad'), 'w') as fh:
        fh.write('// erzeugt von cable_v9.py, nicht von Hand aendern (v9, #115)\n')
        fh.write(f'uca9_D = [{",".join(f3(p) for p in ucA_D())}];\nnc9_D = [{",".join(f3(p) for p in N)}];\n')
        fh.write(f'pr9_D = [{",".join("[" + ",".join(f3(p) for p in PD[k]) + "]" for k in ("XP", "XD"))}];   // Aderpaare XP, XD (Huelle Ø{PR_DIA})\n')
        fh.write(f'uc9_pins = [[{PIN1[0]:.2f}, {PIN1[1]:.2f}]]; uc9_pin_d = {PIN_D:.2f}; uc9_R = {R_S:.2f};\n')
        CG, low = cover_grooves(rows)
        print('  Rinnen im Fussdeckel: ' + (', '.join(f'{k} tiefste Kabelunterseite {v:.2f}, Boden {max(COV_FLOOR, v - COV_AIR):.2f} (Rest {max(COV_FLOOR, v - COV_AIR) - cc.ZB:.2f} ueber der Unterseite)' for k, v in sorted(low.items())) or 'keine') + f', {len(CG)} Laeufe')
        fh.write('cov9_groove = [' + ',\n  '.join('[' + ','.join('[%.2f,%.2f,%.2f,%.2f]' % c for c in run) + ']' for run in CG) + '];   // Rinnen im Fussdeckel: Laeufe [x, y, Boden z, halbe Bodenbreite] (cover_grooves), enclosure.scad: hull() je Paar, 45-Grad-Flanken\n')
        for k in EXT:
            fh.write(f'{k}9_tab = [\n' + ',\n'.join('  [%s]' % ','.join(f3(p) for p in rows[k][a]) for a in ALPHAS) + '\n];\n')
    print('cable_paths_v9.scad geschrieben')
