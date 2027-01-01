"""Verbindet alles: Daten holen, planen, Zähler abfragen, Meldungen verschicken."""
import bisect
import copy
import json
import logging
import math
import threading
import time
import urllib.request

from . import planer, quellen, suche, zaehler
from .einstellungen import fuer_browser
from .tarif import NETZBEREICHE, Tarif, snap_aktiv, winap_aktiv
from .zeit import (DT, VIERTEL, im_fenster, lokal, minuten, monat, naechste_uhrzeit, tag, tagesanfang,
                   tagesminute, uhr, viertel_start)

log = logging.getLogger("stromwaechter")

# Typischer Tagesverlauf eines Haushalts (Stundenwerte, relativ), bis eigene Messwerte da sind.
TAGESGANG = [.55, .48, .44, .43, .44, .52, .85, 1.15, 1.1, 1.0, 1.0, 1.15, 1.3, 1.1, .95, .95, 1.05,
             1.35, 1.65, 1.7, 1.55, 1.3, 1.0, .72]


def euro(ct):
    return f"{ct / 100:.2f} €".replace(".", ",")


def zahl(x, stellen=1):
    return f"{x:.{stellen}f}".replace(".", ",")


class Dienst:
    def __init__(self, ablage, speicher, uhr_fn=time.time, senden=None, nativ=False):
        self.ablage, self.sp, self.jetzt = ablage, speicher, uhr_fn
        self.e = ablage.laden()
        self._senden = senden or self._ntfy
        self.viertel = zaehler.Viertelstunde()
        self.live, self.fehler, self.preisquelle = None, {}, None
        self.nativ = nativ  # Meldungen gehen direkt an Android statt über ntfy
        self.nach_aenderung = lambda e: None
        self.eigene_adresse = suche.eigene_adresse  # Am Handy weiß Android besser, was das WLAN ist
        self.schloss, self.meldeschloss = threading.RLock(), threading.Lock()
        self._plan = (0, None)
        self._naechster_preisversuch = self._naechster_wetterversuch = 0
        self.stopp = threading.Event()

    # --- Daten ----------------------------------------------------------------
    def uebernehme(self, e):
        with self.schloss:
            if e["zaehler"] != self.e["zaehler"]:
                self.viertel, self.live = zaehler.Viertelstunde(), None
                self.fehler.pop("zaehler", None)
            if e["preisraster"] != self.e["preisraster"]:
                self.sp.preise_loeschen()
                self._naechster_preisversuch = 0
            pv_neu = any(e[k] != self.e[k] for k in ("pv_flaechen", "breite", "laenge", "pv_wr_kw",
                                                     "pv_wirkungsgrad"))
            self.ablage.speichern(e)
            self.e = e
            self._plan = (0, None)
            if pv_neu:
                self._naechster_wetterversuch = 0
                self.sp.merke("pv", None, 0)
        self.nach_aenderung(e)

    def hole_daten(self):
        jetzt = self.jetzt()
        heute, morgen, uebermorgen = (tagesanfang(jetzt, i) for i in (0, 1, 2))
        if jetzt >= self._naechster_preisversuch:
            habe = self.sp.preise(heute, uebermorgen)
            fehlt_heute = not all(t in habe for t in range(heute, morgen, VIERTEL))
            fehlt_morgen = tagesminute(jetzt) >= 13 * 60 and not all(
                t in habe for t in range(morgen, uebermorgen, VIERTEL))
            if fehlt_heute or fehlt_morgen:
                # Ab 13 Uhr alle 10 Minuten nachsehen, bis die Preise für morgen da sind.
                self._naechster_preisversuch = jetzt + 600
                try:
                    preise, self.preisquelle = quellen.hole_preise(heute, uebermorgen, self.e["preisraster"])
                    self.sp.preise_speichern(preise)
                    self.fehler.pop("preise", None)
                    self._plan = (0, None)
                except Exception as ex:
                    self.fehler["preise"] = f"Börsenpreise nicht erreichbar ({quellen.grund(ex)})"
                    log.warning("%s [%r]", self.fehler["preise"], ex)
        stand, _ = self.sp.merker("pv")
        if jetzt >= self._naechster_wetterversuch and jetzt - stand > 3600:
            self._naechster_wetterversuch = jetzt + 600
            try:
                pv = quellen.hole_pv(self.e)
                self.sp.merke("pv", {str(t): round(kw, 3) for t, kw in pv.items()}, jetzt)
                self.fehler.pop("wetter", None)
                self._plan = (0, None)
            except Exception as ex:
                self.fehler["wetter"] = f"Sonnenprognose nicht erreichbar ({quellen.grund(ex)}). Die Pläne rechnen ohne neue Sonnendaten."
                log.warning("%s [%r]", self.fehler["wetter"], ex)

    def frage_zaehler(self):
        e = self.e
        if e["zaehler"]["art"] == "aus":
            return
        try:
            w = zaehler.lies_live(e["zaehler"])
        except Exception as ex:
            self.fehler["zaehler"] = f"Zähler nicht lesbar ({quellen.grund(ex)})"
            self.live = None
            return
        jetzt = self.jetzt()
        with self.schloss:
            self.fehler.pop("zaehler", None)
            self.live = {"ts": jetzt, **w}
            fertig = self.viertel.dazu(jetzt, w["netz_w"], w["pv_w"])
        if fertig:
            self.sp.viertel_speichern([fertig])
            self._plan = (0, None)

    # --- Zeitachse ------------------------------------------------------------
    def last_kw(self, ts, profil):
        if profil:
            return profil[tagesminute(ts) // 15]
        faktor = {5: .97, 6: 1.03}.get(lokal(ts).weekday(), 1.0)
        return self.e["jahresverbrauch_kwh"] / 8760 * TAGESGANG[lokal(ts).hour] * faktor

    def slots(self, von, bis, tarif):
        """Viertelstunden von–bis. Fehlende Preise werden mit dem Vortag geschätzt."""
        spot = self.sp.preise(tagesanfang(von, -1), bis)
        if self.e["preisraster"] == 60:
            stunden = {}
            for t, p in spot.items():
                stunden.setdefault(t // 3600, []).append(p)
            spot = {t: sum(stunden[t // 3600]) / len(stunden[t // 3600]) for t in spot}
        pv = {int(t): kw for t, kw in (self.sp.merker("pv")[1] or {}).items()}
        profil = self.sp.lastprofil(self.jetzt())
        fix = self.e["tarifart"] == "fix"
        out = []
        for t in range(viertel_start(von), bis, VIERTEL):
            preis, geschaetzt = spot.get(t), False
            if preis is None and not fix:
                preis, geschaetzt = spot.get(t - 86400), True
                if preis is None:
                    continue
            out.append(planer.Slot(t, tarif.brutto(t, preis or 0.0), self.e["einspeise_ct"],
                                   pv.get(t, 0.0), self.last_kw(t, profil), geschaetzt))
        return out

    # --- Planung --------------------------------------------------------------
    def plan(self):
        with self.schloss:
            jetzt = self.jetzt()
            stand, p = self._plan
            if p is None or jetzt - stand > 60 or viertel_start(jetzt) != viertel_start(stand):
                p = self._berechne(jetzt)
                self._plan = (jetzt, p)
            return p

    def _berechne(self, jetzt):
        e, tarif = self.e, Tarif(self.e)
        start = viertel_start(jetzt)
        heute, morgen, uebermorgen = (tagesanfang(jetzt, i) for i in (0, 1, 2))
        alle = self.slots(heute, uebermorgen, tarif)
        tage = {n: sorted(s.netz_ct for s in alle if a <= s.start < b)
                for n, a, b in ((0, heute, morgen), (1, morgen, uebermorgen))}
        spitzen = self.sp.monatsspitzen()
        spitze = planer.Spitze(tarif, {m: s["kw"] for m, s in spitzen.items()}, e["grundspitze_kw"])
        bekannt_bis = max((s.start + VIERTEL for s in alle if not s.geschaetzt), default=None)

        # Geräte: bester Start heute und morgen, dazu der Vergleich mit „jetzt einschalten“.
        # Die Geräte laufen meist nicht gleichzeitig, daher wird die bestplatzierte
        # Belegung des laufenden Plans für die weiteren Geräte mitgerechnet.
        zukunft = [s for s in copy.deepcopy(alle) if s.start >= start]
        self._messung_einrechnen(zukunft, jetzt, prognose_da=any(s.pv_kw > 0 for s in alle if s.start < morgen))
        geraete = []
        for g in e["geraete"]:
            profil = planer.geraete_profil(g["kwh"], g["dauer_min"], g["heizt"])
            zeile = {"id": g["id"], "name": g["name"], "kwh": g["kwh"], "dauer_min": g["dauer_min"], "tage": []}
            for name, a, b in (("heute", heute, morgen), ("morgen", morgen, uebermorgen)):
                def erlaubt(s, ende, a=a, b=b, g=g):
                    return (a <= s < b and ende <= b
                            and tagesminute(s) >= minuten(g["von"])
                            and (ende == b or tagesminute(ende) <= minuten(g["bis"])))
                p = planer.plane_geraet(zukunft, profil, erlaubt, spitze)
                if p:
                    zeile["tage"].append({"tag": name, **p})
            jetzt_slots = zukunft[:len(profil)]
            if len(jetzt_slots) == len(profil):
                zeile["jetzt_ct"] = planer._bewerte(list(zip(jetzt_slots, profil)), spitze)
            # Bestwert über den ganzen Tag: Abends soll „günstigste Zeit“ nicht gemeldet
            # werden, nur weil vom Tag nichts Besseres mehr übrig ist.
            ganz = planer.plane_geraet([s for s in alle if s.start < morgen], profil,
                                       lambda s, ende, g=g: tagesminute(s) >= minuten(g["von"])
                                       and (ende == morgen or tagesminute(ende) <= minuten(g["bis"])), spitze)
            zeile["tagesbestes_ct"] = ganz["kosten_ct"] if ganz else None
            for p in zeile["tage"]:
                planer.verbuche(zukunft, p)
            geraete.append(zeile)

        auto = self._plane_auto(jetzt, zukunft, spitze) if e["auto"]["aktiv"] else None
        aktuell = next((s for s in alle if s.start == start), None)
        return {
            "slots": [{"start": s.start, "netz_ct": round(s.netz_ct, 2), "pv_kw": round(s.pv_kw, 2),
                       "last_kw": round(s.last_kw, 2), "geschaetzt": s.geschaetzt,
                       "stufe": self._stufe(s.netz_ct, s.ueberschuss_kw, tage[s.start >= morgen]),
                       "billig": self._stufe(s.netz_ct, 0, tage[s.start >= morgen]) == "guenstig",
                       "netz_rabatt": e["viertelstunden_optin"] and (snap_aktiv(s.start) or winap_aktiv(s.start))}
                      for s in alle],
            "bekannt_bis": bekannt_bis, "geraete": geraete, "auto": auto,
            "jetzt_daten": (aktuell, tage[0]), "spitzen": self._spitzen(spitzen, tarif, jetzt),
            "tarif": self._tarif_info(tarif, jetzt),
        }

    def _messung_einrechnen(self, zukunft, jetzt, prognose_da):
        """Gleicht die PV-Prognose der nächsten Stunden an das an, was gerade vom Dach kommt."""
        live = self.live
        if not zukunft or not live or live["pv_w"] is None or jetzt - live["ts"] >= 120:
            return
        ist, soll = max(0.0, live["pv_w"] / 1000), zukunft[0].pv_kw
        if prognose_da:  # Verhältnis, damit nach Sonnenuntergang nichts dazukommt
            faktor = min(3.0, ist / soll) if soll > 0.3 else 1.0
            for i, s in enumerate(zukunft[:12]):
                s.pv_kw *= 1 + (faktor - 1) * (1 - i / 12)
        else:  # ohne Prognose nur vorsichtig für die nächste Stunde
            for i, s in enumerate(zukunft[:4]):
                s.pv_kw = ist * (1 - i / 4)

    def _jetzt(self, slot, netz_heute, live=None):
        """Ampel für jetzt. Ein echter Messwert zählt mehr als die Wetterprognose."""
        if slot is None:
            return None
        ueberschuss = max(0.0, -live["netz_w"] / 1000) if live else slot.ueberschuss_kw
        sortiert = sorted(netz_heute)
        return {"netz_ct": slot.netz_ct, "ueberschuss_kw": ueberschuss, "gemessen": bool(live),
                "stufe": self._stufe(slot.netz_ct, ueberschuss, sortiert),
                "min_ct": sortiert[0], "max_ct": sortiert[-1]}

    @staticmethod
    def _stufe(ct, ueberschuss, sortiert):
        """Ordnet einen Preis unter die aufsteigend sortierten Preise desselben Tages ein."""
        if ueberschuss >= 1.0:
            return "sonne"
        spanne = sortiert[-1] - sortiert[0]
        if spanne < 2:
            return "gleich"
        unter = bisect.bisect_left(sortiert, ct - 0.05) / len(sortiert)
        lage = (ct - sortiert[0]) / spanne  # 0 = Tagestief, 1 = Tageshoch
        # Der Rang allein reicht nicht: Kosten fast alle Stunden gleich viel, läge auch
        # der Höchstpreis unter den billigsten 30 %.
        if lage < 0.1 or unter < 0.3 and lage < 0.5:
            return "guenstig"
        return "teuer" if lage > 0.9 or unter >= 0.7 and lage > 0.5 else "mittel"

    def _plane_auto(self, jetzt, zukunft, spitze):
        a = self.e["auto"]
        fertig = naechste_uhrzeit(jetzt, a["fertig_bis"])
        info = {"kwh": a["kwh"], "fertig_bis": a["fertig_bis"], "fertig_ts": fertig, "plan": None, "jetzt_ct": None}
        if a["kwh"] <= 0:
            return info

        def daheim(s):
            return not (a["weg_von"] and a["weg_bis"] and lokal(s.start).weekday() < 5
                        and im_fenster(s.start, a["weg_von"], a["weg_bis"]))

        frei = [s for s in zukunft if s.start + VIERTEL <= fertig and daheim(s)]
        stufen = planer.ladestufen(a["phasen"], a["ampere_max"])
        plane = planer.plane_auto_flexibel if a["lade_art"] == "flexibel" else planer.plane_auto_durchgehend
        info["plan"] = plane(frei, a["kwh"], stufen, spitze, self.e["max_bezug_kw"])
        # Vergleich: sofort mit voller Leistung laden
        kw = stufen[-1][1]
        n = math.ceil(a["kwh"] / (kw * DT))
        if len(zukunft) >= n:
            profil = [kw] * (n - 1) + [(a["kwh"] - (n - 1) * kw * DT) / DT]
            info["jetzt_ct"] = planer._bewerte(list(zip(zukunft[:n], profil)), spitze)
        return info

    def _spitzen(self, spitzen, tarif, jetzt):
        zeilen = [{"monat": m, "kw": s["kw"], "start": s["start"], "kwh": s["kwh"],
                   "kosten_eur": tarif.lp_monatskosten(s["kw"])} for m, s in sorted(spitzen.items())][-13:]
        aktuell = spitzen.get(monat(jetzt))
        return {"monate": zeilen, "aktuell_kw": aktuell["kw"] if aktuell else None,
                "aktuell_start": aktuell["start"] if aktuell else None}

    def _tarif_info(self, t, jetzt):
        return {"art": self.e["tarifart"], "netzbereich": t.netz.get("name"), "stand": t.netz.get("stand"),
                "ap_ct": t.netz_ap(jetzt), "ap_geschaetzt": t.ap_geschaetzt(), "lp_ab": t.lp_ab,
                "lp_aktiv": t.lp_aktiv(jetzt), "lp_eur_kw": t.lp1, "lp_ueber10_eur_kw": t.lp2,
                "lp_geschaetzt": t.lp_geschaetzt}

    def status(self):
        p = self.plan()
        jetzt = self.jetzt()
        with self.schloss:
            live = None
            if self.live and jetzt - self.live["ts"] < 120:
                live = dict(self.live, prognose=self.viertel.prognose(jetzt))
        oeffentlich = {k: v for k, v in p.items() if k != "jetzt_daten"}
        oeffentlich["jetzt"] = self._jetzt(*p["jetzt_daten"], live)
        return {"jetzt_ts": jetzt, "plan": oeffentlich, "live": live,
                "fehler": dict(self.fehler), "preisquelle": self.preisquelle,
                "einstellungen": fuer_browser(self.e),
                "netzbereiche": {k: {"name": v["name"], "ap": v.get("ap"), "stand": v["stand"], "lp_ab": v["lp_ab"]}
                                 for k, v in NETZBEREICHE.items()}}

    # --- Meldungen ------------------------------------------------------------
    def _ntfy(self, titel, text, wichtig=3, zeichen=""):
        m = self.e["melden"]
        daten = {"topic": m["thema"], "title": titel, "message": text, "priority": wichtig}
        if zeichen:
            daten["tags"] = [zeichen]
        anfrage = urllib.request.Request(m["server"] + "/", data=json.dumps(daten).encode(), method="POST",
                                         headers={"Content-Type": "application/json", "User-Agent": quellen.AGENT})
        with urllib.request.urlopen(anfrage, timeout=15) as r:
            r.read()

    def melde(self, schluessel, titel, text, wichtig=3, zeichen="", sperre_s=None):
        """Schickt eine Meldung höchstens einmal je Schlüssel bzw. einmal je Sperrzeit."""
        if not self.e["eingerichtet"] or not (self.nativ or self.e["melden"]["thema"]):
            return False
        with self.meldeschloss:  # Hintergrund und Wecker dürfen nicht doppelt melden
            return self._melde(schluessel, titel, text, wichtig, zeichen, sperre_s)

    def _melde(self, schluessel, titel, text, wichtig, zeichen, sperre_s):
        name, jetzt = "m:" + schluessel, self.jetzt()
        zuletzt = self.sp.merker(name)[0]
        if zuletzt and (sperre_s is None or jetzt - zuletzt < sperre_s):
            return False
        try:
            self._senden(titel, text, wichtig, zeichen)
        except Exception as ex:
            self.fehler["melden"] = f"Meldung nicht zugestellt ({quellen.grund(ex)})"
            log.warning("%s [%r]", self.fehler["melden"], ex)
            return False
        self.fehler.pop("melden", None)
        self.sp.merke(name, titel, jetzt)
        return True

    def pruefe_meldungen(self):
        jetzt, m = self.jetzt(), self.e["melden"]
        ruhe = im_fenster(jetzt, m["ruhe_von"], m["ruhe_bis"])
        self._melde_spitze(jetzt)
        if ruhe:
            return
        p = self.plan()
        self._melde_vorschau(jetzt, p)
        self._melde_geraete(jetzt, p)
        self._melde_auto(jetzt, p)
        self._melde_ueberschuss(jetzt)

    def _melde_spitze(self, jetzt):
        m = self.e["melden"]
        if not m["spitze"] or not self.live:
            return
        with self.schloss:
            pr = self.viertel.prognose(jetzt)
            if not pr or pr["gemessen_s"] < 120 or pr["rest_s"] < 90:
                return
            bisher = self.sp.monatsspitzen().get(monat(jetzt), {}).get("kw", 0.0)
            grenze = max(bisher, m["spitze_ab_kw"])
            if pr["kw"] <= grenze + 0.1:
                return
            runter = self.viertel.erlaubt_kw(jetzt, grenze)
            akt = self.live["netz_w"] / 1000
        tarif = Tarif(self.e)
        mehr = tarif.lp_monatskosten(pr["kw"]) - tarif.lp_monatskosten(max(bisher, self.e["grundspitze_kw"]))
        text = (f"Bezug {zahl(akt)} kW. Die Viertelstunde bis {uhr(self.viertel.start + VIERTEL)} läuft auf "
                f"{zahl(pr['kw'])} kW zu (Grenze {zahl(grenze)} kW). Jetzt auf höchstens {zahl(runter)} kW senken, "
                "z. B. Auto drosseln oder Herd und Trockner nicht gleichzeitig.")
        if tarif.lp_aktiv(jetzt) and mehr > 0:
            text += f" Sonst rund {euro(mehr * 100)} mehr Leistungspreis in diesem Monat."
        self.melde("spitze", "Achtung, neue Stromspitze", text, 4, "warning", sperre_s=1800)

    def _geraet_text(self, g, p):
        t = f"{g['name']} {uhr(p['start'])} ({euro(p['kosten_ct'])}"
        if g.get("jetzt_ct") is not None and p["tag"] == "heute" and g["jetzt_ct"] - p["kosten_ct"] > 2:
            t += f" statt {euro(g['jetzt_ct'])} jetzt"
        return t + ")"

    def _melde_vorschau(self, jetzt, p):
        """Sobald die Preise für morgen da sind: die besten Zeiten auf einen Blick."""
        if not self.e["melden"]["tagesvorschau"] or tagesminute(jetzt) < 13 * 60:
            return
        if (p["bekannt_bis"] or 0) < tagesanfang(jetzt, 2):
            return
        zeilen = [self._geraet_text(g, t) for g in p["geraete"] for t in g["tage"] if t["tag"] == "morgen"]
        a = p["auto"]
        if a and a["plan"]:
            zeilen.append("Auto " + self._auto_text(a))
        if zeilen:
            self.melde("vorschau:" + tag(jetzt), "Beste Stromzeiten für morgen", "\n".join(zeilen), 3, "calendar")

    def _melde_geraete(self, jetzt, p):
        start = viertel_start(jetzt)
        for g in p["geraete"]:
            einst = next(x for x in self.e["geraete"] if x["id"] == g["id"])
            heute = next((t for t in g["tage"] if t["tag"] == "heute"), None)
            if not einst["melden"] or not heute or heute["start"] != start:
                continue
            best = g["tagesbestes_ct"]
            if best is not None and heute["kosten_ct"] > best * 1.15 + 3:
                continue
            # Nur melden, wenn es sich lohnt: morgen nicht deutlich billiger als jetzt.
            morgen = next((t for t in g["tage"] if t["tag"] == "morgen"), None)
            if morgen and not morgen["geschaetzt"] and morgen["kosten_ct"] < heute["kosten_ct"] * 0.75 - 2:
                continue
            quelle = f", davon {heute['pv_anteil'] * 100:.0f} % Sonnenstrom" if heute["pv_anteil"] >= 0.1 else ""
            self.melde(f"geraet:{g['id']}:{tag(jetzt)}", f"Jetzt {g['name']} einschalten",
                       f"Günstigste Zeit heute: {uhr(heute['start'])}–{uhr(heute['ende'])}, "
                       f"rund {euro(heute['kosten_ct'])}{quelle}.", 3, "electric_plug")

    def _auto_text(self, a):
        p = a["plan"]
        zeiten = ", ".join(f"{uhr(b['start'])}–{uhr(b['ende'])}" for b in p["bloecke"])
        staerke = f"{p['ampere']} A ({zahl(p['kw'])} kW)" if "ampere" in p else f"bis {zahl(p['kw'])} kW"
        t = f"{zeiten} mit {staerke}, {zahl(p['kwh'], 0)} kWh um {euro(p['kosten_ct'])}"
        if a["jetzt_ct"] is not None and a["jetzt_ct"] - p["kosten_ct"] > 20:
            t += f" (sofort: {euro(a['jetzt_ct'])})"
        return t

    def _melde_auto(self, jetzt, p):
        m, a = self.e["melden"], p["auto"]
        if not m["auto"] or not a or not a["plan"]:
            return
        plan, schluessel = a["plan"], f"auto:{tag(a['fertig_ts'])}"
        if plan["start"] == viertel_start(jetzt):
            self.melde(schluessel, "Jetzt Auto laden", self._auto_text(a), 3, "car")
        elif (im_fenster(plan["start"], m["ruhe_von"], m["ruhe_bis"]) and tagesminute(jetzt) >= minuten(m["abend"])
              and plan["start"] - jetzt < 12 * 3600):
            self.melde(schluessel, "Auto heute Nacht laden",
                       "Jetzt anstecken und Timer stellen: " + self._auto_text(a), 3, "car")

    def _melde_ueberschuss(self, jetzt):
        m = self.e["melden"]
        if not m["ueberschuss"]:
            return
        # Zwei volle Viertelstunden Überschuss, damit kurze Wolkenlücken nicht auslösen.
        letzte = [v for v in self.sp.viertel_seit(viertel_start(jetzt) - 2 * VIERTEL) if v[2] is not None]
        if len(letzte) < 2:
            return
        kw = min((lief - bezug) * 4 for _, bezug, lief, _ in letzte[:2])
        if kw >= m["ueberschuss_ab_kw"]:
            self.melde("ueberschuss", f"{zahl(kw)} kW Sonnenstrom übrig",
                       "Guter Moment für Auto, Waschmaschine oder Warmwasser.", 3, "sunny", sperre_s=3 * 3600)

    # --- Hintergrund ----------------------------------------------------------
    def starte(self):
        def zaehler_schleife():
            while not self.stopp.is_set():
                self.frage_zaehler()
                # Nicht erreichbar (z. B. Handy unterwegs): seltener nachfragen.
                self.stopp.wait(60 if "zaehler" in self.fehler else self.e["zaehler"]["intervall_s"])

        def haupt_schleife():
            while not self.stopp.is_set():
                try:
                    self.hole_daten()
                    self.pruefe_meldungen()
                    self.sp.aufraeumen(self.jetzt())
                except Exception:
                    log.exception("Fehler im Hintergrunddienst")
                self.stopp.wait(30)

        for f in (zaehler_schleife, haupt_schleife):
            threading.Thread(target=f, daemon=True).start()
