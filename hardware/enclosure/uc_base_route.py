#!/usr/bin/env python3
"""v7.6 USB-C in die Basis mit dem ECHTEN duennen Kabel (offizielles Raspberry-Pi-Netzteil, festes Kabel, Annahme Ø3.8).
Eigner-Annahmen, NICHT gemessen (bitte nachmessen): Kabel Ø d = 3.8, Biegeradius R = 4 d = 15.2, starrer Stecker mit Knickschutz
Lp = 22 lang, 11 breit, 7 dick.  Routen (alle: durch die Kerbe der Plattenvorderflaeche in die Frontbucht, dann quer nach rechts, wie das Audiokabel):
  E   : kein Adapter, gerader Stecker im Pi-USB-C (Achse -u, zur Gelenkseite), danach freies Kabel
  D1  : vorhandener Adapter ueber die breite Flaeche (24 lang mit 7 Zunge, 12 breit, Buchse 14 senkrecht), Stecker +d aus der Rueckwand
  AR  : Adapter ueber die schmale Seite, Buchse nach rechts (+x), Stecker +x, Kerbe/Fenster bis zur rechten Rueckecke (Standard v7.5-Adapter)
  AL  : Adapter ueber die schmale Seite, Buchse nach links (-x), Stecker -x, Fenster und Kerbe links der Kabelfenstermitte
Verfahren: der Weg wird kinematisch erzeugt (gerade Stuecke, Kreisboegen mit genau R, drei frei drehbare Boegen, letzter Bogen zwingend auf +x),
die freien Parameter werden je Winkel und Route durch Zufallssuche mit lokaler Verfeinerung auf den groessten kleinsten Abstand getrimmt.
Abstaende (Kabeloberflaeche): Tisch, Platte (Vorderwand, Decke, Stahlblock, Deckel; Kerbe je Route), Wange, Gehaeusewand (nur im definierten Fenster frei),
Anzeige (Modul d < 11), Audio- und Platinenkabel.  Ergebnis ist die beste gefundene Linie: 'geht nicht' heisst, dass die Suche keine freie Linie fand
(bei E, D1 gilt zusaetzlich die geschlossene Schranke, siehe bound_*). Aufruf: python3 uc_base_route.py [defaults|sweep]"""
import math, sys, random
import numpy as np
import cable_check as cc

ZP, U_P, D_P, HD = 10.5, 13.0, 26.0, 36.3
PI_X1, PI_U0, PI_D0, PI_PCB = 42.5, 45.5, 15.8, 1.6
UC_FACE = PI_U0 - 1; UC_CX = PI_X1 - 11.2; UC_DC = PI_D0 + PI_PCB + 1.6
PLUG_W, PLUG_T = 11.0, 7.0
DEF = dict(d=3.8, Lp=22.0)
ALPHAS = (40.0, 52.5, 65.0)
R_TAB = 1.0          # Luft zum Tisch (wie cable_check.py: z >= r + 1.0)
R_OTH = 0.5          # sonst mindestens 0.5 Luft

# ---- Gehaeuse (D-System): Profil und Hohlraum (konvex, Halbebenen) ----
def housing_planes():
    fa = math.radians(52.5); Fu = U_P - 9.5*math.sin(fa); Fd = D_P + 9.5*math.cos(fa); tu, td = math.cos(fa), math.sin(fa)
    P = [(3, 11), (Fu-4.7*tu, Fd-4.7*td), (Fu+4.7*tu, Fd+4.7*td), (14, HD), (124, HD), (144, 16), (144, 11)]
    out, cav = [], []
    for i in range(len(P)):
        a, b = P[i], P[(i+1) % len(P)]; ex, ey = b[0]-a[0], b[1]-a[1]; L = math.hypot(ex, ey)
        n = (ey/L, -ex/L)                                   # nach aussen (Profil im Uhrzeigersinn? Vorzeichen unten geprueft)
        out.append((n[0], n[1], n[0]*a[0]+n[1]*a[1]))
    cen = (sum(p[0] for p in P)/len(P), sum(p[1] for p in P)/len(P))
    out = [(nu, nd, c) if nu*cen[0]+nd*cen[1] < c else (-nu, -nd, -c) for nu, nd, c in out]
    cav = [(nu, nd, c-2.5) for nu, nd, c in out]
    return out, cav
H_OUT, H_CAV = housing_planes()
H_XO, H_XI = 76.0, 73.5

def frame(a):
    ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
    def pt(x, u, d): return np.array([x, (u-U_P)*ca + (d-D_P)*sa, ZP + (u-U_P)*sa - (d-D_P)*ca])
    def vec(x, u, d): return np.array([x, u*ca + d*sa, u*sa - d*ca])
    def to_D(P):   # P (n,3) T -> (x,u,d)
        y, z = P[:, 1], P[:, 2]
        return P[:, 0], U_P + y*ca + (z-ZP)*sa, D_P + y*sa - (z-ZP)*ca
    return pt, vec, to_D

# ---- Routen: Start des freien Kabels (Steckerende) und Richtung, Kerbe und Fenster ----
def route_start(route, Lp, a):
    pt, vec, _ = frame(a)
    if route == 'E':   S = pt(UC_CX, UC_FACE-Lp, UC_DC);                h = vec(0, -1, 0)
    elif route == 'D1': S = pt(UC_CX, UC_FACE-7.0, PI_D0+PI_PCB+0.2+14+Lp); h = vec(0, 0, 1)
    elif route == 'AR': S = pt(UC_CX+6+Lp, UC_FACE-7.5, UC_DC);         h = vec(1, 0, 0)
    elif route == 'AL': S = pt(UC_CX-6-Lp, UC_FACE-7.5, UC_DC);         h = vec(-1, 0, 0)
    return S, h/np.linalg.norm(h)

# Kerbe der Plattenvorderflaeche je Route (x-Bereich); v7.5: -9..40.5
NOTCH = {'E': (-9.0, 40.5), 'D1': (-9.0, 41.0), 'AR': (-9.0, 78.0), 'AL': (-16.0, 40.5)}
# Fenster in Rueckwand/Seitenwand (x0,x1,u0,u1), frei fuer das Kabel; Standard v7.5: x -7..25, u 15.5..36 (Audio, Platine)
WINDOW = {'E': (-7.0, 41.0, 15.5, 46.0), 'D1': (-7.0, 41.0, 15.5, 46.0), 'AR': (-7.0, 76.0, 15.5, 46.0), 'AL': (-16.0, 25.0, 15.5, 46.0)}

# ---- Audio im Gehaeuse (D-System): Cinch-Stecker Ø10 (x -19..7, u 27.5, d 23), Kabel Ø6 mit Bogen R 10.5 zum Fenster (x 17.5, u 26.334, d 36.3) ----
_AU_T = np.array([0, -math.sin(math.radians(5)), math.cos(math.radians(5))])
AUD_D = np.array([np.array([7.0, 27.5, 23.0]) + 10.5*(math.sin(math.radians(f))*np.array([1.0, 0, 0]) + (1-math.cos(math.radians(f)))*_AU_T) for f in range(0, 91, 6)] +
                 [np.array([17.5, 26.334, 36.3])])
AUD_R = np.array([3.0]*len(AUD_D))
def au_plug_dist(x, u, d):
    """Abstand zum Cinch-Stecker (gerader Zylinder Ø10, x -19..7, Achse u 27.5 / d 23), ausserhalb positiv."""
    dx = np.maximum(np.maximum(-19.0 - x, x - 7.0), 0.0); dr = np.maximum(np.hypot(u - 27.5, d - 23.0) - 5.0, 0.0)
    return np.hypot(dx, dr)
def box_pts(b, step=1.0):
    xs = np.linspace(b[0], b[1], max(2, int((b[1]-b[0])/step)+1)); us = np.linspace(b[2], b[3], max(2, int((b[3]-b[2])/step)+1)); ds = np.linspace(b[4], b[5], max(2, int((b[5]-b[4])/step)+1))
    G = np.array(np.meshgrid(xs, us, ds, indexing='ij')).reshape(3, -1).T
    edge = (G[:, 0] == b[0]) | (G[:, 0] == b[1]) | (G[:, 1] == b[2]) | (G[:, 1] == b[3]) | (G[:, 2] == b[4]) | (G[:, 2] == b[5])
    return G[edge]
# ---- Hindernisse ----
def seg_dist(P, A, B):
    d = B - A; l2 = float(d @ d); t = np.clip(((P-A) @ d)/l2, 0, 1)
    return np.linalg.norm(P - (A + t[:, None]*d), axis=1)
def poly_sd(Y, Z, poly):
    """vorzeichenbehafteter Abstand zu konvexem Polygon (aussen positiv)."""
    P = np.stack([Y, Z], 1); n = len(poly); dmin = np.full(len(Y), 1e9); inside = np.ones(len(Y), bool)
    cx = sum(p[0] for p in poly)/n; cz = sum(p[1] for p in poly)/n
    for i in range(n):
        A = np.array(poly[i], float); B = np.array(poly[(i+1) % n], float)
        dmin = np.minimum(dmin, seg_dist(P, A, B))
        e = B - A; nrm = np.array([e[1], -e[0]]); nrm /= np.linalg.norm(nrm)
        if nrm @ (np.array([cx, cz]) - A) > 0: nrm = -nrm
        inside &= (P - A) @ nrm <= 0
    return np.where(inside, -dmin, dmin)
Y_IN_ZT = cc.inner_y(cc.ZT)
def plate_polys(n_in, b_in):
    """Polygone (y,z) der Platte beim Querschnitt x: Vorderwand und Decke ausserhalb der Kerbe, hinter der Kerbe nur die Decke; Stahlblock und Deckel ab y 44.2."""
    if not n_in:
        polys = [[(cc.front_y(cc.ZB), cc.ZB), (cc.front_y(cc.ZT), cc.ZT), (cc.inner_y(cc.ZT), cc.ZT), (cc.inner_y(cc.ZB), cc.ZB)],
                 [(cc.front_y(cc.ZT), cc.ZT), (187.0, cc.ZT), (187.0, cc.Z_CEIL), (cc.inner_y(cc.Z_CEIL), cc.Z_CEIL)]]
    else:
        polys = [[(Y_IN_ZT + 7.0, cc.Z_CEIL), (187.0, cc.Z_CEIL), (187.0, cc.ZT), (Y_IN_ZT + 7.0, cc.ZT)]]   # Decke hinter der Kerbe
    if b_in: polys.append([(cc.Y_COVER, cc.Z_FL), (187.0, cc.Z_FL), (187.0, cc.Z_CEIL), (cc.Y_COVER, cc.Z_CEIL)])    # Stahlblock
    return polys
_PP = {}
def plate_polys_c(n_in, b_in):
    if (n_in, b_in) not in _PP: _PP[(n_in, b_in)] = plate_polys(n_in, b_in)
    return _PP[(n_in, b_in)]
_OTH = {}
def others_for(a):
    if a not in _OTH:
        _OTH[a] = [('Kabel ' + k, np.array(cc.seg_pts(cc.path(k, a), 3.0)), rk) for k, rk in (('audio', 3.0), ('board', 2.5))]
    return _OTH[a]
CHEEK = [(-11.0, 0.5), (-8.0, 19.7), (31.7, 19.0), (12.0, 2.5), (0.0, 0.5)]   # Huelle der Wange (y,z), x 79.9..90.9 (konservativ)

def margins(P, r, route, a, others, plug_n=0, plug_box=None):
    """Abstaende je Teil an Punkten P (n,3); die ersten plug_n Punkte gehoeren zum starren Stecker (r gilt dort dicker: 3.5 in der Ebene)."""
    pt, vec, to_D = frame(a); x, y, z = P[:, 0], P[:, 1], P[:, 2]
    rr = np.full(len(P), r); rr[:plug_n] = max(r, PLUG_T/2)
    m = {}
    m['Tisch'] = z - rr - R_TAB
    pm = np.full(len(P), 1e9)
    notch = NOTCH[route]
    gn = (x >= notch[0]) & (x <= notch[1]); gb = (x >= -68.6) & (x <= 97.4)
    for n_in in (False, True):
        for b_in in (False, True):
            sel = (gn == n_in) & (gb == b_in)
            if not sel.any(): continue
            for poly in plate_polys_c(n_in, b_in): pm[sel] = np.minimum(pm[sel], poly_sd(y[sel], z[sel], poly))
    # Plattenrand in x (Plattenbreite +-119.5), Wange
    pm = np.where(np.abs(x) > cc.BX_SIDE + 5, 1e9, pm)
    m['Platte'] = pm - rr - R_OTH
    cm = poly_sd(y, z, CHEEK) - rr - R_OTH
    m['Wange'] = np.where((x >= 79.9 - rr) & (x <= 90.9 + rr), cm, 1e9)
    xd, u, d = to_D(P)
    m['Anzeige'] = np.where((u > -5) & (np.abs(x) < 120), d - rr - 11.0 - R_OTH, 1e9)
    # Gehaeuse
    cav = -np.max([nu*u + nd*d - c for nu, nd, c in H_CAV], 0)       # Abstand nach innen (positiv im Hohlraum)
    inside_c = (cav >= 0) & (np.abs(x) <= H_XI)
    outer = np.max([nu*u + nd*d - c for nu, nd, c in H_OUT], 0)      # >0 aussen
    outside = (outer > 0) | (np.abs(x) > H_XO)
    w = WINDOW[route]; inwin = (x >= w[0]+rr) & (x <= w[1]-rr) & (u >= w[2]+rr) & (u <= w[3]-rr) & (d > 30.0)
    hm = np.where(inside_c, np.minimum(cav, H_XI - np.abs(x)) - rr - R_OTH, np.where(outside, np.maximum(outer, np.abs(x) - H_XO) - rr - R_OTH, -rr - R_OTH - np.maximum(-cav, 0.0)))
    # Fenster: Wandmaterial frei; im Hohlraum bleibt der Abstand zu den uebrigen Waenden (hier nur Rand des Fensters)
    wm = np.minimum.reduce([x - w[0] - rr, w[1] - x - rr, u - w[2] - rr, w[3] - u - rr]) - R_OTH
    m['Gehaeuse'] = np.where(inwin, wm, hm)
    # Pi-Platine und Stapel (u >= 45.5, x -42.5..42.5 bzw. DSI-Band bis x 70), UGREEN-Tasche (x -62..-18, u 14.5..40.5, d 14..35): freie Kabel bleiben davor
    incav = (d < 33.8 + 0.5) & (np.abs(x) < H_XI)
    pim = np.where(incav & (u > 40.0), (UC_FACE - 0.3) - (u + rr) , 1e9); pim[:plug_n] = 1e9
    m['Pi'] = np.where((x > -42.5 - rr) & (x < 72.0 + rr) & (d > 14.0 - rr), pim, 1e9)
    m['UGREEN'] = np.where((x > -62 - rr) & (x < -18 + rr), np.maximum.reduce([-62.0 - x, x + 18.0, 14.5 - u, u - 40.5, 14.0 - d, d - 35.0]) - rr - R_OTH, 1e9)
    keep = np.ones(len(P), bool); keep[:plug_n] = False                        # freies Kabel: Kugel r; der starre Stecker wird als Quader geprueft
    Pk = np.stack([xd, u, d], 1)[keep]
    ad = np.sqrt(((Pk[:, None, :] - AUD_D[None, :, :])**2).sum(2)) - AUD_R[None, :] - rr[keep][:, None] - R_OTH
    adm = np.minimum(ad.min(1), au_plug_dist(Pk[:, 0], Pk[:, 1], Pk[:, 2]) - rr[keep] - R_OTH) if keep.any() else np.array([1e9])
    if plug_box is not None:
        B = box_pts(plug_box)
        db = np.sqrt(((B[:, None, :] - AUD_D[None, :, :])**2).sum(2)).min(1) - 3.0
        adm = np.append(adm, min((au_plug_dist(B[:, 0], B[:, 1], B[:, 2])).min(), db.min()) - R_OTH)
    m['Audio im Gehaeuse'] = adm
    for name, Q, rq in others:
        dmin = np.sqrt(((P[:, None, :] - Q[None, :, :])**2).sum(2)).min(1)
        m[name] = dmin - rq - rr - R_OTH
    return m

# ---- kinematischer Weg ----
def rot(h, n, th):  # Drehung von h um die Achse (h x n) zu n hin
    return h*math.cos(th) + n*math.sin(th)
def build(S, h0, R, Lp_vec_end, params, a):
    """S = Steckerende (frei), h0 Richtung. params: L1,th1,ps1,L2,th2,ps2,L3. Letzter Bogen zwingend nach +x; danach gerade bis x = 112."""
    L1, th1, ps1, L2, th2, ps2, L3 = params
    P = [S.copy()]; h = h0.copy(); pos = S.copy()
    def ref(h):
        up = np.array([0, 0, 1.0]); n1 = up - (up @ h)*h
        if np.linalg.norm(n1) < 1e-6: n1 = np.array([0, 1.0, 0]) - (np.array([0, 1.0, 0]) @ h)*h
        n1 /= np.linalg.norm(n1); n2 = np.cross(h, n1); return n1, n2
    def straight(L):
        nonlocal pos
        if L <= 1e-9: return
        n = max(1, int(math.ceil(L)));
        for i in range(1, n+1): P.append(pos + h*L*i/n)
        pos = pos + h*L
    def arc(th, ps):
        nonlocal pos, h
        if abs(th) < 1e-9: return
        n1, n2 = ref(h); dirn = n1*math.cos(ps) + n2*math.sin(ps)
        c = pos + R*dirn; k = max(2, int(math.ceil(R*abs(th))))
        for i in range(1, k+1):
            t = th*i/k; P.append(pos + R*(h*math.sin(t) + dirn*(1-math.cos(t))))
        pos = pos + R*(h*math.sin(th) + dirn*(1-math.cos(th))); h = h*math.cos(th) + dirn*math.sin(th); h /= np.linalg.norm(h)
    straight(L1); arc(th1, ps1); straight(L2); arc(th2, ps2); straight(L3)
    # letzter Bogen nach +x
    tx = np.array([1.0, 0, 0]); cosang = float(np.clip(h @ tx, -1, 1)); th3 = math.acos(cosang)
    if th3 > 1e-6:
        nrm = tx - cosang*h; nrm /= np.linalg.norm(nrm)
        c = pos + R*nrm; k = max(2, int(math.ceil(R*th3)))
        for i in range(1, k+1):
            t = th3*i/k; P.append(pos + R*(h*math.sin(t) + nrm*(1-math.cos(t))))
        pos = pos + R*(h*math.sin(th3) + nrm*(1-math.cos(th3))); h = tx
    if pos[0] < 112: 
        n = int(math.ceil(112 - pos[0])); 
        for i in range(1, n+1): P.append(pos + tx*(112 - pos[0])*i/n)
    return np.array(P)

def evaluate(route, a, d, Lp, params, extra=None):
    R = 4*d; r = d/2; S, h0 = route_start(route, Lp, a)
    if route == 'E': pass
    pt, vec, _ = frame(a)
    # starrer Stecker: Punkte von der Anschlussflaeche bis S (in der Achse) zaehlen als Stecker
    Sface = S - h0*Lp if route in ('E', 'D1', 'AR', 'AL') else S
    n_pl = int(Lp) + 1
    plug = np.array([Sface + h0*Lp*i/n_pl for i in range(n_pl+1)])
    P = build(S, h0, R, None, params, a)
    full = np.vstack([plug, P])
    others = others_for(a)
    m = margins(full, r, route, a, others, plug_n=len(plug))
    # Ziel: Ende in der Frontbucht (y vor Block, z unter Decke, ueber Tisch), bei x = 100..112 (nach der Wange)
    end = P[-1]
    zone = P[(P[:, 0] > 98)]
    gy = (cc.Y_COVER - 0.3 - r) - zone[:, 1] if len(zone) else np.array([-5.0])
    gz = (cc.Z_CEIL - 0.5 - r) - zone[:, 2] if len(zone) else np.array([-5.0])
    gf = (zone[:, 1] - (cc.inner_y(np.minimum(zone[:, 2] + r, cc.ZT)) + r + 0.5)) if len(zone) else np.array([-5.0])
    m['Ziel'] = np.array([min(gy.min(), gz.min(), gf.min())])
    worst = {k: float(v.min()) for k, v in m.items()}
    lim = min(worst, key=worst.get)
    return worst[lim], lim, worst, P, full

LO = np.array([0, 0, -math.pi, 0, 0, -math.pi, 0]); HI = np.array([45, math.pi, math.pi, 60, math.pi, math.pi, 60])
def _es(f, p, v, rng, iters, sig0):
    sig = sig0.copy(); succ = 0
    for it in range(iters):
        q = np.clip(p + rng.normal(0, 1, 7)*sig, LO, HI); vq = f(q)
        if vq >= v: p, v = q, vq; sig *= 1.5
        else: sig *= 0.9
        sig = np.clip(sig, (HI-LO)*0.002, (HI-LO)*0.4)
    return p, v
def optimise(route, a, d, Lp, seed=0, n_starts=40, it_start=500, it_fin=2500, start=None):
    """Beste gefundene Linie: viele Zufallsstarts, (1+1)-ES mit Schrittweitenregel, die besten drei weiter verfeinert."""
    rng = np.random.default_rng(seed)
    def f(p):
        try: return evaluate(route, a, d, Lp, p)[0]
        except Exception: return -1e9
    pool = []
    if start is not None:
        for st in start: pool.append(_es(f, np.array(st, float), f(np.array(st, float)), rng, it_start, (HI-LO)*0.05))
    for _ in range(n_starts):
        p = LO + (HI-LO)*rng.random(7); pool.append(_es(f, p, f(p), rng, it_start, (HI-LO)*0.15))
    pool.sort(key=lambda t: -t[1]); res = (-1e9, None)
    for p, v in pool[:3]:
        p, v = _es(f, p, v, rng, it_fin, (HI-LO)*0.05)
        if v > res[0]: res = (v, p)
    v, p = res
    return evaluate(route, a, d, Lp, p) + (p,)

# ---- Schablone (feste Form fuer alle Winkel, wie cable_check.py): Stecker, Bogen im Gehaeuse (R) zur Rueckwand, dann im Tischsystem Austritt -> gerade a -> Ecke (x_aus, yq, zq) -> quer nach +x ----
H0 = {'E': (0, -1, 0), 'AL': (-1, 0, 0), 'AR': (1, 0, 0), 'D1': (0, 0, 1)}
def plug_box(route, Lp):
    """Stecker (11 x 7, Lp lang) als Quader im D-System (x0,x1,u0,u1,d0,d1): E: breit in x; D1: breit in x, dick in u; AL/AR: breit in u, dick in d."""
    hw, ht = PLUG_W/2, PLUG_T/2
    if route == 'E':   return (UC_CX-hw, UC_CX+hw, UC_FACE-Lp, UC_FACE, UC_DC-ht, UC_DC+ht)
    if route == 'D1': d0 = PI_D0+PI_PCB+0.2+14; return (UC_CX-hw, UC_CX+hw, UC_FACE-7.0-ht, UC_FACE-7.0+ht, d0, d0+Lp)
    u0 = UC_FACE-7.5
    if route == 'AR': return (UC_CX+6, UC_CX+6+Lp, u0-hw, u0+hw, UC_DC-ht, UC_DC+ht)
    return (UC_CX-6-Lp, UC_CX-6, u0-hw, u0+hw, UC_DC-ht, UC_DC+ht)
def d_part(route, Lp, d, Phi):
    """Gehaeuseteil im D-System (x,u,d): Stecker (gerade, Lp), Bogen R um die Richtung +d bis Phi (oder bis zur Rueckwand d = HD), Gerade zur Rueckwand. Gibt Punkte, Austrittsrichtung zurueck."""
    R = 4*d; h0 = np.array(H0[route], float); nd = np.array([0, 0, 1.0])
    if route == 'E':   S0 = np.array([UC_CX, UC_FACE, UC_DC])
    elif route == 'D1': S0 = np.array([UC_CX, UC_FACE-7.0, PI_D0+PI_PCB+0.2+14])
    elif route == 'AR': S0 = np.array([UC_CX+6, UC_FACE-7.5, UC_DC])
    else:              S0 = np.array([UC_CX-6, UC_FACE-7.5, UC_DC])
    pts = [S0 + h0*Lp*i/int(Lp+1) for i in range(int(Lp+1)+1)]; n_plug = len(pts)
    S = S0 + h0*Lp; h = h0.copy()
    if route != 'D1':
        k = max(2, int(math.ceil(R*Phi)))
        for i in range(1, k+1):
            t = Phi*i/k; q = S + R*(h0*math.sin(t) + nd*(1-math.cos(t)))
            if q[2] > HD: break
            pts.append(q); last_t = t
        else: last_t = Phi
        S = pts[-1]; h = h0*math.cos(last_t) + nd*math.sin(last_t)
    if h[2] <= 1e-6: raise ValueError('erreicht die Rueckwand nicht')
    L = (HD - S[2])/h[2]
    for i in range(1, int(L)+1): pts.append(S + h*i)
    X0 = S + h*L; pts.append(X0)
    return np.array(pts), n_plug, X0, h/np.linalg.norm(h)
def template_eval(route, a, d, Lp, Phi, a_s, yq, zq, x_lane=112.0):
    R = 4*d; r = d/2
    Dp, n_plug, X0, hD = d_part(route, Lp, d, Phi); pt, vec, to_D = frame(a)
    Pt = np.array([pt(*q) for q in Dp]); X0t = pt(*X0); ht = vec(*hD); ht /= np.linalg.norm(ht)
    A = X0t + ht*a_s; C = (X0t[0], yq, zq)
    poly = cc.fillet(([tuple(X0t), tuple(A)] if a_s > 0 else [tuple(X0t)]) + [C, (x_lane, yq, zq)], R)
    Tp = np.array(cc.seg_pts(poly, 1.0))
    full = np.vstack([Pt, Tp[1:]])
    m = margins(full, r, route, a, others_for(a), plug_n=n_plug, plug_box=plug_box(route, Lp))
    zone = Tp[Tp[:, 0] > 98]
    gy = (cc.Y_COVER - 0.3 - r) - zone[:, 1]; gz = (cc.Z_CEIL - 0.5 - r) - zone[:, 2]
    gf = zone[:, 1] - (cc.inner_y(np.minimum(zone[:, 2] + r, cc.ZT)) + r + 0.5)
    m['Ziel'] = np.array([min(gy.min(), gz.min(), gf.min())])
    worst = {k: float(v.min()) for k, v in m.items()}; lim = min(worst, key=worst.get)
    return worst[lim], lim, worst, full, cc.plen(poly)
def template_search(route, d, Lp, alphas=ALPHAS, grid=None, fine=False, sweep=False):
    """Raster ueber (Phi, a, yq, zq); je Winkel gleiche Form. Ziel: groesster kleinster Abstand ueber alle Winkel, Laengenspanne <= 12."""
    r = d/2; best = (-1e9, None)
    Phis = [None] if route == 'D1' else [math.radians(x) for x in ((55, 60, 65, 70, 75, 80, 85, 90, 100, 110) if fine else (60, 70, 80, 90, 100, 110, 125) if sweep else (60, 75, 90, 105, 120, 140))]
    for Phi in Phis:
        for a_s in ((0, 2, 4, 6, 9) if fine else (0, 3, 7) if sweep else (0, 3, 6, 9, 12, 16, 20)):
            for yq in (range(16, 41, 1) if fine else range(18, 41, 2) if sweep else range(14, 41, 2)):
                for zq in ([r+R_TAB+k for k in (0, 1.5, 3, 4.5, 6, 8)] if sweep else [r+R_TAB+(1.0 if fine else 1.5)*k for k in range(0, 12)]):
                    vs = []; lens = []; ok = True
                    for a in alphas:
                        try: v, lim, w, full, L = template_eval(route, a, d, Lp, Phi if Phi is not None else 0.0, a_s, yq, zq)
                        except (AssertionError, ValueError, IndexError): ok = False; break
                        vs.append((v, lim)); lens.append(L)
                    if not ok: continue
                    span = max(lens) - min(lens)
                    sc = min(v for v, _ in vs) - (0.3*max(0.0, span-12.0))
                    if sc > best[0]: best = (sc, dict(Phi=Phi, a_s=a_s, yq=yq, zq=zq, vs=vs, span=span, lens=lens))
    return best

LP_LIST = (8, 10, 12, 14, 15, 16, 17, 18, 19, 20, 22, 25, 28, 30, 35); D_LIST = (3.0, 3.4, 3.8, 4.2, 4.6, 5.0, 6.0)
def _cell(args):
    route, d, Lp = args
    sc, b = template_search(route, d, Lp, sweep=True)
    return route, d, Lp, sc, (None if b is None else dict(Phi=b['Phi'], a_s=b['a_s'], yq=b['yq'], zq=b['zq'], span=b['span'], lim=[x[1] for x in b['vs']], v=[x[0] for x in b['vs']]))
def _refine(args):
    """Lokale Verfeinerung um die beste grobe Form (feineres Raster in Phi, a, yq, zq)."""
    route, d, Lp, p = args
    r = d/2; best = (-1e9, None)
    for dPhi in (-12.5, -10, -7.5, -5, -2.5, 0, 2.5, 5, 7.5, 10, 12.5):
        Phi = None if p['Phi'] is None else p['Phi'] + math.radians(dPhi)
        if p['Phi'] is None and dPhi != 0: continue
        for a_s in sorted({max(0, p['a_s'] + k) for k in (-2, -1, 0, 1, 2)}):
            for yq in [p['yq'] + k for k in (-3, -2, -1, 0, 1, 2, 3)]:
                for zq in [max(r+R_TAB, p['zq'] + k) for k in (-1.0, -0.5, 0, 0.5, 1.0, 2.0)]:
                    vs = []; lens = []; ok = True
                    for a in ALPHAS:
                        try: v, lim, w, full, L = template_eval(route, a, d, Lp, Phi if Phi is not None else 0.0, a_s, yq, zq)
                        except (AssertionError, ValueError, IndexError): ok = False; break
                        vs.append((v, lim)); lens.append(L)
                    if not ok: continue
                    span = max(lens) - min(lens); sc = min(v for v, _ in vs) - 0.3*max(0.0, span-12.0)
                    if sc > best[0]: best = (sc, dict(Phi=Phi, a_s=a_s, yq=yq, zq=zq, span=span, lim=[x[1] for x in vs], v=[x[0] for x in vs], lens=lens))
    return route, d, Lp, best[0], best[1]
def sweep(routes):
    import json, os
    from multiprocessing import Pool
    res = json.load(open('uc_sweep_result.json')) if os.path.exists('uc_sweep_result.json') else {}
    with Pool(4) as pool:
        for route in routes:
            cells = [(route, d, Lp) for d in D_LIST for Lp in LP_LIST if '%s|%s|%s' % (route, d, Lp) not in res]
            for r_, d, Lp, sc, b in pool.imap_unordered(_cell, cells):
                res['%s|%s|%s' % (r_, d, Lp)] = [sc, b]
            json.dump(res, open('uc_sweep_result.json', 'w'), indent=0); print('grob fertig', route, flush=True)
        ref = {}
        for route in routes:
            cells = [(route, d, Lp, res['%s|%s|%s' % (route, d, Lp)][1]) for d in D_LIST for Lp in LP_LIST
                     if res['%s|%s|%s' % (route, d, Lp)][1] is not None and -2.0 <= res['%s|%s|%s' % (route, d, Lp)][0]]
            for r_, d, Lp, sc, b in pool.imap_unordered(_refine, cells):
                ref['%s|%s|%s' % (r_, d, Lp)] = [sc, b]
            json.dump(ref, open('uc_sweep_refined.json', 'w'), indent=0); print('fein fertig', route, flush=True)
    return res

def bounds(d=DEF['d'], Lp=DEF['Lp']):
    """Geschlossene Schranken der einfachen Formen (Kabelmitte, Ebene y-z, Biegung R = 4 d), unabhaengig von der Suche."""
    R = 4*d; r = d/2; out = []
    for a in ALPHAS:
        pt, vec, _ = frame(a)
        # E: Steckerende bei u = 44.5 - Lp, Kehre in der Ebene bis waagerecht (+y): tiefster Punkt z_P - R (1 + cos a); verlangt >= r + R_TAB
        zP = pt(UC_CX, UC_FACE-Lp, UC_DC)[2]; e_bot = zP - R*(1+math.cos(math.radians(a)))
        # E im Gehaeuse: Bogen auf +d endet bei u = 44.5 - Lp - R; flache Rueckwand erst ab u 15.5 (darunter Facette zur Drehachse)
        e_u = UC_FACE - Lp - R
        # D1: Stecker +d, Ende bei (u 37.5, d 31.6 + Lp); Bogen R bis waagerecht: Absenkung R (1 - cos(90 - a)); verlangt z >= r + R_TAB
        zD = pt(UC_CX, UC_FACE-7.0, PI_D0+PI_PCB+0.2+14+Lp)[2]; d_bot = zD - R*(1-math.sin(math.radians(a)))
        # groesste Steckerlaenge D1 (z-Schranke): zD(Lp) = zD0 - cos(a) (Lp - Lp0)
        d_lp = Lp + (zD - R*(1-math.sin(math.radians(a))) - (r+R_TAB))/math.cos(math.radians(a))
        e_lp = UC_FACE - 15.5 - R - r
        out.append((a, e_bot - (r+R_TAB), e_u, e_lp, d_bot - (r+R_TAB), d_lp))
    return out

if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'defaults'
    if mode == 'bounds':
        for a, eb, eu, elp, db, dlp in bounds(): print(f'{a}: E Kehre in der Ebene: Abstand Tisch {eb:.1f}; E Bogen endet bei u {eu:.1f} (Wand erst ab 15.5): Lp <= {elp:.1f}; D1 Abstand Tisch {db:.1f}, Lp <= {dlp:.1f}')
    if mode == 'sweep': sweep(sys.argv[2].split(',') if len(sys.argv) > 2 else ['AL', 'E', 'D1', 'AR'])
    if mode == 'tmpl':
        for route in sys.argv[2].split(','):
            sc, b = template_search(route, DEF['d'], DEF['Lp'], fine=len(sys.argv) > 3); print(route, round(sc, 2), b, flush=True)
    if mode == 'defaults':
        for route in ('E', 'D1', 'AR', 'AL'):
            for a in ALPHAS:
                v, lim, worst, P, full, p = optimise(route, a, DEF['d'], DEF['Lp'])
                print(route, a, f'{v:6.2f}', lim, {k: round(x, 1) for k, x in worst.items() if x < 50}, flush=True)
