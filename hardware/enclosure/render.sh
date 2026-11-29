#!/bin/bash
# Rendert die PNGs (1600x1000). Standard-Layout seit 2026-11-27 ist v9 (#115):
#   ./render.sh v9 [namen...]   v9-Ansichten nach ${RENDER_OUT:-renders/v9}/ (Vorderansicht 3/4, Rueckseite gerade, hinten links mit Deckel, Explosion, Kantenschnitte,
#                               Schnitt durch die Schnittstellenplatine, Rueckseite ohne Deckel, Fussplatte von vorn)
#   ./render.sh [namen...]      die alten v8.x-Ansichten nach renders/ (mit -D layout="v8.7", die Teilnamen hatch, left_view, ... gibt es nur dort)
cd "$(dirname "$0")"
XV=(); command -v xvfb-run >/dev/null && XV=(xvfb-run -a)
if [ "$1" = "v9" ]; then shift; OUT=${RENDER_OUT:-renders/v9}; mkdir -p "$OUT"; ONLY=" $* "
  V() { n=$1; p=$2; c=$3; pr=$4; shift 4; if [ "$ONLY" != "  " ] && [[ "$ONLY" != *" $n "* ]]; then return; fi
    "${XV[@]}" openscad --backend=manifold --render -D 'layout="v9"' -D "part=\"$p\"" "$@" --colorscheme=Tomorrow --imgsize=1600,1000 --projection=$pr --camera=$c -o "$OUT/$n.png" enclosure.scad 2>&1 | grep -E "ERROR|WARNING: (Ignoring|undefined)"; }
  V front_34 assembly 0,75,40,62,0,330,640 p -D alpha=52.5 &
  V rear_straight v9_back 0,74,-20,180,0,180,430 o &
  V rear_left_lid assembly 0,90,40,58,0,215,600 p -D alpha=52.5 &
  V exploded v9_exploded -40,75,-30,150,0,200,520 p &
  V edge_section_right v9_edge_section 113.5,71,-6,90,0,0,40 o &
  V edge_section_left v9_edge_section -120,71,-6,90,0,0,40 o &
  V edge_section_right_gx v9_edge_section 113.5,71,-6,90,0,0,40 o -D v9_gx=v9_gx_tol &   # Glas in der Eigner-Lage (6.5 / 1.8)
  V edge_section_left_gx v9_edge_section -120,71,-6,90,0,0,40 o -D v9_gx=v9_gx_tol &
  V board_section v9_board_section 36,88,-20,90,0,90,185 o &   # Runde 9: Schnitt x 33..39 durch Platine, JST, Pi und Rueckwand, Blick von +x
  V rear_open v9_back_open 0,74,-20,180,0,180,430 o -D xray=true &   # Runde 9: von hinten, Deckel ab
  V foot_front plate_asm 0,20,8,75,0,0,390 p &                   # Runde 9: Fussplatte von vorn, nur noch die Mittelkerbe
  wait; exit 0; fi
mkdir -p renders
ONLY=" $* "
R() { # name part camera projection extra...
  n=$1; p=$2; c=$3; pr=$4; shift 4
  if [ "$ONLY" != "  " ] && [[ "$ONLY" != *" $n "* ]] && ! { [[ $n == cr_* ]] && [[ "$ONLY" == *" cable_route "* ]]; }; then return; fi
  "${XV[@]}" openscad -D 'layout="v8.7"' -D "part=\"$p\"" "$@" --colorscheme=Tomorrow --imgsize=1600,1000 --projection=$pr --camera=$c -o renders/$n.png enclosure.scad 2>&1 | grep -E "ERROR|WARN"
}
R front_34 assembly 0,75,40,62,0,330,640 p
R rear_34 assembly 0,110,30,62,0,145,620 p -D xray=true
R side_40 assembly 0,85,45,90,0,90,400 o -D alpha=40 -D xray=true
R side_50 assembly 0,85,45,90,0,90,400 o -D alpha=50 -D xray=true
R side_65 assembly 0,85,45,90,0,90,400 o -D alpha=65 -D xray=true
R exploded exploded 0,85,40,62,0,140,950 p
R bottom_34 bottom 0,95,0,128,0,215,560 p   # von hinten unten: offene Unterseite ohne Deckel? (Deckel montiert), Fuesse
R cutaway cutaway 0,85,35,90,0,90,330 o -D xray=true      # Schnitt x 49: Strebenfuss im Schlitz der Schiene, Stahl, Kupplungsdeckel
R left_closed left_view 0,75,-20,90,0,270,150 o      # linke Gehaeusewand von aussen (x -54): Klappe zu, Stick im hinteren Stapel, USB-C-Netzteilstecker
R left_open left_view_open 0,75,-20,90,0,270,150 o  # Klappe ab, RJ45-Stecker im Port (Service)
R foot_plate_top foot_plate_top 0,110,0,0,0,0,680 o
R back_screen back 0,65,-20,180,0,180,330 o
# v7.9 Netzteil (rot) und Netzwerk (violett) unter der Platte, Audio blau: von hinten bei 40 und 65 Grad, von unten ohne Deckel, Nahansichten der Uebergaenge
R v79_rear_40 assembly 0,95,35,55,0,150,560 p -D xray=true -D alpha=40
R v79_rear_65 assembly 0,95,35,55,0,150,560 p -D xray=true -D alpha=65
R v79_below below_open 0,100,0,125,0,200,560 p
R v79_left assembly -75,40,22,40,0,215,190 p -D xray=true -D alpha=52.5
R v79_right assembly 80,35,20,40,0,140,190 p -D xray=true -D alpha=52.5
# v8.0: Klebeteile (Explosionsbild, Klebeflaechen rot), Druckteile in Drucklage, Binderbloecke in der Bucht, Haltenasen UGREEN, Umklappgrenze (35.5 Grad ohne Strebe)
# v8.1: geschraubte KFV-Kapsel (Explosion, Schnitt durch die Schraube x 35.5, Dach von oben), Probedrucke
R v81_exploded_screw exploded_screw 0,175,45,72,0,200,380 p
R v81_screw_section cutaway_scr 0,190,20,90,0,90,110 o
R v81_screw_top assembly 0,190,20,0,0,0,200 o -D alpha=65
R v81_cheek_coupon cheek_coupon_print 11,45,9,35,0,200,150 p
R v81_kfv_coupon kfv_coupon_print 8,30,10,40,0,215,90 p
R v81_fit_coupon fit_coupon_print 35,14,10,40,0,205,120 p
# v8.2: Kapselboden (Explosion von unten, Schnitt durch die Bodenschraube x 38, Unterseite montiert)
R v82_exploded_floor exploded_floor 0,190,0,120,0,200,380 p
R v82_floor_section cutaway_floor 0,195,15,90,0,90,110 o
R v82_floor_below bottom 0,190,0,125,0,200,300 p
R v80_plate_print foot_plate_print 0,-90,0,40,0,200,600 p
R v80_kfv_box kfv_box_print 0,15,20,55,0,145,220 p
R v80_ties below_open 0,40,8,140,0,180,230 p
R v80_ughooks back -70,52,-20,180,0,180,70 o
R v80_fold_limit fold_limit 0,60,30,90,0,90,330 o -D alpha=35.5 -D show_strut=false -D show_cables=false
R pi_inside pi_inside 0,65,-20,180,0,180,330 o      # Pi-Gehaeuse von innen (Rueckwand durchscheinend)
# Kabelweg: links von hinten oben (Platte und Rueckwand durchscheinend), rechts von vorn unten links (Bucht, Zonen)
R cr_a cable_route 0,60,20,50,0,145,420 p
R cr_b cable_route 0,60,0,140,0,200,420 p
[ -f renders/cr_a.png ] && python3 -c "
from PIL import Image
a=Image.open('renders/cr_a.png'); b=Image.open('renders/cr_b.png')
w=Image.new('RGB',(a.width+b.width,a.height),'white'); w.paste(a,(0,0)); w.paste(b,(a.width,0)); w.save('renders/cable_route.png')"
rm -f renders/cr_a.png renders/cr_b.png
