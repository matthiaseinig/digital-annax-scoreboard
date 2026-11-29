// CSG-Schnittpruefungen (OpenSCAD 2021.01). Aufruf siehe csg_checks.sh: je Pruefung ein Export, leeres Ergebnis (Warnung "empty") = keine Kollision.
// Teile aus enclosure.scad (include mit part="ring_print" = leere Ausgabe).
include <enclosure.scad>
chk = "";
al = 50;
eps = 0.01;
// Gleitscheibe M5 (DIN 125, Ø10 x 1.0, Bohrung 5.3) auf der Nabe: x = h_xr+piv_pad+0.5 .. +1.0, Mitte an der Drehachse (y 0, z zp), Wange beginnt bei cheek_x0
module washer(s) translate([s*(h_xr+piv_pad+0.5), 0, zp]) rotate([0, s*90, 0]) difference() { cylinder(d=10, h=1.0); translate([0,0,-1]) cylinder(d=5.3, h=3); }
module ring_zone(s) translate([s*(h_xr+piv_pad), 0, zp]) rotate([0, s*90, 0]) cylinder(d=11, h=0.5+1.0+0.2);   // Ring + Scheibe + Spiel bis zur Wange
module rw_at(a) translate([0,0,zp]) rotate([a,0,0]) translate([0,-u_p,d_p]) rw_solid();
module gt_at(a) translate([0,0,zp]) rotate([a,0,0]) translate([0,-u_p,d_p]) children();
// Fuehrungen: Sockel ohne Wangenrand (Wange ist Teil von sockel_solid)
if (chk=="washer_sockel")   for (s=[-1,1]) intersection() { translate([0,0,0]) washer(s); plate_solid(); }               // Scheibe gegen Wange
if (chk=="washer_rw")       for (s=[-1,1]) intersection() { translate([s*0,0,0]) washer(s); rw_at(al); }                   // Scheibe gegen Nabe/Ring
if (chk=="washer_gap_wange") for (s=[-1,1]) intersection() { translate([s*(h_xr+piv_pad+0.5+1.0+eps),0,zp]) rotate([0,s*90,0]) cylinder(d=10.2,h=0.2-2*eps); plate_solid(); }   // Luftspalt Scheibe..Wange muss frei sein
if (chk=="washer_gap_ring")  for (s=[-1,1]) intersection() { translate([s*(h_xr+piv_pad+eps),0,zp]) rotate([0,s*90,0]) cylinder(d=10.2,h=0.5-eps); plate_solid(); }  // Ring..Wange ohne Scheibe nur Luft?
if (chk=="strut_rw")        intersection() { strut_solid(); rw_solid_pose(); }
module rw_solid_pose() rw_at(alpha);
if (chk=="strut_display")   intersection() { strut_solid(); gt_at(alpha) display_model(); }
// Kontrollen (muessen treffen, sonst waeren die LEER-Ergebnisse wertlos)
if (chk=="ctrl_washer_ring")   intersection() { translate([-0.3,0,0]) washer(1); rw_at(al); }
if (chk=="ctrl_washer_wange")  intersection() { translate([0.5,0,0]) washer(1); plate_solid(); }
// Strebenlager M4: Schraube (Kopf links, Scheibe 0.8 unter dem Kopf, Mutter in der Tasche rechts), Mass aus den Parametern der Ohren
ear_out = st_t/2 + 0.5 + ear_t;                       // 24.5 Ohr aussen
bolt_x0 = -ear_out - 0.8; nut_x0 = ear_out - 3.6; nut_x1 = nut_x0 + 5.0;   // Scheibe unter dem Kopf, Mutter DIN 985 M4 (h 5.0) auf dem Taschenboden
bolt_len = nut_x1 + 0.7 - bolt_x0;                    // Schraubenspitze 0.7 (ein Gewindegang) ueber der Mutter
module at_hinge() translate([0, st_hy(alpha), st_hz(alpha)]) children();
module m4_bolt(len=bolt_len) at_hinge() translate([bolt_x0,0,0]) rotate([0,90,0]) cylinder(d=4, h=len, $fn=24);
module m4_nut() at_hinge() translate([nut_x0,0,0]) rotate([alpha,0,0]) rotate([0,90,0]) cylinder(d=7/cos(30), h=5.0, $fn=6);   // Sechskant wie die Tasche mit dem Display gedreht
module m4_head() at_hinge() translate([bolt_x0-2.2,0,0]) rotate([0,90,0]) cylinder(d=7.6, h=2.2, $fn=32);   // Linsenkopf ISO 7380
module m4_washer() at_hinge() translate([bolt_x0,0,0]) rotate([0,90,0]) difference() { cylinder(d=8, h=0.8, $fn=32); translate([0,0,-1]) cylinder(d=4.3, h=3, $fn=24); }
if (chk=="m4_bolt_rw")     intersection() { m4_bolt(); rw_at(alpha); }
if (chk=="m4_bolt_strut")  intersection() { m4_bolt(); strut_solid(); }
if (chk=="m4_nut_rw")      intersection() { m4_nut(); rw_at(alpha); }
if (chk=="m4_head_all")    intersection() { union() { m4_head(); m4_washer(); } union() { rw_at(alpha); strut_solid(); plate_solid(); lid_solid(); } }
if (chk=="ctrl_m4_bolt")   intersection() { translate([0, 0.5, 0]) m4_bolt(); rw_at(alpha); }
echo(str("M4 Schraube: Kopfunterseite x=", bolt_x0, " Mutter x=", nut_x0, "..", nut_x1, " Laenge min (Spitze buendig mit Mutter) ", nut_x1-bolt_x0, " mit 0.7 Ueberstand ", bolt_len));
if (chk=="m4_washer_rw")  intersection() { m4_washer(); rw_at(alpha); }
if (chk=="m4_washer_sockel") intersection() { m4_washer(); union() { plate_solid(); lid_solid(); strut_solid(); } }
if (chk=="m4_head_rw")  intersection() { m4_head(); rw_at(alpha); }
if (chk=="m4_tip")  intersection() { m4_bolt(55); union() { rw_at(alpha); strut_solid(); plate_solid(); lid_solid(); } }
if (chk=="v61_kb_rw")     intersection() { union() { kb_board(); kb_over(); kb_conn(); } rw_solid(); }                 // Platine, Ueberstand, Stecker gegen Rueckwand (Wand, Bosse, Fase)
if (chk=="v61_kb_pi")     intersection() { union() { kb_board(); kb_over(); kb_conn(); } union() { pi_model(); standoffs_model(); } }   // gegen Pi mit Kuehlkoerpern
if (chk=="v61_kb_ug")     intersection() { union() { kb_board(); kb_over(); kb_conn(); } ug_pocket(); }
if (chk=="ctrl_kb_rw")    intersection() { translate([0,0,-3.5]) kb_board(); rw_solid(); }                                // Kontrolle: 3.5 hoeher (10.5) muss die Wand treffen
if (chk=="v61_hs_vent")   intersection() { pi_xf() translate([22,19,pi_pcb+3]) cube([14,14,8+2.5]); rw_solid(); }   // CPU-Kuehlkoerper + 2.5 gegen Rueckwand und Waben: Luft >= 2.5 (Wand innen d 33.8, Kuehlkoerper bis 28.4)
if (chk=="v61_hs_rw")     intersection() { pi_xf() hs_local(); rw_solid(); }
if (chk=="ctrl_hs_vent")  intersection() { pi_xf() translate([22,19,pi_pcb+3]) cube([14,14,8+6]); rw_solid(); }   // Kontrolle: +6 muss die Wand treffen
// ---- v7 Fussplatte ----
module cabs(a=alpha) { for (i=[1:2]) tube_c(cab_T(i,a), cab_col[i], cab_dia[i]); tube_c(brd_xp_pts, col_st, 4); tube_c(brd_xd_pts, col_st, 4); }   // v7.4: ohne USB-C (eigene Pruefung v74_uc_*)
module plate_all() { plate_solid(); cover_solid(); }
module cab_base(a=alpha) intersection() { cabs(a); translate([-200, -40, -5]) cube([400, 400, zt+1]); }   // Kabelteile im Bereich der Platte (z <= zt+1)
if (chk=="v7_strut_plate")  intersection() { translate([0,0,0.01]) strut_solid(); plate_all(); }                  // Fussrund liegt auf der Platte (0.01 angehoben): leer
if (chk=="v7_strut_rail")   union() { for (s=[-1,1]) intersection() { strut_solid(); if (s>0) rail_r_solid(); else rail_l_solid(); } }
if (chk=="ctrl_strut_rail") intersection() { translate([0,0,-1.2]) strut_solid(); rail_r_solid(); }              // Kontrolle: muss treffen
if (chk=="v7_rail_plate")   intersection() { translate([0,0,0.01]) union() { rail_r_solid(); rail_l_solid(); } plate_solid(); }
if (chk=="ctrl_rail_plate") intersection() { translate([0,0,-0.3]) rail_r_solid(); plate_solid(); }
if (chk=="v7_rail_rw")      intersection() { union() { rail_r_solid(); rail_l_solid(); } rw_at(alpha); }
if (chk=="v7_strut_rw")     intersection() { strut_solid(); rw_at(alpha); }
if (chk=="v7_strut_bracket") intersection() { strut_solid(); dpose() bracket_solid(); }
if (chk=="ctrl_v7_strut_bracket") intersection() { strut_solid(); dpose() translate([0.6, 0, 0]) bracket_solid(); }   // Runde 13: Halter 0.6 in x (Spiel Ohr - Strebe 0.5): trifft
if (chk=="v7_plate_rw")     intersection() { plate_all(); rw_at(alpha); }                                           // Platte mit Wangen gegen Gehaeuse beim Schwenken
if (chk=="ctrl_plate_rw")   intersection() { translate([0,-4,0]) plate_all(); rw_at(alpha); }
if (chk=="v7_plate_disp")   intersection() { plate_all(); gt_at(alpha) display_model(); }
if (chk=="v7_rail_disp")    intersection() { union() { rail_r_solid(); rail_l_solid(); strut_solid(); } gt_at(alpha) display_model(); }
if (chk=="v7_cab_plate")    intersection() { cab_base(); plate_all(); }                                             // Kabel in Kerbe, Bucht, Zonen, Austritt
if (chk=="ctrl_cab_plate")  intersection() { translate([0,0,-1.5]) cab_base(); plate_all(); }
if (chk=="v7_cab_rw")       intersection() { cabs(); rw_at(alpha); }                                                 // Kabel gegen Gehaeuse (innen und Fenster)
if (chk=="ctrl_cab_rw")     intersection() { translate([0,0,3]) cabs(); rw_at(alpha); }
if (chk=="v7_cab_steel")    intersection() { cabs(); weights_model(); }
if (chk=="v7_cab_strut")    intersection() { cabs(); union() { strut_solid(); rail_r_solid(); rail_l_solid(); } }
if (chk=="v7_cab_pi")       intersection() { cabs(); gt_at(alpha) union() { pi_model(); standoffs_model(); kb_board(); kb_over(); } }
module cabs_no_audio(a=alpha) { for (i=[0,2]) tube_c(cab_T(i,a), cab_col[i], cab_dia[i]); }
if (chk=="v7_cab_ug")       intersection() { cabs_no_audio(); gt_at(alpha) ugreen_body(); }                     // USB-C, Platine gegen UGREEN mit Klinke (Audio beginnt am Stecker)
if (chk=="v7_cab_disp")     intersection() { cabs(); gt_at(alpha) display_model(); }
module hs_local_d() pi_xf() hs_local();
if (chk=="v7_weights_plate") intersection() { weights_model(); plate_all(); }
if (chk=="ctrl_weights_plate") intersection() { translate([0,0.5,0]) weights_model(); plate_all(); }   // v7.7: Kontrolle jetzt 0.5 in y (die Staebe liegen 0.1 vor der Rueckwand der Tasche; die alte Verschiebung 0.5 in x trifft die Rippen nicht)
// v7.3 Werkstoleranz: Stange 177.5 x 41.0 x 12.6 (Maximum) in jeder Tasche, ganz nach vorn/links geschoben; ohne die Quetschrippen muss sie frei liegen, mit den Rippen trifft nur deren Kuppe (Quetschvolumen)
module bar_max(dl=0) for (k=[0:bar_n-1]) translate([pk_x[0]+0.1, row_y[k]+0.1, z_fl+0.1]) cube([bar_lmax+dl, bar_wmax, bar_tmax]);
if (chk=="v7_bar_max_fit")   intersection() { bar_max(); difference() { plate_all(); crush_ribs(); } }
if (chk=="v7_bar_max_ribs")  intersection() { bar_max(); plate_all(); }
if (chk=="ctrl_bar_max")     intersection() { bar_max(0.7); difference() { plate_all(); crush_ribs(); } }
// ---- v7.4 linke Wand: Fenster A (RJ45, Klappe) und B (Stick), USB-C-Adapter mit Netzteilstecker ----
module table_cut() translate([-300, -300, -50]) cube([600, 600, 50]);
module t_parts() union() { plate_all(); strut_solid(); rail_r_solid(); rail_l_solid(); table_cut(); }
module sticks() { stick_model(0); stick_model(1); stick_model(0, 50); stick_model(1, 50); }
if (chk=="v74_stick_rw")    intersection() { sticks(); rw_solid(); }                                             // Sticks (45 und 50 lang) am hinteren Stapel gegen Gehaeuse inkl. Klappenschienen
if (chk=="ctrl_stick_rw")   intersection() { translate([0, 12, 0]) stick_model(0); rw_solid(); }                  // Kontrolle: 12 in u versetzt muss die Wand treffen
if (chk=="v74_stick_front_rw") intersection() { stick_model(2); rw_solid(); }                                    // vorderer Stapel oben: trifft die Klappenschiene (nicht bedient)
if (chk=="v74_rj45_rw")     intersection() { rj45_model(); rw_solid(); }
if (chk=="ctrl_rj45_rw")    intersection() { translate([0, 9, 0]) rj45_model(); rw_solid(); }
if (chk=="v74_hatch_rw")    intersection() { hatch_solid(false); rw_solid(); }                                   // Klappe ohne Reibrippen gegen Gehaeuse
if (chk=="v74_hatch_rib")   intersection() { hatch_solid(true); rw_solid(); }                                    // mit Rippen: nur Quetschvolumen
if (chk=="v74_hatch_rj45")  intersection() { hatch_solid(false); rj45_model(); }                                 // Klappe in Schliessstellung gegen den Stecker: Weg der Klappe nach hinten ist frei (Stecker nur im geoeffneten Zustand)
if (chk=="v74_stick_t")     intersection() { gt_at(alpha) sticks(); t_parts(); }                                  // Sticks gegen Platte (mit Wangen), Strebe, Schienen, Tisch
if (chk=="v74_rj45_t")      intersection() { gt_at(alpha) rj45_model(); t_parts(); }
if (chk=="v74_uc_t")        intersection() { gt_at(alpha) uc_plug_model(); t_parts(); }                          // USB-C Adapter + Netzteilstecker gegen Platte, Strebe, Schienen, Tisch
module uc_cable() tube_c(cab_T(0), cab_col[0], cab_dia[0]);
if (chk=="v74_uc_cable_t")  intersection() { uc_cable(); t_parts(); }                    // v7.5: USB-C-Kabel (Weg je uc_mode; mit -D uc_mode="wide" die v7.4-Huellkurve: Konflikt) gegen Platte, Wangen, Strebe, Schienen, Tisch
if (chk=="v75_uc_cable_disp") intersection() { uc_cable(); gt_at(alpha) display_model(); }                           // Kabel gegen Anzeige (Glas, Modul, Platte)
if (chk=="v75_uc_cable_rw")   intersection() { uc_cable(); rw_at(alpha); }                                           // Kabel gegen Rueckwand (Kerbe!)
if (chk=="v75_uc_cable_pi")   intersection() { uc_cable(); gt_at(alpha) union() { pi_model(); standoffs_model(); ugreen_body(); kb_board(); kb_over(); kb_conn(); hs_local_d(); } }
if (chk=="v75_uc_cable_ug")   intersection() { uc_cable(); union() { tubeD(ug_usb_pts(), 3, [0,0,0]); } }
if (chk=="v75_uc_plug_cable") intersection() { gt_at(alpha) uc_plug_model(); uc_cable(); }                            // Stecker und Kabel beruehren sich nur am Uebergang
if (chk=="v74_uc_cheek")    intersection() { gt_at(alpha) uc_plug_model(); cheeks(); }
if (chk=="v74_uc_rw")       intersection() { uc_plug_model(); rw_solid(); }                                      // Adapter und Stecker gegen Rueckwand (Fenster)
if (chk=="v74_uc_pi")       intersection() { uc_plug_model(); union() { pi_model(); standoffs_model(); ugreen_body(); kb_board(); kb_over(); kb_conn(); hs_local_d(); } }
if (chk=="v74_ug_cable_rw") intersection() { tubeD(ug_usb_pts(), 3, [0,0,0]); rw_solid(); }                      // UGREEN-USB-Kabel durch Deckenloch und Fenster B
if (chk=="v74_ug_rj45")     intersection() { tubeD(ug_usb_pts(), 3, [0,0,0]); rj45_model(); }
if (chk=="v74_ug_stick")    intersection() { tubeD(ug_usb_pts(), 3, [0,0,0]); sticks(); }
if (chk=="v7_cover_plate")  intersection() { translate([0,0,-0.01]) cover_solid(); plate_solid(); }
if (chk=="v7_washer_plate") for (s=[-1,1]) intersection() { washer(s); plate_solid(); }
if (chk=="v7_pivot_cheek")  intersection() { rw_at(alpha); plate_solid(); }

// ---- v7.1 KFV-60-Kapsel ----
module kfv_bodies() for (s=[-1,1]) translate([s*kfv_x, pod_yi+0.01, kfv_z]) rotate([-90,0,0]) cylinder(d=kfv_clear, h=kfv_reserve-0.02, $fn=48);
module plugs() for (s=[-1,1]) translate([s*kfv_x, y_rp+0.01, kfv_z]) rotate([-90,0,0]) { translate([0,0,2]) cylinder(d=17, h=55); }
if (chk=="v7_kfv_zone")    intersection() { kfv_bodies(); plate_solid(); }   // v8.2: nur Platte + Kapsel (der Boden im Deckel laeuft durch die Reserve Ø28, dort sitzen nur KFV-Koerper Ø18 und Mutter: v82_floor_kfv)                                   // Mutterzonen Ø28 x 30 frei
if (chk=="ctrl_kfv_zone")  intersection() { translate([0,0,3]) kfv_bodies(); plate_solid(); }
if (chk=="v7_kfv_cab")     intersection() { kfv_bodies(); for (i=[1:2]) tube_c(cab_T(i), cab_col[i], cab_dia[i]); }
if (chk=="v7_kfv_steel")   intersection() { kfv_bodies(); weights_model(); }
if (chk=="v7_pod_parts")   intersection() { plate_solid(); union() { strut_solid(); rail_r_solid(); rail_l_solid(); gt_at(alpha) display_model(); } }
if (chk=="v7_plug_parts")  intersection() { plugs(); union() { strut_solid(); rail_r_solid(); rail_l_solid(); plate_all(); rw_at(alpha); } }
module strut_lift(d) translate([0, st_hy(alpha), st_hz(alpha)]) rotate([d,0,0]) translate([0, -st_hy(alpha), -st_hz(alpha)]) strut_solid();   // v7.5: Vorzeichen korrigiert (rotate([+d]) hebt den Fuss um das Gelenk; mit -d senkte die Pruefung den Fuss in die Dachhaut: 2906 mm3 waren ein Pruefungsfehler)
if (chk=="v7_strut_lift")  for (d=[2:2:8]) intersection() { strut_lift(d); plate_solid(); }
if (chk=="ctrl_strut_lift") for (d=[2:2:8]) intersection() { translate([0, st_hy(alpha), st_hz(alpha)]) rotate([-d,0,0]) translate([0, -st_hy(alpha), -st_hz(alpha)]) strut_solid(); plate_solid(); }   // Kontrolle: altes Vorzeichen (Fuss in die Platte) muss treffen                   // Loesen: Strebe um das Gelenk anheben (bis 8 Grad), Kapsel bleibt frei

// ---- v7.5 Puffer der Anzeige: Mulden (bump_cuts) in der Rueckwand ----
if (chk=="v75_bump_rw")        intersection() { disp_bumpers_model(); dpose() rw_solid(); }                           // Puffer (Ø8 x 1.5, 0.5 versenkt) gegen Rueckwand mit Mulde: leer
if (chk=="ctrl_bump_rw")       intersection() { disp_bumpers_model(); dpose() rw_solid(); }                           // mit -D bump_on=false: muss treffen (Puffer in der Wand)
if (chk=="v75_bump_cut_disp")  intersection() { dpose() { bump_cuts(); } dpose() display_model(); }                   // Mulde gegen Anzeige (Platte, Modul): leer
// ---- v7.5 USB-C nach links (uc_dir = -1): Stecker laeuft in -x; Gerade des Kabels (Ø6) weiter bis zur linken Wand gegen Pi, UGREEN, Platine, Kabel, Wand ----
module uc_run_left() bxd(-78, uc_cx - uc_s_w/2 - uc_psu_l, uc_sc-3, uc_sc+3, uc_dc-3, uc_dc+3);
if (chk=="v75_uc_left_run") intersection() { uc_run_left(); union() { pi_model(); standoffs_model(); ugreen_body(); kb_board(); kb_over(); kb_conn(); hs_local_d(); tubeD(cab_D(1), 6, [0,0,0]); tubeD(cab_D(2), 5, [0,0,0]); tubeD(ug_usb_pts(), 3, [0,0,0]); } }
if (chk=="v75_uc_left_run_rw") intersection() { uc_run_left(); rw_solid(); }
// ---- v7.5 Option D2: Adapter (breite Flaeche) um 180 Grad gedreht, Buchse zeigt zur Anzeige: Koerper und Netzteilstecker gegen Anzeige ----
module d2_flipped() { bxd(uc_cx-6, uc_cx+6, uc_face-17, uc_face, 2*uc_dc-(17.6+14), 2*uc_dc-17.6); bxd(uc_cx-6, uc_cx+6, uc_face-7-3.5, uc_face-7+3.5, 2*uc_dc-(17.6+14+25), 2*uc_dc-(17.6+14)); }
if (chk=="v75_d2_flip_disp") intersection() { d2_flipped(); display_model(); }

// ---- v7.7 Netzwerkkabel (UniFi-Patchkabel Ø3, Steckerquader 11.7 x 14 x 30) und Zusatzstahl links 25 x 12 x 72 ----
module nc_cable() tube_c(nc_row(), col_nc, nc_dia);
module nc_cabs(a=alpha) { for (i=[1:2]) tube_c(cab_T(i,a), cab_col[i], cab_dia[i]); tube_c(brd_xp_pts, col_st, 4); tube_c(brd_xd_pts, col_st, 4); uc_cable(); }
if (chk=="v77_nc_t")         intersection() { nc_cable(); t_parts(); }                                                 // Kabel gegen Platte, Wangen, Strebe, Schienen, Tisch
if (chk=="ctrl_nc_t")        intersection() { translate([0,0,-30]) nc_cable(); plate_all(); }                          // Kontrolle: 30 tiefer muss Plattendach und Wange treffen
if (chk=="v77_nc_disp")      intersection() { nc_cable(); gt_at(alpha) display_model(); }                              // Kabel gegen Anzeige (Glas, Modul, Platte)
if (chk=="v77_nc_rw")        intersection() { nc_cable(); rw_at(alpha); }                                              // Kabel gegen Rueckwand (Fenster A, Rand, Klappenschienen)
if (chk=="ctrl_nc_rw")       intersection() { nc_cable(); gt_at(alpha) translate([0,12,0]) rw_solid(); }               // Kontrolle: Gehaeuse 12 in u versetzt (Fenster A weg vom Kabel) muss die Wand treffen
if (chk=="v77_nc_pi")        intersection() { nc_cable(); gt_at(alpha) union() { pi_model(); standoffs_model(); ugreen_body(); kb_board(); kb_over(); kb_conn(); hs_local_d(); } }
if (chk=="v77_nc_ug")        intersection() { nc_cable(); gt_at(alpha) tubeD(ug_usb_pts(), 3, [0,0,0]); }              // gegen das UGREEN-USB-Kabel (Schlaufe aussen)
if (chk=="v77_nc_stick")     intersection() { nc_cable(); gt_at(alpha) sticks(); }
if (chk=="v77_nc_steel")     intersection() { nc_cable(); weights_model(); }
if (chk=="v77_nc_cabs")      intersection() { nc_cable(); nc_cabs(); }                                                 // gegen USB-C, Audio, Platinenkabel
if (chk=="v77_nc_plug_cable") intersection() { nc_cable(); gt_at(alpha) rj45_model(); }                                // Uebergang Stecker / Kabel (Kappe der Kugel), kein Konflikt
if (chk=="v77_xs_weights_plate")  intersection() { weights_model(); plate_all(); }                                     // Haupt- und Zusatzstahl frei in den Taschen
if (chk=="ctrl_xs_weights_plate") intersection() { translate([1.0,0,0]) weights_model(); plate_all(); }                // Kontrolle: 1.0 in x muss die Rippen des Zusatzstahls treffen
module xs_max(dw=0, dl=0) translate([xs_px[0]+0.1, xs_py[0]+0.1, z_fl+0.1]) cube([xs_wmax+dw, xs_lmax+dl, bar_tmax]);
if (chk=="v77_xs_bar_max_fit")    intersection() { xs_max(); difference() { plate_all(); xs_ribs(); } }               // Stab 26.0 x 74.5 x 12.6 frei ohne Rippen
if (chk=="v77_xs_bar_max_ribs")   intersection() { xs_max(); plate_all(); }                                            // mit Rippen: nur Quetschvolumen
if (chk=="ctrl_xs_bar_max")       intersection() { xs_max(0.5, 0.5); difference() { plate_all(); xs_ribs(); } }        // Kontrolle: 0.5 groesser muss die Tasche treffen
if (chk=="v77_xs_cab")            intersection() { union() { nc_cabs(); } union() { translate([xs_px[0], xs_py[0], z_fl]) cube([xs_px[1]-xs_px[0], xs_py[1]-xs_py[0], z_ceil-z_fl]); xs_frame(); } }   // Kabel gegen Tasche und Rahmen des Zusatzstahls
if (chk=="v77_xs_parts")          intersection() { union() { xs_frame(); xs_ribs(); }  union() { strut_solid(); rail_r_solid(); rail_l_solid(); gt_at(alpha) display_model(); rw_at(alpha); } }
// v7.8: M5-Bohrung der Naben (beide Seiten, Ø5.2 in der Bohrung Ø5.4, Achse u_p / d_p, von der Nabeninnenseite x 62 bis ueber den Aussenpad): muss in der Rueckwand LEER sein (v7.7: links fehlte die Bohrung, xcyl mit negativer Hoehe)
module hub_bore_probe(s, d=5.2) translate([0, u_p, -d_p]) xcyl(min(s*(pivot_x_in+0.5), s*(h_xr+piv_pad-0.5)), max(s*(pivot_x_in+0.5), s*(h_xr+piv_pad-0.5)), d, d);
if (chk=="v78_hub_bore_r")        intersection() { hub_bore_probe(1); rw_solid(); }
if (chk=="v78_hub_bore_l")        intersection() { hub_bore_probe(-1); rw_solid(); }
if (chk=="ctrl_v78_hub_bore")     intersection() { hub_bore_probe(-1, 9); rw_solid(); }                                // Kontrolle: Ø9 muss die Nabe treffen (Nabenwand um die Bohrung)
// v7.8: Gravuren offen zur Aussenflaeche: die Flaeche der Buchstaben, 0.1 tief unter der Hinterseite (d hd), muss in der Rueckwand LEER sein (v7.7: Gravur lag 0.6 darunter, die Haut darueber war Material)
if (chk=="v78_lbl_open")          intersection() { translate([0,0,-hd]) linear_extrude(0.1) projection() housing_labels(); rw_solid(); }
if (chk=="ctrl_v78_lbl_open")     intersection() { translate([0,0,-hd+0.9]) linear_extrude(0.1) projection() housing_labels(); rw_solid(); }   // Kontrolle: unter dem Gravurgrund (0.8) ist Wand
// ---- v7.9 Netzteil (uc_mode "base") und Netzwerk unter der Platte: Kerben links/rechts, Austritt hinten links, Eckausschnitt, Binderoesen, Binderbuegel ----
// Die Netzwerk-Pruefungen v77_nc_* pruefen seit v7.9 den neuen Weg (nc_tab). Hier die Netzteil-Pruefungen und die neuen Teile.
module pw_cable() uc_cable();
if (chk=="v79_pw_t")       intersection() { pw_cable(); t_parts(); }                                                   // Netzteilkabel gegen Platte (Kerbe, Bucht, Buegel, Zone, Austritt), Wangen, Strebe, Schienen, Tisch
if (chk=="v79_pw_rw")      intersection() { pw_cable(); rw_at(alpha); }                                                // gegen Rueckwand (Eckausschnitt, Binderoese)
if (chk=="v79_pw_disp")    intersection() { pw_cable(); gt_at(alpha) display_model(); }
if (chk=="v79_pw_pi")      intersection() { pw_cable(); gt_at(alpha) union() { pi_model(); standoffs_model(); ugreen_body(); kb_board(); kb_over(); kb_conn(); hs_local_d(); ribbon_model(); dpw_model(); } }
if (chk=="v79_pw_steel")   intersection() { pw_cable(); weights_model(); }
if (chk=="v79_pw_cabs")    intersection() { pw_cable(); union() { for (i=[1:2]) tube_c(cab_T(i), cab_col[i], cab_dia[i]); tube_c(brd_xp_pts, col_st, 4); tube_c(brd_xd_pts, col_st, 4); nc_cable(); gt_at(alpha) tubeD(ug_usb_pts(), 3, [0,0,0]); } }
module pw_plug_sweep() bxd(uc_psu[0], h_xr+8, uc_psu[2], uc_psu[3], uc_psu[4], uc_psu[5]);   // Netzteilstecker von seinem Sitz bis 8 vor die Seitenwand (Einstecken von aussen)
if (chk=="v79_pw_plug_insert") intersection() { pw_plug_sweep(); rw_solid(); }                                      // Weg des Steckers durch das Steckerfenster: leer
if (chk=="v79_pw_plug_pi")  intersection() { pw_plug_sweep(); union() { pi_model(); standoffs_model(); ribbon_model(); dpw_model(); kb_board(); kb_conn(); } }
if (chk=="ctrl_v79_pw_rw") intersection() { pw_cable(); gt_at(alpha) translate([0,6,0]) rw_solid(); }                  // Kontrolle: Gehaeuse 6 in u versetzt (Schlitz weg vom Kabel) muss die Wand treffen
if (chk=="ctrl_v79_pw_plug") intersection() { translate([0,0,-1.5]) pw_plug_sweep(); rw_solid(); }                     // Kontrolle: Stecker 1.5 tiefer (d) muss das Fenster treffen
if (chk=="ctrl_v79_pw_t")  intersection() { translate([5,0,0]) pw_cable(); plate_all(); }                              // Kontrolle: 5 nach rechts muss Kerbenrand, Wange oder Seitenwand treffen
if (chk=="ctrl_v79_nc_t")  intersection() { translate([-5,0,0]) nc_cable(); plate_all(); }                             // Kontrolle: Netzwerkkabel 5 nach links muss Zusatzstahl, Kerbenrand oder Buegel treffen
if (chk=="v79_lug_t")      intersection() { gt_at(alpha) tie_lugs(); t_parts(); }                                      // Binderoesen gegen Platte, Wangen, Strebe, Schienen, Tisch
if (chk=="v79_lug_parts")  intersection() { tie_lugs(); union() { pi_model(); ugreen_body(); tubeD(ug_usb_pts(), 3, [0,0,0]); bracket_solid(); } }
if (chk=="v83_ug_body_rw")   intersection() { ugreen_body(); rw_solid(); }                                        // v8.3: UGREEN-Koerper (mit Klinke und USB-Kabel) gegen die Rueckwand samt Tasche: leer
// v8.3 (Netzteilstecker und UGREEN gemessen 2026-11-25): Luft-Pruefungen mit aufgeblasenem Kabel / Stecker (0.5 mm je Seite = Forderung), Kontrollen mit mehr Aufblasung muessen treffen
module pw_cable_m(c) tube_c(cab_T(0), cab_col[0], cab_dia[0]+2*c);
module pw_plug_sweep_m(c) bxd(uc_psu[0], h_xr+8, uc_psu[2]-c, uc_psu[3]+c, uc_psu[4]-c, uc_psu[5]+c);
module x_lt100() translate([-300, -100, -50]) cube([400, 400, 100]);                                    // nur x < 100: dahinter liegt das Kabel mit 0.3 Luft auf dem Deckel
if (chk=="v83_pw_plug_margin")      intersection() { pw_plug_sweep_m(0.5); rw_solid(); }                // Stecker (10.2 x 8) im Fenster der Seitenwand: 0.5 Luft rundum
if (chk=="ctrl_v83_pw_plug_margin") intersection() { pw_plug_sweep_m(0.7); rw_solid(); }                // Kontrolle: Fenster hat 0.6 Spiel, 0.7 muss treffen
if (chk=="v83_pw_rw_margin")        intersection() { pw_cable_m(0.5); rw_at(alpha); }                   // Kabel (Eckausschnitt, Schlitz, Oese): 0.5 Luft
if (chk=="ctrl_v83_pw_rw_margin")   intersection() { pw_cable_m(3.0); rw_at(alpha); }
if (chk=="v83_pw_notch_margin")     intersection() { pw_cable_m(0.5); plate_all(); x_lt100(); }         // Kabel (Kerbe, Wange, Buegel, Bucht): 0.5 Luft
if (chk=="ctrl_v83_pw_notch_margin") intersection() { pw_cable_m(3.0); plate_all(); x_lt100(); }
module ug_body_only() { translate([ug_x0, ug_u, -ug_d]) rotate([0,90,0]) linear_extrude(ad_l) stadium(ad_w, ad_h); translate([ug_x1, ug_u, -ug_d]) rotate([0,90,0]) cylinder(d=ug_plug_d, h=ug_plug_l, $fn=24); }   // v8.5: Koerper (42 samt Kappe), Klinke ohne USB-Kabel (das Kabel liegt in den Haltenasen, nicht in der Tasche)
if (chk=="v84_ug_slack_l")   intersection() { translate([-0.95,0,0]) ug_body_only(); rw_solid(); }                                  // v8.4: UGREEN-Koerper 0.95 nach links verschoben (Spiel in x je Seite 1.0, gesamt 2.0): leer
if (chk=="v84_ug_slack_r")   intersection() { translate([0.95,0,0]) ug_body_only(); rw_solid(); }                                   // v8.4: 0.95 nach rechts: leer
if (chk=="ctrl_v84_ug_slack_l") intersection() { translate([-1.1,0,0]) ug_body_only(); rw_solid(); }                                // Kontrolle: 1.1 nach links muss die linke Endwand treffen
if (chk=="ctrl_v84_ug_slack_r") intersection() { translate([1.1,0,0]) ug_body_only(); rw_solid(); }                                 // Kontrolle: 1.1 nach rechts muss die rechte Endwand treffen
module ug_full_body(l, dx) translate([-40 - l/2 + dx, ug_u, -ug_d]) rotate([0,90,0]) linear_extrude(l) stadium(ad_w, ad_h);   // v8.5: UGREEN-Koerper l lang (ganzer Querschnitt 18 x 13), Mitte der Tasche x -40, um dx versetzt
if (chk=="v85_ug_43_l")  intersection() { ug_full_body(43, -0.4); rw_solid(); }      // v8.5: Koerper 43.0 (42 + 1 Messfehler), 0.4 nach links: leer
if (chk=="v85_ug_43_r")  intersection() { ug_full_body(43, 0.4); rw_solid(); }       // 0.4 nach rechts: leer
if (chk=="ctrl_v85_ug_44_5") intersection() { ug_full_body(44.5, 0); rw_solid(); }   // Kontrolle: 44.5 lang trifft die Endwaende
if (chk=="ctrl_v83_ug_body_rw")     intersection() { translate([0,1,0]) ugreen_body(); rw_solid(); }    // Kontrolle: UGREEN-Koerper 1 in u versetzt muss die Tasche treffen
if (chk=="v79_lug_open")   intersection() { union() { bxd(-73.4, -65.6, 39.1, 41.9, hd+1.0, hd+2.4); bxd(64.1, 69.9, 35.6, 38.4, hd+0.9, hd+2.3); } rw_solid(); }   // Tunnel der Oesen frei
if (chk=="v79_staple_open") intersection() { union() { translate([96.1, 25, 0.9]) cube([2.8, 5, 5.5]); translate([-116.9, 35.6, 0.9]) cube([12.8, 2.8, 5.6]); } plate_solid(); }   // Oeffnung unter dem Steg der Buegel frei (Binder)
if (chk=="ctrl_v79_notch") intersection() { union() { pw_cable(); nc_cable(); } intersection() { union() { notch_at(ws_l, ws_yb); notch_at(ws_r, ws_yb); } difference() { fp_outer(); fp_cavity(); } } }   // Kontrolle: die Kabel laufen durch das, was ohne die neuen Kerben Vorderwand und Decke waere (muss treffen)
// ---- v8.0: Platte kopfueber, KFV-Kapsel als Klebeteil, Binderbloecke, Haltenasen UGREEN, Umklappgrenze ----
module tie_tunnels(dz=0) for (b=tbk) translate([(b[0]+b[1])/2-1.5, b[2]-0.5, b[5]+0.1+dz]) cube([3.0, b[3]-b[2]+1, 1.4]);
if (chk=="v80_box_plate")      intersection() { kfv_box_solid(); plate_part(); }                                         // Kapsel und Platte ueberlappen nicht
if (chk=="ctrl_v80_box_plate") intersection() { translate([0,0,-0.5]) kfv_box_solid(); plate_part(); }                    // Kontrolle: 0.5 tiefer muss treffen
if (chk=="v80_box_play")       for (s=[-1,1]) intersection() { translate([s*0.15,0,0]) kfv_box_solid(); plate_part(); }  // Fuehrungsrippen haben >= 0.15 Spiel je Seite
if (chk=="ctrl_v80_box_play")  intersection() { translate([0.3,0,0]) kfv_box_solid(); plate_part(); }                     // Kontrolle: 0.3 versetzt trifft (Spiel 0.2)
if (chk=="v80_box_parts")      intersection() { kfv_box_solid(); union() { rail_r_solid(); rail_l_solid(); strut_solid(); weights_model(); cover_solid(); gt_at(alpha) display_model(); rw_at(alpha); } }
if (chk=="v80_plate_zt")       intersection() { plate_part(); translate([-200, -100, zt+0.001]) cube([400, 400, 20]); }   // nichts ueber der Oberseite (Druck kopfueber)
if (chk=="v80_tie_open")       intersection() { tie_tunnels(); plate_solid(); }                                          // Tunnel der Binderbloecke frei
if (chk=="ctrl_v80_tie_open")  intersection() { tie_tunnels(-1.0); plate_solid(); }                                      // Kontrolle: 1 tiefer ist Block
if (chk=="v80_tie_cab")        intersection() { cabs(alpha); tie_blocks(); }                                             // Audio und Platinenkabel frei von den Bloecken
if (chk=="v80_tie_relief")     intersection() { translate([-53.2, 43.2, 5]) cube([3.2, 1.6, 10]); plate_solid(); }       // Platz fuer den Binder hinter dem Platinenkabel (Schlitz in der Rippe)
if (chk=="v80_tie_relief_r")   intersection() { translate([49.4, 43.2, 5]) cube([3.2, 1.6, 10]); plate_solid(); }          // v9 Runde 14: derselbe Schlitz hinter dem Block x 47..55 (Audiokabel)
if (chk=="ctrl_v80_tie_relief_r") intersection() { translate([53.4, 43.2, 5]) cube([3.2, 1.6, 10]); plate_solid(); }      // Kontrolle: 4 daneben steht die Rippe (trifft)
// Schlitze hinter den Binderbloecken bleiben nach aussen zu: unten Deckel (Spalte z zb..z_fl), oben die Haut (z_ceil..zt); seitlich liegen Bucht und Stahltasche (innen)
rel_x = [[-53.4, -49.8], [49.2, 52.8]];
if (chk=="v9_tie_relief_closed")  for (r=rel_x) { difference() { translate([r[0], y_cov-0.1, zb]) cube([r[1]-r[0], row_y[0]+0.05-y_cov+0.1, z_fl-zb-0.01]); cover_solid(); }
                                                   difference() { translate([r[0], y_cov-0.1, z_ceil+0.01]) cube([r[1]-r[0], row_y[0]+0.05-y_cov+0.1, zt-z_ceil-0.01]); plate_part(); } }
if (chk=="ctrl_v9_tie_relief_closed") for (r=rel_x) { difference() { translate([r[0], y_cov-0.1, zb]) cube([r[1]-r[0], row_y[0]+0.05-y_cov+0.1, z_fl-zb-0.01]); translate([0,0,0.1]) cover_solid(); } }   // Kontrolle: Deckel 0.1 hoeher laesst den Schlitz unten offen (trifft)
if (chk=="v80_ughook_cable")   intersection() { tubeD(ug_usb_pts(), 3, [0,0,0]); ug_hooks(); }                           // UGREEN-Kabel unter den Nasen frei
if (chk=="ctrl_v80_ughook")    intersection() { translate([0,0,-0.5]) tubeD(ug_usb_pts(), 3, [0,0,0]); ug_hooks(); }     // Kontrolle: Kabel 0.5 hoeher (d) trifft die Nasen
if (chk=="v80_ughook_parts")   intersection() { ug_hooks(); union() { rj45_model(); stick_model(0); stick_model(1); hatch_solid(); tubeD([for (p=nc_row()) toD(p)], 3, [0,0,0]); } }
if (chk=="v80_fold")           intersection() { rw_at(alpha); union() { plate_all(); rail_r_solid(); rail_l_solid(); } } // Frage 1: Rueckwand (ohne Strebe, Halter) gegen Platte, Kapsel, Schienen bei kleinen Winkeln (-D alpha=...)
if (chk=="v80_fold_disp")      intersection() { gt_at(alpha) display_model(); plate_all(); }                             // Frage 1: Display gegen Wangen und Platte bei kleinen Winkeln
// ---- v8.1: KFV-Kapsel geschraubt (2 x M3 x 12 von oben): Pfosten und Pads, Schrauben, Zugang ----
module scr_driver(h=40) for (s=[-1,1]) translate([s*scr_x, scr_y, pod_zt]) cylinder(d=12, h=h, $fn=24);       // Zugang von oben: Schraubendreher / Sechskantschluessel Ø12 ueber der Senkung
module scr_hw() { scr_posts(); scr_pad(); kfv_screws_model(); }
if (chk=="v81_pad_post")        intersection() { scr_pad(); scr_posts(); }                                       // Pad liegt auf dem Pfosten: nur Beruehrung (0)
if (chk=="ctrl_v81_pad_post")   intersection() { translate([0,0,-0.5]) scr_pad(); scr_posts(); }                 // Kontrolle: 0.5 tiefer trifft
if (chk=="ctrl_v81_post_rib")   intersection() { translate([-0.3,0,0]) kfv_box_solid(); scr_posts(); }          // Kontrolle: Kapsel 0.3 nach innen: Rippe trifft den Pfosten (Spiel 0.2 + 0.05)
if (chk=="v81_screw_box")       intersection() { kfv_screws_model(); kfv_box_solid(); }                         // Schraube Ø3 / Kopf Ø5.5 frei in Loch Ø3.4 / Senkung Ø6.2
if (chk=="ctrl_v81_screw_box")  intersection() { translate([0.4,0,0]) kfv_screws_model(); kfv_box_solid(); }    // Kontrolle: 0.4 versetzt trifft
if (chk=="v81_screw_plate")     intersection() { kfv_screws_model(); plate_part(); }                            // Schraubenspitze (z 15.8) endet im Einsatzloch (Boden z 14.5), nichts anderes
if (chk=="ctrl_v81_screw_plate") intersection() { translate([0,0,-2]) kfv_screws_model(); plate_part(); }       // Kontrolle: M3 x 14 (Spitze z 13.8) stiesse auf den Lochboden
if (chk=="v81_post_kfv")        intersection() { scr_hw(); union() { kfv_bodies(); kfv_model(); } }             // Pfosten, Pads, Schrauben gegen Mutterzonen und KFV 60 (Pfosten ab x 31.5, Zone x 6..34 erst ab y 188.4)
if (chk=="v81_post_cab")        intersection() { union() { scr_posts(); scr_pad(); } cabs(); }                  // Pfosten und Pads gegen Platinenkabel, Audio, Aderpaare XP / XD
if (chk=="ctrl_v81_post_cab")   intersection() { translate([0,0,-4]) scr_posts(); cabs(); }                      // Kontrolle: Pfosten 4 tiefer trifft das Platinenkabel (z <= 10, Pfosten ab 12.5)
if (chk=="v81_screws_cab")      intersection() { kfv_screws_model(); cabs(); }
if (chk=="v81_post_parts")      intersection() { scr_hw(); union() { rail_r_solid(); rail_l_solid(); strut_solid(); weights_model(); cover_solid(); gt_at(alpha) display_model(); rw_at(alpha); } }
if (chk=="v81_scr_access")      intersection() { scr_driver(); union() { strut_solid(); rw_at(alpha); gt_at(alpha) display_model(); gt_at(alpha) pi_model(); rail_r_solid(); rail_l_solid(); bracket_at(); } }   // Zugang von oben Ø12 x 40 frei
if (chk=="ctrl_v81_scr_access") intersection() { translate([0,0,-10]) scr_driver(); kfv_box_solid(); }          // Kontrolle: bis in das Dach hinunter getroffen
module bracket_at() gt_at(alpha) bracket_solid();

// v8.2: Kapselboden im Deckel (2 Bodenschrauben M3 x 6 von unten in Bosse der Kapsel)
module cover_plain() translate([0,0,zb]) linear_extrude(fc_t) cover_plan();
module fl_nut_hex() for (s=[-1,1]) translate([s*kfv_x, y_rp, kfv_z]) rotate([-90,0,0]) translate([0,0,-pod_wall-3]) cylinder(d=24/cos(30), h=3, $fn=6);
if (chk=="v82_floor_box")        intersection() { cover_solid(); kfv_box_solid(); }                                     // Boden gegen Kapsel: nur Beruehrung (0)
if (chk=="ctrl_v82_floor_box")   intersection() { translate([0,0,0.5]) cover_solid(); kfv_box_solid(); }                // Kontrolle: 0.5 hoch trifft
if (chk=="v82_floor_plate")      intersection() { cover_solid(); plate_part(); }                                         // Boden gegen Platte (Durchlass fl_slot, Seitenwaende der Oeffnung)
if (chk=="ctrl_v82_floor_plate") intersection() { translate([0,0,0.5]) cover_solid(); plate_part(); }
if (chk=="v82_floor_play")       for (s=[-1,1]) intersection() { translate([s*0.15,0,0]) cover_solid(); plate_solid(); }   // Boden hat >= 0.15 Spiel in x zu den Waenden
if (chk=="ctrl_v82_floor_play")  intersection() { translate([0.3,0,0]) cover_solid(); plate_solid(); }
if (chk=="v82_floor_cab")        intersection() { cover_solid(); cabs(); }                                               // Boden gegen Platinenkabel und Aderpaare
if (chk=="ctrl_v82_floor_cab")   intersection() { translate([0,0,1.2]) cover_solid(); cabs(); }                          // Kontrolle: 1.2 hoch trifft den Kabelstamm (Unterkante 5.0)
if (chk=="v82_floor_kfv")        intersection() { cover_solid(); union() { kfv_model(); kfv_bodies2(); } }               // Boden gegen KFV 60, Mutter, ANNAX-Stecker
module kfv_bodies2() for (s=[-1,1]) translate([s*kfv_x, pod_yi, kfv_z]) rotate([-90,0,0]) cylinder(d=18, h=kfv_reserve-pod_wall, $fn=48);
if (chk=="ctrl_v82_floor_kfv")   intersection() { cover_plain(); fl_nut_hex(); }                                          // Kontrolle: ohne Mutterntasche trifft die Mutter den Boden
if (chk=="v82_floor_nutzone")    intersection() { cover_solid(); for (s=[-1,1]) translate([s*kfv_x, fl_ny0+0.01, kfv_z]) rotate([-90,0,0]) cylinder(d=kfv_clear, h=fl_y1-fl_ny0, $fn=48); }   // Mutterzone Ø28 hinten (y 213.2..218.2) frei
if (chk=="v82_floor_steel")      intersection() { cover_solid(); weights_model(); }                                      // Boden gegen Stahl (Stahl liegt 0.1 ueber dem Deckel)
if (chk=="v82_floor_parts")      intersection() { cover_solid(); union() { rail_r_solid(); rail_l_solid(); strut_solid(); rw_at(alpha); gt_at(alpha) display_model(); } }
if (chk=="v82_scr_box")          intersection() { fl_screws_model(); kfv_box_solid(); }                                  // Schraube frei im Einsatzloch Ø4.1
if (chk=="ctrl_v82_scr_box")     intersection() { translate([0.9,0,0]) fl_screws_model(); kfv_box_solid(); }
if (chk=="v82_scr_cover")        intersection() { fl_screws_model(); cover_solid(); }                                    // Kopf frei in der Senkung
if (chk=="ctrl_v82_scr_cover")   intersection() { translate([0.9,0,0]) fl_screws_model(); cover_solid(); }
if (chk=="v82_scr_parts")        intersection() { fl_screws_model(); union() { plate_part(); kfv_model(); cabs(); weights_model(); } }
if (chk=="v82_boss_kfv")         intersection() { union() { fl_bosses(); } union() { kfv_bodies(); kfv_model(); } }      // Bosse gegen Mutterzone Ø28 und KFV
if (chk=="ctrl_v82_boss_kfv")    intersection() { translate([-2,0,0]) fl_bosses(); kfv_bodies(); }                       // Kontrolle: 2 nach innen trifft die Zone
if (chk=="v82_boss_cab")         intersection() { fl_bosses(); cabs(); }
if (chk=="v82_box_parts")        intersection() { kfv_box_solid(); union() { rail_r_solid(); rail_l_solid(); strut_solid(); rw_at(alpha); gt_at(alpha) display_model(); } }
// v8.2b: Kapsel von unten geschlossen? Sonde: jede senkrechte Linie von unten in den Innenraum (Plattenoeffnung y 179.4.. bis Rueckwand y 218.4 plus Kabeltor der linken Wand) muss unterhalb z_fl auf Deckel, Platte, Kapsel, Mutter oder Bodenschraube treffen.
// Offene Flaeche = Innenraum-Grundriss minus Schatten (Projektion der Teile im Streifen z < z_fl), um 0.5 verkleinert: Schlitze <= 1 mm (Spiel 0.2 der Teile) zaehlen nicht, ein Stift Ø1 passt nicht durch.
module below_F() { translate([-pod_x+3, pod_y_open]) square([2*pod_x-6, y_rp-pod_wall-pod_y_open]); translate([-pod_x-1, pod_gate_y-3.6]) square([4.2, 7.2]); }
module below_shadow() projection(cut=false) intersection() { translate([-60, 160, -10]) cube([120, 70, 10+z_fl]); union() { children(); plate_part(); kfv_box_solid(); fl_nut_hex(); fl_screws_model(); } }
module below_open() linear_extrude(1) offset(delta=-0.5) difference() { below_F(); below_shadow() children(); }
module cover_old_nut() difference() { cover_plain(); for (s=[-1,1]) translate([s*kfv_x, fl_ny0-2, kfv_z]) rotate([-90,0,0]) cylinder(d=kfv_clear, h=fl_y1-fl_ny0+3, $fn=48); }
if (chk=="v82_below_open")       below_open() cover_solid();                                                              // LEER = keine Oeffnung von unten
if (chk=="ctrl_v82_below_nut")   below_open() cover_old_nut();                                                            // Kontrolle: alte Mutterntasche (y ab 213.2) laesst zwei Schlitze offen
module cover_no_tab() intersection() { cover_solid(); translate([-fl_x, 0, -10]) cube([1000, 1000, 100]); }
if (chk=="ctrl_v82_below_gate")  below_open() cover_no_tab();   // Kontrolle: ohne Lasche unter dem Kabeltor offen
// ---- v8.7 Display-Strom von der Schnittstellenplatine (#65): Kabel dpw_model() (Start in kb_conn, Ende dpw_end neben der DSI-Buchse) gegen Gehaeuse, Pi mit Kuehlkoerper, UGREEN; Stecker kb_conn ist Teil der Platine (bewusst nicht Teil der Pruefung, das Kabel beginnt darin) ----
if (chk=="v87_dpw_rw")      intersection() { dpw_model(); rw_solid(); }
if (chk=="v87_dpw_pi")      intersection() { dpw_model(); union() { pi_model(); standoffs_model(); hs_local_d(); } }
if (chk=="v87_dpw_ribbon")  intersection() { dpw_model(); ribbon_model(); }
if (chk=="v87_dpw_ug")      intersection() { dpw_model(); union() { ugreen_body(); ug_pocket(); } }
if (chk=="v87_dpw_disp")    intersection() { dpw_model(); display_model(); }
if (chk=="ctrl_v87_dpw_rw") intersection() { translate([0,0,-6]) dpw_model(); rw_solid(); }      // Kontrolle: Kabel 6 in d nach hinten muss die Rueckwand treffen
if (chk=="ctrl_v87_dpw_pi") intersection() { translate([0,0,12]) dpw_model(); union() { pi_model(); standoffs_model(); hs_local_d(); } }   // Kontrolle: Kabel 12 in d zum Pi muss Pi-Teile treffen
// ---- v9 (#115, Entwurf): mit -D 'layout="v9"' (./csg_checks.sh v9). LEER = frei, ctrl_* muessen treffen ----
// Displayrueckseite (Pad, Rippen, Einpressmuttern, 5-V-Stecker) gegen die Rueckwand; Kontrolle: Merkmale 0.9 nach hinten (Spiel 0.6) treffen
if (chk=="v9_feat_rw")       intersection() { translate([0, 0, 0.02]) union() { disp_back_v9(); dsock_model(); } rw_solid(); }   // Runde 7: Abstandshalter liegen genau auf d_pl; 0.02 vor der Auflage geprueft (ctrl_v9_ins_stop zeigt das Aufliegen)
if (chk=="ctrl_v9_feat_rw")  intersection() { translate([0,0,-(feat_clr+0.3)]) disp_back_v9(); rw_solid(); }
// UGREEN in den Schienen gegen Rueckwand, Pi (Klinke, Abstandshalter, Ports), USB-2- und USB-C-Stecker; Kontrollen: 0.6 in u trifft die Schiene, 7 in u trifft den Pi
if (chk=="v9_ug_rw")         intersection() { ugreen_v9(); rw_solid(); }
if (chk=="ctrl_v9_ug_rw")    intersection() { translate([0,v9_ug_clr+0.3,0]) ugreen_v9(); rw_solid(); }
// Runde 13: UGREEN-Halter zur Anzeige offen, Einsetzwege
if (chk=="v9_ug_ins")         intersection() { v9_ug_sweep() bx6(v9_ugb); rw_solid(); }                                         // Adapter aus 30 vor der Einbaulage bis 0.02 davor: frei
if (chk=="ctrl_v9_ug_ins")    intersection() { v9_ug_sweep() ugreen_r12(); ug_rails_r12(); }                                    // Runde 12: Boden und Lippen sperren den Weg
if (chk=="ctrl_v9_ug_ins_w")  intersection() { v9_ug_sweep() bxd(v9_ugb[0], v9_ugb[1], v9_ugb[2] - 0.5, v9_ugb[3] + 0.5, v9_ugb[4], v9_ugb[5]); rw_solid(); }   // 20 breit statt 19: trifft die Schienen (Spiel 0.3)
if (chk=="v9_ug_pad")         intersection() { translate([0, 0, -(v9_ug_tape - 0.02)]) bx6(v9_ugb); rw_solid(); }               // Adapter liegt mit dem Band an den Querstegen: um die Banddicke weniger 0.02 nach hinten frei ...
if (chk=="ctrl_v9_ug_pad")    intersection() { translate([0, 0, -(v9_ug_tape + 0.1)]) bx6(v9_ugb); rw_solid(); }                // ... 0.1 weiter trifft die Stege (Anschlag)
if (chk=="v9_au_ins")         intersection() { v9_au_sweep(); union() { rw_solid(); bx6(v9_ugb); } }                            // Klinke danach durch die Mittelöffnung und in -x: frei
if (chk=="ctrl_v9_au_ins")    intersection() { translate([0, 0, -2.5]) v9_au_sweep(); union() { rw_solid(); bx6(v9_ugb); } }   // 2.5 weiter hinten: trifft die Schlitzdecke im Anschlag
if (chk=="v9_slit_layin")     intersection() { union() { v9_layin_sweep(v9_uu_pts, v9_usb_cab); v9_layin_sweep(v9_nc_pts, nc_dia); } rw_solid(); }   // Kabel quer von oben in die Bandwand-Schlitze
if (chk=="ctrl_v9_slit_layin") intersection() { v9_layin_sweep(v9_uu_pts, v9_usb_cab + 1.2); rw_solid(); }                     // Kabel 1.2 dicker als der Schlitz erlaubt: trifft
if (chk=="v9_lid_ins_r12")    intersection() { v9_lid_sweep() v9_lid(); union() { rw_solid(); v9_r12_lid_extra(); } }          // neuer Deckel auch auf der gedruckten Rueckwand (Fugenwand, Deckplatte)
if (chk=="v9_ug_pi")         intersection() { ugreen_v9(); union() { pi_model(); standoffs_model(); bx6(v9_ua); bx6(v9_uc); } }
if (chk=="ctrl_v9_ug_pi")    intersection() { translate([0,9.5,0]) ugreen_v9(); union() { pi_model(); standoffs_model(); } }   // Runde 7: Platine liegt vor dem UGREEN (d 11..12.6); 9.5 nach +u erreicht die USB-2-Buchse (u 47.9)
// Stecker und Stick in den Fenstern links, USB-C, Pi gegen die Rueckwand; Kontrolle: RJ45 1.5 in u trifft den Fensterrand
if (chk=="v9_plugs_rw")      intersection() { union() { bx6(v9_rj); bx6(v9_ua); bx6(v9_st); bx6(v9_uc); } rw_solid(); }
if (chk=="ctrl_v9_plugs_rw") intersection() { translate([0,1.5,0]) bx6(v9_rj); rw_solid(); }
if (chk=="v9_pi_rw")         intersection() { union() { pi_model(); standoffs_model(); } rw_solid(); }
// Kabel im Gehaeuse (Audio, Netzwerk, UGREEN-USB, Platine) gegen Rueckwand, fremde Stecker und Pi; Kontrolle: 3 nach hinten trifft
if (chk=="v9_cab_rw")        intersection() { cables_v9(); rw_solid(); }
if (chk=="ctrl_v9_cab_rw")   intersection() { translate([0,0,-3]) cables_v9(); rw_solid(); }
if (chk=="v9_nc_parts")      intersection() { tubeD(v9_nc_pts, nc_dia, col_nc); union() { pi_model(); bx6(v9_st); bx6(v9_ua); ugreen_v9(); disp_back_v9(); v9_pairs(); tubeD(v9_au_pts, 4.0, col_au); tubeD(v9_uu_pts, 3.0, col_nc); } }
if (chk=="v9_uu_parts")      intersection() { tubeD(v9_uu_pts, 3.0, col_nc); union() { pi_model(); bx6(v9_st); bx6(v9_rj); disp_back_v9(); } }
if (chk=="v9_au_parts")      intersection() { tubeD(v9_au_pts, 4.0, col_au); union() { pi_model(); standoffs_model(); bx6(v9_uc); disp_back_v9(); } }
// Schraegen und Rueckwand gegen Platte mit Wangen, Strebe, Schienen bei 40 / 52.5 / 65 Grad; Kontrolle: Rueckwand 6 tiefer trifft
if (chk=="v9_rw_plate")      intersection() { rw_at(alpha); union() { plate_solid(); strut_solid(); rail_r_solid(); rail_l_solid(); } }
if (chk=="ctrl_v9_rw_plate") intersection() { translate([0,0,-6]) rw_at(alpha); plate_solid(); }
// Kabel ausserhalb des Gehaeuses (Netzwerk und UGREEN-USB laufen links aussen) gegen Platte, Wangen, Strebe
if (chk=="v9_cab_t")         intersection() { gt_at(alpha) cables_v9(); union() { plate_solid(); strut_solid(); } }
// Wege im Sockel (cable_v9.py) gegen Platte, Strebe, Schienen und gegen die Rueckwand je Winkel
if (chk=="v9_ext_t")         intersection() { ext_cables_v9(); union() { plate_solid(); strut_solid(); rail_r_solid(); rail_l_solid(); translate([-200,-100,-10]) cube([400,500,10]); } }
if (chk=="v9_ext_rw")        intersection() { ext_cables_v9(); union() { rw_at(alpha); gt_at(alpha) v9_lid(); } }
// v9.2 (Eigner 2026-11-29): Fussdeckel bis zur Vorderkante zu; Runde 11: ganz zu, die Kabel liegen auf dem Deckel. Kabel gegen den Deckel je Winkel (LEER); Kontrolle: Deckel 0.5 hoeher trifft die Kabel
if (chk=="v9_tie_relief_cab")  intersection() { ext_cables_v9(); union() { for (r=rel_x) translate([r[0]-1, y_cov-0.1-1, z_fl]) cube([r[1]-r[0]+2, row_y[0]-y_cov+1.15, z_ceil-z_fl]); } }   // Kabel (alle vier, je Winkel) frei vom Schlitz hinter den Bloecken, 1 mm Rand
if (chk=="ctrl_v9_tie_relief_cab") intersection() { translate([0, 3, 0]) ext_cables_v9(); union() { for (r=rel_x) translate([r[0]-1, y_cov-0.1-1, z_fl]) cube([r[1]-r[0]+2, row_y[0]-y_cov+1.15, z_ceil-z_fl]); } }   // Kontrolle: Kabel 3 nach +y trifft
if (chk=="v9_ext_cover")      intersection() { ext_cables_v9(); cover_solid(); }
if (chk=="ctrl_v9_ext_cover") intersection() { ext_cables_v9(); translate([0, 0, 0.5]) cover_solid(); }   // Runde 11: die Kabel liegen 0.3 ueber dem Deckel; Deckel 0.5 hoeher trifft sie
// Binder stramm: das Netzteilkabel liegt an den Binderrippen der Platte (Rippenende y 30.1, Kabelmitte y 33.5 - 1.4 = 32.1); alle Kabel 1.4 nach vorn gegen den Deckel (LEER)
if (chk=="v9_ext_cover_tie")      intersection() { translate([0, -1.4, 0]) ext_cables_v9(); cover_solid(); }
if (chk=="ctrl_v9_ext_cover_tie") intersection() { translate([0, -1.4, -0.5]) ext_cables_v9(); cover_solid(); }   // Runde 11: Kabel 1.4 nach vorn und 0.5 tiefer treffen den Deckel
// Deckel gegen die Platte im vorderen Teil (y < 44, davor stehen nur Wand und Rippen; ab y 44.2 liegen die Taschenrippen auf dem Deckel, Beruehrung 0.000 wie v82_floor_plate): 0.1 Spiel nach vorn und zu den Seiten (Vorderkante folgt der Wand mit 0.2, Rippenschlitze 0.2); Kontrolle: 0.5 nach vorn trifft die Vorderwand
if (chk=="v9_cover_front")      intersection() { union() { translate([0.1, 0, 0]) cover_solid(); translate([-0.1, 0, 0]) cover_solid(); translate([0, -0.1, 0]) cover_solid(); } intersection() { plate_part(); translate([-200, -20, 0]) cube([400, 64, 30]); } }
if (chk=="ctrl_v9_cover_front") intersection() { translate([0, -0.5, 0]) cover_solid(); intersection() { plate_part(); translate([-200, -20, 0]) cube([400, 64, 30]); } }
// Runde 11 (Laschen hinten): der Deckel reicht in den Austritten hinten (x -91.0..-81.4, 105.2..116.8) bis y_r 187; ab y 184.4 steht nur die Lasche (die Deckelkante sonst y 184.3); die Zone endet bei y 187.2 (dahinter der Kapselboden, Beruehrung 0.000 wie v82_floor_plate).
// v9_cover_tab: Laschen gegen die eingefrorene Platte, je 0.15 nach links und rechts verschoben (Spiel zu den Schnittkanten 0.2, LEER = mindestens 0.15); Kontrolle: 0.3 verschoben trifft die Wand (Schnittkante)
module cover_tab_zone() intersection() { cover_solid(); translate([-200, y_r-fp_wall-0.1, 0]) cube([400, fp_wall+0.2, 30]); }
module cover_no_tabs() intersection() { cover_solid(); translate([-200, 0, 0]) cube([400, y_r-fp_wall-0.1, 30]); }
if (chk=="v9_cover_tab")      for (s=[-1,1]) intersection() { translate([s*0.15, 0, 0]) cover_tab_zone(); plate_solid(); }
if (chk=="ctrl_v9_cover_tab") intersection() { translate([0.3, 0, 0]) cover_tab_zone(); plate_solid(); }
// Laschen gegen Strebe, Schienen, Kapsel, Rueckwand, Anzeige und Deckel links je Winkel (alpha): LEER (Kontrolle fuer die Platte: ctrl_v9_cover_tab)
if (chk=="v9_cover_tab_parts") intersection() { cover_tab_zone(); union() { plate_solid(); strut_solid(); rail_r_solid(); rail_l_solid(); kfv_box_solid(); rw_at(alpha); gt_at(alpha) display_model(); gt_at(alpha) v9_lid(); } }
// Von unten zu: Sonde wie below_open, Grundriss = die Austritte der Platte (x -91.2..-81.2 und 105..117, y 179.5..187) minus Schatten von Deckel und Platte (z < z_fl), um 0.5 verkleinert (Schlitze 0.2 zaehlen nicht). LEER; Kontrolle: Deckel ohne Laschen laesst 10 x 2.7 und 12 x 2.7 offen
module below_rear_F() for (x=[rex_l, rex_x]) translate([x[0], y_r-fp_wall-5]) square([x[1]-x[0], fp_wall+5]);
module below_rear_shadow() projection(cut=false) intersection() { translate([-130, 170, -10]) cube([260, 30, 10+z_fl]); union() { children(); plate_part(); } }
module below_rear() linear_extrude(1) offset(delta=-0.5) difference() { below_rear_F(); below_rear_shadow() children(); }
if (chk=="v9_below_rear")      below_rear() cover_solid();
if (chk=="ctrl_v9_below_rear") below_rear() cover_no_tabs();
// Runde 9: die Seitenkerben ws_l / ws_r sind in v9 zu. Kontrolle: das Volumen der alten Kerben (Vorderwand und Decke) ist jetzt Platte (trifft)
if (chk=="ctrl_v9_notch_closed") intersection() { union() { notch_at(ws_l, ws_yb); notch_at(ws_r, ws_yb); } difference() { fp_outer(); fp_cavity(); } plate_solid(); }
// Netzteil Weg A (Mitte, seit Runde 9 der einzige): Weg im Gehaeuse gegen Rueckwand, gegen Pi, Stecker (Weg ueber den Stecker, ab Punkt 5), Kabel; Kontrolle: 1.0 in x trifft Stift 1
if (chk=="v9_uca_rw")        intersection() { tubeD(uca9_D, 4.0, col_uc); rw_solid(); }
if (chk=="ctrl_v9_uca_rw")   intersection() { translate([1.0,0,0]) tubeD(uca9_D, 4.0, col_uc); rw_solid(); }
if (chk=="v9_uca_parts")     intersection() { tubeD([for (i=[5:len(uca9_D)-1]) uca9_D[i]], 4.0, col_uc); union() { pi_model(); standoffs_model(); ugreen_v9(); bx6(v9_uc); bx6(v9_rj); bx6(v9_ua); bx6(v9_st); cables_v9(); disp_back_v9(); dsock_model(); } }
if (chk=="ctrl_v9_uca_plug") intersection() { translate([0,0,8.9]) tubeD([for (i=[5:len(uca9_D)-1]) uca9_D[i]], 4.0, col_uc); bx6(v9_uc); }   // Kabel nach vorn verschoben trifft den Stecker (Runde 7: Stecker bei d 14.2, Luft 8.15; 8.9 trifft)
// Deckel links: gegen Rueckwand (geschlossen leer), Haken greift (0.8 nach hinten trifft die Leiste), sitzt an (0.6 nach -x trifft), gegen Stecker/Stick/Kabel, gegen Platte je Winkel
if (chk=="v9_lid_rw")        intersection() { v9_lid(); rw_solid(); }
// Runde 13: Deckel gerade von hinten (in -d) eingesetzt; Weg von 60 hinter der Einbaulage bis 0.02 davor (Minkowski mit einer Strecke, exakt)
if (chk=="v9_lid_ins")        intersection() { v9_lid_sweep() v9_lid(); rw_solid(); }                                          // Weg frei an der gedruckten Rueckwand (Fuge, Hakenleiste, Band, Portfeld)
if (chk=="ctrl_v9_lid_ins")   intersection() { v9_lid_sweep() v9_lid_r12(); rw_solid(); }                                      // Deckel Runde 12 auf demselben Weg: Fugenwand und Zunge treffen
if (chk=="v9_lid_ins_cab")    intersection() { v9_lid_sweep() v9_lid(); union() { tubeD(v9_uu_pts, v9_usb_cab, col_nc); tubeD(v9_nc_pts, nc_dia, col_nc); bx6(v9_ua); bx6(v9_rj); } }   // liegende Kabel (USB 4.0) und Stecker: Schlitze vorn offen
if (chk=="ctrl_v9_lid_ins_cab") intersection() { v9_lid_sweep() v9_lid(); translate([0, 0, -(v9_lid_open + 1)]) tubeD(v9_uu_pts, v9_usb_cab, col_nc); }   // Kabel 11 nach hinten (ueber dem offenen Schlitz): trifft den Boden
if (chk=="ctrl_v9_lid_seat")  intersection() { translate([0, 0, 0.15]) v9_lid(); rw_solid(); }                                 // 0.15 zur Anzeige: Vorderkante sitzt auf der Deckplatte (Spalt 0.1)
if (chk=="ctrl_v9_lid_r12_swing") intersection() { v9_swing(1) v9_lid_r12(); rw_solid(); }                                    // Runde 12: 1 Grad um die Zungenachse geoeffnet trifft die Fugenwand
if (chk=="v9_lid_plugs")     intersection() { v9_lid(); union() { bx6(v9_rj); bx6(v9_ua); bx6(v9_st); cables_v9(); disp_back_v9(); } }
if (chk=="ctrl_v9_lid_plugs") intersection() { v9_lid(); translate([-30,0,0]) bx6(v9_rj); }   // -30: Stecker 30 nach aussen trifft die Deckelwand (seit Runde 2 so, mit den Eckschrauben-Schraegen unveraendert gueltig)
if (chk=="v9_lid_plate")     intersection() { gt_at(alpha) v9_lid(); union() { plate_solid(); strut_solid(); rail_r_solid(); rail_l_solid(); } }
// Eckschrauben der Anzeige (Eigner 2026-11-27): Zugang Ø8 x 25 an allen vier Ecken frei, Kopf buendig, Sitz auf vollem Material
if (chk=="v9_scr_access")       intersection() { v9_acc_cyls(); union() { rw_solid(); v9_lid(); } }
if (chk=="ctrl_v9_scr_access")  intersection() { v9_acc_cyls(1.0); union() { rw_solid(); v9_lid(); } }   // oben links 1.0 zur Schraege (Abstand 0.5): trifft
if (chk=="v9_scr_rw")           intersection() { v9_corner_screws(0.03); union() { rw_solid(); v9_lid(); } }
if (chk=="ctrl_v9_scr_sink")    intersection() { translate([0,0,0.1]) v9_corner_screws(0.03); rw_solid(); }   // Kopf 0.1 tiefer: liegt in der Senkung an
if (chk=="v9_scr_proud")        intersection() { v9_corner_screws(); translate([-200,-10,-(rim_d+5)]) cube([400,300,5]); }   // nichts ueber der Flaeche d 16
if (chk=="ctrl_v9_scr_flush")   intersection() { v9_corner_screws(); translate([-200,-10,-rim_d]) cube([400,300,0.2]); }      // Kopf reicht bis 0.2 unter die Flaeche: trifft
if (chk=="v9_scr_surf")         difference() { for (x=hx, u=hy) translate([x,u,-(rim_d-0.01)]) difference() { cylinder(d=v9_boss_d-0.3, h=0.2, $fn=36); translate([0,0,-1]) cylinder(d=v9_csk_D+0.3, h=3, $fn=48); } rw_solid(); }   // Flaeche um den Kopf reicht bis d 16
if (chk=="v9_scr_seat")         difference() { v9_seat_shell(); rw_solid(); }   // Wand radial 1.6, axial 1.0 um Senkung und Durchgang voll
if (chk=="ctrl_v9_scr_seat_ax") difference() { v9_seat_shell(v9_floor - v9_seat_wall[1] + 0.3); rw_solid(); }  // Runde 4: Schale so weit nach vorn, dass sie 0.3 aus der Vorderflaeche ragt
if (chk=="ctrl_v9_scr_seat_rad") difference() { v9_seat_shell(0, 0.3); rw_solid(); }   // Wand 1.9: Schale ragt aus der Nabe Ø9
if (chk=="v9_scr_access_stand") intersection() { gt_at(alpha) v9_acc_cyls(); union() { plate_solid(); strut_solid(); rail_r_solid(); rail_l_solid(); } }   // Info: Zugang bei aufgestellter Anzeige

// ---- v9 Runde 4: Glasrahmen (Variante B), DSI-Flachband, Kabelschlitze statt Kerbe ----
glass_slab = [-200, 200, -10, 200];
if (chk=="v9_frame_disp")      intersection() { v9_frame(0.02); union() { for (S=[min(gf_S), v9_S, max(gf_S)]) translate([0,0,-(v9_S - S)]) display_model(); } }   // Ring frei von Glas, Modul und Rueckseite: Einbaulage S 12 und S 11.8 / 12.2 (Runde 7)
if (chk=="v9_frame_fit")       intersection() { v9_frame(); zext(gf_front + gf_lead + 0.01, v9_gd + glass_t) gl2d(gf_c - 0.05); }                  // Glas 0.2 groesser: noch frei (von hinter der Einfuehrfase bis zur Glasrueckseite bei S 12)
if (chk=="ctrl_v9_frame_fit")  intersection() { v9_frame(); zext(v9_gd + 0.1, v9_gd + glass_t) gl2d(gf_c + 0.05); }                         // Glas 0.3 groesser: trifft die Wand (Spiel 0.25)
// Runde 8: Glaslage in der Huelle (Zeichnung v9_gx 0 .. Eigner v9_gx_tol): Glas 0.2 groesser an drei Lagen frei; 0.3 ueber die Huelle hinaus trifft die Ringwand
if (chk=="v9_gx_fit")          for (s=[0, v9_gx_tol/2, v9_gx_tol]) intersection() { v9_frame(); zext(gf_front + gf_lead + 0.01, v9_gd + glass_t) glr2d(0.2, s); }
if (chk=="ctrl_v9_gx_r")       intersection() { v9_frame(); zext(v9_gd + 0.1, v9_gd + glass_t) glr2d(0, v9_gx_tol + 0.3); }   // Glas 0.3 weiter nach +x als die Eigner-Lage: trifft
if (chk=="ctrl_v9_gx_l")       intersection() { v9_frame(); zext(v9_gd + 0.1, v9_gd + glass_t) glr2d(0, -0.3); }              // Glas 0.3 weiter nach -x als die Zeichnung: trifft
if (chk=="v9_frame_rw")        intersection() { v9_frame(0.02); union() { rw_solid(); v9_lid(); } }          // Ring (Zunge in der Nut) frei von Rueckwand und Deckel
if (chk=="v9_frame_proud")     intersection() { v9_frame(); bxd(-200, 200, -10, 200, -5, gf_front - 0.01); }               // nichts vor der Ring-Vorderkante (d_pl - gf_fr)
if (chk=="ctrl_v9_frame_proud") intersection() { v9_frame(); bxd(-200, 200, -10, 200, gf_front, gf_front + 0.05); }        // Vorderkante reicht bis d_pl - gf_fr (trifft)
// ---- v9 R2 (Eigner 2026-11-27): Ring auf die Rueckwand geklebt, Anzeige danach von vorn; Klebeflaeche, Ausrichtung, Einsetzen ----
module v9_land_slab(dr=0, t=0.3) zext(d_pl + 0.01, d_pl + t) offset(delta=dr) v9_land2d();
if (chk=="ctrl_v9_glue_land")  intersection() { translate([0,0,-0.05]) v9_frame(); rw_solid(); }                           // Ring 0.05 nach hinten: Flansch liegt auf der Klebeflaeche (trifft)
if (chk=="v9_glue_land")       difference() { v9_land_slab(); rw_solid(); }                                                  // unter dem Flansch (ohne Nuten) volle Rueckwand: keine Loecher, Fenster, Schlitze
if (chk=="ctrl_v9_glue_land_in") difference() { zext(d_pl + 0.01, d_pl + 0.3) gl_band(gf_fl_in - 4, gf_fl_in); rw_solid(); }  // 4 weiter innen: erreicht Eckloecher und Hohlraum (trifft)
if (chk=="v9_glue_res")        intersection() { zext(d_pl + gf_tg[2] + 0.02, d_pl + gf_ng_dep - 0.02) gl_band(gf_tg[0] - gf_tg_c + 0.02, gf_tg[1] + gf_tg_c - 0.02); union() { rw_solid(); v9_frame(); } }   // Kleberaum 0.4 unter der Zunge frei
if (chk=="ctrl_v9_glue_res")   intersection() { zext(d_pl + gf_tg[2] + 0.02, d_pl + gf_ng_dep + 0.1) gl_band(gf_tg[0] - gf_tg_c + 0.02, gf_tg[1] + gf_tg_c - 0.02); rw_solid(); }   // 0.1 tiefer als die Nut: Nutgrund (trifft)
if (chk=="v9_glue_relief")     intersection() { zext(d_pl + 0.02, d_pl + gf_rel[2] - 0.02) gl_band(gf_rel[0] + 0.02, gf_rel[1] - 0.02); union() { rw_solid(); v9_frame(); } }   // Entlastungsnut offen (nicht vom Ring gefuellt)
if (chk=="ctrl_v9_glue_relief") intersection() { zext(d_pl + 0.02, d_pl + gf_rel[2] + 0.1) gl_band(gf_rel[0] + 0.02, gf_rel[1] - 0.02); rw_solid(); }   // 0.1 tiefer: Nutgrund (trifft)
if (chk=="v9_glue_relief_cov") difference() { zext(d_pl - 0.3, d_pl - 0.02) gl_band(gf_rel[0] - 0.4, gf_rel[1]); v9_frame(); }   // Entlastungsnut liegt >= 0.4 innerhalb der Flanschkante unter dem Flansch (verdeckt)
if (chk=="ctrl_v9_glue_relief_cov") difference() { zext(d_pl - 0.3, d_pl - 0.02) gl_band(gf_rel[0] - 0.6, gf_rel[1]); v9_frame(); }   // 0.6: reicht ueber die Flanschkante hinaus (trifft)
if (chk=="v9_align")           for (t=[[0.18, 0], [-0.18, 0], [0, 0.18], [0, -0.18], [0.125, 0.125]]) intersection() { translate(t) v9_frame(0.02); rw_solid(); }   // Ring 0.18 versetzt (x, u, diagonal 0.18): Zunge noch frei in der Nut
if (chk=="ctrl_v9_align_x")    intersection() { translate([0.3, 0, 0]) v9_frame(0.02); rw_solid(); }                         // 0.3 in x: Zunge liegt an der Nutwand (trifft), Ring sitzt auf +-0.2
if (chk=="ctrl_v9_align_u")    intersection() { translate([0, -0.3, 0]) v9_frame(0.02); rw_solid(); }                        // 0.3 in u (trifft)
if (chk=="v9_align_glass")     for (t=[[0.2, 0], [-0.2, 0], [0, 0.2], [0, -0.2], [0.14, 0.14], [-0.14, -0.14]]) intersection() { translate(t) v9_frame(); zext(gf_front + gf_lead + 0.01, v9_gd + glass_t) gl2d(0); }   // Ring 0.2 versetzt geklebt (groesster Versatz der Zunge): Glas geht noch hinein
if (chk=="v9_ins_seat")        difference() { for (x=hx, u=hy) translate([x, u, -(d_pl + 0.3)]) difference() { cylinder(d=ins_dia + 2, h=0.29, $fn=36); translate([0,0,-1]) cylinder(d=v9_csk_hole + 0.2, h=3, $fn=24); } rw_solid(); }   // Auflage der Abstandshalter (Ø5.5 + 1.0 je Seite) ist volle Rueckwand: keine Nut, kein Kleberaum
if (chk=="ctrl_v9_ins_seat")   difference() { for (x=hx, u=hy) translate([x + sign(x)*3, u, -(d_pl + 0.3)]) difference() { cylinder(d=ins_dia + 2, h=0.29, $fn=36); translate([0,0,-1]) cylinder(d=v9_csk_hole + 0.2, h=3, $fn=24); } rw_solid(); }   // 3 nach aussen: erreicht die Nuten (trifft)
if (chk=="v9_ins_path")        intersection() { v9_ins_sweep() v9_mover(); v9_shell(); }                                     // Anzeige mit Pi von vorn bis 0.02 vor der Auflage (S 12): frei
if (chk=="ctrl_v9_ins_stop")   intersection() { translate([0, 0, -(gf_ax + 0.05)]) disp_back_v9(); v9_shell(); }             // 0.05 weiter: die Abstandshalter liegen auf der Rueckwand (trifft an den vier Ecken)
// Info (nicht in der Liste): Pi-Oberkante gegen die Rueckwand-Innenseite (Runde 6 bei S 10.6: Luft 0.0; Runde 7 mit Pi 4 ueber dem Blech: Luft 5.2, siehe v9_pi_back)
if (chk=="v9_info_ins_pi_top") intersection() { translate([0, 0, -(gf_ax + 0.05)]) union() { pi_model(); kb_board(); kb_conn(); } v9_shell(); }
if (chk=="ctrl_v9_ins_glass")  intersection() { v9_ins_sweep() zext(0, glass_t) gl2d(gf_c + 0.05); v9_frame(); }           // Glas 0.3 groesser auf der Bahn: trifft die Ringwand
v9_ins_probe = [-42, -38, 28, 32, 28, 29];   // Pruefklotz an der Anzeige, in der Endlage frei hinter UGREEN und Schienen (d 28..29); auf der Bahn kreuzt er sie
if (chk=="v9_ins_probe")       intersection() { translate([0, 0, -gf_ax]) bx6(v9_ins_probe); v9_shell(); }                 // Endlage: frei
if (chk=="ctrl_v9_ins_probe")  intersection() { v9_ins_sweep() bx6(v9_ins_probe); v9_shell(); }                           // auf der Bahn: trifft UGREEN und Schienen (die Bahn wird wirklich geprueft)
if (chk=="v9_frame_parts")     intersection() { v9_frame(); union() { v9_acc_cyls(); v9_corner_screws(); v9_ribbon_keep(); cables_v9(); tubeD(uca9_D, 4.0, col_uc); } }
if (chk=="v9_frame_plate")     intersection() { gt_at(alpha) v9_frame(); union() { plate_solid(); strut_solid(); rail_r_solid(); rail_l_solid(); translate([-200,-100,-10]) cube([400,500,10]); } }
// Runde 7: Pi (Unterseite d 11.0, ANNAHME 4 ueber dem Blech), Schnittstellenplatine und Stecker mindestens 1.0 vor der Rueckwand-Innenseite und allen Schalenteilen
v9_pi_back_clr = 1.0; v9_pi_back_ctrl = hd - wall - (pi_d0 + pi_pcb + P4_USB2[2]) + 0.3;   // USB-Oberkante d 28.6, Rueckwand innen 33.8: Luft 5.2; Kontrolle 5.5
module v9_pi_stack() { pi_model(); kb_board(); kb_conn(); }
if (chk=="v9_pi_back")         intersection() { translate([0, 0, -v9_pi_back_clr]) v9_pi_stack(); union() { rw_solid(); v9_lid(); } }   // 1.0 nach hinten verschoben: frei
if (chk=="ctrl_v9_pi_back")    intersection() { translate([0, 0, -(v9_pi_back_ctrl)]) union() { pi_model(); kb_board(); kb_conn(); } rw_solid(); }   // so weit nach hinten, dass die hoechste Stelle die Rueckwand erreicht (trifft)
if (chk=="v9_disp_plate")      intersection() { gt_at(alpha) display_model(); union() { plate_solid(); strut_solid(); rail_r_solid(); rail_l_solid(); translate([-200,-100,-10]) cube([400,500,10]); } }   // Anzeige in der Einbaulage (Glas d -1.0) frei von Sockel, Strebe, Schienen, Tisch
if (chk=="v9_rib_rw")          intersection() { v9_ribbon_keep(); rw_solid(); }                  // DSI-Band: Saeule 14 ueber der Buchse und Bogen-Korridor frei
if (chk=="ctrl_v9_rib_rw")     intersection() { translate([1.5,0,0]) v9_ribbon_keep(); rw_solid(); }                        // 1.5 nach +x: trifft die rechte Wand
if (chk=="v9_rib_parts")       intersection() { v9_ribbon_keep(); union() { tubeD(uca9_D, 4.0, col_uc); cables_v9(); ugreen_v9(); bx6(v9_uc); kb_board(); kb_conn(); } }
if (chk=="v9_rib_in")          difference() { tubeD(v9_rb_pts, 1.0, [1,0.5,0]); v9_ribbon_keep(); }                         // Bandweg liegt ganz im Freiraum
if (chk=="ctrl_v9_slit")       intersection() { translate([0,0,-(v9_sl_c + 0.5)]) union() { tubeD(v9_uu_pts, 3.0, col_nc); tubeD(v9_nc_pts, nc_dia, col_nc); } rw_solid(); }   // Kabel 1.0 nach hinten: Schlitz ist eng (trifft)
if (chk=="v9_slit_lid")        intersection() { union() { tubeD(v9_uu_pts, v9_usb_cab, col_nc); tubeD(v9_nc_pts, nc_dia, col_nc); } v9_lid(); }   // Runde 13: USB 4.0
// ---- v9 Waben (Eigner 2026-11-27): symmetrisch zur Mitte der Glas-Huelle xg_e (Runde 8); voller Steg um jede Zelle, innen und aussen frei von Teilen ----
module v9_vent_prism(off, d0, d1, dx=0, du=0, di=0) zext(d0, d1) v9_vent_cells2d(off, dx, du, di);
v9_vent_parts_in = 2.0;   // Pruefraum vor der Rueckwand-Innenseite (d 31.8..33.8)
if (chk=="v9_vent_web")        difference() { v9_vent_prism(vx_web - 0.05, hd-wall+0.01, hd-0.01); v9_vent_prism(0.01, hd-wall-1, hd+1); rw_solid(); }   // Steg 1.25 um jede Zelle ist volle Rueckwand: keine angeschnittene Zelle, Abstand zu Fenstern, Schraegen, Mittelöffnung, Kanten
if (chk=="ctrl_v9_vent_web")   difference() { v9_vent_prism(vx_web - 0.05, hd-wall+0.01, hd-0.01); v9_vent_prism(-0.3, hd-wall-1, hd+1); rw_solid(); }   // Zellen 0.3 kleiner abgezogen: der Ring sieht die echten Loecher (trifft)
if (chk=="ctrl_v9_vent_web_x") difference() { v9_vent_prism(vx_web - 0.05, hd-wall+0.01, hd-0.01, 0, -10); v9_vent_prism(0.01, hd-wall-1, hd+1); rw_solid(); }   // Ring der Abluft 10 tiefer: erreicht die Mittelöffnung (trifft; Runde 7: die USB-Fenster-Entlastung, Ziel der alten Kontrolle 3 nach -x, endet jetzt bei d 30.15 vor der Rueckwand)
if (chk=="v9_vent_in")         intersection() { v9_vent_prism(vx_web, hd-wall-v9_vent_parts_in, hd-wall-0.01); union() { rw_solid(); v9_lid(); bx6(v9_rj); bx6(v9_ua); bx6(v9_st); bx6(v9_uc); ugreen_v9(); v9_ribbon_keep(); cables_v9(); tubeD(uca9_D, 4.0, col_uc); } }   // 2 vor der Innenseite: keine Rippe, Stift, Stecker, Kabel (Platinenkabel im Mittelstreifen)
v9_vc_e = pr9_D[1][len(pr9_D[1]) - 1];   // Austritt des Aderpaars XD (x 3.5, u 36.75)
if (chk=="ctrl_v9_vent_cab")   intersection() { v9_vent_prism(vx_web, hd-wall-v9_vent_parts_in, hd-wall-0.01, v9_vc_e[0] - (xg_e + 3*vx_cx), v9_vc_e[1] - (v9_vx_u0 + vx_p/2)); cables_v9(); }   // Runde 9: Abluftzelle (Spalte 3) auf den Austritt des Aderpaars XD verschoben (trifft; das Platinenkabel bei d 31 ueber dem Pi entfaellt)
// Info (nicht in der Liste, Elektronik unter den Waben): USB-Buchsen des Pi bis d 33.4 (0.4 unter der Innenseite), Schnittstellenplatine und Stecker bis d 32.9 (0.9)
if (chk=="v9_info_vent_pcb")   intersection() { v9_vent_prism(0, hd-wall-v9_vent_parts_in, hd-wall-0.01); union() { pi_model(); kb_board(); kb_conn(); } }
if (chk=="ctrl_v9_vent_in")    intersection() { v9_vent_prism(vx_web, hd-wall-v9_vent_parts_in, hd-wall-0.01, 0, 0, -14); rw_solid(); }   // Runde 9 (Stift 2 entfaellt): Zuluft 14 tiefer trifft Stift 1
if (chk=="v9_vent_out")        intersection() { v9_vent_prism(vx_web, hd+0.01, hd+6); union() { bracket_solid(); v9_lid(); } }   // hinten: Halter, Deckel
if (chk=="ctrl_v9_vent_out")   intersection() { v9_vent_prism(vx_web, hd+0.01, hd+6, 0, 6); bracket_solid(); }   // Abluft 6 hoeher: unter dem Halter (trifft)
if (chk=="v9_vent_ext")        intersection() { gt_at(alpha) v9_vent_prism(vx_web, hd+0.01, hd+2); union() { plate_solid(); strut_solid(); rail_r_solid(); rail_l_solid(); ext_cables_v9(); } }   // >= 2 Luft hinter jeder Zelle samt Steg (Sockel, Strebe, Kabel); bei 40 Grad liegt der Sockel 2.25..2.5 hinter der Zuluft
if (chk=="ctrl_v9_vent_ext")   intersection() { gt_at(alpha) v9_vent_prism(vx_web, hd+0.01, hd+3); plate_solid(); }   // bei 40 Grad: 3 hinter der Zuluft liegt der Sockel (trifft)
// ---- v9 Runde 9 (Eigner 2026-11-28): echte Schnittstellenplatine, JST-Stecker, Aderpaare XP / XD unter dem Pi, Display-Stromkabel ----
// Pruefhuelle kb_over (Platine bis d 29.5 gemessen, JST, Aderpaar-Stecker je +1.5 rundum: Luft >= 1.5, Eigner 2026-11-29) und die Kabel mit 1.0 Luft je Seite gegen Rueckwand und Deckel
if (chk=="v9_kb_rw")           intersection() { kb_over(); union() { rw_solid(); v9_lid(); } }
if (chk=="ctrl_v9_kb_rw")      intersection() { translate([0, 0, -0.3]) kb_over(); rw_solid(); }      // Huelle 0.3 nach hinten: erreicht die Bosse des Strebenhalters (Ende d 31.1; Platine bis d 29.5 + Huelle 1.5 = 31.0, Luft 1.6 statt 1.5)
// Schrauben des Strebenhalters (Runde 13: M3 x 8 Linsenkopf, Auflage auf der Halterplatte d 39.8, Spitze d 31.8): Spitze und Einsatz gegen die Platine samt Steckern mit 1.0 Luft rundum (LEER); Kontrolle: M3 x 12 (Spitze d 27.8) trifft
module br_tips(len=br_scr[2]) for (x=[-br_x, br_x], u=br_us) { translate([x, u, -(hd - wall + 1.3)]) cylinder(d=ins_d3, h=4, $fn=20); translate([x, u, -hd]) cylinder(d=ins_d3, h=4, $fn=20); translate([x, u, -(hd + br_t)]) cylinder(d=3, h=len, $fn=20); }   // Runde 13: M3 x 8 Linsenkopf auf der Halterplatte (d 39.8), Einsatz innen (Tasche d 31.1..35.1) oder von aussen buendig (d 32.3..36.3)
module kb9_env(g) for (b=[[kb9_x[0], kb9_x[1], kb9_u[0], kb9_u[1], kb9_d[0], kb9_d[1]], kb9_jst, kb9_dup]) bx6([b[0]-g, b[1]+g, b[2]-g, b[3]+g, b[4]-g, b[5]+g]);
if (chk=="v9_kb_screw")      intersection() { br_tips(); kb9_env(1.0); }
if (chk=="ctrl_v9_kb_screw") intersection() { br_tips(12); kb9_env(1.0); }
// Runde 13: Koepfe der Halterschrauben gegen die Strebe je Winkel (fehlte: v7_strut_bracket prueft nur den Halter); Kontrolle: Kopf auf der alten Rippe (3 weiter hinten)
if (chk=="v9_br_heads")      intersection() { strut_solid(); dpose() br_heads(); }
if (chk=="ctrl_v9_br_heads") intersection() { strut_solid(); dpose() br_heads(3); }
// Runde 13: Deckelschraube M3 Senkkopf ISO 10642 (Kopf real Ø6.0 in der Senkung Ø6.4: Oberseite d hd - 0.2 = 36.1), Laenge v9_lid_scr_L: Spitze frei vom Boden des Einsatzlochs (d 29.01)
module v9_lid_screw(L=v9_lid_scr_L) translate([v9_scr[0], v9_scr[1], -(hd - (6.4 - 6.0)/2)]) cylinder(d=2.9, h=L, $fn=20);
if (chk=="v9_lid_screw")      intersection() { v9_lid_screw(); rw_solid(); }
if (chk=="ctrl_v9_lid_screw") intersection() { v9_lid_screw(8); rw_solid(); }                                  // M3 x 8: stoesst 0.9 vor dem Sitz auf den Lochboden (trifft)
if (chk=="v9_kb_pi")           intersection() { union() { kb_board(); kb_conn(); } union() { pi_model(); standoffs_model(); } }   // Platine liegt 0.4 ueber der Leiste, Stecker frei vom Pi
if (chk=="ctrl_v9_kb_pi")      intersection() { translate([0, 0, 0.5]) kb_board(); pi_model(); }       // Platine 0.5 nach vorn: sitzt auf der Leiste (trifft)
if (chk=="v9_kbpw_rw")         intersection() { tubeD(kb9_pw_pts, kb9_pw_dia + 2.0, [1,0,0]); union() { rw_solid(); v9_lid(); } }
if (chk=="v9_kbpw_parts")      intersection() { tubeD(kb9_pw_pts, kb9_pw_dia, [1,0,0]); union() { pi_model(); standoffs_model(); disp_back_v9(); v9_ribbon_keep(); v9_pairs(); kb_board(); } }
if (chk=="v9_pr_rw")           intersection() { v9_pairs(2.0); union() { rw_solid(); v9_lid(); } }    // Aderpaare mit 1.0 Luft je Seite gegen die Schale (unter dem Pi liegen sie vor d_pl 11.0)
if (chk=="ctrl_v9_pr_rw")      intersection() { translate([0, 5.0, 0]) v9_pairs(); rw_solid(); }     // 5 nach +u: Rand der Mittelöffnung (u 42; Paar Ø2.0 bei u 36.75) (trifft)
if (chk=="v9_pr_parts")        intersection() { v9_pairs(); union() { pi_model(); standoffs_model(); disp_back_v9(); dsock_model(); ugreen_v9(); bx6(v9_rj); bx6(v9_ua); bx6(v9_st); bx6(v9_uc); tubeD(uca9_D, 4.0, col_uc); tubeD(v9_au_pts, 4.0, col_au); tubeD(v9_nc_pts, nc_dia, col_nc); tubeD(v9_uu_pts, 3.0, col_nc); } }
if (chk=="ctrl_v9_pr_parts")   intersection() { translate([0, 0, -1.5]) v9_pairs(); pi_model(); }   // 1.5 nach hinten: die Paare beruehren die Pi-Unterseite (Spalt 4.0, Paar Ø2.0 mittig: 1.0 Luft) (trifft)
// Strebe in der Drucklage: Abbrechstuetze unter den Flossen beruehrt die Strebe nicht; 0.25 hoeher trifft die Flosse, 0.45 zur Platte trifft die Plattenkante
if (chk=="v9_strut_sup")       intersection() { st_fin_support(); strut_xf() strut_solid(); }
if (chk=="ctrl_v9_strut_sup_z") intersection() { translate([0, 0, 0.25]) st_fin_support(); strut_xf() strut_solid(); }
if (chk=="ctrl_v9_strut_sup_x") intersection() { union() { translate([-0.45, 0, 0]) intersection() { st_fin_support(); translate([0, -500, 0]) cube([200, 1000, 50]); } translate([0.45, 0, 0]) intersection() { st_fin_support(); translate([-200, -500, 0]) cube([200, 1000, 50]); } } strut_xf() strut_solid(); }
