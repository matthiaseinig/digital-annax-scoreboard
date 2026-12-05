[English](TEST-AM-PI.md) | Deutsch

# StadionUhr am Pi testen

Kurzanleitung für den ersten Test mit dem Raspberry Pi 4 an der Anzeigetafel. Dauer etwa 15 Minuten.

## Was du brauchst

- Raspberry Pi 4 mit Raspberry Pi OS 64-bit Trixie (Bookworm legacy geht auch) und Netz (LAN oder WLAN)
- deine Platine am GPIO-Header, wie in deinem Testskript:

| Leitung | Pi | Port |
|---|---|---|
| XP 280 (Uhr, Spielstand) | GPIO14, Pin 8 | `/dev/serial0` (= `/dev/ttyS0`) |
| XD 280 (Strafbank) | GPIO4, Pin 7 | `/dev/ttyAMA3` (UART3) |

9600 Baud, 8N1, nur Senden. Genau so ist StadionUhr voreingestellt.

- zum Bedienen: Bildschirm, Tastatur und Maus am Pi, oder ein Laptop im selben Netz

## 1. Zugang zum Repository

Das Repository `<owner>/digital-annax-scoreboard` ist öffentlich, Klonen braucht keine Anmeldung.

## 2. Eigenes Skript beenden

Ein serieller Port kann nur von einem Programm gleichzeitig benutzt werden. Dein Python-Skript also beenden.

## 3. Installieren

```bash
cd ~ && git clone https://github.com/<owner>/digital-annax-scoreboard.git StadionUhr && cd StadionUhr && ./deploy/install.sh
```

Ist das Repository schon geklont:

```bash
cd ~/StadionUhr && git checkout main && git pull && ./deploy/install.sh
```

Das Skript installiert die Pakete, richtet den Dienst `stadionuhr` ein (startet bei jedem Boot), schaltet die UART
ein, nimmt die Login-Konsole von der UART und ergänzt `dtoverlay=uart3`, falls das fehlt. Von `config.txt` legt es
vorher eine Sicherung `config.txt.stadionuhr.bak` an. Danach:

```bash
sudo reboot
```

## 4. Prüfen

```bash
ls -l /dev/serial0 /dev/ttyAMA3
systemctl status stadionuhr
journalctl -u stadionuhr -n 30
```

Fehlt `/dev/ttyAMA3`, läuft der Dienst trotzdem, nur ohne Strafen, und das Log zeigt eine Warnung.

## 4a. Display einschalten (nur mit Waveshare 10.1-DSI-TOUCH-A)

In `/boot/firmware/config.txt` unter `[all]` die Zeile `dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a` ergänzen
(die Zeile `dtoverlay=vc4-kms-v3d` muss ebenfalls da sein, sonst ergänzen). Der Treiber ist im Standard-Kernel
(6.12 oder neuer), kein Download. Der Pi 4 hat einen DSI-Anschluss
(DSI1, Standard; `dsi0` nimmt stattdessen DSI0). Dann `sudo reboot`. Das Panel startet im Hochformat:
Admin → **Bildschirm drehen** → 90° oder 270° ergibt das Querformat; die Berührung folgt nach dem Neustart, den
`./deploy/kiosk.sh` verlangt.

## 4b. Startbild mit Vereinslogo (optional)

Statt Raspberry-Pi-Splash und Pi-Desktop zeigt der Pi beim Start nur das Vereinslogo auf Schwarz, schon gedreht.
Zuerst in der App Admin > **Bildschirm drehen** einstellen (ohne gespeicherte Drehung nimmt das Skript 0°), dann:

```bash
cd ~/StadionUhr && ./deploy/kiosk.sh && sudo ./deploy/splash.sh && sudo reboot
```

Logo: das in der App hochgeladene, sonst das Standard-Logo; eigenes mit `--logo DATEI`. Nach einem neuen Logo in der
App das Skript noch einmal starten. Steht das Logo beim Start auf dem Kopf: `sudo ./deploy/splash.sh --sense cw`
(wird gemerkt). Unter dem Logo läuft "Wird geladen" mit Punkten; anderer Text: `--text "..."`, ohne:
`--no-text`. Rückgängig: `sudo ./deploy/splash.sh --remove && sudo reboot`. Details:
[INSTALL.de.md](INSTALL.de.md) (Abschnitt Startbild).

Das Startbild soll nur einmal erscheinen. Das Skript legt dafür den Panel-Treiber (vc4 und die Waveshare-Module) ins
Initramfs und lässt Plymouth bis zu 15 s auf das Panel warten. Prüfen nach dem Lauf und einem Neustart:
`lsinitramfs /boot/firmware/initramfs8 | grep -E 'vc4|waveshare'` zeigt `vc4.ko.xz`, `panel-waveshare-dsi-v2.ko.xz` und
`waveshare-panel-regulator.ko.xz`, und in `journalctl -b -k | grep -iE 'vc4|waveshare'` bindet vc4 das DSI-Panel deutlich
vor dem Start von Plymouth (`journalctl -b -u plymouth-start`). Erscheint es trotzdem zweimal: Ausgabe beider Befehle an die Betreuer.

## 5. Bedienen

- **Am Pi:** Browser öffnen, `http://localhost:8080`. Dort bist du direkt Bediener.
- **Vom Laptop:** `http://<pi-ip>:8080` (die IP zeigt `install.sh` am Ende, oder `hostname -I`, zum Beispiel
  192.168.1.50). Der Laptop zeigt
  zuerst nur die Anzeige. Zum Bedienen am Pi unter **Mehr → Admin → Fernbedienung** den QR-Code scannen oder den Link
  öffnen. Ohne Bildschirm am Pi geht es auch per SSH-Tunnel:

```bash
ssh -L 8080:localhost:8080 <user>@<pi-ip>
```

  und dann am Laptop `http://localhost:8080` öffnen.

Admin-PIN ist `0000`.

## 6. Senden an die Tafel

Der Pi sendet nach dem Start nichts. So schaltest du das Senden ein:

1. **Original-Steuergerät abstecken.** Nie beide gleichzeitig an der Leitung.
2. Der Pi sendet nach jedem Start an die Tafel. **Mehr → Admin (PIN) → System → An die Tafel senden** schaltet es bis
   zum nächsten Neustart aus und wieder ein (auch `--auto-send` ist nicht nötig). Quick-Test von Hand:
   `stadionuhr serve --port /dev/serial0 --xd-port /dev/ttyAMA3 --enable-tx`.
   Bei ausgeschaltetem Schalter zeigt die App "Senden aus: die Tafel wird nicht angesteuert". Nur anschließen, wenn die
   Original-Steuerung nicht mehr angeschlossen ist.
3. Testen:
   - Spiel: Uhr starten und stoppen, Tor Heim und Gast
   - Strafe mit Nummer eintragen (Strafbank, XD 280)
   - Leerlauf: ohne Spiel zeigt die Tafel die Uhrzeit (nur wenn der Pi Netz hat und die Uhr synchronisiert ist)
4. Danach Senden ausschalten und das Original-Steuergerät wieder anstecken.

### Leitungstest (kein Spiel, kein SSH)

Vor dem ersten echten Spiel und immer, wenn die Tafel zufällige Segmente zeigt oder von selbst hupt, den Leitungstest laufen lassen. Er
sendet feste Telegramme und sonst nichts: XP den Spielstand **12 : 10**, Drittel **1** (`62 3f 31 32 3f 31 30 31 3f 3f 20 03`), XD ein echtes
Strafzeit-Paar (Heim 2:00 stehend, `67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03`, Gast dunkel), alle 2 s (beide: erst XP, XD 1 s später), nie die Hupe.

- **Im Panel:** Admin > System > **Leitungstest**, XP, XD oder beide wählen, **Test starten**. Das normale Senden pausiert und läuft nach
  Stopp, beim Verlassen der Seite, nach 5 Minuten oder nach einem Neustart weiter. Er startet nicht, solange ein Spiel auf der Tafel steht.
- **In der Shell** (erst den Dienst stoppen, er hält die Ports): `sudo systemctl stop stadionuhr`, `python3 tools/line_test.py`
  (`--xp-only` / `--xd-only`, Strg+C beendet), `sudo systemctl start stadionuhr`. Nach einem Testskript von Christian Fischbach (fishbach).
- **Erwartet:** nur XP: 12 : 10, Drittel 1, ruhig. Nur XD: eine Strafzeile Heim mit 2 (Minuten), ruhig, Gast dunkel (keine Spielernummer auf der Leitung); `--reference` sendet zum Vergleich die Original-XD-Bytes des Referenzskripts. Wirres Zeug: siehe
  [CONNECTING.de.md](CONNECTING.de.md#wirres-zeug-auf-der-tafel-oder-eine-unerwartete-hupe) (Dupont-Stecker drehen: DN ist der Pfosten näher an J1; Buchsenpins 4 = DP, 5 = DN).

## 7. Wenn etwas nicht geht

| Beobachtung | Prüfen |
|---|---|
| Dienst startet nicht | `journalctl -u stadionuhr -n 50` |
| Tafel zeigt nichts | Senden eingeschaltet? Original-Steuergerät abgesteckt? `ls -l /dev/serial0` |
| Uhr und Spielstand gehen, Strafen nicht | `ls -l /dev/ttyAMA3`, Warnung im Log, Zeile `dtoverlay=uart3` in `/boot/firmware/config.txt` |
| Zufällige Segmente oder unerwartete Hupe | Leitungstest (oben), dann [CONNECTING.de.md](CONNECTING.de.md#wirres-zeug-auf-der-tafel-oder-eine-unerwartete-hupe) |
| Port belegt | läuft noch dein eigenes Skript? `sudo fuser -v /dev/serial0` |
| Tafel zeigt 0:00 statt Uhrzeit | Pi hat kein Netz oder die Zeit ist nicht synchronisiert: `timedatectl` |
| Startbild: Logo auf dem Kopf | `sudo ./deploy/splash.sh --sense cw`, dann `sudo reboot`; quer: Drehung in der App prüfen, dann das Skript noch einmal |
| Display im Gehäuse falsch herum | Admin > Bildschirm drehen 180°, dann Touch an allen vier Ecken prüfen (trifft die Berührung nicht: `~/.config/labwc/rc.xml` hat `<touch ... mapToOutput="DSI-1"/>`? `./deploy/kiosk.sh`, neu starten) |
| Übersetzungsleiste, Mauszeiger oder weißer Bildschirm im Kiosk | `./deploy/kiosk.sh` noch einmal, neu starten; in Chromium `chrome://policy` muss `TranslateEnabled = false` zeigen; der Zeiger verschwindet nur, wenn die Adresse `?kiosk=1` enthält (`cat ~/.local/bin/stadionuhr-kiosk`) |

Logs und Beobachtungen bitte an die Betreuer des Projekts (GitHub Issues), am besten mit Foto der Tafel.

Mehr Details: [INSTALL.de.md](INSTALL.de.md).
