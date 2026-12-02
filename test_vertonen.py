"""Tests für das Vertonen (vertonen.py). Laufen ohne Server und ohne Modell, brauchen numpy.

Starten:  .venv/bin/python -m unittest -v test_vertonen
"""
import unittest

try:
    import numpy as np
    import vertonen
except ImportError:  # numpy liegt nur in .venv
    np = None

RATE = 48000


def klick(sekunden, bei, staerke=1.0):
    """Stille mit kurzen Tönen an den genannten Stellen."""
    signal = np.zeros((int(sekunden * RATE), 2), np.float32)
    for t, s in zip(bei, staerke if isinstance(staerke, (list, tuple)) else [staerke] * len(bei)):
        a = int(t * RATE)
        signal[a:a + 2400] = s * np.sin(np.arange(2400) * 0.2)[:, None]
    return signal


@unittest.skipUnless(np is not None, "numpy erforderlich")
class VertonenTest(unittest.TestCase):
    def test_lauteste_stellen_findet_die_klicks_lauteste_zuerst(self):
        stellen = vertonen.lauteste_stellen(klick(4, [1.0, 3.0], [0.4, 1.0]), 0.1, 2)
        self.assertEqual([round(s / RATE, 1) for s in stellen], [3.0, 1.0])

    def test_gruppe_macht_aus_einem_ruf_mit_mehreren_teilen_einen_klang(self):
        teile = [{"source": "eule", "at": t, "vol": v} for t, v in ((6.8, .29), (7.2, .41), (11.9, .29))]
        teile.append({"source": "andere", "at": 7.0, "vol": .2})
        gruppen = vertonen.gruppiere(teile, 2.0)
        self.assertEqual([(g["source"], g["at"], g["vol"]) for g in gruppen],
                         [("eule", 6.8, .41), ("andere", 7.0, .2), ("eule", 11.9, .29)])
        self.assertEqual(len(vertonen.gruppiere(teile, 0)), 4)

    def test_klang_sitzt_am_zeitpunkt_und_auf_der_richtigen_seite(self):
        ereignisse = [{"kind": "tritt", "art": "hirsch", "source": "h", "at": 1.0, "vol": 1, "l": 0.9, "r": 0.1},
                      {"kind": "tritt", "art": "fuchs", "source": "f", "at": 0.2, "vol": 1, "l": 1, "r": 1}]
        plan = {"klaenge": {"tritt/hirsch": {"frage": "step", "laenge": 0.1}}}
        gefragt = []

        def hole(frage, ordner):
            gefragt.append(frage)
            return {"name": "Probe", "naehe": 0.5}, klick(2, [0.5])

        spur, bericht = vertonen.mische(ereignisse, plan, 3.0, hole, melde=lambda *_: None)
        self.assertEqual(gefragt, ["step"])                        # der Fuchs steht nicht im Plan
        self.assertEqual((bericht[0]["gesetzt"], bericht[0]["name"]), (1, "Probe"))
        self.assertFalse(spur[:int(0.95 * RATE)].any())            # vorher Stille
        self.assertTrue(spur[int(1.0 * RATE):int(1.1 * RATE)].any())
        self.assertGreater(np.abs(spur[:, 0]).max(), 5 * np.abs(spur[:, 1]).max())  # links lauter
        self.assertAlmostEqual(float(np.abs(spur).max()), 0.7, places=3)

    def test_bett_fuellt_die_ganze_dauer_auch_aus_einer_kurzen_aufnahme(self):
        teil = vertonen.bett(klick(1, [0.0, 0.5]), 3.0)
        self.assertEqual(teil.shape, (3 * RATE, 2))
        self.assertEqual(float(np.abs(teil[0]).max()), 0.0)        # eingeblendet


if __name__ == "__main__":
    unittest.main()
