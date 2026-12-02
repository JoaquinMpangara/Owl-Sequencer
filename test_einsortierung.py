"""Wo landet eine konvertierte Audiodatei?

Die Regel aus server.convert_audio:
  1. im Ordner, der in der Seitenleiste gewählt ist, wenn die Quelle genau dort liegt,
  2. sonst im ersten Ordner der Quelle, den es noch gibt,
  3. sonst in der Bibliothek ohne Ordner.

Starten:  python3 -m unittest -v test_einsortierung
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server

# Ordnerbaum der Testbibliothek:  A > A1,  B
TREE = [{"id": "A", "name": "A", "children": [{"id": "A1", "name": "A1", "children": []}]},
        {"id": "B", "name": "B", "children": []}]


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg erforderlich")
class EinsortierungTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lib = server.Library(self.root / "Test.library")
        (self.lib.path / "images").mkdir(parents=True)
        (self.lib.path / "metadata.json").write_text(json.dumps({"folders": TREE}))
        for mock in (patch.object(server, "UPLOAD_DIR", self.root / "uploads"),
                     patch.object(server.REG, "pick", return_value=self.lib),
                     patch.object(server, "eagle_open_library", return_value=None)):
            mock.start()
            self.addCleanup(mock.stop)

    def source(self, name, folders):
        """Legt eine kurze Tonaufnahme an, die in genau diesen Ordnern liegt."""
        path = self.root / name
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
                        "-i", "sine=frequency=440:duration=0.2", str(path)], check=True)
        _, item_id = server.add_file(self.lib, path, name, folders[0] if folders else None)
        meta_path = Path(self.lib.get()["items"][item_id]["_main"]).parent / "metadata.json"
        meta = json.loads(meta_path.read_text())
        meta["folders"] = folders
        meta_path.write_text(json.dumps(meta))
        self.lib.get(force=True)
        return item_id

    def convert(self, item_id, chosen=None, fmt="wav"):
        """Konvertiert und gibt das neue Element zurück. `chosen` ist der Ordner aus der Seitenleiste."""
        result = server.convert_audio({"id": item_id, "lib": server.lib_key(self.lib.path),
                                       "format": fmt, "folder": chosen})
        return self.lib.get(force=True)["items"][result["id"]]

    # --- Regel 1: der gewählte Ordner, wenn die Quelle dort liegt

    def test_chosen_folder_wins_when_source_is_in_it(self):
        item = self.source("take.wav", ["A1", "B"])
        self.assertEqual(self.convert(item, chosen="B")["folders"], ["B"])

    def test_result_is_in_one_folder_only(self):
        item = self.source("take.wav", ["A1", "B"])
        self.assertEqual(len(self.convert(item, chosen="A1")["folders"]), 1)

    # --- Regel 2: sonst der erste Ordner der Quelle, den es noch gibt

    def test_first_source_folder_when_nothing_is_chosen(self):
        item = self.source("take.wav", ["A1", "B"])
        self.assertEqual(self.convert(item)["folders"], ["A1"])

    def test_chosen_parent_folder_keeps_the_subfolder(self):
        # In der Oberfläche zeigt Ordner A auch den Inhalt von A1. Das Ergebnis
        # bleibt neben der Quelle in A1 und rutscht nicht nach A hoch.
        item = self.source("take.wav", ["A1"])
        self.assertEqual(self.convert(item, chosen="A")["folders"], ["A1"])

    def test_chosen_unrelated_folder_is_ignored(self):
        item = self.source("take.wav", ["A1"])
        self.assertEqual(self.convert(item, chosen="B")["folders"], ["A1"])

    def test_deleted_source_folder_is_skipped(self):
        item = self.source("take.wav", ["GELOESCHT", "B"])
        self.assertEqual(self.convert(item)["folders"], ["B"])

    def test_unknown_chosen_folder_is_ignored(self):
        item = self.source("take.wav", ["B"])
        self.assertEqual(self.convert(item, chosen="GIBT-ES-NICHT")["folders"], ["B"])

    # --- Regel 3: sonst ohne Ordner

    def test_source_without_folder_stays_without_folder(self):
        item = self.source("take.wav", [])
        self.assertEqual(self.convert(item)["folders"], [])

    def test_only_deleted_folders_means_no_folder(self):
        item = self.source("take.wav", ["GELOESCHT"])
        self.assertEqual(self.convert(item)["folders"], [])

    # --- Name und Quelle

    def test_name_says_what_the_file_is(self):
        item = self.source("take.wav", ["B"])
        self.assertEqual(self.convert(item, fmt="wav")["name"], "take - 48kHz 16bit")
        self.assertEqual(self.convert(item, fmt="m4a")["name"], "take - 48kHz AAC")

    def test_source_keeps_its_folders(self):
        item = self.source("take.wav", ["A1", "B"])
        self.convert(item, chosen="B")
        self.assertEqual(self.lib.get()["items"][item]["folders"], ["A1", "B"])

    # --- Weg über Eagle: hat Eagle die Bibliothek offen, sortiert Eagle ein

    def test_eagle_gets_the_same_folder(self):
        item = self.source("take.wav", ["A1", "B"])
        sent = []

        class Answer:
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def read(self): return json.dumps({"status": "success", "data": "NEU"}).encode()

        def fake_urlopen(request, timeout=None):
            sent.append(json.loads(request.data))
            return Answer()

        with patch.object(server, "eagle_open_library", return_value=str(self.lib.path)), \
             patch.object(server.urllib.request, "urlopen", fake_urlopen):
            result = server.convert_audio({"id": item, "lib": server.lib_key(self.lib.path),
                                           "format": "wav", "folder": "B"})
        self.assertEqual(result["via"], "eagle")
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["folderId"], "B")
        self.assertEqual(sent[0]["name"], "take - 48kHz 16bit")


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg erforderlich")
class NochNichtEntschiedenTest(EinsortierungTest):
    """Hält fest, was heute passiert. Ob das so bleiben soll, ist offen.

    Wer eines dieser Verhalten ändert, ändert den Test mit. Bis dahin fällt
    eine unbeabsichtigte Änderung hier auf.
    """

    def test_chosen_folder_is_ignored_for_a_source_without_folder(self):
        # Offen: Soll das Ergebnis in den gewählten Ordner, wenn die Quelle in keinem liegt?
        item = self.source("take.wav", [])
        self.assertEqual(self.convert(item, chosen="A")["folders"], [])

    def test_converting_twice_makes_two_entries_with_the_same_name(self):
        # Offen: Soll die zweite Konvertierung abgelehnt, ersetzt oder nummeriert werden?
        item = self.source("take.wav", ["B"])
        first, second = self.convert(item), self.convert(item)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["name"], second["name"])

    def test_converting_a_converted_file_repeats_the_suffix(self):
        # Offen: Soll das Anhängsel nur einmal im Namen stehen?
        item = self.source("take.wav", ["B"])
        once = self.convert(item)
        twice = self.convert(once["id"])
        self.assertEqual(twice["name"], "take - 48kHz 16bit - 48kHz 16bit")


# Die geerbten Tests laufen schon in EinsortierungTest; hier nur die offenen Fälle.
for _name in [n for n in dir(EinsortierungTest) if n.startswith("test_")]:
    setattr(NochNichtEntschiedenTest, _name, None)


if __name__ == "__main__":
    unittest.main()
