#!/usr/bin/env python3
"""Freiraum im Pi-Gehaeuse (Rueckwand) v6.1: Zahlen und Zeichnung drawings/pi_clearance.svg (png: node render_png.js). Masse wie enclosure.scad (D-System x, u, d).
Aufruf: python3 drawings/pi_clearance.py  (schreibt pi_clearance.svg, druckt die Tabelle)"""
import math, os
here = os.path.dirname(os.path.abspath(__file__))
mod_t, standoff, pi_pcb, hd, wall = 10.8, 5.0, 1.6, 36.3, 2.5
pi_d0 = mod_t + standoff; pcb_top = pi_d0 + pi_pcb; hdr_top = pcb_top + 8.5; usb_top = pi_d0 + 17.0; eth_top = usb_top - 3
wall_in = hd - wall
pi_x0, pi_x1, pi_u0, pi_u1 = -42.5, 42.5, 45.5, 101.5
hdr_x = (pi_x1 - 58, pi_x1 - 7); hdr_u = (pi_u0 + 50.5, pi_u0 + 55.5)
xl_in, xr_in = -54 + wall, 76 - wall
u_floor_in = 3 + wall
rim_d, h_top_rear, h_top_front = 16.0, 124.0, 144.0
def u_in(d):   # Innenflaeche der 45-Grad-Fase oben (offset um die Wand 2.5)
    nx, nz = 20.3, 20.0; n = math.hypot(nx, nz); k = h_top_front - (d - rim_d) * 20.0 / 20.3
    return k - wall * (nx / n) - (wall * (nz / n)) * (20.0 / 20.3) * 0 - wall * (nz / n) * 20.0 / 20.3 * 0 + 0 - (wall * (nz / n)) * 0
# exakt: Gerade u = 144 - (d-16)*20/20.3, um 2.5 senkrecht nach innen
def u_in(d):
    L = math.hypot(20.0, 20.3); nu, nd = 20.3 / L, 20.0 / L      # Aussennormale (u, d)
    # Punkt auf der verschobenen Geraden bei gleichem d: u = 144 - (d + wall*nd - 16)*20/20.3 - wall*nu
    return h_top_front - (d + wall * nd - rim_d) * 20.0 / 20.3 - wall * nu
tab = [
 ('Hoehe ueber Pi-Leiterplatte (Oberseite d %.1f) bis Innenflaeche Rueckwand (d %.1f)' % (pcb_top, wall_in), wall_in - pcb_top),
 ('Hoehe ueber Stiftleiste (Oberkante d %.1f, 8.5 ueber der Platine)' % hdr_top, wall_in - hdr_top),
 ('Hoehe ueber USB-Buchsen (Oberkante d %.1f)' % usb_top, wall_in - usb_top),
 ('Hoehe ueber Abstandsbolzen-Unterkante: Display-Platte bis Pi (Bolzen)', standoff),
 ('Links: Pi-Kante x %.1f bis Innenwand x %.1f (oben, u > 48)' % (pi_x0, xl_in), pi_x0 - xl_in),
 ('Rechts: Pi-Kante x %.1f bis Innenwand x %.1f (DSI-Band darunter)' % (pi_x1, xr_in), xr_in - pi_x1),
 ('Unten: Pi-Kante u %.1f bis Innenflaeche Gehaeuseunterkante u %.1f' % (pi_u0, u_floor_in), pi_u0 - u_floor_in),
 ('Oben (+u) auf Hoehe Platine d %.1f: Pi-Kante u %.1f bis Fase innen u %.1f' % (pcb_top, pi_u1, u_in(pcb_top)), u_in(pcb_top) - pi_u1),
 ('Oben (+u) auf Hoehe Stiftleiste d %.1f: bis Fase innen u %.1f' % (hdr_top, u_in(hdr_top)), u_in(hdr_top) - pi_u1),
 ('Oben (+u) an der Rueckwand d %.1f: bis Fase innen u %.1f' % (wall_in, u_in(wall_in)), u_in(wall_in) - pi_u1),
 ('Neben der Stiftleiste links: Leistenende x %.1f bis USB-Stapel x -21.5 (bei u < 97.5; USB bis d %.1f)' % (hdr_x[0], usb_top), hdr_x[0] + 21.5),
 ('Neben der Stiftleiste links, u > 97.5 (hinter den USB-Buchsen): Leistenende bis Innenwand x %.1f' % xl_in, hdr_x[0] - xl_in),
 ('Neben der Stiftleiste rechts: Leistenende x %.1f bis Innenwand x %.1f' % (hdr_x[1], xr_in), xr_in - hdr_x[1]),
]
for t, v in tab: print('%-110s %6.1f mm' % (t, v))
if __name__ == '__main__':
    W, H = 1900, 1100; sc = 6.0
    o = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" font-family="DejaVu Sans" font-size="15">' % (W, H), '<rect width="100%" height="100%" fill="#fff"/>']
    # Draufsicht von hinten gesehen: Bildx = -x (USB links im Bild wie in der Rueckansicht rechts) -> wir zeichnen x nach rechts, u nach oben (Sicht von hinten gespiegelt: Hinweis)
    ox, oy = 90, 70 + 0
    X = lambda x: ox + (x + 60) * sc; U = lambda u: oy + (150 - u) * sc * 0.0 + (140 - u) * sc
    def rect(x0, x1, u0, u1, **k): return '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" %s/>' % (X(x0), U(u1), (x1 - x0) * sc, (u1 - u0) * sc, ' '.join('%s="%s"' % kv for kv in k.items()))
    def line(x0, u0, x1, u1, c='#c00', w=1.5): return '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="%s"/>' % (X(x0), U(u0), X(x1), U(u1), c, w)
    def txt(x, u, s, c='#c00', a='middle'): return '<text x="%.1f" y="%.1f" fill="%s" text-anchor="%s">%s</text>' % (X(x), U(u), c, a, s)
    o.append('<text x="90" y="30" font-size="22" font-weight="bold">Pi-Gehaeuse: Freiraum, Draufsicht (x rechts, u oben) [mm]</text>')
    o.append(rect(xl_in, xr_in, u_floor_in, 135, fill='#eef', stroke='#336', **{'stroke-width': 2}))   # Innenraum (Fase oben vereinfacht)
    pts = [(xl_in, 135), (xr_in, 135)]
    o.append(rect(pi_x0, pi_x1, pi_u0, pi_u1, fill='#2e8b57', stroke='#063'))
    for px0, py0, w, hh, col in ((22, 19, 14, 14, '#bbb'), (38, 21, 10, 10, '#ccc'), (9, 9, 10, 10, '#ccc'), (52, 38, 10, 10, '#ccc')):
        o.append(rect(pi_x1 - px0 - w, pi_x1 - px0, pi_u0 + py0, pi_u0 + py0 + hh, fill=col, stroke='#555'))
    o.append(txt(pi_x1 - 29, pi_u0 + 26, 'CPU 14x14, d 28.4', '#222'))
    o.append(rect(0, 20, 88.5, 108.5, fill='#36c', opacity='0.45', stroke='#139'))
    o.append(rect(0, 20, 79, 88.5, fill='#9cf', opacity='0.4')); o.append(rect(0, 20, 108.5, 121, fill='#9cf', opacity='0.4'))
    o.append(rect(-21.5, 0, 88.5, 108.5, fill='#9cf', opacity='0.4')); o.append(rect(20, 31, 88.5, 108.5, fill='#9cf', opacity='0.4'))
    o.append(rect(-3.5, 6, 78.5, 88.5, fill='#f90', opacity='0.5')); o.append(rect(20, 32, 93.5, 103.5, fill='#f90', opacity='0.5'))
    o.append(txt(10, 94, 'Platine 20x20 (x 0..20, u 88.5..108.5)', '#fff'))
    o.append(rect(hdr_x[0], hdr_x[1], hdr_u[0], hdr_u[1], fill='#222'))
    o.append(rect(-42.5, -21.5, 47.5, 97.5, fill='#999', opacity='0.8'))
    for x in (-35, 35): o.append(rect(x - 4, x + 4, 104, 120, fill='#c80', opacity='0.7'))
    for x in (39.02, -18.98):
        for u in (49, 98): o.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="#fc0"/>' % (X(x), U(u), 2.5 * sc))
    # Fase oben: Linien bei Platinenhoehe, Leistenhoehe, Wand
    for d, c in ((pcb_top, '#06c'), (hdr_top, '#c00'), (wall_in, '#609')):
        o.append(line(xl_in, u_in(d), xr_in, u_in(d), c, 2)); o.append(txt(xr_in - 1, u_in(d) + 1.2, 'Fase innen bei d=%.1f: u=%.1f' % (d, u_in(d)), c, 'end'))
    o.append(txt(0, 20, 'Pi 85 x 56 (x -42.5..42.5, u 45.5..101.5), Leiste x %.1f..%.1f' % hdr_x, '#063'))
    # Masse
    yb = 118
    o.append(line(pi_x0, 60, xl_in, 60)); o.append(txt((pi_x0 + xl_in) / 2, 62, '%.1f' % (pi_x0 - xl_in)))
    o.append(line(pi_x1, 60, xr_in, 60)); o.append(txt((pi_x1 + xr_in) / 2, 62, '%.1f' % (xr_in - pi_x1)))
    o.append(line(0, pi_u0, 0, u_floor_in)); o.append(txt(2, (pi_u0 + u_floor_in) / 2, '%.1f' % (pi_u0 - u_floor_in), '#c00', 'start'))
    o.append(line(hdr_x[1] + 12, hdr_u[1], hdr_x[1] + 12, u_in(hdr_top))); o.append(txt(hdr_x[1] + 13, 112, '%.1f (+u, Leistenhoehe)' % (u_in(hdr_top) - pi_u1), '#c00', 'start'))
    o.append(line(hdr_x[0], 92, -21.5, 92)); o.append(txt(-18.5, 91, '%.1f links bis USB' % (hdr_x[0] + 21.5), '#c00'))
    o.append(line(hdr_x[1], 92, xr_in, 92)); o.append(txt((hdr_x[1] + xr_in) / 2, 90, '%.1f rechts bis Wand' % (xr_in - hdr_x[1])))
    o.append(txt(-35, 122, 'Strebenhalter-Bosse (d 29.8..33.8)', '#a60')); o.append(txt(-31, 100, 'USB (d bis %.1f)' % usb_top, '#555', 'end'))
    # Seitenschnitt (u senkrecht, d waagerecht), Schnitt x=10, rechts daneben
    sx, sy, s2 = 1350, 70, 14.0
    D = lambda d: sx + d * s2; UU = lambda u: sy + (140 - u) * 6.0
    o.append('<text x="%d" y="52" font-size="18" font-weight="bold">Schnitt x = 10 (d waagerecht)</text>' % sx)
    o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#556"/>' % (D(0), UU(145), mod_t * s2, 142 * 6.0))
    o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#ddd" stroke="#336"/>' % (D(mod_t), UU(135), (wall_in - mod_t) * s2, 130 * 6.0))
    o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#2e8b57"/>' % (D(pi_d0), UU(pi_u1), pi_pcb * s2, 56 * 6.0))
    o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#222"/>' % (D(pcb_top), UU(hdr_u[1]), 8.5 * s2, 5 * 6.0))
    o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#fc0" opacity="0.8"/>' % (D(mod_t), UU(99), standoff * s2, 2 * 6.0))
    o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#bbb" stroke="#555"/>' % (D(pcb_top+1.4), UU(78.5), 8*s2, 14*6.0))
    o.append('<text x="%.1f" y="%.1f" font-size="13">CPU-Kuehlkoerper d 28.4 (5.4 bis Wand)</text>' % (D(pcb_top+1.4)-20, UU(60)))
    def dim(d0, d1, u, label, c='#c00'):
        return '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="2"/><text x="%.1f" y="%.1f" fill="%s" text-anchor="middle">%s</text>' % (D(d0), UU(u), D(d1), UU(u), c, (D(d0) + D(d1)) / 2, UU(u) - 4, c, label)
    o.append(dim(pcb_top, wall_in, 60, '%.1f' % (wall_in - pcb_top))); o.append(dim(hdr_top, wall_in, 108, '%.1f' % (wall_in - hdr_top)))
    o.append(dim(usb_top, wall_in, 72, '%.1f' % (wall_in - usb_top), '#609'))
    o.append('<text x="%.1f" y="%.1f" font-size="14">Display</text><text x="%.1f" y="%.1f" font-size="14" fill="#444">Rueckwand innen d %.1f</text>' % (D(1), UU(40), D(wall_in) - 150, UU(2), wall_in))
    o.append('<text x="90" y="%d" font-size="15">Blau = Platine, hellblau = Ueberstand, orange = 90-Grad-Stecker. Pi-Platine d %.1f..%.1f, Leiste bis d %.1f, USB bis d %.1f. Hoehe fuer die Schnittstellenplatine ueber der Leiste: %.1f mm bis zur Wand (0.9 Luft: 7.0).</text>' % (H - 40, pi_d0, pcb_top, hdr_top, usb_top, wall_in - hdr_top))
    o.append('</svg>')
    open(os.path.join(here, 'pi_clearance.svg'), 'w').write('\n'.join(o))
