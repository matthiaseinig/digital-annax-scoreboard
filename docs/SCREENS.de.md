[English](SCREENS.md) | Deutsch

# Bildschirme: ein Leitfaden zur App

Jeder Bildschirm des StadionUhr-Panels, wofür er da ist, seine Bedienelemente und die typischen Abläufe. Das Panel läuft auf dem
Touch-Display des Pi und in jedem Browser im Hallennetzwerk (`http://<hostname>.local:8080/panel`); was ein Gerät darf, hängt davon
ab, wie es gekoppelt ist ([CONNECTING.de.md](CONNECTING.de.md#6-handys-bediener-trainerseite-notfall-blatt)).

Die App wird mit deutscher Oberfläche ausgeliefert. Die Buttons sind hier so zitiert, wie die App sie zeigt, zum Beispiel
**Strafe**. Die Oberfläche lässt sich unter **Mehr** > **Sprache** auf Englisch umstellen. Die Screenshots zeigen fiktive Mannschaften
(EV Nordstadt gegen EC Südhafen) auf dem Mock-Server; die Uhr, der Hinweis "Kein Audio-Player (mpv) installiert" und die leeren
Playlists spiegeln also einen Rechner ohne Audio wider, keinen Fehler. Die Screenshots werden mit `scripts/screenshots.mjs`
([../CONTRIBUTING.md](../CONTRIBUTING.md)) neu erzeugt.

Inhalt:
[Navigation](#navigation) |
[Startseite](#startseite) |
[Spielvorbereitung](#spielvorbereitung) |
[Spiel](#spiel) |
[Strafen](#strafen) |
[Modus](#modus) |
[Die Anzeige auf dem Display](#die-anzeige-auf-dem-display) |
[Musik](#musik) |
[Eisdisco und die Eismeister-Seite](#eisdisco-und-die-eismeister-seite) |
[Licht](#licht) |
[Mehr](#mehr) |
[Admin](#admin) |
[Trainer-Handy](#trainer-handy) |
[Bildschirmschoner](#bildschirmschoner) |
[Typische Abläufe](#typische-abläufe)

## Navigation

Die obere Leiste ist auf jedem Bildschirm außer dem Bildschirmschoner zu sehen:

* **Start** (ganz links oder rechts, mit einem Türsymbol): zurück zur Startseite. Es beendet oder setzt das Spiel nie zurück und ist
  gesperrt, solange die Spieluhr läuft.
* Die Tabs **Spiel**, **Musik**, **Licht**, **Eisplan** (auf einem breiten Bildschirm links die Tag-Buttons über einem Monatskalender, ein Tipp auf einen Tag zeigt ihn, rechts die Einträge dieses Tages, die für sich scrollen; auf dem Handy nur die Einträge, ein Tipp auf das Datum öffnet den Kalender. Die Zeilen sehen aus wie die Eisplan-Spalte auf **Start**. Ein Eintrag, der etwas startet, hat einen Button, der sagt was: **Eisdisco starten**, **Freier Lauf starten**, **Eiskunstlauf starten**, **Training starten**, **Young-Celtics-Spiel starten**, **Celtics-Spiel starten**; ein Eintrag ohne Start hat keinen Button), **Modus** und, nur als Symbol (drei Punkte), **Mehr** (der Name ist Tooltip und zugänglicher Name). Läuft ein Spiel (auch in der Pause), ist der Tab **Spiel** auf jeder Seite hervorgehoben, mit einem kleinen
  laufenden Punkt, damit der Weg zurück zum Spiel immer klar ist.
* Bei breiteren Layouts (wie in den Admin-Screenshots): ein Play- oder Pause-Button für die Musik, der Lautstärke-Button, der
  Lichtzustand, der **HUPE**-Button, die Uhrzeit und der Ein/Aus-Button (Neu starten oder Herunterfahren).
* Die Uhr rechts ist die Uhrzeit (sie braucht eine synchronisierte Systemuhr, siehe [INSTALL.de.md](INSTALL.de.md#8-erste-inbetriebnahme-und-admin)).
* Ein Banner **Update verfügbar** erscheint, wenn eine neuere Version existiert ([UPDATING.de.md](UPDATING.de.md)).

Ein Gerät, das nicht gekoppelt ist, ist ein Zuschauer: Es sieht nur die Live-Tafel und die Uhr, ohne Tabs.

## Startseite

![Startseite](screenshots/start.png)

Hier beginnt jeder Abend: wählen, **was die Tafel tut**. Links zwei Spalten mit Modus-Kacheln, rechts der Eisplan als dritte Spalte.
Die Kacheln lesen sich zeilenweise: **Celtics** (Senioren, standardmäßig DEB Senioren: 3 x 20 Minuten, Stoppzeit, 15 Minuten Pause, ein Timeout von 30 s pro Mannschaft; Senioren-Termine im Eisplan starten immer DEB Senioren;
**Varianten** öffnet die Varianten: BEV Standard mit 18 Minuten Pause und die beiden Freundschaftsspiele, **Freundschaftsspiel** 3 x 20 und **Freundschaftsspiel kurz** 3 x 15)
und **Nachwuchs**; **Freier Lauf** und **Eisdisco**; **Eiskunstlauf** und **Hobby 2x30**; **Training** (nur Musik) und **Training mit Wechselhupe**;
danach die gespeicherten eigenen Modi und **Eigener Modus**. Ein Spielmodus öffnet die [Spielvorbereitung](#spielvorbereitung); ein Musikmodus öffnet seine
[Musikseite](#eisdisco-und-die-eismeister-seite).

Die Spalte **Eisplan** listet, was heute noch kommt, und die Termine von morgen, jeweils mit Uhrzeit, Titel und Altersklasse, der laufende Termin markiert.
Ein Termin, der einen Modus vorschlägt, hat einen Button **Start**: ein Tipp startet diesen Modus (zum Beispiel U13 bei einem U13-Spiel), genau wie seine Kachel.
Ist ein Spiel auf der Tafel, kommt dieselbe Rückfrage zuerst, nichts wird stillschweigend ersetzt. Ein **Spiel von heute** wird auf einer unberührten Tafel mit diesem Tipp
übernommen wie mit **Aus dem Eisplan übernehmen** im Tab Eisplan: beide Mannschaften, der Modus und der geplante Spielbeginn (so läuft das automatische Aufwärmen), dann öffnet
sich die Spielseite. Steht etwas auf dem Spiel (ein gespeichertes Spiel wird noch angeboten, ein Testspiel oder eine Übung läuft, das Aufwärmen eines anderen Termins läuft), kommt
zuerst die Rückfrage des Tabs Eisplan, mit **Abbrechen** und **Celtics-Spiel starten** (oder dem Young-Celtics-Namen). Spiele anderer Tage und Termine, die kein Spiel sind, starten nur den Modus, wie bisher.
Termine ohne Modusvorschlag (Training, Vermietung) erscheinen ohne Button.
Ohne Eisplan sagt die Spalte, wo er eingerichtet wird (**Admin** > **System** > **Eisplan**). Die Startseite sehen nur gekoppelte Bediengeräte. Oben: der Button für das Shelly-Hallenlicht (hier "Shelly nicht eingerichtet"),
**HUPE**, der Musikstatus mit **ABSPIELEN** und die Lautstärke. Über den Kacheln steht nur die rote Leiste: Solange ein Spiel auf der Tafel ist oder ein Musik-Modus läuft, nennt sie es, und ihre Taste öffnet nur diese Seite;
ein gespeichertes Spiel, das nicht auf der Tafel ist, wird als **Spiel fortsetzen** oder **Verwerfen** angeboten. **Verwerfen** (#233) verwirft es, und die Tafel zeigt nur noch die Uhrzeit (Spielstand, Drittel und Strafen dunkel), die Rückfrage sagt das; ein Spiel auf der Tafel wird mit **Spiel abbrechen** entfernt. Läuft inzwischen ein Spiel oder hat sich der Save geändert (ein anderes Gerät), ändert sich nichts: das Panel meldet es in seiner Sprache (etwa "Inzwischen läuft ein Spiel. Bitte neu laden.") und lädt die Karte neu. Ein vorbereitetes Pregame (Aufwärm-Countdown, ein Testspiel) bleibt, wie es ist. Der Tab **Spiel** führt ebenfalls zurück zum laufenden Spiel.

Kein Spiel wird ohne Frage ersetzt, egal von welchem Gerät aus (#442). Hat ein anderes Gerät ein Spiel begonnen, das dieses Panel noch nicht zeigt, fragt ein Modus oder die
Eisdisco: "Auf der Tafel steht schon ein Spiel: EV Nordstadt 2:1 EC Südhafen, Drittel 2, 12:00. Dieses Spiel beenden und neu beginnen?". Solange ein unterbrochenes Spiel
angeboten wird, fragen **Countdown starten** und **Spiel beginnen** einmal je neuem Spiel: "Ein unterbrochenes Spiel ist noch gespeichert: ... Trotzdem ein neues Spiel beginnen?"; in der
Rückfrage des Eisplans und in der zu einem HockeyOnline-Spiel, das nicht Live ist, steht dieser Satz gleich mit. **Abbrechen** ändert nichts. War das neue Spiel ein Versehen:
nach **Spiel abbrechen** bietet die Startseite das ersetzte Spiel als **Vorheriges Spiel fortsetzen** an, bis zu 4 Stunden lang.
Es bleibt dort auch nach weiteren Versehen, einem zu früh gestarteten Countdown und einem Neustart, bis es fortgesetzt oder verworfen wird. Mit dem Fortsetzen kommen auch seine
Teams zurück: Namen, Farben und Wappen, auch wenn die Teams auf der Tafel inzwischen geändert wurden. Ein Spiel, das zu Ende ist, wird nicht angeboten, und es fragt auch nichts danach.

**Training mit Wechselhupe** hat Buttons für 20, 27, 30 und 45 Minuten. Der Button mit der Stoppuhr daneben ist für jede andere
Zeit: Dauer (1 bis 90 Minuten) und Abstand der Wechselhupe wählen, dann **Training starten**.

Der Ein/Aus-Button öffnet **Neu starten** und **Herunterfahren**; Letzteres schaltet den Pi sauber aus
([INSTALL.de.md](INSTALL.de.md#12-herunterfahren-vom-panel)).

## Spielvorbereitung

![Spielvorbereitung](screenshots/pregame.png)

Alles vor dem ersten Bully, auf dem Tab **Spiel**. In der Mitte zeigt die Tafel **AUFWÄRMEN** mit einer großen Uhr; **Uhrzeit** zeigt
die Tageszeit auf der Anzeigetafel, **Countdown** zählt bis zum Start herunter (**Zeit stellen** stellt die Zeit als MM:SS
mit dem Zahlenfeld ein, auch während er läuft; **COUNTDOWN STARTEN** startet ihn, **Zurücksetzen** setzt zurück; bei 0:00 ertönt die Hupe
und die Tafel zeigt den Spielbeginn). Ein Spiel, das aus dem Eisplan mit einem Spielbeginn gestartet wurde, braucht das nicht: das Aufwärmen
läuft von selbst von 30 bis 15 Minuten vorher, die Hupe ertönt 2 Sekunden, danach zählt das Panel bis
zum Spielbeginn herunter (**BIS SPIELBEGINN**, ohne Hupe). Die Tafel zeigt so lange die Uhrzeit und ab einer Minute vor dem Spielbeginn,
oder sobald du **SPIEL BEGINNEN** tippst, die Startzeit des Spiels. **Pause**, **Zurücksetzen** oder **Uhrzeit** schalten das ab. **HUPE** lässt
die Hupe ertönen, **EINLAUF STARTEN** spielt die Einlaufmusik und das Einlauflicht. Unter **SPIEL EINRICHTEN**: **Mannschaften und
Spielmodus** (die Seite [Modus](#modus)) und **HockeyOnline: Nicht verbunden**
([CONNECTING.de.md](CONNECTING.de.md#7-hockey-online)). **SPIEL BEGINNEN** verlässt die Spielvorbereitung; die Spieluhr wird dann von
Hand gestartet. Links: ein kleiner Musikplayer mit der Playlist und **Bluetooth / Handy**; rechts: die Lichtsteuerung (**Lichtsteuerung**
automatisch für Tor und Torjubel, die Einlauf-Buttons **Intro**, **Einlauf 1**, **Einlauf 2** und **Licht aus**).

## Spiel

![Spielseite](screenshots/spiel.png)

Die Seite, auf der der Zeitnehmer lebt, der Tab **Spiel**. Layout: die Heimmannschaft links, der Gast rechts, die Spieluhr in der Mitte.

| Bedienelement | Was es tut |
|---|---|
| **Uhr steht** (rot) / **Uhr läuft** (grün), der große Button | zeigt den Zustand der Spieluhr, ein Tippen startet oder stoppt sie (in der Pause startet es das nächste Drittel). Steht die Uhr am Ende der Spielzeit, erklärt die App, warum sie nicht startet, und bietet den Anfang der Spielzeit an (**Auf 0:00 stellen**, rückwärts zählend die Spielzeit, etwa **Auf 20:00 stellen**) |
| **- / +** neben jedem Spielstand | ein Tor zurücknehmen oder hinzufügen. Ein Tor spielt auch den Torsound und das Torlicht, wenn sie an sind |
| **Drittel beenden** | beendet das aktuelle Drittel, mit einer Bestätigung (siehe [Abläufe](#typische-abläufe)). Danach **Nächstes Drittel** |
| **Uhr stellen** | korrigiert die Spielzeit; zählt die Uhr vorwärts, sagt das der Titel |
| **Spielmodus ändern** | öffnet die Seite [Modus](#modus) |
| **Auszeit** (eine pro Mannschaft) | startet die Auszeit der Mannschaft; der Button wird zu **Auszeit beenden (30 s)**, solange sie läuft. Der Mannschaftskopf zeigt **Auszeit: 1** (verbleibende Auszeiten) |
| **Torhüter** (neben Auszeit, Zeile in halber Höhe) | öffnet den Torhüterwechsel (**Torhüterwechsel**, ohne Nummer: **Wechsel** und **Leeres Tor**, bei leerem Tor **Zurück ins Tor**; jeder Schritt steht im Verlauf, wer es war, trägt man später in hockey-online nach); der Button wird blau und zeigt **Tor leer**, solange das Tor leer ist. Auch im Verlauf erreichbar |
| **Strafe** (eine pro Mannschaft) | öffnet den Strafendialog ([Strafen](#strafen)); die Strafenzeilen darüber zeigen **#12 2:00** und so weiter |
| **Alle Strafen** | öffnet die [Strafenseite](#strafen) |
| **HUPE** | die Hupe an der Tafel: Sie ertönt, solange der Button gehalten wird (ein kurzes Tippen gibt einen kurzen Stoß; nach 10 s Dauerton pausiert sie) |
| **Play/Pause** (Musikstreifen) | pausiert den laufenden Song, sonst nichts; der nächste Uhrstopp startet die Unterbrechungsmusik, der Uhrstart beendet sie (Issue #372: es gibt kein MUSIK STOPP mehr) |
| kleine Buttons über der Uhr | die Glühbirne und **Licht aus** (Licht), **Spiel** und **Verlauf** (Spielansicht und Verlauf der Ereignisse) |

Die "10 MIN"-Plätze neben den Strafen jeder Mannschaft sind die 10-Minuten-Disziplinarstrafen. Sie laufen auf der Tafel nie in den
Strafzeit-Ziffern, nur als "10 Min"-Punkt (er blinkt in den letzten 10 s): "10 Min frei" heißt frei. Die Tafel hat zwei Punkte je
Mannschaft; eine dritte Disziplinarstrafe steht im Platz neben der dritten Zeile mit "ohne Punkt", bis ein Punkt wieder frei ist
(10 s nachdem einer abgelaufen ist). Die Zeile unter der Uhr zeigt das Drittel (**P2**) und die Spielphase.

## Strafen

![Strafendialog](screenshots/strafe-neu.png)

**Strafe** öffnet **Strafe eingeben**. Die Spielernummer auf dem Pad antippen (oder als **ohne Nummer** lassen), die Mannschaft wählen,
dann die Strafe antippen: **2** (**Kleine Strafe**), **2+2** (doppelte Kleine Strafe), **2+10** (Kleine Strafe, dann Disziplinarstrafe),
**5** (**Große Strafe**), **10** (**Disziplinarstrafe**), **5+SD** (Große Strafe plus Spieldauer-Disziplinarstrafe). Das Antippen trägt
sie sofort ein. An einer Tastatur: Ziffern sind die Spielernummer, H oder G die Mannschaft, Enter gibt 2 Minuten.

Auf der Spielseite öffnet das Antippen einer **freien** Strafenzeile (Zeile 1 oder 2 einer Mannschaft) dieselbe Eingabe für genau diese Zeile
(#262): die Mannschaft steht fest, die **10** ist aus (sie hat keine Strafuhr). Ist die Zeile inzwischen belegt, sagt das Panel es und bietet
**Normal einsetzen** an (die übliche Verteilung: erste freie Zeile, sonst wartend). Das Antippen einer **belegten** Zeile öffnet ihre Bearbeitung, wie unten.

![Laufende Strafe bearbeiten](screenshots/strafe-bearbeiten.png)

Eine Strafenzeile auf der Spielseite antippen, um sie zu bearbeiten: **-1:00**, **-10 s**, **-1 s**, **+1 s**, **+10 s**, **+1:00**
ändern die Zeit; **Zeit eingeben** tippt die Zeit ein, **Nummer ändern** und **Name bearbeiten** ändern den Spieler; **Aufgehoben**
markiert die Strafe als aufgehoben (Hinweis an der Zeile: "Aufgehoben (gleichzeitig)"): kein Tor gibt sie frei, sie zählt nicht für das Powerplay und steht nicht auf der Anzeigetafel (hier läuft sie weiter); nochmals antippen nimmt es zurück, **Freigeben** beendet sie. **Folgestrafe für diesen
Spieler**: **+ 2 Min** oder **+ 5 Min** wartet, bis eine Zeile frei ist. **Fertig** schließt den Dialog.

![Strafenseite](screenshots/strafen.png)

**Alle Strafen** zeigt beide Mannschaften nebeneinander: zwei Zeilen pro Mannschaft (**ZEILE 1**, **ZEILE 2**, die beiden Spieler,
die gleichzeitig auf der Tafel absitzen), die wartenden Strafen, die 10-Minuten-Plätze und pro Zeile dieselben Zeit-Buttons sowie
**Aufgehoben** oder **Freigeben**. Der Schalter **Automatische Freigabe** lässt ein Tor im Powerplay die kürzeste Kleine Strafe beenden;
gehaltene Strafen bleiben. **Zurück** geht zum Spiel.

## Modus

![Modusseite](screenshots/modus.png)

Der Tab **Modus** enthält die Einstellungen **dieses Spiels**, zum Beispiel **Senioren (DEB)** mit 3 x 20 Minuten: Anzahl der Drittel
(**Drittel**), Minuten pro Drittel, Pause (**Pause (Min)**), Auszeiten pro Mannschaft und ihre Länge sowie die Zählrichtung
(**Vorwärts**, **Rückwärts**) und die letzte Minute mit Zehnteln und Hundertsteln (Standard an: die Tafel zeigt die Restzeit von 59:99 bis 0:00, auch bei Vorwärtszählung; das Panel beschriftet die Uhr dann mit **Restzeit**). **Übernehmen** speichert eine Änderung. Die
mittlere Karte ist **Hupen**: die Wechselhupe (**Wechselhupe**, für Training mit festem Intervall) sowie die Hupe am Ende eines
Drittels, einer Pause und einer Auszeit sowie **Hupe 3 Min vor Pausenende** (einmal 3 Sekunden, 3 Minuten vor dem Ende der Pause: ab U13 aufwärts an, bei U11 und kleiner aus; eine Pause von 3 Minuten oder weniger bekommt sie nie; auch ein Schalter im **Eigenen Modus**); darunter **Drittel korrigieren** (das auf der Tafel angezeigte Drittel korrigieren) und die
vorsichtigen **Spiel zurücksetzen** und **Tafel leeren**. Die rechte Karte legt die beiden **Mannschaften** fest: Name, Kurzname, Farbe
und Wappen. **Zurück zum Spiel** kehrt zurück; **Modus wechseln** ändert den Modus.

![Mannschaftsauswahl](screenshots/modus-teamwahl.png)

**Mannschaft wählen** öffnet die Mannschaftsbibliothek mit einem Suchfeld. **In Liga suchen** durchsucht die Ligadaten, **Eigenen Verein
anlegen** fügt einen Verein mit Farbe und Wappen hinzu, **Schließen** schließt.

## Die Anzeige auf dem Display

![Die Tafelansicht](screenshots/anzeige.png)

Die Vollbild-Anzeigetafel für einen zweiten Bildschirm oder einen Fernseher: Mannschaftsnamen und Farben, große Spielstände, die
Spieluhr mit dem Drittel (**P2**) und die Strafenzeilen jeder Mannschaft unter ihrer Karte. Öffnen über **Mehr** > **Anzeige** oder
mit der URL `http://<hostname>.local:8080/panel#board`, dann **Vollbild** antippen; **Zurück** verlässt sie. Ein nicht gekoppelter
Browser zeigt diese Ansicht von selbst, was ein Zuschauerbildschirm braucht.

## Musik

![Musikseite](screenshots/musik.png)

Der Tab **Musik** ist der Player. Oben der Player: Titel, Fortschritt, zurück, Wiedergabe oder Pause, weiter, Zufallswiedergabe und
Wiederholen sowie der Lautstärkeregler. Darunter: die Quelle (**Playlists** mit der Playlist-Auswahl, **USB-Stick** und **Bluetooth /
Handy**), die Titelliste der gewählten Playlist, **Aus der Bibliothek** (aus der Bibliothek hinzufügen) und **Bearbeiten**. Die Playlist-Auswahl ist ein Touch-Blatt mit großen Zeilen, der Titelanzahl, der
aktuellen Liste markiert und Gruppenüberschriften (Spiel, Eisdisco, Weitere, Eigene); **Playlists verwalten** steht unten darin. Ein Tipp auf einen Titel spielt ihn ab. **Bearbeiten** zeigt je Titel einen
Ziehgriff und eine Löschtaste; **Verwerfen** und **Speichern** beenden es, vor **Speichern** ändert sich nichts. **Duplizieren** (Issue #447, neben **Bearbeiten**, auf dem Panel auch unter Admin > Sounds > Playlists und beim Trainer-Handy in **Meine Playlists**) legt auf dem Gerät in einem Schritt eine Kopie an ("Name (Kopie)", dieselben Titel in derselben Reihenfolge, an keinem Ereignis), wählt sie und öffnet den Namensdialog zum Ändern; auf dem 800x480-Panel steht die Taste wie ihre Nachbarn als Symbol mit Beschriftung (Tooltip). Läuft ein Spiel, spielt Play im Spiel die Unterbrechungsliste und in der Pause die Pausenliste,
gleich welche Liste gewählt ist. Ereignismusik (Einlauf, Tor, Hupe) kommt aus den Regeln in Admin > Sounds. Regeln
wie "stumm, solange die Uhr läuft" stehen in [SOUND.de.md](SOUND.de.md). Die Pause-Taste pausiert nur, auch im laufenden Spiel (Issue #372: kein MUSIK STOPP).

Das Cover des laufenden Titels erscheint groß links im Player, klein in jeder Listenzeile und im Streifen auf der **Spiel**-Seite
(Cover, Titel mit Umbruch auf zwei Zeilen, Zeit rechtsbündig an fester Stelle, **Play/Pause**); ein Titel ohne Bild zeigt ein Notensymbol
([Titelbilder](SOUND.de.md#titelbilder)).

## Eisdisco und die Eismeister-Seite

![Eisdisco](screenshots/eisdisco.png)

Ein Musikmodus (Startseite: **Eisdisco**, **Freier Lauf**, **Eiskunstlauf**, **Training**) zeigt die Tageszeit auf der Anzeigetafel,
spielt eine Playlist mit Zufallswiedergabe und Wiederholen und hält **HUPE** bereit. **Beenden** stoppt den Modus und kehrt zur
Startseite zurück. Der orange Hinweis sagt, dass die Tageszeit erst angezeigt werden kann, wenn die Uhr synchronisiert ist.

![Eismeister-Seite](screenshots/eismeister.png)

**Mehr** > **Eismeister** ist die Seite für das Handy des Eismeisters: Sie startet **Freier Lauf**, **Eiskunstlauf**, **Training** oder
**Eisdisco**, beendet den Modus (**Beenden**), spielt die Hupe und steuert die Musik und **Licht-Automatik**. **Gerät koppeln** zeigt
den QR-Code. Solange die Tafel im **Leerlauf** ist, zeigt sie keine Tageszeit. Der Pfeil oben links geht zurück zum Start; auf einem Handy erscheint das Angebot "Eismeister-Seite öffnen?" auf dieser Seite nicht.

## Licht

![Lichtseite](screenshots/licht.png)

Der Tab **Licht** ist die Seite des Bedieners für das Showlicht. Das Bild der Eisfläche zeigt die beiden Tore (**Tor Links**,
**Tor Rechts**) und die Mitte (**Mitte**) und welche Seite angreift (hier "NOR greift an" im ersten Drittel). **Licht-Automatik**
schaltet das automatische Torlicht und den Torjubel **für dieses Spiel** ein (sie ist nach jedem neuen Spiel aus). **Heim spielt im 1.
Drittel** **links (Wertach)** oder **rechts (Waldstr.)** sagt dem System, welches Tor zu welcher Mannschaft gehört. Der Hallenlicht-Knopf (Shelly) steht in der ersten Reihe daneben, also im ersten Bild. Weiter unten: die
Einlauf-Buttons und die vollständige Liste der Show-Buttons. Die Einrichtung (Daslight-Laptop, Rollen, Shelly) steht in Admin > Licht
([unten](#admin), [LIGHTS.de.md](LIGHTS.de.md)). Das grüne "Verbunden" zeigt die Verbindung (hier der Simulator).

Die Eisfläche (#245): Läuft kein Spiel auf der Tafel (Leerlauf, Training, Freier Lauf, Eisdisco), ist sie neutral: graue Tore und
"Heim greift an". In einem Spiel hat jedes Tor die Farbe der Mannschaft, die darauf schießt, dieselbe wie der Punkt dieses Endes in der
Legende unter der Eisfläche; der Pfeil nennt die Heimmannschaft (Kürzel, sonst Name, sonst "Heim"). Die vier Lampen (**Tor Links**,
**Mitte**, **Tor Rechts**, **Strafbank**) sind antippbar: Ein Tipp schaltet die zugeordnete Touch-Taste (derselbe Tastendruck wie in
der Tastenliste; die Lampe pulsiert, bis Daslight antwortet, und leuchtet, solange sie an ist; ein Tipp schaltet die echte Daslight-Taste
auch im Testmodus, und eine Ablehnung des Servers, etwa durch die Ratenbegrenzung, kommt als Meldung). Eine Lampe ohne zugeordnete Taste ist abgedunkelt und ein Tipp zeigt, was in Daslight anzulegen ist. Ohne
Shelly sagt der Hallenlicht-Schalter, wo er eingerichtet wird (Admin > Licht > Shelly).

## Mehr

![Seite Mehr](screenshots/mehr.png)

**Mehr** bündelt die Geräteeinstellungen: **Sprache** (Deutsch oder English), **Darstellung** (automatisch, hell, dunkel), **Dieses
Gerät**: **Hupe hier abspielen** spielt die Hupe auch auf diesem Gerät, **Bildschirmtastatur** (automatisch, an, aus). Rechts:
**Eismeister**, **Anzeige** (die Tafel), **Neues Spiel** (einen Modus wählen oder ein Spiel fortsetzen), **Übungsmodus** (ein Übungsspiel
Schritt für Schritt, ohne hockey-online) und **Admin**.

## Admin

![Admin-Startseite](screenshots/admin.png)

**Admin** liegt hinter der PIN (Standard `0000`, die gelbe Leiste fordert mit **PIN ändern** zum Ändern auf). Es sperrt sich nach 10
Minuten selbst (**Sperrt in 9:58**); **Sperren** sperrt sofort. Die Kacheln:

| Kachel | Wofür |
|---|---|
| **Fernbedienung** | Handys und Tablets als Bediener koppeln |
| **Notfall-Zugang** | das Notfall-Blatt |
| **API-Zugriff** | Tokens für Skripte, Sicherung |
| **Signal-Assistent** | die Tasten eines anderen Controllers aufzeichnen |
| **Eigene Befehle** | gelernte Telegramme als Buttons |
| **Experimentell** | Effekte (Tor- und Strafzeit-Ziffern), Rohdaten, Aufzeichnungen |
| **WLAN** | WLAN, feste Adresse |
| **Licht** | Daslight-Laptop, Rollen, Einlauf-Buttons, Shelly |
| **Sounds** | Playlists, Ereignisse, Ausgabe, Bibliothek, weitere Werkzeuge |
| **Testmodus** | Signale einzeln an die Tafel senden, zur Leitungsprüfung vor Ort |
| **System** | Senden, PIN, Version, neue Versionen (Update), Logo, Eisplan |

### Testmodus

Kachel **Testmodus** (Admin entsperrt): **Testmodus starten** fragt einmal nach und stoppt dann alles, was das Gerät sonst von selbst sendet.
Auf **jeder** Seite zeigt eine gelbe Leiste unter der Kopfleiste **TESTMODUS: Das Gerät sendet nichts von selbst**; **HUPE** und die Uhr-Taste
sind grau und antworten mit dem Hinweis, dass nur auf der Testseite gesendet wird. Die Uhr darf beim Start nicht laufen.

Die Testseite hat: **Leitung** (XP oder XD), **Baudrate** und **Parität** (gelten nur auf dieser Leitung und nur im Testmodus), dann die
Sendeknöpfe, jeder sendet genau einmal: **Leitungstest-Muster** (mit Schalter **Alle 2 s wiederholen**), **Zeit senden** (MM:SS), **Alle
Segmente an**, **Tafel leer**, **Stand senden**, **Strafzeit-Paar**, **Hex senden** (höchstens 64 Bytes) und **Hupe (kurz)** (erst nach einer
Rückfrage). **Alles stoppen** beendet die Wiederholung. Das **Protokoll** zeigt je Sendung Zeit, Leitung, Hex, was die Tafel zeigen soll und
OK oder den Fehler (gelb). **Testmodus beenden** fragt nach; danach sendet das Gerät wieder normal. Die Polarität ist A/B am Stecker, vor dem
Umstecken die Sicherung der Tafel ausschalten.

Die Karte **Tafel** zeichnet die ANNAX-Tafel: oben die Uhr (mm:ss), darunter der Stand (Heim, Gast) mit der Periodenziffer, links die
Strafzeilen Heim und rechts Gast (je 2 Zeilen mit 2 Ziffern) mit ihren zwei **10**-Lampen. Jede 7-Segment-Ziffer ist ein eigener Knopf
(mindestens 36 px hoch, die Tafel passt auf ein Handy im Hochformat). Ziffer antippen, dann eine Taste (**0** bis **9**, **Leer**): so wird
sie gesetzt; gesendet wird erst mit dem einen Knopf **Tafel senden** (Uhr und Stand an XP, die Strafzeiten an XD). Der gelb gestrichelte
Block **Versuch** ist ein Experiment: jedes sichtbare ASCII-Zeichen geht unverändert in die gewählte Ziffer, um zu sehen, was die Tafel
zeigt, und beim Stand gibt es die Codes **A** bis **E** (die rohen Nibbles 0xA bis 0xE). Ziffern mit so einem Zeichen sind mit **Versuch**
markiert. Das Protokoll zeigt das Hex aller vier Telegramme.

### System

![Admin, System](screenshots/admin-system.png)

Karte **Tafel**: der Schalter **An die Tafel senden** (aus heißt, der Pi hört nur zu, bis zum nächsten Start) und die Gerätedaten
(Adresse, Version, Transport, Rolle). Karte **Sicherheit**: **PIN ändern**, **Sperren**. Karte **Update**: **Installiert**, **Neueste Version**, **Zuletzt geprüft**,
**Was ist neu**, **Jetzt prüfen** und **Update installieren**; das Update-Banner und `#admin/system/update` öffnen die Seite System
direkt bei dieser Karte. Wie Updates funktionieren: [UPDATING.de.md](UPDATING.de.md). Karte **System-Zustand**: CPU-Temperatur,
Last, freier Speicherplatz. Karte **Leitungstest**: **XP**, **XD** oder beide wählen und **Test starten** sendet feste Testtelegramme an die Tafel
(siehe [CONNECTING.de.md](CONNECTING.de.md)). Weiter unten: **Vereinslogo (Bildschirmschoner)** mit **Bildschirm drehen**, **Eisplan**
([CONNECTING.de.md](CONNECTING.de.md#8-eisplan-eiszeiten)) und **Spielort**.

### Fernbedienung

![Admin, Fernbedienung](screenshots/admin-fernbedienung.png)

Ein QR-Code: Mit einem Handy scannen, und das Handy darf das Spiel bedienen; jeder Code funktioniert nur einmal, **Neuer Code** erzeugt
den nächsten. **Gekoppelte Geräte** listet die gekoppelten Geräte (**Alle trennen** hebt alle Kopplungen auf). **Eismeister-Link für den
Computer** erzeugt einen festen Link für den Browser des Eismeisters. (Das Wort "null" neben den Buttons ist ein Anzeigefehler der
aktuellen Version.)

### Notfall-Zugang

![Admin, Notfall-Zugang](screenshots/admin-notfall.png)

**Notfall-Blatt erzeugen** erstellt das Blatt mit dem QR-Code, der jedes Gerät zum Bediener macht, wenn das Touch-Display ausfällt. Der
Code wird nur direkt nach der Erstellung angezeigt; ein neues Blatt macht das alte ungültig. **Mit dem Notfall-Blatt gekoppelt** listet
die Geräte, die es genutzt haben. Die Anleitung des Vereins: [NOTFALL.de.md](NOTFALL.de.md).

### API-Zugriff

![Admin, API-Zugriff](screenshots/admin-api.png)

**Neuer Token**: einen Namen eintippen (zum Beispiel "Scoreboard script") und **Erstellen**. Der Token wird einmal angezeigt;
**Tokens** listet sie mit der letzten Nutzung und **Widerrufen**. **Sicherung**: **Sicherung herunterladen** lädt die Konfiguration
als ZIP ohne PIN und Tokens herunter, **API-Referenz** öffnet [API.de.md](API.de.md).

### WLAN

![Admin, WLAN](screenshots/admin-wlan-update.png)

Karte **WLAN**: Funk an oder aus, **Netzwerke suchen**, **Verstecktes Netzwerk**. Karte **Feste Adresse**: **Diese Adresse behalten**,
**Adresse eingeben**, **Zurück zu DHCP**. Die Update-Karte ist zu **System** umgezogen; diese Seite hat einen Knopf **Zum Update**,
der dorthin führt (und die alte Adresse `#admin/network/update` auch). Die WLAN-Karte sagt "NetworkManager ist nicht installiert"
nur auf dem Mock-Server.

### Licht (Einrichtung)

![Admin, Licht](screenshots/admin-licht.png)

**Daslight-PC**: die Adresse des Laptops (**Suchen**, **Speichern**, **Neu verbinden**). **Zuordnung**: welche Touch-Taste der Show
welche Rolle übernimmt (**Torjubel**, **Tor Links**, **Tor Rechts**, **Mitte**, **Strafbank Heim**), mit einem Status ("gefunden",
"fehlt") und **Test** pro Rolle. Weiter unten: die Einlauf-Buttons, die Regeln und Zeiten, die Modi und das Shelly-Hallenlicht.

### Sounds

![Admin, Sounds](screenshots/admin-sounds.png)

Tabs in der Reihenfolge, die ein Bediener braucht: **Playlists**, **Ereignisse**, **Ausgabe**, **Bibliothek** und **Weitere Werkzeuge**.

**Playlists:** links die Liste der Playlists (Name, Anzahl der Songs, die Ereignisse, bei denen sie spielt), rechts die geöffnete
Playlist als Zeilen mit Titel, Interpret, Startpunkt und Länge (eine Zeile antippen ändert Start, Ende und Ausblenden). **Bearbeiten** öffnet
den Bearbeiten-Modus wie auf der Musik-Seite: Griffe zum Sortieren, der Papierkorb entfernt, **Verwerfen** oder **Speichern** (vor Speichern wird
nichts gesendet; zwischendurch anderswo hinzugefügte Songs bleiben erhalten). **Songs hinzufügen** öffnet ein Suchblatt: Songs aus der Bibliothek (oder vorhandene Kacheln)
anhaken und hinzufügen. Lange Listen zeigen nur, was auf dem Bildschirm ist; eine Playlist mit 250 Songs ist so flott wie eine mit 10.

**Ereignisse:** eine Zeile pro Spielereignis mit einem Satz, wann es spielt ("Wenn Heim ein Tor schießt, spielt die Playlist ..."),
die Playlist oder **Nichts** (gewählt im selben Auswahlblatt wie auf der Musik-Seite, kein Dropdown), **Automatisch**, **Zufall** und der Vorspann-Sound. Die Musik zwischen den Dritteln ist das Ereignis
**Pause**; **Drittelende** und **Spielende** spielen nichts, solange dort keine Playlist gewählt ist.

**Ausgabe:** Ausgabegerät, Absenkung, Musikpegel, Testton.

**Bibliothek:** Songs kommen vom **USB-Stick** auf das Panel (der Hauptknopf; am Panel der einfachste Weg), von einem Handy oder
Laptop (**Dateien wählen**, **ZIP hochladen**, Ziehen und Ablegen im Desktop-Browser; mp3, ogg, wav, m4a, flac) oder von einem
Computer mit dem Musik-Sync-Werkzeug ([API.de.md](API.de.md)). Ein Suchfeld findet Songs nach Titel, Interpret oder Dateiname.

**Weitere Werkzeuge:** alle Kacheln (suchen, bearbeiten, neu), die **Sicherungen** des Boards und, nur bei einer Verbindung zu
hockey-online, der **Import** aus hockey-online.

### Signal-Assistent

![Admin, Signal-Assistent](screenshots/admin-signal.png)

Misst, was ein Controller an die Anzeigetafel sendet: eine Taste am Original drücken, die Telegramme aufzeichnen, notieren, was die Tafel
zeigt. **Empfang** zeigt, ob Telegramme pro Leitung ankommen (**Leitung XP**, **Leitung XD**). Der gelbe Hinweis ist wichtig: Der
Empfang braucht die Empfangsverdrahtung, im Spielbetrieb (nur Senden) kommt nichts an. **Neues Gerät** und die Vorlage **Unbekanntes
Steuergerät** führen Schritt für Schritt, und **Export (ZIP)** gibt das Ergebnis weiter. Siehe [SIGNAL-ASSISTANT.de.md](SIGNAL-ASSISTANT.de.md).

## Trainer-Handy

![Trainerseite am Handy](screenshots/trainer-handy.png)

Die Seite, die ein Handy bekommt, wenn es als **Trainer** gekoppelt ist (**Trainer-Handy koppeln**, siehe
[CONNECTING.de.md](CONNECTING.de.md#6-handys-bediener-trainerseite-notfall-blatt)). Sie startet **Training**, **Freier Lauf** oder
**Eiskunstlauf** von einer unberührten Tafel aus (**Beenden** beendet es), steuert die Musik (Player, **Musik stoppen**,
Playlist-Auswahl) und das Hallenlicht, sonst nichts. Solange ein Spiel oder eine Eisdisco die Tafel belegt, sind die Buttons aus.

## Bildschirmschoner

![Bildschirmschoner](screenshots/bildschirmschoner.png)

Nach 10 Minuten ohne Berührung (Einstellung in Admin > System) wird das Display schwarz mit dem wandernden Vereinslogo, das es vor
Einbrennen schützt. Eine Berührung weckt es und löst darunter nichts aus. Er startet nicht, solange die Tafelansicht oder die
Eismeister-Seite geöffnet ist.

## Typische Abläufe

**Ein Spiel starten.**

1. **Start** > die Modus-Kachel wählen (zum Beispiel **BEV Standard**). Die Spielvorbereitung öffnet sich.
2. **Mannschaften und Spielmodus**: die Mannschaften wählen (**Mannschaft wählen**), Drittel und Zeiten prüfen, **Zurück zum Spiel**.
3. Optional: **HockeyOnline** (das Spiel verknüpfen), **Lichtsteuerung** an, **COUNTDOWN STARTEN** fürs Aufwärmen, **EINLAUF STARTEN**.
4. **SPIEL BEGINNEN**, dann beim Bully **Uhr steht** tippen. Die Uhr läuft; die Tafel zeigt Uhr, Spielstand und Strafen.

**Tore und Strafen.** **+** für die Mannschaft antippen, die getroffen hat. Für eine Strafe **Strafe** der Mannschaft antippen, die
Nummer, dann die Strafen-Kachel. Zum späteren Ändern die Zeile antippen; um alles zu sehen, **Alle Strafen** nutzen. Zwei 2-Minuten-Strafen, eine je Mannschaft, in derselben Unterbrechung werden von selbst als aufgehoben markiert (Hinweis "Aufgehoben (gleichzeitig)" an der Zeile, ein Tipp auf die Taste **Aufgehoben** nimmt es zurück); eine solche Strafe steht nie auf der Anzeigetafel. Ein Tipp auf die Taste bei einer der beiden nimmt beide zurück. **Freigeben** gibt eine Strafe frei.

**Auszeiten.** **Auszeit** der Mannschaft antippen, solange die Uhr steht. Die Auszeit läuft (standardmäßig 30 s) und endet von selbst
mit der Hupe, oder früher mit **Auszeit beenden**. Die verbleibenden Auszeiten stehen im Mannschaftskopf.

**Ende eines Drittels.** Bei 0:00 ertönt die Hupe (wenn im Modus aktiviert). **Drittel beenden** antippen und bestätigen ("Drittel 1
jetzt beenden?"). Die Pausenuhr läuft; **Nächstes Drittel** und dann **Uhr steht** starten das nächste Drittel. Zu früh beendet (überhörter Pfiff,
Videobeweis)? **Uhr stellen** (die Stoppuhr-Taste oder ein Tippen auf die Uhr) in der Pause nach dem Drittel oder **Uhr korrigieren** in der
Schlusszeile nach dem letzten Drittel oder einer Verlängerung öffnet sofort den Uhr-Dialog (#378): Sein Titel nennt die noch zu spielende Zeit
("Uhr korrigieren: noch 00:05"; vorwärts zählend zeigen die Ziffern 19:55), **Übernehmen** holt das Drittel mit dieser Zeit in einem Schritt
zurück, **Abbrechen** ändert nichts. Dann **Uhr steht** tippen. Steht es nach dem letzten Drittel
unentschieden, fragt die App **Unentschieden: Verlängerung oder Penaltyschießen?** (Verlängerung mit Minuten oder **Sudden Death**,
oder Penaltyschießen); **Spiel beenden** schließt das Spiel endgültig ab: Verlängerung, Penaltyschießen und **Uhr korrigieren**
gibt es nur davor, und seine Frage sagt das. Danach zeigt Start kein laufendes Spiel und bietet nichts zum Fortsetzen an, auch nach einem Neustart; der Verlauf
behält das Spiel.

**Spiel abbrechen.** **Spiel abbrechen** (neben der Uhr-Taste auf der Seite Spiel und auf der roten Leiste "Spiel läuft" auf Start) fragt
"Spiel abbrechen? Das Spiel wird sofort beendet und entfernt: Die Tafel zeigt wieder die Uhrzeit, ein Fortsetzen ist nicht mehr
möglich." und braucht auf der zweiten Taste Drücken und Halten (**Weiterspielen** lehnt ab). Das Spiel endet sofort und wird entfernt
(#233): keine Hupe, kein Spielende-Sound, hockey-online bekommt das Ende wie bei einem normalen, und das Journal des Spiels bleibt auf
der Karte. Danach ist die Tafel im Ruhezustand (nur die Uhrzeit; Spielstand, Drittel und Strafen dunkel), das Panel zeigt Start ohne
rote Leiste und ohne Karte "Spiel fortsetzen", und die Seite Spiel ist das Pregame eines frischen Spiels. Wie bei **Neues Spiel** endet
ein Test- oder Übungsspiel und die Verknüpfung mit dem hockey-online-Spiel; anders als dort bleibt **Tafel nicht ansteuern** an, wenn es
an war (die Tafel bleibt dunkel). Schlägt ein Schritt des Leerens fehl (volle Speicherkarte während eines Testspiels), ist das Spiel
trotzdem entfernt und eine gelbe Meldung sagt, was noch zu tun ist. Rückgängig machen geht nicht.

**Musik.** Vor und zwischen den Dritteln: der Tab **Musik**, eine Playlist wählen, abspielen. Einlauf-, Tor- und Hupentöne folgen den
Ereignisregeln. Die Musik ist stumm, solange die Uhr läuft, und die Unterbrechungsmusik spielt, wenn sie stoppt; **Pause** pausiert den Song
(bis zum nächsten Uhrstopp). Ein Handy kann mit **Bluetooth / Handy** über den Pi spielen ([CONNECTING.de.md](CONNECTING.de.md#5-bluetooth-der-pi-als-lautsprecher)).

**Licht.** Tab **Licht** > **Licht-Automatik** für dieses Spiel an; Tore lösen dann das Torlicht und den Jubel aus. Einlauf-Buttons
und **Licht aus** sind auf derselben Seite. Einmalige Einrichtung in Admin > Licht.

**Admin.** **Mehr** > **Admin** > PIN. Zuerst die PIN ändern. Typische Aufgaben: ein Handy koppeln (**Fernbedienung**), das
Notfall-Blatt drucken (**Notfall-Zugang**), das Vereinslogo hochladen und das Display drehen (**System**), ein Update installieren
(**System**), die Soundbibliothek pflegen (**Sounds**). Mit **Sperren** wieder sperren.

**Nach dem Spiel.** **Spiel beenden** (oder **Spiel abbrechen**), dann **Start** > **Neues Spiel**. Ein Update wird nur abgelehnt, solange ein Spiel läuft oder ein Unentschieden auf Verlängerung wartet (siehe [UPDATING.de.md](UPDATING.de.md)); ein beendetes Spiel blockiert nicht; ein Herunterfahren
([INSTALL.de.md](INSTALL.de.md#12-herunterfahren-vom-panel)) wird abgelehnt, solange irgendein Spiel auf der Tafel ist.
