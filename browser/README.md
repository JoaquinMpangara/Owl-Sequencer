# Owl im Browser
AIF/AIFF/AIFC, WAV, FLAC, MP3, AAC, M4A, Ogg, Opus oder MP4 auswählen. Bei MP4 verarbeitet Owl die erste Tonspur. Als Ausgabe stehen PCM-WAV (48 kHz, 16 Bit, bei großen Dateien RF64) und M4A (AAC-LC, 48 kHz, Zielbitrate 256 kbit/s) bereit.
 
Mehrere Dateien ziehen oder auswählen. Für unbeaufsichtigte Stapel Owl in einem eigenen aktuellen Chrome- oder Edge-Fenster öffnen und einen Zielordner wählen. Dateien werden nacheinander in Blöcken gelesen. Der Browser legt jeweils eine Arbeitsdatei in seinem privaten Dateispeicher (OPFS) an, kopiert sie als Stream in den Zielordner und gibt den Arbeitsbereich wieder frei. Ausreichend Platz für die größte Arbeitsdatei und für alle fertigen Ausgaben einplanen. Kollisionen im Ziel bekommen eine fortlaufende Nummer. Lesefehler einer Datei halten den Stapel nicht auf. Ohne Ordnerfreigabe nach jedem Download dessen Abschluss bestätigen. Während der Verarbeitung den Tab geöffnet lassen.
 
## Reproduzieren
Im Owl-Checkout unter Linux mit Git, Bash, gzip und GNU coreutils: `bash browser/build.sh`, anschließend `python3 -m http.server --directory browser/dist 8000`. Unter localhost oder HTTPS öffnen. Der Build lädt den Git-Stand der versionierten Codec-Artefakte, prüft den SHA-256 der WebAssembly-Datei und liefert alle Laufzeitdateien von derselben Website aus. Die Arbeitskopie braucht keine Bibliothek, keinen Falcon-Dienst und kein FFmpeg im PATH.
 
Der Browser-Test erzeugt eine dünn belegte RF64-Quelldatei mit 4.299.161.600 PCM-Bytes und prüft nach vollständigem Schreiben den RF64-Header, die Datenlänge, den letzten Sampleframe und das Aufräumen. Im selben Stapel werden eine MP4 ohne Ton und eine gültige AIF verarbeitet.
