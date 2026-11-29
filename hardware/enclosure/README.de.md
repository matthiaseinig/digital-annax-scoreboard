[English](README.md) | Deutsch

# StadionUhr-Gehäuse, Layout v9 (Runde 13)

Das 3D-gedruckte Gehäuse der StadionUhr: eine beschwerte Fußplatte, auf der die Anzeige um eine Drehachse kippt (40 bis 65
Grad), eine Rückwand mit dem Raspberry Pi 4 und der Schnittstellenplatine und ein Glasring, der das Waveshare
10.1-DSI-TOUCH-A hält. Das Modell ist parametrisches OpenSCAD (`enclosure.scad` und `enclosure_v9.scad`, Maße in mm); die
eingecheckten STL- und 3MF-Dateien werden daraus erzeugt. Diese Seite beschreibt nur den aktuellen Stand. Alles Ältere
steht in [DESIGN-LOG.md](DESIGN-LOG.md) (Deutsch, historisch).

Nachbauen: [Stückliste](../../docs/build/BOM.de.md), [Drucken](../../docs/build/PRINTING.de.md),
[Zusammenbau](../../docs/build/ASSEMBLY.de.md). Kurze Teileliste und Verdrahtung: [docs/HARDWARE.md](../../docs/HARDWARE.md).

## Teile und Platten

Die Druckdateien liegen in `stl/v9/plates/` (je eine 3MF pro Bett 256 x 256 mm, jedes Teil schon in Drucklage, kein Brim).

| Teil | STL | Plattendatei |
|---|---|---|
| Fußplatte mit Wangen (kopfüber) | `stl/foot_plate.stl` | `print_plate_v9_1.3mf` |
| KFV-Kapsel | `stl/kfv_box.stl` | `print_plate_v9_1.3mf` |
| Deckel links | `stl/v9/lid_v9.stl` | `print_plate_v9_1.3mf`, allein: `print_plate_v9_lid.3mf` |
| Schienen links und rechts | `stl/strut_rail_l.stl`, `stl/strut_rail_r.stl` | `print_plate_v9_1.3mf` |
| Fußdeckel | `stl/foot_cover.stl` | `print_plate_v9_2.3mf`, allein: `print_plate_v9_1b_foot_cover.3mf` |
| Strebenhalter | `stl/v9/strut_bracket_v9.stl` | `print_plate_v9_2.3mf`, allein: `print_plate_v9_bracket.3mf` |
| Strebe (mit Abbrechstütze) | `stl/strut.stl` | `print_plate_v9_3.3mf` |
| Glasring | `stl/v9/glass_frame_v9.stl` | `print_plate_v9_4.3mf` |
| Rückwand (Baumstützen) | `stl/v9/rueckwand_v9.stl` | `print_plate_v9_5.3mf` |
| Probedrucke: Passung, Wange, KFV (optional, zuerst drucken) | `stl/fit_coupon.stl`, `stl/cheek_coupon.stl`, `stl/kfv_coupon.stl` | `print_plate_v9_6.3mf` |

`stl/asm_pose/` und `stl/v9/asm_pose/` enthalten dieselben Teile in Einbaulage; nur `stability.py` liest sie.

## Hardware in Kürze

* 21 Messing-Einsätze M3 x 4: Fußplatte 10, KFV-Kapsel 2, Schienen 4, Strebenhalter 4, Rückwand 1.
* Schrauben: Fußdeckel und KFV-Boden M3 x 5/6 Senkkopf (10), KFV-Kapsel von oben M3 x 12 (2), Schienen M3 x 12 hinten (2) und
  M3 x 14 vorn (2), Strebenhalter M3 x 8 Linsenkopf (4), Deckel links M3 x 6 Senkkopf (1), Anzeigeecken M2.5 x 6 (4).
* Füße: 4 große Gummifüße Ø12 mm und 5 kleine selbstklebende Puffer Ø8 mm. Kein Brim auf keiner Platte.
* Stahlbeschwerung, Drehachse und der Rest: siehe [Stückliste](../../docs/build/BOM.de.md).

## Dateien neu erzeugen

Braucht OpenSCAD 2026.10.11 oder neuer (der Export nutzt das CGAL-Backend, wenn die Version es hat) und Python 3 mit
`tools/requirements.txt` (`python3 -m venv .venv && .venv/bin/pip install -r tools/requirements.txt`).

| Befehl (in diesem Ordner) | Ergebnis |
|---|---|
| `./export_stl.sh v9` | die v9-Teile und ihre Einbaulagen in `stl/v9/` |
| `./export_stl.sh` | die v9-Teile und die Sockelteile (`foot_plate`, `kfv_box`, `foot_cover`, `strut`, Schienen, Probedrucke) in `stl/` |
| `python3 plates_v9.py` | die 3MF-Platten in `stl/v9/plates/` aus den STL-Dateien |
| `./render.sh v9 [Ansicht ...]` | PNG-Ansichten in `renders/v9/` (`RENDER_OUT` setzt einen anderen Ordner) |
| `python3 cable_v9.py` | schreibt `cable_paths_v9.scad` neu (Kabelwege, mit Freiraumprüfung bei 40 bis 65 Grad) |

Das ältere Layout `v8.7` ist im Modell weiter wählbar (`-D 'layout="v8.7"'`, `./export_stl.sh v8.7`); seine Ausgabedateien
sind aber nicht mehr eingecheckt.

## Prüfungen

| Werkzeug | Was es prüft |
|---|---|
| `./csg_checks.sh v9` | Kollisionsprüfungen des v9-Satzes (leeres Ergebnis = keine Kollision; `ctrl_`-Einträge sind Kontrollen, die treffen müssen). `./csg_checks.sh list name[+gx][@alpha] ...` startet einzelne Prüfungen. Braucht numpy |
| `python3 cable_v9.py` | Kabelwege: Radien, Tisch, Platte, Gehäuse, Aderabstände |
| `python3 stability.py` | Kippen und Rutschen mit 10 N am oberen Glasrand, Drehachse und Strebenkräfte; nutzt `hook_check.py` |
| `python3 cheek_calc.py`, `python3 box_floor_calc.py` | Handrechnungen für die Wange und den Boden der KFV-Kapsel |
| `python3 tools/support_check.py [v9]` | welche Flächen an der Überhanggrenze des Druckers Stützen brauchen, und freie Inseln (`islands`) |
| `python3 tools/trap_check.py <Drucklage.stl>` | geschlossene Lufträume, auf denen keine Stütze stehen kann |

`tools/meshfix.py` ist ein Hilfsmodul von `plates_v9.py`. Weitere Skripte in diesem Ordner (`cable_check.py`, `ug_check.py`, `uc_*`) gehören zu
älteren Layouts und bleiben für das Entwurfsprotokoll erhalten.

## Runde 14: zweite Binderstelle, Eckschrauben M2,5 x 6 (Issue #153)

**Binderstelle.** Die Fußplatte hat vor der Mittelkerbe zwei Binderblöcke. Der Block bei x -55,6..-47,6 hatte einen Schlitz durch die Rippe dahinter (`tie_relief`, 3,6 mm breit), der Block bei x 47..55 keinen; der Binder ließ sich kaum hinter das Audiokabel schieben. `tie_relief()` schneidet jetzt hinter beiden Blöcken (neu x 49,2..52,8). Der Deckel ist bytegleich, die Schlitze bleiben innerhalb der Platte, die Kabel sind frei. Neu sind nur `stl/foot_plate.stl`, `stl/asm_pose/plate_asm.stl` und `print_plate_v9_1.3mf`. Einzelheiten und Prüfungen: [DESIGN-LOG.md](DESIGN-LOG.md), Runde 14.

**Behelf am gedruckten Teil** (die Fußplatte ist eingefroren, die Korrektur gilt für das veröffentlichte Modell): von der Buchtseite einen Schlitz 3,6 mm breit (x 49,2..52,8) vom Boden (z 4,7) bis z 13 in die 0,8 mm dicke Rippenwand (y 44,2..45,0) hinter dem Block bei x 47..55 schneiden (im Foto von unten mit der Vorderkante unten der linke Block). Oder ein 4-mm-Loch bei x 51,0, z 9 bohren und die Kanten glattfeilen. Nicht tiefer als die Wand, dahinter liegt die Stahltasche. Aus dem Modell abgeleitet, am Druck nicht erprobt.

**Eckschrauben:** M2,5 x 6 Senkkopf (x 8 war zu lang, die Anzeige stand am Aufbau des Eigners vor).

## Links

* Bauanleitung: [Stückliste](../../docs/build/BOM.de.md), [Drucken](../../docs/build/PRINTING.de.md), [Zusammenbau](../../docs/build/ASSEMBLY.de.md)
* [docs/HARDWARE.md](../../docs/HARDWARE.md): Gerätedaten, Verdrahtung, Gehäuse in Kürze
* [DESIGN-LOG.md](DESIGN-LOG.md): das deutsche Entwurfsprotokoll, Runden 1 bis 13 und ältere Layouts (historisch)
