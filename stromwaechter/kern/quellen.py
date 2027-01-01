"""Externe Daten: Börsenpreise und Wetter. Es werden nur Koordinaten und Datum gesendet."""
import json
import socket
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlencode

from .zeit import VIERTEL, lokal

AGENT = "stromwaechter/1.0"


def hole_json(url, kopf=None, tls_pruefen=True, timeout=20, direkt=False):
    """direkt: ohne Proxy, für Geräte im Heimnetz."""
    anfrage = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json", **(kopf or {})})
    ctx = ssl.create_default_context()
    if not tls_pruefen:  # nur für Geräte im Heimnetz mit selbst ausgestelltem Zertifikat
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    wege = [urllib.request.HTTPSHandler(context=ctx)] + ([urllib.request.ProxyHandler({})] if direkt else [])
    with urllib.request.build_opener(*wege).open(anfrage, timeout=timeout) as r:
        return json.loads(r.read(5_000_000))


def grund(ex):
    """Übersetzt Netzwerkfehler in einen Satz, mit dem man etwas anfangen kann."""
    if isinstance(ex, urllib.error.HTTPError):
        return {401: "Zugang verweigert", 403: "Zugang verweigert", 404: "Adresse gibt es dort nicht",
                429: "zu viele Abfragen, später geht es wieder"}.get(ex.code, f"Gegenstelle meldet Fehler {ex.code}")
    innen = ex.reason if isinstance(ex, urllib.error.URLError) else ex
    if isinstance(innen, socket.gaierror):
        return "Name nicht gefunden, besteht eine Internetverbindung?"
    if isinstance(innen, TimeoutError):
        return "keine Antwort"
    if isinstance(innen, ssl.SSLError):
        return "sichere Verbindung fehlgeschlagen"
    if isinstance(innen, ConnectionError):
        return "Verbindung abgelehnt oder abgebrochen"
    if isinstance(innen, OSError):
        return "keine Verbindung"
    if isinstance(innen, json.JSONDecodeError):
        return "unverständliche Antwort"
    if isinstance(innen, KeyError):
        return f"Feld {innen} fehlt in der Antwort"
    return str(innen) or type(innen).__name__


def preise_energy_charts(roh):
    """energy-charts.info, Gebotszone AT, €/MWh, Viertelstunden. -> {start: ct/kWh}"""
    zeiten, werte = roh["unix_seconds"], roh["price"]
    out = {}
    for i, (t, p) in enumerate(zip(zeiten, werte)):
        if p is None:
            continue
        schritt = zeiten[i + 1] - t if i + 1 < len(zeiten) else (t - zeiten[i - 1] if i else 3600)
        for k in range(max(1, min(schritt, 3600) // VIERTEL)):
            out[int(t) + k * VIERTEL] = p / 10
    return out


def preise_awattar(roh):
    """aWATTar Österreich, €/MWh, Stundenwerte in Millisekunden."""
    out = {}
    for d in roh["data"]:
        for t in range(d["start_timestamp"] // 1000, d["end_timestamp"] // 1000, VIERTEL):
            out[t] = d["marketprice"] / 10
    return out


def hole_preise(von, bis, raster=60):
    """Liefert (preise, quelle). Bei Stundentarifen zuerst aWATTar, sonst energy-charts.

    Fällt eine Quelle aus, wird die andere verwendet; beide zeigen die EPEX-Auktion für AT.
    """
    fehler = []
    tag_von, tag_bis = (lokal(t).strftime("%Y-%m-%d") for t in (von, bis - 1))
    quellen = [
        ("energy-charts.info", "https://api.energy-charts.info/price?"
         + urlencode({"bzn": "AT", "start": tag_von, "end": tag_bis}), preise_energy_charts),
        ("aWATTar", "https://api.awattar.at/v1/marketdata?"
         + urlencode({"start": von * 1000, "end": bis * 1000}), preise_awattar),
    ]
    if raster == 60:
        quellen.reverse()
    for name, url, leser in quellen:
        try:
            p = leser(hole_json(url))
            if p:
                return p, name
            fehler.append(f"{name}: keine Werte")
        except Exception as ex:  # Netz, JSON oder Format: nächste Quelle versuchen
            fehler.append(f"{name}: {grund(ex)}")
    raise RuntimeError("; ".join(fehler))


def pv_leistung(roh, flaeche, wirkungsgrad):
    """Open-Meteo-Einstrahlung auf die geneigte Fläche -> {start: kW}.

    Der Zeitstempel markiert das Ende der gemittelten Viertelstunde.
    """
    m = roh["minutely_15"]
    out = {}
    for t, gti, temp in zip(m["time"], m["global_tilted_irradiance"], m["temperature_2m"]):
        if gti is None:
            continue
        zelle = (temp if temp is not None else 10) + gti * 0.03
        faktor = 1 - 0.0035 * (zelle - 25)
        out[int(t) - VIERTEL] = max(0.0, flaeche["kwp"] * gti / 1000 * wirkungsgrad * faktor)
    return out


def hole_pv(e):
    summe = {}
    for f in e["pv_flaechen"]:
        if f["kwp"] <= 0:
            continue
        roh = hole_json("https://api.open-meteo.com/v1/forecast?" + urlencode({
            "latitude": round(e["breite"], 2), "longitude": round(e["laenge"], 2),
            "minutely_15": "global_tilted_irradiance,temperature_2m", "tilt": f["neigung"],
            "azimuth": f["azimut"], "timeformat": "unixtime", "timezone": "Europe/Vienna",
            "forecast_days": 3}))
        for t, kw in pv_leistung(roh, f, e["pv_wirkungsgrad"]).items():
            summe[t] = summe.get(t, 0.0) + kw
    grenze = e["pv_wr_kw"]
    return {t: min(kw, grenze) if grenze else kw for t, kw in summe.items()}
