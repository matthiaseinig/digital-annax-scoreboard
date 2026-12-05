[English](interface-board.md) | Deutsch

# Interface-Platine am Raspberry Pi für die ANNAX-Anzeigetafel: Bauanleitung

Die Interface-Platine sitzt zwischen dem GPIO-Header des Raspberry Pi und den Adern zu den Eingängen des ANNAX 280XP (Spielzeituhr) und 280XD (Strafzeit) einer Telenorma ANNAX
Eishockey-Anzeigetafel. Diese Seite dokumentiert den kleinen Lochrasteraufbau aus den Fotos des Besitzers: Schaltplan, Teile, GPIO-Pins, Löten und Testen. Sie gehört zur [ANNAX-Referenz](annax/README.de.md).

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

> Die Schaltung auf dieser Seite wurde von Christian Fischbach (fishbach) entworfen und gebaut; er hat sie am 2026-11-30 vollständig beschrieben. Sie ist die Referenz-
> Interface-Platine der StadionUhr. Sie ist kein MAX485-Leitungstreiber; die Leitung ist ein 5-V-TTL-UART. Prüfen Sie Ihre fertige Platine mit dem Messgerät, bevor Sie sie an
> eine Anzeigetafel anschließen. Schaltung und Steckerbelegung stehen unter [Schaltplan](#schaltplan).

![Die fertige Lochrasterplatine: Buchsenleiste 2 x 5, zwei Transistoren, Widerstände und die Stiftleisten, Bestückungsseite](annax/images/interface-board-perfboard-finished-component-side.jpg)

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

## Schaltplan

![Schaltplan: zwei gleiche Kanäle, je eine BC337-Stufe von einem Pi-TX-Pin zu einer 2-poligen Ausgangsleiste](annax/images/interface-board-schematic.svg)

*Schaltung: Christian Fischbach (fishbach).*

Zwei gleiche Kanäle:

* Pi-Header-Pin 8 (GPIO14, TX, XP-Leitung) führt über 1 kOhm (R1) an die Basis eines BC337-16 (Q1). Pin 7 (GPIO4, UART3 TX, XD-Leitung) führt über 1 kOhm (R4) an die Basis eines zweiten BC337-16 (Q2). Jeder BC337 funktioniert: die Stufe arbeitet in Sättigung, die Verstärkungsgruppe spielt keine Rolle.
* Die Emitter liegen an Masse an Pi-Pin 9, der Datenmasse, bewusst getrennt von der Display-Masse (Pin 6).
* Der Kollektor geht an DN (ANNAX-Buchsenpin 5), mit einem 1-kOhm-Pull-up nach 5 V (R2, R5). Wenn der Pi-TX high ist, leitet der Transistor und zieht DN nach unten.
* 5 V geht über 100 Ohm (R3, R6) an DP (ANNAX-Buchsenpin 4). Der Serienwiderstand begrenzt den Strom bei einem Kurzschluss (Angabe von Christian Fischbach).
* Die Pi-Pins 2, 4 und 6 sind an eine Stiftleiste für das Display durchgeschleift: Pins 2 und 4 sind gebrückt (5 V), Pin 6 ist die Display-Masse.

Die Ausgänge jedes Kanals gehen an die ANNAX-Buchse und entsprechen deren Belegung: DP ist Buchsenpin 4, DN ist Buchsenpin 5 (siehe [connections.de.md](annax/connections.de.md)). An Buchsenpin 1 (+24 V) und Pin 6 ist nichts angeschlossen.

Steckverbinder: J1 ist eine 2 x 5 Buchsenleiste (2,54 mm), die auf die Pi-Pins 1 bis 10 gesteckt wird. J2 (Display-Spannung) ist eine 3-polige abgewinkelte Stiftleiste. J3 (XP) und J4 (XD) sind 2-polige abgewinkelte Stiftleisten; die Kabel enden in 2-poligen Dupont-Steckern, die dort aufgesteckt werden; XP ist die Stiftleiste näher an J1, XD die weiter entfernte. Bei J3 und J4 ist der Pin näher an J1 DN (Kollektor) und der andere Pin DP (5 V über 100 Ohm). Bei J2 sind der Pin am nächsten an J1 und der mittlere Pin +5V, der äußere ist die Display-Masse. Die Platine hat keine Kondensatoren und keine Basis-Pulldown-Widerstände.

![Die fertige Platine auf dem Pi-Header, Lötseite, mit blanken Drahtbrücken](annax/images/interface-board-on-raspberry-pi-gpio-solder-side.jpg)

## Teileliste

| Anzahl | Teil | Hinweis |
|---|---|---|
| 2 | BC337-16, NPN-Transistor, TO-92 | Q1, Q2; jeder BC337 funktioniert, die Stufe arbeitet in Sättigung |
| 4 | Widerstand 1 kOhm | R1 und R4 (Basis), R2 und R5 (Pull-up nach 5 V) |
| 2 | Widerstand 100 Ohm | R3 und R6 (5 V an DP, Buchsenpin 4) |
| 1 | Lochrasterplatine, etwa 12 x 7 Löcher | |
| 1 | Buchsenleiste 2 x 5, 2,54 mm | J1, wird auf die Pi-Pins 1 bis 10 gesteckt |
| 1 | Stiftleiste 3-polig, abgewinkelt, 2,54 mm | J2, Display-Spannung |
| 2 | Stiftleiste 2-polig, abgewinkelt, 2,54 mm | J3 (XP) und J4 (XD) |
| 2 | Kabel mit 2-poligem Dupont-Stecker | die zwei Adern gehen an die ANNAX-Buchsenpins 4 (DP) und 5 (DN) |
| | blanker Draht, Schrumpfschlauch, Lötzinn | |

## Schritt für Schritt

1. Den Schaltplan ausdrucken und die Fotos der Platine (Bestückungsseite und Lötseite) als Vorlage für die Teilepositionen nehmen.
2. J1 (Buchsenleiste 2 x 5), J2 (3-polige Stiftleiste) sowie J3 und J4 (2-polige Stiftleisten) einsetzen und löten.
3. Die beiden BC337-16 einsetzen (Lage nach dem Datenblatt) und löten.
4. Die sechs Widerstände löten: vier 1 kOhm, zwei 100 Ohm. Die Beinchen kurz halten.
5. 5 V (Pins 2 und 4 gebrückt) und die beiden Massen wie im Schaltplan und auf den Fotos der Platine an die Headerpins legen. Pin 9 (Datenmasse) von Pin 6 (Display-Masse) getrennt halten.
6. Jeden TX-Pin über seinen 1-kOhm-Widerstand an eine Transistorbasis legen, die Emitter an Pin 9, die Kollektoren an DN (Buchsenpin 5) und über einen 1-kOhm-Pull-up an 5 V, und 5 V über einen 100-Ohm-Widerstand an DP (Buchsenpin 4).
7. Auf Lötbrücken prüfen, dann den Durchgang mit dem Messgerät prüfen, bevor die Platine auf den Pi gesteckt wird.
8. Die Kabel auf J3 und J4 stecken und bei Bedarf Schrumpfschlauch aufziehen.

## Test

1. **Stromlos:** mit dem Messgerät prüfen, dass 5 V und GND nicht kurzgeschlossen sind und jeder TX-Pin nur seinen 1-k-Widerstand erreicht.
2. **Ohne Anzeigetafel:** die Platine auf den Pi stecken, die Software starten und einen Test senden (siehe [TEST-AM-PI.md](TEST-AM-PI.md)). Die Ausgangspins mit dem Oszilloskop ansehen:
   erwartet werden Bündel von 9600-Baud-Telegrammen, im Ruhezustand kein Umschalten (ein fester Pegel zwischen DP und DN).
3. **An der Anzeigetafel:** zuerst das Originalgerät abziehen. Die XP-Leitung anschließen, die Uhr prüfen, dann die XD-Leitung. Nicht an den Buchsenpin mit +24 V anschließen.
4. **Wenn nichts erscheint:** DP und DN an den Buchsenpins 4 und 5 gegen den Schaltplan (DN am Pin näher an J1) und die ANNAX-Belegung in [connections.de.md](annax/connections.de.md) prüfen; eine falsche Verbindung liefert keine oder verstümmelte Daten.
5. **Wirres Zeug oder eine Hupe, die niemand gedrückt hat: Leitungstest laufen lassen** (Admin > System > Leitungstest, oder `python3 tools/line_test.py` bei gestopptem Dienst; `--xp-only`, `--xd-only`).
   Erwartet: nur XP zeigt den Spielstand **12 : 10**, Drittel **1**, ruhig; nur XD zeigt eine Strafzeile Heim mit einer 2 (Minuten), ruhig, Gast dunkel. Sonst den 2-poligen Dupont-Stecker an J3 oder J4 umdrehen
   (**DN ist der Pfosten näher an J1**), dann die Buchsenpins prüfen (4 = DP, 5 = DN). Mit dem Messgerät liegt DP zu DN im Ruhezustand bei etwa +5 V. Die ganzen Schritte der Reihe nach stehen in
   [CONNECTING.de.md](CONNECTING.de.md#wirres-zeug-auf-der-tafel-oder-eine-unerwartete-hupe).

## Optionale Verbesserungen (nicht auf der Referenzplatine)

Das sind Vorschläge von Christian Fischbach (fishbach). Sie gehören nicht zur Referenzplatine und sind im Schaltplan nicht eingezeichnet.

* Eine Schutzdiode zwischen den Ausgangspins (DP und DN) könnte ergänzt werden, um auf dem langen Kabel induzierte Spannungen abzuleiten.
* Ein Kondensator und ein Pulldown-Widerstand an der Transistorbasis würden die Flanken schärfer machen. Bei 9600 Baud ist das mehr als nötig und nicht erforderlich.
