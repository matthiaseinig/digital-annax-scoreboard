// =====================================================================
// StadionUhr Controller-Gehaeuse v3 (rahmenlos, Glas schwebt)
// Waveshare 10.1-DSI-TOUCH-A + Raspberry Pi 4 + HAT + Buchsen. OpenSCAD 2021.01, Masse in mm.
// v2 (Keilgehaeuse mit Frontrahmen) liegt unveraendert in enclosure_v2.scad.
// Export: openscad -D 'part="shell_print"' -o stl/shell_print.stl enclosure.scad
// part: assembly | assembly30 | exploded | cutaway | cutaway30 | rear | side | side30
//       ring_print | shell_print | tray | lid | audio_stop | tpu_foot
// Koordinaten (Position 1): X quer, Y nach hinten, Z nach oben; Standflaeche z=0 (Gummifuesse stehen darunter).
// Flaechensystem lf(): x quer, u entlang der Glasflaeche (0 = Glasunterkante), Tiefe d hinter der Glasfront.
// =====================================================================
part  = "assembly";

// ---------------- Allgemein ------------------------------------------
theta    = 60;    // Winkel Displayflaeche zur Standflaeche (Position 1); Position 2 = 90-theta
wall     = 2.5;   // Wandstaerke
margin   = 3;     // Schale liegt in Normalenansicht mindestens so weit innerhalb des Glasrandes (4 geht nicht: Eckschrauben der Platte liegen nur 3 mm vom Glasrand)
draft    = 12;    // Entformschraege der Seitenwaende nach hinten (Grad), beginnt hinter dem Montagering
draft_tb = 0;     // Schraege oben/unten (0: Schraubenkopf-Taschen an den Ecken brauchen senkrechte Waende)
float_h  = 10;    // Glasunterkante ueber dem Tisch (Position 1, inkl. Gummifuss)
bed      = 256;   // Bambu Lab A1: 256 x 256 x 256
tol      = 0.2;   // Passungsspiel
clr      = 1.0;   // Mindestabstand Einbauten zur Innenwand
$fn      = 36;

// ---------------- Display Waveshare 10.1-DSI-TOUCH-A (Zeichnung) -------
glass_w = 239; glass_h = 147; glass_t = 1.1;
mod_t   = 10.8;                       // Glasfront bis Rueckseite Rueckplatte
act_w = 217.18; act_h = 135.96;
plate_w = 230.70; plate_h = 145.10;
plate_x0 = 7.67;                      // Rand Glas -> Rueckplatte (Frontansicht links; Spiegelung pruefen, siehe README)
hole_dx = 218.10; hole_dy = 133.00;   // M2.5 Eckloecher
hole_in_x = 6.30; hole_in_y = 6.05;   // Lochmitte ab Plattenkante
pi_hole_x = 58; pi_hole_y = 49;
dsi_xb = 47.1; dsi_yp = 53.25;        // DSI-Buchse auf der Platte
screw_len = 6;                        // M2.5 x 6 Senkkopf (Kreuzschlitz, 90 Grad, schwarz)
cs_head_d = 5.0;                      // Senkkopfdurchmesser
screw_in_plate = 3;                   // max. Einschraubtiefe in die Rueckplatte (Gewindetiefe messen!)
boss_len = screw_len - screw_in_plate;   // Sitzdicke des Senkkopfs im Ring = 3
boss_d   = 7;
head_pocket = cs_head_d + 0.2;       // Kopf muss von hinten durch die Tasche passen
min_skin = 0.8;                       // Mindest-Restwand an den Kopftaschen

// ---------------- Montagering + Rueckschale -----------------------------
ring_t = 14;      // Tiefe des Montagerings (d_f bis Trennebene)
band   = 8;       // Zunge des Rings innerhalb der Rueckschale
tg_t   = 2.5;     // Zungendicke
ins_d  = 4.1; ins_len = 4;     // M3 Gewindeeinsatz (Heat-Set M3 x 4, AD 5, Loch 4.0 bis 4.2); Schraube M3 x 5 Senkkopf
skirt_loc = 2.0;               // Wand unter dem Senkkopf an den Fugenschrauben (5 - 2.0 = 3 mm Eingriff)
ins25_d = 3.7; ins25_len = 4;  // M2.5 Einsatz (AD 3.5)
m3_d   = 3.4; csk_d = 6.0; csk_h = (csk_d-m3_d)/2;   // Senkkopf M3 90 Grad (Kopf 5.6 bis 6)
nut3_d = 6.4; nut3_h = 2.6; nut25_d = 5.8; nut25_h = 2.2;   // Sechskantmutter-Taschen
join_u = [40, 108];            // Lage der Verbindungsschrauben entlang u (je Seite)

// ---------------- Raspberry Pi 4 + HAT ---------------------------------
standoff = 6; pi_l = 85; pi_w = 56; pi_pcb = 1.6; pi_h = 17; hole_px = 3.5;
hat_l = 65; hat_w = 56; hat_h = 18; hat_stack = 11; hat_pcb = 1.6;
ribbon_len = 120; ribbon_r = 10;
usbc_pi_px = 11.2;            // Pi USB-C Position von der Platinenkante
usbc_plug_len = 25; usbc_plug_t = 8;
usba_pi_py = 29; usba_plug_len = 40; usba_plug_w = 14; usba_plug_h = 8;

// ---------------- Fase und Buchsen --------------------------------------
c = 22;           // Schenkel der 45-Grad-Fase unten hinten
b = 108;          // Gehaeusetiefe (Rueckwand y=b); aus Buchsen/Gewichtsraum bestimmt (Asserts)
rnd_hole = 16; rnd_flange = 28; rnd_sp = 24; rnd_body_d = 20; rnd_body_len = 30; rnd_x = [-58, -28];
usbc_flange_w = 24; usbc_flange_h = 10.2; usbc_flange_t = 5; usbc_body_w = 13.4; usbc_body_h = 7.5;
usbc_body_len = 35; usbc_screw_spacing = 19; usbc_screw_d = 2.7; usbc_x = 40;
// USB-A (nur zum gelegentlichen Einstecken eines Sticks 60 x 25 x 12): Seitenwand -X, vordere Haelfte, Annahmen bis gemessen
usba_flange_w = 37; usba_flange_h = 15; usba_flange_t = 4;   // Flansch 37 (entlang u) x 15 (entlang d) x 4
usba_body_w = 15; usba_body_h = 8; usba_body_len = 30; usba_screw_spacing = 30; usba_screw_d = 3.2;   // M3
usba_cable = 300; usba_side = -1; usba_u = 50; usba_d = 46;   // Lage in Flaechenkoordinaten (Seitenwand ist 12 Grad geneigt)
// UGREEN USB-Audio-Adapter (gemessen): Stadion 18 x 10, Laenge 40, Kragen 2.5 lang 16 x 8, Klinke mittig vorn
ad_w = 18; ad_h = 10; ad_l = 40; ad_col_l = 2.5; ad_col_w = 16; ad_col_h = 8;
ad_clr = 0.2;            // Passung der Huelse
ad_x = -86;
ad_cb_d = 13; ad_cb_t = 3;   // Senkung aussen fuer dicke 3.5-mm-Stecker
ad_hole_d = 8;               // Durchgang Klinkenstecker
ad_wall = ad_cb_t + wall;    // lokale Wandstaerke an der Klinke (Adapterstirn liegt daran)
ad_sl_t = 2.4;               // Huelsenwand
stop_t = 2;                  // Rueckhalter (separates Teil)

// ---------------- Gewichtsfach (flach, unter der Anzeige, vorn unten) ----
// Lochplatten (verzinkt, Handelsmass 200 x 60 x 2). Auf wplate_w gekuerzt, weil 60 mm Breite nicht passt (Asserts, README)
wplate_l = 200; wplate_w = 34; wplate_t = 2; wplate_count_max = 7; wplate_clr = 0.5;
wplate_mass_stock = 140;          // g je Platte 200 x 60 x 2 (Schaetzung des Eigners)
corner_notch = 7.5;              // Plattenecken werden um dieses Mass abgeschnitten (Schraubenposten)
tray_tw = 2.5;
tray_yf = 30;                    // Innenkante vorn (y)
tray_z0 = wall + 0.5 + tray_tw;  // Innenboden
tray_h  = wplate_count_max*wplate_t + wplate_clr;
tray_z1 = tray_z0 + tray_h;      // Innendecke (Deckelunterseite)
tray_yr = tray_yf + wplate_w + wplate_clr;
tray_xh = wplate_l/2 + wplate_clr; // Innenhalblaenge
lid_t = 2;                       // Senkkopf M3 x 5: 2 mm Deckel + 3 mm Eingriff
tray_diag = 0;

// ---------------- Fuesse -----------------------------------------------
foot_d = 12.7; foot_h = 3.5; foot_rec = 1.5;   // selbstklebende Bumper (z.B. 3M SJ5003), Mulde 1.5 tief
foot_prot = foot_h - foot_rec;
foot_x = [-88, 88]; foot_base_y = [34, 78]; foot_back_z = [30, 100];

// =====================================================================
// Abgeleitete Groessen
// =====================================================================
Z0     = float_h - foot_prot + glass_t*cos(theta);   // Glasunterkante (lf-Ursprung) in Z
function fx(xf) = xf - glass_w/2;
function Yt(u,d) = u*cos(theta) + d*sin(theta);
function Zt(u,d) = Z0 + u*sin(theta) - d*cos(theta);
function uu(y,z) = y*cos(theta) + (z-Z0)*sin(theta);
function dd(y,z) = y*sin(theta) - (z-Z0)*cos(theta);
tx = tan(draft); tu = tan(draft_tb);
hw0 = glass_w/2 - margin; u_lo = margin; u_hi = glass_h - margin;
d_f = mod_t; d_j = d_f + ring_t; d_far = 220;
plate_y0 = (glass_h - plate_h)/2;
hx = [fx(plate_x0+hole_in_x), fx(plate_x0+hole_in_x+hole_dx)];
hy = [plate_y0+hole_in_y, plate_y0+hole_in_y+hole_dy];
u_hc = glass_h/2;
X_hc = fx(plate_x0 + plate_w - (hole_in_x + 70.05 + pi_hole_x/2));
pi_d_lo = d_f + standoff;
hat_top_d = pi_d_lo + pi_pcb + hat_h;
pi_top_d  = pi_d_lo + pi_h;
pi_xmax = X_hc + pi_hole_x/2 + hole_px;  pi_xmin = pi_xmax - pi_l;
hat_xmin = pi_xmax - hat_l;
pi_u_lo = u_hc - pi_w/2; pi_u_hi = u_hc + pi_w/2;
s45 = sqrt(0.5);
W = glass_w - 2*margin;
function taper(d) = max(0, d - d_j);
// Punkt (Tischkoordinaten) im Hohlraum?
function pt_ok(x,y,z,cl) = let(u=uu(y,z), d=dd(y,z)) (z >= wall+cl-1e-6) && (y <= b-wall-cl+1e-6)
   && (y-z <= (b-c)-(wall+cl)*sqrt(2)+1e-6) && (abs(x) <= hw0-wall-cl-taper(d)*tx+1e-6)
   && (u >= u_lo+wall+cl+taper(d)*tu-1e-6) && (u <= u_hi-wall-cl-taper(d)*tu+1e-6) && (d >= d_f-1e-6);
function pt_lf(x,u,d,cl) = pt_ok(x, Yt(u,d), Zt(u,d), cl);
function box_lf(x0,x1,u0,u1,d0,d1,cl) = pt_lf(x0,u0,d0,cl) && pt_lf(x1,u0,d0,cl) && pt_lf(x0,u1,d0,cl) && pt_lf(x1,u1,d0,cl)
   && pt_lf(x0,u0,d1,cl) && pt_lf(x1,u0,d1,cl) && pt_lf(x0,u1,d1,cl) && pt_lf(x1,u1,d1,cl);
// Fasen-System cf: v entlang der Fase (hinten oben), w nach innen
function cf_y(v,w) = b - c/2 + (v-w)*s45;
function cf_z(v,w) = c/2 + (v+w)*s45;
function cf_ok(x0,x1,v0,v1,w0,w1,cl) = pt_ok(x0,cf_y(v0,w0),cf_z(v0,w0),cl) && pt_ok(x1,cf_y(v0,w0),cf_z(v0,w0),cl)
   && pt_ok(x0,cf_y(v1,w0),cf_z(v1,w0),cl) && pt_ok(x1,cf_y(v1,w0),cf_z(v1,w0),cl)
   && pt_ok(x0,cf_y(v0,w1),cf_z(v0,w1),cl) && pt_ok(x1,cf_y(v0,w1),cf_z(v0,w1),cl)
   && pt_ok(x0,cf_y(v1,w1),cf_z(v1,w1),cl) && pt_ok(x1,cf_y(v1,w1),cf_z(v1,w1),cl);
// Tiefe der Oberkante des Pi-Stapels bei x (0 = frei)
function stack_top(x) = (x >= hat_xmin-1 && x <= pi_xmax+1) ? hat_top_d : ((x >= pi_xmin-1 && x <= pi_xmax+1) ? pi_top_d : 0);
// Spitze eines Fasen-Koerpers (bis w1) muss hinter der Stapeloberkante liegen
function tip_clear(x0,x1,v0,v1,w1) = min([dd(cf_y(v0,w1),cf_z(v0,w1)), dd(cf_y(v1,w1),cf_z(v1,w1))])
   >= max(stack_top(x0), stack_top(x1), stack_top((x0+x1)/2)) + clr;

ad_in_w = ad_w + 2*ad_clr; ad_in_h = ad_h + 2*ad_clr;
ad_w0 = ad_wall;                 // Adapterstirn
ad_w1 = ad_wall + ad_l;          // Rueckseite Adapter (Schulter)
ad_w2 = ad_w1 + ad_col_l + stop_t;   // Ende Rueckhalter
usbc_in = usbc_flange_t + 5; usba_in = usba_flange_t + 5;   // 5 mm Material unter dem Flansch fuer die Einsaetze
function sp_pt(lx,ly,lz) = let(a=usba_side*(90+draft), xo=hw0-(usba_d-d_j)*tx)
  [usba_side*xo + lx*cos(a) + lz*sin(a), usba_u+ly, usba_d - (-lx*sin(a) + lz*cos(a))];   // (x, u, d)
function sp_ok() = min([for (lx=[-usba_body_h/2,usba_body_h/2], ly=[-usba_body_w/2,usba_body_w/2], lz=[-usba_in,-usba_in-usba_body_len]) pt_lf(sp_pt(lx,ly,lz)[0], sp_pt(lx,ly,lz)[1], sp_pt(lx,ly,lz)[2], 0.5) ? 1 : 0]) == 1;

// ---- Pruefungen ---------------------------------------------------------
sk_x = hw0 - max(abs(hx[0]), abs(hx[1])) - head_pocket/2;
sk_u = min(hy[0]-u_lo, u_hi-hy[1]) - head_pocket/2;
assert(sk_x >= min_skin && sk_u >= min_skin, "Restwand an den Kopftaschen zu duenn: margin verkleinern oder Taschen anpassen");
assert(W <= bed && glass_h-2*margin <= bed, "Schale passt nicht aufs Bett");
assert(box_lf(pi_xmin, pi_xmax, pi_u_lo, pi_u_hi, pi_d_lo, hat_top_d, clr), "Pi/HAT passt nicht");
usbc_px = pi_xmax - usbc_pi_px;
assert(box_lf(usbc_px-6, usbc_px+6, pi_u_lo-12, pi_u_lo, pi_d_lo+pi_pcb, pi_d_lo+pi_pcb+usbc_plug_len, clr), "90-Grad-USB-C-Stecker am Pi passt nicht");
assert(box_lf(pi_xmin-usba_plug_len, pi_xmin, pi_u_lo+usba_pi_py-usba_plug_w/2, pi_u_lo+usba_pi_py+usba_plug_w/2, pi_d_lo+pi_pcb, pi_d_lo+pi_pcb+usba_plug_h, clr), "USB-A-Stecker am Pi passt nicht");
dsi_xp = fx(plate_x0 + plate_w - dsi_xb);
assert(dsi_xp - pi_xmax >= 2*ribbon_r + 1, "DSI-Flachbandkabel: Platz neben dem Pi fuer Biegeradius zu klein");
assert(ribbon_len >= (dsi_xp - pi_xmax) + 40 + 30, "Flachbandkabel zu kurz");
assert(box_lf(dsi_xp-4, dsi_xp+4, u_hc-20, u_hc+20, d_f, pi_top_d, clr), "Flachbandkabel-Korridor passt nicht");
assert(sp_ok(), "USB-A-Koerper an der Seitenwand ragt in die Wand");
assert(usba_d - usba_flange_h/2 - 4 >= d_j + band + 0.5, "USB-A-Pad kollidiert mit der Ringzunge");
assert(usba_u - usba_flange_w/2 - 4 > 0 && usba_u + usba_flange_w/2 + 4 < u_hi - wall, "USB-A-Pad ausserhalb");
assert(sp_pt(0,0,-usba_in-usba_body_len)[0] < pi_xmin - 1, "USB-A-Koerper reicht in den Pi-Bereich");
for (x = rnd_x) {
  assert(cf_ok(x, x, -rnd_body_d/2, rnd_body_d/2, wall+0.5, wall+rnd_body_len, 0.5) && cf_ok(x-rnd_body_d/2, x+rnd_body_d/2, 0, 0, wall+0.5, wall+rnd_body_len, 0.5), "Rundbuchse ragt in die Wand");
  assert(tip_clear(x-rnd_body_d/2, x+rnd_body_d/2, -rnd_body_d/2, rnd_body_d/2, wall+rnd_body_len), "Rundbuchse kollidiert mit Pi-Stapel");
}
assert(cf_ok(usbc_x-usbc_body_w/2, usbc_x+usbc_body_w/2, -usbc_body_h/2, usbc_body_h/2, usbc_in, usbc_in+usbc_body_len, 0.5), "USB-C-Koerper ragt in die Wand");
assert(tip_clear(usbc_x-usbc_body_w/2, usbc_x+usbc_body_w/2, -usbc_body_h/2, usbc_body_h/2, usbc_in+usbc_body_len), "USB-C-Koerper kollidiert mit Pi-Stapel");
ad_ow = ad_in_w/2 + ad_sl_t; ad_oh = ad_in_h/2 + ad_sl_t;
assert(cf_ok(ad_x-ad_ow, ad_x+ad_ow, -ad_oh, ad_oh, ad_wall, ad_w2+ad_col_l+8, 0.5), "Audio-Huelse/Kabel ragt in die Wand");
assert(tip_clear(ad_x-ad_ow, ad_x+ad_ow, -ad_oh, ad_oh, ad_w2+8), "Audio-Adapter/Kabel kollidiert mit Pi-Stapel");
assert(ad_x+ad_ow <= rnd_x[0]-rnd_flange/2 - 1 && rnd_x[1]+rnd_flange/2 + 1 <= usbc_x-usbc_flange_w/2-4, "Buchsen kollidieren in x");
assert(rnd_flange/2 < c*sqrt(2)/2, "Flansch groesser als Fasenflaeche");
// Gewichtsfach: Ecken im Hohlraum und unter den Buchsenkoerpern (45-Grad-Huellkurve y+z)
tz_top = tray_z1 + lid_t;
function tray_ok() = pt_ok(-tray_xh-tray_tw,tray_yf-tray_tw,wall+0.5,0.5) && pt_ok(tray_xh+tray_tw,tray_yf-tray_tw,wall+0.5,0.5)
   && pt_ok(-tray_xh-tray_tw,tray_yr+tray_tw,wall+0.5,0.5) && pt_ok(tray_xh+tray_tw,tray_yr+tray_tw,wall+0.5,0.5)
   && pt_ok(-tray_xh-tray_tw,tray_yf-tray_tw,tz_top,0.5) && pt_ok(tray_xh+tray_tw,tray_yf-tray_tw,tz_top,0.5)
   && pt_ok(-tray_xh-tray_tw,tray_yr+tray_tw,tz_top,0.5) && pt_ok(tray_xh+tray_tw,tray_yr+tray_tw,tz_top,0.5);
assert(tray_ok(), "Gewichtsfach kollidiert mit der Wand");
env_round = (cf_y(0,0)+cf_z(0,0)) - rnd_body_d/2*sqrt(2);   // untere Huellkurve y+z der Rundbuchsen
assert(tray_yr + tray_tw + tz_top + 2 <= env_round, "Gewichtsfach kollidiert mit Buchsenkoerpern (plate_w/plate_count_max verkleinern)");
assert(dd(tray_yf-tray_tw, tz_top) >= d_f + 1, "Gewichtsfach kollidiert mit dem Display");
assert(Zt(pi_u_lo, pi_d_lo) - tz_top >= 2, "Gewichtsfach-Deckel kollidiert mit Pi");
echo(str("b=", b, " c=", c, " Gesamtbreite Glas=", glass_w, " Schalenbreite=", W));
echo(str("Pi x=[", pi_xmin, ",", pi_xmax, "] HAT-Oberkante d=", hat_top_d, " Haut x=", sk_x, " u=", sk_u));

// =====================================================================
// Grundformen
// =====================================================================
big = 800;
module lf() translate([0,0,Z0]) rotate([theta,0,0]) children();
module slab_d(lo,hi) lf() translate([-big,-big,-hi]) cube([2*big,2*big,hi-lo]);
module slice(d,ix,iu) lf() translate([-(hw0-ix), u_lo+iu, -d]) cube([2*(hw0-ix), (u_hi-u_lo)-2*iu, 0.01]);
// Keilkoerper mit Schraege ab d_j; ins = Einrueckung vom Aussenumriss
module frustum(ins) hull() {
  slice(d_f-2, ins, ins); slice(d_j, ins, ins);
  slice(d_far, ins+(d_far-d_j)*tx, ins+(d_far-d_j)*tu);
}
module wedge2d(off) offset(delta=-off) polygon([[-300,0],[b-c,0],[b,c],[b,400],[-300,400]]);
module wedge_cut(off) rotate([90,0,90]) linear_extrude(height=600, center=true) wedge2d(off);
module cf() translate([0,b-c/2,c/2]) rotate([45,0,0]) children();
module xcyl(x0,x1,d0,d1) translate([x0,0,0]) rotate([0,90,0]) cylinder(d1=d0,d2=d1,h=x1-x0);
module stadium(w,h) hull() for (s=[-1,1]) translate([s*(w-h)/2,0]) circle(d=h);

// =====================================================================
// Montagering (Tragrahmen)
// =====================================================================
module ring_outer() intersection() { frustum(0); slab_d(d_f, d_j); wedge_cut(0); }
module ring_cavity() hull() {
  slice(d_f-2, wall, wall); slice(d_j-(wall+tol+tg_t-wall), wall, wall); slice(d_j+0.01, wall+tol+tg_t, wall+tol+tg_t);
}
module ring_tongue() intersection() {
  difference() { frustum(wall+tol); frustum(wall+tol+tg_t); }
  slab_d(d_j-0.01, d_j+band); wedge_cut(wall+0.3);
}
module ring_bosses() intersection() {
  frustum(0);
  union() for (x=hx, u=hy) lf() translate([x,u,-(d_f+boss_len)]) cylinder(d=boss_d, h=boss_len+0.01);
}
module ring_ribs() for (s=[-1,1], u=join_u) {
  blk = [s*(hw0-wall-7), u-5.5, -(d_j+band-0.5)];
  intersection() {
    lf() translate([min(s*(hw0-wall-7), s*(hw0-wall+0.5)), u-5.5, -(d_j+band-0.5)]) cube([7.5, 11, d_j+band-0.5-d_f]);
    union() { intersection() { frustum(0); slab_d(d_f, d_j); } intersection() { frustum(wall+tol); slab_d(d_j-0.01, d_j+band); } }
  }
}
function ins_xo(dm) = hw0 - wall - tol - (dm-d_j)*tx;
ins_dm = d_j + band/2;
module ring_holes() {
  for (x=hx, u=hy) lf() {
    translate([x,u,-(d_f+boss_len)-0.01]) cylinder(d=head_pocket, h=band+ring_t+5);       // Kopftasche bis offen
    translate([x,u,-d_f-1]) cylinder(d=2.8, h=boss_len+1.1);                           // M2.5 Durchgang
    translate([x,u,-(d_f+boss_len)]) cylinder(d1=head_pocket, d2=2.8, h=(head_pocket-2.8)/2);   // Senkung (Kopf buendig)
  }
  for (s=[-1,1], u=join_u) lf() translate([s>0 ? pad_x(1)-ins_len-2 : -pad_x(1)-0.5, u, -ins_dm])
    rotate([0,90,0]) cylinder(d=ins_d, h=ins_len+2.5);
}
function pad_x(s) = hw0-(ins_dm-d_j)*tx - skirt_loc - 0.1;
module ring_pads() for (s=[-1,1], u=join_u) lf() translate([0,u,-ins_dm])
  { if (s>0) xcyl(ins_xo(ins_dm)-1, pad_x(1), 9, 9); else xcyl(-pad_x(1), -ins_xo(ins_dm)+1, 9, 9); }
module ring_solid() difference() {
  union() { difference() { ring_outer(); ring_cavity(); } ring_bosses(); ring_ribs(); ring_tongue(); ring_pads(); }
  ring_holes();
}

// =====================================================================
// Rueckschale
// =====================================================================
module shell_outer() intersection() { frustum(0); wedge_cut(0); slab_d(d_j, big); }
module shell_cavity() intersection() { frustum(wall); wedge_cut(wall); slab_d(d_j-1, big); }

module conn_pads() cf() {
  for (x=rnd_x) translate([x-rnd_flange/2-1.5, -rnd_flange/2-1.5, wall-0.01]) cube([rnd_flange+3, rnd_flange+3, 3.2]);
  translate([usbc_x-(usbc_flange_w+8)/2, -(usbc_flange_h+8)/2, wall-0.01]) cube([usbc_flange_w+8, usbc_flange_h+8, usbc_flange_t+0.01]);
  // Audio: lokale Verstaerkung der Wand auf ad_wall, Huelse, Rueckhalter-Laschen
  translate([ad_x,0,wall-0.01]) linear_extrude(height=ad_wall-wall+0.01) offset(delta=ad_sl_t) stadium(ad_in_w, ad_in_h);
  translate([ad_x,0,ad_wall]) linear_extrude(height=ad_l+ad_col_l) difference() {
    offset(delta=ad_sl_t) stadium(ad_in_w, ad_in_h);
    stadium(ad_in_w, ad_in_h);
  }
  for (s=[-1,1]) translate([ad_x+s*(ad_ow+2.2)-3.5, -4, ad_w1+ad_col_l-8]) cube([7,8,8]);   // Laschen fuer Rueckhalter
}
module conn_cuts() cf() {
  for (x=rnd_x) {
    translate([x,0,-1]) cylinder(d=rnd_hole, h=wall+4);
    for (s=[-1,1]) translate([x+s*rnd_sp/2,0,-1]) cylinder(d=ins_d, h=ins_len+1.6, $fn=20);
  }
  translate([usbc_x-(usbc_flange_w+0.4)/2, -(usbc_flange_h+0.4)/2, -1]) cube([usbc_flange_w+0.4, usbc_flange_h+0.4, usbc_flange_t+1]);
  translate([usbc_x-usbc_body_w/2, -usbc_body_h/2, -1]) cube([usbc_body_w, usbc_body_h, usbc_in+2]);
  for (s=[-1,1]) translate([usbc_x+s*usbc_screw_spacing/2,0,usbc_flange_t-0.01]) cylinder(d=ins25_d, h=ins25_len+1, $fn=20);
  // Audio: Senkung aussen, Durchgang, Huelsenraum
  translate([ad_x,0,-1]) cylinder(d=ad_cb_d, h=ad_cb_t+1);
  translate([ad_x,0,-1]) cylinder(d=ad_hole_d, h=ad_wall+2);
  translate([ad_x,0,ad_wall]) linear_extrude(height=ad_l+ad_col_l+0.01) stadium(ad_in_w, ad_in_h);
  for (s=[-1,1]) translate([ad_x+s*(ad_ow+2.2),0,ad_w1+ad_col_l-ins25_len-2]) cylinder(d=ins25_d, h=ins25_len+2.5, $fn=16);
}
module foot_cuts() {
  for (x=foot_x, y=foot_base_y) translate([x,y,-1]) cylinder(d=foot_d+0.3, h=foot_rec+1);
  for (x=foot_x, z=foot_back_z) translate([x,b-foot_rec,z]) rotate([-90,0,0]) cylinder(d=foot_d+0.3, h=foot_rec+1);
}
// Lueftungsschlitze: Seitenwaende (Schlitze laengs u) und Rueckwand ueber dem CPU
module vent_cuts() {
  for (s=[-1,1], d=[40,48,56]) lf() translate([s*(hw0-20)-(s>0?0:25), 80, -d-1.5]) cube([25+0.01+20, 40, 3]);
  for (x=[X_hc-10, X_hc, X_hc+10]) translate([x-1.5, b-wall-1, 50]) cube([3, wall+2, 24]);
}
module sp() lf() translate([usba_side*(hw0-(usba_d-d_j)*tx), usba_u, -usba_d]) rotate([0, usba_side*(90+draft), 0]) children();
module usba_pad() sp() translate([-(usba_flange_h+8)/2, -(usba_flange_w+8)/2, -usba_in]) cube([usba_flange_h+8, usba_flange_w+8, usba_in-0.3]);
module usba_cuts() sp() {
  translate([-(usba_flange_h+0.4)/2, -(usba_flange_w+0.4)/2, -usba_flange_t]) cube([usba_flange_h+0.4, usba_flange_w+0.4, usba_flange_t+2]);
  translate([-(usba_body_h+0.4)/2, -(usba_body_w+0.4)/2, -usba_in-1]) cube([usba_body_h+0.4, usba_body_w+0.4, usba_in+2]);
  for (sy=[-1,1]) translate([0, sy*usba_screw_spacing/2, -usba_flange_t-ins_len-1]) cylinder(d=ins_d, h=ins_len+1.01, $fn=20);
}
module usba_model() sp() color([0.95,0.55,0.15]) {
  translate([-usba_flange_h/2, -usba_flange_w/2, -usba_flange_t]) cube([usba_flange_h, usba_flange_w, usba_flange_t]);
  translate([-usba_body_h/2, -usba_body_w/2, -usba_in-usba_body_len]) cube([usba_body_h, usba_body_w, usba_in+usba_body_len-usba_flange_t]);
}
module shell_solid() difference() {
  union() {
    difference() { shell_outer(); shell_cavity(); }
    intersection() { shell_outer(); conn_pads(); }
    intersection() { shell_outer(); usba_pad(); }
  }
  conn_cuts(); usba_cuts(); foot_cuts(); vent_cuts();
  // Verbindungsschrauben M3 Senkkopf in der Haut ueber der Zunge
  for (s=[-1,1], u=join_u) lf() {
    xo = hw0 - (ins_dm-d_j)*tx;
    translate([0,u,-ins_dm]) { if (s>0) { xcyl(xo-wall-1, xo+1, m3_d, m3_d); xcyl(xo-csk_h, xo, m3_d, csk_d); xcyl(xo, xo+1, csk_d, csk_d); xcyl(xo-wall-1, xo-skirt_loc, 9.6, 9.6); }
      else { xcyl(-xo-1, -xo+wall+1, m3_d, m3_d); xcyl(-xo, -xo+csk_h, csk_d, m3_d); xcyl(-xo-1, -xo, csk_d, csk_d); xcyl(-xo+skirt_loc, -xo+wall+1, 9.6, 9.6); } }
  }
}

// =====================================================================
// Gewichtsfaecher (Tischkoordinaten, extrudiert entlang x)
// =====================================================================
module tray_post_pos() { for (sx=[-1,1], py=[tray_yf+corner_notch/2, tray_yr-corner_notch/2]) children(sx*(tray_xh-corner_notch/2), py); }
module tray_solid() difference() {
  union() {
    translate([-tray_xh-tray_tw, tray_yf-tray_tw, wall+0.5]) cube([2*(tray_xh+tray_tw), tray_yr-tray_yf+2*tray_tw, tray_z1-(wall+0.5)]);
  }
  translate([-tray_xh, tray_yf, tray_z0]) cube([2*tray_xh, tray_yr-tray_yf, tray_h+1]);
  for (sx=[-1,1], py=[0,1]) ;
}
module tray_posts() for (sx=[-1,1], py=[tray_yf, tray_yr-corner_notch]) translate([sx*tray_xh - (sx>0?corner_notch:0), py, tray_z0-0.01]) cube([corner_notch, corner_notch, tray_h+0.01]);
module tray_full() difference() {
  union() { tray_solid(); tray_posts(); }
  for (sx=[-1,1], py=[tray_yf+corner_notch/2, tray_yr-corner_notch/2]) translate([sx*(tray_xh-corner_notch/2), py, tray_z1-ins_len-3]) cylinder(d=ins_d, h=ins_len+3.1);
}
module lid_solid() difference() {
  translate([-tray_xh-tray_tw, tray_yf-tray_tw, tray_z1]) cube([2*(tray_xh+tray_tw), tray_yr-tray_yf+2*tray_tw, lid_t]);
  for (sx=[-1,1], py=[tray_yf+corner_notch/2, tray_yr-corner_notch/2]) translate([sx*(tray_xh-corner_notch/2), py, tray_z1-1]) { cylinder(d=m3_d, h=lid_t+2);
    translate([0,0,lid_t-csk_h]) cylinder(d1=m3_d, d2=csk_d, h=csk_h+0.01); translate([0,0,lid_t]) cylinder(d=csk_d, h=1); }
}
module tray_print() translate([0,-(tray_yf-tray_tw),-(wall+0.5)]) tray_full();
module lid_print() translate([0,-(tray_yf-tray_tw),-tray_z1]) lid_solid();
module plates_model() color([0.62,0.64,0.68]) for (i=[0:wplate_count_max-1]) translate([-wplate_l/2, tray_yf+0.25, tray_z0+0.25+i*wplate_t]) cube([wplate_l, wplate_w, wplate_t-0.05]);

// Rueckhalter fuer Audio-Adapter (druckbar flach) und TPU-Fuss
module audio_stop_solid() difference() {
  union() {
    linear_extrude(height=stop_t) offset(delta=ad_sl_t) stadium(ad_in_w, ad_in_h);
    for (s=[-1,1]) translate([s*(ad_ow+2.2)-3.5,-4,0]) cube([7,8,stop_t]);
  }
  translate([0,0,-1]) linear_extrude(height=stop_t+2) union() { stadium(ad_col_w+0.4, ad_col_h+0.4); translate([-(ad_col_w+0.4)/2,-(ad_col_h+0.4)/2-6]) square([ad_col_w+0.4, 6]); }
  for (s=[-1,1]) translate([s*(ad_ow+2.2),0,-1]) cylinder(d=2.7, h=stop_t+2, $fn=16);
}
module tpu_foot_solid() {   // presst in die Mulde (Mulde = foot_d+0.3, Fuss +0.2 Presspassung), Kuppe ragt foot_prot heraus
  cylinder(d=foot_d+0.5, h=foot_rec);
  translate([0,0,foot_rec]) hull() { cylinder(d=foot_d, h=0.4); translate([0,0,foot_prot-0.4]) cylinder(d=foot_d-3, h=0.4); }
}

// =====================================================================
// Baugruppen fuer die Ansicht
// =====================================================================
col_shell = [0.11,0.11,0.12]; col_glass = [0.03,0.035,0.05];
module pi_xf() multmatrix([[-1,0,0,pi_xmax],[0,1,0,pi_u_lo],[0,0,-1,-pi_d_lo],[0,0,0,1]]) children();
module display_model() lf() {
  color(col_glass) translate([-glass_w/2, 0, -glass_t]) cube([glass_w, glass_h, glass_t]);
  color([0.05,0.09,0.16]) translate([-act_w/2, (glass_h-act_h)/2, -0.02]) cube([act_w, act_h, 0.05]);
  color([0.2,0.2,0.22]) translate([fx(plate_x0), plate_y0, -d_f+0.5]) cube([plate_w, plate_h, d_f-glass_t-0.5]);
  color([0.75,0.75,0.8]) translate([fx(plate_x0), plate_y0, -d_f]) cube([plate_w, plate_h, 0.5]);
}
module pi_model() lf() pi_xf() {
  color([0.1,0.55,0.25]) cube([pi_l, pi_w, pi_pcb]);
  color([0.8,0.8,0.85]) { translate([64,2,pi_pcb]) cube([21,16,pi_h-pi_pcb-3]); translate([66,20,pi_pcb]) cube([19,15,pi_h-pi_pcb]); translate([66,37,pi_pcb]) cube([19,15,pi_h-pi_pcb]); }
  color([0.5,0.5,0.5]) translate([22,19,pi_pcb]) cube([14,14,3]);
  color([0.1,0.1,0.1]) translate([7,50,pi_pcb]) cube([51,5,8.5]);
}
module hat_model() lf() pi_xf() {
  color([0.1,0.2,0.7]) translate([0,0,pi_pcb+hat_stack]) cube([hat_l, hat_w, hat_pcb]);
  color([0.4,0.6,1.0,0.5]) translate([0,0,pi_pcb+hat_stack+hat_pcb]) cube([hat_l, hat_w, hat_h-hat_stack-hat_pcb]);
  color([0.85,0.7,0.2]) for (x=[hole_px, hole_px+pi_hole_x], y=[hole_px, hole_px+pi_hole_y]) translate([x,y,-standoff]) cylinder(d=5, h=standoff, $fn=6);
  color([0.9,0.2,0.2,0.8]) { translate([usbc_pi_px-6,-12,pi_pcb]) cube([12,12,usbc_plug_t]); translate([usbc_pi_px-4,-12,pi_pcb]) cube([8,8,usbc_plug_len]); }
  color([0.9,0.2,0.2,0.8]) translate([pi_l,usba_pi_py-usba_plug_w/2,pi_pcb]) cube([usba_plug_len,usba_plug_w,usba_plug_h]);
}
module ribbon_model() lf() color([1,0.5,0,0.5]) translate([pi_xmax+1, u_hc-6, -(d_f+3)]) cube([dsi_xp-pi_xmax+3, 12, 1]);
module connectors_model() { usba_model(); connectors_cf(); }
module connectors_cf() cf() color([0.95,0.55,0.15]) {
  for (x=rnd_x) { translate([x-rnd_flange/2,-rnd_flange/2,-1.5]) cube([rnd_flange,rnd_flange,1.5]); translate([x,0,wall]) cylinder(d=rnd_body_d, h=rnd_body_len); }
  translate([usbc_x-usbc_flange_w/2,-usbc_flange_h/2,0]) cube([usbc_flange_w,usbc_flange_h,usbc_flange_t]);
  translate([usbc_x-usbc_body_w/2,-usbc_body_h/2,usbc_in]) cube([usbc_body_w,usbc_body_h,usbc_body_len]);
  color([0.3,0.3,0.4]) translate([ad_x,0,ad_w0]) linear_extrude(height=ad_l) stadium(ad_w,ad_h);
  color([0.3,0.3,0.4]) translate([ad_x,0,ad_w1]) linear_extrude(height=ad_col_l+6) stadium(ad_col_w,ad_col_h);
}
module trays_model() { color([0.15,0.15,0.17]) tray_full(); color([0.2,0.2,0.22]) lid_solid(); plates_model(); }
module feet_model() color([0.02,0.02,0.02]) {
  for (x=foot_x, y=foot_base_y) translate([x,y,-foot_prot]) cylinder(d=foot_d, h=foot_prot+foot_rec);
  for (x=foot_x, z=foot_back_z) translate([x,b+foot_prot,z]) rotate([90,0,0]) cylinder(d=foot_d, h=foot_prot+foot_rec);
}
module shells_col() { color(col_shell) ring_solid(); color(col_shell) shell_solid(); }
module internals() { display_model(); pi_model(); hat_model(); ribbon_model(); connectors_model(); trays_model(); feet_model(); }
module assembly() translate([0,0,foot_prot]) { shells_col(); internals(); }
module along_n(s) translate([0,-s*sin(theta), s*cos(theta)]) children();
module exploded() translate([0,0,foot_prot]) {
  along_n(60) display_model(); along_n(30) { pi_model(); hat_model(); ribbon_model(); }
  color(col_shell) ring_solid(); along_n(-30) { color(col_shell) shell_solid(); connectors_model(); }
  trays_model(); feet_model();
}
module ground() color([0.86,0.87,0.9]) translate([-170,-60,-1.5]) cube([340,300,1.5]);
module pose2() translate([0,0,b+foot_prot]) rotate([-90,0,0]) children();
module cutx() difference() { children(); translate([X_hc,-big/2,-big/2]) cube(big); }
module cutaway_asm() translate([0,0,foot_prot]) {
  color(col_shell) cutx() ring_solid(); color(col_shell) cutx() shell_solid();
  cutx() display_model(); cutx() pi_model(); cutx() hat_model(); cutx() ribbon_model(); cutx() connectors_model(); cutx() trays_model(); feet_model();
}
module clipx(x) intersection() { children(); translate([x,-big/2,-big/2]) cube(big); }
module clipx_neg(x) intersection() { children(); translate([x-big,-big/2,-big/2]) cube(big); }

// Druckausrichtung (alle Teile liegen auf z=0)
module ring_print() translate([0,u_hi,-d_f]) rotate([180,0,0]) rotate([-theta,0,0]) translate([0,0,-Z0]) ring_solid();   // Plattenseite auf dem Bett
module shell_print() translate([0,0,b]) rotate([-90,0,0]) shell_solid();   // Rueckwand y=b auf dem Bett

if (part=="assembly") { ground(); assembly(); }
else if (part=="assembly30") { ground(); pose2() assembly(); }
else if (part=="exploded") exploded();
else if (part=="rear") { ground(); assembly(); }
else if (part=="side") clipx_neg(-1) assembly();
else if (part=="cutaway") { ground(); cutaway_asm(); }
else if (part=="cutaway30") { ground(); pose2() cutaway_asm(); }
else if (part=="ring_print") ring_print();
else if (part=="shell_print") shell_print();
else if (part=="ring_asm") ring_solid();
else if (part=="shell_asm") shell_solid();
else if (part=="tray") tray_print();
else if (part=="lid") lid_print();
else if (part=="tray_asm") tray_full();
else if (part=="audio_stop") audio_stop_solid();
else if (part=="tpu_foot") tpu_foot_solid();
else assert(false, "unbekanntes part");
