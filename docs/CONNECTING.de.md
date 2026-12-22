[English](CONNECTING.md) | Deutsch

# Alles anschließen: Anzeigetafel, Display, Licht, Lautsprecher, Handys, hockey-online, Eisplan

Eine Seite für alles, womit sich die StadionUhr verbindet. Zuerst die Software installieren ([INSTALL.de.md](INSTALL.de.md)). Alle
Adressen, Namen und Schlüssel unten sind Platzhalter: `192.168.1.50`, `<hostname>`, `<token>` und die Feed-Adresse durch die eigenen
ersetzen. Wo etwas nicht an echter Hardware getestet wurde, steht **nicht an Hardware verifiziert**.

![Alles, was sich mit der StadionUhr verbindet](connecting-network.svg)

Inhalt:
[1. Die ANNAX-Tafelleitungen (XP und XD)](#1-die-annax-tafelleitungen-xp-und-xd) |
[Wirres Zeug auf der Tafel oder eine unerwartete Hupe](#wirres-zeug-auf-der-tafel-oder-eine-unerwartete-hupe) |
[2. Das Display](#2-das-display) |
[3. Audioausgang zum Hallenmischpult](#3-audioausgang-zum-hallenmischpult) |
[4. Showlicht (Daslight) und Hallenlicht (Shelly)](#4-showlicht-daslight-und-hallenlicht-shelly) |
[5. Bluetooth: der Pi als Lautsprecher](#5-bluetooth-der-pi-als-lautsprecher) |
[6. Handys: Bediener, Trainerseite, Notfall-Blatt](#6-handys-bediener-trainerseite-notfall-blatt) |
[7. hockey-online](#7-hockey-online) |
[8. Eisplan (Eiszeiten)](#8-eisplan-eiszeiten) |
[9. Skripte und die API](#9-skripte-und-die-api)

## 1. Die ANNAX-Tafelleitungen (XP und XD)

Die ANNAX-Anzeigetafel wird über zwei serielle Leitungen angesteuert, 9600 Baud 8N1, ein 5-V-TTL-UART (gemessen von Christian Fischbach (fishbach)). Die Transistorstufe der Interface-Platine treibt die 5-V-TTL-Leitung aus dem 3,3-V-TX des Pi:

| Leitung | Überträgt | Pi-Pin (physischer Pin der Stiftleiste) | Gerät in der Software |
|---|---|---|---|
| **XP** (XP 280) | Uhr, Spielstand, Drittel, Hupe | Pin 8, GPIO14 (TX) | `/dev/serial0` |
| **XD** (XD 280) | Strafen | Pin 7, GPIO4 (UART3 TX) | `/dev/ttyAMA3` |

Die Pins stammen aus [HARDWARE.md](HARDWARE.md#wiring); das Signal selbst ist in [PROTOCOL.md](PROTOCOL.md) beschrieben. Der Pi
treibt nie direkt eine ANNAX-Leitung: Zwischen den 3,3-V-Pins und den beiden Tafelbuchsen, die die ANNAX-Stecker aufnehmen, sitzt eine
Interface-Platine (eine Zwei-Transistor-Stufe auf Lochraster, ein Transistor je Leitung).

![Verdrahtung: Pi-Stiftleiste, Interface-Platine, ANNAX-Buchsen](connecting-wiring.svg)

| Stiftleisten-Pin | Signal | Geht zu |
|---|---|---|
| 2 und 4 | 5 V | 5 V für das Display und für die Kommunikation (Interface-Platine); die beiden Pins sind auf der Platine gebrückt |
| 6 | GND | Masse für das Display |
| 9 | GND | Masse für die Kommunikation (Interface-Platine) |
| 8 | GPIO14 (TX) | Transistorstufe der XP-Leitung |
| 7 | GPIO4 (UART3 TX) | Transistorstufe der XD-Leitung |

Die Kommunikation hat bewusst einen eigenen Massepin (9), getrennt von der Display-Masse (6): Stromschwankungen des Displays sollen die Schnittstellenelektronik nicht stören. Beim +5 V war das nicht einfach zu trennen, deshalb sind die Pins 2 und 4 auf der Platine gebrückt. Entwurf von Christian Fischbach (fishbach).

**Nur Senden.** Im Spielbetrieb empfängt der Pi nie. Die Interface-Platine ist eine reine Sendestufe aus Transistoren, daher wird kein
GPIO für die Richtungssteuerung gebraucht. Das bedeutet auch: Der Signal-Assistent und die Telegramm-Aufzeichnung funktionieren mit
dieser Platine nicht; für die Aufzeichnung braucht es einen separaten Empfänger (siehe [SIGNAL-ASSISTANT.md](SIGNAL-ASSISTANT.md)).

**Softwareseite.** `deploy/install.sh` setzt `enable_uart=1` (XP auf dem Mini-UART, `/dev/serial0`) und `dtoverlay=uart3` (XD auf
`/dev/ttyAMA3`) in `/boot/firmware/config.txt` und braucht einen Neustart. Prüfen mit `ls -l /dev/serial0 /dev/ttyAMA3`. Der Dienst
wird als `stadionuhr serve --port /dev/serial0 --xd-port /dev/ttyAMA3` gestartet.

**Variante: ein USB-TTL-Seriell-Adapter (5-V-Pegel) an der XD-Leitung** (empfohlen, wenn UART3 nicht genutzt werden kann; galvanisch getrennt ist
besser, und an der Pi-Stiftleiste ist keine Verdrahtung nötig). Den festen Namen des Adapters in
`/etc/systemd/system/stadionuhr.service` verwenden:

```
ExecStart=... serve --port /dev/serial0 --xd-port /dev/serial/by-id/usb-<adapter> --no-log
```

danach `sudo systemctl daemon-reload && sudo systemctl restart stadionuhr`. Fehlt der XD-Port, warnt der Dienst nur.

**Sicher anschließen.**

1. Den Pi ausschalten. Den **originalen Controller** (XP 280, und XD 280, falls genutzt) abziehen: Zwei Sender dürfen nie
   gleichzeitig auf einer Leitung aktiv sein. **Nie einen Pi-GPIO direkt an eine ANNAX-Leitung anschließen.**
2. Die ANNAX-Kabel in die Buchsen mit der Gravur XP und XD stecken.
3. Einschalten. Der Dienst sendet ab jedem Start. Der Schalter **An die Tafel senden** (Admin > System) schaltet das Senden bis zum
   nächsten Start aus.
4. Ein Spiel starten: Die Tafel zeigt Uhr, Spielstand und Strafen. Die Hupe testen. Kommt nichts an, DP (Buchsenpin 4) und DN (Buchsenpin 5) jeder Leitung
   prüfen, ob der originale Controller abgezogen ist, und `journalctl -u stadionuhr -f`.

Die KFV-Pinbelegung ist ein
offener Punkt, der in [HARDWARE.md](HARDWARE.md#open-points) aufgelistet ist. Senden wurde auf beiden Leitungen an einer echten
Tafel verifiziert; die Pinbelegung der Stecker wird auf dieser Seite nicht behandelt. Ein erster Test mit einer zweiten Person:
[TEST-AM-PI.de.md](TEST-AM-PI.de.md). Zurück zum originalen Controller: den Pi ausschalten, die StadionUhr abziehen, den Controller
wieder einstecken.

### Wirres Zeug auf der Tafel oder eine unerwartete Hupe

Zufällige Segmente auf der Tafel oder eine Hupe, die niemand gedrückt hat, heißen: die Tafel liest Rauschen oder falsche Bits.
Zuerst verdächtig ist die Verdrahtung, zuletzt die Software (der Encoder sendet dieselben Bytes wie das Referenzskript). Die Schritte
der Reihe nach abarbeiten und beim ersten stoppen, der hilft. Nie zwei Sender auf einer Leitung: erst die Original-Steuerung abstecken.

1. **Pi-Prüfungen** (SSH oder ein Terminal am Pi):
   - `ls -l /dev/serial0` zeigt auf den UART der XP-Leitung (`ttyS0` oder `ttyAMA0`). Für XD: `ls -l /dev/ttyAMA3`.
   - `cat /proc/cmdline` darf kein `console=serial0,115200` und kein `console=ttyS0,...` enthalten: eine serielle Konsole
     würde Boot-Text auf die XP-Leitung schreiben. Entfernen mit `sudo raspi-config` (Interface Options, Serial Port: Login-Shell **Nein**).
   - `systemctl status serial-getty@ttyS0.service` muss inaktiv oder deaktiviert sein
     (`sudo systemctl disable --now serial-getty@ttyS0.service`).
   - `pinctrl get 4,14` muss genau das zeigen (mit `dtoverlay=uart3`):
     ```
      4: a4    pn | hi // GPIO4 = TXD3
     14: a5    pn | hi // GPIO14 = TXD1
     ```
     `hi` ist der richtige Ruhepegel eines UART-Ausgangs (die Leitung ruht auf high). `ip` oder `no` statt `a4` / `a5` heißt: der
     Pin ist kein UART-Ausgang.
   - `stty -F /dev/serial0` muss `speed 9600 baud`, `cs8`, `-parenb`, `-cstopb` zeigen (9600 8N1). Dasselbe für `/dev/ttyAMA3`.
2. **Leitungstest.** Er sendet feste Telegramme und sonst nichts, was die Tafel zeigt, hängt also nur vom Draht ab.
   - Im Panel: **Mehr > Admin (PIN) > System > Leitungstest**. XP, XD oder beide wählen und **Test starten** drücken. Das normale
     Senden pausiert währenddessen und läuft nach **Stopp**, beim Verlassen der Seite, nach 5 Minuten oder nach einem Neustart
     weiter. Er startet nicht, solange ein Spiel auf der Tafel steht oder die Uhr läuft, und sendet nie die Hupe.
   - In der Shell, ohne die App: `sudo systemctl stop stadionuhr`, dann `python3 tools/line_test.py` (`--xp-only`,
     `--xd-only`; Strg+C beendet), danach `sudo systemctl start stadionuhr`. Das Skript startet nicht, solange der Dienst läuft.
   - **Nur XP:** die Tafel zeigt den Spielstand **12 : 10** und Drittel **1**, ruhig (Telegramm
     `62 3f 31 32 3f 31 30 31 3f 3f 20 03` alle 2 s). Dieselben Bytes, die der Encoder der App für 12 : 10, Drittel 1 erzeugt.
   - **Nur XD:** alle 2 s ein echtes Strafzeit-Paar aus dem Encoder der App: `67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03` (Heim, Zeile 1 = 2,
     eine 2-Minuten-Strafe) und `68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03` (Gast dunkel), 14 ms auseinander. Die XD-Tafel zeigt **eine Strafzeile
     Heim mit einer 2** (zwei Minuten), ruhig, ohne Herunterzählen; die Gastseite ist dunkel. Eine Spielernummer gibt es auf der Leitung
     nicht, es erscheint also keine 12. (`tools/line_test.py --reference` sendet stattdessen die Original-XD-Bytes des
     Referenzskripts, `62 3f 3f 41 ...`: kein gültiges Telegramm, das Bild ist unbekannt; nur zum Vergleich.)
   - **Beide:** erst XP, 1 s später das XD-Paar. Stimmt XP allein und beide nicht, das XD-Kabel prüfen.
   - Wirres Zeug, Flackern oder eine Hupe während des Tests: das Problem liegt auf der Leitung, weiter mit Schritt 3. Ein ruhiges,
     richtiges Bild heißt: die Verdrahtung ist in Ordnung, die Ursache liegt woanders (ein anderer Sender auf der Leitung, die
     Original-Steuerung noch angesteckt).
3. **Sicherung und Stecker.** Prüfen, dass die Sicherung der Tafel nicht ausgeschaltet ist. Dann den 2-poligen Dupont-Stecker an der
   Interface-Platine (J3 für XP, J4 für XD) um 180 Grad drehen und den Leitungstest wiederholen. **DN ist der Pfosten näher an J1**,
   DP der weiter entfernte ([interface-board.de.md](interface-board.de.md)). Ein vertauschtes Paar gibt wirres Zeug oder eine Hupe.
4. **Pin-Nummern an der Buchse.** An der Buchse der Tafel ist die Leitung **Pin 4 = DP** und **Pin 5 = DN**. Ein Kabel auf den falschen
   Pins oder mit vertauschten Enden gibt dieselben Symptome. Den Pin mit +24 V nicht berühren.
5. **Multimeter.** Bei eingeschaltetem Pi und ohne laufendes Telegramm (Dienst gestoppt, Leitungstest aus) liegt die Spannung von DP zu
   DN im Ruhezustand bei etwa **+5 V**. Um 0 V oder ein negativer Wert heißt: vertauschtes Paar, fehlende 5 V oder ein gebrochener Draht.
   Während des Leitungstests fällt die Spannung kurz in Bursts ab.

Nach Schritt 5 immer noch falsch: ein Foto der Tafel, `journalctl -u stadionuhr -n 50` und das Ergebnis des Leitungstests an die
Projektbetreuer schicken (GitHub Issues).

## 2. Das Display

Das Waveshare 10.1-DSI-TOUCH-A wird mit seinem **DSI-Flachbandkabel** an den DSI-Anschluss des Pi gesteckt (der Pi 4 hat einen,
DSI1). Sein Stromkabel geht an die **Interface-Platine**, die die 5 V durchreicht; es wird nicht auf die Stiftleiste des Pi gesteckt. Die 5 V des Displays kommen von den Pins 2 und 4, seine Masse von Pin 6, über die Platine. Das Panel ist ein Hochformat-Display (800 x 1280), daher dreht die Software es:

1. `/boot/firmware/config.txt`, Abschnitt `[all]`: `dtoverlay=vc4-kms-v3d` und
   `dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a`, danach neu starten ([INSTALL.de.md](INSTALL.de.md#4-display-einstellungen-configtxt)).
2. Einmal `./deploy/kiosk.sh` ausführen und neu starten: Das Panel öffnet beim Start im Vollbild, und die Touch-Eingabe folgt der
   Drehung.
3. Admin > System > Karte Logo > **Bildschirm drehen** > 90 oder 270 Grad.

Ein **zweiter Bildschirm** (ein HDMI-Monitor oder Fernseher als große Anzeigetafel) zeigt dieselbe Tafel: Am Panel **Mehr > Anzeige**
öffnen, oder `http://<hostname>.local:8080/panel#board` in einem Browser auf diesem Bildschirm öffnen und **Vollbild** antippen. Ein
Browser, der nicht gekoppelt ist, sieht nur die Live-Tafel, und genau das ist für einen Zuschauerbildschirm richtig.

## 3. Audioausgang zum Hallenmischpult

Die Musik und die Hupentöne spielen vom Pi über den **USB-Audioadapter** (3,5-mm-Klinke, dann ein Kabel 3,5 mm auf Cinch zum
Mischpult). Das Panel wählt den Adapter als Ausgabegerät (Admin > Sounds > **Ausgabe**); der Dienst braucht `mpv` und eine laufende
PipeWire-Sitzung (der Installer aktiviert dafür Lingering). Prüfen mit Admin > Sounds, dem Testton, oder `POST
/api/sound/test_tone`. Details: [SOUND.de.md](SOUND.de.md). Nicht an Hardware verifiziert: Der Sound-Prozess auf einem echten Pi
ist in diesem Dokument unter den auf dem Pi noch zu prüfenden Punkten aufgelistet.

## 4. Showlicht (Daslight) und Hallenlicht (Shelly)

Beides ist optional und setzt voraus, dass der Pi im selben Netzwerk wie das Licht ist. Mehr Details, die Regeln und das Protokoll:
[LIGHTS.de.md](LIGHTS.de.md).

**Daslight (Showlicht).** Der Pi ist eine weitere Fernbedienung für den Daslight-5-Laptop, wie die Handy-App. Der Laptop bleibt.

1. Den Pi und den Daslight-Laptop im selben Subnetz betreiben (Daslight öffnet seinen Fernsteuer-Port nur auf der eigenen Adresse).
   Dem Laptop eine DHCP-Reservierung geben, zum Beispiel `192.168.1.20`.
2. Admin > **Licht** > **Daslight-PC**: **Suchen** antippen, den Laptop wählen (oder seine IP-Adresse eintippen) und **Speichern**.
3. Unter **Zuordnung** die Touch-Tasten der eigenen Show den Rollen Torjubel (**Torjubel**), **Tor Links**, **Tor Rechts**,
   **Mitte** und **Strafbank Heim** zuweisen und pro Rolle **Test** nutzen. Die Einlauf-Cues unter **Einlauf-Tasten** ergänzen.
4. **Licht-Automatik** für jedes Spiel auf der Licht-Seite einschalten (sie ist pro Spiel auf Opt-in).

![Daslight-Einrichtung in Admin > Licht](screenshots/admin-licht.png)

**Shelly (Hallenlicht).** Ein Shelly-Relais hinter dem Wandschalter in der Sprecherkabine lässt das Panel das Hallenlicht schalten
(bei den Einlauf- und Tor-Cues). Es ist nur lokales HTTP, keine Cloud, kein Konto.

1. Den Shelly hinter dem Wandschalter verdrahten (für die Netzspannung eine Elektrofachkraft). Der Wandschalter funktioniert weiter.
2. Den Shelly ins WLAN der Halle einbinden und ihm eine feste Adresse geben (eine DHCP-Reservierung oder eine statische IP im Shelly).
3. Admin > Licht > **Hallenlicht (Shelly)**: die IP-Adresse eintragen (zum Beispiel `192.168.1.60`), die Generation (Shelly 1 oder 1PM
   ist Gen 1; Plus, Pro und neuer ist Gen 2 und höher), den Kanal (0 bei einem Einkanal-Relais) und das Passwort, falls der Shelly
   eines hat. Speichern, dann **Testen**.
4. Den Webhook einrichten, damit ein Druck auf den Wandschalter sofort im Panel erscheint: In derselben Karte die Webhook-Adresse
   erzeugen (wird einmal angezeigt, `http://192.168.1.50:8080/api/light/hall/hook/<secret>`) und sie im Shelly als Aktion (Gen 1)
   oder Webhook (Gen 2 und höher) eintragen. Siehe [LIGHTS.de.md](LIGHTS.de.md#webhook-vom-shelly). Der Pi selbst sollte eine feste Adresse behalten
   ([INSTALL.de.md](INSTALL.de.md#9-wlan-zu-hause-und-in-der-halle)), denn der Shelly ruft ihn über die Adresse auf.

Nicht an Hardware verifiziert: Das Daslight-Protokoll und die Shelly-Aufrufe wurden gegen einen Simulator und die dokumentierten
Schnittstellen entwickelt; beim ersten Mal in der Halle dem Hallentest in [LIGHTS.de.md](LIGHTS.de.md#hallentest-erstes-mal-in-der-halle) folgen.

## 5. Bluetooth: der Pi als Lautsprecher

Der Pi kann ein **Bluetooth-Lautsprecher** sein (A2DP-Sink, sichtbar als **Stadion**): Ein Handy verbindet sich, und seine Musik
läuft über denselben Ausgang in die Halle, mit den Spielregeln (stumm, solange die Uhr läuft, leiser unter Hupen, still bei MUSIK
STOPP). Nicht an Hardware verifiziert: Die Tests verwenden einen strikten Fake von BlueZ.

1. Einmal auf dem Pi: `cd ~/StadionUhr && ./deploy/bluetooth.sh`. Es installiert BlueZ, das PipeWire-Bluetooth-Plugin und
   `python3-dbus-next`, setzt den Namen `Stadion` und fügt den Dienstbenutzer zur Gruppe `bluetooth` hinzu. Nach einem Update erneut
   ausführen. `--remove` nimmt die Audioregel wieder heraus.
2. **Nur am Panel** koppeln: Musik > **Bluetooth / Handy** > **Neues Handy koppeln**. Der Pi ist 2 Minuten sichtbar. Am Handy
   "Stadion" wählen; die sechs Ziffern, die das Panel zeigt, mit dem Handy vergleichen, am Panel **Annehmen** und am Handy "Koppeln"
   antippen.
3. Später verbindet sich das Handy von selbst wieder, oder vom Panel aus mit **Verbinden**. Immer nur ein Handy. **Trennen** und
   **Entfernen** (löscht die Kopplung) sind in derselben Box.
4. Musik am Handy abspielen. Zurück, Wiedergabe/Pause und Vor funktionieren vom Panel aus, wenn das Handy AVRCP anbietet; Titel und
   Interpret werden angezeigt.

Ein Bluetooth-Lautsprecher als **Ausgabe** (der Pi spielt per Bluetooth auf einen Lautsprecher) ist nicht Teil des Panels: den
USB-Audioadapter und das Kabel nutzen ([Abschnitt 3](#3-audioausgang-zum-hallenmischpult)), oder ein Mischpult oder einen Verstärker
mit eigenem Bluetooth-Eingang. Details und Fehlersuche: [SOUND.de.md](SOUND.de.md#bluetooth-optional).

## 6. Handys: Bediener, Trainerseite, Notfall-Blatt

Jeder im Hallennetzwerk kann `http://<hostname>.local:8080` (oder die IP-Adresse) öffnen und sieht die **Live-Tafel**. Zum Bedienen
ist eine Kopplung nötig, die immer am Panel gestartet wird:

* **Bediener-Handy oder -Tablet** (Zeitnehmer, Musik): Admin (PIN) > **Fernbedienung** zeigt einen QR-Code. Mit der Handykamera
  scannen; das Gerät darf dann das Spiel bedienen. Jeder Code funktioniert nur einmal. Die Liste **Gekoppelte Geräte** zeigt die
  gekoppelten Geräte, **Alle trennen** entfernt sie alle. Ein Laptop unter einer anderen Adresse (zum Beispiel nach einer Änderung der
  festen Adresse) wird neu gekoppelt.

  ![Handys koppeln in Admin > Fernbedienung](screenshots/admin-fernbedienung.png)

* **Trainer-Handy:** Am Panel (oder an einem Bediener-Handy) **Trainer-Handy koppeln** nutzen: ein QR-Code, einmal und 10 Minuten
  gültig, braucht keine PIN. Das Handy öffnet die Trainerseite: Sie startet von einer unberührten Tafel aus nur **Training**,
  **Freier Lauf** und **Eiskunstlauf**, steuert die Musik (Playlists, Lautstärke, eigene Playlists) und das Hallenlicht, sonst
  nichts. Ein laufendes Spiel sperrt sie. Die Seite lässt sich als Startbildschirm-App installieren und bleibt gekoppelt. Die
  Trainerseite ist in [SCREENS.de.md](SCREENS.de.md#trainer-handy) gezeigt.
* **Eismeister-Seite** (`#eismeister`, Mehr > **Eismeister**): die Handy-Seite für Musik, Freien Lauf, Eisdisco, Hupe und Licht, für
  gekoppelte Handys. Admin > Fernbedienung bietet außerdem einen festen **Eismeister-Link** (ein Lesezeichen) für den Computer des
  Eismeisters; wer ihn kennt, kann die Anlage bedienen, also nicht weitergeben.
* **Notfall-Blatt:** Admin > **Notfall-Zugang** > **Notfall-Blatt erzeugen**. Fällt das Touch-Panel einmal aus, macht das
  ausgedruckte Blatt (ein QR-Code, optional mit dem WLAN-QR-Code) jedes Handy, Tablet oder jeden Laptop im Hallen-WLAN zum Bediener.
  Im Zeitnehmerhäuschen aufbewahren. Siehe [NOTFALL.de.md](NOTFALL.de.md).

Gekoppelte Geräte werden in Admin > Fernbedienung widerrufen. `.local`-Namen werden auf manchen Android-Geräten nicht aufgelöst: Dann
die auf dem Blatt gedruckte IP-Adresse nutzen und dem Pi eine feste Adresse geben.

## 7. hockey-online

[hockey-online](https://hockeyonline.app) ist eine eigenständige Online-App für die Spielführung. Die StadionUhr funktioniert auch
ohne sie. Wenn beide genutzt werden, sind sie auf zwei Arten verbunden, beide vom Zeitnehmer am Panel gestartet:

1. **Lesekanal.** Die StadionUhr liest das Spiel über die öffentlichen Routen von hockey-online mit einfachen HTTPS-GET-Anfragen:
   Mannschaften, Farben, Wappen, Aufstellungen und die Live-Ereignisse. Über diesen Kanal wird nie etwas geschrieben. Auf der Seite
   vor dem Spiel den Button **HockeyOnline** antippen, den Link der Live-Seite des Spiels oder die Spiel-ID eingeben (das Blatt
   **Spiel verbinden**) und **Verbinden** antippen.
2. **Relay-Verbindung als Zeitnehmer-Gerät.** Der Spielführer zeigt in hockey-online einen **Verbindungscode** (acht Zeichen,
   angezeigt als `XXXX-XXXX`, 10 Minuten gültig, einmalig). Ihn in die acht Felder bei **Remote-Punktrichter** im selben Blatt eintippen (zwei Gruppen zu vier mit festem Bindestrich dazwischen; der Bindestrich wird nie getippt, und ein eingefügter Code mit irgendeinem Strich füllt die Felder ebenfalls). Die StadionUhr meldet dann die Spielzeit,
   Beginn und Ende der Drittel, Tore, Strafen, Auszeiten und Torhüterwechsel über einen WebSocket an die App des Spielführers. **Stadionuhr trennen** trennt die Verbindung.
   Nach dem Final trennt hockey-online die Verbindung selbst, Sekunden nachdem der letzte Eintrag beantwortet ist. Hat der
   Punktrichter **Für die nächsten Spiele behalten** angehakt, bleibt die Verbindung stattdessen und wartet: Der nächste
   Spielbericht auf diesem Rechner übernimmt sie mit **Stadionuhr übernehmen**, ohne neuen Code, egal wie lang die Pause ist.
   Die StadionUhr trennt nie von selbst, weder nach einer Zeit noch bei **Neues Spiel** oder einem anderen Modus auf
   der Tafel. (Die eine Ausnahme: eine Verbindung aus einem Angebot, deren Spielbericht noch nicht abgeschlossen ist, siehe unten.)
   Eine so wartende Verbindung, oder eine, die übrig blieb, weil der Punktrichter den Browser zu früh geschlossen hat,
   blockiert das nächste Spiel nicht: Die StadionUhr listet die Spiele am Spielort (von selbst bietet sie keines an), ein Tipp
   bietet ein Spiel an, und die Annahme des Punktrichters ersetzt die alte Verbindung. Um im Blatt einen neuen Code
   einzutippen, zuerst **Trennen** antippen. Eine vergessene Verbindung endet bei hockey-online, spätestens 24 Stunden nach
   dem Final, und das Feld ist wieder frei. Ein Spielbericht, der nie auf Final gesetzt wurde, behält seine Verbindung:
   **Trennen** antippen.

Braucht nur eine ausgehende Internetverbindung (HTTPS und WebSocket); nichts verbindet sich von außen herein. Der Pi speichert den
Verbindungs-Token in seiner Konfigurationsdatei (Modus 0600), schreibt ihn nie ins Log und zeigt ihn nie an. Ist das Relay nicht
erreichbar, bleiben die Ergebnisse erhalten und werden erneut gesendet. Vollständiger Datenfluss, Zuverlässigkeit und Testspiele:
[ARCHITECTURE.de.md](ARCHITECTURE.de.md#verbindung-zu-hockey-online). Die Routen für Skripte stehen in [API.de.md](API.de.md). Nicht an Hardware verifiziert: Die
Relay-Verbindung wurde gegen das dokumentierte Protokoll entwickelt; vor einem echten Spiel mit einem Testspiel ausprobieren.

**Die StadionUhr als hockey-online-Gerät anmelden (einmalig).** Bei Ligaspielen mit Sitz kann hockey-online die StadionUhr
ohne Code pro Spiel verbinden (die Geräte-Angebote von hockey-online, D151, siehe unten).
Dafür wird die StadionUhr einmal registriert: Der Betreiber von hockey-online führt ein Skript aus, das das Gerät an den Spielort
dieser Halle bindet und einen einmaligen **Anmeldecode** ausgibt (16 Zeichen, 24 Stunden gültig, nur einmal verwendbar). In
**Admin > System > HockeyOnline-Gerät** (PIN nötig) den Code eintippen und **Anmelden** antippen. Die Karte zeigt dann den
Namen, den der Betreiber dem Gerät gegeben hat, und die Spielorte, an die hockey-online es gebunden hat. Der
Geräte-Token wird wie der Verbindungs-Token gespeichert (Konfigurationsdatei, Modus 0600, nie im Log, nie angezeigt, in einer
Sicherung nur mit Geheimnissen). **Gerät abmelden** meldet das Gerät bei hockey-online ab und löscht den Token hier; hat
hockey-online das Gerät schon gesperrt, wird der Token hier ebenfalls gelöscht. Geht die Antwort auf **Anmelden** verloren
(keine Antwort, nachdem der Code gesendet wurde), ist der Code womöglich verbraucht: beim Betreiber einen neuen anfordern. Ist
hockey-online beim Abmelden nicht erreichbar, bietet die Karte **Nur hier entfernen** an: Der Token verschwindet vom Pi, das Gerät bleibt bei hockey-online angemeldet, bis der Betreiber
es sperrt. Ohne Anmeldung ändert sich nichts: Der Code pro Spiel funktioniert immer.

**Verbindung ohne Code (Angebote).** Eine angemeldete StadionUhr bietet sich dem passenden hockey-online-Spiel selbst an; niemand
tippt einen Code. Sie sucht das Spiel, wenn ein Eisplan-Eintrag übernommen oder in der Eisplan-Spalte der Startseite **Start**
angetippt wird, wenn eine Modus-Kachel auf einen Spielmodus wechselt, wenn die Spiel-Vorbereitung (Pregame) aufgeht, und von selbst
alle 10 Sekunden (#322: ohne Tipp, im Pregame und während des Spiels). Sie vergleicht die beiden Teams und die Startzeit mit den
heutigen Spielen dieser Halle (der **Spielort** und die Spielorte, mit denen das Gerät angemeldet wurde, die beobachteten Ligen in
Admin > Datenquellen, dieselbe Liste wie **Heute in ...**) und braucht eine synchronisierte Uhr. Das Pregame zeigt einen Dialog
oben über seiner mittleren Spalte, **Spiel auf Hockey Online gefunden im <Stadion>**; er ist nicht modal und lässt die
Einrichtungszeile und **Spiel beginnen** frei. Hat das Spiel begonnen, öffnet sich der Dialog nie von selbst: ein kleines **HO**
neben der Stärke-Anzeige zeigt, dass etwas offen ist (blau: Spiel gefunden, gelb: wartet auf den Punktrichter, rot: abgelehnt),
und ein Tipp darauf öffnet den Dialog, solange die Uhr steht. Läuft die Uhr, lässt sich das Zeichen nicht antippen, und ein
offener Dialog schließt sofort, wenn die Uhr startet (Entscheidungen nach der Prüfung von PR #346).

- **Das Spiel des Spielorts:** Ein starker Treffer der beiden Teams oder (Entscheidung des Eigentümers, 2026-12-12) das Spiel des
  Spielorts bietet sich sofort an. Im Pregame (oder vor dem ersten Drittel) ist das am Spielort des Geräts: ein laufendes Spiel,
  das vor höchstens 30 Minuten begann (der Punktrichter startet oft zuerst bei hockey-online); sonst das nächste angesetzte Spiel
  innerhalb von 90 Minuten (ein länger laufendes Spiel verliert dagegen: beim Wechsel kann das vorige Spiel bei HockeyData noch
  live sein; zwei angesetzte Spiele innerhalb von 15 Minuten sind kein eindeutiges Spiel); sonst ein laufendes Spiel, das vor
  höchstens 4 Stunden begann. Nach einem gespielten Drittel nur das laufende Spiel, zu dem die Teams auf der Tafel passen. Ein
  abgebrochenes oder abgelehntes Spiel blockiert das nächste nie; der Dialog zeigt **Wartet auf
  den Punktrichter** mit **Abbrechen** (nimmt das Angebot zurück; nicht von selbst wieder angeboten) und **Code eingeben**. Der
  Punktrichter nimmt in der hockey-online-App mit einem Klick an (die App zeigt Gerätename und Spielort). Danach schließt der
  Dialog, die Pregame-Karte zeigt **Verbunden mit dem Punktrichter**, und die StadionUhr ist genau so verbunden wie nach einem
  getippten Code (nichts von vor der Verbindung wird gesendet). Früh anbieten: Die Verbindung trägt nur, was danach passiert.
- **Das Spiel, das der Punktrichter geöffnet hat (#382, ohne Tippen):** Öffnet ein Punktrichter ein Spiel dieses Spielorts bei
  hockey-online (Pregame oder live), erfährt die Uhr es nach etwa einer Minute (sie fragt hockey-online, welche Spiele für dieses
  Gerät offen sind; nichts zu tippen, keine Spiel-ID). Bei genau einem solchen Spiel, einem eingestellten Feld, freiem Feld und
  frischer Tafel (Pregame oder noch kein Drittel gespielt) geht das Angebot sofort hinaus: **Angeboten: A gegen B, 10:30**. In
  jedem anderen Fall (zwei oder mehr Spiele, ein Spiel läuft schon auf der Tafel, mehrere Felder) warten die Spiele als große
  Tasten oben im HockeyOnline-Blatt und im Dialog, **HockeyOnline wartet: A gegen B, 10:30**, und ein Tipp bietet das Spiel an (bei
  mehreren Feldern eine Taste je Feld; ein Spiel nennt sein Feld, wenn der Punktrichter eines gewählt hat). Nie von selbst
  angeboten: ein Spiel, das abgelehnt, von einem anderen Gerät genommen oder mit **Abbrechen** geschlossen wurde (auch nach einem
  Neustart, auch mit falscher Uhrzeit). Im Zweifel wartet das Spiel ebenfalls auf diesen einen Tipp (#402): solange ein anderes
  Spiel verbunden ist, das weder beendet noch von einem vergangenen Tag ist, wenn der Punktrichter ein anderes Feld als das
  dieser Uhr gewählt hat, solange die Liste von **Spiel suchen** offen ist, solange die Uhr nicht synchronisiert ist, und bei
  einem Spiel, das schon auf dieser Uhr lief. Nach einem Code weiß die Uhr oft nicht, welches Spiel es war: Dann warten die
  Spiele, die die Punktrichter direkt danach offen haben, und 12 Stunden lang jedes Spiel, das läuft oder bis dahin begonnen
  hatte, auf einen Tipp. Ein Spiel, das die App des Punktrichters zuletzt vor mehr als 10 Minuten zeigte, zählt nicht. Ein Spiel,
  das hockey-online ablehnt, hält das eigene Spiel der Tafel nicht auf. Ein hockey-online
  ohne diese Funktion (es antwortet 404) kostet eine Anfrage alle 10 Minuten. Ist das alte Spiel auf der Tafel beendet oder von
  einem vergangenen Tag, ersetzt das angebotene Spiel es und die Tafel übernimmt dessen Teams, aber nie über von Hand getippte
  Namen; ein laufendes oder erst kommendes Spiel wird nie ersetzt. Startet die Uhr oder ändert sich ein Spielstand, eine Strafe
  oder ein Name, während das Spiel gelesen wird, wird nichts übernommen.
  Code, Link oder Spiel-ID tippen (**Spiel verbinden**) liegt jetzt hinter **Weitere Optionen** im HockeyOnline-Blatt.
- **Mehrere Spiele, keines eindeutig:** Der Dialog listet sie, jedes mit **Stadionuhr verbinden** (ein Tipp bietet es an).
  **Abbrechen** schließt den Dialog für diese Spiele (nichts wird gesendet; sie werden weder wieder gelistet noch von selbst angeboten).
- **Vom Punktrichter abgelehnt:** **Punktrichter hat abgelehnt** mit **Erneut anbieten** (ein neues Angebot) und **Abbrechen**.
- **Mit Hockey Online verbinden** im Modus-Menü (**Spielmodus ändern**, auch während das Spiel läuft) liest den Spielplan neu
  (höchstens alle 30 Sekunden) und bietet das Spiel des Spielorts an oder listet die Spiele; ein abgebrochenes oder abgelehntes
  Spiel wird nur gelistet, ein Tipp bietet es an. Uhr, Spielstand und Modus bleiben.
- **Teamnamen:** Ein Angebot, das niemand angetippt hat (der 10-Sekunden-Blick, das Spiel des Spielorts), ändert die Namen auf
  der Tafel nie: hockey-onlines Teams kommen nur per Tipp oder im Pregame über die Standardnamen (**Heim**/**Gast**) und über die
  Namen, die ein beendetes oder vergangenes verbundenes Spiel dort eingetragen hat. Nach einem
  gespielten Drittel berührt kein Angebot die Namen.
- **Gar kein Spiel oder eine Uhr ohne Synchronisation:** kein Dialog. Der Code-Weg bleibt (**Code eingeben** oder das Blatt).
- **Von hockey-online abgelehnt:** Die Pregame-Karte nennt den Grund (der Spielort passt nicht zu diesem Gerät, das Spiel liegt
  nicht innerhalb von 90 Minuten vor dem Beginn, hockey-online kann das Spiel nicht prüfen, heute zu viele Angebote, ein anderes
  Gerät wurde verbunden). **Mit Code verbinden** bleibt möglich. **Spiel suchen** (auch im HockeyOnline-Blatt) listet die Spiele
  neu. Der 10-Sekunden-Blick bietet ein abgelehntes Spiel erst nach 5 Minuten wieder an (eines, das nicht durchkam: nach 1 Minute).
- **Mehr als ein Feld (Anzahl Felder 2 oder 3, hockey-online D156):** Die Angebote gelten je Feld. Von selbst wird nichts angeboten
  (die Teams auf der Tafel benennen kein Spiel eines Feldes); der Dialog listet die Spiele mit einer Taste je freiem Feld
  (**Feld B**), und jedes Angebot nennt sein Feld. Ein Feld mit Verbindung, offenem Angebot oder endender Verbindung ist nicht frei;
  ein auf einem Feld angebotenes Spiel steht für kein anderes zur Wahl. Ein Feld, dessen Verbindung auf den nächsten
  Spielbericht wartet, ist für einen Tipp frei. **Neues Spiel** nimmt die offenen Angebote zurück und
  beendet keine Verbindung; ein wegfallendes Feld nimmt sein Angebot zurück. Ein hockey-online ohne Angebote je Feld lehnt sie ab:
  dann nutzen die Felder 10 Minuten den Code (ein Feld funktioniert weiter wie bisher).

Der Spielplan wird höchstens alle 15 Minuten gelesen, und jede Minute nur, solange ein Feld frei ist und am Spielort ein Spiel
erwartet wird (Beginn innerhalb von 90 Minuten oder läuft); der 10-Sekunden-Blick selbst nutzt die gespeicherte Liste und sendet nichts.
Ein offenes Angebot wird alle 10 Sekunden abgefragt; bei zwei oder drei Feldern jedes alle 16 oder 24 Sekunden (höchstens 7,5
Anfragen in der Minute), und ein **Retry-After** von hockey-online hält die nächste Anfrage zurück.

Solange ein Angebot offen ist, fragt die StadionUhr alle 10 Sekunden bei hockey-online nach (ein Angebot gilt höchstens 2 Stunden);
die Verbindung wird einmal übergeben. Geht diese Antwort verloren oder ist das Angebot weg, verschwindet die Karte still, und der
Code-Weg funktioniert wie bisher. Ein Reset oder ein neues Spiel nimmt das Angebot zurück und beendet eine Verbindung, die aus einem Angebot entstand (wie **Stadionuhr trennen**), aber nur, solange der Spielbericht in hockey-online noch nicht abgeschlossen ist (das neue Spiel würde sonst in den alten Spielbericht schreiben): Soll die Verbindung bleiben, erst unterschreiben. Nach dem Abschluss bleibt sie, wie eine per Code gemachte; ein anderes Spiel aus dem Eisplan, ein Start-Tipp oder eine Modus-Kachel tut dasselbe, auch ohne Reset: Das alte Angebot wird
zurückgenommen oder die alte Verbindung beendet, bevor das neue Spiel angeboten wird. Eine Verbindung, die erst nach Beginn eines
neuen Spiels oder bei bestehender Code-Verbindung ankommt, wird sofort am Relay beendet, und das Koppeln per Code nimmt ein
offenes Angebot zurück. Ist das Relay offline, wartet das Ende auf die Verbindung, und das neue Spiel
wird angeboten, sobald es durch ist. Ein Spiel, das der Punktrichter abgelehnt hat oder dessen Verbindung endete oder verloren
ging, wird nicht von selbst wieder angeboten; die StadionUhr merkt sich das und ihre Verbindung zwei Tage lang, auch über einen
Neustart. Das Spiel wird zusätzlich über seine ID gelesen (Teams, Aufstellungen), wie **Verbinden** im Blatt, falls die Bedienung
nicht schon ein Spiel verbunden hat (ein Tipp auf ein Spiel der Liste ersetzt es; ein beendetes Spiel oder eines von einem vergangenen Tag, Berliner Zeit, weicht einem automatischen Angebot auf frischer Tafel, ein Spiel eines kommenden Tages bleibt); ist das Spiel des Angebots vorbei, endet
diese Lese-Verbindung mit. Nur Bedienung und Admin; ein Zuschauer oder ein
Trainer-Handy löst nie ein Angebot aus. Test- und Übungsspiele werden nie angeboten. Nicht an Hardware und nicht gegen das echte
hockey-online geprüft: getestet gegen einen lokalen Fake seiner Routen.

## 8. Eisplan (Eiszeiten)

Der Eisplan zeigt den heutigen Eisplan (Training, Spiele, öffentlicher Lauf) aus einem **ICS-Kalender-Feed** und bietet Einträge zur
Übernahme in ein Spiel oder einen Modus an. Er braucht eine öffentliche `https`-Kalenderadresse (einen iCal-Link des Vereinskalenders);
der Pi aktualisiert sie ein paar Mal am Tag und behält die letzte gute Kopie für den Offline-Betrieb.

1. Im Kalenderdienst den iCal-(ICS-)Link des Eiskalenders erzeugen. **Als Geheimnis behandeln**: Solche Links enthalten meist einen
   privaten Schlüssel.
2. Admin > **System** > Karte **Eisplan**: die Adresse einfügen, zum Beispiel `https://example.invalid/calendar/<secret>.ics`, und
   speichern. Nach dem Speichern wird die Adresse nie wieder angezeigt; **Entfernen** löscht sie.
3. Das Panel zeigt **Eisplan heute** in der Spielvorbereitung, die volle Tagesansicht im Tab **Eisplan** und den Rest von heute und morgen in der Eisplan-Spalte der Startseite. Einträge können mit **Aus dem Eisplan übernehmen** ins Spiel übernommen werden; auf der Startseite startet ein Tipp auf einen Termin den Modus seiner Altersklasse, wie die Modus-Kachel; ein Spiel von heute wird auf einer unberührten Tafel mit beiden Mannschaften und dem geplanten Spielbeginn übernommen.

Regeln: nur Hostnamen (keine IP-Adressen), nur öffentliche Adressen (Namen, die auf private oder Loopback-Adressen auflösen, werden
abgelehnt). Ein defekter Eintrag im Feed wird übersprungen, ohne die Aktualisierung scheitern zu lassen. Eine Konfigurationssicherung
ohne Geheimnisse behält die aktuelle Adresse; eine Wiederherstellung, die Geheimnisse importiert, ersetzt sie, daher danach die
Adresse neu setzen. Das Feed-Format, Aliase von Vereinsnamen und die Aktualisierungsregeln stehen in
[EISPLAN-ANALYSE.md](EISPLAN-ANALYSE.md).

## 9. Skripte und die API

Skripte und Claude auf dem eigenen Computer nutzen **API-Tokens**: Admin > **API-Zugriff** > dem Token einen Namen geben >
**Erstellen**. Der Token wird einmal angezeigt; kopieren. Ein Token kann alles, was der Admin kann, ohne die PIN, also privat halten
und widerrufen (**Widerrufen**), wenn er nicht mehr gebraucht wird. **Sicherung herunterladen** lädt die Konfiguration als ZIP herunter
(ohne PIN und Tokens).

![Seite API-Tokens](screenshots/admin-api.png)

```bash
export STADIONUHR_URL=http://192.168.1.50:8080
export STADIONUHR_TOKEN=<token>
curl -H "Authorization: Bearer $STADIONUHR_TOKEN" $STADIONUHR_URL/api/admin/state
```

Jede Route steht in [API.de.md](API.de.md). Ein API-Token kann kein Update starten und den Pi nicht herunterfahren.
