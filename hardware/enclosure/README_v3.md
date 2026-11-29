# StadionUhr Controller-Gehaeuse v3 (rahmenlos)

Parametrisches OpenSCAD-Modell `enclosure.scad` (OpenSCAD 2021.01, Masse in mm) fuer Waveshare 10.1-DSI-TOUCH-A, Raspberry Pi 4 mit HAT, Rundbuchsen, USB-C, USB-A und USB-Audio-Adapter.
Von vorn ist nur das Displayglas sichtbar, es schwebt ueber dem Tisch. Das alte Keilgehaeuse mit Frontrahmen (v2) liegt unveraendert in `enclosure_v2.scad`, seine STLs und Bilder in `stl_v2/` und `renders_v2/`. Ein `design`-Schalter wurde bewusst nicht eingebaut (die Geometrie ist grundverschieden).

Alle Annahmen und Masse stehen als Parameter oben in der Datei. Mehrere `assert()` pruefen Einbauten gegen die Innenkontur (Pi, HAT, 90-Grad-USB-C-Stecker, USB-A-Stecker am Pi, Flachbandkabel, Buchsenkoerper, Audio-Huelse, Gewichtsfach, USB-A-Seitenpad, Kopftaschen-Restwand, Bett).

## Konzept

- **Front:** nur das Glas 239 x 147 (Schale 233 x 141 hinter dem Glas). Die Schale liegt in Normalenansicht `margin` = 3 mm innerhalb des Glasrandes (Parameter), das Glas ueberragt sie rundum.
- **Befestigung:** der Montagering wird mit vier M2.5 direkt in die Eckloecher der Rueckplatte geschraubt (Lochabstand 218.10 x 133.00, aus der Zeichnung: 6.30 mm von der Plattenkante in x, 7.00 mm von der Glaskante in y). Schraube = M2.5 x 6 Senkkopf (schwarz, Kreuzschlitz): 3 mm Sitz im Ring (Senkung 90 Grad, Kopf buendig), hoechstens 3 mm (`screw_in_plate`, Gewindetiefe der Platte noch messen) ins Plattengewinde.
- **Schwebekante:** Glasunterkante `float_h` = 10 mm ueber dem Tisch (inkl. 2 mm Fussueberstand). Die Standflaeche beginnt erst ca. 26 mm hinter der Glaskante (Plinthe), darunter ist die Schattenfuge.
- **Seitenwaende** neigen sich ab dem Montagering mit `draft` = 12 Grad nach hinten. Der Ring selbst ist senkrecht, weil die Kopftaschen (Durchmesser 5.2, der Senkkopf muss von hinten hindurch) an den Ecken nur 3 mm vom Glasrand liegen. Mit margin 3 bleiben 1.3 mm (x) und 1.4 mm (y) Restwand (assert >= 0.8); mit margin 4 nur 0.33 mm, daher ist 3 der Standard.
- **Zwei Positionen:** 60 Grad auf der Standflaeche (4 Fuesse), 30 Grad auf der Rueckwand (4 Fuesse). Die Anschluesse sitzen auf der 45-Grad-Fase unten hinten, die in beiden Lagen tief und hinten liegt.

## Aussenmasse (Standard)

| Lage | Breite | Tiefe | Hoehe | Hinweis |
|---|---|---|---|---|
| Position 1, Display 60 Grad | 239 (Glas) | ca. 110 | ca. 138 | Glasunterkante 10 mm ueber dem Tisch |
| Position 2, Display 30 Grad | 239 | ca. 136 | ca. 110 | Glas schwebt ca. 35 mm ueber dem Tisch (Tiefe `b` ergibt sich aus Buchsen und Gewichtsfach) |

Schale selbst 233 breit, Gehaeusetiefe `b` = 108.

## Teile, Bambu Lab A1 (256 x 256 x 256), PETG matt schwarz

Alle Teile passen in einem Stueck aufs Bett (kein Teilen, keine Diagonallage noetig). Wand 2.5 mm, 4 Perimeter, 30 % Gyroid, 0.2 mm Schicht, Duese 0.4.

| Teil | Datei | Mass im Druck X x Y x Z | Ausrichtung | Stuetzen |
|---|---|---|---|---|
| Montagering (Tragrahmen) | `stl/ring_print.stl` | 233 x 141 x 22.5 | Plattenseite (Anlage am Display) auf dem Bett | keine, Brim 5 mm |
| Rueckschale | `stl/shell_print.stl` | 233 x 121 x 84.3 | Rueckwand (y=b) auf dem Bett, offene Seite oben; Fase 45 Grad und Oberwand 30 Grad sind ueberhangfrei | keine |
| Gewichtsfach | `stl/tray.stl` | 206 x 39.5 x 17 | Boden auf dem Bett | keine |
| Fachdeckel | `stl/lid.stl` | 206 x 39.5 x 3 | flach | keine |
| Audio-Rueckhalter | `stl/audio_stop.stl` | 34.6 x 13.9 x 2 | flach | keine |
| TPU-Fuss (optional, 8x) | `stl/tpu_foot.stl` | 13.2 x 13.2 x 3.5 | Scheibe unten, TPU 95A | keine |

`stl/asm_pose/*.stl` sind dieselben Teile in Einbaulage (nur fuer `stability.py`). Export: `openscad -D 'part="shell_print"' -o stl/shell_print.stl enclosure.scad`. Ansichten: `part=assembly | assembly30 | exploded | rear | cutaway | cutaway30`.

Fuge Ring/Schale: Zunge am Ring (8 mm, 2.5 dick) steckt in der Rueckschale, vier M3 x 5 Senkkopf (je Seite 2, Kopf buendig, Wand dort lokal 2.0 mm, Zungenpad 0.6 mm) in Gewindeeinsaetze M3 x 4 (Heat-Set, Loch 4.1) in Rippen des Rings. Die Fuge liegt hinter dem Display und ist von vorn nicht sichtbar.

## Stueckliste und Einkauf

| Anzahl | Teil | Verwendung |
|---|---|---|
| 4 | M2.5 x 6 Senkkopf Kreuzschlitz 90 Grad, schwarz | Ring an die Rueckplatte (3 mm Sitz im Ring, max. 3 mm im Plattengewinde, `screw_in_plate`; Gewindetiefe messen) |
| 4 | Abstandsbolzen M2.5 6 mm (F/F) | Pi auf Pi-Lochbild 58 x 49 |
| 4 + 4 | M2.5 x 6 Senkkopf schwarz (Bolzen an die Platte, max. 3 mm im Plattengewinde) + M2.5 x 8 Linsenkopf ISO 7380 Edelstahl (Pi an die Bolzen) | Gewindetiefen messen |
| 4 | M3 x 5 Senkkopf schwarz + 4 Heat-Set M3 x 4 (AD 5, Loch 4.1) | Ring/Rueckschale (Wand unter dem Kopf 2.0 mm, 3 mm Eingriff) |
| 4 | M3 x 5 Senkkopf schwarz + 4 Heat-Set M3 x 4 | Fachdeckel (Deckel 2 mm, 3 mm Eingriff) |
| 2 | M2.5 x 5 Senkkopf schwarz + 2 Heat-Set M2.5 x 4 (AD 3.5, Loch 3.7) | Audio-Rueckhalter (2 mm Platte) |
| 4 | Heat-Set M3 x 4 + M3 x 8 Linsenkopf ISO 7380 Edelstahl (oder die Schrauben der Buchse) | 2 Rundbuchsen (Einsatz von aussen in 5.7 mm Material, Flansch liegt auf) |
| 2 | Heat-Set M3 x 4 + M3 x 8 Linsenkopf ISO 7380 Edelstahl (oder die Schrauben des Panelkabels) | USB-A-Seitenbuchse (Einsaetze 4.5 mm unter dem Flanschsitz, 4 mm Flansch + 4 mm Eingriff) |
| 2 | Heat-Set M2.5 x 4 + M2.5 x 8 Linsenkopf ISO 7380 Edelstahl (oder die Schrauben des Panelkabels) | USB-C-Flansch (Einsaetze 4.5 mm unter dem Flanschsitz, 5 mm Flansch + 3 mm Eingriff) |
| 8 | Gummibumper rund 12.7 x 3.5, selbstklebend (z.B. 3M SJ5003) oder TPU-Fuss | Mulde 13.0 x 1.5 |
| 2 | Rund-Panelbuchse 6-pol, Loch 16, Schrauben 24 | Flanschmass 28 angenommen |
| 1 | USB-C-Panel-Verlaengerung Flansch 24 x 10.2 x 5, Koerper 13.4 x 7.5 x 35, M2.5 bei 19 mm | |
| 1 | USB-3.0-A-Panel-Verlaengerung, Flansch ca. 37 x 15 x 4, M3 bei 30 mm, Koerper 15 x 8, Kabel 30 cm gerader Stecker | Masse bis zur Messung Annahmen |
| 1 | UGREEN USB-Audio-Adapter (39 bis 40 lang, Stadion 18 x 10, Kragen 2.5 lang 16 x 8) | Huelse im Gehaeuse |
| 1 | DSI-Flachbandkabel 120 mm (Biegeradius >= 10) | |
| 1 | USB-C-Kabel 30 cm mit 90-Grad-Stecker | |
| 2 Pack | Lochplatten verzinkt 200 x 60 x 2 (je 5 Stueck, ca. 140 g/Stk, Eigner wiegt nach) | Auf **34 mm Breite kuerzen** (Blechschere), Ecken 7.5 x 7.5 abschneiden |

Befestigung (Eigner, drei Saetze): (a) schwarze Senkkopf Kreuzschlitz M2 und M2.5 x 4/5/6/8, M3 x 4/5; (b) Edelstahl Linsenkopf ISO 7380 mit Innensechskant M2 x 6/10/20/25, M2.5 x 8/12/16/20, M3 x 8/12/16/20 mit Muttern M2/M2.5/M3; (c) Heat-Set M2.5 x 4/5 (AD 3.5) und M3 x 4/5/6 (AD 5). Verwendet werden: M2.5 x 6 Senk (Display, Bolzen), M3 x 5 Senk (Fuge, Deckel), M2.5 x 5 Senk (Audio-Rueckhalter), M2.5 x 8 und M3 x 8 Linsenkopf (Pi, Buchsen). Mutternasche sind nicht noetig, M3 x 12 und alle laengeren Schrauben bleiben uebrig. Die Einsatzloecher der Fugenschrauben und der Fachposten sind 2 mm tiefer als der Einsatz, damit die Schraubenspitze nicht aufsetzt.

Alternativen zu den Platten: Flachstahl 30 x 10 oder 30 x 15 (Metallhandel, auf 200 mm sagen lassen, 10 mm Hoehe je Lage), Stahlschrot im geschlossenen Fach (Deckel schliesst), M8-Scheiben auf Zentralpfosten (`tray_post=true`).

## Montage (Reihenfolge)

1. Heat-Set M3 in die Ringrippen (von der Zungenaussenseite) und in die vier Fachpfosten (von oben) einschmelzen.
2. **Ring auf die Rueckplatte schrauben:** Ring mit der Anlageseite auf die Plattenrueckseite legen, vier M2.5 x 8 von hinten durch die Kopftaschen in die Plattengewinde (Rueckschale ist noch ab, die Schrauben sind frei zugaenglich).
3. Abstandsbolzen auf die Pi-Loecher der Platte, Pi und HAT aufstecken, DSI-Kabel einstecken (Platz neben dem Pi, Radius >= 10), 90-Grad-USB-C-Stecker einstecken.
4. In die Rueckschale: Rund- und USB-C-Buchsen einsetzen und verschrauben, USB-A-Seitenbuchse (Flansch von aussen, Schrauben in Heat-Set M3), Audio-Adapter von hinten in die Huelse schieben (Stirn liegt an der Wand, Klinke in der Senkung), Rueckhalter mit 2 M2.5 x 5 Senkkopf in Heat-Set M2.5 der Laschen, Kabel zum Pi legen. Fach mit Platten fuellen, Deckel verschrauben, Fach mit Doppelklebeband/Kleber auf den Boden setzen.
5. Fuesse einkleben (Boden und Rueckwand).
6. Rueckschale ueber die Ringzunge schieben, vier M3 x 5 Senkkopf einschrauben.

## Gewicht und Stabilitaet (`stability.py`, Ergebnis in `stability_result.txt`)

Annahmen: Display 450 g, Pi + HAT 80 g, Schale aus STL-Volumen x 1.27 g/cm3 x 0.80 (4 Perimeter plus 30 % Gyroid im Rest), Reibwert Gummifuss 0.6. Schub 10 N senkrecht auf das Glas an der oberen Glaskante. Ring 44 g, Rueckschale 146 g.

| Platten (79 g je, 200 x 34) | Gesamtmasse | Pos 1: Kippkraft | Pos 1: Rutschkraft | Pos 2: Kippkraft |
|---|---|---|---|---|
| 0 | 714 g | 1.9 N | 7.4 N | 4.1 N |
| 4 | 1123 g | 3.2 N | 11.7 N | 3.2 N |
| 7 (nominal) | 1361 g | 4.0 N | 14.2 N | 3.0 N |
| 10 (geometrisch nicht moeglich) | 1599 g | 4.7 N | 16.6 N | 3.0 N |

**Ergebnis:** Das Geraet kippt bei 10 N Schub am oberen Glasrand nach hinten, mit und ohne Gewicht (Position 1 schon ab 1.9 N, mit 7 Platten ab 4.0 N). Rutschen tritt mit 7 Platten nicht mehr auf. Fuer 10 N fehlten in Position 1 noch rund 2.5 kg im Fach. Die Kippkante liegt durch die Fuesse bei y = 84 (die Fuesse sitzen am Rand der ebenen Standflaeche). In Position 2 helfen die Platten nicht, weil sie hinter der Stuetzkante liegen. Das Gewicht gehoert also nicht als Kippschutz gegen 10 N, es senkt nur den Schwerpunkt. Ein Kippschutz braucht mehr Standtiefe (siehe needs decision).

## Gewichtsfach (Geometriegrenze)

Die Rundbuchsenkoerper (Durchmesser 20) belegen den Raum hinter der Fase. Das Fach muss deshalb unter der 45-Grad-Huellkurve y + z <= 92 liegen. Ergebnis fuer 200 x 60 Platten: **60 mm Breite passen nicht**, maximal ca. 38 mm bei 7 Lagen und ca. 30 mm bei 10 Lagen (Suche ueber 0 bis 60 Grad Neigung, gleiches Ergebnis). Standard ist deshalb Platten 200 x 34, 7 Lagen (14 mm), ca. 79 g je Platte, 555 g gesamt. 200 x 100 ist keine Option. Fuer 60 mm Breite bei 7 Lagen waere `b` um ca. 25 mm groesser noetig (Glas schwebt dann in Position 2 ueber 50 mm).

## USB-A, Audio, Fuesse

- **USB-A** (nur Stick): Seitenwand -X, vordere Haelfte (u = 50, d = 46), Pad und Flansch senkrecht zur geneigten Wand. Hoehe ueber dem Tisch ca. 31 mm (Pos 1) und ca. 45 mm (Pos 2), Seitenwaende liegen nie am Tisch, ein Stick 60 x 25 x 12 steht frei seitlich heraus. Kabel 30 cm zum blauen USB-3.0-Port des Pi (Pi-USB-Seite zeigt nach -X, Luftlinie ca. 80 mm).
- **Audio:** Huelse an der Fase, Spiel `ad_clr` 0.2 mm, Frontanschlag Wand mit Klinkenloch Durchmesser 8, aussen Senkung Durchmesser 13 x 3 tief (lokale Wand 5.5 mm), hinten Anschlag durch den Rueckhalter, der die 1 mm Schulter am Kragen 16 x 8 fasst (Kabel verlaesst ihn nach unten).
- **Fuesse:** Mulden 13.0 x 1.5 fuer Bumper 12.7 x 3.5 (2 mm Ueberstand) oder TPU-Fuss `tpu_foot.stl` (presst ein).

## Lueftung

Je drei Schlitze 3 mm in beiden geneigten Seitenwaenden (hinten, ausserhalb des USB-A-Pads) und drei Schlitze in der Rueckwand ueber dem CPU-Bereich.

## Abstaende (asserts)

Kleinster Abstand Einbauten/Wand: 0.5 mm (Rundbuchsen-Koerperkante zur Fasenwand, per Assert gefordert), Audio 3.0 mm, USB-C-Koerperspitze zur HAT-Oberkante 4.4 mm (gefordert 1.0), HAT zu den Waenden 23 mm, Pi-USB-C-Stecker zur Wand 13 mm, Flachbandkabel-Korridor 26 mm breit (Biegeradius >= 10).

## needs decision

- Rueckplatte: ist der Versatz 7.67 mm in der Frontansicht links oder rechts? Modell nimmt links an (wie v2). Spiegelung aendert x der Eckloecher von (-105.5 / +112.6) auf (-112.6 / +105.5) und die Pi-Position um ca. 7 mm.
- Rand: `margin` ist 3 statt 4, weil die Plattenloecher nur 3 mm (rechts/links 2.9 bis 6.9 mm, je nach Spiegelung) vom Glasrand liegen und der Senkkopf von hinten durch die Tasche muss. Mit margin 4 bleibt nur 0.33 mm Restwand.
- Stabilitaet: 10 N am oberen Rand kippt immer. Optionen: tiefere Standflaeche (Fuesse und Boden nach hinten verlaengern, Heck-Fuss), oder Kippschwelle neu festlegen (Bedienkraft ca. 2 bis 3 N).
- Gewichtsfach nur 34 mm breit (siehe oben); Entscheidung: Platten kuerzen, oder `b` vergroessern, oder Rundbuchsen mit kuerzeren Koerpern.
- Schwebehoehe in Position 2 ca. 35 mm statt 10 mm (an `b` gekoppelt).
- Flansch der Rundbuchsen (28 mm) und Pi-DSI-Anschlussposition sind Annahmen.
- Cutaway-Bild ist ein CGAL-Render (Schale gelb, Einbauten tuerkis), weil Schnittfarben in der Vorschau nicht moeglich waren.

## Bilder (`renders/`, 1600 x 1000)

`front_60deg.png` (nur Glas), `side_60deg.png`, `side_30deg.png` (Schwebefuge, Schraege), `rear_34.png` (Anschluesse), `cutaway.png` (Schnitt durch die Pi-Mitte), `exploded.png`.
