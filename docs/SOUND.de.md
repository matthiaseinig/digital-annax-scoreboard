[English](SOUND.md) | Deutsch

# Soundboard (offline) auf dem Pi

Server-seitige Musik und Effekte für die Halle: Der Pi spielt über den USB-Audio-Adapter in das Hallenmischpult,
ohne Internet. Bedienung später im Panel (eigene UI-Lane); dieses Dokument ist der Vertrag dafür.

* Wiedergabe: `mpv` (ein Prozess pro Ton, JSON-IPC), zwei Ebenen: **Musik** (ein Song, ein neuer blendet den alten aus) und **Effekte** (spielen über der Musik).
* Bibliothek: `data/sounds/` (Upload vom Laptop oder Handy, ZIP, USB-Stick).
* Board: Kacheln, Playlists, Ereignis-Zuordnung, als eigenes JSON (`data/soundboard.json`), Import aus hockey-online.
* Regeln: Tor, Strafe, Auszeit, Drittelbeginn und -ende, Spielende, Pause, Spielunterbrechung, Uhr Start/Stopp.
* **Kein MUSIK STOPP mehr** (Issue #372, Besitzer 2026-12-13): Die Pause-Taste pausiert nur, auch im laufenden Spiel; der nächste Uhrstopp startet
  die Unterbrechungsmusik, der Uhrstart beendet sie. `POST /api/sound/lock` und `/unlock` antworten **410 `removed`** und ändern nichts; eine früher
  gespeicherte Sperre (ältere Version, vor einem Neustart oder Update) wird beim Start aufgehoben. Die Sperr-Mechanik unten ("MUSIK STOPP") bleibt im
  Server, aber nichts setzt sie.
* Optional: Bluetooth (der Pi als Bluetooth-Lautsprecher für ein Handy, `deploy/bluetooth.sh`, siehe "Bluetooth").

## Installation

`./deploy/install.sh` installiert `mpv`, `pulseaudio-utils` (liefert `pactl`) und `python3-mutagen`, nimmt den Benutzer in die
Gruppe `audio` auf und aktiviert `loginctl enable-linger`, damit die PipeWire-Sitzung des Benutzers auch ohne Anmeldung läuft.
Die Unit setzt `XDG_RUNTIME_DIR=/run/user/<uid>` mit der **numerischen UID des Dienstbenutzers**, die `install-units.sh` beim Installieren
einträgt (Platzhalter `__UID__` in `deploy/stadionuhr.service`). So erreichen `mpv`
und `pactl` den PipeWire-Socket dieses Benutzers. Der systemd-Platzhalter `%U` taugt dafür nicht: in einer System-Unit ist das
die UID des Service-Managers (root, 0), also `/run/user/0`, wo keine PipeWire-Sitzung des Benutzers läuft. Nach einem Update ohne neu
geschriebene Unit: `sudo ./deploy/install-units.sh <app> <user>` einmal von Hand. Danach ausgeloggt/neu starten (Gruppe `audio`).

Ausgabegerät: im Admin-Bereich wählen (`GET /api/sound/devices`, `PUT /api/sound/settings`), Format `pipewire/<sink-name>` oder
`alsa/<name>`; leer = Standardgerät. Ein neues Gerät gilt für den nächsten Ton, nicht für laufende. Prüfen mit **Testton**.

Daten (alles unter `--data`): `sounds/` (Dateien + `index.json`), `soundboard.json`, `soundboard-rotation.json`;
Lautstärke, Ausgabegerät und Absenkung stehen in `sound-settings.json` (`{"sound": {...}}`), die nur
der Sound-Prozess schreibt (siehe "Isolation"). Beim ersten Start übernimmt er, was bis dahin in `config.json` unter `sound` stand (nur lesend;
`config.json` gehört dem Server-Prozess, zwei Schreiber derselben Datei würden sich gegenseitig Änderungen überschreiben).
Alle Schreibzugriffe sind atomar (temp-Datei, fsync, rename).

## Kachel (Track)

| Feld | Bedeutung |
|---|---|
| `id` | `[A-Za-z0-9_-]{1,64}`, eindeutig |
| `label`, `color`, `icon` | Anzeige: `color` aus red, orange, yellow, green, teal, blue, indigo, purple, pink, grey; `icon` aus horn, megaphone, music, goal, penalty, timeout, goalie, period oder `null` |
| `sound_id` | Eintrag der Bibliothek (32 Hex) oder `null` (Kachel ohne Ton, wird übersprungen) |
| `start_ms`, `end_ms` | Ausschnitt; `end_ms: null` = bis zum Ende |
| `fade_in_ms`, `fade_out_ms` | 0 bis 10000. `fade_out_ms` gilt vor dem Ende, beim Ablösen durch einen neuen Song, beim Anpfiff (siehe unten) und beim Stoppen |
| `gain` | 0 bis 1, zusätzlich zu Master und Musiklautstärke |
| `loop` | wiederholt den Ausschnitt bis zum Stopp |
| `kind` | `song` (Musik-Ebene) oder `effect` (Effekt-Ebene) |
| `music_bed` | Was ein Effekt mit der Musik macht: `pause` (Musik pausiert, danach weiter), `duck` (leiser, Pegel = `duck_level`), `none` |
| `stop_at_faceoff` | blendet beim Start der Spieluhr aus |

## Grenzen des Boards

| Grenze | Wert | Warum es sicher ist |
|---|---|---|
| Kacheln | 1000 | ein Song in mehreren Playlists braucht je Playlist eine Kachel (jede mit eigenem Startpunkt); rund 550 Kacheln tragen 250 Songs |
| Playlists | 100 | 20 für Trainer, die 16 des Musik-Abgleichs, die eigenen Listen der App und mindestens 20 handgemachte; Trainer lassen 20 für die Bediener frei |
| Einträge in einer Playlist | 500 | die Eisdisco-Liste kann jeden Song der Bibliothek tragen |
| Board-JSON | 2 MB | bei jedem Schreiben und Wiederherstellen geprüft; sie ist die einzige Grenze für die Einträge aller Playlists zusammen (es gibt keine eigene Obergrenze, jedes Board der früheren Versionen lädt also weiter); 557 Kacheln und 16 Playlists sind 270 KB |
| Bibliothek | 1000 Sounds, je 50 MB | unverändert; der Bibliotheksindex wächst um ein SHA-256 (64 Zeichen) je Sound |

Das Board liegt im Speicher und wird in linearer Zeit geprüft (etwa 2 ms für 1000 Kacheln). Der Rotationszustand hält höchstens eine
ID-Liste je Playlist (unter 200 KB für 15 volle Listen). Jeder Schreibvorgang behält die vorige Datei in `<data>/backups` (die letzten 20,
also im schlimmsten Fall etwa 40 MB, in der Praxis 5 MB). Die Admin-Seiten Kacheln und Playlisten zeigen 557 Kacheln in etwa 0,3 s in einem
Desktop-Browser (12.000 Elemente auf der Playlist-Seite, weil jede Playlist jede Kachel zum Hinzufügen anbietet). Der Sound-Prozess
tauscht das Board als einen Rahmen von höchstens 4 MB (Anfragen) und 32 MB (Antworten) aus; sonst trägt nichts die Kachelliste.

## Playlist und Ereignisse

```json
{"format": "stadionuhr-soundboard", "v": 1, "updated_at": 0,
 "tiles": [ ... ],
 "playlists": [{"id": "tor-heim", "name": "Tor Heim", "tile_ids": ["t1", "t2"], "mode": "cycle"}],
 "events": {"goal_home": {"playlist_id": "tor-heim", "auto": true, "lead_id": "sirene", "combo": "together", "gap_ms": 300}, "...": {}}}
```

* `mode`: `cycle` (der Reihe nach, im Kreis) oder `shuffle` (zufällig, keine zweimal, bis alle gespielt sind). Die Position wird **pro Playlist** gemerkt und überlebt Neustart und Bearbeitung (`soundboard-rotation.json`, Kachel-IDs).
* Ereignisse: `goal_home`, `goal_guest`, `penalty_home`, `penalty_guest`, `timeout_home`, `timeout_guest`, `period_start`, `period_end`, `game_end` (Spielende), `intermission` (Hintergrundmusik), `stoppage` (Musik, solange die Uhr im Spiel steht) und seit Issue #349 `game_win` (Sieg: der Song eines Heimsiegs), `postgame` (Hintergrundmusik nach dem Spiel) und `pregame` (Hintergrundmusik vor dem ersten Bully). Siehe "Spielende" unten.
* `auto` (Vorgabe): an für `goal_*`, `penalty_*`, `period_end`, `game_win`, `postgame`; aus für den Rest. `auto: false` heißt: nur per `play_event` von Hand.
* **Zufall und Wiederholen als Vorgabe (Issue #349):** Die Listen, die an `intermission`, `stoppage`, `pregame` und `postgame` hängen, laufen zufällig und wiederholt, solange der Bediener nichts anderes gewählt hat. Eine Liste bekommt die Vorgabe, wenn sie an eines dieser Ereignisse gebunden wird (`PUT /api/sound/events/{event}` mit neuer `playlist_id`), und einmal beim ersten Start nach dem Update für die Listen, die ein bestehendes Board daran bindet (eine vor #349 gespeicherte `soundboard.json`, erkannt an den fehlenden neuen Ereignissen; auch eine wiederhergestellte Sicherung eines solchen Boards). Die eigene Wahl des Bedieners gilt: Sobald Zufall oder Wiederholen einer Liste gesetzt wurde (`PUT /api/sound/playlists/{id}` mit `shuffle` oder `repeat`), trägt die Liste `"order_set": true` und behält ihre Reihenfolge, wenn sie neu gebunden wird. Ein ganzes Board über `PUT /api/sound/board` (Board-Editor, Musik-Abgleich, Import) behält die Reihenfolge, die es nennt.
* Fehlende Teile werden nicht erraten: Ereignis ohne Playlist spielt nichts; Kacheln ohne Ton werden übersprungen.

### Vorspann-Sound (Tor-Kombination) und Startzeit

* `lead_id` (Vorgabe `null`): eine **Effekt-Kachel**, die beim Ereignis zuerst läuft (z. B. DJ-Hupe); danach folgt der Song der Playlist. `combo`: `after` (Vorgabe: der Song startet, wenn der Vorspann zu Ende ist) oder `together` (der Song startet mit dem Vorspann und ist leiser, solange er läuft: der Vorspann senkt die Musik ab, auch wenn seine Kachel sonst pausiert). `gap_ms` (0 bis 2000, Vorgabe 0): Pause zwischen beiden (bei `after` nach dem Ende des Vorspanns, bei `together` nach dessen Start). Der Vorspann läuft immer einmal (ohne Schleife). Ein Vorspann ohne Sounddatei wird übersprungen, der Song läuft allein; gespielt wird der Vorspann nur vor einem **Song** (eine Effekt-Kachel in der Playlist spielt allein).
* Der Song der Kombination folgt allen Regeln eines Ereignis-Songs: **MUSIK STOPP** verwirft ihn (auch während der Pause und auch nach dem Entsperren startet er nicht), ein gestoppter Vorspann (manuell, Anpfiff mit `stop_at_faceoff`) startet ihn nicht, bei `stoppage` und `intermission` startet er nur, wenn die Situation noch besteht (eine Auszeit oder der Anpfiff verwerfen ihn), und ein Song mit `stop_at_faceoff` startet nach dem Anpfiff nicht mehr. Hintergrundmusik (`stoppage`, `intermission`) spielt den Vorspann nur vor dem ersten Song, nicht vor jedem folgenden.
* Zufall (`mode: shuffle`) gehört zur **Playlist**: der Schalter in der Ereigniszeile schreibt ihn in die Playlist des Ereignisses (teilen sich mehrere Ereignisse die Playlist, gilt er für alle; die Zeile weist darauf hin).
* Startzeit eines Songs: `start_ms` der Kachel (und `end_ms`, `fade_out_ms`) gilt überall, wo die Kachel läuft: Ereignis, Kombination, Playlist-Player, Antippen. Beim Speichern des Boards (`PUT /api/sound/board`) prüft der Server Kacheln, die neu sind oder deren Sound, Start oder Ende sich geändert haben: Start `0 <= start_ms < Länge`, `start_ms < end_ms <= Länge`; sonst 422 `bad_offset`. Alte Boards mit einer Kachel außerhalb der Länge laden unverändert und bleiben bearbeitbar.
* Eine **laufende Kombination zählt als laufender Ereignis-Song**, solange ihr Vorspann spielt und in der Pause danach: Hintergrundmusik (Spielunterbrechung, Pause) wartet bis nach dem Song, jedes weitere Ereignis reiht sich dahinter ein (außer einem Tor des anderen Teams, das sie abbricht). Eine eingereihte zweite Tor-Kombination wird beim Nachrücken genauso geschützt. Spielt die Bedienung selbst Musik (Kachel antippen, Player Play), verfällt eine wartende Kombination. Das Ende des Vorspanns wird an seiner Stimme erkannt, nicht am Ereignis: ein älterer Vorspann desselben Ereignisses startet den Song nicht zu früh. Der Song startet im Tick nach der Mixer-Schleife, nie mitten darin.
* Hört eine Kachel auf, ein Effekt zu sein (Kachel-Art geändert, `PUT /api/sound/board`), oder verschwindet sie mit einer Playlist-Änderung, löscht der Server das `lead_id` der Ereignisse (statt mit 422 abzulehnen) und merkt einen einmaligen Hinweis (`lead_binding_cleared`, Admin-Seite Sound). Eine Kachel-ID, die es nicht gibt, bleibt ein Fehler (422).
* `PUT /api/sound/events/{event}` nimmt zusätzlich `lead_id` (`null` löscht), `combo`, `gap_ms` und `youth_playlist_id` (`null` löscht); was fehlt, bleibt.

### Nachwuchsspiele: eine eigene Liste je Ereignis (Issue #425)

* `youth_playlist_id` (optional, ohne Wert fehlt der Schlüssel, ein Board ohne Nachwuchslisten ist also dieselbe Datei wie vorher): die Liste, die das Ereignis in einem **Nachwuchsspiel** statt `playlist_id` spielt. Jedes andere Spiel spielt `playlist_id`. Das automatische Ereignis und die Taste (`play_event`, Musik-Tab) nehmen dieselbe Liste, und jede Liste behält ihre eigene Stelle (`soundboard-rotation.json`).
* Ein Nachwuchsspiel entscheidet allein der Spielmodus des laufenden Spiels (das `preset` im Engine-Snapshot, `sound/events.py` `youth_game`): die eingebauten Modi U17, U15, U13, U11 Freundschaftsspiel, U11 Kleinfeld, U9 (32 min), U9 (27 min), U7, U11 Turnier Gruppe und U11 Turnier Platzierung, dazu die zwei 1×20-Turniermodi ohne "U20" (Turnier 1×20 Stoppzeit und durchlaufend). U20 (auch ihre 1×20-Modi), Senioren-Modi (DEB Standard, Bayernliga), Freundschaftsspiel (auch kurz), Hobby, Training und jeder **eigene Modus** (`CUSTOM_*`: er nennt keine Altersklasse) sind kein Nachwuchsspiel, und vor dem ersten Snapshot gibt es auch keins. Ein Moduswechsel im Vorspiel schaltet die Listen sofort um; ein Neustart behält sie (die Board-Datei hält sie).
* Keine Nachwuchsliste, eine leere oder eine ohne spielbaren Song: das Ereignis spielt wie bisher `playlist_id`. Ein Ereignis mit Nachwuchsliste, aber ohne normale Liste spielt im Nachwuchsspiel die Nachwuchsliste, sonst nichts.
* `PUT /api/sound/events/{event}` lehnt eine Liste ab, die es nicht gibt (404), und die Listen Eisdisco, Freier Lauf, Eiskunstlauf und Training (409 `bad_binding`). Wird eine Liste gelöscht, verschwindet sie bei den Ereignissen, die sie als Nachwuchsliste hatten. Ein Board mit einer `youth_playlist_id`, die auf keine Playlist zeigt, wird abgelehnt (422); auf einer der eigenen Listen der App wird sie verworfen. Das vorherige Release liest so ein Board und spielt die normale Liste.
* Das Panel (Admin, Sounds, Ereignisse und „Playlisten für Ereignisse“) zeigt unter jedem Ereignis eine zweite Auswahl „Nachwuchsspiele“, „(wie oben)“ heißt keine; eine Liste, die als Nachwuchsliste dient, gilt als an das Ereignis gebunden.

## Regeln

Die Ereignisse kommen aus den Zustands-Snapshots des Spielstands (kein Eingriff in `state.py` oder `engine.py`): Der Sound hört auf
dieselben Ereignisse, die auch das Panel per WebSocket bekommt (mindestens alle 0,2 s, sofort bei jeder Änderung). Der erste
Snapshot nach dem Start spielt nichts.

| Beobachtet | Wirkung |
|---|---|
| Tor-Zähler steigt (Heim/Gast) | `goal_home` / `goal_guest`: nächste Kachel der Playlist |
| Strafe kommt **neu** dazu (laufend, wartend, 2+2 als eine, 10 min) | `penalty_home` / `penalty_guest`; nicht, wenn eine Strafe nur zurückkommt (Rücknahme der Befreiung durch ein Tor, `undo_release`) oder aus der Warteschlange nachrückt |
| Auszeit beginnt | `timeout_home` / `timeout_guest` |
| Auszeit läuft (Snapshot `timeout.active`, Beginn bis Ende oder Abbruch über `/api/timeout/cancel`) | **Auszeit-Halt**, siehe unten: Musik aus, nichts startet von selbst; der Auszeit-Jingle (`timeout_home` / `timeout_guest`) spielt |
| Uhr startet | in einem Drittel des Spiels (Phase game, kein Eisdisco, Freier Lauf oder Training): **jede Musik** endet sofort, ohne Ausblenden (Owner 2026-12-19, Issue #392: weder 1,5 s noch das eigene `fade_out_ms` der Kachel), wie auch immer sie gestartet wurde (automatisches Ereignis, Musik-Reiter, Playlist-Zeile, Suche, Kachel), und nichts Wartendes (Ereignis-Songs in der Warteschlange, der Song eines Vorspanns, Hintergrundmusik) folgt; Effekte spielen weiter. Auch der Bluetooth-Strom des Handys geht in einem Schritt auf 0 (keine Rampe von 1,5 s, Issue #392); das ist kein MUSIK STOPP (keine Sperre, das Handy wird nicht pausiert), und er kommt mit den normalen Regeln, mit seiner Rampe, beim nächsten Uhrstopp zurück. Solange die Spieluhr läuft, wird von Hand gestartete Musik (Kachel, Play, Weiter, Zurück, Suche, ein manueller Ereignis-Song) mit 409 `clock_running` abgelehnt (Issue #324: die Spieluhr hat Vorrang). Der Start setzt die Musik außerdem auf den normalen Spielmodus zurück (Issue #339): kein manueller Zustand des Musik-Reiters überlebt ihn (die Quelle des Players und seine Stelle in der Liste, die Fortsetzung nach einem Suchtitel, die Pause des Bedieners), so dass der nächste Uhrstopp im Drittel die Unterbrechungsmusik startet und der Musik-Reiter sich verhält, als hätte niemand eingegriffen; MUSIK STOPP ist kein solcher Zustand und bleibt bis MUSIK START. Sonst (Eisdisco und seine Modi): alle Kacheln mit `stop_at_faceoff` und die Pausen-/Unterbrechungsmusik blenden aus (`fade_out_ms`, sonst 1,5 s); danach `period_start`, wenn die Uhr bei 0:00 gelaufen ist (erster Start eines Drittels) oder wenn Start in der Pause gedrückt wurde (nächstes Drittel und laufende Uhr in einem Schritt) |
| Uhr stoppt im Spiel (Zeit > 0, Drittel nicht zu Ende, keine Auszeit) | `stoppage`: Musik der Playlist; endet ein Titel, folgt der nächste, solange die Unterbrechung dauert |
| Drittel endet | `period_end` |
| Pause beginnt (Zeit läuft) | `intermission`: Musik, ein Titel folgt dem anderen |
| Pause endet (Zeit abgelaufen oder Uhr startet) | die Pausenmusik blendet aus |
| Letztes Drittel endet | `period_end` (nur wenn durch das Drittelende) |
| Das Spiel ist aus (einmal pro Spiel, siehe "Spielende") | Heimsieg: `game_win`, sonst `game_end`; danach `postgame` |

Vor- und Nachspielphase (docs/SPEC.md 4.11) lösen sonst nichts aus: der Aufwärm-Countdown ist nicht die Spieluhr (kein `clock_start`, kein `period_start`,
keine Unterbrechungsmusik, seine Hupe bei 0:00 ist nur ein Hupenereignis), und der Wechsel der Tafel auf die Uhrzeit nach dem Spiel spielt nichts.
Musik läuft in beiden Phasen über den Player mit einfacher Pause, nie MUSIK STOPP. Die `pregame`-Liste startet nicht von selbst: `play_event`
spielt sie von Hand, und solange das Pregame dauert, folgt ein Song dem anderen.

### Spielende: Siegessong, dann die Postgame-Liste (Issue #349)

Owner-Entscheidung 2026-12-12 (baut auf #167 Punkt 3 auf).

* **Wann:** einmal pro Spiel, wenn das Spiel endgültig aus ist: Phase `final` aus jedem Grund außer einem Abbruch (`aborted`, #207, spielt nichts),
  und kein Unentschieden, das noch auf seine Entscheidung wartet. Das ist das Ende des letzten Drittels mit entschiedenem Stand, ein Sudden-Death-Tor,
  das Ende des Penaltyschießens oder "Spiel beenden" (#331: final mit Grund `end_game`, auch bei Gleichstand). Ein Gleichstand am Ende des letzten
  Drittels spielt noch nichts (Verlängerung, Penaltyschießen oder "Spiel beenden" folgen); ein späteres "Spiel beenden" nach entschiedenem Ende ändert
  nur den Grund und spielt nichts erneut.
* **Heimsieg** (Heimtore über Gasttoren; das Tor des Penalty-Siegers zählt im Stand):
  1. das **Torjubel**-Licht (Rolle `celebration`, dasselbe wie bei einem Heimtor, docs/LIGHTS.de.md) für 5 s, dann aus (kein Torlicht: es folgt
     kein Bully). Nur wenn das Licht in diesem Spiel automatisch läuft und "Heimtor: Torjubel" an ist, mit denselben Sperren wie bei einem Tor.
     Ein Torjubel, der von einem Sudden-Death- oder Penaltytor desselben Moments schon läuft, bleibt an und endet 5 s nach dem Spielende.
     Im selben Moment zeigt die **Anzeigetafel** ihren eigenen Torjubel (den Effekt `celebrate` der Labor-Seite) einmal ganz (etwa 7 s), danach wieder genau
     den Endstand (Issue #354, die Engine, aus demselben Spielende). Nur auf einer Tafel, die die Engine ohnehin ansteuert: nicht bei "Tafel nicht
     ansteuern", im Testmodus oder Leitungstest, in Eisdisco, Mehrfeld-Modus oder Gott-Modus, und nie über einen laufenden Labor-Effekt. Ein
     Rückgängig des Drittelendes (oder ein neues Spiel) beendet ihn sofort.
  2. der **Siegessong**: der nächste Song der Liste an `game_win` (Sieg). Er ist ein Ereignis-Song: Er wartet hinter einem laufenden Torsong
     (Sudden-Death-Tor) und löst den Song von `period_end` ab, den das Ende des letzten Drittels einen Moment vorher gestartet hat. Ein Board ohne
     Siegesliste (oder mit `auto` aus dafür) spielt stattdessen wie bisher die `game_end`-Liste.
  3. die **Postgame-Liste** (`postgame`): Hintergrundmusik, sie wartet auf den Siegessong und spielt dann einen Song nach dem anderen, solange das
     Spiel final ist (auch wenn die Tafel schon die Uhrzeit zeigt), bis zu einem neuen Spiel, einer Eisdisco oder eigener Musik des Bedieners.
* **Heimniederlage oder ein mit "Spiel beenden" beendetes Unentschieden**: kein Licht, kein Siegessong. Die `game_end`-Liste spielt, wenn eine
  gebunden ist (ein Board von vor #349; standardmäßig keine), danach oder sofort die Postgame-Liste.
* **MUSIK STOPP** gilt wie überall: Unter der Sperre startet nichts, und MUSIK START startet Siegessong und Postgame-Liste nicht nachträglich.
* **Wieder geöffnet (#378):** "Uhr korrigieren" nach einem Drittelende (früher "Drittelende rückgängig") oder das Zurücknehmen des
  Sudden-Death-Tors spielt und schaltet selbst nichts und macht das Spielende wieder scharf: Das nächste echte Ende spielt es einmal, mit dem
  Ergebnis, das dann gilt (der Tafelzustand trägt `reopens`, das nur diese beiden Aktionen erhöhen). Ein Spiel, dessen Uhr bei einem überhörten
  Pfiff ablief, bekommt Siegessong, Licht und Tafel-Torjubel also auch am echten Ende (am falschen Ende liefen sie schon einmal).
* **Sonst nie zweimal:** ein beendetes Spiel wiederherstellen oder importieren (ein Sprung) und ein Neustart oder Update des Soundprozesses im
  Postgame (sein erster Schnappschuss ist schon final) spielen und schalten nichts. Erst ein neues Spiel (die unberührte Tafel oder das Pregame)
  oder ein Wiederöffnen (oben) macht das Spielende wieder scharf.
* Soundprozess und Lichtdienst erkennen das je in ihrem eigenen `EventDetector` (`sound/events.py`, `game_end`, `outcome`) aus denselben Schnappschüssen.

Ein neuer Song löst den laufenden ab (dieser blendet mit seinem `fade_out_ms`, sonst 0,8 s aus). Effekte laufen über der Musik; `music_bed` bestimmt Pause oder Absenken.
Höchstens **4 Effekte** gleichzeitig (Schleifen zählen mit); ein fünfter blendet den ältesten in 0,15 s aus.

### Ereignis-Songs werden nicht abgeschnitten (Entscheidung des Betreibers)

Ein **Ereignis-Song** ist ein Song (Musik-Ebene), den ein automatisches Ereignis gestartet hat (Tor, Strafe, Auszeit, Drittelbeginn, Drittelende, Spielende),
nicht die Hintergrundmusik (`stoppage`, `intermission`, `postgame`, `pregame`).

* **Hintergrundmusik unterbricht nie einen laufenden Ereignis-Song.** Fällt die Unterbrechungs- oder Pausenmusik an, während er läuft, wartet sie und startet,
  wenn er endet, aber nur, wenn ihre Lage noch besteht: Unterbrechung (Uhr steht im Drittel) beziehungsweise Pause. Ist die Uhr inzwischen angelaufen, entfällt sie.
* **Ein zweiter Ereignis-Song reiht sich hinter dem ersten ein** (z. B. `game_end` oder `game_win` direkt nach dem Sudden-Death-Tor, ein zweites Tor desselben Teams), höchstens 2 warten.
  Ausnahme: ein **Tor des anderen Teams** schneidet ab (das Ereignis des laufenden Songs gehört einem Team, das Tor dem anderen; Ereignisse ohne Team wie
  `period_end` werden nicht abgeschnitten), und der **Siegessong** (`game_win`) löst den Song von `period_end` ab (Issue #349: am Ende des letzten Drittels kommt der Siegessong zuerst).
* **Hintergrundmusik, die ein Ereignis-Song ablöst, kommt zurück.** Spielt die Unterbrechungsmusik schon, wenn ein Ereignis-Song (Tor,
  Strafe, Drittelende, Auszeit) startet (mit `stoppage_delay_s` 0 und einem Tor, das einige Sekunden nach dem Uhrstopp eingegeben wird,
  immer der Fall), ersetzt der Ereignis-Song sie, und die Unterbrechungsmusik folgt nach dem Song, solange die Uhr noch im Drittel steht
  (der Anpfiff verwirft sie). Musik, die der Bediener dazwischen startet (Kachel antippen, Play, Weiter oder Zurück des Players, die
  Bluetooth-Tasten des Handys), übernimmt: nichts wartet dahinter, wie bei Stopp und MUSIK STOPP.
* Effekte (Tor-Horn als Effekt) sind davon nicht betroffen, sie spielen sofort.
* Beim Anpfiff entfallen wartende Songs mit `stop_at_faceoff`; **Stopp** (Musik oder alles) und **MUSIK STOPP** verwerfen alles Wartende.
* Was der Bediener von Hand auslöst (`play`, `play_event`), spielt sofort und löst wie bisher ab.

### Auszeit: Musik aus (Entscheidung des Betreibers)

Beginnt eine Auszeit (Heim oder Gast), blendet die Musik in 0,4 s aus und es startet keine Musik mehr, bis die Auszeit vorbei ist.

* **Was stoppt:** die ganze Musik-Ebene (Player, Playlist, USB, Ereignis-Songs, Hintergrundmusik; wartende Songs und die Unterbrechungsmusik entfallen) und der
  Bluetooth-Strom des Handys (Rampe auf 0, nicht hart). Effekte (Hupe) bleiben erlaubt. Wie der Uhrstart setzt die Auszeit die Musik auf den normalen Spielmodus zurück (Issue #339): was vorher auf dem Musik-Reiter geschah, nach der Auszeit laufen der nächste Uhrstart und -stopp wie gewohnt.
* **Auszeit-Jingle:** was an `timeout_home` / `timeout_guest` gebunden ist, spielt weiter (Ansage, keine Hintergrundmusik), Effekt oder Song. Es öffnet nichts anderes.
* **Gesperrt in der Auszeit:** `player/play`, `/next`, `/prev`, `disco`-Aufrufe, `play` eines Songs und `play_event` (außer den Auszeit-Ereignissen) antworten mit **423** und
  Code `timeout` ("Auszeit: Die Musik bleibt aus."); keine automatische Musik (`stoppage`, Tor, Strafe, Drittel, Folgetitel eines endenden Titels).
* **Ende:** mit dem Ende der Auszeit (Ablauf, Abbruch `/api/timeout/cancel`, eine laufende Auszeit, die mit `/api/timeout/undo` zurückgenommen wird (#370, wie ein Abbruch), Start der Uhr) ist der Halt vorbei. **Das Spiel läuft im normalen Modus weiter**
  (Entscheidung des Betreibers 2026-12-12, Issue #339; sie ersetzt die frühere Regel "nichts läuft von selbst wieder an"): läuft die Auszeit ab oder wird sie
  abgebrochen, während die Uhr im Drittel noch steht, startet die Unterbrechungsmusik wie in jeder Unterbrechung (nach `stoppage_delay_s`, mit dem nächsten Song
  ihrer Playlist). Endet die Auszeit mit dem Start der Uhr, bleibt die Musik aus (die Spieluhr hat Vorrang, Issue #324). Was vor der Auszeit lief, wird nicht
  fortgesetzt, und MUSIK STOPP gewinnt weiterhin. Ein Auszeit-Jingle, der dann noch läuft, wird mit dem Ende der Auszeit ausgeblendet (0,4 s): er spielt
  höchstens bis zum Ende der Auszeit.
* **MUSIK STOPP vor der Auszeit:** die dabei angehaltene Musik wird mit dem Beginn der Auszeit verworfen. MUSIK START während der Auszeit setzt sie nicht fort, auch danach
  läuft nichts weiter (nur der Auszeit-Jingle darf fortgesetzt werden).
* **Bluetooth-Strom nach der Auszeit (Issue #345):** keine Sonderregel. In der Auszeit ist er stumm (Rampe auf 0); ist die Auszeit vorbei (Abbruch, Ablauf, Rücknahme), gelten wieder die normalen Regeln der externen Musik: bei stehender Uhr spielt er wieder, außer eigene Musik (die Unterbrechungsmusik, die nach `stoppage_delay_s` startet) oder ein Effekt mit `music_bed: pause` läuft; bei laufender Uhr ist er stumm. Die frühere Regel "stumm, bis die Uhr wieder läuft" entfällt.
* **Vorhören:** das Vorhören über den Pi (Kachel-Editor, `preview`) bleibt in der Auszeit erlaubt (Effekt-Ebene, nur bei stehender Uhr, wie sonst).
* **Kein MUSIK STOPP:** der Halt ist nicht die gespeicherte Sperre (die gehört dem Server, wird gespeichert und braucht MUSIK START), sondern folgt dem Snapshot im
  Sound-Prozess; ein Neustart des Prozesses mitten in der Auszeit hält sofort wieder. Er benutzt dieselbe **Folgenummer** wie MUSIK STOPP und dieselben Prüfungen in `_start`
  (vor und nach dem Start der Stimme): ein Abspielen, das vor der Auszeit am Tor war, startet keine Stimme. MUSIK STOPP gilt zusätzlich und hat Vorrang (`locked`).
* **Anzeige:** `sound.timeout_hold` im Status; die Leiste auf der Spiel-Seite zeigt "Auszeit: Musik aus" (`sound.timeoutShort`).
* Eisdisco und Freier Lauf kennen keine Auszeit; der Halt kommt dort nie vor.

### Sprünge des Spielstands (Wiederherstellen, Import, Reset, Modus)

`POST /api/game/restore`, ein Reset oder ein Moduswechsel lassen Tore und Strafen springen; das ist kein Spielgeschehen und spielt nichts.
Der Snapshot hat keine Spiel-ID und keinen Wiederherstell-Zähler (und `state.py` bleibt unverändert), daher wird ein Sprung an seiner Form erkannt, bei
stehender Uhr: Es kommt etwas dazu (Tor oder Strafe) und gleichzeitig etwas, das keine einzelne Bedienung zugleich ändert: ein Team mehr als ein Tor, beide
Teams ein Tor, ein Torstand sinkt, die Zeit hat sich bei stehender Uhr um mehr als 1 s verschoben, das Drittel wechselt anders als "nächstes Drittel",
ein anderer Modus. Ebenso ein Drittelwechsel in eine Pause oder ins Spielende ohne Tor oder Strafe (wiederhergestellte Pause). Bei einem Sprung bleiben nur die
Ausblendungen (Uhr-Start, Pausenende), sonst spielt nichts; eine Logzeile.
Grenze: Unterscheidet sich der wiederhergestellte Stand vom aktuellen nur um genau ein Tor oder eine Strafe und sonst nichts (gleiche Zeit, gleiches Drittel),
spielt dieses eine Ereignis. Ein Reset spielt ohnehin nichts (alles sinkt). Genau ginge es nur mit einem Zähler im Snapshot (Änderung an `state.py`).

### MUSIK STOPP

**Seit Issue #372 (Besitzer 2026-12-13) gibt es MUSIK STOPP / MUSIK START weder in der Oberfläche noch als Route**: `POST /api/sound/lock` und
`POST /api/sound/unlock` antworten **410** `{"detail": {"code": "removed", "message": "..."}}` (nur Bediener, wie bisher: ein Zuschauer bekommt 401,
ein Trainer-Handy 403) und ändern nichts. Die Pause-Taste pausiert nur den laufenden Song (`/player/pause`); der nächste Uhrstopp startet die
Unterbrechungsmusik (Issue #339: der Uhrstart beendet jeden manuellen Musikzustand, auch die Pause des Bedieners), der Uhrstart beendet sie (Issue #324).
Bei jedem Start hebt der Server eine früher gespeicherte Sperre auf (`sound-lock.json`, oder `sound` `locked` in `sound-settings.json` / `config.json`
älterer Versionen) und schreibt `{"locked": false}` (so ist auch eine ältere Version nach einem Rollback nicht gesperrt; ein gescheitertes Schreiben
wird geloggt, die Sperre ist trotzdem aus): keine Uhr bleibt stumm. Die unten beschriebene Mechanik bleibt in `sound/client.py`, `sound/daemon.py` und
`sound/service.py` (nur `SoundClient.request("lock")` erreicht sie, die Tests nutzen sie); `locked` im Snapshot ist daher immer `false`.

Die Sperre hat **genau einen Besitzer: den Server** (`sound/client.py`). Der Sound-Prozess entscheidet und speichert sie nie; er wendet nur an,
was der Server ihm sagt.

1. Der Server nimmt einen Mutex (denselben für MUSIK STOPP, MUSIK START und das Starten eines Sound-Prozesses), setzt die Sperre im Speicher (sie gilt
   ab jetzt: das Panel zeigt sie sofort, `play`, `play_event`, `test_tone` und `preview` lehnt schon der Server mit 423 ab), zählt eine
   **Folgenummer** hoch, gibt den neuen Zustand an den Speicher-Thread und reiht den Befehl `lock` mit Zustand und Folgenummer ein. Dann gibt er den
   Mutex frei (er wartet nie unter dem Mutex).
2. Im Sound-Prozess setzt der Leser bei einer neueren Folgenummer sofort das Sperr-Flag (automatische Ereignisse spielen ab da nichts mehr); den Rest
   macht **ein** Sperr-Thread, der die Befehle in der Reihenfolge des Servers abarbeitet und nur die **neueste** Folgenummer anwendet (eine ältere oder
   eine, hinter der schon eine neuere wartet, wird mit `stale` beantwortet und nicht ausgeführt). Er schickt **jeder Stimme gleichzeitig** (ein Thread
   je mpv, eigene IPC-Verbindung und eigenes Lock je Stimme) Lautstärke 0 und Pause, direkt am Player und nicht über den Sound-Worker (der kann gerade
   in der IPC einer hängenden Stimme stecken). Eine Stimme, die das nicht **binnen 150 ms** bestätigt, wird mit SIGKILL beendet (danach höchstens
   0,1 s Warten auf das Ende des Prozesses). Stille hängt also nie davon ab, dass eine Stimme antwortet.
3. Dann quittiert der Sound-Prozess dem Server ("still") und reiht die Buchhaltung des Mixers und das Stummschalten des Bluetooth-Stroms mit Vorrang ein.
4. Kommt die Quittung nicht binnen 0,35 s (der ganze Sound-Prozess hängt), antwortet der Sound-Prozess mit einem Fehler oder stirbt er vorher, tötet
   der Server dessen **ganze Prozessgruppe** (Sound-Prozess und alle mpv) und startet einen neuen, gesperrten Prozess. Auch dann ist es nach
   spätestens etwa 0,36 s still. Weil der Bluetooth-Strom des Handys (PipeWire) nicht in dieser Prozessgruppe läuft, schaltet der Server ihn dann zusätzlich mit `pactl` stumm
   (`silence_bluetooth_streams`, auf einem eigenen Thread, nie in der asyncio-Schleife, höchstens einer gleichzeitig). Ebenso, wenn gerade kein
   Sound-Prozess läuft oder er noch startet (niemand könnte ihn sonst stumm schalten).
5. Ein Sound-Prozess, der beim Drücken noch startet (noch kein `hello`), wird nicht abgewartet und nicht getötet; das zählt also auch nicht für den
   Abstand zwischen Neustarts. Jeder Prozess startet mit dem Zustand, den der Server beim Start unter dem Mutex gelesen hat (`--locked`, `--seq`), und
   **nach jedem `hello` schickt der Server sofort den aktuellen Zustand** (Abgleich; vorher gehen keine Spielstands-Snapshots an den Prozess). Ein
   Prozess, der kurz vor MUSIK STOPP gestartet wurde, endet so trotzdem gesperrt.

MUSIK START läuft genauso (Mutex, Zustand, Folgenummer, Befehl `unlock`); der Server wartet höchstens 2 s auf `resumed` und antwortet danach trotzdem
`{"ok": true, "locked": false, "resumed": false}`: der Befehl bleibt eingereiht und wird angewendet, sobald der Prozess ihn liest (Befehle zur
Sperre werden nie verworfen, nur von neueren überholt; scheitert das Anwenden im Prozess, wird er neu gestartet, entsperrt). Bei schnellen
Wechseln gilt also immer der **letzte** Tastendruck, im Server, im Sound-Prozess und in der Datei.

Gespeichert wird die Sperre **nur vom Server** in `data/sound-lock.json` (`{"locked": true}`; temporäre Datei, fsync, Umbenennen) auf einem eigenen
Thread, der immer den neuesten Zustand schreibt; der Mutex wird dabei nicht gehalten, Stille und der nächste Tastendruck warten also nie auf die
SD-Karte. Fehlt die Datei, gilt einmalig die Sperre, die ältere Versionen in `sound-settings.json` (beziehungsweise `config.json`) unter `sound`
gespeichert hatten; ein dort gespeichertes `locked` wird sonst nicht mehr beachtet. Ist `sound-lock.json` unlesbar, gilt "nicht gesperrt" (mit
Logzeile, wie bisher bei den Einstellungen). Die Antwort wartet höchstens 1 s auf das Schreiben: schlägt es fehl (Speicher voll, schreibgeschütztes
Dateisystem), bleibt die Sperre trotzdem aktiv (der Wert im Speicher gilt), es gibt eine Logzeile und die Antwort
`{"ok": true, "locked": true, "persisted": false, "warning": "..."}` (Status 200); nach einem Neustart des Dienstes wäre sie dann weg. Dauert das
Schreiben länger, antwortet der Server nach 1 s ohne Warnung (still ist es längst). Für MUSIK START gilt dasselbe.

Die Sperre (früher `POST /api/sound/lock`, Taste **MUSIK STOPP**): **harter Schnitt** (keine Ausblendung mehr): Effekte sind sofort still und werden beendet;
die **Musik wird stumm und pausiert, Titel und Position bleiben erhalten** (kein Ticker nötig, mpv bleibt pausiert; eine getötete hängende Stimme ist
weg); der Bluetooth-Strom wird sofort stumm (auf dem Pegel-Thread).
Solange gesperrt: `play`, `play_event`, `test_tone` antworten **423 `locked`**, automatische Ereignisse und Hintergrundmusik spielen nichts.
Die Sperre bleibt über Uhr-Start und Pausen, bis entsperrt wird (früher `POST /api/sound/unlock`, Taste **MUSIK START**); ein Neustart des Dienstes
hebt sie auf (Issue #372).
`unlock` `{"resume": true}` (Vorgabe, Body darf fehlen): die pausierte Musik läuft von der gemerkten Position weiter, mit 1 s Einblenden
(`{"ok", "locked": false, "resumed": bool}`); `resume: false` verwirft sie. War nichts pausiert, wird nur entsperrt; sonst startet Entsperren nichts von selbst, mit einer Ausnahme (Entscheidung des Betreibers
2026-12-12, Issue #339): in einer Unterbrechung (Uhr steht im Drittel, keine Auszeit) startet MUSIK START, wenn nichts fortzusetzen ist, sofort die
Unterbrechungsmusik, ohne die Verzögerung. Setzt es in einer Unterbrechung einen gehaltenen Ereignis-Song (Torsong) fort, folgt nach dessen Ende die Unterbrechungsmusik wie nach jedem Torsong (Issue #345). Die Sperre selbst bleibt über Uhrstart und Uhrstopp bestehen; nur MUSIK START hebt sie auf.
Ein Uhr-Start (Anpfiff) beendet eine pausierte Kachel mit `stop_at_faceoff` oder Pausenmusik wie sonst. Nach einem Neustart des Dienstes sind die pausierte Musik und die Sperre weg.
Einen eingebauten "Horn"-Sonderfall gibt es nicht (das Spielfeld-Horn hängt an der Anzeigetafel, nicht am Sound).

## API

Rollen wie im Rest der App: **Bediener** (Panel am Pi, gekoppelte Geräte) und **Admin** (PIN entsperrt). Betrachter bekommen 401.
Fehler: HTTP-Status und `{"detail": {"code": "<code>", "message": "<deutscher Text>"}}` (Anfragefehler der Validierung: Standard-422 von FastAPI).
Zahlen, die außerhalb liegen, lehnt die Eingabe mit 422 ab (Lautstärke 0 bis 1).

### Bediener

| Aufruf | Antwort |
|---|---|
| `GET /api/sound/status` | der `sound`-Block unten |
| `POST /api/sound/play` `{"tile_id"}` | `{"ok": true, "tile_id"}`; 404 `not_found`, 409 `no_sound`, 423 `locked`, 503 `unavailable`/`player_failed` |
| `POST /api/sound/play_event` `{"event"}` | `{"ok": true, "event", "tile_id"}` (ignoriert `auto`); 422 `bad_event`, 409 `nothing_to_play`, 423, 503 |
| `POST /api/sound/stop` `{"layer": "music"\|"effects"\|"all"}` (Vorgabe `all`) | `{"ok": true, "stopped": n}`; blendet aus (Musik 0,6 s oder `fade_out_ms`), sperrt nicht |
| `POST /api/sound/lock`, `POST /api/sound/unlock` | **410** `removed` (Issue #372: MUSIK STOPP gibt es nicht mehr; nichts ändert sich) |
| `POST /api/sound/volume` `{"master"?, "music"?}` (0 bis 1) | `{"master", "music"}`; gilt sofort, bleibt gespeichert |
| `GET /api/sound/board` | das Board (Schema oben) |
| `GET /api/sound/library` | `{"sounds": [{"id", "name", "ext", "size", "duration_ms", "added_at", "used_by": [tile_id]}], "free_bytes"}` |
| `GET /api/sound/library/{id}/file` | die Datei (Vorhören im Browser) |
| `GET /api/sound/library/{id}/cover` | das gespeicherte Cover (JPEG oder PNG, einen Tag im Cache); 404 `not_found` ohne Cover, siehe [Titelbilder](#titelbilder) |
| `GET/PUT /api/sound/disco`, `POST /api/sound/disco/play`, `/pause`, `/next` | Eisdisco-Playlist und Wiedergabe (älterer Weg), siehe "Eisdisco" |
| `GET /api/sound/playlists`, `POST /api/sound/playlists` `{"name"}`, `POST /api/sound/playlists/{id}/clone`, `PUT/DELETE /api/sound/playlists/{id}` | Playlists, siehe "Musik und Playlists" |
| `PUT /api/sound/events/{event}` `{"playlist_id", "auto"?, "youth_playlist_id"?}` | Ereignis an eine Playlist binden (Bedienrolle, ohne PIN: Musik, „Playlisten für Ereignisse“; Issue #350); 409 `bad_binding` für `eisdisco` |
| `POST /api/sound/player/play` `{"playlist_id"?, "usb"?}`, `/pause`, `/next`, `/prev` | der Musik-Player, siehe "Musik und Playlists" |
| `GET /api/sound/external`, `POST /api/sound/external/{prev\|playpause\|next}` | externe Quelle, siehe "Externe Geräte" |
| `GET /api/sound/bluetooth`, `POST /api/sound/bluetooth/pairing` `{"on"}`, `POST /api/sound/bluetooth/confirm` `{"id", "accept"}` | Bluetooth: Status mit bekannten Geräten, Koppeln an/aus, Antwort auf die Kopplungsanfrage, siehe "Bluetooth" |
| `POST /api/sound/bluetooth/devices/{adresse}/connect` / `disconnect`, `DELETE /api/sound/bluetooth/devices/{adresse}` | Bluetooth: verbinden, trennen, entfernen (das Panel fragt vor dem Entfernen nach) |
| `POST /api/sound/library/upload`, `/library/zip`, `PATCH /api/sound/library/{id}` | wie unten unter Admin beschrieben, seit 2026-11-22 für jeden Bediener |
| `GET /api/sound/usb`, `GET /api/sound/usb/files`, `POST /api/sound/usb/import` | ebenso; `files` trägt `title`, `artist`, `album` (ID3) |

### Admin

| Aufruf | Antwort |
|---|---|
| `GET /api/sound/backups`, `POST /api/sound/backups/restore` `{"name"}` | die Sicherungen des Boards (neueste zuerst) und das Zurückholen, siehe "Sicherungen" |
| `GET /api/sound/sync-record`, `PUT /api/sound/sync-record` | der Besitz-Eintrag des Musik-Abgleichs (`{v: 1, tiles, playlists, sounds}`: IDs dessen, was `stadionuhr-api music sync` gemacht hat; docs/API.de.md), gespeichert in `<data>/music-sync.json`; die Antwort hat außerdem `now` (Gerätezeit) und, solange ein Abgleich läuft, seine `lease`; ein `PUT` mit `lease: {id, ttl_s, hold?}` nimmt, erneuert (mit `hold` nur solange der Aufrufer sie noch hält, sonst 409 `lease_lost`) oder (ttl 0) gibt die Sperre zurück, jedes andere Schreiben ist solange sie gehalten wird 409 `locked`; 422 `bad_record`. Ein Eintrag in `GET /api/sound/library` ohne `sha256`, dessen Datei fehlt, trägt `file_missing: true` |
| `GET /api/sound/notices`, `POST /api/sound/notices/dismiss` | einmalige Hinweise (eine alte Bindung eines Ereignisses an Eisdisco wurde gelöst) und das Wegklicken, siehe "Eigene Kacheln" |
| `POST /api/sound/library/upload` (multipart, Feld `files`, mehrere; **Bediener**) | `{"added": [Eintrag], "rejected": [{"name", "reason"}]}`, Status 200 auch bei teilweiser Ablehnung |
| `POST /api/sound/library/zip` (multipart, Feld `file`) | wie oben; Dateien im ZIP werden einzeln geprüft und flach gespeichert (Pfade im ZIP werden nie verwendet) |
| `PATCH /api/sound/library/{id}` `{"name"}` | der Eintrag |
| `DELETE /api/sound/library/{id}` | `{"ok": true}`; **409 `in_use`** mit `detail.usages: [{"tile_id", "label"}]`, solange Kacheln den Ton nutzen |
| `GET /api/sound/usb` | `{"volumes": [{"path", "label", "free_bytes"}]}` (eingehängte Datenträger unter `/media/*` und `/run/media/*`) |
| `GET /api/sound/usb/files?volume=<path>` | `{"files": [{"path", "size"}]}` (Audio nach Endung, bis 3 Ebenen tief, höchstens 500) |
| `POST /api/sound/usb/import` `{"volume", "paths": [relativ]}` | wie Upload (Typ wird an den Magic Bytes geprüft); 404 `unknown_volume` |
| `PUT /api/sound/board` (Body = Board-JSON) | das gespeicherte Board; 422 `bad_board`, 413 `too_large` (2 MB) |
| `POST /api/sound/board/import` `{"export": <hockey-online-Datei als Objekt oder Text>, "dry_run": false}` | `{"applied", "board", "report"}` |
| `GET/PUT /api/sound/settings` `{"output_device"?, "duck_level"?, "stoppage_delay_s"? (0 bis 30)}` | `{"output_device", "duck_level", "stoppage_delay_s", "volume"}` |
| `GET /api/sound/devices` | `{"devices": [{"name", "device"}]}` (aus `pactl list short sinks`) |
| `POST /api/sound/test_tone` (auch Bediener) | `{"ok": true}`: 3 s Sinus 440 Hz über dasselbe Ausgabegerät |
| `POST /api/sound/preview` `{"tile_id"}` | **Vorhören über den Pi** (Kachel-Editor): der Ausschnitt der Kachel (`start_ms` bis `end_ms`, ihre Blenden) mit halbem Pegel auf der Effekt-Ebene ohne Wirkung auf die Musik, nie in Schleife; ein neues Vorhören ersetzt das alte, der Anpfiff beendet es. `{"ok": true, "tile_id"}`; **409 `clock_running`** solange die Spieluhr läuft, 423 `locked`, 404, 409 `no_sound`, 503 |
| `POST /api/sound/preview/stop` | `{"ok": true, "stopped": n}`: Vorhören aus (0,3 s) |

Uploads: die Rolle wird **vor** dem Lesen des Bodys geprüft (kein `File()`-Parameter, `stadionuhr/upload.py`), `Content-Length` ist Pflicht (411) und
begrenzt: lose Dateien 256 MB und 50 Dateien je Anfrage, ZIP 300 MB (413 `too_large`, auch wenn die Angabe lügt: gezählt wird beim Lesen); nur
`multipart/form-data` (415). Board-JSON: höchstens 2 MB und 64 Ebenen tief, sonst 422 `bad_board` (nie 500); unendliche Zahlen aus `1e999` gelten
im Import als keine Zahl.

Upload-Prüfungen (je Datei): Typ nur an den **Magic Bytes** (mp3, ogg, wav, m4a, flac; die Endung zählt nicht), höchstens **50 MB**,
Ablehnung bei **weniger als 500 MB** freiem Speicher (507 `disk_full`), Name wird bereinigt (kein Pfad, keine Steuerzeichen), gespeichert
als `<uuid>.<ext>`, Originalname nur im Index. Titel, Interpret, Album und Titelnummer (`sound/meta.py`) legt der Index als `title`, `artist`,
`album`, `track` ab; ohne Tag bleibt `title` leer und die Anzeige nimmt den Namen (den ein Umbenennen ändert). Quellen, jede Lesung begrenzt:
MP3 nur über den kleinen ID3-Leser `sound/tags.py` (v2.2 bis v2.4, sonst v1/v1.1; höchstens 200 Frame-Köpfe und 64 KB je Tag, Coverbilder werden
übersprungen; der ID3-Parser von `mutagen` braucht für einen Tag aus winzigen Frames etwa 5 s je MB); FLAC, OGG und M4A über `mutagen`
(Abhängigkeit in `pyproject.toml`, auf dem Pi `python3-mutagen`) auf einer Kopie der ersten 256 KB (OGG dazu die letzten 64 KB, FLAC nur
STREAMINFO und VORBIS_COMMENT, Cover nie gelesen); beim Hochladen zuletzt `ffprobe` (Format-Tags und Tags des ersten Audio-Streams, bei OGG stehen die Vorbis-Kommentare am Stream; nur `-protocol_whitelist file`, Demuxer nach den Magic
Bytes, höchstens 10 s), falls installiert: das holt M4A mit `moov` hinter den ersten 256 KB und OGG nach einem großen Bild nach; beim Start nicht. Ohne `mutagen` läuft alles weiter: MP3-Tags und FLAC-Länge kommen ohne Bibliothek, der Rest von `ffprobe` oder bleibt leer.
Beim Start liest die Bibliothek nur Dateien, die neu im Index sind oder sich geändert haben (Stempel `sig`: mtime und Größe), ohne `ffprobe`,
höchstens 5 s lang (der Rest beim nächsten Start; das Hello an den Server ist nach 15 s fällig) und speichert den Index dabei jede Sekunde;
Einträge mit Tags aber ohne Stempel (vor diesem Stand oder aus einer Sicherung) behalten ihre Tags und bekommen nur den Stempel. USB-Listen lesen
nur mit `sound/tags.py` (kein `mutagen`, kein `ffprobe`). Länge: `wave` (WAV), MP3-Frame-Köpfe (`mutagen` MPEGInfo, Tag übersprungen),
FLAC STREAMINFO, `mutagen` auf der Kopie (OGG, M4A), sonst `ffprobe`, sonst `null`. Sicherungen tragen `title`, `artist`, `album`, `track`. Jeder Bibliothekseintrag trägt außerdem `sha256`, das SHA-256 des Dateiinhalts (hex): beim Speichern eines Uploads berechnet, für ältere Dateien nach dem Start im Hintergrund (ein Thread mit niedriger Last, der eine Datei nach der anderen liest und den Index jede Sekunde speichert; der Start selbst liest dafür nichts) und verworfen, wenn sich eine Datei hinter dem Rücken der Bibliothek ändert. Der Musik-Abgleich (docs/API.de.md) erkennt Songs daran.
ZIP: höchstens 300 MB, 200 Dateien, 500 MB entpackt, Kompressionsfaktor 100 (ab 1 MB), keine Symlinks, keine verschlüsselten Einträge, Einträge
mit `..` oder absolutem Pfad werden abgelehnt. Gründe in `rejected[].reason`: `bad_type`, `too_large`, `disk_full`, `library_full`, `unsafe_path`,
`symlink`, `encrypted`, `zip_bomb`, `bad_zip`, `unreadable`. Ganze ZIP-Fehler: 413 `zip_too_many`, `zip_too_large`, `too_large`; 415 `bad_zip`.

### Snapshot (WebSocket und `GET /api/state`)

Der Zustand, den das Panel ohnehin bekommt, hat zusätzlich:

```json
"sound": {
  "available": true,
  "locked": false,
  "music": {"playing": true, "paused": false, "held": false, "tile_id": "t1", "name": "Torlied", "pos_ms": 4200, "dur_ms": 31000},
  "effects": [{"tile_id": "t9", "name": "Sirene", "pos_ms": 300, "dur_ms": 3000}],
  "volume": {"master": 0.8, "music": 1.0},
  "bluetooth": {"available": true, "pairing": false, "pair_remaining_s": null, "connected": true, "playing": true,
                "request": null, "busy": false, "error": null, "rev": 17},
  "error": null
}
```

* `timeout_hold`: `true`, solange eine Auszeit läuft (Musik aus, siehe "Auszeit: Musik aus"); `locked` ist das interne MUSIK STOPP, seit Issue #372 immer `false` (bleibt für ältere Clients).
* `available`: `mpv` ist installiert. `music.held` ist `true` nach MUSIK STOPP: `playing: false`, `paused: true`, `tile_id`, `name`, `pos_ms`, `dur_ms` bleiben gesetzt (Anzeige "pausiert bei 1:23"). `music.playing` ist `false` mit `null`-Feldern, wenn nichts läuft (während des Ausblendens zählt der alte Song nicht mehr). `pos_ms` und `dur_ms` beziehen sich auf den gespielten Ausschnitt (ab `start_ms`), `null` solange unbekannt.
* `locked` ändert sich sofort (der Spielstand wird neu veröffentlicht), `pos_ms` etwa alle 0,2 s im Snapshot. Der Fernzugriff (WebRTC-Datenkanal,
  `remote/commands.py`) schickt den Zustand nur bei Änderung; die Positionen (`music.pos_ms`, `effects[].pos_ms`) zählen dabei nicht als Änderung und
  gehen höchstens einmal je Sekunde mit (sonst bei laufender Musik alle 0,2 s der ganze Zustand).
* Vorhören erscheint in `effects` mit `"preview": true`.
* `bluetooth` trägt **keine Namen und Adressen** (den Snapshot sieht jeder Betrachter): nur Schalter, die Kennung einer offenen Kopplungsanfrage
  (`request`) und `rev`, das bei jeder Änderung der Details steigt; das Panel holt die Details dann über `GET /api/sound/external` (Bediener).
* `error`: `null` oder `player_failed` (mpv startet nicht).

## Musik und Playlists (Entscheidung des Betreibers 2026-11-22)

**Rechte:** Jeder Bediener (ohne Admin-PIN) darf jede Playlist anlegen, umbenennen, ändern und löschen, auch die Eisdisco-Playlist, Titel hochladen und
vom USB-Stick in die Bibliothek übernehmen. Admin bleibt nur für das Löschen von Tönen der Bibliothek, das Board als Ganzes (`PUT /api/sound/board`,
Import) und die Systemeinstellungen (Ausgabe, Sicherungen zurückholen). Auch die Bindung der Spielereignisse an Playlists dürfen Bediener (Issue #350):
die Seite Musik hat im Kopf der Liste die Taste „Playlisten für Ereignisse“ (`#sound/events`), eine Zeile je Ereignis, das der Server kennt
(`board.events`, in seiner Reihenfolge, neue Ereignisse erscheinen ohne Änderung am Panel): die Playlist oder „Nichts“, Automatisch, Zufall und
Wiederholen dieser Playlist (sie gehören zur Playlist, alle Ereignisse darauf teilen sie), der Vorspann-Sound. Jede Änderung ist ein Aufruf
(`PUT /events/{event}` oder `PUT /playlists/{id}`) und steht sofort in `soundboard.json` (übersteht Neustart und Update). Admin, Sounds,
Ereignisse zeigt dieselben Zeilen und dazu die Verzögerung der Unterbrechungsmusik (nur Admin). Wer ändern darf: Bediener und Admin; ein
Betrachter (Gast, Anzeige) bekommt 401, ein Trainer-Handy 403 (`tests/test_event_playlists_350.py`).

* **Playlists:** `GET /api/sound/playlists` liefert jede Playlist als `{"id", "name", "tracks": [{"tile_id", "sound_id", "name", "title", "artist",
  "duration_ms", "cover", "missing"}], "shuffle", "repeat", "bound": [Ereignis]}`; die Eisdisco-Playlist und die Playlist Freier Lauf stehen immer darin, in dieser Reihenfolge ganz vorn (leer, bis sie zum ersten Mal geändert werden).
  `POST` `{"name"}` legt eine an (ID `pl` + 8 Hex), `PUT /{id}` `{"name"?, "tile_ids"?, "add_sound_ids"?, "shuffle"?, "repeat"?}` benennt um, ordnet
  um oder entfernt (`tile_ids`: eine Auswahl der eigenen Einträge in neuer Reihenfolge, sonst 409 `bad_tiles`), hängt Bibliothekstitel an (je eine neue
  Kachel, außer die Playlist spielt den Ton schon) und setzt Zufall und Wiederholen. `DELETE /{id}` löscht; ein Ereignis, das auf sie zeigte, ist danach ohne Musik.
* **Duplizieren (Issue #447):** `POST /api/sound/playlists/{id}/clone` (ohne Body) macht aus jeder Liste eine neue gewöhnliche Liste, auch aus den Modus-Listen
  (Eisdisco, Freier Lauf, Eiskunstlauf, Training, auch solange sie noch leer sind), und antwortet mit ihrer Ansicht. Der Sound-Prozess schreibt sie in **einem**
  Board-Schreibvorgang unter seiner Datensperre, zwei Geräte erzeugen also nie eine halbe Kopie. Die Kopie heißt `<Name> (Kopie)`, dann `<Name> (Kopie 2)`, `(Kopie 3)` ..., solange
  der Name vergeben ist (Groß- und Kleinschreibung egal, so gekürzt, dass der Name in 60 Zeichen passt). Sie hat dieselben Einträge in derselben Reihenfolge, Zufall und Wiederholen und **eine eigene Kachel
  je Eintrag** (derselbe Ton, Name, Start, Ende, Ausblenden, Pegel: eine Kopie mit neuer ID und `"origin": "playlist:<neue ID>"`). Entfernen, Hinzufügen, Sortieren oder ein anderer Startpunkt in einer Liste
  ändert die andere nie, und das Löschen der Vorlage lässt die Kopie ganz. Es wird keine Audiodatei kopiert (die Kacheln nennen dieselben Bibliothekstöne). Die Kopie hängt an keinem Ereignis und
  keinem Nachwuchs-Ereignis (nichts spielt anders, bis sie gewählt wird), hat kein `rank` und keine `group` (sie steht unter "Eigene") und gehört nicht zum Eintrag des Musik-Abgleichs: ein Abgleich lässt sie in Ruhe wie jede Liste von der Uhr.
  Fehler: 404 `not_found`; 422 `too_many` mit der Meldung "Es gibt schon 100 Playlists: zum Duplizieren zuerst eine löschen." an der Listengrenze oder wenn die Kacheln 1000 überstiegen. Rechte wie bei `POST /playlists`: Operator und Admin; ein Trainer-Handy darf jede Liste kopieren, die Kopie gehört ihm (sie zählt zu seinen 5 Listen, den 20 insgesamt und den 20 freigehaltenen Plätzen, 409 `too_many`). Das Panel bietet "Duplizieren" dort, wo eine Liste bearbeitet wird (Musik, Admin Sounds Playlists, Trainer-Handy "Meine Playlists"); danach ist der Namensdialog offen ("Name der Kopie"), Abbrechen behält `<Name> (Kopie)`.
* **Eigene Kacheln:** Eine Playlist legt für Bibliothekstitel Kacheln an und vermerkt das an der Kachel: `"origin": "playlist:<id>"`. Nur solche
  Kacheln löscht sie, und nur, wenn keine Playlist sie mehr enthält; über den Besitz entscheidet nie die ID (eine Admin-Kachel `tore-tusch` in der
  Playlist `tore` oder `disco-x` in Eisdisco ist fremd und bleibt). Neue IDs: `disco-<12 Zeichen der Ton-ID>` bzw. `<höchstens 40 Zeichen der
  Playlist-ID>-<12 Zeichen>`, mit `-2`, `-3` ... bei Gleichheit, also immer höchstens 64 Zeichen. **Alte Boards** (ohne `origin`): eine Kachel, die der
  frühere Eisdisco-Editor angelegt hat (ID genau `disco-` plus die ersten 12 Zeichen ihrer eigenen Ton-ID, eventuell `-<n>`) und die nur die
  Eisdisco-Playlist enthält, gilt als deren eigene; jede andere bleibt fremd. Eine Playlist-Änderung ändert nie eine Ereignis-Bindung. Kein Ereignis
  darf auf `eisdisco` zeigen: `normalize_board` löst eine solche Bindung, `PUT /events` lehnt sie ab. Löst das Laden, `PUT /board` oder das Zurückholen
  einer Sicherung eine solche Bindung, merkt sich der Sound-Prozess einmalig einen Hinweis ("Ereignis Tor Heim war an Eisdisco gebunden und wurde
  gelöst"), den die Admin-Seite Sound oben zeigt, bis er mit "Verstanden" weggeklickt wird (`GET /api/sound/notices`, `POST /api/sound/notices/dismiss`,
  Admin; gespeichert in `<data>/sound-notices.json`; das bereinigte Board wird beim Laden einmal gespeichert, der Hinweis entsteht also nur einmal).
* **Die Seite Musik** ist der zentrale Player, jederzeit nutzbar (etwa für freies Laufen während eines Spiels): Quelle wählen (Playlists, USB-Stick wenn
  eingesteckt, "Bluetooth / Handy"), die Wiedergabe-Leiste, eine scrollbare Playlist, "Aus der Bibliothek" mit Suche
  (Titel, Interpret, Dateiname; Umlaute gefaltet: "Arzte", "Aerzte" und "Ärzte" finden dasselbe) und die Playlist-Verwaltung (anlegen, umbenennen, löschen; erreichbar aus
  der Playlist-Auswahl, siehe unten). Im normalen Modus spielt ein Tipp auf einen Titel ihn ab (`POST /player/play` mit `tile_id`); es gibt keine Sortier- oder Löschtasten.
  "Bearbeiten" öffnet den Bearbeiten-Modus: je Titel ein Ziehgriff (Touch und Maus, Pointer-Events) und eine Löschtaste, die Nummern folgen sofort der Reihenfolge;
  "Verwerfen" stellt die Liste wieder her, "Speichern" sendet die neue Reihenfolge einmal (`PUT /playlists/{id}` mit `tile_ids`). Vor "Speichern" ändert sich am Gerät nichts.
  "Speichern" liest die Liste zuerst neu und führt zusammen: Reihenfolge und Löschungen des Bearbeiten-Modus für die Titel, die noch auf dem Gerät sind, Titel, die ein anderes Panel
  inzwischen hinzugefügt hat, hinten angehängt, Titel, die ein anderes Panel entfernt hat, fallen weg; dann ein `PUT`. Schlägt er fehl, bleibt der Bearbeiten-Modus mit dem Entwurf offen
  und der Grund wird gezeigt. Eine Liste aus der Einstellungsdatei (sie hat einen gespeicherten `rank`) zeigt im Bearbeiten-Modus einen Hinweis: Der nächste Musik-Abgleich stellt die
  Reihenfolge wieder her, denn die Einstellungsdatei ist die Quelle.
  Die Playlists der Spielereignisse (Tor, Strafe, Bully ...) stehen dort auch, in der Gruppe Spiel (Issue #179); gebunden werden sie unter „Playlisten für Ereignisse“ (siehe Rechte oben). Die frühere Kachelwand der
  Ereignisse ist von der Musik-Seite entfernt.
* **Lautstärke:** Genau ein Regler, die Gesamtlautstärke, in der Kopfleiste (Lautsprecher-Knopf mit Prozent; ein Tipp öffnet den Crescendo-Keil, er schließt nach 4 s oder bei einem Tipp daneben). Die Eismeister-Seite nutzt denselben Knopf der Kopfleiste (Issue #50); das Trainer-Handy hat denselben Knopf in seiner Musik-Karte (Issue #75). Auf den Musikseiten (Musik, Eisdisco, Freier Lauf, Eiskunstlauf, Training) gibt es keinen eigenen Regler. Der Musikpegel
  (Lieder gegen Effekte) ist eine Einstellung unter Mehr, Sound, Ausgabe. Ein Zustand vom Server überschreibt nie einen Wert, den der Finger gerade setzt:
  während des Ziehens, in der Entprellzeit und bis der Server den gesendeten Wert bestätigt (höchstens 1,5 s) gilt der eigene Wert, gesendet wird immer der letzte.

### Wiedergabe-Leiste (überall gleich)

Zurück, Abspielen/Pause (ein Knopf, Symbol Play oder Pause, ohne Text), Weiter, Zufall, Wiederholen; "Läuft gerade" nimmt den freien Platz ein
(Quelle, Titel, Interpret, Zeit, Fortschritt). Die Zuordnung von Abspielen/Pause (`player-math.js`, `playAction`, Entscheidung des Betreibers
2026-11-22, Entscheidung des Besitzers 2026-12-13 zu Issue #372):

| Lage | Knopf zeigt | Druck bewirkt |
|---|---|---|
| Musik hörbar (überall: auch im **laufenden Spiel**, Drittelpause, vor dem Spiel, Spielende, Penaltyschießen, Eisdisco, kein Spiel) | Pause | einfache Pause (`/player/pause`); im Spiel startet der nächste Uhrstopp die Unterbrechungsmusik |
| sonst | Play | fortsetzen oder die gewählte Quelle starten (`/player/play`) |

Bis Issue #372 war die Taste im laufenden Spiel MUSIK STOPP (`/lock`) und unter der Sperre MUSIK START (`/unlock`); beides gibt es nicht mehr. Meldet
ein älterer Server noch `locked`, ändert das nichts: die Taste zeigt Play und spielt, sie entsperrt nie.

"Vor dem Spiel" heißt: der Server meldet die Vorspielphase (`pregame.active`, docs/SPEC.md 4.11: ein frisches Spiel bis zum ersten Start der
Spieluhr oder "Spiel beginnen"; auch mit einer Aufwärmstrafe oder einem Tor vor dem Anspiel), oder erstes Drittel, Uhr auf 0:00 und nie gelaufen, 0:0,
keine laufende Strafe. "Spielende" ist die Nachspielphase (Phase `final`, auch wenn die Tafel schon die Uhrzeit zeigt). "Musik hörbar" heißt: ein Lied der Musikebene läuft und der
Bediener hat es nicht pausiert (`sound.music.playing` und nicht `sound.music.user_paused`); der Knopf zeigt dann Pause, egal ob es aus dem Player, einer
Playlist eines Ereignisses oder der Hintergrundmusik kommt. **Effekte ändern den Knopf nie**: eine Hupe oder ein kurzer Jingle läuft darüber, und auch ein
Effekt mit Bett "Pause", der das Lied kurz anhält (`music.paused`), lässt den Knopf auf Pause. Die Startseite hat dieselbe Taste in ihrer kleinen Leiste
(statt des früheren MUSIK-STOPP-Knopfs); sie ist überall eine einfache Pause.

Die interne Sperre bleibt beim Server (eigener Zustand mit Folgenummern, gesperrte Aufrufe; seit Issue #372 setzt sie nichts): `player/play`, `/next`,
`/prev` (und die `disco`-Aufrufe) würde der Client im Server unter ihr mit **423** ablehnen; `pause` geht immer. Keine Seite hat eine MUSIK-STOPP-Taste:
die Leiste der Spiel-Seite hat in jeder Phase das einfache Play/Pause, an der Stelle, an der im laufenden Spiel MUSIK STOPP war (gleich groß, Issue #372).

### Playlist-Auswahl (Issue #179)

Jede Stelle, an der eine Playlist gewählt wird (Musik, die Musikmodi Eisdisco, Freier Lauf, Eiskunstlauf und Training, die Eismeister-Seite, die Vor-dem-Spiel-Seite und
das Trainer-Handy), nutzt statt des Auswahlmenüs des Browsers eine Touch-Auswahl (`playlist-picker.js`): ein Knopf mit der aktuellen Liste; ein Tipp öffnet ein Blatt mit Zeilen von
mindestens 70 px, der aktuellen Liste mit Haken, der Anzahl der Titel in jeder Zeile, Gruppenüberschriften und unten "Playlists verwalten" (auf dem Trainer-Handy führt es zu "Meine
Playlists"). Die Playlists stehen in einer **gespeicherten Reihenfolge**, nicht alphabetisch:

* Das Board hält je Playlist zwei optionale Felder: `rank` (0 bis 9999, die Stelle der Liste in der Einstellungsdatei) und `group` (`spiel`, `eisdisco`, `weitere`, `eigene`),
  geprüft von `normalize_board`, erhalten von jeder Playlist-Änderung, von Sicherungen und von `PUT /board`; `GET /playlists` gibt beide zurück (`null`, wenn es sie nicht gibt).
* Der Musik-Abgleich (`stadionuhr-api music sync`) schreibt sie aus der Einstellungsdatei: `rank` ist die Stelle der Liste in `listen`, `group` das optionale `gruppe` der
  Liste (`Spiel`, `Eisdisco`, `Weitere` oder `Eigene`, in beliebiger Schreibweise; alles andere ist ein Fehler der Einstellungen). Eine Liste ohne `gruppe` bekommt am Gerät keine Gruppe und
  zählt als `spiel`, wenn sie an ein Spielereignis gebunden ist, sonst als `eigene`. Die Namen `Eisdisco`, `Freier Lauf`, `Eiskunstlauf` und `Training` sind die eigenen Listen der App (IDs
  `eisdisco`, `freierlauf`, `eiskunstlauf`, `training`), ein Abgleich macht also nie eine zweite Liste desselben Namens; sie lassen sich nicht an ein Spielereignis binden.
* Reihenfolge in der Auswahl: Gruppe `spiel` (die Überschriften heißen "Spiel", "Eisdisco", "Weitere", "Eigene"), dann `eisdisco`, `weitere`, `eigene`; innerhalb einer Gruppe die Listen
  mit `rank` nach `rank`, danach die an Spielereignisse gebundenen in Spielreihenfolge (Tor Heim, Tor Gast, Strafe Heim, Strafe Gast, Auszeiten, Drittelbeginn und -ende, Unterbrechung, Pause), danach die übrigen alphabetisch (deutsche Sortierung, Zahlen natürlich, `byName`). Die eigenen Listen des Besitzers und die eigenen Listen der App, die die Datei nicht
  nennt, kommen daher zuletzt, alphabetisch. Gibt es nur eine Gruppe, entfallen die Überschriften. Die Auswahlen der Musik-Seite, der Musikmodi, der Eismeister-Seite und der Vor-dem-Spiel-Seite zeigen jede Playlist, auch die an Spielereignisse gebundenen
  (Gruppe `spiel`, in ihrer gespeicherten Reihenfolge), damit der Besitzer Unterbrechung, Pause, Tor Gast und die anderen von Hand wählen und spielen kann; eine Liste, die aus dem Player
  gespielt wird, nutzt die Startpunkte ihrer Kacheln wie im Spiel. Die eigenen Listen der App (Eisdisco, Freier Lauf, Eiskunstlauf, Training) lassen sich weiterhin nicht an ein Ereignis binden.

### Abspielen während des Spiels (Issue #179)

Läuft ein Spiel auf dem Board, startet Play (die Taste der Kopfleiste und die eigene Taste der Musik-Seite) nicht die gewählte
Liste: In der Phase `game` (nicht vor oder nach dem Spiel, nicht Eisdisco) spielt es die an das Ereignis **`stoppage`** gebundene Liste (Unterbrechung, mit Startpunkten), solange die Periode
läuft oder die Uhr im Spiel steht, und in einer Pause die an das Ereignis **`intermission`** gebundene Liste (Pause, ganze Songs). Die Listen werden über die Ereignis-Bindungen gefunden
(`bound` von `GET /playlists`), nie über den Namen; ohne Bindung spielt die gewählte Liste. Ein USB-Stick oder Handy, das der Bediener gewählt hat, bleibt. Sonst (vor dem Spiel, danach,
Eisdisco, kein Spiel) spielt Play die gewählte Liste, oder setzt die laufende Quelle fort, wo kein Player zu sehen ist. Tooltip und Aria-Label der Taste nennen die Liste, die sie startet
("Abspielen: Unterbrechung"). Das Penalty-Schießen zählt als Spiel (Unterbrechungsliste). Hat die gebundene Liste keinen spielbaren Titel (jede Kachel ohne Datei), spielt die gewählte Liste und die Beschriftung der Taste
sagt es ("Abspielen: Musik (Unterbrechung hat keinen spielbaren Titel)"). Die Bindungen werden beim Tipp gelesen, eine geänderte Bindung gilt also sofort. Die Kacheln behalten ihre Startpunkte (`start_ms`, `end_ms`).

### Der Player

`POST /api/sound/player/play` `{"playlist_id"?}` setzt einen pausierten Titel derselben Quelle fort, tut nichts, solange einer läuft, und startet sonst
den nächsten Titel der Playlist (409 `nothing_to_play`); eine andere `playlist_id` wechselt die Playlist. Mit `tile_id` (und `playlist_id`) startet dieser Titel der Liste
sofort, egal was läuft oder pausiert ist, und die Liste geht danach weiter; der Titel zählt für den Durchlauf ohne Wiederholung und die Zufallsrunde als gespielt (ein Tipp auf eine Zeile; 409 `bad_tile`, wenn der Titel nicht in der Liste ist). `/next` löst den laufenden Titel ab, `/prev`
spielt den vorigen Titel der Wiedergabe (in Reihenfolge geht es danach hinter ihm weiter), ohne vorigen den laufenden von vorn. Beide überblenden: der laufende Titel blendet aus (sein `fade_out_ms`, sonst 0,8 s), der neue in derselben Zeit ein; ein zweiter Druck mitten in der Überblendung beendet den noch ausblendenden Titel sofort und blendet den neuesten von seinem aktuellen Pegel aus, es klingen also höchstens zwei Titel. Ein Titel, der von selbst endet, wird nicht überblendet. Der Snapshot trägt
`sound.player`: `{"source": "playlist"|"usb"|null, "playlist_id", "volume", "tile_id", "title", "playing", "paused"}`.

* **Wiederholen aus:** Ein Durchgang spielt jeden Titel genau einmal. Er ist die Menge der Titel, die er noch nicht gespielt hat (kein Anker, kein
  Zähler): in Reihenfolge der nächste davon ab der Stelle der Rotation, bei Zufall ein zufälliger davon. Ein Titel ohne Datei wird verbraucht und
  übersprungen, er verlängert und verkürzt den Durchgang nicht. Wird ein Titel während des Durchgangs entfernt (auch der, mit dem er begann), spielen
  die übrigen trotzdem je einmal; ein neu hinzugefügter Titel kommt in den laufenden Durchgang. Wird Wiederholen während der Wiedergabe ausgeschaltet,
  zählt der laufende Titel zum neuen Durchgang.
* Endet ein Titel von selbst, folgt der nächste, nie unter MUSIK STOPP. Ein Ereignis-Song löst Player-Musik ab wie jede Musik (Vorrang wie bisher);
  Effekte laufen darüber. **Pause** ist die Pause des Bedieners (`Mixer.user_paused`, im Snapshot `music.user_paused`), jede neue Musik hebt sie auf.
* **MUSIK STOPP gegen einen gerade startenden Titel:** Jede Sperre zählt eine Folgenummer hoch. Ein Abspielen merkt sich am Tor (der Prüfung der
  Sperre) diese Nummer; unmittelbar vor dem Start der Stimme (und noch einmal direkt danach) prüft `_start` Sperre und Nummer. Kam MUSIK STOPP
  dazwischen (auch Sperre und sofortiges Entsperren), startet nichts (423), eine schon gestartete Stimme wird sofort beendet. Die langsamen
  USB-Zugriffe (Suche des Sticks unter `/media`, Prüfen der Pfade) laufen vor dem Tor im Thread des Aufrufs, nie auf dem Sound-Worker; der Worker prüft
  je Titel nur, ob der Stick noch eingehängt ist, und löst den Pfad auf (keine ID3-Lesung: Titel und Interpret zeigt das Panel aus der Dateiliste,
  der Snapshot nennt den Dateinamen).

### USB-Stick als Quelle

Ist ein Stick eingehängt (dieselbe Erkennung wie der USB-Import), bieten Musik und Eisdisco "USB-Stick" als Quelle: die Musikdateien des Sticks mit
Titel und Interpret (ID3), Suche, ein Tipp spielt ab diesem Titel. `POST /api/sound/player/play` `{"usb": {"volume", "paths": [relativ], "shuffle"?,
"repeat"?}}` spielt die Dateien **direkt vom Stick**, ohne sie zu kopieren (höchstens 500; Pfade außerhalb des Sticks werden verworfen, nur solche: 400
`unsafe_path`; ebenso 400 für ein NUL-Zeichen, ungültiges UTF-8, einen Pfad über 1024 Byte oder einen Namen über 255 Byte). Draußen heißt: `..`, ein
absoluter Pfad, ein Symlink auf eine Datei oder ein Ordner-Symlink, der aus dem Stick zeigt; das wird beim Wählen und noch einmal vor jedem Titel
geprüft (der Stick kann sich inzwischen geändert haben). Nur reguläre Dateien werden gespielt, gelistet oder gelesen: FIFOs, Geräte und Sockets
übergeht die Dateiliste, ohne sie zu öffnen. Eine fehlende Datei wird übersprungen; ist der Stick weg, endet die Wiedergabe ruhig (`sound.error:
"usb_gone"`, kein Absturz). **Pause und dann Abspielen** setzt dieselbe Warteschlange an derselben Stelle fort (gleiche Warteschlange: gleicher Stick,
gleiche Pfade, gleicher Zufall; das Panel schickt sie erneut). **Abspielen nach dem Ende** einer USB-Warteschlange (Wiederholen aus) oder ohne
Quellangabe spielt die USB-Warteschlange wieder von vorn, nie die Eisdisco-Playlist. MUSIK STOPP und Vorrang gelten wie bei jeder Musik. "In die
Bibliothek" übernimmt die angezeigten Dateien (Bediener). Playlists enthalten nur Bibliothekstitel. Der ID3-Leser liest höchstens 200 Frame-Köpfe und
64 KB je Datei und hört auf, sobald Titel, Interpret und Album gefunden sind (ein präpariertes 16-MB-Tag kostet so unter 50 ms).

### Externe Geräte

"Bluetooth / Handy" (Musik und Eisdisco) schaltet die Quelle auf extern: die Playlist verschwindet, die Leiste zeigt das externe "Läuft gerade"
(Titel und Interpret, wenn bekannt) mit derselben Steuerung (die Lautstärke ist in der Kopfleiste), darunter steht die Bluetooth-Box (siehe "Bluetooth").
Vertrag: `GET /api/sound/external` liefert `{"source": "bluetooth"|null, "available": {"bluetooth"},
"now_playing": {"title", "artist"}|null, "controls": bool, "playing": bool, "bluetooth": <Bluetooth-Status>}`;
`POST /api/sound/external/{prev|playpause|next}` steuert, solange `controls` wahr ist, sonst 501 `not_supported`; unter MUSIK STOPP ist nur Pause
erlaubt (sonst 423 `locked`). Ein verbundenes Bluetooth-Handy ist die Quelle (AVRCP liefert Titel, Interpret und Steuerung); ohne Handy ist
`source` `null` und die Knöpfe sind aus. (Spotify Connect direkt auf dem Pi gibt es nicht mehr: Musik vom Handy kommt über Bluetooth.)

### Titelbilder

Das eingebettete Bild eines Titels erscheint überall, wo ein Titel gezeigt wird (Player, Titelliste, Streifen auf der Spiel-Seite, Eismeister-Seite,
Spielvorbereitung). Ohne Bild zeigt ein neutrales Notensymbol; das Quadrat behält seine Größe, nichts verschiebt sich, wenn das Bild kommt.

- **Quellen** (`sound/tags.py`, `sound/meta.py`, keine Bibliothek und kein externes Werkzeug): MP3 (ID3 `APIC`, v2.2 `PIC`), FLAC (`PICTURE`-Block), M4A (`covr`-Atom).
  Dasselbe begrenzte Lesen wie bei den Tags: höchstens 200 Frame-, Block- oder Atom-Köpfe, alles andere wird übersprungen; ein Bild von höchstens **8 MB**
  (ein größeres wird ungelesen übersprungen); komprimierte oder verschlüsselte Frames werden übersprungen; der Typ kommt aus den **Magic Bytes** (nur JPEG oder PNG),
  nie aus dem angegebenen Mime-Typ; jede angegebene Länge wird gegen das Tag geprüft. OGG und WAV haben kein Cover.
- **Speichern** (`sound/library.py`, `make_cover`): einmal auf höchstens **512 px** an der langen Seite verkleinert mit Pillow (mit Pixelgrenze entschlüsselt,
  JPEG höchstens auf ein Achtel verkleinert; eine Bombe oder ein defektes Bild gilt als "kein Cover"; ein deckendes PNG wird zum JPEG, Metadaten entfallen). Pillow ist eine Abhängigkeit des Projekts (`pyproject.toml`; Wheels für arm64 mit Python 3.11 und 3.13 gibt es). Ohne
  bleibt ein Bild bis 300 KB unverändert, sonst entfällt es. Abgelegt neben dem Sound als `<id>.cover.jpg` oder `.png`; das Feld `cover` des Index-Eintrags ist diese
  Endung oder `""` für einen Titel ohne Bild. Beim Löschen des Sounds verschwindet das Cover; eine geänderte Datei verliert ihr Cover und bekommt ein neues.
- **Wann**: beim Hochladen und für vorhandene Dateien im Hintergrund mit niedriger Priorität nach dem Start (nach dem Hashen; eine Datei nach der anderen, 50 ms Pause dazwischen,
  der Index jede Sekunde gespeichert; ein Titel ohne den Schlüssel `cover` wurde noch nicht angesehen; nie zweimal). Etwa 100 bis 300 ms je Titel auf einem Pi,
  250 Titel brauchen also ein bis zwei Minuten im Hintergrund.
- **Ausliefern**: `GET /api/sound/library/{id}/cover` (Bediener; `Cache-Control: private, max-age=86400`, `ETag`; 404 ohne Cover). Der Block `sound.music` des Status
  nennt den laufenden Sound (`sound_id` und `cover`: ob er ein Bild hat); die Bibliotheksliste und die Titel einer Playlist tragen `cover` ebenfalls.
  Ein Trainer-Handy darf diese Route lesen (und sonst nur die Liste der Bibliothek); ein nicht gekoppelter Betrachter nicht und zeigt den Platzhalter.
- **Sicherungen und Musik-Sync**: nichts Zusätzliches. Eine Sicherung mit Audio enthält die Dateien, das Bild steckt darin; eine Wiederherstellung legt jede Datei über den
  Upload ab und leitet so das Cover neu ab. Der Musik-Sync (`musicsync.py`) lädt Dateien hoch und braucht nichts: das Gerät leitet das Cover ab.

### Sicherungen

Vor jedem Schreiben des Boards (jede Playlist-, Kachel- oder Ereignis-Änderung, Import, Zurückholen) kopiert der Sound-Prozess das bisherige
`soundboard.json` nach `<data>/backups/soundboard-<Folgenummer, 8 Stellen>-<UTC-Zeitstempel>.json` und behält die letzten **20**. Die Reihenfolge ist die
Folgenummer (die nächste ist die größte vorhandene plus 1), nie die Uhrzeit: geht die Uhr zurück (kein NTP nach dem Start), fällt trotzdem die älteste
weg und nie die neueste. Der Zeitstempel kommt aus einer einzigen Uhrablesung. `GET /api/sound/backups`
(Admin) listet sie (`name`, `size`, `saved_at`), `POST /api/sound/backups/restore` `{"name"}` (Admin) holt einen Stand zurück (geprüft wie jedes Board;
der jetzige Stand wird vorher selbst gesichert). Panel: Mehr, Sound, Ausgabe, "Sicherungen der Playlists".

### Nach einem Neustart

Eisdisco hält der Server nur im Speicher: nach einem Neustart zeigt die Tafel wieder die Uhrzeit (Leerlauf), das Panel öffnet die Seite Modus, und eine
offene Eisdisco-Seite springt dorthin zurück. Playlists, Bibliothek und Lautstärke bleiben gespeichert. MUSIK STOPP bleibt wie bisher über den
Neustart erhalten (der Server besitzt die Sperre).

## Eisdisco

Der Modus **Eisdisco** (docs/SPEC.md 4.9) hat eine eigene Seite: oben links "Beenden" (Knopf mit Stopp-Symbol), die Hupe, die Lautstärke und das Hallenlicht stehen in der
Kopfleiste (links neben der Uhr, auf jeder Seite). Ab 760 px Breite zwei Spalten (Issue #50): links (etwa 40 %) "Beenden", Hinweise und die Wiedergabe-Leiste mit den Tasten unten links
(die Leiste bleibt immer ganz sichtbar, der Hinweisbereich darüber scrollt bei niedrigem Fenster); rechts die Quelle mit Playlist-Auswahl (Vorgabe: die Playlist `eisdisco`),
der scrollbaren Playlist mit Ziehen zum Sortieren und "Aus der Bibliothek". Schmaler als 760 px eine Spalte. Freier Lauf, Eiskunstlauf und Training haben denselben Aufbau. Kein MUSIK-STOPP-Knopf; Abspielen/Pause ist hier eine einfache Pause.

* **Tafel:** die Uhrzeit, Spielstand leer, keine Strafen, nie die Spieluhr. Ohne synchronisierte Uhr: 0:00 und leerer Spielstand. Kein Spieltelegramm und
  keine automatische Hupe (Drittelende, Pausen- oder Auszeit-Ende) erreicht die Tafel; die Hupe von Hand geht. Ein Start der Spieluhr wird mit 409
  abgelehnt (HTTP, auch "toggle", und der Fernzugriff).
* **Betreten und Verlassen:** `POST /api/disco {"active": true}` setzt ein frisches Spiel und schaltet Eisdisco ein; `{"active": false}` verlässt es. Ist der
  gewünschte Zustand schon da, ändert der Aufruf nichts (ein Verlassen außerhalb von Eisdisco setzt nie ein laufendes Spiel zurück).
* **Playlist `eisdisco`:** Kacheln `disco-<12 Hex der Sound-ID>` (Lied, `music_bed: pause`, kein `stop_at_faceoff`, 1,5 s Ausblenden). Der ältere Weg
  `GET/PUT /api/sound/disco` `{"sound_ids", "shuffle"?, "repeat"?}` und `POST /api/sound/disco/play|pause|next` bleibt und läuft über den Player.

### Eiskunstlauf

Der Modus **Eiskunstlauf** (Eiskunstlauf und Eislaufschule, docs/SPEC.md 4.9) ist Eisdisco mit `kind: "figure"`: keine Spielzeit, nur Musik, die Tafel zeigt die Uhrzeit. Seine Seite
`#figure` ist die Eisdisco-Seite mit eigenem Titel und "Beenden". Die Playlist `eiskunstlauf` (Name "Eiskunstlauf") verhält sich wie `freierlauf`: immer angeboten
(dritte in der Liste), kein Ereignis darf auf sie zeigen, ohne gewählte Quelle spielt der Player sie, solange `disco: {active: true, kind: "figure"}` gilt.

### Training

Der Modus **Training** (issue #29, docs/SPEC.md 4.9) ist Eisdisco mit `kind: "training"`: keine Spielzeit, nur Musik, die Tafel zeigt die Uhrzeit. Seine Seite `#training`
ist die Eisdisco-Seite mit eigenem Titel, "Beenden" und "Trainer-Handy koppeln". Die Playlist `training` (Name "Training") verhält sich wie `eiskunstlauf`: immer
angeboten (vierte in der Liste), kein Ereignis darf auf sie zeigen, ohne gewählte Quelle spielt der Player sie, solange `disco: {active: true, kind: "training"}` gilt.
Ein **Trainer-Handy** (Rolle `trainer`, docs/SPEC.md 5.2) bedient Musik und Hallenlicht von `/trainer`: Player, Lautstärke, jede Playlist zum Abspielen, eigene Playlists
anlegen, ändern und löschen (nur die selbst angelegten, nie die Listen der Modi; höchstens 5 pro Handy, 20 für alle Trainer-Handys zusammen, und immer 20 der 60 Playlist-Plätze frei für das Panel, docs/SPEC.md 5.2), Titel hochladen. MUSIK STOPP kann es weder auslösen noch lösen; Abspielen bleibt darunter 423.

**Merken pro Modus:** Playlist und Lautstärke jedes Modus werden gemerkt (`GET/PUT /api/mode-memory`, Konfigurationsabschnitt `mode_memory`, Teil der Sicherung) und beim nächsten Start
des Modus wiederhergestellt: die Lautstärke wird gesetzt, die Playlist nur vorgewählt. Es startet nie Musik und hebt MUSIK STOPP nie auf.
Spielt schon Musik (die des alten Modus, Aufwärm-Musik), bleibt die Lautstärke unverändert. Der Regler nennt seinen Modus (Startseite: keiner, nichts wird gemerkt).
Die Lichtszene wird ebenfalls gemerkt, aber nur angeboten (docs/LIGHTS.md).

### Freier Lauf

Der Modus **Freier Lauf** (öffentlicher Lauf, docs/SPEC.md 4.9) ist Eisdisco mit `kind: "free"`: derselbe Mechanismus, ohne Show und ohne Licht. Seine Seite `#free` ist die
Eisdisco-Seite mit eigenem Titel und "Beenden" (Abspielen/Pause, Playlist-Auswahl; Lautstärke und Hupe in der Kopfleiste; kein MUSIK-STOPP-Knopf, Pause ist eine einfache Pause).

* **Playlist `freierlauf`** (Name "Freier Lauf"): wie `eisdisco` immer angeboten (leer, bis sie zum ersten Mal geändert wird) und auf der Musik-Seite wie jede Playlist
  bearbeitbar (anlegen, umbenennen, Titel, Zufall, Wiederholen, löschen). Eigene Kacheln `freierlauf-<12 Hex der Sound-ID>` (`origin: playlist:freierlauf`). Kein Ereignis
  darf auf sie zeigen (`PUT /events` lehnt mit 409 `bad_binding` ab, `normalize_board` löst eine solche Bindung ohne Hinweis).
* **Vorgabe der Quelle:** Ohne gewählte Quelle (`POST /player/play` ohne `playlist_id`, `POST /disco/play`) spielt der Player die Playlist `freierlauf`, solange der
  Snapshot `disco: {active: true, kind: "free"}` zeigt, sonst `eisdisco`. Die Seite wählt `freierlauf` zuerst und überschreibt dabei nicht die auf der Musik-Seite
  gemerkte Playlist.
* **Betreten und Verlassen:** `POST /api/disco {"active": true, "kind": "free"}`; Verlassen wie bei Eisdisco (`{"active": false}`, die Seite stoppt die Musik).
  Wechsel zwischen den Arten (`kind` ändern, solange einer läuft) lässt das frische Spiel stehen; die Kachel stoppt dabei die Musik der alten Seite.

## Import aus hockey-online

`POST /api/sound/board/import` liest die Exportdatei (`format: "hockeyonline-soundboard"`, Board `v` 1, 2 oder 3, auch das nackte Board).
Die Datei enthält **keine Tondateien und keine Dateinamen** (die Töne bleiben im Browser). Zuordnung zur Bibliothek nach **Originaldateiname**
(groß/klein egal, mit oder ohne Endung), probiert werden nacheinander `track.fileName`, `track.name`, das Kachel-Label, die `soundId`.
Playlist-Songs (dort Spotify-Links) werden Kacheln "Interpret - Titel" und mit demselben Namensvergleich zugeordnet. Tipp: Dateien so benennen wie die Kachel
oder "Interpret - Titel.mp3" und erst hochladen, dann importieren. `dry_run: true` zeigt nur den Bericht.

| Hockey | Hier |
|---|---|
| Kachel: `look`/`color`, `icon`, `startMs`, `endMs`, `fadeInMs`, `fadeOutMs`, `gain`, `loop`, `kind`, `musicBed`, `stopAtFaceoff` | gleichnamige Felder; Spielsituations-Look wird zur Farbe (goal rot, penalty orange, timeout blau, goalie teal, period indigo) |
| Playlist (`songs`, `shuffle`) | Playlist (`tile_ids`, `mode` `shuffle`/`cycle`); deaktivierte Songs entfallen |
| `chains` A/B: `goal`, `penalty`, `timeout` (A = Heim, B = Gast) | `goal_home` usw.: die Playlist der Kachel, sonst eine Playlist mit dieser einen Kachel |
| Kachel mit Preset `periodStart`, `periodEnd`, `intermission` | `period_start`, `period_end`, `intermission` |

Bericht: `matched` (Kachel, Ton, womit), `unmatched` (`no_match`, `no_sound`, `builtin_horn`), `dropped` (versteckte oder unlesbare Kacheln),
`notes` (nicht übernommen: Folge-Kachel `steps`/`then`, "nicht wiederholen"), `counts`. Eingebaute Hörner von hockey-online gibt es hier nicht.

## Bluetooth (optional)

Der Pi ist ein **Bluetooth-Lautsprecher** (A2DP-Senke) mit dem Namen **Stadion**: ein Handy verbindet sich und seine Musik läuft über dieselbe
Ausgabe in die Halle. Eingerichtet wird es einmal mit `./deploy/bluetooth.sh` (siehe [INSTALL.de.md](INSTALL.de.md)); Handy koppeln und verbinden: [CONNECTING.de.md](CONNECTING.de.md); bedient wird alles am Panel
(Musik, "Bluetooth / Handy"). Ohne das Skript, ohne `python3-dbus-next` oder ohne Adapter ist Bluetooth einfach aus (`available: false` mit Grund).
Nicht auf Hardware geprüft: die Tests nutzen einen strengen Fake von BlueZ, siehe "Was auf dem Pi geprüft werden muss".

**Aufbau**

* System: BlueZ (`bluetoothd`) mit PipeWire/WirePlumber (`libspa-0.2-bluetooth`). `deploy/system/51-stadionuhr-bluetooth.lua` erlaubt nur die Rolle
  `a2dp_sink` (keine Headset- oder Anrufprofile), läuft ohne angemeldeten Sitz (`with-logind = false`, der Dienstbenutzer hat nur Linger) und macht den
  Strom des Handys zu einem Wiedergabestrom auf der Standardausgabe (`bluez5.media-source-role = playback`: ein Sink-Input, den `pactl` regeln kann).
  `/etc/bluetooth/main.conf`: `Name = Stadion`, `Class = 0x240414` (Audio/Lautsprecher), `DiscoverableTimeout`/`PairableTimeout = 120`,
  `AlwaysPairable = false`, `AutoEnable = true`. `config.txt` bleibt unberührt: Bluetooth bleibt auf UART0, die XP-Leitung auf `/dev/serial0` (kein `disable-bt`).
* Dienst: `sound/bluetooth.py` (Steuerung) und `sound/bluetooth_dbus.py` (BlueZ über **D-Bus mit dbus-next**, eine asyncio-Schleife auf eigenem
  Thread `sound-bt-dbus`; kein `bluetoothctl`). Alle BlueZ-Aufrufe laufen auf dem Thread `sound-bluetooth` mit Zeitlimit (5 s, Verbinden 20 s), der
  Pegel (`pactl`) auf `sound-bt-level`. Der Sound-Worker und die Engine rufen nie BlueZ oder `pactl`: der Worker gibt nur den Zielpegel weiter.
  API-Aufrufe warten höchstens 1,5 s auf den Bluetooth-Thread und antworten dann `{"ok": true, "pending": true}` (die Aktion läuft weiter, der
  Snapshot zeigt das Ergebnis); Verbinden antwortet nach 0,2 s so, `busy` zeigt "Verbinde ...". BlueZ-Signale (Eigenschaft geändert, Gerät neu)
  wecken den Thread sofort; sonst fragt er alle 10 s (verbunden oder beim Koppeln jede Sekunde: Titel, Spielzustand, Countdown).

**Koppeln (nur am Panel)**

* "Neues Handy koppeln" schaltet den Pi für **2 Minuten** sichtbar und koppelbar (Countdown, "Abbrechen"); danach, nach einer erfolgreichen
  Kopplung oder nach einem Neustart ist er wieder unsichtbar und nicht koppelbar. Außerhalb dieses Fensters lehnt der Agent jede Anfrage sofort ab.
* Die App ist der Bluetooth-Agent (Fähigkeit `DisplayYesNo`): ein Handy bekommt **Zahlenvergleich**. Das Panel zeigt in einem Dialog den Namen des
  Handys und die sechs Ziffern, die auch das Handy zeigt, mit **Annehmen/Ablehnen**; auf dem Handy nur "Koppeln" tippen, nichts eintippen. Kann das
  Handy keine Zahl zeigen ("just works"), fragt das Panel nur Annehmen/Ablehnen. Eine Anfrage, die 30 s niemand beantwortet, wird abgelehnt; bricht
  das Handy ab, schließt sich der Dialog. PIN-Kopplung (alte Geräte) gibt es nicht. Der Dialog erscheint auf jeder Seite des Panels, einmal.
* Ein angenommenes und gekoppeltes Handy wird **vertrauenswürdig** (Trusted): es verbindet sich später von selbst wieder, und vom Panel aus mit
  "Verbinden".

**Bekannte Geräte**

* Die Liste zeigt jedes gekoppelte Handy mit Name, "Verbunden" oder "Zuletzt <Datum Uhrzeit>" (oder "Noch nie verbunden"), verbundene zuerst, dann
  das zuletzt verbundene. "Zuletzt verbunden" merkt sich die App in `data/bluetooth.json` (nur bei einer Änderung geschrieben; höchstens 50 Geräte, ein aktuell gekoppeltes bleibt immer in der Liste, nur alter Verlauf wird gekürzt); BlueZ
  ist die Wahrheit über die Kopplungen.
* **Verbinden** (vom Pi aus): immer nur ein Handy; ein anderes verbundenes wird vorher getrennt. **Trennen**. **Entfernen** (mit Rückfrage):
  löscht die Kopplung in BlueZ und den Eintrag; das Handy muss danach neu gekoppelt werden.
* Rechte: alles für **Bediener**, auch Entfernen (Betreiber: Entfernen am Display erlaubt; das Panel fragt vorher). Betrachter bekommen 401.

**Ton: externe Musik-Ebene**

* Der Strom des Handys folgt der **Gesamt- und Musiklautstärke** (Ziel = Master x Musik) und den Regeln der externen Musik: **stumm bei MUSIK STOPP**
  (sofort, ohne Rampe, auf dem Pegel-Thread, nie hinter einem langsamen BlueZ-Aufruf), stumm bei laufender Spieluhr und solange eigene Musik oder
  ein Effekt mit `music_bed: pause` läuft, auf `duck_level` unter Effekten mit `duck`; sonst volle Musiklautstärke. Rampe 1,5 s in 5-%-Schritten;
  ein neuer Strom (Handy neu verbunden) wird binnen 2 s erfasst, während MUSIK STOPP binnen 0,5 s und sofort stumm. Die Sperre wird unmittelbar vor
  jedem `pactl` gelesen. Ein neuer Strom bekommt sofort das aktuelle Ziel (keine Rampe aus einem alten Pegel); alle 2 s (ein `pactl list`, solange ein Handy verbunden ist;
  ohne Handy kein `pactl`) wird der Pegel auf jedem Strom neu gesetzt, damit die Lautstärketasten des Handys die Halle nicht ändern.
* **MUSIK STOPP** schickt zusätzlich AVRCP **Pause** an das Handy; **MUSIK START** (mit `resume`, Vorgabe) schickt **Play**, wenn MUSIK STOPP es
  pausiert hatte. Scheitert MUSIK STOPP im Sound-Prozess (keine Quittung binnen 0,35 s), schaltet der Server den
  Bluetooth-Strom mit `pactl` stumm (er liegt außerhalb der Prozessgruppe); der neue, gesperrte Sound-Prozess hält ihn stumm.
* **Eine Musikquelle zur Zeit:** Startet der Player eigene Musik (Playlist, USB, Weiter/Zurück), bekommt das Handy AVRCP **Pause** (und ist ohnehin
  stumm, solange eigene Musik läuft). Ereignis-Songs und Effekte pausieren das Handy nicht, sie schalten es nur stumm oder senken es (danach kommt es
  von selbst zurück). Spielt das Handy, während eigene Musik läuft, bleibt es stumm, bis die eigene Musik endet: eigene Musik hat Vorrang.
* Steuerung (AVRCP): Zurück, Play/Pause, Weiter über die Leiste; Titel und Interpret aus `org.bluez.MediaPlayer1` (`Track`), der Spielzustand
  (`Status`) als `bluetooth.playing` im Snapshot. Hat das Handy keinen AVRCP-Player, steht "Steuerung am Handy" da und die Knöpfe sind aus.

**Fehlerbehebung**

| Panel zeigt | Ursache, Abhilfe |
|---|---|
| "Nicht eingerichtet" | `deploy/bluetooth.sh` nie gelaufen (der Sound-Prozess hat dann gar keine Bluetooth-Anbindung) |
| "python3-dbus-next fehlt" | `sudo apt install python3-dbus-next`; die venv nutzt die Systempakete (`--system-site-packages`) |
| "Der Bluetooth-Dienst (BlueZ) antwortet nicht" | `systemctl status bluetooth`; Dienstbenutzer nicht in der Gruppe `bluetooth` (D-Bus-Regel von BlueZ): `groups`, danach den Dienst neu starten; die App versucht es jede Minute neu |
| "Kein Bluetooth-Adapter gefunden" | `rfkill list` (blockiert: `sudo rfkill unblock bluetooth`), `bluetoothctl list`; `dtoverlay=disable-bt` in `config.txt` schaltet ihn ab |
| Handy findet "Stadion" nicht | Koppeln am Panel gestartet? Nur 2 Minuten sichtbar. Ein anderer Agent (Desktop-Bluetooth-Applet) kann Anfragen abfangen: die App meldet sich als Standard-Agent an, ein später gestartetes Applet überschreibt das |
| Verbunden, aber kein Ton | `pactl list sink-inputs` zeigt einen Strom mit `api.bluez5.*`? Sonst WirePlumber-Regel prüfen (`systemctl --user restart wireplumber`), `bluez5.media-source-role`; Spieluhr läuft oder eigene Musik spielt (dann ist das Handy absichtlich stumm); MUSIK STOPP aktiv |
| Name heißt "raspberrypi" | die App setzt den Namen (Alias) beim Start; `main.conf` `Name` gilt nur ohne Alias |

## Isolation: Sound hält die Anzeigetafel nie auf

Nichts im Sound (ein Regex, ein großes JSON, eine hängende mpv-IPC, ein hängender Player, eine langsame SD-Karte, ein `systemctl restart`) darf die
asyncio-Schleife, die die Telegramme schickt, aufhalten oder das GIL des Server-Prozesses halten. Darum läuft der ganze Soundboard-Dienst in einem
**eigenen Betriebssystem-Prozess**:

```
Server-Prozess (uvicorn, Engine, Telegramme)          Sound-Prozess (python -m stadionuhr.sound.daemon)
  sound/client.py  ── Unix-Socketpaar, Rahmen ──>       sound/daemon.py
   - Engine-Listener: Snapshot in eine Deque             - Leser: Snapshot -> EventDetector (sofort, in Reihenfolge)
   - Schreib-Thread: JSON, senden                        - Ping sofort; MUSIK STOPP/START: ein Sperr-Thread;
   - Lese-Thread: Antworten, sound-Snapshot                Bedienbefehle: ein Bediener-Thread; Admin: Pool (4)
   - Watchdog: Ping, Neustart, Prozessgruppe töten       - SoundService: Worker, Mixer, mpv (eine Prozessgruppe), Bluetooth,
   - MUSIK STOPP: einziger Besitzer (Mutex,                Board/Bibliothek (JSON nur hier), Regeln
     Folgenummer, sound-lock.json auf eigenem Thread)    - Pusher: sound-Snapshot bei Änderung (höchstens alle 0,1 s)
  api_sound.py: dünne Anfragen
```

* **Start**: der Server startet den Prozess mit der Lifespan (`subprocess`, eigene Session und damit eigene Prozessgruppe, ein Ende eines
  `socketpair` als `--fd`). Der Sound-Prozess importiert den Dienst; der Server importiert nur `sound/client.py`, `sound/proto.py`, `sound/errors.py`.
* **Draht** (`sound/proto.py`): Rahmen aus 12 Byte Kopf (Länge JSON, Länge Binärteil, Anzahl Dateideskriptoren), JSON-Kopf, Binärteil;
  Dateideskriptoren (Uploads) als `SCM_RIGHTS`. Beide Seiten lesen mit Obergrenzen (Server: Kopf 256 KB, Binärteil 32 MB); mehr ist ein
  Protokollfehler und beendet den Prozess (Neustart).
* **Engine-Snapshots**: der Listener hängt den **vollständigen** Snapshot an eine begrenzte Deque (64) und kehrt zurück: kein Lock, kein I/O,
  kein JSON in der asyncio-Schleife. Ein Schreib-Thread serialisiert und sendet. Ist die Deque voll (Sound-Prozess liest nicht), fällt der älteste
  weg und der nächste trägt `resync`: der Detektor nimmt ihn dann als neue Grundlage und behält nur die Ausblendungen (`clock_start`,
  `intermission_end`), statt zu raten. Im Sound-Prozess läuft der Detektor auf **jedem** Snapshot sofort beim Eintreffen; nur Ereignisse gehen an
  den Worker. Wie spät der Worker dran ist, ändert also nichts an dem, was erkannt wird (eine neue Strafe, die der Worker erst 2 s später sieht,
  spielt trotzdem).
* **`snapshot()`** (in `engine.state()`, `GET /api/sound/status`): der zuletzt vom Sound-Prozess geschickte `sound`-Block, ohne Lock und ohne
  Anfrage; `locked` ist immer der Zustand des Servers (der Wert im geschickten Block wird ignoriert). Solange kein Prozess antwortet:
  `available: false`, `error: "starting"` beziehungsweise `"restarting"`.
* **Bedienbefehle zuerst**: im Sound-Prozess laufen `play`, `play_event`, `stop`, `volume`, `test_tone` (und `status`) auf **einem eigenen
  Bediener-Thread**, MUSIK STOPP/START auf dem Sperr-Thread, alles andere (Uploads, Board, Einstellungen, Bluetooth-Verwaltung, USB, Vorhören) im
  Admin-Pool (4 Threads). Vier langsame Admin-Anfragen verzögern also weder `play` noch `stop` noch MUSIK STOPP.
* **Frist statt später**: jede Anfrage trägt eine Frist (`dl`, `time.monotonic`, dieselbe Uhr in beiden Prozessen) kurz vor ihrem Zeitlimit
  (0,1 s davor, bei kurzen Zeitlimits ein Viertel davon). Der Schreib-Thread schickt eine abgelaufene Anfrage nicht mehr, der Sound-Prozess
  verwirft eine, die beim Start ihres Threads abgelaufen ist, und der Sound-Worker beginnt keine Aktion mehr nach der Frist. Eine Anfrage, die mit
  **503** beantwortet wurde, läuft also **nie später** noch los (etwa ein `play`, das hinter einem hängenden Prozess wartete). Ein Befehl beginnt
  also nie nach seiner Frist; einer, der in den letzten 0,1 s davor begonnen hat, kann aber nach dem 503 noch zu Ende laufen. Befehle zur Sperre
  haben keine Frist.
* **API-Aufrufe**: Anfrage/Antwort mit Zeitlimit (2 s, dann **503 `busy`**; Uploads 300 s, Board 10 s, Geräte 6 s). Kleine Bodys prüft
  der Server (pydantic). **Board-JSON parst nur der Sound-Prozess**: der Server liest den Body gestreamt mit harter Grenze (413, sobald 2 MB
  überschritten sind, vorher nichts ganz gelesen) und reicht die Bytes weiter. Dort: `json.loads` (C) und eine iterative Tiefenprüfung (64 Ebenen),
  linear; Fehler sind 422 `bad_board` (2 MB feindliches JSON in rund 10 ms). Uploads parst weiter der Server (Rolle vor dem Body, Grenze beim
  Lesen, `upload.py`) und reicht die offenen Dateien als Deskriptoren weiter (nichts wird kopiert). Antworten kommen als fertiges JSON zurück und
  gehen unverändert in die HTTP-Antwort; der Server parst kein Board und keine Bibliotheksliste.
* **Watchdog**: Ping alle 0,5 s; keine Antwort seit 2 s (oder kein `hello` binnen 15 s nach dem Start), Prozess beendet, Verbindung weg oder Worker
  seit 15 s in einem Schritt: die **ganze Prozessgruppe** wird mit SIGKILL beendet (die mpv-Stimmen sind in derselben Gruppe und verstummen mit) und
  ein neuer Prozess gestartet, der erste sofort, weitere innerhalb einer Minute mit 0,5, 1, 2, 4, 8 s Abstand. Nichts davon läuft in der
  asyncio-Schleife. Ein neuer Prozess startet mit dem Sperr-Zustand des Servers (`--locked`, `--seq`) und bekommt nach `hello` den aktuellen.
* **Beenden** (`close()` in der Lifespan): der Server schließt nur die Senderichtung des Sockets (`shutdown`; blockiert nie und weckt einen
  Schreib-Thread, der in einem vollen Socket hängt), wartet 1 s auf das Ende des Prozesses und tötet dann die ganze Prozessgruppe; `close()` kehrt in
  jedem Fall nach höchstens etwa 2 s zurück (Budget: bis zu 2 s, `CLOSE_BUDGET_S`; auch wenn der Prozess gerade nichts liest und ein 3-MB-Rahmen halb gesendet ist).
* **Ende des Sound-Prozesses** (Verbindung weg, also auch wenn der Server abstürzt, oder ein fataler Fehler): er schickt allen anderen Prozessen seiner
  Gruppe (den mpv-Stimmen) SIGTERM, nach 0,3 s SIGKILL, schließt dann den Dienst (höchstens 0,6 s) und endet. Keine mpv-Stimme überlebt ihn, auch
  ohne systemd.
* **Im Sound-Prozess** wie bisher: ein Worker-Thread besitzt den Mixer und macht die laufende mpv-IPC (IPC-Zeitlimit 0,3 s je Aufruf, Lock je
  Stimme); Bluetooth auf eigenen Threads (`sound-bluetooth`, `sound-bt-level`); Board, Rotation und Bibliothek mit eigenen kleinen Locks. Ein fehlschlagendes
  automatisches Ereignis kostet die anderen desselben Snapshots nicht; ohne Player werden automatische Ereignisse gar nicht erst versucht.
* **Direktmodus** (nur Tests): `create_app(..., sound=SoundService(...))` treibt denselben Dienst im Server-Prozess über `LocalSound`
  (dieselbe Anfragetabelle `SoundService.handle`).

* **Bewusste Verhaltensänderungen** gegenüber der Version im Server-Prozess: Board-Bodys (`PUT /api/sound/board`, `POST /api/sound/board/import`)
  müssen **UTF-8** sein (optional mit BOM); andere Kodierungen sind 422 `bad_board`. `dry_run` beim Import muss ein echter JSON-Wahrheitswert sein
  (`true`/`false`; `"true"`, `1` oder `null` sind 422). Beides ist so gewollt.

Gemessen in `tests/test_sound_process.py` und `tests/test_sound_lock.py` (echter Sound-Prozess, Fake-Player, Laptop): die asyncio-Schleife mit der echten `Engine.run`
hat höchstens rund 1 ms Lücke (Grenze im Test 20 ms), während der Sound-Prozess 1 s reines Python rechnet, 2 MB feindliches JSON ablehnt, alle
Stimmen hängen und der Prozess danach ganz steht (SIGSTOP); MUSIK STOPP mit einer hängenden Stimme: still nach rund 150 ms (die hängende
getötet, die anderen nach 1 ms still); MUSIK STOPP bei hängendem Prozess: Antwort und tote Prozessgruppe nach rund 0,35 s, neuer Prozess gesperrt;
langsames Speichern (2 s): still nach 1 ms. `tests/test_sound_isolation.py` misst dieselben Eigenschaften für die Threads im Sound-Prozess.

## Kosten und Logs

Kein Log pro Anfrage oder pro Takt. Eine Zeile je Zustandswechsel: MUSIK STOPP an/aus (mit Zahl der stummen und getöteten Stimmen),
Koppelfenster auf/zu, Playerfehler (einmal), Sprung des Spielstands, verlorene Snapshots (`resync`), Start und Neustart des
Sound-Prozesses (mit Grund). Der Sound-Prozess schreibt nach stderr (journald der Unit). Hintergrund:
Der Watchdog schickt alle 0,5 s einen Ping über den lokalen Socket (2 kleine Rahmen je Sekunde, keine Datei, kein Netz); jeder Engine-Snapshot (alle
0,2 s und bei Änderung) geht einmal über den Socket; der Pusher schickt den `sound`-Block nur bei Änderung, höchstens 10-mal je Sekunde (nur solange
Musik läuft, ändern sich die Positionen). Der zweite Prozess kostet Speicher (siehe unten). Weiter:
Der Worker taktet (50 ms) nur, solange ein Ton läuft, ein Unterbrechungs-Timer läuft oder ein Song wartet; ohne Arbeit endet er nach 5 s und startet bei der nächsten
Änderung neu. Ohne Handy und ohne Ton kostet der Sound
pro Spielstands-Snapshot nur einen Vergleich (unveränderte Snapshots wecken den Worker nicht).
`mpv` wird je Ton gestartet und danach beendet; `pactl`-Aufrufe nur bei verbundenem Handy (siehe Bluetooth).
Bluetooth: ohne verbundenes Handy ein D-Bus-Aufruf (`GetManagedObjects`) je 10 s, sonst nur auf BlueZ-Signale; verbunden einer je Sekunde und ein
`pactl list` je 2 s. Eine Logzeile je Ereignis (Koppeln an/aus, Anfrage, verbunden/getrennt, entfernt), keine pro Abfrage.

## Was auf dem Pi geprüft werden muss (nicht in den Tests; nicht auf Hardware geprüft)

Die Tests laufen ohne `mpv`, `pactl`, `systemctl` und Netz (strenge Fakes). Auf dem Pi 4 prüfen:

1. `mpv` spielt über das USB-Gerät (`--audio-device=pipewire/<sink>` und `alsa/...`), der Dienst erreicht PipeWire über `XDG_RUNTIME_DIR=/run/user/<uid>` (Linger!);
   `systemctl cat stadionuhr.service` zeigt die numerische UID (nicht `0`, nicht `__UID__`).
2. Testton hörbar; Lautstärke- und Fade-Verlauf ohne Knacken (Lautstärke wird alle 50 ms gesetzt); Ausschnitt `--start`/`--end` und `--loop-file` zusammen (wiederholt es ab `start_ms`?).
3. MUSIK STOPP: Zeit bis Stille mit echtem Gerät (Pufferlatenz der Senke kommt dazu); ob die Quittung des Sound-Prozesses unter Last (zwei Töne, ein
   Board-Upload) sicher unter 0,35 s bleibt (sonst wird der Prozess unnötig getötet: still ist es trotzdem, die gehaltene Musik ist dann weg und der Bluetooth-Strom stumm geschaltet).
8. Sound-Prozess: Speicher (RSS) des zweiten Python-Prozesses auf dem Pi 4 (auf dem Laptop, x86-64, Python 3.13: rund 21 MB RSS, davon 11 MB anonym), Startzeit bis `hello` von der SD-Karte (Grenze
   15 s), Neustart nach `kill -9` während Musik läuft (mpv verstummt mit der Prozessgruppe), `systemctl stop stadionuhr` beendet beide Prozesse.
4. CPU-Last bei zwei Tönen plus Ducking, Start-Latenz eines Tors (mpv-Start auf dem Pi) bis zum Ton; bei Bedarf Latenz messen und entscheiden, ob Effekte vorgeladen werden müssen.
6. USB-Stick: Einhängepunkt unter `/media/<benutzer>/<name>` (Desktop-Automount) beziehungsweise Lite ohne Automount (dann `/media/*` leer; siehe offene Entscheidungen).
7. Upload großer Dateien (50 MB) über WLAN vom Handy, Speicherverbrauch des Dienstes dabei.
9. Bluetooth (die Tests nutzen einen strengen Fake von BlueZ und einen privaten D-Bus, nie den echten Adapter): Koppeln mit iPhone und Android
   (Zahlenvergleich: erscheint der Dialog, stimmen die Ziffern, verbindet sich das Handy nach "Annehmen" und später von selbst?), "just works"-Geräte;
   ob der Strom in `pactl --format=json list sink-inputs` mit `api.bluez5.*`/`device.api = bluez5` erscheint (sonst greifen Pegel und MUSIK STOPP nur
   über AVRCP-Pause); Zeit von MUSIK STOPP bis Stille über Bluetooth; Latenz und Codec (SBC/AAC, `pactl list cards`), Aussetzer bei WLAN und Bluetooth
   zugleich (ein Funkchip); AVRCP-Titel und -Steuerung je Handy (iOS liefert `Track` meist erst nach Play); Reichweite in der Halle; Verhalten mit einem
   Desktop-Bluetooth-Applet (zweiter Agent); `bluetoothd` nach Neustart (Sichtbarkeit aus, Name Stadion).

## Offene Entscheidungen

* Pi OS Lite hängt USB-Sticks nicht von selbst ein: `udisks2`/`usbmount` oder ein Mount-Hinweis in der Installation nötig.
* Der `stoppage`-Titel startet `stoppage_delay_s` (Vorgabe 3 s, 0 bis 30) nach dem Stopp der Uhr; startet die Uhr früher, spielt nichts an. Ein dann noch laufender Torsong wird
  nicht abgelöst (entschieden, siehe "Ereignis-Songs werden nicht abgeschnitten").
* "Tor des anderen Teams" ist eng gelesen: nur ein Tor schneidet ab, und nur einen Song eines Ereignisses des anderen Teams (Tor, Strafe, Auszeit). Ein Unterzahl-Tor
  während des eigenen Strafen-Songs wartet also; anders gewünscht?
* Ein Folge-Ton einer Kachel (hockey-online `steps`: Sirene, dann Torlied) gibt es hier noch nicht; Abhilfe heute: zwei Kacheln, die Sirene als Effekt mit `music_bed: none`, das Torlied in der Playlist.
