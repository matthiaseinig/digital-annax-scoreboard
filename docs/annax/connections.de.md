[English](connections.md) | Deutsch

# ANNAX Anzeigetafel: Steckerbelegung, Kabel und Verdrahtung

Wie die Bedienpulte (Eingabestationen ANNAX 280XP und 280XD) an eine ANNAX Eishockey-Anzeigetafel und Stadionuhr mit Telenorma-CAS-Platinen angeschlossen
werden: der runde 6-polige Stecker, die Kabellängen und die Verdrahtungszeichnungen der Anzeigen 220 DE/DS, 220 K und 220 L. Die Seiten stammen aus den
Installationshandbüchern dieser älteren Modelle und gelten für die Serie 280, soweit es um Stecker und Datenpaar geht. Neu gezeichnet; die englischen
Begriffe stehen in Klammern.

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

## Übersicht der Verbindungen

Zwei Anzeigen, Heim und Gast, jeweils mit eigener 220-V-Zuleitung für Beleuchtung und für die Anlage. Die Datenverbindung läuft von der Heim-Anzeige zur
Gast-Anzeige. Die Steckdosen für die beiden Eingabestationen XP (Spielzeit) und XD (Strafzeit) hängen an der Leitung der Heim-Anzeige (Quelle:
Installationshandbuch 220 DE/DS, Abschnitt 5.2.1 "Übersicht - Verbindungen").

![Übersicht: Heim- und Gast-Anzeige, Steckdosen der Eingabestationen XP und XD](images/system-overview.svg)

*Neu gezeichnet nach dem Installationshandbuch ANNAX 220 DE/DS, Abschnitt 5.2.1 (Übersicht - Verbindungen), zur Dokumentation und Reparatur.*

## Steckerbelegung

![Runder 6-poliger Stecker, Buchse und Stecker, auf die Lötseite gesehen](images/connector-pinout-6pin.svg)

*Neu gezeichnet nach den Anschlussseiten ANNAX 220 DE/DS (Blatt 25) und 220 K (Blatt 20) zur Dokumentation und Reparatur.*

Auf die Lötseite gesehen. Fünf Pins sitzen auf einem Kreis, Pin 6 in der Mitte, **M** ist die Abschirmung (Masse).

| Pin | 220 DE/DS und 220 L | 220 K | Bedeutung |
|---|---|---|---|
| 1 | +24 V | +24 V | Versorgung der Eingabestation |
| 2 | nicht belegt | Stop (Sonderausführung) | |
| 3 | ST/SP | Start (Sonderausführung) | Start/Stop-Leitung |
| 4 | DP | DRP | Daten, positive Ader des Paares |
| 5 | DN | DRN | Daten, negative Ader des Paares |
| 6 | 0 V | 0 V | Masse |
| M | Masse (Schirm) | Masse (Schirm) | |

* **Pin 1 führt +24 V.** Die ANNAX-Pulte laufen mit 24 V Gleichspannung ("Betriebsspannung 24 V"). Eine StadionUhr-Schnittstelle darf nie einen Raspberry-Pi-Pin
  mit Pin 1 oder mit dem Schirm verbinden.
* DP und DN sind die Datenleitung und ihr Bezug, wie die Zeichnungen sie nennen. Die Leitung ist ein 5-V-TTL-UART (kein RS-485), gemessen von Christian Fischbach (fishbach); siehe [reverse-engineering.de.md](reverse-engineering.de.md).
* Eine Handskizze auf einem Scan (neben dem Text der 270 D1) trägt die Überschrift "Belegung Anschlußbuchse am XP (auch XD u.a.)", zeigt also eine **Buchse**. Annahme: Die Skizze zeigt die Steckseite der Buchse, nicht ihre Lötseite. Sie zeigt einen runden Steckverbinder mit der Kerbe oben.
  "plus" weist auf den äußeren Pin oben rechts und "minus" auf den Mittelpin; "24 V" steht daneben. Die Skizze hat keine Pinnummern. Eine Buchse auf die Steckseite gesehen hat dieselbe Pinanordnung wie der passende Stecker
  auf die Lötseite gesehen. Nach dem Drehen mit der Kerbe unten ist der Plus-Pin der untere linke, also Pin 1 in der Steckerzeichnung oben, und der Mittelpin ist Pin 6. Das ergibt Pin 1 = +24 V und Pin 6 = 0 V.
  Die Pinnummern folgen aus der Lage, nicht aus der Skizze; es ist also eine Plausibilitätsprüfung und keine Bestätigung.
* Der Stecker selbst ist in [rink-wiring.de.md](rink-wiring.de.md) abgebildet. Das Eingabekabel ist 5 m lang ("Eingabekabel 5m").

Eine weitere Tabelle auf dem Blatt 220 K führt den **Start/Stop-Eingang** einer Eingabestation: 1 frei, 2 0 V, 3 Stop, 4 Start (Stecker und Buchse auf die Lötseite gesehen).

## Kabellängen

Tabellen der Blätter 220 DE/DS und 220 K (Aderquerschnitt 0,6 mm; "2 x 0,6" ist ein Paar, "n x (2 x 0,6)" sind n parallele Paare):

| Entfernung | Datenleitung | Versorgungsspannung |
|---|---|---|
| 100 m | 2 x 0,6 | 2 x 0,6 |
| 200 m | 2 x 0,6 | 2 x (2 x 0,6) |
| 300 m | 2 x 0,6 | 3 x (2 x 0,6) |
| 400 m | 2 x 0,6 | 4 x (2 x 0,6) |
| 500 m | 2 x 0,6 | 5 x (2 x 0,6) |

Das Datenpaar bleibt also über den ganzen Bereich ein Paar, die 24-V-Versorgung braucht mit wachsender Länge mehr parallele Adern. Die Kabel 1 und 2 auf dem
Blatt 220 K sind Fernmeldekabel I-Y(St)Y, 2 x 2 x 0,6.

## ANNAX 220 DE/DS (CAS-S5), Seite 25 des Handbuchs

* Die Anzeigetafel heißt CAS-S5, "Anzeigetafel HEIM/GAST". Klemme **Kl.1** ist der "Anschluss Eingabestation": DN, DP, +24 V, 0 V.
* Zwei Dosen: "Anschlußdose DE/DS" für die Anzeige und "Anschlußdose Eingabestation XP" für das Bedienpult. Die Eingabestation XD hat eine eigene Dose
  (handschriftlich "Kabel 2").
* Die Daten der Gast-Anzeige ("Von der Anzeige GAST": DN, DP) laufen im selben Kabel. Netz: 220 V~ / 50 Hz für Anzeige und für Beleuchtung.

## ANNAX 220 K (CAS-S3), Seite 20 des Handbuchs

![ANNAX 220 K: Klemmen Kl.1 bis Kl.3 der CAS-S3, Hupenrelais, Minutenimpuls und Dose der Eingabestation](images/wiring-220k-cas-s3.svg)

*Neu gezeichnet nach der Anschlusszeichnung ANNAX 220 K 325-4.0203.6300 zur Dokumentation und Reparatur.*

* **Kl.1** Eingabestation (0V, +24V, DP, DN), **Kl.2** Uhrentakt (UM, UP; "Uhrentakt, Minutenimpuls"), **Kl.3** Hupe (HM, HP, +24 V, max. 2 A). Die Abschirmung
  ist am Gehäuse befestigt.
* **Hupe:** Der Ausgang treibt ein Relais ("Anschalterelais" / "Hupenrelais"), das die Hupe schaltet. Das Relais ist ein Eberle Typ 10.004 BV 001. Die
  Hupenkontakte heißen Mp, Sl, R.
* **Minutenimpuls** (Uhrentakt, Minutenimpuls): ein Impulsausgang für eine externe Uhr.
* Handschriftliche Aderfarben neben der Pintabelle (Kabel 1, das XP-Kabel): Pin 1 "blau" mit einem zweiten Wort, das unleserlich in der Vorlage ist, Pin 3 "ws" (weiß),
  Pin 4 "gelb", Pin 5 "ws/gelb", Pin 6 "rot". Pin 2 hat keine Notiz. Diese Farben gehören zu einem Kabel des Besitzers und sind kein Standard.
* Warnung (Achtung) in der Vorlage: Niemals Leiterplatte oder Bandkabel unter Spannung stecken.

## ANNAX 220 L, Anschaltung XD und XS (August 1979)

Das ältere System **220 L** hat die Eingabestationen XS (Spielzeit) und XD (Strafzeit), beide an einer "Anschlußdose" mit zwei Buchsen. Eine Anzeige hat die Platinen
**CAS S3** (Spielzeit, Spielzustand, Auszeitpunkte, Ergebnis, Aufschlag; Einheit "220 SEL") und zwei Strafzeitanzeigen ("220 DEL", Platine **CAS S4**). Jede Einheit hat
ein eigenes 24-V-Netzteil (NT 24V, eines mit "N.T. 36A" beschriftet) und einen Klemmverteiler (1, 2, 3), der +V und -V verbindet. Datenleitungen und "0V, +24V" laufen
von den Dosen zu den Platinen, das Netz mit 220 V / 50 Hz über eine Sicherung.

Beide Buchsen führen die Pins +24 V, 0 V, DP, DN und ST/SP. Ein Pin "DN ES" am XD-Stecker ist unklar in der Vorlage. Handschriftliche Aderfarben (sw/gr, grün, rosa, gelb)
sind nur teilweise lesbar und werden nicht übernommen.

### Dioden-Buchse, Skizze auf dem Blatt 220 L

![Diodenbuchse von oben gesehen, Pins 1 bis 6, mit Plus an Pin 1 und Minus an Pin 6](images/diode-socket-220l.svg)

*Neu gezeichnet nach einer Handskizze auf dem ANNAX-Blatt 220 L "Anschaltung XD-XS" zur Dokumentation und Reparatur.*

Eine handschriftliche Skizze auf dem Blatt 220 L trägt die Überschrift "Diodenbuchse von oben gesehen, auf Eingabe-Panel". Sie zeigt eine runde Buchse mit fünf Pins auf einem Kreis und Pin 6 in der Mitte, ohne Kerbe:

| Pin | Lage in der Skizze | Beschriftet |
|---|---|---|
| 1 | oben rechts | + (plus) |
| 2 | unten rechts | keine Beschriftung |
| 3 | unten | keine Beschriftung |
| 4 | unten links | keine Beschriftung |
| 5 | oben links | keine Beschriftung |
| 6 | Mitte | - (minus) |

Die Liste neben der Skizze lautet "1 = +", "2 =", "3 =", "4 =", "5 =", "6 = -", nur 1 und 6 sind ausgefüllt. Das passt zu +24 V an Pin 1 und 0 V an Pin 6 in der obigen Belegung.
Weil keine Kerbe gezeichnet ist, lässt sich die Ausrichtung keiner echten Buchse zuordnen.

## Abgleich

* [HARDWARE.md](../HARDWARE.md) führt die Pinbelegung der ANNAX-Buchse (Lumberg KFV 60) als offen. Die obige Belegung ist die erste Quelle: 1 +24 V, 3 ST/SP, 4 DP, 5 DN, 6 0 V.
  Vor dem Anschließen mit dem Messgerät prüfen.
* Das Datenpaar trägt das Telegramm aus [PROTOCOL.md](../PROTOCOL.md): 9600 Baud, 8N1. Die Unterlagen hier nennen keine Baudrate.
