[English](README.md) | Deutsch

# Baugalerie

Fotos vom Bau der ersten StadionUhr: die originale ANNAX-Hardware, die sie ersetzt, die Elektronik, der 3D-Druck, der
Stahlballast, die Gewindeeinsätze, der Buchsenkasten und die Kabelführung. Es sind echte Fotos der ersten Drucke und
Teile. Das fertige Gerät steht ganz oben. Der [Zusammenbau](ASSEMBLY.de.md) zeigt sie neben den Renderings.

Die Schritt-für-Schritt-Bauanleitung steht hier: [Stückliste und Kosten](BOM.de.md), [Drucken](PRINTING.de.md) (mit einem Rendering jeder
Platte auf dem Bett) und [Zusammenbau](ASSEMBLY.de.md). Die kürzere Teileliste und die Verdrahtung stehen in [HARDWARE.md](../HARDWARE.md) (Englisch); die
Entwurfsnotizen des Gehäuses (Deutsch) in [hardware/enclosure/README.md](../../hardware/enclosure/README.md). Das Gerät als
Render ist auf der [Projektseite](../../README.de.md) zu sehen.

> StadionUhr ist ein unabhängiges Community-Projekt, nicht verbunden mit, unterstützt oder empfohlen von ANNAX oder Telenorma.

Inhalt: [Fertiges Gerät](#fertiges-gerät), [Originale ANNAX-Hardware](#originale-annax-hardware), [Elektronik](#elektronik), [3D-Druck](#3d-druck),
[Stahlballast](#stahlballast), [Gewindeeinsätze](#gewindeeinsätze), [KFV-Buchsenkasten](#kfv-buchsenkasten),
[Kabelführung](#kabelführung), [Hardware-Sets](#hardware-sets).

## Fertiges Gerät

Die fertige StadionUhr im Betrieb, mit dem Spielbildschirm des Bedienfelds. Die Schutzfolie ist noch auf dem Glas (die grüne Lasche am rechten Rand).

![Die fertige StadionUhr von vorn: Spielbildschirm mit HEIM 0, GAST 1, einer Strafe von 2:00 und dem START-Knopf (Schutzfolie noch drauf)](images/stadionuhr-running-front.jpg)

*Die fertige StadionUhr im Betrieb, von vorn gesehen (Schutzfolie noch drauf).*

![Die fertige StadionUhr schräg mit Fußplatte und Stütze: die Uhr läuft bei 0:04, die Strafe bei 1:56, PAUSE-Knopf (Schutzfolie noch drauf)](images/stadionuhr-running-angle.jpg)

*Die fertige StadionUhr im Betrieb, schräg mit Fuß und Stütze: die Uhr läuft bei 0:04 (Schutzfolie noch drauf).*

## Originale ANNAX-Hardware

Was die StadionUhr ersetzt: das Bediengerät ANNAX 280XP für die Spielzeit, das Strafzeit-Bediengerät 280XD und der Stecker
des Kabels zur Anzeigetafel. Alle Einzelheiten, Tastenpläne, Steckerbelegungen und Schaltpläne stehen in der
[ANNAX-Referenz](../annax/README.de.md).

![ANNAX-Bediengerät 280XP für die Spielzeit im Tragekoffer, mit dem Tastenplan im Deckel](../annax/images/annax-280xp-game-clock-control-panel-with-key-chart.jpg)

*ANNAX-Bediengerät 280XP für die Spielzeit mit dem Tastenplan im Deckel ([Details](../annax/control-panel-280xp.de.md)).*

![ANNAX-Bediengerät 280XD für die Strafzeit mit roten 7-Segment-Strafzeitanzeigen](../annax/images/annax-280xd-strafzeit-penalty-time-control-panel.jpg)

*ANNAX-Bediengerät 280XD für die Strafzeit ([Details](../annax/penalty-panel-280xd.de.md)).*

![ANNAX-Kabelstecker mit gerändeltem Überwurfring, Seitenansicht](../annax/images/annax-cable-plug-side-knurled-coupling-ring.jpg)

*Der originale ANNAX-Kabelstecker mit dem gerändelten Überwurfring. Die StadionUhr nimmt diese Stecker in ihren beiden Lumberg-KFV-Buchsen auf ([Anschlüsse](../annax/connections.de.md)).*

## Elektronik

Die Interface-Platine hat Christian Fischbach ([fishbach](https://github.com/fishbach)) entworfen und gebaut. Es ist eine
Zwei-Transistor-Stufe auf Lochraster. Schaltung, Teile und Aufbau stehen in der
[Anleitung zur Interface-Platine](../interface-board.de.md).

![Christians Interface-Platine, Bestückungsseite: zwei BC337-16-Transistoren, Widerstände, eine Buchsenleiste 2 x 5 und eine 3-polige Leiste auf Lochraster](images/christian-interface-board-component-side-a.jpg)

*Christians Interface-Platine, Bestückungsseite: zwei Transistoren, mehrere Widerstände, die Buchsenleiste 2 x 5, die auf die Pi-GPIO-Pins 1 bis 10 gesteckt wird, und die 3-polige Leiste.*

![Christians Interface-Platine von der anderen Seite, links die Buchsenleiste 2 x 5, die Ausgangspins zeigen nach unten](images/christian-interface-board-component-side-b.jpg)

*Dieselbe Platine gedreht, oben zwei 2-polige Stiftleisten. Die 3-polige Leiste nimmt das rot/schwarze Display-Stromkabel auf; die beiden 2-poligen Leisten nehmen die zwei Buchsenkabel (die näher an der Buchsenleiste 2 x 5 ist XP, die andere XD). Bei den 2-poligen Leisten ist der Pin näher an der Buchsenleiste 2 x 5 DN (Kollektor), der andere DP (5 V über 100 Ohm); bei der 3-poligen Leiste sind die ersten zwei Pins von der Buchsenleiste aus +5V und der dritte GND.*

![Christians Interface-Platine, Lötseite: Punkt-zu-Punkt-Verdrahtung mit isolierten Brücken](images/christian-interface-board-solder-side.jpg)

*Lötseite: Punkt-zu-Punkt-Verdrahtung mit isolierten Brücken.*

![Die Rückseite des Waveshare-Displays 10,1 Zoll mit montiertem Raspberry Pi 4 und der Interface-Platine](images/display-back-pi4-with-interface-board.jpg)

*Der Pi am Display: die Rückseite des Waveshare-DSI-Displays 10,1 Zoll mit aufgeschraubtem Pi 4 samt Kühlkörpern, dem DSI-Flachbandkabel zum Display und der Interface-Platine auf dem GPIO-Header, in die das rot/schwarze Display-Stromkabel gesteckt ist.*

![Zwei fertige Platinenkabel: ein rot/weißes und ein gelb/weißes verdrilltes Paar, jedes mit einer KFV-Buchse an einem Ende und einem Dupont-Stecker am anderen](images/kfv-socket-cables-xd-red-xp-yellow.jpg)

*Die Buchsenkabel: je ein verdrilltes Paar mit einer Lumberg-KFV-Buchse an einem Ende und einem 2-poligen Dupont-Stecker (zur Interface-Platine) am anderen, mit einem Schrumpfschlauch nahe am Stecker. Rot/weiß ist XD (Strafzeit), gelb/weiß ist XP (Spielzeit).*

![Die Lötseite der beiden Lumberg-KFV-Buchsen mit den verdrillten Paaren an je zwei benachbarten Pins](images/kfv-sockets-solder-side-wiring.jpg)

*Lötseite der beiden KFV-Buchsen: Jedes Paar ist an zwei benachbarte äußere Pins gelötet, beide Buchsen gleich verdrahtet.*

## 3D-Druck

Die Teile sind in PLA auf einem Bambu Lab A1 gedruckt. Einstellungen und Plattenaufteilungen stehen in den
[Gehäusenotizen](../../hardware/enclosure/README.md).

### Am Drucker

![Das Rückwandteil beim Druck auf einem Bambu Lab A1, erste Lagen, das Druckerdisplay zeigt 2 Prozent](images/printing-back-panel-first-layers-bambu-a1.jpg)

*Die Rückwand (Platte 5) beim Druck auf einem Bambu Lab A1 mit AMS lite, erste Lagen: noch etwa 7 h 38 min, Düse 220 °C, Bett 65 °C.*

![Die Rückwand mitten im Druck: die Außenwand steht, innen wächst ein Feld aus Baumstützen](images/printing-back-panel-tree-supports-midway.jpg)

*Die Rückwand mitten im Druck: Die Außenwand steht schon, innen wächst ein Feld aus Baumstützen unter den inneren Details.*

![Nahaufnahme der Rückwand mitten im Druck mit einem dichten Feld aus Baumstützenspitzen auf der strukturierten Platte](images/printing-back-panel-support-field-closeup.jpg)

*Nahaufnahme des Stützenfelds: Ein dichtes Feld aus Baumstützenspitzen füllt das Innere, dazwischen sieht man die strukturierte Platte. So viel Stützmaterial braucht die Rückwand.*

![Die Rückwand bei 90 Prozent, die Innenseite zeigt beide Wabenfelder der Lüftung](images/printing-back-panel-90-percent.jpg)

*Die Rückwand bei 90 % (Schicht 118 von 126, noch 42 min): die Innenseite mit beiden Lüftungs-Wabenfeldern.*

### Fertige Drucke

![Die Rückwand auf dem Display: der Pi scheint durch die Lüftung, der UGREEN-Adapter liegt in der Mittelöffnung, die ANNAX-Paare und das USB-Kabel treten aus](images/back-panel-fitted-on-display-ugreen-cables.jpg)

*Die Rückwand auf dem Display (erster v9-Druck, Behelf des Eigners nach dem Abtrennen des UGREEN-Halters; der neue Halter ist zur Anzeige hin offen).*

![Die Rückwand von innen nach dem Entfernen der Stützen und dem Abtrennen des Halters](images/back-panel-inside-cleaned.jpg)

*Die Rückwand von innen nach dem Entfernen der Stützen und dem Abtrennen des Halters: Hakenleiste, Schraubblock, Lüftung und Halter-Bosse.*

![Der gedruckte Glasring (Displayrahmen), leer auf dem Tisch](images/printed-glass-ring.jpg)

*Der Glasring (Displayrahmen).*

![Die gedruckte Fußplatte von der Hohlraumseite: drei lange Stahltaschen, eine kleine Tasche, die Lochreihe in der Mittelrippe, die Scharniere und die offene Frontkerbe](images/printed-foot-plate-cavity-side.jpg)

*Die Fußplatte von der Hohlraumseite: drei lange Stahltaschen, eine kleine Tasche, die Lochreihe in der Mittelrippe (Einsätze für die Deckelschrauben; zwei davon sind Senkungen für die Schienenschraubenköpfe, denn die Schienen werden von unten verschraubt), vorn die Scharniere und die offene Frontkerbe.*

![Die gedruckte Fußplatte von der Oberseite mit strukturierter Fläche, zwei Streifen und den Scharnieren](images/printed-foot-plate-top-side.jpg)

*Die Fußplatte von der anderen Seite: die strukturierte PEI-Fläche, oben die Scharniere und die offene Kerbe.*

![Der gedruckte KFV-Kasten von außen mit zwei runden Löchern für die ANNAX-Steckerbuchsen](images/printed-kfv-box-outside.jpg)

*Der KFV-Kasten von außen: zwei runde Löcher für die Steckerbuchsen, strukturierte Fläche.*

![Der gedruckte KFV-Kasten von innen mit Schraubdomen und den zwei runden Löchern](images/printed-kfv-box-inside.jpg)

*Der KFV-Kasten von innen: Schraubdome und die Steckerlöcher.*

![Die gedruckten Strebenteile: zwei Schienen mit Raststufen, die Strebenplatte und ein Strebenhalter](images/printed-strut-parts.jpg)

*Die Strebenteile: zwei Schienen mit Raststufen, die Strebenplatte mit ihren Laschen und ein Strebenhalter.*

## Stahlballast

Die Fußplatte ist mit vier Flachstählen (S235) beschwert, damit das Gerät fest auf dem Tisch steht. Maße und Gewichte der
Stäbe stehen in [HARDWARE.md](../HARDWARE.md#housing-hardware).

![Vier Stahlstäbe, entgratet und mit Zinkspray behandelt: drei lange und ein kurzer](images/steel-ballast-bars-zinc-sprayed.jpg)

*Die vier Stahlstäbe, entgratet und mit Zinkspray behandelt: drei lange (40 x 12 x 175 mm) und ein kurzer (25 x 12 x 72 mm).*

![Die Fußplatte von der Hohlraumseite mit allen vier verzinkten Stahlstäben in ihren Taschen](images/foot-plate-steel-bars-installed.jpg)

*Alle vier Stäbe in ihren Taschen in der Fußplatte, bevor der Deckel draufkommt: drei nebeneinander, der kurze in der kleinen Tasche oben links.*

## Gewindeeinsätze

Die Gewinde in den Druckteilen sind Messing-Gewindeeinsätze, die mit dem Lötkolben eingeschmolzen werden.

![Die Fußplatte mit bündig gesetzten Messingeinsätzen, die Schienen mit ihren Einsätzen und der KFV-Kasten mit beiden verdrahteten Buchsen](images/foot-plate-kfv-box-rails-heat-set-inserts.jpg)

*Fußplatte, Schienen und KFV-Kasten mit gesetzten Messingeinsätzen, jeweils bündig mit der Fläche. Die zwei leeren Löcher in der Mittelrippe sind die größeren Auflagen für die Schienenschraubenköpfe (Durchmesser 6,2 mm), keine Einsatzlöcher.*

## KFV-Buchsenkasten

Die beiden Lumberg-KFV-Buchsen für die ANNAX-Stecker sitzen in einem kleinen gedruckten Kasten hinten an der Fußplatte. XD
ist die Strafzeit-Leitung, XP die Spielzeit-Leitung ([Anschlüsse](../annax/connections.de.md)).

![Innenseite des KFV-Kastens mit beiden Lumberg-Buchsen, links das rot/weiße Paar, rechts das gelb/weiße](images/kfv-box-inside-sockets-wired.jpg)

*Der KFV-Kasten von innen mit beiden montierten Buchsen (Überwurfmutter, Lötbecher): das rot/weiße Paar (XD) und das gelb/weiße Paar (XP), je an zwei benachbarte Pins gelötet, dazu die Schraubdome des Kastens.*

![Vorderseite des KFV-Kastens mit zwei Buchsen mit silbernen Ringen und den geprägten Beschriftungen XD und XP](images/kfv-box-front-xd-xp-labels.jpg)

*Der KFV-Kasten von außen: zwei Buchsen mit silbernen Ringen und die geprägten Beschriftungen XD (links) und XP (rechts) auf der strukturierten Fläche. Die Führungsnase jeder 6-poligen Buchse ist zu sehen.*

![Der KFV-Kasten mit beiden originalen ANNAX-Steckern, graue Kabel nach unten](images/kfv-box-annax-plugs-connected.jpg)

*Beide originalen ANNAX-Stecker (gerändelte Überwurfringe, graue Kabel) im Kasten eingesteckt: So wird die Anzeigetafel angeschlossen.*

## Kabelführung

![Die Fußplatte von unten mit allen Kabeln in ihren Bahnen: Netzwerk, USB-C-Strom, Audio und beide ANNAX-Paare](images/cable-routing-foot-plate-all-cables.jpg)

*Die echte Kabelführung in der gedruckten Fußplatte, von unten gesehen. Das Netzwerkkabel läuft in der linken Seitenbahn. Das USB-C-Stromkabel, das Audiokabel und beide ANNAX-Paare (rot/weiß XD, gelb/weiß XP) laufen in der rechten Seitenbahn bis zu den KFV-Buchsen hinten. Alles tritt durch die mittlere Frontkerbe ein und aus. Alle Kabel passen mit aufgesetztem Deckel. Die Führung ist frei: Ohne Netzwerkkabel kann das Audiokabel nach links, und das Stromkabel kann nach links, damit es von den ANNAX-Paaren wegbleibt.*

## Hardware-Sets

Sortimentskästen mit Schrauben und Einsätzen sind deutlich günstiger als Einzelteile. Das sind die drei Kästen des ersten Aufbaus.

![Drei Sortimentskästen: oben Senk- und Linsenkopfschrauben, in der Mitte Messing-Gewindeeinsätze, unten Flachkopf- und Zylinderkopfschrauben mit Muttern und Sechskantschlüsseln](images/hardware-kits-screws-inserts.jpg)

*Oben: Senk- und Linsenkopfschrauben M2, M2,5 und M3. Mitte: ein Sortiment Messing-Gewindeeinsätze (M2 bis M5). Unten: Flachrund- und Zylinderkopfschrauben M3, M4 und M5 mit Muttern und Sechskantschlüsseln. Welche Größen das Gehäuse braucht, steht in [HARDWARE.md](../HARDWARE.md#housing-hardware).*
