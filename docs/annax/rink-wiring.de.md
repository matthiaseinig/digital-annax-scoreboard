[English](rink-wiring.md) | Deutsch

# Verdrahtung einer Eishalle mit ANNAX-Anzeigetafel: Verteiler 1, Diodenstecker XD und XS, der Kabelstecker

Wie die ANNAX Eishockey-Anzeigetafel und Stadionuhr einer Eishalle (mit Telenorma-Elektronik) mit ihren Bedienpulten verdrahtet ist: der Verteiler **Verteiler 1** im Zeitnehmerhäuschen, die Diodenstecker **XD**
(Strafzeit, Pult ANNAX 280XD) und **XS** (Spielzeit), die beiden Zuleitungen zur Uhr und der runde Kabelstecker **ANZEIGE/BOARD**. Nachgebaut nach den handschriftlichen Verdrahtungsnotizen des
Besitzers; die Notizen selbst werden nicht veröffentlicht. Wo die Handschrift unklar ist, steht das im Text.

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

## Die beiden Zuleitungen

Zwei Kabel laufen vom Häuschen zur Anzeigetafel, unterschieden durch Farbe und durch Strichmarken an den Adern:

| Kabel | Für | Ader | Bedeutung | Strichmarken |
|---|---|---|---|---|
| ROT | XD, Strafzeit | rot | +24 V | 1 Strich |
| ROT | XD | SW (schwarz) | 0 V | Marke unklar in der Vorlage |
| ROT | XD | | DN | 1 und 1 |
| ROT | XD | | DP | 2 und 2 |
| GELB | XS, Spielzeit | | "+26 V" wie geschrieben, vermutlich +24 V | 1 Strich |
| GELB | XS | | 0 V | mehrere Striche, Anzahl unklar in der Vorlage |
| GELB | XS | | DN | 1 und 1 |
| GELB | XS | | DP | 2 und 2 |

Die "+26 V" am gelben Kabel sind unklar in der Vorlage: Die Handbücher nennen 24 V, ein Schreibfehler ist wahrscheinlich.

## Verteiler 1

![Verteiler 1: die sechs Adern der Diodenstecker XD und XS, verbunden mit den roten und gelben Zuleitungen zur Uhr](images/verteiler-1-xd-xs.svg)

*Neu gezeichnet nach den handschriftlichen Notizen des Besitzers zum Verteiler 1 zur Dokumentation und Reparatur.*

Die sechs Adern jedes Diodensteckers:

| Pin | Ader | Signal XD | Signal XS |
|---|---|---|---|
| 1 | Rosa ("Braun" auf dem XD-Blatt durchgestrichen) | +24 V | +24 V |
| 2 | Weiß | "DN ES" und "DN/XS", unklar in der Vorlage | nicht belegt (N/A) |
| 3 | Braun | "3/XS", unklar in der Vorlage | ST/SP, vermerkt "3/XD" |
| 4 | Grün | DP | DP |
| 5 | Gelb | DN | DN |
| 6 | Grau | 0 V (Beschriftung unklar in der Vorlage) | 0 V |

* Die XD-Adern gehen zum roten Kabel ("Zuleitung Uhr, Rot"), die XS-Adern zum gelben ("Zuleitung Uhr, Gelb").
* Pin 3 ist auf dem XD-Blatt als "3/XS" und auf dem XS-Blatt als "3/XD" vermerkt. Wie gelesen, teilen sich XD und XS die Start/Stop-Leitung ST/SP.
* Auf dem XD-Blatt ist DP mit einer roten Ader mit 2 Strichen verbunden, DN mit 1 Strich und Pin 6 mit Strichen, die unklar in der Vorlage sind.
* Auf dem XS-Blatt geht DP mit 2 Strichen zum gelben Kabel (GELB II), DN mit 1 Strich (GELB I) und Pin 6 mit mehreren Strichen, die unklar in der Vorlage sind; Pin 3
  (ST/SP, "3/XD") ist nicht zum gelben Kabel geführt. Die Spalten Pin, Ader und Signal sind verlässlich, die Strichzahlen weniger.
* Spleißstellen sind in der Vorlage durch eingekreiste Kreuze markiert.

## Die XD-Steckerskizze

![XD-Steckerskizze mit den Aderfarben, daneben ihr Spiegelbild](images/xd-connector-solder-side.svg)

*Neu gezeichnet nach der Handskizze "XD-Anschluss" des Besitzers zur Dokumentation und Reparatur.*

Eine Handskizze "XD-Anschluss, Lötseite unten" zeigt einen runden Stecker mit **fünf Pins** auf einem Kreis und einer Kerbe unten. Einen **Mittelpin**
gibt es in der Skizze **nicht**. Die Farben sind Gelb oben, Grün oben rechts, Rot unten rechts, Braun unten links und Grau oben links.

"Lötseite unten" ist mehrdeutig: Es kann heißen, dass man die Lötseite mit der Kerbe unten sieht, oder dass die Lötseite nach unten zeigt, die Skizze also die Steckseite zeigt.
Die Skizze entscheidet das nicht. Die Zeichnung zeigt daher die Skizze wie gezeichnet und daneben ihr Spiegelbild (links und rechts getauscht, Kerbe weiter unten). Die fünf Pins der Skizze passen
außerdem nicht zur 6-poligen Belegung in [connections.de.md](connections.de.md) (fünf Pins auf einem Kreis plus Pin 6 in der Mitte); ob der Diodenstecker ein anderer Stecker ist, ist unklar in der Vorlage.

Wie diese Farben zu den Pinnummern aus [connections.de.md](connections.de.md) passen, ist **unklar in der Vorlage**: Nur Grün (DP) stimmt mit den Farben des Verteilerblatts überein. Die Skizze hat ein Rot, wo die Blätter Rosa und
Weiß haben. Verlassen Sie sich nicht auf die Farben; jede Ader mit dem Messgerät prüfen.

## Der Kabelstecker (ANZEIGE/BOARD)

![Seitenansicht des ANNAX-Kabelsteckers mit gerändelten Überwurfringen und grauem Kabel](images/annax-cable-plug-side-knurled-coupling-ring.jpg)

![Steckseite des ANNAX-Kabelsteckers: fünf äußere Pins und ein Mittelpin, eine Kerbe im Gehäuse](images/annax-cable-plug-pin-face-6-pole.jpg)

* Der Stecker ist ein runder Metallstecker mit gerändeltem Gewinde-Überwurfring (zwei gerändelte Ringe sind zu sehen) und einem grauen Kabel mit schwarzer Tülle. Die Steckseite zeigt **sechs Pins**: fünf äußere Pins
  auf einem Bogen von etwa 240 Grad im Abstand von etwa 60 Grad und einen Mittelpin, dazu eine Nase im Metallgehäuse. Das passt zur Belegung in [connections.de.md](connections.de.md) (Pins 1 bis 5 außen, 6 in der Mitte).
  Die Schätzung des Besitzers von 7 Polen passt nicht: Sichtbar sind sechs Pins (wahrscheinlich, nach einem Foto).
* Der Typ: ein runder Stecker nach Art der DIN-Rundstecker (Pins auf einem 240-Grad-Bogen plus Mittelpin) mit Schraubverriegelung, in der Art von Tuchel- oder Binder-Metallsteckern. Wahrscheinlich, nicht sicher: Neben dem Pin unten
  links sitzt ein geformtes rundes Emblem; es ähnelt einem Logo, ist aber nicht lesbar genug, um den Hersteller zu nennen.
* **Spiegelbeziehung:** Die Steckseite im Foto sehen Sie, wenn Sie von vorn auf den Stecker blicken. Die Belegungszeichnung in [connections.de.md](connections.de.md) ist auf die Lötseite gesehen, also von hinten, und damit gespiegelt.
  Mit der Kerbe unten hat die Lötseite des Steckers Pin 1 unten links und Pin 5 unten rechts; die Steckseite hat Pin 1 unten rechts und Pin 5 unten links.
* Das Foto entstand mit der Kerbe rechts; 90 Grad im Uhrzeigersinn drehen, um die Kerbe nach unten zu bringen. Die Pinnummern stehen nicht auf dem Einsatz (unleserlich in der Vorlage).

## Abgleich

* DN und DP passen zum Datenpaar aus [PROTOCOL.md](../PROTOCOL.md). Die Verdrahtungsnotizen sagen nicht, welche Ader A oder B ist.
* Die XP-Seite (Spielzeit) und die XD-Seite (Strafzeit) sind in [PROTOCOL.md](../PROTOCOL.md) zwei getrennte Leitungen. Hier heißt das XD-Kabel ROT und das XS-Kabel GELB; die XS ist der Spielzeiteingang des Systems 220 L, der
  der XP der Serie 280 entspricht. Diese Entsprechung ist eine Annahme.
* [HARDWARE.md](../HARDWARE.md) nennt "ANNAX plugs are about 55 mm long". Aus dem Foto lässt sich keine Länge ablesen.
