[English](TESTPLAN.md) | Deutsch

# Testplan Eishalle, Samstag 10:15

Ziel: alle Kommandos von XP 280 und XD 280 verstehen und den ersten Sendetest machen.
Code und Doku: https://github.com/<owner>/digital-annax-scoreboard.
Hintergrund steht in `docs/SPEC.md` und `docs/PROTOCOL.md`.

## Regeln

- Tafel darf nicht beschädigt werden. Senden nur mit abgestecktem Original-Steuergerät.
- Nie zwei Sender gleichzeitig auf einer Leitung.
- Nach jedem Test Originalkabel wieder stecken und prüfen, dass die Tafel normal funktioniert.

## 0. Vorbereitung am Pi

```bash
git clone https://github.com/<owner>/digital-annax-scoreboard.git StadionUhr
cd StadionUhr
./deploy/install.sh
```

Danach läuft der Dienst passiv auf `http://<pi-ip>:8080` (Port `/dev/serial0`; DE/RE auf GPIO17 braucht nur eine Senderplatine, die einen Driver-Enable-Pin schaltet, die 5-V-TTL-Schnittstellenplatine braucht keinen).
Log: `journalctl -u stadionuhr -f`. Mitschnitte landen mit `--log` in `captures/<datum>.jsonl`.

Ohne Hardware testen: `stadionuhr serve --mock`.

## 1. Historie: Polarität der frühen MAX485-Mitschnitte

Die ersten Mitschnitte liefen über einen MAX485-Empfänger, dessen Eingänge A und B vertauscht waren. Die Bits kamen daher
invertiert an, und die Uhr-Bytes sahen verschoben aus. Damals wurden diese Schritte durchgeführt:

1. A/B am MAX485-Empfänger wurden zurückgetauscht.
2. Die Uhr wurde erneut mitgeschnitten: Zeit-Telegramme hatten in jedem Takt die gleiche Länge, ohne `00` am Ende.
3. Das Ergebnis eines Tors wurde mitgeschnitten und mit der früheren Annahme verglichen
   (`a7 81 9d 81 9f 81 97 81 81 bf f9` = 1:0). Wo die Bytes abwichen, gilt die neue Aufnahme.

Die eingesetzte Verbindung ist ein 5-V-TTL-UART, auf der Leitung selbst gibt es daher keine Polarität zu korrigieren.

## 2. Leitung ohne Pult messen

- Spannung der Datenleitung gegen GND, wenn kein Pult angeschlossen ist (Ruhepegel).

## 3. XP 280 (schwarz, Uhr und Spielstand): Tasten einzeln mitschneiden

Im Web-UI Tab „Labor“ gibt es für jede Taste einen Markierungs-Button. Ablauf je Taste:
Taste drücken, ein paar Sekunden warten, Markierung setzen. Uhr dabei möglichst gestoppt.

| Nr. | Aktion | Erwartung / Frage |
|---|---|---|
| 1 | T15 Start, nach 10 s Stop | Takt 1 Telegramm/s, Stopp-Telegramm mit Zehnteln |
| 2 | T5/T6: Uhr auf 20:00, 19:59, 10:00, 01:00, 00:59, 00:00 setzen | Kodierung Minuten/Sekunden |
| 3 | T3 Vorwärts/Rückwärts umschalten, kurz laufen lassen | Zählrichtung im Telegramm? |
| 4 | T4 Normalzeit | Standardlänge |
| 5 | T10 Spielabschnitt +1 (bis 3), SHIFT+T10 | Kleine Ziffer zwischen den Toren |
| 6 | T13/T14 Ergebnis +1, SHIFT+T13/T14 −1 | Bestätigt Spielstand-Kodierung |
| 7 | Spielstand bis 100 hochzählen | Hunderter-Ziffer („1“) |
| 8 | T7 Hupe, SHIFT+T7 | Hupen-Telegramm |
| 9 | T9/T11 Auszeit Heim/Gast | Was zeigt die Tafel? |
| 10 | T2 Sportart wechseln, dann Tor | Ist Byte `97` im Spielstand die Sportart? |
| 11 | T1 Löschen | Reset-Telegramm |

## 4. XD 280 (rot, Strafen): eigenes Kabel

Braucht einen zweiten Eingang (z. B. ein 5-V-USB-TTL-Seriell-Adapter). Start mit beiden Leitungen:

```bash
sudo systemctl stop stadionuhr
.venv/bin/stadionuhr serve --port /dev/serial0 --xd-port /dev/ttyUSB0
```

Mit nur einem Adapter: Kabel nacheinander messen und die Markierungen sauber setzen.
Vorher prüfen: gleiche Leitungseinstellungen (9600 8N1)?

| Nr. | Aktion | Erwartung / Frage |
|---|---|---|
| 1 | Strafe Heim 2 min mit Spielernummer | Strafzeile zeigt „2“ |
| 2 | Strafe Gast 2 min, dann 5 min | Zweite Zeile |
| 3 | Uhr laufen lassen bis unter 1 min Strafzeit | Sekunden-Countdown, sendet das XD oder zählt die Tafel? |
| 4 | Strafe löschen | |
| 5 | 10-Min Heim und Gast | „10 Min“-Anzeige |
| 6 | 30"-Taste je Team | Auszeit-Countdown: wo erscheint er (Hauptuhr, Strafzeile, Punkte)? |
| 7 | 35", 45", 60" einmal | Andere Countdown-Längen |
| 8 | Dritte Strafe für ein Team | Was zeigt die Tafel bei mehr als zwei Strafen? |

## 5. Bit-Mitschnitt (falls Uhr-Bytes nach Schritt 1 noch unklar)

Rohsignal mit Logic Analyzer (PulseView/sigrok) oder dem USB-Oszilloskop aufnehmen:
Ruhe, Start/Stop, Uhr setzen, Tor, Strafe.

## 6. Sendetest (nur außerhalb vom Spielbetrieb)

1. Original-Steuergerät abstecken.
2. Senden aktivieren:
   ```bash
   sudo systemctl stop stadionuhr
   .venv/bin/stadionuhr serve --port /dev/serial0 --enable-tx
   ```
   Hinweis: `--enable-tx` schaltet seit 2026-11-22 auch das automatische Senden ein. Die StadionUhr sendet dann
   selbst Uhr und Spielstand (ohne Spiel die Uhrzeit), ein Replay aus dem Labor-Tab wird spätestens beim nächsten
   Telegramm überschrieben. Für reine Replays die Uhrzeit-Anzeige unter Admin → System ausschalten.
3. Im Labor-Tab einen frisch mitgeschnittenen Spielstand senden (Bytes aus Schritt 1, nicht die alten).
   Tafel sollte den Spielstand zeigen.
4. Danach ein mitgeschnittenes Zeit-Telegramm im Stopp-Zustand senden (Replay im Labor-Tab).
5. Wenn das klappt: Effekt `nibble_sweep` einmal laufen lassen (zeigt, was die Tafel bei den Codes A bis E darstellt).
6. Dienst wieder passiv starten (`sudo systemctl start stadionuhr`), Originalkabel stecken, Funktion prüfen.

## Ergebnis bitte zurück

- Die `captures/*.jsonl` Dateien mit Markierungen (z. B. ins Repo unter `captures/` committen).
- Notizen, was die Tafel bei jeder Aktion gezeigt hat (Fotos helfen).
- Messwerte der Leitung ohne Pult.
