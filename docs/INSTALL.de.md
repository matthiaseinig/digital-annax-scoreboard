[English](INSTALL.md) | Deutsch

# Installationsanleitung: von der leeren SD-Karte zur laufenden Tafel

Das ist die eine vollständige Installationsanleitung. Sie führt dich von der Einkaufsliste über eine leere microSD-Karte zu
einer StadionUhr, die direkt ins Touch-Panel startet und deine ANNAX-Tafel ansteuert. Es dauert etwa eine Stunde, das meiste
davon Warten auf Downloads. Baue zuerst die Hardware ([HARDWARE.md](HARDWARE.md)); die Software lässt sich auf dem Pi
installieren und testen, bevor er je eine Tafel sieht.

**Sicherheit zuerst.** Die StadionUhr sendet bei jedem Start des Dienstes an die Tafel. Schließe sie nicht an die
ANNAX-Kabel an, solange das Original-Steuergerät noch angesteckt ist: Zwei Sender dürfen nie gleichzeitig auf einer Leitung
aktiv sein. Installiere und teste mit dem Pi auf dem Schreibtisch, schließe die Tafel zuletzt an
([CONNECTING.de.md](CONNECTING.de.md)).

Weiterführende Anleitungen: [UPDATING.de.md](UPDATING.de.md) (neue Versionen, Rollback), [CONNECTING.de.md](CONNECTING.de.md)
(Tafel, Lichter, Lautsprecher, Handys, hockey-online, Eisplan), [SCREENS.de.md](SCREENS.de.md) (jeder Bildschirm der App).

Inhalt:
[1. Was du kaufen musst](#1-was-du-kaufen-musst) |
[2. Die SD-Karte beschreiben](#2-die-sd-karte-beschreiben) |
[3. Erster Systemstart](#3-erster-systemstart) |
[4. Display-Einstellungen](#4-display-einstellungen-configtxt) |
[5. Bootstrap: Code holen und installieren](#5-bootstrap-code-holen-und-installieren) |
[6. Kiosk](#6-kiosk-das-panel-beim-start) |
[7. Startbild](#7-startbild-mit-dem-vereinslogo) |
[8. Erste Inbetriebnahme und Admin](#8-erste-inbetriebnahme-und-admin) |
[9. WLAN zu Hause und in der Halle](#9-wlan-zu-hause-und-in-der-halle) |
[10. Vereinslogo](#10-vereinslogo) |
[11. Die Tafel anschließen](#11-die-tafel-anschließen) |
[12. Herunterfahren](#12-herunterfahren-vom-panel) |
[13. Optionale Extras](#13-optionale-extras) |
[14. Fehlersuche](#14-fehlersuche)

## 1. Was du kaufen musst

Die vollständige Teileliste mit Beispielprodukten steht in [HARDWARE.md](HARDWARE.md#parts-list-bom). Für die Software
brauchst du mindestens Folgendes auf dem Schreibtisch:

* Einen **Raspberry Pi 4 Model B**, 4 GB, mit dem offiziellen USB-C-Netzteil (5 V 3 A).
* Das **Waveshare 10.1-DSI-TOUCH-A** Touch-Display mit seinem DSI-Flachbandkabel. Sein Stromkabel geht an die
  Schnittstellenplatine, die die 5 V durchreicht; das Display wird nicht auf die GPIO-Leiste des Pi gesteckt. Die Platine
  bekommt 5 V von den Pins 2 und 4 und Masse von Pin 6 (Display) und 9 (Kommunikation) der Pi-Leiste, wie in [HARDWARE.md](HARDWARE.md#wiring) beschrieben.
* Die **Schnittstellenplatine** (eine Zwei-Transistor-Stufe auf Lochraster, je ein Transistor für XP und XD) mit den beiden Panel-Buchsen und einen
  **USB-Audioadapter** für die Musik. Für einen ersten Test genügen der Pi, das Display und die Schnittstellenplatine.
* Eine **microSD-Karte**, 16 GB oder mehr, von einer Markenfirma (der Pi wird durch Stromabschalten ausgeschaltet, deshalb
  kommt es auf eine gute Karte an), und ein Kartenlesegerät.
* Einen Computer mit dem [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
* Name und Passwort des WLANs in der Halle, oder ein LAN-Kabel.
* Für die Halle, optional: einen Windows-Laptop mit Daslight 5 für die Showlichter, ein Shelly-Relais für das Hallenlicht,
  ein Handy für Bluetooth-Musik. Siehe [CONNECTING.de.md](CONNECTING.de.md).

## 2. Die SD-Karte beschreiben

1. Öffne den Raspberry Pi Imager. Wähle das Gerät **Raspberry Pi 4**.
2. Wähle das Betriebssystem **Raspberry Pi OS (64-bit)**, die Debian-13-Version "Trixie" mit Desktop (der Kiosk braucht die
   Desktop-Sitzung, labwc). Debian 12 "Bookworm" geht auch, mit Kernel 6.12 oder neuer.
3. Wähle deine SD-Karte als Speicher.
4. Wenn der Imager die **OS-Anpassung** anbietet, wähle **Einstellungen bearbeiten** und trage ein:
   * **Hostname**: zum Beispiel `stadionuhr`. Der Pi ist dann unter `http://stadionuhr.local:8080` erreichbar.
   * **Benutzername und Passwort**: zum Beispiel der Benutzer `pi`. Jeder Benutzer geht; der Installer richtet den Dienst für
     den Benutzer ein, der ihn ausführt. Wähle ein Passwort, das du dir merken kannst.
   * **WLAN**: Name (SSID), Passwort und Land des Netzes, in dem du gerade bist (zu Hause oder in der Halle). Weitere Netze
     lassen sich später ergänzen ([Abschnitt 9](#9-wlan-zu-hause-und-in-der-halle)).
   * **Dienste**: aktiviere **SSH** (Passwort-Anmeldung), damit du dich von deinem Computer aus anmelden kannst.
   * **Lokalisierung**: deine Zeitzone und das Tastaturlayout.
5. Schreibe die Karte.

## 3. Erster Systemstart

Stecke die Karte in den Pi, schließe das Display (DSI-Flachbandkabel) und die Stromversorgung an und warte auf den ersten
Start (einige Minuten). Melde dich von deinem Computer aus an:

```bash
ssh pi@stadionuhr.local
```

Nimm deinen eigenen Benutzer und Hostnamen. Wenn der Name nicht aufgelöst wird, suche die IP-Adresse des Pi in deinem
Router. Ohne Bildschirm am Pi erreichst du das Panel auch über einen SSH-Tunnel (`ssh -L 8080:localhost:8080 pi@<pi-address>`,
dann `http://localhost:8080` öffnen): Ein Browser auf `localhost` des Pi gilt als das Panel und darf bedienen.

## 4. Display-Einstellungen (config.txt)

Das Waveshare 10.1-DSI-TOUCH-A ist ein Hochformat-Panel (800 x 1280). Der Treiber ist schon Teil des Raspberry-Pi-OS-Kernels,
es gibt nichts herunterzuladen. Er muss nur eingeschaltet werden. Bearbeite die Boot-Konfiguration:

```bash
sudo nano /boot/firmware/config.txt
```

Stelle unter dem Abschnitt `[all]` am Ende der Datei sicher, dass diese beiden Zeilen vorhanden sind:

```
[all]
dtoverlay=vc4-kms-v3d
dtoverlay=vc4-kms-dsi-waveshare-panel-v2,10_1_inch_a
```

`vc4-kms-v3d` ist der Grafiktreiber (meist schon vorhanden) und das Panel-Overlay braucht ihn. Der Pi 4 hat einen
DSI-Anschluss (DSI1), das ist der Standard; die Option `dsi0` wählt DSI0 beim Pi 5 und beim Compute Module. Speichern, dann
neu starten:

```bash
sudo reboot
```

Der Desktop erscheint jetzt auf dem Panel, im Hochformat. Die Software dreht ihn später ins Querformat ([Abschnitt 8](#8-erste-inbetriebnahme-und-admin)).

`deploy/install.sh` ändert diese Zeilen nicht; es gibt nur einen Hinweis aus, wenn es das Panel-Overlay nicht findet. Es
ändert dagegen drei andere Zeilen: `enable_uart=1` für die XP-Leitung, `dtoverlay=uart3` für die XD-Leitung und `core_freq_min=500` (die Baudrate der XP-Leitung folgt dem Kerntakt, der im Leerlauf nicht sinken darf) (eine Sicherung
liegt als `config.txt.stadionuhr.bak`).

## 5. Bootstrap: Code holen und installieren

Das Repository ist öffentlich, das Klonen braucht also keine Anmeldung. Ein Befehl klont es nach `~/StadionUhr` und startet
den Installer. Führe ihn als normaler Benutzer aus, **nicht** mit `sudo`:

```bash
curl -fsSL https://raw.githubusercontent.com/matthiaseinig/digital-annax-scoreboard/main/deploy/bootstrap.sh | bash
```

`deploy/bootstrap.sh` installiert `git` und `curl`, klont das Repository (oder holt es, wenn `~/StadionUhr` schon existiert,
auf den neuesten Stand: ein Fast-Forward auf einem Branch, oder das neueste Release-Tag, wenn der Checkout auf einem Tag
steht) und startet `deploy/install.sh`. Mit `STADIONUHR_DIR` und `STADIONUHR_REPO` wählst du einen anderen Ordner oder ein
anderes Repository.

Oder Schritt für Schritt:

```bash
cd ~
git clone https://github.com/matthiaseinig/digital-annax-scoreboard.git StadionUhr
cd StadionUhr
./deploy/install.sh
```

Was `install.sh` tut (es ist unbedenklich, es erneut auszuführen):

| Schritt | Was |
|---|---|
| Pakete | `python3-venv`, `python3-pip`, `git`, `curl`, `mpv` (Musik), `pulseaudio-utils`, `python3-mutagen`, GPIO-Hilfen |
| Python | eine virtuelle Umgebung `.venv` im Repository, das Projekt darin installiert |
| Rechte | nimmt deinen Benutzer in die Gruppen `dialout`, `gpio` und `audio` auf, schaltet Lingering ein, damit die Audio-Sitzung ohne Anmeldung läuft |
| Serielle Ports | setzt `enable_uart=1`, `dtoverlay=uart3` und `core_freq_min=500` in `config.txt` (XP auf `/dev/serial0`, XD auf `/dev/ttyAMA3`) |
| Uhrzeit | schaltet `systemd-timesyncd` (NTP) ein: Der Pi hat keine Batterieuhr, die Tafel zeigt die Uhrzeit erst, wenn die Systemuhr synchronisiert ist |
| Name | stellt sicher, dass `avahi-daemon` läuft, damit `http://<hostname>.local` funktioniert |
| Dienst | installiert den systemd-Dienst `stadionuhr` (startet bei jedem Boot), die polkit-Regel (WLAN, die Units für Update und Log-Sync, Ausschalten und Neustart), die Update-Units und das Netzwerk-Hilfsprogramm |

Am Ende gibt es die Adresse des Panels aus, zum Beispiel `http://192.168.1.50:8080`. Starte einmal neu, damit die
Gruppenrechte und das UART-Overlay wirksam werden:

```bash
sudo reboot
```

Prüfe, dass der Dienst läuft und beide seriellen Ports existieren:

```bash
systemctl status stadionuhr
journalctl -u stadionuhr -f      # Live-Log, liegt im Arbeitsspeicher
ls -l /dev/serial0 /dev/ttyAMA3  # beide Ports müssen nach dem Neustart existieren
```

Das Log liegt im Arbeitsspeicher; alle 2 Minuten werden die neuen Zeilen nach `/var/log/stadionuhr/stadionuhr.log` auf die
Karte kopiert, damit die Karte möglichst wenig beschrieben wird. Das Aufzeichnen der Telegramme (`--log` in
`/etc/systemd/system/stadionuhr.service`) ist im Spielbetrieb aus; zum Messen nimm den Signal-Assistenten
([SIGNAL-ASSISTANT.de.md](SIGNAL-ASSISTANT.de.md)).

Öffne von einem Laptop im selben Netz `http://<pi-address>:8080`. Ein Laptop sieht zunächst nur die Live-Tafel. Das
Touch-Panel selbst und Geräte, die über Admin > Fernbedienung (ein QR-Code) gekoppelt wurden, können bedienen.

## 6. Kiosk: das Panel beim Start

Damit der Pi direkt ins Vollbild-Panel startet, führe einmal als dein Benutzer aus:

```bash
cd ~/StadionUhr
./deploy/kiosk.sh
sudo reboot
```

`kiosk.sh` schreibt den Chromium-Kiosk-Starter und den Autostart-Eintrag, blendet den Mauszeiger und die Übersetzungsleiste
aus, installiert `wlopm` (Display aus nach dem Bildschirmschoner) und `wlr-randr` (Drehung) und ordnet die Touch-Eingabe dem
DSI-Ausgang zu (`<touch mapToOutput="DSI-1"/>` in `~/.config/labwc/rc.xml`; anderer Ausgang:
`TOUCH_OUTPUT=HDMI-A-1 ./deploy/kiosk.sh`). Es ist unbedenklich, es erneut auszuführen. Zum Rückgängigmachen:
`./deploy/kiosk.sh --remove`.

Was der Kiosk für einen sauberen Start tut:

* Er öffnet `/panel?kiosk=1`; mit diesem Parameter blendet das Panel den Mauszeiger aus. Eine Chromium-Richtliniendatei
  (`/etc/chromium/policies/managed/stadionuhr-kiosk.json`) schaltet die Übersetzungsleiste und den Passwort-Manager aus.
  Prüfen am Pi mit `chrome://policy`.
* Der Compositor bekommt ab dem ersten Bild ein unsichtbares Cursor-Theme (`~/.icons/stadionuhr-none`, gesetzt in
  `~/.config/labwc/environment`) und Chromium ein schwarzes Browser-Theme, damit der Start weder einen Zeiger noch einen
  weißen Rahmen zeigt.
* Chromium startet sofort auf einer lokalen Ladeseite ("Wird geladen" mit laufenden Punkten, dein Logo), die den Server alle
  0,5 s abfragt und das Panel öffnet, sobald er antwortet.
* Die gespeicherte Drehung wird angewendet, bevor Chromium startet. Das Display schaltet sich nach dem Bildschirmschoner aus
  (Standard 30 Minuten; eine Berührung weckt es).
* Jeder Schritt des Starters steht im Journal: `journalctl -b -t stadionuhr-kiosk -o short-monotonic`. Um einen Start am Pi
  zu prüfen, filme ihn und führe `./deploy/boot-report.sh > boot-report.txt` aus (nur lesend).

## 7. Startbild mit dem Vereinslogo

Ohne diesen Schritt zeigt der Pi vor dem Panel den Firmware-Regenbogen, Kernel-Text, den Plymouth-Splash von Raspberry Pi
und kurz den Desktop. `deploy/splash.sh` ersetzt sie durch Schwarz und dein Logo, schon gedreht. Mache es, nachdem du die
Drehung eingestellt hast ([Abschnitt 8](#8-erste-inbetriebnahme-und-admin)):

```bash
cd ~/StadionUhr
sudo ./deploy/splash.sh
sudo reboot
```

Optionen:

| Option | Bedeutung |
|---|---|
| `--rotate 0\|90\|180\|270` | das Logo drehen (Standard: die in Admin gespeicherte Drehung). Das Startbild wird auf das Hochformat-Panel gemalt, ein Querformat-Aufbau braucht also 90 oder 270 |
| `--sense cw` | das Logo steht auf dem Kopf: in die andere Richtung drehen (wird gemerkt; `--sense ccw` stellt den Standard wieder her) |
| `--logo FILE` | diese PNG- oder SVG-Datei verwenden (SVG braucht `rsvg-convert`) (Standard: das in Admin hochgeladene Logo, dann das neutrale Standard-Logo) |
| `--text "Wird geladen"` | der Ladetext unter dem Logo (höchstens 24 Zeichen, wird gemerkt; `--no-text` entfernt ihn) |
| `--remove` | alles rückgängig machen, was das Skript hinzugefügt hat (`sudo ./deploy/splash.sh --remove && sudo reboot`) |

Was das Skript ändert (jeder Lauf ersetzt nur seine eigenen Änderungen, ein zweiter Lauf ändert nichts):

1. `/boot/firmware/config.txt`: `disable_splash=1` in einem markierten Block (kein Regenbogen).
2. `/boot/firmware/cmdline.txt` (bleibt EINE Zeile): ergänzt, was von `quiet splash loglevel=3 logo.nologo
   vt.global_cursor_default=0 consoleblank=0 plymouth.ignore-serial-consoles` fehlt. Es bricht ab, ohne die Datei
   anzufassen, wenn die Zeile kein `root=` hat oder aus mehr als einer Zeile besteht.
3. Ein Plymouth-Thema `stadionuhr`: schwarz, das Logo in der Mitte (höchstens 60 % der kurzen Seite) und der Ladetext mit
   laufenden Punkten. Mit einem Initramfs (der Standard bei Bookworm und Trixie) baut das Skript es neu (etwa eine Minute)
   und prüft das Ergebnis mit `lsinitramfs`.
4. Der Desktop vor Chromium: Zeilen für den Hintergrund (`pcmanfm`) und die Taskleiste (`wf-panel-pi`) in
   `/etc/xdg/labwc/autostart` werden für einen Benutzer übersprungen, der `~/.config/stadionuhr/no-desktop` hat
   (von `kiosk.sh` geschrieben). Nach einem `sudo apt full-upgrade`, das diese Datei ersetzt hat, führe das Splash-Skript
   erneut aus.
5. Die Treiberkette des Panels im Initramfs (ein markierter Block in `/etc/initramfs-tools/modules`) und `DeviceTimeout=15`
   in `/etc/plymouth/plymouthd.conf`, damit das Startbild nicht zweimal erscheint.

Kopien der geänderten Dateien von vor dem ersten Lauf liegen in `/var/lib/stadionuhr/splash/*.orig` (nur root, für eine
manuelle Wiederherstellung). Ein Logo, das du später in Admin hochlädst, kommt erst auf das Startbild, wenn du das Skript
erneut ausführst. `--remove` nimmt nur heraus, was das Skript hinzugefügt hat; spätere Änderungen durch `install.sh`,
`raspi-config` oder apt bleiben.

## 8. Erste Inbetriebnahme und Admin

Auf dem Panel bietet die Startseite die Spielmodi (Standard, Jugend, Freundschaftsspiel, Hobby, Training) und die
Musikmodi an. Jeder Bildschirm ist in [SCREENS.de.md](SCREENS.de.md) erklärt.

![Startseite](screenshots/start.png)

Öffne **Mehr**, dann **Admin**. Die Standard-Admin-PIN ist **0000**; das Panel erinnert dich daran, sie zu ändern. Ändere sie
jetzt unter Admin > System (das schließt auch alle anderen Admin-Sitzungen).

![Admin-Seite](screenshots/admin.png)

**Das Display ins Querformat drehen.** Das Panel ist physisch ein Hochformat. Admin > **System**, in der Logo-Karte
**Bildschirm drehen**: wähle **90 Grad** oder **270 Grad**, je nachdem, was das Bild bei deiner Montage aufrecht stellt. Die
Berührung dreht mit, sobald `kiosk.sh` gelaufen ist und der Pi einmal neu gestartet wurde; spätere Änderungen brauchen keinen
Neustart. Wenn du das Splash-Skript benutzt hast, führe es danach erneut aus, damit das Logo richtig gedreht ist.

**Weitere Einstellungen, die du anfassen wirst:**

| Wo | Was |
|---|---|
| Admin > System | PIN, "An die Tafel senden" (der Pi sendet bei jedem Start an die Tafel; dieser Schalter schaltet es bis zum nächsten Start aus), Version, Vereinslogo, Bildschirmschoner, Spielstätte, Eisplan, hockeydata-Schlüssel |
| Admin > WLAN | WLAN, feste Adresse (die Update-Karte steht unter Admin > System, [UPDATING.de.md](UPDATING.de.md)) |
| Admin > Licht | Daslight-Laptop, Licht-Rollen, Shelly-Hallenlicht |
| Admin > Sounds | Soundbibliothek, Kacheln, Playlists, Ereignismusik ([SOUND.de.md](SOUND.de.md)) |
| Admin > Fernbedienung | QR-Code, um ein Handy als Bediener zu koppeln |
| Admin > API-Zugriff | API-Tokens für Skripte ([API.de.md](API.de.md)) |
| Admin > Notfall-Zugang | das Notfall-Blatt drucken (unten) |

**Die Uhr auf der Tafel.** Der Pi hat keine Batterieuhr. Die Tafel zeigt die Uhrzeit (wenn kein Spiel läuft) erst, wenn die
Systemuhr synchronisiert ist; der Pi braucht also nach jedem Start ein Netz. Prüfen mit `timedatectl` (`System clock
synchronized: yes`). Ohne Netz zeigt die Tafel 0:00 und Admin > System meldet "Uhrzeit nicht synchronisiert".

**Das Notfall-Blatt drucken** (Admin > Notfall-Zugang > "Notfall-Blatt erzeugen"). Falls das Touch-Panel einmal ausfällt,
macht das gedruckte Blatt jedes Handy, Tablet oder jeden Laptop im Hallen-WLAN zum Bediener (Spiel, Musik, Licht, Modi;
Einstellungen brauchen weiter die PIN). Koppele zuerst einen Laptop mit Drucker (Admin > Fernbedienung, oder den SSH-Tunnel
von oben), erzeuge das Blatt, trage optional WLAN-Name und Passwort ein (dann kommt ein WLAN-QR-Code dazu; beides bleibt im
Browser und wird nicht an den Pi geschickt), drucke es auf A4 oder A5 und bewahre es im Zeitnehmerhäuschen auf. Der Code
wird nur einmal angezeigt; ein neues Blatt macht das alte ungültig. Das Blatt nennt den Pi über
`http://<hostname>.local:8080` und über seine aktuelle IP-Adresse. Die Anleitung für den Verein steht in
[NOTFALL.de.md](NOTFALL.de.md).

## 9. WLAN zu Hause und in der Halle

**Lege WLAN-Netze vorab an.** Der Pi kann sich mehrere Netze merken, du kannst also zu Hause einrichten und mit schon
bekanntem Hallennetz in der Halle ankommen. Lege das Hallennetz an, solange du noch zu Hause bist, entweder:

* im Terminal, mit dem Textmenü von NetworkManager:

  ```bash
  sudo nmtui
  ```

  wähle **Edit a connection** > **Add** > **Wi-Fi**, trage SSID und Passwort der Halle ein, speichere; oder
* auf dem Panel unter Admin > **WLAN**: tippe **Netzwerke suchen** und wähle das Netz (das geht für WPA2, WPA3,
  WPA Enterprise (PEAP) und versteckte Netze über **Verstecktes Netzwerk**, aber nur ein Netz in Reichweite lässt sich
  scannen; das Terminal ist also der Weg, das Hallennetz von zu Hause aus anzulegen). **Vergessen** löscht ein gespeichertes
  Netz.

Ein neues Netz wird als vorläufiges Profil angelegt und ersetzt ein älteres gleichen Namens erst, wenn es verbunden war; ein
Tippfehler im Passwort kostet dich also nie das funktionierende Netz. Wenn du das WLAN ausschaltest oder einem anderen Netz
beitrittst, von einem Gerät aus, das über dieses WLAN verbunden ist, fragt das Panel zuerst nach einer Bestätigung, weil die
Verbindung abbrechen kann. Das Passwort geht nur an NetworkManager; die App speichert oder protokolliert es nicht.

![WLAN-Seite](screenshots/admin-wlan-update.png)

**Eine feste Adresse.** Das Shelly-Hallenlicht ruft die StadionUhr über ihre Adresse auf, und das Notfall-Blatt druckt sie;
der Pi sollte also dieselbe Adresse behalten. Admin > WLAN > Karte **Feste Adresse** (Mitte der Seite oben):

* **Diese Adresse behalten** legt die Adresse fest, die der Pi gerade per DHCP hat.
* **Adresse eingeben** nimmt eine Adresse aus einem privaten Netz (zum Beispiel `192.168.1.50`), Präfix, Gateway und DNS.
* **Zurück zu DHCP** stellt die automatische Adressvergabe wieder her.

Jede Änderung ist vorläufig: Ein zweites Gerät muss die StadionUhr innerhalb von 90 Sekunden unter der neuen Adresse
erreichen, und das Gateway muss antworten, sonst kehrt die alte Einstellung von selbst zurück (das macht ein systemd-Timer,
auch wenn die App abstürzt, und `stadionuhr-netpin-boot.service` nach einem Stromausfall). Auf dem Touch-Panel erscheint ein
QR-Code; scanne ihn mit einem Handy im Hallennetz. Ein Laptop, der die Änderung gestartet hat, bestätigt automatisch. Ein
Laptop, der unter der alten Adresse gekoppelt war, muss unter der neuen neu gekoppelt werden. Noch besser: Reserviere die
Adresse für den Pi zusätzlich in deinem Router. Solange die Spieluhr läuft, ist keine Änderung möglich. Wenn die Karte "Das
Netzwerk-Hilfsprogramm ist nicht eingerichtet" sagt, führe im Repository-Ordner
`sudo ./deploy/install-units.sh "$(pwd)" "$(whoami)"` aus.

Sicherheitshinweise zur WLAN-Karte: polkit kann Rechte nicht auf einzelne Verbindungen beschränken, deshalb erlaubt die von
`install.sh` installierte Regel dem Dienstbenutzer, jede NetworkManager-Verbindung anzulegen, zu ändern und zu löschen (die
App selbst fasst nur WLAN-Profile an). Bei WPA Enterprise ohne CA-Zertifikat und Domain des Anmeldeservers prüft der Pi den
Server nicht; die API akzeptiert dafür `ca_cert` und `domain_suffix` (die Felder sind im Panel noch nicht vorhanden). Ob
`nmcli` das Passwort über `passwd-file` auf dem Pi zuverlässig übernimmt, ist an der Hardware nicht geprüft.

## 10. Vereinslogo

Die App liefert ein neutrales Standard-Logo mit. Lade dein Vereinslogo unter Admin > **System** > **Vereinslogo
(Bildschirmschoner)** hoch: eine PNG- oder SVG-Datei bis 2 MB. Der Bildschirmschoner und das Startbild benutzen es. Führe
danach `sudo ./deploy/splash.sh` erneut aus, um es aufs Startbild zu bringen.

Der Bildschirmschoner (schwarz mit bewegtem Logo, standardmäßig nach 10 Minuten Ruhe) schützt das Display vor dem
Einbrennen; eine Berührung weckt es und drückt nichts darunter.

![Bildschirmschoner](screenshots/bildschirmschoner.png)

Mannschaftswappen für die beiden Teams eines Spiels sind getrennt: Sie kommen aus der Teambibliothek oder von hockey-online.

## 11. Die Tafel anschließen

Wenn oben alles auf deinem Schreibtisch funktioniert:

1. Schalte den Pi aus. Ziehe das **Original-ANNAX-Steuergerät** ab (XP 280, und XD 280, wenn du es benutzt).
2. Stecke die ANNAX-Kabel in die XP- und XD-Buchsen des Gehäuses (XP für Uhr und Spielstand, XD für Strafen). Die Gravur am
   Gehäuse nennt sie.
3. Schalte ein. Die StadionUhr sendet bei jedem Start. Starte einen Modus und ein Spiel; die Tafel sollte Uhr, Spielstand
   und Strafen zeigen. Teste die Hupe.
4. Wenn die Tafel nichts zeigt, prüfe DP (Buchsenpin 4) und DN (Buchsenpin 5) jeder Leitung und die Fehlersuche unten.

Um zum Original-Steuergerät zurückzugehen, schalte den Pi aus, ziehe die StadionUhr ab und stecke das Steuergerät wieder an.
Die Verdrahtung (Pins, die Schnittstellenplatine, das Schaltbild) und alles Weitere, was du anschließen kannst, steht in
[CONNECTING.de.md](CONNECTING.de.md); der Ablauf für einen ersten Test mit einer zweiten Person steht in
[TEST-AM-PI.de.md](TEST-AM-PI.de.md).

## 12. Herunterfahren vom Panel

Der Ein/Aus-Button in der oberen Leiste (rechts neben der Uhr; auf einem kleinen Bildschirm oben auf der Startseite) öffnet
einen Dialog mit **Neu starten** und **Herunterfahren**. So lässt sich der Pi neu starten oder sauber ausschalten, bevor der Strom
getrennt wird. Beides verlangt ein Gedrückthalten von 1,5 Sekunden; steht ein Spiel auf der Tafel (oder läuft die Uhr), muss
zuerst ein Schalter umgelegt werden. Der Server sichert das Spiel, schreibt das Log auf die Karte (`stadionuhr-logsync.service`,
ein Fehler dort stoppt den Vorgang nicht) und führt dann `systemctl poweroff` oder `systemctl reboot` aus. Jedes offene Panel
zeigt "Wird heruntergefahren" oder "Wird neu gestartet". Warte nach **Herunterfahren**, bis der Bildschirm schwarz ist, bevor du
den Strom trennst; bei einem Neustart bleibt der Strom an. Ein Spiel, das auf der Tafel stand, geht danach mit **Fortsetzen**
weiter. Während ein Update installiert wird, wird beides abgelehnt.

* Nur das Panel selbst (der eigene Bildschirm des Pi) und ein Browser mit dem per PIN entsperrten Admin-Bereich dürfen es.
  Trainer-Handys, gekoppelte Fernbedienungen ohne PIN, API-Tokens und andere Websites werden abgelehnt (die Schaltfläche ist
  für sie ausgeblendet).
* Die polkit-Regel aus `install.sh` erlaubt dem Dienstbenutzer das Ausschalten und den Neustart des Pi
  (`org.freedesktop.login1.power-off` und `org.freedesktop.login1.reboot`, sonst nichts von logind) sowie den Start von
  `stadionuhr-logsync.service`. Ein Update vom Panel aus installiert die aktuelle Regel. Führe `install.sh` nach einem `git pull`
  von Hand erneut aus, sonst meldet das Panel, dass es nicht geklappt hat.
* Beides schlägt fehl (das Panel sagt es und kehrt zum Normalzustand zurück), solange ein anderer Benutzer oder root
  eine Login-Sitzung auf dem Pi hat, zum Beispiel eine offene SSH-Sitzung. Melde dich dort ab und versuche es erneut. Der
  Grund steht in `journalctl -u stadionuhr -e` ("poweroff refused" oder "reboot refused").

## 13. Optionale Extras

* **Showlichter und Hallenlicht** (Daslight, Shelly): [CONNECTING.de.md](CONNECTING.de.md#4-showlicht-daslight-und-hallenlicht-shelly) und [LIGHTS.de.md](LIGHTS.de.md).
* **Bluetooth-Lautsprecher** (der Pi spielt Musik vom Handy): führe einmal `./deploy/bluetooth.sh` aus, dann siehe
  [CONNECTING.de.md](CONNECTING.de.md#5-bluetooth-der-pi-als-lautsprecher). An der Hardware nicht geprüft.
* **Schnellerer Start:** `sudo ./deploy/fast-boot.sh --dry-run` zeigt, welche Dienste es abschalten würde
  (`NetworkManager-wait-online`, `cups`, `cups-browsed`, `ModemManager`; `bluetooth` nur mit `--bluetooth`, nie wenn du den
  Bluetooth-Lautsprecher benutzt). `sudo ./deploy/fast-boot.sh` tut es, `--restore` macht genau das rückgängig. SSH,
  Raspberry Pi Connect, NetworkManager und der Dienst `stadionuhr` werden nie angefasst. Miss vorher und nachher mit
  `systemd-analyze`.
* **Unbekannte Steuergeräte aufnehmen:** der Signal-Assistent, [SIGNAL-ASSISTANT.de.md](SIGNAL-ASSISTANT.de.md). Er braucht
  die Empfangsverdrahtung; im Spielbetrieb sendet der Pi nur.
* **Ein USB-TTL-Seriell-Adapter (5-V-Pegel) an der XD-Leitung:** [CONNECTING.de.md](CONNECTING.de.md#1-die-annax-tafelleitungen-xp-und-xd).

## 14. Fehlersuche

| Problem | Was zu prüfen ist |
|---|---|
| Das Panel bleibt schwarz | Die beiden `dtoverlay`-Zeilen aus [Abschnitt 4](#4-display-einstellungen-configtxt), das DSI-Flachbandkabel (der Pi 4 hat einen DSI-Anschluss) und `uname -r`: Bookworm braucht Kernel 6.12 oder neuer (`sudo apt full-upgrade`) |
| Das Bild steht im Hochformat | Admin > System > Logo-Karte > Bildschirm drehen > 90 oder 270 Grad |
| Die Berührung passt nicht zum Bild | `./deploy/kiosk.sh` ausführen und einmal neu starten; dann erneut drehen |
| Das Logo steht beim Start auf dem Kopf | `sudo ./deploy/splash.sh --sense cw` |
| Das Startbild erscheint zweimal | `sudo ./deploy/splash.sh` erneut ausführen (es fügt dem Initramfs die Treiberkette des Panels hinzu, [Abschnitt 7](#7-startbild-mit-dem-vereinslogo), Punkt 5) |
| `/dev/ttyAMA3` existiert nicht | Nach `install.sh` neu starten (das `uart3`-Overlay braucht es), dann `ls /dev/ttyAMA*` |
| Der Dienst startet nicht | `journalctl -u stadionuhr -n 50 --no-pager`. Ein serieller Port kann nur von einem Programm gleichzeitig benutzt werden: stoppe jedes andere Skript, das ihn hält |
| Das Log meldet, der XD-Port fehle | Der Dienst warnt nur. Für einen USB-TTL-Seriell-Adapter an der XD-Leitung siehe [CONNECTING.de.md](CONNECTING.de.md#1-die-annax-tafelleitungen-xp-und-xd) |
| `http://<hostname>.local:8080` öffnet sich nicht | Manche Android-Geräte lösen `.local` nicht auf: nimm die IP-Adresse (vom Installer ausgegeben und auf dem Notfall-Blatt) und eine feste Adresse |
| Die Tafel zeigt 0:00 statt der Uhrzeit | Der Pi hat keine Batterieuhr: er braucht für NTP ein Netz. Prüfe `timedatectl` (`System clock synchronized: yes`) |
| Die Tafel zeigt nichts | Das Original-Steuergerät hängt noch an der Leitung, DP oder DN ist falsch angeschlossen, oder "An die Tafel senden" ist aus (Admin > System). Prüfe `journalctl -u stadionuhr -f` |
| Klonen schlägt fehl | `git clone` braucht eine Verbindung zu GitHub. Das Repository ist öffentlich und braucht keine Anmeldung |
| Das Update wird abgelehnt | Die Spieluhr läuft, ein Spiel läuft auf der Tafel oder ein Unentschieden wartet auf Verlängerung (beende es zuerst), der Pi erreicht GitHub nicht, oder es gibt lokale Änderungen in `~/StadionUhr`. Siehe [UPDATING.de.md](UPDATING.de.md) |
| Kein Ton, das Panel sagt "Kein Audio-Player (mpv) installiert" | `sudo apt install mpv` (der Installer tut das) und den USB-Audioadapter prüfen. Siehe [SOUND.de.md](SOUND.de.md) |
| WLAN-Netze lassen sich vom Panel nicht ändern | `install.sh` installiert die polkit-Regel, mit der der Dienst WLAN-Profile ändern darf (NetworkManager selbst gehört zu Raspberry Pi OS); führe es erneut aus |

Um die Software ohne Pi und ohne Tafel auszuprobieren, starte sie auf einem Mac oder PC im Mock-Modus, siehe
[../CONTRIBUTING.md](../CONTRIBUTING.md).
