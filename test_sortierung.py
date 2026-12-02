"""Tests für Einsortierung und Benennung. Sie brauchen weder FFmpeg noch Audiodateien.

Starten:  python3 -m unittest -v test_sortierung
"""
import unittest

import benennung
import sortierung


def setUpModule():
    """Erfundene Sammlungsregeln: Die echten liegen nur lokal und gehören nicht in die Tests."""
    sortierung.setze_sammlungen([(r"Meine Filmtöne/([^/]+)", ("Filmton", "{1}"))], atmo=r"Stadtatmos")


def tearDownModule():
    sortierung.setze_sammlungen(sortierung.SAMMLUNGEN, sortierung.ATMO_SAMMLUNGEN)


def ordner(name, pfad=""):
    haupt, unter, _ = sortierung.kategorie(name, pfad)
    return f"{haupt}/{unter}"


class NameSaeubernTest(unittest.TestCase):
    def test_tracknummer_und_endung_fallen_weg(self):
        self.assertEqual(sortierung.saubere_name("07 Door Wooden Close.aif")[0], "Door Wooden Close")
        self.assertEqual(sortierung.saubere_name("7-16 Bus Interior.m4a")[0], "Bus Interior")

    def test_zahl_bleibt_wenn_der_ordner_nicht_nummeriert_ist(self):
        self.assertEqual(sortierung.saubere_name("18 Wheeler Idle.aif", nummeriert=False)[0], "18 Wheeler Idle")

    def test_abschneide_code_wird_entfernt_und_gemeldet(self):
        self.assertEqual(sortierung.saubere_name("04 Airplane, Jet Landing#1AD07.aif"), ("Airplane, Jet Landing", "gekuerzt"))

    def test_titel_gewinnt_wenn_er_den_gekappten_namen_fortsetzt(self):
        name, art = sortierung.saubere_name("35 Gartentor Eisen - Zufallen - Dorf - Bay.aif",
                                            titel="35 Gartentor Eisen - Zufallen - Dorf - Bayern")
        self.assertEqual((name, art), ("Gartentor Eisen - Zufallen - Dorf - Bayern", "ok"))

    def test_fremder_titel_wird_nicht_uebernommen(self):
        self.assertEqual(sortierung.saubere_name("12 Dog Bark.aif", titel="Some Album Title Longer")[0], "Dog Bark")

    def test_unterstriche_und_grossbuchstaben(self):
        self.assertEqual(sortierung.saubere_name("25 AIRPLANE, PROP DC-3_ EXT_ ROLL PAST.aif")[0],
                         "Airplane, Prop DC-3, EXT, Roll Past")

    def test_nur_nummer_gilt_als_ohne_namen(self):
        for datei in ("Track 14.m4a", "FG00112233.aif", "artist - Track 7.mp3", "RANGIE~1.aif"):
            with self.subTest(datei=datei):
                self.assertEqual(sortierung.saubere_name(datei, album="CD 3")[1], "ohne_namen")
        self.assertEqual(sortierung.saubere_name("Track 14.m4a", album="Vol.22")[0], "Vol.22 – Track 14")


class KategorieTest(unittest.TestCase):
    def test_sache_im_namen(self):
        for name, ziel in [
            ("Car Drive By", "Fahrzeuge/Autos"), ("Helicopter, Army Pass By", "Fahrzeuge/Hubschrauber"),
            ("Dog Bark Medium", "Tiere/Hunde & Katzen"), ("Finch Yellow Breasted", "Tiere/Vögel"),
            ("Door, Wooden Close", "Türen & Mechanik/Türen & Tore"), ("Gun, Shot 2", "Waffen & Kampf/Schusswaffen"),
            ("Thunder Clap Close", "Natur/Donner & Gewitter"), ("Telephone Ring Old", "Technik & Büro/Telefon"),
            ("Typewriter Manual Fast", "Technik & Büro/Büro"), ("Drill, Electric Short", "Industrie & Werkzeug/Werkzeuge"),
            ("Applause Large Hall", "Menschen/Menge & Applaus"), ("Spaceship Rumble, Large", "Science-Fiction/Raumschiffe & Antriebe"),
        ]:
            with self.subTest(name=name):
                self.assertEqual(ordner(name), ziel)

    def test_deutsche_namen(self):
        for name, ziel in [
            ("Schranktür - Holz - Schloss - Schlüssel - klappern", "Türen & Mechanik/Türen & Tore"),
            ("Regen auf Zeltplane", "Natur/Regen"), ("Kolkrabe ruft", "Tiere/Vögel"),
            ("Staubsauger an und aus", "Haushalt/Haushaltsgeräte"), ("Dampflok fährt vorbei", "Fahrzeuge/Züge & Bahnen"),
        ]:
            with self.subTest(name=name):
                self.assertEqual(ordner(name), ziel)

    def test_das_thema_vorn_schlaegt_nebenwoerter(self):
        self.assertEqual(ordner("Door, Metal Slide With Key"), "Türen & Mechanik/Türen & Tore")
        self.assertEqual(ordner("Camera Servo, Rev"), "Technik & Büro/Foto & Film")

    def test_kurze_stichwoerter_treffen_keine_fremden_woerter(self):
        self.assertNotEqual(ordner("Roller Coaster On Board")[:5], "Tiere")       # "boar" steckt in "board"
        self.assertNotEqual(ordner("Department Store Calm")[:9], "Fahrzeuge")     # "depart" ist keine Abfahrt
        self.assertEqual(ordner("Cathedral Bells")[:8], "Haushalt")               # "cat" steckt in "cathedral"

    def test_atmo_geht_nach_urban_oder_natur(self):
        self.assertEqual(ordner("Car, Driving, Streetatmo"), "Urban/Straße & Verkehr")
        self.assertEqual(ordner("Traffic, City Heavy With Horns"), "Urban/Straße & Verkehr")
        self.assertEqual(ordner("Restaurant Ambience Busy"), "Urban/Innenräume & Menschen")
        self.assertEqual(ordner("Forest Night"), "Natur/Landschaft")

    def test_atmo_sammlung_mit_sache_im_namen_folgt_der_sache(self):
        self.assertEqual(ordner("Woman Talking Over Radio", "Tonwerk/Stadtatmos 09"), "Menschen/Stimmen & Laute")

    def test_ordner_hilft_wenn_der_name_schweigt(self):
        haupt, unter, stuetze = sortierung.kategorie("", "Archiv/Animals/12 - Birds A")
        self.assertEqual((haupt, unter, stuetze), ("Tiere", "Vögel", "ordner"))

    def test_ordner_entscheidet_bei_doppeldeutigen_namen(self):
        self.assertEqual(ordner("Crane Calls", "Archiv/Animals/12 - Birds A"), "Tiere/Vögel")
        self.assertEqual(ordner("Crane Lifting Load", "Tonwerk/7001 Construction Site"), "Industrie & Werkzeug/Baustelle")

    def test_sammlung_legt_fest_wenn_sonst_nichts_passt(self):
        self.assertEqual(sortierung.kategorie("Maximus", "Meine Filmtöne/Ritterfilm"), ("Filmton", "Ritterfilm", "sammlung"))

    def test_ohne_jeden_hinweis_experimentell(self):
        self.assertEqual(sortierung.kategorie("", "Tonwerk CD 01-20/TW 16"), ("Experimentell", "", "keine"))
        self.assertEqual(sortierung.kategorie("Qwxzl 7", "Unbekannt/CD 1")[2], "keine")


class RegelnameTest(unittest.TestCase):
    def name(self, datei, pfad="", titel="", nummeriert=True):
        return benennung.einordnen(datei, pfad, titel, nummeriert=nummeriert)["name"]

    def test_merkmal_handlung_umgebung(self):
        self.assertEqual(self.name("Car, Driving, Streetatmo.wav"), "Car, Driving, Streetatmo")
        self.assertEqual(self.name("12-07 Car Drive By.m4a"), "Car, Passing By")
        self.assertEqual(self.name("05 Helicopter Rescue_ Pass By.aif"), "Helicopter, Passing By (Rescue)")

    def test_genaueres_merkmal(self):
        self.assertTrue(self.name("81 Computer Alarm Beeps.m4a").startswith("Computer, Beeping"))
        self.assertTrue(self.name("98 Mantle Clock Ticks Slowly.aif").startswith("Clock, Ticking"))

    def test_besonderheit_bleibt_in_klammern(self):
        self.assertEqual(self.name("22 Spaceship Drift, Huge.m4a"), "Spaceship (Drift, Huge)")

    def test_handlung_die_das_merkmal_schon_sagt_entfaellt(self):
        self.assertEqual(self.name("11 Applaus - 500 Personen.aif"), "Applause (500 Personen)")

    def test_close_ist_nur_bei_schliessbarem_eine_handlung(self):
        self.assertIn("Closing", self.name("33 Window 5, Latches, Closes, Dry Interior.aif"))
        self.assertNotIn("Closing", self.name("4-11 Push-Ups Close - Heavy Breathing.aif"))

    def test_gekappte_klammer_wird_geschlossen(self):
        self.assertEqual(self.name("12 Sled (Gliding Over Sn#1A2B3.aif"), "Sled (Gliding Over Sn)")
        self.assertEqual(benennung.schliesse_klammern("a) b (c (d"), "a b (c (d))")

    def test_gelb_ist_kein_schrei(self):
        self.assertEqual(self.name("03 Finch Yellow Breasted.m4a"), "Bird (Finch Yellow Breasted)")

    def test_das_besondere_bleibt_im_rest(self):
        self.assertEqual(self.name("96 Auto, Volvo 240 Idle.aif"), "Car, Idling (Volvo 240)")
        self.assertEqual(self.name("02 Car Door Close.aif"), "Car, Closing (Door)")

    def test_ohne_namen_bekommt_merkmal_aus_dem_ordner_und_die_herkunft(self):
        r = benennung.einordnen("Track 27.aif", "Archiv/Animals/14 - Birds & Insects B", "Track 27")
        self.assertEqual((r["haupt"], r["stuetze"]), ("Tiere", "ordner"))
        self.assertIn("Track 27", r["name"])

    def test_katalogname_ersetzt_kurznamen(self):
        r = benennung.einordnen("RANGIE~1.aif", "Archiv/Kurznamen/Reihe 01 Schienenverkehr",
                                katalogname="Rangierzug 1")
        self.assertEqual((r["haupt"], r["unter"], r["namensart"]), ("Fahrzeuge", "Züge & Bahnen", "katalog"))

    def test_herkunft_als_tags(self):
        r = benennung.einordnen("23 Goat Bleat.aif", "Tonwerk/TW 02 Farm Animals", genre="SFX Tonwerk")
        self.assertEqual(r["tags"], ["Tonwerk", "TW 02 Farm Animals"])


if __name__ == "__main__":
    unittest.main()
