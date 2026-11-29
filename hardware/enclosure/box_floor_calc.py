#!/usr/bin/env python3
"""v8.2 Handrechnung Kapselboden (Starrkoerper mit Federn, Annahmen unten). Aufruf: python3 box_floor_calc.py

Frage: entlasten die 2 Bodenschrauben (y 195) die 2 oberen Schrauben (y 182.7) gegen einen Zug / Druck am ANNAX-Stecker?
Last F in z am Steckerende-Mitte (y 250, z 14.5), Drehpunkt des Kastens = hintere Kante der Auflage auf der Platte.
Annahmen (nicht gemessen, der kfv_coupon prueft die Einsatzverbindung): Einsatz M3 x 4 in PLA axial k_t = 1500 N/mm (Zug), Boden:
Kragarm aus 2.2 PLA (E 2500 MPa, wirksame Breite 30 mm je Schraube), eingespannt an der Stahlkante y 177 (Stahl liegt darueber, Deckel kann dort nicht nach oben)."""
import math
E, t, w = 2500.0, 2.2, 30.0
kt = 1500.0                              # N/mm je obere Schraube (axial)
y_top, y_bot, y_cl = 182.7, 195.0, 177.0
I = w * t**3 / 12
kf = 3 * E * I / (y_bot - y_cl)**3      # N/mm je Bodenschraube (Boden als Kragarm)
print(f"Boden: I = {I:.1f} mm4 je Schraube, Federsteifigkeit kf = {kf:.0f} N/mm je Bodenschraube (obere Schraube kt = {kt:.0f} N/mm)")
yF = 250.0
for name, yf, y0, hold in (("Heck nach unten (Stecker nach unten gedrueckt)", yF, 187.0, "oben"), ("Heck nach oben (Stecker hochgezogen)", yF, 172.0, "oben")):
    a_t = y_top - y0 if name.startswith("Heck nach oben") else y0 - y_top      # Hebelarm der oberen Schrauben um den Drehpunkt
    a_b = abs(y_bot - y0)
    # v8.1: nur obere Schrauben
    for F in (10.0, 20.0):
        M = F * (yF - y0)
        th0 = M / (2 * kt * a_t**2)
        T0 = kt * a_t * th0
        th1 = M / (2 * kt * a_t**2 + 2 * kf * a_b**2)
        T1 = kt * a_t * th1
        B1 = kf * a_b * th1
        print(f"{name}: F {F:.0f} N, M {M:.0f} Nmm, Hebel oben {a_t:.1f} mm | v8.1: Zug je obere Schraube {T0:.0f} N | v8.2: oben {T1:.0f} N, je Bodenschraube {B1:.0f} N, Boden-Biegespannung {6*B1*(y_bot-y_cl)/(w*t*t):.1f} MPa")
# Zug in y am Stecker (Kabelzug 100 N auf beide Buchsen), alle Schrauben nehmen Abscheren (gleiche Steifigkeit angenommen)
Fy = 100.0
print(f"Kabelzug {Fy:.0f} N in +y: v8.1 {Fy/2:.0f} N Abscheren je obere Schraube (2); v8.2 {Fy/4:.0f} N je Schraube (2 oben + 2 unten, Boden und Deckel in der Ebene steif: Deckel 2.2 x 230 mm = 506 mm2 Zugquerschnitt, 3 MPa bei 100 N hoechstens)")
