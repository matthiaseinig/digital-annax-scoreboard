[English](PRINTING.md) | Deutsch

# Die Teile drucken

Welche Platten du druckst, was auf jeder Platte liegt, und die Einstellungen. Der Drucker des ersten Baus ist ein Bambu Lab A1
(Bett 256 x 256 mm) mit PLA Basic auf texturierter PEI-Platte. Jeder Drucker mit mindestens 250 x 250 mm Bett geht. Das größte Teil ist
243,9 x 150,7 mm (Rückwand und Glasring), und Platte 1 füllt das Bett fast ganz (Fläche 240 x 242 mm).

Weiter: [Stückliste](BOM.de.md) (Filament und Kosten), [Zusammenbau](ASSEMBLY.de.md), [Fotogalerie](README.de.md).

> Die Plattendateien und die Entwurfsnotizen gehören zur Gehäuseversion **v9** (Entwurfsrunden 10 bis 13, Issues #115 und #147). Die
> v9-Platten liegen in [hardware/enclosure/stl/v9/plates](../../hardware/enclosure/stl/v9/plates); die deutschen Entwurfsnotizen mit
> allen Maßen stehen in [hardware/enclosure/README.md](../../hardware/enclosure/README.md). Ältere Dateien (v8.x:
> `stl/rueckwand.stl`, `stl/hatch.stl`, `b3d/out/print_plate_*.3mf`) sind Verlauf: nicht drucken.

## Einstellungen für jede Platte

| Einstellung | Wert |
|---|---|
| Schichthöhe | 0,2 mm |
| Wände | 4 Wandlinien |
| Füllung | 15 % Gyroid |
| Brim (Rand) | **keiner, auf keiner Platte** |
| Elefantenfuß-Kompensation | 0,15 mm (am wichtigsten beim Glasring, der mit der Sichtkante auf dem Bett liegt) |
| Stützen | keine, außer an der Rückwand (Platte 5, Baumstützen, unten). Die Strebe hat eine eingebaute Abbrechstütze |
| Material | PLA. Drucke die Probedrucke im selben Material wie die Teile |

Jede 3MF enthält alle Teile als benannte Objekte, schon in Drucklage, mittig auf dem 256 x 256 Bett mit 6 mm Rand rundum.
Platte öffnen, die Einstellungen oben prüfen, slicen, drucken. Passt eine Platte nicht auf dein Bett, drucke die Teile einzeln: die Lage jedes Teils
steht in der Tabelle unten.

## Die Platten

| Datei | Inhalt | Teilemaße (mm) | PLA-Schätzung |
|---|---|---|---|
| `print_plate_v9_1.3mf` | Fußplatte mit Wangen, KFV-Kapsel, Deckel links, zwei Schienen | 239,0 x 196,6 x 18,2; 89,0 x 28,5 x 48,9; 50,2 x 22,2 x 79,1; 2 x 98,1 x 6,0 x 9,0 | 190 g |
| `print_plate_v9_2.3mf` | Fußdeckel, Strebenhalter | 233,6 x 204,1 x 2,2; 104,0 x 15,0 x 15,8 | 105 g |
| `print_plate_v9_3.3mf` | Strebe | 104,0 x 86,9 x 7,8 | 55 g |
| `print_plate_v9_4.3mf` | Glasring (Displayrahmen) | 243,9 x 150,7 x 13,4 | 23 g |
| `print_plate_v9_5.3mf` | Rückwand | 243,9 x 150,7 x 25,3 | 130 g, plus Baumstützen |
| `print_plate_v9_6.3mf` | Probedrucke: Fit, Wange, KFV (optional, zuerst drucken) | 70,7 x 28,0 x 23,0; 89,6 x 23,0 x 18,2; 48,3 x 16,5 x 18,0 | 32 g |
| `print_plate_v9_1b_foot_cover.3mf` | Fußdeckel allein (Nachdruck) | 233,6 x 204,1 x 2,2 | 97 g |
| `print_plate_v9_lid.3mf` | Deckel links allein (Nachdruck) | 50,2 x 22,2 x 79,1 | 10 g |
| `print_plate_v9_bracket.3mf` | Strebenhalter allein (Nachdruck) | 104,0 x 15,0 x 15,8 | 8 g |

Die Gewichte sind Schätzungen aus dem Teilevolumen (Volumen x 1,24 g/cm3 x 0,85 für Wände und Füllung); siehe
[BOM.de.md](BOM.de.md#filament). Die Slicer-Werte und die Druckzeiten sind unbestätigt, außer bei der Rückwand (unten). Der ganze Satz
(Platten 1 bis 5) wiegt etwa 500 g, eine Rolle.

Die Platten 1b, Deckel und Halter sind Nachdruckplatten: dieselben Teile wie auf den Platten 1 und 2, allein, damit du ein Teil neu drucken kannst. Die
Renderings unten zeigen jede Platte, wie sie auf dem Bambu-Bett liegt (Umriss 256 x 256 mm), schräg von oben vorn gesehen.

### Platte 1: Fußplatte, KFV-Kapsel, Deckel links, Schienen

![Platte 1 auf dem Bett: Fußplatte, KFV-Kapsel, Deckel links und die zwei Schienen](images/plates/plate-1.png)

* **Fußplatte:** kopfüber, also liegen die Oberseite und die Wangenkanten auf dem Bett und die Stahltaschen zeigen nach oben
  (wie im Rendering). Keine Stützen. Die Decken der zwei Schienentaschen sind kurze Brücken (9 mm); sonst braucht nichts Stützen.
* **KFV-Kapsel:** Rückseite auf dem Bett, die runden Buchsenlöcher waagerecht. Keine Stützen.
* **Deckel links:** Unterkante auf dem Bett. Keine Stützen.
* **Schienen:** auf der Seite, die Kappe unten. Keine Stützen.

### Platte 2: Fußdeckel und Strebenhalter

![Platte 2 auf dem Bett: der Fußdeckel und der Strebenhalter](images/plates/plate-2.png)

* **Fußdeckel:** Oberseite auf dem Bett, die Unterseite (Fußseite) ist also die letzte Schicht. Die fünf kleinen Fußmarkierungen (Durchmesser
  8,6 mm, 0,2 mm tief) sind ein Loch von einer Schicht in der letzten Schicht. Keine Stützen.
* **Strebenhalter:** Plattenfläche nach unten. Keine Stützen.

### Platte 3: Strebe

![Platte 3 auf dem Bett: die Strebe](images/plates/plate-3.png)

Flach. Die Strebe hat eine **eingebaute Abbrechstütze** unter ihren zwei Flossen. Keine Slicer-Stützen dazu. Die Stütze nach dem Druck
abbrechen.

### Platte 4: Glasring

![Platte 4 auf dem Bett: der Glasring](images/plates/plate-4.png)

Die **sichtbare Vorderkante liegt auf dem Bett**, der Klebeflansch mit der Zunge zeigt nach oben. Keine Stützen (die 55-Grad-Schräge ist Teil
des Rings). Kein Brim, Elefantenfuß-Kompensation 0,15: ein Brim hinterließ einen Grat an der Glasringfläche.

### Platte 5: Rückwand (die mit den Stützen)

![Platte 5 auf dem Bett: die Rückwand](images/plates/plate-5.png)

Die Vorderseite (die Klebefläche zum Ring) liegt auf dem Bett, die Rückseite der Wand ist also eine Decke etwa 22,8 mm über dem Bett.
Diese Platte braucht **Baumstützen**:

* Stützentyp **Baum (auto)**.
* **"Nur auf der Bauplatte" aus.** Die Stützen stehen auf dem Innenboden der Rückwand und kommen durch die offene Vorderseite heraus.
* Kein Brim.
* Ältere Notizen in [HARDWARE.md](../HARDWARE.md#print-settings) schlagen als Ausgangspunkt einen Schwellwinkel von 30 Grad, 2 Interface-Schichten, Interface-Abstand 0,1 mm und Z-Abstand 0,2 mm vor. Ob der erste Druck genau diese Werte hatte, ist unbestätigt.

Die Rückwand hat seit Runde 13 keinen geschlossenen Hohlraum mehr (geprüft mit `b3d/trap_check.py`): die Stützen sind erreichbar und lassen sich herausziehen.

Zeit: der Drucker des Eigners zeigte in den ersten Schichten noch etwa **7 h 38 min** bei 2 % (A1 mit AMS lite, Düse 220 Grad,
Bett 65 Grad); die Gesamtzeit liegt damit knapp unter 8 Stunden (unbestätigt). Insgesamt 126 Schichten.

### Platte 6: Probedrucke (optional)

![Platte 6 auf dem Bett: die drei Probedrucke](images/plates/plate-6.png)

Drucke sie vor den großen Teilen, gleiches Material und Profil. Sie prüfen den Drehachsenspalt, die Wange und den Auszug der Einsätze.
Die Bestehenskriterien stehen in den deutschen Entwurfsnotizen ("Probedrucke"). Druckzeiten laut Notizen: `cheek_coupon` etwa 1 h 10, `kfv_coupon`
etwa 40 min, `fit_coupon` etwa 1 h 30. Der Eigner hat sie für den ersten Bau gedruckt.

### Nachdruckplatten

| Fußdeckel allein | Deckel links allein | Strebenhalter allein |
|---|---|---|
| ![Fußdeckel allein](images/plates/plate-1b_foot_cover.png) | ![Deckel links allein](images/plates/plate-lid.png) | ![Strebenhalter allein](images/plates/plate-bracket.png) |

## Fotos der echten Drucke

![Die Rückwand beim Druck auf einem Bambu Lab A1, erste Schichten](images/printing-back-panel-first-layers-bambu-a1.jpg)

*Rückwand, erste Schichten: 2 %, noch etwa 7 h 38 min, Düse 220 Grad, Bett 65 Grad.*

![Die Rückwand mitten im Druck mit Baumstützen](images/printing-back-panel-tree-supports-midway.jpg)

*Mitten im Druck: die Außenwand steht, innen ein Feld aus Baumstützen-Stämmen.*

![Nahaufnahme des Stützenfelds](images/printing-back-panel-support-field-closeup.jpg)

*Nahaufnahme: so viel Stütze braucht die Rückwand.*

![Die Rückwand bei 90 Prozent](images/printing-back-panel-90-percent.jpg)

*Bei 90 % (Schicht 118 von 126): die Innenseite mit beiden Wabenfeldern.*

![Die Rückwand nach dem Entfernen der Stützen und dem Abtrennen des Halters](images/back-panel-inside-cleaned.jpg)

*Die Rückwand (erster v9-Druck, Runde 12) nach dem Entfernen der Stützen: Hakenleiste, Schraubblock, Lüftung und Halter-Bosse. Der
UGREEN-Kasten wurde vom Eigner abgetrennt, siehe "Korrekturen für den ersten v9-Druck" in [ASSEMBLY.de.md](ASSEMBLY.de.md#korrekturen-für-den-ersten-v9-druck).*

Fertige Teile: der [Glasring](images/printed-glass-ring.jpg), die Fußplatte von der
[Hohlraumseite](images/printed-foot-plate-cavity-side.jpg) und von der [Oberseite](images/printed-foot-plate-top-side.jpg), die KFV-Kapsel
[außen](images/printed-kfv-box-outside.jpg) und [innen](images/printed-kfv-box-inside.jpg), die
[Strebenteile](images/printed-strut-parts.jpg).

## Stützen entfernen

* **Rückwand:** die Baumstützen von den Rändern her mit schmaler Zange oder Pinzette herausziehen, Reste mit dem Skalpell abschaben.
  **Innen nicht schleifen:** dort sitzen Pi, Platine und Kabel, und die Maße zählen. Vorsichtig um die dünnen
  Halter-Bosse und die Hakenleiste arbeiten: beim ersten Druck (Runde 12) brach beim Entfernen der Stützen eine 2,0 mm dicke Schiene des UGREEN-Kastens ab;
  der Kasten entfällt in der neuen Rückwand.
* **Strebe:** die Abbrechstütze unter den Flossen abbrechen und die Kante mit dem Skalpell säubern.
* **Alles andere:** braucht keine.

## Welches Teil zu welchem Schritt

Der [Zusammenbau](ASSEMBLY.de.md) nennt in jedem Schritt das gedruckte Teil. Das Übersichtsrendering (es zeigt nur die Schale: Display, Glasring, Rückwand und Deckel links; Fuß, Strebenhalter und Strebe sind nicht darin):

![Die Schale, explodiert](images/renders/render-exploded-shell.png)
