// =====================================================================
// StadionUhr Controller-Gehaeuse (Keilgehaeuse, 2 Aufstellpositionen)
// Waveshare 10.1-DSI-TOUCH-A + Raspberry Pi 4 + HAT-Platine + Buchsen
// OpenSCAD 2021.01. Alle Masse in mm. Teile exportieren mit
//   openscad -D 'part="frame_print"' -o frame.stl enclosure.scad
// part: assembly | assembly30 | exploded | rear | section | section_conn
//       frame | shell | frame_print | shell_print | splice_print
//       (split=true: frame_print_L/_R, shell_print_L/_R)
// =====================================================================
part  = "assembly";

// ---------------- Allgemein ------------------------------------------
theta     = 60;     // Winkel der Displayflaeche zur Standflaeche (Position 1); Position 2 = 90-theta
wall      = 3;      // Wandstaerke
bed       = 256;    // Druckbett (quadratisch)
split     = false;  // true: Frame und Schale je in zwei Haelften (X=0) mit Spleissplatte
tol       = 0.2;    // Passungsspiel
clr       = 1.0;    // Mindestabstand Einbauten zur Innenwand
D_extra   = 0;      // zusaetzliche Laenge der Displayflaeche (mm), falls gewuenscht
$fn       = 36;

// ---------------- Display Waveshare 10.1-DSI-TOUCH-A -------------------
glass_w   = 239;    // Glas Breite (Frontansicht, x)
glass_h   = 147;    // Glas Hoehe
glass_t   = 1.1;    // Glasdicke
mod_t     = 10.8;   // Gesamtdicke Glasfront bis Rueckseite Modul (konservativ: Rueckplatte bei 10.8)
act_w     = 217.18; // aktive Flaeche (Mitte im Glas: 10.91 links/rechts, 5.52 oben/unten)
act_h     = 135.96;
plate_w   = 230.70; // Metallrueckplatte
plate_h   = 145.10;
plate_x0  = 7.67;   // Abstand Plattenkante zur Glaskante (Frontansicht links)
hole_dx   = 218.10; // M2.5 Eckloecher
hole_dy   = 133.00;
hole_in_x = 6.30;   // Lochmitte ab Plattenkante
hole_in_y = 6.05;
pi_hole_x = 58;     // Pi-Lochbild auf der Rueckplatte
pi_hole_y = 49;
dsi_xb    = 47.1;   // DSI-Buchse, von Plattenkante der Rueckansicht
dsi_yp    = 53.25;  //   und von der Plattenunterkante
pwr_yp    = 97.25;  // 2-Pin-Stromanschluss (gleiche x-Position)

// ---------------- Front-Rahmen -----------------------------------------
front_lip = false;  // false (Standard): Glas buendig mit der Frontflaeche, von hinten gehalten (Modul an den Laschen verschraubt)
                    // true: Frontlippe ueberdeckt den Glasrand
lip       = 2.5;    // (nur front_lip) Lippe ueberdeckt Glasrand
lip_t     = 1.7;    // (nur front_lip) Dicke der Lippe vor dem Glas
face_t    = 3;      // Dicke der Frontplatte
pocket_c  = 0.4;    // Spiel Glas je Seite
side_rim  = 3;      // Material zwischen Glastasche und Seitenwand
fd        = 24;     // Tiefe des Rahmens (Trennebene zur Schale, parallel zur Front)
lap       = 10;     // Ueberlappung (Falz) Rahmen/Schale
skin_t    = 1.5;    // Aussenhaut der Schale im Falz
disp_u0   = 12;     // Glasunterkante entlang der Flaeche (muss Modulrand an Standflaeche freihalten)
tab_t     = 3;      // Dicke der Displaylaschen (Schrauben M2.5 von hinten in die Rueckplatte)
tab_hole  = 2.8;    // Loch in der Lasche (Durchgang M2.5); Rueckplatte hat M2.5 Gewinde (pruefen)
tab_d     = 8;      // Laschen-Durchmesser
ins_d     = 4.0;    // Loch fuer Gewindeeinsatz M3 (Heat-Set)
ins_len   = 5.7;
m3_d      = 3.4;    // M3 Durchgangsloch
boss_d    = 9;
boss_len  = 6.5;
csk_d     = 6.4;    // Senkung fuer M3-Senkkopf (90 Grad)
csk_h     = (csk_d-m3_d)/2;
pad_t     = 1.0;    // Passscheibe innen an der Haut (Haut dort 2.5 mm)
screw_u   = [32, 80, 130]; // M3 Verschraubungen je Seitenwand (Position entlang der Flaeche)
screw_d   = 19;     // Tiefe der M3-Achse hinter der Front

// ---------------- Raspberry Pi 4 + HAT ---------------------------------
standoff  = 6;      // Abstandsbolzen M2.5 (Parameter)
pi_l = 85; pi_w = 56; pi_pcb = 1.6;
pi_h      = 17;     // Gesamthoehe ab Platinenunterseite (USB/LAN-Block)
hole_px   = 3.5;    // Lochabstand zur Platinenkante
hat_l = 65; hat_w = 56;
hat_h     = 18;     // Bauhoehe HAT inkl. Bauteile ueber Pi-Platine (Parameter)
hat_stack = 11;     // Abstand Pi-Platine Oberseite bis HAT-Unterseite (Stiftleiste)
hat_pcb   = 1.6;
ribbon_len= 120;    // DSI-Flachbandkabel

// ---------------- Chamfer und Buchsen ----------------------------------
c         = 34;     // Schenkel der 45-Grad-Fase (Fasenbreite = c*sqrt2)
conn_recess = 6;    // Tiefe der Aussparung (Stecker liegen versenkt)
conn_depth  = 30;   // Einbautiefe Buchsenkoerper hinter der Innenwand
// USB-C Netzteil-Buchse: Panel-Einbau-Verlaengerung mit Flansch, Kabel 0.3 m mit 90-Grad-Stecker zum Pi (Masse laut Angebot)
usbc_flange_w   = 24.0; // Flansch Breite (entlang X)
usbc_flange_h   = 10.2; // Flansch Hoehe
usbc_flange_t   = 5;    // Flanschdicke aussen (Aussparung, buendig)
usbc_body_w     = 13.4; // Koerper hinter der Wand, Breite
usbc_body_h     = 7.5;  // Koerper Hoehe inkl. Toleranz
usbc_body_len   = 35;   // Koerperlaenge hinter der Wand
usbc_screw_spacing = 19;// Schraubenabstand im Flansch
usbc_screw_d    = 2.7;  // M2.5 Durchgang
usbc_mount      = "nut";// "nut" = Muttertasche innen (M2.5), "tap" = selbstschneidend (Loch 2.2)
usbc_x          = 95;   // rechts (+X) neben dem Pi, links ist kein Platz mehr
usbc_plug_len   = 25;   // 90-Grad-Stecker am Pi: Koerper entlang des Kabels
usbc_plug_t     = 8;    // Steckerdicke
usbc_cable      = 300;  // Kabellaenge Buchse -> Pi
usbc_pi_px      = 11.2; // Pi USB-C Position von der linken Platinenkante (px)
// Audio-Klinkenbuchse 3.5 mm Stereo (Ausgang zum Mischer), auf der Fase
audio_hole_d    = 6.2;  // Bohrung (M6-Mutter)
audio_nut_d     = 9;    // Freiraum Mutter innen
audio_body_depth= 18;   // Koerpertiefe hinter der Wand
audio_x         = -50;  // links neben dem Pi-Bereich
// USB-A Einbauverlaengerung mit Flansch auf der +X-Seitenwand nahe der Fase (Kabel zum Pi-USB-A)
usba_flange_w   = 30;   // Flansch lang (entlang z)
usba_flange_h   = 12;   // Flansch kurz (entlang y)
usba_flange_t   = 5;
usba_body_w     = 13.5; // Koerper lang
usba_body_h     = 6.5;
usba_body_len   = 35;
usba_screw_spacing = 24;
usba_screw_d    = 3.2;  // M3
usba_mount      = "nut";// "nut" = M3-Muttertasche, "tap" = selbstschneidend
usba_y          = 80;   // Position auf der Seitenwand (y,z, Tischkoordinaten Position 1)
usba_z          = 52;
usba_plug_len   = 40;   // gerader Stecker am Pi, ab Pi-Kante
usba_plug_w     = 14;   usba_plug_h = 8;
usba_pi_py      = 29;   // Pi USB-Buchse (untere Etage) Lage entlang der Platinenkante
// USB-Audio-Adapter an kurzem Kabel (Platzhalter-Volumen)
adapter_l = 60; adapter_w = 25; adapter_h = 15;
adapter_u_off = 17.5;   // Adapter-Mitte relativ zum oberen Pi-Rand (nach innen)
adapter_d0    = 16.5;
clip_x          = [78, 50]; // Kabelclips auf der Bodenplatte innen
rnd_hole  = 16;     // runde 6-Pin-Buchse: Bohrung
rnd_flange= 22;     // Flansch
rnd_sp    = 24;     // Schraubenabstand (ASSUMPTION, Buchse pruefen)
rnd_pocket= 28;     // Aussparung (Breite und Hoehe)
rnd_x     = [-108, -78];
conn_screw= 3.2;
rnd_body_d= 20;
keystone  = false;  // optionaler RJ45-Keystone-Blindausschnitt
ks_w = 14.9; ks_h = 19.3; ks_x = 62; // needs decision: Platz neben Pi/Flachbandkabel knapp

// ---------------- Fuesse, Lueftung -------------------------------------
foot_n_x  = [-95, 95];
foot_d    = 10;
foot_depth= 1.5;
foot_base_y = [36, 54];
foot_back_z = [50, 105];

// =====================================================================
// Abgeleitete Groessen und Pruefungen
// =====================================================================
function fx(xf) = xf - glass_w/2;            // Frontansicht x -> Keil-X
function fu(yf) = disp_u0 + yf;              // Glas y -> Position entlang der Flaeche
function uy(u,d) = u*cos(theta) + d*sin(theta);   // (u,d) -> y am Tisch
function uz(u,d) = u*sin(theta) - d*cos(theta);   // (u,d) -> z am Tisch

lip_t_e  = front_lip ? lip_t : 0;
lip_e    = front_lip ? lip : 0;
lip_gl   = lip_t_e + glass_t;
d_plate  = lip_t_e + mod_t;                    // Tiefe Rueckseite Rueckplatte
plate_y0 = (glass_h - plate_h)/2;
X_hc     = fx(plate_x0 + plate_w - (hole_in_x + 70.05 + pi_hole_x/2)); // Pi-Lochmitte (aus Zeichnung)
u_hc     = fu(glass_h/2);
pi_u_lo  = u_hc - pi_w/2;  pi_u_hi = u_hc + pi_w/2;
pi_d_lo  = d_plate + standoff;
hat_top_d= pi_d_lo + pi_pcb + hat_h;
pi_top_d = pi_d_lo + pi_h;
tab_d_lo = d_plate + 0.3;
tab_d_hi = tab_d_lo + tab_t;
y_hole   = [plate_y0 + hole_in_y, plate_y0 + hole_in_y + hole_dy];
x_hole   = [plate_x0 + hole_in_x, plate_x0 + hole_in_x + hole_dx];

ang_b = 90 - theta;
function dneed(u,d) = u + (d + (wall+clr)/cos(ang_b)) / tan(ang_b);
D_min = max([dneed(pi_u_hi, hat_top_d),
             dneed(fu(y_hole[1]) + tab_d/2, tab_d_hi),
             dneed(disp_u0 + plate_y0 + plate_h, d_plate)]);
D  = ceil(D_min) + D_extra;                   // Laenge der Displayflaeche (Hypotenuse)
b  = D*cos(theta);                            // Standflaeche (Tiefe)
h  = D*sin(theta);                            // Rueckwand (Hoehe)
W  = glass_w + 2*pocket_c + 2*side_rim + 2*wall;   // Breite (Keil)
function inside(y,z,cl) = (z >= wall+cl-1e-6) && (y <= b-wall-cl+1e-6)
                        && (y-z <= (b-c)-(wall+cl)*sqrt(2)+1e-6);
function uy_d(y,z) = y*sin(theta) - z*cos(theta);   // Tiefe d eines Tischpunkts
function box_ok(u0,u1,d0,d1,cl) = inside(uy(u0,d0),uz(u0,d0),cl) && inside(uy(u1,d0),uz(u1,d0),cl)
                               && inside(uy(u0,d1),uz(u0,d1),cl) && inside(uy(u1,d1),uz(u1,d1),cl);

// Konnektor-Geometrie in Fasen-Koordinaten (v entlang Fase, z nach innen)
conn_in   = conn_recess + wall;

plug_len_free = (c/2)*sqrt(2) + conn_recess;  // Steckerlaenge ab Aussparungsgrund, bevor eine Standebene beruehrt wird
conn_tip_y = (b-c/2) - (conn_in+conn_depth)*sin(45);
conn_tip_z = (c/2)   + (conn_in+conn_depth)*sin(45);

// Buchsen links (-X) ausserhalb des Pi-Fussabdrucks
conn_xmax = rnd_x[1] + rnd_body_d/2;
usbc_xmin = usbc_x - usbc_flange_w/2;
usbc_in = usbc_flange_t + wall;   // Innenseite der Wand an der USB-C-Buchse
usbc_tip_y = (b-c/2) - (usbc_in+usbc_body_len)*sin(45);
usbc_tip_z = (c/2) + (usbc_in+usbc_body_len)*sin(45);
pi_xmin   = X_hc + pi_l/2*0 - (pi_l - (pi_hole_x/2 + hole_px)) ;   // Pi-Platine linke Kante (X)
assert(D >= 150, "D unplausibel");
assert(W <= bed, "Keilbreite groesser als Druckbett: split=true oder Display-Spiel pruefen");
assert(box_ok(disp_u0+plate_y0, disp_u0+plate_y0+plate_h, lip_gl, d_plate, clr),
       "Display-Modul kollidiert mit Wand");
assert(box_ok(fu(y_hole[0])-tab_d/2, fu(y_hole[1])+tab_d/2, tab_d_lo, tab_d_hi, 0.5),
       "Displaylaschen kollidieren mit Wand");
assert(box_ok(pi_u_lo, pi_u_hi, pi_d_lo, pi_top_d, clr), "Pi kollidiert mit Wand");
assert(box_ok(pi_u_lo, pi_u_hi, pi_d_lo, hat_top_d, clr), "HAT/Pi-Stapel passt nicht in den Keil");
assert(inside(conn_tip_y, conn_tip_z, clr), "Buchsenkoerper ragt in die Wand");
adapter_u0 = pi_u_hi - adapter_u_off;   // untere Kante des Adapters (u)
usba_plug_u0 = u_hc - pi_w/2 + usba_pi_py;
pi_xmax = X_hc + (pi_hole_x/2 + hole_px);
assert(usbc_xmin >= pi_xmax + 1 && usbc_x + usbc_flange_w/2 + 2 <= W/2 - wall, "USB-C-Buchse kollidiert in X");
assert(inside(usbc_tip_y, usbc_tip_z, clr), "USB-C-Koerper ragt in die Wand");
assert(box_ok(pi_u_lo-12, pi_u_lo, pi_d_lo, pi_d_lo+pi_pcb+usbc_plug_len, clr), "90-Grad-Stecker am Pi passt nicht");
assert(box_ok(adapter_u0, adapter_u0+adapter_w, adapter_d0, adapter_d0+adapter_h, clr), "USB-Audio-Adapter passt nicht in den Keil");
assert(adapter_u0 >= usba_plug_u0 + usba_plug_w/2 + 1, "Adapter und USB-A-Stecker ueberlappen");
assert(box_ok(usba_plug_u0-usba_plug_w/2, usba_plug_u0+usba_plug_w/2, pi_d_lo+pi_pcb, pi_d_lo+pi_pcb+usba_plug_h+1, clr), "USB-A-Stecker passt nicht");
assert(pi_xmin - 1 - adapter_l >= -(W/2-wall) + 1 && rnd_x[1] + rnd_body_d/2 < pi_xmin, "Adapter ausserhalb X");
assert(inside((b-c/2) - (wall+audio_body_depth)*sin(45), (c/2) + (wall+audio_body_depth)*sin(45), clr), "Klinkenbuchse ragt in die Wand");
assert(audio_x + audio_nut_d/2 + 1 <= pi_xmin && audio_x - audio_nut_d/2 >= rnd_x[1] + rnd_pocket/2 + 2, "Klinkenbuchse kollidiert in X");
assert(usba_y + usba_flange_h/2 + 4 <= b - wall && usba_y - (usba_flange_h+8)/2 > 0
       && usba_y + usba_flange_h/2 + 4 - (usba_z - usba_flange_w/2 - 4) <= (b-c) - 1, "USB-A-Pad ausserhalb der Kontur");
assert(uy_d(usba_y, usba_z+usba_flange_w/2+4) >= fd + 0.5, "USB-A-Pad liegt im Falzbereich");
assert(usba_in + usba_body_len < W/2 - (X_hc+(pi_hole_x/2+hole_px)) - 10, "USB-A-Koerper reicht in den Pi-Bereich");
assert(conn_xmax + 1 <= pi_xmin, "Buchsen kollidieren in X mit Pi-Platine");
assert(b >= 0 && h <= bed && (split || W <= bed), "Teil passt nicht aufs Bett");
echo(str("Keil: D=", D, " Basis b=", b, " Hoehe h=", h, " Breite W=", W));
echo(str("Stapel: Pi-Unterseite d=", pi_d_lo, " HAT-Oberseite d=", hat_top_d,
         " Pi u=[", pi_u_lo, ",", pi_u_hi, "] X_hc=", X_hc, " pi_xmin=", pi_xmin));
echo(str("Steckerlaenge frei: ", plug_len_free, " mm; Buchsenkoerper-Spitze (y,z)=(", conn_tip_y, ",", conn_tip_z, ")"));

// =====================================================================
// Grundkoerper
// =====================================================================
big = 800;
module tri2d() polygon([[0,0],[b-c,0],[b,c],[b,h]]);
// Keilprisma (Aussenform); inset verkleinert alle Seiten
module prism(inset=0)
  translate([-(W/2-inset),0,0]) rotate([90,0,90])
    linear_extrude(height=W-2*inset) offset(delta=-inset) tri2d();
// Lokales Flaechensystem: x=X, y=u entlang der Flaeche, z=w (Normale nach aussen, Tiefe d = -w)
module lf() rotate([theta,0,0]) children();
// Bereich lo<=d<=hi (Tiefe hinter der Front)
module slab_d(lo,hi) lf() translate([-big,-big,-hi]) cube([2*big,2*big,hi-lo]);
// Fasen-System: z nach innen (senkrecht zur Fase), y entlang der Fase
module xcyl(x0,x1,d0,d1) translate([x0,0,0]) rotate([0,90,0]) cylinder(d1=d0,d2=d1,h=x1-x0);
module cf() translate([0,b-c/2,c/2]) rotate([45,0,0]) children();

// ---------------- Rahmen ---------------------------------------------
pocket_w = glass_w + 2*pocket_c; pocket_h = glass_h + 2*pocket_c;
win_w = glass_w - 2*lip_e; win_h = glass_h - 2*lip_e;

module tab_feature(X,u) {
  s = X > 0 ? 1 : -1;
  xa = s > 0 ? fx(plate_x0+plate_w)+0.6 : -(W/2-wall)-0.01;
  xb = s > 0 ? (W/2-wall)+0.01          : fx(plate_x0)-0.6;
  lf() {
    translate([xa, u-tab_d/2, -tab_d_hi]) cube([xb-xa, tab_d, tab_d_hi-face_t+0.01]);
    hull() {
      translate([X,u,-tab_d_hi]) cylinder(d=tab_d, h=tab_t);
      translate([s>0?xa:xb-0.01, u-tab_d/2, -tab_d_hi]) cube([0.01, tab_d, tab_t]);
    }
  }
}
module frame_features() {
  for (xf = x_hole, yf = y_hole) tab_feature(fx(xf), fu(yf));
  for (s=[-1,1], u=screw_u) lf()
    translate([s*(W/2-wall) - s*boss_len*0 - (s>0?boss_len:0), u, -screw_d])
      rotate([0,90,0]) cylinder(d=boss_d, h=boss_len+0.01);
}
module frame_holes() {
  for (xf = x_hole, yf = y_hole) lf() translate([fx(xf), fu(yf), -tab_d_hi-1]) cylinder(d=tab_hole, h=tab_t+2);
  for (s=[-1,1], u=screw_u) lf() {
    // Einsatzloch von innen, Durchgangsloch nach aussen (auch durch die Schalenhaut)
    x_in = s*(W/2-wall) - s*boss_len;
    translate([min(s*(W/2-skin_t-tol-1.0), s*(W/2-skin_t-tol)), u, -screw_d]) rotate([0,90,0]) cylinder(d=boss_d-0.6, h=1.0+0.01);   // Relief fuer Passscheibe der Schale
    translate([min(x_in, x_in + s*ins_len), u, -screw_d]) rotate([0,90,0]) cylinder(d=ins_d, h=ins_len+0.01);
    translate([min(x_in+s*ins_len-s*0.01, s*(W/2+1)), u, -screw_d]) rotate([0,90,0])
      cylinder(d=m3_d, h=abs(s*(W/2+1) - (x_in+s*ins_len)) + 0.02);
  }
  // Fenster und Glastasche
  lf() {
    if (front_lip) translate([-win_w/2, disp_u0+lip, -lip_t-0.01]) cube([win_w, win_h, lip_t+1]);
    // Glastasche: mit Lippe von hinten, ohne Lippe durchgehend (Glas buendig mit der Front)
    translate([-pocket_w/2, disp_u0-pocket_c, -face_t-0.02]) cube([pocket_w, pocket_h, face_t-lip_t_e+0.02+(front_lip?0:1)]);
  }
}
module frame_body() {
  union() {
    intersection() { prism(0); slab_d(-1, fd-lap); }
    intersection() { prism(skin_t+tol); slab_d(fd-lap, fd); }
  }
}
module frame_cavity() intersection() { prism(wall); slab_d(face_t-1, fd+1); }

// Spleissplatte (nur bei split)
sp_w = 28; sp_l = 14; sp_pad = 6; sp_t = 3;
module frame_pads() lf() for (s=[-1,1])
  translate([s>0?0.15:-0.15-sp_w/2+0.0, 0, 0]) {}
module frame_splice_pads(side) {   // side -1 = linke Haelfte, +1 = rechte
  u = disp_u0 + glass_h + 14;     // oberer Rand ueber dem Display
  lf() translate([side>0 ? 0.15 : -0.15-sp_w/2, u-sp_l/2, -face_t-sp_pad]) cube([sp_w/2, sp_l, sp_pad+0.01]);
}
module frame_splice_holes() lf() { u = disp_u0 + glass_h + 14;
  for (x=[-sp_w/4, sp_w/4]) translate([x, u, -face_t-sp_pad-1]) cylinder(d=ins_d, h=ins_len+1); }
module shell_splice_pads(side) {
  for (y0=[45]) translate([side>0?0.15:-0.15-sp_w/2, y0-sp_l/2, wall-0.01]) cube([sp_w/2, sp_l, sp_pad+0.01]);
  translate([side>0?0.15:-0.15-sp_w/2, b-wall-sp_pad, 47-sp_l/2]) cube([sp_w/2, sp_pad+0.01, sp_l]);
}
module shell_splice_holes() {
  for (x=[-sp_w/4, sp_w/4]) {
    translate([x, 45, wall+sp_pad-ins_len]) cylinder(d=ins_d, h=ins_len+1);
    translate([x, b-wall-sp_pad-1, 47]) rotate([-90,0,0]) cylinder(d=ins_d, h=ins_len+1);
  }
}
module splice_plate() difference() {
  translate([-sp_w/2,-sp_l/2,0]) cube([sp_w, sp_l, sp_t]);
  for (x=[-sp_w/4, sp_w/4]) translate([x,0,-1]) cylinder(d=m3_d, h=sp_t+2);
}

module frame_solid() {
  difference() {
    union() {
      difference() { frame_body(); frame_cavity(); }
      frame_features();
      if (split) { frame_splice_pads(-1); frame_splice_pads(1); }
    }
    frame_holes();
    if (split) frame_splice_holes();
  }
}

// ---------------- Schale ---------------------------------------------
module vslot(y,z,len,dir,x_side) { // Luftschlitz in Seitenwand
  translate([x_side*(W/2-wall/2), y, z]) 
    cube([wall+2, dir=="y" ? len : 3, dir=="z" ? len : 3], center=true);
}
module vent_cuts() {
  // Seitenwand -X (niedrig, beide Positionen): vertikal in Pos.1 (z) und vertikal in Pos.2 (y)
  for (y=[70,76,82]) vslot(y, 37, 18, "z", -1);
  for (z=[48,56,64]) vslot(77, z, 22, "y", -1);
  // Seitenwand +X (hoch): Pos.1 (z) nahe oben hinten, Pos.2 (y) nahe vorn
  for (u=[112,120,128]) vslot(uy(u,32), uz(u,32), 14, "z", 1);
  for (z=[22,30,38]) vslot(48, z, 14, "y", 1);
  // Pi-CPU: Boden/Rueckwand ueber dem SoC (X ~ CPU)
  for (x=[X_hc-10, X_hc, X_hc+10]) {
    translate([x, 45, wall/2]) cube([3, 16, wall+2], center=true);
    translate([x, b-wall/2, 88]) cube([3, wall+2, 16], center=true);
  }
}
module feet_cuts() {
  for (x=foot_n_x, y=foot_base_y) translate([x,y,-1]) cylinder(d=foot_d, h=foot_depth+1);
  for (x=foot_n_x, z=foot_back_z) translate([x,b-foot_depth,z]) rotate([-90,0,0]) cylinder(d=foot_d, h=foot_depth+1);
}
module conn_pads() cf() {
  for (x=rnd_x) translate([x-(rnd_pocket+4)/2, -(rnd_pocket+4)/2, wall-0.01]) cube([rnd_pocket+4, rnd_pocket+4, conn_recess+0.01]);
  translate([usbc_x-(usbc_flange_w+8)/2, -(usbc_flange_h+8)/2, wall-0.01]) cube([usbc_flange_w+8, usbc_flange_h+8, usbc_flange_t+0.01]);
  if (keystone) translate([ks_x-(ks_w+6)/2, -(ks_h+6)/2, wall-0.01]) cube([ks_w+6, ks_h+6, conn_recess+0.01]);
}
module conn_cuts() cf() {
  for (x=rnd_x) {
    translate([x-rnd_pocket/2, -rnd_pocket/2, -1]) cube([rnd_pocket, rnd_pocket, conn_recess+1]);
    translate([x,0,-1]) cylinder(d=rnd_hole, h=conn_in+2);
    for (s=[-1,1]) translate([x+s*rnd_sp/2,0,-1]) cylinder(d=conn_screw, h=conn_in+2, $fn=20);
  }
  // USB-C Flanschbuchse: buendige Aussparung, Koerperausschnitt, 2 Schraubenloecher (+ Muttertasche)
  translate([usbc_x-(usbc_flange_w+0.4)/2, -(usbc_flange_h+0.4)/2, -1]) cube([usbc_flange_w+0.4, usbc_flange_h+0.4, usbc_flange_t+1]);
  translate([usbc_x-usbc_body_w/2, -usbc_body_h/2, -1]) cube([usbc_body_w, usbc_body_h, usbc_in+2]);
  for (sx=[-1,1]) translate([usbc_x+sx*usbc_screw_spacing/2,0,-1]) {
    cylinder(d=usbc_mount=="tap" ? 2.2 : usbc_screw_d, h=usbc_in+2, $fn=20);
    if (usbc_mount=="nut") translate([0,0,usbc_in+1-2.0]) cylinder(d=5.8, h=3, $fn=6);
  }
  if (keystone) translate([ks_x-ks_w/2, -ks_h/2, -1]) cube([ks_w, ks_h, conn_in+2]);
}
// Kabelclips fuer das 30-cm-USB-C-Kabel: offene Ringe auf der Bodenplatte innen, Achse in X
module cable_clips() for (x=clip_x) translate([x, 44, wall-0.01]) {
  translate([-3,-5,0]) cube([6,10,5]);
  difference() {
    translate([0,0,8]) rotate([0,90,0]) cylinder(d=13, h=6, center=true);
    translate([0,0,8]) rotate([0,90,0]) cylinder(d=7, h=8, center=true);
    translate([0,0,12]) cube([8,3.5,10], center=true);   // Einlegeschlitz oben
  }
}
// USB-A-Flanschbuchse auf der +X-Seitenwand: Pad innen, Aussparung aussen, Koerperausschnitt, 2 Schrauben
usba_in = usba_flange_t + wall;
module usba_pad() translate([W/2-wall-usba_flange_t+0.01, usba_y-(usba_flange_h+8)/2, usba_z-(usba_flange_w+8)/2])
  cube([usba_flange_t, usba_flange_h+8, usba_flange_w+8]);
module usba_cuts() {
  translate([W/2-usba_flange_t, usba_y-(usba_flange_h+0.4)/2, usba_z-(usba_flange_w+0.4)/2]) cube([usba_flange_t+1, usba_flange_h+0.4, usba_flange_w+0.4]);
  translate([W/2-usba_in-1, usba_y-usba_body_h/2, usba_z-usba_body_w/2]) cube([usba_in+2, usba_body_h, usba_body_w]);
  for (sz=[-1,1]) translate([W/2-usba_in-1, usba_y, usba_z+sz*usba_screw_spacing/2]) rotate([0,90,0]) {
    cylinder(d=usba_mount=="tap" ? 2.5 : usba_screw_d, h=usba_in+2, $fn=20);
    if (usba_mount=="nut") cylinder(d=6.4, h=2.6, $fn=6);
  }
}
module audio_cuts() cf() translate([audio_x,0,-1]) cylinder(d=audio_hole_d, h=wall+2, $fn=24);
module shell_solid() {
  difference() {
    union() {
      difference() { intersection() { prism(0); slab_d(fd, big); } prism(wall); }
      intersection() { difference() { prism(0); prism(skin_t); } slab_d(fd-lap+0.3, fd); }
      conn_pads();
      cable_clips();
      usba_pad();
      for (s=[-1,1], u=screw_u) lf() translate([s>0?W/2-skin_t-pad_t:-(W/2-skin_t), u, -screw_d]) rotate([0,90,0]) cylinder(d=boss_d-1.2, h=pad_t+0.01);
      if (split) { shell_splice_pads(-1); shell_splice_pads(1); }
    }
    conn_cuts();
    usba_cuts();
    audio_cuts();
    feet_cuts();
    vent_cuts();
    // M3-Loecher in der Haut
    for (s=[-1,1], u=screw_u) lf() translate([0, u, -screw_d]) {
      // Durchgang plus Senkung (90 Grad, Kopf 6.4) buendig in der verstaerkten Haut
      if (s>0) xcyl(W/2-4, W/2+1, m3_d, m3_d); else xcyl(-W/2-1, -W/2+4, m3_d, m3_d);
      if (s>0) { xcyl(W/2-csk_h, W/2, m3_d, csk_d); xcyl(W/2, W/2+1, csk_d, csk_d); }
      else     { xcyl(-W/2, -W/2+csk_h, csk_d, m3_d); xcyl(-W/2-1, -W/2, csk_d, csk_d); }
    }
    if (split) shell_splice_holes();
  }
}

// ---------------------------------------------------------------------
// Platzhalter fuer die Baugruppen (nur Ansicht, nicht gedruckt)
// ---------------------------------------------------------------------
module pi_xf() // Pi-Koordinaten (px,py,pz ab Platinenunterseite) -> Flaechensystem
  multmatrix([[-1,0,0,X_hc+pi_l/2*0+(pi_hole_x/2+hole_px)],
              [0,1,0,u_hc-pi_w/2],
              [0,0,-1,-pi_d_lo],[0,0,0,1]]) children();
module display_model() lf() {
  color([0.05,0.06,0.10,1]) translate([-glass_w/2, disp_u0, -lip_gl]) cube([glass_w, glass_h, glass_t]);
  color([0.10,0.30,0.45,0.6]) translate([-act_w/2, disp_u0+(glass_h-act_h)/2, -lip_gl-0.01]) cube([act_w, act_h, 0.05]);
  color([0.75,0.75,0.80,0.45]) translate([fx(plate_x0), disp_u0+plate_y0, -d_plate]) cube([plate_w, plate_h, d_plate-lip_gl]);
  color([0.2,0.2,0.2,0.8]) translate([fx(plate_x0+plate_w-dsi_xb)-3, fu(plate_y0+dsi_yp)-7, -d_plate-2]) cube([6,14,2]);
  color([0.9,0.7,0.1,0.8]) translate([fx(plate_x0+plate_w-dsi_xb)-3, fu(plate_y0+pwr_yp)-3, -d_plate-2]) cube([6,6,2]);
}
module pi_model() lf() pi_xf() {
  color([0.1,0.55,0.25,1]) cube([pi_l, pi_w, pi_pcb]);
  color([0.8,0.8,0.85,1]) { translate([64,2,pi_pcb]) cube([21,16,pi_h-pi_pcb-3]);
                              translate([66,20,pi_pcb]) cube([19,15,pi_h-pi_pcb]);
                              translate([66,37,pi_pcb]) cube([19,15,pi_h-pi_pcb]); }
  color([0.5,0.5,0.5,0.8]) translate([22,19,pi_pcb]) cube([14,14,3]);
  color([0.1,0.1,0.1,0.8]) translate([7,50,pi_pcb]) cube([51,5,8.5]);
}
module hat_model() lf() pi_xf() {
  color([0.1,0.2,0.7,1]) translate([0,0,pi_pcb+hat_stack]) cube([hat_l, hat_w, hat_pcb]);
  color([0.4,0.6,1.0,0.45]) translate([0,0,pi_pcb+hat_stack+hat_pcb]) cube([hat_l, hat_w, hat_h-hat_stack-hat_pcb]);
}
module standoffs_model() lf() pi_xf() color([0.85,0.7,0.2]) 
  for (x=[hole_px, hole_px+pi_hole_x], y=[hole_px, hole_px+pi_hole_y]) translate([x,y,-standoff]) cylinder(d=5, h=standoff, $fn=6);
module tabs_screws_model() {}
module connectors_model() cf() color([1,0.5,0.1,0.75]) {
  for (x=rnd_x) { translate([x-rnd_flange/2,-rnd_flange/2,conn_recess-0.5]) cube([rnd_flange,rnd_flange,1.5]);
    translate([x,0,conn_in]) cylinder(d=rnd_body_d, h=conn_depth); }
  translate([usbc_x-usbc_flange_w/2,-usbc_flange_h/2,0]) cube([usbc_flange_w,usbc_flange_h,usbc_flange_t]);
  translate([usbc_x-usbc_body_w/2,-usbc_body_h/2,usbc_in]) cube([usbc_body_w,usbc_body_h,usbc_body_len]);
}
module ribbon_zone() lf() color([1,0.4,0,0.25])
  translate([X_hc+(pi_hole_x/2+hole_px)+1, u_hc-20, -pi_top_d]) cube([fx(plate_x0+plate_w-dsi_xb)+6-(X_hc+(pi_hole_x/2+hole_px)+1), 40, pi_top_d-d_plate]);

module usbc_plug_model() lf() pi_xf() color([0.2,0.2,0.2,0.8]) {   // reservierter Raum 90-Grad-Stecker (Kabel weg vom Display)
  translate([usbc_pi_px-6, -12, pi_pcb]) cube([12, 12, usbc_plug_t]);
  translate([usbc_pi_px-4, -12, pi_pcb]) cube([8, 8, usbc_plug_len]);
}
module audio_model() cf() color([0.3,0.3,0.35]) translate([audio_x,0,wall]) {
  cylinder(d=audio_nut_d, h=3); cylinder(d=audio_hole_d+1, h=audio_body_depth); }
module usba_model() color([1,0.5,0.1,1]) {
  translate([W/2-usba_flange_t, usba_y-usba_flange_h/2, usba_z-usba_flange_w/2]) cube([usba_flange_t, usba_flange_h, usba_flange_w]);
  translate([W/2-usba_in-usba_body_len, usba_y-usba_body_h/2+0.0, usba_z-usba_body_w/2]) cube([usba_body_len+usba_in-usba_flange_t, usba_body_h, usba_body_w]);
}
usba_u0 = u_hc - pi_w/2 + usba_pi_py;
usba_d0 = pi_d_lo + pi_pcb + 0.5;
adapter_u_c = pi_u_hi - adapter_u_off + adapter_w/2 - adapter_w/2;
module reserve_model() lf() {
  // gerader USB-A-Stecker (40 mm ab Pi-Kante)
  color([0.9,0.2,0.2,1]) translate([pi_xmin-usba_plug_len, usba_u0-usba_plug_w/2, -(usba_d0+usba_plug_h)]) cube([usba_plug_len, usba_plug_w, usba_plug_h]);
  // USB-Audio-Adapter
  color([0.6,0.2,0.8,1]) translate([pi_xmin-1-adapter_l, adapter_u0, -(adapter_d0+adapter_h)]) cube([adapter_l, adapter_w, adapter_h]);
}
module internals() { usbc_plug_model(); reserve_model(); audio_model(); usba_model(); display_model(); pi_model(); hat_model(); standoffs_model(); ribbon_zone(); }
module along_n(s) translate([0,-s*sin(theta), s*cos(theta)]) children();
solid_view = true;
module shells_col() {
  color([0.55,0.70,0.85,solid_view?1:0.30]) frame_solid();
  color([0.85,0.87,0.9,solid_view?1:0.22]) shell_solid();
}
module assembly() { shells_col(); internals(); connectors_model(); }
module exploded() {
  along_n(170) color([0.85,0.87,0.9,0.5]) frame_solid();
  along_n(110) display_model();
  along_n(55) { pi_model(); hat_model(); standoffs_model(); }
  color([0.85,0.87,0.9,0.45]) shell_solid(); connectors_model();
  translate([0,0,0]) {}
}
module pose2() translate([0,0,b]) rotate([-90,0,0]) children();
module clipx(x) intersection() { children(); translate([x,-big/2,-big/2]) cube(big); }   // behaelt X>=x, Blick von -X (rotz=270)

// Druckausrichtung
module frame_print() translate([W/2,D,0]) rotate([180,0,0]) rotate([-theta,0,0]) frame_solid();
module shell_print() translate([W/2,0,b]) rotate([-90,0,0]) shell_solid();
module half(sd) intersection() { children(); translate([sd>0?0:-big, -big, -big]) translate([0,0,0]) cube([big,2*big,2*big]); }

if (part=="assembly") assembly();
else if (part=="assembly30") pose2() assembly();
else if (part=="exploded") exploded();
else if (part=="rear") assembly();
else if (part=="section") clipx(X_hc) assembly();
else if (part=="cutaway") clipx(-112) assembly();
else if (part=="section_conn") clipx(usbc_x) assembly();
else if (part=="frame") frame_solid();
else if (part=="shell") shell_solid();
else if (part=="frame_print") frame_print();
else if (part=="shell_print") shell_print();
else if (part=="frame_print_L") half(-1) frame_print_split();
else if (part=="frame_print_R") half(1) frame_print_split();
else if (part=="shell_print_L") half(-1) shell_print_split();
else if (part=="shell_print_R") half(1) shell_print_split();
else if (part=="splice_print") splice_plate();
else assert(false, "unbekanntes part");

module frame_print_split() translate([0,D,0]) rotate([180,0,0]) rotate([-theta,0,0]) frame_solid();
module shell_print_split() translate([0,0,b]) rotate([-90,0,0]) shell_solid();
