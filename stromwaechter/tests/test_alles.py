"""python3 -m unittest discover -s tests -t ."""
import copy
import itertools
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from kern import einstellungen, handy, planer, quellen, suche, zaehler
from kern.dienst import Dienst
from kern.planer import Slot
from kern.server import macht_handler
from kern.speicher import Speicher
from kern.tarif import Tarif
from kern.zeit import VIERTEL, WIEN, naechste_uhrzeit, tagesanfang, uhr


def ts(text):
    return int(datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=WIEN).timestamp())


def einst(**mehr):
    return einstellungen.pruefe(mehr)


def slots(preise, pv=None, last=0.5, start="2028-02-01 00:00", einspeise=5.0):
    s0 = ts(start)
    return [planer.Slot(s0 + i * VIERTEL, p, einspeise, pv[i] if pv else 0.0, last) for i, p in enumerate(preise)]


def spitze(basis=0.0, grund=4.0, **mehr):
    return planer.Spitze(Tarif(einst(**mehr)), {"2028-02": basis}, grund)


OHNE_LP = dict(lp_ab="2099-01-01")


class TarifTest(unittest.TestCase):
    def test_brutto_aus_einzelteilen(self):
        t = Tarif(einst(netzbereich="niederoesterreich", aufschlag_ct=1.0))
        # (10 + 1 + 7,52 + 0,269 + 1,5) * 1,2
        self.assertAlmostEqual(t.brutto(ts("2027-02-01 12:00"), 10), 24.3468, places=4)

    def test_snap_nur_im_sommer_10_bis_16_mit_optin(self):
        t = Tarif(einst(netz_ap_ct=10))
        for zeit, soll in (("2027-04-01 10:00", 8), ("2027-09-30 15:45", 8), ("2027-04-01 09:45", 10),
                           ("2027-07-01 16:00", 10), ("2027-03-31 12:00", 10), ("2027-10-01 12:00", 10)):
            self.assertAlmostEqual(t.netz_ap(ts(zeit)), soll, msg=zeit)
        self.assertEqual(Tarif(einst(netz_ap_ct=10, viertelstunden_optin=False)).netz_ap(ts("2027-07-01 12:00")), 10)

    def test_winap_erst_ab_oktober_2027(self):
        t = Tarif(einst(netz_ap_ct=10))
        for zeit, soll in (("2027-01-15 02:00", 10), ("2027-10-01 23:00", 8), ("2028-03-31 04:45", 8),
                           ("2027-11-01 05:00", 10), ("2027-11-01 22:45", 10)):
            self.assertAlmostEqual(t.netz_ap(ts(zeit)), soll, msg=zeit)

    def test_kaernten_wechselt_am_1_juli(self):
        t = Tarif(einst(netzbereich="kaernten"))
        self.assertAlmostEqual(t.netz_ap(ts("2027-06-30 20:00")), 10.52)
        self.assertAlmostEqual(t.netz_ap(ts("2027-07-01 20:00")), 7.79)
        self.assertFalse(t.lp_aktiv(ts("2027-06-30 23:45")))
        self.assertTrue(t.lp_aktiv(ts("2027-07-01 00:00")))

    def test_leistungspreis_mindestens_2_kw_und_stufe_bei_10(self):
        t = Tarif(einst(netzbereich="kaernten"))
        self.assertAlmostEqual(t.lp_monatskosten(0.5), 2 * 3.51 * 1.2)
        self.assertAlmostEqual(t.lp_monatskosten(12), (10 * 3.51 + 2 * 5.27) * 1.2)

    def test_negativer_spotpreis_senkt_aufschlag_nicht(self):
        t = Tarif(einst(aufschlag_prozent=10, aufschlag_ct=0))
        self.assertAlmostEqual(t.energie(0, -10), -9)


class PlanerTest(unittest.TestCase):
    def test_waschmaschine_nimmt_guenstigste_zeit(self):
        p = planer.plane_geraet(slots([30] * 8 + [10] * 8 + [30] * 8), planer.geraete_profil(1, 120),
                                lambda a, b: True, spitze(**OHNE_LP))
        self.assertEqual(uhr(p["start"]), "02:00")
        self.assertAlmostEqual(p["kosten_ct"], 10, places=3)

    def test_sonne_schlaegt_billigen_netzstrom(self):
        pv = [0] * 8 + [6] * 8
        p = planer.plane_geraet(slots([12] * 8 + [30] * 8, pv), [2] * 4, lambda a, b: True, spitze(**OHNE_LP))
        self.assertEqual(uhr(p["start"]), "02:00")
        self.assertAlmostEqual(p["kosten_ct"], 2 * 5)
        self.assertAlmostEqual(p["pv_anteil"], 1)

    def test_profil_erhaelt_energie(self):
        for kwh, dauer, heizt in itertools.product((0.5, 1.5), (15, 50, 120, 200), (True, False)):
            self.assertAlmostEqual(sum(planer.geraete_profil(kwh, dauer, heizt)) / 4, kwh)

    def test_luecke_in_preisen_wird_nicht_ueberbrueckt(self):
        s = slots([10] * 8)
        del s[4]
        self.assertIsNone(planer.plane_geraet(s, [1] * 5, lambda a, b: True, spitze(**OHNE_LP)))

    def test_auto_ohne_leistungspreis_voll_im_tal(self):
        s = slots([30] * 12 + [10] * 4 + [30] * 12)
        p = planer.plane_auto_durchgehend(s, 11, planer.ladestufen(3, 16), spitze(**OHNE_LP))
        self.assertEqual((uhr(p["start"]), p["ampere"]), ("03:00", 16))

    def test_leistungspreis_bremst_das_auto(self):
        s = slots([20] * 40)
        p = planer.plane_auto_durchgehend(s, 11, planer.ladestufen(3, 16), spitze(lp_eur_kw=3.5, lp_ab="2027-07-01"))
        self.assertEqual(p["ampere"], 6)
        # Ist die Spitze im Monat schon hoch, kostet schnelles Laden nichts extra.
        s2 = slots([30] * 12 + [10] * 4 + [30] * 12)
        p2 = planer.plane_auto_durchgehend(s2, 11, planer.ladestufen(3, 16),
                                           spitze(basis=12, lp_eur_kw=3.5, lp_ab="2027-07-01"))
        self.assertEqual(p2["ampere"], 16)

    def test_harte_grenze_wird_eingehalten(self):
        s = slots([20] * 60, last=2)
        for plane in (planer.plane_auto_durchgehend, planer.plane_auto_flexibel):
            p = plane(s, 15, planer.ladestufen(3, 16), spitze(**OHNE_LP), 7.0)
            self.assertLessEqual(p["netz_spitze_kw"], 7.0 + 1e-6)

    def test_unmoeglich_liefert_none(self):
        for plane in (planer.plane_auto_durchgehend, planer.plane_auto_flexibel):
            self.assertIsNone(plane(slots([20] * 4), 50, planer.ladestufen(3, 16), spitze(**OHNE_LP)))

    def test_flexibel_gegen_vollstaendige_suche(self):
        """Kleine Fälle: nicht schlechter als jede Kombination aus Stufen gleicher Energie."""
        import random
        zufall = random.Random(3)
        stufen = planer.ladestufen(3, 16)[::2]  # 6, 8 … 16 A
        for fall in range(60):
            pv = [zufall.choice([0, 0, 3, 8]) for _ in range(5)]
            s = slots([zufall.uniform(5, 40) for _ in range(5)], pv)
            sp = spitze(grund=2, lp_eur_kw=zufall.choice([0, 0.05, 0.5]), lp_ab="2027-07-01")
            p = planer.plane_auto_flexibel(s, 4.0, stufen, sp)
            best = min(planer._bewerte([(x, kw) for x, kw in zip(s, wahl) if kw], sp)
                       for wahl in itertools.product([0] + [k for _, k in stufen], repeat=5)
                       if 4.0 <= sum(wahl) / 4 < 6.0)
            self.assertGreaterEqual(p["kwh"], 4.0 - 0.051)
            self.assertLessEqual(p["kosten_ct"], best * 1.06 + 2.5, msg=f"Fall {fall}")
            for _, kw in p["belegung"]:
                self.assertTrue(stufen[0][1] - 1e-6 <= kw <= stufen[-1][1] + 1e-6)

    def test_verbuchen_erhoeht_last(self):
        s = slots([10] * 4)
        p = planer.plane_geraet(s, [2, 2], lambda a, b: True, spitze(**OHNE_LP))
        planer.verbuche(s, p)
        self.assertEqual([x.last_kw for x in s], [2.5, 2.5, .5, .5])


class ZaehlerTest(unittest.TestCase):
    def test_viertelstunde_mittelwert_und_prognose(self):
        v, t0 = zaehler.Viertelstunde(), ts("2027-01-10 12:00")
        fertig = [f for t in range(t0, t0 + 901, 10) if (f := v.dazu(t, 4000, 1000))]
        self.assertEqual(len(fertig), 1)
        start, bezug, lief, pv, _ = fertig[0]
        self.assertEqual(start, t0)
        self.assertAlmostEqual(bezug, 1.0)
        self.assertAlmostEqual(pv, 0.25)
        self.assertEqual(lief, 0)

    def test_prognose_und_erlaubte_leistung(self):
        v, t0 = zaehler.Viertelstunde(), ts("2027-01-10 12:00")
        for t in range(t0, t0 + 451, 10):
            v.dazu(t, 8000)
        self.assertAlmostEqual(v.prognose(t0 + 450)["kw"], 8.0, places=3)
        # Halbe Zeit 8 kW, Ziel 6 kW: Rest darf 4 kW haben.
        self.assertAlmostEqual(v.erlaubt_kw(t0 + 450, 6), 4.0, places=3)

    def test_ausfall_zaehlt_nicht(self):
        v, t0 = zaehler.Viertelstunde(), ts("2027-01-10 12:00")
        fertig = [v.dazu(t, 4000) for t in list(range(t0, t0 + 200, 10)) + list(range(t0 + 700, t0 + 1000, 10))]
        self.assertFalse(any(fertig))

    def test_csv_netz_noe_artig(self):
        text = "\ufeffMesszeitpunkt;Gemessener Verbrauch (kWh);Ersatzwert\n" + "".join(
            f"01.02.2027 {h:02d}:{m:02d};{0.25 + h / 100:.3f};\n".replace(".", ",", 0).replace("0.", "0,")
            for h in range(3) for m in (0, 15, 30, 45) if (h, m) != (0, 0))
        w = zaehler.lies_csv(text)
        self.assertEqual(w[0], (ts("2027-02-01 00:00"), 0.25))

    def test_csv_getrennte_spalten_und_einspeisung(self):
        text = "Datum;Zeit von;Zeit bis;Einspeisung (kWh);Verbrauch (kWh)\n" + "".join(
            f"01.02.2027;{i // 4:02d}:{i % 4 * 15:02d};x;9,9;1,234\n" for i in range(8))
        w = zaehler.lies_csv(text)
        self.assertEqual(w[0], (ts("2027-02-01 00:00"), 1.234))

    def test_csv_iso_mit_zeitzone_und_kw(self):
        text = "Beginn,Leistung (kW)\n" + "".join(f"2027-02-01T00:{m:02d}:00+01:00,4.0\n" for m in (0, 15, 30, 45))
        self.assertEqual(zaehler.lies_csv(text)[0], (ts("2027-02-01 00:00"), 1.0))

    def test_csv_zeitumstellung_ohne_ueberschreiben(self):
        zeiten = [f"{h:02d}:{m:02d}" for h in (1, 2, 2, 3) for m in (0, 15, 30, 45)]
        text = "Beginn;Verbrauch (kWh)\n" + "".join(f"31.10.2027 {z};1,0\n" for z in zeiten)
        w = zaehler.lies_csv(text)
        self.assertEqual(len({t for t, _ in w}), 16)
        self.assertEqual(w[-1][0] - w[0][0], 15 * VIERTEL)

    def test_csv_stundenwerte_werden_abgelehnt(self):
        text = "Zeit;kWh\n" + "".join(f"01.02.2027 {h:02d}:00;1,0\n" for h in range(8))
        with self.assertRaisesRegex(zaehler.CsvFehler, "15-Minuten"):
            zaehler.lies_csv(text)


class NetzwerkTest(unittest.TestCase):
    """Zähler und Meldungen gegen einen nachgebauten Server im selben Rechner."""

    def setUp(self):
        self.anfragen = anfragen = []
        antworten = {
            "/solar_api/v1/GetPowerFlowRealtimeData.fcgi": {"Body": {"Data": {"Site": {"P_Grid": -2500.5, "P_PV": None}}}},
            "/rpc/EM.GetStatus?id=0": {"id": 0, "total_act_power": 1234.0},
            "/api/data/measurement.json": {"1-0:1.7.0": {"value": 0, "time": 1}, "1-0:2.7.0": {"value": 800, "time": 1}},
            "/api/states/sensor.netz": {"state": "432.1"},
        }

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self, koerper=b""):
                anfragen.append((self.path, self.headers.get("Authorization"), koerper))
                daten = json.dumps(antworten.get(self.path, {})).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(daten)))
                self.end_headers()
                self.wfile.write(daten)

            def do_POST(self):
                self.do_GET(self.rfile.read(int(self.headers["Content-Length"])))

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.basis = f"http://127.0.0.1:{server.server_port}"

    def lies(self, art, adresse="", token=""):
        return zaehler.lies_live(einst(zaehler={"art": art, "adresse": self.basis + adresse, "token": token})["zaehler"])

    def test_alle_vorlagen(self):
        self.assertEqual(self.lies("fronius"), {"netz_w": -2500.5, "pv_w": 0.0})
        self.assertEqual(self.lies("shelly"), {"netz_w": 1234.0, "pv_w": None})
        self.assertEqual(self.lies("adapter", token="abc"), {"netz_w": -800.0, "pv_w": None})
        self.assertEqual(self.anfragen[-1][1], "abc")
        self.assertEqual(self.lies("homeassistant", "/api/states/sensor.netz", "abc")["netz_w"], 432.1)
        self.assertEqual(self.anfragen[-1][1], "Bearer abc")

    def test_ntfy_format(self):
        with tempfile.TemporaryDirectory() as ordner:
            d = Dienst(einstellungen.Ablage(ordner), Speicher(":memory:"))
            d.uebernehme(einstellungen.pruefe({"eingerichtet": True, "melden": {"server": self.basis, "thema": "probe"}}, d.e))
            self.assertTrue(d.melde("x", "Günstig", "Text", 4, "warning"))
            self.assertFalse(d.melde("x", "Günstig", "Text"))
        self.assertEqual(len(self.anfragen), 1)
        pfad, _, koerper = self.anfragen[0]
        self.assertEqual(pfad, "/")
        self.assertEqual(json.loads(koerper), {"topic": "probe", "title": "Günstig", "message": "Text",
                                               "priority": 4, "tags": ["warning"]})


class HandyTest(unittest.TestCase):
    """Die Python-Seite der Android-App mit einer nachgebauten Brücke."""

    def test_ablauf_wie_in_der_app(self):
        gemeldet, wacht = [], []

        class Bruecke:
            def melde(self, titel, text, wichtig):
                gemeldet.append((titel, text, wichtig))

            def wacht(self, an):
                wacht.append(an)

            def wlan(self):
                return ""
        original = quellen.hole_preise, quellen.hole_pv
        self.addCleanup(lambda: (setattr(quellen, "hole_preise", original[0]), setattr(quellen, "hole_pv", original[1])))
        quellen.hole_preise = lambda von, bis, raster: ({t: 5.0 for t in range(von, bis, VIERTEL)}, "Test")
        quellen.hole_pv = lambda e: {}
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        adresse = handy.starte(ordner.name + "/daten", Bruecke())
        self.addCleanup(handy.beende)
        self.assertEqual(handy.starte("/egal", None), adresse, "zweiter Aufruf startet nichts neu")
        self.assertEqual(wacht, [False])
        basis, geheim = adresse.split("/?k=")

        def frage(pfad, daten=None, **kopf):
            a = urllib.request.Request(basis + pfad, data=daten, headers=kopf)
            try:
                with urllib.request.urlopen(a) as r:
                    return r.status, r.headers, r.read()
            except urllib.error.HTTPError as ex:
                return ex.code, ex.headers, ex.read()

        self.assertEqual(frage("/api/status")[0], 403, "andere Apps sehen nichts")
        self.assertEqual(frage("/?k=falsch")[0], 403)
        code, kopf, seite = frage("/?k=" + geheim)
        self.assertEqual(code, 200)
        self.assertIn(b"Stromw", seite)
        # Nach einem Neustart schickt Android noch das Cookie vom letzten Mal mit.
        self.assertEqual(frage("/?k=" + geheim, Cookie="k=vom-letzten-start")[0], 200)
        self.assertEqual(frage("/api/status", Cookie="k=vom-letzten-start")[0], 403)
        keks = kopf["Set-Cookie"].split(";")[0]
        self.assertTrue(json.loads(frage("/api/status", Cookie=keks)[2])["handy"])
        neu = json.dumps({"eingerichtet": True, "zaehler": {"art": "shelly", "adresse": basis, "hintergrund": True}}).encode()
        self.assertEqual(frage("/api/einstellungen", neu, Cookie=keks)[0], 403)
        self.assertEqual(frage("/api/einstellungen", neu, Cookie=keks, **{"X-Stromwaechter": "1"})[0], 200)
        self.assertEqual(wacht[-1], True)
        self.assertEqual(frage("/api/testmeldung", b"{}", Cookie=keks, **{"X-Stromwaechter": "1"})[0], 200)
        self.assertEqual(gemeldet[-1][0], "Stromwächter")
        wacht.clear()
        handy.hintergrund()
        self.assertEqual(wacht, [True], "der Wecker holt eine verweigerte Überwachung nach")


class QuellenTest(unittest.TestCase):
    def test_energy_charts_viertelstunden_und_stunden(self):
        self.assertEqual(quellen.preise_energy_charts({"unix_seconds": [0, 900], "price": [100, None]}), {0: 10.0})
        self.assertEqual(len(quellen.preise_energy_charts({"unix_seconds": [0, 3600], "price": [100, 50]})), 8)

    def test_awattar(self):
        roh = {"data": [{"start_timestamp": 0, "end_timestamp": 3600000, "marketprice": 85.5, "unit": "Eur/MWh"}]}
        self.assertEqual(quellen.preise_awattar(roh), {0: 8.55, 900: 8.55, 1800: 8.55, 2700: 8.55})

    def test_reihenfolge_und_ausfall_der_preisquellen(self):
        original = quellen.hole_json
        self.addCleanup(lambda: setattr(quellen, "hole_json", original))
        a = tagesanfang(ts("2027-02-01 12:00"))
        gefragt, kaputt = [], set()

        def falsch(url):
            name = "aw" if "awattar" in url else "ec"
            gefragt.append(name)
            if name in kaputt:
                raise OSError("aus")
            return ({"data": [{"start_timestamp": a * 1000, "end_timestamp": (a + 3600) * 1000, "marketprice": 50}]}
                    if name == "aw" else {"unix_seconds": [a, a + 900], "price": [50, 60]})
        quellen.hole_json = falsch
        self.assertEqual(quellen.hole_preise(a, a + 86400, 60)[1], "aWATTar")
        self.assertEqual(quellen.hole_preise(a, a + 86400, 15)[1], "energy-charts.info")
        self.assertEqual(gefragt, ["aw", "ec"])
        kaputt.add("aw")
        self.assertEqual(quellen.hole_preise(a, a + 86400, 60)[1], "energy-charts.info")
        kaputt.add("ec")
        with self.assertRaisesRegex(RuntimeError, "aWATTar: keine Verbindung; energy-charts.info: keine Verbindung"):
            quellen.hole_preise(a, a + 86400, 60)

    def test_pv_zeitstempel_ist_intervallende(self):
        roh = {"minutely_15": {"time": [900], "global_tilted_irradiance": [1000], "temperature_2m": [-5]}}
        self.assertEqual(quellen.pv_leistung(roh, {"kwp": 10}, 0.85), {0: 8.5})


class ZeitTest(unittest.TestCase):
    def test_naechste_uhrzeit(self):
        self.assertEqual(naechste_uhrzeit(ts("2027-02-01 08:00"), "07:00"), ts("2027-02-02 07:00"))
        self.assertEqual(naechste_uhrzeit(ts("2027-03-27 20:00"), "07:00"), ts("2027-03-28 07:00"))

    def test_zeitumstellung_hat_23_stunden(self):
        t = ts("2027-03-28 12:00")
        self.assertEqual(tagesanfang(t, 1) - tagesanfang(t), 23 * 3600)


class EinstellungenTest(unittest.TestCase):
    def test_grenzen_und_token(self):
        for falsch in ({"tarifart": "x"}, {"breite": 10}, {"auto": {"fertig_bis": "25:00"}}, {"netzbereich": "bayern"},
                       {"zaehler": {"art": "frei", "adresse": "file:///etc/passwd"}}, {"melden": {"thema": "a b"}}):
            with self.assertRaises(einstellungen.Ungueltig, msg=str(falsch)):
                einstellungen.pruefe(falsch)
        alt = einstellungen.pruefe({"zaehler": {"token": "geheim"}})
        im_browser = einstellungen.fuer_browser(alt)
        self.assertNotIn("geheim", json.dumps(im_browser))
        self.assertEqual(einstellungen.pruefe(im_browser, alt)["zaehler"]["token"], "geheim")


class SucheTest(unittest.TestCase):
    """Nachgebaute Geräte auf 127.0.0.x, die App selbst sitzt auf 127.0.0.1."""

    def geraet(self, ip, port, seiten):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                b = seiten.get(self.path)
                self.send_response(200 if b is not None else 404)
                self.end_headers()
                self.wfile.write(json.dumps(b).encode() if b is not None else b"<html>")

            def log_message(self, *a):
                pass
        s = ThreadingHTTPServer((ip, port), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return s.server_port

    def fronius(self, **site):
        return {"/solar_api/GetAPIVersion.cgi": {"APIVersion": 1, "BaseURL": "/solar_api/v1/"},
                "/solar_api/v1/GetPowerFlowRealtimeData.fcgi": {"Body": {"Data": {"Site": site}}}}

    def test_findet_fronius_und_nur_den(self):
        port = self.geraet("127.0.0.20", 0, {})                                  # irgendein Router
        self.geraet("127.0.0.30", port, self.fronius(P_Grid=None, P_PV=None))    # ohne Smart Meter
        self.geraet("127.0.0.77", port, self.fronius(P_Grid=-3100.5, P_PV=4200))
        funde = suche.suche("127.0.0.1", port=port)
        self.assertEqual([f["adresse"] for f in funde], [f"http://127.0.0.77:{port}", f"http://127.0.0.30:{port}"])
        self.assertEqual((funde[0]["netz_w"], funde[0]["pv_w"], funde[0]["fehler"]), (-3100.5, 4200.0, None))
        self.assertIn("Smart Meter", funde[1]["fehler"])

    def test_nachts_ohne_pv_wert(self):
        port = self.geraet("127.0.0.77", 0, self.fronius(P_Grid=420, P_PV=None))
        self.assertEqual(zaehler.lies_live({"art": "fronius", "adresse": f"http://127.0.0.77:{port}"}),
                         {"netz_w": 420.0, "pv_w": 0.0})

    def test_ohne_wlan_keine_suche(self):
        for adresse in ("", "84.115.3.4"):
            with self.assertRaisesRegex(ValueError, "WLAN"):
                suche.suche(adresse)

    def test_adresse_ohne_http(self):
        e = einstellungen.pruefe({"zaehler": {"art": "fronius", "adresse": " 192.168.0.5 "}})
        self.assertEqual(e["zaehler"]["adresse"], "http://192.168.0.5")
        with self.assertRaisesRegex(ValueError, "Adresse"):
            einstellungen.pruefe({"zaehler": {"art": "fronius", "adresse": ""}})


class AmpelTest(unittest.TestCase):
    def stufe(self, jetzt, tagespreise):
        d = Dienst.__new__(Dienst)
        return d._jetzt(Slot(0, jetzt, 5, 0, 0.3), tagespreise)["stufe"]

    def test_hoechstpreis_ist_nie_guenstig(self):
        flach_mit_delle = [30.9] * 87 + [15.3] * 9
        self.assertEqual(self.stufe(30.9, flach_mit_delle), "teuer")
        self.assertEqual(self.stufe(15.3, flach_mit_delle), "guenstig")

    def test_tiefstpreis_ist_nie_teuer(self):
        flach_mit_spitze = [12] * 90 + [50] * 6
        self.assertEqual(self.stufe(12, flach_mit_spitze), "guenstig")
        self.assertEqual(self.stufe(50, flach_mit_spitze), "teuer")

    def test_gewoehnlicher_tag(self):
        tag = list(range(10, 34))
        self.assertEqual([self.stufe(p, tag) for p in (10, 15, 21, 29, 33)],
                         ["guenstig", "guenstig", "mittel", "teuer", "teuer"])
        self.assertEqual(self.stufe(20, [20, 21]), "gleich")


class GrundTest(unittest.TestCase):
    def test_verstaendliche_fehler(self):
        import socket
        import ssl
        netz = urllib.error.URLError
        for ex, text in [(netz(socket.gaierror(7, "x")), "Internetverbindung"), (netz(TimeoutError()), "keine Antwort"),
                         (netz(ssl.SSLCertVerificationError("x")), "sichere Verbindung"), (ConnectionRefusedError(), "abgelehnt"),
                         (urllib.error.HTTPError("u", 429, "x", {}, None), "zu viele"), (ValueError("Feld fehlt"), "Feld fehlt")]:
            self.assertIn(text, quellen.grund(ex))


class DienstTest(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.t = ts("2027-02-01 11:00")
        self.post = []
        ablage = einstellungen.Ablage(self.ordner.name)
        self.d = Dienst(ablage, Speicher(":memory:"), lambda: self.t, lambda *a: self.post.append(a))
        self.setze(eingerichtet=True, netzbereich="niederoesterreich")
        self.preise(heute=True)

    def setze(self, **neu):
        self.d.uebernehme(einstellungen.pruefe(neu, self.d.e))

    def preise(self, heute=False, morgen=False, tal=(12, 15)):
        p = {}
        for plus, ja in ((0, heute), (1, morgen)):
            a = tagesanfang(self.t, plus)
            if ja:
                p |= {a + i * VIERTEL: (4 if tal[0] * 4 <= i < tal[1] * 4 else 20) for i in range(96)}
        self.d.sp.preise_speichern(p)
        self.d._plan = (0, None)

    def test_messung_geht_in_den_plan_ein(self):
        """Scheint die Sonne stärker als erwartet, heißt die beste Zeit „jetzt“."""
        self.d._plan = (0, None)
        vorher = self.d.plan()["geraete"][0]["tage"][0]["start"]
        self.assertGreater(vorher, self.t)
        self.d.live = {"ts": self.t, "netz_w": -6000, "pv_w": 7000}
        self.d._plan = (0, None)
        nachher = self.d.plan()["geraete"][0]["tage"][0]["start"]
        self.assertLessEqual(nachher, self.t)
        self.d.live["ts"] -= 600  # veraltete Messung zählt nicht
        self.d._plan = (0, None)
        self.assertEqual(self.d.plan()["geraete"][0]["tage"][0]["start"], vorher)

    def test_geraetemeldung_genau_einmal_zur_besten_zeit(self):
        self.d.pruefe_meldungen()
        self.assertEqual(self.post, [])
        for self.t in range(ts("2027-02-01 11:30"), ts("2027-02-01 21:00"), 300):
            self.d.pruefe_meldungen()
        self.assertEqual([p[0] for p in self.post if "Wasch" in p[0]], ["Jetzt Waschmaschine einschalten"])
        self.assertIn("12:00", self.post[0][1])

    def test_abends_kein_falscher_bestwert(self):
        for self.t in range(ts("2027-02-01 17:00"), ts("2027-02-01 21:00"), 300):
            self.d.pruefe_meldungen()
        self.assertFalse([p for p in self.post if "Wasch" in p[0]])

    def test_vorschau_und_nachtladung(self):
        self.preise(heute=True, tal=(8, 10))
        self.preise(morgen=True, tal=(1, 4))
        self.t = ts("2027-02-01 14:10")
        self.d.pruefe_meldungen()
        self.assertEqual([p[0] for p in self.post], ["Beste Stromzeiten für morgen"])
        self.t = ts("2027-02-01 20:35")
        self.d.pruefe_meldungen()
        self.assertEqual(self.post[-1][0], "Auto heute Nacht laden")
        self.assertIn("01:", self.post[-1][1])
        n = len(self.post)
        self.t = ts("2027-02-02 01:05")
        self.d.pruefe_meldungen()
        self.assertEqual(len(self.post), n, "nachts ist Ruhe")

    def test_ohne_einrichtung_keine_meldung(self):
        self.setze(eingerichtet=False)
        self.t = ts("2027-02-01 12:05")
        self.d.pruefe_meldungen()
        self.assertEqual(self.post, [])

    def test_spitzenwarnung_auch_nachts_und_mit_sperre(self):
        self.t = ts("2027-02-01 23:00")
        for i in range(0, 1500, 10):
            self.t = ts("2027-02-01 23:00") + i
            self.d.live = {"ts": self.t, "netz_w": 9000, "pv_w": None}
            self.d.viertel.dazu(self.t, 9000)
            self.d._melde_spitze(self.t)
        self.assertEqual(len(self.post), 1)
        self.assertIn("9,0 kW", self.post[0][1])

    def test_keine_warnung_unter_bestehender_monatsspitze(self):
        self.d.sp.viertel_speichern([(ts("2027-02-01 08:00"), 2.5, 0, None, "csv")])
        for i in range(0, 800, 10):
            self.t = ts("2027-02-01 23:00") + i
            self.d.live = {"ts": self.t, "netz_w": 9000, "pv_w": None}
            self.d.viertel.dazu(self.t, 9000)
            self.d._melde_spitze(self.t)
        self.assertEqual(self.post, [])

    def test_fehlende_preise_sind_als_schaetzung_markiert(self):
        p = self.d.plan()
        morgen = [s for s in p["slots"] if s["start"] >= tagesanfang(self.t, 1)]
        self.assertTrue(morgen and all(s["geschaetzt"] for s in morgen))
        self.assertEqual(p["bekannt_bis"], tagesanfang(self.t, 1))

    def test_ganz_ohne_daten_kein_absturz(self):
        self.d.sp.db.execute("DELETE FROM preis")
        self.d._plan = (0, None)
        s = self.d.status()
        self.assertIsNone(s["plan"]["jetzt"])
        self.assertIsNone(s["plan"]["auto"]["plan"])
        self.d.pruefe_meldungen()

    def test_auto_unterwegs(self):
        self.setze(auto={"weg_von": "07:00", "weg_bis": "17:00", "kwh": 5, "fertig_bis": "22:00"})
        self.assertGreaterEqual(self.d.plan()["auto"]["plan"]["start"], ts("2027-02-01 17:00"))

    def test_preisquelle_wird_bei_ausfall_wiederholt(self):
        aufrufe = []
        original = quellen.hole_preise, quellen.hole_pv
        self.addCleanup(lambda: (setattr(quellen, "hole_preise", original[0]), setattr(quellen, "hole_pv", original[1])))

        def kaputt(*a):
            aufrufe.append(self.t)
            raise RuntimeError("offline")
        quellen.hole_preise, quellen.hole_pv = kaputt, lambda e: {}
        self.t = ts("2027-02-01 13:30")
        for _ in range(5):
            self.d.hole_daten()
        self.assertEqual(len(aufrufe), 1)
        self.assertIn("offline", self.d.fehler["preise"])
        self.t += 601
        self.d.hole_daten()
        self.assertEqual(len(aufrufe), 2)

    def test_http_schnittstelle(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), macht_handler(self.d, False))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        basis = f"http://127.0.0.1:{server.server_port}"

        def post(pfad, daten, kopf=None):
            a = urllib.request.Request(basis + pfad, data=daten, headers=kopf if kopf is not None else {"X-Stromwaechter": "1"})
            try:
                with urllib.request.urlopen(a) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as ex:
                return ex.code, json.loads(ex.read())

        with urllib.request.urlopen(basis + "/api/status") as r:
            self.assertEqual(json.loads(r.read())["plan"]["tarif"]["netzbereich"], "Niederösterreich")
        self.assertEqual(post("/api/einstellungen", b"{}", {})[0], 403)
        self.assertEqual(post("/api/einstellungen", b'{"auto":{"kwh":33}}')[0], 200)
        self.assertEqual(self.d.e["auto"]["kwh"], 33)
        self.assertTrue(self.d.e["eingerichtet"])
        code, antwort = post("/api/einstellungen", b'{"breite":1}')
        self.assertEqual(code, 400)
        self.assertIn("Breitengrad", antwort["fehler"])
        csv = "Beginn;Verbrauch (kWh)\n" + "".join(f"15.01.2027 {h:02d}:{m:02d};0,5\n" for h in range(4) for m in (0, 15, 30, 45))
        self.assertEqual(post("/api/import", csv.encode("cp1252"))[1]["anzahl"], 16)
        self.assertAlmostEqual(self.d.plan()["spitzen"]["monate"][0]["kw"], 2.0)
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(basis + "/../app.py")


if __name__ == "__main__":
    unittest.main()
