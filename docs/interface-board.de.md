[English](interface-board.md) | Deutsch

# Interface-Platine am Raspberry Pi für die ANNAX-Anzeigetafel: Bauanleitung

Die Interface-Platine sitzt zwischen dem GPIO-Header des Raspberry Pi und den Adern zu den Eingängen des ANNAX 280XP (Spielzeituhr) und 280XD (Strafzeit) einer Telenorma ANNAX
Eishockey-Anzeigetafel. Diese Seite dokumentiert den kleinen Lochrasteraufbau aus den Fotos des Besitzers: Layout, Teile, GPIO-Pins, Löten und Testen. Sie gehört zur [ANNAX-Referenz](annax/README.de.md).

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

> **Stand: teilweise ungeprüft.** Die Fotos und die Handzeichnung zeigen die Teile (zwei TO-92-Transistoren, je zwei Widerstände 1 k und 100 Ohm, eine Stiftleiste 2 x 5 und eine 3-polige Ausgangsleiste), aber nicht jede Verbindung.
> Der Schaltplan unten ist eine Rekonstruktion. Das ist die Transistor-Platine von Christian Fischbach (Fotos in der [Baugalerie](build/README.de.md#elektronik)), die Referenz-Interface-Platine der StadionUhr; sie ist kein MAX485-Leitungstreiber; die Leitung ist ein 5-V-TTL-UART. Prüfen Sie die Schaltung an Ihrer Platine und am gemessenen Signalpegel,
> bevor Sie sie an eine Anzeigetafel anschließen.

![Die fertige Lochrasterplatine: Buchsenleiste 2 x 5, zwei Transistoren, Widerstände und die 3-polige Ausgangsleiste, Bestückungsseite](annax/images/interface-board-perfboard-finished-component-side.jpg)

## Verwendete GPIO-Pins

Die Headerzeichnung färbt die Pins der Stiftleiste 2 x 5 (Pins 1 bis 10 des Pi): rot für 5 V, schwarz für GND und türkis für die beiden Sendeleitungen.

| Header-Pin | GPIO | Verwendung |
|---|---|---|
| 2 und 4 | 5 V | 5 V für das Display und für die Kommunikation; die beiden Pins sind auf der Platine gebrückt |
| 6 | GND | Masse für das Display |
| 9 | GND | Masse für die Kommunikation |
| 8 | GPIO14 (TX) | XP-Leitung, `/dev/serial0` |
| 7 | GPIO4 (UART3 TX) | XD-Leitung, `/dev/ttyAMA3` |

Im Spielbetrieb sendet der Pi nur (9600 Baud, 8N1). Die Freigaben (`enable_uart=1`, `dtoverlay=uart3`) stehen in [HARDWARE.md](HARDWARE.md).

Die Leitung ist ein 5-V-TTL-UART, kein RS-485 (gemessen von Christian Fischbach (fishbach), 2026-11-30). Die Transistorstufe der Interface-Platine treibt die 5-V-TTL-Leitung aus dem 3,3-V-TX des Pi für XP und XD.

Die Kommunikation hat bewusst einen eigenen Massepin (9), getrennt von der Display-Masse (6): Stromschwankungen des Displays sollen die Schnittstellenelektronik nicht stören. Beim +5 V war das nicht einfach zu trennen, deshalb sind die Pins 2 und 4 auf der Platine gebrückt. Entwurf von Christian Fischbach (fishbach).

## Schaltplan (Rekonstruktion, ungeprüft)

![Rekonstruierter Schaltplan: zwei Transistorstufen von den GPIO-Pins zu einer 3-poligen Ausgangsleiste](annax/images/interface-board-schematic.svg)

*Rekonstruiert nach der Handzeichnung und den Fotos des Besitzers zur Dokumentation und Reparatur.*

Je Leitung: GPIO-Pin, Widerstand 1 k, Basis eines NPN-Transistors (Typ unbekannt, ein TO-92-Teil), Emitter an GND, Kollektor über einen 100-Ohm-Widerstand an die Ausgangsleiste. Die drei Ausgangspins sind wahrscheinlich die zwei
Leitungen und GND. Unklar in der Vorlage: der Transistortyp, die Lage der 100-Ohm-Widerstände, die Belegung der drei Ausgangspins. Die Pins 2 und 4 (5 V, auf der Platine gebrückt) speisen Display und Kommunikation. Die ANNAX-Buchse führt +24 V an Pin 1: Die Platine darf
nicht an diesen Pin.

## Lochrasterlayout

![Lochrasterlayout, Bestückungsseite, nach der Handzeichnung neu gezeichnet](annax/images/interface-board-perfboard.svg)

*Neu gezeichnet nach dem handgezeichneten Lochrasterlayout des Besitzers zur Dokumentation und Reparatur.*

Die Platine hat etwa 12 x 7 Löcher. In der Handzeichnung sitzt links die Stiftleiste 2 x 5, rechts davon fünf Streifen von 4 bis 5 Löchern Länge (rot, schwarz, gelb, gelb, schwarz) und darüber eine Reihe aus roten, roten und schwarzen Markierungen über dem roten, dem schwarzen und dem ersten gelben Streifen mit drei Drähten nach oben. Gelbe Verbindungen laufen vom rechten türkisen Headerpin (TX) zwei Löcher nach rechts und nach unten zum Anfang des roten Streifens sowie von den Headerzeilen 2 und 3; ein senkrechter gelber Lauf von Zeile 2 endet über dem schwarzen Streifen. Unklar in der Vorlage: wo jede gelbe Verbindung wirklich endet (der senkrechte Lauf liegt in der Spalte des schwarzen Streifens und endet darüber).
Die 3-polige Ausgangsleiste sitzt am unteren Rand neben der Stiftleiste 2 x 5 (nach dem Foto der fertigen Platine; die Handzeichnung zeigt sie nicht). Die blauen Ovale der Zeichnung markieren die Widerstände und Transistoren; ihre genauen Löcher sind unklar in der Vorlage.
Die Verbindungen sind blanker Draht auf der Lötseite. Die Lochpositionen in der Zeichnung sind ungefähr.

![Die fertige Platine auf dem Pi-Header, Lötseite, mit blanken Drahtbrücken](annax/images/interface-board-on-raspberry-pi-gpio-solder-side.jpg)

## Teileliste

| Anzahl | Teil | Hinweis |
|---|---|---|
| 1 | Lochrasterplatine, etwa 12 x 7 Löcher | |
| 1 | Stiftleiste 2 x 5, die auf die Pi-Pins 1 bis 10 passt | auf dem Foto auf den Pi-Header gesteckt |
| 2 | NPN-Transistor, TO-92 | Typ auf den Fotos unbekannt; ein Kleinsignaltyp wie BC547 ist ein Vorschlag, nicht bestätigt |
| 2 | Widerstand 1 k | Basiswiderstände (aus der Zeichnung gelesen) |
| 2 | Widerstand 100 Ohm | Kollektorseite (aus der Zeichnung gelesen) |
| 1 | 3-polige Ausgangsleiste | zum Kabel |
| 1 | Kabel | zwei verdrillte Paare wie auf den Fotos (rot/weiß und gelb/weiß) |
| | blanker Draht, Schrumpfschlauch, Lötzinn | |

## Schritt für Schritt

1. Das Layout auf einem Lochrasterbogen ausdrucken oder zeichnen und die Teilepositionen mit der Zeichnung vergleichen.
2. Die Stiftleiste 2 x 5 und die 3-polige Ausgangsleiste einsetzen und löten.
3. Die beiden Transistoren einsetzen (Lage nach dem Datenblatt Ihres Typs) und löten.
4. Die vier Widerstände löten. Die Beinchen kurz halten.
5. Die Streifen für 5 V und GND wie im Farbcode an die Headerpins legen: rot 5 V, schwarz GND.
6. Jeden TX-Pin über seinen 1-k-Widerstand an eine Transistorbasis legen, die Emitter an GND und die Kollektoren über die 100-Ohm-Widerstände an die Ausgangspins.
7. Auf Lötbrücken prüfen, dann den Durchgang mit dem Messgerät prüfen, bevor die Platine auf den Pi gesteckt wird.
8. Das Kabel an die Ausgangsleiste löten und Schrumpfschlauch aufziehen.

## Test

1. **Stromlos:** mit dem Messgerät prüfen, dass 5 V und GND nicht kurzgeschlossen sind und jeder TX-Pin nur seinen 1-k-Widerstand erreicht.
2. **Ohne Anzeigetafel:** die Platine auf den Pi stecken, die Software starten und einen Test senden (siehe [TEST-AM-PI.md](TEST-AM-PI.md)). Die Ausgangspins mit dem Oszilloskop ansehen:
   erwartet werden Bündel von 9600-Baud-Telegrammen, im Ruhezustand kein Signal.
3. **An der Anzeigetafel:** zuerst das Originalgerät abziehen. Die XP-Leitung anschließen, die Uhr prüfen, dann die XD-Leitung. Nicht an den Buchsenpin mit +24 V anschließen.
4. **Wenn nichts erscheint:** Datenader und Masse gegen die Pin-Tabelle oben prüfen (eine falsche Verbindung liefert keine oder verstümmelte Daten) und den Signalpegel mit der Messung vergleichen.
