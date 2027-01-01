[English](ARCHITECTURE.md) | Deutsch

# Architektur

Wie die StadionUhr aufgebaut ist: die Hardwarekette vom Raspberry Pi zur ANNAX-Anzeigetafel, die Software, die auf dem
Pi läuft, und wie sie mit [hockey-online](https://hockeyonline.app) spricht. Für den Aufbau siehe
[HARDWARE.md](HARDWARE.md) und [INSTALL.de.md](INSTALL.de.md); für die Bytes auf der Leitung siehe [PROTOCOL.md](PROTOCOL.md).

Inhalt: [Überblick](#überblick) | [Komponenten](#komponenten) | [Spieldatenfluss](#spieldatenfluss) |
[Prozesse und Dateien](#prozesse-und-dateien) | [Zugriff und Sicherheit](#zugriff-und-sicherheit) |
[Verbindung zu hockey-online](#verbindung-zu-hockey-online)

## Überblick

```mermaid
flowchart LR
    subgraph Pi["Raspberry Pi 4"]
        direction TB
        subgraph Server["stadionuhr (FastAPI, Port 8080)"]
            direction TB
            Engine["Engine und Zustand<br/>Uhr, Strafen, Hupen"]
            Journal["Journal<br/>(Spielereignisse)"]
            Api["HTTP-API und WebSocket"]
            Engine --> Journal
            Engine --- Api
        end
        Sound["Sound-Worker<br/>(mpv, eigener Prozess)"]
        Kiosk["Chromium-Kiosk<br/>Touch-Panel"]
        Updater["Updater<br/>(systemd-Unit)"]
        Server <--> Sound
        Kiosk <--> Api
    end
    Panel["Pi-Touch-Display<br/>Waveshare 10.1 DSI"] --- Kiosk
    Phone["Handys und Laptops<br/>im Hallennetz"] <--> Api
    Server -- "/dev/serial0 (Mini-UART)<br/>UART3 /dev/ttyAMA3" --> Board["Interface-Platine<br/>(Zwei-Transistor-Stufe)"]
    Board -- "XP-Leitung" --> XP["ANNAX XP 280 Eingang<br/>Uhr, Spielstand, Drittel"]
    Board -- "XD-Leitung" --> XD["ANNAX XD 280 Eingang<br/>Strafen"]
    Sound -- "USB-Audio, Cinch" --> Mixer["Hallenmischpult"]
    Server -- "LAN" --> Daslight["Daslight-Laptop<br/>Showlicht"]
    Server -- "LAN, HTTP" --> Shelly["Shelly-Relais<br/>Hallenlicht"]
    Server -- "HTTPS, ICS" --> Eisplan["Eisplan<br/>Kalender-Feed"]
    Server -- "HTTPS GET, WebSocket" --> HO["hockey-online<br/>und sein Relay"]
    Updater -- "git ls-remote" --> GitHub["GitHub<br/>Release-Tags"]
```

Der Pi ist das Einzige, was auf die Anzeigetafel schreibt. Alles andere (das Panel, Handys, Licht, Sound, hockey-online)
spricht mit dem Pi, nie mit der Tafel. Die ANNAX-Tafel ist eine reine Anzeige: Die gesamte Spiellogik liegt im Controller,
die StadionUhr hält also den ganzen Spielzustand selbst und sendet fertige Zeit-, Spielstand- und Strafenwerte.

## Komponenten

| Komponente | Was sie tut | Code |
|---|---|---|
| **Raspberry Pi 4 (4 GB)** | Führt alles Folgende unter Raspberry Pi OS (64 Bit, Trixie) aus. Im Spielbetrieb wird kein Internet benötigt | `deploy/` |
| **Interface-Platine** | Eine Zwei-Transistor-Stufe auf Lochraster zwischen den 3,3-V-UART-Pins des Pi und den ANNAX-Leitungen. Sendet nur im Spielbetrieb. Entwickelt und gebaut von [fishbach](https://github.com/fishbach) | [HARDWARE.md](HARDWARE.md) |
| **ANNAX XP 280 Eingang (Hauptplatine)** | Der Eingang der Tafel für Uhr, Spielstand, Drittel und Hupe. Ein Telegramm pro Änderung, 9600 8N1 ASCII | [PROTOCOL.md](PROTOCOL.md) |
| **ANNAX XD 280 Eingang (Strafenplatine)** | Die Strafenzeilen der Tafel (zwei pro Team) und die zwei "10 Min"-Lampen pro Team, auf einem eigenen Kabel | [PROTOCOL.md](PROTOCOL.md) |
| **Touch-Panel** | Das Waveshare-10,1-Zoll-DSI-Display, ins Querformat gedreht, 1280 x 800. Es ist der Bildschirm des Bedieners | `stadionuhr/web/panel/` |
| **Chromium-Kiosk** | Chromium im Vollbild auf der Desktop-Sitzung (labwc) öffnet beim Start `http://localhost:8080/panel?kiosk=1`. Das Panel ist reines JavaScript, ohne Build-Schritt | `deploy/kiosk.sh` |
| **FastAPI-Server** | Der eine Python-Prozess `stadionuhr serve`: serielle Leitungen, Spiel-Engine, HTTP-API, WebSocket, Rollen und PIN, alle unten genannten Dienste. Dokumentierte API: [API.de.md](API.de.md) | `stadionuhr/server.py` |
| **Engine und Zustand** | Das Spiel: Uhr, Drittel, Pause, Verlängerung, Penaltyschießen, Strafen (an die Spieluhr gekoppelt), Auszeiten, Hupen, Presets. Sie entscheidet, was die Tafel zeigt, und sendet die Telegramme | `engine.py`, `state.py`, `presets.py`, `protocol.py`, `transport.py` |
| **Zeit vor dem Spiel** | Aufwärmen, Hupe und der Countdown bis zum Spielbeginn eines Spiels aus dem Eisplan, nur aus diesem Beginn und der Uhrzeit berechnet (#420) | `stadionuhr/warmup.py`, [SPEC.md](SPEC.md) 4.11 |
| **Journal** | Eine nur anhängende Datei mit einer Zeile pro Spielaktion in Spielsekunden (der Spielverlauf). Sie funktioniert ohne hockey-online und speist das Relay | `journal.py` |
| **Sound-Worker (mpv)** | Ein eigener Prozess, der Musik und Effekte über den USB-Audioadapter abspielt, damit ein langsamer oder defekter Sound nie die Tafel aufhalten kann. Ein mpv pro Stimme. MUSIK STOPP wird vom Server entschieden und vom Worker bestätigt | `stadionuhr/sound/`, [SOUND.de.md](SOUND.de.md) |
| **Licht** | Daslight: Der Pi ist eine weitere Fernbedienung des Daslight-5-Laptops im LAN (Torlicht, Einlauf-Cues). Shelly: ein Relais für das Hallenlicht, lokales HTTP, mit einem Webhook zurück zum Pi | `stadionuhr/lights/`, [LIGHTS.de.md](LIGHTS.de.md) |
| **Eisplan** | Der Eiszeitenplan der Halle aus einem privaten Google-Kalender-ICS-Feed: was gerade und als Nächstes auf dem Eis ist, mit einem Modus- und Teamvorschlag. Wird in einem isolierten Kindprozess geparst | `stadionuhr/eisplan/`, [EISPLAN-ANALYSE.md](EISPLAN-ANALYSE.md) |
| **Signage-Anbindung** | Koppelt sich mit den Hockey-Signage-Bildschirmen im Hallennetz und schaltet sie nach Modus über deren LAN-API um (http, Port 8080, nur private Adressen). Ein Hintergrund-Thread mit 2 s Zeitlimit; das Spiel wartet nie auf einen Bildschirm | `stadionuhr/signage.py`, `stadionuhr/signage_link.py`, [SIGNAGE.de.md](SIGNAGE.de.md) |
| **hockey-online-Anbindung und Relay** | Nur lesende Spieldaten von hockey-online und die Relay-Verbindung als Zeitnehmer-Gerät. Siehe unten | `stadionuhr/ho/`, `stadionuhr/horelay/` |
| **Updater** | Ein systemd-Timer prüft alle 6 Stunden auf GitHub, ob ein neuer Release-Tag vorliegt; ein Admin installiert ihn im Panel; ein fehlgeschlagenes Update wird von selbst zurückgerollt | `stadionuhr/updater.py`, `deploy/update.sh` |
| **Trainer-Handyseite** | Ein Handy, das mit einem Trainer-QR-Code gekoppelt ist, darf nur die Musik und das Hallenlicht steuern | `stadionuhr/trainer.py` |

## Spieldatenfluss

```mermaid
sequenceDiagram
    participant Op as Bediener (Panel oder Handy)
    participant S as StadionUhr-Server
    participant B as ANNAX-Tafel
    participant J as Journal
    Op->>S: Uhr starten, Tor, Strafe, Auszeit
    S->>S: Engine aktualisiert den Spielzustand
    S->>B: Telegramme auf XP (a, b, e, f) und XD (g, h)
    S->>J: eine Zeile pro Aktion, in Spielsekunden
    S-->>Op: neuer Zustand per WebSocket
```

Bediener handeln am Panel oder an einem gekoppelten Handy. Die Engine besitzt den einen Spielzustand, und jede Änderung läuft
durch sie. Nach einer Änderung sendet sie die passenden Telegramme (die Uhr einmal pro Sekunde, solange sie läuft, den
Spielstand bei jeder Änderung, die Strafenzeilen bei jeder Änderung und jede Sekunde, solange die Uhr läuft). Ein
Spiel-Autosave erlaubt es, nach einem Stromausfall das Spiel fortzusetzen.

## Prozesse und Dateien

| Prozess | Gestartet von | Hinweise |
|---|---|---|
| `stadionuhr serve` | systemd (`stadionuhr.service`), bei jedem Start | Läuft als dein Benutzer; ein unterbrochenes Update wird vor dem Start zurückgerollt |
| Sound-Worker | dem Server, in einer eigenen Prozessgruppe | Endet mit dem Server; kein mpv überlebt ihn |
| Chromium | dem Desktop-Autostart, geschrieben von `deploy/kiosk.sh` | Öffnet das Panel |
| Update-Installer | `stadionuhr-update.service`, vom Server gestartet | Läuft als root, startet den Server neu |

Daten (`--data`, Standard `./data` im Repository-Ordner): `config.json` (Einstellungen, PIN-Hash, gekoppelte Geräte), die Team-
und Wappenbibliothek, Soundbibliothek und Soundboard, der Spiel-Autosave, `journal/` (eine Datei pro Spiel), `ho/` (Kopien
verknüpfter hockey-online-Spiele), `ho-relay/outbox.json` (die Relay-Outbox). Mitschnitte der seriellen Leitungen sind im
Spielbetrieb aus.

## Zugriff und Sicherheit

* Rollen: Zuschauer (jeder im LAN, nur lesen), Trainer (ein gekoppeltes Handy: nur Musik und Hallenlicht), Bediener (das Panel
  selbst, ein gekoppeltes Handy), Admin (Bediener plus Einstellungen, hinter der Admin-PIN). Siehe [SPEC.md](SPEC.md) Abschnitt 5.2.
* Die Software ist passiv, bis das Senden eingeschaltet wird; der Dienst schaltet es bei jedem Start ein, also den Pi erst mit
  der Tafel verbinden, wenn der ursprüngliche Controller abgesteckt ist.
* Nie einen Pi-GPIO direkt an eine ANNAX-Leitung; die Interface-Platine ist der einzige Weg.
* Daten von hockey-online sind nicht vertrauenswürdige Eingaben: Der Host steht auf einer Allowlist, Weiterleitungen werden
  nicht verfolgt, Antworten sind in der Größe begrenzt und jedes Feld wird strikt gelesen. Das Spiel auf der Uhr wartet nie auf
  einen Netzwerkaufruf.

## Verbindung zu hockey-online

[hockey-online](https://hockeyonline.app) ist eine eigenständige Online-App für die Spielführung. Die StadionUhr funktioniert
ohne sie. Werden beide genutzt, sind sie auf zwei Wegen verbunden, beide vom Zeitnehmer am Panel gestartet (der Knopf
"HockeyOnline: Nicht verbunden" auf der Vorspielseite, der das Verbinden-Blatt öffnet):

1. **Lesekanal.** Die StadionUhr liest das Spiel über die öffentlichen Routen von hockey-online mit einfachen HTTPS-GET-Anfragen:
   die Teams, ihre Farben und Wappen, die Aufstellungen und die Live-Ereignisse. Über diesen Kanal schreibt sie nie etwas.
2. **Relay-Verbindung als Zeitnehmer-Gerät.** Die StadionUhr koppelt sich über ein Relay (ein kleiner Cloudflare Worker von
   hockey-online) mit einem Link-Code an ein Spiel und handelt dann als **Zeitnehmer-Gerät** dieses Spiels: Sie meldet die
   Spielzeit und die Drittelstarts und -enden in Echtzeit über einen WebSocket an die App des Spielführers. Eine als Gerät angemeldete
   StadionUhr (Admin > System) bekommt diese Verbindung auch ohne Code: Sie bietet sich dem passenden Spiel an (`horelay/offer.py`,
   der Abgleich `ho/match.py`), fragt ihr offenes Angebot alle 10 s ab und gibt die Verbindung, die die Annahme des Punktrichters
   erzeugt hat, genau wie einen getippten Code an das Relay weiter ([CONNECTING.de.md](CONNECTING.de.md#7-hockey-online)).
   Das Spiel, das ein Punktrichter bei hockey-online an diesem Spielort öffnet ("Calls", #382, hockey-online Relay-Protokoll
   Abschnitt 9.12), erreicht die Uhr ebenfalls: Der 10-s-Takt der Angebote fragt `GET /api/tk/v1/devices/self/calls` ab
   (`horelay/offer_calls.py`, `pollS` 20 bis 300 s, ohne Angabe 60 s; keine Abfrage, solange eine Verbindung (außer einer geparkten, unten) oder ein offenes
   Angebot alle Felder belegt; 404, 401 und 403 heißen keine Calls und 10 Minuten Pause, ein Host ohne die Route kostet also
   eine Anfrage alle 10 Minuten). Genau ein Call, ein Feld eingestellt, das Feld frei und die Tafel frisch (Pregame oder noch
   kein Drittel gespielt): Das Angebot geht sofort hinaus. Jeder andere Fall wartet im Status auf einen Tipp
   (`state.ho_offer.calls`), ebenso ein Call, der das falsche Spiel sein könnte (#402): Ein anderes Spiel ist verbunden, das
   weder beendet noch von einem vergangenen Tag ist, der Call nennt ein anderes Feld, eine Liste von **Spiel suchen** ist
   offen, die Uhr ist nicht synchronisiert, oder das Spiel lief schon (oder vielleicht) per Code auf dieser Uhr. Ein Call, der
   vor mehr als 10 Minuten gesehen wurde, zählt nicht. Die Teamnamen kommen vom Lese-Client über die uuid, nie aus der
   Calls-Antwort. Eine Lese-Verbindung eines Spiels, das beendet oder von einem vergangenen Tag ist, wird durch das angebotene
   Spiel ersetzt, die Tafel übernimmt also dessen Teams, aber nie über von Hand getippte Namen. Die Lese-Verbindung eines
   laufenden oder kommenden Spiels und eine benutzte Tafel bleiben unberührt, und es wird nichts übernommen, wenn sich die
   Tafel während des Lesens geändert hat (`offer_read_link` in `server.py`).

**Das Ende einer Verbindung (#399).** hockey-online beendet eine Verbindung Sekunden nach dem Final oder behält sie für die
nächsten Spiele ("Für die nächsten Spiele behalten"): Dann meldet es `final` und schließt seinen Socket, ohne weiteres Signal. Die
StadionUhr kann das nicht von einem zu früh geschlossenen Browser unterscheiden. Eine Verbindung im `final` ohne Gegenstelle gilt
deshalb als **geparkt** (`HoRelay.parked`): Kein Timer und kein neues Spiel auf der Tafel beendet sie, und der nächste
Spielbericht übernimmt sie (eine neue Epoche, `Outbox.on_host_mode`). Eine geparkte Verbindung blockiert nicht: Ihr Feld gilt für
einen Tipp als frei, von selbst wird darüber aber nichts angeboten. Ein getippter Code (`POST /api/ho/relay/pair`) oder ein
angenommenes Angebot beendet sie am Relay und tritt an ihre Stelle (`_make_room`). Eine vergessene endet durch die
Aufbewahrungsfrist des Relays (24 Stunden nach dem Final). Solange die StadionUhr offline ist, gilt keine Verbindung als geparkt,
denn der nächste Spielbericht könnte sie unbemerkt übernommen haben. Die tk.v3-Teamdaten des alten Spiels bleiben bei der
behaltenen Verbindung, bis der nächste Spielbericht eigene sendet; sie gehen mit der Verbindung, wenn diese endet, nachdem auf
der Tafel ein neues Spiel begonnen hat (`on_done`).

```mermaid
flowchart LR
    SU["StadionUhr<br/>(Zeitnehmer-Gerät)"]
    Relay["Relay<br/>Cloudflare Worker"]
    App["hockey-online<br/>Spielführer-App"]
    Pub["hockey-online<br/>öffentliche Spielrouten"]
    SU -- "HTTPS GET<br/>Lesekanal" --> Pub
    SU -- "WebSocket tk.v2 oder tk.v1<br/>Anker und Journal-Einträge" --> Relay
    Relay -- "Bestätigungen, Ergebnisse, Modus,<br/>Spielführer online" --> SU
    Relay <--> App
```

### Koppeln mit einem Link-Code

1. Der Spielführer lässt sich in hockey-online einen **Link-Code** für das Zeitnehmer-Gerät anzeigen. Er besteht aus acht
   Zeichen aus Buchstaben und Ziffern, angezeigt als `XXXX-XXXX` (zum Beispiel `7KQ2-M9XD`), ist 10 Minuten gültig und
   einmal verwendbar.
2. Der Zeitnehmer tippt ihn im HockeyOnline-Blatt des Panels ein (demselben, das auch das Spiel verknüpft).
   Die Eingabe ist nachsichtig: Groß-/Kleinschreibung, Leerzeichen, Bindestriche, jeder Unicode-Strich und unsichtbare Zeichen spielen keine Rolle, und `O`, `I` und `L`
   werden als `0`, `1`, `1` gelesen.
3. Die StadionUhr löst den Code am Relay ein (`POST /api/tk/v1/redeem`). Das Relay antwortet mit einer Link-ID und einem Token.
   Der Pi speichert sie in seiner Konfigurationsdatei (Modus 0600, nur in einem Backup, wenn du Geheimnisse exportierst); der
   Token wird nie protokolliert und nie angezeigt.
4. Der Pi öffnet den WebSocket zum Link mit dem Token. Das Relay antwortet mit einem `welcome`, das sagt, ob die App des
   Spielführers online ist, den Modus des Spiels (Vorbereitung, Vorspiel, live, final), wie viele Einträge das Relay schon
   hält und den aktuellen Uhr-Anker.
5. **Trennen** ("Stadionuhr trennen") sendet `end` ans Relay und verwirft den Token. Ist das Relay nicht erreichbar, wird das
   Ende gemerkt und gesendet, sobald es wieder geht.

Ohne Kopplung tut der Relay-Code nichts: kein Thread, kein Netzwerk, keine Dateischreibzugriffe.

### Welche Daten wann fließen

| Wann | Richtung | Was |
|---|---|---|
| **Beim Verbinden** (Spiel verknüpfen) | hockey-online zur StadionUhr, Lesekanal | Die **Teams** (Name, Kurzname), ihre **Farben** (nur wenn der Spielführer sie gewählt hat), die **Wappen** (PNG-Logos, einmal pro Spiel und Team mit einem ETag geholt), das Spiel-**Setup** (Anzahl und Länge der Drittel, Länge der Pause), die **Aufstellungen** (Spielernummern, Namen, Torhüter, Startspieler) sowie Spielort und Startzeit. Die Seiten auf der Tafel übernehmen die Teams nur beim Verknüpfen und bei "Aktualisieren", nie aus einem Hintergrund-Lesen, sodass eine Änderung des Bedieners während des Spiels nie rückgängig gemacht wird |
| **Vor dem Spiel** | StadionUhr zu hockey-online, Relay | Nach dem Welcome wird der Uhr-Anker (siehe unten) einmal gesendet, damit die App den Zustand der Uhr vor dem ersten Bully kennt |
| **Im Spiel: Uhr starten und stoppen** | StadionUhr zu hockey-online, Relay | Der **Uhr-Anker**: ob die Uhr läuft, die Spielsekunden in diesem Moment (in Millisekunden) und der Zeitpunkt des letzten Stopps. Ein neuer Anker geht bei jedem Start, Stopp, jeder Uhr-Einstellung, jedem Drittelwechsel und nach jedem Wiederverbinden raus, bei einem neuen Spiel auch dann, wenn die Uhr schon auf 0:00 stand (nur an ein Relay, das die Spielnummer nimmt) |
| **Im Spiel: Drittelstart und -ende** | StadionUhr zu hockey-online, Relay | Ein **Journal-Eintrag** `period.start` (der erste Uhrstart jedes Drittels) oder `period.end` (jedes Ende eines laufenden Drittels, egal welche Aktion es beendet hat; ein vorzeitiges Ende durch "Drittel beenden" oder "Nächstes Drittel" trägt das reguläre Drittelende, #206), mit der Drittelnummer, den **Spielsekunden** und, wenn die Uhr des Pi synchronisiert ist, der Wanduhrzeit als `HH:mm` |
| **Im Spiel: Tore, Strafen, Auszeiten, Torhüterwechsel** | StadionUhr zu hockey-online, Relay (tk.v2) | Werden in dem Moment, in dem der Zeitnehmer handelt, mit ihren Spielsekunden ins **Journal** geschrieben und, wenn das Relay tk.v2 spricht, als Journal-Einträge gesendet: `goal.mark` (ein Tor ohne Torschützen; `ends` nennt die `penalty.start`, die das Tor auf dem Pi beendet hat), `goal.revoke` (nennt das zurückgenommene Tor), `penalty.start` (Arten 2, 2+2, 2+10, 5, 10; 5+SD geht als 5; die Nummer oder null; ob die Strafe in der Warteschlange war), `penalty.correct` (eine Live-Änderung der Nummer oder des Endes), `penalty.end` (eine von Hand beendete Strafe; ein natürliches Ablaufen wird nicht gesendet), `timeout` und `goalie.change`. Eine Korrektur, ein Ende oder ein Widerruf von etwas, das nie rausging, wird nicht gesendet. Der Pi bietet tk.v2, dann tk.v1 an und liest das `v` des Welcome; bei einem tk.v1-Relay gehen nur die Drittel-Einträge raus, und die v2-Einträge warten in der Outbox (Zustand "lokal") bis zu einem späteren v2-Welcome, der Reihe nach, mit denselben IDs und Inhalten. Lokale Änderungen im Verlauf (Korrekturen, Löschungen, Torschütze) werden noch nicht gesendet. Die Tore, Strafen und Torhüterwechsel des Spielführers kommen in die andere Richtung: Sie sind Teil des Live-Lesens von hockey-online und erscheinen im **Verlauf** des Panels neben den lokalen Zeilen (markiert mit "HockeyOnline" oder "nur lokal") |
| **Im Spiel: Ergebnisse** | hockey-online zur StadionUhr, Relay | Für jeden Journal-Eintrag sendet das Relay eine Bestätigung (`stored`) und später das Ergebnis des Hosts: `waiting`, `applied`, `merged`, `rejected` (mit einem Code) oder `superseded`. Das Panel zeigt den Zustand pro Eintrag. Außerdem: ob die App des Spielführers online ist, und der Modus des Spiels |
| **Am Ende** | beide | Die Phase bei hockey-online wird `final`; der Lesekanal hört auf zu pollen, sobald er diese Antwort gelesen hat. Das Journal zeichnet `game.end` auf. Einträge des nächsten Spiels, die der unterschriebene Spielbericht abgelehnt hat, gehen an den nächsten Spielbericht (siehe unten) |

Wie oft der Lesekanal fragt: der Live-Snapshot alle 10 Sekunden, solange die StadionUhr-Uhr läuft, sonst alle 30 Sekunden, alle
60 Sekunden, solange das Spiel noch nicht veröffentlicht ist; das Ligaspiel (Aufstellungen) beim Verknüpfen und alle 5
Minuten; Wappen einmal pro Spiel und Team. Ein abgelehntes Lesen (429, 5xx, Timeout) führt zu einem Backoff, und die Uhr wartet nie darauf.
Das sind etwa 700 Anfragen pro Spiel.

### Das Ereignisjournal und was das Relay daraus bekommt

Das Journal (`journal.py`) ist eine lokale, nur anhängende Datei im JSON-Lines-Format, eine Zeile pro Spielaktion, auf die Karte
geschrieben (flush), bevor die Aktion zurückkehrt:

```json
{"id": "suj_01JDZ3W6Q8K5M2R7T9V4X1Y3B6", "epoch": 3, "seq": 17, "type": "penalty.start", "period": 2,
 "elapsed": 754.6, "gs": 1954, "wall": "2026-11-23T19:42:10.123Z", "wall_ok": true, "by": "pi",
 "body": {"team": "guest", "minutes": 2, "number": 17}}
```

* `id`: `suj_` plus eine ULID. Sie wird bei hockey-online zur Ereignis-ID, sodass ein erneutes Senden nie ein zweites Ereignis erzeugt.
* `epoch`: Jedes Zurücksetzen der Tafel ("Neues Spiel", ein Modus, eine Übung) beginnt die nächste Epoche bei `seq` 1. Sie
  steigt nur; `seq` hat innerhalb einer Epoche keine Lücken.
* `game`: die Nummer des Spiels, zu dem der Eintrag gehört, nur geschrieben, wenn sie nicht die Epoche ist (#433). Hockey-online
  bekommt sie mit jedem Eintrag und jedem Uhr-Anker, sobald das `welcome` des Relays sagt, dass es sie nimmt
  (`"game": true`, #419), und unterscheidet die Spiele einer Verbindung allein daran. Ein neues Spiel nimmt seine Epoche als Nummer.
  "Spiel fortsetzen" bringt die Nummer zurück, die das Spiel hatte, auch nach einem versehentlichen "Neues Spiel"; was
  dazwischen eingetragen wurde, behält seine eigene. Die Epoche bleibt dabei: Sie benennt die Datei und ordnet die Einträge, kann
  also nicht zurück. Nach einem Neustart, bei dem es nichts fortzusetzen gibt (oder nach "Verwerfen"), ist die frische
  Tafel ein neues Spiel mit einer neuen Nummer. Keine Nummer wird zweimal vergeben, auch nicht nach einem Stromausfall.
* Nach jeder Wiederherstellung eines Backups, das eine Verbindung oder eine Nummer enthält, beginnt das nächste neue Spiel weit
  über allen bekannten Nummern: 1000 plus ein zufälliger Abstand von bis zu 4 Millionen (2^22). So treffen sich ein Gerät mit einem
  alten Backup oder zwei Ersatzgeräte mit demselben Backup nicht: Bei je 500 Nummern in einer Saison ist die Wahrscheinlichkeit
  1 zu 4000. Ein laufendes Spiel behält seine Nummer, wenn seine Verbindung bleibt; mit der Verbindung eines anderen Geräts wird
  es für hockey-online ein neues Spiel. Schlägt eine Wiederherstellung fehl, bleibt die Nummer, wie sie war.
* Nummern bis 2^30 gelten, egal aus welcher Datei sie kommen; darüber sind sie ein Schaden und werden ignoriert. Im normalen
  Betrieb kommt man nie dorthin: Das sind 255 Wiederherstellungen mit dem größten Abstand, im Mittel etwa 510, also 12 bis 25
  Saisons mit je 20 Wiederherstellungen.
* Ein Schaden im Journal verhindert nie den Start. Eine beschädigte Zeile wird ergänzt, wo der Rest der Datei sagt, was dort stand
  (der Dateiname ist die Epoche), sonst ausgelassen; mit einem unlesbaren Zeiger oder einer unlesbaren Datei beginnt eine
  neue Epoche über allen bekannten Nummern.
* Der Anker des Spiels auf der Tafel geht auf jeder Verbindung vor dem ersten Eintrag dieses Spiels raus: Der neueste Anker sagt,
  welches Spiel die Uhr spielt. Einträge eines früheren Spiels dürfen jederzeit gehen. Nur ein Anker, der 10 Sekunden
  lang nicht durchkommt, lässt einen Eintrag vor, damit kein Tor für immer hängen bleibt.
* `gs`: Spielsekunden, wie hockey-online sie zählt, aufwärts über alle Drittel (die Verlängerung zählt nach den regulären
  Dritteln weiter). `elapsed` ist die im Drittel gespielte Zeit.
* `wall_ok`: false, solange die Uhr des Pi nicht synchronisiert ist; dann geht keine Wanduhrzeit raus.
* Einträge von vor der Kopplung werden nie gesendet.

### Zuverlässigkeit: idempotentes Wiedersenden, Wiederverbinden und Abgleich

* **Dauerhafte Outbox.** Jeder Eintrag für das Relay wird in `ho-relay/outbox.json` geschrieben (atomar, Modus 0600), mit seinem
  Zustellzustand: queued, stored, dann das Ergebnis des Hosts. Sie übersteht einen Neustart und einen Stromausfall. Beim Start
  reiht der Pi die Journal-Einträge nach seiner Journal-Marke erneut ein; die ID macht das unschädlich.
* **Idempotentes Wiedersenden.** Die ID eines Eintrags ändert sich nie, also wird er bei doppeltem Senden nur einmal gespeichert.
  Das Relay kann ein erneutes Senden anfordern (`resend` ab einer Sequenznummer); der Pi sendet außerdem einen Eintrag erneut,
  der binnen 10 Sekunden keine Antwort bekam.
* **Der nächste Spielbericht (#451, #452).** Ein unterschriebener Spielbericht (`final`) nimmt nichts mehr an. Übernimmt der nächste
  die Verbindung (der Modus verlässt `final` oder geht von `live` zurück), geht das Spiel auf der Tafel mit ihm weiter: Seine
  Drittel und alles, was ab dann eingegeben wird, gehen dorthin, außer es ist das Spiel des unterschriebenen Spielberichts: das
  früheste, das er bekommen und in irgendeiner Form gehalten hat (übernommen, wartend oder ersetzt; eine Ablehnung wegen Final
  beweist nichts). Kein anderes Spiel geht von selbst: Ein Hupentest, ein Fehlstart oder ein Spiel auf Papier hat keinen
  Spielbericht, also bleibt, was dort eingegeben wurde, und zählt bis zur nächsten Übernahme. Es geht nur, wenn dieses Spiel
  fortgesetzt wird und weiterläuft.

  Was das Spiel auf der Tafel vor der Übernahme eingegeben hat (Tore, Strafen), geht nur, wenn es nachweislich nicht das des
  unterschriebenen Spielberichts ist, und erst, wenn es im Spiel ist: Seine Uhr läuft bei der Übernahme, oder sie startet wieder
  (oder es wird etwas anderes als ein Drittelende eingegeben). Bei stehender Uhr kann es ein Test oder ein beendetes Spiel sein; bis
  dahin wartet es und wird gezählt. Falsche Tore im Spielbericht sind schlimmer als fehlende, die angezeigt werden. Der Nachweis ist
  eines von zweien:
  * seine Spielnummer unterscheidet sich von einem Spiel, von dem der unterschriebene Spielbericht Einträge übernommen hat (ein
    zusammengeführtes Drittel beweist kein Spiel);
  * das Spiel hat erst begonnen, nachdem diese Uhr selbst den Spielbericht im Final gesehen hat: auf einer leeren Tafel oder nach
    "Neues Spiel" (eine Ersatzuhr mit eingespieltem Backup, ein spät eingetippter Code). Ein Spiel, das die Tafel ohne Nummer
    hielt (ein eingespieltes Backup), beweist so nichts.

  Was geht, in der Reihenfolge des Journals: ein Eintrag, den das Relay nie gespeichert hat (mit `final` abgelehnt oder noch nicht
  gesendet), mit seiner eigenen ID; einer, den es gespeichert und der unterschriebene Spielbericht dann abgelehnt hat
  (`superseded`, `rejected` mit `final`), mit einer neuen ID, denn eine gespeicherte ID beantwortet das Relay für immer als Duplikat
  (Korrekturen, Enden und Rücknahmen nennen ab dann die neue ID; die neuen IDs folgen aus der alten, also sendet ein Neustart oder
  Stromausfall mittendrin nichts doppelt); die Dritteleinträge als Kopien wie bisher. Eine Korrektur, deren Eintrag beim
  unterschriebenen Spielbericht geblieben ist, bleibt ebenfalls dort. Solange der Spielbericht im Final ist, wartet eine Korrektur
  oder Rücknahme eines Eintrags, den er abgelehnt hat, hier mit diesem Eintrag, damit sie nie vor ihm beim nächsten Spielbericht
  ankommt.

  Für "Spiel fortsetzen" gilt dasselbe: Ein Spiel, das bei der Übernahme auf der Tafel war, gehört zum übernehmenden Spielbericht.
  Ebenso eines, das nach einem Neustart noch nicht fortgesetzt war, wenn der Spielbericht davor bei seinem Beginn im Final war oder
  schon ein früheres Spiel hatte; war er offen und leer, als das Spiel begann, war es sein eigener. Ein Spiel, das der
  unterschriebene Spielbericht hatte, bleibt vom nächsten getrennt; was es dann einträgt, wird nicht gesendet, aber gezählt.

  Alles andere bleibt, wo es ist, und wird gezählt (`lost`, `refused`): Der Relay-Chip im Panel zeigt zuerst eine Marke mit der
  Anzahl ("!3"), bei jeder Breite, und den Hinweis als Anfang seiner Zeile. Nicht gezählt wird, was nur das unterschriebene Spiel
  abschließt (sein Drittelende, ein wieder geöffnetes Drittel, eine gelöschte Strafe), und kein Drittel eines Spiels, das nicht auf
  der Tafel ist (ein Fehlstart). Die Spielinfo (tk.v3) nennt den Spielbericht: Ein anderer im selben Spiel hat die
  Verbindung übernommen, während diese Uhr weg war, also beweist das vorher Bestätigte nichts; ohne sie ist eine solche Übernahme
  nicht zu sehen. Die Spielinfo kommt nach dem Modus, also wird eine Übernahme nach einem Ausfall mit dem entschieden, was diese
  Uhr vorher wusste.

  `final` und danach `live` kann derselbe Spielbericht sein, wieder geöffnet (eine zurückgezogene Unterschrift), oder der nächste,
  schon live. Dann gehen nur die Drittelkopien wie bisher; der Rest wartet, als Final abgelehnt, und wird gezählt. Ebenso ein
  Ergebnis, das erst jetzt kommt (die Verbindung fiel über die Unterschrift: ein Eintrag von Spiel 2, den der unterschriebene
  Spielbericht spät als Final ablehnt), und jede Korrektur, jedes Ende und jede Rücknahme, die etwas Wartendes nennt, gleich in
  welchem Zustand es ist. Nennt die Spielinfo einen anderen Spielbericht, geht er, jeder Eintrag vor dem, was ihn nennt; sonst
  entscheidet die nächste Übernahme über ihn wie über alles, was der unterschriebene Spielbericht abgelehnt hat.

  Die Outbox-Datei bleibt über ein zweitägiges Turnier klein: Bei jeder Übernahme verlässt sie, was Spielberichte vor zwei
  Übernahmen übernommen oder zusammengeführt haben (nur zusammen mit allem, was darauf verweist oder worauf es verweist); ein Eintrag je
  Spielnummer bleibt. Nichts, was abgelehnt ist, wartet oder noch keine Antwort hat, verlässt sie. Bei mehreren Feldern gehen nur die Dritteleinträge, entschieden wie bisher, und ein Feld im `final` setzt die
  Runde aus (Spezifikation 2.9.6). Ein Relay ohne die Nummer bekommt, was e3a05e07 gesendet hat, wo der Nachweis die Nummer
  bräuchte (zwei Spiele in einer Journal-Epoche), die Drittel des Spiels auf der Tafel auch in einer Pause, und der Rest wird
  angezeigt.
* **Flusskontrolle.** Höchstens 4 Einträge unterwegs, getaktet mit 4 Frames pro Sekunde (das Relay erlaubt einen Burst von 5 und 5
  pro Sekunde). Ein Frame hat höchstens 4096 Bytes.
* **Wiederverbinden.** Nach einem Abbruch verbindet sich der Pi mit einem Backoff von 1, 2, 5, 10, dann 30 Sekunden neu. Eine
  Verbindung, die eine Minute stand, startet den Backoff von vorn. Nach einem endgültigen Schließen (beendet, durch einen anderen
  Socket ersetzt, Tagesbudget, schlechter Token, weg) verbindet er sich nicht neu; drei Welcomes, die einen anderen Link nennen,
  parken den Link, bis er neu gekoppelt wird.
* **Abgleich.** Das `welcome` jeder Verbindung sagt, in welcher Epoche das Relay ist und wie seine letzte Sequenznummer lautet.
  Der Pi nummeriert seine wartenden Einträge so um, dass sie genau dort anschließen, wo das Relay steht, ohne einen zu verlieren,
  sendet dann den Anker erneut und fragt die verpassten Ergebnisse ab (`pull`, in Seiten zu 25).
* **Die StadionUhr-Zeit gewinnt.** Die Spielzeit lebt auf der StadionUhr. Das Relay hat keine Nachricht, die die Uhr des Pi setzt;
  es bestätigt nur und meldet Ergebnisse. hockey-online folgt dem Anker und den Einträgen, die der Pi sendet, und wo der Host
  einen Eintrag zusammenführt oder ersetzt, zeigt der Pi dieses Ergebnis, ändert aber seine eigene Uhr deswegen nie.
* **Uhrensynchronisation.** Der Pi pingt das Relay (fünf Pings im Abstand von einer Sekunde, dann alle 30 Sekunden) und schätzt
  die Serverzeit mit der kleinsten Laufzeit der letzten acht Messungen. Ein Anker wird mit dieser Schätzung auf die Serverzeit
  projiziert und muss innerhalb von 2 Sekunden der Relay-Zeit liegen; lehnt das Relay ihn ab, misst der Pi erneut und versucht es noch einmal.

### Ablauf eines Spiels

```mermaid
sequenceDiagram
    participant Sc as Spielführer-App (hockey-online)
    participant R as Relay
    participant P as StadionUhr
    participant Pub as hockey-online öffentliche Routen
    participant Op as Zeitnehmer (Panel)
    Note over Sc,P: Koppeln
    Sc->>R: Link-Code anfordern
    R-->>Sc: Code XXXX-XXXX (10 Minuten, einmal)
    Sc-->>Op: Spielführer liest den Code vor
    Op->>P: Code im HockeyOnline-Blatt eintippen
    P->>R: Code einlösen
    R-->>P: Link-ID und Token
    P->>R: WebSocket mit Token
    R-->>P: welcome (Epoche, letzte seq, Modus, Spielführer online)
    P->>R: ping und pong (Uhrensynchronisation)
    P->>R: Anker (Uhr gestoppt, 0:00)
    Note over P,Pub: Lesekanal (HTTPS GET)
    P->>Pub: Teams, Farben, Wappen, Aufstellungen, Live-Ereignisse
    Pub-->>P: Spieldaten
    Note over Op,Sc: Live-Spiel
    Op->>P: Uhr starten
    P->>R: Anker (läuft, Spielsekunden)
    P->>R: Eintrag period.start (id, epoch, seq, period, gs)
    R-->>P: ack stored
    R-->>P: Ergebnis applied
    Op->>P: Tor, Strafe, Auszeit, Torhüterwechsel
    P->>P: Journalzeile mit Spielsekunden
    Op->>P: Uhr stoppen
    P->>R: Anker (gestoppt, letzter Stopp)
    Note over P,R: Verbindung bricht ab
    P-xR: Socket schließt
    P->>R: Wiederverbinden nach 1 s
    R-->>P: welcome (Epoche, letzte seq)
    P->>R: umnummerierte Einträge und der Anker erneut
    P->>R: Ergebnisse ab der letzten seq abfragen
    R-->>P: Ergebnisse
    Note over Op,Sc: Spielende
    Op->>P: Drittelende, Spiel beenden
    P->>R: Eintrag period.end (id, epoch, seq, period, gs)
    R-->>P: ack stored, Ergebnis applied
    R-->>P: Modus final
    P->>R: trennen (Stadionuhr trennen)
    R-->>P: ended
```

### Testspiele

Das HockeyOnline-Blatt kann auch ein **Testspiel** von hockey-online verknüpfen, und das Panel hat einen Übungsmodus ("Übung").
Testspiele nutzen das Relay genauso, aber ihr Journal und ihre Spielkopie werden gelöscht, wenn der Test endet, sodass ein
Test nie eine Spur in einem echten Spiel hinterlässt. Eine Übung hat mit einem Spielbericht nichts zu tun: Solange eine auf der
Tafel ist, geht auf keiner Verbindung ein Eintrag, ein Uhr-Anker oder ein `clock-info` raus, mit einem Feld oder
mehreren (#441); die Verbindung geht mit dem Spiel danach weiter.

Eine Übung wird nie automatisch gespeichert: solange eine auf der Tafel ist, bleibt `game.json` Byte für Byte, wie es ist. Ein
echtes Spiel, das auf "Spiel fortsetzen" wartet, übersteht also die Übung, ihr Ende, einen Neustart oder einen Stromausfall
währenddessen. "Spiel fortsetzen" beendet eine noch laufende Übung und holt das echte Spiel zurück. Ein Neustart oder ein
Stromausfall beendet die Übung, mit ihrem Journal: Das Panel ist nicht mehr im Übungsmodus, und ein danach begonnenes Spiel ist
ein echtes. "Tafel nicht ansteuern" bleibt über den Neustart, den Stromausfall und "Spiel abbrechen" der Übung an (#518): Die
neue Epoche steht in dem einen Speichern, das sie beginnt, schon stumm auf der Karte, und der Journal-Zeiger sagt, dass es das
einer Übung ist (`practice_mute`, nur dann geschrieben; ein Zeiger ohne das Feld ist einer von 2.0.1 und älter).

"Tafel nicht ansteuern" endet mit genau diesen Aktionen: dem Schalter selbst; "Neues Spiel"; einem Spielmodus; Eisdisco, Freier
Lauf oder Training; einer neuen Übung; "Testspiel beenden" oder jedem anderen Ende eines
laufenden Test- oder Übungsspiels ("Spiel fortsetzen" darüber, das Verknüpfen eines hockey-online-Spiels, während es läuft).
Das einer Übung endet außerdem, wenn ein echtes Spiel fortgesetzt wird oder beginnt: "Spiel fortsetzen", "Spiel beginnen" oder
der erste Start seiner Spieluhr (Entscheidung D21 des Besitzers), egal ob die Karte den Zeiger vom Ende der Übung genommen hat.
Sonst beendet es nichts: nicht "Spiel abbrechen", nicht "Verwerfen" des Spiels auf der Tafel, kein Neustart und kein
Stromausfall, und das eigene von einem Spiel bleibt, wenn dieses Spiel fortgesetzt wird oder das nächste beginnt.
Ein "Tafel nicht ansteuern", das der Bediener von Hand setzt, während keine Übung auf der Tafel ist, ist immer das eigene des
Spiels, auch solange das Journal einer Übung, deren Ende die Karte einmal nicht genommen hat, noch das auf der Karte ist (der
Zeiger sagt es dann mit `own_mute`), und "Spiel fortsetzen", das dieses Journal unterwegs beendet, lässt es an (#541).

Nur der Neustart eines Updates bringt eine Übung als Übung zurück
([UPDATING.de.md](UPDATING.de.md#was-ein-update-macht)). Version 1.9.7 und älter hielten nicht fest, ob das Spiel eine
Übung war: Nach dem ersten Update von dort ist der Übungsmodus aus, und das Spiel auf der Tafel ist ein echtes, das wie üblich
gespeichert wird. Ein Spiel aus dieser Markierung, das nicht das gespeicherte ist, wird nicht zurückgeholt; das gespeicherte
bleibt und wird angeboten.

Auch kein anderes Spiel ersetzt ein Spiel ungefragt (#442). Jede Route, die etwas anderes auf die Tafel bringt oder das Spiel auf
der Tafel zum gespeicherten macht, ändert innerhalb des Guards (`stadionuhr/gameguard.py`): Prüfung und Änderung in einem Halten,
in der Sperrenfolge Save, Team-Bibliothek, Board, Angebote. Darunter liegt ein Netz ohne Frage: Das erste Speichern des nächsten
Spiels verschiebt ein gespieltes Spiel von `game.json` nach `game.replaced.json` (`Engine._make_room_locked`).
Welches Spiel angeboten wird, sagt eine Funktion, `Engine.offered` ([SPEC.md](SPEC.md) 4.6); Guard, Karte, Anker-Sperre und
Altersgrenze richten sich danach. `GameGuard.question()` liest es ohne 409, für einen Dialog, der noch mehr fragt. Die Teams eines
Saves liegen in `stadionuhr/gameteams.py`, ihre Wappen in `game-teams/`. Ein Zufallstest mit festen Startwerten
(`tests/test_stored_game_model_442.py`) spielt Abende mit Neustarts und Stromausfällen gegen ein eigenes Modell.
`tests/test_guarded_routes_442.py` nennt jede Route, die die Tafel erreicht; eine neue fällt dort durch, bis sie den Guard nutzt
oder sagt, warum sie keine Frage braucht.
