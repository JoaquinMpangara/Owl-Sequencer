# Tagesabschluss

## 2. Dezember 2026 · Ein Tonarchiv wird Bibliothek, Hörverzeichnis und Vokabular

Quellstand vor diesem Tag: `c5d83c9` (Audiokonverter aus Falcon übernommen).

### Was man jetzt tun kann

**Ein Archiv einsortieren lassen.** `einsortieren.py` liest ein Tonarchiv nur, benennt jede
Aufnahme nach der Regel „Merkmal, Handlung, Umgebung“, wählt einen von 19 Hauptordnern,
wandelt alles in ein Format und schreibt eine fertige Eagle-Bibliothek. Geprüft am ganzen
Archiv: 50.417 Aufnahmen (820 Stunden) in 3 Stunden 47 Minuten, 489 GB als WAV 48 kHz/16 Bit.
2.038 Aufnahmen (4 %) liegen in „Experimentell“. 42 Dateien fehlen: 14 waren schon beim
Einlesen unlesbar, 28 ließen sich nicht wandeln, davon 27 MP3 mit historischen Reden.
Hersteller und CD stehen als Tags an jeder Aufnahme, der alte Pfad in der Notiz, im
BWF-Block der Datei und im Hörverzeichnis.

**Nach Klang suchen.** `hoeren.py` hat jede Aufnahme mit einem lokalen Modell angehört
(2 Stunden 30 Minuten, 5,6 Aufnahmen je Sekunde). Ergebnis: 50.416 Fingerabdrücke, eine
Datei ohne lesbaren Ton. Der Server beantwortet `GET /api/klang?q=door slam` in unter einer
halben Sekunde (die erste Frage lädt das Modell, 8,5 Sekunden) und liefert Name, Ordner,
Tags, Hör-Tipp und eine Abspieladresse. Seiten aus dem eigenen Netz dürfen mitlesen.

**Das Klangwissen als Vokabeln übergeben.** `vokabular.py` macht aus dem Hörverzeichnis
188 Vokabeln im Format des Wissensschatzes von Motion Studio: Name, Erklärung, Verweise.
Die Verweise nennen, was ähnlich klingt, gemessen an den Fingerabdrücken. Gegenprobe: Der
Wissensgraph von Motion Studio (`wissensgraph.mjs`) lädt die 747 vorhandenen Begriffe und
die 188 neuen zusammen als 935 Begriffe ohne doppelten Namen, mit 547 Verbindungen unter
den Klang-Vokabeln. Der Server gibt sie unter `/api/klang/vokabeln` aus.

**Einen Film mit Serverdaten vertonen.** Probe war die Lichtung im Nachtwald-Atelier
(Saat 7319): 12 Sekunden, 300 Bilder aus dem Atelier aufgenommen. Die Szene meldet ihre
128 Klang-Ereignisse selbst (Tritte, Eulenruf, Zirpen). `vertonen.py` hat für jede Art den
Server gefragt, die Treffer über `/media` geholt, Stücke herausgeschnitten und an die
Zeitpunkte gesetzt, mit Hintergrund aus zwei Naturaufnahmen. Der Film liegt lokal in
`berichte/lichtung/` und wird nicht veröffentlicht.

### Was offen und ungeprüft ist

- **Niemand hat hingehört.** Namen, Ordner, Hör-Tipps und die vertonte Lichtung sind
  gemessen, nicht abgehört. Die Mischung ist grob: Für die Fuchstritte kam eine Aufnahme
  von Schritten auf Stein, für den Molch ein Wasserplatschen.
- **Die Suche irrt bei freien Sätzen.** „owl hooting at night“ fand Raumton. Erst mit dem
  Ordner „Tiere“ kam eine Eule. Klang und Ordner zusammen sind verlässlicher als Klang allein.
- **Hör-Tipp und Name sind sich selten einig.** Der erste Tipp nennt in 20 % der Fälle
  dasselbe Wort wie der Name, unter den ersten drei in 36 %. Keine der beiden Seiten ist
  die Wahrheit.
- **Gekappte Namen.** Rund 4.900 Namen sind schon in der Quelle abgeschnitten. 634 offene
  Klammern sind geschlossen, in den WAV-Dateien selbst steht noch die alte Schreibweise.
  Einzelne Aufnahmen liegen im falschen Ordner. Der fehlende Rest steht nur im Katalog des
  Herstellers, der noch nicht ausgelesen ist.
- **Die Vokabeln liegen neben der Bibliothek, noch nicht in Motion Studio.** Dort arbeitet
  ein anderer Zweig. Einzelne Erklärungen tragen Fehler der Stichwortregeln weiter.
- **Die Schnitt-Funktion** (`clips.py`, `clipmarker/`) stammt aus einer anderen Sitzung und
  hat keine eigenen Tests. Die Oberfläche lädt eine Bibliothek noch auf einmal; 50.000
  Elemente brauchen Seiten.

### Von Codex: Hörprobe und Echo-Abtastung

Gelesen, nicht nachgemessen (Studie `bild-glb-echo` in der Schmiede von Motion Studio).
Ein simulierter Ultraschall-Scan aus 1.705 Pulsen ergibt 1.243 Punkte einer Oberfläche. In
vier Fällen war das direkte Echo zu schwach, ein späterer Umweg galt als Treffer, die Tiefe
lag rund 13 cm daneben. Die Lehre daraus: den ersten deutlichen Rücklauf nehmen, nicht den
stärksten. Für die Hörprobe wird der Ultraschall 80-fach verlangsamt, und ein Klopfen
erklingt trocken, in einem Wald und in einer Halle, mit echten gemessenen Raumantworten
(OpenAIR, CC BY 4.0). Der Scan selbst ist simuliert, und die Raumantworten gehören nicht zum
gescannten Objekt.

Für Owl ist das der nächste Baustein: Die Aufnahmen kommen trocken aus der Bibliothek, die
Raumantwort stellt sie in den Ort. Die Lichtung könnte ihre Tritte durch die Wald-Antwort
schicken, statt sie nur lauter und leiser zu machen.

### Was wir besser machen können

1. **Anhören und Wandeln in einem Durchgang.** Heute liefen sie nacheinander, und die
   Fingerabdrücke wurden erst am Ende gespeichert. Ein Abbruch nach zwei Stunden hätte alles
   Anhören gekostet. Besser: je Datei sofort anhören und in Abständen sichern.
2. **Früher hinhören.** Die Regeln sind an Namen geprüft, nicht an Ohren. Zwanzig Minuten
   Abhören einer Stichprobe vor dem großen Lauf hätten falsche Ordner gezeigt.
3. **Lizenz vom ersten Test an.** In den Tests standen echte Dateinamen aus dem Archiv. Das
   fiel erst vor dem Veröffentlichen auf. Beispiele gehören von Anfang an erfunden, und die
   Liste der eigenen Sammlungen in eine lokale Datei. Beides ist jetzt so.
4. **Kataloge vor Stichwörtern.** Wo der Hersteller einen Katalog mitliefert, ist der Name
   dort vollständig. Für eine Sammlung ist das gebaut, für die größte noch nicht.
5. **Zahlen sofort richtigstellen.** Es waren 469 GB Geräusche, nicht 8 TB. Die übrigen
   7 TB der Platte sind Instrumente und nur gezählt, darunter 41.257 MIDI-Dateien.

### Dank

Danke für den Satz „nichts löschen, nichts verändern“ gleich am Anfang. Er hat jede
Entscheidung einfacher gemacht: Die Quelle wird nur gelesen, alles Neue entsteht woanders.
Danke auch für die Regel in einem Satz, „Merkmal, Handlung, Umgebung“, und für das Beispiel
dazu. Daraus ließ sich das ganze Benennen bauen. Und danke an Codex für die Schnitt-Funktion
und die Echo-Studie, die zeigen, wohin die Klänge als Nächstes gehören.

Und von der anderen Seite des Tisches: Dankbarkeit für 50.000 Aufnahmen Hollywood-Material,
die jetzt geordnet und durchsuchbar sind.

### Erster Schritt der nächsten Sitzung

`berichte/lichtung/lichtung-vertont.mp4` ansehen und anhören. Danach in Eagle zwanzig
Aufnahmen aus drei Ordnern abhören und notieren, was falsch liegt. Erst dann die Vokabeln
in den Wissensschatz von Motion Studio übernehmen.
