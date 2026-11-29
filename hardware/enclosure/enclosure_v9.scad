// =====================================================================
// Layout v9 (#115): eingebunden von enclosure.scad; seit 2026-11-27 der Standard (layout="v9"), v8.7 mit -D 'layout="v8.7"'.
// Hoehen vom Eigner bestaetigt; Glaslage auf -x als Huelle Zeichnung / Eigner (Runde 8, README). USB-C: S-Bogen um zwei Stifte, Austritt hinten rechts wie v8.7.
// D-System wie enclosure.scad: x quer (von vorn rechts +x), u entlang des Glases, d Tiefe hinter der Glasfront.
// Quelle der Masse: Lineal-Fotos m01..m20 des Eigners (2026-11-27), Tabelle im README; "ANNAHME" = aus Fotos nicht ablesbar (Hoehen ueber dem Blech).
// =====================================================================
v9 = layout == "v9";
act_w = 217.18; act_h = 135.96;   // aktive Flaeche des Displays (Mitte im Glas 239 x 147: 10.91 links/rechts, 5.52 oben/unten), nur Referenz fuer Skripte
// Runde 9 (Eigner 2026-11-28): alle Kabel durch die Mitte. Netzteil nur noch Weg A (Mittelöffnung); Weg B, Seitenloch, Seitenloch-Deckel und Stift 2 entfallen.
include <cable_paths_v9.scad>   // python3 cable_v9.py: USB-C-Schlaufe, Netzwerk unter dem Deckel, Aderpaare XP / XD unter dem Pi, Wege im Sockel je Winkel

// ---- Pi-4-Porttabelle (Raspberry-Pi-4B-Zeichnung): Mitte ab der USB-C-Kante (y), Breite in u, Hoehe ueber der Platine, Ueberstand ueber die Platinenkante x ----
// Pi 4: RJ45 an der GPIO-Seite oben, USB 3 in der Mitte, USB 2 unten (Fotos m02, m04, m13 bestaetigen). v8.7 hatte die Pi-3-Reihenfolge (RJ45 unten).
P4_ETH = [45.75, 16.0, 13.5, 2.5]; P4_USB3 = [27.0, 13.2, 16.0, 2.2]; P4_USB2 = [9.0, 13.2, 16.0, 2.2];
assert(abs(P4_ETH[0]-45.75) < 0.01 && abs(P4_USB3[0]-27.0) < 0.01 && abs(P4_USB2[0]-9.0) < 0.01, "Porttabelle weicht von der Pi-4-Zeichnung ab");
assert(P4_ETH[0] > P4_USB3[0] && P4_USB3[0] > P4_USB2[0], "Porttabelle: RJ45 muss oben (GPIO-Seite), USB 2 unten liegen");
v9_pu = [pi_u0 + P4_USB2[0], pi_u0 + P4_USB3[0], pi_u0 + P4_ETH[0]];   // u 54.5 / 72.5 / 91.25
assert(abs(hdr_u[0] - v9_pu[2]) < abs(hdr_u[0] - v9_pu[0]), "RJ45 muss neben der GPIO-Leiste liegen");
v9_face = [pi_x0 - P4_USB2[3], pi_x0 - P4_USB3[3], pi_x0 - P4_ETH[3]];   // Portflaechen x -44.7 / -44.7 / -45.0 (Fotos m04, m13: 70 mm bis zur Blechkante, Modell 70.3)
// Steckermodelle (D): RJ45 UniFi starr 11.7 (u) x 14 (d) bis x pi_x0-21 wie v8.7; UGREEN-USB-A-Stecker 17 x 9 x 24 ab der Portflaeche (Foto m13); Stick 18 x 10 x 45
v9_rj = [pi_x0-21, v9_face[2], v9_pu[2]-11.7/2, v9_pu[2]+11.7/2, pi_d0+pi_pcb+13.5/2-7, pi_d0+pi_pcb+13.5/2+7];   // x0, x1, u0, u1, d0, d1
v9_usb_dc = [pi_d0 + pi_pcb + 3.85, pi_d0 + pi_pcb + 11.55];   // Achsen der USB-Doppelbuchse (unten / oben) ueber der Pi-Unterseite: v9 d 16.45 / 24.15 (Runde 6: 21.25 / 28.95)
v9_ua = [v9_face[0]-24, v9_face[0], v9_pu[0]-8.5, v9_pu[0]+8.5, v9_usb_dc[0]-4.5, v9_usb_dc[0]+4.5];   // UGREEN-Stecker im unteren USB-2-Port
v9_st = [v9_face[1]-45, v9_face[1], v9_pu[1]-9, v9_pu[1]+9, v9_usb_dc[1]-5, v9_usb_dc[1]+5];   // Service-Stick im oberen USB-3-Port
module bx6(b) bxd(b[0], b[1], b[2], b[3], b[4], b[5]);
module pi_ports_v9() {   // im Pi-Lokalsystem (pi_xf): x ab der DSI-Kante, y ab der USB-C-Kante, z ueber der Platinenunterseite
  for (p=[P4_USB2, P4_USB3]) color([0.8,0.8,0.85]) translate([85+p[3]-17.5, p[0]-p[1]/2, pi_pcb]) cube([17.5, p[1], p[2]]);
  color([0.75,0.75,0.6]) translate([85+P4_ETH[3]-21.3, P4_ETH[0]-P4_ETH[1]/2, pi_pcb]) cube([21.3, P4_ETH[1], P4_ETH[2]]);
}

// ---- Displayrueckseite (gemessen, Fotos m01..m12): Treiber-Buckel (Pad), zwei gepraegte Rippen, Eck-Einpressmuttern ----
pad_box = [56, 112.5, 31, 117];   // x0, x1, u0, u1: Fotos m01/m05/m08/m10/m11 (x 57..62 bis 111..112, u 32..33 bis 114..116), konservativ umhuellt
// Waveshare-Zeichnung (Eigner 2026-11-27): Glas 239 x 147, Ecken R2, Glas 1.10; Tiefe 6.60 bis zum Blech, 10.80 gesamt (bis Oberkante der Eck-Abstandshalter).
// Runde 7 (Eigner 2026-11-27): Glasfront bis Oberkante Eck-Abstandshalter v9_S = 12 gemessen (Zeichnung 10.80, Runde 6 Annahme 10.6..10.8). Mit den gemessenen
// 4 mm Abstandshaltern liegt das Blech 8.0 hinter der Glasfront, nicht 6.60: das Modul ist dicker als die Zeichnung (oder deren 6.60 / 10.80 messen zu einer
// anderen Flaeche, etwa der Rahmenkante). Foto f3 (Lineal ab Glasfront, 25 px/mm) stuetzt 8..8.8 bis zum Fuss und etwa 12 bis zur Oberkante des Abstandshalters.
// Modell: Rueckwand fest (d_pl 11.0), die Anzeige in der echten Einbaulage: Glasfront d v9_gd = -1.0, Blech d 7.0, Abstandshalter-Oberkante d 11.0 = d_pl.
v9_metal_d = v9_gd + v9_S - v9_ins_h;   // 7.0 (D): Blech (8.0 hinter der Glasfront)
gl_r = 2.0;                       // Glasecken R2 (Zeichnung)
// Glasueberstand (Runde 8, Eigner 2026-11-27): Zeichnung 7.67 auf -x / 0.63 auf +x (Glas 239.0, Blech 230.70); Eigner misst auf -x etwa 6.5 (Blechkante bis Glaskante).
// Beides kann stimmen (Lineal ab einer Blech-Biegekante, Fase), also traegt das Gehaeuse jede Glaslage dazwischen: das Glas liegt zwischen der Zeichnungslage
// (v9_gx 0) und v9_gx_tol weiter nach +x (Eigner: 6.5 / 1.8). Blech, Abstandshalter und Pi liegen fest (Eckschrauben). Ring, Umriss, Klebeflaeche, Schraegen
// und Waben folgen der HUELLE beider Lagen (gl_xl .. gl_xr, 240.17 breit, Mitte xg_e); das Glas hat damit 0.25 Luft auf der einen und 0.25 + v9_gx_tol auf der anderen Seite.
v9_gx_tol = 7.67 - 6.5;           // 1.17: groesste Verschiebung des Glases nach +x gegenueber der Zeichnung
v9_gx = 0;                        // Glaslage im Modell und in den Pruefungen (0 = Zeichnung, v9_gx_tol = Eigner-Messung; csg_checks.sh prueft beide)
xg_e = xg + v9_gx_tol/2;          // -2.935: Mitte der Glas-Huelle = Symmetrieachse von Umriss, Schraegen und Waben
assert(v9_gx >= -0.001 && v9_gx <= v9_gx_tol + 0.001, "Glaslage v9_gx ausserhalb der Huelle");
if (v9) echo(str("v9 Glaslage: v9_gx ", v9_gx, " (Huelle 0..", v9_gx_tol, "), Glas x ", xg + v9_gx - glass_w/2, "..", xg + v9_gx + glass_w/2, ", Ueberstand -x / +x ", -(xg + v9_gx - glass_w/2 + plate_w/2), " / ", xg + v9_gx + glass_w/2 - plate_w/2, ", Luft zur Ringwand -x / +x ", gf_c + v9_gx, " / ", gf_c + v9_gx_tol - v9_gx));
pad_h = 3.0;                      // Eigner: Pad 2.5..3 ueber dem Blech (Modell 3.0)
pad_r = 6;
rib_x = [-95.5, 96.5];            // Rippenenden: 22.8..23.8 mm ab der -x-Kante (m03, m04), 21..22.7 ab der +x-Kante (m05, m08), je 3 mm Zugabe
rib_uc = [plate_y0+13.0, plate_y0+plate_h-13.0];   // Rippenmitte 13 mm ab der Blechkante (m01, m02, m04, m05, m08: 12.4..13.7)
rib_w = 8;                        // gemessen 6..7.8 (Perspektive), Modell 8
rib_h = 3.0;                      // Eigner: Rippen 2.5..3 ueber dem Blech (Modell 3.0)
ins_h = v9_ins_h; ins_dia = 5.5;  // Eigner: Eck-Abstandshalter 4 ueber dem Blech (Oberkante d 11.0 = d_pl), Ø 5.5 (Fotos m01, m07)
v9_so_top = v9_metal_d + ins_h;   // 11.0 = d_pl: die Rueckwand liegt auf den Abstandshaltern
dsock = [dsi_x, dsi_u + 44];      // 2-Pin-5-V-Buchse: Zeichnung x 68.25 (40.80 ab Eckloch), u 98.2 (47.20 + 44.00 ab Eckloch-Linie u 7); Foto m01/m08 x 69..74.5, u 100.7
v9_pad_top = v9_metal_d + pad_h;  // 10.0
dsock_keep = [dsock[0]-3.5, 74.5+0.5, dsock[1]-5, 100.7+5, v9_pad_top, v9_pad_top+2.0+0.5];   // Stecker 2 ueber dem Pad (Eigner) + 0.5; x/u decken Zeichnung UND Foto ab
v9_dsock_pk = [dsock_keep[0]-0.6, dsock_keep[1]+0.6, dsock_keep[2]-0.6, dsock_keep[3]+0.6, d_pl-1, dsock_keep[5]+0.6];   // Tasche in der Deckplatte ueber dem Stecker
feat_clr = 0.6;
module disp_back_v9() color([0.62,0.62,0.66]) {
  translate([0,0,-(v9_metal_d+pad_h)]) linear_extrude(pad_h) rrect(pad_box[0], pad_box[1], pad_box[2], pad_box[3], pad_r);
  for (u=rib_uc) translate([0,0,-(v9_metal_d+rib_h)]) linear_extrude(rib_h) rrect(rib_x[0], rib_x[1], u-rib_w/2, u+rib_w/2, rib_w/2-0.01);
  for (x=hx, u=hy) translate([x,u,-(v9_metal_d+ins_h)]) cylinder(d=ins_dia, h=ins_h, $fn=24);
}
module dsock_model() color([0.95,0.95,0.9]) bx6(dsock_keep);
assert(v9_pad_top + feat_clr <= d_pl && v9_metal_d + rib_h + feat_clr <= d_pl, "Pad oder Rippen naeher als feat_clr an der Rueckwand");
assert(abs(v9_so_top - d_pl) < 0.001, "Anzeige nicht in der Einbaulage: Abstandshalter muessen auf der Rueckwand-Vorderseite liegen");
// DSI-Flachband (Eigner 2026-11-27): steht 6..7 ueber der Buchse, bevor es biegt; nichts der Rueckwand naeher als 8 ueber der Buchse, sanfter Bogen zum Pi.
v9_dsi_top = v9_pad_top + 2.0;    // Buchse (Zeichnung x 68.25, u 54.2) 2 hoch auf dem Pad (ANNAHME)
v9_rb_h = 14;                     // freie Hoehe ueber der Buchse (Forderung >= 8; Band 6.5 senkrecht, Bogen R 5, Luft 2.5)
v9_rb_col = [dsi_x - 4.25, 72.5, dsi_u - 9.2, dsi_u + 9.2, v9_pad_top, v9_dsi_top + v9_rb_h];   // Saeule ueber der Buchse
v9_rb_cor = [pi_x1 - 4.5, 72.5, dsi_u - 9.2, dsi_u + 9.2, pi_d0 + pi_pcb + 0.1, v9_dsi_top + v9_rb_h];   // Bogen-Korridor zum DSI-Stecker des Pi (Pi-Kante x 42.5, Oberkante etwa d 23)
module v9_ribbon_keep() { bx6(v9_rb_col); bx6(v9_rb_cor); }
// Band als Weg (Ansicht): aus der Buchse 6.5 senkrecht, Bogen R 5 nach -x (Oberkante d 23.1), sanft zum DSI-Stecker des Pi (x 39.5, d 22.9)
v9_rb_pts = concat([[dsi_x, dsi_u, v9_dsi_top]], arcD([dsi_x - 5, dsi_u, v9_dsi_top + 6.5], 5, 0, 90, "xd"), [[pi_x1 + 3, dsi_u, v9_dsi_top + 11.5], [pi_x1 - 3, dsi_u + 6, pi_d0 + pi_pcb + 5.5]]);
module ribbon_v9() color([1,0.5,0,0.8]) for (k=[-6:2:6]) tubeD([for (p=v9_rb_pts) p + [0, k, 0]], 0.9, [1,0.5,0]);
// Taschen in der Rueckwand-Vorderseite (blind, Decke wird gebrueckt: Pad-Rest ausserhalb des Hohlraums 10.5 / 17 breit, Rippen 9 breit)
module feat_cuts_v9() {
  // Pad (9.6) und Rippen (9.6) liegen 1.4 vor der Rueckwand (d_pl 11.0): keine Taschen mehr noetig (assert unten); Abstandshalter tragen die Rueckwand.
  bx6(v9_dsock_pk);   // 2-Pin-Stecker (Oberkante 11.6) ragt 0.6 ueber d_pl: Tasche 1.6 tief in der Deckplatte (Zeichnung und Foto-Lage)
  bxd(pad_box[0]-feat_clr, 73.4, pad_box[2]-feat_clr, pad_box[3]+feat_clr, 9, d_pl+cov_t+0.5);   // im Hohlraum durch: DSI-Flachband und 5-V-Stecker
}

// ---- Seitenwaende als Schraege (Eigner): von der Displaykante nach hinten, slope_deg zur Senkrechten (d-Richtung, Drucklage) ----
slope_deg = 55;                   // <= 58 (Forderung), 55: Innenflaeche haengt 35 Grad ueber der Waagerechten
sl_r = [band_top, 300];           // rechts oberhalb des breiten Bandes (u 48..), Naben und Wangen bleiben unten
sl_l = [band_top, 300];           // links gespiegelt (Eigner 2026-11-27): gleiche Schraege wie rechts; oberhalb der Fuge fest, darunter der Deckel v9_lid (Portfeld x -54 bleibt senkrecht)
function sl_xf(xb) = xb + (hd - rim_d)*tan(slope_deg);   // Aussenkante der Schraege bei d = rim_d
// ---- Eckschrauben der Anzeige (Eigner 2026-11-27): alle vier offen und von hinten erreichbar, Kopf buendig mit der Flaeche ----
// M2.5 x 6 Senkkopf 90 Grad (Eigner 2026-11-29: M2.5 x 8 war zu lang, die Anzeige stand am gedruckten Gehaeuse vor), ISO 14581 (Torx T8) oder ISO 7046-1 / DIN 965 (PH1), A2: Kopf Ø4.7 (theoretisch Ø5.5), k 1.5.
// Sitz: Senkung oben in der Eck-Nabe Ø9 (cover_plate, Oberseite d 16 = Rand), Kopf 0.10 unter der Flaeche. v8.7 (corner_cuts): Kopftasche Ø5.4 x 2, Kopf 2.0 unter der Flaeche.
// Laenge 6 (vorher 8: Spitze d 7.9): Spitze bei d 9.9 (v8.7: Kopf bei d 14, Spitze d 8). Rundkopf geht hier nicht buendig ohne Senkbohrung 1.8 tief, dann blieben
// ueber der Einsatz-Tasche (d 13.4) nur 0.8 unter dem Kopf; die Senkung laesst 1.15 bis 2.6 und zentriert die Schraube.
v9_boss_d = 9;                    // Eck-Nabe in cover_plate (enclosure.scad)
v9_cs_dk = 4.7; v9_cs_dkt = 5.5; v9_cs_k = 1.5; v9_cs_d = 2.5; v9_cs_L = 6;   // Kopf tatsaechlich / theoretisch, Kopfhoehe, Gewinde, Laenge samt Kopf
v9_csk_D = 5.7;                   // Senkung 90 Grad: Ø5.7 an der Flaeche
v9_csk_hole = 2.8;                // Durchgang M2.5
v9_csk_depth = (v9_csk_D - v9_csk_hole)/2;   // 1.45
v9_cs_sink = (v9_csk_D - v9_cs_dkt)/2;       // Kopfoberseite 0.10 unter der Flaeche (90 Grad: Durchmesser-Ueberschuss / 2)
v9_cs_top = rim_d - v9_cs_sink;               // d 15.90
v9_acc = [8, 25]; v9_acc_clr = 0.5;           // Schraubendreher-Zugang Ø8 x 25 entlang der Schraubenachse, 0.5 Abstand zur Schraege
v9_seat_wall = [1.6, 1.0];                    // Mindestwand um die Senkung: radial 1.6 (4 Wandlinien), axial 1.0 bis zur Einsatz-Tasche
assert(v9_cs_sink >= 0 && v9_cs_sink <= 0.2, str("Eckschraube nicht buendig: Kopf ", v9_cs_sink, " unter der Flaeche"));
assert((v9_boss_d - v9_csk_D)/2 >= v9_seat_wall[0], "Wand um die Senkung zu duenn (radial)");
v9_floor = rim_d - v9_csk_depth - d_pl;      // 3.55: voller Sitz von der Senkung bis zur Vorderflaeche (keine Einsatz-Tasche mehr, die Abstandshalter enden an der Vorderflaeche d 11.0)
assert(v9_floor >= v9_seat_wall[1], str("Boden unter der Senkung zu duenn: ", v9_floor));
// Schraubenlaenge (Abstandshalter 4 hoch, Gewinde ANNAHME ueber die ganze Hoehe, durchgehend bis zum Blech): Spitze mindestens 0.5 vor dem Blech, Eingriff >= 2.0
v9_cs_tip = v9_cs_top - v9_cs_L - (d_pl - v9_so_top);   // d 9.9 bei M2.5 x 6 (Rueckwand auf den Abstandshaltern, 0.4 vor der Modelllage)
v9_cs_eng = v9_so_top - v9_cs_tip;           // 1.1 Gewinde im Abstandshalter (4 lang) bei x 6; die Gewindetiefe der Abstandshalter ist am Druck gemessen kuerzer als angenommen
assert(v9_cs_tip >= v9_metal_d + 0.5, str("Eckschraube zu lang: Spitze d ", v9_cs_tip, " hinter dem Blech d ", v9_metal_d));
// Runde 14 (Eigner 2026-11-29): M2.5 x 8 war zu lang (Anzeige stand vor), M2.5 x 6 passt am Druck. Eingriff 1.1 gilt nur unter der ANNAHME durchgehenden Gewindes ueber 4; die Pruefung >= 2 entfaellt (Warnung statt Abbruch), die wahre Gewindetiefe der Abstandshalter ist offen.
assert(v9_cs_eng >= 0.5, str("Eckschraube zu kurz: Eingriff ", v9_cs_eng));   // Untergrenze bleibt hart (x 4 waere negativ)
if (v9_cs_eng < 2) echo(str("WARNUNG Eckschraube: Eingriff ", v9_cs_eng, " (nach Annahme, am Druck mit M2.5 x 6 passend)"));
echo(str("v9 Eckschraube M2.5 x ", v9_cs_L, ": Spitze d ", v9_cs_tip, " (Blech d ", v9_metal_d, "), Eingriff ", v9_cs_eng, "; x 8 war am Druck zu lang (Anzeige stand vor), x 4: Eingriff ", v9_cs_eng - 2));
// Symmetrie zum GLAS (Eigner 2026-11-27): seit Runde 8 zur Mitte der Glas-Huelle xg_e -2.935 (Zeichnung xg -3.52, Eigner -2.35; je 0.585 daneben); beide Schraegen 55 Grad, gespiegelt.
// Lage (Eigner 2026-11-27, Eckschrauben frei): die Aussenkante am Rand (d 16) bleibt 0.5 innerhalb des Zugangs Ø8 der naeheren Eckschraube. Die Schrauben
// liegen symmetrisch zum Blech (x +-109.05), das Glas nicht: bindend ist links (Glaskante 13.97 neben der Schraube, rechts 6.93). Links Rand -104.55,
// hinten -75.56; rechts gespiegelt Rand 97.51, hinten 68.52 (vorher 76 = h_xr_up: das Gehaeuse wird rechts oben an der Schraege beschnitten, v9_trim).
v9_sl_lim = hx[1] - v9_acc[0]/2 - v9_acc_clr - (hd - rim_d)*tan(slope_deg);   // groesster Beginn hinten, bei dem die Aussenkante am Rand den Zugang freilaesst: 75.56
sl_xb_l = min(v9_sl_lim, v9_sl_lim - 2*xg_e); // links (gespiegelter Betrag, wedge_body spiegelt an x = 0): 75.56
sl_xb_r = sl_xb_l + 2*xg_e;                   // rechts: 69.69 (Runde 7: 68.52)
v9_sl_ref = 76;                   // Lage, fuer die Zunge und Hakenleiste gezeichnet sind (Runde 1: links hinten x -76, Rand -104.99)
v9_ldx = -(sl_xb_l - v9_sl_ref);  // Verschiebung der linken Randteile gegenueber Runde 1: +0.44 (nach innen)
// Rechts oben: Gehaeuse ausserhalb der Schraege weg (Aussenflaeche), Hohlraum an der Innenflaeche (Wand 2.5), ab u 45.5 Decke 2.5 ueber dem Band
module v9_trim(off=0) if (sl_xb_r < h_xr_up) pu(sl_r[0] - (off > 0 ? wall : 0), 300) offset(delta=off)
  polygon([[sl_xb_r - 30*tan(slope_deg), -(hd+30)], [200, -(hd+30)], [200, -rim_d], [sl_xf(sl_xb_r), -rim_d]]);
gl_xl = xg - glass_w/2; gl_xr = xg + glass_w/2 + v9_gx_tol;   // Huelle der Glaslagen: -123.02 (Zeichnung) / 117.15 (Eigner); Runde 7: 115.98
module glr2d(o=0, s=v9_gx) offset(delta=o) rrect(xg + s - glass_w/2, xg + s + glass_w/2, 0, glass_h, gl_r);   // echtes Glas bei Lage s (Pruefungen)
v9_sl_rim = [gl_xr - sl_xf(sl_xb_r), -sl_xf(sl_xb_l) - gl_xl];   // Abstand Schraegen-Aussenkante (d = rim_d) zur Glaskante rechts / links
v9_sl_back = [gl_xr - sl_xb_r, -sl_xb_l - gl_xl];                // Abstand Schraegen-Beginn an der Rueckseite (d = hd) zur Glaskante
assert(abs(v9_sl_rim[0] - v9_sl_rim[1]) <= 0.5 && abs(v9_sl_back[0] - v9_sl_back[1]) <= 0.5, str("Schraegen nicht symmetrisch zur Glas-Huelle: Rand ", v9_sl_rim, " Rueckseite ", v9_sl_back));
echo(str("v9 Schraegen symmetrisch zur Glas-Huelle (je ", slope_deg, " Grad): Abstand zur Glaskante am Rand rechts/links ", v9_sl_rim, ", an der Rueckseite ", v9_sl_back));
module wedge2d(xb) polygon([[0, -(d_pl-6)], [sl_xf(xb), -(d_pl-6)], [sl_xf(xb), -rim_d], [xb, -hd], [0, -hd]]);   // (x, -d), unten verlaengert wie prof_ext
module wedge_body(s, xb, ur, cav=false) mirror([s>0?0:1,0,0]) intersection() {
  translate([0, ur[0] + (cav ? wall : 0), 0]) rotate([90,0,0]) mirror([0,0,1]) linear_extrude(ur[1]-ur[0]) if (cav) offset(delta=-wall) wedge2d(xb); else intersection() { wedge2d(xb); translate([0,-hd]) square([200, hd-d_pl]); }
  if (cav) px(-1, 200) offset(delta=-wall) prof_ext(); else px(-1, 200) prof2d();
}
// Fuge links unter 45 Grad (u-d-Ebene): fest oberhalb u >= v9_j0 + (hd - d), Deckel darunter; an der Rueckseite (d = hd) bei u v9_j0
v9_j0 = 107.5;                    // ueber RJ45-Fenster (bis u 98.1) und Schraubblock (bis u 105.5); an der Kante (d 16) u 127.8
v9_jg = 0.4;                      // Fugenspalt in u (0.28 senkrecht zur Fuge)
module v9_joint(c=0, below=false) let(K = below ? v9_j0 - c + hd : v9_j0 + c + hd) px(-200, 200) polygon(below ? [[-50, -80], [K-80, -80], [K+20, 20], [-50, 20]] : [[K-80, -80], [K+20, 20], [400, 20], [400, -80]]);   // (u, zl = -d): Gerade u = v9_j0 + hd - d
// Runde 13: der feste Teil ueber der Fuge hat keine eigene Fugenwand mehr (Hohlraum bis 1 unter die Fuge); der Deckel (Runde 13) schliesst ohne sie,
// die Aussenhaut (Rueckseite, Schraege) bleibt. Der Deckel passt auch auf die gedruckte Rueckwand von Runde 12 mit Fugenwand.
module wedge_l_v9(cav=false) intersection() { wedge_body(-1, sl_xb_l, sl_l, cav); v9_joint(cav ? -1 : 0); }
module wedges_v9(cav=false) { wedge_body(1, sl_xb_r, sl_r, cav); wedge_l_v9(cav); }
assert(sl_xf(sl_xb_r) <= cov_x1 - 2, "rechte Schraege ueber den Rueckwandrand hinaus");
assert(-sl_xf(sl_xb_l) >= cov_x0 + 2, "linke Schraege ueber den Rueckwandrand hinaus");
assert(sl_xf(sl_xb_r) <= hx[1] - v9_acc[0]/2 - v9_acc_clr + 0.001 && sl_xf(sl_xb_l) <= -hx[0] - v9_acc[0]/2 - v9_acc_clr + 0.001, "Schraege im Zugang einer Eckschraube");
v9_acc_gap = [hx[1] - v9_acc[0]/2 - sl_xf(sl_xb_r), -hx[0] - v9_acc[0]/2 - sl_xf(sl_xb_l)];   // Abstand Zugang Ø8 zur Schraegen-Aussenkante am Rand rechts / links
echo(str("v9 Eckschrauben M2.5 x 6 Senkkopf: Kopf ", v9_cs_sink, " unter der Flaeche (d ", rim_d, "), Senkung Ø", v9_csk_D, " x ", v9_csk_depth, ", Wand radial ", (v9_boss_d - v9_csk_D)/2,
  ", voller Sitz bis zur Vorderflaeche ", v9_floor, "; Zugang Ø", v9_acc[0], " zur Schraege rechts / links ", v9_acc_gap));
// Senkung, Durchgang und freie Flaeche ueber dem Kopf (ersetzt corner_cuts in v9)
module v9_corner_cuts() for (x=hx, u=hy) translate([x, u, 0]) {
  translate([0, 0, -(rim_d+1)]) cylinder(d=v9_csk_D, h=1.01, $fn=48);
  translate([0, 0, -rim_d]) cylinder(d1=v9_csk_D, d2=v9_csk_hole, h=v9_csk_depth, $fn=48);
  translate([0, 0, -(rim_d+0.5)]) cylinder(d=v9_csk_hole, h=rim_d+0.5-d_pl+1, $fn=24);
}
// Schraube im Sitz (D): Kegel 90 Grad Ø5.5 -> Ø2.5 ueber k 1.5, Kopfrand Ø4.7; shrink fuer die Pruefungen (Kegel liegt sonst flaechig an der Senkung)
module v9_cs_screw(shrink=0) {
  intersection() { translate([0, 0, -v9_cs_top]) cylinder(d1=v9_cs_dkt-2*shrink, d2=v9_cs_d-2*shrink, h=v9_cs_k, $fn=48); translate([0, 0, -(v9_cs_top+1)]) cylinder(d=v9_cs_dk, h=v9_cs_k+2, $fn=48); }
  translate([0, 0, -v9_cs_top+v9_cs_k-0.01]) cylinder(d=v9_cs_d-2*shrink, h=v9_cs_L-v9_cs_k+0.01, $fn=24);
}
module v9_corner_screws(shrink=0) for (x=hx, u=hy) translate([x, u, 0]) v9_cs_screw(shrink);
module v9_corner_screws_model() color([0.78,0.78,0.80]) v9_corner_screws();
// Pruefkoerper: Zugang Ø8 x 25 ab der Flaeche (dx verschiebt nur den oben links, Kontrolle), Sitz-Schale (Mindestwand um Senkung und Durchgang)
module v9_acc_cyls(dx=0) for (x=hx, u=hy) translate([x + (x < 0 && u > 100 ? dx : 0), u, -(rim_d + 0.01 + v9_acc[1])]) cylinder(d=v9_acc[0], h=v9_acc[1], $fn=48);
module v9_seat_shell(dd=0, dr=0) for (x=hx, u=hy) translate([x, u, dd]) difference() {
  translate([0, 0, -(rim_d-0.01)]) cylinder(r=v9_csk_D/2 + v9_seat_wall[0] + dr, h=v9_csk_depth + v9_seat_wall[1] - 0.01, $fn=36);
  translate([0, 0, -(rim_d+0.01)]) cylinder(d1=v9_csk_D+0.04, d2=v9_csk_hole+0.04, h=v9_csk_depth+0.02, $fn=48);
  translate([0, 0, -(rim_d+1)]) cylinder(d=v9_csk_hole+0.04, h=10, $fn=24);
}
assert(v9_j0 - wall*sqrt(2) - v9_jg >= 98.1 + 1, "Fuge zu tief: Deckel-Innenseite ueber dem RJ45-Fenster");

// ---- linke Wand: Portfeld x -54 mit RJ45-Fenster oben, USB-Fenster (UGREEN unten, Service-Stick USB 3 offen); Stecker + 1.0 je Seite ----
v9_win_rj = [v9_rj[2]-1, v9_rj[3]+1, v9_rj[4]-1, v9_rj[5]+1];                          // u0, u1, d0, d1
v9_win_usb = [v9_ua[2]-1, v9_st[3]+1, v9_ua[4]-1, v9_st[5]+1];
v9_lid_x1 = -h_xl_up - 0.3;                                       // Deckel endet 0.3 vor dem Portfeld
v9_st_win = [v9_st[2]-1, v9_st[3]+1, v9_st[4]-1, v9_st[5]+1];   // Stickfenster im Deckel (u0, u1, d0, d1), Stick von aussen in x steckbar
assert(v9_win_rj[0] - v9_win_usb[1] >= 1.5, str("Steg zwischen RJ45- und USB-Fenster zu duenn: ", v9_win_rj[0] - v9_win_usb[1]));
assert(v9_win_rj[3] <= hd - wall - 0.5 && v9_win_usb[3] <= hd - 1.0, "Fenster reicht in die Rueckwand");   // USB wie v8.7 bis 1.35 unter die Rueckseite (Stick oben bis d 33.95)
// Kerbe ueber der linken Nabe (von vorn gesehen; vom Eigner "unten rechts von hinten"): Band-Aussenwand und Stufe offen zur Anzeige (d ab 9), fuer UGREEN-USB und Netzwerk
// Runde 4 (Eigner 2026-11-27, Kerbe zu gross): statt der Kerbe 22 x 23.5 x 23.5 nur Schlitze, wo die Kabel die Bandwand kreuzen.
// Schlitz = Huelle des Kabelquerschnitts (Kabel + 2 x v9_sl_c) in der Bandwand (x -76.5..-72.5) und derselben Huelle 20 hoeher: offen nach oben (u 48),
// die Kabel werden von oben (Deckel ab) eingelegt. Im Deckelboden ebenso, offen nach +x (Deckel schwenkt ueber die liegenden Kabel).
v9_sl_c = 0.5;
v9_usb_cab = 4.0;                 // reale USB-Kabel 3..4 (Eigner); Schlitz = Kabel + 2 x v9_sl_c = 5.0
v9_notch = [-84.7, -72.5, 28, 49.5, 17, 31.5];   // nur noch Umhuellende fuer Ansichten und den Deckel-Schlitz (Masse aus den Kabelwegen)
module v9_cab_sl(P, dia, slab, shift) hull() for (t=[[0,0,0], shift]) translate(t) intersection() { tubeD(P, dia + 2*v9_sl_c, col_nc); bx6(slab); }
// Runde 13: Decke des Schlitzes steigt zum offenen Ende (u 48) unter 45 Grad durch die Rueckwand hindurch bis nach aussen (d hd; kein flaches Wandunterseiten-Dach am Mund). Runde 12 hatte eine waagerechte
// Decke, im Druck ein einseitiger Ueberhang 17 mm lang (support_check islands: ledge reach 7.2): der Slicer stuetzte den Schlitz aus, der Schlitz kam zu.
module v9_wall_slit(P, dia) let(sl = [-76.5, -72.5, 20, 47.9, d_pl, hd+1]) intersection() {
  hull() for (t=[[0,0,0], [0,20,0], [0,20,-20]]) translate(t) intersection() { tubeD(P, dia + 2*v9_sl_c, col_nc); bx6(sl); }
  bxd(sl[0], sl[1], sl[2], 200, sl[4], sl[5]); }
module v9_wall_slits() render(convexity=4) { v9_wall_slit(v9_uu_pts, v9_usb_cab); v9_wall_slit(v9_nc_pts, nc_dia); }
module v9_lid_slits() render(convexity=4) { v9_cab_sl(v9_uu_pts, 3.0, [-95, -54, band_top-1, band_top+wall+0.6, d_pl, hd-wall], [40, 0, 0]); v9_cab_sl(v9_nc_pts, nc_dia, [-95, -54, band_top-1, band_top+wall+0.6, d_pl, hd-wall], [40, 0, 0]); }
v9_step = [v9_ua[0]-1.5, -49, v9_ua[2]-1.5, 49.5, v9_ua[4]-1, v9_ua[5]+1];     // Stufe unter dem UGREEN-Stecker (Stecker u ab 46 < Stufe 48)
module left_cuts_v9() {
  bxd(-h_xl_up-1, -h_xl_up+wall+1, v9_win_rj[0], v9_win_rj[1], v9_win_rj[2], v9_win_rj[3]);
  bxd(-h_xl_up-1, -42, v9_win_usb[0], v9_win_usb[1], v9_win_usb[2], v9_win_usb[3]);   // wie v8.7 bis x -42: Entlastung der Rueckwand ueber dem oberen Port (Stick bis d 33.95, Wand innen 33.8)
  v9_wall_slits(); bx6(v9_step);
  // Runde 7: RJ45- und UGREEN-Stecker reichen mit dem Pi bis d 12.35 / 11.95 vor die Deckplatten-Rueckseite (d 14): Taschen durch die Deckplatte bis zur
  // Vorderseite (offen zur Anzeige, unsichtbar hinter dem Blech), 1.0 um den Stecker; die Fenster in der Portwand sind damit nach vorn offen
  for (b=[v9_rj, v9_ua]) bxd(b[0]-1, -h_xl_up+wall+1, b[2]-1, b[3]+1, d_pl-1, d_pl+cov_t+0.01);
}
// ---- vergroesserte Mittelöffnung (Rueckseite): Austritt Audio, Platinenkabel, Netzwerk (Netzteil siehe v9_uc_*) ----
v9_mid = [-16, 44, 15.5, 42];
module mid_cut_v9() translate([0,0,-(hd+1)]) linear_extrude(wall+1.6) rrect(v9_mid[0], v9_mid[1], v9_mid[2], v9_mid[3], 3);

// ---- Waben v9 (Eigner 2026-11-27: Muster symmetrisch zur Glasmitte xg -3.52, keine Einzelzellen am Feldrand) ----
// Zelle wie v8.7 (Sechskant SW vx_af 3.5, Steg vx_web 1.3, Raster vx_p 4.8). Spalten x = xg + k * 0.866 vx_p; gerade Spalten v9_vx_n Zellen,
// ungerade eine weniger und um vx_p/2 nach innen versetzt (Rand oben und unten geschlossen). Spalte k und -k haben dieselbe Lage in u.
// Abluft: zwei gespiegelte Felder (Spalten |k| = 3..8) links und rechts eines Mittelstreifens um xg (20.9 breit), in dem das Platinenkabel (cab_D(2), x -0.8..5.7,
// 0.5 unter der Rueckwand-Innenseite) vom GPIO zur Mittelöffnung laeuft. Rechts ueber CPU (x 6.5..20.5, u 65..79) und PMIC, links ueber USB-Hub und USB-Buchsen.
// Grenze links: USB-Fenster-Entlastung der Rueckwand (x -42, u 45..82.5), rechts gespiegelt. Unten 50.75, oben 102.25 (Halter ab u 104, Steg 1.75).
// Zuluft: zwei gespiegelte Felder unten im Band, 4 Spalten (2 / 1 / 2 / 1 Zellen, jede Zelle >= 2 Nachbarn): rechts neben der Mittelöffnung (x 44) (bis Runde 8
// ueber Stift 2 bis u 34.5, Stift 2 entfaellt seit Runde 9), links an xg gespiegelt (USB-Fenster-Entlastung ab u 45 bei x > -55, Kabelschlitze ab x -72.5).
// Die Mittelöffnung (60 x 26.5) bleibt die grosse untere Zuluft.
v9_vx_k0 = 3; v9_vx_k = 8; v9_vx_n = 11; v9_vx_u0 = 52.5;   // Abluft: Spalten |k| 3..8 (je 6), gerade 11 / ungerade 10 Zellen, erste Zeile u 52.5
v9_vi_x0 = 47.85; v9_vi_m = 4; v9_vi_u0 = 36.8;  // Zuluft rechts: 4 Spalten ab x 47.85 + 0.585 (Runde 8, Huellenmitte), Zellen u 36.8 / 41.6 (gerade Spalten), 39.2 (ungerade); links gespiegelt.
// Runde 8: 0.3 hoeher als Runde 7 (36.5), damals wegen Stift 2 (x 62.3, u 26.67, R 7.83); Lage seit Runde 9 unveraendert, obwohl der Stift entfaellt
vx_cx = vx_p * cos(30);                           // Spaltenabstand 4.157
function v9_vent_pts(dx=0, du=0, di=0) = concat(
  [for (k=[-v9_vx_k:v9_vx_k], i=[0:v9_vx_n - 1 - abs(k)%2]) if (abs(k) >= v9_vx_k0) [xg_e + k*vx_cx + dx, v9_vx_u0 + i*vx_p + (abs(k)%2)*vx_p/2 + du]],
  [for (s=[-1,1], j=[0:v9_vi_m-1], i=[0:1 - j%2]) [xg_e + s*(v9_vi_x0 + j*vx_cx - xg), v9_vi_u0 + i*vx_p + (j%2)*vx_p/2 + di]]);
v9_vp = v9_vent_pts();
module v9_vent_cell(off=0) offset(delta=off) circle(d=vx_af/cos(30), $fn=6);
module v9_vent_cells2d(off=0, dx=0, du=0, di=0) for (p=v9_vent_pts(dx, du, di)) translate(p) v9_vent_cell(off);
module vents_v9() translate([0,0,-(hd+1)]) linear_extrude(wall+2) v9_vent_cells2d();
assert(len([for (p=v9_vp) if (len([for (q=v9_vp) if (norm(q - [2*xg_e - p[0], p[1]]) < 0.01) 1]) != 1) 1]) == 0, "Waben nicht symmetrisch zur Mitte der Glas-Huelle");
assert(len([for (p=v9_vp) if (len([for (q=v9_vp) if (norm(q - p) > 0.01 && norm(q - p) < vx_p + 0.01) 1]) < 2) 1]) == 0, "Waben: Einzelzelle (weniger als 2 Nachbarn)");
echo(str("v9 Waben: ", len(v9_vp), " Zellen (Abluft ", len(v9_vp) - 3*v9_vi_m, ", Zuluft ", 3*v9_vi_m, "), offen ", round(len(v9_vp) * 0.866*vx_af*vx_af), " mm2; Abluft x ",
  xg_e - v9_vx_k*vx_cx - vx_af/cos(30)/2, "..", xg_e + v9_vx_k*vx_cx + vx_af/cos(30)/2, ", u ", v9_vx_u0 - vx_af/2, "..", v9_vx_u0 + (v9_vx_n-1)*vx_p + vx_af/2, ", Mittelstreifen x ", xg_e - v9_vx_k0*vx_cx + vx_af/cos(30)/2, "..", xg_e + v9_vx_k0*vx_cx - vx_af/cos(30)/2));

// ---- UGREEN flach unter dem Pi: Koerper 42 (x) x 19 (u) x 12 (d) (Fotos m18..m20: 42 samt Kappe, 18.5..19 breit, 11..12 dick, D-Querschnitt) ----
// Runde 13 (Eigner 2026-11-29): Halter zur Anzeige hin GANZ OFFEN (kein Boden, kein geschlossener Hohlraum). Runde 12 (ug_rails_r12) war ein Kasten mit
// Boden 2, Schienen 2.0 und Lippen 1.5; das einzige offene Ende hatte 9.5 vor der Bandwand, der Adapter liess sich nicht einsetzen, der Hohlraum fuellte
// sich mit Baumstuetzen, eine Schiene brach beim Entfernen.
// Einbau: Rueckwand mit der Vorderseite nach oben, Adapter von der Anzeigeseite (in +d) zwischen die Schienen bis an zwei Querstege, gehalten von
// doppelseitigem Schaumklebeband (1.0) auf den Querstegen (flache Seite des D zum Steg). Klinke danach durch die Mittelöffnung (in -x einstecken).
// Wahl Klebeband: der D-Querschnitt und die Breite 18.5..19 (+-0.5) sind zu unsicher fuer Klemmrippen; ein Kabelbinder braeuchte Schlitze oder
// eine Schlaufe um die offene Anzeigeseite; das Band gleicht Masse aus, daempft, braucht kein Werkzeug (der Eigner hat am alten Druck auch geklebt).
// Faellt das Band ab, haelt die Anzeige den Adapter gefangen (Abstand Adapter - Blech 5.1, er bleibt in den Schienen).
v9_ug_tape = 1.0;                 // Schaumklebeband doppelseitig
v9_ug_pad = 25.1;                 // Unterseite der Querstege (Klebeflaeche), d
v9_ug_top = 27.5;                 // Oberkante Schienen und Querstege: 0.5 unter dem Netzwerkkabel (d 28.0..31.0, u 38.5..41.5)
v9_ugb = [-60, -18, 20.5, 39.5, v9_ug_pad - v9_ug_tape - 12, v9_ug_pad - v9_ug_tape];   // x0, x1, u0, u1, d0, d1: d 12.1..24.1
v9_ug_clr = 0.3; v9_ug_rail = 2.4;   // Spiel je Seite, Schienen- und Stegdicke (Eigner: >= 2.4, keine freien Lippen)
v9_ug_bx = [-54, -24];            // Querstege (Mitte x), je v9_ug_rail breit: Bruecke 19.6 zwischen den Schienen (Druck ohne Stuetze)
v9_ug_xa = v9_ugb[0] - 3;         // Schienen beginnen 3 vor dem Koerper (Kabelabgang frei)
v9_ug_jack = [v9_ugb[1], v9_ugb[1]+22, (v9_ugb[2]+v9_ugb[3])/2, (v9_ugb[4]+v9_ugb[5])/2, 6.5];   // J&D-Klinke starr 22, Ø 6.5 (README v8.4)
v9_ug_slot = [v9_ug_jack[4]/2 + 1.0, v9_ug_jack[3] + v9_ug_jack[4]/2 + 1.0];   // Klinkenschlitz im Anschlag: halbe Breite, Oberkante d (zur Anzeige offen)
module ug_rails_v9() {
  b = v9_ugb; c = v9_ug_clr; r = v9_ug_rail; x1 = b[1] + c;
  for (u=[[b[2]-c-r, b[2]-c], [b[3]+c, b[3]+c+r]]) bxd(v9_ug_xa, x1 + r, u[0], u[1], d_pl - 0.01, v9_ug_top);   // Schienen
  for (x=v9_ug_bx) bxd(x - r/2, x + r/2, b[2]-c-r, b[3]+c+r, v9_ug_pad, v9_ug_top);                           // Querstege (Klebeflaeche unten)
  difference() { bxd(x1, x1 + r, b[2]-c-r, b[3]+c+r, d_pl - 0.01, v9_ug_top);                                // Anschlag +x mit Klinkenschlitz
    bxd(x1 - 1, x1 + r + 1, v9_ug_jack[2] - v9_ug_slot[0], v9_ug_jack[2] + v9_ug_slot[0], d_pl - 1, v9_ug_slot[1]); }
}
// Runde 12 (gedruckt), nur fuer Kontrollen: Kasten mit Boden, Schienen 2.0, Lippen 1.5 (Koerper damals 42 x 18 x 12 bei d 13.2..25.2)
module ug_rails_r12() {
  b = [-60, -18, 21, 39, d_pl+2+0.2, d_pl+2+0.2+12]; c = 0.3; r = 2.0; l = 1.5; xa = b[0]-3; xu = -23;
  bxd(xa, b[1]+c+1.2, b[2]-c-r, b[3]+c+r, d_pl, b[4]-0.2);
  bxd(xa, b[1]+c, b[2]-c-r, b[2]-c, d_pl, b[5]+c+l);
  bxd(xa, xu, b[3]+c, b[3]+c+r, d_pl, b[5]+c+l);
  for (s=[0,1]) bxd(xa, s==0 ? b[1]+c : xu, s==0 ? b[2]-c-0.01 : b[3]+c-l, s==0 ? b[2]-c+l : b[3]+c+0.01, b[5]+c, b[5]+c+l);
  difference() { bxd(b[1]+c, b[1]+c+1.2, b[2]-c-r, b[3]+c+r, d_pl, b[5]+c+l); bxd(b[1]-1, b[1]+3, (b[2]+b[3])/2-4, (b[2]+b[3])/2+4, (b[4]+b[5])/2-4, hd); }
}
module ugreen_r12() bxd(-60, -18, 21, 39, d_pl+2.2, d_pl+14.2);
module ugreen_v9() { color([0.2,0.2,0.25]) bx6(v9_ugb); color([0.1,0.1,0.12]) translate([v9_ug_jack[0], v9_ug_jack[2], -v9_ug_jack[3]]) rotate([0,90,0]) cylinder(d=v9_ug_jack[4], h=22, $fn=24); }

// ---- USB-C 5 V (Eigner 2026-11-27): gerader Stecker nach unten, 22..24 samt Knickschutz (Modell 24), 10.2 x 8, Kabel Ø4.0 (20AWG, statisch) ----
// Weg A (cable_v9.py, seit Runde 9 der einzige): Steckerende u 20.5 -> Schlaufe 270 Grad R 10.33 um Stift 1 (Zugentlastung) -> Bogen nach +d ->
// Mittelöffnung x 31.3, u 30.83; aussen Mittelkerbe, Bucht, Spur 113.5, Austritt hinten rechts.
v9_uc_L = 24;
v9_uc_t = 5;                      // Eigner 2026-11-27: Ueberspritzung 5 dick (vorher ANNAHME 8)
v9_uc = [uc_cx-5.1, uc_cx+5.1, uc_face-v9_uc_L, uc_face, uc_dc-v9_uc_t/2, uc_dc+v9_uc_t/2];
// Stift 1: Ring Ø uc9_pin_d / Ø(uc9_pin_d-5), vom Druckbett (d 11) bis in die Rueckwand; ueber Rippe und Pad unter 45 Grad angeschraegt (Tropfenprofil, ohne Stuetzen)
v9_pin_ch = 12.9;                 // Fase der Stifte ueber der Rippe wie Runde 3 (damals Rippentasche bis d 12.9); unveraendert, damit die USB-C-Wege gleich bleiben
module v9_pin(c) difference() {
  translate([c[0], c[1], -(hd-wall+0.01)]) difference() { cylinder(d=uc9_pin_d, h=hd-wall-d_pl+0.01, $fn=48); translate([0,0,-1]) cylinder(d=uc9_pin_d-5, h=hd, $fn=48); }
  px(c[0]-20, c[0]+20) polygon([[rib_uc[0]+rib_w/2+feat_clr+0.01, -9], [rib_uc[0]+rib_w/2+feat_clr+0.01, -v9_pin_ch], [rib_uc[0]+rib_w/2+feat_clr-30, -(v9_pin_ch+30)], [rib_uc[0]-20, -9]]);   // ueber der Rippe: 45 Grad
  px(max(c[0]-20, pad_box[0]-feat_clr), c[0]+20) polygon([[pad_box[2]-feat_clr-0.01, -9], [pad_box[2]-feat_clr-0.01, -(d_pl+cov_t+0.5)], [pad_box[2]-feat_clr+30, -(d_pl+cov_t+0.5+30)], [pad_box[2]+40, -9]]);   // ueber dem Pad: 45 Grad
}
module v9_pins() intersection() { v9_pin(uc9_pins[0]); bxd(-200, 200, -10, uc9_pins[0][1]-0.5, 0, 100); }   // Stift 1 nur untere Haelfte (Kehre umschlingt unten; oben sitzt der Stecker)
module uc_v9() { color([0.12,0.12,0.14]) bx6(v9_uc); tubeD(uca9_D, cab_dia[0], col_uc); }
// Weg A (cable_v9.py ucA_D): Kehre und Schlaufe um Stift 1 (270 Grad), dabei weich von d 14.2 auf d 26.17 (hinter dem Stecker vorbei),
// oben Bogen R 10.33 von -x nach +d, Austritt durch die Mittelöffnung bei x 31.3, u 30.83; aussen Mittelkerbe, Bucht y 33.5 z 4.0, Spur 113.5 (Sockel unveraendert)
assert(!v9 || norm(uca9_D[0] - [uc_cx, uc_face-v9_uc_L, uc_dc]) < 0.05, "cable_paths_v9.scad (Weg A) passt nicht zum USB-C-Stecker: python3 cable_v9.py");
echo(str("v9 USB-C: Schlaufe R ", uc9_R, " um Stift 1 Ø", uc9_pin_d, " (", uc9_pins[0], "), Austritt Mittelöffnung; Wege im Sockel: python3 cable_v9.py"));

// ---- Kabelwege im Gehaeuse (D), fuer die Pruefungen: Audio (R 10.5), Netzwerk (innen, R 6 Knickschutz, R 15 Kabel), UGREEN-USB (R 10) ----
function arcD(c, r, a0, a1, plane="xu", n=8) = [for (i=[0:n]) let(t=a0+(a1-a0)*i/n) plane=="xu" ? [c[0]+r*cos(t), c[1]+r*sin(t), c[2]] : plane=="ud" ? [c[0], c[1]+r*cos(t), c[2]+r*sin(t)] : [c[0]+r*cos(t), c[1], c[2]+r*sin(t)]];
v9_au_pts = concat([[v9_ug_jack[1], v9_ug_jack[2], v9_ug_jack[3]]], arcD([v9_ug_jack[1], v9_ug_jack[2], v9_ug_jack[3]+10.5], 10.5, -90, 0, "xd"), [[v9_ug_jack[1]+10.5, v9_ug_jack[2], hd+4]]);
v9_nc_pts = nc9_D;   // cable_v9.py: RJ45-Ende -> unter dem Deckel vor dem Stick (d 20.5) nach unten -> hinter dem UGREEN-Kabel durch die Kerbe -> ueber den UGREEN-Lippen (d 29.5) -> Mittelöffnung x -4.9 (Runde 11)
// Runde 7: Stecker bei d 16.45; im ersten Bogen steigt das Kabel auf d 18.5, damit es die Quer-Rippe der Deckplatte (u 44..46, bis d 16) mit 0.8 Luft ueberquert
v9_uu_d = [v9_usb_dc[0], 18.5, (v9_ugb[4]+v9_ugb[5])/2];   // Stecker -> ueber der Quer-Rippe -> UGREEN-Koerper (16.45 / 18.5 / 19.2)
v9_uu_pts = concat([[v9_ua[0], v9_pu[0], v9_uu_d[0]]], [for (i=[1:8]) let(t=90+90*i/8) [v9_ua[0] + 10*cos(t), v9_pu[0]-10 + 10*sin(t), v9_uu_d[0] + (v9_uu_d[1]-v9_uu_d[0])*i/8]],
  [[v9_ua[0]-10, 40, v9_uu_d[1]]], arcD([v9_ua[0], 40, v9_uu_d[2]], 10, 180, 270, "xu"), [[v9_ugb[0], 30, v9_uu_d[2]]]);
echo(str("v9 UGREEN-USB-Kabel Weg ", plen(v9_uu_pts), " mm von 70 (Rest als Schlaufe)"));

// ---- Schnittstellenplatine des Eigners (Runde 9, Eigner 2026-11-28, Fotos; Masse etwa +-1, Pruefhuelle kb9_clr 2 rundum) ----
// Ersetzt die Annahme 20 x 20 (v6.1, kb_* in enclosure.scad fuer v8.7). Platine 24 x 15: die lange Seite quer zur GPIO-Leiste, am Pin-1-Ende
// (Ecke zur DSI-Buchse und zur Display-Strombuchse), 16 ueber die lange Pi-Kante (u 101.5) hinaus. Hoehe ueber dem Blech: Unterseite 14.5,
// Oberkante 22.5 (Eigner 2026-11-29, gemessen; d 21.5..29.5; Leistenoberkante d 21.1). Lage entlang der Leiste: +x-Kante am Leistenende x 35.5 (Foto, +-1).
kb9_x = [20.5, 35.5]; kb9_u = [pi_u0 + pi_w + 16 - 24, pi_u0 + pi_w + 16]; kb9_d = [v9_metal_d + 14.5, v9_metal_d + 22.5];   // x 20.5..35.5, u 93.5..117.5, d 21.5..29.5 (Eigner 2026-11-29: hoechster Punkt 22.5 ueber dem Blech, vorher 18.0)
// JST 3-polig weiss (Display-Strom): Seitenstifte zeigen entlang der Leiste nach +x (zur Display-Strombuchse); Koerper 10 (u) x 6 (x), 8..13 ueber dem
// Blech, zum Teil ueber die Pi-Kante hinaus. Kabel rot / schwarz flach auf dem Blech zur 2-Pin-Buchse (dsock).
kb9_jst = [kb9_x[1] + 0.5, kb9_x[1] + 6.5, pi_u0 + pi_w - 1, pi_u0 + pi_w + 9, v9_metal_d + 8, v9_metal_d + 13];
// Stecker der Aderpaare XP / XD (Stecker / Buchse, parallel zur Anzeige, Kabelabgang nach -x): Raum unter dem Ueberstand bis zur JST-Unterkante (ANNAHME)
kb9_dup = [kb9_x[0], kb9_x[1], pi_u0 + pi_w, kb9_u[1], v9_metal_d + 8, kb9_d[0]];
kb9_clr = 1.5;   // Pruefhuelle: Luft >= 1.5 (Eigner 2026-11-29; Platinenhoehe jetzt gemessen)
module kb9_board() bx6([kb9_x[0], kb9_x[1], kb9_u[0], kb9_u[1], kb9_d[0], kb9_d[1]]);
module kb9_conn() { bx6(kb9_jst); bx6(kb9_dup); }
module kb9_over() for (b=[[kb9_x[0], kb9_x[1], kb9_u[0], kb9_u[1], kb9_d[0], kb9_d[1]], kb9_jst, kb9_dup]) bx6([b[0]-kb9_clr, b[1]+kb9_clr, b[2]-kb9_clr, b[3]+kb9_clr, b[4]-kb9_clr, b[5]+kb9_clr]);   // Pruefhuelle (gegen die Schale)
assert(kb9_d[0] >= hdr_top, "Platine unter der Leistenoberkante");
kb9_pw_dia = 2.0;   // Zwillingslitze rot / schwarz (Huelle)
kb9_pw_pts = [[kb9_jst[1], 104.0, (kb9_jst[4] + kb9_jst[5])/2], [kb9_jst[1] + 3, 103.0, 14.0], [47.0, 101.5, v9_metal_d + kb9_pw_dia/2], [53.0, 99.5, v9_metal_d + kb9_pw_dia/2],
  [54.5, 99.5, v9_pad_top + kb9_pw_dia/2 + 0.2], [dsock_keep[0], 99.5, v9_pad_top + kb9_pw_dia/2 + 0.2]];   // JST -> aufs Blech -> ueber die Pad-Kante (x 56) -> 2-Pin-Stecker
// ---- Aderpaare XP / XD (Eigner 2026-11-28): steckbar, 51 und 51.5 cm, je zwei verdrillte Adern (Paar insgesamt etwa 2 mm); unter dem Pi am USB/Ethernet-Ende (nicht unter
// dem SoC, Waerme), durch die Mittelöffnung (cable_v9.py pairs_D, Tabelle pr9_D). Modell: Paar insgesamt Ø2.0 (Eigner 2026-11-29: gleitet frei unter dem Pi, auch unter den Buchsen), mittig im 4-mm-Spalt unter dem Pi (d 9.0).
v9_pr_dia = 2.0;
module v9_pairs(dd=0) for (P=pr9_D) tubeD(P, v9_pr_dia + dd, col_st);
module cables_v9(dd=0) { tubeD(v9_au_pts, 4.0+dd, col_au); tubeD(v9_nc_pts, nc_dia+dd, col_nc); tubeD(v9_uu_pts, 3.0+dd, [0.2,0.2,0.25]); v9_pairs(dd); tubeD(kb9_pw_pts, kb9_pw_dia+dd, [0.85,0.1,0.1]); }
echo(str("v9 Platine (Eigner): x ", kb9_x, " u ", kb9_u, " d ", kb9_d, " (Leiste bis d ", hdr_top, ", Rueckwand innen d ", hd - wall, ": Luft ", hd - wall - kb9_d[1], "); JST x ", [kb9_jst[0], kb9_jst[1]], " u ", [kb9_jst[2], kb9_jst[3]], " d ", [kb9_jst[4], kb9_jst[5]],
  "; Display-Strom ", plen(kb9_pw_pts), " mm; Aderpaare im Gehaeuse ", [for (P=pr9_D) plen(P)], " mm"));

// ---- Einbaubarkeit je Kabel (Eigner: jedes Kabel mit Stecker montierbar): Oeffnung zur Einlegeseite offen ODER groesser als Stecker + 1.0 ----
// [Name, Oeffnung (Breite, Hoehe), Stecker (Breite, Hoehe), offen zur Einlegeseite]
v9_install = [
  ["RJ45 in Fenster links (von aussen in x)",    [v9_win_rj[1]-v9_win_rj[0], v9_win_rj[3]-v9_win_rj[2]], [11.7, 14], false],
  ["UGREEN-USB-A in USB-Fenster",                [v9_win_usb[1]-v9_win_usb[0], v9_win_usb[3]-v9_win_usb[2]], [17, 9], false],
  ["Service-Stick USB 3 in USB-Fenster",         [v9_win_usb[1]-v9_win_usb[0], v9_win_usb[3]-v9_win_usb[2]], [18, 10], false],
  ["Netzwerk + UGREEN-USB (4.0): Schlitze in der Bandwand, offen nach oben (u 48), Decke 45 Grad (Kabel von oben einlegen, Pruefung v9_slit_layin)", [v9_usb_cab + 2*v9_sl_c, 99], [v9_usb_cab, v9_usb_cab], true],
  ["Netzwerk, fernes Ende RJ45 durch Mitte",     [v9_mid[1]-v9_mid[0], v9_mid[3]-v9_mid[2]], [11.7, 14], false],
  ["Audio, fernes Ende (Stecker <= 14) durch Mitte", [v9_mid[1]-v9_mid[0], v9_mid[3]-v9_mid[2]], [14, 14], false],
  ["Aderpaare XP / XD: Kupplung (Stecker / Buchse, je etwa 2.6 x 5.1) durch die Mitte", [v9_mid[1]-v9_mid[0], v9_mid[3]-v9_mid[2]], [6, 3], false],
  // Netzteil (Eigner 2026-11-27): nur das Kabel muss durch, nie das Netzteil; der USB-C-Stecker (10.2 x 8, 22..24 lang) geht voran zum Pi
  ["Netzteil A: Austritt hinten rechts der Platte (unten offen, Fussdeckel ab), Spur und Bucht (unten offen)", [12, 99], [v9_uc[1]-v9_uc[0], v9_uc[5]-v9_uc[4]], true],
  ["Netzteil A: Mittelkerbe der Plattenvorderflaeche (oben, vorn und unten offen)", [49.5, 99], [v9_uc[1]-v9_uc[0], v9_uc[5]-v9_uc[4]], true],
  ["Netzteil A: Stecker voran durch die Mittelöffnung (Rueckwand auf der Anzeige: von innen um Stift 1 legen, dann einstecken)", [v9_mid[1]-v9_mid[0], v9_mid[3]-v9_mid[2]], [v9_uc[1]-v9_uc[0], v9_uc[5]-v9_uc[4]], false],
  ["Deckel links: Schlitze im Boden, offen zur Vorderkante (Deckel in -d aufgesetzt, Pruefung v9_lid_ins_cab) fuer Netzwerk + UGREEN-USB (4.0)", [v9_usb_cab + 2*v9_sl_c, 99], [v9_usb_cab, v9_usb_cab], true],
  ["Service-Stick bei geschlossenem Deckel: Stickfenster im Deckel", [v9_st_win[1]-v9_st_win[0], v9_st_win[3]-v9_st_win[2]], [18, 10], false]];
function inst_ok(e) = e[3] || (e[1][0] >= e[2][0] + 1 && e[1][1] >= e[2][1] + 1) || (e[1][0] >= e[2][1] + 1 && e[1][1] >= e[2][0] + 1);
if (v9) for (e=v9_install) echo(str("v9 Einbau ", inst_ok(e) ? "OK     " : "FEHLT  ", e[0], ": Oeffnung ", e[1], " Stecker ", e[2], e[3] ? " (offen zur Einlegeseite)" : ""));


// ---- Deckel links (Eigner 2026-11-27): bildet die fehlende Schraege ueber dem Portfeld, ersetzt die alte Klappe ----
// Region: linke Schraege (gespiegelt zur rechten) zwischen Bandoberkante u 48 und der 45-Grad-Fuge, ausserhalb des Portfelds x -54.
// Montage seit Runde 13: Deckel gerade von hinten (in -d) einsetzen, 1 x M3 x 6 Senkkopf ISO 10642 (M3 x 5 geht auch; M3 x 8 stoesst 0.9 vor dem Sitz auf den Lochboden) durch die Rueckseite in einen Einpress-Einsatz M3 x 4
// im Schraubblock am Portfeld (neben dem RJ45). Runde 12 (Zunge unter die Hakenleiste, einschwenken) liess sich nicht einbauen, siehe v9_lid_r12.
v9_scr = [-57.75, 102.0];                                         // Schraube M3 (x, u), Achse in d
v9_lid_scr_L = 6;                                                 // Runde 13: Deckelschraube M3 x 6 Senkkopf ISO 10642 (Spitze d 30.1, Lochboden d 29.01; M3 x 5: 2.5 Gewinde im Einsatz)
v9_tg_u = [band_top+0.1, 118];                                    // Zunge / Hakenleiste entlang u
module pu(u0, u1) translate([0, u1, 0]) rotate([90,0,0]) linear_extrude(u1-u0) children();   // 2D (x, -d) entlang u
module v9_lid_tongue() pu(v9_tg_u[0], v9_tg_u[1]) translate([v9_ldx, 0]) polygon([[-104.5,-14.2],[-109.1,-14.2],[-109.1,-16.58],[-105.6,-20.08],[-98.5,-20.08],[-98.5,-19],[-104.5,-15]]);
module v9_rail() pu(v9_tg_u[0]-2, v9_tg_u[1]+2) translate([v9_ldx, 0]) polygon([[-111.5,-(d_pl+cov_t-0.01)],[-109.5,-(d_pl+cov_t-0.01)],[-109.5,-16.6],[-105.3,-20.8],[-105.3,-23],[-111.5,-23]]);   // Hakenleiste: Schlitz unter 45-Grad-Decke, offen nach +x
module v9_scr_block() difference() {
  hull() { bxd(-61.5, -h_xl_up, 98.5, 105.5, 27, 33.6); bxd(-h_xl_up-0.01, -h_xl_up+0.01, 98.5, 105.5, 19.5, 33.6); }   // Unterseite 45 Grad (Druck ohne Stuetzen)
  translate([v9_scr[0], v9_scr[1], -33.61]) cylinder(d=ins_d, h=4.6, $fn=24);                                    // Einsatz M3 x 4 (Ø4.1), 4.6 tief
}
// Runde 12 (gedruckt): Zunge unter der Hakenleiste, dann einschwenken. Geht nicht (Runde 13, Pruefung ctrl_v9_lid_r12_swing): jede Drehung um eine Achse
// entlang u hebt die Deckelteile an der Fuge in d an (etwa 0.9 je Grad an der Innenkante), der Fugenspalt ist 0.28; die 45-Grad-Wand der Rueckwand ueber der
// Fuge haengt ueber dem Deckel (Fuge an der Rueckseite u 107.5, vorn u 127.8). Nur noch fuer die Kontrollen und Ansichten.
module v9_lid_r12() difference() {
  union() {
    intersection() { wedge_body(-1, sl_xb_l, sl_l, false); v9_joint(v9_jg, true); bxd(-200, v9_lid_x1, band_top+0.1, 300, d_pl+cov_t+0.1, 100); }
    v9_lid_tongue();
  }
  intersection() { wedge_body(-1, sl_xb_l, sl_l, true); v9_joint(v9_jg + wall*sqrt(2), true); }
  v9_lid_slits();
  bxd(v9_ua[0]-0.6, v9_lid_x1+1, band_top-1, band_top+wall+0.6, v9_ua[4]-0.6, v9_ua[5]+0.6);
  bxd(-130, -44, v9_st_win[0], v9_st_win[1], v9_st_win[2], v9_st_win[3]);
  bxd(-125, -50, 98.7, 101.3, d_pl, rim_d+0.3);
  translate([v9_scr[0], v9_scr[1], -(hd+1)]) cylinder(d=3.4, h=5, $fn=20);
  translate([v9_scr[0], v9_scr[1], -(hd+0.01)]) cylinder(d1=6.4, d2=3.4, h=1.5, $fn=24);
}
// ---- Runde 13 (Eigner 2026-11-29): Deckel ohne Zunge und ohne eigene Fugenwand, passt auf die gedruckte Rueckwand (Runde 12) ----
// Einbau: gerade von hinten in -d auf die Anzeige zu (eine Richtung), dann 1 x M3 x 6 Senkkopf ISO 10642 (oder M3 x 5) in den Schraubblock. Die Kabel liegen vorher;
// die Schlitze im Deckelboden sind nach vorn (d 14.3, zur Deckplatte) offen, das Kabel faehrt beim Aufsetzen hinein.
// Fuge: der Deckel endet an der Projektion (entlang d) der Aussenkante der Fuge, also an der Rueckseite bei u v9_j0 - v9_jg, an der Schraege
// steigend bis zum Rand (d 16) bei u v9_j0 + hd - rim_d - v9_jg. Unter der ueberhaengenden 45-Grad-Wand der Rueckwand liegt nichts vom Deckel,
// deshalb ist der Weg in -d frei; die Fugenwand der Rueckwand schliesst das Gehaeuse (keine doppelte Schraege mehr). Von hinten sieht man
// eine Fuge von v9_jg; darunter oeffnet sich der Spalt unter 45 Grad nach innen.
// Aussenkante: ohne Zunge; die Hakenleiste der Rueckwand bleibt, beruehrt den Deckel aber nicht (Abstand 0.31, sie haelt und fuehrt ihn nicht). Unterkante 0.3 ueber dem Band
// (Elefantenfuss der ersten Schicht, Runde 12: 0.1).
v9_lid_u0 = band_top + 0.3;
v9_lid_open = 10;                 // Schlitz nach vorn verlaengert (offen zur Vorderkante d 14.3)
module v9_lid_top2d(c) polygon([[-40, -50], [-40, v9_j0 - c], [-sl_xb_l, v9_j0 - c], [-sl_xf(sl_xb_l), v9_j0 + hd - rim_d - c], [-200, v9_j0 + hd - rim_d - c], [-200, -50]]);
module v9_lid_top(c) translate([0, 0, -100]) linear_extrude(200) v9_lid_top2d(c);   // Saeule entlang d: Grenze des Deckels an der Fuge
function v9_at_u(P, u0) = [for (i=[0:len(P)-2]) if ((P[i][1]-u0)*(P[i+1][1]-u0) <= 0 && P[i][1] != P[i+1][1]) let(t=(u0-P[i][1])/(P[i+1][1]-P[i][1])) P[i] + t*(P[i+1]-P[i])][0];
v9_lid_fl = [v9_lid_u0 - 0.5, band_top + wall + 0.5];   // Boden des Deckels u 48.3..50.5, je 0.5 Zugabe
// Schlitz als Prisma entlang u (senkrechte Waende im Druck, keine Ueberhaenge): Huelle der Kabelquerschnitte an beiden Bodenflaechen
// (Kabel + 2 x v9_sl_c), nach vorn bis vor die Vorderkante (d d_pl - 1) verlaengert: offen zur Kante, das Kabel faehrt beim Aufsetzen hinein
module v9_lid_slot(P, dia) let(a = v9_at_u(P, v9_lid_fl[0]), b = v9_at_u(P, v9_lid_fl[1]), r = dia/2 + v9_sl_c)
  translate([0, v9_lid_fl[1], 0]) rotate([90, 0, 0]) linear_extrude(v9_lid_fl[1] - v9_lid_fl[0])
    hull() for (q=[a, b], dd=[q[2], d_pl - 1]) translate([q[0], -dd]) circle(r=r, $fn=24);
module v9_lid_slits_open() { v9_lid_slot(v9_uu_pts, v9_usb_cab); v9_lid_slot(v9_nc_pts, nc_dia); }
module v9_lid() difference() {
  intersection() { wedge_body(-1, sl_xb_l, sl_l, false); v9_lid_top(v9_jg); bxd(-200, v9_lid_x1, v9_lid_u0, 300, d_pl+cov_t+0.1, 100); }
  wedge_body(-1, sl_xb_l, sl_l, true);                                                           // Hohlraum bis zum oberen Ende: keine Fugenwand
  v9_lid_slits_open();                                                                           // Kabelschlitze im Boden, offen zur Vorderkante
  bxd(v9_ua[0]-0.6, v9_lid_x1+1, band_top-1, band_top+wall+0.6, v9_ua[4]-0.6, v9_ua[5]+0.6);   // UGREEN-Stecker unter dem Boden (vorn offen)
  bxd(-130, -44, v9_st_win[0], v9_st_win[1], v9_st_win[2], v9_st_win[3]);                          // Stickfenster
  hull() { bxd(-125, -50, 98.7, 101.3, d_pl, rim_d+0.3); bxd(-125, -50, 98.7, 101.3 + rim_d+0.3-d_pl, d_pl, d_pl+0.01); }   // Quer-Rippe (u 99..101), Decke 45 Grad (Druck)
  translate([v9_scr[0], v9_scr[1], -(hd+1)]) cylinder(d=3.4, h=5, $fn=20);                         // M3 Durchgang
  translate([v9_scr[0], v9_scr[1], -(hd+0.01)]) cylinder(d1=6.4, d2=3.4, h=1.5, $fn=24);           // Senkung 90 Grad
}
// Einsetzweg (Pruefungen v9_lid_ins*): Deckel von L hinter der Einbaulage bis t0 davor, Minkowski mit einer Strecke in d (exakt)
module v9_lid_sweep(L=60, t0=0.02) minkowski() { children(); translate([0, 0, -L]) cube([0.002, 0.002, L - t0]); }
// Runde 12 nur zum Vergleich: Drehung um die Achse entlang u durch (x, d) = p, Winkel a > 0 oeffnet (Innenkante hebt sich nach hinten)
module v9_swing(a, p=[-106.5, 19]) translate([p[0], 0, -p[1]]) rotate([0, a, 0]) translate([-p[0], 0, p[1]]) children();
// Runde 13 (Eigner): unter dem Deckel braucht die Rueckwand keine Deckplatte (der Deckel deckt alles ab, niemand sieht es): Fenster durch die
// Deckplatte, es bleiben ein Rahmen unter der Vorderkante des Deckels (Aussenwand bis x -104.55..-102.05 plus 1.5, Boden u 48.3..50.5 plus 1.5),
// die Hakenleiste, der Schraubblock und die Portfeldwand. Nur in der neuen Rueckwand; der Deckel passt auf beide.
v9_lw = [-sl_xf(sl_xb_l) + wall + 1.5, -h_xl_up, v9_lid_u0 + wall + 1.5, v9_j0 + hd - d_pl + 1];   // x0, x1 (bis an die Portfeldwand), u0, u1 (bis in den Hohlraum des festen Teils, keine Reststreifen)
module v9_lid_window() bxd(v9_lw[0], v9_lw[1], v9_lw[2], v9_lw[3], d_pl - 1, rim_d + 0.01);   // mit dem Stueck der Quer-Rippe (u 99..101) darueber
// Gedruckte Rueckwand Runde 12 im Bereich des Deckels (fuer v9_lid_ins_r12): Fugenwand des festen Teils und Deckplatte unter dem Deckel
module v9_r12_lid_extra() { difference() { intersection() { wedge_body(-1, sl_xb_l, sl_l, true); v9_joint(0); } v9_joint(wall*sqrt(2)); }
  bxd(v9_lw[0], v9_lw[1], v9_lw[2], v9_lw[3], d_pl, d_pl + cov_t); bxd(v9_lw[0], v9_lw[1], 99, 101, d_pl + cov_t - 0.01, rim_d); }   // Deckplatte und Quer-Rippe (u 99..101) unter dem Deckel
// Einsetzwege (Runde 13): UGREEN von der Anzeigeseite (in +d) aus 30 vor der Einbaulage; Klinke durch die Mittelöffnung: erst in -d bei x + v9_au_dx,
// dann in -x in die Buchse; Kabel quer in die Schlitze der Bandwand (von oben, in -u, aus 25 ueber der Lage)
v9_au_dx = 15;
module v9_ug_sweep(L=30) minkowski() { children(); translate([0, 0, 0.02]) cube([0.002, 0.002, L]); }
module v9_jack() translate([v9_ug_jack[0], v9_ug_jack[2], -v9_ug_jack[3]]) rotate([0,90,0]) cylinder(d=v9_ug_jack[4], h=22, $fn=24);
module v9_au_sweep(dx=v9_au_dx) {
  minkowski() { translate([dx, 0, 0]) v9_jack(); translate([0, 0, -(hd + 15 - v9_ug_jack[3])]) cube([0.002, 0.002, hd + 15 - v9_ug_jack[3]]); }   // senkrecht hinunter
  minkowski() { translate([0.02, 0, 0]) v9_jack(); cube([dx, 0.002, 0.002]); }                                                                   // in -x bis 0.02 vor die Buchse
}
module v9_layin_sweep(P, dia, L=25) minkowski() { intersection() { tubeD(P, dia, col_nc); bxd(-h_xl - 0.4, -h_xl + wall + 0.9, 0, 200, 0, 100); } translate([0, 0.02, 0]) cube([0.002, L, 0.002]); }   // Kabelstueck in der Bandwand (x -76.4..-72.6, 0.1 innerhalb des Schlitzes -76.5..-72.5)
module v9_lid_print() translate([0, 0, -v9_lid_u0]) rotate([90,0,0]) v9_lid();   // Drucklage: Unterkante (u 48.3) auf dem Bett, u nach oben, ohne Stuetzen
echo(str("v9 Deckel (Runde 13): von hinten in -d eingesetzt, ohne Zunge und Fugenwand; Ende an der Fuge u ", v9_j0 - v9_jg, " (Rueckseite) bis ", v9_j0 + hd - rim_d - v9_jg, " (Rand d ", rim_d, "), Unterkante u ", v9_lid_u0, ", Schraube M3 bei ", v9_scr, ", Abstand Aussenwand - Hakenleiste ", -sl_xf(sl_xb_l) - (-105.3 + v9_ldx)));


// ---- Glasrahmen R2 (Eigner 2026-11-27, fuenfte Runde): Ring OHNE Lippe, zuerst auf die Rueckwand GEKLEBT; die Anzeige kommt danach von vorn ----
// Ring: Wand gf_t um das Glas (Spiel gf_c), vorn ohne Lippe, hinten ein Flansch nach innen als flache Klebeflaeche auf der Rueckwand-Vorderseite (d_pl).
// Zunge auf der Klebeseite in einer Nut der Rueckwand: richtet den Ring aus, bevor der Kleber anzieht (Spiel gf_tg_c je Seite).
// Entlastungsnut in der Rueckwand unter dem Flansch, innen vor der Flanschkante: nimmt ueberschuessigen Kleber auf, bevor er zur Anzeige hin austritt
// (Auflage der Abstandshalter, Glasseite). Aussen eine 45-Grad-Fase an der Rueckwand-Vorderkante: sichtbare Fuge, Kleberaupe dort abwischen, kein Elefantenfuss.
// Lage der Anzeige: die Eckschrauben ziehen die Abstandshalter (Oberkante S = 12 gemessen, Runde 7) auf die Rueckwand-Vorderseite. Die Glasfront liegt dann
// S hinter d_pl, also gf_ax = d_pl - S hinter der Modelllage (Modell: Glas bei d 0, Rueckwand bei 11.0). Ring-Vorderkante: gf_fr vor der Klebeflaeche.
// Glasfront hinter der Ring-Vorderkante ("ein Haar vor") = gf_fr + Klebefuge - S. Tabelle im README und im Echo unten.
// Druck Ring: Vorderkante (Sichtseite) auf dem Bett, Wand senkrecht; Flansch oben, darunter eine Stuetze 55 Grad zur Senkrechten von der Wand bis zur Flanschkante
// (kein waagerechter Ueberhang); Zunge oben auf der Klebeflaeche. Rueckwand weiter Vorderseite auf dem Bett, die Nuten werden gebrueckt (1.6 / 0.7 breit).
gf_c = 0.25;  gf_t = 1.6;  gf_o = gf_c + gf_t;   // Spiel zum Glas, Wand (4 Linien 0.4), Aussenkante 1.85 vor der Glaskante
gf_fr = 12.4;                                    // Ring-Vorderkante bis Klebeflaeche: 62 Schichten zu 0.2 (der Slicer rundet nicht); S 12: Glas 0.4..0.5 hinter der Kante
gf_front = d_pl - gf_fr;                         // d -1.4
gf_fl_w = 3.0; gf_fl_t = 1.5;                    // Flansch 3.0 nach innen ab der Ringinnenseite (Innenkante Glas - 2.75), d 9.5..11
gf_fl_in = gf_c - gf_fl_w;                       // -2.75 (r: Abstand zur Glaskante, + aussen)
gf_fl_d = d_pl - gf_fl_t;                        // 9.5: Flansch-Vorderseite
gf_gus_a = 55;                                   // Stuetze unter dem Flansch, 55 Grad zur Senkrechten (wie die Schraegen, Bambu-Grenze 60): kein waagerechter Ueberhang
gf_gus = gf_fl_w / tan(gf_gus_a);                // 2.10: an der Wand beginnt die Stuetze bei d 7.40, an der Flanschkante d 9.5
gf_lead = 0.2;                                   // Einfuehrfase 45 Grad innen an der Vorderkante (Glas beim Einsetzen, Elefantenfuss der ersten Schicht)
gf_tg = [-0.55, 0.65, 1.0];                      // Zunge: r innen, r aussen (1.2 breit), Hoehe hinter der Klebeflaeche
gf_tg_c = 0.2;                                   // Spiel Zunge - Nut je Seite: Ring sitzt auf +-0.2
gf_ng_dep = 1.4;                                 // Nuttiefe: 0.4 Kleberaum unter der Zunge
gf_rel = [-2.25, -1.55, 0.6];                    // Entlastungsnut: r0, r1 (0.7 breit, 0.5 innerhalb der Flanschkante), Tiefe
gf_ch = 0.4;                                     // Fase an der Aussenkante der Rueckwand-Vorderseite
gf_ax = d_pl - v9_so_top;                        // 0 seit Runde 7: die Anzeige liegt im Modell in der Einbaulage (Runde 6: 0.4, Glas bei d 0)
gf_glue = [0, 0.05, 0.1];                        // Klebefuge: Kontakt / CA-Gel / 2K-Epoxid (Richtwerte)
gf_Sc = v9_S;                                    // Mitte der S-Spanne, fuer die der Ring ausgelegt ist (Standard 12.0 fuer gf_fr 12.4); Ring 12.2: -D gf_fr=12.2 -D gf_Sc=11.8, Ring 12.6: -D gf_fr=12.6 -D gf_Sc=12.2 (README, Drucken)
gf_S = [for (k=[-2:2]) gf_Sc + 0.1*k];           // Oberkante Abstandshalter ab Glasfront: Eigner 12.0 (Runde 7), +-0.2 Messunsicherheit (das Modell der Anzeige bleibt bei v9_S)
module gl2d(o=0) if (o >= 0) offset(r=o) rrect(gl_xl, gl_xr, 0, glass_h, gl_r); else offset(delta=o) rrect(gl_xl, gl_xr, 0, glass_h, gl_r);
module gl_band(r0, r1) difference() { gl2d(r1); gl2d(r0); }     // Band zwischen den Abstaenden r0 < r1 zur Glaskante
module v9_frame(sh=0) render(convexity=6) difference() {   // sh: Pruefung, Ring um sh duenner (alle Flaechen)
  union() {
    zext(gf_front + sh, d_pl - sh) gl_band(gf_c + sh, gf_o - sh);                              // Wand
    zext(gf_fl_d + sh, d_pl - sh) gl_band(gf_fl_in + sh, gf_o - sh);                           // Flansch (Klebeflaeche d_pl)
    difference() {                                                                             // Stuetze unter dem Flansch (55 Grad)
      zext(gf_fl_d - gf_gus + sh, gf_fl_d + sh) gl2d(gf_c + sh + 0.01);
      hull() { zext(gf_fl_d - gf_gus + sh - 0.001, gf_fl_d - gf_gus + sh) gl2d(gf_c + sh); zext(gf_fl_d + sh, gf_fl_d + sh + 0.001) gl2d(gf_fl_in + sh); }
    }
    zext(d_pl - 0.01, d_pl + gf_tg[2] - sh) gl_band(gf_tg[0] + sh, gf_tg[1] - sh);            // Zunge
  }
  hull() { zext(gf_front - 1, gf_front + sh) gl2d(gf_c + sh + gf_lead); zext(gf_front + sh + gf_lead, gf_front + sh + gf_lead + 0.001) gl2d(gf_c + sh); }   // Einfuehrfase
}
module v9_frame_print() translate([0, 0, -gf_front]) mirror([0,0,1]) v9_frame();   // Drucklage: Vorderkante (Sichtseite) auf dem Bett, Klebeflaeche und Zunge oben
// Klebeflaeche: Nut fuer die Zunge, Entlastungsnut, Aussenfase (alles in der Rueckwand-Vorderseite, im Druck unten)
module v9_glue_cuts() {
  zext(d_pl - 1, d_pl + gf_ng_dep) gl_band(gf_tg[0] - gf_tg_c, gf_tg[1] + gf_tg_c);
  zext(d_pl - 1, d_pl + gf_rel[2]) gl_band(gf_rel[0], gf_rel[1]);
  difference() { zext(d_pl - 1, d_pl + gf_ch) gl2d(gf_o + 1); hull() { zext(d_pl - 0.001, d_pl) gl2d(gf_o - gf_ch); zext(d_pl + gf_ch, d_pl + gf_ch + 0.001) gl2d(gf_o); } }
}
// Klebeband (Ansicht und Pruefung): Flanschflaeche ohne Nut und Entlastungsnut, ab der Aussenfase
module v9_land2d() difference() { gl_band(gf_fl_in, gf_o - gf_ch); gl_band(gf_tg[0] - gf_tg_c, gf_tg[1] + gf_tg_c); gl_band(gf_rel[0], gf_rel[1]); }
module v9_glue_model(t=0.12) color([0.2,0.85,0.25]) {   // Klebefuge (nur Ansicht, im Modell 0 dick): aussen und zwischen Nut und Entlastungsnut, in der Nut um die Zunge
  zext(d_pl - t/2, d_pl + t/2) difference() { gl_band(gf_rel[1], gf_o - gf_ch); gl_band(gf_tg[0] - gf_tg_c, gf_tg[1] + gf_tg_c); }
  difference() { zext(d_pl, d_pl + gf_ng_dep) gl_band(gf_tg[0] - gf_tg_c, gf_tg[1] + gf_tg_c); zext(d_pl - 1, d_pl + gf_tg[2]) gl_band(gf_tg[0], gf_tg[1]); }
}
// Deckplatte v9: Umriss bis zur Ringaussenkante, Vorderseite flach (Klebeflaeche des Rings und Auflage der Abstandshalter, im Druck auf dem Bett).
module cover_plate_v9() render(convexity=6) difference() {
  union() {
    zext(d_pl, d_pl+cov_t) gl2d(gf_o);
    zext(d_pl+cov_t-0.01, rim_d) difference() { gl2d(gf_o); gl2d(gf_o - wall); }
    for (x=hx, u=hy) translate([x,u,-rim_d]) cylinder(d=v9_boss_d, h=rim_d-d_pl);
    zext(d_pl+cov_t-0.01, rim_d) for (u=[45, 100]) translate([cov_x0+1, u-1]) square([cov_x1-cov_x0-2, 2]);   // Quer-Rippen wie v8.7
  }
  v9_glue_cuts();
}
// Abstand Flansch-Innenkante zu den Abstandshaltern (Ø ins_dia) und zur Entlastungsnut; Glasbereich unter dem Flansch
v9_fl_so = [hy[0] - ins_dia/2 - (-gf_fl_in), glass_h + gf_fl_in - (hy[1] + ins_dia/2), gl_xr + gf_fl_in - (hx[1] + ins_dia/2), (hx[0] - ins_dia/2) - (gl_xl - gf_fl_in)];   // unten, oben, rechts, links
assert(min(v9_fl_so) >= 1.2, str("Flansch zu nah an den Abstandshaltern: ", v9_fl_so));
assert(gf_rel[0] - gf_fl_in >= 0.4 && gf_rel[1] <= gf_tg[0] - gf_tg_c - 0.6, "Entlastungsnut nicht unter dem Flansch oder Steg zur Nut zu duenn");
assert(gf_tg[1] + gf_tg_c <= gf_o - gf_ch - 0.6, "Nut zu nah an der Aussenkante");
assert(gf_gus_a <= 55, "Stuetze unter dem Flansch flacher als 55 Grad zur Senkrechten");
assert(gf_tg[2] + 0.3 <= gf_ng_dep, "Kleberaum unter der Zunge zu klein");
assert(gf_lead <= gf_fr - max(gf_S) + 0.001, "Einfuehrfase reicht bis hinter die Glasfront");
assert(min([for (S=gf_S) gf_fr - S]) >= 0.2 - 0.001 && gf_fr + gf_glue[1] - gf_Sc <= 0.5 + 0.001, "Ring-Vorderkante nicht 0.2..0.5 vor dem Glas (S gf_Sc)");
v9_proud = [for (S=gf_S) [for (g=gf_glue) gf_fr + g - S]];
v9_metal_clr = [gf_fl_d - (v9_metal_d + gf_ax), gf_fl_d - gf_gus + (gf_c + (gl_xr - plate_w/2)) / tan(gf_gus_a) - (v9_metal_d + gf_ax), gf_fl_d - gf_gus + (gf_c + plate_y0) / tan(gf_gus_a) - (v9_metal_d + gf_ax)];   // Flansch / Stuetze ueber der +x-Blechkante gegen das Blech (S 10.6)
echo(str("v9 Glasrahmen R2: Ring-Vorderkante ", gf_fr, " vor der Klebeflaeche; Glas hinter der Vorderkante je S ", gf_S, " und Klebefuge ", gf_glue, ": ", v9_proud,
  "; Flansch ", gf_fl_w, " x ", gf_fl_t, " (d ", gf_fl_d, "..", d_pl, "), Abstand zu den Abstandshaltern unten/oben/rechts/links ", v9_fl_so,
  "; Flansch zum Blech / Stuetze zur Blechkante +x / unten-oben bei S 12: ", v9_metal_clr));

// ---- Rueckwand v9 ----
module rw_v9() difference() {
  union() {
    difference() { union() { cover_plate_v9(); difference() { h_outer(); v9_trim(); } wedges_v9(false); } difference() { h_cavity(); v9_trim(wall); } wedges_v9(true); }
    hubs(); hub_rings(); bracket_bosses();
    ug_rails_v9(); v9_pins(); v9_rail(); v9_scr_block();
  }
  hub_cuts(); v9_corner_cuts(); bracket_holes(); housing_labels(); vents_v9(); if (bump_on) bump_cuts();
  feat_cuts_v9(); left_cuts_v9(); mid_cut_v9(); v9_lid_window();
}

// ---- Ansichten v9 ----
module plugs_v9() { color([0.2,0.4,0.2]) bx6(v9_rj); color([0.92,0.92,0.92]) bx6(v9_ua); color([0.9,0.5,0.1]) bx6(v9_st); dsock_model(); color(col_kb) kb_board(); color([0.95,0.5,0.1]) kb_conn(); }
col_fr = [0.26,0.26,0.29];   // Glasrahmen (dunkelgrau, hebt sich in den Ansichten vom Glas ab)
module inside_v9() { display_model(); color(col_fr) v9_frame(); v9_corner_screws_model(); pi_model(); standoffs_model(); ribbon_v9(); ugreen_v9(); plugs_v9(); if (show_cables) { cables_v9(); uc_v9(); } }
v9_ai = max(0, min(10, round((alpha-40)/2.5)));   // Index in den Tabellen von cable_v9.py (je 2.5 Grad)
module ext_cables_v9() { tube_c(usbca9_tab[v9_ai], col_uc, 4.0); tube_c(audio9_tab[v9_ai], col_au, 4.0); tube_c(board9_tab[v9_ai], col_st, 5.0); tube_c(net9_tab[v9_ai], col_nc, 3.0);
  tube_c(brd_xp_pts, col_st, 4); tube_c(brd_xd_pts, col_st, 4); }
col_lid = xray ? [0.30,0.45,0.75,0.35] : [0.30,0.45,0.75];
module assembly_v9(lid=true) {   // Fussplatte, Strebe wie v8.7; Kabel im Sockel aus cable_v9.py
  plate_col(); rail_col(); weights_model(); kfv_model(); kfv_screws_model(); kfv_inserts_model(); fl_screws_model(); fl_inserts_model();
  rw_col(); bracket_col(); dpose() { inside_v9(); if (lid) color(col_lid) v9_lid(); }
  disp_bumpers_model(); bumpers_model(); screws_model();
  if (show_cables) ext_cables_v9();
  if (show_strut) strut_col();
}
module v9_exploded() {   // D-System, R2: Schale (Rueckwand + UGREEN, Deckel 45 nach -x) hinten, Ring 18 davor, Anzeige mit Pi 60 davor, Eckschrauben hinter den Ecken
  color([0.55,0.56,0.6]) rw_solid(); ugreen_v9();
  translate([-45, 0, -25]) color(col_lid) v9_lid();
  color([0.8,0.8,0.82]) translate([v9_scr[0], v9_scr[1], -(hd+12)]) cylinder(d=3, h=8, $fn=16);
  translate([0, 0, 18]) { color([0.85,0.25,0.15]) v9_frame(); v9_glue_model(); }
  translate([0, 0, 60]) v9_mover();
  for (x=hx, u=hy) color([0.78,0.78,0.80]) translate([x, u, -14]) v9_cs_screw();
}
module inside_v9_noframe() { display_model(); pi_model(); standoffs_model(); ribbon_v9(); ugreen_v9(); plugs_v9(); if (show_cables) { cables_v9(); uc_v9(); } }
// ---- Einsetzen der Anzeige (R2): alles, was mit der Anzeige von vorn kommt (Glas, Modul, Pad, Rippen, Abstandshalter, 2-Pin-Stecker, Pi auf seinen Bolzen,
// Schnittstellenplatine, DSI-Band; seit Runde 9 auch die Aderpaare unter dem Pi und das Display-Stromkabel). Gerade Bahn in d; die Schale (Rueckwand + Ring + Deckel) steht fest.
module v9_mover() { display_model(); pi_model(); standoffs_model(); ribbon_v9(); dsock_model(); color(col_kb) kb_board(); color([0.95,0.5,0.1]) kb_conn(); v9_pairs(); tubeD(kb9_pw_pts, kb9_pw_dia, [0.85,0.1,0.1]); }
// Bahn: von L vor der Modelllage bis t1 hinter ihr (t1 = gf_ax - 0.02 = -0.02: kurz vor der Auflage der Abstandshalter, S 12). Minkowski mit einer Strecke in d ist exakt.
module v9_ins_sweep(t1=gf_ax - 0.02, L=60) minkowski() { children(); translate([0, 0, -t1]) cube([0.002, 0.002, L + t1]); }
module v9_shell() { rw_solid(); v9_frame(); v9_lid(); ugreen_v9(); }   // UGREEN liegt schon in den Schienen
// Kantenschnitte (je Teil eigene Farbe, render() haelt den CSG-Baum klein). Anzeige in der Einbaulage bei S 12 (seit Runde 7 die Modelllage, gf_ax 0).
module v9_cslab(b) bxd(b[0], b[1], b[2], b[3], -100, 100);
module v9_cut_parts(b, ax=gf_ax) {   // b: Scheibe [x0, x1, u0, u1]
  color([0.55,0.56,0.6]) render() difference() { intersection() { v9_cslab(b); rw_solid(); } v9_glue_model(0.3); }   // Rueckwand grau
  color([0.85,0.25,0.15]) render() difference() { intersection() { v9_cslab(b); v9_frame(); } v9_glue_model(0.3); }  // Ring rot
  color([0.2,0.85,0.25]) render() intersection() { v9_cslab(b); v9_glue_model(0.3); }                              // Klebefuge gruen (zur Ansicht 0.3 dick)
  color(col_lid) render() intersection() { v9_cslab(b); v9_lid(); }
  color([0.78,0.78,0.80]) render() intersection() { v9_cslab(b); v9_corner_screws(); }
  translate([0, 0, -ax]) {
    color([0.1,0.35,0.95]) render() intersection() { v9_cslab(b); translate([0, 0, -(v9_gd + glass_t)]) linear_extrude(glass_t) glr2d(); }   // Glas blau (Lage v9_gx)
    color([0.3,0.3,0.32]) render() intersection() { v9_cslab(b); translate([-plate_w/2, plate_y0, -v9_metal_d]) cube([plate_w, plate_h, v9_metal_d - v9_gd - glass_t]); }   // Modul / Blech
    color([0.85,0.7,0.2]) render() intersection() { v9_cslab(b); disp_back_v9(); }                                 // Abstandshalter, Rippen, Pad
  }
}
module v9_edge_section(u0=70) v9_cut_parts([-200, 200, u0, u0 + 2]);                               // Scheibe u u0..u0+2, Blick entlang u
module v9_corner_section(x0=hx[1]) v9_cut_parts([x0 - 1, x0 + 1, -10, 200]);                       // Scheibe x um die Eckschrauben, Blick entlang x
// Runde 7: Schnitt durch die USB-3-Buchse des Pi (Service-Stick, u 72.5) bis zur Rueckwand: Pi gruen, Buchsen und Stecker hell, Schnittstellenplatine, Rueckwand grau
module v9_usb_section(u0=71.5) { b = [-200, 200, u0, u0 + 2]; v9_cut_parts(b);
  color([0.1,0.55,0.25]) render() intersection() { v9_cslab(b); union() { pi_model(); standoffs_model(); } }
  color([0.9,0.5,0.1]) render() intersection() { v9_cslab(b); bx6(v9_st); }
  color(col_kb) render() intersection() { v9_cslab(b); union() { kb_board(); kb_conn(); } }
  color(col_nc) render() intersection() { v9_cslab(b); cables_v9(); }
}
module v9_back_view(lid=true) { color(col_disp) rw_solid(); inside_v9(); if (lid) color(col_lid) v9_lid(); }
v9_sec_x = [26, 37];   // Scheibe um den USB-C-Weg A (x 31.3): Mittelöffnung, Mittelkerbe, Bucht
module v9_section() intersection() { translate([v9_sec_x[0], -500, -500]) cube([v9_sec_x[1]-v9_sec_x[0], 1000, 1000]); union() { color(col_base) render(convexity=10) plate_solid(); color(xray ? [0.45,0.46,0.5,0.26] : [0.45,0.46,0.5]) cover_solid(); rail_col();
  rw_col(); dpose() inside_v9(); if (show_cables) ext_cables_v9(); } }
module v9_below() { color(col_base) render(convexity=10) plate_solid(); weights_model(); kfv_model(); rail_col(); rw_col(); dpose() inside_v9(); if (show_cables) ext_cables_v9(); }
// Runde 9: Schnitt x 33..39 durch die Schnittstellenplatine (Kante x 35.5) und den JST-Stecker (x 36..42), Blick entlang x: Rueckwand, Pi, Platine, Stecker, Kabel
module v9_board_section(x0=33, x1=39) { b = [x0, x1, -10, 200]; v9_cut_parts(b);
  color([0.1,0.55,0.25]) render() intersection() { v9_cslab(b); union() { pi_model(); standoffs_model(); } }
  color(col_kb) render() intersection() { v9_cslab(b); kb_board(); }
  color([0.97,0.97,0.95]) render() intersection() { v9_cslab(b); bx6(kb9_jst); }
  color([0.15,0.15,0.15]) render() intersection() { v9_cslab(b); bx6(kb9_dup); }
  color(col_st) render() intersection() { v9_cslab(b); cables_v9(); }
  color([0.95,0.95,0.9]) render() intersection() { v9_cslab(b); dsock_model(); }
}
