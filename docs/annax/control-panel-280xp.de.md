[English](control-panel-280xp.md) | Deutsch

# ANNAX 280XP Bedienpult für die Spielzeituhr (Bedientasten Eingabe XP)

Das **ANNAX 280XP** ist das Bedienpult der Spielzeituhr einer ANNAX Eishockey-Anzeigetafel und Stadionuhr, gebaut von Telenorma. Der Zeitnehmer startet und stoppt
damit die Uhr, stellt Zeit, Ergebnis und Spielabschnitt ein und löst die Hupe aus. Es trägt das Telenorma-Logo ("TN Telenorma, Made in
West Germany") und läuft mit 24 V Gleichspannung. Es sendet die Telegramme für Uhr, Ergebnis, Spielabschnitt und Hupe, die
[PROTOCOL.md](../PROTOCOL.md) beschreibt (die "XP 280"-Leitung). Diese Seite beschreibt das Pult selbst.

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

![ANNAX 280XP Bedienpult im schwarzen Koffer, im Deckel die Tastentafel "Bedientasten Eingabe XP"](images/annax-280xp-game-clock-control-panel-with-key-chart.jpg)

Das Pult sitzt in einem schwarzen Koffer. Im Deckel steckt die gedruckte Tastentafel "Bedientasten Eingabe XP" mit dem Telenorma-Logo, dem Typ
"ANNAX 280XP", den Feldern Fabr. Nr. und A-Nr. (bei diesem Gerät leer), "Betriebsspannung 24 V", "Made in West-Germany" und der Nummer 37373.4 A3.

## Frontplatte

* Linker Streifen: die runde Anschlussbuchse **ANZEIGE/BOARD** (das Kabel zur Anzeigetafel) mit einer Taste **START/STOP** darunter.
* Mitte: eine Reihe mit vier Tasten, ein kleines LCD mit Sportart-Symbolen, den Buchstaben A und B und Uhr-Symbolen, die Tasten **MIN** und **SEC**,
  eine untere Reihe mit fünf Tasten (die beiden äußeren sind Pfeile) und zwei weiße Tasten **HEIM** und **GAST**.
* Rechter Streifen: **SHIFT**, die Hupentaste, die grüne Lampe **START**, die rote Lampe **STOP** und die große Start/Stop-Taste.

## Tastentabelle

| Taste | Originalbezeichnung | Deutsch / Englisch | Bemerkung |
|---|---|---|---|
| T1 | Löschen | Löschen (clear) | |
| T2 | Sportart | Sportart (sport mode) | |
| T3 | Vorwärts/Rückwärts | Zählrichtung (count up/down) | |
| T4 | Normalzeit | Uhrzeit (time of day) | siehe Hinweis in [README.de.md](README.de.md) |
| T5 | Minuten | Minuten (MIN) | |
| T6 | Sekunden | Sekunden (SEC) | |
| T7 | Hupe | Hupe (horn) | |
| T8 | Aufschlag HEIM | Aufschlag Heim (serve home) | |
| T9 | Auszeit HEIM | Auszeit Heim (timeout home) | |
| T10 | Spielabschnitt | Spielabschnitt (period) | |
| T11 | Auszeit GAST | Auszeit Gast (timeout guest) | |
| T12 | Aufschlag GAST | Aufschlag Gast (serve guest) | |
| T13 | Ergebnis HEIM | Ergebnis Heim (score home) | |
| T14 | Ergebnis GAST | Ergebnis Gast (score guest) | |
| T15 | Start/Stop | Start/Stop | mit den Lampen START und STOP |
| SHIFT | SHIFT | Zweitfunktion (second function) | zusammen mit einer anderen Taste |

Die Tastentafel noch einmal neu gezeichnet, mit den deutschen Bezeichnungen in Klammern:

![Tastenlayout des ANNAX 280XP mit den Tasten T1 bis T15 (Bedientasten Eingabe XP)](images/key-layout-280xp.svg)

*Neu gezeichnet nach der Tastentafel im Deckel des ANNAX-280XP-Koffers zur Dokumentation und Reparatur.*

## Anschluss

Die Anschlussbuchse ist die runde 6-polige Buchse aus [connections.de.md](connections.de.md). Beim älteren 220 K sind die Pins +24 V (1), Stop (2), Start (3),
Daten DRP (4), Daten DRN (5) und 0 V (6).

## Hinweise

* Das 280XP hat keine Tasten für Strafzeiten und die 10-Min-Lampen. Die kommen vom [280XD](penalty-panel-280xd.de.md).
* Wie die Tasten auf Telegramme abgebildet werden, steht in [PROTOCOL.md](../PROTOCOL.md).
