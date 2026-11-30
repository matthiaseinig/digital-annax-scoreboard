[English](reverse-engineering.md) | Deutsch

# Wie das serielle ANNAX-Protokoll analysiert wurde

Das Bedienpult ANNAX 280XP für die Spielzeituhr und das Strafzeit-Pult 280XD sprechen mit der Telenorma-Anzeigetafel über ein serielles Datenpaar. Diese Seite erzählt, wie das Protokoll mit einem
USB-Oszilloskop, einem Raspberry Pi und einem Steckbrett-Prototyp analysiert wurde, damit Sie es an Ihrer eigenen ANNAX oder einer ähnlichen Eishockey-Anzeigetafel wiederholen können. Das Ergebnis steht in
[PROTOCOL.md](../PROTOCOL.md) (englisch), die aufgezeichneten Telegramme in [../../captures/](../../captures/). Diese Seite beschreibt die Methode. Signalpegel wurden aus den Bildschirmfotos nicht übernommen (siehe unten).

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma (oder deren
> Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware. Arbeiten an der Elektronik einer laufenden Anzeigetafel können Schäden verursachen: auf eigenes Risiko.

## Der Messplatz

![Der Messplatz: USB-Oszilloskop am Laptop, Raspberry Pi mit Interface-Platine, Steckbrett-Prototyp mit 8-poligem IC, Labornetzgerät und der runde ANNAX-Stecker](images/reverse-engineering-bench-usb-oscilloscope-pi-breadboard.jpg)

Das Foto zeigt ein USB-Oszilloskop mit dem Tastkopf am Stecker, die Oszilloskop-Software auf einem Laptop, einen Raspberry Pi 4 mit der [Interface-Platine](../interface-board.de.md) und verdrillten Paaren, einen Steckbrett-Prototyp mit einem 8-poligen IC und
Steckdrähten, ein Labornetzgerät und den runden ANNAX-Stecker. Der Laptopbildschirm wurde aus Datenschutzgründen bis auf die Kurve selbst unkenntlich gemacht. Lesbar ist Folgendes: Die senkrechte Achse ist in Schritten von 1,6 V geteilt (im veröffentlichten Bild lesbar: eine teilweise Beschriftung ganz oben, 0 mV, -1,6 V, -3,2 V und -4,8 V); die Zeitachse ist von 0,0 bis 20,0 ms beschriftet. Das Foto ist schräg aufgenommen, daher werden keine genauen Spannungspegel oder Zeiten daraus abgelesen. Das Originalfoto bleibt beim Besitzer.
Die Kurve zeigt Pulsbündel mit Ruhezeit dazwischen, so sieht eine Telegrammfolge aus.

![Die fertige Interface-Platine auf dem Pi-Header, mit zwei verdrillten Paaren](images/interface-board-on-raspberry-pi-gpio-component-side.jpg)

## Methode

1. **Die Leitungen finden.** Der Stecker hat +24 V, 0 V, zwei Datenadern DN und DP und eine Start/Stop-Ader (siehe [connections.de.md](connections.de.md)). Nur die Datenadern tragen die Telegramme. Die 24 V von allem anderen fernhalten.
2. **Das Signal mit dem Oszilloskop ansehen.** Ruhepegel, Spannungshub und Bitbreite prüfen (die Leitung ist ein 5-V-TTL-UART, gemessen von Christian Fischbach (fishbach)). Eine Bitbreite von 104 Mikrosekunden entspricht 9600 Baud.
   Die erste Messung mit angeschlossenem, sendendem Originalgerät und dem Tastkopf auf einer Datenader gegen 0 V machen.
3. **Bytes mitschneiden.** Die Leitung mit einem 5-V-USB-TTL-Seriell-Adapter empfangen (Verdrahtung in [SIGNAL-ASSISTANT.md](../SIGNAL-ASSISTANT.md), Abschnitt 1). Die Hexbytes mit
   Zeitstempel protokollieren. Die Einstellungen, die funktionierten: 9600 Baud, 8N1.
4. **Historie: Polarität der frühen Aufnahmen.** Die Leitung ist ein 5-V-TTL-UART, auf ihr gibt es keine Polarität zu klären. Die erste Aufnahme ([2026-11-19](../../captures/2026-11-19_daten2.md)) lief über einen MAX485-Empfänger mit vertauschten Eingängen und lieferte invertierte Bits; die korrigierte Aufnahme ist
   [2026-11-21_ascii_korrekte_polaritaet.md](../../captures/2026-11-21_ascii_korrekte_polaritaet.md).
5. **Die Telegramme entschlüsseln.** Jedes Telegramm beginnt mit einem Kleinbuchstaben und endet mit ETX (0x03). Ziffern sind ASCII, `?` ist eine leere Stelle.
6. **Eine Taste nach der anderen drücken.** Die Telegramme aufzeichnen, während einzelne Tasten im Abstand von einigen Sekunden gedrückt werden, die Uhr möglichst angehalten, und notieren, was die Tafel zeigt. Der Reiter "Labor" und
   die Marken des Signal-Assistenten sind dafür gemacht ([SIGNAL-ASSISTANT.md](../SIGNAL-ASSISTANT.md)).
7. **Durch Senden beweisen.** Mit abgezogenem Originalgerät das aufgezeichnete Telegramm vom Pi senden und sehen, ob die Tafel es zeigt. Das geschah am 2026-11-21 auf beiden Leitungen ([PROTOCOL.md](../PROTOCOL.md)).
8. **Den Sender als Prototyp bauen.** Ein Steckbrett mit einem 8-poligen IC und wenigen Widerständen, Steckdrähte und der runde Stecker dienten wahrscheinlich den ersten Sendeversuchen, bevor die kleine Interface-Platine
   gebaut war (aus den Fotos geschlossen). Der IC-Typ ist auf dem Foto unleserlich.

## Vorsichtsmaßnahmen

* Nie zwei Sender an eine Leitung hängen und nie einen Pi-Pin mit dem +24-V-Pin verbinden.
* Wenn möglich ein potenzialfreies Oszilloskop nutzen; ein geerdeter Laptop und ein geerdeter Tastkopf auf einer Datenader können eine Masseschleife bilden.
* Die Unterlagen nennen den Signalpegel nicht; Christian Fischbach (fishbach) hat ihn später als 5-V-TTL-UART gemessen. Die beiden lesbaren Eingangsplatinen haben einen Optokoppler-Eingang (siehe [schematics.de.md](schematics.de.md)); den echten Hub also messen, bevor Sie einen Sender entwerfen.

## Stufenplan und Sicherheitsplan

Der erste Messplan (Oktober 2026, vor Kenntnis des Protokolls) legte Regeln fest, die beim Arbeiten an lebender Tafelelektronik weiter gelten. Alles galt als ungeprüfte Hypothese, bis es gemessen war: die Steckerfamilie, die Pinnummerierung eines runden Steckers (nie aus einer beliebigen Frontansicht raten) sowie Norm und Richtung der Daten. Aufschrift und Stecker allein bewiesen den elektrischen Standard nicht (es stellte sich ein 5-V-TTL-UART heraus).

1. **Stufe A, mechanischer Durchschleifadapter.** Ein männlicher und ein weiblicher, nach Datenblatt bestätigter Gegenstecker, 1:1 verdrahtet, mit einem beschrifteten, berührungsgeschützten Messpunkt an jeder Ader. Keine zusätzliche Elektronik, kein Abschlusswiderstand, keine Verbindung zu USB-Masse. Die vorhandene Kabelstrecke muss jederzeit wieder direkt steckbar sein.
2. **Stufe B, passive Erfassung.** Erst wenn Spannungsbereich, Gleichtaktpotenzial, Signalform und Richtung bekannt sind: nur hochohmige, galvanisch getrennte Messtechnik anschließen. Ein Raspberry Pi erhält Daten nur über ein isoliertes Frontend, das für die gemessenen Pegel ausgelegt ist (ein Pi ist kein Messgerät für unbekannte Industriepegel).
3. **Stufe C, aktive Steuerung.** Erst nach dokumentierter Protokollanalyse und separaten Tests außerhalb des Spielbetriebs. Der eigene Controller muss im Fehlerfall vollständig abtrennbar sein, und es dürfen nie zwei Treiber ohne nachgewiesene Busarbitrierung gleichzeitig auf einer Leitung aktiv sein.

Weitere Regeln:

* Unbekannte Pins nicht kurzschließen, brücken, terminieren oder mit einem Pi-GPIO verbinden.
* Keine Widerstands- oder Durchgangsmessung an einer eingeschalteten oder fremdgespeisten Anlage.
* Vor jeder Messung unter Spannung Spannungsart und höchstmögliche Spannung prüfen und geeignete Messgeräte und eine qualifizierte Person einsetzen.
* Galvanische Trennung schützt nicht vor falschen Pegeln, falscher Verdrahtung oder Überlast; die Eingangsstufe für die tatsächlich gemessenen Werte auslegen.
* Den Adapter nie zum Single Point of Failure im Live-Spiel machen: zuerst außerhalb des Spielbetriebs testen, dann zurückbauen und nachweisen, dass die Originalverbindung funktioniert.

Das Originalsystem zuerst ohne Adapter dokumentieren und Fotos und Videos der Anzeigen sichern. Einzelaktionen aufzeichnen, jede mehrfach wiederholt: Start, Stop, Spielzeit 20:00, Änderung um eine Minute und eine Sekunde, Spielabschnitt, Heimtor +1, Gasttor +1, Heim- und Gaststrafe (zum Beispiel 2 Minuten), Strafe löschen, Hupe. Notieren, ob die Tafel selbst herunterzählt oder fortlaufend Zeittelegramme empfängt. Die Tastenliste der XP-280-Anleitung (T2 Sportart, T3 vorwärts/rückwärts, T4 Normalzeit, T5 Minuten, T6 Sekunden, T7 Hupe, T8/T12 Aufschlag, T9/T11 Auszeit, T10 Spielabschnitt, T13/T14 Ergebnis, T15 Start/Stop) beschreibt Bedienfunktionen, nicht das Busprotokoll.

Akzeptanzkriterien für jeden Adapter: Die Originalanlage funktioniert bei entferntem Adapter unverändert; der passive Adapter verändert keinen Pegel und keine Funktion; Mitlesen stört weder Uhr noch Strafanzeigen noch Hupe, auch im Dauerbetrieb; bei Ausfall oder Abziehen des Pi bleibt die Tafel funktionsfähig und das Originalkabel ist sofort wieder steckbar; aktive Steuerung wird erst nach gesonderter Risikoanalyse gebaut.

Hintergrund, der kein Schaltplan ist: Eine historische Forumsdiskussion zum ANNAX 280 XP erwähnt eine modifizierte serielle Stromschnittstelle und eine möglicherweise in der Tafel sitzende Steuerlogik. Das ist nur ein Hinweis. Originale ANNAX-Serviceunterlagen, die bestätigte Kontaktbelegung, Pegel, Frameformat und Richtung bleiben offen, soweit sie sich nicht aus [PROTOCOL.md](../PROTOCOL.md) und den Aufnahmen ergeben.
