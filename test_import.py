"""Tests für den lokalen Import (einsortieren.py). Brauchen FFmpeg.

Starten:  python3 -m unittest -v test_import
"""
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import einsortieren
import server
import sortierung


def setUpModule():
    sortierung.setze_sammlungen([])  # ohne die lokalen Sammlungsregeln dieses Rechners


def tearDownModule():
    sortierung.setze_sammlungen(sortierung.SAMMLUNGEN, sortierung.ATMO_SAMMLUNGEN)


def fingerabdruck(ordner):
    """Namen, Größen, Änderungszeiten und Inhalte aller Dateien eines Ordners."""
    bild = {}
    for pfad in sorted(Path(ordner).rglob("*")):
        st = pfad.stat()
        inhalt = hashlib.sha256(pfad.read_bytes()).hexdigest() if pfad.is_file() else ""
        bild[str(pfad.relative_to(ordner))] = (st.st_size if pfad.is_file() else 0, st.st_mtime_ns, inhalt)
    return bild


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg und ffprobe erforderlich")
class ImportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.quelle = self.root / "Archiv"
        self.ziel = self.root / "Ziel" / "Probe.library"
        self.owl = self.ziel.with_suffix(".owl")
        self.ton("Hersteller A/CD 01 Cars/01 Car Drive By.aif", "pcm_s16be", 44100, titel="01 Car Drive By")
        self.ton("Hersteller A/CD 01 Cars/02 Car Door Close.aif", "pcm_s16be", 44100)
        self.ton("Hersteller A/CD 02 Birds/01 Blackbird Singing.aif", "pcm_s24be", 48000, kanaele=1)
        self.ton("Hersteller B/Vol 3/Track 14.m4a", "aac", 44100)
        self.ton("Hersteller B/Vol 3/Traffic, City Heavy.flac", "flac", 44100)
        (self.quelle / "Hersteller B/Vol 3/08 Kaputt.wav").write_text("das ist kein Ton")
        (self.quelle / "Hersteller B/Vol 3/Katalog.pdf").write_text("kein Audio")

    def ton(self, rel, codec, rate, kanaele=2, titel=""):
        pfad = self.quelle / rel
        pfad.parent.mkdir(parents=True, exist_ok=True)
        meta = ["-metadata", f"title={titel}"] if titel else []
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={rate}:duration=0.3",
                        "-ac", str(kanaele), "-c:a", codec, *meta, str(pfad)], check=True)

    def lauf(self, *mehr):
        einsortieren.main(["--quelle", str(self.quelle), "--ziel", str(self.ziel), "--arbeiter", "2", *mehr])

    def elemente(self):
        bibliothek = server.Library(self.ziel)
        daten = bibliothek.get(force=True)
        return daten, {e["name"]: e for e in daten["items"].values()}

    def test_ganzer_lauf(self):
        vorher = fingerabdruck(self.quelle)
        self.lauf()
        self.assertEqual(fingerabdruck(self.quelle), vorher, "In der Quelle hat sich etwas geändert")

        daten, nach_name = self.elemente()
        ordner = {o["id"]: o["path"] for o in daten["folders"].values()}
        wo = {name: ordner[e["folders"][0]] for name, e in nach_name.items()}
        self.assertEqual(wo, {
            "1. Car, Closing (Door)": "Fahrzeuge/Autos",
            "2. Car, Passing By": "Fahrzeuge/Autos",
            "1. Bird, Singing (Blackbird)": "Tiere/Vögel",
            "1. Traffic, City (Heavy)": "Urban/Straße & Verkehr",
            "1. Vol 3 – Track 14": "Experimentell",
        })

        auto = nach_name["2. Car, Passing By"]
        self.assertEqual(auto["tags"], ["Car", "Passing By", "Hersteller A", "CD 01 Cars", "Stereo"])
        self.assertIn("Quelle: Hersteller A/CD 01 Cars/01 Car Drive By.aif", auto["annotation"])
        self.assertIn("Mono", nach_name["1. Bird, Singing (Blackbird)"]["tags"])

        for e in nach_name.values():  # einheitliches Format, Name steht auch in der Datei
            kopf = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                                                       "-of", "json", e["_main"]]))
            spur = kopf["streams"][0]
            self.assertEqual((spur["codec_name"], spur["sample_rate"]), ("pcm_s16le", "48000"))
            self.assertEqual(kopf["format"]["tags"]["title"], e["name"])
            # BWF: Beschreibung und Urheber stehen im bext-Block der Datei
            # (ffprobe zeigt die BWF-Felder Description und Originator als comment und encoded_by)
            self.assertTrue(kopf["format"]["tags"]["comment"].startswith(e["name"] + " | "))
            self.assertEqual(kopf["format"]["tags"]["encoded_by"], "Owl Sequencer")
        with open(nach_name["2. Car, Passing By"]["_main"], "rb") as f:
            self.assertIn(b"bext", f.read(4096))
        self.assertEqual(nach_name["1. Bird, Singing (Blackbird)"]["_main"].endswith(".wav"), True)

        # Hörverzeichnis: eine Zeile je Element, mit Pfad relativ zur Bibliothek
        zeilen = [json.loads(z) for z in (self.owl / "hoerverzeichnis/eintraege.jsonl").read_text().splitlines()]
        self.assertEqual({z["id"] for z in zeilen}, set(daten["items"]))
        for z in zeilen:
            self.assertTrue((self.ziel / z["datei"]).is_file())
        meta = json.loads((self.owl / "hoerverzeichnis/meta.json").read_text())
        self.assertEqual((meta["eintraege"], meta["vektoren"]), (5, None))

        # die kaputte Datei hält nichts auf und landet nicht in der Bibliothek
        self.assertNotIn("Kaputt", " ".join(nach_name))
        self.assertFalse((self.owl / "arbeit").exists())

    def test_zweiter_lauf_legt_nichts_doppelt_an(self):
        self.lauf()
        self.lauf()
        self.assertEqual(len(self.elemente()[0]["items"]), 5)

    def test_abgebrochener_lauf_wird_fortgesetzt(self):
        self.lauf()
        zeilen = (self.owl / "fertig.jsonl").read_text().splitlines()
        weg = json.loads(zeilen[-1])
        (self.owl / "fertig.jsonl").write_text("\n".join(zeilen[:-1]) + "\n")
        shutil.rmtree((self.ziel / weg["datei"]).parent)
        self.lauf()
        self.assertEqual(len(self.elemente()[0]["items"]), 5)

    def test_nur_plan_schreibt_keine_bibliothek(self):
        self.lauf("--nur-plan")
        self.assertFalse(self.ziel.exists())
        self.assertEqual(len(json.loads((self.owl / "plan.json").read_text())), 5)

    def test_anderes_format(self):
        self.lauf("--format", "wav24")
        e = next(iter(self.elemente()[0]["items"].values()))
        spur = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", e["_main"]]))["streams"][0]
        self.assertEqual(spur["codec_name"], "pcm_s24le")

    def test_ziel_darf_nicht_in_der_quelle_liegen(self):
        for ziel in (self.quelle / "Neu.library", self.quelle / "Hersteller A" / "X.library"):
            with self.assertRaisesRegex(ValueError, "nicht in der Quelle"):
                einsortieren.pruefe_orte(self.quelle, ziel)
        with self.assertRaisesRegex(ValueError, "library"):
            einsortieren.pruefe_orte(self.quelle, self.root / "Ordner")


if __name__ == "__main__":
    unittest.main()
