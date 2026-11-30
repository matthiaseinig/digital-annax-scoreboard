[English](ASSEMBLY.md) | Deutsch

# Zusammenbau

Schritt für Schritt von den gedruckten Platten zur fertigen StadionUhr. Jeder Schritt nennt die Teile, die Schrauben und das Werkzeug, zeigt
das Rendering und, wo der Eigner eines gemacht hat, das Foto des echten Teils.

Vorher: [die Teile drucken](PRINTING.de.md), [die Teile kaufen](BOM.de.md), und am Ende den Kasten
[Korrekturen für den ersten v9-Druck](#korrekturen-für-den-ersten-v9-druck) lesen, wenn du Drucke des ersten v9-Satzes hast. Die Verdrahtung
und die Steckerbelegung stehen in [HARDWARE.md](../HARDWARE.md#wiring) (englisch), [interface-board.de.md](../interface-board.de.md) und der
[ANNAX-Referenz](../annax/connections.de.md). Die deutschen Entwurfsnotizen mit allen Maßen stehen in
[hardware/enclosure/README.md](../../hardware/enclosure/README.md) (Runden 10 bis 13).

> **Vorrang 1: die Anzeigetafel darf nicht beschädigt oder im Spielbetrieb gestört werden.** Nie einen Pi-Pin an Buchsenpin 1
> (+24 V) oder an die Abschirmung legen, und nie zwei Sender gleichzeitig auf eine Leitung lassen: den originalen ANNAX-Regler
> abstecken, bevor die StadionUhr sendet.

> Dies ist der Entwurf der Gehäuserunde 13 (Issue #147). Alles stammt aus den Entwurfsnotizen und dem echten Bau des Eigners. Was an
> einem echten Gerät nicht bestätigt ist, ist mit **unbestätigt** markiert.

![Die Schale mit Display, Glasring und Rückwand, Explosionsansicht](images/renders/render-exploded-shell.png)

*Übersicht der Schale, explodiert: das Displaymodul, der Glasring und die Rückwand; der Deckel links (blau, rechts) ist herausgezogen. Das Rendering zeigt weder Strebenhalter noch Strebe noch Fuß.*

## Reihenfolge der Schritte

| Schritt | Was | Gedruckte Teile |
|---|---|---|
| 1 | Stahl vorbereiten und einlegen | Fußplatte |
| 2 | Gewindeeinsätze setzen | alle |
| 3 | Schienen | Fußplatte, Schienen |
| 4 | KFV-Buchsenkapsel | KFV-Kapsel |
| 5 | Verdrillte Paare unter dem Pi | |
| 6 | Schnittstellenplatine, Display-Stromkabel, Pi, USB-C | |
| 7 | Glasring auf die Rückwand | Glasring, Rückwand |
| 8 | UGREEN-Adapter mit Schaumklebeband | Rückwand |
| 9 | Rückwand auf das Display | |
| 10 | Stecker von hinten, Deckel links | Deckel links |
| 11 | Display auf die Fußplatte: Drehachsenschrauben | |
| 12 | Strebenhalter und Strebe | Strebenhalter, Strebe |
| 13 | Kabel im Fuß | |
| 14 | Fußdeckel mit seinen 10 Schrauben, Füße | Fußdeckel |
| 15 | Abschlussprüfung | |

Die Reihenfolge ist aus den Entwurfsnotizen ("Montage v9") angepasst, sie folgt ihnen nicht genau. Die Notizen machen die Trockenprobe und das Kleben des Glasrings (hier Schritt 7) **vor** der Vorbereitung des Displays (hier die Schritte 5 und 6); mach es genauso, denn die Trockenprobe braucht das blanke Display und der Kleber braucht 24 Stunden zum Aushärten. In der Liste des Eigners stand die Schnittstellenplatine vor den Paaren; die Notizen verlegen die Paare zuerst, **bevor der Pi auf seinen Bolzen sitzt**, weil sie zwischen Blech und Pi laufen. Das bleibt hier so.

## Werkzeug

Lötkolben mit sauberer Spitze, Lötzinn, Sechskantschlüssel (2,5 mm für M3), Kreuzschlitz-Schraubendreher
(Senkkopfschrauben), Seitenschneider, Zange oder Pinzette, Skalpell, kleine Feile, Multimeter, ein weiches Tuch zum Ablegen des
Displays, ein 7-mm-Bohrer für eine der Korrekturen. Für den Stahl: Bügelsäge und Feile nur, wenn du ihn selbst ablängst.

---

> **Die Schutzfolie vom Displayglas NICHT abziehen, bevor das Gerät vollständig montiert und getestet ist.** Sie schützt das Glas während des ganzen Aufbaus vor Kratzern, Kleber und Fingerabdrücken. Das Abziehen ist die allerletzte Handlung (Schritt 15).

## Schritt 1: Stahl vorbereiten und einlegen

![Vier Stahlstäbe, entgratet und verzinkt gesprüht: drei lange und ein kurzer](images/steel-ballast-bars-zinc-sprayed.jpg)

**Teile:** 3 Flachstähle S235 40 x 12 x 175 mm (je 659 g) und 1 Flachstahl 25 x 12 x 72 mm (170 g), zusammen etwa 2,1 kg. **Werkzeug:** Bügelsäge (falls du ablängst), Feile, Kaltverzinkungs-Spray.

1. Der Eigner hat die Stäbe fertig abgelängt gekauft. Wenn du selbst sägst: 175 mm plus/minus 2 mm und 72 mm.
2. **Entgrate** jede Schnittkante mit der Feile, damit kein Grat die gedruckte Tasche oder ein Kabel schneidet.
3. **Verzinkt sprühen**: Flächen und Schnittkanten, trocknen lassen.
4. Die Fußplatte mit der Hohlraumseite nach oben legen. Die drei langen Stäbe in die drei Haupttaschen legen und den kurzen in die kleine Tasche oben links (gesehen wie im Foto). **Quetschrippen** in den Taschen halten die Stäbe.

![Die Fußplatte mit allen vier verzinkten Stahlstäben in ihren Taschen](images/foot-plate-steel-bars-installed.jpg)

*Fußplatte von unten, alle vier Stäbe drin, bevor der Deckel aufkommt: drei nebeneinander, der kurze in der kleinen Tasche oben links.*

![Rendering der Fußplatte von unten mit den Stahltaschen](images/renders/render-foot-plate-below.png)

*Dieselbe Ansicht als Rendering der Platte allein: die Taschen sind leer, es ist kein Stahl gezeichnet. Der Stahl kann jederzeit vor dem Deckel (Schritt 14) rein; die Entwurfsnotizen führen ihn
spät auf, das Foto des Eigners zeigt ihn vor den Kabeln. Beides geht (unbestätigt, was einfacher ist).*

## Schritt 2: Gewindeeinsätze setzen

![Fußplatte, Schienen und KFV-Kapsel mit gesetzten Messingeinsätzen, bündig mit der Fläche](images/foot-plate-kfv-box-rails-heat-set-inserts.jpg)

*Fußplatte, Schienen und KFV-Kapsel mit bündig gesetzten Einsätzen. Die zwei leeren Löcher in der Mittelrippe sind die größeren Sitze
der Schienenschraubenköpfe (6,2 mm), keine Einsatzlöcher.*

**Teile:** 21 Messing-Gewindeeinsätze M3 x 4, Lochdurchmesser 4,1 mm. **Werkzeug:** Lötkolben bei 220 bis 230 Grad (PLA), Pinzette.

| Teil | Einsätze | Wo |
|---|---|---|
| Fußplatte | 10 | 8 für die Deckelschrauben, 2 in den Pfosten für die zwei oberen Schrauben der KFV-Kapsel |
| KFV-Kapsel | 2 | in den zwei Bossen des Kapselbodens (Loch von unten) |
| Schienen | 4 | 2 in jeder Schiene |
| Rückwand | 5 | 4 in den Bossen des Strebenhalters (von außen, bündig), 1 im Schraubblock am Portfeld (für den Deckel links) |
| **Summe** | **21** | |

So geht es:

1. Den Einsatz auf das Loch setzen, den Kolben aufsetzen und **gerade** eindrücken, bis der Einsatz **bündig** mit der Fläche ist. Nicht
   über die Fläche hinausdrücken.
2. Etwa 10 Sekunden abkühlen lassen, ohne ihn zu berühren.
3. Jeden mit einer passenden Schraube prüfen, bevor du darauf aufbaust. Ein schiefer Einsatz lässt sich jetzt leichter korrigieren.
4. An der Rückwand erlauben die Notizen zwei Wege für die 4 Halter-Einsätze: von **außen** bündig eingepresst (der Weg des Eigners) oder von innen in die Tasche des Bosses. Nimm den Weg des Eigners.

Die Messingeinsätze im Kasten des Eigners sind als "M3 x 4 x 5" beschriftet; **der Außendurchmesser ist unbestätigt**. Die Modelllöcher sind 4,1 mm. Drücke zuerst einen in den
`kfv_coupon`.

## Schritt 3: Schienen

![Rendering der Unterseite ohne Deckel: Schienen, Stahl, Kabel und die KFV-Kapsel](images/renders/render-below-cover-off.png)

*Der Sockel von unten ohne Deckel.*

**Teile:** beide Schienen (die gekerbten Strebenschienen), 4 Schrauben. **Schrauben:** hinten M3 x 12 (2), vorn M3 x 14 (2, ideal). **Werkzeug:** Sechskantschlüssel 2,5 mm.

1. Jede Schiene in ihre **0,5-mm-Tasche** in der Plattenoberseite legen.
2. Von unten (Hohlraumseite) verschrauben, der Kopf im 6,2-mm-Sitz in der Mittelrippe: **hinten M3 x 12**, **vorn M3 x 14**.
3. Hast du kein M3 x 14 (die Kästen des Eigners haben keines): nimm auch **vorn M3 x 12**. Sie greift etwa 2 mm weniger. **Nie M3 x 16**: sie stößt im Einsatzloch an.
4. **Die Schienen nicht kleben.** Sie tragen die Last der Strebe. Linsenkopfschrauben (ISO 7380) gehen statt Zylinderkopf.

## Schritt 4: KFV-Buchsenkapsel

![Rendering der KFV-Kapsel mit den Buchsen XD und XP](images/renders/render-kfv-box.png)

**Teile:** KFV-Kapsel (mit 2 Einsätzen), 2 Lumberg-KFV-60-Buchsen mit M18-Muttern, 2 verdrillte Paare (rot/weiß für XD, gelb/weiß für XP, 51 bis 51,5 cm: die echten Paare des Eigners, gelb/weiß XP 51,5 cm, rot/weiß XD 51 cm), 2 zweipolige Dupont-Stecker, Schrumpfschlauch. **Schrauben:** 2 x M3 x 12 (Kapsel an die Platte, später). **Werkzeug:** Lötkolben, Schlüssel für M18 (die Muttern haben 24 mm Schlüsselweite), Multimeter, Sekundenkleber.

1. Jede KFV-60-Buchse von **hinten** in ihr Loch der Kapsel stecken (XD links, XP rechts, wie auf der Kapsel graviert).
2. Die M18-Muttern von unten aufsetzen. **Eine flache Seite der Sechskantmutter nach unten** drehen (zum Deckel), keine Ecke. Die runden Mutterntaschen im Deckel lassen dann
   einen Spalt von 0,29 mm je Seite; mit einer Ecke unten wären es etwa 4 mm.
3. Die Mutter festziehen (Schlüssel auf die Mutternflächen), dann einen **Tropfen Sekundenkleber** auf das Gewinde der Kupplungsmutter geben (Entscheidung des Eigners: Sekundenkleber reicht, keine Schraubensicherung). Auf welche Fläche genau der Tropfen kommt, ist unbestätigt.
4. Jedes verdrillte Paar an **zwei benachbarte äußere Lötkelche** seiner Buchse löten: die farbige Ader (rot oder gelb) an einen Pin, weiß an den nächsten. Der Eigner hat beide Buchsen gleich verdrahtet.

![Die Lötseite beider KFV-Buchsen, je ein Paar an zwei benachbarten Pins](images/kfv-sockets-solder-side-wiring.jpg)

*Lötseite: in der Ausrichtung des Fotos sitzt die farbige Ader links der zwei Pins, die weiße rechts. Die Pinnummern sind im Foto nicht
lesbar.*

> **Welche Pins (unbestätigt):** laut [ANNAX-Referenz](../annax/connections.de.md) führt die Buchse +24 V auf Pin 1, 0 V auf Pin 6 (Mitte),
> DP auf Pin 4 und DN auf Pin 5. Die Paare des Eigners liegen auf zwei benachbarten äußeren Pins, aber **welche beiden, ist unbestätigt**,
> und welche Farbe an welchen Pin gehört, ist ebenfalls unbestätigt. Reagiert die Tafel nicht, prüfen, dass beide Adern des Kabels an DP (Pin 4) und DN (Pin 5) liegen wie in der Pin-Tabelle, und nichts an Pin 1 (+24 V) oder Pin 6 (0 V) ([Fehlersuche](../interface-board.de.md)).
>
> **Pflichtprüfung, bevor die Anzeigetafel angeschlossen wird:** mit dem Multimeter im Durchgangsmodus an beiden Buchsen prüfen, dass **keine Ader des Paars auf
> Pin 1 (+24 V) oder auf Pin 6 (0 V) liegt**. Keinen ANNAX-Stecker einstecken und die Tafel nicht anschließen, bevor das erledigt ist.

![Die zwei fertigen Platinenkabel: rot/weißes Paar für XD, gelb/weißes Paar für XP](images/kfv-socket-cables-xd-red-xp-yellow.jpg)

*Die fertigen Kabel: Buchse am einen Ende, 2-poliger Dupont-Stecker am anderen, eine Schrumpfschlauchhülse nahe am Stecker. Rot/weiß = XD (Strafzeit), gelb/weiß = XP (Spielzeit).*

5. Den Dupont-Stecker an das andere Ende jedes Paars setzen. Vor dem Stecken prüfen, dass beide Adern des Kabels an DP (Pin 4) und DN (Pin 5) liegen wie in der Pin-Tabelle, und nichts an Pin 1 (+24 V) oder Pin 6 (0 V) (eine falsche Verbindung liefert keine oder verstümmelte Daten).

![Die KFV-Kapsel von innen mit beiden verdrahteten Buchsen](images/kfv-box-inside-sockets-wired.jpg)

*Von innen: beide Buchsen montiert, an jeder ein Paar, und die Schraubbosse der Kapsel.*

![Die KFV-Kapsel von außen mit den Beschriftungen XD und XP](images/kfv-box-front-xd-xp-labels.jpg)

6. Die Kapsel jetzt auf die Platte setzen (die Entwurfsnotizen tun das in ihrem Schritt 2, mit den Schienen, vor den Kabeln): von **oben** aufsetzen, die Rippen in die Öffnung, das Dach auf die Platte, die Pads auf die Pfosten, und mit **2 x M3 x 12** in die Pfosteneinsätze verschrauben. Handfest mit dem 2,5er Schlüssel, etwa 0,4 Nm, nie über 0,8 Nm (die Pfosten sind nur 6,5 mm hoch).

## Schritt 5: Die verdrillten Paare unter dem Pi

Die Paare liegen **zwischen dem Blech des Displays und dem Pi**, also verlegst du sie, **bevor der Pi auf seine Bolzen geschraubt wird**.

![Das Display mit dem Pi 4 und der Schnittstellenplatine; die Paare sind noch nicht verlegt](images/display-back-pi4-with-interface-board.jpg)

*Das Display mit dem Pi 4 und der Schnittstellenplatine (Foto des Eigners). Die Paare sind auf diesem Foto nicht zu sehen, und der Pi ist schon aufgeschraubt: verlege die Paare zuerst. Sie beginnen an der Schnittstellenplatine, laufen am langen Pi-Rand zum USB/Ethernet-Ende (links im Foto) und gehen dort unter den Pi, wie im Weg unten.*

**Teile:** die zwei Paare, **eine Schrumpfschlauchhülse je Paar** (keine gemeinsame Hülse). **Werkzeug:** Heißluftpistole oder Feuerzeug, Seitenschneider.

Weg (aus `cable_v9.py`):

1. Am Platz der Schnittstellenplatine beginnen (oben rechts am Pi, das Ende der GPIO-Leiste mit Pin 1).
2. Beide Paare außen am **langen Pi-Rand** auf dem Blech zum USB/Ethernet-Ende führen, hinter dem oberen Bolzen an diesem Ende.
3. Dort **unter den Pi**, am hinteren Ende der USB- und Netzwerkbuchsen nach unten (Richtung USB-C-Kante), quer über dem unteren Bolzen bis **vor den SoC** (nicht unter den SoC: Wärme), und unter der unteren Pi-Kante zur Mittelöffnung hinaus.
4. Flach auf das Blech legen, nicht kreuzen. Die Buchsenenden zeigen durch die spätere Mittelöffnung zum Fuß.
5. Ein verdrilltes Paar ist etwa 2 mm dick (gemessen) und gleitet frei unter dem Pi (Spalt 4,0 mm).

**Christians Rat (vom Eigner weitergegeben):**

* **Scheuern:** das Paar darf durch Vibration nicht an der rauen **Lötseite** der Pi-Platine scheuern. Eine **Schrumpfschlauchhülse über jedes Paar** auf der Strecke unter dem Pi, **eine Hülse je Paar** (damit sich die Paare noch gegeneinander bewegen können). Alternativen: Kaptonband auf der Pi-Unterseite oder eine Führung.
* **Antenne:** die Paare **so weit wie möglich von der WLAN- und Bluetooth-Antenne** fernhalten (das Funkmodul und die Platinenantenne des Pi). Sonst können sie Empfangsstärke kosten und 2,4/5 GHz in die Verdrahtung der Anzeigetafel tragen. Das alte System ist Low-Tech und geht davon nicht kaputt, aber vermeide es trotzdem. Der Eigner legt sie am USB/Ethernet-Ende unter den Pi. **Unbestätigt:** ob dieses Ende weit genug von der Antenne entfernt liegt, wurde noch nicht an der offiziellen mechanischen Zeichnung des Raspberry Pi geprüft; das ist eine offene Prüfung.

## Schritt 6: Schnittstellenplatine, Display-Stromkabel, Pi, USB-C

![Die Rückseite des Displays mit dem Pi 4, der Schnittstellenplatine und dem Stromkabel](images/display-back-pi4-with-interface-board.jpg)

*Die Rückseite des Waveshare-10,1-Zoll-DSI-Displays mit aufgeschraubtem Pi 4 samt Kühlkörpern, dem DSI-Band und der Schnittstellenplatine auf der GPIO-Leiste, das rot/schwarze Display-Stromkabel zur Platine geführt.*

**Teile:** Pi 4 mit Kühlkörpern, 4 M2,5-Schrauben (wie geliefert) auf die Displaybolzen, Schnittstellenplatine, DSI-Band, das rot/schwarze Stromkabel des Displays, USB-C-Netzkabel. **Werkzeug:** kleiner Kreuzschlitz-Schraubendreher.

1. Den **Pi** auf die **vier hohen Bolzen** des Displays schrauben (die Paare darunter nicht einklemmen; der Spalt ist 4,0 mm, das Paar 2 mm).
2. Die **Schnittstellenplatine** auf die GPIO-Leiste stecken (2 x 5 Leiste, Pi-Pins 1 bis 10).
3. Die zwei Dupont-Stecker der Paare **unter dem Überstand der Platine** auf die Platine stecken, parallel zum Display, Abgang nach -x. XD (rot/weiß) und XP (gelb/weiß): gegen die Beschriftung und [interface-board.de.md](../interface-board.de.md) prüfen. **Welche Stiftleiste der Platine die Paare aufnimmt, ist unbestätigt**: nicht annehmen, die Platine vor dem Stecken prüfen.
4. Das **Stromkabel des Displays (rot 5 V, schwarz GND)** in die Stiftleiste der Platine dafür stecken und flach auf dem Blech zum Stromeingang neben der DSI-Buchse legen. **Welche Stiftleiste das Displaykabel aufnimmt, ist unbestätigt**: die Entwurfsnotizen legen den Display-Strom auf einen 3-poligen JST auf Seitenstiften der Platine (mit einer 2-poligen Buchse am Display-Ende), die Platine hat aber eine 2 x 5 Leiste zum Pi und eine 3-polige Leiste, und der Eigner hat nicht gesagt, welche wofür ist. Die Platine reicht die 5 V durch; vom Display geht nichts direkt an die Pi-Leiste. Die Lage des Stromeingangs am Display ist eine Annahme des Modells (am echten Display unbestätigt). Polung mit dem Multimeter prüfen.
5. Das **DSI-Band** einstecken (Pi DSI1).
6. Das **USB-C-Netzkabel jetzt einstecken**, solange die Schale noch offen ist: von innen durch die Mittelöffnung in einer Schlaufe **um Stift 1** legen (der Zugentlastungsstift der Rückwand, kein Buchsenpin) und dann zur Buchse des Pi. Wenn die Schale aufsitzt, kommst du nicht mehr heran.

![Christians Schnittstellenplatine, Bestückungsseite](images/christian-interface-board-component-side-a.jpg)

*Die Referenz-Schnittstellenplatine von Christian Fischbach: zwei Transistoren, Widerstände, eine 2 x 5 Leiste zum Pi und eine 3-polige Leiste.*

## Schritt 7: Glasring auf die Rückwand

![Rendering der Rückwand von hinten gerade mit dem Deckel](images/renders/render-rear-straight.png)

**Teile:** Glasring (Platte 4), Rückwand (Platte 5), CA-Gel oder 2K-Epoxid (kein Lösemittelkleber), P240-Papier, Isopropanol, ein Gewicht von 1 bis 2 kg.

> **Die Schutzfolie auf dem Glas lassen.** Kleber vom Rand der Folie fernhalten (eine Kleberlinie unter dem Folienrand ist schwer zu entfernen); herausgedrückten Kleber sofort abwischen.

1. **Erst eine Trockenprobe.** Den Ring auf die Rückwand setzen (die Zunge des **Rings** in die Nut der **Rückwand**), das Display einsetzen und die 4 Eckschrauben anziehen. Das Glas geht ohne Kraft hinein. Die Glasfront **hinter** der Vorderkante des Rings messen: Ziel 0,3 bis 0,5 mm. Weicht es ab, den Ring in der anderen Höhe drucken (die Entwurfsnotizen nennen 12,2 oder 12,6). Den Spalt Glas zu Ring an beiden Längsseiten prüfen (Entwurfsnotizen: 0,25 und 1,42 mm). Alles wieder auseinandernehmen.
2. Die Klebeflächen anschleifen (P240) und mit Isopropanol entfetten.
3. Den **Ring mit der sichtbaren Vorderkante nach unten** auf eine ebene Platte legen: Zunge und Klebefläche zeigen nach oben.
4. Eine **dünne Raupe auf den Ring** ziehen: auf die Flanschfläche außen und innen der Zunge und rund um die Zunge. **Den innersten Streifen der Flanschfläche (1,2 mm breit, am Glasrand) frei lassen**, und **keine Raupe in die Nut der Rückwand** (sie liegt unten und der Kleber liefe heraus).
5. Die Rückwand mit der **Vorderseite nach unten** aufsetzen (Nut über die Zunge), gleichmäßig beschweren (1 bis 2 kg), herausgedrückten Kleber an der Außenfase abwischen.
6. Aushärten: CA etwa 10 Minuten handfest, 24 Stunden voll; Epoxid nach Datenblatt.

## Schritt 8: UGREEN-Adapter mit Schaumklebeband

![Rendering des UGREEN-Halters von der Anzeigeseite: zwei Schienen, zwei Querstege, ein Anschlag](images/renders/render-ug-holder-inside.png)

*Der neue Halter ist zur Anzeige hin offen: zwei Schienen, zwei Querstege, ein Anschlag mit Schlitz für die Klinke.*

**Teile:** Rückwand mit dem Ring, UGREEN-USB-Audio-Adapter, doppelseitiges **Schaumklebeband** 1,0 mm. **Werkzeug:** Schere.

Das geschieht **nach dem Aushärten des Klebers und bevor die Schale auf das Display kommt**:

1. Die Rückwand mit der **Vorderseite nach oben** legen.
2. Das **Schaumklebeband auf die zwei Querstege** kleben.
3. Den Adapter **von oben** (von der Anzeigeseite) zwischen die Schienen drücken, mit der **flachen Seite zu den Stegen**, und die Klinkenbuchse zum Anschlag (+x) schieben. Der Adapter ist mit 19 mm Breite modelliert (gemessen 18,5 bis 19).
4. Fällt das Band später ab, bleibt der Adapter zwischen den Querstegen und dem Display in den Schienen gefangen.
5. Das **UGREEN-USB-Kabel von oben** in den Schlitz der Bandwand legen und den Stecker durch das Fenster unter dem Deckel nach hinten führen.

![Einsetzen des Adapters, 30 mm vor der Einbaulage](images/renders/render-ug-insert-1.png)
![Adapter eingesetzt, Kabel im Schlitz der Bandwand](images/renders/render-ug-seated.png)

*Links: der Adapter wird von der Anzeigeseite eingesetzt. Rechts: eingesetzt, das Kabel im Schlitz (gelb ist das Band).*

Der Audiostecker wird später eingesteckt (Schritt 10).

## Schritt 9: Rückwand auf das Display

**Teile:** Display mit dem Pi (Schritt 6), die geklebte Schale, 4 x M2,5 x 6 Senkkopfschrauben (nicht x 8: zu lang, die Anzeige stand am Aufbau des Eigners vor), 2 Display-Puffer 8 x 1,5 mm. **Werkzeug:** Kreuzschlitz-Schraubendreher.

1. Die **zwei Display-Puffer** (8 x 1,5 mm) in die Mulden der Rückwand kleben.
2. Das Display mit dem **Glas nach unten auf ein weiches Tuch** legen.
3. Die Buchsenenden der Paare, das USB-C-Kabel, das Audiokabel und das Netzwerkkabel **zuerst** durch die **Mittelöffnung** der Rückwand fädeln.
4. Die Schale über das Display absenken: das Glas geht in den Ring, die Abstandshalter des Displays liegen an der Rückwand an.
5. **4 x M2,5 x 6 Senkkopf** (nicht x 8) von hinten in die Eck-Abstandshalter schrauben, Köpfe bündig.

![Die Rückwand auf dem Display](images/back-panel-fitted-on-display-ugreen-cables.jpg)

*Die Rückwand auf dem Display (erster v9-Druck, Behelf des Eigners nach dem Abtrennen des UGREEN-Halters): der Pi scheint durch die Lüftungsfelder, der UGREEN-Adapter liegt in der Mittelöffnung, die ANNAX-Paare treten dort aus und das USB-Kabel schlingt sich durch den aufgesägten Schlitz oben. Der neue Halter aus Schritt 8 ersetzt diesen Behelf.*

## Schritt 10: Stecker von hinten und der Deckel links

![Der Deckel von hinten eingesetzt, 40 mm vor dem Sitz](images/renders/render-lid-insert-1.png)
![Der Deckel eingesetzt](images/renders/render-lid-seated.png)

**Teile:** Deckel links (Platte 1), **1 x M3 x 6 Senkkopf** (M3 x 5 geht auch). **Werkzeug:** Kreuzschlitz-Schraubendreher.

1. Bei abgenommenem Deckel den **USB-Stecker** des UGREEN in **USB 2** des Pi stecken, und das Netzwerkkabel (falls genutzt) in die RJ45-Buchse, von hinten.
2. Jedes Kabel von oben in seinen Schlitz der Bandwand legen.
3. Den **Deckel gerade von hinten** auf das Display zu aufsetzen, die Kabel fahren von der Vorderkante in die Schlitze im Deckelboden. Es gibt keine Zunge und kein Einschwenken: der Deckel bewegt sich nur in einer Richtung.
4. Mit **einer M3 x 6 Senkkopf** (oder x 5) in den Einsatz des Schraubblocks befestigen. **Nicht M3 x 8:** die Spitze stieße 0,9 mm vor dem Sitz des Kopfes auf den Boden des Einsatzlochs. Eine Schraube genügt (in der Ebene halten Band, Portfeld und Fuge den Deckel).
5. Den **Audio-Klinkenstecker** von hinten durch die Mittelöffnung stecken: 15 mm rechts der Buchse senkrecht hinein, dann nach links verschieben und einstecken.

![Die Klinke hinter der Mittelöffnung, eingesteckt](images/renders/render-ug-audio-plugged.png)

*Schnitt: die Klinke eingesteckt.*

## Schritt 11: Display auf die Fußplatte: Drehachsenschrauben

![Rendering des fertigen Geräts von vorn bei 52,5 Grad](images/renders/render-front-34.png)

**Teile:** 2 x M5 x 30 mit Scheibe 15 mm, 2 Gleitscheiben M5 (10 x 1 mm), 2 Stoppmuttern M5. **Werkzeug:** Schraubenschlüssel 8 mm, Sechskantschlüssel nach Bedarf.

1. Das Display mit der Schale **zwischen die Wangen** der Fußplatte setzen.
2. Auf jeder Seite: M5 x 30 mit der Scheibe **von außen**, die **Gleitscheibe zwischen Nabe und Wange**, die **Stoppmutter** in die Tasche der Nabe.
3. Die Stoppmutter so anziehen, dass das Display spielfrei schwenkt (die Entwurfsnotizen nennen kein Drehmoment).

![Die Rückwand auf ihren Drehachsenschrauben an der Fußplatte eingehängt](images/back-panel-on-foot-plate-hinged-rails.jpg)

*Die Rückwand an der Fußplatte eingehängt (Foto des Eigners, erster v9-Druck, flach hingelegt): die Drehachsenschrauben sitzen an den zwei Naben, die Schienen und die KFV-Kapsel sind auf der Fußplatte, Strebenhalter und Strebe sind noch nicht montiert.*

## Schritt 12: Strebenhalter und Strebe

![Schnitt durch die Halterschrauben bei 52,5 Grad: die Köpfe (schwarz) in ihren Sitzen, die Strebe blau](images/renders/render-bracket-section.png)

*Schnitt durch die Schrauben bei 52,5 Grad: Köpfe in den Senkungen, frei von der Strebe.*

**Teile:** Strebenhalter (Platte 2), Strebe (Platte 3), **4 x M3 x 8 Linsenkopf (ISO 7380)**, Strebenbolzen M4 x 120 (auf etwa 108 mm gekürzt und entgratet), Scheibe M4, Stoppmutter M4. **Werkzeug:** Sechskantschlüssel 2,5 mm, Bügelsäge, Feile.

1. Den **Halter an die Rückwand** schrauben mit **4 x M3 x 8 Linsenkopf, ohne Scheibe**, die Köpfe in den 6,5-mm-Senkungen. Die Einsätze sitzen von außen bündig; 4 Gewinde greifen; die Spitze bleibt 2,3 mm von der Schnittstellenplatine entfernt. **Nicht M3 x 12** (die Spitze erreichte die Platine). **Handfest.**
2. Die Stütze von der Strebe abbrechen (die Flossen).
3. Die Strebe auf den **M4-Bolzen** mit Scheibe und Stoppmutter im Halter montieren.
4. Die Strebe in die **gekerbten Schienen** einhängen: die Kerben stellen die Neigung ein, 40 bis 65 Grad in 5-Grad-Schritten.

![Rendering hinten links: Strebe in den Schienen, Halter an der Rückwand](images/renders/render-rear-left-lid.png)

## Schritt 13: Kabel im Fuß

![Die Fußplatte von unten mit der endgültigen Kabelführung](images/foot-plate-cables-routed-final.jpg)

*Die endgültige Führung des Eigners, von unten gesehen (das Display liegt links): USB-C-Netzkabel in der linken Spur, Audiokabel und beide ANNAX-Paare in der rechten Spur, kein Netzwerkkabel. Die beiden Spuren sind austauschbar.*

**Teile:** USB-C-Netzkabel, Audiokabel, Netzwerkkabel (optional), beide Paare, Kabelbinder 2,5 x 100 mm. **Werkzeug:** Seitenschneider.

Alle Kabel gehen durch die **Mittelkerbe vorn** in die Platte hinein und heraus. Verlege sie **vor dem Deckel** und mit dem Display bei etwa 65 Grad für die Bindestellen.

* **USB-C-Netzkabel:** linke Seitenspur (die frühere Netzwerkspur), wie im Foto oben.
* **Audiokabel und beide ANNAX-Paare:** rechte Seitenspur, bis zu den KFV-Buchsen hinten. Die beiden Spuren sind austauschbar.
* **Kein Netzwerkkabel** am Aufbau des Eigners. Wer eines nutzt, gibt ihm eine eigene Spur.
* Die Kabel liegen auf der Deckelplatte (0,3 mm Luft). **Alle Kabel passen bei aufgesetztem Deckel** (der Eigner bestätigt).
* **Die Führung ist frei.** Ohne Netzwerkkabel kann das Audiokabel nach links; das Netzkabel kann nach links, um es von den ANNAX-Paaren fernzuhalten.
* Die Kabel an den Binderrippen zur Zugentlastung binden (etwa 6 Binder; die Stückliste führt 10). **Beide Binderstellen vor der Mittelkerbe haben seit Runde 14 einen Durchgangsschlitz durch die Rippe hinter dem Block.** An einer Platte aus früherem Druck hat der Block bei x 47..55 keinen, siehe den [Korrekturkasten](#korrekturen-für-den-ersten-v9-druck).

![Beide Binderstellen von vorn gesehen: auf einer Seite geht der Binder durch den Rippenschlitz, auf der anderen gibt es keinen](images/foot-plate-tie-ribs-front-view.jpg)

*Die zwei Binderstellen des ersten Drucks (Foto des Eigners, von unten, Vorderkante unten, also +x links): die Stelle rechts (x -55,6..-47,6) hat einen Schlitz durch die Rippe hinter dem Block, der Binder geht leicht hindurch. Die Stelle links (x 47..55) hat keinen, der Binder lässt sich nicht hinter das Kabel schieben.*

![Dieselbe Platte von genau unten: der Binder läuft durch den Schlitz in der Rippe](images/foot-plate-tie-ribs-slot-and-no-slot.jpg)

*Derselbe Druck von genau unten (Vorderkante rechts, +x unten): der Binder läuft durch den Schlitz hinter dem Block oben (x -55,6..-47,6). Der Block unten (x 47..55) hat keinen Schlitz.*
* Genug Länge lassen, damit das Display zwischen 40 und 65 Grad schwenkt. Die Paare des Eigners (51 bis 51,5 cm) passen, aber die Reserve ist klein: der Weg braucht 491 bis 509 mm (Entwurfsnotizen), also nicht kürzer machen. Zum Anheben der KFV-Kapsel um etwa 30 mm im Service reicht sie nicht; die Notizen sagen, dafür die Paare an ihrer Kupplung zu trennen.

![Rendering der Kabelwege unter der Platte](images/renders/render-cable-route.png)

*Rendering der Kabelwege im Modell, von unten gesehen (die Platte ist durchscheinend gezeichnet).*

## Schritt 14: Fußdeckel mit seinen 10 Schrauben, und die Füße

![Die Explosionsansicht des Kapselbodens: die zwei Kapselschrauben und der Deckel von unten](images/renders/render-exploded-kfv-floor.png)

**Teile:** Fußdeckel (Platte 2), **10 x M3 x 5 Senkkopf** (8 Platte, 2 Kapsel), 4 große Füße 12 mm x 4,25, 5 kleine Puffer 8 mm. **Werkzeug:** Kreuzschlitz-Schraubendreher.

1. Den Deckel **von unten** aufsetzen, als Letztes. Die M18-Muttern sitzen in ihren Taschen, flache Seite unten. Die Kabel liegen auf dem Deckel.
2. Zuerst die **2 Schrauben in die Bodenbosse der KFV-Kapsel**, dann die **8 Schrauben in die Platteneinsätze**: M3 x 5 Senkkopf (2,8 mm im Eingriff; die Entwurfsnotizen nennen M3 x 6 mit 3,8 mm).
3. **Alle 10 Schrauben sind nötig: der Deckel trägt den Stahl.**
4. Die **4 großen Füße** (12 mm Durchmesser, 4,25 mm hoch) in die **Eckmulden** (12,5 mm Durchmesser, 1,5 mm tief) kleben. Sie stehen 2,75 mm vor.
5. Die **5 kleinen Puffer** (8 mm) auf die ebene Unterseite in die **0,2 mm tiefen runden Markierungen** (8,6 mm Durchmesser) kleben: einen an jeder Seite der mittleren Reihe und drei unter dem Stahl. Ihre Höhe soll gleich oder etwas kleiner sein als die der großen Füße; bei Bedarf eine Lage Klebepad weglassen. Sie sind Reserve gegen das Durchbiegen des Stahls.

![Der Sockel von unten mit aufgesetztem Deckel](images/renders/render-bottom-cover-on.png)

## Schritt 15: Abschlussprüfung

![Die fertige StadionUhr im Betrieb: Spielbildschirm mit laufender Uhr bei 0:04, Schutzfolie noch drauf](images/stadionuhr-running-angle.jpg)

*Das fertige Gerät im Betrieb (Schutzfolie noch drauf). Mehr Fotos in der [Baugalerie](README.de.md#fertiges-gerät).*

![Die KFV-Kapsel mit beiden originalen ANNAX-Steckern eingesteckt](images/kfv-box-annax-plugs-connected.jpg)

*Die Verbindung zur Anzeigetafel: beide originalen ANNAX-Stecker (gerändelte Überwurfringe, graue Kabel) in XD und XP.*

* [ ] Alle 10 Deckelschrauben drin, die vier großen Füße und fünf kleinen Puffer dran, kein Kabel eingeklemmt.
* [ ] Das Display schwenkt leicht; die Strebe sitzt in den Kerben bei 40, 45, ... 65 Grad; die Stoppmuttern der Drehachse sind fest.
* [ ] Die 4 Halterschrauben sind **handfest, M3 x 8, ohne Scheibe**; die Deckelschraube ist **M3 x 6 oder x 5**.
* [ ] Die Paare: je eine Hülse, weg von der Antenne des Pi und der Lötseite der Platine (Antennenprüfung unbestätigt); die Multimeterprüfung aus Schritt 4 ist gemacht: **keine Ader liegt auf Pin 1 (+24 V) oder Pin 6 (0 V)**. Diese Prüfung ist Pflicht, bevor die Anzeigetafel angeschlossen wird.
* [ ] Das Gerät steht fest auf dem Tisch (etwa 3,2 kg, davon 2,1 kg Stahl).
* [ ] Den Pi einschalten und [INSTALL.de.md](../INSTALL.de.md) folgen; den [Test am Pi](../TEST-AM-PI.de.md) machen, **bevor** du die Anzeigetafel anschließt.
* [ ] An der Tafel: **zuerst den originalen Regler abstecken**, das XP-Kabel einstecken, die Uhr prüfen, dann das XD-Kabel. Den Pin mit +24 V nicht benutzen.
* [ ] **Letzte Handlung, erst jetzt: die Schutzfolie vom Displayglas abziehen.**

---

## Korrekturen für den ersten v9-Druck

Der erste v9-Satz (Runde 12) druckte mit Fehlern, die der Eigner umgangen hat. Runde 13 behebt sie in den Modellen; wenn du solche Drucke hast, tu Folgendes.

| Problem am ersten v9-Druck | Behelf | Neues Teil |
|---|---|---|
| Der UGREEN-Kasten (Boden, Schienen, Lippen) ist zu; der Adapter geht nicht hinein, eine 2,0 mm Schiene brach beim Ziehen der Stützen ab | **Den UGREEN-Kasten abtrennen** mit Seitenschneider oder Säge bis auf die Rückwand. **Den Adapter ankleben** mit Schaumklebeband innen in der Rückwand an dieselbe Stelle, Klinke zur Mittelöffnung | neue Rückwand (Platte 5) |
| Der lange Kabelschlitz in der Bandwand kam geschlossen heraus (der Slicer hat ihn gestützt) | **Den Schlitz aufsägen** bis zur Kante (bei 48 mm) | neue Rückwand |
| Der Deckel links lässt sich nicht einbauen (die gedruckte Rückwand hat über der Fuge eine 45-Grad-Wand, die überhängt) | **Den Deckel neu drucken** mit `print_plate_v9_lid.3mf`. Die Rückwand lassen, wie sie ist, **die Hakenleiste nicht abschneiden**. Den alten Deckel passend schneiden geht nicht | Deckel |
| Die Schraubenköpfe des Halters sitzen auf der Rippe und ragen in die Strebe | **Den Halter neu drucken** (`print_plate_v9_bracket.3mf`): das ist die Hauptlösung. Alternative am alten Halter: die vier Sitze mit einem **7-mm-Bohrer senken**. Das ist eine Empfehlung aus einer Geometrieanalyse, **im Modell geprüft, nicht an einem Druck** Jeden Sitz durch die 3 mm hohe Rippe senken, bis der Bohrer flach auf der Halterplatte aufliegt, nicht tiefer: nur dann sitzt der Kopf bei d 39,8 mit 1,75 mm Luft zur Strebe. Eine flachere Senkung lässt den Kopf zu hoch. Danach M3 x 8 Linsenkopf verwenden | Halter |
| Die Binderstelle vor der Mittelkerbe mit dem Block bei x 47..55 (im Foto von unten links) hat keinen Durchgangsschlitz in der Rippe dahinter: der Binder lässt sich nicht hinter das Kabel schieben | **Den Schlitz selbst schneiden** in die 0,8 mm dicke Rippenwand (y 44,2 bis 45,0) hinter dem Block: 3,6 mm breit, Mitte x 51,0 (x 49,2 bis 52,8), vom Buchtboden (z 4,7) bis z 13. Oder ein **4-mm-Loch bohren** bei x 51,0, z 9 und die Kanten glattfeilen. Von der Buchtseite aus schneiden und nicht tiefer als die Wand: dahinter liegt die Stahltasche. Der Deckel ist nicht betroffen. **Ohne Werkzeug:** die Binderspitze mit einer Flachzange durch den Spalt hinter dem Kabel schieben (etwa 1,3 mm) oder nur an der anderen Stelle und an den Rippen binden. Aus der Modellgeometrie abgeleitet (derselbe Schlitz wie am anderen Block), **nicht am Druck erprobt** | Fußplatte (`foot_plate.stl`, Platte 1) |
| Die Anzeige steht an den Ecken vor | **M2,5 x 6** Senkkopf statt x 8 | |
| Mit dem tiefer sitzenden Kopf (neuer Halter, oder der alte Halter gesenkt) erreicht M3 x 12 die Schnittstellenplatine. Am alten Halter blieb sie von der Platine frei, stieß aber an die Strebe | **M3 x 8 nehmen** statt M3 x 12 (Linsenkopf, ohne Scheibe) | |

![Die Innenseite der Rückwand des ersten v9-Drucks mit dem UGREEN-Adapter und den verlegten Kabeln](images/back-panel-inside-ugreen-cables-routed.jpg)

*Die Innenseite der Rückwand des ersten v9-Drucks (Foto des Eigners): links der UGREEN-Adapter, am unteren Rand ein schwarzes Kabel mit Stecker, und die zwei verdrillten Paare (rot/weiß, gelb/weiß), die durch die Mittelöffnung hinauslaufen.*

![Die Rückwand des ersten v9-Drucks nach dem Abtrennen des Halters und Entfernen der Stützen](images/back-panel-inside-cleaned.jpg)

*Die Rückwand des ersten v9-Drucks nach dem Entfernen der Stützen und dem Abtrennen des Halters: Hakenleiste, Schraubblock, Lüftung und Halter-Bosse.*
