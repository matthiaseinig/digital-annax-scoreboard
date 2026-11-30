// =====================================================================
// AnnaxBridge / StadionUhr Gehaeuse v8.2 (Kapselboden im Deckel, 2 Bodenschrauben; v8.1: Platte kopfueber gedruckt, KFV-Kapsel geschraubt (2 x M3 x 12 von oben), Kabelhalter, 3 Probedruckteile): Rueckwand (Pi-Gehaeuse) + Fussplatte (Wangen, Flachstahl, Kabelbucht) + KFV-Kapsel
// Waveshare 10.1-DSI-TOUCH-A + Raspberry Pi 4. OpenSCAD 2026.10.11 (CGAL-Backend) fuer die v8.2-Ausgaben, Masse in mm.
// Aeltere Staende (v2, v3) sind entfernt; die Git-Historie hat sie. Der Standard ist layout="v9" (enclosure_v9.scad), ./export_stl.sh exportiert die Teile.
// part: hatch_print (Klappe) | left_view / left_view_open (linke Gehaeusewand mit Stick, zu / mit RJ45-Stecker) | top (Draufsicht) | bottom (Unterseite, Kabelkanal) | assembly | exploded | cutaway | rear | side | rueckwand_print | sockel_print | sockel_deckel_print | strut_print
//       ring_print (kein Ring noetig: leer) | rueckwand_asm | sockel_asm | deckel_asm | strut_asm (Einbaulage, fuer stability.py)
// Tischkoordinaten T: X quer (rechts = von vorn gesehen rechts), Y nach hinten, Z nach oben, Tischebene z=0.
// Displaysystem D (Rueckwand): x quer, u entlang des Glases (0 = Glasunterkante), d = Tiefe hinter der Glasfront.
//   Lokal gemodelt als (x, u, z=-d). Drehachse (Pivot) liegt in T bei (Y=0, Z=zp), im D-System bei (u_p, d_p).
// =====================================================================
part = "assembly";
layout         = "v9";      // Standard seit 2026-11-27: "v9" (#115, enclosure_v9.scad: Pi-4-Porttabelle, Schraegen, Deckel links, Glasrahmen R2, Waben); "v8.7" waehlt den alten Stand (Klappe, rueckwand.stl), README "v9"
include <cable_paths.scad>   // v6: freie Kabelstrecke je Winkel (cable_check.py)

// ---------------- Parameter oben ------------------------------------
alpha          = 50;        // Displayneigung zum Tisch (40..65 Grad)
connector_side = "rear";    // "rear" (Standard v5.4: XP rechts, XD links, von hinten gesehen) | "right": Anschlussfeld des Sockels
audio          = "ugreen";  // "ugreen" (Standard): UGREEN-Adapter steckt direkt im Pi (USB-A), Koerper waagerecht in der Tasche im unteren Band, Klinke nach rechts | "pi": 3.5-mm-Stecker (bis Ø10 x 40) direkt in die Pi-Klinke | "none"
gpio_link      = "idc";     // v6: "idc" (Standard): 2x4-IDC-Flachband auf Pi-Pins 7..14 (10.5 breit, Buchse 13 x 9 mit 90-Grad-Zugentlastung) plus Einzel-Dupont 5 V auf Pin 4, beide zusammen zur Platine | "dupont": 5-Ader-Band mit 90-Grad-Dupont (Pins 4, 7, 8, 9, 14), gleicher Weg. Elektrisch (Stand 2026-11-30, Christian Fischbach): 5 V an Pin 2 und 4 (auf der Platine gebrueckt), Masse Display Pin 6, Masse Kommunikation Pin 9.
show_strut     = true;      // Strebe mit Rastzaehnen (haelt den Winkel, Pflicht)
show_cables    = true;      // v6: Kabelmodell (USB-C, Audio, Band) zeigen
uc_mode        = "base";    // v7.9 USB-C 5 V: "base" (Standard: Adapter ueber die schmale Seite wie "side", Netzteilstecker 25 x 10.2 x 8, Kabel Ø4.0 im Gehaeuse R 15 nach hinten, Eckausschnitt hinten rechts, unter die Platte, Austritt hinten rechts) | "side" (v7.5: 90-Grad-Adapter ueber die SCHMALE Seite, Basesailor links/rechts, Netzteilstecker gerade) | "plug90" (Kabel mit angewinkeltem Stecker 12 x 7 x 18) | "wide" (v7.4: Adapter ueber die breite Flaeche, Kabel ohne Weg)
uc_dir         = 1;         // Richtung von Buchse und Kabel in x: +1 = zur rechten Gehaeusewand (Standard, Kabel ueber die Wange auf die Platte), -1 = zur linken (Adapter um 180 Grad gedreht; nur Stecker-Pruefungen, kein Kabelweg)
net_cable      = true;      // v7.9: Netzwerkkabel (UniFi Ø3, Steckerkoerper 11.7 x 14 x 21 starr, Knickschutz biegt 90 Grad nach hinten) durch Fenster A, hinter der Rueckwand nach unten, durch die linke Kerbe unter die Platte, Austritt hinten links; mit Kabel entfaellt die Klappe (hatch), ohne Kabel bleibt die Klappe
xs_on          = true;      // v7.7: Zusatzstahl 25 x 12 x 72 in der linken Seitenzone (Tasche xs_*)
show_uc_cable  = true;      // v7.5: USB-C-Netzteilkabel zeigen (Weg ueber die rechte Wange auf das Dach der Platte, nur uc_dir = 1)
cab_stub       = true;      // v6: false = Kabel enden vor der Sockel-Hinterwand (Sichtpruefung: Bild mit und ohne Kabel vergleichen)
xray           = false;     // v7.5: Gehaeuse und Platte durchscheinend (Ansichten), damit alle Kabel sichtbar sind
v9_lid_t       = 0;         // Runde 13: Deckel so weit hinter der Einbaulage (Ansicht v9_lid_insert)
v9_swing_a     = 3;         // Runde 13: Oeffnungswinkel des Deckels von Runde 12 um die Zungenachse (Ansicht v9_lid_r12_swing)
v9_ug_t        = 0;         // Runde 13: UGREEN so weit vor der Einbaulage (Ansicht v9_ug_insert)
v9_au_s        = 0;         // Runde 13: Klinke (Ansicht v9_au_section): 0 hinter der Mittelöffnung, 1 abgesenkt (v9_au_dx weiter +x), 2 eingesteckt
bump_on        = true;      // v7.5: Mulden der Anzeige-Puffer (Ø8.4 x 0.5) in der Rueckwand (false nur fuer die Kontrolle ctrl_bump_rw)
a_min = 40; a_max = 65;     // Verstellbereich

wall = 2.5; tol = 0.2; bed = 256; $fn = 36;

// ---------------- Display (Zeichnung 13.jpg) ------------------------
glass_w = 239; glass_h = 147; glass_t = 1.1; mod_t = 10.8;
plate_w = 230.70; plate_h = 145.10; plate_y0 = (glass_h-plate_h)/2;
xg = -3.52;                     // Glasmitte gegenueber der Plattenmitte (Glas steht 7.67 auf -x ueber, gegenueber der DSI-Seite; 0.63 auf +x)
hole_dx = 218.10; hole_dy = 133.00;
hx = [-hole_dx/2, hole_dx/2]; hy = [plate_y0+6.05, plate_y0+6.05+hole_dy];   // M2.5-Eckloecher (u = 7.0 / 140.0)
margin = 3;                     // Rueckwand 3 mm hinter dem Glasrand
cs_head_d = 5.2; csk_scr = 6;
pi_hole_x = 58; pi_hole_y = 49;
pi_hx = [39.02, -18.98]; pi_hu = [49.0, 98.0];   // Pi-Lochbild auf der Platte (x aus Zeichnung: 70.05 / 128.05 ab Eckloch)
dsi_x = 68.25; dsi_u = 54.2;    // DSI-Buchse der Platte (x_r = 54.8)

// ---------------- Rueckwand ------------------------------------------
d_pl = 11.0;                    // Vorderkante der Rueckwand (0.2 hinter der Platte)
cov_t = 3;                      // Deckplatte (Senkkopf M2.5 x 6: 3 mm Sitz, 3 mm in die Platte)
rim_d = 16;                     // Gesamttiefe am Rand (16 mm inkl. Modul)
hd = 36.3;                      // Gehaeusetiefe (10.8 + 5 Bolzen + 17 + 1 + 2.5 Wand)
h_xr = 76; h_xl = 76;           // Gehaeusehalbbreiten im unteren Band (Pivot-Naben)
h_xl_up = 54;                   // linke Wand oben (v6: 54 statt 48, traegt die linken Ohren ohne Schulter; Pi-USB-Fenster: Stick erreicht den Pi)
h_xr_up = 76;                   // rechte Wand oben (DSI-Buchse bei x=68)
band_top = 48;                  // oberes Ende des breiten unteren Bandes (u)
h_u0 = 3;                       // Gehaeuseunterkante
h_top_rear = 124; h_top_front = 144;   // v6: Oberkante buendig mit der Deckplatte (u 144) bei d=rim_d, 45-Grad-Fase nach hinten bis u 124 bei d=hd
pi_l = 85; pi_w = 56; pi_pcb = 1.6; pi_h = 17; standoff = 5;
// v9 Anzeigestapel (Eigner 2026-11-27, Runde 7; hier, weil pi_d0 davon abhaengt und enclosure_v9.scad erst am Ende eingebunden wird):
// Glasfront bis Oberkante Eck-Abstandshalter v9_S 12 (gemessen), Abstandshalter v9_ins_h 4 ueber dem Blech (gemessen) -> Blech 8.0 hinter der Glasfront.
// Pi-Unterseite v9_pi_so 4 ueber dem Blech (ANNAHME: Eigner-Antwort "4 mm" auf "Blech bis Oberkante USB-Buchsen" als Bolzenhoehe des Pi gelesen, wird bestaetigt).
// Die Rueckwand (d_pl) liegt auf den Abstandshaltern: Glasfront bei d_pl - v9_S = -1.0 im D-System (die Rueckwand bleibt, die Anzeige liegt in der echten Einbaulage).
v9_S = 12.0; v9_ins_h = 4.0; v9_pi_so = 4.0;
v9_gd = d_pl - v9_S;            // -1.0: Glasfront (D)
pi_d0 = layout=="v9" ? v9_gd + v9_S - v9_ins_h + v9_pi_so : mod_t + standoff;   // Pi-Unterseite (v9: 11.0)
pi_u0 = pi_hu[0] - 3.5;         // Pi-Unterkante (Anschlusskante USB-C/HDMI/Klinke) nach unten
pi_x1 = 42.5; pi_x0 = pi_x1 - pi_l;   // Pi: px=0 bei x=+42.5, USB/Ethernet-Kante links bei x=-42.5

// Pivot und Wippenradius: Auflager-Puffer auf Kreisbogen um die Drehachse -> Hoehe konstant
R_f = 9.5; bump_out = 1.0; R_t = R_f + bump_out; zp = R_t;     // Drehachse 10.5 mm ueber dem Tisch
u_p = 13; d_p = 26;
a_m = (a_min+a_max)/2;
bump_x = [-55, 55];
bump_d = 8; bump_h = 1.5; bump_rec = 0.5;      // Gummipuffer Ø8 x 1.5, Mulde Ø8.4 x 0.5
// Naben (M5)
lug_r = 8; m5_d = 5.4; nut5_af = 8.4; nut5_h = 5.6;
pivot_x_in = 62; piv_pad = 2.2;                // Nabenrohr innen ab x=62, Aussenpad bis 78.2
// Kabelkanal im Gehaeuseboden
ch_x = [-20, 52]; ch_d = audio=="pi" ? [13.5, 26.5] : [13.5, 25];   // "pi": Stecker Ø10 geht durch den Kanal

// ---------------- Pi, Platine, Stecker ---------------------------------
board_l = 65; board_w = 56; board_h = 18;      // die Schnittstellenplatine (Reserve)
boss_h = 6;                                    // Platinen-Bosse (liegen links auf dem Kabelkanal-Buckel, Einsatzgrund bleibt >= 0.7 ueber der Kanaldecke)
ins25_d = 3.7; ins25_len = 4; ins_d = 4.1; ins_len = 4;
m3_d = 3.4; csk_d = 6.0; csk_h = (csk_d-m3_d)/2;
// UGREEN USB-Audio-Adapter
ad_w = 18; ad_h = 13; ad_l = 42; ad_col_l = 0.5; ad_clr = 0.2; ad_sl = 2.4;
ad_cb_d = 13; ad_cb_t = 1; ad_hole = 8;

// ---------------- v7 Fussplatte ----------------
// Platte z zb..zt auf 4 Gummifuessen, unten offen und mit einem verschraubten Deckel (2.2) geschlossen; Wangen vorn sind Teil der Platte.
// Gewichte: 3 Flachstahl 40 x 12, je 175 lang, quer in drei Reihen (Taschen von unten). Frontbucht (unten offen) nimmt die Kabel quer zu den Seitenzonen.
fp_w = 239; bx = fp_w/2; zb = 2.5; fc_t = 2.2; z_fl = zb + fc_t;     // Breite 239 = Displaybreite, Deckel z 2.5..4.7
bar_w = 40; bar_t = 12; bar_l = 175; bar_n = 3; bar_clr = 0.2;        // Flachstahl S235 40 x 12, Zuschnitt 175, 3 Stueck (Zug am Glas >= 1.5 braucht etwa 3.0 kg gesamt)
// v7.3 Werkstoleranz (Zuschnitt vom Shop, roh oder verzinkt): Tasche nimmt bis 177.5 lang, 41.0 breit, 12.6 dick; Quetschrippen halten schmale/kurze Stangen ohne Klappern
bar_lmax = 177.5; bar_wmax = 41.0; bar_tmax = 12.6; pk_slack = 0.2;   // Tasche 178.0 x 41.2 x 12.7
cr_y = 0.8; cr_x = 1.6; cr_base = 2.0; cr_tip = 0.6;                 // Quetschrippen: in y 0.8 (Tasche 41.2 -> 40.4 an den Rippen), in x 1.6 (178.0 -> 176.4), Fuss 2.0, Spitze 0.6
skin = 1.5; z_ceil = z_fl + 0.1 + bar_tmax + 0.1; zt = z_ceil + skin;   // Taschendecke z 17.5 (Stahl bis 12.6 dick), Oberkante z 19.0
fp_wall = 2.5; fr_t = 1.6; rib_t = 1.2;                               // Aussenwand, Rahmen der Stahlzone, Rippe zwischen Reihen
y_f0 = 10; beta = 40;                                                 // Vorderflaeche: y 10 am Boden, 40 Grad geneigt (Gehaeuse 2 mm frei, assert unten)
pk_d = bar_wmax + pk_slack;                                            // Taschentiefe in y (41.2)
row_y = [45, 45 + pk_d + 7.4, 45 + 2*pk_d + 7.4 + rib_t];             // Taschen vorn (y 45 / 93.6 / 136.0); Luecke 7.4 nach Reihe 1 traegt die vorderen Schienenschrauben
pk_x = [-74.6, -74.6 + bar_lmax + 0.5];                                // Taschen in x (178.0 lang, x -74.6..103.4)
y_cov = row_y[0] - 0.8; y_covz = 56;                                  // vordere Rippe 0.8; Deckel ab y 44.2 (Frontbucht davor offen), in den Seitenzonen ab y 56
y_r = row_y[2] + pk_d + 9.8; box_y0 = y_f0;                                           // Hinterkante der Platte (Kapsel bis y_rp)
zoneL = [-bx+fp_wall, pk_x[0]-fr_t]; zoneR = [pk_x[1]+fr_t, bx-fp_wall];   // Seitenzonen: links x -117..-73.6 (Kupplungen, USB-A), rechts 105..117 (USB-C, Audio)
// v7.1 (Eigner 2026-11-22): Lumberg KFV 60 statt Flachkabelklemme, in einer Buchsenkapsel hinten zwischen den Schienen (hinter Reihe 3)
kfv_hole = 18.1; kfv_key_w = 2.9; kfv_key_r = 9.6; kfv_flange = 20; kfv_clear = 28; kfv_reserve = 30;   // Ausschnitt Ø18 mit Nase, Mutter M18 x 0.75 innen, Flansch Ø20, Koerper 30
kfv_x = 20; kfv_z = 14.5;                                             // Buchsenmitten x +-20 (von hinten: XP rechts = x -20, XD links = x +20), Mutterzone z 0.5..28.5 (unten offen)
pod_x = 44.5; pod_y0 = 172; pod_wire = 10; pod_wall = 2.5;            // Kapsel x +-44.5 (Schienen ab 45.3), vorn y 172 (Strebenfuss 40 bis y 163.2)
pod_yi = row_y[2] + pk_d + rib_t + pod_wire;                           // Mutterzone beginnt y 188.4 (10 mm Platz fuer die Adern an den Loetkelchen)
y_rp = pod_yi + kfv_reserve + pod_wall; pod_zt = kfv_z + kfv_clear/2 + 2.5;   // Kapsel hinten y 220.9, Oberkante z 31
ws_x = [-9, 40.5];                                                    // Kerbe in der Vorderflaeche (alle vier Kabel), oben offen
ws_l = [-79.4, -63.5]; ws_r = [63, 82.0]; ws_yb = 43.5;                 // v7.9: Kerben fuer Netzwerk (links) und Netzteil (rechts), Wange ab x 79.9 (rechte Kerbe v8.3 bis x 82.0, schneidet die Wange dort ab y 8.0)
side_notches = layout != "v9";                                        // v9 Runde 9 (Eigner 2026-11-28): alle Kabel durch die Mittelkerbe ws_x; Seitenkerben nur noch in v8.7, die rechte Wange hat in v9 die volle Wurzel 8
rex_l = [-91.2, -81.2];                                              // v7.9: Austritt hinten links (Netzwerk, Spur x -86.2)
rex_x = [zoneR[0], zoneR[1]]; rex_h = 8;                              // Austritt hinten rechts (Platte eingefroren, Wand z 1.5..12.7 offen; unten schliesst der Deckel mit Laschen bis y 187, 0.2 Spiel zu den Schnittkanten, cov9_tabs)
// v7.4: die runde USB-Einbaubuchse entfaellt, der Stick steckt direkt im Pi; Fenster und Klappe in der linken Gehaeusewand (win_*, hatch_*)
foot_d = 13; foot_h = 4; foot_rec = 1.5; foot_rec_d = 13.5;
foot_xy = [[-106, 62], [106, 62], [-106, y_r-10], [106, y_r-10]];
cheek_x0 = 79.9; cheek_t = 8;   // 79.9 = Nabenpad 78.2 + Ring 0.5 + Gleitscheibe M5 1.0 + 0.2 Spiel
cl_gap = 1.5;                   // Wange x = 79.9..87.9, Abstand zur Anzeige 1.5
rail_ins_y = [row_y[0]+pk_d+3.7, y_r-6];
// v7.7 Zusatzstahl (Eigner, Standardvorschlag, umkehrbar): 1 x Flachstahl 25 x 12 x 72 (S235, 170 g) in der linken Seitenzone, quer zu den Hauptstaeben (Laenge in y). Werkstoleranz wie die Hauptstaebe: bis 26.0 breit, 74.5 lang, 12.6 dick
xs_w = 25; xs_t = 12; xs_l = 72; xs_wmax = 26.0; xs_lmax = 74.5;
xs_px = [zoneL[0]+0.6, zoneL[0]+0.6+26.4];                            // Tasche x -116.4..-90.0 (26.4 breit, Platinenkabel bei x -82 bleibt 5.6 vom Rahmen frei)
xs_py = [99.1, 99.1+75.0];                                            // Tasche y 99.1..174.1 (75 lang): zwischen den Deckelbossen bei y 95 und 178.6
                              // Schienenschrauben (von unten): Luecke vorn y 89.1, hinter Reihe 3 y 178.6
// v7.5: Bauformen des USB-C-Netzteils (uc_mode). Alle: Buchse des Pi bei x uc_cx, u uc_face (44.5), Achse in d uc_dc (Platinenoberseite + 1.6)
uc_face = pi_u0 - 1;                         // Stirnflaeche der Pi-Buchse (u 44.5)
uc_cx = pi_x1 - 11.2; uc_dc = pi_d0 + pi_pcb + 1.6;
// "side": Koerper 15 vor der Stirnflaeche (22 mit 7 Zunge), 12 quer (x), 8 dick (d); die Buchse zeigt nach uc_dir (entlang der Pi-Kante), Mitte 7.5 vor der Stirnflaeche; Netzteilstecker 12 (u) x 7 (d) x 25 nach uc_dir
uc_s_l = 15; uc_s_w = 12; uc_s_t = 8; uc_s_off = 7.5;
// "wide" (v7.4): Koerper 17 vor dem Platinenrand (24 mit 7 Zunge), 12 breit, Buchse 14 senkrecht zur Platine; Buchsenmitte 7 vor der Stirnflaeche (8.5 = Koerpermitte stiesse bei 40 Grad 0.4 in den Tisch)
uc_ad_l = 17; uc_ad_w = 12; uc_ad_h = 14; uc_off = 7.0; uc_d0 = pi_d0 + pi_pcb + 0.2;
// "plug90": Ueberspritzung 12 (x) x 7 (d) x 18 (u), Kabel Ø4.5 verlaesst die Seite uc_dir bei u uc_face-9
uc_p_l = 18; uc_p_w = 12; uc_p_t = 7; uc_p_off = 9;
uc_side = uc_mode=="side" || uc_mode=="base";   // v7.9: "base" hat dieselbe Adapterlage wie "side"
uc_sc = uc_face - (uc_mode=="wide" ? uc_off : uc_side ? uc_s_off : uc_p_off);   // Mitte von Buchse / Stecker / Kabelaustritt in u
uc_psu_l = 25; uc_psu_hw = uc_mode=="base" ? 5.1 : 6; uc_psu_ht = uc_mode=="base" ? 4 : 3.5;   // v8.3: Netzteilstecker (gemessen 2026-11-25, +-1): Ueberspritzung 19 + Knickschutz 5 = Lp 24..25 (Modell 25 als Quader), 10.2 breit (u), 8 dick (d)
uc_ad  = uc_mode=="wide" ? [uc_cx-uc_ad_w/2, uc_cx+uc_ad_w/2, uc_face-uc_ad_l, uc_face, uc_d0, uc_d0+uc_ad_h]
       : uc_side ? [uc_cx-uc_s_w/2, uc_cx+uc_s_w/2, uc_face-uc_s_l, uc_face, uc_dc-uc_s_t/2, uc_dc+uc_s_t/2]
       : [uc_cx-uc_p_w/2, uc_cx+uc_p_w/2, uc_face-uc_p_l, uc_face, uc_dc-uc_p_t/2, uc_dc+uc_p_t/2];
uc_psu = uc_mode=="wide" ? [uc_cx-6, uc_cx+6, uc_sc-3.5, uc_sc+3.5, uc_d0+uc_ad_h, uc_d0+uc_ad_h+uc_psu_l]   // Netzteilstecker (x0,x1,u0,u1,d0,d1)
       : uc_side ? (uc_dir>0 ? [uc_cx+uc_s_w/2, uc_cx+uc_s_w/2+uc_psu_l, uc_sc-uc_psu_hw, uc_sc+uc_psu_hw, uc_dc-uc_psu_ht, uc_dc+uc_psu_ht] : [uc_cx-uc_s_w/2-uc_psu_l, uc_cx-uc_s_w/2, uc_sc-uc_psu_hw, uc_sc+uc_psu_hw, uc_dc-uc_psu_ht, uc_dc+uc_psu_ht])
       : [];
uc_cab_x = uc_mode=="wide" ? uc_cx : uc_side ? uc_cx + uc_dir*(uc_s_w/2+uc_psu_l) : uc_cx + uc_dir*uc_p_w/2;   // Kabelanfang (Ende des Steckers / Austritt aus der Ueberspritzung)
uc_cab_d = uc_mode=="wide" ? uc_d0+uc_ad_h+uc_psu_l : uc_dc;
uc_cab_dia = uc_mode=="plug90" ? 4.5 : uc_mode=="base" ? 4.0 : 6.0;   // base: Kabel Ø4.0 gemessen 2026-11-25 (Rand Ø4.5 geprueft)
// v7 Kabel: Austritte im Kabelfenster (Index 0 USB-C rot, 1 Audio blau, 2 Platine gelb). Wege im Sockel: cable_check.py (cable_paths.scad)
cab_x    = [uc_cab_x, 13.5, 4];   // v8.4: Audio-Austritt x 13.5 (Klinke 22 statt 26 starr: ug_x1 + 22 + R 10.5)
cab_u    = [uc_sc, 26.334, 29.5];
cab_d    = [uc_cab_d, hd, hd];   // USB-C "wide": Kabel beginnt am Ende des Netzteilsteckers (ausserhalb der Rueckwand); "side"/"plug90": Kabel laeuft bei d uc_dc durch die Kerbe in der rechten Gehaeusewand
cab_tilt = [0, -5, 0];
cab_dia  = [uc_cab_dia, 4.0, 5.0];                   // USB-C: Netzteilkabel Ø6 (R >= 30); plug90 Ø4.5 (R >= 25)
cab_Rmin = [uc_mode=="plug90" ? 25 : uc_mode=="base" ? 15 : 30, 10.5, 10.5];
// Strebe (Pflicht) mit Haken am Fuss
st_uh = 111; st_dh = 47.1; st_L = 80; st_t = 90; foot_pin_r = 3; st_rh = 3.9;   // v7: Laenge 80 (Fuss auf der Platte, z 21.5)
hk_t = 3.0; hk_w = 7.0;                          // Flossendicke (in a), Flossenbreite in x
fin_s0 = -1.5; fin_s1 = 2.0;                     // Flosse: Unterkante / Oberkante (b)
sl_w = 3.6; sl_s0 = -1.8; sl_wall = 2.5;         // Schlitz: Breite (Spiel 0.3 je Seite), Boden (b)
sl_ch = 0.6;                                     // Fase am Schlitzmund
rl_x0 = 45.3; rl_x1 = 52.3; rl_xc = 54.3;        // Schiene: Schlitzkoerper x 45.3..52.3 (7), geschlossene Aussenkappe bis 54.3 (2)
rl_y0 = rail_ins_y[0]-3.5; rl_y1 = rail_ins_y[1]+3.5;   // v7: Schiene y 85.6..182.1, Einsaetze an beiden Enden
rl_ins_y = rail_ins_y; rl_ins_x = (rl_x0+rl_x1)/2;
rl_seat = 0.5; rl_top_h = 5.5;                   // 0.5 in der Tasche der Platte, Oberkante zt + 5.5
rl_pk = 0.2;                                     // Spiel der Tasche


// ---------------- abgeleitete Groessen -------------------------------------
function Yd(u,d,a=alpha) = (u-u_p)*cos(a) + (d-d_p)*sin(a);
function Zd(u,d,a=alpha) = zp + (u-u_p)*sin(a) - (d-d_p)*cos(a);
ztl = zt; rl_top = zt + rl_top_h; rl_bot = zt - rl_seat;
function front_y(z) = box_y0 + max(0, z-zb)/tan(beta);
assert(2*bx <= bed && y_r - y_f0 + 30 <= bed, "Fussplatte passt nicht aufs Bett");
// Gehaeuse-Profil (u, d)
fa = a_m;   // Facette senkrecht zur Radiallinie bei a_m
Fu = u_p - R_f*sin(fa); Fd = d_p + R_f*cos(fa);
tu = cos(fa); td = sin(fa);
fs = 4.7;
H_prof = [[h_u0, d_pl], [Fu-fs*tu, Fd-fs*td], [Fu+fs*tu, Fd+fs*td], [14, hd], [h_top_rear, hd], [h_top_front, rim_d], [h_top_front, d_pl]];
function seg(p,q,n) = [for (i=[0:n]) p + (q-p)*i/n];
function samples(P) = [for (i=[0:len(P)-1]) each seg(P[i], P[(i+1)%len(P)], 6)];
alist = [for (a=[a_min:2.5:a_max]) a];
// Wippe: Gehaeuseprofil bleibt ueber dem Tisch
min_h = min([for (a=alist, p=samples(H_prof)) Zd(p[0],p[1],a)]);
assert(min_h >= 0.1, str("Gehaeuse beruehrt den Tisch: ", min_h));
// Deckplatte (Unterkante u=3, hinten d=rim_d) bleibt ueber dem Tisch
min_cov = min([for (a=alist, d=[d_pl, rim_d]) Zd(h_u0, d, a)]);
assert(min_cov >= 1, "Rueckwandrand beruehrt den Tisch");
// Puffer-Hoehe ueber dem Tisch (Spitze bei a_m genau 0, bei 40/65 minimal darueber)
bump_tip_h = [for (a=[a_min, a_m, a_max]) zp - R_t*cos(a-a_m)];
// Gehaeuse gegen Sockel-Vorderwand (+Deckel)
clr_min = min([for (a=alist, p=samples(H_prof)) let(y=Yd(p[0],p[1],a), z=Zd(p[0],p[1],a)) (z >= ztl+0.5) ? 99 : front_y(z) - y]);
assert(clr_min >= 2, str("Gehaeuse kollidiert mit der Sockel-Vorderwand, Abstand ", clr_min));
// Rueckwand-Deckplatte (d<=rim_d) gegen Sockel
clr_cov = min([for (a=alist, u=[h_u0:10:144], d=[d_pl, rim_d]) let(y=Yd(u,d,a), z=Zd(u,d,a)) (z >= ztl+0.5) ? 99 : front_y(z) - y]);
assert(clr_cov >= 2, str("Rueckwand-Rand kollidiert mit dem Sockel, Abstand ", clr_cov));
// Wange: Ausschnitt gegen das Display wird per Differenz erzeugt (siehe cheek2d); Pi gegen Gehaeuse
assert(pi_d0 + pi_h <= hd - wall + 1.0, "Pi-Stapel ragt in die Rueckwand");
assert(pi_x0 >= -h_xl_up + wall + 2, "Pi gegen linke Wand zu knapp");
assert(dsi_x - pi_x1 >= 2*10 + 1, "DSI-Flachband: Biegeradius 10 passt nicht neben dem Pi");
assert(dsi_x + 4 <= h_xr_up - wall, "DSI-Buchse ausserhalb des Gehaeuses");
// Stuetze: Fusspositionen
zl_foot = zt + foot_pin_r;   // Fussrund r 3 liegt auf der Huellenoberseite
function st_hy(a) = Yd(st_uh, st_dh, a);
function st_hz(a) = Zd(st_uh, st_dh, a);
function st_fy(a) = st_hy(a) + sqrt(st_L*st_L - pow(zl_foot - st_hz(a), 2));
st_a = [for (a=[a_min:5:a_max]) a];
st_y = [for (a=st_a) st_fy(a)];
echo("Stuetze Fusspunkte y(40..65)=", st_y, " Gelenk y,z(50)=", st_hy(50), st_hz(50));
// Stegdicke zwischen benachbarten Schlitzen (Viereck: Boden, Schlitzmund an der Schienenoberkante); Forderung >= 2.4 mm (kritisch 40/45)
function hk_ptc(a,t,s_) = [st_fy(a) + t*hk_Ay(a) - s_*hk_Az(a), zl_foot + t*hk_Az(a) + s_*hk_Ay(a)];
function hk_top_s(a,t) = (zt + rl_top_h - zl_foot - t*hk_Az(a)) / hk_Ay(a);   // s, bei dem die Schlitzwand t die Schienenoberkante erreicht
function slot_quad(a) = [hk_ptc(a,-sl_w/2,sl_s0), hk_ptc(a,sl_w/2,sl_s0), hk_ptc(a,sl_w/2,hk_top_s(a,sl_w/2)), hk_ptc(a,-sl_w/2,hk_top_s(a,-sl_w/2))];
function pt_seg(p,q0,q1) = let(d=q1-q0, l2=d*d, u=max(0,min(1,((p-q0)*d)/l2))) norm(p-(q0+u*d));
function poly_dist(P,Q) = min([for (i=[0:len(P)-1]) for (j=[0:len(Q)-1]) min(pt_seg(P[i],Q[j],Q[(j+1)%len(Q)]), pt_seg(Q[j],P[i],P[(i+1)%len(P)]))]);
web_min = min([for (i=[1:len(st_a)-1]) poly_dist(slot_quad(st_a[i]), slot_quad(st_a[i-1]))]);
echo("Stegdicke zwischen Nachbarschlitzen (min):", web_min);
assert(web_min >= 2.4, str("Steg zwischen Nachbarschlitzen zu duenn: ", web_min));
assert(max(st_y) + 12 < y_r - wall, "Rastzaehne ausserhalb des Deckels");
echo(str("Wippe: min Hoehe ", min_h, " Abstand Gehaeuse-Sockel ", clr_min, " Rand-Sockel ", clr_cov, " Puffer-Spitzen ", bump_tip_h));

// ---------------- Grundmodule ------------------------------------------
big = 800;
module dpose(a=alpha) translate([0,0,zp]) rotate([a,0,0]) translate([0,-u_p,d_p]) children();
module zext(y0,y1) translate([0,0,-y1]) linear_extrude(y1-y0) children();      // (x,u)-Form zwischen den Tiefen d=y0..y1 (in D)
module rrect(x0,x1,u0,u1,r=3) translate([x0+r,u0+r]) offset(r) square([x1-x0-2*r, u1-u0-2*r]);
module px(x0,x1) translate([x0,0,0]) rotate([90,0,90]) linear_extrude(x1-x0) children();   // 2D (Y,Z) bzw. (u,zl) entlang X
module xcyl(x0,x1,d0,d1) translate([x0,0,0]) rotate([0,90,0]) cylinder(d1=d0,d2=d1,h=x1-x0);
module stadium(w,h) hull() for (s=[-1,1]) translate([s*(w-h)/2,0]) circle(d=h);
module tube(P,dd=4,fn=10) if (len(P) > 1) for (i=[0:len(P)-2]) hull() { translate(P[i]) sphere(d=dd,$fn=fn); translate(P[i+1]) sphere(d=dd,$fn=fn); }

// =====================================================================
// RUECKWAND (D-System)
// =====================================================================
cov_x0 = xg - glass_w/2 + margin; cov_x1 = xg + glass_w/2 - margin;
cov_u0 = margin; cov_u1 = glass_h - margin;
module outline() rrect(cov_x0, cov_x1, cov_u0, cov_u1, 4);
// (x,u)-Grundriss des Gehaeuses: unteres Band breit, oben links schmal
module h_plan(off=0) offset(delta=-off) union() {
  translate([-h_xl, h_u0]) square([h_xl+h_xr, band_top-h_u0]);
  translate([-h_xl_up, h_u0]) square([h_xl_up+h_xr_up, 300]);
}
// Gehaeuse-Profil (u,zl=-d) entlang x
module prof2d(ext=0) polygon([for (p=H_prof) [p[0], -p[1]]]);
module prof_ext() polygon(concat([[h_u0, -(d_pl-6)]], [for (i=[1:len(H_prof)-1]) [H_prof[i][0], -H_prof[i][1]]], [[h_top_front, -(d_pl-6)]]));
module h_outer() intersection() {
  px(-h_xl-1, h_xr+1) prof2d();
  zext(0, 60) h_plan(0);
}
module h_cavity() intersection() {
  px(-h_xl-1, h_xr+1) offset(delta=-wall) prof_ext();
  zext(0, 60) h_plan(wall);
}
// Kabelkanal: weich gerundeter Schlitz im Gehaeuseboden (Facette/Unterseite u=3)
module ch_slot(h=30) translate([0,0,0]) hull() for (x=[ch_x[0]+4, ch_x[1]-4], d=[ch_d[0]+4, ch_d[1]-4]) translate([x, 0, -d]) rotate([-90,0,0]) cylinder(r=4, h=h);
// Nabenrohr (M5) mit Fuss bis zur Rueckwandfront, s=+1 rechts, -1 links
module hub_prof(u, d, r) hull() { translate([u,-d]) circle(r=r,$fn=40); translate([u-r,-(d_pl)]) square([2*r,0.01]); }
module hubs() for (s=[-1,1]) {
  px_m = s>0;
  // Pivot-Nabe innen (Rohr x=62..76) und aussen (Pad 76..78.2)
  px(s>0 ? pivot_x_in : -h_xl-piv_pad, s>0 ? h_xr+piv_pad : -pivot_x_in) hub_prof(u_p, d_p, lug_r);
}
// Lagerring Ø11 x 0.5 auf der Nabenaussenseite (Anlage der Gleitscheibe M5, Ø10 x 1.0), Rest der Flaeche hat 0.5 mm mehr Luft
module hub_rings() for (s=[-1,1]) translate([0,u_p,-d_p]) xcyl(s>0?h_xr+piv_pad-0.01:-(h_xr+piv_pad+0.5), s>0?h_xr+piv_pad+0.5:-(h_xr+piv_pad-0.01), 11, 11);
module hub_cuts() for (s=[-1,1]) {
  // M5-Bohrung + Sechskant-Taschen (Nyloc) von innen
  translate([0, u_p, -d_p]) xcyl(min(s*(pivot_x_in-1), s*(h_xr+piv_pad+1)), max(s*(pivot_x_in-1), s*(h_xr+piv_pad+1)), m5_d, m5_d);   // v7.8: x0 <= x1 (links war x0 -61 > x1 -79.2: negative Hoehe, leer, die Bohrung fehlte)
  translate([s*pivot_x_in-(s>0?1:-1)*0.01, u_p, -d_p]) rotate([0,s>0?90:-90,0]) cylinder(d=nut5_af/cos(30), h=nut5_h+1, $fn=6);
}

module cover_plate() union() {
  zext(d_pl, d_pl+cov_t) outline();
  zext(d_pl+cov_t-0.01, rim_d) difference() { outline(); offset(delta=-wall) outline(); }
  for (x=hx, u=hy) translate([x,u,-rim_d]) cylinder(d=9, h=rim_d-d_pl);
  zext(d_pl+cov_t-0.01, rim_d) for (u=[45, 100]) translate([cov_x0+1, u-1]) square([cov_x1-cov_x0-2, 2]);   // Quer-Rippen
}
module corner_cuts() for (x=hx, u=hy) {
  translate([x,u,-rim_d-1]) cylinder(d=cs_head_d+0.2, h=rim_d+1-(d_pl+cov_t)+0.01);      // Kopftasche von hinten
  translate([x,u,-(d_pl+cov_t)]) cylinder(d1=cs_head_d, d2=2.8, h=1.2);                  // Senkung 90 Grad, Kopf buendig
  translate([x,u,-(d_pl+cov_t)]) cylinder(d=2.8, h=cov_t+1);                              // M2.5 Durchgang
}
ear_t = 5;   // Ohr-Dicke; Ohren sitzen aussen neben der Strebe (0.5 Spiel)
module ears() for (s=[-1,1]) px(s>0?st_t/2+0.5:-(st_t/2+0.5+ear_t), s>0?st_t/2+0.5+ear_t:-(st_t/2+0.5)) hull() {
  translate([st_uh,-st_dh]) circle(r=5);
  translate([st_uh-5,-(hd-1)]) square([10,0.01]);
}
module ear_cuts() {
  translate([0,st_uh,-st_dh]) xcyl(-(st_t/2+0.5+ear_t+1), st_t/2+0.5+ear_t+1, 4.4, 4.4);     // M4 Durchgang
  translate([st_t/2+0.5+ear_t-3.6, st_uh, -st_dh]) rotate([0,90,0]) cylinder(d=7.4/cos(30), h=4, $fn=6);   // Sechskanttasche Nyloc M4 (SW 7 Mutter, SW 7.4 Tasche, 3.6 tief) rechts aussen
}
// ---- UGREEN v5.2 (Eigner): Koerper waagerecht im unteren Band, Klinke nach RECHTS (+x). D-System (x, u, d).
// Koerper 42 (gemessen samt Endkappe, ganzer Querschnitt) x 18 (in d) x 13 (in u); USB-Kabel 70 mm tritt 0.5 neben der Kappe aus (ad_col_l); Klinke 22 starr nach rechts (Ø6.5), dann Biegung R15 nach unten (senkrechte Linie x = ug_xv).
// Die Linie liegt bei x = +22 und nicht bei +12: das USB-Kabel verlaesst den Kragen nach links und braucht dort R10 + Kabelradius (11.5) bis zur Innenwand x = -73.5, also Kabelabgang x >= -62 (v8.5: Koerper bis 1.0 nach links verschoben, Abgang -62.0).
ug_u = 27.5; ug_d = 23; ug_x0 = -61; ug_x1 = ug_x0 + ad_l;      // v8.5: Koerper x -61..-19 (42 lang, rechtes Ende und Klinke wie bisher, Kabelabgang -61.5), Mitte u 27.5, d 23
ug_plug_l = 22; ug_plug_d = 6.5; ug_R = 15; ug_xv = ug_x1 + ug_plug_l + ug_R;     // x = +22
ug_ucR = 10; ug_xu = ug_x0 - ad_col_l - ug_ucR;                  // USB-Kabel: Biegung R10 nach oben, Linie x = -71.5
ug_clr = 0.2; ug_wl = 1.2; ug_sx = 0.8;                                        // Spiel, Endwand
ug_pu0 = ug_u - ad_h/2 - ug_clr; ug_pu1 = ug_u + ad_h/2 + ug_clr; // Tasche u 20.8 .. 34.2 (v8.3: UGREEN gemessen 2026-11-25 etwa 12 (+-1) in u, bis 18 in d; vorher 10)
ug_dx = 19.8;                                                     // Austritt des RCA-Kabels durch den Bodenkanal (d)
module bxd(x0,x1,u0,u1,d0,d1) translate([x0,u0,-d1]) cube([x1-x0,u1-u0,d1-d0]);
// Tasche: zwei Pfosten vom Boden, Boden- und Deckleiste, linke Endwand mit Schlitz (Kragen, offen nach vorn), rechte Endwand mit Loch Ø8.4 (Cinch-Stecker). Koerper kommt von vorn (vor dem Aufsetzen der Rueckwand auf die Platte), alles waechst vom Druckbett (d = 11.2) aufwaerts.
module ug_pocket() {
  xa = ug_x0 - ug_clr - ug_sx - ug_wl; xb = ug_x1 + ug_clr + ug_sx + 1.8;   // v8.5: Tasche innen x -62..-18 = 44.0 lang fuer Koerper 42 (Spiel je 1.0; deckt Messfehler +1 und Verschiebung), links bis -62 (Kabelabgang), rechts unveraendert
  bxd(xa, -55, 5, ug_pu0, 11.2, hd-wall+0.5);                      // linker Pfosten
  bxd(-26, xb, 5, ug_pu0, 11.2, hd-wall+0.5);                      // rechter Pfosten
  bxd(xa, xb, ug_pu0-2.8, ug_pu0, 11.2, hd-wall+0.5);              // Bodenleiste
  bxd(xa, xb, ug_pu1, ug_pu1+2.8, 11.2, hd-wall+0.5);              // Deckleiste
  bxd(xa, xa+ug_wl, ug_pu0-0.01, ug_u-4.4, 11.2, hd-wall+0.5);     // linke Endwand unten (Schlitz u +-4.4 fuer das USB-Kabel)
  bxd(xa, xa+ug_wl, ug_u+4.4, ug_pu1+0.01, 11.2, hd-wall+0.5);     // linke Endwand oben
  bxd(ug_x1+ug_clr+ug_sx, xb, ug_pu0-0.01, ug_pu1+0.01, 11.2, hd-wall+0.5);   // rechte Endwand
}
module ug_cuts() {
  // v6: Schlitz fuer den 3.5-mm-Stecker (Ø10 x 40, 26 frei) statt Loch Ø8.4: nach vorn offen (Koerper mit gestecktem Stecker von vorn einlegen), u ug_u +-6.5 (1.5 je Seite, Tasche nur 10.4 hoch), bis d ug_d + 6.5; Endwand bleibt hinten (d 29.5 .. 34.3) als Anschlag
  translate([ug_x1, ug_u-6.5, -(ug_d+6.5)]) cube([40, 13, ug_d+6.5-5]);
  // v7.5 USB-Kabel: Rinne in der Deckplatte (d 12.4..14, 3.8 breit, u 36..64.5, schneidet Decke u 45.5..48 und Quer-Rippe u 44..46), Kabellinie x = -71.5: das Kabel laeuft vorn (d 14.2), hinter dem Weg des RJ45-Steckers (d 16.6..30.6) vorbei
  bxd(ug_xu-1.9, ug_xu+1.9, 36, 64.5, 12.4, 17);
  bxd(ug_xu-1.9, -60, 56, 66, 12.4, 17);   // v7.5: Rinne folgt dem Bogen des Kabels zum Fenster B (Kabel liegt dort bis d 13.5)
}
// Cinch-Pfad (D): Stecker waagerecht, R15 nach unten, senkrecht durch den Bodenkanal
function ug_rca_pts() = concat([[ug_x1, ug_u, ug_d], [ug_x1+ug_plug_l, ug_u, ug_d]],
  [for (i=[1:8]) let(t=90*i/8) [ug_x1+ug_plug_l+ug_R*sin(t), ug_u-ug_R*(1-cos(t)), ug_d+(ug_dx-ug_d)*i/8]], [[ug_xv, 2, ug_dx], [ug_xv, -20, ug_dx]]);
// USB-Pfad (D, v7.5): Kragen -> R10 nach vorn (d 14.2) und oben -> Linie x = -71.5 in der Rinne vor dem RJ45-Weg -> schraeg zum Stecker am Pi (vorderer Stapel unten, x = -50.5, u 73, d 21.3); Punkte aus cable_check.py (ug_usb_tab), Weg 67.7 von 70 mm
function ug_usb_pts() = ug_usb_tab;
// Variante "pi": 3.5-mm-Stecker (Ø10 x 40) direkt in die Pi-Klinke (Pi 4: x = 53.5 ab Anschlusskante), Stecker zeigt nach unten durch den Kabelkanal
pi_jx = pi_x1 - 53.5; pi_ju = pi_u0 - 1.5; pi_jd = pi_d0 + pi_pcb + 3; plug_d = 10; plug_l = 40;
module pi_cradle() {
  // Sattel hinter dem Stecker (u 20..30), nach vorn offen: der Stecker steckt am Pi, die Rueckwand wird von hinten darueber gesetzt
  rotate([-90,0,0]) translate([0,0,20]) linear_extrude(10) difference() {
    translate([pi_jx-8, pi_jd-3]) square([16, hd-wall+0.5-(pi_jd-3)]);
    translate([pi_jx, pi_jd]) circle(d=plug_d+0.5, $fn=40);
    translate([pi_jx-(plug_d+0.5)/2, 0]) square([plug_d+0.5, pi_jd]);
  }
  // Zugentlastung: Kabelbinder um den Stecker (Gummitülle), zwei Binderbloecke beidseits, Loch Ø3.6 in Tiefenrichtung
  for (s=[-1,1]) translate([pi_jx + s*(plug_d/2+0.8+4) - 4, 12, -26]) difference() { cube([8, 9, 14]); translate([4, 4.5, -1]) cylinder(d=3.6, h=16, $fn=16); }
}
// Klemmen/Zugentlastung innen: Kabelbinderbloecke mit Loch
module clip_block(x,u,d,ax="u") translate([x,u,-d]) difference() {
  translate([-4,-4,-5]) cube([8,8,10]);
  if (ax=="u") translate([0,0,0]) rotate([-90,0,0]) translate([0,0,-5]) cylinder(d=3.6, h=10, $fn=16);
  else if (ax=="d") translate([0,0,-5]) cylinder(d=3.6, h=10, $fn=16);
  else translate([-5,0,0]) rotate([0,90,0]) cylinder(d=3.6, h=10, $fn=16);
}
module clips() {
  clip_block(73.5-4, 70, 22, "d");       // GPIO-Kabel (x=61, d=22) an der rechten Innenwand: Binder durch das Loch (Tiefenrichtung), um das Kabel; v7.5: der Block bei u 40 entfaellt (lag im Weg des USB-C-Kabels zur Kerbe)
  // v6: Binderblock A (USB-C, alter Weg nach unten) entfernt: er lag im Durchgang des 90-Grad-Steckers
}
// v6: Waben (Sechskant, Schluesselweite 3.5, Steg 1.3): Abluft ueber CPU/PMIC/USB-Bereich, Zuluft unten. Raster in (x,u), Gitter-Vektoren (0,p) und (0.866p, p/2).
vx_af = 3.5; vx_web = 1.3; vx_p = vx_af + vx_web;
module hexfield2d(x0,x1,u0,u1,ex=[]) intersection() {
  translate([x0,u0]) square([x1-x0,u1-u0]);
  for (i=[-2:40], j=[-2:40]) let(x=x0+vx_p*0.866*j, u=u0+vx_p*i+(j%2)*vx_p/2)
    if (x>=x0+vx_af/2 && x<=x1-vx_af/2 && u>=u0+vx_af/2 && u<=u1-vx_af/2 && len([for (e=ex) if (x>e[0]-vx_af && x<e[1]+vx_af && u>e[2]-vx_af && u<e[3]+vx_af) 1])==0)
      translate([x,u]) circle(d=vx_af/cos(30), $fn=6);
}
module vents() translate([0,0,-(hd+1)]) linear_extrude(wall+2) {
  hexfield2d(-36, 40, 52, 99, [[-38,-22,92,98]]);      // Abluft: CPU (x 6..21, u 65..79), PMIC, USB-Hub
  hexfield2d(-58, -17, 9, 19);                          // Zuluft links unten
  hexfield2d(46, 70, 9, 19);                            // Zuluft rechts unten
}
module bump_cuts() for (x=bump_x) translate([x, Fu, -Fd]) rotate([180-fa,0,0]) translate([0,0,-bump_rec]) cylinder(d=bump_d+0.4, h=2);
// v6 Kabelfenster in der Rueckseite (Austritt aller drei Kabel, hinter der Drehachsenebene): x ho_x, u ho_u (Unterkante 1.5 ueber der Kante u 14)
ho_x = uc_mode=="wide" ? [-7, 41] : [-7, 25]; ho_u = uc_mode=="wide" ? [15.5, uc_sc+3.5+1.5] : [15.5, 36];   // v7.4 "wide": oben bis u 43 (Netzteilstecker USB-C 7 dick, Mitte u 37.5); v7.5 "side"/"plug90": nur Audio und Platine, wie v7.3 (u 36, x bis 25)
// v7.5 Kerbe in der Seitenwand fuer das USB-C-Kabel ("side"/"plug90"): Wand x +-(h_xr-wall..h_xr) im unteren Band, Kabel auf u uc_sc, d uc_dc (Kabel Ø6 / Ø4.5 plus 1 Luft), Kabel laeuft gerade nach aussen
module uc_notch() if (uc_mode=="base") uc_corner_cut(); else if (uc_mode != "wide") translate([uc_dir>0 ? h_xr-wall-1 : -(h_xr+1), uc_sc-(cab_dia[0]+1.5)/2, -(uc_dc+(cab_dia[0]+1)/2)]) cube([wall+2, cab_dia[0]+1.5, cab_dia[0]+1]);
module cab_window() translate([0,0,-(hd+1)]) linear_extrude(wall+1.6) rrect(ho_x[0], ho_x[1], ho_u[0], ho_u[1], 2);
// ---- v7.9 Netzteil unter die Platte: Eckausschnitt hinten rechts. Seitenwand: Fenster fuer den Netzteilstecker (22 x 11 x 7, von aussen in den Adapter stecken), dahinter Schlitz bis zur Hinterseite;
// Hinterwand x 71..76: das Kabel (Ø4.0) laeuft vom Steckerende (x 62.3) mit R 15 nach hinten (+d) und verlaesst das Gehaeuse bei x 77.5 (cable_check.py PWR79)
pw_xr = 77.5; pw_R = 15; pw_a = 5;                       // Kabelmitte nach dem Bogen (x), Radius, Gerade nach dem Bogen bis zum Ende des festen Stuecks
module uc_corner_cut() {
  bxd(h_xr-wall-1, h_xr+1, uc_sc-uc_psu_hw-0.6, uc_sc+uc_psu_hw+0.6, uc_dc-uc_psu_ht-0.6, uc_dc+uc_psu_ht+0.6);   // Steckerfenster in der Seitenwand (10.2 x 8 + 0.6 je Seite, v8.3)
  bxd(71, h_xr+1, uc_sc-3.2, uc_sc+3.2, 22, hd+1);                                                    // Kabelschlitz: Seitenwand ab d 22 bis zur Hinterseite und Hinterwand x 71..76 (Kabel Ø4.5 ±2.25 + 0.95, v8.3)
}
function pw_D_pts() = concat([for (i=[0:12]) let(t=90*i/12) [pw_xr-pw_R + pw_R*sin(t), uc_sc, uc_dc + pw_R*(1-cos(t))]], [[pw_xr, uc_sc, uc_dc+pw_R+pw_a]]);   // Kabel im Gehaeuse (D), ab Steckerende uc_cab_x
// ---- v7.9 Binderoesen auf der Hinterseite (Kabelbinder 2.5 breit): Block mit Tunnel in x (3.0 x 1.6). Netzwerk: Kabel liegt auf der Oese (u 38..43, unter dem Bogen R 15 hinter der Schulter);
// Netzteil: Oese links neben dem Kabelschlitz, der Binder umfasst das Kabel (laeuft dort in +d) und den Steg unter dem Tunnel
module tie_lugs() if (uc_mode=="base" || net_cable) {
  if (net_cable) bxd(-73.5, -65.5, 38, 43, hd-0.01, hd+4.5);
  if (uc_mode=="base") bxd(64, 70, 33.5, 40.5, hd-0.01, hd+3.2);
}
module tie_lug_cuts() {
  if (net_cable) bxd(-74, -65, 39, 42, hd+0.9, hd+2.5);
  if (uc_mode=="base") bxd(63.5, 70.5, 35.5, 38.5, hd+0.8, hd+2.4);
}
// ---- v7.4 linke Gehaeusewand: Fenster fuer Ethernet (A, Schiebeklappe) und USB-Stick (B, dauerhaft offen) ----
// Aussenflaeche x = -h_xl_up (-54), Wand 2.5, erst ab u 48 (darunter Stufe zum breiten Band, x -76). D-System (x, u, d). Rand der Fenster 45 Grad gefast (aussen).
wx_o = -h_xl_up;
win_eth = [48.6, 62.4, 15.1, 32.1];     // A: RJ45-Stecker mit Knickschutz (v7.7 UniFi: 11.7 x 14, u 49.65..61.35, d 16.6..30.6; Kabel Ø3 geht hier gerade nach -x hinaus), u0, u1, d0, d1
win_usb = [69.5, 102.5, 14.25, 35.0];   // B: Stick 21 x 10 (+2 je Seite) am hinteren Stapel (u 90, Mitten d 21.25 / 28.95) plus Durchgang des UGREEN-Kabels (u 70..73); oben bis 35 (Rueckwand innen d 33.8: Entlastung 1.2)
win_ch = 1.0;
module wbox(x0,x1,w,ex=[0,0,0,0]) bxd(x0, x1, w[0]-ex[0], w[1]+ex[1], w[2]-ex[2], w[3]+ex[3]);
module win_cut(w, cd0=win_ch, cd1=win_ch, xin=wx_o+wall+0.01, cu=win_ch) {
  hull() { wbox(wx_o-0.5, wx_o-0.49, w, [cu+0.5, cu+0.5, cd0+0.5, cd1+0.5]); wbox(wx_o+cu, wx_o+cu+0.01, w); }   // Fase: aussen aufgeweitet, nach innen auf das Mass
  wbox(wx_o+cu, xin, w);
}
module win_cuts() {
  win_cut(win_eth, win_ch, win_ch, wx_o+wall+0.5);
  win_cut(win_usb, 0.25, 0, -42, 0.5);                        // B reicht bis x -42 (Entlastung der Rueckwand ueber dem oberen Port); unten/oben ohne Fase (Deckplatte d 14, Rueckwand)
}
// Schienen der Klappe auf der Aussenseite: -u Seite die Stufe (Lippe an der Flaeche u 48), +u Seite ein Steg mit Lippe; Klappe 2.0 dick gleitet in d (Stopp: Deckplatte d 14), Ausbau nach hinten (+d)
hs_x = [wx_o-4.4, wx_o-2.4];             // Lippe x -58.4..-56.4
module hatch_rails() {
  bxd(hs_x[0], hs_x[1], 47.99, 49.4, 14.0, hd);                 // Lippe an der Stufe
  bxd(hs_x[0], wx_o+0.01, 65.9, 67.4, 14.0, hd);                 // Steg +u (1.5 dick: das UGREEN-Kabel streift sonst die Ecke)
  bxd(hs_x[0], hs_x[1], 63.5, 65.91, 14.0, hd);                  // Lippe +u
}
hatch_u = [48.3, 65.7]; hatch_d = [14.2, 38.0]; hatch_t = 2.0;
module hatch_solid(rib=true) {
  bxd(wx_o-0.2-hatch_t, wx_o-0.2, hatch_u[0], hatch_u[1], hatch_d[0], hatch_d[1]);
  if (rib) for (u=[53, 60]) bxd(wx_o-0.2, wx_o+0.1, u, u+1, 22, 32);   // Reibrippen (Quetschung 0.1) gegen Herausrutschen (Schwerkraft zieht nach +d)
  for (d=[34.5, 36, 37.5]) bxd(wx_o-0.2-hatch_t-0.8, wx_o-0.2-hatch_t+0.01, hatch_u[0]+3, hatch_u[1]-3, d, d+0.8);   // Griffrippen am Ende
}
// Steckerkoerper fuer die Pruefungen: RJ45 (v7.7: duennes UniFi-Patchkabel, Stecker samt Knickschutz 11.7 (u) x 14 (d) x 30 ab der Pi-Kante x -42.5, als Quader; vorher Servicestecker 40 lang), Stick 21 x 10 x L ab der Pi-Kante x -42.5
rj_u = 55.5; rj_d = 23.6; rj_l = 21; rj_w = 11.7; rj_h = 14;   // v7.9: nur der starre Steckerkoerper (21); der Knickschutz biegt direkt dahinter (Kabelweg nc_tab, Mittellinie R 6)
module rj45_model() color([0.2,0.4,0.2]) bxd(pi_x0-rj_l, pi_x0, rj_u-rj_w/2, rj_u+rj_w/2, rj_d-rj_h/2, rj_d+rj_h/2);
stick_u = [90, 90, 73]; stick_d = [21.25, 28.95, 28.95];
module stick_model(i=0, l=45) color([0.9,0.5,0.1]) bxd(-42.5-l, -42.5, stick_u[i]-10.5, stick_u[i]+10.5, stick_d[i]-5, stick_d[i]+5);
module lbl(x,u,t,sz) translate([x,u,-hd-0.2]) mirror([1,0,0]) linear_extrude(1) text(t, size=sz, halign="center", valign="center", font="Liberation Sans:style=Bold");
lbl_pos = [];   // v8.0 (Eigner): nur XP / XD bleiben graviert; vorher USB, AUDIO, 5V, GPIO auf der Hinterseite
module housing_labels() for (l=lbl_pos) lbl(l[0],l[1],l[2],4);
// Beschriftungen farbig (nur Ansichten): gleiche Texte wie die Gravuren, 0.55 hoch im Gravurgrund, damit sie im Render lesbar sind
col_lbl = [0.9,0.1,0.1];
module lblv(x,u,t,sz) color(col_lbl) translate([x,u,-hd+0.25]) mirror([1,0,0]) linear_extrude(0.55) text(t, size=sz, halign="center", valign="center", font="Liberation Sans:style=Bold");
module housing_labels_vis() for (l=lbl_pos) lblv(l[0],l[1],l[2],4);
// v7.8: Gravur oeffnet zur sichtbaren Aussenflaeche (Hinterseite d = hd), 0.8 tief (z -hd-0.2 .. -hd+0.8); vorher z -hd+0.6..-hd+1.6 = geschlossener Hohlraum 0.6 unter der Flaeche
// v8.0 Haltenasen fuer das UGREEN-USB-Kabel ueber der Rinne (u 48.8..50.8 links, 52.8..54.8 rechts): Pfosten neben der Rinne, Nase 1.1 ueber die Rinne,
// Unterseite d 16.7 (Kabel oben 16.5); die Nasen ueberdecken das Kabel je 0.7, es wird an beiden Nasen vorbei in die Rinne gedrueckt. Druck: Nase 1.1 frei (Rueckwand liegt mit d = 11 auf dem Bett)
ugh_u = [48.8, 52.8]; ugh_d = [16.7, 18.3];
module ug_hooks() if (audio == "ugreen") {
  bxd(ug_xu-1.9-2.0, ug_xu-1.9+0.01, ugh_u[0], ugh_u[0]+2, cov_t+d_pl-0.1, ugh_d[1]); bxd(ug_xu-1.9, ug_xu-0.8, ugh_u[0], ugh_u[0]+2, ugh_d[0], ugh_d[1]);
  bxd(ug_xu+1.9-0.01, ug_xu+1.9+2.0, ugh_u[1], ugh_u[1]+2, cov_t+d_pl-0.1, ugh_d[1]); bxd(ug_xu+0.8, ug_xu+1.9, ugh_u[1], ugh_u[1]+2, ugh_d[0], ugh_d[1]);
}
module rw_solid() if (layout=="v9") rw_v9(); else union() { rw_body(); ug_hooks(); }
module rw_body() difference() {
  union() {
    hatch_rails();
    difference() { union() { cover_plate(); h_outer(); } h_cavity(); }
    hubs(); hub_rings(); clips(); bracket_bosses(); tie_lugs();   // v7.9: Binderoesen
    if (audio == "ugreen") ug_pocket();
    if (audio == "pi") pi_cradle();
  }
  hub_cuts(); corner_cuts(); bracket_holes(); housing_labels(); vents();   // v7: USB-A-Seitenfenster zu (Einbaubuchse in der Platte); v7.5: bump_cuts() wieder an (Mulden der Anzeige-Puffer)
  if (audio == "pi") ch_slot(h_u0+wall+6);   // v6: Bodenkanal nur noch fuer die Variante "pi" (alter, sichtbarer Weg); Standard: Kabelfenster hinten
  cab_window(); win_cuts(); uc_notch(); tie_lug_cuts(); if (bump_on) bump_cuts();
  if (audio == "ugreen") ug_cuts();
}
// =====================================================================
// FUSSPLATTE v7 (T-System): foot_plate (Rahmen, Stahltaschen, Frontbucht, Seitenzonen, Wangen) + Deckel unten + Kupplungsdeckel oben + Schienen
// =====================================================================
R_c = 6; cham = 1;                 // Eckenradius senkrechte Kanten, Fase der Oberkante
ins_len3 = 4; ins_d3 = 4.1;        // M3 Messing-Einsatz, Loch 4.1, Laenge 4
module plan2d(o=0) translate([-bx+R_c, box_y0+R_c]) offset(r=R_c-o) square([2*bx-2*R_c, y_r-box_y0-2*R_c]);
function y_in(z) = front_y(z) + fp_wall/sin(beta);                   // Innenflaeche der Vorderwand
module fp_prof2d() polygon([[box_y0,zb],[y_r,zb],[y_r,zt],[front_y(zt),zt]]);
module fp_outer() intersection() {
  union() { translate([0,0,zb]) linear_extrude(zt-cham-zb) plan2d(0);
    hull() { translate([0,0,zt-cham]) linear_extrude(0.01) plan2d(0); translate([0,0,zt-0.01]) linear_extrude(0.01) plan2d(cham); } }
  px(-bx, bx) fp_prof2d();
}
module fp_cavity() intersection() {   // Innenraum bis zur Decke z_ceil, unten offen
  px(-bx+fp_wall, bx-fp_wall) polygon([[y_in(zb-1)+0.01-1/tan(beta), zb-1],[y_r-fp_wall, zb-1],[y_r-fp_wall, z_ceil],[y_in(z_ceil), z_ceil]]);
  translate([0,0,zb-1]) linear_extrude(z_ceil-zb+1) plan2d(fp_wall);
}
function row_end(k) = row_y[k] + pk_d;
// v7.3 Quetschrippen (senkrecht, druckbar): in y an der vorderen Taschenwand (5 Stueck), in x an der Endwand rechts (3 Stueck je Tasche)
cr_xs = [for (i=[0:4]) pk_x[0] + 20 + i*34];
module crush_ribs() for (k=[0:bar_n-1]) {
  for (x=cr_xs) translate([x, row_y[k], z_fl]) linear_extrude(z_ceil-z_fl+0.01) polygon([[-cr_base/2,-0.01],[cr_base/2,-0.01],[cr_tip/2,cr_y],[-cr_tip/2,cr_y]]);
  for (dy=[8.6, 20.6, 32.6]) translate([pk_x[1], row_y[k]+dy, z_fl]) linear_extrude(z_ceil-z_fl+0.01) polygon([[0.01,-cr_base/2],[0.01,cr_base/2],[-cr_x,cr_tip/2],[-cr_x,-cr_tip/2]]);
}
// v7.7 Tasche fuer den Zusatzstahl 25 x 12 x 72 in der linken Seitenzone: Rahmenblock (Aussenwand bis x -88.4, y 97.5..175.7), Tasche 26.4 x 75.0, Quetschrippen: in x an der rechten Wand (0.8, Tasche dort 25.6), in y an der vorderen Wand (1.6, Tasche dort 73.4)
module xs_frame() if (xs_on) translate([-bx+fp_wall-0.01, xs_py[0]-fr_t, z_fl]) cube([xs_px[1]+fr_t+bx-fp_wall+0.01, xs_py[1]-xs_py[0]+2*fr_t, z_ceil-z_fl+0.01]);
module xs_pocket() if (xs_on) translate([xs_px[0], xs_py[0], z_fl-1]) cube([xs_px[1]-xs_px[0], xs_py[1]-xs_py[0], z_ceil-z_fl+1.01]);
module xs_ribs() if (xs_on) {
  for (dy=[15, 37.5, 60]) translate([xs_px[1], xs_py[0]+dy, z_fl]) linear_extrude(z_ceil-z_fl+0.01) polygon([[0.01,-cr_base/2],[0.01,cr_base/2],[-cr_y,cr_tip/2],[-cr_y,-cr_tip/2]]);
  for (dx=[6.4, 13.2, 20.0]) translate([xs_px[0]+dx, xs_py[0], z_fl]) linear_extrude(z_ceil-z_fl+0.01) polygon([[-cr_base/2,-0.01],[cr_base/2,-0.01],[cr_tip/2,cr_x],[-cr_tip/2,cr_x]]);
}
module pockets() for (k=[0:bar_n-1]) translate([pk_x[0], row_y[k], zb-1]) cube([pk_x[1]-pk_x[0], pk_d, z_ceil-zb+1.01]);   // v8.0: ab zb-1 (vorher z_fl-1: 1.2 dicke Scheibe unter Reihe 3 in der Kapsel, |x| < 44.5, y 172..177.2)
module steel_frame() { translate([pk_x[0]+6, y_cov, z_fl]) cube([pk_x[1]-pk_x[0]-12, row_y[0]-y_cov+0.01, z_ceil-z_fl+0.01]); translate([pk_x[0], row_y[0], z_fl]) cube([pk_x[1]-pk_x[0], row_end(bar_n-1)-row_y[0], z_ceil-z_fl+0.01]);   // vordere Ecken ohne Seitenwand (Platz fuer die Kabelboegen)
  translate([pk_x[0]+6, row_end(bar_n-1)-0.01, z_fl]) cube([pk_x[1]-pk_x[0]-12, rib_t+0.01, z_ceil-z_fl+0.01]);   // hintere Rippe, Ecken frei (Platinenkabel)
  for (x=[pk_x[0]-fr_t, pk_x[1]]) translate([x, row_y[0]+5, z_fl]) cube([fr_t, row_end(bar_n-1)-2.6-row_y[0]-5, z_ceil-z_fl+0.01]); }   // Seitenwaende y 50..172.2
// Schrauben: Schienen (von unten, Kopf in der Senkung des Bosses), Deckel (M3 Senkkopf von unten in Einsaetze)
cov_scr = [[-30, rail_ins_y[0]], [30, rail_ins_y[0]], [75, rail_ins_y[0]], [75, rail_ins_y[1]], [-112, 95], [-112, rail_ins_y[1]], [-95, rail_ins_y[0]+0], [95, rail_ins_y[0]]];
module boss_at(p, d=7) translate([p[0], p[1], z_fl]) cylinder(d=d, h=z_ceil-z_fl+0.01, $fn=28);
module rail_bosses() for (s=[-1,1], y=rail_ins_y) translate([s*rl_ins_x, y, y==rail_ins_y[1] ? 10.5 : z_fl]) cylinder(d=7, h=z_ceil-(y==rail_ins_y[1] ? 10.5 : z_fl)+0.01, $fn=28);   // hinten kurz: Platinenkabel laeuft darunter
module rail_holes() for (s=[-1,1], y=rail_ins_y) translate([s*rl_ins_x, y, 0]) { translate([0,0,zb-1]) cylinder(d=m3_d, h=zt, $fn=20); translate([0,0,zb-1]) cylinder(d=6.2, h=(y==rail_ins_y[1] ? 10.5 : z_fl+3)-zb+1, $fn=24); }   // Kopf Ø5.5 bei z 7.7 (vorn M3 x 14) / 10.5 (hinten M3 x 12)
module cover_holes_fp() for (p=cov_scr) translate([p[0], p[1], z_fl-0.1]) cylinder(d=ins_d3, h=ins_len3+0.1, $fn=20);
// Buchsenkapsel hinten (Teil der Platte): unten offen (Muttern von unten anziehen), KFV 60 nach hinten, Gravur XP / XD aussen neben den Buchsen
module pod_outer() intersection() { translate([0,0,zb]) linear_extrude(pod_zt-zb) rrect(-pod_x, pod_x, pod_y0, y_rp, 4);
  hull() { translate([0,0,zb]) linear_extrude(pod_zt-1-zb) rrect(-pod_x, pod_x, pod_y0, y_rp, 4); translate([0,0,zb]) linear_extrude(pod_zt-zb) rrect(-pod_x+1, pod_x-1, pod_y0+1, y_rp-1, 3); } }
module pod_cavity() translate([-pod_x+3, row_y[2]+pk_d+rib_t+1, zb-1]) cube([2*pod_x-6, y_rp-pod_wall-(row_y[2]+pk_d+rib_t+1), pod_zt-2.5-zb+1]);
module kfv_cuts() for (s=[-1,1]) translate([s*kfv_x, y_rp-pod_wall-1, kfv_z]) rotate([-90,0,0]) { cylinder(d=kfv_hole, h=pod_wall+2, $fn=48); translate([-kfv_key_w/2, -kfv_key_r, 0]) cube([kfv_key_w, kfv_key_r-8.5, pod_wall+2]); }
pod_gate_y = row_y[2]+pk_d+rib_t+3.4;
module pod_gate() translate([-pod_x-1, pod_gate_y-3.6, zb-1]) cube([4.2, 7.2, 12.5-zb+1]);   // Durchlass fuer das Platinenkabel durch die linke Kapselwand (y 181.8, z bis 12.5)
module kfv_zone() for (s=[-1,1]) translate([s*kfv_x, pod_yi, kfv_z]) rotate([-90,0,0]) cylinder(d=kfv_clear, h=kfv_reserve, $fn=48);
module engr_pod() for (l=[[-1,"XP"],[1,"XD"]]) translate([l[0]*(kfv_x+kfv_flange/2+7), y_rp-eng_d, kfv_z]) rotate([90,0,180]) linear_extrude(eng_d+0.4) txt(l[1]);   // v8.1: 0.8 tief (0.6 + 0.2 Schleifzugabe)
// Austritt hinten rechts (USB-C, Audio): unten offen, der Deckel schliesst
module rear_exit() { translate([rex_x[0], y_r-fp_wall-5, zb-1]) cube([rex_x[1]-rex_x[0], fp_wall+6, z_fl+rex_h-zb+1]);   // reicht 4 mm nach innen (Innenecke R 3.5 der Wand)
  if (net_cable) translate([rex_l[0], y_r-fp_wall-5, zb-1]) cube([rex_l[1]-rex_l[0], fp_wall+6, z_fl+rex_h-zb+1]); }   // v7.9: Austritt hinten links (Netzwerk)
// Kerbe in der Vorderflaeche (alle Kabel), unten und oben offen
module notch_at(xx, yb) translate([xx[0], 0, zb-1]) hull() { translate([0, front_y(zb-1)-2, 0]) cube([xx[1]-xx[0], 0.01, zt+2]); translate([0, yb, 0]) cube([xx[1]-xx[0], 0.01, zt+2]); }
module front_notch() { notch_at(ws_x, y_in(zt)+7);   // v7.4: oben 6 weiter nach hinten (USB-C-Netzteilstecker bei 65 Grad)
  if (side_notches && net_cable) notch_at(ws_l, ws_yb); if (side_notches && uc_mode=="base") notch_at(ws_r, ws_yb); }   // v7.9: Kerben links (Netzwerk) und rechts (Netzteil) hinter dem unteren Band, bis y 43.5 (Bucht bis 44.2); v9: nur ws_x
// Wangen: Kontur um das ueberstrichene Display, hinten in die Platte
module swept2d() offset(delta=cl_gap) union() for (a=[a_min-1:2:a_max+1]) translate([0,zp]) rotate(a) translate([-u_p, d_p]) translate([0,-rim_d]) square([glass_h, rim_d+1]);
cheek_Rp = zp - 0.5;   // eine Rundung, Radius 10 um die Drehachse (Tisch 0.5 darunter)
cheek_R = 6;
module cheek2d() intersection() {
  difference() {
    hull() {
      translate([0,zp]) circle(r=cheek_Rp, $fn=120);
      translate([front_y(zt)+2, zt-0.01]) square([1,0.01]);
      translate([front_y(zb)+2, zb]) square([1,0.01]);
    }
    swept2d();
  }
  translate([-50, 0.3]) square([400, 200]);
}
module cheek2dr() offset(r=cheek_R) offset(delta=-cheek_R) cheek2d();
// v8.0: Oberkante nach der Rundung flach auf zt geschnitten (vorher bis z 20.5): liegt beim Druck kopfueber mit der Plattenoberseite auf dem Bett, vorn scharfe Kante (51 Grad zur Senkrechten);
// der Randwulst (3 breit, x 87.9..90.9) ist jetzt voll (vorher Ring um eine Vertiefung, deren Rand kopfueber 3 mm frei ueberhing); die Scheibe Ø15 der M5 liegt ganz auf
module cheek2dc() intersection() { cheek2dr(); translate([-50, 0]) square([400, zt]); }
module cheek_solid(s) mirror([s>0?0:1,0,0]) difference() {
  px(cheek_x0, cheek_x0+cheek_t+3) cheek2dc();
  translate([0,0,zp]) xcyl(cheek_x0-1, cheek_x0+cheek_t+5, m5_d, m5_d);
}
module cheeks() for (s=[-1,1]) cheek_solid(s);
// ---- Schlitzschienen `strut_rail_l/r` (eigene Teile auf der Platte, 2 x M3 von unten in Einsaetze M3) ----
module along_y(y0,y1) translate([0,y1,0]) rotate([90,0,0]) linear_extrude(y1-y0) children();
function hk_Ay(a) = (st_fy(a) - st_hy(a)) / st_L;
function hk_Az(a) = (zl_foot - st_hz(a)) / st_L;
function hk_pt(a,t,s) = [st_fy(a) + t*hk_Ay(a) - s*hk_Az(a), zl_foot + t*hk_Az(a) + s*hk_Ay(a)];
module hk_pose(a) multmatrix([[hk_Ay(a), -hk_Az(a), 0, st_fy(a)], [hk_Az(a), hk_Ay(a), 0, zl_foot], [0,0,1,0], [0,0,0,1]]) children();
module slot2d(a) {
  hk_pose(a) translate([-sl_w/2, sl_s0]) square([sl_w, 60]);
  for (t=[-1,1]) { P = hk_pt(a, t*sl_w/2, hk_top_s(a, t*sl_w/2));
    polygon([P, P + [t*sl_ch, 0], P - sl_ch*[-hk_Az(a), hk_Ay(a)]]); }
}
module rail_profile2d() difference() {
  translate([rl_y0, rl_bot]) square([rl_y1-rl_y0, rl_top-rl_bot]);
  for (a=st_a) slot2d(a);
}
module rail_cap2d() translate([rl_y0, rl_bot]) square([rl_y1-rl_y0, rl_top-rl_bot]);
module rail_r_solid() difference() {
  union() { px(rl_x0, rl_x1) rail_profile2d(); px(rl_x1-0.01, rl_xc) rail_cap2d(); }
  for (y=rl_ins_y) translate([rl_ins_x, y, rl_bot-0.1]) cylinder(d=ins_d3, h=ins_len3+0.6, $fn=20);
}
module rail_l_solid() mirror([1,0,0]) rail_r_solid();
module rail_pockets() for (s=[-1,1]) mirror([s>0?0:1,0,0]) translate([rl_x0-rl_pk, rl_y0-rl_pk, zt-rl_seat]) cube([rl_xc-rl_x0+2*rl_pk, rl_y1-rl_y0+2*rl_pk, rl_seat+1]);
// Gravuren (0.6 tief): Winkelmarken an den Schienen, 5V / AUDIO an den Austritten (Hinterflaeche), XP / XD auf dem Kupplungsdeckel
module txt(t, sz=4, h="center") text(t, size=sz, halign=h, valign="center", font="Liberation Sans:style=Bold");
// v8.0 (Eigner): Winkelmarken 40 / 50 / 65 und AUDIO entfallen, nur XP / XD (engr_pod, an der KFV-Kapsel) bleiben
// v7.9 Binderbuegel in der Bucht (Kabelbinder 2.5): zwei Rippen quer zum Kabel, vom Bett (z skirt_z) bis zur Decke, an Vorder- bzw. Seitenwand angesetzt, mit einem Steg dazwischen;
// der Binder umfasst den Steg und das Kabel (unter dem Steg durch die Oeffnung zwischen den Rippen). Netzteil: Kabel in x bei y 33, z 3.5; Netzwerk: Kabel in y bei x -101.5, z etwa 5.2, Rippen bis x -104 (cable_check.py TIE_POSTS)
module tb_clip() intersection() { children(); px(-bx, bx) polygon([[front_y(skirt_z), skirt_z], [y_r, skirt_z], [y_r, z_ceil+0.01], [front_y(z_ceil+0.01), z_ceil+0.01]]); }
module tie_staples() tb_clip() {
  if (uc_mode=="base") { for (x=[94.5, 99]) translate([x, 12, skirt_z]) cube([1.5, 30.1-12, z_ceil-skirt_z+0.01]);
    translate([95.9, 28.5, 6.5]) cube([3.2, 1.6, 2.0]); }
  if (net_cable) { for (y=[34, 38.5]) translate([-bx+fp_wall-0.5, y, skirt_z]) cube([-104+bx-fp_wall+0.5, 1.5, z_ceil-skirt_z+0.01]);
    translate([-105.6, 35.4, 6.6]) cube([1.6, 3.2, 2.0]); }
}
// v8.0 Binderbloecke in der Bucht (Kabelbinder 2.5 x 100): Block unter der Decke ueber dem Kabel, Tunnel 3.2 x 1.6 quer zum Kabel (in y);
// der Binder geht durch den Tunnel, vor und hinter dem Kabel nach unten und unter ihm durch (Bucht unten offen). Audio (y 38.6, z 9.5, Ø6) und Platinenkabel (y 40.5, z 8, Ø5), je 0.5 ueber dem Kabel.
// Platinenkabel: hinter dem Kabel bleiben bis zur vorderen Rippe (y 44.2) nur 1.2, deshalb ein Schlitz 3.6 breit in der Rippe (tie_relief).
tbk = [[47, 55, 35.6, 41.6, 13.0, 14.6], [-55.6, -47.6, 38.0, 43.0, 11.0, 13.0]];   // x0, x1, y0, y1, Unterkante, Tunnel unten (Tunnel 1.6 hoch)
module tie_blocks() for (b=tbk) difference() {
  translate([b[0], b[2], b[4]]) cube([b[1]-b[0], b[3]-b[2], z_ceil-b[4]+0.01]);
  translate([(b[0]+b[1])/2-1.6, b[2]-1, b[5]]) cube([3.2, b[3]-b[2]+2, 1.6]);
}
// v9 round 14 (owner photo of the printed plate): the relief slot is cut behind BOTH blocks (3.6 wide, centred on the block); before only behind the left one (x -55.6..-47.6, x -53.4..-49.8), the block x 47..55 had no passage through the rib and the tie could hardly be threaded
module tie_relief() for (b=tbk) translate([(b[0]+b[1])/2-1.8, y_cov-0.1, z_fl-0.01]) cube([3.6, row_y[0]-y_cov+0.15, z_ceil-z_fl+0.02]);
// v8.0 Platte als Druckteil (ohne KFV-Kapsel ueber zt und hinter y_r) und die Baugruppe Platte + Kapsel (fuer Pruefungen, Ansichten, Masse)
module plate_part() union() { skirts(); plate_body(); tie_staples(); tie_blocks(); }
module plate_solid() union() { plate_part(); kfv_box_solid(); }
// ---- v8.0 KFV-Kapsel `kfv_box` (eigenes Druckteil, Rueckseite auf dem Bett), mit 2K-Epoxid auf und an die Platte geklebt ----
// Teil = Kapsel ausserhalb der Plattenhuelle (y > y_r oder z > zt): L-Form aus Dach ueber der Platte (y 172..187, z 19..31) und Kasten hinter der Platte (y 187..220.9, z 2.5..31).
// Lage: Fuehrungsrippen 1.6 innen an beiden Seitenwaenden (x +-39.7..41.3, z 13.5..20.5, ganze Laenge) greifen unten 5.5 tief mit 0.2 Spiel in die Oeffnung der Platte (x +-41.5, y 179.4..187)
// und legen x fest; z: Dach liegt auf der Plattenoberseite; y: die Seitenwaende des Kastens stossen hinten an die Plattenwand (y 187). Klebeflaechen siehe README v8.0.
kb_gap = 0.2; kb_tg = 1.6; kb_tz = [13.5, zt+1.5];
pod_y_open = row_y[2]+pk_d+rib_t+1;   // Vorderkante des Kapselinnenraums (y 179.4)
module plate_env() translate([-200, -100, zb-50]) cube([400, y_r+100, zt-zb+50]);   // Huelle der Platte: y <= y_r, z <= zt
module kfv_ribs() for (s=[-1,1]) mirror([s>0?0:1,0,0]) {
  translate([pod_x-3-kb_gap-kb_tg, pod_y_open+kb_gap, kb_tz[0]]) cube([kb_tg, y_rp-pod_wall-pod_y_open-kb_gap+0.01, kb_tz[1]-kb_tz[0]]);
  translate([pod_x-3-kb_gap-0.01, pod_y_open+kb_gap, zt]) cube([kb_gap+0.02, y_rp-pod_wall-pod_y_open-kb_gap+0.01, kb_tz[1]-zt]);   // Steg zur Seitenwand ueber der Platte
  translate([pod_x-3-kb_gap-0.01, y_r, kb_tz[0]]) cube([kb_gap+0.02, y_rp-pod_wall-y_r+0.01, zt-kb_tz[0]+0.01]);                      // und im Kasten hinter der Platte
}
module kfv_chamfer() px(-(pod_x-3)-0.01, pod_x-3+0.01) polygon([[pod_y_open-0.01, zt+0.5], [pod_y_open-0.01, pod_zt-2.5+0.01], [pod_yi, pod_zt-2.5+0.01]]);   // 45 Grad: Decke des Innenraums vorn druckt ohne Stuetzen, endet an der Mutterzone (y 188.4)
// ---- v8.1 KFV-Kapsel geschraubt (statt geklebt): 2 x M3 x 12 von oben, Kapsel abnehmbar fuer Service der KFV 60 und des Platinenkabels ----
// Je Seite (x +-35.5, y 182.7): ein Pfosten in der Plattenoeffnung (x 31.5..39.5, y 179.0..186.4, z 12.5..19, an der Frontwand der Oeffnung, 0.2 neben der Fuehrungsrippe der Kapsel, ueber dem Platinenkabel z <= 10)
// mit Messing-Einsatz M3 x 4 (Loch 4.1 x 4.5 von oben) und ein Pad unter der 45-Grad-Fase der Kapsel (Auflage z 19 auf dem Pfosten; v9.1: voller Block mit Zwickel, siehe scr_pad()).
// Die Schraube geht von der Dachoberseite (Senkung 6.2 x 3.2) durch Dach und Pad in den Einsatz (Spitze z 16, 3 mm Eingriff im 4-mm-Einsatz).
scr_x = 35.5; scr_y = 182.7;
scr_px = [31.5, 39.5]; scr_py = [179.0, 186.4]; scr_pz = 12.5;
scr_ins_h = ins_len3 + 0.5;
scr_cb_d = 6.2; scr_cb_h = 3.2;
eng_d = 0.8;                                                   // Gravurtiefe XP / XD (v8.1: 0.6 + 0.2 Schleifzugabe)

// ---- v8.2 Kapselboden (Eigner 2026-11-23): der Deckel (foot_cover) laeuft unter die KFV-Kapsel und schliesst sie unten; 2 x M3 x 6 Senkkopf von unten in Messing-Einsaetze in zwei Bossen der Kapsel ----
// Boden z 2.5..4.7 (wie der Deckel), in der Platte x +-41.3 (0.2 Spiel zur Oeffnung), unter den Kapselwaenden (y > 187.2) x +-44.4 (0.1 hinter der Aussenflaeche), hinten bis y 218.2 (0.2 vor der Rueckwand der Kapsel);
// die Kapselseitenwaende sind unten um 2.2 zurueckgesetzt (stehen auf dem Boden), die Rueckwand bleibt voll (unter den KFV-Loechern bleiben 2.95). Mutterntaschen Ø28 x 5.2 im Boden hinten (Mutter M18, SW 24, Unterkante z 2.5)
fl_x = pod_x - 3 - kb_gap; fl_xw = pod_x - 0.1; fl_y0 = pod_y0 - 0.2; fl_ys = y_r + 0.2; fl_y1 = y_rp - pod_wall - 0.2;
fl_ny0 = y_rp - pod_wall - 3.2;   // v8.2b: Mutterntasche nur auf der y-Laenge der Mutter (215.4..218.4) plus 0.2 Luft vorn: keine Schlitze neben der Mutter
fl_gx0 = -(pod_x + 0.8); fl_gy0 = pod_gate_y - 3.4; fl_gy1 = pod_gate_y + 3.4;   // Boden unter dem Kabeltor der linken Wand (Tor x -45.5..-41.3, y +-3.6): Lasche x -45.3..-41.3, y +-3.4
fl_sx = 38; fl_sy = 195;                                                  // Schraubenachsen x +-38, y 195 (vor der Mutterzone, ausserhalb Ø28 um x +-20 und des Schluesselkopfs an der Mutter y 213..218)
fl_bx0 = 34.3; fl_bz = 11.5; fl_ins_h = ins_len3 + 0.6;                   // Boss x 34.3..41.6 (Mutterzone endet bei x 33.8), z 4.7..11.5, Einsatzloch Ø4.1 von unten z 4.6..9.2
fl_bpoly = [[fl_bx0, 191], [pod_x-2.9, 191], [pod_x-2.9, 198+(pod_x-2.9-fl_bx0)], [fl_bx0, 198]];   // Grundriss: Hinterkante 45 Grad (druckt mit der Rueckseite auf dem Bett ohne Stuetzen)
module scr_posts() for (s=[-1,1]) mirror([s>0?0:1,0,0]) translate([scr_px[0], scr_py[0], scr_pz]) cube([scr_px[1]-scr_px[0], scr_py[1]-scr_py[0], zt-scr_pz]);
module scr_post_holes() for (s=[-1,1]) translate([s*scr_x, scr_y, zt-scr_ins_h]) cylinder(d=ins_d3, h=scr_ins_h+0.1, $fn=20);
// v9.1 (Probedruck kfv_coupon: Spaghetti unter der Fase): das alte Dreieckspad begann in der Drucklage (Rueckseite unten, Aufbau in -y) bei y 186.4 als freie Linie (x 31.5..39.5, z = zt).
// Jetzt Pad und Zwickel in einem Stueck, je Seite ein Prisma von zt bis unter die Kapseldecke mit dem Grundriss x 31.5..41.5 (bis zur Seitenwand), y ab 179.4, hinten begrenzt
// durch die 45-Grad-Linie x = scr_px[0] + (y - scr_gy0): (1) Pad ueber dem ganzen Pfosten (bis y 185.9 volle Breite, nur das Eckdreieck x 31.5..32, y 185.9..186.4 fehlt, 0.125 mm2 Auflage),
// das Loch ist ueber die ganze Hoehe umschlossen (Wand -x 2.3, +x 4.3, vorn das volle Dach, hinten 2.0 plus Zwickel); (2) Zwickel hinter dem Pfosten bis y 195.9, in Rippe und Seitenwand (x 41.5) verankert.
// In der Drucklage waechst er aus der Seitenwand mit genau 45 Grad nach -x und traegt die erste Pad-Schicht; die Unterseite z = zt steht senkrecht, keine zwei Ueberhangflaechen
// treffen sich an einer konvexen Kante. scr_gy0 = 185.9 (0.5 vor dem Pfostenende): Abstand zur Mutterzone (Ø28 um x 20, z 14.5, ab y 188.4) 0.71 an der Ecke x 34.0, y 188.4, z 19.
scr_gy0 = scr_py[1] - 0.5;                                     // Beginn der 45-Grad-Linie an der Innenkante x 31.5
scr_gy1 = scr_gy0 + (pod_x - 3 + 0.01) - scr_px[0];             // Zwickel endet an der Seitenwand bei y 195.9
module scr_pad() for (s=[-1,1]) mirror([s>0?0:1,0,0]) translate([0,0,zt]) linear_extrude(pod_zt-2.5-zt+0.01)
  polygon([[scr_px[0], pod_y_open-0.01], [scr_px[0], scr_gy0], [pod_x-3+0.01, scr_gy1], [pod_x-3+0.01, pod_y_open-0.01]]);   // oberhalb der Fase ohnehin voll
// v9.1: Loch und Senkung als Tropfen mit der Spitze nach -y (in der Drucklage oben): die Decke der waagerechten Bohrungen waechst mit 45 Grad statt als Sehne (0.7 je Schicht)
module scr_drop(d, fn) hull() { circle(d=d, $fn=fn); translate([0, -d/2*sqrt(2)]) square(0.01, center=true); }
module scr_box_holes() for (s=[-1,1]) translate([s*scr_x, scr_y, zt-0.5]) { linear_extrude(pod_zt-zt+1) scr_drop(m3_d, 20); translate([0,0,pod_zt-scr_cb_h-zt+0.5]) linear_extrude(scr_cb_h+1) scr_drop(scr_cb_d, 24); }
module fl_plan() union() {
  translate([-fl_x, fl_y0-0.01]) square([2*fl_x, fl_ys+0.1-fl_y0]);
  intersection() { translate([-fl_xw, fl_ys]) square([2*fl_xw, fl_y1-fl_ys]); rrect(-pod_x+0.1, pod_x-0.1, pod_y0, y_rp, 3.9); }
  translate([fl_gx0, fl_gy0]) square([-fl_gx0-fl_x+0.01, fl_gy1-fl_gy0]);   // Lasche unter dem Kabeltor (schliesst die Kapsel dort von unten)
}
module fl_slot() translate([-(fl_x+0.2), row_y[2]+pk_d-0.1, zb-1]) cube([2*(fl_x+0.2), pod_y_open+0.05-(row_y[2]+pk_d-0.1), z_fl-zb+1]);   // Durchlass des Bodens unter der Vorderwand der Oeffnung (y 177.1..179.45, z bis 4.7)
module fl_recess() translate([-200, y_r, zb-1]) cube([400, y_rp-pod_wall-y_r, z_fl-zb+1]);   // Kapselseitenwaende unten 2.2 zurueck (stehen auf dem Boden)
module fl_bosses() for (s=[-1,1]) mirror([s>0?0:1,0,0]) translate([0,0,z_fl]) linear_extrude(fl_bz-z_fl) polygon(fl_bpoly);
module fl_boss_holes() for (s=[-1,1]) translate([s*fl_sx, fl_sy, z_fl-0.1]) cylinder(d=ins_d3, h=fl_ins_h+0.1, $fn=20);
module fl_nut_cuts() for (s=[-1,1]) translate([s*kfv_x, fl_ny0, kfv_z]) rotate([-90,0,0]) cylinder(d=kfv_clear, h=fl_y1-fl_ny0+1, $fn=48);
module kfv_box_solid() difference() {
  union() { difference() { pod_outer(); plate_env(); pod_cavity(); fl_recess(); } kfv_ribs(); kfv_chamfer(); scr_pad(); fl_bosses(); }
  kfv_cuts(); engr_pod(); scr_box_holes(); fl_boss_holes();
}
module plate_body() union() { difference() {
  union() {
    difference() { fp_outer(); fp_cavity(); }
    difference() { steel_frame(); pockets(); }
    crush_ribs(); difference() { xs_frame(); xs_pocket(); } xs_ribs();
    rail_bosses(); for (p=cov_scr) boss_at(p);
    intersection() { pod_outer(); plate_env(); }   // v8.0: Kapsel ueber zt / hinter y_r ist das Teil kfv_box
    cheeks();
  }
  rail_pockets(); rail_holes(); cover_holes_fp(); rear_exit(); front_notch(); tie_relief(); difference() { pockets(); crush_ribs(); } difference() { xs_pocket(); xs_ribs(); } pod_cavity(); kfv_cuts(); pod_gate(); fl_slot();   // v8.2: fl_slot (Boden unter der Oeffnung); v7.3: Taschen auch aus der Kapselwand (Reihe 3 reichte in die Kapsel), Quetschrippen bleiben
  translate([-200, -100, zb-50]) cube([400, 400, 50]);   // nichts unter zb
}
  difference() { scr_posts(); scr_post_holes(); }   // v8.1: Schraubpfosten der KFV-Kapsel (nach dem Ausschnitt der Oeffnung, Einsatzloecher von oben)
}
// Schuerze vorn und an den Seiten der Frontbucht bis z 0.8: die Kabel tauchen in der unten offenen Bucht bis z 1.4 ab und bleiben von der Seite verdeckt
skirt_z = 0.8;
// v9.1 (Probedruck cheek_coupon / Platte 1): die Schuerze lief ueber die Kabelkerben (front_notch) und hing dort als 1.7 x 2.5 mm Streifen frei in der Luft (bis 49 mm Spannweite, Steg verbogen);
// jetzt wird sie in den Kerben ausgespart (die Kerbe ist ohnehin offen, die Kabel treten dort aus), an den Kerbenwaenden steht sie auf der Vorderwand.
// v9 Runde 9: nur noch die Mittelkerbe ws_x (front_notch); der Ausschnitt bleibt dort noetig (Streifen ueber ws_x waere 49.4 frei gespannt).
module skirts() difference() {
  intersection() {
    translate([0,0,skirt_z]) linear_extrude(zb-skirt_z+0.01, convexity=6) difference() { plan2d(0); plan2d(fp_wall); translate([-bx-1, foot_xy[0][1]-foot_d]) square([2*bx+2, 400]); }
    px(-bx, bx) polygon([[front_y(skirt_z)-0.01, skirt_z], [y_r, skirt_z], [y_r, zb+0.02], [front_y(zb+0.02), zb+0.02]]);
  }
  translate([0,0,-(zb-skirt_z)-0.1]) front_notch();   // Kerbe ab z zb-1 nach unten verlaengert: deckt die Schuerze z 0.8..2.5 ganz ab
}
// Deckel unten: Stahltaschen und Zonen ab y_cov / y_covz, Fuesse, Senkschrauben
module cover_plan87() union() { difference() {
  intersection() { plan2d(fp_wall+0.2); translate([-bx, y_cov]) square([2*bx, y_r]); }
  translate([zoneR[0]-0.2, 0]) square([50, y_covz]);
  translate([-bx-1, 0]) square([zoneL[1]+0.2+bx+1, y_covz]);
  translate([-pod_x-0.2, pod_y0-0.2]) square([2*pod_x+0.4, 100]);   // v7.3: Kapselboden (y ab 172) ist Teil der Platte, der Deckel endet davor (v8.2: dort setzt fl_plan an)
}  fl_plan(); }
// v9.2 (Eigner 2026-11-29, nach dem Druck der Fussplatte): der Deckel ist die "Bodenplatte" auf dem Tisch. Er reicht ueber die ganze Flaeche bis zur Vorderwand (Vorderkante folgt der Schraege der Wand, 0.2 Spiel),
// ohne Seitenzonen (y_covz entfaellt). Runde 11: der Deckel ist zu und unten ganz flach; nach aussen offen nur Schrauben und Senkungen. Die Kabel liegen in der Bucht auf dem Deckel (cable_v9.py);
// wo ein Weg tiefer liegt (Netzteil und Netzwerk bei 40 Grad), hat die Oberseite eine Rinne ohne Durchbruch (cov9_groove, Boden >= 0.8 ueber der Unterseite, 45-Grad-Flanken).
// Schlitze nur um die Binderrippen der Platte (Rippen von z 0.8 bis zur Decke), je Rippe 0.2 Spiel ringsum; dazwischen bleibt der Deckel stehen.
cov9_rib_c = 0.2;
cov9_tabs = [[rex_l[0] + 0.2, rex_l[1] - 0.2], [rex_x[0] + 0.2, rex_x[1] - 0.2]];   // Runde 11: Laschen hinten in den Austritten der Platte (x -91.0..-81.4 und 105.2..116.8), von der Deckelkante y 184.3 bis zur Aussenflaeche y_r 187; Deckel bleibt z 2.5..4.7
cov9_ribs = [[94.5 - cov9_rib_c, 96 + cov9_rib_c, 12, 30.1 + cov9_rib_c], [99 - cov9_rib_c, 100.5 + cov9_rib_c, 12, 30.1 + cov9_rib_c],   // rechts: Rippen x 94.5..96 / 99..100.5, y bis 30.1 (tie_staples)
             [-bx-1, -104 + cov9_rib_c, 34 - cov9_rib_c, 35.5 + cov9_rib_c], [-bx-1, -104 + cov9_rib_c, 38.5 - cov9_rib_c, 40 + cov9_rib_c]];   // links: Rippen y 34..35.5 / 38.5..40, x bis -104
// Fuesse v9 (Eigner 2026-11-29, Runde 12): 4 grosse Gummifuesse Ø12 x 4.25 in den Ecken, je in einer Mulde Ø12.5 x 1.5 (Ueberstand 2.75); (Mitte x, y, Muldendurchmesser)
// vorn y 24.1, x +-108.75 (1.8 Wand zum Rippenschlitz x 100.7, 1.8 zur Seitenkante x 116.8); hinten y 176.3, x +-102 (Wand zur Hinterkante 1.75, zur Senkung x -112 / y 181 2.35)
cov9_foot_rec_d = 12.5;
cov9_feet = [[-108.75, 24.1, cov9_foot_rec_d], [108.75, 24.1, cov9_foot_rec_d], [-102, 176.3, cov9_foot_rec_d], [102, 176.3, cov9_foot_rec_d]];
// 5 kleine Klebepuffer Ø8 x etwa 2.75 auf der ebenen Unterseite (keine Mulde), nur eine Markierung Ø8.6 x 0.2 tief: mittlere Reihe y 62, x +-106 (wo die Mittelfuesse waren), 3 unter dem Stahl auf der Mitte der Stahltasche 2 (y 114.2, x -70 / 0 / 70, weit weg von Schrauben und Senkungen)
cov9_mark_d = 8.6; cov9_mark_h = 0.2;
cov9_marks = [[-106, 62], [106, 62], [-70, 114.2], [0, 114.2], [70, 114.2]];
module cov9_groove_pt(c) translate([c[0], c[1], c[2]]) cylinder(r1=c[3], r2=c[3] + z_fl + 0.01 - c[2], h=z_fl + 0.01 - c[2], $fn=24);   // Kegelstumpf: Boden halbe Breite c[3], Flanken 45 Grad bis ueber die Oberseite
module cov9_grooves() for (run=cov9_groove) if (len(run) == 1) cov9_groove_pt(run[0]); else for (i=[0:len(run)-2]) hull() for (j=[i, i+1]) cov9_groove_pt(run[j]);
module cover_plan9() union() { difference() {
  plan2d(fp_wall+0.2);
  translate([-pod_x-0.2, pod_y0-0.2]) square([2*pod_x+0.4, 100]);
  for (r=cov9_ribs) translate([r[0], r[2]]) square([r[1]-r[0], r[3]-r[2]]);
}  fl_plan();
  for (t=cov9_tabs) translate([t[0], y_r-fp_wall-1]) square([t[1]-t[0], fp_wall+1]);   // y 183.5 (0.8 in den Deckel) bis y_r
  for (s=[-1,1]) translate([s > 0 ? fl_x - 0.01 : -pod_x-0.2, pod_y0-0.2]) square([pod_x+0.2-fl_x+0.01, row_y[2]+pk_d-0.2-(pod_y0-0.2)]);   // Runde 11: Streifen x +-41.3..44.7, y 171.8..177.0 unter den Stahlenden (bis main offen, die Platte steht dort erst ab y 177.2)
}
module cover_wedge() px(-bx, bx) polygon([[y_in(zb-0.01)+0.2, zb-0.01], [y_rp+1, zb-0.01], [y_rp+1, z_fl+0.01], [y_in(z_fl+0.01)+0.2, z_fl+0.01]]);   // Vorderkante parallel zur Innenflaeche der Vorderwand
module cover_plan() if (layout=="v9") cover_plan9(); else cover_plan87();
cover_feet = layout=="v9" ? cov9_feet : foot_xy;
module cover_solid() difference() {
  intersection() { translate([0,0,zb]) linear_extrude(fc_t) cover_plan(); if (layout=="v9") cover_wedge(); }
  for (p=cover_feet) translate([p[0], p[1], zb-0.01]) cylinder(d=len(p) > 2 ? p[2] : foot_rec_d, h=foot_rec+0.01, $fn=48);
  if (layout=="v9") for (p=cov9_marks) translate([p[0], p[1], zb-0.01]) cylinder(d=cov9_mark_d, h=cov9_mark_h+0.01, $fn=48);   // Runde 12: Markierung der kleinen Puffer, eine Schicht tief
  if (layout=="v9") cov9_grooves();   // Runde 11: Rinnen in der Oberseite (cable_v9.py cover_grooves), kein Durchbruch
  for (p=cov_scr) translate([p[0], p[1], zb-0.01]) { cylinder(d=m3_d, h=fc_t+0.1, $fn=20); cylinder(d1=csk_d, d2=m3_d, h=csk_h, $fn=20); }
  if (layout!="v9") for (s=[-1,1], y=rail_ins_y) translate([s*rl_ins_x, y, zb-0.01]) cylinder(d=6.4, h=fc_t+0.1, $fn=24);   // Zugang Schienenschrauben (v8.2b: 6.4 statt 6.6, der Kreis beruehrte die Deckelkante y 184.3 genau in einem Punkt: 2 nicht-mannigfaltige Kanten im STL, jetzt 0.1 Wand); v9: entfaellt, die Schienen sind vor dem Deckel angeschraubt
  for (s=[-1,1]) translate([s*fl_sx, fl_sy, zb-0.01]) { cylinder(d=m3_d, h=fc_t+0.1, $fn=20); cylinder(d1=csk_d, d2=m3_d, h=csk_h, $fn=20); }   // v8.2: Schrauben der Kapsel
  fl_nut_cuts();   // v8.2: Mutterntaschen
}
// ---- Strebe v5.1: Vollplatte 90 breit bis zum Fussrund r 3 (liegt auf der Huellenoberseite), Randflossen in den Schienenschlitzen ----
module strut_solid(a=alpha) difference() {
  union() {
    px(-st_t/2, st_t/2) hull() { translate([st_hy(a), st_hz(a)]) circle(r=st_rh); translate([st_fy(a), zl_foot]) circle(r=foot_pin_r); }
    for (s=[-1,1]) st_fin(s, a);   // Flossen x = +-45 .. +-52
  }
  translate([0,st_hy(a),st_hz(a)]) xcyl(-st_t/2-1, st_t/2+1, 4.4, 4.4);
}
module st_fin(s, a=alpha) px(s>0?st_t/2-0.01:-(rl_x1-0.3), s>0?rl_x1-0.3:-(st_t/2-0.01)) hk_pose(a) translate([-hk_t/2, fin_s0]) square([hk_t, fin_s1-fin_s0]);
// Halter (strut_bracket): Platte auf der Gehaeuserueckseite, 2 Ohren, Rippen; 4 x M3 in Einsaetze (Bossen innen)
br_u = [104, 119]; br_w = 52; br_t = 3.5; br_x = 35; br_us = [108, 116];
// v9 Runde 13 (Eigner druckt den Halter neu): die Linsenkoepfe sassen auf der Rippe x +-35 (Auflage d 42.8, Kopf bis 44.45) und ragten in die Strebe (ab d 43.2).
// Jetzt: Rippe x +-35 weg, Senkung Ø6.5 je Loch bis auf die Halterplatte (schneidet auch die Querrippen u 104..106 / 117..119), Schraube M3 x 8 Linsenkopf ISO 7380
// (Kopf Ø5.7 x 1.65): Auflage d 39.8, Kopf bis d 41.45 (1.75 zur Strebe), Spitze d 31.8; Einsatz M3 x 4 von aussen buendig eingepresst (d 32.3..36.3, so beim Eigner): 4 Gewinde, 2.3 zur Platine (d 29.5)
br_cb_d = 6.5; br_scr = [5.7, 1.65, 8];   // Senkung; Linsenkopf ISO 7380 M3: Kopf Ø, Kopfhoehe, Laenge
module br_heads(dd=0) for (x=[-br_x, br_x], u=br_us) translate([x, u, -(hd + br_t + br_scr[1] + dd)]) cylinder(d=br_scr[0], h=br_scr[1], $fn=36);   // Koepfe in der Einbaulage (D), dd: weiter nach hinten
module br_shanks(len=br_scr[2]) for (x=[-br_x, br_x], u=br_us) translate([x, u, -(hd + br_t)]) cylinder(d=3, h=len, $fn=20);
module br_screws() for (x=[-br_x, br_x], u=br_us) children([0]);
module bracket_solid() difference() {
  union() {
    translate([-br_w, br_u[0], -(hd+br_t)]) cube([2*br_w, br_u[1]-br_u[0], br_t]);
    for (s=[-1,1]) px(s>0?st_t/2+0.5:-(st_t/2+0.5+ear_t), s>0?st_t/2+0.5+ear_t:-(st_t/2+0.5)) hull() {
      translate([st_uh,-st_dh]) circle(r=5);
      translate([st_uh-5,-(hd+br_t-0.5)]) square([10,0.01]);
    }
    translate([-1, br_u[0], -(hd+br_t+3)]) cube([2, br_u[1]-br_u[0], 3.01]);
    for (x=layout=="v9" ? [-br_w+2, br_w-2] : [-br_w+2, -br_x, br_x, br_w-2]) translate([x-1, br_u[0], -(hd+br_t+3)]) cube([2, br_u[1]-br_u[0], 3.01]);   // v9 Runde 13: Rippen x +-35 unter den Schrauben entfallen
    for (u=[br_u[0]+1, br_u[1]-1]) translate([-br_w, u-1, -(hd+br_t+3)]) cube([2*br_w, 2, 3.01]);
  }
  for (x=[-br_x, br_x], u=br_us) translate([x, u, -(hd+br_t+4)]) cylinder(d=m3_d, h=br_t+6, $fn=20);
  if (layout=="v9") for (x=[-br_x, br_x], u=br_us) translate([x, u, -(hd+br_t+3.5)]) cylinder(d=br_cb_d, h=3.5, $fn=36);   // Runde 13: Senkung bis auf die Halterplatte (Kopf auf d hd + br_t)
  if (layout=="v9") for (x=[-br_x, br_x], u=[br_u[0]+1, br_u[1]-1]) translate([x - br_cb_d/2 - 0.6, u - 1.01, -(hd+br_t+3.5)]) cube([br_cb_d + 1.2, 2.02, 3.5]);   // Querrippen enden 0.6 vor der Senkung (keine Reststege <= 0.75; Loecher und Auflage wie gedruckt)
  translate([0,st_uh,-st_dh]) xcyl(-(st_t/2+0.5+ear_t+1), st_t/2+0.5+ear_t+1, 4.4, 4.4);
  translate([st_t/2+0.5+ear_t-3.6, st_uh, -st_dh]) rotate([0,90,0]) cylinder(d=7.4/cos(30), h=4, $fn=6);
}
// v9.2 (Eigner 2026-11-29, Platine bis d 29.5): in v9 steht der Boss nur 2.7 vor (Ende d 31.1, 1.6 Luft zur Platine), der Einsatz sitzt 4 tief ab Bossende (d 31.1..35.1, Rest der Wand 1.2); Schraube M3 x 8 ISO 7380 (Halter, wie in der Stueckliste)
bo_h = layout=="v9" ? 2.7 : 4.0;
module bracket_bosses() for (x=[-br_x, br_x], u=br_us) translate([x, u, -(hd-wall+0.01)]) cylinder(d=8, h=bo_h+0.01, $fn=24);
module bracket_holes() for (x=[-br_x, br_x], u=br_us) { translate([x, u, -(hd-wall+(4-bo_h))]) cylinder(d=ins_d3, h=4.01, $fn=20); translate([x, u, -(hd+1)]) cylinder(d=m3_d, h=4, $fn=20); }
// =====================================================================
// Modelle fuer die Ansicht
// =====================================================================
col_disp = xray ? [0.17,0.17,0.18,0.26] : [0.17,0.17,0.18]; col_glass = [0.02,0.025,0.04]; col_base = xray ? [0.52,0.53,0.56,0.26] : [0.52,0.53,0.56]; col_orange = [0.95,0.5,0.1];
function PT(x,u,d,a=alpha) = [x, Yd(u,d,a), Zd(u,d,a)];
function toD(p,a=alpha) = [p[0], u_p + p[1]*cos(a) + (p[2]-zp)*sin(a), d_p + p[1]*sin(a) - (p[2]-zp)*cos(a)];   // v7.9: T -> D (Kabeltabellen in Ansichten des D-Systems)
module display_model() {
  gd = layout=="v9" ? v9_gd : 0;   // v9: Glasfront bei d -1.0 (Einbaulage, Rueckwand auf den Abstandshaltern), sonst d 0
  translate([0, 0, -gd]) {
    if (layout=="v9") color(col_glass) translate([0, 0, -glass_t]) linear_extrude(glass_t) glr2d();   // v9: Glasecken R2 (Zeichnung), Lage v9_gx in der Huelle (Runde 8)
    else color(col_glass) translate([xg-glass_w/2, 0, -glass_t]) cube([glass_w, glass_h, glass_t]);
    color([0.05,0.09,0.16]) translate([xg+(layout=="v9" ? v9_gx : 0)-217.18/2, (glass_h-135.96)/2, -glass_t-0.05]) cube([217.18, 135.96, 0.06]);
  }
  md = layout=="v9" ? v9_metal_d : mod_t;   // v9: Blech (D) bei d 7.0 (8.0 hinter der Glasfront), mod_t 10.8 gilt dort nicht
  color([0.25,0.25,0.28]) translate([-plate_w/2, plate_y0, -md]) cube([plate_w, plate_h, md-gd-glass_t]);
  color([0.75,0.75,0.8]) translate([-plate_w/2, plate_y0, -md-0.01]) cube([plate_w, plate_h, 0.4]);
  if (layout=="v9") disp_back_v9();   // v9: Pad, Rippen, Einpressmuttern (gemessen)
}
module pi_xf() multmatrix([[-1,0,0,pi_x1],[0,1,0,pi_u0],[0,0,-1,-pi_d0],[0,0,0,1]]) children();
module hs_local() { translate([22,19,pi_pcb+3]) cube([14,14,8]); translate([38,21,pi_pcb+1]) cube([10,10,6]); translate([9,9,pi_pcb+1]) cube([10,10,6]); translate([52,38,pi_pcb+1]) cube([10,10,6]); }
module pi_model() pi_xf() {
  color([0.1,0.55,0.25]) cube([pi_l, pi_w, pi_pcb]);
  if (layout=="v9") pi_ports_v9(); else color([0.8,0.8,0.85]) { translate([64,2,pi_pcb]) cube([21,16,pi_h-pi_pcb-3]); translate([66,20,pi_pcb]) cube([19,15,pi_h-pi_pcb]); translate([66,37,pi_pcb]) cube([19,15,pi_h-pi_pcb]); }
  color([0.5,0.5,0.5]) translate([22,19,pi_pcb]) cube([14,14,3]);
  color([0.1,0.1,0.1]) translate([7,50.5,pi_pcb]) cube([51,5,8.5]);
  color([0.8,0.8,0.85]) { translate([11.2-4.5,-1,pi_pcb]) cube([9,8,3.2]); translate([26-3.5,-1,pi_pcb]) cube([7,7,3]); translate([39.5-3.5,-1,pi_pcb]) cube([7,7,3]); }
  color([0.15,0.15,0.6]) translate([53.5,3,pi_pcb+3]) rotate([90,0,0]) cylinder(d=6.5,h=6);
  color([0.7,0.72,0.78]) hs_local();   // v6.1 Starterkit-Kuehlkoerper: CPU 14 x 14 x 8 auf dem SoC (Oberkante d 28.4), RAM, PMIC, USB-Controller 10 x 10 x 6 (Lage geschaetzt, Oberkante d 24.4)
}
// ---- v6.1 die Schnittstellenplatine (< 20 x 20) steckt direkt auf dem Pi-GPIO: Keep-out (D: x, u, d) ----
hdr_x = [pi_x1-58, pi_x1-7]; hdr_u = [pi_u0+50.5, pi_u0+55.5]; hdr_top = pi_d0 + pi_pcb + 8.5;   // Leiste x -15.5..35.5, u 96..101, Oberkante d 25.9
kb_x0 = 0; kb_w = 20; kb_u0 = 88.5; kb_h = 7.0;   // Platine x 0..20 (auf der Leiste frei waehlbar), u 88.5..108.5, 7 hoch ueber der Leistenoberkante (Wand 7.9)
module kbox(x0,x1,u0,u1,h=kb_h) translate([x0, u0, -(hdr_top+h)]) cube([x1-x0, u1-u0, h]);
// v9 Runde 9: die echte Platine des Eigners (enclosure_v9.scad kb9_*); kb_over ist dort die Pruefhuelle (+1.5 rundum), kb_conn JST-Stecker und Aderpaar-Stecker
module kb_board() if (layout=="v9") kb9_board(); else kbox(kb_x0, kb_x0+kb_w, kb_u0, kb_u0+kb_w);
module kb_over() if (layout=="v9") kb9_over(); else { kbox(kb_x0, kb_x0+kb_w, 79, kb_u0); kbox(kb_x0, kb_x0+kb_w, kb_u0+kb_w, 121); kbox(-21.5, kb_x0, kb_u0, kb_u0+kb_w); kbox(kb_x0+kb_w, 31, kb_u0, kb_u0+kb_w); }   // Ueberstand innen (bis CPU-Kuehlkoerper u 78.5), aussen (bis Fase), links (bis USB x -21.5), rechts (bis Halterbosse x 31)
module kb_conn() if (layout=="v9") kb9_conn(); else { kbox(-3.5, 6, 78.5, kb_u0); kbox(kb_x0+kb_w, kb_x0+kb_w+12, 93.5, 103.5); }   // 90-Grad-Stecker: Kabel zu XP/XD nach -u (10 x 10), Display-Strom nach +x (12 x 10)
module kb_model() { color([0.1,0.2,0.7,0.55]) kb_board(); color([0.4,0.7,0.95,0.2]) kb_over(); color([0.95,0.5,0.1,0.55]) kb_conn(); }
module standoffs_model() color([0.85,0.7,0.2]) for (x=pi_hx, u=pi_hu) translate([x,u,-pi_d0]) cylinder(d=5, h=layout=="v9" ? v9_pi_so : standoff, $fn=6);   // v9: Pi-Bolzen 4 (ANNAHME)
module ribbon_model() color([1,0.5,0,0.6]) translate([pi_x1+1, dsi_u-5, -(mod_t+3)]) cube([dsi_x-pi_x1+3, 10, 0.6]);
// ---- v7 Kabelmodell. Gehaeuseteile im D-System, Weg im Sockel aus cable_paths.scad (je 2.5 Grad) ----
function cab_row(a=alpha) = cab_span_tab[max(0, min(len(cab_span_tab)-1, round((a-40)/2.5)))];
cab_tab_ok = abs(cab_row()[0] - alpha) < 0.01;
// v7.5: Weg des USB-C-Kabels je Bauform (Tabellen aus cable_check.py); uc_dir = -1 hat keinen Weg
function uc_row(a=alpha) = uc_dir < 0 && uc_mode != "wide" ? [] : uc_mode=="base" ? pw_row(a) : uc_mode=="side" ? cab_row(a)[1] : uc_mode=="plug90" ? uc_tab_p90[max(0, min(len(uc_tab_p90)-1, round((a-40)/2.5)))] : uc_tab_wide[max(0, min(len(uc_tab_wide)-1, round((a-40)/2.5)))];
// v9: der Pi liegt tiefer (pi_d0 11.0), die v8.7-USB-C-Tabelle gilt dort nicht (v9 hat eigene Wege, cable_v9.py)
for (i=[0:2]) assert(!cab_tab_ok || (layout=="v9" && i==0) || (i==0 ? len(uc_row())==0 : false) || norm((i==0 ? uc_row() : cab_row()[1+i])[0] - [cab_x[i], Yd(cab_u[i],cab_d[i]), Zd(cab_u[i],cab_d[i])]) < 0.05, str("cable_paths.scad passt nicht zum Austritt ", i, ": python3 cable_check.py"));
if (!cab_tab_ok) echo(str("WARNUNG: Kabeltabelle hat keinen Eintrag fuer alpha ", alpha, ", benutzt ", cab_row()[0]));
module uc_plug_model() { color([0.12,0.12,0.14]) bxd(uc_ad[0], uc_ad[1], uc_ad[2], uc_ad[3], uc_ad[4], uc_ad[5]); if (uc_mode != "plug90") color([0.2,0.2,0.24]) bxd(uc_psu[0], uc_psu[1], uc_psu[2], uc_psu[3], uc_psu[4], uc_psu[5]); }
au_t = [0, -sin(5), cos(5)];
function cab_D(i) = i==0 ? [[cab_x[0], cab_u[0], cab_d[0]]]
  : i==1 ? concat([for (k=[0:8]) let(f=90*k/8) [ug_x1+ug_plug_l, ug_u, ug_d] + 10.5*(sin(f)*[1,0,0] + (1-cos(f))*au_t)], [[cab_x[1], cab_u[1], hd]])
  : [[1.25, 76, 29.4], [1.25, 72, 30.5], [cab_x[2], 46, 31.0], [cab_x[2], cab_u[2]+3, 31.0], [cab_x[2], cab_u[2], 32.5], [cab_x[2], cab_u[2], hd]];   // Platine: 90-Grad-Stecker (kb_conn) nach -u
// v7.7 Netzwerkkabel (UniFi-Patchkabel Ø3): Weg im Tischsystem aus cable_paths.scad (nc_tab, cable_check.py); startet am Steckerende (x pi_x0-rj_l, u rj_u, d rj_d)
nc_dia = 3.0; col_nc = [0.7,0.3,0.9];
function nc_row(a=alpha) = nc_tab[max(0, min(len(nc_tab)-1, round((a-40)/2.5)))];
function pw_row(a=alpha) = pw_tab[max(0, min(len(pw_tab)-1, round((a-40)/2.5)))];   // v7.9 Netzteilkabel ab Steckerende (cable_check.py)
assert(!cab_tab_ok || norm(nc_row()[0] - [pi_x0-rj_l, Yd(rj_u,rj_d), Zd(rj_u,rj_d)]) < 0.05, "cable_paths.scad passt nicht zum Netzwerkkabel: python3 cable_check.py");
col_uc = [0.85,0.1,0.1]; col_au = [0.2,0.3,0.9]; col_st = [0.9,0.8,0.1];
cab_col = [col_uc, col_au, col_st];
function cab_T(i, a=alpha) = concat([for (p=cab_D(i)) PT(p[0],p[1],p[2],a)], i==0 ? uc_row(a) : cab_row(a)[1+i]);
module hk_model(a=alpha) {
  for (i=[0:2]) if (i > 0 || (show_uc_cable && len(uc_row(a)) > 0)) tube_c(cab_T(i,a), cab_col[i], cab_dia[i]);
  tube_c(brd_xp_pts, col_st, 4); tube_c(brd_xd_pts, col_st, 4);
  if (net_cable) tube_c(nc_row(a), col_nc, nc_dia);
}
module tube_c(P,c,dd=4) color(c) tube(P,dd);
col_steel = [0.25,0.45,0.9]; col_kb = [0.1,0.7,0.25];   // Metall blau, die Schnittstellenplatine gruen (Renders)
module weights_model() color(col_steel) { for (k=[0:bar_n-1]) translate([pk_x[0]+0.1, row_y[k]+pk_d-bar_w-0.1, z_fl+0.1]) cube([bar_l, bar_w, bar_t]);
  if (xs_on) translate([xs_px[0]+0.1, xs_py[1]-xs_l-0.1, z_fl+0.1]) cube([xs_w, xs_l, xs_t]); }   // v7.7: Zusatzstahl links (an Rueckwand und linke Wand geschoben, frei von den Rippen)
// KFV 60 in der Kapsel (Flansch aussen, Koerper Ø18 innen bis zur Mutterzone) und ANNAX-Stecker (Ø17 x 55, Kabel Ø8 nach hinten)
module kfv_model() for (s=[-1,1]) translate([s*kfv_x, y_rp, kfv_z]) rotate([-90,0,0]) {
  color([0.85,0.85,0.88]) cylinder(d=kfv_flange, h=2);
  color([0.6,0.6,0.62]) translate([0,0,-kfv_reserve+2]) cylinder(d=18, h=kfv_reserve-2-pod_wall+0.01);
  color([0.75,0.75,0.78]) translate([0,0,-pod_wall-3]) cylinder(d=24/cos(30), h=3, $fn=6);   // Mutter M18 x 0.75
  color([0.1,0.1,0.12]) translate([0,0,2]) cylinder(d=17, h=55);
  color([0.05,0.05,0.06]) translate([0,0,57]) cylinder(d=8, h=40);
}
module bumpers_model() color([0.03,0.03,0.03]) { for (p=cover_feet) translate([p[0],p[1],0]) cylinder(d=len(p) > 2 ? p[2] - 0.5 : foot_d, h=zb+foot_rec, $fn=32);
  if (layout=="v9") for (p=cov9_marks) translate([p[0],p[1],0]) cylinder(d=8, h=zb, $fn=32); }   // v9 Runde 12: kleine Puffer Ø8 auf der Unterseite (Modell: Boden z 0; echte Fuesse stehen 0.25 tiefer, 4.25 und etwa 2.75)
module disp_bumpers_model() dpose() color([0.03,0.03,0.03]) for (x=bump_x) translate([x, Fu, -Fd]) rotate([180-fa,0,0]) translate([0,0,-bump_rec]) cylinder(d=bump_d, h=bump_h);
module screws_model() color([0.75,0.75,0.78]) for (s=[-1,1]) translate([s*(cheek_x0+cheek_t+3), 0, zp]) rotate([0,s*90,0]) { cylinder(d=15, h=1.6); translate([0,0,1.6]) cylinder(d=9.5, h=3); }
module dev_model() dpose() { color(col_disp) rw_solid(); display_model(); pi_model(); standoffs_model(); ribbon_model(); }
module rw_col() dpose() { color(col_disp) rw_solid(); housing_labels_vis(); }
function plen(P) = sum([for (i=[1:len(P)-1]) norm(P[i]-P[i-1])]);
function sum(v, i=0) = i>=len(v) ? 0 : v[i] + sum(v, i+1);
// v7.5 Display-Strom: 5 V (rot) und GND (schwarz), Ø1.6, von der linken Seite der Platine (von hinten gesehen; von vorn gesehen rechts, +x) ueber den Pi-Rand zum Stromeingang der Anzeige; Lage des Eingangs (dpw_end) ANGENOMMEN (neben der DSI-Buchse), Laenge etwa 75 mm
// v8.7 (Eigner 2026-11-25, #65): das Display-Stromkabel kommt von der Schnittstellenplatine (reicht die 5 V durch, Stecker kb_conn nach +x), NICHT mehr von Pi-Pin 2 / 6; die Platine selbst holt ihre 5 V von Pin 4. Der Weg (Start in kb_conn x 20..32, u 93.5..103.5, d 25.9..32.9) war schon so modelliert
dpw_end = [60, 64, 12.5];
module dpw_model() for (k=[0,1]) tubeD([[22,97+2*k,29.4],[34,97+2*k,29.4],[48,97+2*k,29.4],[52,75+2*k,16],[dpw_end[0],dpw_end[1]+2*k,dpw_end[2]]], 1.6, k==0 ? [0.95,0.1,0.1] : [0.02,0.02,0.02]);
module cab_plugs_model() dpose() { uc_plug_model(); if (net_cable) rj45_model(); color(col_kb) kb_board(); color([0.95,0.5,0.1]) kb_conn(); dpw_model(); }
// ---- GPIO v5.2: abgewinkelte Dupont-Gehaeuse (Pins 4, 7, 8, 9, 14, die Schnittstellenplatine); v8.7: kein Display-Stromstecker mehr auf Pin 2 / 6 ----
// Annahmen: Gehaeuse 2.5 breit, 10.5 lang (zeigen nach -u), 11.9 hoch ueber der Kunststoffleiste (Leistenoberkante d 19.9); Pi-Header Pin k: Spalte (k-1) div 2, gerade Pins aussen (u + 54.31), ungerade innen (u + 51.77)
gp_pins = [[4,"c"],[7,"c"],[8,"c"],[9,"c"],[14,"c"]];   // "c" die Schnittstellenplatine. Pin-Rollen (2026-11-30): Pin 2+4 = 5 V, Pin 6 = Masse Display, Pin 9 = Masse Kommunikation. Pins 2 und 6 werden elektrisch benutzt, das CAD-Modell zeichnet dort aber keine Steckergehaeuse (v8.7: Display-Strom kommt von der Platine)
function gp_x(k) = pi_x1 - (8.27 + 2.54*floor((k-1)/2));
function gp_u(k) = pi_u0 + (k%2==0 ? 54.31 : 51.77);
gp_d0 = pi_d0 + pi_pcb + 2.5; gp_h = 11.9; gp_l = 10.5;
module gp_house(k) translate([gp_x(k)-1.25, gp_u(k)+1.25-gp_l, -(gp_d0+gp_h)]) cube([2.5, gp_l, gp_h]);
// v6 IDC 2x4 auf Pins 7..14 (Spalten 3..6, x 18.8 .. 26.6): Buchse 13 x 9, 10 hoch ueber der Leiste, Flachband mit 90-Grad-Zugentlastung nach -u; 5-V-Ader von Pin 4 laeuft daneben
module idc_model() color([0.15,0.15,0.15]) bxd(idc_box[0], idc_box[1], idc_box[2], idc_box[3], idc_box[4], idc_box[5]);
module gpio_model() { }   // v7: die Schnittstellenplatine steckt auf der Leiste (kb_*), keine Einzelstecker mehr
// Entlastung der Rueckwand ueber den Gehaeusen: Wand 2 mm nach aussen versetzt (Tasche innen + Wulst aussen), Gehaeuse liegen sonst nur 2.0 mm vor der Innenwand
rl_dep = 2;
module gp_relief_add() translate([13, 86, -(hd+rl_dep)]) cube([26.5, 17, rl_dep+0.01]);          // Wulst aussen x 13..39.5, u 86..103 (Halter beginnt bei u 104)
module gp_relief_cut() translate([15, 88, -(hd-wall+rl_dep)]) cube([22.5, 13.5, rl_dep+0.01]);   // Tasche innen x 15..37.5, u 88..101.5 (Rand 2 / 1.5)
module ugreen_model() { if (audio=="ugreen") dpose() ugreen_body(); }
module ugreen_body() {
  color([0.2,0.2,0.25]) translate([ug_x0, ug_u, -ug_d]) rotate([0,90,0]) linear_extrude(ad_l) stadium(ad_w, ad_h);
  color([0.1,0.1,0.12]) translate([ug_x1, ug_u, -ug_d]) rotate([0,90,0]) cylinder(d=ug_plug_d, h=ug_plug_l, $fn=24);   // v8.4: Klinke gemessen Ø6.5 x 22 starr ab UGREEN-Flaeche (vorher Ø10 x 26)
  tubeD(ug_usb_pts(), 3, [0.2,0.2,0.25]);                                                                  // USB-Kabel 70 mm
}
// ---------------- Ansichten: Rueckseite (D-System), Unterseite, USB-Seite --------------------
module tubeD(P,dd,c) color(c) tube([for (p=P) [p[0],p[1],-p[2]]], dd);
module tieband(x0,x1,d0,d1,u,w=2.5,t=1.3) color([0.02,0.02,0.02]) translate([0,u-w/2,0]) rotate([-90,0,0]) linear_extrude(w)
  translate([x0-t/2,d0]) difference() { square([x1-x0+t,d1-d0]); translate([t,t]) square([x1-x0-t,d1-d0-2*t]); }
module ties_model() {   // Kabelbinder (schwarz): Bloecke B (GPIO, alter Weg an der rechten Wand, v6 ungenutzt); A (USB-C) und C (Cinch-Schlitze) entfallen mit dem Kabelfenster
  if (audio=="pi") tieband(pi_jx-9.8, pi_jx+9.8, 11.5, 26.5, 16.5);            // D: Pi-Klinkenstecker
}
module cables_D() {   // v7: Wege im Gehaeuse bis zum Kabelfenster (Rueckansicht)
  for (i=[1:2]) if (i!=1 || audio=="ugreen") tubeD(cab_D(i), cab_dia[i], cab_col[i]);
  if (uc_mode=="base") tubeD(pw_D_pts(), cab_dia[0], col_uc);   // v7.9: Netzteilkabel im Gehaeuse (R 15 nach hinten zum Eckausschnitt)
  else if (uc_mode != "wide") tubeD([[uc_cab_x,uc_sc,uc_dc],[uc_dir*(h_xr+10),uc_sc,uc_dc]], cab_dia[0], col_uc);   // v7.5: USB-C-Kabel von Steckerende durch die Kerbe nach aussen
  uc_plug_model();
}
module mk(p,t,c=[0.85,0.1,0.1],tc=[1,1,1]) translate([p[0],p[1],-hd-4]) { color(c) cylinder(r=5.5,h=1.5,$fn=24); color(tc) translate([0,0,-0.01]) mirror([0,0,1]) mirror([1,0,0]) translate([0,0,0]) linear_extrude(1) text(t, size=6.5, halign="center", valign="center", font="Liberation Sans:style=Bold"); }
module markers_back() {
  mk([-48,81,0],"1"); mk([uc_cx,50,0],"2"); mk([-40,ug_u,0],"3"); mk([20,10,0],"4"); mk([13,72,0],"7");   // v6: 4 = Kabelfenster
  yl=[0.95,0.8,0.1]; mk([72,55,0],"B",yl,[0,0,0]); if (audio=="pi") mk([pi_jx,28,0],"D",yl,[0,0,0]);
}
module back_view() {
  color(col_disp) difference() { rw_solid(); translate([-200,-50,-(hd+14)]) cube([400,400,14+wall+1.2]); }
  housing_labels_vis();   // Rueckwand ohne hintere Wand: Blick in das Pi-Gehaeuse
  pi_model(); standoffs_model(); ribbon_model(); gpio_model(); ugreen_body(); cables_D(); dpw_model(); kb_model(); ties_model(); markers_back();
}
// v6.1 Pi-Gehaeuse von innen (D-System, wie back_view): Rueckwand durchscheinend, Pi, Bolzen, DSI-Band, UGREEN, Stecker und Kabel deckend
module pi_inside_view() {
  pi_model(); standoffs_model(); ribbon_model(); ugreen_body(); tubeD(cab_D(0), 4.5, col_uc); if (audio=="ugreen") tubeD(cab_D(1), 6, col_au); uc_plug_model(); kb_model(); dpw_model();   // Kabel: USB-C und Audio; der Weg des Kabels der Platine zu XP/XD ist noch offen (Basis-Konzept in Pruefung)
  color([0.17,0.17,0.18,0.5]) translate([-plate_w/2, plate_y0, -mod_t]) cube([plate_w, plate_h, mod_t-glass_t]);
  color([0.55,0.57,0.62,0.16]) rw_solid();   // zuletzt: durchscheinende Teile
}
module xclip(x) intersection() { children(); translate([-big, -big/2, -big]) cube([x+big, big, 2*big]); }   // Schnitt: alles mit x <= x bleibt
module usb_test() {   // Testkoerper an den Pi-Ports (D-System): Stick 20 x 9 x 45 oben am hinteren Stapel, UGREEN-Stecker unten am vorderen Stapel
  color([0.9,0.5,0.1]) translate([-42.5-33, 90-10, -(28.9+4.5)]) cube([33, 20, 9]);
  tubeD(ug_usb_pts(), 3, [0.2,0.2,0.25]);
}
module strut_col() color(col_orange) strut_solid();
module rail_col() color([0.95,0.75,0.2]) { rail_r_solid(); rail_l_solid(); }
module labels_vis() color(col_lbl) {   // Gravuren farbig (nur Ansichten)
  translate([0,-0.45,0]) intersection() { engr_pod(); translate([-200, y_rp-eng_d, -10]) cube([400, eng_d-0.05, 100]); }
}
module plate_col() { color(col_base) plate_solid(); color(xray ? [0.45,0.46,0.5,0.26] : [0.45,0.46,0.5]) cover_solid(); labels_vis(); }
module ground() color([0.86,0.87,0.9]) translate([-200,-60,-1.5]) cube([400,320,1.5]);
// v7.4 Ansicht der linken Gehaeusewand: Fenster A mit Klappe (Seitenansicht zeigt zu) und Fenster B mit Stick (hinterer Stapel, 45 lang), UGREEN-Kabel, USB-C-Adapter mit Netzteilstecker
module hatch_col() color([0.93,0.9,0.75]) hatch_solid();
module left_view(open=false) {
  color(col_disp) rw_solid();
  if (!open) hatch_col();
  stick_model(0); if (open) { rj45_model(); tubeD([for (p=nc_row()) if (p[1] < 40 && p[2] > 8) toD(p)], nc_dia, col_nc); }   // v7.9: Klappe ab, UniFi-Stecker im Port, Knickschutz nach hinten, Kabel hinter der Rueckwand nach unten (Teil am Gehaeuse)
  ugreen_body(); uc_plug_model(); pi_model();
}
module assembly() if (layout=="v9") assembly_v9(); else {
  plate_col(); rail_col(); weights_model(); kfv_model(); kfv_screws_model(); kfv_inserts_model(); fl_screws_model(); fl_inserts_model();
  rw_col(); bracket_col(); dpose() { display_model(); pi_model(); standoffs_model(); ribbon_model(); if (!net_cable) hatch_col(); }
  disp_bumpers_model(); ugreen_model(); bumpers_model(); screws_model();
  if (show_cables) { hk_model(alpha); cab_plugs_model(); }
  if (show_strut) strut_col();
}
// Kabelweg: Platte, Rueckwand durchscheinend, Kabel, Stecker, Stahl, Kupplungen, USB-A deckend
module cable_route_view() {
  hk_model(alpha); cab_plugs_model(); ugreen_model(); dpose() pi_model(); weights_model(); kfv_model();
  color([0.45,0.47,0.52,0.3]) plate_solid(); dpose() color([0.2,0.2,0.22,0.22]) rw_solid();
}
module along_n(s) translate([0,-s*sin(alpha), s*cos(alpha)]) children();
// v8.1 Explosionsbild der Schraubteile: Platte mit Pfosten und Einsaetzen, KFV-Kapsel 45 mm senkrecht ueber ihrem Platz, 2 x M3 x 12 darueber (Achsen rot), Schienen (geschraubt), Deckel, Stahl
module kfv_screws_model(dz=0) color([0.75,0.75,0.78]) for (s=[-1,1]) translate([s*scr_x, scr_y, pod_zt-scr_cb_h+dz]) { cylinder(d=5.5, h=3.0, $fn=24); translate([0,0,-12]) cylinder(d=3, h=12.01, $fn=16); }
module kfv_inserts_model(dz=0) color([0.85,0.7,0.2]) for (s=[-1,1]) translate([s*scr_x, scr_y, zt-ins_len3+dz]) difference() { cylinder(d=4.4, h=ins_len3, $fn=20); translate([0,0,-1]) cylinder(d=3, h=ins_len3+2, $fn=16); }
// v8.2 Bodenschrauben: M3 x 6 Senkkopf (ISO 10642, Kopf Ø5.6 buendig mit der Unterseite z 2.5) und Messing-Einsaetze M3 x 4 (z 4.7..8.7) in den Bossen der Kapsel
module fl_screws_model(dz=0) color([0.75,0.75,0.78]) for (s=[-1,1]) translate([s*fl_sx, fl_sy, zb+dz]) { cylinder(d1=5.6, d2=3.0, h=1.3, $fn=24); cylinder(d=3.0, h=6, $fn=16); }
module fl_inserts_model(dz=0) color([0.85,0.7,0.2]) for (s=[-1,1]) translate([s*fl_sx, fl_sy, z_fl+dz]) difference() { cylinder(d=4.4, h=ins_len3, $fn=20); translate([0,0,-1]) cylinder(d=3, h=ins_len3+2, $fn=16); }
// v8.2 Explosionsbild von unten: Platte, Kapsel (angehoben), Deckel mit Kapselboden 40 tiefer, 2 + 8 Schrauben darunter (Achsen rot)
module exploded_floor() {
  color(col_base) render(convexity=10) plate_part(); kfv_inserts_model(); fl_inserts_model(25);
  translate([0,0,25]) { color([0.95,0.75,0.2]) render(convexity=6) kfv_box_solid(); }
  translate([0,0,-40]) color([0.45,0.46,0.5]) render(convexity=10) cover_solid();
  fl_screws_model(-70);
  color([0.9,0.15,0.1]) for (s=[-1,1]) translate([s*fl_sx, fl_sy, -70]) cylinder(d=0.5, h=70+z_fl+25+8, $fn=8);
  translate([0,0,-15]) weights_model();
}
module exploded_screw() {
  color(col_base) render(convexity=10) plate_part(); kfv_inserts_model();
  translate([0, 0, 45]) { color([0.95,0.75,0.2]) render(convexity=6) kfv_box_solid(); translate([0,0,0.45]) color(col_lbl) intersection() { engr_pod(); translate([-200, y_rp-eng_d, -10]) cube([400, eng_d-0.05, 100]); } }
  kfv_screws_model(45+30);
  color([0.9,0.15,0.1]) for (s=[-1,1]) translate([s*scr_x, scr_y, zt]) cylinder(d=0.5, h=pod_zt+45+30-zt, $fn=8);   // Schraubenachsen
  translate([0, 0, 28]) rail_col();
  translate([0, 0, -30]) color([0.45,0.46,0.5]) cover_solid();
  translate([0, 0, -15]) weights_model();
}
// v8.0 Grenze des Umklappens (Frage 1): Strebe und Halter ab, Display auf alpha (Aufruf mit -D alpha=35.5): Rueckwand liegt auf der Vorderkante der Plattenoberseite; Schnitt x = 0
module fold_limit_view() { ground(); clipx(0) { color(col_base) render(convexity=10) plate_solid(); color([0.45,0.46,0.5]) cover_solid(); rail_col(); weights_model(); rw_col(); dpose() { display_model(); pi_model(); } disp_bumpers_model(); } }
module exploded() {
  color(col_base) plate_solid(); labels_vis();
  translate([0,0,-40]) color([0.45,0.46,0.5]) cover_solid();
  translate([0,0,-22]) weights_model();
  translate([0,0,-12]) { kfv_model(); }
  translate([0,0,18]) rail_col();
  bracket_col();
  along_n(80) dpose() display_model();
  along_n(30) dpose() { pi_model(); standoffs_model(); ribbon_model(); }
  rw_col();
  translate([0,30,45]) strut_col();
}
module bracket_col() dpose() color(col_orange) bracket_solid();
module clipx(x) intersection() { children(); translate([-big, -big/2, -big/2]) cube([x+big, big, big]); }
module cutaway(x=49) clipx(x) { color(col_base) render(convexity=10) plate_solid(); color(xray ? [0.45,0.46,0.5,0.26] : [0.45,0.46,0.5]) cover_solid(); labels_vis(); rail_col();   // v7.7: Platte in render() (Normalisierung der Vorschau)
   rw_col(); dpose() { display_model(); pi_model(); standoffs_model(); ribbon_model(); } disp_bumpers_model(); weights_model(); kfv_model(); bumpers_model(); screws_model(); hk_model(); cab_plugs_model(); if (show_strut) strut_col(); ugreen_model(); }
// Draufsicht der Platte mit Beschriftung (Ansicht foot_plate_top)
module mkt(p, t, sz=5, c=[0.1,0.1,0.1]) color(c) translate([p[0], p[1], 40]) linear_extrude(0.5) text(t, size=sz, halign="center", valign="center", font="Liberation Sans:style=Bold");
module foot_plate_top_view() {
  ground(); weights_model(); kfv_model(); rail_col(); labels_vis();
  intersection() { hk_model(); translate([-200,0,-5]) cube([400,300,40]); }   // Kabel im Sockel (ohne Gehaeuseteil)
  color(col_base) intersection() { render(convexity=10) plate_solid(); translate([-200,-100,-5]) cube([400,400,5+15.5]); }   // v7.7: render() (sonst sprengt die CSG-Normalisierung der Vorschau 100000 Terme); Platte bei z 15.5 geschnitten (Decke ab): Taschen, Bucht, Zonen offen
  for (k=[0:bar_n-1]) mkt([15, row_y[k]+pk_d/2], str("Stahl 40x12x", bar_l), 5, [1,1,1]); mkt([0, 89.1], "Schienenschrauben", 3.5);
  mkt([0, 22], "Frontbucht (Kabel quer)", 4.5); mkt([15, 4], "Kerbe", 4); mkt([0, 200], "KFV 60 XP | XD", 4); mkt([108, 195], "AUDIO", 4.5); mkt([0, 236], "ANNAX-Stecker", 4.5);
mkt([0, -18], "Drehachse", 4.5); mkt([-15, st_fy(40)+6], "Strebenfuss 40", 4); mkt([-15, st_fy(65)-6], "Strebenfuss 65", 4); mkt([-150, 120], "Seite links", 4); mkt([150, 120], "Seite rechts", 4);
}
// Unterseite: Platte von unten ohne Deckel (Taschen, Bucht, Zonen) neben dem Deckel
module bottom_view() { plate_col(); bumpers_model(); hk_model(); fl_screws_model(); fl_inserts_model(); }
// v7.9: Unterseite ohne Deckel: Kerben, Bucht, Binderbuegel, Zonen, Austritte und alle Kabel (Audio blau, Netzteil rot, Netzwerk violett, Platine gelb)
module below_open_view() { color(col_base) render(convexity=10) plate_solid(); weights_model(); kfv_model(); hk_model(); cab_plugs_model(); rw_col(); dpose() { display_model(); pi_model(); } ugreen_model(); rail_col(); if (show_strut) strut_col(); }
// ---------------- Druckausrichtung -----------------------------------
// ---- v8.1 Probedrucke: Ausschnitte der echten Teile in ihrer Drucklage (Platte kopfueber, Kapsel Rueckseite unten), stuetzenfrei, README "Probedrucke" ----
// (a) cheek_coupon: rechte Wange (x 79.9..90.9) mit M5-Bohrung, Frontwand, Decke und Rahmen der Platte (x 70.9..93.9, y -11..62; v8.7 mit der Kerbe x < 82.0, v9 ohne) plus Klemmblock y 61..80 (voll, z 2.5..19)
cc_x = [70.9, 93.9]; cc_y1 = 62; cc_blk = [61, 80];
module cheek_coupon_solid() union() {
  intersection() { plate_part(); translate([cc_x[0], -11, -1]) cube([cc_x[1]-cc_x[0], cc_y1+11, zt+2]); }
  translate([cc_x[0], cc_blk[0], zb]) cube([cc_x[1]-cc_x[0], cc_blk[1]-cc_blk[0], zt-zb]);
}
// (b) kfv_coupon: Pfostenstueck der Platte (x 28..44.5, y 173..187.2: Frontwand der Oeffnung, Seitenwand, Pfosten mit Einsatzloch) und Kapselstueck (y 171..190: Dach, Fase, Pad, Rippe, Seitenwand, Schraubenloch mit Senkung)
kc_x = [28, 44.5]; kc_post_y = [173, 187.2]; kc_box_y = [171, 190];
module kfv_coupon_post_solid() intersection() { plate_part(); translate([kc_x[0], kc_post_y[0], -1]) cube([kc_x[1]-kc_x[0], kc_post_y[1]-kc_post_y[0], zt+2]); }
module kfv_coupon_box_solid() intersection() { kfv_box_solid(); translate([kc_x[0], kc_box_y[0], zb-1]) cube([kc_x[1]-kc_x[0], kc_box_y[1]-kc_box_y[0], pod_zt-zb+2]); }
// (c) fit_coupon: vier Teile nebeneinander. Nabenstueck (Rohr x 62..78.2 mit Lagerring, M5-Bohrung, Mutterntasche, auf der Fuss-Seite), Wangenstummel (y -11..14), Taschenstueck der Platte (x 42.1..57.5, y 82..110: Schienentasche, Einsatzboss, Reihenende) und Schienenstummel (y rl_y0..+22)
fc_chk_y = [-11, 14]; fc_pk_x = [42.1, 57.5]; fc_pk_y = [82, 110]; fc_rail_len = 22;
module fit_hub_solid() difference() {
  union() { px(pivot_x_in, h_xr+piv_pad) hub_prof(u_p, d_p, lug_r); translate([0,u_p,-d_p]) xcyl(h_xr+piv_pad-0.01, h_xr+piv_pad+0.5, 11, 11); }
  translate([0, u_p, -d_p]) xcyl(pivot_x_in-1, h_xr+piv_pad+1, m5_d, m5_d);
  translate([pivot_x_in-0.01, u_p, -d_p]) rotate([0,90,0]) rotate([0,0,30]) cylinder(d=nut5_af/cos(30), h=nut5_h+1, $fn=6);   // Sechskant um 30 Grad gedreht (flache Decke, stuetzenfrei; an der Rueckwand beliebig)
}
module fit_cheek_solid() intersection() { cheek_solid(1); translate([cheek_x0-1, fc_chk_y[0], -1]) cube([cheek_t+5, fc_chk_y[1]-fc_chk_y[0], zt+2]); }
module fit_pocket_solid() intersection() { plate_part(); translate([fc_pk_x[0], fc_pk_y[0], -1]) cube([fc_pk_x[1]-fc_pk_x[0], fc_pk_y[1]-fc_pk_y[0], zt+2]); }
module fit_rail_solid() intersection() { rail_r_solid(); translate([rl_x0-1, rl_y0-1, -1]) cube([rl_xc-rl_x0+2, fc_rail_len+1, zt+10]); }
module plate_pose() translate([0,0,zt]) rotate([180,0,0]) children();
module cheek_coupon_print() translate([-cc_x[0], cc_blk[1], 0]) plate_pose() cheek_coupon_solid();
module kfv_coupon_print() {
  translate([-kc_x[0], kc_post_y[1], 0]) plate_pose() kfv_coupon_post_solid();
  translate([-kc_x[0], 20-zb, -(y_rp-kc_box_y[1])]) translate([0,0,y_rp]) rotate([-90,0,0]) kfv_coupon_box_solid();
}
module fit_coupon_print() {
  translate([54-pivot_x_in, u_p+lug_r, -d_pl+0.01]) rotate([180,0,0]) fit_hub_solid();   // Fussflaeche der Nabe (d_pl - 0.01) auf dem Bett
  translate([42-0, 0, 0]) translate([-rl_bot, -rl_y0, rl_xc]) rotate([0,90,0]) fit_rail_solid();
  translate([20-fc_pk_x[0], fc_pk_y[1], 0]) plate_pose() fit_pocket_solid();
  translate([-cheek_x0, fc_chk_y[1], 0]) plate_pose() fit_cheek_solid();
}
module rueckwand_print() difference() { translate([0, cov_u1, -d_pl]) rotate([180,0,0]) rw_solid(); translate([-500,-500,-50]) cube([1000,1000,50]); }   // v7.8: Ueberlappung 0.01 unter z 0 abgeschnitten
module foot_plate_print() translate([0,0,zt]) rotate([180,0,0]) plate_part();   // v8.0: kopfueber, Oberseite (z = zt, mit den Wangenoberkanten) flach auf dem Bett; vorn = -y
module kfv_box_print() translate([0,0,y_rp]) rotate([-90,0,0]) kfv_box_solid();   // v8.0: Rueckseite (KFV-Flansche, Gravur XP / XD) auf dem Bett, Buchsenloecher senkrecht
module cover_print() translate([0,0,z_fl]) rotate([180,0,0]) cover_solid();   // v8.0: Oberseite (z_fl) auf dem Bett: Fussmulden und Senkungen oeffnen nach oben (vorher 4 Bruecken Ø13.5 ueber den Mulden)
module hatch_print() translate([hatch_d[1], -hatch_u[0], wx_o+0.1]) rotate([0,90,0]) hatch_solid();   // Klappe flach, Rueckseite (Reibrippen 0.3) auf dem Bett, Griffrippen oben
module bracket_print() translate([0,br_u[1],-hd]) rotate([180,0,0]) bracket_solid();   // v7.8: Plattenflaeche (d = hd) auf dem Bett, Ohren und Rippen zeigen nach oben (vorher hingen Rippen und Ohren bis z -12.3 unter dem Bett)
st_th = atan2(-hk_Az(alpha), hk_Ay(alpha)) - asin((st_rh - foot_pin_r)/st_L);
module strut_xf() translate([0, 0, st_rh]) rotate([st_th,0,0]) translate([0, -st_hy(alpha), -st_hz(alpha)]) children();
// v9 Runde 9 (Eigner 2026-11-28): Abbrechstuetze nur in der Drucklage. Die Flossen (x +-45..52, 7 einseitig frei, Unterseite z etwa 1.51) bekommen je einen Block
// vom Bett bis st_sup[0] (0.2, wie der Abstand einer Stuetzen-Schnittstelle) unter die Flossenunterseite, st_sup[1] (0.4) beruehrungsfrei neben der Plattenkante
// x +-45 (Spalt zur Strebenwand). Nach dem Druck abbrechen (README). Baugruppe, strut_solid und alle Pruefungen bleiben unveraendert.
st_sup = [0.2, 0.4];
module st_fin_support() for (s=[-1,1]) intersection() {
  difference() {
    hull() { translate([0, 0, -st_sup[0]]) strut_xf() st_fin(s); translate([0, 0, -50]) strut_xf() st_fin(s); }   // unter der Flossen-Oberseite
    hull() { translate([0, 0, -st_sup[0]]) strut_xf() st_fin(s); translate([0, 0, 50]) strut_xf() st_fin(s); }    // ueber der Flossen-Unterseite
  }
  translate([s > 0 ? st_t/2 + st_sup[1] : -(rl_x1-0.3), -500, 0]) cube([rl_x1-0.3 - st_t/2 - st_sup[1], 1000, 50]);
}
module strut_print() { strut_xf() strut_solid(); st_fin_support(); }
module rail_print(sd=1) { if (sd>0) translate([-rl_bot, -rl_y0, rl_xc]) rotate([0,90,0]) rail_r_solid(); else translate([rl_bot, -rl_y0, rl_xc]) rotate([0,-90,0]) rail_l_solid(); }
if (part=="assembly") { ground(); assembly(); }
else if (part=="bottom") bottom_view();
else if (part=="below_open") below_open_view();
else if (part=="back") back_view();
else if (part=="exploded") exploded();
else if (part=="cutaway") { ground(); cutaway(); }
else if (part=="cutaway_cab") { ground(); cutaway(cab_x[1]); }
else if (part=="cutaway_scr") { ground(); cutaway(scr_x); }   // v8.1: Schnitt durch die rechte KFV-Schraube
else if (part=="cutaway_floor") { ground(); cutaway(fl_sx); }   // v8.2: Schnitt durch die rechte Bodenschraube
else if (part=="cable_route") cable_route_view();
else if (part=="foot_plate_top") foot_plate_top_view();
else if (part=="pi_inside") pi_inside_view();
else if (part=="pi_inside_cut") xclip(10) pi_inside_view();
else if (part=="strut_cut") { intersection() { union() { rail_col(); strut_col(); } translate([48.6, -big/2, -big/2]) cube([0.4, big, big]); } }
else if (part=="rueckwand_print") rueckwand_print();
else if (part=="foot_plate_print") foot_plate_print();
else if (part=="kfv_box_print") kfv_box_print();
else if (part=="cheek_coupon_print") cheek_coupon_print();
else if (part=="kfv_coupon_print") kfv_coupon_print();
else if (part=="fit_coupon_print") fit_coupon_print();
else if (part=="kfv_box_asm") kfv_box_solid();
else if (part=="exploded_screw") exploded_screw();
else if (part=="exploded_floor") exploded_floor();
else if (part=="fold_limit") fold_limit_view();
else if (part=="cover_print") cover_print();
else if (part=="hatch_print") hatch_print();
else if (part=="left_view") left_view(false);
else if (part=="left_view_open") left_view(true);
else if (part=="strut_bracket_print") bracket_print();
else if (part=="strut_print") strut_print();
else if (part=="strut_rail_l_print") rail_print(-1);
else if (part=="strut_rail_r_print") rail_print(1);
else if (part=="bracket_asm") bracket_solid();
else if (part=="plate_asm") plate_solid();
else if (part=="cover_asm") cover_solid();
else if (part=="rail_r_asm") rail_r_solid();
else if (part=="rail_l_asm") rail_l_solid();
else if (part=="rueckwand_asm") rw_solid();
else if (part=="strut_asm") strut_solid();
else if (part=="cheek2d_svg") cheek2d();
else if (part=="v9_frame_print") v9_frame_print();   // v9: Glasrahmen in Drucklage (Lippe auf dem Bett)
else if (part=="v9_frame_asm") v9_frame();          // v9: Glasrahmen im D-System
else if (part=="v9_edge_section") v9_edge_section();   // v9: Kantenschnitt durch Ring, Klebefuge, Glas und Rueckwand (u 70..72), Anzeige in der Einbaulage S 12
else if (part=="v9_usb_section") v9_usb_section();     // v9 Runde 7: Schnitt u 71.5..73.5 durch die USB-3-Buchse, Stick und Rueckwand
else if (part=="v9_corner_section") v9_corner_section();   // v9 R2: Schnitt x 108..110 durch die rechten Eckschrauben (Abstandshalter, Flansch, Entlastungsnut)
else if (part=="v9_back") v9_back_view();   // v9: Rueckwand mit Innenleben und Deckel im D-System
else if (part=="v9_back_open") v9_back_view(false);   // v9: Deckel ab
else if (part=="v9_rw_xray") { color([0.6,0.6,0.65,0.3]) rw_solid(); color([0.3,0.45,0.75,0.3]) v9_lid(); inside_v9(); }
else if (part=="v9_assembly_open") assembly_v9(false);
else if (part=="v9_exploded") v9_exploded();
else if (part=="v9_cut") { difference() { color(col_disp) rw_solid(); bxd(-200, 200, -10, 300, 29, 60); } inside_v9(); color(col_lid) difference() { v9_lid(); bxd(-200, 200, -10, 300, 29, 60); } }   // v9: Rueckwand ab d 29 weggeschnitten (Blick von hinten ins Gehaeuse)
else if (part=="v9_lid_print") v9_lid_print();
else if (part=="v9_br_section") for (k=[0:5]) color([[0.55,0.56,0.6], col_orange, [0.08,0.08,0.08], [0.75,0.75,0.78], col_kb, [0.25,0.4,0.75]][k]) render() intersection() {   // Runde 13: Schnitt x 33..37 durch die Halterschrauben, Strebe bei alpha
    translate([br_x - 2, st_hy(alpha) - 28, st_hz(alpha) - 28]) cube([4, 56, 56]);
    if (k == 5) strut_solid(); else dpose() if (k == 0) rw_solid(); else if (k == 1) bracket_solid(); else if (k == 2) br_heads(); else if (k == 3) br_shanks(); else kb_board(); }
else if (part=="v9_lid_insert") { color([0.55,0.56,0.6]) rw_solid(); color([0.2,0.2,0.25]) tubeD(v9_uu_pts, v9_usb_cab, [0.2,0.2,0.25]); tubeD(v9_nc_pts, nc_dia, col_nc); color([0.92,0.92,0.92]) bx6(v9_ua); color([0.2,0.4,0.2]) bx6(v9_rj); color(col_lid) translate([0, 0, -v9_lid_t]) v9_lid(); }   // Runde 13: Deckel v9_lid_t hinter der Einbaulage (Einsetzen in -d)
else if (part=="v9_ug_insert") { color([0.55,0.56,0.6]) rw_solid(); if (v9_ug_t >= 0) translate([0, 0, v9_ug_t]) { color([0.15,0.15,0.18]) bx6(v9_ugb);
    color([0.95,0.85,0.2]) for (x=v9_ug_bx) bxd(x - v9_ug_rail/2, x + v9_ug_rail/2, v9_ugb[2] + 1, v9_ugb[3] - 1, v9_ugb[5], v9_ugb[5] + v9_ug_tape); }
  if (v9_ug_t == 0) { tubeD(v9_uu_pts, v9_usb_cab, [0.2,0.2,0.25]); } }   // Runde 13: UGREEN v9_ug_t vor der Einbaulage (zur Anzeige; -1 ohne), gelb das Schaumklebeband auf den Querstegen
else if (part=="v9_au_section") for (k=[0:2]) color([[0.55,0.56,0.6], [0.15,0.15,0.18], [0.85,0.2,0.2]][k]) render() intersection() {   // Runde 13: Schnitt u 26..34 durch Klinke und UGREEN, Blick entlang u; v9_au_s 0 ueber der Mittelöffnung, 1 abgesenkt, 2 eingesteckt
    translate([-80, 26, -60]) cube([140, 8, 70]);
    if (k == 0) rw_solid(); else if (k == 1) bx6(v9_ugb); else translate([v9_au_s >= 2 ? 0 : v9_au_dx, 0, v9_au_s >= 1 ? 0 : -(hd + 8 - v9_ug_jack[3] + v9_ug_jack[4]/2)]) v9_jack(); }
else if (part=="v9_lid_r12_swing") { color([0.55,0.56,0.6]) rw_solid(); color([0.30,0.45,0.75,0.6]) v9_swing(v9_swing_a) v9_lid_r12(); color([1,0,0]) intersection() { rw_solid(); v9_swing(v9_swing_a) v9_lid_r12(); } }   // Runde 12: Deckel um die Zungenachse geoeffnet, Ueberschneidung rot
else if (part=="v9_lid_asm") v9_lid();
else if (part=="v9_rw_lid_asm") { rw_solid(); v9_lid(); }
else if (part=="v9_rw_full_asm") { rw_solid(); v9_lid(); v9_frame(); }   // v9: Rueckwand + Deckel + Glasrahmen im D-System (stability.py, stl/v9/asm_pose)
else if (part=="v9_section") { ground(); v9_section(); }   // v9: Scheibe x v9_sec_x (26..37, Blick von +x): USB-C-Weg A aus der Mittelöffnung in Mittelkerbe und Bucht
else if (part=="v9_below") v9_below();                     // v9: Sockel von unten ohne Fussdeckel, Kabel im Sockel
else if (part=="v9_board_section") v9_board_section();   // v9 Runde 9: Schnitt x 33..39 durch Schnittstellenplatine, JST-Stecker, Pi und Rueckwand
else if (part=="v9_rueckwand_print") rueckwand_print();
else if (part=="ring_print") { }
else assert(false, "unbekanntes part");
include <enclosure_v9.scad>   // v9 (#115): am Ende eingebunden, damit alle Parameter definiert sind
