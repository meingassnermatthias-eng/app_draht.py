"""Einstellungen: Vorgaben, Prüfung und Speicherung als JSON-Datei."""
import copy
import json
import os
import re
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from .tarif import NETZBEREICHE

GEHEIM = "••••••"

VORGABE = {
    "eingerichtet": False,
    # Stromvertrag (netto), Vorgabe: aWATTar HOURLY
    "tarifart": "spot",            # spot | fix
    "fixpreis_ct": 12.0,
    "aufschlag_ct": 1.5,
    "aufschlag_prozent": 0.0,
    "preisraster": 60,             # 15 oder 60 Minuten, je nach Stromvertrag
    "einspeise_ct": 5.0,
    # Netz und Abgaben (netto). None = Wert des Netzbereichs verwenden
    "netzbereich": "",
    "viertelstunden_optin": True,
    "netz_ap_ct": None,
    "netz_verlust_ct": None,
    "lp_eur_kw": None,
    "lp_ab": "",
    "elektrizitaetsabgabe_ct": 1.5,
    "foerderbeitrag_ct": 0.0,      # 2027 ausgesetzt
    "gebrauchsabgabe_prozent": 0.0,
    # Haushalt
    "jahresverbrauch_kwh": 4500.0,  # ohne Auto
    "grundspitze_kw": 4.0,
    "max_bezug_kw": None,
    # PV
    "breite": 47.6,
    "laenge": 14.1,
    "pv_flaechen": [{"kwp": 19.4, "neigung": 30.0, "azimut": 0.0}],
    "pv_wr_kw": None,
    "pv_wirkungsgrad": 0.85,
    # Auto
    "auto": {"aktiv": True, "kwh": 20.0, "fertig_bis": "07:00", "phasen": 3, "ampere_max": 16,
             "lade_art": "durchgehend", "weg_von": "", "weg_bis": ""},
    # Geräte
    "geraete": [
        {"id": "waschen", "name": "Waschmaschine", "kwh": 1.0, "dauer_min": 120, "von": "07:00",
         "bis": "22:00", "heizt": True, "melden": True},
        {"id": "spueler", "name": "Geschirrspüler", "kwh": 0.9, "dauer_min": 150, "von": "06:00",
         "bis": "23:00", "heizt": True, "melden": False},
        {"id": "trockner", "name": "Wäschetrockner", "kwh": 1.5, "dauer_min": 120, "von": "07:00",
         "bis": "22:00", "heizt": False, "melden": False},
    ],
    # Smart Meter / Wechselrichter im Heimnetz
    "zaehler": {"art": "aus", "adresse": "", "kopfzeile": "", "token": "", "tls_pruefen": True,
                "pfad_bezug": "", "pfad_lieferung": "", "pfad_pv": "", "intervall_s": 10, "hintergrund": False},
    # Wallbox. Statt des Passworts liegt hier nur der daraus gerechnete Schlüssel.
    "wallbox": {"art": "aus", "adresse": "", "seriennr": "", "name": "", "schluessel": "", "automatik": False},
    # Meldungen
    "melden": {"server": "https://ntfy.sh", "thema": "", "ruhe_von": "22:00", "ruhe_bis": "06:30",
               "abend": "20:30", "tagesvorschau": True, "auto": True, "spitze": True,
               "spitze_ab_kw": 6.0, "ueberschuss": True, "ueberschuss_ab_kw": 3.0},
}

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class Ungueltig(ValueError):
    pass


def _zahl(name, wert, von, bis, leer=False):
    if leer and wert in (None, ""):
        return None
    try:
        z = float(wert)
    except (TypeError, ValueError):
        raise Ungueltig(f"{name}: bitte eine Zahl eingeben.") from None
    if not von <= z <= bis:
        raise Ungueltig(f"{name}: muss zwischen {von:g} und {bis:g} liegen.")
    return z


def _uhrzeit(name, wert, leer=False):
    if leer and not wert:
        return ""
    if not isinstance(wert, str) or not HHMM.match(wert):
        raise Ungueltig(f"{name}: bitte als HH:MM eingeben.")
    return wert


def _wahl(name, wert, erlaubt):
    if wert not in erlaubt:
        raise Ungueltig(f"{name}: unbekannter Wert.")
    return wert


def _url(name, wert):
    teile = urlsplit(wert)
    if teile.scheme not in ("http", "https") or not teile.hostname:
        raise Ungueltig(f"{name}: muss mit http:// oder https:// beginnen.")
    return wert.rstrip("/")


def pruefe(neu, alt=None):
    """Führt Eingaben mit den bisherigen Werten zusammen und prüft jedes Feld."""
    e = copy.deepcopy(VORGABE)
    for quelle in (alt or {}, neu):
        for k, v in quelle.items():
            if k not in VORGABE:
                continue
            if isinstance(VORGABE[k], dict):
                if not isinstance(v, dict):
                    raise Ungueltig(f"{k}: falsches Format.")
                for uk, uv in v.items():
                    if uk in VORGABE[k] and not (uk in ("token", "thema", "schluessel") and uv == GEHEIM):
                        e[k][uk] = uv
            else:
                e[k] = v
    for k in ("eingerichtet", "viertelstunden_optin"):
        e[k] = bool(e[k])
    _wahl("Tarifart", e["tarifart"], ("spot", "fix"))
    e["preisraster"] = _wahl("Preisraster", int(_zahl("Preisraster", e["preisraster"], 15, 60)), (15, 60))
    if e["netzbereich"]:
        _wahl("Netzbereich", e["netzbereich"], NETZBEREICHE)
    if e["lp_ab"] and not re.match(r"^20\d\d-(0[1-9]|1[0-2])-([0-2]\d|3[01])$", str(e["lp_ab"])):
        raise Ungueltig("Leistungspreis ab: bitte ein Datum angeben.")
    for k, name, von, bis, leer in (
        ("fixpreis_ct", "Fixpreis", 0, 100, False), ("aufschlag_ct", "Aufschlag ct", -5, 20, False),
        ("aufschlag_prozent", "Aufschlag %", 0, 50, False),
        ("einspeise_ct", "Einspeisetarif", -10, 60, False), ("netz_ap_ct", "Netz-Arbeitspreis", 0, 40, True),
        ("netz_verlust_ct", "Netzverlust", 0, 10, True), ("lp_eur_kw", "Leistungspreis", 0, 50, True),
        ("elektrizitaetsabgabe_ct", "Elektrizitätsabgabe", 0, 10, False),
        ("foerderbeitrag_ct", "Förderbeitrag", 0, 10, False),
        ("gebrauchsabgabe_prozent", "Gebrauchsabgabe", 0, 20, False),
        ("jahresverbrauch_kwh", "Jahresverbrauch", 100, 100000, False),
        ("grundspitze_kw", "Übliche Spitze", 0, 50, False), ("max_bezug_kw", "Maximaler Netzbezug", 1, 100, True),
        ("breite", "Breitengrad", 46, 49.5, False), ("laenge", "Längengrad", 9, 17.5, False),
        ("pv_wr_kw", "Wechselrichter", 0.3, 1000, True), ("pv_wirkungsgrad", "PV-Wirkungsgrad", 0.3, 1, False),
    ):
        e[k] = _zahl(name, e[k], von, bis, leer)

    flaechen = e["pv_flaechen"]
    if not isinstance(flaechen, list) or len(flaechen) > 6:
        raise Ungueltig("PV-Flächen: höchstens 6.")
    e["pv_flaechen"] = [{"kwp": _zahl("kWp", f.get("kwp"), 0, 1000),
                         "neigung": _zahl("Neigung", f.get("neigung"), 0, 90),
                         "azimut": _zahl("Ausrichtung", f.get("azimut"), -180, 180)} for f in flaechen]

    a = e["auto"]
    a["aktiv"] = bool(a["aktiv"])
    a["kwh"] = _zahl("Auto kWh", a["kwh"], 0, 200)
    a["fertig_bis"] = _uhrzeit("Auto fertig bis", a["fertig_bis"])
    a["phasen"] = _wahl("Phasen", int(_zahl("Phasen", a["phasen"], 1, 3)), (1, 2, 3))
    a["ampere_max"] = int(_zahl("Ampere", a["ampere_max"], 6, 32))
    _wahl("Ladeart", a["lade_art"], ("durchgehend", "flexibel"))
    a["weg_von"] = _uhrzeit("Auto weg von", a["weg_von"], True)
    a["weg_bis"] = _uhrzeit("Auto weg bis", a["weg_bis"], True)

    if not isinstance(e["geraete"], list) or len(e["geraete"]) > 12:
        raise Ungueltig("Geräte: höchstens 12.")
    geraete, ids = [], set()
    for g in e["geraete"]:
        name = str(g.get("name", "")).strip()[:40]
        if not name:
            raise Ungueltig("Jedes Gerät braucht einen Namen.")
        gid = str(g.get("id") or "")
        if not re.match(r"^[a-z0-9]{1,20}$", gid) or gid in ids:
            gid = secrets.token_hex(4)
        ids.add(gid)
        geraete.append({"id": gid, "name": name, "kwh": _zahl(f"{name} kWh", g.get("kwh"), 0.05, 50),
                        "dauer_min": int(_zahl(f"{name} Dauer", g.get("dauer_min"), 15, 720)),
                        "von": _uhrzeit(f"{name} frühestens", g.get("von")),
                        "bis": _uhrzeit(f"{name} fertig bis", g.get("bis")),
                        "heizt": bool(g.get("heizt")), "melden": bool(g.get("melden"))})
    e["geraete"] = geraete

    z = e["zaehler"]
    _wahl("Zähler", z["art"], ("aus", "fronius", "shelly", "adapter", "homeassistant", "frei"))
    if z["art"] != "aus":
        adresse = str(z["adresse"]).strip()
        if not adresse:
            raise Ungueltig("Bitte die Adresse des Geräts eintragen.")
        z["adresse"] = _url("Zähler-Adresse", adresse if "://" in adresse else "http://" + adresse)
    for k in ("tls_pruefen", "hintergrund"):
        z[k] = bool(z[k])
    z["intervall_s"] = int(_zahl("Abfrage-Intervall", z["intervall_s"], 5, 60))
    for k in ("kopfzeile", "token", "pfad_bezug", "pfad_lieferung", "pfad_pv"):
        z[k] = str(z[k]).strip()
        if "\n" in z[k] or "\r" in z[k]:
            raise Ungueltig("Zähler: keine Zeilenumbrüche erlaubt.")

    w = e["wallbox"]
    _wahl("Wallbox", w["art"], ("aus", "wattpilot"))
    w["automatik"] = bool(w["automatik"])
    for k in ("adresse", "seriennr", "name", "schluessel"):
        w[k] = str(w[k]).strip()[:200]
    if w["art"] != "aus":
        w["adresse"] = _url("Wallbox-Adresse", w["adresse"])

    m = e["melden"]
    m["server"] = _url("ntfy-Server", str(m["server"]).strip())
    m["thema"] = str(m["thema"]).strip()
    if m["thema"] and not re.match(r"^[A-Za-z0-9_-]{1,64}$", m["thema"]):
        raise Ungueltig("ntfy-Thema: nur Buchstaben, Ziffern, - und _.")
    for k in ("ruhe_von", "ruhe_bis", "abend"):
        m[k] = _uhrzeit("Uhrzeit", m[k])
    for k in ("tagesvorschau", "auto", "spitze", "ueberschuss"):
        m[k] = bool(m[k])
    m["spitze_ab_kw"] = _zahl("Spitzenwarnung", m["spitze_ab_kw"], 1, 100)
    m["ueberschuss_ab_kw"] = _zahl("Überschuss", m["ueberschuss_ab_kw"], 0.2, 100)
    return e


def fuer_browser(e):
    """Token und Schlüssel nie an den Browser zurückgeben."""
    o = copy.deepcopy(e)
    for teil, k in (("zaehler", "token"), ("wallbox", "schluessel")):
        if o[teil][k]:
            o[teil][k] = GEHEIM
    return o


class Ablage:
    def __init__(self, ordner):
        self.datei = Path(ordner) / "einstellungen.json"

    def laden(self):
        if not self.datei.exists():
            e = copy.deepcopy(VORGABE)
            # Das Thema ist bei ntfy zugleich das Passwort, daher zufällig.
            e["melden"]["thema"] = "strom-" + secrets.token_urlsafe(12).replace("_", "x").replace("-", "y")
            self.speichern(e)
            return e
        return pruefe(json.loads(self.datei.read_text("utf-8")))

    def speichern(self, e):
        tmp = self.datei.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(e, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.datei)
