#!/usr/bin/env python3
"""Standsicherheit v7.7 (Fussplatte, 3 Hauptstaebe plus Zusatzstahl 25 x 12 x 72 links): Kippen und Rutschen (10 N am oberen Glasrand) und Klemmung um die Drehachse.
Statisch, 2D (Schnitt y-z). Liest Masse und Schwerpunkt aus stl/asm_pose/*.stl (Rueckwand im Displaysystem, Platte/Deckel/Strebe im Tischsystem).
Aufruf: python3 stability.py [v8.7]   (Standard v9; Parameter unten spiegeln enclosure.scad)"""
import math, os
import numpy as np
import hook_check
here = os.path.dirname(os.path.abspath(__file__))
zp, u_p, d_p = 10.5, 13.0, 26.0
glass_h = 147.0
y_r, foot_d = 187.0, 13.0                         # v7: Hinterkante der Platte, Gummifuesse
foot_front_y, foot_rear_y = 62.0, y_r - 10        # Fussmitten (x = +-106)
R_t, a_m = 10.5, 52.5
rho, fill = 1.24e-3, 0.85          # PLA g/mm3, wirksamer Fuellfaktor (4 Wandlinien, 15 % Gyroid)
m_display, m_pi = 450.0, 60.0      # g: Display samt Glas und Platte, Pi mit Bolzen
m_kb = 15.0                        # die Schnittstellenplatine auf dem GPIO (im Gehaeuse, bei u 98, d 30)
m_base_misc = 120.0                # im Sockel: Kabel in Bucht und Zonen, 2 x KFV 60 (ohne ANNAX-Stecker), USB-A-Buchse, Schrauben/Einsaetze (Schaetzung)
rho_st = 7.85e-3
bar_w, bar_t, bar_l, rows = 40.0, 12.0, 175.0, (45.0, 93.6, 136.0)   # Flachstahl 40 x 12 x 175 (Nennmass), drei Reihen (Taschen 41.2 tief, vorn bei row)
m_bar = bar_w*bar_t*bar_l*rho_st
W_v7 = [(f'Stahl Reihe {i+1}', m_bar, (y0 + 41.2/2, 4.8 + bar_t/2)) for i, y0 in enumerate(rows)]
xs_w, xs_t, xs_l = 25.0, 12.0, 72.0                                  # v7.7: Zusatzstahl links (Tasche x -116.4..-90.0, y 99.1..174.1, an die hintere Wand geschoben)
m_xs = xs_w*xs_t*xs_l*rho_st
W_xs = [('Stahl links 25x12x72', m_xs, (174.1 - 0.1 - xs_l/2, 4.8 + xs_t/2))]
W_fin = W_v7 + W_xs
WSETS = (('ohne', []), ('2 Leisten (vorn)', W_v7[:2]), ('2 Leisten (hinten)', W_v7[1:]), ('3 Leisten', W_v7), ('3 Leisten + links', W_fin))
F, mu = 10.0, 0.6                   # Last in N, Reibung Gummi/Tisch (Annahme, Basis); mu 0.7 (selbstklebende Silikonfuesse Ø13 x 4, Shore A 50..60, auf Holz/Kunststoff trocken) wird zusaetzlich gerechnet
MU_GRIP = 0.7
g = 9.81e-3
st_uh, st_dh, st_L, zl_foot = hook_check.st_uh, hook_check.st_dh, hook_check.st_L, hook_check.zl_foot

def stl_vc(path):
    v = np.array([[float(x) for x in l.split()[1:]] for l in open(path) if l.strip().startswith('vertex')]).reshape(-1,3,3)
    c = np.einsum('ij,ij->i', v[:,0], np.cross(v[:,1], v[:,2]))
    vol = c.sum()/6
    com = (c[:,None]*(v[:,0]+v[:,1]+v[:,2])/4).sum(0)/(6*vol)
    return abs(vol), com
# Standard seit 2026-11-27 (#115): v9, die Rueckwand kommt aus stl/v9/asm_pose (Rueckwand + Deckel links + Glasrahmen, ./export_stl.sh; Runde 9 ohne Seitenloch-Deckel);
# python3 stability.py v8.7 rechnet den alten Stand (braucht erst ./export_stl.sh v8.7: stl/asm_pose/rueckwand_asm.stl und bracket_asm.stl). Sockelteile in beiden Faellen aus stl/asm_pose.
import sys
LAYOUT = 'v8.7' if 'v8.7' in sys.argv[1:] else 'v9'
if LAYOUT == 'v9': foot_rear_y, foot_d = 176.3, 12.0   # v9: die vier grossen Fuesse Ø12 des Bodendeckels (cov9_feet in enclosure.scad, hintere Mitte y 176.3)
RW_ASM = os.path.join(here, 'stl/v9/asm_pose' if LAYOUT == 'v9' else 'stl/asm_pose', 'rueckwand_asm.stl')
BR_ASM = os.path.join(here, 'stl/v9/asm_pose' if LAYOUT == 'v9' else 'stl/asm_pose', 'bracket_asm.stl')   # v9: Strebenhalter Runde 13; v8.7: ./export_stl.sh v8.7 schreibt Rueckwand und Halter nach stl/asm_pose
P = {n: stl_vc(RW_ASM if n == 'rueckwand_asm' else BR_ASM if n == 'bracket_asm' else os.path.join(here, 'stl/asm_pose', n+'.stl')) for n in ('rueckwand_asm','plate_asm','cover_asm','strut_asm','bracket_asm','rail_r_asm','rail_l_asm')}
m = {n: P[n][0]*rho*fill for n in P}
def Yd(u,d,a): a=math.radians(a); return (u-u_p)*math.cos(a)+(d-d_p)*math.sin(a)
def Zd(u,d,a): a=math.radians(a); return zp+(u-u_p)*math.sin(a)-(d-d_p)*math.cos(a)

def bodies(a, W):
    rw = P['rueckwand_asm'][1]   # (x, u, zl=-d)
    disp = [('Display', m_display, (Yd(glass_h/2, 5, a), Zd(glass_h/2, 5, a))),
            ('Rueckwand', m['rueckwand_asm'], (Yd(rw[1], -rw[2], a), Zd(rw[1], -rw[2], a))),
            ('Halter', m['bracket_asm'], (Yd(P['bracket_asm'][1][1], -P['bracket_asm'][1][2], a), Zd(P['bracket_asm'][1][1], -P['bracket_asm'][1][2], a))),
            ('Pi', m_pi, (Yd(73.5, 20, a), Zd(73.5, 20, a))),
            ('Platine', m_kb, (Yd(98, 30, a), Zd(98, 30, a)))]
    base = [('Schienen', m['rail_r_asm']+m['rail_l_asm'], (0.5*(P['rail_r_asm'][1][1]+P['rail_l_asm'][1][1]), 0.5*(P['rail_r_asm'][1][2]+P['rail_l_asm'][1][2]))),
            ('Platte', m['plate_asm'], (P['plate_asm'][1][1], P['plate_asm'][1][2])),
            ('Deckel unten', m['cover_asm'], (P['cover_asm'][1][1], P['cover_asm'][1][2])),
            ('Kabel, KFV 60, USB-A', m_base_misc, (110.0, 9.0))]
    base += [(nm, mm, pt) for nm, mm, pt in W]
    st = [('Strebe', m['strut_asm'], (0.0, 0.0))]
    return disp, base

def support_edges(a):
    yc = R_t*math.sin(math.radians(a - a_m))              # Spitze der Display-Puffer
    return yc - 4.0, foot_rear_y + foot_d/2

def case(a, W, name, ux, uz, P_pt):
    disp, base = bodies(a, W)
    items = disp + base
    W = sum(mm for _,mm,_ in items)*g
    yf, yr = support_edges(a)
    Mw_r = sum(mm*g*(yr - p[0]) for _,mm,p in items)          # stabilisierend um die hintere Kante (>0)
    Mw_f = sum(mm*g*(p[0] - yf) for _,mm,p in items)          # stabilisierend um die vordere Kante (>0)
    tau_r = (P_pt[0]-yr)*uz - P_pt[1]*ux                        # Moment je N um hintere Kante, negativ = kippt nach hinten
    tau_f = -((P_pt[0]-yf)*uz - P_pt[1]*ux)                     # Moment je N um vordere Kante, negativ = kippt nach vorn
    Ft = min([Mw_r/(-tau_r) if tau_r < 0 else 1e9, Mw_f/(-tau_f) if tau_f < 0 else 1e9])
    den = abs(ux) + mu*uz
    Fs = mu*W/den if den > 1e-9 else 1e9
    return W/g/1000*1000, Ft, Fs

def pivot_check(a, n):
    disp, base = bodies(a, [])
    Mg = sum(mm*g*p[0] for _,mm,p in disp)            # Gewichtsmoment um die Drehachse: schliessend (Display kippt nach hinten, alpha sinkt)
    T = (Yd(glass_h, 0, a), Zd(glass_h, 0, a))
    nx, nz = -math.sin(math.radians(a)), math.cos(math.radians(a))   # Glasnormale nach aussen (y,z)
    res = {}
    for name, (ux, uz) in (('Druck auf Glas', (-nx, -nz)), ('Zug am Glas', (nx, nz)), ('10 N nach unten', (0, -1)), ('10 N nach oben', (0, 1))):
        tx = (T[0]*uz - (T[1]-zp)*ux)*F - Mg           # x-Moment: negativ = schliessend, positiv = oeffnend
        res[name] = tx
    return res, T

# Stuetze: Kraft bei Schliessmoment
def strut_force(a, M_close):
    hy, hz = Yd(st_uh, st_dh, a), Zd(st_uh, st_dh, a)
    fy = hy + math.sqrt(st_L**2 - (zl_foot-hz)**2)
    dy, dz = fy-hy, zl_foot-hz; L = math.hypot(dy, dz)
    lever = abs(hy*dz - (hz-zp)*dy + 0.0)/L if False else abs((hy-0)*dz - (hz-zp)*dy)/L
    return M_close/lever, lever, (fy, zl_foot), math.degrees(math.atan2(-dz, dy))

if __name__ == '__main__':
    for n_,mm in m.items(): print(f'{n_}: Masse {mm:.0f} g (STL-Volumen x {rho*1000:.2f} g/cm3 x {fill}), Schwerpunkt {np.round(P[n_][1],1)}')
    print(f'Last {F:.0f} N, mu Gummi/Tisch {mu}. Stuetzkanten: vorn = Display-Puffer, hinten = hintere Sockelfuesse')
    print('\nKippen / Rutschen: Grenzkraft in N (Faktor = Grenzkraft / 10 N, >1 = sicher). Pflichtfaelle: Druck normal auf das Glas und 10 N senkrecht nach unten am oberen Glasrand; Zusatzfaelle: Zug am Glas und 10 N nach oben')
    print('Gewichte        | a  | Masse g | Pflicht: Faktor (Fall) | Zusatz: Faktor (Fall)')
    cases = lambda a: (('Druck auf Glas', (math.sin(math.radians(a)), -math.cos(math.radians(a))), 1), ('10 N nach unten', (0,-1), 1), ('Zug am Glas', (-math.sin(math.radians(a)), math.cos(math.radians(a))), 0), ('10 N nach oben', (0,1), 0))
    wreq = wext = 1e9
    wfin = 1e9; wfin3 = 1e9
    for wl, W in WSETS:
        for a in (40,45,50,55,60,65):
            T = (Yd(glass_h,0,a), Zd(glass_h,0,a))
            req, ext = [], []
            for nm,(ux,uz),r in cases(a):
                M, Ft, Fs = case(a, W, nm, ux, uz, T); (req if r else ext).append((min(Ft,Fs)/F, nm, M))
            q, e = min(req), min(ext)
            if wl == 'ohne': wext = min(wext, e[0])
            if wl == '3 Leisten': wfin3 = min(wfin3, e[0])
            if wl == '3 Leisten + links': wfin = min(wfin, e[0]); wreq = min(wreq, q[0])
            print(f'{wl:<15} | {a} | {q[2]:7.0f} | {q[0]:6.1f} ({q[1]}) | {e[0]:6.2f} ({e[1]})')
    print(f'Gewaehlt: 3 Leisten Flachstahl 40 x 12 x {bar_l:.0f} ({3*m_bar:.0f} g, Schwerpunkt y {sum(p[2][0] for p in W_v7)/3:.1f}) plus 1 Stueck 25 x 12 x {xs_l:.0f} links ({m_xs:.0f} g, y {W_xs[0][2][0]:.1f}), zusammen {3*m_bar+m_xs:.0f} g. Kleinster Faktor Pflichtfaelle {wreq:.1f}, Zusatzfaelle (Zug am Glas, 10 N nach oben) {wfin:.2f} (Forderung >= 1.5; nur 3 Leisten {wfin3:.2f}); ohne Gewichte {wext:.2f}')
    assert wfin >= 1.5, 'Zusatzfaelle mit Gewichten unter 1.5'
    mu_base = mu; mu = MU_GRIP; wg = 1e9; wgq = 1e9
    for a in (40,45,50,55,60,65):
        T = (Yd(glass_h,0,a), Zd(glass_h,0,a))
        for nm,(ux,uz),r in cases(a):
            M, Ft, Fs = case(a, W_fin, nm, ux, uz, T)
            if r: wgq = min(wgq, min(Ft,Fs)/F)
            else: wg = min(wg, min(Ft,Fs)/F)
    mu = mu_base
    print(f'Mit Gummifuessen mu {MU_GRIP} (Ø13 x 4 selbstklebend, Silikon/Gummi Shore A 50..60, Mulde Ø13.5 x 1.5 im Deckel): Zug am Glas / 10 N nach oben mindestens {wg:.2f}, Pflichtfaelle {wgq:.1f} (mu {mu_base}: {wfin:.2f} / {wreq:.1f})')
    print('\nStrebe haelt den Winkel (keine Klemmung, Drehachse M5 mit Nyloc nur leicht angezogen). Druck: Display liegt auf der Strebe. Zug: der Haken am Strebenfuss (zwei Flossen im Schlitz der Deckelbloecke) haelt. Momente in Nmm um die Drehachse, negativ = schliessend, positiv = oeffnend (Strebe auf Zug)')
    print(' a  | nur Eigengewicht | Last              | Moment | Strebenkraft / Zustand')
    worst = 0; min_res = 1e9; pull_max = 0
    for a in (40,45,50,55,60,65):
        Mg = sum(mm*g*p[0] for _,mm,p in bodies(a,[])[0])
        res, T = pivot_check(a, 0)
        for nm,tx in res.items():
            if tx < 0:
                Fs_, lev, foot, ang = strut_force(a, -tx); sf = f'{Fs_:5.0f} N (Hebel {lev:.0f} mm, Strebe {ang:.0f} Grad, Druck: untere Hakenwand)'; worst = max(worst, Fs_)
            else:
                Fs_, lev, foot, ang = strut_force(a, tx); cap = hook_check.capacity()['total']; res_ = cap/Fs_; min_res = min(min_res, res_); pull_max = max(pull_max, Fs_)
                sf = f'oeffnend {tx:.0f} Nmm (Eigengewicht {Mg:.0f} Nmm schon abgezogen): Strebe auf Zug {Fs_:.1f} N (Hebel {lev:.0f} mm), Haken haelt: Reserve {res_:.1f} (Kapazitaet {cap:.0f} N)'
            print(f'{a} | {-Mg:8.0f} | {nm:<17} | {tx:7.0f} | {sf}')
    print(f'Groesste Strebenkraft: {worst:.0f} N (Strebe Knicklast ca. 9000 N; Haken: Schlitzwaende senkrecht zur Strebenachse, Kraft ohne Reibung)')
    print(f'Kleinste Reserve im Zugfall (Zug am Glas, 10 N nach oben) mit Haken: {min_res:.1f} bei groesster Strebenzugkraft {pull_max:.1f} N; Forderung >= 1.5')
    assert min_res >= 1.5, 'Haken-Reserve im Zugfall unter 1.5'
    print()
    hook_check.main() if hasattr(hook_check, 'main') else None
    print('Eigengewichtsmoment (Mg, Display+Rueckwand+Pi) ist ueber 40 bis 65 Grad schliessend (negativ): Schwerpunkt liegt hinter/ueber der Drehachse, das Display lehnt sich auf die Strebe.')
