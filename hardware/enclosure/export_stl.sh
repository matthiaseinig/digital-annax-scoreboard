#!/bin/bash
# Exportiert die Druckteile als STL. Standard seit 2026-11-27 (#115): v9.
#   ./export_stl.sh        v9: Rueckwand, Deckel links, Glasrahmen nach stl/v9/ (Runde 9: Seitenloch-Deckel entfaellt), Einbaulage Rueckwand + Deckel + Ring
#                          nach stl/v9/asm_pose/ (fuer stability.py), der Strebenhalter v9 (Runde 13: ohne Rippen x +-35, Senkungen) nach
#                          stl/v9/strut_bracket_v9.stl und stl/v9/asm_pose/bracket_asm.stl, dazu die Sockelteile (Platte, KFV-Kapsel, Fussdeckel, Strebe,
#                          Schienen, 3 Probedrucke) und ihre Einbaulagen nach stl/ und stl/asm_pose/ (mit layout v9: Fussplatte und Wangen-Probedruck ohne
#                          Seitenkerben, Strebe mit Abbrechstuetze unter den Flossen; die uebrigen bytegleich mit v8.7). stl/strut_bracket.stl und
#                          stl/asm_pose/bracket_asm.stl (Halter v8.7 mit Rippen) schreibt nur ./export_stl.sh v8.7.
#   ./export_stl.sh v9     nur die v9-Teile (Rueckwand, Deckel, Ring, Strebenhalter) und ihre Einbaulagen
#   ./export_stl.sh v8.7   alter Stand: Sockelteile + rueckwand.stl + hatch.stl (Klappe) und stl/asm_pose/rueckwand_asm.stl mit -D layout="v8.7"
# Bricht mit Exit 1 ab, wenn OpenSCAD einen Fehler, einen CGAL-Fehler oder ein leeres Objekt meldet oder die Datei leer bleibt.
cd "$(dirname "$0")"; mkdir -p stl/asm_pose stl/v9/asm_pose; F=$(mktemp -d)
# Referenz-Backend CGAL (gleiche Netze wie die eingecheckten STL); aeltere OpenSCAD-Versionen ohne --backend laufen ohne
BK=(); openscad --help 2>&1 | grep -q -- "--backend" && BK=(--backend=CGAL)
E() { out=$(openscad "${BK[@]}" "${LY[@]}" -D "part=\"$1\"" -o "$2" enclosure.scad 2>&1)
  if echo "$out" | grep -qiE "ERROR|CGAL error|assertion|object is empty|resulted in an empty" || [ ! -s "$2" ]; then echo "FEHLER $1: $(echo "$out" | grep -iE "ERROR|CGAL error|assertion|object is empty|resulted in an empty" | head -2 | tr '\n' ' ')"; touch $F/fail; fi; }
MODE=${1:-all}
if [ "$MODE" = "v8.7" ]; then LY=(-D 'layout="v8.7"'); else LY=(-D 'layout="v9"'); fi
if [ "$MODE" = "all" ] || [ "$MODE" = "v9" ]; then
  E v9_rueckwand_print stl/v9/rueckwand_v9.stl & E v9_lid_print stl/v9/lid_v9.stl & E v9_frame_print stl/v9/glass_frame_v9.stl &
  E v9_rw_full_asm stl/v9/asm_pose/rueckwand_asm.stl & E strut_bracket_print stl/v9/strut_bracket_v9.stl & E bracket_asm stl/v9/asm_pose/bracket_asm.stl & wait
fi
if [ "$MODE" = "all" ] || [ "$MODE" = "v8.7" ]; then
  E foot_plate_print stl/foot_plate.stl &
  E kfv_box_print stl/kfv_box.stl &
  E cheek_coupon_print stl/cheek_coupon.stl &
  E kfv_coupon_print stl/kfv_coupon.stl &
  E fit_coupon_print stl/fit_coupon.stl &
  E cover_print stl/foot_cover.stl &
  E strut_print stl/strut.stl &
  E strut_rail_l_print stl/strut_rail_l.stl &
  E strut_rail_r_print stl/strut_rail_r.stl &
  wait
  for p in plate cover strut rail_r rail_l; do E ${p}_asm stl/asm_pose/${p}_asm.stl & done; wait
fi
if [ "$MODE" = "v8.7" ]; then E strut_bracket_print stl/strut_bracket.stl & E bracket_asm stl/asm_pose/bracket_asm.stl & E hatch_print stl/hatch.stl & E rueckwand_print stl/rueckwand.stl & E rueckwand_asm stl/asm_pose/rueckwand_asm.stl & wait; fi
if [ -e $F/fail ]; then rm -rf $F; echo "Export $MODE FEHLGESCHLAGEN"; exit 1; fi
rm -rf $F
case $MODE in
  all) echo "Export OK (v9): 4 v9-Teile in stl/v9/ (mit Strebenhalter), 6 Sockelteile + 3 Probedrucke in stl/, Einbaulagen in stl/asm_pose/ und stl/v9/asm_pose/";;
  v9) echo "Export OK: 4 v9-Teile in stl/v9/, Einbaulagen stl/v9/asm_pose/rueckwand_asm.stl und bracket_asm.stl";;
  v8.7) echo "Export OK (v8.7): 9 Druckteile + 3 Probedrucke in stl/, 7 Einbaulagen in stl/asm_pose/";;
esac
