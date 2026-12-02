"""Tests für das Hörverzeichnis (hoeren.py). Laufen ohne das Modell: ein falsches
Ohr liefert feste Fingerabdrücke. Brauchen numpy und FFmpeg.

Starten:  .venv/bin/python -m unittest -v test_hoeren
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
    import hoeren
except ImportError:  # numpy liegt nur in .venv
    np = None


class FalschesOhr:
    """Hört nur die Tonhöhe: tiefe Töne zeigen nach links, hohe nach rechts."""
    name = "falsches-ohr"
    geraet = "test"

    def __init__(self):
        self.gehoert = 0

    def ton(self, signal):
        self.gehoert += 1
        wechsel = np.mean(np.abs(np.diff(np.sign(signal)))) * 100  # mehr Nulldurchgänge = höherer Ton
        return hoeren.normiere(np.array([[1.0, wechsel]], dtype=np.float32))[0]

    def text(self, texte):
        """Kennt zwei Wörter: "bell" klingt hoch, alles andere tief."""
        return hoeren.normiere(np.array([[0.0, 1.0] if t.endswith(" bell") else [1.0, 0.0] for t in texte], dtype=np.float32))


@unittest.skipUnless(np is not None and shutil.which("ffmpeg"), "numpy und FFmpeg erforderlich")
class HoerenTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bibliothek = Path(temp.name) / "Probe.library"
        self.ordner = self.bibliothek.with_suffix(".owl") / "hoerverzeichnis"
        self.ordner.mkdir(parents=True)
        (self.bibliothek / "images").mkdir(parents=True)
        self.eintraege = []
        for kennung, hertz in (("TIEF", 110), ("HOCH", 3500)):
            self.neu(kennung, hertz)
        self.schreibe()

    def neu(self, kennung, hertz):
        datei = self.bibliothek / "images" / f"{kennung}.wav"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        f"sine=frequency={hertz}:sample_rate=48000:duration=0.4", str(datei)], check=True)
        self.eintraege.append({"id": kennung, "datei": f"images/{kennung}.wav", "name": kennung, "ordner": ["Test", ""]})

    def schreibe(self):
        (self.ordner / "eintraege.jsonl").write_text("".join(json.dumps(e) + "\n" for e in self.eintraege))
        if not (self.ordner / "meta.json").exists():
            (self.ordner / "meta.json").write_text(json.dumps({"version": 1, "vektoren": None}))

    def test_fenster(self):
        sekunde = np.zeros(48000, np.float32)
        self.assertEqual(len(hoeren.fenster(np.tile(sekunde, 4))), 1)        # kurz: ganz
        self.assertEqual(len(hoeren.fenster(np.tile(sekunde, 15))), 2)       # mittel: Anfang und Ende
        lang = hoeren.fenster(np.arange(48000 * 60, dtype=np.float32))
        self.assertEqual([len(s) for s in lang], [480000] * 3)               # lang: drei Stücke zu 10 s
        self.assertEqual((lang[0][0], lang[-1][-1]), (0.0, 48000 * 60 - 1.0))  # vom ersten bis zum letzten Sample

    def test_eine_zeile_je_aufnahme_in_gleicher_reihenfolge(self):
        ergebnis = hoeren.hoere_an(self.bibliothek, FalschesOhr())
        self.assertEqual((ergebnis["neu"], ergebnis["fehler"]), (2, []))
        eintraege, matrix = hoeren.lade_vektoren(self.bibliothek)
        self.assertEqual(matrix.shape, (2, 2))
        self.assertEqual(matrix.dtype, np.float32)
        np.testing.assert_allclose(np.linalg.norm(matrix, axis=1), 1.0, rtol=1e-5)
        self.assertLess(matrix[0][1], matrix[1][1])  # Zeile 0 ist der tiefe Ton, Zeile 1 der hohe
        meta = json.loads((self.ordner / "meta.json").read_text())
        self.assertEqual((meta["vektoren"]["anzahl"], meta["vektoren"]["dimension"], meta["vektoren"]["modell"]),
                         (2, 2, "falsches-ohr"))

    def test_hoertipp_steht_in_jeder_zeile(self):
        hoeren.hoere_an(self.bibliothek, FalschesOhr())
        eintraege, _ = hoeren.lade_vektoren(self.bibliothek)
        tief, hoch = eintraege
        self.assertEqual(hoch["gehoert"][0], "Bell")        # der hohe Ton klingt für das falsche Ohr nach Glocke
        self.assertNotEqual(tief["gehoert"][0], "Bell")
        self.assertEqual(len(hoch["gehoert"]), 3)
        self.assertEqual(len(hoch["gehoert_naehe"]), 3)
        self.assertGreaterEqual(hoch["gehoert_naehe"][0], hoch["gehoert_naehe"][1])
        self.assertEqual(tief["name"], "TIEF")              # die übrigen Felder bleiben stehen
        self.assertIn("hoertipp", json.loads((self.ordner / "meta.json").read_text()))

    def test_suche_findet_den_aehnlichsten_klang(self):
        hoeren.hoere_an(self.bibliothek, FalschesOhr())
        eintraege, matrix = hoeren.lade_vektoren(self.bibliothek)
        hoch = hoeren.normiere(np.array([[0.0, 1.0]], dtype=np.float32))[0]
        self.assertEqual([e["id"] for _, e in hoeren.suche(eintraege, matrix, hoch, 2)], ["HOCH", "TIEF"])

    def test_zweiter_lauf_hoert_nur_neue_aufnahmen(self):
        hoeren.hoere_an(self.bibliothek, FalschesOhr())
        self.neu("MITTE", 800)
        self.eintraege.insert(1, self.eintraege.pop())  # neue Aufnahme mitten in der Liste
        self.schreibe()
        ohr = FalschesOhr()
        ergebnis = hoeren.hoere_an(self.bibliothek, ohr)
        self.assertEqual((ergebnis["neu"], ohr.gehoert), (1, 1))
        eintraege, matrix = hoeren.lade_vektoren(self.bibliothek)
        self.assertEqual([e["id"] for e in eintraege], ["TIEF", "MITTE", "HOCH"])
        self.assertTrue(matrix[0][1] < matrix[1][1] < matrix[2][1])  # die Zeilen folgen der neuen Reihenfolge

    def test_kaputte_datei_bekommt_eine_nullzeile_und_wird_gemeldet(self):
        (self.bibliothek / "images" / "KAPUTT.wav").write_text("kein Ton")
        self.eintraege.append({"id": "KAPUTT", "datei": "images/KAPUTT.wav", "name": "KAPUTT", "ordner": ["Test", ""]})
        self.schreibe()
        ergebnis = hoeren.hoere_an(self.bibliothek, FalschesOhr())
        self.assertEqual(len(ergebnis["fehler"]), 1)
        _, matrix = hoeren.lade_vektoren(self.bibliothek)
        self.assertEqual(matrix.shape[0], 3)
        self.assertFalse(matrix[2].any())
        self.assertEqual(json.loads((self.ordner / "meta.json").read_text())["vektoren"]["ohne_ton"], 1)
        self.assertEqual(hoeren.lade_vektoren(self.bibliothek)[0][2]["gehoert"], [])  # ohne Ton kein Tipp


if __name__ == "__main__":
    unittest.main()
