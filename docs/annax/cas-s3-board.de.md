[English](cas-s3-board.md) | Deutsch

# Telenorma CAS-S3 (Steuerplatine der Anzeigetafel)

Die **Telenorma CAS-S3** ist eine Steuerplatine aus dem Inneren einer ANNAX Eishockey-Anzeigetafel und Stadionuhr. Sie empfängt die Daten der
Bedienpulte ([ANNAX 280XP](control-panel-280xp.de.md) und [280XD](penalty-panel-280xd.de.md)) und steuert die Lampen von Uhr und Ergebnis an. Die
Platine auf den Fotos trägt den Typ CAS-S3 und die Nummer **11.2134 Dv 2 A.4**; auf der Lötseite steht Dv.1 A4. Eine zweite Platine, die CAS-A3
(Normalzeitkarte, Tastenanordnung NM, NH, Lö), ist aufgesteckt.

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

![Telenorma CAS-S3, Bestückungsseite, mit UART, CMOS-Logik, 2200-uF-Elko und Klemmen](images/telenorma-cas-s3-board-component-side.jpg)

![Telenorma CAS-S3, Lötseite, mit einer Drahtbrücke](images/telenorma-cas-s3-board-solder-side.jpg)

## Was auf der Platine sitzt

| Merkmal | Einzelheit |
|---|---|
| Aufdruck | "Tastenanordnung auf CAS-A3" mit NM, NH, Lö |
| Pfostenstecker | zwei, beschriftet "Zeit" und "Zeile Ergebnis" |
| Federleiste | 64-polig, zur CAS-A3 (Normalzeitkarte) |
| UART | Intersil IM6402 |
| Logik | Motorola MC14xxx CMOS (MC14050, MC14078, MC14071, MC14511, MC14011, MC14013 und weitere) und ein RCA CD4049 |
| Optokoppler | HP 6N139 (8-polig, neben dem 2200-uF-Elko) |
| Kondensator | Elko 2200 uF 40 V |
| Klemmen | Kl1 bis Kl3, beschriftet HM, HP, UM, UP, DN, DP, 24V, 0V |
| Steckbrücken | St1 und St3 beschriftet +24V / 0V / +24V; St2 (links, neben St1 rechts) beschriftet L1 / L2 / NF3 (gedrehter Aufdruck, Lesung ungefähr) |
| Drahtbrücke | eine Drahtbrücke auf der Lötseite |

Die Klemmen entsprechen der Anschlusszeichnung des 220 K: **Kl.1** ist der Anschluss der Eingabestation (Bedienpult), **Kl.2** nimmt den Uhrentakt oder
Minutenimpuls auf, und **Kl.3** treibt die Hupe (+24 V, höchstens 2 A). Siehe [connections.de.md](connections.de.md).

![Bestückungszeichnung der CAS-S3, Bestückungsseite](images/cas-s3-board-layout.svg)

*Neu gezeichnet nach dem Foto des Besitzers von einer Telenorma CAS-S3 zur Dokumentation und Reparatur.*

## Hinweise

* Der IM6402 ist ein UART, das passt zum seriellen Telegramm aus [PROTOCOL.md](../PROTOCOL.md). Die Platine, die die Strafzeitdaten empfängt, ist die CAS-S4
  (siehe [schematics.de.md](schematics.de.md), Blatt 12).
* Die Funktion der Steckbrücken St1 bis St3 und die Bedeutung der einzelnen IC-Positionen sind unklar in der Vorlage. St2 ist keine 24V/0V-Leiste wie St1 und St3.
