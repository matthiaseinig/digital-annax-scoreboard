#!/usr/bin/env python3
"""Zeichnungen AnnaxBridge Gehaeuse v7.7 (SVG, Deutsch), direkt aus dem OpenSCAD-Modell (Schnitte per projection) und cable_check.py (Kabelwege).
Aufruf: python3 make_drawing_v79.py   (braucht openscad; Dauer wenige Minuten)  ->  gehaeuse_v79.svg (Seitenschnitt x = 0), gehaeuse_v79_oben.svg (Schnitt z = 12 mit Kabelwegen), gehaeuse_v79_hinten.svg (Ansicht von vorn mit Kabelprofilen)
PNG: node render_png.js gehaeuse_v79.svg gehaeuse_v79.png"""
import math, os, re, subprocess, sys, tempfile, datetime
here = os.path.dirname(os.path.abspath(__file__)); enc = os.path.join(here, '..')
sys.path.insert(0, enc)
import cable_check as cc
datum = datetime.date.today().isoformat()
tmp = tempfile.mkdtemp(prefix='dr79_')

def export(name, body):
    """2D-SVG aus einem OpenSCAD-Ausdruck; liefert (d-Pfad, viewBox-Grenzen)."""
    scad = os.path.join(tmp, name + '.scad'); svg = os.path.join(tmp, name + '.svg')
    open(scad, 'w').write(f'include <{os.path.join(enc, "enclosure.scad")}>\n{body}\n')
    r = subprocess.run(['openscad', '-D', 'part="ring_print"', '-D', 'layout="v8.7"', '-o', svg, scad], capture_output=True, text=True)
    if not os.path.exists(svg) or 'ERROR' in r.stdout + r.stderr: raise SystemExit(f'openscad {name}: {r.stderr[-400:]}')
    t = open(svg).read()
    return re.search(r'<path d="(.*?)"', t, re.S).group(1)

# (x,y,z) -> 2D: Seitenschnitt (y, z) bei x = 0; Draufsicht (x, y) bei z = 12 (Schnitt); Ansicht von vorn (x, z) als Silhouette
SIDE = 'multmatrix([[0,1,0,0],[0,0,1,0],[1,0,0,0],[0,0,0,1]])'
FRONT = 'multmatrix([[1,0,0,0],[0,0,1,0],[0,1,0,0],[0,0,0,1]])'
ZCUT = 'translate([0,0,-12])'
plate = 'union() { plate_solid(); cover_solid(); }'
disp = lambda a: f'union() {{ rw_at({a}); gt_at({a}) display_model(); }}'
EXTRA = '''module rw_at(a) translate([0,0,zp]) rotate([a,0,0]) translate([0,-u_p,d_p]) rw_solid();
module gt_at(a) translate([0,0,zp]) rotate([a,0,0]) translate([0,-u_p,d_p]) children();
'''
def ex(name, expr, cut=True):
    return export(name, EXTRA + (f'projection(cut=true) {expr};' if cut else f'projection() {expr};'))
paths = {}
paths['plate'] = ex('plate_side', f'{SIDE} {plate}')
paths['d40'] = ex('d40_side', f'{SIDE} {disp(40)}')
paths['d65'] = ex('d65_side', f'{SIDE} {disp(65)}')
paths['plan'] = ex('plan', f'{ZCUT} plate_solid()')
paths['plate_f'] = ex('plate_front', f'{FRONT} {plate}', cut=False)
paths['d40_f'] = ex('d40_front', f'{FRONT} {disp(40)}', cut=False)
paths['d65_f'] = ex('d65_front', f'{FRONT} {disp(65)}', cut=False)

class Sheet:
    def __init__(s, w, h, S, ox, oy): s.w, s.h, s.S, s.ox, s.oy, s.o = w, h, S, ox, oy, []
    def X(s, a): return s.ox + s.S*a
    def Y(s, b): return s.oy - s.S*b
    def add(s, t): s.o.append(t)
    def path(s, d, fill, stroke='#222', w=1.0, op=1.0):
        s.add(f'<path d="{d}" transform="translate({s.ox},{s.oy}) scale({s.S})" fill="{fill}" fill-opacity="{op}" fill-rule="evenodd" stroke="{stroke}" stroke-width="{w/s.S:.3f}" stroke-linejoin="round"/>')
    def line(s, a1, b1, a2, b2, c='#222', w=1.2, dash=None):
        s.add(f'<line x1="{s.X(a1):.1f}" y1="{s.Y(b1):.1f}" x2="{s.X(a2):.1f}" y2="{s.Y(b2):.1f}" stroke="{c}" stroke-width="{w}"' + (f' stroke-dasharray="{dash}"' if dash else '') + '/>')
    def rect(s, a0, a1, b0, b1, fill='none', stroke='#222', w=1.2, op=1.0, dash=None):
        s.add(f'<rect x="{s.X(a0):.1f}" y="{s.Y(b1):.1f}" width="{s.S*(a1-a0):.1f}" height="{s.S*(b1-b0):.1f}" fill="{fill}" fill-opacity="{op}" stroke="{stroke}" stroke-width="{w}"' + (f' stroke-dasharray="{dash}"' if dash else '') + '/>')
    def text(s, a, b, t, size=15, anchor='start', c='#111', bold=False, rot=0, halo='#fff'):
        x, y = s.X(a), s.Y(b); tr = f' transform="rotate({rot} {x:.1f} {y:.1f})"' if rot else ''
        s.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{c}" font-weight="{"bold" if bold else "normal"}" font-family="DejaVu Sans, Arial, sans-serif" stroke="{halo}" stroke-width="3" paint-order="stroke"{tr}>{t}</text>')
    def poly(s, P, c, w=3.0, dash=None):   # P: Liste (a, b)
        s.add('<polyline points="' + ' '.join(f'{s.X(a):.1f},{s.Y(b):.1f}' for a, b in P) + f'" fill="none" stroke="{c}" stroke-width="{w}" stroke-linejoin="round" stroke-linecap="round"' + (f' stroke-dasharray="{dash}"' if dash else '') + '/>')
    def dim_h(s, a0, a1, b, t, off=0, size=14):
        y = s.Y(b) + off; x0, x1 = s.X(a0), s.X(a1)
        s.add(f'<line x1="{x0:.1f}" y1="{y:.1f}" x2="{x1:.1f}" y2="{y:.1f}" stroke="#0a4" stroke-width="1.3" marker-start="url(#ar)" marker-end="url(#ar)"/>')
        for x in (x0, x1): s.add(f'<line x1="{x:.1f}" y1="{s.Y(b):.1f}" x2="{x:.1f}" y2="{y + (6 if off >= 0 else -6):.1f}" stroke="#0a4" stroke-width="0.8"/>')
        s.add(f'<text x="{(x0+x1)/2:.1f}" y="{y-5:.1f}" font-size="{size}" text-anchor="middle" fill="#063" font-family="DejaVu Sans, Arial, sans-serif" stroke="#fff" stroke-width="3" paint-order="stroke">{t}</text>')
    def dim_v(s, a, b0, b1, t, off=0, size=14):
        x = s.X(a) + off; y0, y1 = s.Y(b0), s.Y(b1)
        s.add(f'<line x1="{x:.1f}" y1="{y0:.1f}" x2="{x:.1f}" y2="{y1:.1f}" stroke="#0a4" stroke-width="1.3" marker-start="url(#ar)" marker-end="url(#ar)"/>')
        for y in (y0, y1): s.add(f'<line x1="{s.X(a):.1f}" y1="{y:.1f}" x2="{x + (6 if off >= 0 else -6):.1f}" y2="{y:.1f}" stroke="#0a4" stroke-width="0.8"/>')
        s.add(f'<text x="{x+5:.1f}" y="{(y0+y1)/2:.1f}" font-size="{size}" fill="#063" font-family="DejaVu Sans, Arial, sans-serif" stroke="#fff" stroke-width="3" paint-order="stroke" transform="rotate(-90 {x+5:.1f} {(y0+y1)/2:.1f})" text-anchor="middle">{t}</text>')
    def save(s, name, title, sub):
        hdr = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{s.w}" height="{s.h}" viewBox="0 0 {s.w} {s.h}"><defs><marker id="ar" markerWidth="8" markerHeight="8" refX="4" refY="4" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" fill="#0a4"/></marker></defs>'
               f'<rect width="{s.w}" height="{s.h}" fill="#fff"/>')
        tb = (f'<rect x="{s.w-760}" y="{s.h-90}" width="740" height="70" fill="#fff" stroke="#222" stroke-width="1.5"/>'
              f'<text x="{s.w-745}" y="{s.h-58}" font-size="24" font-weight="bold" font-family="DejaVu Sans, Arial, sans-serif">{title}</text>'
              f'<text x="{s.w-745}" y="{s.h-32}" font-size="15" font-family="DejaVu Sans, Arial, sans-serif">{sub}   Stand {datum}</text>')
        open(os.path.join(here, name), 'w').write(hdr + '\n'.join(s.o) + tb + '</svg>')

# ---------------- Blatt 1: Seitenschnitt x = 0 ----------------
S1 = Sheet(1750, 1000, 5.2, 190, 800)
S1.line(-30, 0, 235, 0, '#555', 2)                         # Tisch
S1.path(paths['d40'], '#d8dce6', '#777', 1.0, 0.55); S1.path(paths['d65'], '#e3d8d8', '#977', 1.0, 0.55)
S1.path(paths['plate'], '#9aa3b2', '#222', 1.4)
S1.add(f'<circle cx="{S1.X(0):.1f}" cy="{S1.Y(cc.zp):.1f}" r="{S1.S*1.5:.1f}" fill="#c00"/>')
S1.text(2, cc.zp + 4, 'Drehachse M5 (y 0, z 10.5)', 15, c='#a00', bold=True)
S1.text(62, 118, 'Display + Rückwand bei 40 Grad (blau)', 15, c='#334'); S1.text(10, 150, 'bei 65 Grad (rot)', 15, c='#733')
S1.dim_v(228, 0, 19.0, 'z 19.0', 20)
S1.text(150, -6, 'Fuß Ø13 x 4 (Mulde Ø13.5 x 1.5), Unterkante Platte z 2.5, Oberkante z 19.0', 14)
S1.dim_h(10, 187, 0, 'Platte y 10..187 (177.0)', 60); S1.dim_h(10, 220.9, 0, 'mit Kapsel bis y 220.9 (210.9)', 100)
S1.dim_v(224, 0, 31, 'Kapsel z 31', 60)
S1.text(8, 24, 'Frontfläche 40 Grad, y 10 am Boden', 14); S1.text(70, 40, 'Schnitt x = 0: Taschen (Stahl 12.6 + Luft), Decke z 17.5..19', 14)
S1.save('gehaeuse_v79.svg', 'AnnaxBridge Gehäuse v7.9', 'Seitenschnitt x = 0, Platte und Anzeige 40 / 65 Grad')

# ---------------- Blatt 2: Schnitt z = 12 (Draufsicht) mit Kabelwegen ----------------
S2 = Sheet(1700, 1230, 3.55, 850, 1130)
S2.path(paths['plan'], '#9aa3b2', '#222', 1.2)
bars = [(cc.PK_X[0] + 0.1, cc.PK_X[0] + 0.1 + 175, yy) for yy in (45 + 41.2 - 40.1, 93.6 + 41.2 - 40.1, 136.0 + 41.2 - 40.1)]
for x0, x1, y0 in bars: S2.rect(x0, x1, y0, y0 + 40, '#3b6fe0', '#134', 1.0, 0.75)
S2.rect(cc.XS_X[0] + 0.1, cc.XS_X[0] + 25.1, cc.XS_Y[1] - 72.1, cc.XS_Y[1] - 0.1, '#3b6fe0', '#134', 1.0, 0.75)
for i, (x0, x1, y0) in enumerate(bars): S2.text((x0 + x1) / 2, y0 + 17, 'Stahl 40 x 12 x 175', 15, 'middle', '#fff', True, halo='#134')
S2.text(-102, 136, 'Stahl 25 x 12 x 72', 14, 'middle', '#fff', True, 90, halo='#134')
for a, col in ((40, '#d08000'), (65, '#802000')):
    S2.poly([(p[0], p[1]) for p in cc.path79('net', a)], '#9b30d0', 2.5 if a == 40 else 2.0)
    S2.poly([(p[0], p[1]) for p in cc.path79('pwr', a)], '#d01010', 2.5 if a == 40 else 2.0)
for x0, x1, y0, y1 in cc.TIE_POSTS: S2.rect(x0, x1, y0, y1, '#555', '#111', 1.0, 0.8)
for n0, n1, yb in cc.NOTCH79: S2.rect(n0, n1, 10, yb, 'none', '#c00', 1.0, 1.0, '4,3')
S2.poly([(p[0], p[1]) for p in cc.path('audio', 52.5)], '#2040e0', 3); S2.poly([(p[0], p[1]) for p in cc.path('board', 52.5)], '#d0b000', 3)
S2.text(-205, 60, 'Netzwerkkabel (violett, 40 und 65 Grad)', 15, c='#7a1fa8', bold=True); S2.text(122, 60, 'Netzteil USB-C (rot)', 15, c='#a00', bold=True)
S2.text(108, 195, 'Audio (blau)', 14, c='#24c', bold=True); S2.text(-100, 185, 'Platinenkabel (gelb)', 14, c='#a80', bold=True)
S2.dim_v(-121, cc.XS_Y[0], cc.XS_Y[1], 'Tasche 26.4 x 75.0 (x -116.4..-90.0, y 99.1..174.1)', -45)
S2.dim_h(-74.6, 103.4, 225, 'Taschen 178.0 x 41.2 (x -74.6..103.4), Zuschnitt 175', 0); S2.dim_h(-119.5, 119.5, 238, 'Platte 239 breit', 0)
S2.text(-205, 290, 'Kerben (rot gestrichelt): Mitte Audio/Platine, links Netzwerk x -79.4..-63.5, rechts Netzteil x 63..79.4', 14); S2.text(-205, 277, 'Binderbügel (grau) in der Bucht; Spuren: Netzwerk x -86.2, Netzteil x 114.4; Austritte hinten links und rechts', 14)
S2.save('gehaeuse_v79_oben.svg', 'AnnaxBridge Gehäuse v7.9', 'Schnitt z = 12 (Taschen, Stahl) mit Kabelwegen (Draufsicht)')

# ---------------- Blatt 3: Ansicht von vorn (x, z) mit Kabelprofilen ----------------
S3 = Sheet(1800, 820, 4.0, 900, 700)
S3.line(-215, 0, 215, 0, '#555', 2)
S3.path(paths['d40_f'], '#d8dce6', '#777', 1.0, 0.55); S3.path(paths['d65_f'], '#e3d8d8', '#977', 1.0, 0.55); S3.path(paths['plate_f'], '#9aa3b2', '#222', 1.4)
for a, w in ((40, 3.0), (52.5, 2.2), (65, 2.0)):
    S3.poly([(p[0], p[2]) for p in cc.path79('net', a)], '#9b30d0', w); S3.poly([(p[0], p[2]) for p in cc.path79('pwr', a)], '#d01010', w)
S3.text(-210, 105, 'Netzwerkkabel Ø3, R 15 (Knickschutz R 6)', 16, c='#7a1fa8', bold=True); S3.text(-210, 92, 'Fenster A, Knickschutz nach hinten, hinter der Rückwand nach unten, linke Kerbe', 13)
S3.text(105, 105, 'Netzteil USB-C Ø3.8, R 15', 16, c='#a00', bold=True); S3.text(105, 92, 'im Gehäuse nach hinten, Eckausschnitt, rechte Kerbe', 13)
S3.text(-72, 138, 'RJ45-Steckerkörper 11.7 x 14 x 21 (x -63.5..-42.5, u 55.5, d 23.6)', 13, 'middle')
S3.save('gehaeuse_v79_hinten.svg', 'AnnaxBridge Gehäuse v7.9', 'Ansicht von vorn: Platte, Anzeige 40 / 65 Grad, Kabelprofile 40 / 52.5 / 65 Grad')
print('ok', tmp)
