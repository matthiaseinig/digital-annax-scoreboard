[English](API.md) | Deutsch

# StadionUhr API für Skripte und Claude (Super-Admin)

Mit einem **API-Token** steuert der Betreiber die StadionUhr vom eigenen Rechner im Hallennetz aus: ohne Touch-Panel,
ohne SSH, ohne PIN-Eingabe bei jedem Aufruf. Ein Token bedient und konfiguriert die Halle wie der Admin (Songs hochladen
und abspielen, Playlists und Ereignis-Musik, Licht, Spielmodi, Sicherung und Wiederherstellung ohne Geheimnisse). Er
gilt nur für die einzelne Anfrage und braucht keine Cookies. Zugangsdaten ändert oder liest er nie (siehe unten).

* **Token erstellen:** Panel, Mehr > Admin (PIN) > **API-Zugriff** > Name eingeben > Erstellen. Der Token
  (`su_...`, 256 Bit Zufall) wird **genau einmal** angezeigt: sofort kopieren. Auf der StadionUhr liegt nur ein gesalzener
  Hash; ein verlorener Token lässt sich nicht wieder anzeigen, nur widerrufen und neu erstellen.
* **Widerrufen:** auf derselben Seite, wirkt sofort. Die Liste zeigt pro Token, wann er erstellt und zuletzt benutzt wurde.
* **Verwenden:** in jeder Anfrage der Header `Authorization: Bearer <Token>`. Tokens in der URL (`?token=...`) werden
  abgelehnt (400), damit sie nie in Logs oder im Browserverlauf landen, auch in Groß- oder Kleinschreibung und
  prozentkodiert (`su%5F...`, `SU%5f...`, `su%255F...`); im Log werden auch diese Formen zu `su_***` maskiert.
* **Sicherheit:** wie ein Passwort behandeln. Nicht in Chats, Tickets oder Dateien im Git ablegen; auf dem Rechner in einer
  Umgebungsvariablen oder einem Passwortmanager halten. Ein falscher Token ergibt 401; nach 10 Fehlversuchen in 60 s
  sperrt die Adresse für 60 s (429). Tokens erscheinen in keinem Log (sie werden zu `su_***` maskiert). Jede schreibende
  Anfrage mit Token schreibt eine Logzeile `api write <Methode> <Pfad> token=<Name> status=<Code>`, ohne Inhalt.
* **Zugangsdaten nur mit PIN:** alles, was die Sicherheit betrifft, geht nur aus dem mit der PIN entsperrten
  Admin-Bereich (Cookie), nie mit einem Token (403): den Admin-Bereich entsperren, PIN ändern (dazu zusätzlich die
  aktuelle PIN), Tokens erstellen und widerrufen, Handys koppeln (Kopplungslink und QR-Code), das Notfall-Blatt erzeugen oder abschalten, die Adresse im
  Kopplungslink ändern (`public_url`) und Kopplungen aufheben, Sicherung mit Geheimnissen herunterladen (`secrets=1`) und
  Geheimnisse wiederherstellen. Eine Wiederherstellung mit Token übernimmt nie PIN, Tokens, gekoppelte Geräte oder
  `public_url` aus der Datei, egal was darin steht; sie behält die aktuellen. Alles andere geht mit dem Token.
* Das Panel selbst (Touchscreen, gekoppelte Handys, Cookies) arbeitet unverändert.

## So fängt der Betreiber an

```sh
# 1. Token im Panel erstellen (Admin > API-Zugriff), dann auf dem Rechner:
export STADIONUHR_URL=http://192.168.1.50:8080      # die Adresse aus Admin > System
export STADIONUHR_TOKEN=su_...                        # der kopierte Token

# 2. Alles auf einen Blick: Spielstand, Einstellungen, Modi, Sound, Licht, Tokens
curl -s -H "Authorization: Bearer $STADIONUHR_TOKEN" $STADIONUHR_URL/api/admin/state

# 3. Einen Song hochladen
curl -s -H "Authorization: Bearer $STADIONUHR_TOKEN" -F "files=@Einlauf.mp3" $STADIONUHR_URL/api/sound/library/upload

# 4. Sicherung herunterladen
curl -s -H "Authorization: Bearer $STADIONUHR_TOKEN" -o backup.zip $STADIONUHR_URL/api/backup
```

### Kommandozeile `stadionuhr-api`

Liegt im Paket (nur Standardbibliothek), liest `STADIONUHR_URL` und `STADIONUHR_TOKEN` aus der Umgebung und gibt JSON aus.
Ohne Installation: `python -m stadionuhr.apiclient ...` im Repository.

```sh
stadionuhr-api state
stadionuhr-api songs list
stadionuhr-api songs upload Einlauf.mp3 Torhymne.mp3
stadionuhr-api songs play song            # eine Kachel-ID, oder eine Sound-ID (32 Hex-Zeichen)
stadionuhr-api songs stop
stadionuhr-api playlist list
stadionuhr-api playlist set tor-heim --add-sounds <sound-id> --shuffle on
stadionuhr-api playlist play einlauf
stadionuhr-api event set goal_home tor-heim --auto on
stadionuhr-api lights get
stadionuhr-api lights set '{"auto": true, "times": {"celebration_s": 12}}'
stadionuhr-api presets list
stadionuhr-api music sync musik.json      # Songs, Playlists, Startpunkte, Ereignisse aus einer Einstellungsdatei (unten)
stadionuhr-api music sync musik.json --dry-run   # derselbe Plan, nichts wird geändert
stadionuhr-api backup                     # stadionuhr-backup.zip; --media mit allen Audiodateien
stadionuhr-api restore stadionuhr-backup.zip
stadionuhr-api call GET /api/sound/status # jeder andere Endpunkt
```

Exit-Code 0 bei Erfolg, 1 bei HTTP-Fehler (`HTTP <Code>: <Detail>` auf stderr), 2 wenn URL oder Token fehlen, eine Einstellungsdatei nicht brauchbar ist oder
Zeichen enthalten, die in einer Anfrage nicht erlaubt sind (feste Meldung, der Wert wird nie ausgegeben), 3 wenn `music sync` das Gerät nicht ändern darf. Umleitungen
(3xx) folgt der Client nicht, damit der Token nie bei einem anderen Rechner landet; sie enden als HTTP-Fehler.
Proxy-Variablen der Umgebung (`http_proxy`, `all_proxy` ...) beachtet er nicht: die Anfrage geht direkt an
`STADIONUHR_URL`, der Token läuft nie über einen Proxy.

### Musik-Abgleich (`stadionuhr-api music sync`)

Bringt die ganze Musik eines Vereins aus einer Einstellungsdatei (JSON) aufs Gerät und sendet nur, was neu oder geändert ist. Er läuft
auf jedem Rechner, der das Gerät erreicht; die Songs bleiben auf dessen Platte und kommen nie in ein Repository.

```sh
export STADIONUHR_URL=http://192.168.1.20:8080 STADIONUHR_TOKEN=su_...
stadionuhr-api music sync /Pfad/zu/Einstellungen/musik.json --dry-run     # erst den Plan lesen
stadionuhr-api music sync /Pfad/zu/Einstellungen/musik.json
```

Die Einstellungsdatei:

| Schlüssel | Bedeutung |
|---|---|
| `ziel_lautheit` | Ziellautheit in LUFS (optional) |
| `listen` | `[{name, spielstart, reihenfolge, stopp_beim_bully, gruppe?}]`: je eine Playlist. Die Reihenfolge der Liste ist die Reihenfolge der Auswahl (`rank` am Board); `gruppe` (`Spiel`, `Eisdisco`, `Weitere` oder `Eigene`, optional, Standard `Eigene`) ist ihre Überschrift dort (docs/SOUND.de.md "Playlist-Auswahl"). `spielstart` true: ihre Songs starten bei `spielstart_s` (und enden bei `ende_s`), sonst bei 0. `reihenfolge`: `fest` (der Reihe nach) oder `zufall` (gemischt). `stopp_beim_bully`: der Song blendet beim Bully aus (`stop_at_faceoff`). Die Namen `Eisdisco` und `Freier Lauf` sind die eigenen Listen der App (IDs `eisdisco`, `freierlauf`); die Liste `Effekte` macht Effekt-Kacheln (Hupen, Sirenen), keine Songs |
| `songs` | `[{id, datei, titel, spielstart_s, ende_s, laenge_s, lautheit, listen: [Namen]}]`. `datei` gilt relativ zum Ordner über der Einstellungsdatei. Ein Song in mehreren Playlists bekommt je Playlist eine Kachel (mit eigenem Startpunkt), wird aber nur einmal gesendet |
| `ereignisse` | `{Ereignisname: {liste, automatisch, verzoegerung_s?, nachwuchs_liste?}}`. Namen: Tor Heim, Tor Gast, Strafe Heim, Strafe Gast, Unterbrechung, Pause (auch Auszeit Heim, Auszeit Gast, Drittelbeginn, Drittelende). `verzoegerung_s` (0 bis 30) gehört nur zu Unterbrechung: es setzt die Sound-Einstellung `stoppage_delay_s` (die Pause, bevor die Unterbrechungsmusik startet); andere Ereignisse lehnen es ab; fehlt es, bleibt die Einstellung unverändert. `nachwuchs_liste` (Issue #425) ist die Liste, die ein Nachwuchsspiel bei diesem Ereignis statt `liste` spielt (Board-Feld `youth_playlist_id`, siehe docs/SOUND.de.md); sie muss eine Liste der Datei nennen (nicht Eisdisco, Freier Lauf oder Effekte), sonst wird die Datei abgelehnt, und eine fehlende löscht sie auf dem Gerät. `Spielende Sieg` und `Spielende Niederlage` haben auf dem Board noch keine Entsprechung: sie werden als "not applied" gemeldet |

Was er tut, in dieser Reihenfolge:

1. **Prüft die ganze Datei**, bevor etwas gesendet wird, und nennt alle Probleme auf einmal (Exit-Code 2): fehlende Datei oder
   Song-Datei, ein Start hinter dem Ende oder hinter der Länge des Songs, eine unbekannte Playlist oder ein unbekanntes Ereignis, eine
   doppelte ID, ein `verzoegerung_s` außerhalb von Unterbrechung.
2. **Erkennt Songs am Inhalt**, nicht am Namen: das Gerät führt je Bibliotheks-Sound ein SHA-256 (`sha256` in
   `GET /api/sound/library`). Ein Song, der schon auf dem Gerät ist, egal wer ihn unter welchem Namen hochgeladen hat, wird
   wiederverwendet; zwei Songs der Datei mit gleichem Inhalt werden nur einmal gesendet. Dateien aus der Zeit vor dieser Funktion
   liest das Gerät nach dem Start im Hintergrund ein; der Abgleich wartet darauf, solange es vorangeht (und zeigt, wie weit es ist), gibt nach
   60 Sekunden ohne Fortschritt auf und bricht lieber ab, als zu raten. Ein Eintrag, dessen Datei auf dem Gerät fehlt (`file_missing` in der
   Liste), lässt sich nicht lesen und wird mit einer Warnung übersprungen.
3. **Lehnt ab** (Exit-Code 3, nichts geändert), solange die Spieluhr läuft oder ein Spiel auf der Tafel steht, wenn der freie
   Platz für die Dateien plus die 500 MB, die das Gerät frei hält, nicht reicht, wenn ein Board- oder Bibliothekslimit überschritten
   würde oder wenn ein Start- oder Endpunkt vom Gerät abgelehnt würde. `--dry-run` zeigt in jedem Fall denselben Plan und sagt, was ein
   echter Lauf ablehnen würde.
4. **Lädt** nur die fehlenden Songs hoch, eine Datei je Anfrage (Dateiname `ms-<Titel>.<Endung>`), mit Fortschritt. Vor jeder Datei prüft er
   die Tafel erneut: startet die Uhr oder erscheint ein Spiel, hört der Upload auf (Exit-Code 3) und der nächste Lauf macht weiter.
   Jeder Song, den das Gerät genommen hat, steht sofort im Besitz-Eintrag; ein unterbrochener Lauf hinterlässt also eine unschädliche
   Bibliothek mit einigen Songs, der nächste Lauf sieht sie am Inhalt und sendet den Rest.
5. **Schreibt das Board einmal** (`PUT /api/sound/board`, die automatische Kopie in `<data>/backups` hält also den Stand davor),
   setzt `stoppage_delay_s`, wenn die Datei einen anderen Wert hat, und entfernt dann die Songs, die aus der Datei verschwunden sind.
6. Gibt eine kurze Zusammenfassung aus. Ein zweiter Lauf ohne Änderungen sendet nichts (`no changes`).

Was der Abgleich besitzt, ist ein ausdrücklicher Eintrag auf dem Gerät (`GET` und `PUT /api/sound/sync-record`, Admin; die Datei
`<data>/music-sync.json`): die IDs der Kacheln, Playlists und Bibliotheks-Sounds, die der Abgleich gemacht hat. Nur eingetragene Dinge
werden geändert oder entfernt, nie nach Namen oder ID-Präfix geraten. Songs, Kacheln und Playlists, die aus der Datei verschwunden sind,
werden entfernt; alles andere (andere Kacheln, Listen, Sounds, Ereignisse, eine Kachel, die der Editor in einer abgeglichenen Liste
gemacht hat, ein Handupload namens `ms-...`, eine Kachel-ID `ms-...`) wird nie geändert oder entfernt. Ein Gerät ohne Eintrag besitzt
nichts: eine Kachel oder Liste, die genau den Einstellungen entspricht, wird in den Eintrag übernommen; alles andere mit einer ID, die der
Abgleich haben will, gehört dem Besitzer, und der Abgleich nimmt die nächste freie ID (`...-2`); Sounds werden nie übernommen, ein
Handupload mit gleichem Inhalt wird also wiederverwendet, bleibt aber deiner. In einer Liste stehen die Kacheln des Besitzers zuerst, in
ihrer Reihenfolge, danach die abgeglichenen; die eigenen Listen der App (Eisdisco, Freier Lauf) behalten Name, Modus und Wiederholen. Eine Liste, deren ID genau eine geplante ist (wiederhergestelltes Backup, verlorener Eintrag), wird samt den
Kacheln des Besitzers übernommen: sie bleiben unberührt an ihrem Platz (hinter den abgeglichenen, wenn sie dahinter standen). Der Eintrag gehört
zum Backup; eine Wiederherstellung bringt den Eintrag des Backups zurück, und ein Backup ohne Eintrag (aus der Zeit davor) lässt das Gerät nichts
besitzen, ein veralteter Eintrag kann also nie Inhalte des Besitzers im wiederhergestellten Board benennen.

Nur ein Abgleich zur Zeit: bevor er etwas ändert, nimmt der Lauf im Eintrag eine Sperre (`lease` mit Ablauf in Gerätezeit, fünf Minuten, bei jedem
Schreiben und beim Warten auf die Hashes erneuert, am Ende zurückgegeben). Ein zweiter Lauf und jedes andere Schreiben des Eintrags wird abgelehnt
(409 `locked`), bis die Sperre zurückgegeben ist oder abgelaufen ist; ein abgestürzter Lauf blockiert also höchstens fünf Minuten. Eine Sperre, die mehr als zehn Minuten in der Zukunft endet, gilt als veraltet (die Uhr ging nach einem Stromausfall zurück). Ein Lauf, dessen
Sperre weg ist (eine Wiederherstellung mit Eintrag hat sie ersetzt), hört beim nächsten Schreiben mit einer klaren Meldung auf und schreibt
nichts über das wiederhergestellte Board (409 `lease_lost`). Der Abgleich entfernt nur Sounds, die sein Eintrag nennt: ein Absturz kann höchstens
eine nicht eingetragene Kopie eines Songs hinterlassen, sie bleibt, wie jeder Sound, den der Besitzer hochgeladen hat.
Lautheit: `lautheit` und `ziel_lautheit` ergeben die Kachel-Verstärkung, die die Lautstärke nur senken kann. mpv wendet seine Lautstärke
hoch drei an, die Verstärkung für einen Song, der `d` dB zu laut ist, ist daher `10 ** (-d / 60)`. Der Token wird nur aus der Umgebung gelesen und nie ausgegeben.

### Mit Claude

Claude (Claude Code auf dem eigenen Rechner im Hallennetz) braucht nur die zwei Umgebungsvariablen in seiner Shell und
diese Datei. Beispiel-Auftrag: *"Lies docs/API.md. STADIONUHR_URL und STADIONUHR_TOKEN sind gesetzt. Lade die MP3s aus
~/Musik/Einlauf hoch, leg eine Playlist Einlauf an und binde sie an period_start."* Claude benutzt dann `stadionuhr-api`
oder `curl` mit `-H "Authorization: Bearer $STADIONUHR_TOKEN"`. Den Token selbst nie in den Chat kopieren: Claude liest ihn
aus der Umgebung. Für einen Auftrag mit begrenzter Dauer einen eigenen Token erstellen und danach widerrufen.

Die vollständige, maschinenlesbare Referenz: `GET /openapi.json` (mit Token) und die Swagger-Seite `/docs` (im Browser mit
entsperrtem Admin-Bereich; die Seite lädt Swagger UI aus dem Internet, ohne Internet bleibt sie leer, `openapi.json` geht
trotzdem). Für Zuschauer im Hallennetz sind `/docs`, `/redoc` und `/openapi.json` gesperrt (401).

## Endpunkt-Referenz

Rollen: *public* (jeder im LAN), *trainer* (ein mit dem Trainer-QR gekoppeltes Handy, Issue #29: nur die unten mit
*trainer* markierten Routen, alles andere, auch öffentliche Routen, ergibt 403 `trainer_forbidden`), *operator* (Panel,
gekoppeltes Handy), *admin* (mit PIN entsperrter Admin-Bereich oder ein API-Token),
*admin session* (nur der mit PIN entsperrte Admin-Bereich). Ein Token bedient und konfiguriert die Halle, ändert oder
liest aber nie Sicherheits-Zugangsdaten: jede *admin session*-Route antwortet einem Token mit 403. Das sind `POST /api/admin/unlock`
(eine Anfrage mit Token öffnet nie eine Admin-Sitzung), `POST /api/admin/pin`, `POST /api/admin/tokens`,
`DELETE /api/admin/tokens/{id}`, `GET /api/remote`, `GET /api/remote/qr.svg`, `POST /api/remote/revoke`,
`POST /api/override` und `POST /api/override/disable` (das Notfall-Blatt koppelt Geräte),
`GET`/`POST /api/eismeister/link` und `POST /api/eismeister/link/revoke` (der dauerhafte Eismeister-Link, Issue #66),
`POST /api/eismeister/pairing` (ein einmaliger Operator-Kopplungs-QR),
`POST /api/system/net/static`, `/dhcp`, `/reset` und `/revert` (die eigene Adresse des Pi),
`POST /api/config`, wenn es `public_url` ändert (der Host des Kopplungslinks), sowie `GET /api/backup` /
`POST /api/restore` mit `secrets=1`. Eine Query-Zeichenfolge mit einem Token (unter dem Namen, oder ein Wert in Token-Form
in beliebiger Groß- oder Kleinschreibung, in beliebiger Tiefe prozentkodiert) ergibt 400. Fehler sind JSON
`{"detail": ...}`; die Routen für Sound, Licht und Sicherung antworten `{"detail": {"code": "...", "message": "<deutscher Text>"}}`.

### Tokens und Übersicht

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/admin/tokens` | admin | `[{id, name, created_at, last_used_at}]`, nie ein Token oder Hash |
| POST | `/api/admin/tokens` | admin session (PIN), kein Token | `{name}` (1 bis 40 Zeichen) → `{id, name, created_at, last_used_at, token}`; die einzige Gelegenheit, bei der der Token angezeigt wird. Höchstens 20 Tokens (409) |
| DELETE | `/api/admin/tokens/{id}` | admin session (PIN), kein Token | widerrufen, 404 wenn unbekannt |
| POST | `/api/admin/pin` | admin session (PIN), kein Token | `{current, new, repeat?}`: `new` 4 bis 8 Ziffern, `repeat` (optional) muss `new` entsprechen (422); ein falsches `current` ergibt 403 und zählt zur Entsperr-Sperre (5 in 30 s, dann 429); jede andere Admin-Sitzung wird geschlossen; eine Audit-Logzeile mit der Client-Adresse, nie eine PIN |
| GET | `/api/system/net` | admin | `{interface, type, connection, method, address, prefix, gateway, dns, pending, last, available, error, simulated, rollback_s}`; `pending.state`: applying, applied, stuck (die alten Einstellungen kamen nicht zurück), danach failed, confirmed, expired, reverted oder reset; `last`: die letzte abgeschlossene Änderung (über `id` zugeordnet) |
| POST | `/api/system/net/static` | admin session (PIN), kein Token | `{keep: true}` (den aktuellen DHCP-Lease festschreiben) oder `{address, prefix, gateway, dns: [..]}` (private IPv4, Präfix 8 bis 30, Gateway im Subnetz, 1 bis 3 DNS) → 202 `{id, token, kind, address, deadline, rollback_s, confirm_urls, same_origin}`; wird nach `rollback_s` (90) zurückgerollt, wenn nicht bestätigt; 409 `pending`, solange eine Änderung wartet oder hängt; 409 `clock_running`, solange die Spieluhr läuft |
| POST | `/api/system/net/dhcp` | admin session (PIN), kein Token | zurück zu DHCP, gleiche 202-Antwort und gleiches Zurückrollen; 409 `clock_running` |
| POST | `/api/system/net/reset` | admin session (PIN), kein Token | "Zurück zu DHCP", solange eine Änderung aussteht oder hängt: sofort DHCP, kein Timer → `{reset, up}`; sonst 410 `not_pending`; 409 `clock_running` |
| POST | `/api/system/net/revert` | admin session (PIN), kein Token | "Rückgängig": die alten Einstellungen jetzt wiederherstellen (ausstehend oder hängend) → `{rolled_back, fallback?}`; `fallback: "dhcp"`, wenn die gespeicherten Einstellungen nicht lesbar waren; 502 `restore_failed`, wenn NetworkManager es verweigerte (die Einstellungen wurden NICHT wiederhergestellt) |
| POST | `/api/system/net/confirm` | public, Einmal-Token | Body: der Token (text/plain oder `{token}`), höchstens 512 Bytes (413 `too_large`), 60 Anfragen pro Minute und Client-Adresse (429 `too_many`); nie vom Pi selbst (403 `self_confirm`: Loopback oder eine seiner eigenen Adressen); eine statische Änderung zählt nur, wenn die Anfrage die neue Adresse erreicht (409 `wrong_address`); das Gateway muss antworten (409 `gateway_unreachable`); 410 nach der Frist oder mit dem echten Fehler einer fehlgeschlagenen Änderung; eine zweite Bestätigung einer beibehaltenen Änderung antwortet wieder 200; antwortet mit `Access-Control-Allow-Origin: *` |
| GET | `/net-keep` | public | die Seite, die ein Handy über den QR-Code des Touch-Panels öffnet (`/net-keep#<token>`): sendet den Token aus dem Fragment |
| GET | `/api/remote`, `/api/remote/qr.svg` | admin session (PIN), kein Token | der einmalige Kopplungslink (`{url, expires_at, devices}`) und sein QR-Code |
| POST | `/api/remote/revoke` | admin session (PIN), kein Token | `{id}` widerruft ein gekoppeltes Gerät, `{}` alle |
| GET | `/api/admin/state` | admin | `{state, config, custom_presets, presets, devices, tokens, sound, lights: {status, config}}` |
| GET | `/api/session` | public, trainer | `{role, ...}`; mit einem Token ist `role` `admin`; ein Trainer erhält `role: "trainer"` und `own_playlists` |
| GET | `/openapi.json`, `/docs`, `/redoc` | admin | die generierte Referenz; deklariert das Schema `bearerAuth` |

### Spiel

Alle Spiel-Routen des Panels nehmen auch den Token an, zum Beispiel `GET /api/state` (public), `POST /api/clock/start`,
`/api/clock/stop`, `/api/score` `{team: "home"|"guest", delta}`, `/api/penalty/add`, `/api/preset` `{key}`,
`/api/period/next`, `/api/reset`. Die Bodies stehen in `/openapi.json`.

#### Die Frage, bevor ein Spiel ersetzt wird

Eine Anfrage, die ein Spiel ersetzen würde, bekommt 409, bis sie dieses Spiel nennt (#442, [SPEC.md](SPEC.md)):
`{"detail": {"code": "stored_game"|"game_begun", "message": "...", "confirm": "stored:0f3a..."|"game:17", "game": {...}}}`. `game` anzeigen
(Felder wie in `GET /api/game/saved`), fragen, und dieselbe Anfrage mit `confirm` im JSON-Body noch einmal schicken. Nennt `confirm` ein anderes
Spiel als das, um das es jetzt geht, kommt wieder 409; zwei Namen trennt ein Komma. Mit einem 409 ändert sich nichts.

* `game_begun`: ein begonnenes Spiel steht auf der Tafel. `/api/preset` (ohne `keep` oder `midgame`), `/api/reset`, `/api/disco` mit `active: true`,
  `/api/game/restore`. Der Zustand nennt es als `game_token` (`null`: keines), so kann ein Client, der vorher fragt, es gleich mitschicken.
* `shootout_open` (Celtics Cup, #394): ein unentschiedenes K.-o.-Spiel von U13, U20 oder U15 endete ohne sein Penaltyschießen (auch nach
  "Spiel beenden", und aus seiner Speicherung, solange die Tafel nach einem Neustart oder Stromausfall nichts Begonnenes zeigt) und diese
  Anfrage würde es verlassen: jede Route, die die Tafel nimmt (`/api/reset`, `/api/preset`, `/api/disco` und ähnliche; `/api/cup/load`
  fragt dasselbe in eigenen Worten, unten). Es kommt vor `game_begun`; `confirm` ist `shootout:<Spielnummer>`, und einmal beantwortet
  wird nach diesem Spiel nicht mehr gefragt. Ein Gruppenspiel, die U11, ein durch Penaltyschießen entschiedenes Spiel und ein
  unfertiges Penaltyschießen (`game_begun`) fragen nicht.
* `stored_game`: ein unterbrochenes Spiel wird noch als "Spiel fortsetzen" angeboten (auch das ersetzte, "Vorheriges Spiel fortsetzen"), und das
  nächste Spiel würde seinen Platz einnehmen.
  `/api/pregame/start`, `/api/pregame/pause` (im automatischen Aufwärmen), `/api/pregame/begin`, `/api/clock` mit einer Zeit, `/api/clock/start`,
  `/api/clock/toggle`, `/api/period`, `/api/period/next`, `/api/period/end`, `/api/intermission`, `/api/game/end`, `/api/game/overtime`,
  `/api/game/shootout`. Nur solange auf der Tafel noch nichts passiert ist, und eine Antwort gilt für ein nächstes Spiel. `GET /api/game/saved` hat den Namen als `confirm`; auch `/api/eisplan/adopt`,
  `/api/preset` und `/api/reset` nehmen ihn, dann fragt "Spiel beginnen" nicht mehr.

Steht nichts auf dem Spiel, gehen alle Routen wie bisher, ohne `confirm`. Eine Route, die in einem eigenen Dialog fragt, liest das angebotene Spiel und
sein `confirm` im Prozess mit `GameGuard.question()` (`stadionuhr/gameguard.py`); das antwortet nie mit 409 und ändert nichts.

`POST /api/period/undo-end` öffnet das gerade beendete Drittel wieder: das Spielende nach einem Drittelende (`final_reason` `period_end`;
409 nach "Spiel beenden", einem Penaltyschießen, einem Sudden-Death-Tor oder einem Abbruch) oder, seit #378, die Pause nach dem Ende eines
mittleren Drittels (409 in einer Pause innerhalb eines Drittels und während ein Drittel läuft). Die Uhr bleibt gestoppt. Ein optionaler Body
`{display: "mm:ss"}` oder `{seconds}` (die Zeit, wie die Uhr sie zeigt, wie bei `POST /api/clock`) korrigiert die Zeit im selben Schritt unter
einem Halten der Tafelsperre, die Strafen folgen der korrigierten Spielzeit; ein falsches `display` ist ein 400 und ändert nichts. Das Journal
schreibt ein `period.reopen`; der Verlauf blendet danach das Ende dieses Drittels (und das mit ihm geschriebene Spielende) aus, das echte Ende
folgt als eigener Eintrag.

`POST /api/pregame` legt fest, was die Tafel vor dem Spiel zeigt (Operator oder Token): `{mode?: "clock"|"countdown", seconds?}`. `seconds`
(1 bis 3600, #420) ist die Zeit des Countdowns: steht er, ist er damit bereit, läuft er, geht er von dort weiter. Alte Clients dürfen
stattdessen `minutes` (1 bis 60) schicken, 409 während ein Countdown läuft; beides zusammen ergibt 422. `POST /api/pregame/start`, `/pause`
und `/reset` bedienen den Countdown, `/begin` ist "Spiel beginnen", `/back` führt davon zurück. 409 außerhalb des Pregame.

Ein Spiel, das mit `POST /api/eisplan/adopt` `{date, start, title}` übernommen wurde und dessen Termin einen Spielbeginn nennt, führt die Zeit
davor von selbst (#420, [SPEC.md](SPEC.md) 4.11): Aufwärmen von 30 bis 15 Minuten vorher, eine Hupe von 2 s, danach zählt das Panel bis
zum Spielbeginn, die Tafel zeigt so lange die Uhrzeit und ab 1 Minute vorher (oder ab "Spiel beginnen") die Startzeit. Der Zustand hat dann `pregame.auto` `{phase: "before"|"warmup"|"start"|"over"|null, opens_at,
horn_at, start_at, shows_start_at, board}` (Epoche in ms; `board`: die Uhrziffern der Tafel als Text; sonst `auto: null`) und `pregame.countdown` `{state, kind: "warmup"|"start", remaining, length, display}`.
`seconds` verschiebt den Spielbeginn um denselben Betrag; `/pause`, `/reset` und `mode: "clock"` beenden die Automatik, den Termin erneut
zu übernehmen schaltet sie wieder ein. Auch ein Spiel, das 60 Minuten nach dem Spielbeginn noch nicht begonnen hat, beendet sie
(`auto: null`, `update_blocked` false). Das Panel ruft sie auch auf, wenn in der Eisplan-Spalte der Startseite ein Spiel von heute angetippt wird (#437), wie bei
**Aus dem Eisplan übernehmen**; der Server antwortet in beiden Fällen gleich.

Das WebSocket-Ereignis `{"type": "horn", "pattern", "reason"}` sagt den Geräten, welche Hupe sie abspielen (#424): `pattern` `short` ist ein Signal (Pausenende, Ende eines
regulären Drittels außer dem letzten, Wechselhupe, Auszeitende), `end` drei Signale (das Spiel endet: letztes reguläres Drittel, Verlängerung, Golden Goal, Penaltyschießen;
jedes Drittelende in einem Modus mit Wechselhupe), `warn` 3 s, `warmup` 2 s, `long` 1,5 s. `POST /api/horn {pattern}` ist unverändert.

`POST /api/penalty/add` nimmt ein optionales `slot` (0 oder 1, ganze Zahl): die Kleine Strafe kommt genau auf diese Strafuhr; 409, wenn sie belegt ist, 400 bei einer 10.

`POST /api/game/abort` ("Spiel abbrechen", #207, #233; Operator oder Token, gleiche Origin) beendet das laufende Spiel sofort
als abgebrochen und entfernt es danach. 409, wenn kein Spiel läuft (Pregame oder ein Modus ohne Spiel) oder das Spiel schon
beendet ist; ein abgelehnter Abbruch ändert nichts. Zuerst der Abbruch (#207): die Uhr steht, keine Hupe, `final_reason`
`aborted`; das Journal schreibt das `period.end` eines laufenden Drittels und ein `game.end` mit `{reason: "aborted"}` (seine
Verlauf-Zeile trägt `reason`), und hockey-online bekommt, was ein normales Ende sendet (das Drittelende: das Relay-Protokoll hat
kein Grundfeld und nimmt kein `game.end`); der Eintrag liegt im Relay-Ausgang, bevor etwas geleert wird. Dann wird das Spiel
entfernt (#233): dasselbe Leeren wie `POST /api/reset` ("Neues Spiel": ein frisches Spiel im Pregame, die Tafel im Ruhezustand
mit der Uhrzeit, eine neue Journal-Epoche, ein Testspiel endet, die Verknüpfung mit dem hockey-online-Spiel endet), und das
gespeicherte Spiel wird verworfen wie mit `DELETE /api/game/saved` (`game.json` wird zu `game.discarded.json`), also antwortet
`GET /api/game/saved` mit `null`. Der Abbruch einer Übung lässt das gespeicherte Spiel, wie es ist (eine Übung wird nie
gespeichert, es ist also ein echtes Spiel, #229). Anders als `/api/reset` lässt der Abbruch "Tafel nicht ansteuern" (`board_mute`), wie es war.
Abbruch und Zurücksetzen der Tafel sind ein Schritt unter der Sperre der Anzeigetafel (keine Endstand-Telegramme, kein
"final" im Zustand). Die Antwort ist der Zustand des frischen Spiels; ist der Abbruch angenommen, wird das Leeren immer zu Ende
geführt, und ein fehlgeschlagener Schritt steht in `warnings` `[{code, message}]` (`journal_error`: ein Testspiel, dessen
Journal auf der Karte nicht enden konnte: sein Band bleibt stehen; `POST /api/ho/test/end` räumt die Tafel ab, also nur, solange kein Spiel darauf ist; `abort_incomplete`: ein anderer Schritt, siehe Protokoll). Das Journal
des abgebrochenen Spiels bleibt auf der Karte (`journal/<epoch>.jsonl`); `/api/history` und `/api/journal` zeigen das neue
Spiel.

`/api/penalty/edit` und `/api/penalty/clear` benennen die Strafe über `slot` (0, 1: die Zeilen der Anzeigetafel) oder über `pid` (#121): die
stabile ID `[a, b]` einer Strafe aus `home.queued_penalties[].pid` des Spielstands (die wartenden Strafen in Warteschlangen-Reihenfolge,
die dritte Panel-Zeile "Reserve", die die Anzeigetafel nicht zeigt). Eines davon angeben, nicht beide (400; `/api/penalty/clear` ohne
beide beendet wie bisher die laufende Strafe mit der geringsten Zeit). Eine `pid`, die nicht mehr existiert (sie ist abgelaufen), ergibt 409. Eine
wartende Strafe nimmt dieselben Felder wie ein Slot (`number`/`set_number`, `remaining`, `adjust`, `hold`, `name`); ihre Zeit
läuft nicht, bis sie in einen freien Slot rückt, und eine Zeitänderung ändert nur die Restzeit, genau wie bei einem Slot (die `length` der Strafe, die entscheidet, ob ein Überzahltor sie beendet, bleibt; sie beginnt mit der geänderten Restzeit, wenn sie nachrückt); Zeit 0 oder ein
Löschen entfernt sie aus der Warteschlange (eine 2+2 mit beiden Minor-Strafen). Eine solche Änderung wird wie eine Slot-Änderung festgehalten, sodass eine
zurückgesetzte Uhr sie rückgängig macht und eine vorgestellte Uhr sie erneut ausführt.

### Sound (docs/SOUND.de.md)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/sound/library` | operator, trainer | `{sounds: [{id, name, ext, size, duration_ms, title, artist, album, added_at, used_by: [tile ids]}], free_bytes}` |
| POST | `/api/sound/library/upload` | operator, trainer | multipart, Feld `files` (wiederholbar). mp3, ogg, wav, m4a, flac nach Magic Bytes; 50 MB pro Datei, 50 Dateien und 256 MB pro Anfrage → `{added, rejected}` |
| POST | `/api/sound/library/zip` | operator | multipart, Feld `file`, ein ZIP mit Audiodateien (300 MB) |
| PATCH | `/api/sound/library/{id}` | operator | `{name}` |
| DELETE | `/api/sound/library/{id}` | admin | 409 `in_use` mit `usages`, solange eine Kachel ihn verwendet |
| GET | `/api/sound/library/{id}/file` | operator | die Audiodatei |
| POST | `/api/sound/library/{id}/play` | operator | spielt die erste Kachel ab, die den Sound verwendet (Musik-Kacheln zuerst); 409 `no_tile`, wenn keine ihn verwendet |
| POST | `/api/sound/play` | operator | `{tile_id}` |
| POST | `/api/sound/stop` | operator, trainer (nur Ebene `music`) | `{layer: music|effects|all}` |
| POST | `/api/sound/play_event` | operator | `{event}` |
| POST | `/api/sound/volume` | operator, trainer | `{master?, music?, mode?}` 0..1; ein Trainer markiert nur `training`, `free`, `figure` oder "" |
| GET | `/api/sound/status` | operator, trainer | Momentaufnahme: Wiedergabe, gesperrt, Lautstärke, Spotify |
| GET/PUT | `/api/sound/board` | operator / admin | das ganze Board (Kacheln, Playlists, Ereignisse), PUT ersetzt es (2 MB; höchstens 1000 Kacheln, 100 Playlists, 500 Einträge in einer Playlist); jeder Schreibvorgang behält eine Kopie in `<data>/backups` |
| GET | `/api/sound/playlists` | operator, trainer | Liste |
| POST | `/api/sound/playlists` | operator, trainer | `{name}`; die Liste eines Trainers gehört ihm. 409 `too_many` für einen Trainer bei 5 eigenen Listen pro Handy, bei 20 Trainer-Listen insgesamt, oder wenn durch die Liste weniger als 20 der 60 Playlist-Plätze des Boards für die Operatoren frei blieben; IDs, die ein Operator gelöscht hat oder die eine Board-Wiederherstellung verworfen hat, zählen nicht |
| POST | `/api/sound/playlists/{id}/clone` | operator, trainer (die Kopie gehört dem Trainer; dieselben 409-`too_many`-Grenzen wie beim Anlegen) | ohne Body; eine Kopie jeder Liste als gewöhnliche Liste `<Name> (Kopie)`, in einem Schritt geschrieben; 404 `not_found`; 422 `too_many` an der Listen- oder Kachelgrenze |
| PUT | `/api/sound/playlists/{id}` | operator, trainer (nur eigene Listen, sonst 403; 409 `in_use`, wenn an ein Spielereignis gebunden; 404 `not_found`, wenn die Liste weg ist, was auch das Eigentum beendet) | `{name?, tile_ids?, add_sound_ids?, shuffle?, repeat?}` |
| DELETE | `/api/sound/playlists/{id}` | operator, trainer (nur eigene Listen; 409 `in_use`, wenn an ein Spielereignis gebunden; 404 `not_found`, wenn schon weg) | wer auch immer eine Liste löscht, danach gehört sie keinem Trainer |
| PUT | `/api/sound/events/{event}` | operator | `{playlist_id or null, auto?, youth_playlist_id?}` (die Liste, die ein Nachwuchsspiel stattdessen spielt, `null` löscht, Issue #425); Ereignisse: `goal_home`, `goal_guest`, `penalty_home`, `penalty_guest`, `timeout_home`, `timeout_guest`, `period_start`, `period_end`, `game_end`, `intermission`, `stoppage` |
| POST | `/api/sound/player/play` | operator, trainer (keine USB-Warteschlange) | `{playlist_id}` oder eine USB-Warteschlange; `/player/pause`, `/player/next`, `/player/prev` |
| GET/PUT | `/api/sound/settings` | admin | Ausgabegerät, Duck-Pegel, Stoppage-Verzögerung |
| GET | `/api/sound/backups`, POST `/api/sound/backups/restore` | admin | die automatischen Board-Kopien |

### Licht (docs/LIGHTS.de.md)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/light/config` | operator | Einstellungen plus Rollen, Standard-Beschriftungen, Zeitgrenzen |
| PUT | `/api/light/config` | operator (`auto`, `home_starts_left`) / admin (der Rest) | partiell: `pc`, `mapping`, `times`, `ot_side`, `home_celebration`, `home_goal_light`, `guest_goal_light`, `presets`, `scenes`, `entrance` |
| GET | `/api/light/status`, `/api/light/buttons` | operator | Verbindung, Projekt, Tasten |
| POST | `/api/light/press` | operator | `{uuid or role, on?}` |
| POST | `/api/light/off`, `/api/light/reconnect` | operator | |
| POST | `/api/light/discover`, `/api/light/test` | admin | |
| GET, POST | `/api/light/hall` | operator, trainer | das Hallenlicht (Shelly): Status; POST `{on}` schaltet es |

### Trainer-Handy (Issue #29, stadionuhr/trainer.py)

Schreibzugriffe eines Trainers (außer auf seine eigenen Playlists) antworten 409 `trainer_busy`, solange ein Spiel, Eisdisco, Gott-Modus oder ein Testspiel
das Board belegt; Gott-Modus und ein Testspiel auch, solange Training, Freier Lauf oder Eiskunstlauf läuft. `own_playlists` in
`GET /api/session` listet nur die Listen des Trainers, die noch auf dem Board sind. Seiten für einen Trainer: `/` und `/panel` leiten auf `/trainer` um; die Assets unter `/panel/` und `/i18n/` werden geladen.

Home-Screen-App (Issue #75): die Trainer-Seite verlinkt ein Manifest und Icons, sodass sie zum Home-Bildschirm hinzugefügt werden kann. iOS-
Standalone-Apps behalten ihre eigenen Cookies, daher besitzt jedes Trainer-Gerät einen App-Link `/t/app/<token>` (zufällig, 256 Bit, nur der Hash
liegt im Geräte-Eintrag, widerrufen mit dem Gerät unter Admin > Fernbedienung); die `start_url` des Manifests ist dieser Link, der
die installierte App als dasselbe Gerät koppelt. Erneutes Koppeln ergibt ein neues Gerät und einen neuen Link. Kein Service Worker: nichts wird offline gecacht.

| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/api/trainer/pairing` | Operator-Login (403 für einen Trainer und einen API-Token), gleiche Origin | ein frischer Einmal-QR: `{url, expires_at, qr}` (`qr`: SVG), 10 Minuten, `no-store` |
| GET | `/t/{token}` | public, Einmal-Token | koppelt das Handy als Trainer (Cookie `su_op`), 303 auf `/trainer`; 410, wenn abgelaufen oder benutzt |
| GET | `/e/{token}` | public, geheimer Token | der dauerhafte Eismeister-Link (Issue #66, Admin > Fernbedienung): koppelt den Browser als Operator-Gerät (`via: "eismeister"`, nie Admin, Cookie `su_op`), 303 auf `/panel#eismeister`; 404 bei falschem Token, 429 nach 5 falschen pro Adresse; `no-store`, kein Referrer, im Access-Log maskiert. Kein API-Token (`Authorization: Bearer` nimmt nur `su_`-Tokens) |
| POST | `/api/eismeister/link` | PIN-entsperrter Admin (403 für einen Token), gleiche Origin | erstellt oder ersetzt den Link: `{url, qr, active, info, devices, revoked}`, die einzige Antwort mit dem Token (256 Bit, nur ein gesalzener HMAC wird gespeichert); die Geräte des alten Links werden widerrufen |
| GET | `/api/eismeister/link` | PIN-entsperrter Admin | `{active, info, devices}`, nie der Token |
| POST | `/api/eismeister/link/revoke` | PIN-entsperrter Admin, gleiche Origin | entfernt den Link und die Geräte, die er gekoppelt hat |
| POST | `/api/eismeister/pairing` | PIN-entsperrter Admin (403 für einen Token und einen Trainer, sonst 401), gleiche Origin | ein einmaliger Operator-Kopplungs-QR `{url, expires_at, qr}` (der `/r/`-Code), 10 Minuten, `no-store` ("Gerät koppeln" > Eismeister; der Dialog fragt zuerst nach der PIN) |
| GET | `/trainer` | öffentliche Seite | die Trainer-Seite (ein Betrachter sieht, wie man koppelt). Ein vor #75 gekoppeltes Trainer-Handy erhält hier einmalig sein App-Link-Cookie `su_app` |
| GET | `/t/app/{token}` | der App-Link-Token eines Trainer-Geräts (Issue #75) | die Start-URL der Home-Screen-App: setzt `su_op` (und `su_app`) auf diesen Token, derselbe Geräte-Eintrag und die Rolle Trainer, 303 auf `/trainer`; 410 bei unbekanntem Token oder widerrufenem Gerät. `no-store`, `no-referrer`; der Token wird im Access-Log maskiert (`/t/app/***`) und von der API nie zurückgegeben (die Geräteliste zeigt nur `app_link: true`) |
| GET | `/trainer/manifest.webmanifest` | public | das Web-App-Manifest (`application/manifest+json`, `no-store`, standalone, Icons unter `/panel/pwa/`). `start_url` ist nur dann `/t/app/<token>`, wenn die Anfrage ein Trainer-Cookie und ein `su_app`-Cookie hat, das der Token dieses Geräts ist, sonst `/trainer` |
| GET | `/e/app/{token}` | der App-Link-Token eines Eismeister- oder gekoppelten Operator-Geräts (Issue #75) | die Start-URL der Eismeister-Home-Screen-App: setzt `su_op` (und `su_app`) auf diesen Token, derselbe Geräte-Eintrag, nie Admin, 303 auf `/panel#eismeister` (ein Gerät des Eismeister-Links) oder `/panel` (ein normales Operator-Gerät); 410 bei unbekanntem Token, widerrufenem Gerät oder ersetztem oder widerrufenem Eismeister-Link. Ein Browser mit dem Cookie eines anderen Geräts erhält eine Bestätigungsseite (`strict-origin`, `frame-ancestors 'none'`), deren Button denselben Pfad per POST sendet. `no-store`, `no-referrer`; im Access-Log maskiert (`/e/app/***`), von der API nie zurückgegeben (die Geräteliste zeigt nur `app_link: true`) |
| POST | `/e/app/{token}` | der App-Link-Token, gleiche Origin | der bestätigte Wechsel der Bestätigungsseite: wie das GET, 410 bei schlechtem Token |
| POST | `/api/eismeister/app` | operator (ein Cookie eines gekoppelten Geräts; 401 Betrachter, 403 Trainer, 403 Cross-Origin), kein API-Token | wird vom Panel einmal pro Seitenaufruf aufgerufen (app.js, jede Seite): erstellt beim ersten Mal den App-Link des Geräts und setzt `su_app` (bei jedem Aufruf mit frischem max-age). `{app: bool}`, nie der Token; `{app: false}` für das eigene Panel der Anzeigetafel und für ein Notfall-Gerät |
| GET | `/eismeister/manifest.webmanifest` | public | das Web-App-Manifest der Panel-App (Name `StadionUhr`, id `/panel`; von `panel.html` mit `crossorigin="use-credentials"` verlinkt; `no-store`, standalone, dieselben Icons). `start_url` ist nur dann `/e/app/<token>`, wenn die Anfrage ein Operator-Geräte-Cookie und ein `su_app`-Cookie hat, das der Token dieses Geräts ist, sonst `/panel`. Die Modi (Freier Lauf, Eiskunstlauf, Training, Eisdisco) werden mit dem bestehenden `POST /api/disco` gestartet; ein Operator-Gerät darf das schon, daher ist dort nichts Neues nötig |
| POST | `/api/trainer/training` | nur trainer (401 Betrachter, 403 Operator, Admin und API-Token) | "Training starten": startet Training nur auf einem ruhenden Board (kein Modus, kein Spiel, nichts angefasst, kein Gott-Modus oder Testspiel), sonst 409 `trainer_busy` mit dem Grund in `message`. Gibt den Spielstand zurück |
| POST | `/api/disco` | operator, trainer | `{active, kind}`; ein Trainer: nur `training`, `free`, `figure` (403), startet nur von einem unberührten Board (409 `trainer_busy`) |
| GET | `/api/state`, WebSocket `/ws` | public, trainer | der Spielstand (`clock.elapsed` ist auf Zehntel gerundet, `clock.elapsed_exact` nicht); die erste `/ws`-Nachricht (`{type: "state", state, build}`) nennt auch den Build der Panel-Dateien, eine Seite eines anderen Builds lädt sich neu; ein `horn_hold` eines Trainers wird mit `horn_hold_ended` beantwortet (`operator`) |

### Die Uhr im Spielstand

`state.clock` enthält `display` (was die Tafel zeigt), `seconds`, `elapsed` (beide auf 0,1 s), `running`, `count_down`, `period_length`, `tenths_active` (die
Uhr ist in der letzten Minute und zeigt Hundertstel) und `remaining`: die Restzeit des Drittels in Sekunden, auf die Millisekunde abgerundet, in jeder
Zählrichtung (Issue #423). Das Panel zählt die Hundertstel der letzten Minute zwischen zwei Spielstand-Nachrichten (etwa fünf pro Sekunde) selbst, aus
`remaining` und einer lokalen monotonen Uhr; jede Nachricht korrigiert den Wert, ein Stopp zeigt `display` genau, und ohne Nachricht bleibt die Uhr nach einer
Sekunde stehen. Die Leitung zur Anzeigetafel ist davon nicht berührt.

### Spielmodi (Presets)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/presets` | public | eingebaute und eigene |
| GET, PUT | `/api/mode-memory` | operator, trainer (PUT: nur eine Playlist für `training`, `free` oder `figure`) | was der laufende Modus sich merkt (`{mode, playlist, volume}`); PUT `{playlist}` oder `{scene}` (eines davon, optional `mode` = der Modus, in dem das Panel ist, "" keiner) speichert eine Auswahl; die Lautstärke-Route nimmt dasselbe optionale `mode`. Wird beim nächsten Modusstart wiederhergestellt (docs/SPEC.md 4.9) |
| GET | `/api/presets/custom`, `/api/presets/custom/{key}` | operator | |
| POST | `/api/presets/custom` | operator | erstellen (`key` weggelassen) oder ersetzen (`key` eines eigenen Modus): `{label, periods, period_minutes, intermission_minutes?, ..., intermission_warning_s? (0 bis 600, Standard 0: die 3-s-Hupe so viele Sekunden vor Pausenende), horns?: {period_end, intermission_end, timeout_end}}`; `horns` wird mit dem Modus gespeichert, von GET geliefert und beim Start angewendet (ein Modus ohne `horns` schaltet, wie jeder eingebaute Modus, alle drei ein; jeder Moduswechsel setzt die Schalter) |
| DELETE | `/api/presets/custom/{key}` | operator | |
| GET/POST | `/api/config` | operator / admin | Sprache, Standard-Preset, Bildschirmschoner (`screensaver_minutes`, 0..120, 0 = aus), Display-Drehung (`display_rotation`, genau 0, 90, 180 oder 270, Standard 0; dreht das Panel-Bild mit `wlr-randr`; jedes Speichern wendet sie erneut an, die Antwort enthält `warnings: ["display_rotation_not_applied"]`, wenn die Sitzung nicht erreichbar war, der Wert wird gespeichert und erneut versucht), Display aus (`display_off_minutes`, ganze Zahl 0..240, Standard 30, 0 = nie), Leerlauf-Uhr, TX. Eine Änderung von `public_url` (der Host des Kopplungslinks) braucht die Admin-Sitzung (403 für einen Token); den aktuellen Wert zu senden ist erlaubt |
| POST | `/api/display` | der Kiosk selbst oder PIN-entsperrter Admin-Bereich | `{on: bool}`: das lokale Panel-Display schalten (DPMS über `wlopm`, sonst die Hintergrundbeleuchtung). Idempotent. 200 `{supported, ok, on, method}` (`supported: false` auf einem Rechner ohne Display, es wird nichts ausgeführt); 502 `display_failed`, wenn das Schalten fehlschlug; 403 für ein gekoppeltes Handy, einen API-Token oder eine andere Site. Der Server schaltet das Display außerdem bei jedem Start ein |
| POST | `/api/display/rotation` | der Kiosk selbst oder PIN-entsperrter Admin-Bereich | kein Body: die gespeicherte `display_rotation` jetzt anwenden (vom Kiosk-Starter vor dem Start von Chromium aufgerufen). 200 `{display_rotation, applied}`; 403 wie bei `/api/display` |

### hockey-online-Relay-Verbindung (stadionuhr/horelay, Slice P2a)

Die StadionUhr als Remote-Zeitnehmer von [hockey-online](https://hockeyonline.app) (eine eigene App): sie verbindet sich über ein Relay als Zeitnehmer-Gerät.
Solange sie gekoppelt ist (und nicht während einer Übung, #441), sendet sie die Einträge für Drittelbeginn und -ende des P1-Journals (mit den `suj_`-IDs des Journals) und den Uhr-Anker; spricht das Relay tk.v2 (der Pi bietet `tk.v2, tk.v1` an; das `v` der Begrüßung sagt, welches) auch Tore, Strafen, Timeouts und Torwartwechsel (`goal.mark`, `goal.revoke`, `penalty.start`, `penalty.correct`, `penalty.end`, `timeout`, `goalie.change`; hockey-online docs/architecture/tk-relay-protocol.md 4.2a). Bei einem tk.v1-Relay warten diese in der Outbox. Ein `goal.revoke` geht nur hinaus, wenn die Anzeigetafel dieses Tor wirklich zurückgenommen hat (es benennt das Tor, das die Anzeigetafel entfernt hat; wurde nichts entfernt, etwa bei einem Tor einer früheren Periode oder einem getippten Spielstand, wird nichts gesendet). Ein `penalty.correct` trägt `target`, `gs` (die Spielsekunde der Änderung), `number` (wenn geändert) und `rowEnds` (wenn sich die Zeit änderte): die Enden, die die Anzeigetafel nach der Änderung zeigt, in Spielsekunden, ein Wert für eine einzelne Zeile oder eine 2+2 in ihrer zweiten Minor-Strafe, zwei (Ende von Minor 1, Ende von Minor 2) für eine 2+2 in ihrer ersten Minor-Strafe; ein erneutes Senden ist byte-identisch (mit dem Journal-Eintrag gespeichert). Eine wartende Strafe (die Reserve-Zeile, bearbeitet über `pid`) sendet dasselbe: `penalty.correct` mit `number` und `penalty.end`, beide über das `target` ihres `penalty.start`; sie hat noch kein Zeilenende, daher sendet eine Zeitänderung, während sie wartet, kein `rowEnds` (und nichts, wenn die Zeit das Einzige war, was sich änderte). Eine Korrektur, ein Ende oder ein Widerruf von etwas, das die Verbindung nie übertragen hat, wird nicht gesendet. Gar nicht an hockey-online gesendet (sie bleiben lokal): das Banner "Freigabe rückgängig" (`penalty.unrelease`), das 10-s-Rückgängig des Torwartwechsels, die Zeit-, Team- und Nummern-Korrekturen und Löschungen des Verlaufs (`row.correct`, `row.delete`), der Torschütze und die Vorlagen, die 10-Minuten-Zeilen (`misconduct.*`; eine 2+10 geht als ein `penalty.start` der Art 2+10), ein getippter Spielstand, ein Timeout-Abbruch, eine zurückgenommene Auszeit (`timeout.undo`, #370: das Relay-Protokoll tk.v2 kennt keinen Widerruf einer Auszeit; ein bereits gesendetes `timeout` bleibt bei hockey-online und wird dort von Hand gelöscht, ein noch in der Outbox wartendes geht ebenfalls hinaus), das Wiederöffnen eines beendeten Drittels (`period.reopen`, "Uhr korrigieren", #378: tk.v2 kennt keinen Frame dafür; die korrigierte Zeit kommt über den Uhr-Anker bei hockey-online an, und das echte Ende des Drittels geht als weiteres `period.end`, das der heutige Host mit `merged` beantwortet, weil sein Drittel schon beendet ist; der fehlende Frame ist in hockey-online#1947 beantragt) und `penalty.set`. Ein Neustart oder ein wiederhergestelltes Spiel vergisst, zu welchem `penalty.start` eine laufende Strafe gehört: ihre späteren Änderungen und Enden werden nicht gesendet (eine Warnung wird einmal geloggt). Ist sie nicht gekoppelt, tut sie nichts. Testspiele dürfen sie nutzen. Das HockeyOnline-Blatt des Panels koppelt und trennt (Abschnitt "Remote-Punktrichter").
Die Spielnummer (#419, hockey-online docs/architecture/tk-relay-protocol.md 4.2b): Endet die Begrüßung einer Sitzung mit `"game": true`, gleich bei welcher Protokollversion, trägt jeder Eintrag `game` als letzten Schlüssel seines `body` und jeder Anker als letzten Schlüssel. Es ist eine ganze Zahl ab 1 (`game` des Journaleintrags, sonst seine Epoche): Ein Eintrag behält die Nummer des Spiels, in dem er geschrieben wurde, auch aus dem Rückstand, in einer höheren Relay-Epoche und als Kopie für den nächsten Spielbericht; ein Anker hat die Nummer des Spiels, in dem seine Uhr gelesen wurde, und geht vor dem ersten Eintrag dieses Spiels raus. Ein neues Spiel sendet auch dann einen Anker, wenn die Uhr schon auf 0:00 stand. "Spiel fortsetzen" bringt die Nummer zurück, die das Spiel hatte, auch nach einem neuen Spiel oder einer Übung dazwischen, die Nummer kann also sinken (#433); das nächste neue Spiel bekommt eine nie benutzte, auch auf einem Ersatzgerät, das aus einer Sicherung eingerichtet wurde. Jedes Feld sendet dieselbe. Das Kennzeichen gilt nur für diese Sitzung; ohne es kommt nichts hinzu, und die Frames sind die von 1.9.7.

| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/api/ho/relay/pair` | Operator-Login (403 für einen API-Token), gleiche Origin | `{code}` (der 8-stellige Code des Zeitnehmers, `XXXX-XXXX`; Leerzeichen, jeder Bindestrich oder Unicode-Strich und unsichtbare Zeichen werden ignoriert); antwortet mit dem Status. 422 `bad_code`/`bad_body`, 404 `code_unknown`, 409 `already_paired` (nicht bei einer geparkten Verbindung, die ersetzt der Code, #399), 429 `rate_limited`, 503 `unreachable`/`relay_off` |
| POST | `/api/ho/relay/unpair` | Operator-Login (403 für einen API-Token), gleiche Origin | "Stadionuhr trennen": der Status plus `end_confirmed` / `end_pending` (offline: gesendet, sobald erreichbar); eine per Code hergestellte Verbindung, die das Relay nie beantwortet hat, oder eine als `wrong_link` geparkte, wird lokal verworfen (beide false); eine Verbindung aus einem Angebot wird auch vor ihrem ersten Welcome beim Relay beendet (das Ende geht bei ihrer nächsten Verbindung hinaus, #367); hat dieses Ende das Relay nach 60 s oder bis zum nächsten neuen Spiel nicht erreicht, oder bei einem zweiten "Stadionuhr trennen", wird die Verbindung trotzdem lokal verworfen, damit ein Netz, das den Socket nie durchlässt, die Uhr nicht festhält |
| GET | `/api/ho/relay/status` | operator | `state` (unpaired, connecting, online, offline, ending, ended, wrong_link: drei Begrüßungen nannten eine andere Verbindung, keine Verbindungsversuche mehr, bis erneut gekoppelt oder entkoppelt wird; der Token bleibt), `pending` (noch nicht zugestellte Einträge), `lost` (Einträge, die nichts mehr sendet und die in einem Spielbericht fehlen: vom Spiel auf der Tafel, von jedem Spiel seit der letzten Übernahme und von einem getrennt gehaltenen fortgesetzten Spiel, #452), `refused` (was Relay oder Host sonst abgelehnt haben, nicht was nur beim unterschriebenen Spielbericht geblieben ist), Zeitnehmer online, Modus, Uhr-Sync, Einträge mit ihrem Status. Nie der Token |

#### Mehrfeld-Betrieb (stadionuhr/horelay/fields.py, Issue #217)

Eine StadionUhr kann bis zu drei hockey-online-Spielberichte gleichzeitig beliefern, eine Verbindung pro Feld (A, B, C).
Feld A ist die Verbindung oben: `/api/ho/relay/*`, die Geräte-Angebote und der config-Abschnitt `ho_relay` meinen Feld A,
mit einem Feld (Standard, `ho_fields` fehlt in config.json) ändert sich also nichts. Die Felder B und C haben die
Abschnitte `ho_relay_b` und `ho_relay_c` (Backup-Geheimnisse) und eigene Outboxen. Jedes gekoppelte Feld bekommt jeden
Drittelbeginn und jedes Drittelende, jeweils mit eigenen Ids.

Solange mehr als ein Feld gekoppelt ist, zeigt `/api/state` `multi_field: {"on": true, "count": n}`: die Spielereignis-
Tasten (Tore, Strafen, Auszeiten, Verlauf, Torhüter, Penaltyschießen) antworten 409 `{"code": "multi_field", "message":
"Bei mehreren Feldern am Spielbericht erfassen"}` (auch die Fernbedienungs-Befehle), die Tafel zeigt nur die Zeit
(Spielstand, Drittel und Strafen dunkel), und nur Drittelbeginn und -ende gehen an hockey-online. Die Sperre geht sofort
an und nur bei gestoppter Uhr wieder aus. Mit mehr als einem eingestellten Feld öffnet "Neues Spiel" keine Relay-Epoche
(jeder Spielbericht öffnet sein nächstes Spiel selbst) und die Geräte-Angebote bleiben aus (Angebote nur für Feld A).
`count` ist die Anzahl eingestellter Felder.

| Methode | Pfad | Rolle | Hinweise |
|---|---|---|---|
| GET | `/api/ho/fields` | operator | `{count, max, multi, fields: [{field, paired, state, since, peer_mode, open_entries, free, lost}]}` (`lost` wie im Relay-Status) für die eingestellten Felder (und jedes Feld, dessen Verbindung noch endet). Nie ein Token |
| POST | `/api/ho/fields/count` | Operator-Login (403 für einen API-Token), gleiche Origin | `{count}` (1 bis 3), "Anzahl Felder"; antwortet mit dem Felder-Status. 409 `clock_running` (nur bei gestoppter Uhr), 422 `bad_count`/`bad_body`. Wegfallende Felder werden entkoppelt und nehmen ihre Geräte-Angebote zurück (#322: Angebote halten die Anzahl nicht mehr fest) |
| POST | `/api/ho/fields/{A,B,C}/pair` | Operator-Login (403 für einen API-Token), gleiche Origin | `{code}` wie `/api/ho/relay/pair`, für dieses Feld; antwortet mit dem Verbindungsstatus des Felds. 409 `field_off` (Feld nicht eingestellt), 409 `link_in_use` (ein anderes Feld hat diese Verbindung), 404 `bad_field` |
| POST | `/api/ho/fields/{A,B,C}/unpair` | Operator-Login (403 für einen API-Token), gleiche Origin | wie `/api/ho/relay/unpair`, für dieses Feld |

### hockey-online-Geräteanmeldung (stadionuhr/horelay/device.py, Issue #194)

Die StadionUhr wird einmal als hockey-online-Gerät angemeldet (hockey-online tk-relay-protocol Abschnitt 9.3, D151): Der
einmalige Anmeldecode aus dem Skript des Betreibers wird mit `POST /api/tk/v1/devices/enroll` eingelöst; der Geräte-Token liegt
in `config.json` im Abschnitt `ho_device` (Modus 0600, ein Sicherungs-Geheimnis), wird nie geloggt und nie zurückgegeben.
"Gerät abmelden" ruft `DELETE /api/tk/v1/devices/self` auf. Fehler antworten `{"detail": {"code", "message"}}` mit festen
Texten, die nie den Code oder den Token enthalten.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/ho/device` | admin (ein Token darf lesen) | `{enrolled, label, venue: [..], enrolled_at}`: der Name des Betreibers und die Spielorte aus der Antwort von hockey-online. Nie der Token oder die Geräte-ID |
| POST | `/api/ho/device/enroll` | Admin-Sitzung (PIN; 403 für einen API-Token), gleiche Origin | `{code}` (16 Zeichen, `XXXX-XXXX-XXXX-XXXX`, höchstens 1 KB JSON; der Pi sendet keinen Namen, hockey-online behält den des Betreibers); antwortet mit dem Status. 422 `bad_code`/`bad_body`, 404 `code_unknown` (die eine Antwort von hockey-online für einen falschen, benutzten, abgelaufenen oder gesperrten Code), 409 `already_enrolled`, 429 `rate_limited` (die Budgets von hockey-online, oder 5 Versuche pro Minute und 20 pro Stunde auf diesem Pi; `Retry-After`), 502 `bad_answer` (ein 201, der nicht passt), 503 `maybe_used` (gesendet, keine Antwort: ein verlorenes 201 lässt sich nicht wiederholen, neuen Code anfordern), `unreachable` (nie gesendet), `offers_off`, `unavailable` |
| POST | `/api/ho/device/revoke` | Admin-Sitzung (PIN; 403 für einen API-Token), gleiche Origin | "Gerät abmelden": ohne Body, oder `{"local_only": true}`, um den Token hier zu löschen, ohne hockey-online zu fragen. Der Status plus `revoked`: `server` (204), `already` (401 `unauthorized`: dort unbekannt oder schon gesperrt, endgültig), `local`, oder null (nichts angemeldet). Jeder andere Fehler behält den Token: 503 `unreachable`/`offers_off`/`unavailable`/`base_not_allowed`, 429 `rate_limited` |

### hockey-online-Angebote (stadionuhr/horelay/offer.py, Issue #196)

Eine angemeldete StadionUhr bietet sich dem hockey-online-Spiel an, das zum Spiel auf der Tafel passt (hockey-online tk-relay-protocol
Abschnitt 9, D151): `POST /api/tk/v1/offers` mit dem Geräte-Token, alle 10 s eine Abfrage von `GET /api/tk/v1/offers/<id>`, solange das Angebot
offen ist (höchstens 2 Stunden), und `DELETE` zum Zurücknehmen. Nimmt der Punktrichter an, geht die abgeholte Verbindung (einmal) wie die Antwort
eines getippten Codes an das Relay. Der Abgleich ist `stadionuhr/ho/match.py`. Der Status ist auch `state.ho_offer`: `{enrolled, phase, decision,
offer, candidates, refused, linked, calls}`; `phase` ist `off`, `idle`, `propose`, `choose`, `offered`, `waiting`, `linked` oder `refused`. Er enthält die
Kandidaten-Spiele (öffentliche Spielplandaten) und nie einen Token. `calls` (#382, immer vorhanden, meist `[]`) sind die Spiele, die ein
Punktrichter bei hockey-online an diesem Spielort geöffnet hat und die auf einen Tipp warten, je `{uuid, home, guest, time, league, venue,
field, seen_at}` (`field`: das Feld, das der Call nennt, sonst `null`); `pick` nimmt ihre `uuid` wie die eines Kandidaten. Sie kommen von
`GET /api/tk/v1/devices/self/calls` (hockey-online Abschnitt 9.12, noch offen), abgefragt alle `pollS` Sekunden (20 bis 300, ohne Angabe 60) und nur,
solange ein Feld frei ist; 404, 401 und 403 heißen 10 Minuten keine Calls, eine fehlerhafte Zahl in der Antwort heißt keine Calls bis zur
nächsten Abfrage. Ein Call bei freiem Feld und frischer Tafel wird sofort angeboten (`offer.via` ist `call`), außer er könnte das falsche Spiel sein
(#402, [CONNECTING.de.md](CONNECTING.de.md#7-hockey-online)); ein Call mit einem `seenAt` älter als 10 Minuten zählt nicht. Fehler antworten `{"detail": {"code", "message"}}`.

| Methode | Pfad | Rolle | Hinweise |
|---|---|---|---|
| GET | `/api/ho/offer` | operator (ein Token darf lesen) | der Status |
| POST | `/api/ho/offer/check` | Operator-Login (403 für einen API-Token), gleiche Origin | `{trigger: "eisplan" \| "mode" \| "pregame" \| "search", reference_ms?}`: das Spiel abgleichen und bei einem starken Treffer anbieten (`search` listet nur); `reference_ms` ist Anpfiff oder Beginn aus dem Eisplan. Antwortet mit dem Status. Nichts passiert und nichts wird gesendet, solange nicht angemeldet, in einem Test- oder Übungsspiel, in einem Disco-Modus, bei bestehender Verbindung oder 10 Minuten nach `offers-off` von hockey-online |
| POST | `/api/ho/offer/pick` | Operator-Login (403 für einen API-Token), gleiche Origin | `{uuid, field?}` eines Kandidaten des Status; bei mehr als einem Feld ist `field` (`A`, `B`, `C`) nötig (409 `field_needed`, 409 `field_off` für ein nicht eingestelltes Feld); 409 `not_candidate`, 409 `busy` |
| POST | `/api/ho/offer/another` | Operator-Login (403 für einen API-Token), gleiche Origin | "Anderes Spiel": nimmt das offene Angebot zurück (das Spiel wird nicht von selbst wieder angeboten) und listet die Kandidaten |
| POST | `/api/ho/offer/dismiss` | Operator-Login (403 für einen API-Token), gleiche Origin | `{field?}`. "Nicht anbieten" / "Abbrechen": nimmt das offene Angebot zurück (nicht von selbst wieder angeboten) oder schließt die Spiele des Dialogs (weder wieder gelistet noch von selbst angeboten); mit `field` nur Angebot oder Ablehnung dieses Feldes |
| POST | `/api/ho/offer/again` | Operator-Login (403 für einen API-Token), gleiche Origin | `{field?}`. "Erneut anbieten": bietet das vom Punktrichter abgelehnte Spiel neu an; 409 `not_candidate`, 409 `busy` |
| POST | `/api/ho/offer/connect` | Operator-Login (403 für einen API-Token), gleiche Origin | "Mit Hockey Online verbinden" (Modus-Menü, #322): liest den Spielplan neu (höchstens alle 30 s) und bietet das Spiel des Spielorts an oder listet die Spiele (ein abgebrochenes oder abgelehntes nur in der Liste); berührt die Uhr nie. Antwortet mit dem Status. `pick` lehnt ein auf einem anderen Feld verbundenes Spiel ab: 409 `other_field` |

Ein Reset oder ein neues Spiel nimmt das Angebot zurück und beendet eine Verbindung, die ein Angebot gemacht hat, solange deren Spielbericht noch nicht abgeschlossen ist (keine Route nötig; danach bleibt sie, #399).
Jeder Auslöser wird in jeder Phase gesendet: Ein `check`, dessen Spiel nicht das angebotene oder verbundene ist (Eisplan-Übernahme,
Start-Tipp oder Modus-Kachel; der Abgleich, sonst die Teams auf der Tafel), nimmt dieses Angebot zuerst zurück oder beendet diese
Verbindung, und die Lese-Verbindung, die die Angebote für dieses Spiel gemacht haben, endet mit (eine von Hand gemachte bleibt);
wartet das Ende auf das Relay, läuft der Auslöser, sobald es durch ist. Ein Koppeln per Code (`/api/ho/relay/pair`) nimmt das
offene Angebot zurück; eine abgeholte, aber nicht übernommene Verbindung (schon gekoppelt, ein fehlgeschlagenes Schreiben) wird am
Relay beendet. Die Verbindung aus einem Angebot, ihre Lese-Verbindung und die Spiele,
die nicht von selbst wieder angeboten werden, stehen im Konfigurationsabschnitt `ho_offer` (höchstens 32 Spiele, zwei Tage; ein
Backup-Geheimnis wie `ho_relay`).

### hockeydata-Schlüssel (stadionuhr/api_hdkey.py)

Der API-Schlüssel der Teamsuche. Vorrang: der unter Admin > System gesetzte Schlüssel, sonst die Umgebungsvariable
`STADIONUHR_HD_KEY`, sonst der im Code eingebaute Schlüssel. Nur schreibbar: keine Route gibt ihn zurück, und keine Ablehnung zitiert den Body.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/hd/key` | admin | `{source: "admin" \| "env" \| "builtin" \| null, last4, rejected}`; `last4` nur bei einem Schlüssel mit 12 oder mehr Zeichen |
| POST | `/api/hd/key` | admin session (403 für einen Token), gleiche Origin | JSON, höchstens 1 KB: `{"key": "<8 bis 128 druckbare ASCII-Zeichen, keine Leerzeichen>"}` setzt oder ersetzt, `""` oder `null` entfernt (nur Leerraum ist `bad_key`); 422 `bad_body` / `bad_key`; 500 `write_failed` (config.json nicht beschreibbar) |
| POST | `/api/hd/key/test` | admin session, gleiche Origin | eine Standings-Anfrage mit dem aktuellen Schlüssel, höchstens alle 10 s: `{ok, code: ok \| rejected \| no_key \| busy \| unreachable \| too_soon, source}` |

### Signage-Bildschirme (stadionuhr/api_signage.py)

Koppeln mit den Hockey-Signage-Bildschirmen und der Status je Bildschirm ([SIGNAGE.de.md](SIGNAGE.de.md)). Keine Route gibt ein
Token zurück, und keine Ablehnung zitiert den Body (er enthält den Einmal-Code).

| Methode | Pfad | Rolle | Hinweise |
|---|---|---|---|
| GET | `/api/signage` | Admin | `{screens: [{id, name, host, url, token_id, paired_at, state: new \| ok \| error, code, mode, action: set \| clear, at}], mode, release, modes}`; `code` ist einer von `rejected`, `unmapped`, `unreachable`, `not_local`, `rate_limited`, `failed` |
| POST | `/api/signage/screens` | Admin-Sitzung (403 für ein Token), gleiche Origin | JSON, höchstens 1 KB: `{"address", "code", "name"}` koppelt einen Bildschirm (ein Aufruf beim Bildschirm, 2 s) und antwortet mit dessen Eintrag; 422 `bad_body` / `bad_address` / `bad_code` / `bad_name`; 409 `duplicate` / `too_many` / `screen_full`; 429 `rate_limited`; 502 `unreachable` / `not_local` / `failed`; 500 `write_failed` |
| DELETE | `/api/signage/screens/{id}` | Admin-Sitzung, gleiche Origin | entfernt den Bildschirm und sein Token von diesem Gerät; ruft zuerst den Bildschirm auf (`DELETE /lan/v1/mode`, ohne Gewähr, 2 s), wenn diese Uhr ihn umgeschaltet hatte; 404 `not_found` |
| POST | `/api/signage/send` | Admin-Sitzung, gleiche Origin | `{}` oder `{"id"}`: den aktuellen Modus jetzt senden (im Hintergrund); 404 `not_found` |

### Herunterfahren (Issue #72, stadionuhr/api_system.py)

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/system/shutdown` | operator | `{allowed, state, game_on_board, clock_running}`; `allowed` ist nur für das Panel selbst (vertrauenswürdiger Host) oder eine PIN-entsperrte Admin-Sitzung wahr; `state`: `idle`, `saving`, `powering_off`, `failed` |
| POST | `/api/system/shutdown` | das Panel selbst oder eine Admin-Sitzung; nie ein Trainer, eine gekoppelte Fernbedienung ohne PIN, ein API-Token (403 `not_allowed`), gleiche Origin | `{"confirm": true, "force"?: true}` (400 `not_confirmed` ohne `confirm`). Autosave, `sync`, Log-Sync (`stadionuhr-logsync.service`, Fehler werden ignoriert), dann `systemctl poweroff` 3 s später. 409 `clock_running` / `game_on_board`, außer `force` ist true; 409 `update_running` (wird nie übergangen); 202 `{started, state, action}`. Ein zweiter Aufruf, während es läuft, antwortet wieder 202, mit der `action`, die wirklich läuft |
| POST | `/api/system/restart` | wie das Herunterfahren | gleicher Body, gleiche Prüfungen, Ablehnungen und Sicherung, dann `systemctl reboot` (Issue #163). Eine eigene Route: Ein Server ohne sie antwortet 404 und schaltet nie stattdessen aus |

`GET /api/state` trägt `shutdown`: `null`, `"saving"` oder `"powering_off"` (jedes Panel zeigt den schwarzen Bildschirm "Wird heruntergefahren" oder "Wird neu gestartet",
der Bildschirmschoner weicht und das Display wird eingeschaltet), `"failed"` nach einem Ausschalten oder Neustart, der nicht funktioniert hat (die Panels lassen den Bildschirm fallen und sagen es).
`shutdown_action` sagt, was davon es ist: `"poweroff"`, `"restart"` oder `null`, wenn es keines gab.
`POST /api/system/update/install` antwortet 409 `shutting_down`, solange ein Herunterfahren oder Neustart läuft.

### Testmodus (Issue #223, stadionuhr/testmode.py, stadionuhr/api_testmode.py)

Fehlersuche vor Ort ohne Messadapter: Solange der Testmodus an ist, sendet das Gerät nichts von selbst (Ruheuhr, Uhr-,
Stand- und Strafen-Telegramme, automatische, Wechsel- und Drittelende-Hupen, gehaltene Hupe, Gott-Modus-Rhythmen,
Leitungstest, Roh-, Stand- und gespeicherte Befehle, Effekte). Die einzigen Schreibvorgänge auf der seriellen Leitung sind
die ausdrücklichen Sendungen unten. Der Zustand steht in `config.json` (Schlüssel `test_mode`: `active`, `line`, `baud`,
`parity`, `since`), ein Neustart im Testmodus bleibt also still bis zu einer Testsendung. Er ist Zustand dieses Geräts,
keine Konfiguration: eine Sicherung lässt ihn weg, und eine Wiederherstellung behält den Wert des Geräts (siehe "Sicherung
und Wiederherstellung"). Ablehnungen sind `{"detail": {"code", "message"}}`.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/test` | admin | `{active, since, line, baud, parity, bauds, parities, lines, repeating, log}`: `line` `"XP"` oder `"XD"`, `bauds` `[1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]`, `parities` `["N", "E", "O"]`, `lines` die eingerichteten Leitungen, `log` die letzten 50 Sendungen, neueste zuerst |
| POST | `/api/test/enter` | admin, gleiche Origin | `{}`: Testmodus an (Leitung XP, die eingestellte Baudrate und Parität), ein laufender Leitungstest, Rhythmus oder Effekt endet, jede Hupe endet (gehaltene Hupe, manuelle Hupe: ein langer Ton, der schon auf der Leitung ist, wird binnen 50 ms abgebrochen) und ein Schreibvorgang, der schon läuft, wird fertig (höchstens 2 s): sobald die Antwort da ist, erreicht kein Byte mehr eine Leitung. 409 `clock_running`, solange die Spieluhr läuft. Antwortet mit dem Zustand |
| POST | `/api/test/leave` | admin, gleiche Origin | `{"confirm": true}` (400 `confirm` ohne): eine Wiederholung endet, jede Leitung bekommt ihre eingestellte Baudrate und Parität zurück (die Werte beim Start des Testmodus), TX an, die Tafel bekommt den aktuellen Stand wieder. Antwortet mit dem Zustand. 409 `restore_failed` (`"Leitungseinstellungen konnten nicht zurückgesetzt werden. Testmodus bleibt an."`), wenn ein Port seine Einstellungen ablehnt: der Testmodus bleibt an, nichts wird von selbst gesendet; erneut verlassen |
| POST | `/api/test/settings` | admin, gleiche Origin | `{"line"?, "baud"?, "parity"?}`: Baudrate und Parität gelten nur für die gewählte Leitung (die andere behält ihre eingestellten Werte). Eine Wiederholung endet. 409 `test_mode_off`; 400 `bad_line` / `no_line` / `bad_baud` / `bad_parity` |
| POST | `/api/test/send` | admin, gleiche Origin | `{"kind", ...}`, geschrieben auf die gewählte Leitung mit ihrer Test-Baudrate und -Parität; antwortet `{entry, state}`. Arten: `pattern` (das Leitungstest-Telegramm dieser Leitung: XP `62 3f 31 32 3f 31 30 31 3f 3f 20 03`, XD das Paar `67 ...` + `68 ...`; `"repeat": true` wiederholt es alle 2 s bis `/api/test/stop`, eine andere Sendung, eine Änderung der Einstellungen, das Verlassen oder 5 Minuten), `digits` `{"time": "MM:SS"}` (ein Zeit-Telegramm mit diesen vier Ziffern), `segments` (jede Ziffer 8 und jede Lampe: XP Zeit und Stand, XD beide Strafenzeilen), `blank` (alles aus: XP das T1-Löschpaar, XD beide Strafen-Telegramme leer), `score` `{"home": 0..99, "away": 0..99}` (Drittelziffer dunkel), `penalty` (das Strafenpaar des Leitungstests), `hex` `{"hex": "..."}` (1 bis 64 Bytes), `horn` `{"confirm": true}` (ein kurzer `f`-Strom von 0,5 s, dann nichts; 400 `confirm` ohne). 409 `test_mode_off`; 400 `bad_kind` / `bad_time` / `bad_score` / `bad_hex` / `bad_repeat`. Ein serieller Fehler ist ein Eintrag mit `ok` false und HTTP 200 |
| POST | `/api/test/stop` | admin, gleiche Origin | beendet eine Wiederholung, sendet nichts. Antwortet mit dem Zustand |

`board` `{"kind": "board", "time": [4], "score": [Heim10, Heim1, Gast10, Gast1, Periode], "pen": {"home": [[a, b], [c, d]], "guest": [[a, b], [c, d]]}, "lamps": {"home": [bool, bool], "guest": [bool, bool]}, "experimental": true|false}`
(Tafel-Editor, Issue #235) sendet die ganze Tafel mit einer Anfrage: Zeit- und Standtelegramm auf XP, Heim- und
Gast-Strafzeittelegramm auf XD (ist XD nicht eingerichtet, entfallen sie und der Protokolleintrag sagt es). Vier Telegramme,
ein Protokolleintrag je Leitung (XP, XD) mit dem Hex ihrer Telegramme. Jede Stelle ist `0..9`, `null` (leer, die
gemessenen Kodierer `encode_time_digits`, `encode_score_digits`, `encode_penalty_digits`) oder, nur mit
`"experimental": true`, ein einzelnes Zeichen (ein **Versuch**): jedes sichtbare ASCII `0x20..0x7E` außer den Kopfbytes
`a b e f g h`, unverändert in die Bytestelle dieser Ziffer gesetzt (Zeit `[1..4]`, Stand Heim `[2][3]`, Gast `[5][6]`, Periode
`[7]`, Strafzeilen `[5][6]` und `[9][10]`). `":" ";" "<" "=" ">"` sind die rohen Nibbles 0xA..0xE aus `nibble_sweep`. Nie ein
Steuerbyte: 0x03 oder jedes andere Byte unter 0x20 oder über 0x7E ist 400 `bad_char`, ein Versuchszeichen ohne
`"experimental": true` ist 400 `experimental`, eine falsche Form (Längen, Zahl außerhalb 0..9, Lampe kein Boolean) ist 400
`bad_board`; es wird dann nichts geschrieben.
Bei `board` gehen die Telegramme der Leitung, die nicht die gewählte Testleitung ist, mit der eingestellten Baudrate und Parität dieser Leitung hinaus (die Test-Werte gelten nur für die gewählte Leitung). Das Protokoll bekommt je Leitung einen Eintrag mit eigener Leitung, Baudrate und Parität; schlägt ein Schreiben fehl, sind die nicht geschriebenen Telegramme im `hex` des Eintrags mit `(nicht gesendet)` markiert, und eine nicht erreichte Leitung bekommt einen Fehler-Eintrag. Die Antwort trägt `entry` (den letzten) und `entries` (alle).

Ein Log-Eintrag ist `{t, kind, line, baud, parity, hex, decoded, ok, error}` (`t` ISO-Zeit in UTC; eine Sendung aus mehreren
Telegrammen verbindet `hex` und `decoded` mit ` | `; ein Hupen-Strom steht als `66 03 (xN)`). Eine Wiederholung schreibt
nur einen Eintrag, wenn sie fehlschlägt (und endet dann).

Solange der Testmodus an ist, trägt `GET /api/state` (und der WebSocket-Zustand) `test_mode: {"active": true}`, und die
normalen Senderouten antworten 409 `{"code": "test_mode", "message": "Testmodus aktiv: senden nur auf der Testseite"}`:
`/api/horn`, `/api/horn/hold` (ein Drücken; Loslassen geht weiter), `/api/send/raw`, `/api/send/score`, `/api/board/clear`, `/api/board/time` (#258: die Uhrzeit auf der geleerten Tafel, nur ohne laufendes Spiel, sonst 409 `game_on`, `idle_clock_off` oder `clock_not_synced`),
`/api/effects/play`, `/api/commands/{id}/send`, `/api/god/rhythm/play`, `/api/system/line-test/start`. Ein Drücken der
gehaltenen Hupe über den WebSocket endet mit `{"type": "horn_hold_ended", "reason": "test_mode"}`. Spielaktionen (Uhr, Tore,
Fernbedienung) ändern das Spiel weiter; die Tafel bekommt sie erst nach dem Verlassen.

### Gespeichertes Spiel (Startseite "Spiel fortsetzen")

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/game/saved` | operator | die Autosave-Zusammenfassung: `home`, `guest` (Tore), `home_name`, `home_short`, `guest_name`, `guest_short` (im Save gespeichert; ein älterer Save fällt auf die aktuellen Namen zurück), `period`, `periods`, `phase`, `clock`, `preset`, `preset_label`, `saved_at` (Epoch-s der letzten Aktivität), `id` (nennt diesen Save, für DELETE und restore), `on_board` (ein Spiel ist auf dem Board), `confirm` (wonach "Spiel beginnen" fragen wird, sonst `null`, #442), `replaced: true`, wenn es das Spiel ist, das zuletzt von einem anderen ersetzt wurde (`game.replaced.json`, angeboten, solange danach kein unterbrochenes Spiel gespeichert ist); `null`, wenn nichts angeboten wird, auch wenn das gespeicherte Spiel zu Ende ist (welches Spiel angeboten wird: [SPEC.md](SPEC.md) 4.6). 404, und der Save wird nach `game.discarded.json` verschoben, wenn seine letzte Aktivität mehr als 4 h zurückliegt (`SAVED_MAX_AGE_S`), nur wenn alles davon zutrifft: die Uhr ist jetzt synchronisiert, die gespeicherte Zeit liegt nicht in der Zukunft (ein Save, der ohne synchronisierte Uhr geschrieben wurde, `saved_synced` nicht true, bekommt beim ersten Blick mit einer solchen `aged_from` und altert von dort), und kein Spiel ist auf dem Board (ein pausiertes Spiel ist in Benutzung) |
| DELETE | `/api/game/saved` | operator oder API-Token, gleiche Origin (kein Trainer) | "Verwerfen": verschiebt den Autosave nach `game.discarded.json` (eine Datei, eine ältere wird überschrieben; keine Oberfläche, um ihn zurückzuholen). Body `{id, live}` (#233): was die Rückfrage zeigte, `id` aus GET und `live` = dessen `on_board`; ohne Body = `live: false`, ohne id. `live: false` und kein Spiel auf dem Board: die Datei geht, die Tafel bekommt ihre Ruhe-Telegramme neu (nur die Uhrzeit). Kein Board-Reset: keine neue Journal-Epoche, ein Testspiel und seine Verknüpfung bleiben; ein begonnenes, nicht gestartetes frisches Spiel geht zurück ins Pregame wie mit `POST /api/pregame/back`, das Pregame selbst (Modus, Countdown, Angebote) bleibt unberührt -> `{discarded, cleared: false}`. `live: true` und das Spiel auf dem Board ist das gespeicherte, seit diesem Autosave unverändert (Entscheidung des Eigentümers 2026-12-08): entfernt wie mit `POST /api/game/abort` (ein laufendes Spiel wird zuerst abgebrochen, Journal und hockey-online bekommen sein Ende; dann das Leeren von "Neues Spiel", "Tafel nicht ansteuern" bleibt, ein laufender Leitungstest endet zuerst) -> `{discarded, cleared: true, warnings?}` (`warnings` wie beim Abbruch). 409 `{code: "changed", reason, message}` und nichts ändert sich, wenn ein Spiel auf dem Board ist und `live` false ist (`live`), `live` true ist und kein Spiel auf dem Board ist (`gone`), die `id` nicht das gespeicherte Spiel nennt oder es weg ist (`saved`), oder das Spiel auf dem Board nicht das gespeicherte ist oder sich seit seinem Autosave geändert hat (`unsaved`); `message` ist deutsch für API-Clients, das Panel zeigt je `reason` seinen eigenen Text. Geprüft unter dem Board-Lock im selben Halten wie die Änderung; Abbruch, Verwerfen und `POST /api/game/restore` laufen nacheinander. 404 ohne Save und ohne id |
| POST | `/api/game/restore` | operator | lädt den Autosave (404 ohne einen, oder wenn er als veraltet verworfen wurde, siehe oben). Body `{id?, confirm?}` (#442): 409 `changed`, wenn `id` nicht das jetzt angebotene Spiel ist, 409 `game_begun`, solange ein anderes Spiel auf der Tafel ist; eine noch laufende Übung endet, und das Spiel läuft wieder auf einem echten Journal (#229). Die Teams des Saves kommen mit zurück (Namen, Kurznamen, Farben, Wappen; ein verknüpftes HockeyOnline-Spiel, das andere setzt, geht vor); die Team-Bibliothek bleibt unberührt. `/api/history` zeigt danach das fortgesetzte Spiel, auch seine Zeilen von vor dem Fortsetzen, und keine Zeile eines Spiels dazwischen; `journal.game` im Zustand nennt es (#445) |

### Celtics Cup 2026 (Issue #394, stadionuhr/cup.py, stadionuhr/api_cup.py)

Die vier Turniere des Celtics Cup 2026 (U13, U20 am 28.12., U11, U15 am 29.12.) mit allem vorbereitet: Spielplan, Teams mit Wappen
und der Modus jedes Spiels kommen mit der App (`stadionuhr/data/celticscup2026.json`, Wappen in `stadionuhr/web/panel/cup/`, beides
mit `scripts/cup_snapshot.py` aus dem Turnierdokument von hockey-online gemacht, nur lesend, ohne Netz), alles geht also ohne
Internet. Online aktualisieren die Cup-Seiten des Panels Plan und Ergebnisse aus den zwei öffentlichen Dateien
`https://live.hockeyonline.club/v1/production/esvt/celticscup2026.doc.json` und `.json` (nur https, ein fester Host, keine
Weiterleitungen, Größenlimits, vollständig geprüft, bevor etwas ersetzt wird; eine fehlgeschlagene oder seltsame Antwort behält die
letzten guten Daten; insgesamt höchstens einmal pro Minute und nur, solange eine Cup-Seite offen ist, am 28. und 29.12. auch eine
Ansicht des Eisplans). Spielernamen in den Antworten
werden nie gelesen oder behalten. Einstellungen und das zuletzt geladene Spiel stehen in `cup.json`, die letzte gute öffentliche
Kopie in `cup-feed.json` (beide im Datenordner); nichts davon steht in `config.json`; `game.json` nennt
nur den Slot eines Cup-Spiels (`cup_slot`). Regeln und Modi:
docs/SPEC.md 4.12; die Seiten: docs/DESIGN-PANEL.md 3.1b.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/cup` | operator | `{name, today, hidden, show, on_board, feed: {checked_at, failed}, divisions}`: `show` ist false, wenn die Kachel ausgeschaltet ist oder ab 2026-12-31; `on_board` ist der Slot, dessen Spiel auf der Uhr ist (hier geladen, seitdem kein neues Spiel, und die Tafel trägt es wirklich in seinem Modus: kein beendetes Spiel nach einem Neustart). `divisions` sind `u13`, `u20`, `u11`, `u15` in dieser Reihenfolge, je `{id, name, date, today, clock, clock_fixed, games, next, teams, slots}`: `clock` ist `"stop"` oder `"running"` (U11: immer `"running"`, `clock_fixed` true), `next` der nächste Slot (oder null; ein geladener Slot, dessen Uhr nie lief, bleibt der nächste, wenn ein anderer Modus an seine Stelle trat), `teams` `[{id, name, short, logo}]`, `slots` der Reihe nach `[{id, date, start, end, preset, minutes, fields, games}]` mit `games` `[{id, no, rink, stage, label, status, score, shootout, home, away}]`; `stage` ist `group`, `placement`, `semifinal` oder `final`, `status` `scheduled`, `live` oder `final`, `home` / `away` `{team, source}` (`team` null, bis das Team feststeht, dann ist `source` der Text `{de, en}`, zum Beispiel "1. der Tabelle"). `days` (#549 AC3, AC4) sind die Tage des Cups in Reihenfolge, `[{date, today, divisions, breaks}]`: `divisions` die Klassen des Tages, `breaks` `[{id, division?, date, start, end, label}]` in Reihenfolge (Eisbereitung, Siegerehrung, Kabinenwechsel, Skills; `label` `{de, en}`; `division` nur, wenn sie zu einer Klasse gehört), aus den Einträgen `kind: "break"` der öffentlichen Kopie und der mitgelieferten. Ein U11-Spiel, das die Uhr gezählt hat (der Speicher der U11, `cup-results.json`, #476 und #550), trägt `counted` `{home, away, source?}` (`source` `panel` oder `ho`, wenn der Speicher sagt, wer gezählt hat); das Panel zeigt es, solange `score` null ist. Berührt nie das Netz |
| POST | `/api/cup/refresh` | operator, gleiche Origin | `{}`: liest die zwei öffentlichen Dateien (insgesamt höchstens einmal pro Minute) und antwortet wie das GET; `feed.failed` nennt den Grund, wenn das Lesen nichts Brauchbares ergab, `feed.checked_at` die Zeit (Epoch s) des letzten guten |
| POST | `/api/cup/load` | operator, gleiche Origin | `{slot, home?, away?, confirm?}`: lädt einen Slot über den normalen Weg von "Neues Spiel" (eine hockey-online-Verbindung bleibt oder endet genau wie dort; Verbindungen und die Zahl der Felder bleiben unberührt), danach Modus und beide Teams; antwortet mit dem Zustand. `home` / `away` sind Team-IDs der Klasse für einen Slot mit einem Spiel und gelten vor dem automatischen Eintrag (nicht bei der U11). Ablehnungen ändern nichts. Zuerst die eigenen: 409 `test_running` (erst das Testspiel oder die Übung beenden), 409 `confirm_needed` `{game: {home, guest, start}, confirm}` (ein Spiel wartet mit seiner Aufwärmzeit, geplant oder laufend, auch solange es nach einem Neustart ohne Uhrzeit nur in seiner Datei steht; `start` in Epoch-ms, null bei einem Countdown von Hand; nach der Frage `confirm` zurückschicken, eine inzwischen andere Aufwärmzeit fragt neu), 409 `confirm_needed` `{shootout: true, game: {home, guest, score: [h, g]}, confirm}` (ein unentschiedenes K.-o.-Spiel von U13, U20 oder U15, das ohne sein Penaltyschießen endete, auch nach "Spiel beenden" und aus seiner Speicherung nach einem Neustart; ein Gruppenspiel fragt nicht; `shootout_open` oben), 409 `teams_open` (eine Seite steht noch nicht fest: `home` und `away` mitschicken), 404 `unknown_slot`, 422 `bad_team` (zwei verschiedene Teams dieser Klasse). Danach die Frage jeder Route: 409 `game_begun`, 409 `stored_game` (oben; mehrere Namen mit Komma) |
| POST | `/api/cup/clock` | operator, gleiche Origin | `{division, clock: "stop" \| "running"}`: wie die nächsten Spiele von U13, U20 oder U15 gezählt werden (Standard `running`); das Spiel auf der Uhr behält seinen Modus. 422 `fixed_clock` für die U11 |
| POST | `/api/cup/settings` | admin, gleiche Origin | `{hidden}`: die Kachel auf der Startseite |
| POST | `/api/cup/call` | operator, gleiche Origin | `{id, answer: "declined"}`: "Nein" zu einem Aufruf der Turnierkonsole (AC21): er wird nicht wieder gefragt, die Konsole erfährt es; sonst ändert sich nichts. Antwortet mit dem Zustand; 404 `unknown_call`. "Laden" ist `POST /api/cup/load` mit dem `slot` des Aufrufs |
| POST | `/api/cup/connect` | operator, gleiche Origin | `{slot}`: "Mit Spielbericht verbinden" (#549 AC2): das Spiel, das angeboten wird, sobald es auf der Uhr ist (siehe unten); `slot: null` hebt die Wahl auf und zieht ihr Angebot zurück. Antwortet mit dem Zustand; 404 `unknown_slot`, 422 `time_only` (U11) |
| POST | `/api/cup/reset` | operator, gleiche Origin | `{slot}`: setzt ein gespieltes Spiel zurück (#549 AC7): seine gespeicherten Spiele (das Archiv; sein gespeichertes Spiel geht wie bei "Verwerfen", `GET /api/game/saved` bietet es nicht mehr an), seine gezählten U11-Ergebnisse, die Marke seines unterschriebenen Spielberichts und eine Wahl für ihn (`connect`) werden entfernt, es ist wieder spielbar und verbindbar (angeboten wird erst, wenn es wieder gewählt ist). War es das zuletzt geladene Spiel, wird `next` aus dem Plan bestimmt, als wäre es nie geladen worden; das Zurücksetzen eines früheren Spiels lässt `next`, wie es ist. Antwortet `{cup, archive}` wie die beiden GETs; 404 `unknown_slot`, 409 `on_board` (das Spiel ist auf der Uhr: erst ein anderes laden), 409 `busy` (U11-Ergebnisse gehen noch hinaus) |
| POST | `/api/cup/reset-all` | operator, gleiche Origin | `{pin}`: "Testlauf zurücksetzen" (#549 AC7): dasselbe für alle Spiele des Cups samt dem ganzen Archiv und jeder Wahl; braucht die Admin-PIN (403 falsch, 429 nach zu vielen Versuchen). 409 `on_board`, solange ein Cup-Spiel auf der Uhr ist |
| POST | `/api/cup/fields/{field}/score` | operator, gleiche Origin | `{side: "home" \| "away", delta: 1 \| -1, request_id, game?}` (#550): ein Tor mehr oder weniger für eine Seite des Spiels auf Feld `field` (`"1"` bis `"3"`, `rink` des Plans) des U11-Slots auf der Uhr, gespeichert mit den Ergebnissen der U11 auf der Karte (`cup-results.json`, neben den Spielen von #476). `request_id` (8 bis 64 Zeichen aus `A-Za-z0-9_-`, für jeden Schritt neu) zählt einmal: dieselbe ID noch einmal antwortet wie jetzt und zählt nichts, auch nach einem Neustart (die letzten 256 IDs bleiben); dieselbe ID für einen anderen Schritt ist 409 `request_reused`. `game` muss, wenn angegeben, das Spiel sein, das jetzt auf dem Feld ist (409 `other_game`: ein Schritt für den Slot davor landet nie im nächsten). 404 `unknown_field` (kein Spiel auf dem Feld im Slot), 409 `no_slot` (kein U11-Slot auf der Uhr), `busy` (das Ergebnis ist unterwegs), `has_result` (ein Ergebnis von anderer Seite ist gespeichert). Antwort `{field, game, home, away, phase}`. Nichts davon kommt auf die Tafel. Die Spielseite eines U11-Slots ruft sie auf, für den Fall, dass die Live-Stände aus, veraltet oder nicht erreichbar sind; `app.state.cup_field_step` ist derselbe Schritt ohne HTTP. Maßgeblich ist der Stand der Schreiber-Handys bei hockey-online (Regel des Eigentümers vom 26.12.2026, tk-relay-protocol 9.15 `GET /api/tk/v1/devices/self/cup-live`): ein absoluter Stand pro Cup-Spiel mit der rev von hockey-online, ohne Route in denselben Speicher (`app.state.cup_score_state`, stadionuhr/api_cup_results.py); eine neuere rev ersetzt den Stand des Panels, eine ältere wird übergangen. Das Abfragen ist stadionuhr/horelay/cup_live.py (#554): eine angemeldete Uhr mit eingeschalteter Cup-Kachel fragt, solange ein U11-Slot auf der Uhr ist oder die Zeit im Fenster eines U11-Tages liegt (30 min vor seinem ersten bis 60 min nach seinem letzten Spiel), so oft, wie `pollS` von hockey-online sagt; rev 0, `on` false, ein 404 oder 405, keine Antwort und ein nicht mehr gelistetes Spiel lassen den Stand stehen, und ein Stand von Hand gilt bis zu einer höheren rev. Die Zeilen von `state()["cup"]["results"]` tragen `source`: `ho` oder `panel`; mit einem U11-Slot auf der Uhr ist `state()["cup_live"]` `{phase}`: `waiting`, `live`, `off`, `offline`, `revoked` oder `not_enrolled` |
| POST | `/api/cup/results/score` | operator, gleiche Origin | `{game, side, delta: 1 \| -1, shootout?, request_id?}`: derselbe Schritt über die Spiel-ID, für die Ergebnisseite der U11 (#476); `request_id` wie oben (#550) |
| GET | `/api/cup/archive` | operator | `{games, error}`: die auf dieser Uhr gespielten Spiele des Cups (AC22), älteste zuerst, ohne ihre Einträge: `[{key, slot, division, division_name, stage, label, nos, games, time_only, teams, status, score, shootout, started_at, ended_at, saved_at}]`. `key` ist `<slot>-<Spielnummer>` (`u13-g1-7`); `status` `open` (auf der Uhr), `finished`, `aborted` ("Spiel abbrechen"), `interrupted` (vor seinem Ende verlassen: das nächste Spiel, "Neues Spiel", ein Neustart), `discarded` ("Verwerfen" des gespeicherten Spiels); `teams` `{home, guest}` je `{name, short}`; `score` `{home, guest}`; `shootout` `{home: [bool], guest: [bool], winner}` oder null. `error`: `write`, `full` oder `truncated`, solange das letzte Schreiben fehlschlug, sonst null |
| GET | `/api/cup/archive/{key}` | operator | ein Spiel mit `by_period` `[{period, home, guest}]`, `periods_exact`, `period_s`, `times_ok`, `skipped` (Journal-Zeilen, die es nicht lesen konnte), seinen Journal-Einträgen `entries` (ohne Spielernamen) und `rows`: Tore, Strafen, Auszeiten, Torwartwechsel und Drittelmarken der Reihe nach, Korrekturen angewendet (`{period, clock, tod, kind, type, team, number, assists, minutes, penalty, score, reason}`). 404 `unknown_game` |
| GET | `/api/cup/archive/{key}.json`, `/api/cup/archive/{key}.csv` | operator | das Spiel als Download (das Panel hat seit #549 AC6 keine Download-Taste: die Route bleibt); die CSV hat eine Zeile je Eintrag (`;`, UTF-8 mit BOM) und eine letzte Zeile mit dem Ergebnis |
| GET | `/api/cup/archive/all.json`, `/api/cup/archive/all.csv` | operator | alle Spiele des Turniers als ein Download |
| DELETE | `/api/cup/archive/{key}` | admin, gleiche Origin | entfernt ein Spiel (die Admin-Karte fragt vorher); antwortet wie die Liste. Sonst löscht nichts je ein Spiel |

Solange das Spiel auf der Uhr aus dem Cup geladen wurde, ist `state()["cup"]` `{slot, next, division, division_name, tournament, stage, label, games, nos, penalty_stop, effective_end, shootout, epoch}`; ohne ein solches Spiel fehlt der Schlüssel, und er endet mit dem nächsten neuen Spiel; `POST /api/game/restore` dieses gespeicherten Spiels bringt ihn zurück, auch aus einer Übung. `tournament` ist der Slug des Turniers in hockey-online (`celticscup2026`) und `games` seine Spiele, `[{id, no, rink, home, away}]` wie in `GET /api/cup`: `id` (`u13-g1`) ändert sich nie und nennt zusammen mit Klasse und Slug das Spiel. `slot` ist die ID des ersten Spiels des Slots, `next` der Slot danach (oder null): "Nächstes Spiel" schickt diese ID, eine wiederholte Anfrage überspringt also nie ein Spiel. `nos` sind die Nummern seiner Spiele in der Klasse; `penalty_stop` ist bei U13, U20 und U15 wahr (der Zeitnehmer hält die Uhr bei einer Strafe an: der Strafendialog sagt es). `effective_end` ist im Finale von U13, U20 und U15 mit durchlaufender Zeit wahr (das Panel erinnert bei 2:00 Restzeit, es hält die Uhr nie an); `shootout` ist `"panel"` für ein K.-o.-Spiel von U13, U20, U15 (ein Unentschieden wird auf der Penaltyseite entschieden), `"sheet"` für die U11 (am Spielbericht), sonst null. Die Modi sind `CUP_1X20_STOP` und `CUP_1X20_RUN`, für die U20 `CUP_U20_1X20_STOP` und `CUP_U20_1X20_RUN` (1 x 20 Min, keine Auszeiten, keine Verlängerung, keine Wechselhupe; sie stehen nicht in `GET /api/presets`) und die vorhandenen `U11_TURNIER_GRUPPE` und `U11_TURNIER_PLATZ`.

**Der Spielbericht wird von Hand verbunden (U13, U15, U20; AC15 bis AC18, #549 AC1 und AC2, stadionuhr/horelay/cup_offer.py, hockey-online Protokoll 9.12):** ein Cup-Spiel auf der Uhr wird nie von selbst angeboten. "Mit Spielbericht verbinden" (`POST /api/cup/connect` mit dem Slot) wählt das Spiel; dann bietet die Uhr es mit ihrem Gerätetoken an (`POST /api/tk/v1/offers` mit `cup: {club, slug, fixtureId}`), solange dieses Spiel auf der Uhr ist, fragt das Angebot alle 10 s ab und übernimmt die Verbindung, die der Spielbericht dieses Spiels gemacht hat: kein Code. Ein im Voraus gewähltes Spiel wird angeboten, sobald es geladen ist, nie vorher; die Wahl bleibt, bis ein anderes `connect` sie ersetzt oder `slot: null` sie zurückzieht (andere Spiele, "Neues Spiel" und ein Neustart dazwischen behalten sie), und angeboten wird nur, solange ihr Spiel auf der Uhr ist. Die U11 läuft nur mit der Zeit: sie ist nicht wählbar (422 `time_only`), nichts wird angeboten. Ein anderes geladenes Spiel, ein Zurücksetzen oder ein Modus zieht zuerst das Angebot zurück (in `ho-relay/cup-offer.json`, bis hockey-online es bestätigt hat, auch über einen Neustart) und beendet eine Verbindung eines früheren Spiels, sobald ihre Einträge draußen sind (höchstens 8 s); eine Verbindung des Spiels auf der Uhr wird nie beendet. Nach einem Neustart mit dem Spiel auf der Uhr wird zuerst das gespeicherte Angebot abgefragt. Ein auf dieser Uhr unterschriebener Spielbericht wird nicht wieder angeboten, außer die öffentliche Kopie zeigt das Spiel wieder geplant (ein verworfener Testlauf). Ein mit "Spiel abbrechen" beendetes Spiel gilt als nicht gespielt: es ist wieder das nächste. `state()["cup"]["link"]` ist `{fixture, phase, note, warn, wanted}` für U13, U15 und U20: `wanted` das gewählte Spiel (oder null); `phase` `idle` (für das Spiel auf der Uhr ist nichts gewählt), `connected`, `code` (eine Verbindung per Code belegt das Feld), `offered`, `connecting` oder `off`; `note` warum nicht (`not_enrolled`, `revoked`, `old_server` (ein hockey-online ohne Spielangebote: es geht per Code), `offers_off`, `quota`, `refused`, `final`, `stopped`, `budget`, `test`, `disco`, `fields`) oder `offline`; `warn` ist wahr, sobald die Uhr des Spiels ohne verbundenen Spielbericht lief. Die Uhr wartet nie darauf; der Code bleibt einen Tipp entfernt.

**Die Turnierkonsole ruft die Uhr (AC21, hockey-online Protokoll 9.13, #2084):** solange die Cup-Kachel nicht ausgeschaltet ist, liest die Uhr die Aufrufe der Turnierkonsole mit ihrem Gerätetoken (`GET /api/tk/v1/devices/self/cup-calls`, nach dem `pollS` der Antwort: 15 s vom 27. bis 29. Dezember, 300 s davor, sonst 3600 s; nach einem fehlgeschlagenen Lesen frühestens nach 60 s; 404 wie bei einem hockey-online ohne die Route heißt keine Aufrufe, einmal geloggt, nach 10 Minuten wieder; 401 hört auf). Die Liga-Route `/api/tk/v1/devices/self/calls` bleibt unverändert. Aufrufe erreichen nur eine Uhr, die mit dem Ort der Eisfläche angemeldet ist ("Türkheim - Sieben-Schwaben Stadion"). Solange ein Aufruf für ein Spiel dieses Cups wartet, ist `state()["cup_call"]` `{id, slot, division, division_name, nos, label, games, teams, pick, time_only}` (`teams` die Teams des Aufrufs mit den Namen des Plans, `pick` ihre IDs, wenn sie vom Plan abweichen, sie gehen mit dem Laden mit); das Panel fragt auf jeder Seite "HockeyOnline: U13, Spiel 3 laden?". "Laden" ist das normale `POST /api/cup/load` mit allen seinen Fragen; sobald das Spiel auf der Uhr ist, wird der Aufruf mit `loaded` beantwortet (auch wenn es von Hand geladen wurde), danach übernimmt die automatische Verbindung oben; ein U11-Slot lädt nur mit der Zeit. "Nein" antwortet `declined`; eine Antwort, die nicht durchgeht, wird bis zum Ablauf des Aufrufs wiederholt, und die Frage kommt nie wieder. Keine Antwort ändert nichts: die Frage verschwindet beim `expiresAt` des Aufrufs (gerechnet ab `serverNow` des Servers) oder 2 Minuten nachdem die Uhr sie zuletzt gelesen hat. Der Aufruf selbst ändert nie Anzeige, Uhr oder Hupe (stadionuhr/horelay/offer_client.py `cup_calls`, `answer_cup_call`; stadionuhr/horelay/cup_offer.py).

**Nur Zeit (U11):** Solange ein U11-Slot auf der Uhr ist, ist `state()["time_only"]` wahr (sonst fehlt der Schlüssel). Die Routen für Tore, Strafen und andere Spielereignisse antworten 409 `multi_field` wie bei mehreren gekoppelten Feldern; auf der Tafel stehen neutrale Namen. Nichts von dem Spiel erreicht einen Spielbericht, auch bei bestehender Verbindung, wie bei einer Übung (#441): kein Eintrag, kein Anker, keine Uhrdaten, kein Spielangebot; seine Einträge im Journal haben `"local": true`, der gespeicherte Stand `"time_only": "yes"`. Die Verbindung bleibt und geht mit dem nächsten Spiel weiter.

**Nach einem Neustart** ist das zuletzt geladene Spiel wieder auf der Uhr, an seinem Anfang, mit Modus, Teams und Farben wie beim Laden, auch wenn ein gespeichertes Spiel angeboten wird; nach diesem fragt der gemeinsame Schutz wie überall (`POST /api/pregame/begin`, ein Start der Uhr). Das endet, wenn der Bediener einen Modus wählt, ein anderes Spiel übernimmt oder ein anderes fortsetzt, und ab 2026-12-31.

**Eisplan:** Am 28. und 29.12.2026 enthalten die Einträge von `GET /api/eisplan` die Spiele des Cups, einen je Slot, anstelle der Einträge des Feeds dafür (docs/SPEC.md 4.12), auch ohne Feed. Ein solcher Eintrag hat `type` `"cup"`, `mode_kind` `"game"`, `mode`, `faceoff` null und `cup: {slot, division, division_name, nos, label, games}`. Geladen wird er mit `POST /api/cup/load` und seinem `cup.slot`; `POST /api/eisplan/adopt` antwortet dafür 409 `cup_game`.

**Gespielte Spiele (AC22):** Jedes auf dieser Uhr gespielte Spiel des Cups, U11-Slots eingeschlossen, wird in `<data>/cup-archive/<slot>-<nummer>.json` aufbewahrt: Turnier, Klasse, Nummern, Felder, Teams, Ergebnis und Ergebnis je Drittel, Penaltyschießen, seine Journal-Einträge (Tore und Strafen mit Spielzeit und Nummer wie eingegeben, Korrekturen, Auszeiten, Drittelmarken, die Läufe der Uhr), Beginn, Ende und Status. Das Journal behält nur seine letzten 60 Spiele; diese Datei entfernt die Uhr nie, nur `DELETE` oben. Ein eigener Thread schreibt sie einmal je Sekunde, solange das Journal des Spiels wächst (jeder Eintrag ist durch das Journal schon auf der Karte, ein Stromausfall verliert also nichts, was das Journal hat; beim Start wird ein offenes Spiel aus dem Journal neu gelesen), wenn das Spiel die Uhr verlässt und beim Beenden. Er nimmt nie die Sperre des Boards und wartet nie auf das Board; ein fehlgeschlagenes Schreiben (eine volle Karte) ist `state()["cup_archive"]` `{error}` (fehlt, solange Schreiben geht), das Spiel läuft weiter und es wird erneut versucht. Eine Journal-Zeile, die es nicht lesen kann, wird übersprungen und gezählt, ein fehlgeschlagener Durchgang beendet den Thread nie (und ein beendeter Thread wird neu gestartet), und ein aufbewahrtes Spiel, dessen Journal nicht auf dieser Karte ist (eine Sicherung, ein gekürztes Journal), behält seine Einträge und sein Ergebnis; ein offenes wird `interrupted`. Begrenzt: höchstens 5000 Einträge je Spiel (darüber `truncated`) und 500 Spiele; ein volles U13-Spiel hat etwa 40 KB, ein Cup-Tag etwa 1 MB. Spielernamen werden nicht aufbewahrt und nicht geloggt. Das Relay sendet genau, was es vorher sandte.

### Sicherung und Wiederherstellung

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/backup` | admin; mit `secrets=1` Admin-Sitzung (PIN) | ein ZIP, gestreamt. `?media=1` fügt `sounds/index.json` und jede Audiodatei hinzu. `?secrets=1&confirm=export-secrets` fügt die geheimen Abschnitte hinzu (403 für einen Token) |
| POST | `/api/restore` | admin; mit `secrets=1` Admin-Sitzung (PIN) | Body: das ZIP (`Content-Type: application/zip`, höchstens 1 GiB). `?secrets=1&confirm=export-secrets` importiert geheime Abschnitte aus einem Bundle, das sie enthält (403 für einen Token). `?confirm_tx_on_start=1` wird gebraucht, wenn das Bundle `tx_on_start` einschaltet |

Das ZIP enthält `manifest.json` (Format `stadionuhr-backup`, Version 1, created, Flags, Größe und SHA-256 jedes Members; `game_top`:
die höchste bisher vergebene Spielnummer, #433, optional: das wiederhergestellte Gerät zählt darüber weiter)
und nur diese Members: `config.json`, `soundboard.json` (Kacheln, Playlists, Ereignis-Bindungen), `music-sync.json` (die IDs, die der Musik-Abgleich gemacht hat),
`sound-settings.json` (Ausgabegerät, Duck-Pegel, Stoppage-Verzögerung, Lautstärke), `lights-settings.json`, `lights-owned.json`, `teams.json` (Team-
Bibliothek), `crests/<id>.png|svg`, `logo.png|svg`, `cup-archive/<slot>-<nummer>.json` (die Spiele des Cups, AC22) und, mit Medien, `sounds/index.json` und `sounds/<id>.<ext>`. Eigene Spiel-
Modi sind Teil von `config.json`.

**Geheimnisse** werden standardmäßig nie exportiert. Es sind genau die aufgelisteten Top-Level-Abschnitte von `config.json`: `pin` (der
Hash der Admin-PIN), `api_tokens` (Token-Hashes), `devices` (gekoppelte Geräte mit ihren Token-Hashes) und die reservierten
Namen `override`, `override_code`, `override_pin`, dazu `hd_key` (der in Admin gesetzte hockeydata-Schlüssel; ein älterer
`hockeydata_key` wird als `hd_key` wiederhergestellt), `shelly_pass`, `eisplan`, `ho_relay` (die hockey-online-Relay-Verbindung mit ihrem
Pi-Token) und `ho_device` (die hockey-online-Geräteanmeldung mit ihrem Geräte-Token) und `signage` (die gekoppelten Signage-Bildschirme mit ihren Tokens). Sonst ist nichts geheim, was auch immer sein
Name oder Inhalt sagt: eigene Modi mit Namen wie "Salt Lake Cup", "Token Turnier" oder "Hash" sind normale Konfiguration und werden
wie jeder andere Modus exportiert und wiederhergestellt (auch als `default_preset`). Spotify-
Zugangsdaten, ein hockeydata-Schlüssel aus der Umgebungsvariablen oder dem Code und `game.json` (das laufende Spiel) sind nie Teil einer Sicherung.

**Die Wiederherstellung** wird verweigert, solange die Spieluhr läuft (409 `clock_running`). Bevor sich etwas ändert, wird jedes Member
geprüft: nur Namen aus der Liste (exakte Übereinstimmung: keine Pfade, kein `..`, kein abschließender Zeilenumbruch, keine Symlinks, keine Duplikate),
Größengrenzen, jedes Member lesbar (eine falsche CRC, ein verschlüsseltes Member, eine unbekannte Kompressionsmethode oder ein lokaler Header-
Name, der vom Verzeichnis abweicht, ergibt 422), die Manifest-Prüfsummen, die JSON-Form, PNG/SVG- und Audio-Magic-Bytes, sicheres
SVG, `teams.json` gegen die Team-Routen (jeder Eintrag ein Objekt mit einem Namen von 1 bis 48 Zeichen, einem Kurznamen von
höchstens 5, einer `#rrggbb`-Farbe, einer Wappen-ID oder null, booleschen Flags, einer Zahl für `used_at`, keine anderen Felder, höchstens 200
Einträge) und `config.json` gegen dieselben Grenzen wie die Routen, die es schreiben (`/api/config`, eigene Modi, Teams
und die Geheimnis-Einträge): ein unbekannter Abschnitt, ein Wert außerhalb des Bereichs oder ein `default_preset`, das keinen Modus benennt, ergibt 422. Eine fehlgeschlagene
Prüfung ist 422 `bad_backup` (413 `too_large`), und nichts wird angefasst. Eine `config.json` von vor dem 2026-11-23 kann noch
`tx_on_start` tragen: es wird akzeptiert und ignoriert (TX ist immer an, es gibt keinen Schalter und keine Bestätigung). Der
Testmodus (`test_mode`, Issue #223) ist Zustand dieses Geräts: eine Sicherung lässt ihn weg, ein Bundle, das ihn noch hat,
wird auf seine Form geprüft und ignoriert, und die Wiederherstellung behält den Wert des Geräts (ein Gerät im Testmodus
bleibt darin, auch nach einem Neustart). Dann wird die Spieluhr angehalten, bis die Wiederherstellung fertig ist (`POST /api/clock/start`,
`/api/clock/toggle` und der Start-Befehl der Fernbedienung antworten 409), der aktuelle Stand wird automatisch nach
`<data>/backups/config-<UTC>.zip` gesichert (mit Geheimnissen, er bleibt auf dem Pi; die neuesten 10 bleiben erhalten) und die Abschnitte werden
über ihre Eigentümer angewendet: fehlende Audiodateien werden hinzugefügt (neue IDs, das Board wird darauf umverdrahtet; vorhandene Sounds
werden nie gelöscht), das Board, die Sound-Einstellungen, die Licht-Einstellungen, die Team-Bibliothek, die Wappen (hinzugefügt), das Logo, die Spiele des Cups (hinzugefügt: ein Spiel, das hier ist, wird nie ersetzt oder entfernt, eine Wiederherstellung einer älteren Sicherung behält also die neueren Spiele), dann `config.json`.
Geheime Abschnitte der aktuellen Konfiguration bleiben erhalten, außer die Anfrage kommt aus dem PIN-entsperrten Admin-Bereich, sagt
`secrets=1&confirm=export-secrets` und das Bundle enthält sie; eine Wiederherstellung mit Token behält sie immer. `public_url` wird
nur von einer Wiederherstellung aus dem PIN-entsperrten Admin-Bereich angewendet; eine Wiederherstellung mit Token behält den aktuellen Wert (oder sein Fehlen)
und nennt ihn in `kept`. Schlägt ein Schritt fehl, wird die automatische Sicherung Store für Store erneut angewendet, mit den Rechten der
fehlgeschlagenen Wiederherstellung: ihre Geheimnisse kommen nur zurück, wenn die fehlgeschlagene Wiederherstellung Geheimnisse importiert hat (ein Token, der widerrufen, oder eine PIN, die geändert wurde,
während eine Token-Wiederherstellung lief, bleibt widerrufen oder geändert), ihre `public_url` nur, wenn sie aus dem Admin-Bereich kam. Was die
automatische Sicherung nicht hatte, wird entfernt (eine Team-Bibliotheksdatei, die
nicht existierte, Wappen und Audiodateien, die die fehlgeschlagene Wiederherstellung hinzugefügt hat). Die Antwort ist 500 `restore_failed` mit
`rolled_back` (nur true, wenn jeder Store zurückkam) und `not_rolled_back` (die Stores, die es nicht taten, z. B. `["lights"]`).
`lights-owned.json` wird nicht wiederhergestellt (Laufzeitzustand der Daslight-Tasten).

Antwort: `{ok, auto_backup, changed: {media?, soundboard, sound_settings, lights, teams, crests, logo, config}, config_keys,
secrets: "kept"|"imported"|"none", kept, media: {added, present, rejected}|null, skipped, warnings,
restart_recommended}`. `kept` listet die `config.json`-Abschnitte des Bundles, die diese Wiederherstellung nicht anwenden durfte
und die sich vom aktuellen Wert unterscheiden (geheime Abschnitte ohne `secrets=1`, `public_url` mit einem Token). `restart_recommended` ist true, wenn sich `default_preset` geändert hat (es wird beim Start gelesen).

```sh
curl -s -H "Authorization: Bearer $STADIONUHR_TOKEN" -H "Content-Type: application/zip" \
     --data-binary @backup.zip $STADIONUHR_URL/api/restore
```
