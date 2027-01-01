"""Findet Fronius-Wechselrichter, Datenlogger und Wattpilot im eigenen WLAN."""
import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor

from . import quellen, zaehler


def eigene_adresse():
    """IPv4-Adresse dieses Rechners. Ein verbundener UDP-Socket sendet noch nichts."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return ""


def fronius(ip, port):
    adresse = f"http://{ip}" + ("" if port == 80 else f":{port}")
    try:
        antwort = quellen.hole_json(adresse + "/solar_api/GetAPIVersion.cgi", timeout=6, direkt=True)
        if "BaseURL" not in antwort:
            return None
    except Exception:  # irgendein anderes Gerät mit Webseite
        return None
    fund = {"adresse": adresse, "netz_w": None, "pv_w": None, "fehler": None}
    try:
        fund.update(zaehler.lies_live({"art": "fronius", "adresse": adresse}))
    except Exception as ex:
        fund["fehler"] = quellen.grund(ex)
    return fund


def suche(eigene, pruefe=fronius, port=80):
    """Fragt jede Adresse im selben /24-Netz. Geräte mit Smart Meter zuerst.

    pruefe(ip, port) erkennt das gesuchte Gerät und liefert den Fund oder None.
    """
    try:
        ip = ipaddress.IPv4Address(eigene)
    except ValueError:
        raise ValueError("Kein WLAN gefunden. Bitte zu Hause mit dem WLAN verbinden.") from None
    if not ip.is_private:
        raise ValueError("Das ist kein Heimnetz. Bitte zu Hause mit dem WLAN verbinden.")
    adressen = [str(a) for a in ipaddress.ip_network(f"{ip}/24", strict=False).hosts() if a != ip]

    def frage(a):
        try:
            socket.create_connection((a, port), timeout=1.5).close()
        except OSError:
            return None
        return pruefe(a, port)

    with ThreadPoolExecutor(64) as pool:
        funde = [f for f in pool.map(frage, adressen) if f]
    return sorted(funde, key=lambda f: f.get("netz_w", 0) is None)
