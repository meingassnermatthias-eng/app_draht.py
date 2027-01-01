"""Genauere Werte vom Fronius über die Solar API: Wechselrichter, Phasen, Zählerstände."""
import html

from .quellen import hole_json
from .zeit import lokal, tagesanfang

ZUSTAND = {7: "läuft", 8: "Bereitschaft", 9: "startet", 10: "Fehler", **{i: "startet" for i in range(7)}}


def _v(d, *pfad):
    for k in pfad:
        d = d.get(k) if isinstance(d, dict) else None
    return d if isinstance(d, (int, float)) and not isinstance(d, bool) else None


def aus_site(site):
    """Zusatzwerte aus der ohnehin geholten Momentaufnahme. Fehlende Angaben entfallen."""
    roh = {"akku_w": _v(site, "P_Akku"), "haus_w": _v(site, "P_Load"), "heute_wh": _v(site, "E_Day"),
           "jahr_wh": _v(site, "E_Year"), "gesamt_wh": _v(site, "E_Total"),
           "autarkie": _v(site, "rel_Autonomy"), "eigen": _v(site, "rel_SelfConsumption")}
    if roh["haus_w"] is not None:
        roh["haus_w"] = abs(roh["haus_w"])  # Fronius zählt Verbrauch negativ
    return {k: v for k, v in roh.items() if v is not None}


def details(adresse):
    """Fragt alles ab, was der Datenlogger kennt. Was ein Gerät nicht kann, fehlt einfach."""
    basis = adresse.split("/solar_api")[0].rstrip("/") + "/solar_api/v1/"

    def daten(pfad):
        try:
            d = hole_json(basis + pfad, timeout=8, direkt=True)["Body"]["Data"]
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    strom = hole_json(basis + "GetPowerFlowRealtimeData.fcgi", timeout=8, direkt=True)["Body"]["Data"]
    info = daten("GetInverterInfo.cgi")
    geraete = []
    for nr, kurz in sorted((strom.get("Inverters") or {}).items()):
        w = daten(f"GetInverterRealtimeData.cgi?Scope=Device&DeviceId={nr}&DataCollection=CommonInverterData")
        i = info.get(nr) or {}
        status = _v(w, "DeviceStatus", "StatusCode")
        fehler = _v(w, "DeviceStatus", "ErrorCode")
        geraete.append({
            "name": html.unescape(str(i.get("CustomName") or "")).strip()[:60] or f"Wechselrichter {nr}",
            "zustand": ZUSTAND.get(status, "") if w else "schläft", "meldung": fehler or None,
            "w": _v(w, "PAC", "Value") if w else _v(kurz, "P"), "max_w": _v(i, "PVPower") or None,
            "heute_wh": _v(w, "DAY_ENERGY", "Value") or _v(kurz, "E_Day"),
            "jahr_wh": _v(w, "YEAR_ENERGY", "Value") or _v(kurz, "E_Year"),
            "gesamt_wh": _v(w, "TOTAL_ENERGY", "Value") or _v(kurz, "E_Total"),
            "dc_v": _v(w, "UDC", "Value"), "dc_a": _v(w, "IDC", "Value"),
            "ac_v": _v(w, "UAC", "Value"), "ac_a": _v(w, "IAC", "Value"), "hz": _v(w, "FAC", "Value"),
            "akku_prozent": _v(kurz, "SOC")})
    zaehler = None
    alle = [m for m in daten("GetMeterRealtimeData.cgi?Scope=System").values() if isinstance(m, dict)]
    for m in sorted(alle, key=lambda m: _v(m, "Meter_Location_Current") != 0):  # 0 = am Netzanschluss
        phasen = [{"w": _v(m, f"PowerReal_P_Phase_{p}"), "v": _v(m, f"Voltage_AC_Phase_{p}"),
                   "a": _v(m, f"Current_AC_Phase_{p}")} for p in (1, 2, 3)]
        zaehler = {"phasen": [p for p in phasen if p["w"] is not None],
                   "bezug_wh": _v(m, "EnergyReal_WAC_Sum_Consumed"), "lieferung_wh": _v(m, "EnergyReal_WAC_Sum_Produced"),
                   "hz": _v(m, "Frequency_Phase_Average")}
        break
    return {"wechselrichter": geraete, "zaehler": zaehler}


def tagesverlauf(adresse, jetzt):
    """Ertrag seit Mitternacht je Viertelstunde: [[start, kW], …].

    Nur der Datenmanager führt ein Archiv. Neuere Geräte liefern hier nichts.
    """
    basis = adresse.split("/solar_api")[0].rstrip("/") + "/solar_api/v1/GetArchiveData.cgi"
    t, null = lokal(jetzt), tagesanfang(jetzt)
    heute = f"{t.day}.{t.month}.{t.year}"
    try:
        d = hole_json(f"{basis}?Scope=System&StartDate={heute}&EndDate={heute}&Channel=EnergyReal_WAC_Sum_Produced",
                      timeout=15, direkt=True)["Body"]["Data"]
        summen = {}
        for name, geraet in d.items():
            if name.startswith("inverter/"):
                for sek, wh in geraet["Data"]["EnergyReal_WAC_Sum_Produced"]["Values"].items():
                    k = null + int(sek) // 900 * 900
                    summen[k] = summen.get(k, 0) + (wh or 0)
        # Die laufende Viertelstunde ist noch nicht voll und sähe wie ein Einbruch aus.
        return [[k, round(wh / 250, 3)] for k, wh in sorted(summen.items()) if k + 900 <= jetzt]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
