[English](SIGNAGE.md) | Deutsch

# Signage: die Hockey-Signage-Bildschirme nach Modus umschalten

Die StadionUhr kann sich mit den Hockey-Signage-Bildschirmen im Hallennetz koppeln und sie nach Modus umschalten: Ein Spiel auf
der Tafel zeigt die Spielszene, Eisdisco die Disco-Szene, und auf der Startseite folgen die Bildschirme wieder ihrem eigenen
Plan. Es ist eine Ergänzung: Die Anzeigetafel, die Spielzeit und alles andere arbeiten genauso ohne gekoppelten Bildschirm,
mit einem ausgeschalteten Bildschirm und bei ausgefallenem Netz.

Inhalt: [Einen Bildschirm koppeln](#einen-bildschirm-koppeln) | [Die Modusnamen](#die-modusnamen) |
[Wann gesendet wird](#wann-gesendet-wird) | [Erlaubte Adressen](#erlaubte-adressen) | [Status je Bildschirm](#status-je-bildschirm) | [Grenzen](#grenzen) |
[Zuordnung auf der Signage-Seite](#zuordnung-auf-der-signage-seite) | [Zurück auf eine Version ohne Signage](#zurück-auf-eine-version-ohne-signage) | [Speicherung und Backup](#speicherung-und-backup) |
[Nicht an Hardware geprüft](#nicht-an-hardware-geprüft)

## Einen Bildschirm koppeln

1. Auf der Signage-Admin-Seite die LAN-Kopplung öffnen und einen Code erzeugen: 8 Zeichen, einmal gültig und 10 Minuten. Der Code besteht aus den Buchstaben und Ziffern
   `ABCDEFGHJKMNPQRSTUVWXYZ23456789`; beim Eintippen sind Groß- und Kleinschreibung, Leerzeichen und Bindestriche egal. Hat der
   Bildschirm schon zu viele Kopplungen, sagt die StadionUhr das: zuerst auf der Admin-Seite des Bildschirms alte Kopplungen entfernen.
2. An der StadionUhr: Admin > **System** > Karte **Bildschirme (Signage)**. **Adresse** des Bildschirms (zum Beispiel
   `192.168.1.50` oder `bildschirm.local`), **Code** und **Name** eingeben, dann **Koppeln**.
3. Die StadionUhr ruft `POST /lan/v1/pair` mit dem Code und dem Namen `StadionUhr` auf, speichert das zurückgegebene Token und
   sendet sofort den aktuellen Modus.

**Entfernen** gibt zuerst den Bildschirm frei, wenn diese Uhr ihn umgeschaltet hatte (ein `DELETE /lan/v1/mode` ohne Gewähr,
2 Sekunden, damit er nicht auf einer unserer Szenen stehen bleibt; auch wenn gerade ein Moduswechsel unterwegs ist) und löscht dann das Token an der StadionUhr. Die Kopplung am Bildschirm bleibt, bis sie auf dessen
Admin-Seite widerrufen wird. **Aktuellen Modus jetzt senden** sendet sofort noch einmal. Höchstens 8 Bildschirme, jede Adresse einmal.

## Die Modusnamen

Das sind die genauen Namen, die als `{"mode": "<Name>"}` mit `PUT /lan/v1/mode` gesendet werden. Sie sind stabil, klein
geschrieben und aus den Modi der StadionUhr abgeleitet:

| Gesendeter Name | Die StadionUhr ist in |
|---|---|
| `game` | einem Spiel: etwas steht auf der Tafel, oder „Spiel beginnen“ wurde gedrückt (jeder Spielmodus: DEB, Jugend, Freundschaft, eigene; auch ein Übungsspiel) |
| `pregame` | der Zeit vor dem Spiel, mit dem Aufwärm-Countdown auf der Tafel |
| `eisdisco` | Eisdisco |
| `freier-lauf` | Freier Lauf |
| `eiskunstlauf` | Eiskunstlauf |
| `training` | Training |

`idle` wird nie als Modus gesendet. Das ist die Startseite: ein frisches Spiel, die Uhr zeigt die Uhrzeit. In `idle` sendet die
StadionUhr `DELETE /lan/v1/mode`, und die Bildschirme folgen wieder ihrem Plan. Welche Modi die Bildschirme freigeben, steht in
der Liste `release` im config.json-Abschnitt `signage` (Standard `["idle"]`); ein Modus in dieser Liste wird mit `DELETE` statt
`PUT` beantwortet. Gültige Einträge sind die sechs Namen oben und `idle`.

## Wann gesendet wird

* beim Start der StadionUhr (die erste Runde, sobald der Server läuft);
* bei jeder Änderung des Modus (der Modus wird einmal pro Sekunde gelesen);
* alle 10 Minuten für jeden Bildschirm, damit ein neu gestarteter Bildschirm aufholt;
* gleich nach dem Koppeln und bei **Aktuellen Modus jetzt senden**;
* ein Bildschirm, bei dem es fehlschlug, wird nach 30 Sekunden erneut gefragt (nach 10 Minuten, wenn er das Token ablehnt oder den Modus nicht kennt);
* jedes `PUT` trägt `minutes: 25`. Die 10-Minuten-Auffrischung erneuert es, daher gibt eine ausgeschaltete StadionUhr die Bildschirme
  spätestens nach 25 Minuten von selbst frei;
* beim sauberen Herunterfahren der StadionUhr bekommt jeder Bildschirm, den sie umgeschaltet hat, ein `DELETE` (ohne Gewähr, höchstens 3 Sekunden insgesamt).

**Eine Uhr pro Bildschirm.** Eine Uhr gibt einen Bildschirm (`DELETE`) nur frei, wenn sie dort selbst einen Modus gesetzt hat, und
nur einmal: eine Uhr im Leerlauf, die den Bildschirm nie umgeschaltet hat, lässt ihn in Ruhe. Eine zweite Uhr mit denselben
Kopplungen (ein Ersatzgerät aus einem Backup) nimmt der ersten die Bildschirme also nicht aus einem laufenden Spiel. Was die Uhr
gesetzt hat, merkt sie sich nur im Arbeitsspeicher. Nach einem Absturz oder Stromausfall und dem Neustart weiß sie es nicht mehr
und sendet dafür kein `DELETE`: die 25 Minuten ihres letzten `PUT` beenden es (und die Uhr schaltet den Bildschirm sofort wieder
um, wenn sie in einem Spiel oder einem anderen Modus ist, der nicht freigegeben wird).

Solange kein Bildschirm gekoppelt ist, wird nichts gesendet, und derselbe Modus wird nicht zweimal hintereinander gesendet, außer
durch die 10-Minuten-Auffrischung. Die Signage-Seite erlaubt 60 Anfragen pro Minute und Token; die StadionUhr bleibt weit darunter.

**Die Uhr wird nie aufgehalten.** Gesendet wird in eigenen Hintergrund-Threads, jeder Aufruf hat 2 Sekunden Zeitlimit insgesamt (Namensauflösung, Verbinden und die ganze Antwort), und nichts
im Spielablauf, an der Tafel oder in den API-Aufrufen des Panels wartet auf einen Bildschirm. Ein ausgeschalteter Bildschirm
kostet nur seinen eigenen Thread.

## Erlaubte Adressen

Eine Positivliste, geprüft bei der Eingabe und bei jeder Anfrage noch einmal:

* eine IPv4-Adresse des Hallennetzes: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` oder Link-Local `169.254.0.0/16`, in
  gewöhnlicher Punktschreibweise (keine Hex-, Oktal- oder Kurzformen), oder ein Name auf `.local`;
* nur einfaches `http` auf Port `8080` (`192.168.1.50`, `192.168.1.50:8080` und `http://192.168.1.50:8080` sind dieselbe
  Adresse); kein Benutzer, kein Pfad, keine Query;
* ein `.local`-Name wird pro Anfrage einmal aufgelöst, und jede Adresse daraus muss im Hallennetz liegen; verbunden wird mit
  der geprüften Adresse, nicht noch einmal mit dem Namen;
* Weiterleitungen werden nie befolgt.

## Status je Bildschirm

Die Karte zeigt je Bildschirm das letzte Ergebnis:

| Status | Bedeutung |
|---|---|
| Gesendet: `<Modus>` | der Bildschirm hat den Modus |
| Freigegeben | die Bildschirme wurden freigegeben (`DELETE`) |
| Nicht erreichbar | keine Antwort innerhalb von 2 Sekunden |
| Der Bildschirm lehnt die Kopplung ab | der Bildschirm antwortete 401 oder 403: entfernen und neu koppeln |
| Der Bildschirm kennt diesen Modus nicht | der Bildschirm antwortete 400 „Unbekannter Modus.“: die StadionUhr gibt den Bildschirm frei (`DELETE`), er folgt wieder seinem Plan; den Modus in `stadionuhr.modeMap` eintragen |
| Zu viele Anfragen | 429, später neuer Versuch |
| Der Bildschirm hat schon zu viele Kopplungen | der Bildschirm antwortete beim Koppeln 409: auf seiner Admin-Seite alte Kopplungen entfernen |
| Die Adresse zeigt nicht ins lokale Netz | ein `.local`-Name wurde auf eine Adresse außerhalb des Hallennetzes aufgelöst |

Eine Logzeile entsteht einmal, wenn ein Bildschirm ausfällt, und einmal, wenn er wieder da ist. Sie enthält nie Token oder Code.

## Grenzen

* Der Modus wird einmal pro Sekunde gelesen. Beim Ein- und Ausschalten von Eisdisco kann bis zu eine Sekunde lang ein Zwischenstand
  gelesen werden, sodass ein Bildschirm kurz die Szene des anderen Modus zeigt, bevor die richtige ankommt.
* Welche Modi die Bildschirme freigeben, steht nur in config.json (`release`); es gibt dafür noch keine Oberfläche. Gültig sind nur
  die sechs Modusnamen und `idle`; alles andere wird ignoriert.

## Zuordnung auf der Signage-Seite

Die Signage-Konfiguration ordnet diese Namen in `stadionuhr.modeMap` Szenen zu. Ordne die zu, die du willst; ein Modus, der nicht
in der Zuordnung steht, erscheint als „kennt diesen Modus nicht“, und der Bildschirm behält seinen Plan. Beispiel:

```json
"stadionuhr": { "modeMap": {
  "game": "scene-game", "pregame": "scene-pregame", "eisdisco": "scene-disco",
  "freier-lauf": "scene-public", "eiskunstlauf": "scene-figure", "training": "scene-training"
} }
```

## Zurück auf eine Version ohne Signage

Eine StadionUhr-Version ohne die Signage-Anbindung kennt den config.json-Abschnitt `signage` nicht und würde dessen Tokens in
normale Backups schreiben. Vor einem Rollback auf eine solche Version den Abschnitt `signage` aus config.json entfernen, und zwar
bevor ein Backup gemacht wird. Die Kopplungen an den Bildschirmen bleiben, bis sie auf deren Admin-Seiten widerrufen werden.

## Speicherung und Backup

Die gekoppelten Bildschirme stehen im config.json-Abschnitt `signage` (`screens` mit Name, Adresse, Token-ID, Token und
Kopplungszeit, dazu `release`). Das Token ist ein Geheimnis: config.json wird mit Modus 0600 geschrieben, die Admin-Seite und die
API zeigen es nie, es wird nie geloggt, und der Abschnitt ist ein Backup-Geheimnis (ein Backup ohne Geheimnisse lässt ihn weg; eine
Wiederherstellung mit Geheimnissen bringt ihn zurück). Die Routen stehen in [API.de.md](API.de.md#signage-bildschirme-stadionuhrapi_signagepy).

## Nicht an Hardware geprüft

Alles oben ist gegen einen Test-Bildschirm auf demselben Rechner getestet. Noch nicht an einem echten Hockey-Signage-Pi geprüft:
das Koppeln mit einem echten Code, die echten Antworten (Statuscodes und Bodys) von `PUT` und `DELETE /lan/v1/mode`, die
`.local`-Namensauflösung (mDNS) auf dem Pi und das Verhalten eines Bildschirms, der während eines Spiels neu startet.
