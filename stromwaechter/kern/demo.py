"""Erfundene Beispieldaten zum Ausprobieren ohne Internet und ohne Zähler (--demo)."""
import math
import random

from .zeit import VIERTEL, lokal, tagesanfang, viertel_start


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

    def zaehler():
        t = dienst.jetzt()
        sonne = pv.get(str(viertel_start(t)), 0.0) * 1000
        netz = 1400 + 500 * math.sin(t / 40) - sonne
        dienst.live = {"ts": t, "netz_w": netz, "pv_w": sonne}
        dienst.viertel.dazu(t, netz, sonne)

    dienst.frage_zaehler = zaehler
    dienst.hole_daten = lambda: None
    dienst._senden = lambda titel, text, *_: print(f"[Meldung] {titel}: {text}")
