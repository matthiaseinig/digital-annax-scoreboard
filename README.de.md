[English](README.md) | Deutsch

# StadionUhr: digitale Steuerung für ANNAX-280XP/280XD-Eishockey-Anzeigetafeln

Die StadionUhr ist ein Raspberry Pi mit 10,1-Zoll-Touch-Display, der die alten ANNAX-Bediengeräte (das 280XP für Spielzeit und Spielstand, das 280XD für Strafzeiten) einer Eishockey-Anzeigetafel ersetzt.

<table>
  <tr>
    <td align="center" valign="bottom"><img src="docs/annax/images/annax-280xp-game-clock-control-panel-with-key-chart.jpg" alt="Das alte ANNAX-Bediengerät 280XP für die Spielzeit im Tragekoffer" height="300"><br><sub><b>Vorher:</b> ANNAX 280XP (Spielzeit, Spielstand, Hupe)</sub></td>
    <td align="center" valign="bottom"><img src="docs/annax/images/annax-280xd-strafzeit-penalty-time-control-panel.jpg" alt="Das alte ANNAX-Bediengerät 280XD für die Strafzeit im Tragekoffer" height="300"><br><sub><b>Vorher:</b> ANNAX 280XD (Strafzeiten)</sub></td>
    <td align="center" valign="bottom"><img src="docs/images/stadionuhr-v9-front-34.png" alt="Render der neuen StadionUhr: ein geneigtes Touch-Display auf einer beschwerten Fußplatte, schräg von vorn links gesehen" height="300"><br><sub><b>Jetzt:</b> die StadionUhr (Render des 3D-gedruckten Gehäuses)</sub></td>
  </tr>
</table>

<p align="center"><img src="docs/build/images/stadionuhr-running-angle.jpg" alt="Die fertige StadionUhr im Betrieb auf einem Tisch: das Touch-Display auf der Fußplatte mit Stütze, Spielzeit 0:04, eine Strafe mit 1:56 und der PAUSE-Knopf" width="720"><br><sub>Die fertige StadionUhr im Betrieb (Schutzfolie noch auf dem Glas). Mehr Fotos in der <a href="docs/build/README.de.md">Baugalerie</a>.</sub></p>

### Danke, Hotte!

Ohne Hotte gäbe es dieses Projekt nicht. 2009 hat er die alte ANNAX-Anzeigetafel aus Königsbrunn nach Türkheim geholt und für den ESV Türkheim im Sieben-Schwaben-Stadion aufgebaut. Seitdem läuft sie bei jedem Spiel der Celtics.

Als es darum ging, die Anlage zu verstehen, war Hotte entscheidend: Er hat die Schaltpläne und die alten Steuergeräte zur Verfügung gestellt und geduldig erklärt, wie alles aufgebaut ist und zusammenspielt. Ein großer Teil dessen, was in dieser Dokumentation steht, geht auf ihn zurück.

Danke, Hotte, du bist eine echte Keltenlegende! 🏒

## Im Einsatz

Die StadionUhr läuft im Sieben-Schwaben-Stadion in Türkheim beim ESV Türkheim. Besucher dürfen sie sich gerne ansehen und ausprobieren; meldet euch über die [GitHub Issues](https://github.com/matthiaseinig/digital-annax-scoreboard/issues) in diesem Repository.

## Was sie kann

Die StadionUhr ersetzt die beiden ANNAX-Steuergeräte einer Eishalle, das XP 280 (Spielzeit, Spielstand, Hupe) und das XD 280
(Strafzeiten), durch einen Raspberry Pi in einem 3D-gedruckten Gehäuse. Sie spricht dieselben Telegramme (5-V-TTL-UART, 9600 8N1) wie die
Originale, führt das ganze Spiel ohne Internet (Spielzeit, Drittel, Strafen, Auszeiten, Hupen), spielt die Hallenmusik,
schaltet Showlicht und Hallenlicht und kann das Zeitnehmer-Gerät der Online-Spielberichts-App
[hockey-online](https://hockeyonline.app) sein. Alles, was man zum Bauen und Betreiben braucht, steht in diesem Repository:
die Software, das ANNAX-Protokoll, die Verdrahtung, das druckbare Gehäuse und die Installationsanleitung.

![Das StadionUhr-Panel während eines Spiels](docs/screenshots/spiel.png)

*Das Bedienpanel während eines Spiels, mit zwei erfundenen Mannschaften.*

**Priorität 1: Die Anzeigetafel darf im Spielbetrieb nicht beschädigt oder gestört werden.** Die StadionUhr soll die
Original-Steuergeräte ersetzen, nicht neben ihnen laufen: Das Original-Steuergerät abziehen, bevor die StadionUhr sendet,
und nie zwei Sender an eine Leitung hängen. Lies [docs/HARDWARE.md](docs/HARDWARE.md), bevor du etwas an ein ANNAX-Kabel anschließt.

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder
> Telenorma (oder deren Rechtsnachfolgern). Die Marken gehören ihren Inhabern; die Namen benennen nur kompatible Hardware.

## Wo anfangen

* **Eine bauen:** die [Baugalerie](docs/build/README.de.md) (Fotos von Elektronik, Druck, Stahlballast und Kabelführung),
  die [Hardware-Anleitung](docs/HARDWARE.md) mit Stückliste, Verdrahtung und Druckteilen (Englisch, die ausführlichen
  Gehäuse-Notizen auf Deutsch in [hardware/enclosure/README.md](hardware/enclosure/README.md)) und die
  [Anleitung zur Interface-Platine](docs/interface-board.de.md).
* **Die Software installieren:** die [Installationsanleitung](docs/INSTALL.de.md) (Englisch: [docs/INSTALL.md](docs/INSTALL.md)).
* **Die alte Anzeigetafel verstehen:** die [ANNAX-Referenz](docs/annax/README.de.md) (Fotos, Tastenpläne, Steckerbelegung,
  Verdrahtung, Schaltpläne) und das [serielle Protokoll](docs/PROTOCOL.md) (Englisch).
* **Alles andere:** das [Dokumentationsverzeichnis](docs/README.de.md).
* **Bedienung und Notfall:** [docs/NOTFALL.de.md](docs/NOTFALL.de.md) und die [Anleitung für den Zeitnehmer](docs/guides/zeitnehmer.de.html).

## Funktionen

**Spielzeit und Strafen auf der ANNAX-Tafel**

* Voreinstellungen für Herren (DEB-Standard), Bayernliga, U20 bis U7 (die Jugendklassen), Freundschaftsspiele, Hobby und
  Training; alle Werte sind einstellbar, eigene Modi lassen sich speichern.
* Drei Drittel plus Verlängerung und Penaltyschießen, mit den Hupenregeln am Drittelende, Pausenzähler und 30-Sekunden-Auszeiten.
* Strafen hängen an der Spielzeit: Eine 2:00-Strafe, die bei 0:33 eingetragen wird, endet bei 2:33. Zwei Zeilen je Mannschaft,
  2+2 in einer Zeile, eine 2+10-Kettenregel, zwei 10-Minuten-Lampen je Mannschaft, Freigabe bei Powerplay-Tor mit manueller
  Übersteuerung, Powerplay-Anzeige.
* Zehntel und Hundertstel in der letzten Minute jedes Drittels: die Restzeit von 59:99 bis 0:00, auch wenn die Uhr vorwärts zählt (Schalter pro Spiel, Standard an). Die Tafel zeigt genau das, was die Steuergeräte zeigen würden.
* Vorspiel-Hub (Aufwärmzähler oder Uhrzeit auf der Tafel), Leerlaufuhr und ein Spiel-Autosave, der einen Stromausfall übersteht.

**Musik- und Eisdisco-Modi**

* Soundboard ohne Internet für das Hallenmischpult: Kacheln, Playlists, Ereignismusik für Tore, Strafen, Auszeiten und
  Drittelenden und eine MUSIK-STOPP-Taste, die immer gewinnt. Optional Bluetooth: Der Pi wird zum Lautsprecher, auf den ein
  Handy spielen kann.
* Eisdisco (Uhrzeit auf der Tafel, Musik, kein Spiel), Freier Lauf (öffentlicher Eislauf), Eiskunstlauf und Training.
* Der Ton läuft in einem eigenen Prozess, ein Tonproblem kann die Tafel also nie aufhalten.

**Licht**

* **Daslight**: Der Pi ist eine weitere Fernbedienung des Daslight-5-Laptops, für Torlicht und Einlaufeffekte.
* **Shelly**: ein lokales Relais für das Hallenlicht, vom Panel und automatisch bei Cues geschaltet.

**Trainer-Handy**

* Ein Handy, das über einen Trainer-QR-Code gekoppelt ist, bekommt eine kleine Seite: einen Trainingsmodus starten, Musik
  spielen, das Hallenlicht schalten. Das Spiel und die Einstellungen kann es nicht anfassen.

**Eisplan**

* Liest den Eisplan der Halle aus einem Kalender-Feed (ICS) und zeigt, was gerade und als Nächstes auf dem Eis ist, mit einem
  Modusvorschlag.

**Anbindung an hockey-online**

* Koppelt sich über einen Link-Code mit einem Spiel und ist das Zeitnehmer-Gerät: Es liest Mannschaften, Farben, Wappen und
  Aufstellungen aus hockey-online und meldet Spielzeit, Drittelanfänge und -enden, Tore, Strafen, Auszeiten und Torhüterwechsel. Siehe
  [docs/ARCHITECTURE.de.md](docs/ARCHITECTURE.de.md#verbindung-zu-hockey-online).

**Betrieb und Updates**

* Bildschirmtastatur (keine Tastatur oder Maus nötig), Handys und Laptops im Hallennetz können die Tafel ansehen, gekoppelte
  Handys können sie bedienen. Ein Notfallblatt macht jedes Handy zum Bediengerät, wenn das Display ausfällt.
* **Updates vom Panel**: Es prüft GitHub auf ein neues Release-Tag, ein Admin installiert es mit einem Fingertipp (abgelehnt,
  solange die Uhr läuft), und ein fehlgeschlagenes Update wird von selbst zurückgerollt.
* WLAN-Einrichtung am Panel, eine Admin-PIN, ein Vereinslogo für Bildschirmschoner und Boot-Splash.

## Screenshots

Alle Bilder wurden mit 1280 x 800 aufgenommen (die Trainer-Handy-Seite mit 390 x 844), vom Panel im Mock-Modus mit erfundenen Mannschaften (EV Nordstadt, EC Südhafen).

| | |
|---|---|
| ![Start](docs/screenshots/start.png) **Start**: Modus wählen | ![Vorspiel](docs/screenshots/pregame.png) **Vorspiel**: Hub mit Aufwärmzähler, Musik und Licht |
| ![Spiel](docs/screenshots/spiel.png) **Spiel**: Uhr, Spielstand, Strafen, Powerplay-Anzeige | ![Strafen](docs/screenshots/strafen.png) **Strafen**: zwei Zeilen plus 10-Minuten-Plätze je Mannschaft |
| ![Strafe bearbeiten](docs/screenshots/strafe-bearbeiten.png) **Strafe bearbeiten**: Zeit, Nummer, Halten, Freigeben | ![Modus](docs/screenshots/modus.png) **Modus**: Spieleinstellungen, Hupen, Mannschaften |
| ![Musik](docs/screenshots/musik.png) **Musik**: Player, Playlists, Lautstärke | ![Eisdisco](docs/screenshots/eisdisco.png) **Eisdisco**: Musik und Uhrzeit |
| ![Licht](docs/screenshots/licht.png) **Licht**: Hallenbild, Torlicht, Hallenlicht | ![Admin](docs/screenshots/admin.png) **Admin**: Einstellungen hinter der PIN |
| ![Trainer-Handy](docs/screenshots/trainer-handy.png) **Trainer-Handy**: nur Musik und Hallenlicht | ![Bildschirmschoner](docs/screenshots/bildschirmschoner.png) **Bildschirmschoner**: schont das Display |

Die Vollbild-Tafelansicht für einen zweiten Bildschirm:

![Tafelansicht](docs/screenshots/anzeige.png)

Weitere Bilder (Mannschaftsauswahl, neue Strafe, Systemseite) liegen in [docs/screenshots](docs/screenshots).

## So funktioniert es

```mermaid
flowchart LR
    Panel["Touch-Panel und<br/>Handys im LAN"] <--> Pi["Raspberry Pi 4<br/>StadionUhr-Server<br/>Uhr, Strafen, Hupen"]
    Pi -- "5-V-TTL-UART, 9600 8N1<br/>über die Interface-Platine" --> Board["ANNAX-Anzeigetafel<br/>Eingänge XP 280 und XD 280"]
    Pi -- "USB-Audio" --> Mixer["Hallenmischpult"]
    Pi -- "LAN" --> Lights["Daslight-Laptop<br/>und Shelly-Hallenlicht"]
    Pi -- "HTTPS, WebSocket" --> HO["hockey-online"]
    Pi -- "ICS-Feed" --> Eis["Eisplan-Kalender"]
```

Der Pi führt das Spiel selbst und sendet fertige Zeit-, Spielstand- und Strafenwerte als ASCII-Telegramme an die Tafel. Die
XP-Leitung trägt Spielzeit, Spielstand, Drittel und Hupe; die XD-Leitung die Strafenzeilen. Alles andere spricht mit dem Pi,
nie mit der Tafel. Das ganze Bild mit der hockey-online-Anbindung und einem Sequenzdiagramm eines Spiels steht in
[docs/ARCHITECTURE.de.md](docs/ARCHITECTURE.de.md).

## Hardware im Überblick

| Teil | Was |
|---|---|
| Rechner | Raspberry Pi 4 (4 GB), Raspberry Pi OS 64-bit (Trixie) |
| Display | Waveshare 10.1-DSI-TOUCH-A, auf 1280 x 800 quer gedreht |
| Verbindung zur Tafel | Interface-Platine (eine Zwei-Transistor-Stufe auf Lochraster, gebaut von Christian Fischbach, siehe [docs/interface-board.de.md](docs/interface-board.de.md)), XP-280-Leitung auf `/dev/serial0` (GPIO14), XD-280-Leitung auf `/dev/ttyAMA3` (UART3, GPIO4), 9600 8N1, nur Senden |
| Buchsen | Zwei Lumberg KFV 60 für die ANNAX-Stecker |
| Audio | UGREEN-USB-Audioadapter zum Hallenmischpult |
| Strom | Offizielles USB-C-Netzteil, 5 V 3 A |
| Gehäuse | 3D-gedruckt in PLA (Bambu A1), mit Stahl-Flachstäben beschwert, neigbar von 40 bis 65 Grad; etwa 3,2 kg |

![Verdrahtungsübersicht](docs/wiring.svg)

| | |
|---|---|
| ![Rückansicht](hardware/enclosure/renders/v9/rear_left_lid.png) Rückansicht mit Schienen, Strebe, Buchsenkapsel und Kabeln | ![Explosionsansicht](hardware/enclosure/renders/v9/exploded.png) Explosionsansicht |

Fotos der echten Teile und der ersten Drucke stehen in der [Baugalerie](docs/build/README.de.md). Die Stückliste, die
Verdrahtung, die Druckteile, die Druckeinstellungen und die Montageschritte stehen in [docs/HARDWARE.md](docs/HARDWARE.md)
(Englisch; die ausführlichen deutschen Gehäuse-Notizen in [hardware/enclosure/README.md](hardware/enclosure/README.md)).
Das serielle Protokoll steht in [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Selbst bauen

Die vollständige Bauanleitung mit vielen Bildern gibt es auf Deutsch und Englisch:

| Schritt | Anleitung |
|---|---|
| Was zu kaufen ist und was es kostet (etwa 200 EUR ohne Display) | [Stückliste](docs/build/BOM.de.md) |
| Welche Platten gedruckt werden, mit einem Rendering jeder Platte auf dem Bett, und die Einstellungen | [Drucken](docs/build/PRINTING.de.md) |
| Schritt für Schritt, mit den Schrauben je Schritt, Renderings und den Fotos des Eigners | [Zusammenbau](docs/build/ASSEMBLY.de.md) |
| Fotos der echten Teile und Drucke | [Baugalerie](docs/build/README.de.md) |

English: [Bill of materials](docs/build/BOM.md), [Printing](docs/build/PRINTING.md), [Assembly](docs/build/ASSEMBLY.md).

## Schnellinstallation

Auf einem Raspberry Pi 4 mit Raspberry Pi OS (64-bit, Trixie) und eingeschaltetem Display wie in der Anleitung beschrieben,
als normaler Benutzer (nicht mit `sudo`):

```bash
curl -fsSL https://raw.githubusercontent.com/matthiaseinig/digital-annax-scoreboard/main/deploy/bootstrap.sh | bash
sudo reboot
```

Das klont das Repository nach `~/StadionUhr`, installiert die Pakete und den Dienst `stadionuhr` und gibt die Adresse des
Panels aus (`http://<pi-adresse>:8080`). Für einen Touchscreen, der direkt ins Panel bootet, `./deploy/kiosk.sh` ausführen
und neu starten. Die ganze Anleitung, vom Raspberry Pi Imager bis zu Boot-Splash, WLAN, Licht und Updates, ist
**[docs/INSTALL.de.md](docs/INSTALL.de.md)**.

**Ohne Hardware** (Mac, PC, Linux), zum Ausprobieren oder Entwickeln:

```bash
git clone https://github.com/matthiaseinig/digital-annax-scoreboard.git
cd digital-annax-scoreboard
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
stadionuhr serve --mock
```

`http://localhost:8080/panel` öffnen. Im Mock-Modus laufen die Telegramme im Kreis und nichts wird irgendwohin gesendet. Die
interaktive API-Dokumentation läuft unter `http://localhost:8080/docs` (sie braucht eine Admin-Sitzung: erst den Admin-Bereich
im Panel entsperren).

## Dokumentation

Das ganze Verzeichnis mit der Sprache jedes Dokuments ist [docs/README.de.md](docs/README.de.md).

| Dokument | Was |
|---|---|
| [docs/INSTALL.de.md](docs/INSTALL.de.md) | Installationsanleitung von der leeren SD-Karte bis zur laufenden Tafel |
| [docs/HARDWARE.md](docs/HARDWARE.md) (Englisch) | Gerätedaten, Stückliste, Verdrahtung und das 3D-gedruckte Gehäuse |
| [docs/build/README.de.md](docs/build/README.de.md) | Baugalerie: Fotos von Elektronik, 3D-Druck, Stahlballast, Einsätzen, Buchsenkasten und Kabelführung |
| [docs/annax/README.de.md](docs/annax/README.de.md) | Referenz zur originalen ANNAX-280XP/280XD- und Telenorma-Hardware: Fotos, Tastenpläne, Steckerbelegung, Verdrahtung, Schaltpläne |
| [docs/interface-board.de.md](docs/interface-board.de.md) | Bauanleitung der Interface-Platine zwischen Pi und ANNAX-Leitungen |
| [docs/ARCHITECTURE.de.md](docs/ARCHITECTURE.de.md) | Komponenten, Datenfluss und die Anbindung an hockey-online |
| [docs/PROTOCOL.md](docs/PROTOCOL.md) (Englisch) | Das serielle Protokoll der ANNAX XP 280 / XD 280 |
| [docs/SPEC.md](docs/SPEC.md) (Englisch) | Spielregeln, Modi und die vollständige Spezifikation |
| [docs/DESIGN-PANEL.md](docs/DESIGN-PANEL.md) (Englisch) | Entwurf des Touch-Panels |
| [docs/LIGHTS.de.md](docs/LIGHTS.de.md) | Daslight und Shelly |
| [docs/SOUND.de.md](docs/SOUND.de.md) | Soundboard |
| [docs/API.de.md](docs/API.de.md) | HTTP-API für Skripte |
| [CONTRIBUTING.md](CONTRIBUTING.md) (Englisch) | Tests, Dokumentationsregel, Screenshots |

## Stand

Das Protokoll ist entschlüsselt, und das Senden wurde an einer echten Tafel auf beiden Leitungen geprüft (2026-11-21). Einige
offene Punkte bleiben (der genaue elektrische Pegel auf der ANNAX-Leitung, die KFV-Pinnummerierung, die Tonprüfungen an
echter Hardware); sie stehen in [docs/HARDWARE.md](docs/HARDWARE.md#open-points) und [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Projektaufbau

```
stadionuhr/      Python-Paket: Protokoll, Zustand, Engine, Transport, Server, Ton, Licht, hockey-online-Anbindung, Updater
stadionuhr/web/  Bedienpanel (/panel), Tafelansicht, Trainerseite
deploy/          Installation, Kiosk, Splash, Update, systemd-Units
docs/            Dokumentation, Screenshots, Verdrahtung
hardware/        Gehäusemodell (OpenSCAD und build123d), STL-Dateien, Renders, Zeichnungen
captures/        aufgezeichnete Telegramme der echten Steuergeräte
scripts/         Screenshot-Generator
tests/           Testsuite
```

## Mitwirkende

* **Christian Fischbach** ([fishbach](https://github.com/fishbach)): hat die Interface-Platine entworfen und gebaut, die
  ANNAX-Elektronik vermessen und analysiert, das Protokoll entschlüsselt und von Anfang an bei der Elektronik beraten.
* **Hotte**: hat 2009 die ANNAX-Anzeigetafel zum ESV Türkheim geholt, die Schaltpläne und die alten Steuergeräte zur
  Verfügung gestellt und erklärt, wie das System funktioniert (siehe [Danke, Hotte!](#danke-hotte) oben).
* **[matthiaseinig](https://github.com/matthiaseinig)**: Autor von Software, Gehäuse und Dokumentation.

## Verwandt

Arbeitet mit [hockey-online](https://hockeyonline.app) zusammen, der Online-Spielberichts-App: Die StadionUhr verbindet sich als deren Zeitnehmer-Gerät.

## Lizenzen Dritter

Die Schriften in `stadionuhr/web/panel/fonts/` (Archivo, Big Shoulders Display) stehen unter der SIL Open Font License 1.1; die Lizenztexte liegen neben den Dateien (`OFL-*.txt`). Python-Abhängigkeiten behalten ihre eigenen Lizenzen (siehe deren Pakete). Der Name ANNAX gehört seinem Inhaber; dieses Projekt ist unabhängig und nicht mit dem Hersteller verbunden.

## Lizenz

MIT, siehe [LICENSE](LICENSE).
