[English](penalty-panel-280xd.md) | Deutsch

# ANNAX 280XD Strafzeit-Pult (Strafzeit)

Das **ANNAX 280XD** ("STRAFZEIT") ist das zweite Bedienpult einer ANNAX Eishockey-Anzeigetafel und Stadionuhr. Der Punktrichter gibt hier die
Strafzeiten für Heim (HEIM) und Gast (GAST) ein, und das Pult zeigt die laufenden Zeiten auf eigenen roten 7-Segment-Anzeigen. Es stammt von
Telenorma und steckt im gleichen schwarzen Koffer wie das [Spielzeit-Pult 280XP](control-panel-280xp.de.md). Es sendet die Strafzeit- und
10-Min-Telegramme der "XD 280"-Leitung aus [PROTOCOL.md](../PROTOCOL.md).

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

![ANNAX 280XD Strafzeit-Pult im schwarzen Koffer](images/annax-280xd-strafzeit-penalty-time-control-panel.jpg)

## Frontplatte

* Buchse **ANZEIGE BOARD**, beschriftet "XD 280", oben links.
* Taste **SHIFT** (T1).
* **Programmschalter B** mit der Beschriftung "Sportart": Handball, Basketball, Volleyball, Eishockey, Tennis, Manuell ST, Manuell SP, Extern.
  Daneben sitzt eine kleine rote Lampe (Programmlampe C).
* Acht Zeittasten: **30"**, **35"**, **45"**, **60"**, **2'**, **3'**, **5'**, **10'**, und die Sterntaste `*` (T10).
* Zwei Strafzeitspalten **HEIM/HOME** und **GAST/GUEST**, jeweils mit 4 Zeilen; jede Zeile hat zwei zweistellige rote 7-Segment-Anzeigen (4 Ziffern je Zeile), und vier Auswahltasten pro Mannschaft:
  T16 bis T19 für Heim, T12 bis T15 für Gast.
* Zifferntastatur 0 bis 9 mit **SP** (Leerzeichen) und `>` (eine Stelle nach rechts).

![Layout des ANNAX 280XD mit SHIFT, Programmschalter, Zeittasten, Strafzeitgruppen und Tastatur](images/key-layout-280xd.svg)

*Neu gezeichnet nach dem Foto des Besitzers vom ANNAX 280XD und der Zeichnung der ANNAX-270-D1-Anleitung zur Dokumentation und Reparatur.*

## Funktionsweise

Der Text stammt aus der Anleitung des älteren ANNAX 270 D1, das dasselbe Layout hat. Neuere Pulte können abweichen.

| Element | Funktion | Originalbezeichnung |
|---|---|---|
| SHIFT, T1 | zusammen mit einer anderen Taste ändert sie die Funktion | SHIFT-Taste |
| Zeittasten, T2 bis T9 | schreiben die gewählte Zeit in die Anzeigegruppe, die der Positionspunkt markiert, sofern dort keine Zeit läuft | Zeitauswahltaste |
| Sterntaste, T10 | aktiviert das Programm nach dem Stellen des Programmschalters, die Programmlampe leuchtet | Einschreibetaste |
| Tastatur, T11 | bei Handball und Eishockey lassen sich nur die beiden linken Stellen einer Gruppe schreiben, bei Volleyball, Tennis und Manuell alle vier; der Positionspunkt zeigt die nächste Stelle; SP löscht die markierte Stelle; `>` schiebt den Punkt nach rechts | Numerische Tastatur |
| Gruppentasten, T12 bis T19 | wählen eine der acht Anzeigegruppen, der Positionspunkt der linken Kontrollanzeige leuchtet; bei einer neuen Wahl erlischt der vorherige Punkt | Anzeigegruppenauswahltasten |
| Programmschalter B | eine Programmänderung ist nur möglich, wenn keine Anzeigegruppe eine Zeit laufen hat | Programmschalter B |
| Programmlampe C | leuchtet bei aktivem Programm; wird der Schalter verstellt, erlischt sie, und das zuerst aktivierte Programm bleibt in Aktion | Programmlampe C |

**Zeitdarstellungen:**

1. Zuerst die Spielernummer eingeben, dann die Zeittaste drücken: die Zeit erscheint zweistellig in Minuten und schaltet in der letzten Minute auf den
   Sekundentakt um. Bei der "10 Minuten Disziplinarzeit" in den Anzeigegruppen 3 und 4 darf keine Spielernummer eingegeben werden.
2. Nach der Anzeigegruppenwahl und dem Drücken der Zeittaste erscheint eine vierstellige Anzeige von Minuten und Sekunden.

In allen Programmschalterstellungen läuft die Zeit rückwärts; nur in der Stellung "Manuell" läuft sie vorwärts. Nach Ablauf einer Zeit erfolgt ein
automatischer Stop, und eine laufende Zeit lässt sich nicht überschreiben. Die Gruppen stehen in [display-groups.de.md](display-groups.de.md).

## Hinweis zu den Tastennummern

Auf dem Foto stehen die Marken T6, T8 und T9 unter den Zeittasten und T10 neben der Sterntaste. Die Zeichnung des 270 D1 nummeriert die acht Zeittasten
T2 bis T9 (30", 35", 45", 60" in der ersten Reihe, 2', 3', 5', 10' in der zweiten) und die Tastatur T11. Diese Zuordnung stammt aus der 270-D1-Zeichnung
und wurde an keinem 280XD geprüft.
