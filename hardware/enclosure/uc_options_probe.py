# v7.5: rechnerische Abschaetzung der USB-C-Optionen D1 (vorhandener Adapter, senkrechtes Kabel) und D3 (Pi um 180 Grad gedreht), ebene Naeherung; kein Modell. Aufruf: python3 uc_options_probe.py
import math
zp,u_p,d_p=10.5,13.0,26.0
def Y(u,d,a): a=math.radians(a); return (u-u_p)*math.cos(a)+(d-d_p)*math.sin(a)
def Z(u,d,a): a=math.radians(a); return zp+(u-u_p)*math.sin(a)-(d-d_p)*math.cos(a)
# D1: Pi unveraendert, Adapter breite Seite: Stecker-Ende (u 37.5, d 56.6), Steckerbeginn d 31.8 (Rueckwand 36.3)
print("D1 (Pi wie v7.4): Zentrum Stecker-Ende y,z und Mindest-z fuer R30-Biegung auf Tischlage (z>=4.2 nach Bogen)")
for a in (40,52.5,65):
    th=math.radians(a)  # Kabelrichtung +d: (sin a, -cos a) in (y,z)
    ze=Z(37.5,56.6,a); ye=Y(37.5,56.6,a)
    # Bogen R30 von Richtung -(90-a) Grad (unter der Waagerechten) auf waagerecht: Absenkung R(1-cos(90-a))
    ang=90-a; drop=30*(1-math.cos(math.radians(ang)))
    print(f"  {a:5}: Ende y {ye:5.1f} z {ze:5.1f}, Richtung {ang:.0f} Grad abwaerts, Bogen R30 braucht {drop:.1f} Absenkung -> z_min {ze-drop:5.1f} (Tisch + Kabelradius = 3.0, Platte oben 19+3 = 22 sobald y > 29.7)")
# max Steckerlaenge fuer 40 Grad (Tischlage z >= 4.2 nach Bogen)
a=40
for L in range(0,26,1):
    ze=Z(37.5,31.8+L,a); drop=30*(1-math.cos(math.radians(90-a)))
    if ze-drop<4.2: print(f"  40 Grad: Netzteilstecker hoechstens {L-1} mm lang (statt 25)"); break
# D3: Pi um 180 Grad (Lochbild um x 10.02 / u 73.5 symmetrisch): USB-C-Stirnflaeche u 102.5, Achse x -11.3
print("D3 (Pi 180 Grad): Stecker-Ende u 95.5 d 56.6; Strebe: Gelenk u 111 d 47.1, Laenge 80, Fuss z 21.5")
for a in (40,52.5,65):
    ye=Y(95.5,56.6,a); ze=Z(95.5,56.6,a)
    hy=Y(111,47.1,a); hz=Z(111,47.1,a); fy=hy+math.sqrt(80**2-(21.5-hz)**2)
    # Strebenlinie bei y des Steckerendes
    zs=hz+(21.5-hz)*(ye-hy)/(fy-hy) if fy>hy else None
    print(f"  {a:5}: Ende y {ye:5.1f} z {ze:5.1f}; Strebe Gelenk y {hy:5.1f} z {hz:5.1f}, Fuss y {fy:5.1f}; Strebenhoehe bei y Ende {zs:5.1f}; Kabel darunter: {ze<zs}")
    ang=90-a  # Abwaerts-Richtung
    # Frei im Dreieck: Landung auf dem Dach (z 22) mit R30, dann Abbiegen nach +x (Kreis R30): y-Bedarf
    best=None
    for phi in range(int(math.ceil(ang)), 90):   # Abwaertswinkel nach erstem Bogen
        # 1. Bogen von ang auf phi
        dy1=30*(math.sin(math.radians(phi))*0+ (math.cos(math.radians(ang))-math.cos(math.radians(phi))))   # y-Gewinn: R(cos ang - cos phi)
        dz1=30*(math.sin(math.radians(phi))-math.sin(math.radians(ang)))
        z1=ze-dz1
        flare_dz=30*(1-math.sin(math.radians(phi)))*0+30*(math.cos(math.radians(phi))*0+ (1-math.cos(math.radians(90-phi))))
        # zweiter Bogen: Abwaertswinkel phi -> 0 (waagerecht): Absenkung R(1-cos phi)
        flare_dz=30*(1-math.cos(math.radians(phi))); flare_dy=30*math.sin(math.radians(phi))
        zland=22.0+flare_dz
        if z1<zland: continue
        straight_dz=z1-zland; straight_dy=straight_dz/math.tan(math.radians(phi))
        y_total=ye+dy1+straight_dy+30*math.cos(math.radians(phi))   # Kopfrichtung wird +x: y-Anteil R cos(phi) bleibt
        if best is None or y_total<best[0]: best=(y_total,phi)
    print(f"        kleinster y bei Landung auf dem Dach mit Abbiegen nach +x (R30): {best}; Strebenfuss y {fy:.1f}; Abstand {fy-best[0] if best else None}")
