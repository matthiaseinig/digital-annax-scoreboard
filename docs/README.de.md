[English](README.md) | Deutsch

# Dokumentationsübersicht

Beginne mit der [Projekt-README](../README.md), um zu erfahren, was die StadionUhr ist. Diese Seite listet jedes Dokument mit je einer Zeile auf. Die Anwenderdokumente sind zweisprachig: Englisch ist die Hauptversion (`X.md`) und jedes hat ein vollständiges deutsches Gegenstück (`X.de.md`), verlinkt in der Spalte "English" und über den Sprachumschalter in Zeile 1 jeder Datei. Die technischen Referenzdokumente (Protokoll, Spezifikation, Hardware, Entwurfsnotizen) gibt es nur auf Englisch. Die Screenshots werden von beiden Sprachen gemeinsam genutzt.

## Aufbauen und betreiben

| Dokument | English | Was es ist |
|---|---|---|
| [INSTALL.de.md](INSTALL.de.md) | [INSTALL.md](INSTALL.md) | Die eine vollständige Installationsanleitung: was zu kaufen ist, SD-Karte flashen, erster Start, Bootstrap, Kiosk, Boot-Splash, Admin, WLAN zu Hause und in der Halle, feste Adresse, Herunterfahren, Fehlersuche |
| [UPDATING.de.md](UPDATING.de.md) | [UPDATING.md](UPDATING.md) | Wie Updates ankommen (Release-Prüfung alle 6 Stunden, die Admin-Seite, `stadionuhr update`), Rollback und Wiederherstellung, die installierte Version ablesen, ein Release erstellen |
| [CONNECTING.de.md](CONNECTING.de.md) | [CONNECTING.md](CONNECTING.md) | Alles, womit sich die StadionUhr verbindet, mit Verdrahtungsplänen: ANNAX-XP- und XD-Leitungen, Anzeige, Audio, Daslight- und Shelly-Lichter, Bluetooth, Handys und die Trainerseite, hockey-online, Eisplan, API-Tokens |
| [SCREENS.de.md](SCREENS.de.md) | [SCREENS.md](SCREENS.md) | Bildschirm-für-Bildschirm-Anleitung der App mit jedem Screenshot, den Bedienelementen und typischen Abläufen |
| [build/BOM.de.md](build/BOM.de.md) | [build/BOM.md](build/BOM.md) | Selbst bauen, Teil 1: die Stückliste mit groben Preisen und der Summe, Schrauben, Einsätze, Filamentgewichte |
| [build/PRINTING.de.md](build/PRINTING.de.md) | [build/PRINTING.md](build/PRINTING.md) | Selbst bauen, Teil 2: die Druckplatten mit einem Rendering jeder Platte auf dem Bett, Einstellungen, Stützen |
| [build/ASSEMBLY.de.md](build/ASSEMBLY.de.md) | [build/ASSEMBLY.md](build/ASSEMBLY.md) | Selbst bauen, Teil 3: die 15 Montageschritte mit Teilen, Schrauben, Renderings und Fotos, und die Korrekturen für den ersten v9-Druck |
| [HARDWARE.md](HARDWARE.md) | nur Englisch | Gerätedaten, Teileliste, Verdrahtung (GPIO-Pins, UARTs) und das 3D-gedruckte Gehäuse: Teile, Druckeinstellungen, Zusammenbau, Prüfungen |
| [ARCHITECTURE.de.md](ARCHITECTURE.de.md) | [ARCHITECTURE.md](ARCHITECTURE.md) | Komponenten und Datenfluss mit Diagrammen, und die Verbindung zu hockey-online (Kopplung, welche Daten wann fließen, Journal, Wiederverbindung) |
| [PROTOCOL.md](PROTOCOL.md) | nur Englisch | Das serielle Protokoll der ANNAX XP 280 und XD 280: 9600 8N1 5-V-TTL-UART, Telegrammaufbau, Beispieldurchlauf, aufgezeichnete Frames |
| [SPEC.md](SPEC.md) | nur Englisch | Die vollständige Spezifikation: Spielregeln und Modi, Teams, Hupen, Eisdisco, Vorspiel, Rollen und Zugriff, Softwaremodule |
| [DESIGN-PANEL.md](DESIGN-PANEL.md) | nur Englisch | Entwurf des Touch-Panels: Seiten, Größen, Verhalten |

## Bedienen

| Dokument | English | Was es ist |
|---|---|---|
| [NOTFALL.de.md](NOTFALL.de.md) | [NOTFALL.md](NOTFALL.md) | Für den Verein: was zu tun ist, wenn das Touch-Display ausfällt (das Notfallblatt) |
| [guides/zeitnehmer.de.html](guides/zeitnehmer.de.html) | [guides/zeitnehmer.html](guides/zeitnehmer.html) | Handzettel für den Zeitnehmer (im Browser öffnen, druckt auf eine A4-Seite) |
| [guides/punktrichter.de.html](guides/punktrichter.de.html) | [guides/punktrichter.html](guides/punktrichter.html) | Handzettel für den Punktrichter (im Browser öffnen, druckt auf eine A4-Seite) |
| [SOUND.de.md](SOUND.de.md) | [SOUND.md](SOUND.md) | Offline-Soundboard: Bibliothek, Kacheln, Playlists, Ereignismusik, Bluetooth, Prüfungen auf dem Pi |
| [LIGHTS.de.md](LIGHTS.de.md) | [LIGHTS.md](LIGHTS.md) | Daslight-Showlichter und das Shelly-Hallenlicht: Einrichtung, Regeln, Protokoll, API |
| [SIGNAGE.de.md](SIGNAGE.de.md) | [SIGNAGE.md](SIGNAGE.md) | Koppeln mit den Hockey-Signage-Bildschirmen im Hallennetz und Umschalten nach Modus: die gesendeten Modusnamen, wann, erlaubte Adressen, Status |
| [EISPLAN-ANALYSE.md](EISPLAN-ANALYSE.md) | nur Englisch | Der Eisplan-Feed (Eisbelegung aus einem ICS-Kalender): Formatanalyse und Regeln |

## Einbinden und erweitern

| Dokument | English | Was es ist |
|---|---|---|
| [API.de.md](API.de.md) | [API.md](API.md) | Die HTTP-API für Skripte: Rollen, API-Tokens, jede Route, die hockey-online-Relay-Routen |
| [HO-RELAY-GAMEINFO.md](HO-RELAY-GAMEINFO.md) | nur Englisch | Vorschlag für das hockey-online-Relay-Protokoll tk.v3: Spielinfos (Teamnamen, Farben, Wappen, Spieler) zur Uhr und Uhrinfos zurück, mit Testvektoren in [ho-relay-gameinfo-vectors.json](ho-relay-gameinfo-vectors.json) |
| [REMOTE-WEBRTC.md](REMOTE-WEBRTC.md) | nur Englisch | Prototyp einer Fernsteuerung über einen WebRTC-Datenkanal (noch nicht eingebunden) |
| [SIGNAL-ASSISTANT.de.md](SIGNAL-ASSISTANT.de.md) | [SIGNAL-ASSISTANT.md](SIGNAL-ASSISTANT.md) | Der Signalassistent: andere Steuergeräte und unbekannte Tasten aufzeichnen, ZIP-Export |

## Testnotizen

| Dokument | English | Was es ist |
|---|---|---|
| [TEST-AM-PI.de.md](TEST-AM-PI.de.md) | [TEST-AM-PI.md](TEST-AM-PI.md) | Kurzanleitung für einen ersten Test mit dem Pi an der Anzeigetafel |
| [TESTPLAN.de.md](TESTPLAN.de.md) | [TESTPLAN.md](TESTPLAN.md) | Testplan für einen Termin in der Halle: alle Befehle dekodieren, erster Sendetest |
| [INSTALL-PI.md](INSTALL-PI.md) | nur Englisch | Eine Weiterleitung: die alte Raspberry-Pi-Installationsanleitung wurde in [INSTALL.de.md](INSTALL.de.md) zusammengeführt |

## Hardware-Entwurf (Deutsch)

| Dokument | Sprache | Was es ist |
|---|---|---|
| [../hardware/enclosure/README.de.md](../hardware/enclosure/README.de.md) | Deutsch, Englisch: [README.md](../hardware/enclosure/README.md) | Das aktuelle Gehäuse (v9, Runde 13): Teile und Plattendateien, neu erzeugen, Prüfungen. [HARDWARE.md](HARDWARE.md) ist die englische Zusammenfassung |
| [../hardware/enclosure/DESIGN-LOG.md](../hardware/enclosure/DESIGN-LOG.md) | Deutsch | Das Entwurfsprotokoll des Gehäuses, Runden 1 bis 13 mit jedem Maß und jeder Prüfung, als Verlauf aufbewahrt |

## Referenzmaterial

| Element | Was es ist |
|---|---|
| [annax/README.de.md](annax/README.de.md) | Referenz zur originalen ANNAX-Hardware (280XP, 280XD, Telenorma CAS-S3): Fotos, Tastenpläne, Steckerbelegung, Verdrahtung, Schaltpläne |
| [interface-board.de.md](interface-board.de.md) | Bauanleitung der Interface-Platine für den Pi: GPIO-Pins, Teile, Schaltplan, Test |
| [build/README.de.md](build/README.de.md) | Baugalerie: Fotos von Elektronik, 3D-Druck, Stahlballast, Gewindeeinsätzen, Buchsenkasten und Kabelführung (Deutsch, mit englischer Version `README.md`) |
| [../captures/](../captures/) | Aufgezeichnete Telegramme der echten Steuergeräte (deutsche Notizen), der Nachweis für [PROTOCOL.md](PROTOCOL.md) |
| [wiring.svg](wiring.svg) | Verdrahtungsübersicht von Pi, Schnittstellenplatine und den ANNAX-Buchsen |
| [connecting-wiring.svg](connecting-wiring.svg), [connecting-network.svg](connecting-network.svg) | Die Diagramme aus [CONNECTING.de.md](CONNECTING.de.md): die Pin-Verdrahtung und alles, was sich mit der StadionUhr verbindet |
| [photos/](photos/) | Fotos der ANNAX-Platine und der Steuergeräte |
| [screenshots/](screenshots/) | Die Screenshot-Galerie, die von der README und diesen Dokumenten verwendet wird (neu erzeugen mit `scripts/screenshots.mjs`) |
| [panel/](panel/) | Ältere Panel-Screenshots aus dem Panel-Entwurf (verschiedene Größen und Themes) |

## Die Dokumentation aktuell halten

Jeder Pull Request, der das Verhalten ändert, aktualisiert das betroffene Dokument in beiden Sprachen: `X.md` und `X.de.md` gemeinsam ändern und den Sprachumschalter in Zeile 1 beibehalten. Die Screenshots werden von einem Skript neu erzeugt, und ein Test prüft, dass jeder Link in den Markdown-Dateien und den Handzetteln auflösbar ist, dass jede `X.de.md` ihr englisches Gegenstück mit denselben Überschriften und einen Sprachumschalter hat und dass keine Gedankenstriche (lang oder halblang) vorkommen. Siehe [../CONTRIBUTING.md](../CONTRIBUTING.md).

`tests/test_docs_links.py` schlägt fehl, wenn ein relativer Link oder ein Bild in einer versionierten `.md`-Datei oder einem Handzettel nicht auflöst, wenn ein Link auf eine Überschrift diese Überschrift nicht findet oder wenn eine Datei in `docs/` im Dokumentationsindex fehlt:

```bash
PYTHONPATH=. python -m pytest -q -p no:cacheprovider tests/test_docs_links.py
```

## Screenshots

Die Galerie in `docs/screenshots/` wird erzeugt, nicht von Hand gezeichnet. Nach einer Änderung am Panel neu erzeugen:

```bash
NODE_PATH=$(npm root -g) PYTHON=.venv/bin/python node scripts/screenshots.mjs
```

Das Skript startet den Mock-Server auf einem freien Port mit einem leeren Datenordner, öffnet jede Seite mit Playwright in 1280 x 800 (die Trainer-Handyseite in 390 x 844), Gerätefaktor 1, und schreibt PNG-Dateien. Es erfasst die Spielbildschirme und die Admin-Seiten aus [SCREENS.de.md](SCREENS.de.md), einschließlich der API-Token-Seite und der Update-Seite (mit einem fiktiven neueren Release, das im Browser vorgetäuscht wird, weil der Mock-Server kein GitHub hat). Optionen: `--only start,spiel` für einzelne Seiten, `--out DIR` für einen anderen Ordner, `--url http://127.0.0.1:PORT`, um einen selbst gestarteten Server zu verwenden. Es beendet, was es startet, schreibt jede IP-Adresse auf einer Seite zu `192.168.1.50` um, verwendet die fiktiven Teams und das neutrale Standardlogo und schlägt fehl, wenn eine Datei größer als 400 KB ist. Sieh dir das Ergebnis an, bevor du es committest, und committe nur die geänderten Screenshots.

## Commits und Pull Requests

* Conventional-Commit-Nachrichten: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`.
* Ein Pull Request behandelt ein Thema. Gib an, welche Dokumente du aktualisiert hast.
