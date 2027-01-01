[English](UPDATING.md) | Deutsch

# Die StadionUhr aktualisieren

Wie neue Versionen auf den Pi kommen, wie du eine installierst, was passiert, wenn etwas schiefgeht, und wie du siehst, welche
Version installiert ist. Die Installation selbst steht in [INSTALL.de.md](INSTALL.de.md).

**Die Kurzfassung.** Der Pi prüft von selbst bei GitHub, ob es ein neueres Release gibt (alle 6 Stunden), und zeigt ein
Banner. **Nichts installiert sich von selbst.** Ein Admin tippt auf **Update installieren** auf der Seite Admin > System, oder du führst `stadionuhr update` in einem Terminal aus. Ein fehlgeschlagenes Update wird von selbst auf die alte
Version zurückgerollt. **Ein Update führt die Kiosk- und Startbild-Einrichtung nicht erneut aus** (`deploy/kiosk.sh`,
`deploy/splash.sh`): Admin > System sagt dir, wenn eine davon älter ist als das Release, und nennt den Befehl
([unten](#kiosk-und-startbild-gehören-nicht-zum-update)).

Inhalt:
[Welche Version installiert ist](#welche-version-installiert-ist) |
[Wie Updates ankommen](#wie-updates-ankommen) |
[Ein Update installieren](#ein-update-installieren) |
[Was ein Update macht](#was-ein-update-macht) |
[Rollback und Wiederherstellung](#rollback-und-wiederherstellung) |
[Woher die Updates kommen](#woher-die-updates-kommen) |
[Sicherheitsmodell](#sicherheitsmodell) |
[Ein Release erstellen (Maintainer)](#ein-release-erstellen-maintainer)

## Welche Version installiert ist

Releases sind als `vX.Y` nummeriert (zum Beispiel `v1.1`); die Nummer steht in der Datei `stadionuhr/VERSION`. Vier Wege, sie
zu lesen:

* **Auf dem Panel:** Admin > **System**, Karte **Update**, Zeile **Installiert** zeigt das Release und den kurzen
  Commit, zum Beispiel `v1.1 (a1b2c3d)`. Admin > **System** zeigt die Version in der Karte **Tafel**, Zeile **Version**.
* **In einem Terminal:** `~/StadionUhr/.venv/bin/stadionuhr update --check` gibt **Installiert** und **Neueste Version** aus
  (die Meldungen der Kommandozeile sind deutsch) und ändert nichts.
* **Per Datei und git:** `cat ~/StadionUhr/stadionuhr/VERSION` und `git -C ~/StadionUhr describe --tags --always`.
* **Über die API:** `GET /api/system/update` (Rolle Bediener) liefert `current` und `latest` ([API.de.md](API.de.md)).

Der Pi steht am Ende auf einem Tag (ein "detached HEAD") oder auf `main`. Das ist normal: Der Updater checkt genau das
Release-Tag aus.

![Seite System bei der Karte Update, mit einem neueren Release (erfundene Versionen)](screenshots/admin-update.png)

Die Karte zeigt das installierte Release, das neueste Release mit Datum, wann die letzte Prüfung lief (**Zuletzt geprüft**),
eine Schaltfläche **Was ist neu** für die Release-Notizen, **Jetzt prüfen** und **Update installieren**.

## Wie Updates ankommen

* Ein systemd-Timer, `stadionuhr-update-check.timer`, fragt 90 Sekunden nach dem Start und dann alle 6 Stunden bei GitHub an
  (einige Minuten zufällige Verzögerung; vier Prüfungen am Tag, weil GitHub nichts an einen Pi in einer Sporthalle schicken
  kann). Prüfen mit `systemctl list-timers stadionuhr-update-check`.
* Die Prüfung schaut nur nach. Sie führt `stadionuhr update --check` aus (Exit-Code 10 bedeutet: ein Update ist verfügbar).
* Gibt es etwas Neueres, sehen Bediener und Admins oben im Panel das Banner **Update verfügbar: vX.Y** (es lässt sich
  wegklicken). Ein älteres Release wird nie angeboten.
* **Jetzt prüfen** auf der Update-Karte und der Terminal-Befehl fragen sofort bei GitHub nach.
* Es gibt keine automatische Installation und keine Installation beim Start: Die Unit `stadionuhr-update.service` hat keinen
  `[Install]`-Abschnitt, also startet sie nichts von selbst.

## Ein Update installieren

Drei Wege, alle mit denselben Regeln.

**1. Auf dem Panel (der normale Weg).** Öffne Admin (PIN), **System**, tippe auf **Update installieren**. Die Karte
zeigt während des Laufs den aktuellen Schritt, die letzten Logzeilen und das Ergebnis. Das Panel startet mit dem Dienst neu, und
jedes offene Panel (der Bildschirm des Pi, Handys, Laptops) lädt sich selbst neu und zeigt die neue Version. Es wartet, solange
die Spieluhr läuft, ein Dialog offen ist oder jemand tippt. Ein Panel, das schon vor dieser Neuerung offen war, lädt erst beim
nächsten Neustart oder von Hand neu.

**2. In einem Terminal auf dem Pi.**

```bash
~/StadionUhr/.venv/bin/stadionuhr update --check   # only check; exit code 10 = update available
~/StadionUhr/.venv/bin/stadionuhr update           # install (waits up to 120 s for the result, --wait N changes that)
journalctl -u stadionuhr-update -f                 # follow the install
```

**3. Von Hand** (zum Beispiel auf einem Rechner ohne die Update-Units): `cd ~/StadionUhr && git pull && ./deploy/install.sh`.
Oder führe den Bootstrap-Befehl aus [INSTALL.de.md](INSTALL.de.md#5-bootstrap-code-holen-und-installieren) erneut aus: Bei
einem vorhandenen Checkout wechselt er auf das neueste Release-Tag und startet den Installer.

**Wenn ein Update abgelehnt wird.**

* Solange die **Spieluhr läuft** und solange ein **Spiel auf der Tafel läuft**: Beende zuerst das Spiel, damit ein Update nie
  ein Spiel wegnimmt. Ein beendetes Spiel (nach der Schlusssirene) blockiert nicht; ein Unentschieden, das noch auf Verlängerung oder Penaltyschießen wartet, blockiert in einem Modus mit Verlängerung (BEV, DEB-Senioren, Freundschaftsspiel, Hobby) bis **Spiel beenden**; der Wiederanlauf nach dem Update stellt es wieder her. `stadionuhr update --force` übergeht ein Spiel auf der Tafel nicht; es
  deckt nur den Fall ab, dass der Server gar nicht antwortet.
* Nur ein Admin mit dem **per PIN entsperrten** Admin-Bereich darf die Installation starten; ein API-Token kann es nicht.
* **Lokale Änderungen** in `~/StadionUhr` blockieren das Update, nichts wird überschrieben.
* Der Pi erreicht GitHub nicht.

Das root-eigene Update-Skript fragt den Server vor jeder Änderung noch einmal und kurz vor dem Neustart ein weiteres Mal. Hat
inzwischen ein Spiel begonnen, geht es ohne Neustart auf die alte Version zurück (Ergebnis **Verschoben**).

## Was ein Update macht

1. Der Webdienst führt selbst nie git oder einen Shell-Befehl aus. Er schreibt das gewählte Ziel (`<commit> vX.Y`) und startet
   `stadionuhr-update.service`, die einzige Unit, die seine polkit-Regel ihn starten lässt.
2. Diese Unit führt das root-eigene `/usr/local/lib/stadionuhr/update.sh` aus. Es akzeptiert nur `main` oder ein Tag `vX.Y`,
   fragt das Remote aus seiner eigenen root-eigenen Konfiguration, ob dieses Tag genau jetzt auf genau diesen Commit zeigt,
   und lehnt sonst ab.
3. Es holt genau dieses Tag, installiert Python-Pakete nur, wenn sich `pyproject.toml` geändert hat, und installiert die
   System-Units neu, wenn sich `deploy/` geändert hat.
4. Es startet den Dienst `stadionuhr` neu und prüft 30 Sekunden lang `GET /api/state`.
5. Schlägt ein Schritt fehl oder antwortet die neue Version nicht, wird die alte automatisch wiederhergestellt.

**Die Tafel macht dort weiter, wo sie war.** Vor dem Neustart schreibt der Server eine Markierung (`data/resume.json`) mit dem
Spiel, dem Eisdisco- oder Publikumslauf-Modus, dem Schalter "An die Tafel senden" (nur zur Information: Gesendet wird nach
jedem Start ohnehin), "Licht automatisch" und der gewählten Musikquelle (Musik startet nie von selbst). Nach dem Neustart
stellt er all das wieder her und löscht die Markierung, aber nur, wenn die Markierung jünger als 15 Minuten ist, vom selben
Boot stammt und der Update-Status zeigt, dass genau dieses Update den Dienst neu gestartet hat. Das Panel zeigt dann 10
Minuten lang **Update auf vX installiert, Zustand wiederhergestellt**. Ein normaler Neustart oder ein Stromausfall verhält
sich wie bisher: Setze das Spiel mit **Fortsetzen** fort.

### Kiosk und Startbild gehören nicht zum Update

Das Update ersetzt das Programm und installiert die System-Units neu, führt aber nie `deploy/kiosk.sh` (Chromium-Kiosk-Starter,
Touch-Zuordnung, Ladeseite) oder `deploy/splash.sh` (das Startbild beim Booten) aus. Eine Korrektur in einem dieser beiden
Skripte, zum Beispiel für den Start oder den Touch, kommt deshalb erst auf einem Pi an, wenn du das Skript erneut ausführst.
`update.sh` startet sie mit Absicht nicht: Sie ändern die Desktop-Sitzung und die Boot-Dateien, was ein Update aus dem Panel nicht
von sich aus tun darf.

Damit das sichtbar wird, hat jedes Skript im Release eine Einrichtungs-Version (`deploy/kiosk.version`,
`deploy/splash.version`) und schreibt die Nummer, mit der es gelaufen ist, am Ende in den Datenordner
(`data/setup-kiosk.version`, `data/setup-splash.version`). Der Server vergleicht beide. Ist die installierte Einrichtung älter,
zeigt Admin > **System**, Karte **System-Zustand**, einen gelben Hinweis mit dem genauen Befehl, zum Beispiel:

```bash
cd ~/StadionUhr && ./deploy/kiosk.sh          # Kiosk: als Desktop-Benutzer, ohne sudo davor
cd ~/StadionUhr && sudo ./deploy/splash.sh    # Startbild: mit sudo
sudo reboot                                    # danach einmal, um das Ergebnis zu sehen
```

* Ein Pi, der vor den Markierungen eingerichtet wurde, hat keine Markierung und zählt als Version 0. Er bekommt den Hinweis
  einmal nach dem ersten Update auf ein Release, das sie hat. Der Befehl schreibt die Markierung, dann verschwindet der Hinweis.
* Ein Teil, der hier nicht installiert ist (kein `~/.local/bin/stadionuhr-kiosk`, kein `/usr/share/plymouth/themes/stadionuhr`:
  ein Entwicklungsrechner, ein Pi ohne Kiosk), wird nie gemeldet.
* Der Hinweis informiert nur. Nichts führt die Skripte für dich aus. Beide kannst du gefahrlos erneut ausführen
  ([INSTALL.de.md](INSTALL.de.md)).

## Rollback und Wiederherstellung

**Automatisch.** Jeder Fehler endet mit einem funktionierenden Dienst. Der vorherige Commit und eine Sicherung der
Systemdateien werden in einem root-eigenen Journal festgehalten, bevor sich etwas ändert, und ein fehlgeschlagener Schritt,
eine fehlgeschlagene Gesundheitsprüfung oder ein Timeout (die Unit darf 40 Minuten laufen) rollt darauf zurück. Das Ergebnis
der letzten Installation steht auf der Update-Karte (Zustand und Log) und in `~/StadionUhr/data/update/status.json` und
`update.log`:

| Zustand | Bedeutung |
|---|---|
| `running` | eine Installation läuft |
| `ok` | die neue Version läuft |
| `rolled_back` | etwas ist fehlgeschlagen, die alte Version läuft wieder |
| `postponed` (**Verschoben**) | die Uhr lief oder ein Spiel stand auf der Tafel, nichts wurde geändert |
| `failed` | nichts funktioniert, siehe die Wiederherstellungsschritte unten |

Ursachencodes im Status: `ok`, `bad_target`, `no_config`, `not_published`, `fetch_failed`, `verify_failed`,
`checkout_failed`, `pip_failed`, `units_failed`, `health_failed`, `clock_running`, `game_on_board`, `aborted`, `interrupted`.

**Stromausfall während eines Updates.** Die unterbrochene Installation wird beim nächsten Start zurückgerollt, bevor der
Dienst startet (`update.sh --recover-boot`, aufgerufen aus dem `ExecStartPre` des Dienstes). Die Wiederherstellung
installiert nie ein wartendes Ziel.

**Von Hand auf ein älteres Release zurückgehen** (zum Beispiel wenn sich ein neues Release in deiner Halle schlecht
verhält). Die Update-Karte bietet nie ein älteres Release an, nimm also git. An der Hardware nicht geprüft:

```bash
cd ~/StadionUhr
git fetch --force --tags origin
git tag -l 'v*' --sort=-v:refname | head      # pick the release to go back to
git checkout --detach v1.1                    # example
./deploy/install.sh                           # reinstall packages and system units for that version
sudo systemctl restart stadionuhr
```

Mache das, solange kein Spiel auf der Tafel steht. Der Checkout bleibt auf diesem Tag; das Banner bietet bei der nächsten
Prüfung das neuere Release wieder an, das du ignorieren oder wegklicken kannst.

**Ein gespeichertes 1×20-Turnierspiel und ein Release ohne diese Modi (1.9.7 und älter).** Die Modi "Turnier 1×20" (auch
U20; in 2.0.x die Modi des Celtics Cups) kamen mit 1.9.8. **Mit einem solchen gespeicherten Spiel kein Zurück auf 1.9.7 oder
älter:** Diese Releases würden es anbieten und als "DEB Standard 3×20" fortsetzen, wobei die Uhr als Restzeit eines Drittels
gelesen wird. Ab 1.9.9 erkennt die Version, die der Neustart oben beendet, den älteren Checkout und legt ein solches
gespeichertes Spiel beiseite (`data/game.rollback.json`), sodass das ältere Release nichts anbietet. Was hält und was nicht:

* Auf dem älteren Release wurde nichts gespielt: Der nächste Start von 1.9.9 oder neuer bietet das Spiel wieder an, und
  **Fortsetzen** setzt es in seinem Modus fort.
* Inzwischen wurde auf dem älteren Release ein Spiel gespielt: Das beiseitegelegte Spiel kann verloren gehen. Das ältere
  Release schreibt sein Spiel ohne Spielnummer, und das Speichern dieses Spiels auf dem Weg nach vorn kann es verdrängen (#493).
* Ein Stromausfall direkt nach dem Checkout: Nichts wird beiseitegelegt, das ältere Release bietet das Spiel wie oben
  beschrieben an.

**Die Teile des Celtics Cups gibt es ab 2.1 nicht mehr (#622); zurück auf 2.0.1 oder 2.0.2.** 2.1 hat keine Cup-Seite, keine
Cup-Routen und keine Turnierverbindung zu hockey-online. Es liest, ändert und löscht die Cup-Dateien von 2.0.x im Datenordner
nie (`cup.json`, `cup-feed.json`, `cup-results.json`, `cup-archive/`, `ho-relay/cup-offer.json`), nach dem Weg zurück findet
2.0.x seinen Cup-Stand also so, wie es ihn verlassen hat. Ein von 2.1 in einem 1×20- oder U11-Turniermodus gespeichertes
Spiel bietet 2.0.x in diesem Modus an, als eigenes Spiel, nicht als Spiel des Cup-Plans. Nur ein Spiel, das 2.0.x selbst aus einem
Cup-Slot geladen hatte und das 2.1 fortgesetzt hat, kommt auf 2.0.x wieder auf diesen Slot, weil `cup.json` ihn noch nennt. Eine Sicherung von 2.0.x lässt sich
auf 2.1 ohne ihr Cup-Archiv wiederherstellen; Sicherungen von 2.1 enthalten keines.

**Von 2.1 zurück auf 2.0.1 oder 2.0.2: "Tafel nicht ansteuern" nach einer Übung.** 2.0.2 verhält sich hier wie 2.0.1; "2.0.1" unten meint beide. 2.1 behält das "Tafel nicht ansteuern" einer Übung
über ihr Ende ("Spiel abbrechen", ein Neustart oder ein Stromausfall darin), bis das nächste echte Spiel fortgesetzt wird oder
beginnt (#518), und der Warn-Chip der Tab-Leiste zeigt es. 2.0.1 hat beides nicht, und was es tut, hängt vom Zeitpunkt des
Zurück ab:

* Nach dem Ende einer stummen Übung und vor "Spiel beginnen" des nächsten echten Spiels: 2.0.1 lässt die Tafel dunkel, ohne
  Chip im Panel, auch über "Spiel beginnen" und das Bully hinweg. Beende es mit "Neues Spiel", einem Spielmodus oder dem
  Schalter "Tafel nicht ansteuern" auf der HockeyOnline-Karte. Der Journal-Zeiger hat ein Feld, das 2.0.1 nicht kennt
  (`practice_mute`): 2.0.1 liest ihn als beschädigt, die frische Tafel bekommt also eine neue Spielnummer.
* Während eine stumme Übung läuft, oder nach einem von Hand gesetzten "Tafel nicht ansteuern" auf dem Journal einer Übung,
  deren Ende die Karte nicht genommen hat (`own_mute`): 2.0.1 beendet die Übung beim Start und steuert die Tafel an. Soll sie
  dunkel bleiben, von Hand wieder ausschalten.

**Wenn der Dienst nach einem Update nicht startet** und der automatische Rollback nicht geholfen hat:

1. `journalctl -u stadionuhr -n 80 --no-pager` und `journalctl -u stadionuhr-update -b --no-pager` zeigen, warum.
2. Führe `~/StadionUhr/.venv/bin/stadionuhr update --check` aus und den Bootstrap-Befehl aus
   [INSTALL.de.md](INSTALL.de.md#5-bootstrap-code-holen-und-installieren): Er bringt den Checkout auf das neueste
   Release-Tag und startet den Installer erneut, der die virtuelle Umgebung, die Units und die Rechte repariert.
3. `git -C ~/StadionUhr status` zeigt lokale Änderungen, die das Update blockieren.
4. Als letzter Ausweg: eine frische Karte beschreiben und neu installieren ([INSTALL.de.md](INSTALL.de.md)). Einstellungen und
   die Soundbibliothek liegen in `~/StadionUhr/data`; mache vorher eine Sicherung, wenn du kannst (Admin > API-Zugriff >
   **Sicherung herunterladen**, die Konfiguration ohne PIN und Tokens, siehe [API.de.md](API.de.md)).

## Woher die Updates kommen

Das neueste Release wird in dieser Reihenfolge gesucht:

1. Die GitHub-Releases-API des Repositorys, aus dem installiert wurde: die GitHub-URL in `/etc/stadionuhr/update.conf`
   (einmal von `deploy/install-units.sh` geschrieben, root-eigen). Es ist kein Token nötig, das Repository ist öffentlich.
2. Ohne diese Datei (ein Entwicklungsrechner): die Umgebungsvariable `STADIONUHR_RELEASE_REPO=<owner>/<repo>`, sonst das
   Standard-Repository des Projekts.
3. Hat GitHub kein brauchbares Release (noch keines, ein privates Repository, die API nicht erreichbar, Ratenlimit), fällt die
   Karte auf das höchste `v*`-Tag des `origin` des Checkouts zurück, und auf `main`, wenn es kein Tag gibt.

Um das Repository zu ändern, aus dem Updates kommen (ein Fork, ein umgezogenes Repository), führe als root aus:

```bash
sudo ~/StadionUhr/deploy/install-units.sh /home/pi/StadionUhr pi https://github.com/<owner>/<repo>.git
```

## Sicherheitsmodell

* Nichts, was ein Panel oder ein LAN-Client senden kann, lässt root Code ausführen, der kein im Remote der root-eigenen
  Konfiguration veröffentlichter Commit ist. Root fragt das Remote selbst und lehnt ab, außer der angeforderte Commit ist
  genau das, worauf die genannte Referenz (`main` oder ein `v*`-Tag) jetzt zeigt. Was root aus der neuen Version ausführt,
  wird als git-Pack aus dem Repository des Dienstbenutzers in ein root-eigenes temporäres Repository kopiert, in dem git
  jede Objekt-ID neu berechnet.
* Grenze: Die virtuelle Umgebung und die App gehören dem Dienstbenutzer, und dieser Benutzer hat auf Raspberry Pi OS meist
  sudo ohne Passwort, der Benutzer selbst ist also keine harte Grenze. Der Update-Weg stellt nur sicher, dass kein LAN-Client
  root bekommt.
* Alles im Programmordner (Ziel, Status, Log) wird als Dienstbenutzer gelesen und geschrieben; die eigenen Dateien von root
  liegen in `/var/lib/stadionuhr/update` (Modus 0700).
* Das vollständige Bedrohungsmodell steht im Kopfkommentar von `deploy/update.sh`, die Tests sind `tests/test_update_sh.py`
  und `tests/test_update_resume.py`.

## Ein Release erstellen (Maintainer)

`scripts/release.py` nummeriert Releases automatisch: Das erste ist `v1.1`, jedes weitere erhöht die Minor-Nummer (ein Release
pro Stapel zusammengeführter Arbeit), `--major` beginnt die nächste Major-Nummer (`v1.7` zu `v2.0`).

```bash
python3 scripts/release.py            # dry run: next version, release notes, the commands it would run
python3 scripts/release.py --apply    # do it
```

Mit `--apply` schreibt es auf einem sauberen, aktuellen `main` die Nummer nach `stadionuhr/VERSION`, committet
`chore: release vX.Y`, setzt das Tag, pusht Commit und Tag in einem atomaren Push und erstellt das GitHub-Release mit `gh`
(Notizen: die seit dem vorherigen Release-Tag zusammengeführten Pull Requests). Es lehnt ab bei einem unsauberen
Arbeitsverzeichnis, einem `main`, das vom Remote abweicht, oder wenn seit dem letzten Release nichts Neues dazukam.

* Die Nummer kommt aus den Tags auf dem Remote, nicht aus lokalen Tags.
* Das Repository ist das, das die Geräte prüfen (`--repo <owner>/<name>`, Standard dieselbe Einstellung wie oben:
  `STADIONUHR_RELEASE_REPO`, sonst der Projekt-Standard). Das git-Remote (`--remote`, Standard `origin`) muss auf dieses
  Repository zeigen, damit Tag, Release und Geräte immer übereinstimmen; das Skript lehnt sonst ab.
* Soll eine Änderung an `deploy/kiosk.sh` oder `deploy/splash.sh` auch Geräte erreichen, die schon eingerichtet sind, erhöhe die
  ganze Zahl in `deploy/kiosk.version` oder `deploy/splash.version` im selben Pull Request (`tests/test_setupcheck.py` prüft das
  Format). Admin > System zeigt dann auf jedem Pi mit älterer Markierung den Hinweis.
* Schlägt der Push fehl, werden der lokale Release-Commit und das Tag zurückgenommen. Hat der Push funktioniert, aber `gh`
  konnte das Release nicht erstellen, führe das Skript erneut aus: Es findet das Tag ohne Release und erstellt dieses Release,
  statt eine neue Nummer zu vergeben.
