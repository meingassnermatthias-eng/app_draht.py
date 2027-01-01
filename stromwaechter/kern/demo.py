"""Erfundene Beispieldaten zum Ausprobieren ohne Internet und ohne Zähler (--demo)."""
import math
import random
import threading

from .einstellungen import pruefe
from .wattpilot import AN, uebersicht
from .zeit import VIERTEL, lokal, tagesanfang, viertel_start


class Demobox:
    """Spielt einen Wattpilot mit angestecktem Auto."""

    def __init__(self, uhr):
        self.uhr, self.seit, self.fehler, self.stopp = uhr, uhr(), None, threading.Event()
        self.w = {"car": 4, "amp": 16, "ama": 16, "wh": 0, "eto": 1076098, "lmo": 4, "frc": 0}

    def stand(self):
        t, self.seit = self.uhr() - self.seit, self.uhr()
        laedt = self.w["frc"] == AN
        kw = self.w["amp"] * .69 if laedt else 0
        self.w |= {"car": 2 if laedt else 4, "wh": self.w["wh"] + kw * t / 3.6}
        self.w["nrg"] = [232, 231, 233, 0] + [self.w["amp"] * laedt] * 3 + [kw * 333] * 3 + [0, kw * 1000]
        return uebersicht(self.w)

    def befehl(self, *werte):
        self.stand()
        self.w |= dict(werte)
        return self.stand()

    def verbunden(self):
        return True

    def gebraucht(self, sofort=False):
        pass

    def starte(self):
        pass


def fuelle(dienst):
    jetzt = dienst.jetzt()
    zufall = random.Random(7)
    preise, pv = {}, {}
    for t in range(tagesanfang(jetzt, -1), tagesanfang(jetzt, 2), VIERTEL):
        h = lokal(t).hour + lokal(t).minute / 60
        morgens, abends = math.exp(-((h - 8) / 1.6) ** 2), math.exp(-((h - 18.5) / 2) ** 2)
        mittags = math.exp(-((h - 12.8) / 2.6) ** 2)
        preise[t] = round(8 + 6 * morgens + 11 * abends - 6.5 * mittags + zufall.uniform(-.7, .7), 2)
        wolken = .75 + .25 * math.sin(t / 2900)
        pv[str(t)] = round(max(0.0, 13 * math.exp(-((h - 12.7) / 2.5) ** 2) * wolken - .4), 2)
    dienst.sp.preise_speichern(preise)
    dienst.sp.merke("pv", pv, jetzt)
    dienst.preisquelle = "Demo-Daten"
    zeilen = []
    for t in range(tagesanfang(jetzt, -75), viertel_start(jetzt), VIERTEL):
        h = lokal(t).hour + lokal(t).minute / 60
        haus = .35 + 1.1 * math.exp(-((h - 19) / 2.2) ** 2) + .6 * math.exp(-((h - 7) / 1.2) ** 2)
        haus += zufall.expovariate(1.8) * (.5 if h < 6 else 1)
        sonne = max(0.0, 9 * zufall.uniform(.3, 1) * math.exp(-((h - 12.7) / 2.3) ** 2) - .3)
        if lokal(t).day % 9 == 4 and 18 <= h < 20:
            haus += 7.4  # Auto am Abend angesteckt
        netz = haus - sonne
        zeilen.append((t, max(0, netz) / 4, max(0, -netz) / 4, sonne / 4, "demo"))
    dienst.sp.viertel_speichern(zeilen)

    demobox = Demobox(dienst.jetzt)
    dienst.wallbox = demobox
    dienst.e = pruefe({"wallbox": {"art": "wattpilot", "adresse": "http://192.168.0.60", "seriennr": "12345678", "name": "Wattpilot",
                                   "schluessel": "demo", "automatik": True},
                       "zaehler": {"art": "fronius", "adresse": "http://192.168.0.50"}}, dienst.e)

    def zaehler():
        t = dienst.jetzt()
        sonne = pv.get(str(viertel_start(t)), 0.0) * 1000
        auto = demobox.stand()["kw"] * 1000
        haus = 1400 + 500 * math.sin(t / 40) + auto
        heute = sum(v for k, v in pv.items() if tagesanfang(t) <= int(k) < t) * 250
        dienst.live = {"ts": t, "netz_w": haus - sonne, "pv_w": sonne, "haus_w": haus, "auto_w": auto, "heute_wh": heute, "jahr_wh": 15.01e6,
                       "gesamt_wh": 61.2e6, "autarkie": min(100, 100 * sonne / haus), "eigen": min(100, 100 * haus / sonne) if sonne else None}
        dienst.viertel.dazu(t, haus - sonne, sonne)

    def anlage():
        t, l = dienst.jetzt(), dienst.live or {}
        w = l.get("pv_w") or 0
        teile = [(.42, 1), (.27, 2), (.31, 3)]
        return {"wechselrichter": [{"name": "Dach", "zustand": "läuft" if w else "schläft", "meldung": None, "w": w, "max_w": 19400,
                                    "heute_wh": l.get("heute_wh"), "jahr_wh": 15.01e6, "gesamt_wh": 61.2e6, "dc_v": 612.0 if w else None,
                                    "dc_a": w / 590 if w else None, "ac_v": 233.0, "ac_a": w / 690, "hz": 50.01, "akku_prozent": None}],
                "zaehler": {"phasen": [{"w": l.get("netz_w", 0) * a + 300 * (p - 2), "v": 231.0 + p, "a": None} for a, p in teile],
                            "bezug_wh": 9.1e6, "lieferung_wh": 41.3e6, "hz": 50.01},
                "verlauf": [[int(k), v] for k, v in pv.items() if tagesanfang(t) <= int(k) < viertel_start(t)]}

    dienst.anlage = anlage
    dienst.frage_zaehler = zaehler
    dienst.hole_daten = lambda: None
    dienst._senden = lambda titel, text, *_: print(f"[Meldung] {titel}: {text}")
