"""Smart Meter: Live-Abfrage im Heimnetz und Import der CSV-Datei des Netzbetreibers."""
import csv
import io
import re
from datetime import datetime

from .fronius import aus_site
from .quellen import hole_json
from .zeit import VIERTEL, WIEN, viertel_start

# Pfade: Ebenen mit "/" getrennt, weil OBIS-Kennzahlen Punkte enthalten.
VORLAGEN = {
    "fronius": dict(anhang="/solar_api/v1/GetPowerFlowRealtimeData.fcgi",
                    bezug="Body/Data/Site/P_Grid", pv="Body/Data/Site/P_PV"),
    "shelly": dict(anhang="/rpc/EM.GetStatus?id=0", bezug="total_act_power"),
    "adapter": dict(anhang="/api/data/measurement.json", bezug="1-0:1.7.0/value",
                    lieferung="1-0:2.7.0/value", kopf="Authorization"),
    "homeassistant": dict(anhang="", bezug="state", kopf="Authorization", vorsatz="Bearer "),
    "frei": dict(anhang=""),
}


def wert(daten, pfad):
    for teil in pfad.split("/"):
        daten = daten[int(teil)] if isinstance(daten, list) else daten[teil]
    return float(daten) if daten is not None else None


def lies_live(z):
    """-> {"netz_w": + Bezug / − Einspeisung, "pv_w": W oder None}, bei Fronius auch Ertrag, Akku usw."""
    z = {"token": "", "kopfzeile": "", "tls_pruefen": True, "pfad_bezug": "", "pfad_lieferung": "", "pfad_pv": "", **z}
    v = VORLAGEN[z["art"]]
    kopf = {}
    if z["token"]:
        name = z["kopfzeile"] or v.get("kopf", "Authorization")
        vorsatz = v.get("vorsatz", "")
        kopf[name] = z["token"] if z["token"].startswith(vorsatz) else vorsatz + z["token"]
    url = z["adresse"]
    if v["anhang"] and not url.endswith(v["anhang"]):
        url += v["anhang"]
    roh = hole_json(url, kopf, z["tls_pruefen"], timeout=8, direkt=True)
    netz = wert(roh, z["pfad_bezug"] or v.get("bezug", ""))
    if netz is None:  # Fronius meldet null, wenn er den Smart Meter nicht erreicht
        raise ValueError("Das Gerät antwortet, liefert aber keinen Wert vom Smart Meter")
    lieferung = z["pfad_lieferung"] or v.get("lieferung")
    if lieferung:
        netz -= wert(roh, lieferung) or 0.0
    pv = z["pfad_pv"] or v.get("pv")
    # Nachts meldet Fronius für die PV-Leistung null.
    mehr = aus_site(roh["Body"]["Data"]["Site"]) if z["art"] == "fronius" else {}
    return {"netz_w": netz, "pv_w": (wert(roh, pv) or 0.0) if pv else None, **mehr}


class Viertelstunde:
    """Summiert Momentanleistungen zur laufenden Viertelstunde und rechnet sie hoch."""

    MAX_LUECKE = 90  # Sekunden; längere Ausfälle zählen nicht als gemessen

    def __init__(self):
        self.letzte = None
        self._neu(None)

    def _neu(self, start):
        self.start, self.bezug, self.lieferung, self.pv, self.gemessen = start, 0.0, 0.0, 0.0, 0.0
        self.hat_pv = False

    def dazu(self, ts, netz_w, pv_w=None):
        """Nimmt einen Messwert auf. Liefert die abgeschlossene Viertelstunde oder None."""
        fertig = None
        vorher, self.letzte = self.letzte, (ts, netz_w, pv_w)
        if self.start is None:
            self._neu(viertel_start(ts))
        if vorher and 0 < ts - vorher[0] <= self.MAX_LUECKE:
            t = vorher[0]
            while t < ts:  # Abschnitt an Viertelstundengrenzen teilen
                if viertel_start(t) != self.start:
                    fertig = self._abschluss() or fertig
                    self._neu(viertel_start(t))
                ende = min(ts, self.start + VIERTEL)
                self._buche(ende - t, vorher[1], vorher[2])
                t = ende
        if viertel_start(ts) != self.start:
            fertig = self._abschluss() or fertig
            self._neu(viertel_start(ts))
        return fertig

    def _buche(self, sek, netz_w, pv_w):
        kwh = netz_w * sek / 3_600_000
        self.bezug += max(0.0, kwh)
        self.lieferung += max(0.0, -kwh)
        if pv_w is not None:
            self.pv += pv_w * sek / 3_600_000
            self.hat_pv = True
        self.gemessen += sek

    def _abschluss(self):
        anteil = self.gemessen / VIERTEL
        if anteil < 0.9:
            return None
        return (self.start, self.bezug / anteil, self.lieferung / anteil,
                self.pv / anteil if self.hat_pv else None, "live")

    def prognose(self, ts):
        """Mittelwert, auf den die laufende Viertelstunde bei gleicher Leistung zuläuft."""
        if self.letzte is None or self.start != viertel_start(ts):
            return None
        rest = self.start + VIERTEL - ts
        return {"kw": (self.bezug + max(0.0, self.letzte[1]) * rest / 3_600_000) * 4,
                "rest_s": rest, "gemessen_s": self.gemessen}

    def erlaubt_kw(self, ts, grenze_kw):
        """Wie viel darf ab jetzt noch fließen, damit die Viertelstunde unter der Grenze bleibt?"""
        rest = max(1, self.start + VIERTEL - ts)
        return max(0.0, (grenze_kw / 4 - self.bezug) * 3600 / rest)


# --- CSV-Import ---------------------------------------------------------------

FORMATE = ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
           "%d.%m.%y %H:%M", "%d/%m/%Y %H:%M")


def _zeit(text):
    """-> (datetime, hat_zeitzone) oder None"""
    text = text.strip().replace("T", " ")
    m = re.match(r"^(.*\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})$", text)
    if m:
        try:
            return datetime.fromisoformat(m[1] + ("+00:00" if m[2] == "Z" else m[2])), True
        except ValueError:
            return None
    for f in FORMATE:
        try:
            return datetime.strptime(text, f), False
        except ValueError:
            pass
    return None


def _zahl(text):
    text = text.strip().replace(" ", "").replace("\xa0", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


class CsvFehler(ValueError):
    pass


def lies_csv(text):
    """Liest 15-Minuten-Werte aus dem Export des Netzbetreiber-Portals.

    Die Formate unterscheiden sich je Betreiber, daher werden Trennzeichen und Spalten
    erkannt. Liefert [(start, kWh)].
    """
    text = text.lstrip("\ufeff")
    trenner = max(";\t,", key=lambda z: sum(z in zeile for zeile in text.splitlines()[:50]))
    zeilen = [z for z in csv.reader(io.StringIO(text), delimiter=trenner) if any(f.strip() for f in z)]

    def zeit_in(z):
        for i in range(len(z)):
            t = _zeit(z[i])
            if t:
                return t, i, i
            if i + 1 < len(z):
                uhrzeit = z[i + 1].strip()
                if re.match(r"^\d{1,2}:\d{2}", uhrzeit):
                    t = _zeit(f"{z[i].strip()} {uhrzeit}")
                    if t:
                        return t, i, i + 1
        return None

    erste = next((i for i, z in enumerate(zeilen) if zeit_in(z)), None)
    if erste is None:
        raise CsvFehler("In der Datei wurden keine Zeitangaben gefunden.")
    kopf = [f.strip().lower() for f in zeilen[erste - 1]] if erste else []
    _, _, zeitspalte_bis = zeit_in(zeilen[erste])

    spalten = [i for i in range(zeitspalte_bis + 1, len(zeilen[erste]))
               if any(len(z) > i and _zahl(z[i]) is not None for z in zeilen[erste:erste + 200])]
    if not spalten:
        raise CsvFehler("In der Datei wurden keine Verbrauchswerte gefunden.")

    def punkte(i):
        name = kopf[i] if i < len(kopf) else ""
        return (bool(re.search(r"verbrauch|bezug|wirkenergie|consumption", name)) * 4
                + ("kwh" in name) * 2 + ("kw" in name or "wert" in name)
                - bool(re.search(r"einspeis|lieferung|eigendeckung|gemeinschaft|status|qualit", name)) * 8)

    spalte = max(spalten, key=lambda i: (punkte(i), -i))
    name = kopf[spalte] if spalte < len(kopf) else ""
    ist_leistung = bool(re.search(r"kw(?!h)", name)) and "kwh" not in name

    paare, letzte = [], None
    for z in zeilen[erste:]:
        gefunden = zeit_in(z)
        v = _zahl(z[spalte]) if len(z) > spalte else None
        if not gefunden or v is None:
            continue
        d, mit_zone = gefunden[0]
        if mit_zone:
            ts = int(d.timestamp())
        else:
            ts = int(d.replace(tzinfo=WIEN).timestamp())
            if letzte is not None and ts <= letzte:  # doppelte Stunde bei der Zeitumstellung
                spaeter = int(d.replace(tzinfo=WIEN, fold=1).timestamp())
                ts = spaeter if spaeter > letzte else ts
        letzte = ts
        paare.append((ts, v))
    if len(paare) < 4:
        raise CsvFehler("Zu wenige Werte in der Datei.")
    abstaende = sorted(b[0] - a[0] for a, b in zip(paare, paare[1:]))
    if abstaende[len(abstaende) // 2] != VIERTEL:
        raise CsvFehler("Die Datei enthält keine 15-Minuten-Werte. Bitte im Portal des Netzbetreibers die "
                        "Viertelstundenwerte aktivieren (Opt-in) und diese exportieren.")
    # Zeitstempel am Intervallende (z. B. „Messzeitpunkt“) auf den Beginn umrechnen.
    zeitkopf = " ".join(kopf[:zeitspalte_bis + 1])
    am_ende = "von" not in zeitkopf and "beginn" not in zeitkopf and (
        bool(re.search(r"messzeitpunkt|ende|bis", zeitkopf))
        or datetime.fromtimestamp(paare[0][0], WIEN).strftime("%H:%M") == "00:15")
    versatz = VIERTEL if am_ende else 0
    return [(viertel_start(t - versatz), v / 4 if ist_leistung else v) for t, v in paare if v >= 0]
