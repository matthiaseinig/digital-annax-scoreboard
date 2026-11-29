#!/usr/bin/env python3
"""Standsicherheit StadionUhr v3: Kippen nach hinten und Rutschen bei 10 N Schub senkrecht auf das Glas an der Glasoberkante.
Statisch, 2D (Schnitt y-z). Liest die Volumina/Schwerpunkte aus stl/asm_pose/*.stl (Einbaulage, Tischebene z=0 = Unterkante Schale).
Aufruf: python3 stability.py   (Parameter unten, sie muessen zu enclosure.scad passen)"""
import math, os
import numpy as np
here = os.path.dirname(os.path.abspath(__file__))
# --- Parameter (Spiegel von enclosure.scad) ---
theta = math.radians(60); b = 108; c = 22
glass_w, glass_h, glass_t, mod_t = 239, 147, 1.1, 10.8
float_h, foot_prot, foot_d = 10, 2.0, 12.7
Z0 = float_h - foot_prot + glass_t*math.cos(theta)
foot_base_y = (34, 78); foot_back_z = (30, 100)
pi_d_lo = mod_t + 6
tray_yf, wplate_w, wt_clr = 30, 34, 0.5
tray_z0 = 2.5 + 0.5 + 2.5
plate_mass_stock = 140.0        # g je Lochplatte 200 x 60 x 2 (Schaetzung des Eigners)
plate_mass = plate_mass_stock * wplate_w/60
rho = 1.27e-3                   # g/mm3 PETG
fill = 0.80                     # wirksamer Fuellfaktor: 2.5 mm Wand = 4 Perimeter (1.8 mm) + 30 % Gyroid im Rest
m_display, m_pi = 450.0, 80.0
F, mu = 10.0, 0.6               # Schub in N, Haftreibung Gummifuss auf Tisch (Annahme)
g = 9.81e-3                     # N je g

def stl_vc(path):
    v = np.array([[float(x) for x in l.split()[1:]] for l in open(path) if l.strip().startswith('vertex')]).reshape(-1,3,3)
    vol = np.einsum('ij,ij->i', v[:,0], np.cross(v[:,1], v[:,2])).sum()/6
    com = (np.einsum('ij,ij->i', v[:,0], np.cross(v[:,1], v[:,2]))[:,None]*(v[:,0]+v[:,1]+v[:,2])/4).sum(0)/(6*vol)
    return abs(vol), com
parts = {}
for n in ('ring_asm','shell_asm'):
    vol, com = stl_vc(os.path.join(here,'stl/asm_pose',n+'.stl')); parts[n] = (vol*rho*fill, com)
Yt = lambda u,d: u*math.cos(theta)+d*math.sin(theta)
Zt = lambda u,d: Z0+u*math.sin(theta)-d*math.cos(theta)
def items(n_plates):
    it = [('Display', m_display, (Yt(glass_h/2, mod_t/2), Zt(glass_h/2, mod_t/2))),
          ('Pi+HAT', m_pi, (Yt(glass_h/2, pi_d_lo+10), Zt(glass_h/2, pi_d_lo+10))),
          ('Ring', parts['ring_asm'][0], (parts['ring_asm'][1][1], parts['ring_asm'][1][2])),
          ('Rueckschale', parts['shell_asm'][0], (parts['shell_asm'][1][1], parts['shell_asm'][1][2]))]
    if n_plates:
        h = n_plates*2
        it.append(('Platten', n_plates*plate_mass, (tray_yf+(wplate_w+wt_clr)/2, tray_z0+0.25+h/2)))
        it.append(('Fach+Deckel', 2*(1.27e-3*0.8)*(206*40*8+206*40*3)*0.5, (tray_yf+19, 6)))   # grob: ca. 100 g
    return it
def pos_frames(it):
    p1 = [(n,m,(y, z+foot_prot)) for n,m,(y,z) in it]
    p2 = [(n,m,(z, b+foot_prot-y)) for n,m,(y,z) in it]
    return p1, p2
nrm = (-math.sin(theta), math.cos(theta))     # Glasnormale nach aussen (Position 1: y,z)
def analyse(items_pos, sup, push_pt, push_dir):
    W = sum(m for _,m,_ in items_pos)*g
    yc = sum(m*p[0] for _,m,p in items_pos)/sum(m for _,m,_ in items_pos)
    res = []
    ux, uz = push_dir
    for edge, sgn in ((sup[1], +1), (sup[0], -1)):       # hintere / vordere Kante; sgn: Schubrichtung, die ueber diese Kante kippt
        Mst = sum(m*g*(edge-p[0]) for _,m,p in items_pos)*sgn
        tau = ((push_pt[0]-edge)*uz - push_pt[1]*ux)*sgn   # Moment je N (negativ = kippend)
        net = Mst + tau*F
        Ft = Mst/(-tau) if tau < 0 else float('inf')
        res.append((edge, Mst, net, Ft))
    den = ux - mu*(-uz)
    Fs = mu*W/den if den > 0 else float('inf')
    return W, yc, res, Fs
def report(label, it, fn):
    p1, p2 = pos_frames(it)
    # Position 1: Stuetzkanten = Fussflaechen auf der Standflaeche
    sup1 = (foot_base_y[0]-foot_d/2, foot_base_y[1]+foot_d/2)
    push1 = (Yt(glass_h,0), Zt(glass_h,0)+foot_prot); dir1 = (-nrm[0], -nrm[1])
    # Position 2: Tischebene = Rueckwand
    sup2 = (foot_back_z[0]-foot_d/2, foot_back_z[1]+foot_d/2)
    n2 = (nrm[1], -nrm[0]); dir2 = (-n2[0], -n2[1])
    cand = [(Zt(0,0)+foot_prot, Yt(0,0)), (Zt(glass_h,0)+foot_prot, Yt(glass_h,0))]   # (y', Hoehe) der beiden Glaskanten in Pos.2
    hi = max(cand, key=lambda t: b+foot_prot-t[1])                                  # hoechste Glaskante in Pos. 2
    push2 = (hi[0], b+foot_prot-hi[1])
    out = []
    for nm, ip, sup, pp, dr in (('Pos1 60 Grad', p1, sup1, push1, dir1), ('Pos2 30 Grad', p2, sup2, push2, dir2)):
        W, yc, res, Fs = analyse(ip, sup, pp, dr)
        # Kippen: massgebend die Kante, ueber die die Schubrichtung kippt
        sel = res[0] if dr[0] > 0 else res[1]
        out.append((nm, W/g/1000*1000, yc, sel[0], sel[2], sel[3], Fs))
    return out
if __name__ == '__main__':
    for n,(m,com) in parts.items(): print(f'{n}: Masse {m:.0f} g (STL-Volumen x 1.27 g/cm3 x {fill}), Schwerpunkt y={com[1]:.1f} z={com[2]:.1f}')
    print(f'Platte 200 x {wplate_w} x 2: {plate_mass:.0f} g (Handelsmass 200x60x2: {plate_mass_stock:.0f} g)')
    print(f'Schub {F} N senkrecht auf das Glas an der oberen Glaskante, mu={mu}')
    print('Platten | Zusatzmasse | Gesamt g | Pos | COM y | Kippkante | Netto-Moment Nmm (neg=kippt) | Kippkraft N | Rutschkraft N')
    for n in (0,4,7,10):
        it = items(n); tot = sum(m for _,m,_ in it)
        for (nm, W, yc, edge, net, Ft, Fs) in report('', it, None):
            print(f'{n:>2} | {n*plate_mass:5.0f} g | {tot:5.0f} | {nm} | {yc:5.1f} | {edge:5.1f} | {net:8.0f} | {Ft:6.1f} | {Fs:6.1f}')
    # benoetigte Zusatzmasse im Fach fuer 10 N (Position 1), Hebelarm ab Kippkante
    it0 = items(0); (nm, W, yc, edge, net, Ft, Fs) = report('', it0, None)[0]
    arm = edge - (tray_yf + (wplate_w+wt_clr)/2)
    print(f'Fuer 10 N in Position 1 fehlen {-net:.0f} Nmm: Zusatzmasse im Fach ca. {-net/(g*arm)/1000:.2f} kg (Hebelarm {arm:.0f} mm)')
