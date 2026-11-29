#!/bin/bash
# CSG-Pruefungen (Standard seit 2026-11-27: v9, #115): je Pruefung ein STL-Export; Ergebnis leer = keine Kollision, sonst Volumen (mm3) und Abmessung; Exit != 0 oder ERROR / Assertion = FEHLER (nie LEER).
# Aufruf: ./csg_checks.sh (v9-Satz + Sockel-Satz, alle mit layout v9) | ./csg_checks.sh v9 (nur v9) | ./csg_checks.sh v8.7 [full] (alter Satz mit layout v8.7) | ./csg_checks.sh list name[+gx][@alpha] ...
# Suffix +gx: mit -D v9_gx=v9_gx_tol (Glas in der Eigner-Lage 6.5 / 1.8 statt der Zeichnung 7.67 / 0.63, Runde 8). J=8 ./csg_checks.sh: 8 parallele Laeufe (Standard 4).
cd "$(dirname "$0")"; T=$(mktemp -d)
run() { # name chk [extra -D ...]
  n=$1; c=$2; shift 2
  out=$(openscad -D 'part="ring_print"' -D "chk=\"$c\"" "$@" -o $T/$n.stl csg_checks.scad 2>&1)
  rc=$?
  # OpenSCAD beendet sich auch bei einem leeren Ergebnis mit Exit 1; ein Assert-Fehler meldet zusaetzlich "empty": ERROR / Assertion oder ein anderer Exit-Fehler ohne "empty" ist FEHLER, nie LEER
  if echo "$out" | grep -qE "ERROR:|Assertion" || { [ $rc -ne 0 ] && ! echo "$out" | grep -qi "empty"; }; then echo "FEHLER $n: Exit $rc $(echo "$out" | grep -E "ERROR:|Assertion" | head -1 | cut -c1-200)"
  elif echo "$out" | grep -qi "empty"; then echo "LEER   $n"; else
    python3 - "$T/$n.stl" "$n" <<'PY'
import sys, numpy as np
v = np.array([[float(x) for x in l.split()[1:]] for l in open(sys.argv[1]) if l.strip().startswith('vertex')]).reshape(-1,3,3)
if len(v)==0: print(f'LEER   {sys.argv[2]}'); sys.exit()
vol = abs((v[:,0]*np.cross(v[:,1], v[:,2])).sum()/6)
print(f'TREFFER {sys.argv[2]}: Volumen {vol:.3f} mm3, Box x {v[...,0].min():.2f}..{v[...,0].max():.2f} y {v[...,1].min():.2f}..{v[...,1].max():.2f} z {v[...,2].min():.2f}..{v[...,2].max():.2f}')
PY
  fi
}
J=${J:-4}
# eine Pruefung: "name[+gx][@alpha]" mit Layout-Argumenten in L
one() { IFS=@ read n a <<< "$1"; X=(); o=$n; if [[ $n == *+gx ]]; then n=${n%+gx}; o=${n}_gx; X=(-D 'v9_gx=v9_gx_tol'); fi
  if [ -n "$a" ]; then run ${o}_$a $n -D alpha=$a "${L[@]}" "${X[@]}"; else run $o $n "${L[@]}" "${X[@]}"; fi; }
runall() { for c in "$@"; do one "$c" & while [ $(jobs -r | wc -l) -ge $J ]; do sleep 0.2; done; done; wait; }
if [ "$1" = "list" ]; then shift; for c in "$@"; do n=${c%%@*}; n=${n%+gx}; if [[ $n == v9_* || $n == ctrl_v9_* ]]; then L=(-D 'layout="v9"'); else L=(-D "layout=\"${LAYOUT:-v8.7}\""); fi; one "$c"; done; rm -rf $T; exit 0; fi   # list: v9_* mit layout v9, sonst LAYOUT (Standard v8.7)
# v9-Satz (#115); Runde 9 (2026-11-28): Weg B und Seitenloch-Deckel entfallen (v9_uc_*, v9_cover_*, v9_ext_*_b), neu Platine, Aderpaare, Seitenkerben zu, Abbrechstuetze der Strebe
V=(v9_feat_rw ctrl_v9_feat_rw v9_ug_rw ctrl_v9_ug_rw v9_ug_pi ctrl_v9_ug_pi v9_plugs_rw ctrl_v9_plugs_rw v9_pi_rw v9_cab_rw ctrl_v9_cab_rw v9_nc_parts v9_uu_parts v9_au_parts ctrl_v9_rw_plate@52.5
     v9_ug_ins ctrl_v9_ug_ins ctrl_v9_ug_ins_w v9_ug_pad ctrl_v9_ug_pad v9_au_ins ctrl_v9_au_ins v9_slit_layin ctrl_v9_slit_layin v9_lid_ins_r12
     v9_lid_screw ctrl_v9_lid_screw v9_lid_rw ctrl_v9_lid_seat v9_lid_ins ctrl_v9_lid_ins v9_lid_ins_cab ctrl_v9_lid_ins_cab ctrl_v9_lid_r12_swing v9_lid_plugs ctrl_v9_lid_plugs
     v9_uca_rw ctrl_v9_uca_rw v9_uca_parts ctrl_v9_uca_plug ctrl_v9_notch_closed
     v9_scr_access ctrl_v9_scr_access v9_scr_rw ctrl_v9_scr_sink v9_scr_proud ctrl_v9_scr_flush v9_scr_surf v9_scr_seat ctrl_v9_scr_seat_ax ctrl_v9_scr_seat_rad
     v9_frame_disp v9_frame_fit ctrl_v9_frame_fit v9_gx_fit ctrl_v9_gx_r ctrl_v9_gx_l v9_frame_rw v9_frame_proud ctrl_v9_frame_proud v9_frame_parts
     ctrl_v9_glue_land v9_glue_land ctrl_v9_glue_land_in v9_glue_res ctrl_v9_glue_res v9_glue_relief ctrl_v9_glue_relief v9_glue_relief_cov ctrl_v9_glue_relief_cov
     v9_align ctrl_v9_align_x ctrl_v9_align_u v9_align_glass v9_ins_seat ctrl_v9_ins_seat v9_ins_path ctrl_v9_ins_stop ctrl_v9_ins_glass v9_ins_probe ctrl_v9_ins_probe
     v9_rib_rw ctrl_v9_rib_rw v9_rib_parts v9_rib_in ctrl_v9_slit v9_slit_lid
     v9_vent_web ctrl_v9_vent_web ctrl_v9_vent_web_x v9_vent_in ctrl_v9_vent_in ctrl_v9_vent_cab v9_vent_out ctrl_v9_vent_out ctrl_v9_vent_ext@40
     v9_pi_back ctrl_v9_pi_back v9_frame_disp+gx v9_ins_path+gx ctrl_v9_ins_stop+gx
     v9_kb_rw ctrl_v9_kb_rw v9_kb_pi ctrl_v9_kb_pi v9_kbpw_rw v9_kbpw_parts v9_pr_rw ctrl_v9_pr_rw v9_pr_parts ctrl_v9_pr_parts
     v9_strut_sup ctrl_v9_strut_sup_z ctrl_v9_strut_sup_x v9_cover_front ctrl_v9_cover_front v9_cover_tab ctrl_v9_cover_tab v9_below_rear ctrl_v9_below_rear v9_tie_relief_closed ctrl_v9_tie_relief_closed ctrl_v9_tie_relief_cab ctrl_v9_ext_cover@52.5 v9_kb_screw ctrl_v9_kb_screw ctrl_v9_ext_cover_tie@52.5 ctrl_v9_br_heads@52.5 ctrl_v7_strut_bracket@52.5)
  for a in 40 52.5 65; do V+=("v7_strut_bracket@$a" "v9_br_heads@$a" "v9_rw_plate@$a" "v9_cab_t@$a" "v9_ext_t@$a" "v9_ext_rw@$a" "v9_ext_cover@$a" "v9_ext_cover_tie@$a" "v9_tie_relief_cab@$a" "v9_cover_tab_parts@$a" "v9_lid_plate@$a" "v9_frame_plate@$a" "v9_vent_ext@$a" "v9_disp_plate@$a" "v9_disp_plate+gx@$a"); done
# Sockel-Satz: Pruefungen des alten Satzes, die nicht vom Layout abhaengen (Platte, Wangen, Strebe, Schienen, Stahl, KFV-Kapsel, Boden, Naben der Rueckwand,
# Zugang der KFV-Schrauben, Teile gegen die Rueckwand je Winkel); die Kabel-, Klappen- und Innenpruefungen von v7..v8.7 gelten nur fuer v8.7 (v9 hat eigene)
BASE=" ctrl_bar_max ctrl_kfv_zone ctrl_strut_rail ctrl_v80_box_play ctrl_v81_post_rib ctrl_v81_screw_box ctrl_v82_below_gate ctrl_v82_below_nut ctrl_v82_boss_kfv ctrl_v82_floor_box ctrl_v82_floor_kfv ctrl_v82_floor_plate ctrl_v82_floor_play ctrl_v82_scr_box ctrl_v82_scr_cover ctrl_weights_plate ctrl_xs_bar_max ctrl_xs_weights_plate v77_xs_bar_max_fit v77_xs_bar_max_ribs v77_xs_weights_plate v79_staple_open v7_bar_max_fit v7_bar_max_ribs v7_kfv_steel v7_kfv_zone v7_strut_bracket v7_strut_lift v7_strut_plate v7_strut_rail v7_weights_plate v80_box_plate v80_box_play v80_plate_zt v80_tie_relief v80_tie_relief_r v81_pad_post v81_post_kfv v81_screw_box v81_screw_plate v82_below_open v82_boss_kfv v82_floor_box v82_floor_kfv v82_floor_nutzone v82_floor_plate v82_floor_play v82_floor_steel v82_scr_box v82_scr_cover ctrl_v80_box_plate ctrl_v81_pad_post ctrl_v81_screw_plate v78_hub_bore_r v78_hub_bore_l ctrl_v78_hub_bore v7_strut_rw v7_plate_rw v80_box_parts v81_post_parts v82_box_parts v82_floor_parts v81_scr_access ctrl_v81_scr_access v7_pod_parts "
# v8.7-Satz (bis 2026-11-27 der Standard, etwa 40 min auf 4 Kernen): ./csg_checks.sh v8.7 (Kern-Satz) oder ./csg_checks.sh v8.7 full (alle Winkel 40/52.5/65), alle mit -D layout="v8.7"
if [ "$2" = "full" ]; then P=(); for a in 40 52.5 65; do for c in v7_strut_plate v7_rail_rw v7_strut_rw v7_strut_bracket v7_plate_rw v7_plate_disp v7_rail_disp v7_cab_plate v7_cab_rw v7_cab_steel v7_cab_strut v7_cab_pi v7_cab_ug v7_cab_disp; do P+=("$c@$a"); done; done
else P=(v7_plate_rw@40 v7_plate_rw@65 v7_strut_plate@40 v7_strut_plate@65 v7_cab_plate@40 v7_cab_plate@65 v7_cab_rw@52.5 v7_cab_pi@52.5 v7_cab_ug@52.5 v7_cab_steel@52.5 v7_strut_rw@40 v7_strut_rw@65); fi
for a in 40 45 50 55 60 65; do P+=("v7_strut_rail@$a"); done
P+=(v78_hub_bore_r v78_hub_bore_l ctrl_v78_hub_bore ctrl_strut_rail@40 ctrl_cab_plate@52.5 v7_kfv_zone ctrl_kfv_zone v7_kfv_steel v7_kfv_cab v7_plug_parts@40 v7_strut_lift@40 v7_strut_lift@52.5 v7_strut_lift@65 v7_pod_parts@40 v7_weights_plate ctrl_weights_plate v7_bar_max_fit v7_bar_max_ribs ctrl_bar_max v74_stick_rw ctrl_stick_rw v74_stick_front_rw v74_rj45_rw ctrl_rj45_rw v74_hatch_rw v74_hatch_rib v74_hatch_rj45 v74_uc_rw v74_uc_pi v74_ug_cable_rw v74_ug_rj45 v74_ug_stick v74_stick_t@40 v74_stick_t@52.5 v74_stick_t@65 v74_rj45_t@40 v74_rj45_t@52.5 v74_rj45_t@65 v74_uc_t@40 v74_uc_t@52.5 v74_uc_t@65 v74_uc_cheek@40 v74_uc_cheek@65 v74_uc_cable_t@40 v74_uc_cable_t@52.5 v74_uc_cable_t@65 v75_uc_cable_disp@40 v75_uc_cable_disp@52.5 v75_uc_cable_disp@65 v75_uc_cable_rw@52.5 v75_uc_cable_pi@52.5 v75_bump_rw v75_bump_cut_disp v77_xs_weights_plate ctrl_xs_weights_plate v77_xs_bar_max_fit v77_xs_bar_max_ribs ctrl_xs_bar_max v77_xs_cab v77_xs_parts ctrl_nc_t@52.5 ctrl_nc_rw@52.5)
for a in 40 52.5 65; do for c in v77_nc_t v77_nc_disp v77_nc_rw v77_nc_pi v77_nc_ug v77_nc_stick v77_nc_steel v77_nc_cabs v77_nc_plug_cable; do P+=("$c@$a"); done; done
# v7.9: Netzteil unter der Platte (v77_nc_* pruefen seit v7.9 den neuen Netzwerkweg), Kerben, Eckausschnitt, Binderoesen, Binderbuegel
for a in 40 52.5 65; do for c in v79_pw_t v79_pw_rw v79_pw_cabs v79_lug_t v7_plate_rw; do P+=("$c@$a"); done; done
P+=(v79_pw_disp@40 v79_pw_disp@65 v79_pw_pi@52.5 v79_pw_steel@52.5 v79_pw_plug_insert v79_pw_plug_pi ctrl_v79_pw_rw@52.5 ctrl_v79_pw_plug ctrl_v79_pw_t@52.5 ctrl_v79_nc_t@52.5 ctrl_v79_notch@40 v79_lug_parts v79_lug_open v79_staple_open v7_cab_plate@52.5)
# v8.0: KFV-Kapsel als Klebeteil, Platte kopfueber (nichts ueber zt), Binderbloecke, Haltenasen UGREEN; Umklappgrenze (Frage 1: Rueckwand ohne Strebe bei 35 / 36 / 37.5 Grad)
P+=(v80_box_plate ctrl_v80_box_plate v80_box_play ctrl_v80_box_play v80_box_parts@40 v80_box_parts@65 v80_plate_zt v80_tie_open ctrl_v80_tie_open v80_tie_cab@40 v80_tie_cab@52.5 v80_tie_cab@65 v80_tie_relief v80_tie_relief_r ctrl_v80_tie_relief_r v80_ughook_cable ctrl_v80_ughook v80_ughook_parts@40 v80_ughook_parts@65 v80_fold@35 v80_fold@36 v80_fold@37.5 v80_fold_disp@0 v80_fold_disp@20 v80_fold_disp@36)
# v8.1: KFV-Kapsel geschraubt: Pad / Pfosten, Schrauben M3 x 12, Pfosten gegen Kabel, KFV, Teile; Zugang von oben (Ø12 x 40 frei bei 40 / 52.5 / 65 Grad)
P+=(v82_floor_box ctrl_v82_floor_box v82_floor_plate ctrl_v82_floor_plate v82_floor_play ctrl_v82_floor_play v82_floor_cab@52.5 ctrl_v82_floor_cab@52.5 v82_floor_kfv ctrl_v82_floor_kfv v82_floor_nutzone v82_floor_steel v82_floor_parts@40 v82_floor_parts@65 v82_scr_box ctrl_v82_scr_box v82_scr_cover ctrl_v82_scr_cover v82_scr_parts@52.5 v82_boss_kfv ctrl_v82_boss_kfv v82_boss_cab@52.5 v82_box_parts@40 v82_box_parts@65 v82_below_open ctrl_v82_below_nut ctrl_v82_below_gate)
P+=(v81_pad_post ctrl_v81_pad_post ctrl_v81_post_rib v81_screw_box ctrl_v81_screw_box v81_screw_plate ctrl_v81_screw_plate v81_post_kfv ctrl_v81_post_cab@52.5 v81_screws_cab@52.5 v81_post_parts@40 v81_post_parts@65 ctrl_v81_scr_access@52.5)
for a in 40 52.5 65; do P+=("v81_post_cab@$a" "v81_scr_access@$a"); done
# v8.3: Netzteilstecker 25 x 10.2 x 8 und Kabel Ø4.0 (gemessen), UGREEN 13 in u: Luft 0.5 (aufgeblasen), UGREEN-Koerper in der Tasche, Kontrollen
P+=(v83_ug_body_rw ctrl_v83_ug_body_rw v83_pw_plug_margin ctrl_v83_pw_plug_margin)
for a in 40 52.5 65; do P+=("v83_pw_rw_margin@$a" "v83_pw_notch_margin@$a"); done
P+=(ctrl_v83_pw_rw_margin@52.5 ctrl_v83_pw_notch_margin@52.5)
# v8.4: UGREEN-Tasche 2.0 Spiel in x, Klinke Ø6.5 x 22, Audiokabel Ø4.0, Netzteilspur x 113.5
P+=(v84_ug_slack_l v84_ug_slack_r ctrl_v84_ug_slack_l ctrl_v84_ug_slack_r)
# v8.5: UGREEN 42 samt Kappe, Tasche 44.0: Koerper 43.0 +-0.4 leer, 44.5 trifft
P+=(v85_ug_43_l v85_ug_43_r ctrl_v85_ug_44_5)
# v8.7: Display-Strom von der Schnittstellenplatine: Kabel gegen Gehaeuse, Pi mit Kuehlkoerper, Flachband, UGREEN, Display; Kontrollen treffen
P+=(v87_dpw_rw v87_dpw_pi v87_dpw_ribbon v87_dpw_ug v87_dpw_disp ctrl_v87_dpw_rw ctrl_v87_dpw_pi)
if [ "$1" = "v8.7" ]; then L=(-D 'layout="v8.7"'); runall "${P[@]}"; rm -rf $T; exit 0; fi
if [ "$1" = "v9" ]; then L=(-D 'layout="v9"'); runall "${V[@]}"; rm -rf $T; exit 0; fi
B=(); for c in "${P[@]}"; do n=${c%%@*}; [[ "$BASE" == *" $n "* ]] && [[ " ${B[*]} " != *" $c "* ]] && B+=("$c"); done
if [ "$1" = "base" ]; then L=(-D "layout=\"${LAYOUT:-v9}\""); runall "${B[@]}"; rm -rf $T; exit 0; fi   # nur der Sockel-Satz (LAYOUT=v8.7 zum Vergleich)
# Standard: v9-Satz + Sockel-Satz (layout v9)
L=(-D 'layout="v9"'); runall "${V[@]}" "${B[@]}"; rm -rf $T
