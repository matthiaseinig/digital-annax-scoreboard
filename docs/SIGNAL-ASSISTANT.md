English | [Deutsch](SIGNAL-ASSISTANT.de.md)

# Signal assistant: recording control units

The signal assistant measures what a control unit sends to the scoreboard. You press a key on the original unit,
record the telegrams and enter what the board shows. You can send the ZIP file with all recordings to the
maintainers so that more control units, sports and keys can be supported.

Status: the ANNAX XP 280 (clock, score) and XD 280 (penalties) are fully decoded, see
[PROTOCOL.md](PROTOCOL.md). Their plans stay in the assistant as a reference (label "entschlüsselt" (decoded),
view only, no new recording). The assistant is needed for everything else: other control units, other
sports and still unknown keys (for example the XD keys 30 s and 35 s or the positions [3..4] and
[7..8] in the XD telegram).

## 1. Wiring for recording

Recording means receiving. So the Pi must be able to listen:

* **MAX485:** RE and DE must be set to **receive** (DE/RE low; with GPIO control this is the
  idle state). The original control unit stays connected and sends.
* **Or attach a USB-RS485 adapter** to the line, then there is no DE/RE issue.
* **Send-only wiring does not work.** If DE/RE is tied permanently to send (this is how the Pi runs during games,
  see [INSTALL.md](INSTALL.md) section 4), nothing arrives. For recording, temporarily set DE/RE to
  receive and switch it back afterwards.
* **A and B the right way round.** Swapped lines give inverted bits (garbage instead of ASCII). If telegrams
  arrive but are unreadable, swap A and B.
* Only one control unit per line at a time. Plug the control unit's cable into the **XP** (clock) or
  **XD** (penalties) connector, depending on which line you choose in the recording.
* Baud rate and format are fixed on the Pi (default 9600 8N1). The baud rate in the recording is only a
  note for the analysis. If the device uses a different rate, start the Pi with `--baud` and choose the same number in
  the recording.

## 2. Running a session

1. Mehr (more), Admin (PIN), **Signal-Assistent**.
2. At the top is the **reception display** for each line: bytes and telegrams of the last 5 seconds and the last
   telegram as hex and ASCII. Press a key on the original. If the display moves, the wiring is fine.
   If nothing arrives for 10 seconds, a hint with the usual causes appears (section 1).
3. Two ways to a recording:
   * **New device:** name the device (for example "Muster-Tronic 5"), choose line and baud rate,
     "Leere Aufnahme anlegen" (create empty recording). Then add any number of steps with **Eigener Schritt** (custom
     step). For each step enter the name of the key and a description.
   * **Template "Unbekanntes Steuergerät: Grundfunktionen"** (unknown control unit: basic functions): 12 fixed steps
     (idle, clear, reset, each digit position of the clock, home score tens and units, horn, start, stop). It can be
     extended with custom steps.
4. For each step: **Aufnahme starten** (start recording), press the key on the original, **Fertig** (done). Then state
   what the board shows (choose an answer or enter free text), if possible take a **photo** of the board and press
   "Speichern, weiter" (save, next). A step can be re-recorded with "Wiederholen" (repeat); the old recording of that
   step is discarded.
5. Tips for usable measurements: exactly one key per step, record an idle state first, for keys
   with numbers record several values as separate steps (for example 30, 35, 45, 60) and write in the text what the
   board showed exactly.

Old recordings stay readable and appear under "Aufnahmen" (recordings). There every session can be continued or
exported.

## 3. Sharing a recording

1. In the session or in the list choose **Export (ZIP)**. The file is named `stadionuhr-lab-<id>.zip`.
2. Attach the ZIP file to a GitHub issue of StadionUhr (drag and drop into the comment field) or send it to the
   maintainers.
3. In the issue briefly state: manufacturer and type of the control unit, sport and operating mode, board type.

Contents of the ZIP file:

| File | Content |
|---|---|
| `README.md` | Generated per session: device, line, baud rate, all steps with instructions, observation and the telegrams as hex and ASCII. Readable without the app. |
| `session.json` | Session with steps, status, times (Unix seconds, UTC), observations and photo names. |
| `frames.jsonl` | Every received telegram, one JSON line per telegram, with the step ID. |
| `photos/` | Photos, named `<step-id>-<number>.<jpg\|png\|webp>`. |

The photos and texts contain only what you enter. No credentials, club names or
network data are stored. Look over the photos briefly before sharing.

## 4. How a new control unit gets supported

1. **Analysis.** The maintainers read `README.md` and `frames.jsonl`: telegram types (leading letter,
   length, end), digit positions, status fields, keys. As with the XP 280 and XD 280, each key is mapped to a
   telegram and a display. The result goes into [PROTOCOL.md](PROTOCOL.md) (telegram table)
   and into the captures under `captures/`.
2. **Decoder.** The protocol is added in `stadionuhr/protocol.py` and tested with the recorded telegrams
   (every telegram must be reproducible byte for byte).
3. **Plan as a reference.** Once the device is decoded, it gets a plan like the ANNAX devices in
   `stadionuhr/testplans/` with `"decoded": true` and the verified telegrams under `reference`. It then appears
   under "Entschlüsselte Steuergeräte" (decoded control units).
4. **Sending.** Only when decoder and send test on the board pass (see INSTALL.md section 6) is the
   device supported in game operation.

Missing keys can be measured again at any time in a new session: one Eigener Schritt (custom step) per key is enough.
