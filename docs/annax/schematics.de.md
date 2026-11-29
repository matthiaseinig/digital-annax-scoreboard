[English](schematics.md) | Deutsch

# ANNAX und Telenorma Schaltpläne: Zusammenfassung Blatt für Blatt

Eine Zusammenfassung von 17 Schaltplanblättern der ANNAX-Anzeigeelektronik von Telenorma (Telefonbau und Normalzeit): die CAS-Steuerplatinen, die Platinen der Eingabestationen
für das Spielzeit-Pult ANNAX 280XP und das Strafzeit-Pult 280XD, die Anzeigeblöcke und das Netzteil. Jeden Schaltplan vollständig neu zu zeichnen ist nicht praktikabel, daher steht
zu jedem Blatt eine kurze Beschreibung mit den lesbaren Bauteilen und Signalen. Blockbilder und Kernaussagen sind neu gezeichnet; was sich nicht lesen ließ, ist als
**unleserlich in der Vorlage** gekennzeichnet. Die Blätter gehören zur älteren Familie ANNAX 220; die Serie 280 nutzt verwandte Platinen.

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

| Blatt | Zeichnungsnummer und Titel | Gegenstand |
|---|---|---|
| 1 | 306-40.0203.6300, ANNAX 220 K Blockschaltbild Anzeige | Blockschaltbild der Anzeige |
| 2 | 325-4.0203.6300, ANNAX 220 K Anschlußbelegung | Anschlüsse, siehe [connections.de.md](connections.de.md) |
| 3 | 11.3887, Maßbild ANNAX 220 C | Gehäusemaße, siehe [mechanical-dimensions.de.md](mechanical-dimensions.de.md) |
| 4 | ANNAX 220 L Anschaltung XD-XS (Aug. 1979) | Anschaltung XD und XS, siehe [connections.de.md](connections.de.md) |
| 5, 6 | ANNAX 220 DL Blockadressierung | Anzeigeversionen und Adressierung, siehe [display-groups.de.md](display-groups.de.md) |
| 7 | Sz 11.2182, Eingabe XD Tastenfeld CAS-XD | Tastenmatrix und Strafzeitziffern der Eingabestation XD |
| 8 | Sz 11.2148, ANNAX 220 Eingabesteuerung CAS-EX | Schaltplan der Eingabesteuerung |
| 9 | Bp 11.2148, Eingabesteuerung CAS-EX | Bestückungsplan und Lötseite dieser Platine |
| 10 | Sz 11.2121, Mikroprozessorsystem 1, MPS1-CPU | Zentraleinheit |
| 11 | Sz 11.2156, MPS1 Stromversorgung und Interface | Stromversorgung und Schnittstelle des Mikroprozessorsystems |
| 12 | Sz 11.2142, Computergesteuertes Anzeige-System CAS-S4 | Interface-Karte für die Strafzeiten |
| 13 | Bp 11.2124, Anzeigeblock Punktanzeige PA-L | Bestückungsplan des Punktanzeigeblocks |
| 14 | Sz 11.2131, Segmentanzeige SA-L | Schaltplan des Segmentanzeigeblocks |
| 15 | Bp 11.2131, Anzeigeblock Segmentanzeige SA-L | Bestückungsplan dieses Blocks |
| 16 | Sz 11.3518, Netzteil NT3A / NT10A | Netzteil |
| 17 | Alphanumerisches Anzeigesystem ANNAX, Eingabe XD (Juni 1979) | Beschreibungsseite der Eingabestation XD und der Anzeigen 220 D |

## Blatt 1: Blockschaltbild der Anzeige ANNAX 220 K

Die Platinen CAS-S3 und CAS-A3, das Netzteil NT/8A (handschriftlich: "Netzteil 8 Ampere +24 V") und Reihen von Anzeigemodulen. Die Klemmen der CAS-S3 sind +24V, 0V, L1, L2, DP, DN, UP,
UM, HP, HM und die Zeilenadresse a, b.

![Blockschaltbild der ANNAX 220 K](images/block-220k.svg)

*Neu gezeichnet nach dem Blockschaltbild ANNAX 220 K 306-40.0203.6300 zur Dokumentation und Reparatur.*

Legende des Blatts: x1 Entstörsatz Anzeige und Beleuchtung nur bei Bedarf; 1 Zusatzeinrichtung Start/Stop-Anzeige, 2 Zusatzeinrichtung Auszeit-Anzeige, 4 Zusatzeinrichtung Beleuchtung;
Stern (*) = Horizontaladresse; 24-poliges Bandkabel mit Stecker. Der Montagehinweis lautet "Mittig zur unteren Montageschiene, der oberen Zeile befestigen. Befestigungslöcher der Beleuchtung verwenden!" (sinngemäß: mittig an der unteren Montageschiene der oberen Zeile befestigen; die Befestigungslöcher der Beleuchtung verwenden). Handschriftlich (blau): PA = Punktanzeige, SA = Segmentanzeige, SEG = Anzeigesegment.

## Blatt 7: Tastenfeld CAS-XD der Eingabestation XD (Strafzeit)

* Tastenmatrix: acht Zeilen R0 bis R7 und vier Spalten C0 bis C3 sowie die SHIFT-Leitung (SH). Die Tasten sind als T1 bis T29 gezeichnet; welche Taste wo sitzt, ist teilweise
  unleserlich in der Vorlage. Handschriftliche Vermerke lauten "T10 = 1", "T11 = 2" und "T12 = 3".
* Treiber: JC1, JC3, JC4 und JC6 sind UDN2981 (Quellentreiber), JC2 und JC5 sind 4515, JC7 ist ein 4511 (BCD auf 7 Segment).
* Anzeigen: A1 ist eine TIL 702 (die Legende nennt "7-SEG Anzeigen") mit den Segmenten a bis g, A2 bis A5 und A21 bis A32 sind weitere 7-Segment-Anzeigen, jeweils mit einem
  100-Ohm-Widerstand (32 x 100 Ohm).
* Stecker: Bandkabelstecker 2 führt den Bus, mit Pins bis 50: D16 bis D1, C0 bis C3, R7 bis R0, SH (Pin 36), 0 V (Pin 50), +5 V (Pin 49) und B0 bis B3.
  Bandkabelstecker 1 hat nur PC1 (Pin 21) und die Leitungen e, f und g (Pins 32 und 30). Die Polzahl 50 ist aus Pin 50 an Stecker 2 abgeleitet; das Blatt nennt sie nicht. Pull-ups 2 x 68k und 68k.

## Blatt 8 und 9: Eingabesteuerung CAS-EX

Dieselbe Platine bedient mehrere Eingabestationen; eine Brückentabelle auf dem Blatt nennt die nötigen Brücken:

| Eingabestation | Brücken |
|---|---|
| ANNAX XD | Br1 (A-B) und Br2 |
| ANNAX XF | keine |
| ANNAX XP | Br1 (A-C) und Br3 |
| ANNAX XA | keine |
| ANNAX XT | keine |

Der Schaltplan zeigt das Mikroprozessorsystem MPS1-CPU (96-poliger Stecker) und MPS1-SI (64-poliger Stecker), verbunden durch 34-polige Bandkabelstecker, 5-V-Logik, einen 24-V-Eingang,
das Datenpaar DP/DN mit den Leitungen ST/SP und ST, die Tastenleitungen R0 bis R7, C0 bis C7, SH, CNTL, A0 bis A3 und D1 bis D16, BCD-Decoder (4511, 4514, 74LS42) und ULN2003-Treiber.
Handschriftlich: "Spielzeit". Bestückungsplan (Blatt 9): USART 8251 (JC1), 8255 (JC2), 8155 (JC3), CPU 8085 (JC4), 8212 (JC5), EPROMs 2716 (JC6, JC7), RAM 2114 (JC10 bis JC13), 8279 (JC17),
4514 (JC25), ein DC/DC-Wandler SMR 51.5-7 und ein Kondensator 1000 uF 35 V; handschriftlich "R40 fehlt". Die Lötseite ist als gespiegeltes Leiterbahnbild gezeigt.

## Blatt 10 und 11: Mikroprozessorsystem MPS1

* **MPS1-CPU:** Mikroprozessor 8085 mit ROM/RAM und Ein-/Ausgabebausteinen, Adress- und Datenbus am 34-poligen Bandkabelstecker. Die Legende des Blatts nennt die Bauteile: JC1 8251, JC2 8255, JC3 8155, JC4 8085 (die CPU), JC5 8212, JC6 und JC7 2716 (alternativ 2758),
  JC8 LS138, JC14 LS153, JC9 LS04 und JC10 bis JC13 2114. Der CPU-Quarz Q1 hat 6,144 MHz.
* **MPS1-SI (Stromversorgung und Interface):** ein DC/DC-Wandler SMR 51.5-7, ein Regler 78M12, Zähler 4566 und 4520, ein Tastatur-/Anzeigecontroller **8279** (JC3) mit den Leitungen
  RL0 bis RL7, SHIFT, CNTL, RS0 bis RS3, A0 bis A3 und B0 bis B3, ein ULN2003-Treiber und ein Optokoppler **6N137** (JC2), gespeist über eine BCY59-Transistorstufe mit 270-Ohm- und
  120-Ohm-Widerständen aus den Leitungen RP und RN.

## Blatt 12: Interface-Karte CAS-S4 für die Strafzeiten

Handschriftlicher Titel: "Interface Karte Strafzeiten". Die Karte hat einen UART (handschriftlich: "UART RCVR XMTR"), einen 1,8432-MHz-Quarz mit einem 4007 und Zählern als Baudratenquelle,
einen Optokoppler (JC1, in der Bauteillegende des Blatts als 4371 geführt, kein 6N137) hinter Klemme 1 (DP, DN), die Klemmen 1 bis 3, einen 24-poligen und einen 14-poligen Bandkabelhalter und Decoder mit den Kürzeln SF, HU, ETX und ZA. ETX ist das
Endezeichen (0x03), das auch [PROTOCOL.md](../PROTOCOL.md) nennt. HU ist wahrscheinlich "Hupe". Die Bedeutung von SF und ZA ist unleserlich in der Vorlage. Ausgänge sind die Horizontaladresse
HA bis HF, A bis D und V.

## Blatt 13 bis 15: Anzeigeblöcke

* **Punktanzeige PA-L (Bp 11.2124):** 15 Lampen in einer Matrix 3 x 5, ICs 4028 (JC1, JC2), 4075 (JC4), 4011 (JC5, JC7), 4049 (JC6), 4001 (JC3), ein Leistungstransistor TIP130, eine
  Z-Diode ZPD12, Schalter S1 und S2 (28 V 0,1 A), Versorgung +24 V. Handschriftlich: "Start/Stop Anzeige".
* **Segmentanzeige SA-L (Sz 11.2131, Bp 11.2131):** sieben Lampen (7 x 28 V 0,1 A), getrieben von einem TIP130 (T1). Zwei 4028-Decoder (JC1, JC2) vergleichen die Leitungen HA bis HF mit der an den
  Schaltern S1 und S2 eingestellten Adresse; ein 4013 (JC3) und ein 4001 (JC4) bilden die Setz-/Löschlogik. Versorgung +24 V, daraus +12 V über einen 1,2-k-Widerstand und eine ZPD12.
  Wahrheitstabelle des Blatts (Eingang B, A):

| B | A | Funktion |
|---|---|---|
| L | L | Löschen |
| L | H | Setzen |
| H | L | Löschen |
| H | H | Löschen |

Beide Blöcke haben einen 24-poligen Bandkabelstecker mit 0V, +24V, A bis F, HA bis HF und V. Alle nicht bezeichneten Widerstände sind 0,1 W.

## Blatt 16: Netzteil NT3A / NT10A

Netz 200 V oder 240 V, 50 Hz (Klemmen R, Mp, SL) auf einen Transformator UI 75a-11 (UI 60a-21), Sicherung T 1,25 A (T 0,63 A), Brücke E1110 (F1210), Sicherung M10 A (M4A) und einen
Kondensator 4700 uF 40 V (2200 uF 40 V) zum Ausgang +24 V und 0 V (28 V bis 20 V). Werte in Klammern gelten für das NT 3A, die ohne Klammern für das NT 10A. Das Gehäuse ist
schutzisoliert (Kunststoffgehäuse).

## Blatt 17: Beschreibungsseite der Eingabestation XD

Die Seite "Alphanumerisches Anzeigesystem ANNAX, Eingabe XD" (Juni 1979, Blatt 1) zeigt das XD-Pult mit den Gruppen für Disziplinarzeiten, Strafzeiten, Auszeiten und Satzanzeigen sowie die
Anzeigeversionen I bis III der 220 D (siehe [display-groups.de.md](display-groups.de.md)). Hinter der Zeichnung scheint ein getippter Text durch, der unleserlich in der Vorlage ist.

## Was das für die StadionUhr bedeutet

Beide lesbaren Empfangsplatinen führen das Datenpaar über Vorwiderstände auf die LED eines Optokopplers (ein 6N137 auf der MPS1-SI, ein als 4371 geführtes Bauteil auf der CAS-S4). So sieht ein Eingang nach Art einer Stromschleife aus, nicht
ein hochohmiger RS-485-Empfänger. Die Blätter nennen den Signalpegel nicht, das ist also ein Hinweis und kein Ergebnis: Er betrifft den offenen Punkt "RS-485 oder Stromschleife" in
[HARDWARE.md](../HARDWARE.md). Erst messen, dann bauen.
