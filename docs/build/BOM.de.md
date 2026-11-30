[English](BOM.md) | Deutsch

# Stückliste und Kosten

Alles, was du für den Bau einer StadionUhr kaufst, mit groben Preisen, und was das Ganze kostet. Die Preise sind grobe Zahlen
(November 2026, Euro), keine Angebote: wo die Spalte Grundlage "Eigner" sagt, hat der Eigner des ersten Baus sie bezahlt oder erwartet sie; als Schätzung markierte Zeilen sind Schätzungen, keine Zahlen von ihm. Der 3D-Drucker ist
nicht enthalten, weil er davon abhängt, was du schon hast.

Bauanleitung: [Drucken](PRINTING.de.md), [Zusammenbau](ASSEMBLY.de.md), [Fotogalerie](README.de.md). Die kürzere Teileliste mit der
Verdrahtung steht in [HARDWARE.md](../HARDWARE.md) (englisch). Teile mit "unbestätigt" sind noch nicht an einem echten Bau geprüft.

> Shop-Links: Links werden ergänzt (Amazon-Links ohne Tracking für den Raspberry Pi und das Display folgen noch). Jedes gleichwertige Teil geht, und die Preise schwanken je nach Shop und Tag. Wo ein Teil einen Namen hat
> (Lumberg KFV 60, Waveshare 10.1-DSI-TOUCH-A, UGREEN), ist es das Teil, das der Referenzbau benutzt hat.

## Kostenübersicht

| Gruppe | Grober Preis (EUR) | Grundlage |
|---|---|---|
| Raspberry Pi 4 Model B, 4 GB | etwa 120 | Eigner |
| microSD-Karte, 32 GB | etwa 8 | Schätzung, keine Zahl des Eigners (32 GB sind mehr als genug) |
| Schnittstellenplatine, Stecker und Kleinteile | etwa 30 | Eigner |
| Stahlstäbe, fertig abgelängt und verzinkt gesprüht | etwa 20 | Eigner (fertig abgelängt gekauft) |
| USB-Audio-Adapter | 5 bis 10 | Eigner |
| Filament (PLA Basic) | etwa 10 bis 12 | gerechnet, siehe unten |
| Display, Waveshare 10.1-DSI-TOUCH-A | Preis wird ergänzt | noch nicht genannt |
| Offizielles 5-V-3-A-Netzteil, Lumberg-KFV-60-Buchsen, Schrauben, Einsätze, Füße, Schaumklebeband, Schrumpfschlauch, Kabel | noch nicht bepreist | Kleinteile; die "Kleinteile etwa 30 EUR" des Eigners decken einen Teil davon vielleicht schon ab (unbestätigt) |
| 3D-Drucker | nicht enthalten | hängt davon ab, was du hast |
| **Summe der bepreisten Posten** | **etwa 193 bis 200 (ohne Display)** | Preise des Eigners plus geschätzte microSD und gerechnetes Filament; Displaypreis und die unbepreisten Kleinteile kommen dazu |

Die bepreisten Teile ergeben also grob 200 EUR plus Display. Der Raspberry Pi ist der mit Abstand größte Einzelposten.

## Elektronik

| Teil | Beispielprodukt | Anz. | Grober Preis | Hinweise |
|---|---|---|---|---|
| Einplatinenrechner | Raspberry Pi 4 Model B, 4 GB | 1 | etwa 120 EUR | Das Gehäuse ist für den Pi 4 modelliert |
| Touch-Display | Waveshare 10.1-DSI-TOUCH-A mit DSI-Flachband | 1 | Preis wird ergänzt | DSI, kein HDMI. Sein Stromkabel (rot/schwarz) steckt in der Schnittstellenplatine |
| microSD-Karte | Markenkarte, 32 GB | 1 | etwa 8 EUR (Schätzung) | 16 GB oder mehr reichen |
| Netzteil | Offizielles Raspberry-Pi-USB-C-Netzteil, 5,1 V 3 A, festes Kabel | 1 | noch nicht bepreist | Versorgt Pi, Display und Platine |
| Schnittstellenplatine | Zwei-Transistor-Stufe auf Lochraster, gebaut von Christian Fischbach, siehe [interface-board.de.md](../interface-board.de.md) | 1 | in den "etwa 30 EUR" unten | Keine MAX485-Platine; die Transistorstufe treibt die 5-V-TTL-Leitung aus dem 3,3-V-TX des Pi. Teile: 2 x BC337-16 (NPN, TO-92; jeder BC337 funktioniert, die Stufe arbeitet in Sättigung), 4 x 1 kOhm, 2 x 100 Ohm, Lochraster, eine 2 x 5 Buchsenleiste für den Pi-Header (J1), eine 3-polige abgewinkelte Stiftleiste für die Display-Spannung (J2), zwei 2-polige abgewinkelte Stiftleisten für die beiden Kabelausgänge (J3 XP, J4 XD; XP ist die näher an J1). Bei J3 und J4 ist der Pin näher an J1 DN, bei J2 sind die Pins 1 und 2 (von J1 aus) +5V und Pin 3 GND |
| Schnittstellenplatine, Stecker und Kleinteile | Lochraster, Stiftleisten, Dupont-Stecker, Widerstände, Transistoren | Satz | etwa 30 EUR | Grobe Zahl des Eigners für alles Kleine auf der Elektronikseite |
| Anschlussbuchsen | Lumberg KFV 60 mit Mutter M18 x 0,75 | 2 | noch nicht bepreist | Eine für XD (Strafzeit), eine für XP (Spielzeit). Die ANNAX-Stecker passen hinein |
| Buchsenkabel | Verdrilltes Paar, 51 bis 51,5 cm (die echten Paare des Eigners; der Weg braucht 491 bis 509 mm, die Reserve ist also klein), mit 2-poligem Dupont-Stecker am Platinenende | 2 | klein | Rot/weiß für XD, gelb/weiß für XP |
| USB-Audio-Adapter | UGREEN USB-Audio-Adapter (3,5 mm) | 1 | 5 bis 10 EUR | Steckt in einem USB-2-Port des Pi |
| Audiokabel | 3,5 mm auf Cinch, 1,5 m | 1 | klein | Zum Hallenmischer |
| Netzwerkkabel (optional) | Dünnes rundes Patchkabel, etwa 3 mm, 5 m | 1 | billig | Nur wenn du Ethernet willst |

## Gehäuse-Hardware

![Die vier Stahlstäbe, entgratet und verzinkt gesprüht](images/steel-ballast-bars-zinc-sprayed.jpg)

| Teil | Anz. | Grober Preis | Hinweise |
|---|---|---|---|
| Flachstahl S235 40 x 12 mm, auf 175 mm abgelängt | 3 | zusammen mit der nächsten Zeile etwa 20 EUR | je 659 g. Vom Lieferanten fertig abgelängt (Eigner) oder selbst auf 175 mm plus/minus 2 mm gesägt, dann entgraten und verzinkt sprühen |
| Flachstahl S235 25 x 12 mm, auf 72 mm abgelängt | 1 | (siehe oben) | 170 g. Zusammen etwa 2,1 kg Stahl |
| Kaltverzinkungs-Spray (Zink) | 1 Dose | klein | Für Schnittkanten und Flächen. Nicht nötig, wenn die Stäbe schon verzinkt kommen |
| Drehachsenschraube M5 x 30 mit Scheibe 15 mm | 2 | klein | Eine je Seite |
| Gleitscheibe M5 (10 x 1 mm) | 2 | klein | Zwischen Nabe und Wange |
| Stoppmutter (Nyloc) M5 | 2 | klein | In der Nabentasche |
| Strebenbolzen M4 x 120, Scheibe M4, Stoppmutter M4 | je 1 | klein | Auf etwa 108 mm kürzen, entgraten |
| Gummifüße, groß, Ø 12 x 4,25 mm | 4 | klein | In den Eckmulden des Fußdeckels |
| Gummipuffer, klein, Ø 8 x etwa 2,75 mm, selbstklebend | 5 | klein | Auf die 0,2-mm-Markierungen an der ebenen Deckelunterseite |
| Display-Puffer 8 x 1,5 mm, selbstklebend | 2 | klein | In die Mulden der Rückwand |
| Doppelseitiges Schaumklebeband, 1,0 mm | ein Streifen | klein | Hält den UGREEN-Adapter auf zwei Querstegen |
| Schrumpfschlauch | einige cm | klein | Eine Hülse je verdrilltem Paar, dazu die Enden der Platinenkabel |
| Kabelbinder 2,5 x 100 mm | 10 | klein | Zugentlastung an den Bindestellen |
| Sekundenkleber (Cyanacrylat) | 1 Tube | klein | Die M18-Kupplungsmuttern der Buchsen (Entscheidung des Eigners) |
| CA-Gel (spaltfüllender Sekundenkleber) oder 2K-Epoxid | 1 | klein | Klebt den Glasring auf die Rückwand. Kein Lösemittelkleber |
| Schleifpapier P240, Isopropanol | 1 Satz | klein | Bereitet die Klebeflächen vor |

## Schrauben, Muttern und Einsätze

Sortimentskästen sind viel billiger als Einzelteile. Der Eigner hat diese drei benutzt:

![Die drei Sortimentskästen des ersten Baus](images/hardware-kits-screws-inserts.jpg)

* **Senkkopf-Kreuzschlitz-Set** (Nivithi, 500 Stück): M2 x 4/5/6/8, M2,5 x 4/5/6/8, M3 x 4 und M3 x 5. Es hat kein M3 x 6.
* **Linsenkopf-Set (Innensechskant, Art ISO 7380)** (JINZEYOU, 840 Stück): M2 x 6/10/20/25, M2,5 x 8/12/16/20,
  M3 x 8/12/16/20, dazu Muttern M2, M2,5 und M3. Es hat keinen Zylinderkopf (ISO 4762) und kein M3 x 14.
* **Messing-Einsatz-Sortiment** (mittlerer Kasten im Foto).

**Linsenkopfschrauben (ISO 7380) gehen überall dort, wo die Entwurfsnotizen Zylinderkopf (ISO 4762) nennen:** der Kopfdurchmesser
von 5,7 mm passt in die 6,2-mm-Sitze.

| Schraube | Anz. | Wo | Hinweise |
|---|---|---|---|
| M3 x 5 Senkkopf | 10 | Fußdeckel: 8 in die Fußplatte, 2 in den Boden der KFV-Kapsel | Die Entwurfsnotizen nennen M3 x 6 (ISO 10642); der Eigner nimmt M3 x 5 (2,8 mm Gewinde im Einsatz statt 3,8 mm). Alle 10 sind nötig: der Deckel trägt den Stahl |
| M3 x 6 Senkkopf (M3 x 5 geht auch) | 1 | Deckel links in den Schraubblock | Nicht M3 x 8: die Spitze stieße auf den Boden des Einsatzlochs |
| M3 x 8 Linsenkopf (ISO 7380) | 4 | Strebenhalter an die Rückwand | Ohne Scheibe. Nicht M3 x 12: die Spitze erreichte die Schnittstellenplatine |
| M3 x 12 Linsenkopf | 4 | Schienen hinten 2; KFV-Kapsel von oben 2 | Zylinderkopf geht auch |
| M3 x 14 | 2 | Schienen vorn | Die ideale Länge. Nicht in den Kästen des Eigners: Behelf M3 x 12 (etwa 2 mm weniger Gewinde im Eingriff). Nie M3 x 16: sie stößt im Einsatzloch an |
| M2,5 x 6 Senkkopf | 4 | Rückwand an die Eck-Abstandshalter der Anzeige, von hinten, Kopf bündig | **Nicht M2,5 x 8**: zu lang, die Anzeige stand am Aufbau des Eigners vor |
| M2,5-Schrauben wie mit dem Display geliefert | 4 | Pi auf die vier Bolzen des Displays | Der Pi sitzt auf den hohen Bolzen (Eigner bestätigt) |
| M5 x 30, M4 x 120 | siehe oben | Drehachse und Strebe | Normteile |
| Messing-Einsatz M3 x 4 (Loch 4,1 mm) | 21 | Fußplatte 10, KFV-Kapsel 2, Schienen 4, Rückwand 5 (1 Schraubblock, 4 Halter-Bosse) | Die Entwurfsnotizen zählen für v9 21. Der Außendurchmesser des Einsatzes aus dem Kasten ist unbestätigt: vor dem Kauf am Probedruck prüfen |

Alle Höhen, Tiefen und Eingriffswerte stammen aus den Entwurfsnotizen (Runden 10 bis 13) und den Kästen des Eigners. Diese Seite
folgt dem aktuellen Modell.

## Filament

Die Plattengewichte sind Schätzungen aus den Teilevolumen: das Vollvolumen jedes Teils aus den Druckplatten (3MF) mal
1,24 g/cm3 PLA, mal 0,85 für 4 Wände und 15 % Gyroid (dieselbe Konvention wie die Standsicherheitsrechnung in den
Entwurfsnotizen). Die Baumstützen der Rückwand und Fehldrucke sind nicht enthalten. Die Zahlen des Slicers lagen nicht
vor (unbestätigt): ersetze diese Werte beim Drucken durch die Slicer-Werte.

| Platte | Inhalt | Vollvolumen (cm3) | PLA voll (g) | PLA Schätzung (g) |
|---|---|---|---|---|
| 1 | Fußplatte, KFV-Kapsel, Deckel links, zwei Schienen | 179,8 | 223 | 190 |
| 2 | Fußdeckel, Strebenhalter | 99,3 | 123 | 105 |
| 3 | Strebe | 51,9 | 64 | 55 |
| 4 | Glasring | 22,2 | 28 | 23 |
| 5 | Rückwand | 123,5 | 153 | 130 |
| **Summe (Platten 1 bis 5)** | | **476,7** | **591** | **etwa 503** |
| 6 (optional) | drei Probedrucke | 30,7 | 38 | 32 |

Bei etwa 20 EUR je kg PLA Basic sind 0,5 bis 0,6 kg rund **10 bis 12 EUR** Filament, dazu Stützen und eine Reserve
für einen Neudruck. Eine 1-kg-Rolle reicht. Die Platten siehe [PRINTING.de.md](PRINTING.de.md).

## Werkzeug

Lötkolben (Einsätze bei 220 bis 230 Grad, und die Buchsen), Lötzinn, Sechskantschlüssel (2,5 mm für M3, weitere für den Rest),
Kreuzschlitz-Schraubendreher für die Senkkopfschrauben, Seitenschneider, ein 7-mm-Bohrer (nur für die Korrektur des ersten v9-Halters),
Zange oder Pinzette (Baumstützen), Skalpell, Bügelsäge falls du den Stahl selbst ablängst, Feile oder Entgrater,
Multimeter. Fotos der echten Teile stehen in der [Baugalerie](README.de.md).
