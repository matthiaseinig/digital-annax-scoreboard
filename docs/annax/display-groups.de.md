[English](display-groups.md) | Deutsch

# ANNAX Anzeigegruppen, Versionen I bis III und Blockadressierung

Eine ANNAX Eishockey-Anzeigetafel und Stadionuhr mit Telenorma-Elektronik zeigt ihre Daten in **Anzeigegruppen**. Das Strafzeit-Pult ANNAX 280XD schreibt mit den Tasten T12 bis T19 hinein.
Diese Seite beschreibt die vier Anzeigegruppen je Mannschaft, die drei Layoutversionen der Familie 220 D und wie ein Anzeigeblock seine Horizontaladresse bekommt.
Quellen: das Blatt der Eingabestation 220 D (Juni 1979), die Produktinformation 270 D1 (Mai 1994) und die Adresszeichnungen 220 DL.

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

## Anzeigegruppen je Mannschaft

| Gruppe | Inhalt |
|---|---|
| 1 | Strafzeiten, in Version I und III die erste 10-Min-Lampe |
| 2 | Strafzeiten, in Version I und III die zweite 10-Min-Lampe |
| 3 | Strafzeit in Wartestellung oder Satzergebnisse und Spielernummern |
| 4 | Satzergebnisse und Spielernummern |

Das Pultblatt nennt außerdem die Verwendungen Disziplinarzeiten, Strafzeiten, Auszeiten und Satzanzeigen. Am 280XD sind die Gruppentasten T16 bis T19 für Heim und T12 bis T15
für Gast. PROTOCOL.md verwendet T16 und T17 (Heim) und T12 und T13 (Gast) für die beiden 10-Min-Lampen, das passt dazu, dass die Gruppen 1 und 2 in Version III die Lampen sind.

Das Beispiel der Zeichnung 270 D1 zeigt Zeilen der Form "Spielernummer, Minuten": Heim 2-10, 9-23, 8-33, 15-5 und Gast 15-5, 2-10, 9-23, 12-5. Das ältere Blatt der Eingabestation vom Juni 1979 hat ein anderes Beispiel: Heim 2-10, 9-10, 8-2, 15-5 und Gast 13-10, 8-10, 7-5,
12-15 (mehrere Ziffern auf diesem Blatt sind schwer lesbar).

## Versionen

![Die drei Anzeigeversionen der ANNAX 220 D](images/display-versions-i-ii-iii.svg)

*Neu gezeichnet nach dem ANNAX-Blatt Alphanumerisches Anzeigesystem (Juni 1979, Eingabe XD, Anzeigen 220 D) zur Dokumentation und Reparatur.*

* **Version I:** zwei 10-MIN-Lampen (Gruppen 1 und 2) und zwei Gruppen mit Minuten und Sekunden (3 und 4), dargestellt als mm:ss.
* **Version II:** drei Zeilen mit je zwei zweistelligen Gruppen und einem Strich dazwischen (Nummer und Zeit).
* **Version III:** zwei 10-MIN-Lampen und zwei Gruppen mit je zwei Ziffern (3 und 4). Nicht für Volleyball und Tennis.

## Horizontaladresse der Anzeigeblöcke

Im System 220 DL werden die Anzeigeblöcke, der Segmentanzeigeblock **A22 SEG-L** und der Punktanzeigeblock **PA-L**, über eine Horizontaladresse angesprochen. Sie wird mit zwei
8-fach-Schaltern S1 und S2 oder mit Lötbrücken (auf den Blöcken) eingestellt. Die Adresse ist eine 6-Bit-Binärzahl auf den Leitungen HA bis HF, HA ist das niederwertigste Bit.
Die Zeichnung listet die Adressen 0 bis 16 (16 ist 010000).

* Version III nutzt die Adressen 0 und 1 für die beiden 10-MIN-Lampen, 4 und 5 sowie 8 und 9 für die beiden Strafzeitzeilen. Die handschriftlichen Beschriftungen
  ("Strafzeit", "2 MIN", "5 MIN") neben den Nummern sind teilweise unleserlich in der Vorlage.
* Version I und II listen die Adressen 0 bis 9 und 0 bis 11 mit den Vermerken "Rückennummer" und "Strafzeit".
* Die Stellung jedes Schalters (x = ein oder gebrückt, Punkt = aus) je Adresse ist unleserlich in der Vorlage und wird nicht übernommen.

Handschriftliche Notizen auf dem Blockschaltbild des 220 K erklären die Modulkürzel: PA = Punktanzeige, SA = Segmentanzeige, SEG = Anzeigesegment.
