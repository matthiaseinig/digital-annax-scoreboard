# AnnaxBridge Gehäuse v5 (Stand: Teilumsetzung, siehe "Offen")

v5 baut auf v4.1 auf (der v4.1-Text steht unten unverändert, wo er noch gilt). Neue Teile: `sockel_shell` (Huelle oben geschlossen, mit Wangen und Schienentaschen), `bodenplatte` (von unten verschraubt, traegt Kabelkanal, Fuesse, Platinen-Bosse, Plattenhalter), `strut_rail_l` / `strut_rail_r` (Schlitzschienen), `rail_coupon` (Probedruck), `strut` (Vollplatte 90 mit Randflossen), `strut_bracket` (Halter mit Ohren, 4 x M3 in Einsaetze auf der Gehaeuserueckseite), `rueckwand`.

## Aenderungen v5 (Stand der Umsetzung)
- **Huelle/Bodenplatte**: Oberseite einteilig mit Waenden und Wangen, keine Schrauben oben; Oberkante 1 mm Fase (liegt beim Druck auf dem Bett), senkrechte Aussenkanten R6, Innenraum mit gleicher Wandstaerke (offset). Bodenplatte 2.5 dick im Falz (2 mm breit, buendig), 8 x M3 Senkkopf (M3 x 6) in Messing-Einsaetze M3 (Loch 4.1, Laenge 4) in Bossen der Huelle: (-96,38) (96,38) (-45,40) (45,40) (-96,118) (-96,150) (-60,168) (-26,168), ausserhalb Plattenstreifen, KFV-Zone, Platine, Rail. Kabelkanal (2 Rinnen, Rastrippen) und Fuesse (Ø13 x 4, Mulde 1.5) auf der Bodenplatte, Rinnen bleiben zum Tisch offen.
- **Strebenschienen (v5.1, ersetzen den T-Rail)**: zwei gespiegelte durchgehende Schlitzschienen als eigene Teile `strut_rail_l` / `strut_rail_r` (STL), x = +-45.3 bis +-52.3 (Schlitzkoerper 7) plus geschlossene Aussenkappe 2 mm bis +-54.3, y 72 bis 150, Oberkante zt + 5.5, 1 mm tief in Taschen der Huelle (0.2 Spiel), je 2 x M3 x 10 von innen (Boss unter der Decke) in Einsaetze M3 x 4 in der Schiene (y = 75.5 und 145.5, ausserhalb der Schlitze). Schlitze 3.6 breit, Waende senkrecht zur Strebenachse, offen entlang b, Boden s = -1.8, Wandoberkante s = +2.5, laufen durch die Schienenoberkante, Fase 0.6 am Mund. Druck: auf der Seite, Kappe auf dem Bett, Schlitze als Taschen nach oben (kein Ueberhang). Probedruck `rail_coupon` (Schlitze 40 und 65 plus Fussstummel mit Flosse).
- **Strebe (v5.1)**: Vollplatte 90 breit vom Gelenkauge (r 3.9) bis zum Fussrund r 3 (liegt auf der Huelle, Fussmitte zt + 3), L = 50, Randflossen 3.0 dick, 7 breit bei x = +-45 bis +-52, Unterkante s = -1.5, Oberkante s = +2.0. Gelenk jetzt bei u = 111 (vorher 108): dadurch Steg zwischen den Schlitzen 40/45 gleich 2.58 mm (bei u = 108 nur 2.11). Lager M4 wie bisher in den Halter-Ohren. **Druck: die Flossen haengen 1.5 bis 2.4 mm ueber dem Bett (7 x 3 mm Ausleger), ein stuetzenfreier Druck ist nicht erreicht**; kleine Stuetzen unter den vier Flossenkanten oder Flossen auf s >= -1.2 mit duenner Platte (dann verliert die Platte die ebene Auflage am Fussrund).
- **Wange/Front**: Wangenkontur laeuft tangential an die Oberkante der Huelle (kein Gipfel, keine Stufe mehr).
- **Rueckwand**: Lueftung 8 Schlitze 3 x 34 ueber CPU/PMIC plus 6 Ansaugschlitze unten; linke Schulter (u >= 103) fuer den Halter; UGREEN-Halter unten links (x = -52.5, Klinke durch den Boden), Kabeldurchlass im Band; Gravuren USB, AUDIO, 5V, GPIO auf der Rueckseite.
- **Sockel-Hinterwand/Anschlussfeld**: XP / XD 8 mm hoch, 0.6 tief, direkt ueber den Buchsen (Buchsen z = 19.5); AUDIO und 5V (6 mm) ueber den Rinnen.

## Stand v5.1 (Schienen) und Offen
Nachweise: `python3 hook_check.py` (shapely), `python3 stability.py`, `./csg_checks.sh`, `python3 cable_check.py`.
- **Rast (hook_check.py, Zahn 40/45/50/55/60/65)**: Strebenwinkel 13.7 / 22.8 / 32.0 / 41.6 / 51.9 / 63.9 Grad; Spiel 0.30 Wand und Boden; Steg zum Nachbarschlitz 2.58 / 2.58 / 3.84 / 4.63 / 4.48 / 4.48 mm (Forderung 2.4, in `enclosure.scad` als assert); Loesen: Drehung 5.3 bis 10.8 Grad (Hub am Fuss 4.6 bis 9.4 mm), kollisionsfrei bis die Flosse ueber der Schienenoberkante (zt + 5.5 + 0.3) steht. Tragfaehigkeit (zwei Flossen, Faktor 1.2): Flosse 38 N (Wurzelbiegung 25 MPa), Steg 78 N, Pressung 490 N, gesamt 62 N. Strebenzugkraft im Zugfall 2.9 bis 16.7 N: **kleinste Reserve 3.7** (bei 40 Grad; Forderung 1.5). Annahmen (25 und 30 MPa in der Schicht) ungeprueft am Probedruck.
- **Offen**: Fin-Unterkanten ohne Stuetzen nicht druckbar (siehe oben). Schlitzdecke bei den steilen Zaehnen (55 bis 65) ist eine Schneide (Keil 33 Grad am Mund), Fase 0.6 nimmt die Spitze weg; im Probedruck pruefen.
- **Gewichtsplatten/Hinweise v5**: CSG `v5_plate_shell` (frueher 182.6 mm3) war ein echter Treffer: Plattenanschlaege, Plattenwand, Kanalbuckel und Platinen-Bosse ragten durch die Lippe des Falzes. Behoben durch Reliefs in der Lippe (`ledge_relief`), Rest 10.7 mm3 liegt vollstaendig in z = 4.99 bis 5.00 (gewollte 0.01 Ueberlappung der Lippe mit der Platte).
- **Standsicherheit v5.1** (`stability_result.txt`, Platten auf einem Streifen y 49.8..109.8): Gesamtmasse ohne Platten 1081 g (Huelle 171, Bodenplatte 92, Rueckwand 141, Strebe 35, Schienen 2 x 4, Halter 9, Display 450, Pi 60, Elektronik 150 g). Pflichtfaelle (Druck auf das Glas, 10 N nach unten): kleinster Faktor 1.0 bei 65 Grad ohne Platten, 2.2 mit 10 Platten (bei 40 Grad 3.5 bzw. 8.0). Zusatzfaelle (Zug am Glas): 0.33 ohne Platten, 1.11 mit 10 Platten bei 65 Grad. Plattenfach: 200 x 60 Platten passen vorn auf einen Streifen (y 49.8 bis 109.8); auf zwei Streifen sind sie hinten nicht moeglich (KFV-Zone x >= 73.5 und Platine), nicht erzwungen.
- **connector_side="rear"**: Stecker (Rundstecker Ø17 x 55 plus Kabel Ø8 x 40) ragen von der Hinterwand 97 mm nach hinten (Gesamttiefe y bis etwa 271 statt 174 mm); rechnerisch aus den Modellmassen, nicht gerendert.
- **Nicht erledigt**: UGREEN waagerecht (Punkt 2): mit Koerper 40 + Stecker 26 frei + Biegung R15 braucht die Waagerechte etwa 83 mm links der senkrechten Kabellinie; die Huelle hat im unteren Band nur 73.5 mm innen links (x = -76 ist die Nabe, dahinter die Wange). Es geht nur, wenn die senkrechte Linie bei x etwa +12 statt -4 liegt (Seitenversatz im Plan unterhalb des Scharniers, R 15), und der USB-Kabelschwung (70 mm) zum Pi-Port ist dort nicht verlegbar (im oberen Band endet die Wand bei x = -48). Nicht modelliert, braucht eine Entscheidung. Wangenschwanz (haengt beim Druck von oben frei), Wangenecke R6, Rahmen-Rueckwand (Blende 2 bis 3 mm, kein Eingriff in die Rueckwand noetig), Renders und Hardware-Tabelle: offen.
- **Kabel (Entscheidung des Eigners)**: Display-Strom ueber sein Standardkabel an Pi-Pin 2 (5V) und 6 (GND), Netzteil-USB-C direkt am Pi wie v4.1 (Kanalrinne rechts). die Schnittstellenplatine: 5-adriges Kabel (Rundkabel Ø 5 oder flaches 5er-Band) mit 90-Grad-Dupont auf Pin 4, 9, 14, 7 (XD), 8 (XP), durch den vorhandenen Wandschlitz (28 x 12) und die Kanalaussparung (72 x 11.5), die fuer 10 x 6 reichlich gross sind. `cable_check.py` (nur Wegmodell, kein CAD): Gesamtlaenge 261 / 260 / 259 mm bei 40 / 52.5 / 65 Grad, Spreizung 1.4 mm (der Austritt liegt nahe der Drehachse): 30 cm Kabel passt mit 39 mm Rest (Schlaufe), 25 cm nicht.

---

# AnnaxBridge Gehäuse v4.1

Parametrisches OpenSCAD-Modell `enclosure.scad` (OpenSCAD 2021.01, Maße in mm) für Waveshare 10.1-DSI-TOUCH-A, Raspberry Pi 4, Sockel mit Gewichtsfach.
v3 liegt unverändert in `enclosure_v3.scad` (`stl_v3/`, `renders_v3/`, `README_v3.md`, `stability_v3.py`).

Parameter oben in der Datei: `alpha` (40 bis 65, Zahnwinkel 40 / 45 / 50 / 55 / 60 / 65), `connector_side` ("right" | "rear"), `audio` ("ugreen" Standard | "pi" | "none"), `show_strut`. Ansichten: `part=assembly | top | exploded | cutaway | bottom | back | usb`. Druckteile: `rueckwand_print`, `sockel_print`, `sockel_deckel_print`, `strut_print`, `audio_stop_print`. Einbaulagen für `stability.py`: `*_asm`.

Skripte: `./render.sh` (alle Renderbilder), `./export_stl.sh` (STL und Einbaulagen), `python3 stability.py > stability_result.txt` (Standsicherheit und Haken), `python3 hook_check.py` (Haken-Nachweis), `./csg_checks.sh` (CSG-Schnittprüfungen, dauert etwa 5 Minuten), `python3 drawings/make_drawing.py` (drei Zeichnungen), `node drawings/render_png.js x.svg x.png`.

## Konzept

- **Rückwand** (ein Teil): hinter dem Glas 3 mm eingerückt (frameless), Deckplatte 3 mm + Rand, gesamt 16 mm inkl. Modul, vier M2.5 x 6 Senkkopf in die Eckschrauben der Platte (218.1 x 133.0). In der Mitte das Pi-Gehäuse, Tiefe 36.3 (10.8 + 5 Bolzen + 17 + 1 + 2.5), unteres Band 152 breit (trägt die Naben), oben links nur 124 (die linke Wand sitzt 3 mm vor dem Pi, damit ein USB-Stick durch das Fenster direkt im Pi steckt). Pi auf dem Lochbild 58 x 49 der Platte (zentriert, x = -42.5 bis 42.5); USB/Ethernet-Kante links, USB-C / Micro-HDMI / Klinke nach unten, GPIO oben.
- **Sockel** (ein Teil, mit Wangen): 212 x 150 x 40 (Wand 2.5), Vorderwand 50° nach hinten geneigt (die Wangen sind in die Schrägwand integriert), Deckel mit M3 x 5 Senkkopf in M3 x 4 Einsätze. Innen Gewichtsfach vorn für Platten 200 x 60 x 2 (bis 10, Fach 202 x 62, y = 48 bis 112, die Schrägwand ist die vordere Anlage), die Schnittstellenplatine 65 x 56 x 18 auf M2.5-Einsätzen (58 x 49, Bosse 9 hoch, Mitte x = 30, y = 142), Anschlussfeld mit 2 x Lumberg KFV 60 (XP / XD) am hinteren Ende der rechten Seitenwand (y = 126 und 156, Teilung 30; die Stecker ragen 55 mm plus Kabel nach rechts, 70 mm frei). Kein USB-C- und kein Audio-Anschluss im Sockel.
- **Neigung** (Display zum Tisch) 40 bis 65°: Drehachse M5 10.5 mm über dem Tisch. Die zwei Display-Gummipuffer liegen auf einem Kreisbogen um die Drehachse (Radius 10.5), dadurch bleibt die Auflage in 40 bis 65° auf +-0.25 mm am Tisch. Das Glas selbst schwebt je nach Winkel 9 bis 17 mm über dem Tisch.
- **Drehachse** (je Seite): 1 x M5 x 30, 1 große Unterlegscheibe (Ø15) unter dem Kopf, 1 Gleitscheibe M5 (DIN 125, Ø10 x 1.0) zwischen Wange und Nabe, 1 Nyloc M5 in der Sechskanttasche der Nabe (von innen). Die Nabenaußenseite trägt einen Lagerring Ø11 x 0.5 (Anlage der Gleitscheibe); Ring, Scheibe und 0.2 Spiel ergeben die Wangenlage `cheek_x0 = 79.9`. Wangen 8 dick (x = ±79.9 bis ±87.9), Rippen außen, Kontur um das überstrichene Display ausgeschnitten (Abstand 1.5). Die Schraube wird nur leicht angezogen; den Winkel hält die Strebe.
- **Strebe mit Haken** (Pflicht, Entscheidung des Eigners: Haken am Strebenfuß): Strebe 36 breit (Vollprofil, Gelenkauge r 3.9, Fuß r 3) hängt zwischen den Gehäuseohren (6 dick, x = ±18.5 bis ±24.5). Lager M4 mit Nyloc M4 in einer Sechskanttasche (SW 7.4 x 3.6) im rechten Ohr. Der Fuß ruht auf dem Deckel; an seinen Seiten sitzen zwei Flossen (x = ±18 bis ±25, 3.0 dick, 7 breit, Oberkante 1.5 über der Strebenachse). Je Zahn (40 bis 65°) stehen im Deckel zwei Hakenblöcke mit einem Schlitz 3.6 breit (Spiel 0.3 je Seite): die Schlitzwände stehen senkrecht zur Strebenachse und halten damit Zug und Druck ohne Reibung. Ein 10-N-Zug am oberen Glasrand (öffnendes Moment 1110 bis 1270 Nmm) belastet die Strebe mit 12 bis 17 N, der Haken trägt etwa 53 N (Reserve 3.2 bis 4.2). **Winkel ändern:** Strebenfuß etwa 8 mm anheben (die Flossen gleiten um das Gelenk aus dem Schlitz), auf den nächsten Zahn setzen, absenken; kein Werkzeug. Außen schließt eine 2 mm Kappe (x 25.3 bis 27.3) den Block, sie stützt beim Druck die Schlitzdecke. Gravur 40 / 50 / 65 neben den Blöcken (x = 31).
- **Kabelweg**: Kabelkanal 72 x 11.5 im Gehäuseboden nahe der Drehachse (x = -20 bis 52), Wandschlitz 28 x 12 in der Schrägwand des Sockels (mittig), darunter zwei Rinnen unter dem Sockel (siehe unten). Durch den Kanal: USB-C Strom (Stecker direkt im Pi, Weg nach unten) und GPIO-Kabel von die Schnittstellenplatine; das Audiokabel läuft vom Halter her in die linke Rinne.
- **Kabelrinnen unter dem Sockel** (symmetrisch zu x = 0): zwei Rinnen, Mitten x = -4 (Audio Ø6) und x = +4 (USB-C Ø4.5), Breite 6.4, Trennsteg 1.6, Außenstege 2.0, Decke innen z = 7.4, Kabelmitte z = 4.4. Offene Grube vorn (y = 31 bis 44, Auflagen y = 37 bis 40), dann Rinne mit Decke geradeaus durch die Hinterwand (Auslass y = 174, 14.4 breit x 4.9 hoch). Rastrippen (Dreieck, 45°, ohne Stützen) bei y = 50, 100, 128, 156, 168: Audio 0.9, USB-C 1.5 je Seite. Die Buckel und zwei Rippen bei x = ±70 tragen die Gewichtsplatten (z = 8.8). Kabel laufen am Scharnier mit R >= 15 auf die Mittellinie.
- **Audio** (`ugreen`, Standard): der UGREEN-Adapter (Körper 40 x 18 x 10, Kragen 2.5) steckt direkt in einen USB-A-Port des Pi (Fenster in der linken Wand). Sein Körper sitzt im Halter an der linken Wand (Stadion 18.4 x 10.4, u = 64 bis 112), Klinke nach unten (Senkung Ø13 x 3, Loch Ø8), das 3.5-mm-auf-Cinch-Kabel steckt direkt in der Klinke. Der Anschlag oben (2 x M2.5) hält den Körper, zwei Binderblöcke 8 x 14 x 8 unter der Klinke entlasten das Cinch-Kabel. Variante `pi`: 3.5-mm-Stecker (bis Ø10 x 40) direkt in die Pi-Klinke (x = -11.0, u = 44), Sattel hinten, Kanal in d auf 26.5 erweitert. Der seitliche Kabelweg des Audiokabels (etwa 55 mm, R 15) ist nur als Pfad gezeichnet, nicht nachgewiesen.
  **Adapterkabel 70 mm (vom Eigner gemessen, früher 50 mm angenommen)**: Prüfung der aktuellen Lage (Stecker im vorderen Stapel unten, u = 72, Stecker 14 mm lang; Halter links, Kabelkragen oben bei u = 112, x = -59.1; Biegeradius >= 10): das Kabel verlässt den Kragen nach oben und muss in einer Haarnadel zum tieferen Stecker zurück. Das braucht etwa 87 mm Kabel (Viertelkreis 15.7 + 25 gerade + Halbkreis 31.4 + 10) und einen Schenkelabstand von mindestens 20 mm, vorhanden sind 8.5 mm. **Mit 70 mm und R >= 10 ist die aktuelle Lage nicht verlegbar** (Fehlbetrag etwa 17 mm, zu enge Schleife). Der Halter ist deshalb noch nicht an 70 mm angepasst: offene Entscheidung (Halter tiefer setzen ist durch das untere Gehäuseband bis u = 48 und die Wange blockiert, Klinke bleibt nach unten). Nicht geklärt, siehe Offene Annahmen.
- **Deckel-Ecke hinten rechts**: Pfosten-Säule bei (68, 140) mit Kegelfuß (Abstand 1.5 zur KFV-Zone x >= 73.5 und zur Platine) und oben aufgesetzte Rippen 2.4 x 5 (Längsrippe x = 83, y = 114 bis 172; Querrippen y = 122 und 150).
- **USB-A-Fenster** links: u 60 bis 102, d 14.5 bis 34.5 (beide USB-Stapel offen; Ethernet bleibt verdeckt).

## Stückliste (alle Teile, Stückzahl)

| Teil | Anzahl |
|---|---|
| Schraube M5 x 30 (Drehachse) | 2 (1 je Seite) |
| Große Unterlegscheibe M5 (Ø15) | 2 (1 je Seite) |
| Gleitscheibe M5 (DIN 125, Ø10 x 1.0, Stahl oder Nylon) | 2 (1 je Seite) |
| Nyloc M5 | 2 (1 je Seite) |
| Schraube M4 x 55 Linsenkopf (Strebenlager, nicht gekürzt, siehe unten) | 1 |
| Nyloc M4 (DIN 985, Höhe 5.0, SW 7) | 1 |
| Scheibe M4 ISO 7092 (Kleinserie, Ø8 x 0.8) unter dem Kopf; DIN 125 (Ø9) stößt 0.3 mm an die Gehäuserückseite (CSG); unter der Mutter keine | 1 |
| Deckel M3 x 5 Senkkopf | 11 (10 + Säule) |
| Einsatz M3 x 4 (OD 5, Loch 4.1) | 11 (Deckel) |
| Pi: Abstandsbolzen M2.5 x 5 / Schraube M2.5 x 6 oder 8 Linsenkopf | je 4 |
| Rückwand an Platte M2.5 x 6 Senkkopf | 4 |
| Platine: M2.5 x 5 / Einsatz M2.5 x 4 (OD 3.5, Loch 3.7) | je 4 |
| Audio-Halter (ugreen): M2.5 x 5 Senkkopf / Einsatz M2.5 x 4 | je 2 |
| Kabelbinder 2.5 mm | 8 (A: 1, B: 2, C oder D: 1, 4 Reserve) |
| Gummifüße Ø13 x 4 (Mulde Ø13.5 x 1.5) | 4 |
| Display-Puffer Ø8 x 1.5 (Mulde Ø8.4 x 0.5) | 2 (+ Reserve) |
| KFV 60 (Mutter M18 x 0.75) | 2 |

**Länge der Strebenschraube (CAD, `csg_checks.scad`)**: Kopfunterseite x = -25.3 (Scheibe Ø8 x 0.8 vor dem linken Ohr, außen x = -24.5), Mutter im Taschenboden x = 20.9 bis 25.9. Mindestlänge 51.2 (Spitze bündig mit der Mutter), mit einem Gewindegang (0.7) Überstand 51.9. Die frühere Handrechnung M4 x 52 war knapp und keine Normlänge: **M4 x 55** (Normlänge) passt ohne Kürzen, Spitze steht 3.8 mm über die Mutter, dort ist frei (Prüfung unten).

**Kabelbinder-Stellen** (schwarz in den Renderbildern, `drawings/gehaeuse_v4_hinten.svg`): A USB-C am Pi (Blöcke x = 18.3..26.3 und 36.3..44.3, u 5.5..21, Binder u = 16.5), B GPIO (2 Blöcke x = 65.5..73.5, u = 40 und 70), C Cinch unter der Klinke (ugreen), D Pi-Klinkenstecker (pi).

**Öffnungen** (D-System, u ab Glasunterkante, d Tiefe; Maße und Lage in `drawings/gehaeuse_v4_hinten.svg`): 1 USB-A-Fenster linke Wand x = -48, u 60 bis 102, d 14.5 bis 34.5. 2 USB-C-Strom: Stecker am Pi bei x = 31.3, Kabel nach unten durch 4. 3 Klinken-Austritt des UGREEN-Halters: Ø8 (Senkung Ø13 x 3) bei x = -59.1, u = 64, d = 25.5. 4 Kabelkanal im Gehäuseboden: x -20 bis 52, d 13.5 bis 25 (pi: 26.5). 5 GPIO-Adern durch denselben Kanal (x = 11.5) und den Wandschlitz. 6 Pi-Klinke (Variante pi) x = -11.0, u = 44, d = 20.4. 7 Lüftung 4 x 2.5 x 20 in der Rückwand bei x = 8 bis 18.5, u 62 bis 82. Sockel: Wandschlitz x -14 bis 14, Grube y 31 bis 44 (E1), Auslass Hinterwand (E2).

**Mittigkeit**: der Sockel ist auf die Plattenmitte (x = 0) zentriert, das Glas sitzt 3.52 mm daneben (xg, 1.7 % der Breite); Wangen, Naben und Kanal hängen an x = 0.

## Nachweise

**Haken** (`hook_check.py`, analytisch mit exakten konvexen Polygonen im Schnitt y-z, Ausgabe in `stability_result.txt`), je Zahn 40 / 45 / 50 / 55 / 60 / 65° (Strebenwinkel 16 / 26 / 35 / 46 / 57 / 71°):
- Spiel Flosse zu Schlitzwand, Schlitzboden: 0.300 mm je Seite; Fuß ruht auf dem Deckel (Abstand 0.00 bis 0.74).
- Schlitzwände senkrecht zur Strebenachse (Abweichung 0.00°); Kontaktfläche s = -2.6 bis +1.5 enthält die Achse (s = 0): die Reaktionskraft liegt auf der Strebenachse, kein Moment um das Gelenk, keine Reibung nötig, der Haken hält bis zum Materialversagen.
- Lösen: Drehung der Strebe um das Gelenk um 6.8° (Hub am Fuß 2.0 bis 5.2 mm, 5.3 mm entlang des Schlitzes), die Flosse bleibt dabei mindestens 0.227 mm von allen Wänden entfernt. Zahnwechsel: Fuß muss 8 mm über dem Deckel gleiten, damit die Flossen über die Nachbarblöcke kommen.
- Tragfähigkeit (PLA, Schichten parallel zum Bett): Flosse 44 N, Wand 32 N je Flosse (zulässig 10 MPa quer zu den Schichten), Flächenpressung 574 N; mit Faktor 1.2 für ungleiche Lastverteilung 53 N. Strebenzug im Pflicht-Zugfall 3.4 bis 16.6 N (10 N am oberen Glasrand): **kleinste Reserve 3.2** (Forderung 1.5, bei 65°).
- Druckbarkeit ohne Stützen: Deckel liegt flach, die Blöcke wachsen nach oben. Die Schlitzdecke (Wandfläche zum Schlitz) ist bei 40 / 45 / 50 / 55 / 60 / 65° um 74 / 64 / 55 / 44 / 33 / 19° gegen die Waagerechte geneigt und ragt 1.5 / 2.3 / 3.1 / 3.8 / 4.4 / 5.0 mm waagerecht frei aus. Ab 55° liegt sie unter 45°: kurzer Ausleger (außen durch die Kappe gestützt, innen frei), im Probedruck prüfen, beim 65°-Zahn ist leichtes Durchhängen möglich (die Hakenfläche ist das Hinterteil der Wand, nicht die Decke außen). Die Strebe liegt beim Druck flach auf der Breitseite, die Flossen sitzen in derselben Schicht, keine Stützen.

**CSG-Schnittprüfungen** (`csg_checks.sh`, OpenSCAD-Schnittmenge, Ergebnis leer = keine Kollision; Kontrollen mit absichtlichem Versatz treffen):
- Gleitscheibe auf dem Lagerring (cheek_x0 79.9): Schnitt Scheibe/Wange, Scheibe/Rückwand bei 40 / 52.5 / 65° und der Luftspalt Scheibe..Wange leer (Ring 78.2..78.7, Scheibe 78.7..79.7, Wange ab 79.9).
- USB-Fenster (d 14.5..34.5): nimmt dem Audio-Halter 969 mm³ weg (x -49 bis -46.1); kleinste Wand zwischen Adapterhöhle und Fenster 0.9 mm (Sonde 0.85 leer, 0.95 trifft). Fenster liegt 3 mm vor dem Pi.
- Deckelrippen und Deckel gegen die KFV-Mutterzone (z oben 36.5): leer; Sockel gegen die Zone leer; Rippen gegen Sockel leer.
- die Schnittstellenplatine gegen Sockel (Bosse), Deckel und Gewichtsplatten: leer.
- Strebe mit Flossen gegen Rückwand bei 40 / 52.5 / 65°: leer (nach dem Fix, siehe unten); Strebe gegen Deckel und Sockel in allen sechs Zähnen und gegen das Display: leer.
- Strebenlager: Schraube (auch in voller Länge 55, Spitze bei x = 29.7), Mutter (mit dem Display gedrehter Sechskant), Kopf und Scheibe Ø8 gegen Ohren, Strebe, Sockel, Deckel: leer; Kontrolle mit 0.5 mm Versatz trifft. Mit der Scheibe Ø9 (DIN 125) wurde 0.3 mm Überschneidung mit der Rückwand gefunden, daher ISO 7092.

**Fix aus den Prüfungen**: das Gelenkauge der Strebe (r 5 um d = 40.5) ragte 0.8 mm in die Rückwand (d = 36.3, 103 mm³ in allen Winkeln); Auge jetzt r 3.9 (0.3 Abstand, Ringwand um das Loch 1.7).

## Maße

| Größe | Wert |
|---|---|
| Sockel Breite x Tiefe x Höhe | 212 x 150 x 40 (44.9 mit Deckel) |
| Gesamttiefe mit Wangen | 183.9 |
| Wangen außen | x = ±87.9 (Wangen 79.9 bis 87.9) |
| Glasoberkante bei 50° | 130 über dem Tisch |
| Gehäuse | 152 (unten) / 124 (oben), Tiefe 36.3, Höhe u = 3 bis 122 |

Asserts in `enclosure.scad` (Clearances über 40 bis 65°, Schritt 2.5°): Gehäuse gegen Tisch (min. 0.2 mm), Gehäuse gegen Sockel-Vorderwand (min. 5.0 mm), Rückwand-Rand gegen Sockel, Rückwand-Rand über den Steckern (+5), Zahnabstand >= 7, Pi/DSI-Biegeradius 10, Pi gegen linke Wand, Bett.

## Teile, Druck (Bambu A1 256 x 256 x 256, PLA)

4 Wandlinien, 15 % Gyroid, 0.2 mm Schicht, keine Stützen.

| Teil | Datei | Maß X x Y x Z | Ausrichtung | Filament |
|---|---|---|---|---|
| Rückwand | `stl/rueckwand.stl` | 233.6 x 142 x 34.5 | Vorderseite (zur Platte) auf dem Bett | PLA matt dunkelgrau |
| Sockel mit Wangen | `stl/sockel.stl` | 212 x 183.9 x 40 | Unterseite auf dem Bett | PLA mittelgrau |
| Sockeldeckel mit Hakenblöcken | `stl/sockel_deckel.stl` | 212 x 116.4 x 10.6 | flach, Blöcke oben | PLA mittelgrau |
| Strebe mit Flossen | `stl/strut.stl` | 50 x 51.9 x 7.8 | flach auf der Breitseite (untere Tangente), Flossen seitlich | PLA orange |
| Audio-Anschlag (`audio="ugreen"`) | `stl/audio_stop.stl` | 34.6 x 15.2 x 2 | flach | PLA mittelgrau |

## Befestigung je Verbindung

| Verbindung | Befestigung |
|---|---|
| Rückwand an Platte | 4 x M2.5 x 6 Senkkopf schwarz (3 mm Sitz, 3 mm Eingriff, Gewindetiefe messen) |
| Pi auf Platte | 4 x Abstandsbolzen M2.5 5 mm, 4 x M2.5 x 6 oder 8 Linsenkopf |
| Drehachse je Seite | M5 x 30, große Scheibe, Gleitscheibe M5 zwischen Wange und Nabe, Nyloc M5 in der Sechskanttasche der Nabe |
| Strebe | M4 x 55 mit Scheibe unter dem Kopf (links), Nyloc M4 in der Tasche im rechten Ohr |
| Deckel | 10 x M3 x 5 Senkkopf schwarz in M3 x 4 Einsätze plus 1 an der Säule |
| Platine | 4 x M2.5 x 5 in M2.5 x 4 Einsätze |
| KFV 60 | Flansch Ø20 außen, Mutter M18 x 0.75 innen |
| Netz- / Cinch-Kabel | Kabelbinder 2.5 mm durch die Binderblöcke |
| Audio-Halter (ugreen) | Anschlag 2 x M2.5 x 5 Senkkopf in 2 Einsätze |
| Gummifüße / Puffer | 4 x Ø13 x 4 in Mulde Ø13.5 x 1.5; 2 x Ø8 x 1.5 in Mulde Ø8.4 x 0.5 |

## Montageablauf

1. Einsätze setzen (Deckel, Platine, Audio), Gummipuffer und -füße kleben.
2. Rückwand an die Platte schrauben, Pi auf Bolzen, Flachbandkabel, Netzkabel (USB-C direkt im Pi) und GPIO-Kabel durch den Kanal und binden, UGREEN in den Pi-Port stecken und in den Halter setzen (Anschlag zu).
3. Sockel: KFV einbauen, Platine, Platten, Deckel zuletzt.
4. Rückwand zwischen die Wangen setzen, je Seite Gleitscheibe auf den Lagerring, Drehachse M5 x 30 mit Scheibe und Nyloc leicht anziehen (Display schwenkt von Hand).
5. Strebe: Lager M4 x 55 mit Scheibe und Nyloc, Flossen in die Schlitze des gewählten Zahns setzen.

## Winkel einstellen

Display mit einer Hand halten, mit der anderen den Strebenfuß etwa 8 mm anheben (die Flossen gleiten aus den Schlitzen), das Display auf 40 bis 65° schwenken (Gravur 40 / 50 / 65 neben den Blöcken), Fuß auf den passenden Zahn senken: die Flossen fallen in die Schlitze und halten Zug und Druck.

## Standsicherheit (Auszug, siehe `stability_result.txt`)

10 N normal auf das Glas bzw. senkrecht nach unten am oberen Glasrand, Gummi/Tisch µ = 0.6 (Annahme), PLA 1.24 g/cm³ x 0.85:

| Platten | Gewicht | 40° | 45° | 55° | 65° |
|---|---|---|---|---|---|
| 0 | 1.07 kg | 3.5 | 2.2 | 1.3 | 1.0 |
| 5 | 1.77 kg | 5.7 | 3.7 | 2.2 | 1.6 |
| 10 | 2.47 kg | 8.0 | 5.1 | 3.1 | 2.2 |

Werte = Grenzkraft / 10 N (kleinster der Pflichtfälle, Rutschen oder Kippen). Ohne Platten gleitet der Sockel bei 65° bei etwa 10 N. Zusatzfälle (Zug am Glas, 10 N nach oben): 0.3 bis 0.46 ohne Platten, 0.7 bis 0.9 mit 5, 1.1 bis 1.3 mit 10 Platten (nur mit voller Beladung kippsicher). Strebe: Druckfall höchstens 22 N, Zugfall (Display hebt ab) 3.4 bis 16.6 N, vom Haken gehalten.

## Offene Annahmen

Plattengewinde (Tiefe) und Pi-Lochgewinde auf der Platte messen; DSI-Port des Pi liegt rechts (SD-Seite), Flachband 120 mm reicht; Adapterkabel 70 mm gemessen, Halterlage dafür noch nicht lösbar (Haarnadel braucht etwa 87 mm, siehe Audio); Plattengewicht 140 g je Platte geschätzt; Festigkeitswerte des Hakens (PLA 10 bzw. 25 MPa) sind Annahmen; Haken im Probedruck prüfen (Ausleger der Schlitzdecke bei 55 bis 65°). Der Audio-Halter hängt nach dem USB-Fenster nur noch mit u 102 bis 112 an der Wand (0.5 mm Überlappung): bei Bedarf Rippen unter dem Halter ergänzen.

## Zeichnungen und Renders

`drawings/gehaeuse_v4.svg/.png` (Gesamtzeichnung: Seiten-, Rück-, Draufsicht), `drawings/gehaeuse_v4_hinten.svg/.png` (Rückwand von hinten: Öffnungen 1 bis 7, Bindestellen A bis D), `drawings/gehaeuse_v4_unten.svg/.png` (Sockel von unten: Rinnen, Rastrippen, Füße, E1 / E2). Erzeugung: `python3 drawings/make_drawing.py`, dann `node drawings/render_png.js <name>.svg <name>.png`. `drawings/cheek2d.svg` kommt aus `openscad -D 'part="cheek2d_svg"'`.

Renders (1600 x 1000, `./render.sh`): `front_34`, `rear_34`, `side_40`, `side_50`, `side_65`, `exploded`, `back_screen`, `back_screen_34`, `bottom`, `bottom_34`, `usb_side`, `top_connectors`, `cheeks`, `connectors`, `cutaway`, `rear_connector_rear`, `rear_audio`, `strut_hook` (Nahaufnahme des Hakens im Zahn).
