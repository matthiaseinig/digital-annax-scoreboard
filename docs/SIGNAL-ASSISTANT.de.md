[English](SIGNAL-ASSISTANT.md) | Deutsch

# Signal-Assistent: Steuergeräte aufnehmen

Der Signal-Assistent misst, was ein Steuergerät an die Anzeigetafel schickt. Du drückst eine Taste am Original,
nimmst die Telegramme auf und gibst an, was die Tafel zeigt. Die ZIP-Datei mit allen Aufnahmen kannst du den
Betreuern schicken, damit weitere Steuergeräte, Sportarten und Tasten unterstützt werden.

Stand: Die ANNAX XP 280 (Uhr, Spielstand) und XD 280 (Strafen) sind vollständig entschlüsselt, siehe
[PROTOCOL.md](PROTOCOL.md). Ihre Pläne bleiben im Assistenten als Nachschlagewerk (Kennzeichen "entschlüsselt",
nur Ansicht, keine neue Aufnahme). Gebraucht wird der Assistent für alles andere: andere Steuergeräte, andere
Sportarten und noch unbekannte Tasten (zum Beispiel die XD-Tasten 30 s und 35 s oder die Stellen [3..4] und
[7..8] im XD-Telegramm).

## 1. Verdrahtung zum Aufnehmen

Aufnehmen heißt empfangen. Der Pi muss also mithören können:

* **MAX485:** RE und DE müssen auf **Empfang** stehen (DE/RE auf Low, bei GPIO-Steuerung ist das der
  Ruhezustand). Das Original-Steuergerät bleibt angeschlossen und sendet.
* **Oder USB-RS485-Adapter** an die Leitung hängen, dann gibt es kein DE/RE-Problem.
* **Reine Sendeverdrahtung geht nicht.** Ist DE/RE fest auf Senden gelegt (so läuft der Pi im Spielbetrieb,
  siehe [INSTALL.de.md](INSTALL.de.md) Abschnitt 4), kommt nichts an. Zum Aufnehmen DE/RE vorübergehend auf
  Empfang legen und danach zurück.
* **A und B richtig herum.** Vertauschte Leitungen liefern invertierte Bits (Müll statt ASCII). Wenn Telegramme
  ankommen, aber unleserlich sind, A und B tauschen.
* Es geht immer nur ein Steuergerät pro Leitung. Das Kabel des Steuergeräts in den Anschluss **XP** (Uhr) oder
  **XD** (Strafen) stecken, je nachdem welche Leitung du in der Aufnahme wählst.
* Baudrate und Format sind am Pi fest eingestellt (Standard 9600 8N1). Die Baudrate in der Aufnahme ist nur eine
  Notiz für die Auswertung. Hat das Gerät eine andere Rate, den Pi mit `--baud` starten und die gleiche Zahl in
  der Aufnahme wählen.

## 2. Eine Sitzung durchführen

1. Mehr, Admin (PIN), **Signal-Assistent**.
2. Oben steht die **Empfangsanzeige** je Leitung: Bytes und Telegramme der letzten 5 Sekunden und das letzte
   Telegramm als Hex und ASCII. Drücke eine Taste am Original. Bewegt sich die Anzeige, passt die Verdrahtung.
   Kommt 10 Sekunden lang nichts an, erscheint ein Hinweis mit den üblichen Ursachen (Abschnitt 1).
3. Zwei Wege zu einer Aufnahme:
   * **Neues Gerät:** Gerät benennen (zum Beispiel "Muster-Tronic 5"), Leitung und Baudrate wählen,
     "Leere Aufnahme anlegen". Dann mit **Eigener Schritt** beliebig viele Schritte anlegen. Pro Schritt den
     Namen der Taste und eine Beschreibung eintragen.
   * **Vorlage "Unbekanntes Steuergerät: Grundfunktionen":** 12 feste Schritte (Ruhe, Löschen, Zurücksetzen, jede
     Ziffernposition der Uhr, Heimstand Zehner und Einer, Hupe, Start, Stopp). Sie lässt sich mit eigenen
     Schritten erweitern.
4. Pro Schritt: **Aufnahme starten**, am Original die Taste drücken, **Fertig**. Dann angeben, was die Tafel
   zeigt (Antwort wählen oder freien Text eintragen), wenn möglich ein **Foto** der Tafel machen und
   "Speichern, weiter". Ein Schritt lässt sich mit "Wiederholen" neu aufnehmen, die alte Aufnahme dieses Schritts
   wird dabei verworfen.
5. Tipps für brauchbare Messungen: pro Schritt genau eine Taste, vorher einen Ruhezustand aufnehmen, bei Tasten
   mit Zahlen mehrere Werte als eigene Schritte (zum Beispiel 30, 35, 45, 60) und im Text dazuschreiben, was die
   Tafel genau zeigte.

Alte Aufnahmen bleiben lesbar und erscheinen unter "Aufnahmen". Dort lässt sich jede Sitzung fortsetzen oder
exportieren.

## 3. Aufnahme weitergeben

1. In der Sitzung oder in der Liste **Export (ZIP)** wählen. Die Datei heißt `stadionuhr-lab-<id>.zip`.
2. Die ZIP-Datei an ein GitHub-Issue von StadionUhr anhängen (Drag and Drop in das Kommentarfeld) oder den
   Betreuern schicken.
3. Im Issue kurz nennen: Hersteller und Typ des Steuergeräts, Sportart und Betriebsart, Tafeltyp.

Inhalt der ZIP-Datei:

| Datei | Inhalt |
|---|---|
| `README.md` | Pro Sitzung erzeugt: Gerät, Leitung, Baudrate, alle Schritte mit Anleitung, Beobachtung und den Telegrammen als Hex und ASCII. Lesbar ohne die App. |
| `session.json` | Sitzung mit Schritten, Status, Zeiten (Unix-Sekunden, UTC), Beobachtungen und Foto-Namen. |
| `frames.jsonl` | Jedes empfangene Telegramm, eine JSON-Zeile je Telegramm, mit der Schritt-ID. |
| `photos/` | Fotos, benannt `<Schritt-ID>-<Nummer>.<jpg\|png\|webp>`. |

Die Fotos und Texte enthalten nur, was du eingibst. Es werden keine Zugangsdaten, Namen von Vereinen oder
Netzwerkdaten gespeichert. Vor dem Weitergeben die Fotos kurz ansehen.

## 4. Wie ein neues Steuergerät unterstützt wird

1. **Auswertung.** Die Betreuer lesen das `README.md` und `frames.jsonl`: Telegrammtypen (Kopfbuchstabe,
   Länge, Ende), Ziffernpositionen, Statusfelder, Tasten. Wie bei der XP 280 und XD 280 wird jede Taste einem
   Telegramm und einer Anzeige zugeordnet. Das Ergebnis kommt in [PROTOCOL.md](PROTOCOL.md) (Telegrammtabelle)
   und in die Captures unter `captures/`.
2. **Dekoder.** Das Protokoll wird in `stadionuhr/protocol.py` ergänzt und mit den aufgenommenen Telegrammen
   getestet (jedes Telegramm muss byteweise wieder erzeugt werden können).
3. **Plan als Referenz.** Ist das Gerät entschlüsselt, bekommt es wie die ANNAX-Geräte einen Plan in
   `stadionuhr/testplans/` mit `"decoded": true` und den belegten Telegrammen unter `reference`. Er erscheint dann
   unter "Entschlüsselte Steuergeräte".
4. **Senden.** Erst wenn Dekoder und Sendetest an der Tafel stimmen (siehe INSTALL.de.md Abschnitt 6), wird das
   Gerät im Spielbetrieb unterstützt.

Fehlende Tasten lassen sich jederzeit in einer neuen Sitzung nachmessen: ein Eigener Schritt pro Taste reicht.
