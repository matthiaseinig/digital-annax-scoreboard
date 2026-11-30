[English](README.md) | Deutsch

# ANNAX und Telenorma Eishockey-Anzeigetafel: Hardware-Referenz

Dieser Bereich beschreibt die originale **ANNAX** Anzeigetafel- und Stadionuhr-Hardware, die die StadionUhr ersetzt: das
Bedienpult **ANNAX 280XP** für die Spielzeituhr, das Strafzeit-Pult **ANNAX 280XD** (Strafzeit) und die Steuerplatine **Telenorma CAS-S3**
in der Anzeigetafel (auf dem Typenschild steht "TN Telenorma, Made in West Germany"). Gedacht ist er für Vereinstechniker und
Bastler, die eine Eishockey-Anzeigetafel mit dieser älteren Technik betreiben und sie verstehen, reparieren oder mit eigener Hardware
ansteuern wollen. Deutsche Bezeichnungen, die am Gerät stehen, bleiben erhalten, zum Beispiel "Strafzeit (penalty time)" und "Löschen (clear)".

> **Hinweis.** StadionUhr ist ein unabhängiges Community-Projekt. Es steht in keiner Verbindung zu ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern), wird von ihnen weder unterstützt noch empfohlen. Die Marken gehören ihren Inhabern, die Namen dienen nur dazu,
> kompatible Hardware zu benennen.

Alles hier wurde aus eigenen Fotos und aus den Papierkopien von Herstellerunterlagen und handschriftlichen Notizen des Besitzers
nachgebaut. Die Scans und die handschriftlichen Notizen selbst werden nicht veröffentlicht: Tabellen, Texte und Zeichnungen sind
neu geschrieben und neu gezeichnet. Was sich nicht lesen ließ, steht als **"unleserlich in der Vorlage"** oder **"unklar in der Vorlage"** da und wird nicht
geraten. Die Unterlagen gehören zu älteren Modellen derselben Familie (ANNAX 220 DE/DS, 220 K, 220 L, 220 D, 270 D1), die Fotos zeigen die
Serie 280. Einzelheiten können sich also von Ihrer Platine unterscheiden.

## Inhalt

| Seite | Inhalt |
|---|---|
| [control-panel-280xp.de.md](control-panel-280xp.de.md) | Bedienpult ANNAX 280XP für die Spielzeituhr: Foto, Tastentabelle T1 bis T15, Tastenzeichnung |
| [penalty-panel-280xd.de.md](penalty-panel-280xd.de.md) | Strafzeit-Pult ANNAX 280XD: Foto, Tasten, Programmschalter, Funktionsweise |
| [cas-s3-board.de.md](cas-s3-board.de.md) | Telenorma CAS-S3: Fotos beider Seiten, Anschlüsse, Bauteile, Bestückungszeichnung |
| [connections.de.md](connections.de.md) | Systemübersicht, Steckerbelegung, Kabellängen, Verdrahtung von 220 DE/DS, 220 K und 220 L, Hupenrelais |
| [display-groups.de.md](display-groups.de.md) | Anzeigegruppen, Versionen I bis III, Horizontaladresse der Anzeigeblöcke |
| [schematics.de.md](schematics.de.md) | Zusammenfassung von 17 Schaltplanblättern: Platinen, Bauteile, Signale, Netzteil |
| [mechanical-dimensions.de.md](mechanical-dimensions.de.md) | Maßbild des Gehäuses der Anzeige ANNAX 220 C |
| [rink-wiring.de.md](rink-wiring.de.md) | Verdrahtung einer Eishalle: Verteiler 1, Diodenstecker XD und XS, der Kabelstecker |
| [reverse-engineering.de.md](reverse-engineering.de.md) | Wie das serielle Protokoll analysiert wurde (Oszilloskop, Steckbrett), zum Nachmachen |
| [../interface-board.de.md](../interface-board.de.md) | Bauanleitung für die Interface-Platine am Raspberry Pi |

Verwandte Dokumente: [PROTOCOL.md](../PROTOCOL.md) (das serielle Protokoll, englisch), [HARDWARE.md](../HARDWARE.md) (Teile und Verdrahtung der StadionUhr),
[../../captures/](../../captures/) (aufgezeichnete Telegramme) und [reverse-engineering.de.md](reverse-engineering.de.md) (Methode und Sicherheitsplan).

## Abgleich mit PROTOCOL.md

Tastennamen und Nummern passen zu [PROTOCOL.md](../PROTOCOL.md). Diese Unterschiede wurden unverändert gelassen:

* PROTOCOL.md erklärt die Taste T4 "Normalzeit" als "standard period length" (Standard-Spieldauer). Telenorma steht für "Telefonbau und
  Normalzeit", und die Platine CAS-A3 heißt "Normalzeitkarte". "Normalzeit" meint hier daher sehr wahrscheinlich die Uhrzeit. Die Tastentafel
  nennt nur das Wort.
* PROTOCOL.md nennt als Minutentasten der XD 280 die Tasten 2, 3, 4, 5, 10. Auf dem Foto stehen 2', 3', 5' und 10' (keine 4').
* DN und DP sind die Datenleitung und ihr Bezug, wie die Zeichnungen sie nennen. Die Leitung ist ein 5-V-TTL-UART (kein RS-485), gemessen von Christian Fischbach (fishbach).
* HARDWARE.md führt die Pinbelegung der ANNAX-Buchse als offenen Punkt. Die Steckerbelegung steht in [connections.de.md](connections.de.md).
