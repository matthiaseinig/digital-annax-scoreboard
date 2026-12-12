[English](LIGHTS.md) | Deutsch

# Licht: Daslight-Steuerung vom Pi

Der Pi schaltet das Showlicht der Halle über den Daslight-5-Laptop, zusammen mit der Musik: Bei einem Tor starten der Torsong
(die Sound-Event-Playlists, docs/SOUND.de.md) und das Torlicht aus demselben Tafel-Snapshot.

Designentscheidungen (22.11.2026):

* Der Laptop mit Daslight 5 bleibt. Der Pi ersetzt ihn **nicht**: Er ist eine weitere Fernbedienung, wie die Daslight-Remote-App
  auf den Handys. Die eigene Touch-Seite des Laptops und die Handys funktionieren wie bisher weiter und sind die Rückfallebene.
* Das Torlicht folgt der Seitenregel unten; alle Zeiten sind einstellbar; ein Hauptschalter "Licht automatisch" und ein Schalter
  pro Spiel-Preset entscheiden, ob die Regeln überhaupt laufen.
* Die Licht-Seite bietet die Einlauf-Cues, "Licht aus" und jede Touch-Taste der Live-Show. Die Hallenlicht-Taste
  (ein Shelly-Relais, nicht Daslight: Abschnitt "Hallenlicht (Shelly)") sitzt in der oberen Leiste jeder Seite (Issue #52).

Hintergrund: die Protokollanalyse der Daslight Remote, die Lichtregeln der Halle und der Daslight-Bericht vom 22.11.2026
(die Mitschnitte sind in den Tabellen unten zusammengefasst).

## Einrichtung

1. Der Pi tritt dem Hallennetz bei (WLAN oder LAN, docs/INSTALL.de.md). Er muss im **selben Subnetz** wie der Daslight-Laptop
   sein: Daslight öffnet seinen Remote-Port nur auf der eigenen Adresse im Subnetz des Clients. Eine DHCP-Reservierung
   für den Laptop erbitten (zum Beispiel 192.168.1.20, "der Hallenlaptop").
2. Daslight 5 führt die Spielshow (`20261010_erste_neu`) mit ihrer Touch-Seite aus. Keine Daslight-Einstellung muss geändert
   werden: Der Pi spricht dasselbe Protokoll wie die Handy-App. Windows fragt einmal, ob Daslight im Netzwerk erlaubt werden soll (privat).
3. Admin-Bereich > "Licht" (Admin-PIN; die Licht-Seite hat einen Link dorthin). Die Einrichtung steht nicht auf der Licht-Seite des Bedieners:
   * **Daslight-PC**: "Suchen" listet jeden Daslight, der antwortet; antippen. Oder die IP-Adresse eintippen und "Speichern".
   * **Zuordnung**: Torjubel, Tor Links, Tor Rechts, Mitte und Strafbank Heim zeigen die Touch-Taste, die sie verwenden. Ohne Auswahl wird die Rolle
     über den Namen der Taste gefunden. Eine gewählte Taste wird mit ihrer UUID und ihrem Label gespeichert; wird die Show
     mit neuen UUIDs neu gespeichert, findet das Label sie wieder. **Test** pro Rolle: schaltet die Taste ein, bestätigt es über
     Daslight und schaltet sie nach 3 s wieder aus.
   * **Einlauf-Tasten** (Konfigurationsschlüssel `scenes`, nur Admin schreibt, höchstens 12): die Tasten der Licht-Seite des Bedieners,
     in dieser Reihenfolge, jede mit eigenem Anzeigenamen, ausgewählt aus den Touch-Tasten der Show; hinzufügen, entfernen, nach oben und
     unten verschieben. Standard: eine Intro-Taste und zwei Einlauf-Tasten (über ihre Show-Namen gefunden; eine doppelte Taste mit
     Tippfehler im Namen ist kein Standard). Eine Szene findet ihre Taste über die UUID, sonst über ihren Show-Namen (nur wenn genau
     eine Taste ihn trägt). "Licht aus" ist immer dabei.
   * **Regeln und Zeiten**, **Spielmodi**: siehe unten.
4. Bediener (ohne PIN): der Hauptschalter "Licht-Automatik" (nur auf der Licht-Seite und im Spiel; nicht auf der Startseite, weil die Wahl eines Modus ein neues Spiel startet und ihn ausschaltet), der Seitenwechsel
   "Heim spielt im 1. Drittel links/rechts" pro Spiel, das Eisfeld-Bild, die Einlauf-Tasten, "Licht aus" und die
   vollständige Liste der Tasten der Show. Der Schalter ist **Opt-in pro Spiel**: Auf einer frischen
   Installation aus, und bei jedem neuen Spiel (unten) wieder ausgeschaltet, er wird also für jedes Spiel neu eingeschaltet.

Konfiguration schreiben: Jeder Schlüssel wird typgeprüft; `null` oder ein falscher Typ wird abgelehnt (400 / 422) und ändert nichts.

## Regeln

Die zwei Torlichter sind die Touch-Tasten "Tor Links" (Torende Wertach) und "Tor Rechts" (Torende Waldstr.), in Daslight dieselbe
Bank, sodass höchstens eines läuft. Links und rechts sind vom Platz des Spielführers aus gesehen.

**Strafbank Heim** (Rolle `bench_home`, Standard-Tastenname "Strafbank Heim") ist das Licht der Heim-Strafbank. Es ist
**nur manuell**: Keine Regel, kein Tor und keine Strafe schaltet es. Auf der Licht-Seite des Bedieners ist es eine kleine Lampe am nahen Eisrand,
auf halbem Weg zwischen der linken blauen Linie und der Mittellinie; ein Tipp schaltet die zugeordnete Touch-Taste ein oder aus
(über Daslight bestätigt wie die anderen Tasten), und die Lampe zeigt ihren Zustand. Ohne zugeordnete Taste bleibt die Lampe sichtbar, aber
abgedunkelt, und ein Tipp zeigt den Hinweis, welche Taste anzulegen ist; bei Daslight offline ist sie grau und ein Tipp sagt es (#245). Das Bank-Licht bleibt an, bis jemand es ausschaltet: Die Regeln, die
Aufräumaktion des Pi beim Wiederverbinden und die Grenze von drei Pi-Szenen fassen es nie an (ein Tipp auf ein leuchtendes Bank-Licht zählt nicht als Pi-Szene).
"Licht aus" schaltet es aus, wenn der Pi es eingeschaltet hat (ein Bank-Licht, das der Bediener in Daslight eingeschaltet hat, bleibt an).

| Drittel | Heim verteidigt | Heim-Torlicht | Gast-Torlicht |
| --- | --- | --- | --- |
| 1 | links | Tor Rechts | Tor Links |
| 2 | rechts | Tor Links | Tor Rechts |
| 3 | links | Tor Rechts | Tor Links |
| Verlängerung | wie Drittel 3 (Einstellung: gewechselt) | Tor Rechts | Tor Links |

* "Heim spielt im 1. Drittel rechts" dreht jede Zeile um. Allgemein: die Startseite in ungeraden Dritteln, die andere Seite in geraden;
  die Verlängerung wie das letzte reguläre Drittel oder gewechselt (Einstellung "Verlängerung"). Verlängerung ist
  `overtime.active` oder ein Drittel über der Drittelanzahl des Presets.
* **Heimtor**: "Torjubel" für die Haltezeit (Standard 8 s), dann das Torlicht des erzielten Tores bis zum nächsten
  Bully (dem nächsten Uhrstart), höchstens 60 s, dann aus. **Gasttor**: nur das Torlicht (Standard an).
* Ein neues Tor ersetzt eine laufende Sequenz (ihr Licht geht zuerst aus). Ein Bully während des Torjubels beendet alles.
  Ein zurückgenommenes Tor (Spielstand minus eins) schaltet sein Licht sofort aus.
* Keine automatischen Regeln: Hauptschalter aus; **Eisdisco** (der Eisdisco-Modus der Tafel; der öffentliche Lauf "Freier Lauf" läuft
  darin, es gibt keinen eigenen Modus); das **Penaltyschießen** (die StadionUhr zählt nur das einzelne Tor des Siegers, offene Frage
  unten); ein **ausgeschaltetes Preset** (die Celtics-Seniorenmodi DEB Standard, Bayernliga und Freundschaftsspiele nutzen das Licht seit Issue #243 standardmäßig; jeder andere Modus, auch eigene, ist aus, solange der Admin ihn nicht unter Admin > Licht > Spielmodi einschaltet; eine ausdrückliche Einstellung, an oder aus, gilt immer, und der Admin-Schalter zeigt den geltenden Stand).
* Die Sperren werden vor **jedem** automatischen Tastendruck erneut geprüft, sodass Eisdisco, das Penaltyschießen, ein ausgeschaltetes Preset oder
  der während der Torjubel-Haltezeit ausgeschaltete Hauptschalter auch das Torlicht stoppen, das darauf folgen würde.
* Einstellungen: Torjubel 1 bis 60 s (8), Obergrenze Torlicht 5 bis 300 s (60), "Heimtor: Torjubel", "Heimtor: danach Torlicht",
  "Gasttor: Torlicht", "Verlängerung" (wie das letzte Drittel oder gewechselt).
* **Heimsieg** (Issue #349, Owner 2026-12-12): Endet das Spiel mit einem Heimsieg (einmal pro Spiel, docs/SOUND.de.md "Spielende"),
  "Torjubel" für 5 s, dann aus; danach kein Torlicht. Nur mit "Heimtor: Torjubel" an und denselben Sperren wie bei einem Tor (also nicht
  mehr, sobald die Tafel nach dem Spiel die Uhrzeit zeigt: mit einer Nachspiel-Verzögerung von 0 gibt es kein Siegeslicht). Ein Torjubel,
  der von einem Sudden-Death- oder Penaltytor desselben Moments schon läuft, bleibt an und endet 5 s nach dem Spielende. Niederlage oder
  Unentschieden schalten nichts.
* Strafen, Auszeiten und Pausen schalten nichts: Die Show hat dafür keine Touch-Taste (offene
  Fragen).

### Gemerkte Szene pro Modus (angeboten, nie gedrückt)

Jeder Modus (Eisdisco, Freier Lauf, Eiskunstlauf, jeder Spielmodus) merkt sich die Szenen-Taste der Licht-Seite, die der Bediener zuletzt eingeschaltet hat
(Konfiguration `mode_memory`, `scene`, Issue #20). Das Starten des Modus drückt sie nie: Das Panel bietet einen Tipp "Licht wie letztes Mal:
<Szene>" auf der Seite des Modus an, ausgeblendet, solange Daslight offline ist, die Szene aus der Show verschwunden oder schon an ist. Das hält die Opt-in-Regel
unten und die Regel der Gedächtnisfunktion pro Modus ein.

### Opt-in pro Spiel

Designentscheidung: Die Lichtautomatik wird vom Bediener pro Spiel eingeschaltet.

* "Licht automatisch" ist auf einer frischen Installation aus (`lights-settings.json` fehlt: `auto` false).
* Ein **neues Spiel** schaltet ihn aus und beendet eine laufende Torsequenz (ihr Licht geht aus; nur die eigenen Tasten des Pi werden
  geschaltet, eine von der Licht-Seite gestartete Einlauf-Szene läuft weiter). Ein neues Spiel ist ein ausdrückliches Signal, nie
  von der Tafel abgelesen: Die Endpunkte, die eines starten, rufen `LightService.new_game()` auf, nämlich "Neues Spiel"
  (`POST /api/reset`) und eine Preset-Wahl (`POST /api/preset`, die die Tafel zurücksetzt). Der Schalter geht sofort im
  Request aus (Einstellungssperre und ein kleiner Dateischreibzugriff, nie ein Daslight-Roundtrip); der Licht-Worker beendet die
  Sequenz bei seinem nächsten Schritt.
* Kein neues Spiel, der Schalter bleibt, wie er war: ein Drittelwechsel, eine auf 0:00 zurückkorrigierte Uhr (ein Fehlstart), ein
  vor dem Bully auf 0 korrigiertes Tor, Eisdisco und Freier Lauf (Betreten oder Verlassen), ein Neustart des Pi oder des
  Dienstes (der gespeicherte Schalter bleibt, auch wenn die erste Tafel nach dem Start eine frische ist) und
  "Spiel wiederherstellen" (`POST /api/game/restore`). Wird er vor dem ersten Bully des neuen Spiels eingeschaltet, bleibt er
  für dieses Spiel an.
* Warum kein Rückschluss von der Tafel: Die Tafel hat keine Spiel-ID, und eine zurückgesetzte Tafel, eine korrigierte Tafel und die Tafel vor einer
  Wiederherstellung sehen gleich aus (die ersten beiden Entwürfe schlossen es aus der Form der Tafel und wurden zweimal verworfen: einmal
  ließen die Strafenzeilen des echten Snapshots die Erkennung nie auslösen, und eine funktionierende hätte bei einem Fehlstart ausgeschaltet).
* Daslight nicht verbunden: Es passiert nichts, stillschweigend. Kein Tastendruck, nichts in der Warteschlange und nichts, was nach dem
  Wiederverbinden nachgeholt wird, kein Fehler außer dem Status (Verbindungs-Chip und der Zähler übersprungener Licht-Ereignisse).

### Musik und Licht zusammen

Der Sound-Prozess und der Licht-Worker führen beide denselben `EventDetector` (stadionuhr/sound/events.py) auf denselben
Snapshots aus, die die Engine veröffentlicht, sodass der Torsong und das Torlicht aus einem Snapshot starten, unabhängig voneinander: Ein
fehlender Laptop verzögert nie den Song, und MUSIK STOPP (die Soundsperre) fasst das Licht nicht an. Das Licht behält seinen
eigenen Schalter ("Licht automatisch"); die Semantik der Soundsperre bleibt unverändert.

### Licht-Check (Issue #243)

Vor der Eisdisco und vor „Spiel beginnen“ (wenn ein Daslight-PC eingerichtet ist und der Spielmodus das Licht nutzt: Schalter des Admins je Modus, sonst die Celtics-Seniorenmodi DEB Standard, Bayernliga und Freundschaftsspiele, nicht Nachwuchs, Hobby, Training; egal ob die Licht-Automatik an ist) öffnet sich eine Checkliste (`lightcheck.js`). Sie blockiert nie: „Starten“ geht immer, „Starten“ schaltet die Licht-Automatik für dieses Spiel ein (die Eisdisco startet einfach), „Ohne Licht starten“ lässt sie aus. Ohne eingerichteten Daslight-PC öffnet sich nichts. Die Schaltfläche „Eisdisco“ der Eismeister-Seite startet dieselbe Prüfung (#285); das Trainerhandy kann die Eisdisco nicht starten (nur Training, Freier Lauf, Eiskunstlauf) und braucht sie nicht. Die Prüfung läuft nur im Browser: der Server erzwingt sie nicht, sie blockiert ja nie. Auf der Licht-Seite startet die Schaltfläche „Licht-Check“ dieselbe Liste, ohne etwas zu starten.

1. Daslight-PC an und Daslight geöffnet: verbunden, sonst der Hinweis der Diagnose („Zuerst Daslight neu starten“).
2. Richtige Show geladen: geladener Show-Name gegen den erwarteten (`expected_show`, Admin-Einstellung je Modus, Standard `20261010_erste_neu` für Spiele und `Eisdisco`). Groß-/Kleinschreibung, „.dvc“ und ein „*“ am Ende zählen nicht (`rules.show_matches`). Bei einer falschen Show steht, welche geladen ist und welche erwartet wird; meldet Daslight keinen Show-Namen, ist der Schritt „nicht prüfbar“, nie ein Fehler. `/api/light/status` liefert es als `show_check`.
3. Schaltflächen gefunden: ein Spiel prüft Torjubel, Tor Links, Tor Rechts, Mitte und Strafbank Heim; die Eisdisco die Rollen mit gewählter Schaltfläche. Fehlende bekommen den Hinweis der Zuordnung.
4. Kurzer Test: „Licht testen“ schaltet eine gefundene Schaltfläche an und nach etwa 2 s wieder aus, über den normalen Druck-Weg (`POST /api/light/press`); im Testmodus ist er gesperrt wie die anderen sendenden Tasten. „Licht geht“ hakt den Schritt ab.

## Sicherheit

* **Der Pi ist nie die einzige Steuerung.** Der Laptop und die Handys arbeiten parallel; der letzte Tastendruck gewinnt.
* **Besitz.** Der Pi schaltet nur Tasten aus, die er selbst eingeschaltet hat (die Menge steht in `lights-owned.json`, also
  auch nach einem Pi-Neustart). Zeigt Daslight eine solche Taste als aus (der Bediener hat sie ausgeschaltet), gibt der Pi sie auf
  und fasst sie nicht wieder an. "Licht aus" schaltet genau die Tasten des Pi aus, nie die des Bedieners.
* **Die Szene des Bedieners wird nie übernommen.** Direkt vor jedem automatischen Einschalten liest der Licht-Worker
  `show.json` erneut (ein Roundtrip, die Socket-Timeouts des Treibers); ein fehlgeschlagenes Neulesen gilt als offline, und nichts wird
  gedrückt. Eine Taste, die der frische Zustand als an meldet (vom Laptop oder einem Handy), wird von den Regeln nicht gedrückt und nicht
  übernommen, auch wenn der Bediener sie einen Moment vor Ende der Torjubel-Haltezeit innerhalb des 3-s-Poll-Fensters eingeschaltet hat:
  Ein Heimtor, während der Bediener "Tor Rechts" oder "Torjubel" laufen lässt, lässt es in Ruhe, und der Bully oder das Ende
  der Haltezeit schaltet es nicht aus. Ein manuelles
  `POST /api/light/press {on: true}` auf eine bereits eingeschaltete Taste wird gesendet, macht sie aber ebenfalls nicht zur Taste des Pi.
* **Torlicht-Bank.** "Tor Links" und "Tor Rechts" teilen sich eine Bank: Schaltet man eines ein, schaltet Daslight das andere aus.
  Solange das Torlicht des Bedieners an ist (am selben Neulesen beurteilt), schaltet kein automatischer Tastendruck das andere Tor ein (das
  Licht des Bedieners gewinnt; das Überspringen wird protokolliert). Das eigene Torlicht des Pi wird ersetzt, wie die Regeln es sagen.
* **Bekannter Kompromiss: Besitz über einen toten Winkel.** Der Pi sieht Daslight nur über den 3-s-Poll (Pushes wurden
  nie beobachtet). Schaltet der Bediener eine Pi-eigene Taste innerhalb eines Poll-Fensters aus und wieder ein, oder während der
  Pi offline ist oder neu startet, kann der Pi das nicht erkennen und behandelt sie weiter als seine eigene: Er schaltet sie am Ende
  der Sequenz oder in der Aufräumaktion beim Wiederverbinden aus. Bewusst so belassen: Würde der Besitz nach jeder Offline-Lücke aufgegeben, bliebe
  eine Pi-Szene (auch das Stroboskop "Torjubel Neu") nach einem Netzwerkaussetzer für immer an, was die Aufräumaktion beim Wiederverbinden
  verhindern soll (ein eingeschalteter Toggle läuft ewig). Weiterhin offen.
* **Nie zu spät.** Ein Tor, das nicht binnen 2 s nach seinem Snapshot beleuchtet werden kann oder das ankam, während Daslight nicht
  verbunden war, wird verworfen und gezählt ("N Licht-Ereignisse ausgelassen"); es wird nie später nachgeholt, auch nicht nach einem
  Wiederverbinden ("Neu verbinden" eingeschlossen). "Neu verbinden" und eine neue Daslight-Adresse beenden eine laufende Torsequenz, wie
  es das Offline-Gehen tut: kein Torlicht nach der Haltezeit aus der nächsten Sitzung; der Torjubel des Pi und jede andere Pi-eigene Szene, etwa eine von der Licht-Seite gestartete Einlauf-Szene, geht in der Aufräumaktion
  nach dem Verbinden aus. Das Alter wird direkt vor jedem Tastendruck von der Uhr genommen, nicht einmal pro Worker-Schritt, sodass ein langsames
  Wiederverbinden oder ein blockiertes Senden davor mitzählt. Das Torlicht nach dem Torjubel unterliegt derselben
  Regel gegenüber dem Ende der Haltezeit: Ein Worker, der mehr als 2 s zu spät ist, verwirft es und beendet die Sequenz. Ausschalten ist
  nie "zu spät".
* **Offline.** Keine Antwort innerhalb der Socket-Timeouts: Status "Daslight nicht erreichbar", eine Warnung auf der Licht-Seite,
  das Symbol der Spiel-Seite wird gelb. Wiederverbinden alle 3 s in der ersten Minute, danach alle 15 s. Nach dem Wiederverbinden schaltet der
  Pi nur das aus, was er eingeschaltet hatte und Daslight noch als an zeigt (ein eingeschalteter Toggle läuft ewig).
* **Isolation.** Der Engine-Listener hängt den Snapshot nur an eine begrenzte Warteschlange (64) an und weckt den Worker: keine Sperre,
  kein I/O. Ein Worker-Thread erledigt alles andere, mit Socket-Timeouts von 1 bis 3 s. Ein Worker, der zurückfällt, lässt den
  Detektor neu synchronisieren (kein Raten). Nichts davon kann die Tafel, die Uhr oder den Sound blockieren.
* **Grenzen.** Höchstens 3 Pi-eigene Szenen für automatische Tastendrücke (der DVC FUN kann Daslight im Express-Modus laufen lassen, der
  bei 4 warnt), höchstens 10 Tastendrücke pro Sekunde. Das Ausschalten einer der eigenen Szenen des Pi ist von dieser Grenze ausgenommen
  (ein abgelehntes Ausschalten wird nicht wiederholt, die Szene bliebe also an).
* **Photosensitivität.** "Torjubel Neu" ist ein Stroboskop (Curve FX Strobe, Moving Heads auf Strobe 255). Die Haltezeit kurz halten;
  der Verein bestätigt, dass es für Zuschauer vertretbar ist (offene Frage).
* **Tests verlassen nie die Maschine.** Der Simulator bindet nur 127.0.0.1; jeder Test läuft darauf an ephemeren
  Ports. Die Erkennung in echten Netzen läuft nur über das "Suchen" des Admins und das Hallentest-CLI.

## Protokoll (Daslight Remote, "Touch")

Portiert aus dem Daslight-Analysewerkzeug von hockey-online (Codecs, Sitzung, Drücken
dann Bestätigen). Die Golden-Tests verwenden die am 18.10.2026 in der Halle mitgeschnittenen Bytes (`tests/fixtures/daslight/`).

| Fakt | Umgesetzt in | Beleg |
| --- | --- | --- |
| Probe an UDP 2430: `Daslight`, u16 0, u32 LE 18 (14 Bytes), wie die Handy-App sie sendet | `touch.build_probe` | durch Mitschnitt bestätigt (Probe der Handy-App, Byte für Byte) |
| Bytes 8-9 der Probe werden ignoriert (das `C8 00` des Analysewerkzeugs wurde ebenfalls beantwortet) | | durch Mitschnitt bestätigt |
| Antwort: 58 Bytes, `Daslight`, u16 0x00C9, Name bei 10..20 (10 Bytes), TCP-Port bei 56 | `touch.parse_discovery` | durch Mitschnitt bestätigt (Namensfeld und Port 2431; der PC-Name im mitgeschnittenen Frame wurde durch `DAYSLIGHT1` ersetzt) |
| Die Antwort geht an die Adresse und den Quellport des Absenders | `driver.probe`, `discover` | abgeleitet (Disassembly) |
| Daslight öffnet TCP 2431 für einen Client erst nach dessen Probe; der Pi verbindet sich auch, wenn die Antwort verloren geht | `TouchDriver.connect` | abgeleitet (Disassembly); der Simulator erzwingt es |
| TCP-Frame: 48-Byte-Header, `Daslight`, Opcode 0x1F Anfrage / 0x20 Antwort, 32-Byte-Name, Byte 42 "more", u16 Länge bei 44 | `touch.build_request`, `FrameAssembler` | durch Mitschnitt bestätigt (Anfrage und die 7623/7624-Byte-Antworten in 1 und 3 Segmenten) |
| `show.json`: Seiten, Controls mit `uuid`, `label`, `type: button`, `mode: toggle`, `state: "on"/"off"`, Rasterposition | `touch.buttons` | durch Mitschnitt bestätigt (Hallenshow, 7 Tasten) |
| Qt-JSON-Stil (4 Leerzeichen, sortierte Schlüssel, abschließender Zeilenumbruch) | Simulator | durch Mitschnitt bestätigt (der Simulator reproduziert die mitgeschnittene Datei Byte für Byte) |
| Drücken: `update.json` mit kompaktem `{"controls":[{"uuid":...,"state":"on"}]}`, Wertstil aus der Show übernommen | `touch.build_button_update` | **abgeleitet**: nie in der Halle erprobt |
| Daslight pusht `update.json` bei Änderungen | angewendet, wenn sie eintrifft | **abgeleitet, nicht beobachtet** (keine in etwa 95 Minuten); deshalb wird der Zustand gepollt |
| Poll von `show.json` (alle 3 s), ein Drücken durch Neulesen 0,8 s später bestätigen | `LightService._poll` | Muster aus Analysewerkzeug 1.2.3 (5 s Poll, 0,8 s Bestätigung) |
| Keep-alive: die Probe erneut alle 20 s | `TouchDriver.keepalive` | wie die offizielle App und das Analysewerkzeug; ob Daslight es braucht, ist unbekannt |
| Keine Authentifizierung, keine Verschlüsselung | | durch Mitschnitt bestätigt |

### show.json-Varianten (Issue #236)

Daslights `QDasJsonControl::writeShow` kennt zwei Ausgabestile. Remote-JSON Version 1 und 2 (der Mitschnitt aus der Halle,
und der einzige Stil, den der analysierte Build 25.0905.165.111 nutzt: `initServer` legt ihn mit 2 an, und nichts ruft
`setRemoteVersion` auf) schreiben `uuid` und `state`; Version 3 schreibt `uid` statt `uuid` und `stateBoolean` statt `state`
(der Zweig bei 0x10035ebb9). `update.json` liest Daslight in jeder Version über `uuid`. Der Pi liest beide Stile und drückt mit
`uuid` und dem Zustandsschlüssel der Show. Der Typ wird ohne Groß- und Kleinschreibung verglichen. Seiten und Bedienelemente
sind im Programm eine flache Liste (`generateShowFile` geht die Seiten durch, dann ihre Bedienelemente); verschachtelte
Bedienelemente werden daher nicht als Schaltflächen gelesen, die Diagnose zählt sie aber (`outside`, Problem `format`), damit ein
neues Format sichtbar wird statt einer leeren Liste. Große Antworten (über 64 KiB, mehrere Teile, beliebige TCP-Segmente) werden
zusammengesetzt (Tests).

Daslight meldet keine eigene Version: die Antwort auf die Suche enthält nur PC-Namen und TCP-Port, show.json Projektname,
Geräte und Seiten. Die Diagnose zeigt daher den JSON-Stil, keine Daslight-Version.

### Diagnose und Mitschnitt (Admin > Licht, Issue #236)

Die Daslight-Karte zeigt die Verbindung und, wenn sie nicht steht, den Grund (den Fehler des Treibers, zum Beispiel "keine
Antwort auf show.json"). Verbunden listet sie, was Daslight meldet: PC-Name und Adresse, den Shownamen, die Touch-Seiten, die
Bedienelemente nach Typ, die Touch-Schaltflächen und den JSON-Stil (`diag` in `GET /api/light/status`). Steht die Verbindung,
kommt aber keine Schaltfläche zurück, sagt ein Hinweis auf Deutsch, was zu tun ist: zuerst Daslight neu starten, dann die
TOUCH-Seite prüfen (Schaltflächen mit Szenen verknüpft, Show gespeichert). Gleichnamige Schaltflächen (die zwei "Schaltfläche"
der Eisdisco-Show) bekommen einen eigenen Hinweis, und jede Rolle, deren Schaltfläche der laufenden Show fehlt, nennt die
Schaltfläche, die auf der TOUCH-Seite anzulegen ist. Die Auswahllisten der Zuordnung tragen die Überschrift "Schaltflächen der
TOUCH-Seite in Daslight (live)": sie kommen aus Daslight, auf dem Pi wird nur die Wahl gespeichert. Der Seitenname einer
Schaltfläche steht nur dabei, wenn die Show mehr als eine Touch-Seite hat; die Seite der Halle heißt in Daslight wirklich
"Seite 2 (2)".

"Mitschnitt herunterladen" (`GET /api/light/capture`, Admin) lädt eine JSON-Datei mit den letzten Antworten auf die Suche, der
Probe-Antwort der Sitzung und der letzten show.json genau so, wie Daslight sie geschickt hat (als Text, als Base64 nur, wenn sie kein
UTF-8 ist; Bytezahl, Teile, SHA-256), dazu die daraus gelesene Diagnose. Sie bleibt auch erhalten, wenn die Sitzung scheiterte
(eine unlesbare show.json). Der Pi hält höchstens 4 MiB an Antworten im Zusammensetzen, alle Teildateien und ungelesenen Bytes
zusammen (die Hallenshow hat 7,6 KB), setzt höchstens 4 Dateien gleichzeitig zusammen und behält nur `show.json` und
`update.json` (Frames anderer Namen verwirft er): eine Gegenstelle, die immer weiter "more"-Frames schickt, unter einem Namen
oder vielen, wird mit "Daslight schickt eine zu große Antwort" getrennt, und nichts über dieser Größe
wird aufbewahrt.
Nichts Geheimes ist darin: Daslight hat keine Anmeldung, und keine Einstellung, PIN, kein Token und nichts vom Shelly ist enthalten.

Zuordnung über Shows hinweg: eine Rolle wird mit der gewählten uuid und ihrem Namen gespeichert. Eine andere Show (die
Eisdisco-Show) ändert sie nicht: dort ist die Rolle "fehlt", außer die Show hat genau eine Schaltfläche gleichen Namens, und
zurück in der Spielshow findet die gespeicherte uuid sie wieder (getestet).

### Treiber

`stadionuhr/lights/driver.py` definiert die Schnittstelle, die jeder Treiber umsetzt (`connect`, `close`, `buttons`, `refresh`,
`press`, `keepalive`, `connected`, `project`, `remote_name`). `TouchDriver` ist heute der einzige. Ein OSC-Treiber
(Daslights OSC-Eingang auf UDP 7000, gelernte Adressen, optionales Feedback auf 7001) passt in dieselbe Schnittstelle: IDs werden zu
OSC-Adressen, `press` sendet 1.0 oder 0.0, `buttons` kommt aus den konfigurierten Adressen, Bestätigung braucht OSC-Feedback.
Der Dienst bezieht den Treiber aus einer Factory, ihn hinzuzufügen ist also eine Einstellungsänderung, kein Neuschreiben.

## API

Gleiche Rollen wie im Rest (`stadionuhr/api_light.py`). Fehler: `{"detail": {"code", "message"}}`.

| Route | Rolle | Was |
| --- | --- | --- |
| `GET /api/light/status` | Bediener | Verbindung, Show, Tasten mit Zustand und Besitz, Rollen, Seitenansicht, laufende Sequenz, Zähler |
| `GET /api/light/buttons` | Bediener | die Touch-Tasten der Live-Show |
| `POST /api/light/press` `{uuid}` oder `{role}`, optional `on` (Standard: umschalten) | Bediener | drücken, auf die Bestätigung von Daslight warten (`confirmed` / `unconfirmed`) |
| `POST /api/light/off` | Bediener | alles ausschalten, was der Pi eingeschaltet hat |
| `POST /api/light/reconnect` | Bediener | jetzt neu verbinden |
| `GET /api/light/config` | Bediener | die Einstellungen |
| `PUT /api/light/config` | Bediener: `auto`, `home_starts_left`; Admin: `pc`, `mapping`, `times`, `ot_side`, `home_celebration`, `home_goal_light`, `guest_goal_light`, `presets`, `scenes`, `entrance` (der Vorspiel-Einlauf: `song`, `scene`, `hall_off`), `shelly` (`host`, `gen`, `channel`, nur schreibbares `password`) | Einstellungen ändern (`times` nehmen nur JSON-Zahlen: "9" und true werden abgelehnt); solange ein Shelly-Passwort gesetzt ist, ändern sich `shelly.host` und `shelly.gen` nur im per PIN entsperrten Admin-Bereich (403 `shelly_needs_session` für einen API-Token) |
| `POST /api/light/discover` | Admin | die lokalen Netze abtasten, die antwortenden Daslight-PCs auflisten |
| `GET /api/light/capture` | Admin | den Mitschnitt laden: rohe Such- und Probe-Antworten, show.json Byte für Byte, Diagnose |
| `POST /api/light/test` `{role}` | Admin | die Taste der Rolle ein, bestätigen, nach 3 s aus |
| `POST /api/light/hall` `{on: true|false}` | Bediener | das Hallenlicht (Shelly) schalten; 409 `shelly_unconfigured`, 503 `shelly_unreachable` / `shelly_busy`, 502 `shelly_auth` / `shelly_bad_response` / `shelly_not_local` |
| `POST /api/light/hall/test` | Admin | den Shelly jetzt lesen (erreichbar, Login, Generation, Kanal); schaltet nichts; `ok`, `state` |
| `GET /api/light/hall` | Bediener | das Hallenlicht allein (`configured`, `state`, `live`); wie der Status zwischengespeichert |
| `POST /api/light/hall/webhook` | Admin | ein neues Webhook-Geheimnis; antwortet einmal mit der vollen URL für den Shelly (`url`, `path`); die alte URL funktioniert nicht mehr; 409 `shelly_unconfigured` |
| `DELETE /api/light/hall/webhook` | Admin | das Webhook-Geheimnis entfernen |
| `GET` oder `POST /api/light/hall/hook/<secret>` | keine (der Shelly) | der Webhook des Shelly: 202 angenommen, 403 `hook_refused`, 429 `hook_limited`; siehe "Webhook vom Shelly" |

Der Engine-Zustand trägt ein kleines `lights`-Objekt (`configured`, `connection`, `auto`, `block`, `owned`, `warning`)
für das Symbol der Spiel-Seite und `hall_light` (`configured`, `state`: `on`, `off`, `unreachable`, `unknown` oder
`unconfigured`, `live`) für die Hallenlicht-Tasten: der zuletzt bekannte Zustand, keine Anfrage ans Relais. Die Konfigurationsantwort
trägt `hall_hook` (`set`, `live`, `age_s`), nie das Geheimnis. Dateien im Datenordner: `lights-settings.json`, `lights-owned.json` (keine Geheimnisse).

## Entwicklung: Simulator und `serve --mock`

`stadionuhr/lights/sim.py` ist eine Python-Portierung des Touch-Simulators von hockey-online: Erkennung plus TCP auf **nur 127.0.0.1**,
die Touch-Seite der Halle, angewendetes `update.json`, optionale Pushes und Fehlerschalter (`refuse`, `stall`,
`ignore_presses`, `mute_udp`, `drop_clients()`, `set_state()` für einen Tastendruck des Bedieners, `set_project()`,
`remove_button()`).

* `python -m stadionuhr serve --mock` startet ihn auf ephemeren Loopback-Ports und richtet den Licht-Dienst darauf; die
  Licht-Seite sagt "Simulator". Nichts verlässt die Maschine.
* Shows: `--show rink` (Standard), `--show eisdisco` (eine Seite, zwei Schaltflächen namens "Schaltfläche", die keine Szene
  starten, wie Eisdisco.dvc), `--show empty` (eine Touch-Seite ohne Bedienelemente) oder eine show.json-Datei;
  `--json-version 3` liefert Daslights Stil der Version 3. In Tests wechselt `set_show()` die geladene Show.
* Von Hand: `python -m stadionuhr.lights.sim --discovery-port 12430 --tcp-port 12431`, dann
  `python3 tools/daslight_rink_test.py --host 127.0.0.1 --discovery-port 12430 --tcp-port 12431 --button Torjubel --press`.

Tests: `tests/test_lights_codec.py` (Golden-Bytes), `test_lights_driver.py` (Sitzung, Bestätigung, Fehler),
`test_lights_rules.py` (alle Drittel, Verlängerung, Heim und Gast, Wechsel, Obergrenze, Presets), `test_lights_service.py` (Fake-Uhr
gegen den Simulator: Zeitverläufe, Bully-Abbruch, Offline-Verwerfen, Zu-spät-Verwerfen, Aufräumen beim Wiederverbinden, Besitz, die Szenen des Bedieners
und die Torlicht-Bank, Sperren während der Haltezeit, Ratenbegrenzung, Opt-in pro Spiel, Isolation),
`test_lights_api.py` (Rollen, Validierung, der volle Weg durch den Worker), `test_lights_shelly.py` (der Shelly gegen einen strikten Fake auf 127.0.0.1: beide Generationen, Logins und das Digest-Downgrade, die 2,5-s-Frist, Wiederholung, DNS, Adressprüfungen, Sperr-Timeout, Cache, Umgang mit dem Geheimnis, die Regeln zum Host-Wechsel, das gemeinsame Schreiben von Passwort und Einstellungen), `test_lights_hallhook.py` (der Webhook: Absenderadresse, Geheimnis, Weiterleitungs-Header, Ratenbegrenzung, das frische Lesen, der Zustands-Push, Polling-Stopp, das Geheimnis wird nie gespeichert oder protokolliert, Testen liest nur), `test_hall_ui.py` und `hall_button_check.mjs` (die Hallenlicht-Taste in der oberen Leiste und ihre Poll-Regel), `test_lights_rink_cli.py`.

## Hallenlicht (Shelly)

Designentscheidung: Das Hallenlicht ist ein eigener Wandschalter in der Sprecherkabine, also **keine** Daslight-Rolle
mehr (die alte Rolle `hall_light` und ihre Zuordnung sind weg; eine alte Zuordnung in einer Einstellungsdatei wird beim Laden verworfen).
Ein Shelly-Relais hinter diesem Schalter wird über das Hallennetz gesteuert, nur lokales HTTP, keine Cloud, kein Konto, kein
Abo: **Kosten 0 EUR**, und nichts zu bezahlen oder zu verlängern.

* Einstellungen (Admin, Licht, "Hallenlicht (Shelly)"; Admin-Schlüssel von `PUT /api/light/config`, Schlüssel `shelly`): `host` (Design-
  entscheidung vom Abend des 23.11.2026: die **feste IP-Adresse des Shelly**, vom Verein eingetragen; es gibt keine Suche oder
  Erkennung. Die API nimmt auch einen einfachen Hostnamen, aber der Webhook braucht die IP. Nie eine URL: kein `http://`, kein Port, kein Pfad; nur RFC 1918, Link-Local
  169.254/16 und Loopback zählen als LAN, alles andere, `0.0.0.0/8`, `240/4`, `198.18/15`, `100.64/10` und die
  Dokumentationsbereiche eingeschlossen, wird abgelehnt), `gen`
  (1 = Gen1 wie Shelly 1 oder 1PM, 2 = Plus, Pro und neuer), `channel` (0 bis 3) und ein optionales `password`.
* Adressen: Ziffern und Punkte werden strikt gelesen (`192.168.010.5` wird abgelehnt). Jede andere numerische Form, die die C-Bibliothek
  als Adresse nimmt (`0x0a000001`, `0x8.0x8.2056`), wird in ihre Punktform normalisiert (gespeichert als `10.0.0.1`) und wie
  eine solche geprüft, sodass sich keine öffentliche Adresse als "Hostname" tarnen kann. Ein Hostname wird einmal pro Anfrage aufgelöst, und jede
  Adresse, in die er sich auflöst, muss im Hallen-LAN liegen, sonst wird nichts kontaktiert (`shelly_not_local`); die Anfrage geht an
  die geprüfte Adresse, nie wieder an den Namen.
* Anfragen: Gen1 `GET /relay/<ch>?turn=on|off`, Status `GET /relay/<ch>` (HTTP Basic, Benutzer `admin`); Gen2+ RPC
  `GET /rpc/Switch.Set?id=<ch>&on=true|false`, Status `GET /rpc/Switch.GetStatus?id=<ch>` (Digest-Login, Benutzer `admin`,
  SHA-256 nur mit qop `auth`: Eine MD5-, qop-lose oder Basic-Challenge wird nicht beantwortet, und ein Gen2+-Relais bekommt nie
  Basic). Das Passwort geht als UTF-8 über die Leitung. **2,5 s pro Operation insgesamt**: das Warten auf eine laufende Anfrage,
  die Namensauflösung, die Wiederholung und der Digest-Roundtrip zählen alle mit, ein Relais, das seine Antwort tröpfeln lässt, wird an der
  Frist abgeschnitten (jede Socket-Operation höchstens 2 s). Eine Wiederholung nach einem Verbindungsfehler oder einem 5xx, solange Zeit bleibt, nie
  nach einem Timeout, einem DNS-Fehler oder einem abgelehnten Login.
* Das Passwort ist ein Geheimnis: in `config.json` als `shelly_pass` gespeichert (neben dem PIN-Hash, in `backup.SECRET_TOP` aufgeführt:
  in einem Backup nur mit `secrets=1` und der Bestätigung, eine Token-Wiederherstellung behält das aktuelle), nie in
  `lights-settings.json`, nie zurückgegeben (die Konfigurationsantwort sagt `shelly.password_set`), nie protokolliert. Ein API-Token hat
  Admin-Rechte wie bei den anderen Lichteinstellungen, kann es aber nicht zurücklesen.
* Das Passwort gehört zu dem Relais, für das es eingegeben wurde: Solange eines gesetzt ist, ändern sich `host` und `gen` nur im
  per PIN entsperrten Admin-Bereich (ein API-Token bekommt 403 `shelly_needs_session`; er könnte sonst das Relais auf sein eigenes
  Gerät oder auf den Basic-Login zeigen lassen und das Passwort erhalten). Ein neuer Host verwirft das Passwort, außer dasselbe Speichern bringt ein
  neues mit. Eine Wiederherstellung folgt derselben Regel: Eine Token-Wiederherstellung behält den aktuellen Host und die Generation, solange ein Passwort
  gesetzt ist (in `skipped` gemeldet), eine Wiederherstellung, die den Host verschiebt, verwirft das Passwort (eine mit `secrets=1` bringt das
  des Bundles mit). Passwort und Einstellungen werden zusammen gespeichert: Ein fehlgeschlagenes Schreiben von einem der beiden lässt beide wie zuvor (Temp-
  Datei und `os.replace` für jede Datei, das Passwort wird zurückgesetzt, wenn das Schreiben der Einstellungen fehlschlägt). Eine Wiederherstellung, die den
  Host verschoben hat und dann fehlschlägt, bringt in ihrem Rollback Host und Passwort zusammen zurück.
* Bekannte Grenze: Das Passwort (`config.json`) und die Einstellungen (`lights-settings.json`) sind zwei Dateien, die nacheinander
  geschrieben werden (zuerst das Passwort). Ein Stromausfall genau zwischen beiden Schreibvorgängen kann das neue Passwort mit den alten
  Einstellungen hinterlassen: nach einem Host-Wechsel, der das Passwort gelöscht hat, das alte Relais ohne Passwort (sein Login wird abgelehnt,
  "Testen" sagt es); nach einem Speichern mit neuem Passwort das alte Relais mit dem neuen Passwort. Keines von beiden erreicht ein anderes
  Gerät. Abhilfe: das Passwort erneut eingeben.
* Ein abgelehntes `PUT /api/light/config` (422) gibt nie zurück, was gesendet wurde: Der Body wird in der Route validiert, die Antwort
  listet nur `type`, `loc` und `msg` jedes Fehlers auf (die eigene Antwort von FastAPI würde den Wert tragen, und dieser Body kann
  das Passwort tragen).
* Isolation: Der Shelly läuft im Thread der API-Anfrage (Thread-Pool), nie auf dem Licht-Worker, der Engine oder der
  Event-Loop, eine Anfrage ans Relais zur Zeit (die Sperre wird mit einem Timeout genommen: Eine Anfrage, die sie nicht innerhalb
  ihrer 2,5 s bekommt, antwortet `shelly_busy`, wartet nie ewig). Ein langsamer oder toter Shelly verzögert nur seine eigene Anfrage um höchstens
  2,5 s.
* Kosten in Anfragen: kein Timer, kein Hintergrund-Poll. Der Status in `GET /api/light/status` und `GET /api/light/hall`
  (`state`: `on`, `off`, `unreachable`, `unconfigured`) wird nur gelesen, solange eine Seite ihn pollt, und 3 s zwischengespeichert (10 s nach einem
  Fehler): Eine offene Panel-Seite (die Taste der oberen Leiste, die Licht- oder Vor-dem-Spiel-Seite) macht höchstens eine Anfrage ans Relais pro 3 s, ein nicht erreichbares Relais einen
  Versuch pro 10 s. Solange Webhooks eintreffen (unten), wird das Relais gar nicht gepollt, abgesehen von einem Sicherheits-Lesen pro 2 min,
  solange eine Seite fragt. Ein Tipp ist eine Anfrage. Festgenagelt durch `tests/test_lights_shelly.py` und `tests/test_lights_hallhook.py`
  (Anfragezahlen).
* Nutzung: der Hallenlicht-Schalter der Vor-dem-Spiel-Seite, die Hallenlicht-Taste in der oberen Leiste jeder Seite (auch auf der
  Startseite vor der Modus-Wahl: Das Hallenlicht gehört nicht zu einem Spiel; eine Komponente, `web/panel/hall.js`, das gleiche Aussehen
  wie der Vorspiel-Schalter, das Trainer-Handy hat eine eigene), und der Einlauf-Schritt "Hallenlicht aus" (`entrance.hall_off`). Der Einlauf startet zuerst den Song, schaltet dann das Hallenlicht, dann die
  Szene: Ein langsames Relais verzögert nie die Musik. Nicht eingerichtet: Die Tasten sind mit "Shelly nicht eingerichtet" deaktiviert, und der
  Einlauf überspringt den Schritt stillschweigend (`entrance_result.hall = {ok: false, code: "unconfigured"}`). Ein konfiguriertes, aber
  nicht erreichbares Relais stoppt nie den Song oder die Szene; sein Grund (`message`) kommt in `entrance_result.hall` zurück, und das
  Panel erwähnt ihn einmal. Das Stoppen des Einlaufs lässt das Hallenlicht, wie es ist. Funktioniert mit Daslight offline.
* "Testen" (Admin) prüft nur die Erreichbarkeit: Es liest das Relais und zeigt an, aus,
  nicht erreichbar (oder das Login- oder Antwortproblem); es schaltet nie das Licht (der Hinweis unter der Taste sagt das).
  Um es schalten zu sehen, die Hallenlicht-Taste in der oberen Leiste benutzen.

Einrichtungsschritte für den Verein:

1. Den Shelly hinter dem Wandschalter in der Sprecherkabine verdrahten (für die Netzverdrahtung eine Elektrofachkraft); der Wand-
   schalter bleibt und funktioniert weiter als manuelle Übersteuerung.
2. Shelly-App (oder die eigene WLAN-Seite des Shelly `192.168.33.1` nach dem Einschalten): dem Hallen-WLAN beitreten. Die Cloud und
   Bluetooth können aus bleiben.
3. Ihm eine feste Adresse geben: eine DHCP-Reservierung im Router oder eine statische IP in den eigenen Einstellungen des Shelly. Die
   StadionUhr sucht ihn nicht.
4. Hat der Shelly ein Login (Benutzer `admin`), kommt sein Passwort in das Passwortfeld unten; ohne eines leer lassen.
5. Admin, Licht, "Hallenlicht (Shelly)": die feste IP-Adresse eintragen, die Generation wählen (Shelly 1 oder 1PM = Gen1,
   "Plus", "Pro" oder "Gen3" im Namen = Gen2 und neuer) und den Kanal (0 für ein Ein-Kanal-Relais), das Passwort, falls
   eines da ist, Speichern drücken, dann Testen: Es muss an oder aus sagen (es liest nur, nichts schaltet).
6. Den Webhook einrichten ("Webhook vom Shelly", unten), damit ein Druck auf den Wandschalter sofort auf den Panels erscheint.

### Webhook vom Shelly

Designentscheidung: Der Shelly ruft bei jeder Änderung des Relais die StadionUhr auf, sodass ein Druck auf den Wand-
schalter sofort auf jedem Panel erscheint (`stadionuhr/lights/hallhook.py`).

* Endpunkt: `GET` oder `POST /api/light/hall/hook/<secret>` (Gen1-Actions rufen mit GET auf; Gen2- und Gen3-Webhooks mit GET
  oder POST mit Body). Antwortet sofort 202; das Lesen folgt im Hintergrund, nachdem der Shelly seine Antwort hat.
* Ein Login ist nicht möglich, also zählt ein Aufruf nur, wenn **alles** davon zutrifft, sonst 403 `hook_refused` (eine Antwort für jeden
  Grund, sodass sie einem Aufrufer nichts verrät):
  * er kommt von der gespeicherten Adresse des Shelly: Die Peer-Adresse des Sockets (eine IPv4-gemappte IPv6-Adresse zählt als ihre
    IPv4-Adresse) entspricht der gespeicherten IP. Ein per Namen gespeicherter Shelly wird nie akzeptiert (ein Name lässt sich nicht vergleichen);
  * er trägt keinen Weiterleitungs-Header (`X-Forwarded-For`, `Forwarded`, `X-Real-IP`): uvicorn nimmt den Peer bei einer Loopback-Verbindung aus
    `X-Forwarded-For`, und ein Shelly sendet nie einen;
  * der Pfad trägt das Geheimnis: 32 Zufallsbytes (43 URL-sichere Zeichen), erzeugt in Admin > Licht, einmal als volle
    URL angezeigt, in konstanter Zeit verglichen. Nur sein SHA-256 wird gespeichert (`shelly_hook` in `config.json`, ein Backup-Geheimnis wie
    das Passwort: in einem Backup nur mit `secrets=1`). "Neue Adresse erzeugen" macht ein neues Geheimnis (die alte URL funktioniert
    sofort nicht mehr), "Webhook entfernen" löscht es.
* Ratenbegrenzung: angenommene Aufrufe 5 auf einmal, dann 1 pro Sekunde; abgelehnte Aufrufe haben einen eigenen Bucket (10, dann 1 pro Sekunde),
  sodass eine Rateschleife den echten Shelly nicht aushungern kann. Über dem Limit: 429 `hook_limited`, sonst passiert nichts.
* Die Nutzlast ist nur ein Hinweis und wird nie gelesen: Ein angenommener Aufruf liest das Relais mit dem gehärteten Client erneut (die
  2,5-s-Frist und die Sperre von oben). Ein Lesen läuft zur Zeit; Aufrufe während eines Lesens führen höchstens zu einem weiteren Lesen danach,
  sodass eine Flut das Relais höchstens ein Lesen pro angenommenem Aufruf kostet und meist weit weniger. Ein Webhook schaltet nie.
* Push: Der frische Zustand landet im Cache; jeder Push des Engine-Zustands (mindestens alle 0,2 s, der WebSocket) trägt ihn als
  `hall_light`, sodass jedes Panel ihn binnen Sekundenbruchteilen zeigt.
* Polling stoppt: Nach einem angenommenen Webhook gilt das Relais für 30 Minuten ab dem
  letzten Webhook als Melder seiner eigenen Änderungen (`live`). In der Zwischenzeit erreicht das Lesen des Status einer Seite das Relais höchstens einmal pro 2 min (ein Sicherheits-Lesen für den Fall, dass ein
  Webhook verloren ging), und die Tasten der Start- und Modus-Seite pollen gar nicht (sie nehmen den Zustands-Push; nur ein
  Relais, das nicht erreichbar war, wird erneut gefragt, alle 3 s, bis es antwortet). Ohne
  Webhooks pollen diese Tasten `GET /api/light/hall` alle 3 s, nur solange sie auf dem Bildschirm sind und der Tab sichtbar ist.
  Eine Änderung der Shelly-Einstellungen vergisst `live` (ein anderes Gerät).
* Das Geheimnis wird nie protokolliert: Das Modul protokolliert nur den Grund einer Ablehnung (höchstens einmal pro 30 s pro Grund), und
  das Access-Log von uvicorn maskiert jede Folge von 32 oder mehr URL-sicheren Zeichen (`auth.redact_override`).
* Die StadionUhr braucht ebenfalls eine feste Adresse, sonst verliert der Shelly sie.

Einrichtung des Webhooks (nachdem der Shelly bei Testen "an" oder "aus" antwortet):

1. Admin, Licht, "Hallenlicht (Shelly)", "Webhook-Adresse erzeugen". Der Dialog zeigt die volle URL einmal, zum Beispiel
   `http://192.168.1.50:8080/api/light/hall/hook/<token>`, mit der Adresse, die die StadionUhr im Netz des Shelly hat.
   Kopieren (auf einem Laptop oder Handy im Hallennetz, dort öffnet sich die Webseite des Shelly).
2. Die eigene Webseite des Shelly öffnen: `http://<IP des Shelly>` in einem Browser im Hallennetz (mit dem Login des Shelly,
   falls er einen hat).
3. **Gen1** (Shelly 1, 1PM): Actions (I/O URL Actions): bei "Output switched ON URL" und "Output switched OFF URL"
   die URL einfügen, enabled ankreuzen, speichern. Beide werden gebraucht (an und aus).
4. **Gen2 und Gen3** (Plus, Pro, Shelly 1 Gen3, Pro 1 und ähnliche): Actions (bei manchen Firmwares "Webhooks"), eine
   Action für das Ereignis "switch on" (`switch.on`, Kanal 0 oder der in der StadionUhr eingestellte) mit der URL anlegen, und eine zweite
   für "switch off" (`switch.off`) mit derselben URL, speichern. Alternative über das RPC des Shelly von einem Laptop:
   `curl -X POST http://<IP des Shelly>/rpc -d '{"id":1,"method":"Webhook.Create","params":{"cid":0,"enable":true,"event":"switch.on","name":"stadionuhr-on","urls":["<URL>"]}}'`
   und dasselbe mit `switch.off` (bei einem Shelly-Login `--digest -u admin:<password>` ergänzen).
5. Den Wandschalter drücken: Binnen einer Sekunde folgen die Hallenlicht-Tasten, und die Admin-Karte sagt "aktiv".
6. Folgt das Panel nicht: prüfen, ob die IP des Shelly die gespeicherte ist, ob die Adresse der StadionUhr in der URL
   noch stimmt (nach einer neuen Adresse des Pi: "Neue Adresse erzeugen" und erneut einfügen), und das Journal auf
   `shelly: webhook refused (<reason>)` (`peer`: falscher Absender, `secret`: alte oder falsche URL, `host_name`: der Shelly ist
   per Namen gespeichert, `forwarded`: ein Proxy dazwischen).

## Hallentest (erstes Mal in der Halle)

`tools/daslight_rink_test.py` läuft auf dem Pi (oder einem beliebigen Laptop mit Python 3 und diesem Repository). Es ist **nur lesend,
solange nicht `--press` angegeben wird**.

1. `python3 tools/daslight_rink_test.py` sucht in jedem lokalen Netz und listet jeden Daslight, der antwortet, dann
   (wenn genau einer) verbindet es sich und listet die 7 Touch-Tasten mit Zustand und UUID. Erwartet werden der Name des Hallenlaptops und die
   Show der Halle.
2. `... --host 192.168.1.20 --button Torjubel` zeigt das genaue `update.json`, das ein Tastendruck senden würde. Es wird nichts gesendet.
3. Mit dem Bediener, der Lichter und Laptop beobachtet: `... --host 192.168.1.20 --button Torjubel --press`
   schaltet sie ein, liest `show.json` zur Bestätigung neu, hält 3 s (`--hold`), schaltet sie wieder aus und bestätigt erneut.
   Das klärt den wichtigsten offenen Punkt (akzeptiert Daslight das `update.json` eines Clients?). Eine Taste, die AN ist, wird abgelehnt,
   außer mit `--allow-on`. Exit-Code 3 bedeutet, dass ein Tastendruck nicht bestätigt wurde.
4. `... --watch 120` gibt dann zwei Minuten lang jede Tastenänderung aus: Tasten auf dem Laptop und dem Handy drücken, um zu sehen,
   ob der Pi folgt (Poll) und ob Daslight pusht (die Push-Zahl am Ende).
5. Wird der Tastendruck abgelehnt oder ignoriert: Der OSC-Treiber ist die Rückfallebene (Daslight: Einstellungen, OSC-Eingang; pro Szene eine
   Adresse lernen). Vor dem Bau Rückmeldung geben.
6. Dann der ganze Weg: Licht-Seite, Einrichtung, Suchen, Test pro Rolle; das Netzwerkkabel des Laptops ziehen, während ein Tor-
   licht an ist, und wieder einstecken: Der Pi schaltet seine Taste nach dem Wiederverbinden aus.

## Offene Fragen

1. **Annahme des Tastendrucks** (`update.json` von einem Client) wurde in der Halle nie erprobt: Schritt 3 des Hallentests klärt es.
2. **Stroboskop und Photosensitivität**: Torjubel Neu blitzt. Offene Frage an den Verein: Ist es für Zuschauer vertretbar, und wie lange
   (Standard 8 s)?
3. **Fehlende Touch-Tasten**: Es gibt keine Touch-Taste für Bully ("Sprechen Bulli" gibt es als Szene),
   Pause, Spielende, "Alles aus" (gibt es als Szene) oder das Hallenlicht. Touch-Tasten in Daslight hinzuzufügen macht sie
   sofort von der Licht-Seite aus drückbar (jede Show-Taste wird aufgelistet); automatische Regeln dafür brauchen eine Entscheidung des Vereins.
4. **Eisdisco-Show**: Die Eisdisco ist eine eigene Show-Datei (`Eisdisco.dvc`), deren zwei Touch-Tasten keine Shortcuts haben, sodass
   nichts darin ferngesteuert ausgelöst werden kann. Ihre Szenen brauchen Touch-Shortcuts (oder müssen in die Spielshow ziehen). Die Licht-Seite
   folgt, welche Show auch immer geladen ist. Der Pi listet die zwei Schaltflächen (beide noch "Schaltfläche"), und die Diagnose
   verlangt eindeutige Namen und je eine Szene.
5. **Licht im Penaltyschießen**: heute kein automatisches Licht im Penaltyschießen (die StadionUhr hat kein Ereignis pro Versuch).
6. **Hallenlicht** ist entschieden (23.11.2026): ein Shelly-Relais, siehe "Hallenlicht (Shelly)". Offen: Dimmen ist nicht geplant (ein Relais schaltet nur).
7. **Push und Keep-alive**: Pusht Daslight Änderungen an eine Fernbedienung, und braucht es die 20-s-Probe? (Hallentest Schritt 4)
8. **Ein weiterer Daslight im LAN** (der Analyse-Laptop führte Nicolaudie-Software aus): Der Pi verbindet sich nur mit der gespeicherten
   Adresse, nie mit "der ersten Antwort".
9. **Ein zweiter Remote-Client.** Akzeptiert Daslight die Handy-App (oder ein zweites Handy), während der Pi seine TCP-2431-
   Sitzung hält? Die Handys sind die Rückfallebene und dürfen nie ausgesperrt werden. In der Halle zu prüfen: Pi verbunden, dann
   die Daslight-Remote-App auf einem Handy öffnen, dort eine Taste drücken und bestätigen, dass sowohl das Handy als auch der Pi (`--watch`) weiter
   funktionieren. Nimmt Daslight nur einen Client, darf der Pi die Sitzung nicht dauerhaft halten (pro Tastendruck verbinden), oder
   der Plan ändert sich; vor dem ersten Spiel Rückmeldung geben.
10. **Besitz nach einem toten Winkel** (Sicherheit, bekannter Kompromiss): Soll der Pi seine Tasten nach jeder Offline-
    Lücke aufgeben (nie beim Wiederverbinden ausschalten) und in Kauf nehmen, dass eine Pi-Szene nach einem Netzwerkaussetzer an bleiben kann? Heute
    schaltet er aus, was ihm gehörte und Daslight noch als an zeigt.
11. **Hängender Remote-Server (Issue #236).** In der Halle am 08.12.2026 wurde Daslight gefunden, aber keine Schaltfläche kam
    zurück, bis Daslight neu gestartet wurde. Warum, ist nicht bekannt; Diagnose und Mitschnitt gibt es, um es beim nächsten Mal
    festzuhalten (vor dem Neustart von Daslight: "Mitschnitt herunterladen").
