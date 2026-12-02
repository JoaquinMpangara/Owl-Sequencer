"""Tests für die Klangsuche (klang.py) und ihren Weg im Server. Laufen ohne das Modell.

Starten:  .venv/bin/python -m unittest -v test_klang
"""
import json
import shutil
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

import klang
import server
import test_hoeren
from test_hoeren import FalschesOhr, np


class Probe(test_hoeren.HoerenTest):
    """Der Aufbau aus test_hoeren, ohne dessen Tests noch einmal laufen zu lassen."""


for _name in [n for n in dir(Probe) if n.startswith("test_")]:
    setattr(Probe, _name, None)


@unittest.skipUnless(np is not None and shutil.which("ffmpeg"), "numpy und FFmpeg erforderlich")
class KlangTest(Probe):
    """Zwei Aufnahmen: TIEF (110 Hz) und HOCH (3500 Hz). Für das falsche Ohr klingt "… bell" hoch."""

    def setUp(self):
        super().setUp()
        test_hoeren.hoeren.hoere_an(self.bibliothek, FalschesOhr(), melde=lambda *_: None)
        klang._verzeichnisse.clear()

    def namen(self, text, **mehr):
        return [t["id"] for t in klang.suche(self.bibliothek, text, ohr=FalschesOhr(), **mehr)]

    def test_bester_treffer_zuerst(self):
        self.assertEqual(self.namen("church bell"), ["HOCH", "TIEF"])
        self.assertEqual(self.namen("thunder"), ["TIEF", "HOCH"])

    def test_treffer_traegt_naehe_und_die_felder_des_verzeichnisses(self):
        erster, zweiter = klang.suche(self.bibliothek, "church bell", ohr=FalschesOhr())
        self.assertGreater(erster["naehe"], zweiter["naehe"])
        self.assertEqual((erster["name"], erster["ordner"], erster["gehoert"][0]), ("HOCH", ["Test", ""], "Bell"))
        self.assertNotIn("datei", erster)  # Pfade bleiben auf dem Rechner
        self.assertNotIn("quelle", erster)

    def test_anzahl_und_ordner_grenzen_ein(self):
        self.assertEqual(self.namen("church bell", anzahl=1), ["HOCH"])
        self.assertEqual(self.namen("church bell", ordner="Anderswo"), [])
        self.assertEqual(self.namen("church bell", ordner="Test"), ["HOCH", "TIEF"])

    def test_aufnahme_ohne_ton_ist_kein_treffer(self):
        (self.bibliothek / "images" / "KAPUTT.wav").write_text("kein Ton")
        self.eintraege.append({"id": "KAPUTT", "datei": "images/KAPUTT.wav", "name": "KAPUTT", "ordner": ["Test", ""]})
        self.schreibe()
        test_hoeren.hoeren.hoere_an(self.bibliothek, FalschesOhr(), melde=lambda *_: None)
        self.assertEqual(self.namen("thunder"), ["TIEF", "HOCH"])  # das Verzeichnis wurde neu gelesen

    def test_leerer_text_und_fehlendes_verzeichnis_werden_gemeldet(self):
        with self.assertRaisesRegex(ValueError, "Suchtext"):
            klang.suche(self.bibliothek, "  ", ohr=FalschesOhr())
        (self.ordner / "vektoren.f32").unlink()
        with self.assertRaisesRegex(klang.NichtBereit, "Hörverzeichnis"):
            klang.suche(self.bibliothek, "bell", ohr=FalschesOhr())


@unittest.skipUnless(np is not None and shutil.which("ffmpeg"), "numpy und FFmpeg erforderlich")
class ServerwegTest(Probe):
    """GET /api/klang?q=… über einen echten Server auf einem freien Port."""

    def setUp(self):
        super().setUp()
        test_hoeren.hoeren.hoere_an(self.bibliothek, FalschesOhr(), melde=lambda *_: None)
        klang._verzeichnisse.clear()
        echte = klang.suche
        for flicken in (mock.patch.object(server.REG, "pick", lambda lib_id: server.Library(self.bibliothek)),
                        mock.patch.object(klang, "suche", lambda *a, **k: echte(*a, ohr=FalschesOhr(), **k))):
            flicken.start()
            self.addCleanup(flicken.stop)
        self.dienst = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.dienst.serve_forever, daemon=True).start()
        self.addCleanup(self.dienst.server_close)
        self.addCleanup(self.dienst.shutdown)

    def frage(self, herkunft="", **felder):
        adresse = f"http://127.0.0.1:{self.dienst.server_port}/api/klang?" + urllib.parse.urlencode(felder)
        anfrage = urllib.request.Request(adresse, headers={"Origin": herkunft} if herkunft else {})
        with urllib.request.urlopen(anfrage, timeout=10) as antwort:
            return json.loads(antwort.read()), antwort.headers

    def test_antwort_nennt_treffer_und_abspieladresse(self):
        antwort, _ = self.frage(q="church bell", n="1")
        self.assertEqual(antwort["frage"], "church bell")
        (treffer,) = antwort["treffer"]
        self.assertEqual(treffer["id"], "HOCH")
        self.assertEqual(treffer["media"], f"/media/HOCH?lib={antwort['bibliothek']}")

    def test_vokabeln_kommen_im_format_des_wissensschatzes(self):
        import vokabular
        with self.assertRaises(urllib.error.HTTPError) as fehler:  # noch nicht gebaut
            self.frage_weg("/api/klang/vokabeln")
        self.assertEqual(fehler.exception.code, 503)
        eintraege, matrix = test_hoeren.hoeren.lade_vektoren(self.bibliothek)
        for e, merkmal in zip(eintraege, ("Thunder", "Bell")):
            e.update(merkmal=merkmal, handlung="Ringing" if merkmal == "Bell" else "", umgebung=[])
        with mock.patch.object(vokabular, "MINDESTENS", 1):
            zeilen = vokabular.baue(eintraege, matrix)
        (self.ordner / "vokabeln.json").write_text(json.dumps(zeilen))
        antwort = self.frage_weg("/api/klang/vokabeln")
        self.assertEqual([z[0] for z in antwort], ["Klang: Bell", "Klang: Thunder"])
        name, erklaerung, verweise = antwort[0]
        self.assertIn("1 Aufnahmen", erklaerung)
        self.assertIn("Häufige Handlungen: Ringing.", erklaerung)
        self.assertIn("Suchwort für die Klangsuche: bell.", erklaerung)
        self.assertEqual(verweise, "Klang: Thunder")
        self.assertNotIn("HOCH", json.dumps(antwort))  # keine einzelnen Aufnahmen

    def frage_weg(self, weg):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.dienst.server_port}{weg}", timeout=10) as antwort:
            return json.loads(antwort.read())

    def test_ohne_suchtext_gibt_es_400(self):
        with self.assertRaises(urllib.error.HTTPError) as fehler:
            self.frage(q="")
        self.assertEqual(fehler.exception.code, 400)

    def test_fehlendes_verzeichnis_gibt_503(self):
        (self.ordner / "vektoren.f32").unlink()
        with self.assertRaises(urllib.error.HTTPError) as fehler:
            self.frage(q="bell")
        self.assertEqual(fehler.exception.code, 503)
        self.assertIn("Hörverzeichnis", json.loads(fehler.exception.read())["error"])

    def test_nur_seiten_aus_dem_eigenen_netz_duerfen_mitlesen(self):
        for herkunft in ("http://localhost:8800", "http://192.168.2.40:5173", "http://Mac-Studio-B.local:8800"):
            with self.subTest(herkunft=herkunft):
                self.assertEqual(self.frage(herkunft, q="bell")[1]["Access-Control-Allow-Origin"], herkunft)
        for herkunft in ("https://example.com", "http://localhost.example.com", "http://8.8.8.8"):
            with self.subTest(herkunft=herkunft):
                self.assertIsNone(self.frage(herkunft, q="bell")[1]["Access-Control-Allow-Origin"])


if __name__ == "__main__":
    unittest.main()
