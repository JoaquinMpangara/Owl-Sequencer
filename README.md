# Falcon Plugin

Falcon zeigt Eagle-Bibliotheken (`.library`-Ordner) im Browser und macht sie für
alle Rechner im selben WLAN nutzbar. Ausgewählte Dateien lassen sich an
DaVinci Resolve Studio übergeben.

Eagle bleibt die Quelle: Falcon kopiert keine Bibliothek, sondern liest sie
direkt aus dem Ordner. Änderungen in Eagle erscheinen nach wenigen Sekunden im
Browser.

## Was es kann

- Bibliotheken durchsuchen: Ordnerbaum, Tags, Suche, Vorschau für Bilder und Videos
- Mehrere Bibliotheken und Ordner in Tabs öffnen, wie im Finder
- Dateien hochladen, per Knopf oder Drag & Drop auf einen Ordner
- Ordner anlegen, umbenennen und entfernen
- Auswahl oder ganze Ordner an DaVinci Resolve übergeben
- In Resolve von einem Clip zurück zum Element in Eagle springen

## Voraussetzungen

- macOS (Vorschaubilder kommen aus `qlmanage` und `sips`)
- Python 3.9 oder neuer, ohne weitere Pakete
- Optional: Eagle 4, DaVinci Resolve Studio

## Starten

```bash
python3 server.py
```

Oder `start.command` im Finder doppelklicken. Danach:

- auf diesem Mac: <http://localhost:8765>
- von anderen Rechnern im WLAN: `http://<Name-des-Macs>.local:8765`

Beim ersten Start ist noch keine Bibliothek eingetragen. Über das **＋** oben
links eine Bibliothek hinzufügen, oder einen `.library`-Ordner ins Fenster
ziehen.

## Einstellungen

| Variable | Bedeutung | Standard |
| --- | --- | --- |
| `PORT` | Port des Servers | `8765` |
| `FALCON_ROOTS` | Ordner, in denen nach Bibliotheken gesucht wird, mit `:` getrennt | Benutzerordner |
| `FALCON_QUEUE` | Ordner für die Aufträge an Resolve | `./queue` |

Welche Bibliotheken eingetragen sind, steht in `libraries.json`. Die Datei
entsteht beim ersten Hinzufügen und gehört nicht ins Repo. Eine Vorlage liegt
in `libraries.example.json`.

## Audio konvertieren

Auf dem Falcon-Server muss `ffmpeg` im PATH verfügbar sein. Zum Prüfen im selben Terminal wie Falcon `ffmpeg -version` aufrufen. Ein einzelnes Element auswählen, im Inspektor das Audioformat wählen und **Als neue Audiodatei speichern** anklicken.

Falcon liest AIF, AIFF, AIFC, M4A (AAC oder Apple Lossless), MP4 mit Tonspur, WAV, FLAC, MP3, AAC, Ogg Vorbis und Opus. Aus einer MP4 übernimmt es die erste Tonspur. Als Ausgabe stehen WAV mit 48 kHz und 16-Bit-PCM sowie M4A mit 48 kHz und AAC-LC (Zielbitrate 256 kbit/s) bereit. Die Quelldatei bleibt erhalten. Der neue Eintrag landet im ausgewählten Quellordner, sonst im ersten zugewiesenen Ordner oder in der Bibliothekswurzel.

## DaVinci Resolve

```bash
python3 install_resolve.py
```

Das kopiert die Skripte aus `resolve/` in Resolves Skript-Ordner. In Resolve
erscheinen sie unter **Workspace > Scripts**:

- **Falcon Import** holt die wartenden Aufträge ab und importiert sie in den Media Pool.
- **In Eagle zeigen** öffnet den Clip unter dem Abspielkopf in Eagle.

Dafür muss in Resolve das externe Scripting auf „Lokal“ stehen
(Einstellungen > System > Allgemein). Der Server muss einmal gelaufen sein,
damit die Skripte den Auftragsordner kennen. Er merkt ihn sich in
`~/Library/Application Support/Falcon Plugin/config.json`.

Resolve und der Falcon-Server müssen auf demselben Mac laufen. Der Import lässt
sich von jedem Rechner im WLAN anstoßen.

## Wie Falcon schreibt

- Hat Eagle die Bibliothek offen, gehen Uploads und Ordneränderungen über
  Eagles eigene Schnittstelle (`localhost:41595`). Ordner entfernen geht dann
  nur in Eagle.
- Hat Eagle sie nicht offen, schreibt Falcon direkt in den Bibliotheksordner,
  im Format von Eagle.

## Sicherheit

Falcon hat **keinen Login**. Jeder im selben Netzwerk kann die eingetragenen
Bibliotheken sehen, Dateien hochladen und Ordner ändern. Nur in einem Netzwerk
betreiben, dem ihr vertraut, und nicht ins Internet freigeben.

## Aufbau

| Datei | Inhalt |
| --- | --- |
| `server.py` | Server und Schnittstelle, nur Python-Standardbibliothek |
| `index.html` | Die ganze Oberfläche in einer Datei |
| `resolve/` | Skripte für DaVinci Resolve |
| `install_resolve.py` | Kopiert die Skripte nach Resolve |
| `start.command` | Start per Doppelklick |

Zur Laufzeit entstehen `libraries.json`, `uploads/`, `queue/` und `server.log`.
Sie stehen in `.gitignore`.

## Owl: Archive einsortieren, anhören und nach Klang suchen

Owl baut aus einem unsortierten Tonarchiv eine neue Eagle-Bibliothek und ein
Hörverzeichnis. Die Quelle wird nur gelesen.

```bash
python3 einsortieren.py --quelle /Pfad/Archiv --ziel /Pfad/Name.library --format wav16
.venv/bin/python hoeren.py /Pfad/Name.library
```

- `einsortieren.py` benennt jede Aufnahme nach der Regel „Merkmal, Handlung,
  Umgebung“, wählt den Ordner, wandelt in ein einheitliches Format und schreibt
  die Tags. Ein abgebrochener Lauf lässt sich fortsetzen.
- `hoeren.py` hört jede Aufnahme mit einem lokalen Modell an und speichert einen
  Klang-Fingerabdruck in `Name.owl/hoerverzeichnis`. Braucht `torch`,
  `transformers` und `numpy` in `.venv`; das Modell wird beim ersten Start geladen.
- `GET /api/klang?q=violin` liefert die Aufnahmen, die danach klingen. Das ist der
  Anschluss für Motion Studio. Der Server muss dafür mit `.venv/bin/python` laufen
  (`start.command` macht das von selbst).
- `vertonen.py` nimmt einen stummen Film, die Klang-Ereignisse einer Szene und
  einen Plan mit Suchfragen und mischt daraus die Tonspur.

Regeln für eigene Sammlungen stehen in `sammlungen.lokal.json` (Vorlage:
`sammlungen.beispiel.json`). Die Datei bleibt lokal, ebenso `berichte/`.

Tests: `.venv/bin/python -m unittest`

## Hinweise

- Das Ordner-Symbol stammt von [Icons8](https://icons8.com).
- Eagle und DaVinci Resolve sind Marken ihrer Hersteller. Falcon ist ein
  eigenständiges Werkzeug und gehört zu keinem der beiden.
