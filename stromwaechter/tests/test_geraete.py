"""Wattpilot und Fronius gegen nachgebaute Geräte.  python3 -m unittest discover -s tests -t ."""
import hashlib
import json
import tempfile
import time
import unittest

from kern import einstellungen, fronius, suche, wattpilot, zaehler
from kern.bcrypt import bcrypt
from kern.dienst import Dienst
from kern.speicher import Speicher
from kern.zeit import VIERTEL, tagesanfang

from .nachbau import Wattpilot
from .test_alles import SucheTest, ts

nachgestellt = SucheTest.geraet
del SucheTest  # sonst laufen die Suchtests hier noch einmal


def warte(bedingung, sekunden=6):
    ende = time.monotonic() + sekunden
    while not bedingung():
        if time.monotonic() > ende:
            raise AssertionError("nichts passiert")
        time.sleep(0.02)


class SchluesselTest(unittest.TestCase):
    def test_bcrypt_gegen_bekannte_werte(self):
        # Erzeugt mit der Bibliothek „bcrypt“ 5.1 (Salz 16 Nullen bzw. 0…15)
        for pw, salz, stufe, soll in BEKANNT:
            self.assertEqual(bcrypt(pw, salz, stufe), soll)

    def test_unbekanntes_verfahren(self):
        with self.assertRaisesRegex(ValueError, "kennt die App noch nicht"):
            wattpilot.schluessel_aus("x", "1", "argon2")


class WattpilotTest(unittest.TestCase):
    def setUp(self):
        self.g = Wattpilot()
        self.addCleanup(self.g.beende)
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.t = ts("2027-02-01 22:30")
        self.post = []
        self.d = Dienst(einstellungen.Ablage(ordner.name), Speicher(":memory:"), lambda: self.t, lambda *a: self.post.append(a))
        self.d.wallbox.starte()
        self.addCleanup(self.d.wallbox.stopp.set)
        self.setze(eingerichtet=True, netzbereich="niederoesterreich", auto={"kwh": 20, "ampere_max": 16})
        h = tagesanfang(self.t)
        # Tal von 1 bis 4 Uhr
        self.d.sp.preise_speichern({h + i * VIERTEL: (3 if 96 + 4 <= i < 96 + 16 else 20) for i in range(192)})
        self.d.verbinde_wallbox(self.g.adresse, "geheim")

    def setze(self, **neu):
        self.d.uebernehme(einstellungen.pruefe(neu, self.d.e))

    def automatik(self):
        self.setze(wallbox={"automatik": True})

    def abgleich(self):
        """Wartet, bis die App denselben Stand hat wie das Gerät."""
        self.d.wallbox.gebraucht()
        warte(lambda: self.d.wallbox.stand() == wattpilot.uebersicht(self.g.werte))

    def lauf(self, text, **werte):
        """Ein Durchgang wie aus dem Hintergrund zur angegebenen Zeit. -> gesendete Befehle"""
        self.t = ts(text)
        self.g.aendere(**werte)
        self.abgleich()
        vorher = len(self.g.befehle)
        self.d.steuere_wallbox()
        self.d.pruefe_meldungen()
        self.assertNotIn("wallbox", self.d.fehler)
        return self.g.befehle[vorher:]

    def test_verbinden_merkt_sich_kein_passwort(self):
        w = self.d.e["wallbox"]
        self.assertEqual((w["art"], w["seriennr"], w["name"]), ("wattpilot", "12345678", "Carport"))
        self.assertNotIn("geheim", json.dumps(self.d.e))
        self.assertEqual(einstellungen.fuer_browser(self.d.e)["wallbox"]["schluessel"], einstellungen.GEHEIM)
        self.setze(wallbox={"schluessel": einstellungen.GEHEIM})
        self.assertEqual(self.d.e["wallbox"]["schluessel"], w["schluessel"])

    def test_falsches_passwort_und_umzug(self):
        with self.assertRaisesRegex(ValueError, "Passwort stimmt nicht"):
            self.d.verbinde_wallbox(self.g.adresse, "falsch")
        neu = Wattpilot(ip="127.0.0.3")
        self.addCleanup(neu.beende)
        self.d.verbinde_wallbox(neu.adresse, "", "12345678")
        self.assertEqual(self.d.e["wallbox"]["adresse"], neu.adresse)
        with self.assertRaisesRegex(ValueError, "Passwort des Wattpilot eingeben"):
            self.d.verbinde_wallbox(neu.adresse, "", "999")

    def test_flex(self):
        flex = Wattpilot(typ="wattpilot_flex", seriennr="91234567")
        self.addCleanup(flex.beende)
        self.d.verbinde_wallbox(flex.adresse, "geheim")
        self.assertEqual(self.d.schalte_wallbox({"zwang": 2})["stand"]["zwang"], 2)

    def test_live_werte_und_keine_zugangsdaten(self):
        self.d.status()
        warte(lambda: self.d.wallbox.stand())
        self.g.aendere(car=2, nrg=[230, 231, 232, 1, 16, 16, 16, 3680, 3690, 3700, 0, 11070, 99, 99, 99, 0])
        warte(lambda: self.d.wallbox.stand()["zustand"] == "laedt")
        nachgestellt(self, "127.0.0.41", self.g.port, {"/status": {"total_act_power": 12000}, "/rpc/EM.GetStatus?id=0": {"total_act_power": 12000}})
        self.d.e["zaehler"] |= {"art": "shelly", "adresse": f"http://127.0.0.41:{self.g.port}"}
        self.d.frage_zaehler()
        s = self.d.status()
        self.assertEqual((s["live"]["netz_w"], s["live"]["auto_w"]), (12000, 11070), "im selben Moment")
        self.assertEqual((s["wallbox"]["stand"]["kw"], s["wallbox"]["stand"]["phasen"]), (11.07, 3))
        for geheim in ("WLAN-Passwort", "Cloud-Schluessel", self.d.e["wallbox"]["schluessel"]):
            self.assertNotIn(geheim, json.dumps(s))

    def test_schalten_prueft_werte(self):
        self.assertEqual(self.d.schalte_wallbox({"ampere": 10, "modus": 4})["stand"]["ampere"], 10)
        self.assertEqual(self.g.befehle, [("lmo", 4), ("amp", 10)])
        for falsch in ({}, {"ampere": 64}, {"zwang": "2"}, {"zwang": True}, {"wak": "x"}, {"modus": 1}):
            with self.assertRaises(ValueError):
                self.d.schalte_wallbox(falsch)

    def test_wiederverbinden_nach_abbruch(self):
        self.d.schalte_wallbox({"zwang": 1})
        self.g.trenne()
        self.assertEqual(self.d.schalte_wallbox({"zwang": 0})["stand"]["zwang"], 0)
        self.assertGreaterEqual(self.g.anmeldungen, 3)

    def test_stille_verbindung_bleibt_bestehen(self):
        self.abgleich()
        self.d.wallbox.STILL, self.d.wallbox.TOT = 0.3, 0.9
        n = self.g.anmeldungen
        ende = time.monotonic() + 2.5
        while time.monotonic() < ende:
            self.assertIsNotNone(self.d.wallbox.stand())
            time.sleep(0.05)
        self.assertEqual(self.g.anmeldungen, n, "nicht neu verbinden, nur weil sich nichts ändert")
        self.g.stumm = True  # Gerät antwortet nicht mehr
        warte(lambda: self.d.wallbox.stand() is None)

    def test_ausgeschaltet_passiert_nichts(self):
        self.assertFalse(self.d.e["wallbox"]["automatik"], "ab Werk aus")
        self.g.aendere(car=4)
        self.assertEqual(self.lauf("2027-02-02 01:00"), [])

    def test_automatik_eine_ganze_nacht(self):
        self.automatik()
        self.g.aendere(car=4, amp=13)
        self.assertEqual(self.lauf("2027-02-01 22:30"), [], "noch zu teuer")
        an = self.lauf("2027-02-02 01:00")
        self.assertEqual(an, [("amp", 10), ("frc", 2)], "10 A reichen und schonen die Spitze")
        self.assertEqual(self.lauf("2027-02-02 01:20", car=2, wh=3500), [], "läuft weiter, nichts neu schalten")
        plan = self.d.plan()["auto"]["plan"]
        self.assertEqual(plan["start"], ts("2027-02-02 01:00"))
        aus = self.lauf("2027-02-02 02:40", wh=19950)
        self.assertEqual(aus, [("frc", 0), ("amp", 13)], "fertig: alte Einstellung zurück")
        self.assertEqual(self.lauf("2027-02-02 02:45"), [])
        self.assertEqual([p[0] for p in self.post], [], "nachts keine Meldung")

    def test_automatik_rechnet_geladenes_ab(self):
        self.automatik()
        self.g.aendere(car=4, wh=12000)
        self.lauf("2027-02-01 22:31")
        plan = self.d.plan()["auto"]["plan"]
        self.assertAlmostEqual(plan["kwh"], 8)

    def test_pause_von_hand_geht_vor(self):
        self.automatik()
        self.g.aendere(car=4, frc=1)
        self.assertEqual(self.lauf("2027-02-02 01:00"), [])
        # Während die App lädt, drückt jemand Pause: nicht wieder einschalten und nicht aufheben
        self.assertEqual(self.lauf("2027-02-02 01:15", frc=0)[-1], ("frc", 2))
        self.assertNotIn("frc", dict(self.lauf("2027-02-02 01:30", frc=1)))
        self.assertEqual(self.lauf("2027-02-02 01:45"), [])
        self.assertEqual(self.g.werte["frc"], 1)

    def test_laden_von_hand_bis_zum_abstecken(self):
        self.automatik()
        self.g.aendere(car=4, amp=13)
        self.lauf("2027-02-02 01:00")
        self.assertTrue(self.d.status()["wallbox"]["app_laedt"])
        # „Laden“ während die App lädt: ab jetzt lädt das Auto, bis es voll ist
        self.assertEqual(self.d.schalte_wallbox({"zwang": 2})["stand"]["ampere"], 13)
        self.assertFalse(self.d.status()["wallbox"]["app_laedt"])
        self.assertEqual(self.lauf("2027-02-02 05:00", wh=40000), [], "auch nach dem Plan")
        self.assertEqual(self.lauf("2027-02-02 07:00", car=1), [("frc", 0)])
        self.assertEqual(self.lauf("2027-02-02 07:15", car=4, wh=0), [], "wieder automatisch")

    def test_zurueck_auf_automatisch_startet_sofort(self):
        self.automatik()
        self.g.aendere(car=4)
        self.lauf("2027-02-02 01:00")
        self.d.schalte_wallbox({"zwang": 1})
        self.assertEqual(self.lauf("2027-02-02 01:15"), [])
        self.assertEqual(self.d.schalte_wallbox({"zwang": 0})["stand"]["zwang"], 2)
        self.assertTrue(self.d.status()["wallbox"]["app_laedt"])
        n = len(self.g.befehle)
        self.d.schalte_wallbox({"zwang": 0})
        self.assertEqual(self.g.befehle[n:], [], "läuft schon automatisch")

    def test_abschalten_und_abstecken_geben_frei(self):
        self.automatik()
        self.g.aendere(car=4)
        self.lauf("2027-02-02 01:00")
        self.assertEqual(self.g.werte["frc"], 2)
        self.setze(wallbox={"automatik": False})
        self.assertEqual(self.lauf("2027-02-02 01:01"), [("frc", 0), ("amp", 16)])
        self.automatik()
        self.assertEqual(self.lauf("2027-02-02 01:16")[-1], ("frc", 2))
        self.assertEqual(self.lauf("2027-02-02 01:20", car=1)[0], ("frc", 0), "abgesteckt")

    def test_entfernen_gibt_vorher_frei(self):
        self.automatik()
        self.g.aendere(car=4)
        self.lauf("2027-02-02 01:00")
        self.d.trenne_wallbox()
        self.assertEqual(self.g.werte["frc"], 0)
        self.assertEqual(self.d.e["wallbox"], einstellungen.VORGABE["wallbox"])
        self.assertIsNone(self.d.status()["wallbox"])

    def test_erinnerung_an_pause(self):
        self.automatik()
        self.setze(melden={"ruhe_von": "23:30"})
        self.g.aendere(car=4, frc=1)
        self.lauf("2027-02-01 22:30")
        self.assertEqual(self.post[-1][0], "Wattpilot steht auf Pause")

    def test_ohne_auto_keine_ladung_aber_erinnerung(self):
        self.automatik()
        self.setze(melden={"ruhe_von": "23:30"})
        self.assertEqual(self.lauf("2027-02-01 22:30"), [])
        self.assertEqual([p[0] for p in self.post], ["Beste Stromzeiten für morgen", "Auto noch anstecken"])
        self.assertIn("01:", self.post[1][1])
        self.assertEqual(self.lauf("2027-02-02 01:00"), [])

    def test_mit_pausen_laden(self):
        self.setze(auto={"lade_art": "flexibel", "kwh": 20})
        h = tagesanfang(self.t, 1)
        self.d.sp.preise_speichern({h + i * VIERTEL: (3 if i in (4, 5, 6, 7, 12, 13, 14, 15) else 20) for i in range(96)})
        self.automatik()
        self.g.aendere(car=4)
        self.assertIn(("frc", 2), self.lauf("2027-02-02 01:00"))
        self.assertEqual(self.lauf("2027-02-02 02:05", wh=11000), [("frc", 0)], "teure Stunde: Pause")
        self.assertIn(("frc", 2), self.lauf("2027-02-02 03:00"))

    def test_unterwegs_nur_ein_hinweis(self):
        self.automatik()
        self.abgleich()
        self.g.beende()
        warte(lambda: not self.d.wallbox.verbunden())
        self.t = ts("2027-02-02 01:00")
        self.d.steuere_wallbox()
        self.assertIn("nicht erreichbar", self.d.fehler["wallbox"])

    def test_suche_findet_nur_wattpilot(self):
        nachgestellt(self, "127.0.0.21", self.g.port, {"/": {}})
        funde = suche.suche("127.0.0.9", wattpilot.pruefe, self.g.port)
        self.assertEqual(funde, [{"adresse": self.g.adresse, "seriennr": "12345678", "name": "Carport"}])


class FroniusTest(unittest.TestCase):
    SITE = {"P_Grid": -3120.4, "P_PV": 5250.0, "P_Load": -2129.6, "P_Akku": None, "E_Day": 12400, "E_Year": 15010000.5,
            "E_Total": 61234000, "rel_Autonomy": 100, "rel_SelfConsumption": 40.5}

    def seiten(self, **mehr):
        v = lambda x, e="W": {"Unit": e, "Value": x}
        b = "/solar_api/v1/"
        return {b + "GetPowerFlowRealtimeData.fcgi": {"Body": {"Data": {"Site": self.SITE, "Inverters": {"1": {"DT": 122, "P": 5250, "E_Day": 12400}, "2": {"P": None}}}}},
                b + "GetInverterInfo.cgi": {"Body": {"Data": {"1": {"CustomName": "&#68;&#97;&#99;&#104; <b>", "PVPower": 19400, "StatusCode": 7}}}},
                b + "GetInverterRealtimeData.cgi?Scope=Device&DeviceId=1&DataCollection=CommonInverterData": {"Body": {"Data": {
                    "PAC": v(5250), "UDC": v(612.3, "V"), "IDC": v(8.8, "A"), "UAC": v(233.1, "V"), "FAC": v(50.01, "Hz"),
                    "DAY_ENERGY": v(12400, "Wh"), "TOTAL_ENERGY": v(61234000, "Wh"), "DeviceStatus": {"StatusCode": 7, "ErrorCode": 0}}}},
                b + "GetMeterRealtimeData.cgi?Scope=System": {"Body": {"Data": {
                    "1": {"Meter_Location_Current": 256, "PowerReal_P_Phase_1": 1},
                    "0": {"Meter_Location_Current": 0, "PowerReal_P_Phase_1": -1500.5, "PowerReal_P_Phase_2": 200, "PowerReal_P_Phase_3": -1820,
                          "Voltage_AC_Phase_1": 232.1, "EnergyReal_WAC_Sum_Consumed": 9000000, "EnergyReal_WAC_Sum_Produced": 21000000}}}}, **mehr}

    def adresse(self, seiten):
        return f"http://127.0.0.40:{nachgestellt(self, '127.0.0.40', 0, seiten)}"

    def test_live_mit_ertrag(self):
        w = zaehler.lies_live({"art": "fronius", "adresse": self.adresse(self.seiten())})
        self.assertEqual((w["netz_w"], w["pv_w"], w["haus_w"], w["heute_wh"], w["autarkie"]), (-3120.4, 5250.0, 2129.6, 12400, 100))
        self.assertNotIn("akku_w", w, "kein Akku")

    def test_details(self):
        d = fronius.details(self.adresse(self.seiten()))
        eins, zwei = d["wechselrichter"]
        self.assertEqual((eins["name"], eins["zustand"], eins["meldung"], eins["max_w"], eins["dc_v"]), ("Dach <b>", "läuft", None, 19400, 612.3))
        self.assertEqual((zwei["name"], zwei["zustand"], zwei["w"]), ("Wechselrichter 2", "schläft", None))
        self.assertEqual([p["w"] for p in d["zaehler"]["phasen"]], [-1500.5, 200, -1820], "der Zähler am Netzanschluss")
        self.assertEqual(d["zaehler"]["lieferung_wh"], 21000000)

    def test_details_mit_luecken(self):
        nur = {k: v for k, v in self.seiten().items() if "PowerFlow" in k}
        d = fronius.details(self.adresse(nur))
        self.assertEqual((d["wechselrichter"][0]["heute_wh"], d["zaehler"]), (12400, None))

    def test_tagesverlauf(self):
        jetzt = ts("2027-02-01 12:20")
        kanal = lambda w: {"Data": {"EnergyReal_WAC_Sum_Produced": {"Unit": "Wh", "Values": w}}}
        pfad = "/solar_api/v1/GetArchiveData.cgi?Scope=System&StartDate=1.2.2027&EndDate=1.2.2027&Channel=EnergyReal_WAC_Sum_Produced"
        a = self.adresse({pfad: {"Body": {"Data": {"inverter/1": kanal({"42300": 100, "42600": 150, "42900": 250, "43200": 300, "43500": None, "44100": 90}),
                                                   "inverter/2": kanal({"42300": 500}), "meter:1": {}}}}})
        self.assertEqual(fronius.tagesverlauf(a, jetzt), [[ts("2027-02-01 11:45"), 4.0], [ts("2027-02-01 12:00"), 1.2]])
        self.assertEqual(fronius.tagesverlauf(self.adresse({}), jetzt), [], "neuere Geräte haben kein Archiv")


BEKANNT = [
    (b"abc", bytes(16), 4, "ini1L2hXWkegMV822DC6vks..mWmZHK"),
    (hashlib.sha256(b"geheim").hexdigest().encode(), bytes(range(16)), 5, "8N2jNCfFuU3fg6WoSOtk7hTHNbGoH0m"),
]

if __name__ == "__main__":
    unittest.main()
