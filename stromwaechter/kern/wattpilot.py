"""Fronius Wattpilot im Heimnetz: lesen und steuern über seine WebSocket-Schnittstelle.

Fronius dokumentiert sie nicht. Die Bedeutung der Felder stammt aus den freien Projekten
joscha82/wattpilot (MIT) und ruaan-deysel/wattpilot-api (Apache 2.0).
"""
import base64
import hashlib
import hmac
import json
import logging
import queue
import secrets
import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as ZuSpaet
from urllib.parse import urlsplit

from . import quellen
from .bcrypt import bcrypt
from .websocket import WebSocket

log = logging.getLogger("stromwaechter")

NEUTRAL, AUS, AN = 0, 1, 2              # frc: selbst entscheiden, nie laden, jetzt laden
STANDARD, ECO, NEXT_TRIP = 3, 4, 5      # lmo: Betriebsart
# Nur diese Felder behalten. Der Wattpilot schickt auch WLAN- und Zugangsdaten mit.
FELDER = ("car", "nrg", "amp", "ama", "wh", "eto", "lmo", "frc", "fna")
SCHREIBBAR = {"frc": (NEUTRAL, AUS, AN), "lmo": (STANDARD, ECO, NEXT_TRIP), "amp": range(6, 33)}


class FalschesPasswort(ValueError):
    pass


def schluessel_aus(passwort, seriennr, art):
    """Aus Passwort und Seriennummer wird der Schlüssel, mit dem sich die App ausweist."""
    if art == "bcrypt":  # Wattpilot Flex
        werte = [int(z) for z in seriennr] if seriennr.isdigit() else list(seriennr.encode())
        salz = bytes(werte[-16:]).rjust(16, b"\0")
        return bcrypt(hashlib.sha256(passwort.encode()).hexdigest().encode(), salz, 8)
    if art != "pbkdf2":
        raise ValueError("Diesen Wattpilot kennt die App noch nicht")
    roh = hashlib.pbkdf2_hmac("sha512", passwort.encode(), seriennr.encode(), 100_000, 256)
    return base64.b64encode(roh)[:32].decode()


class Verbindung:
    """Eine Sitzung mit dem Wattpilot."""

    def __init__(self, adresse, timeout=6):
        teile = urlsplit(adresse if "://" in adresse else "http://" + adresse)
        self.ws = WebSocket(teile.hostname, teile.port or 80, "/ws", timeout)
        self.werte, self.nr = {}, 0
        try:
            self.hallo = self._warte("hello", timeout)
            if not str(self.hallo.get("devicetype", "")).startswith("wattpilot") or not self.hallo.get("serial"):
                raise ConnectionError("kein Wattpilot")
        except BaseException:
            self.ws.schliesse()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.ws.schliesse()

    def empfange(self, timeout):
        """Verarbeitet eine Nachricht. None, wenn in der Zeit keine kommt."""
        text = self.ws.empfange(timeout)
        if text is None:
            return None
        n = json.loads(text)
        if n.get("type") in ("fullStatus", "deltaStatus", "response") and isinstance(n.get("status"), dict):
            self.werte.update({k: v for k, v in n["status"].items() if k in FELDER})
        return n

    def _warte(self, *arten, timeout=8):
        ende = time.monotonic() + timeout
        while (rest := ende - time.monotonic()) > 0:
            n = self.empfange(rest)
            if n and n.get("type") in arten:
                return n
        raise TimeoutError

    def hash_art(self):
        self._frage = self._warte("authRequired")
        return self._frage.get("hash") or ("bcrypt" if self.hallo["devicetype"] == "wattpilot_flex" else "pbkdf2")

    def anmelden(self, schluessel):
        self.hash_art()
        self.schluessel = schluessel
        t3 = secrets.token_hex(16)
        h1 = hashlib.sha256((self._frage["token1"] + schluessel).encode()).hexdigest()
        h = hashlib.sha256((t3 + self._frage["token2"] + h1).encode()).hexdigest()
        self.ws.sende(json.dumps({"type": "auth", "token3": t3, "hash": h}))
        if self._warte("authSuccess", "authError")["type"] == "authError":
            raise FalschesPasswort("Das Passwort stimmt nicht")
        # Der volle Stand kommt in mehreren Teilen, der letzte ist nicht mehr „partial“.
        while self._warte("fullStatus", timeout=15).get("partial"):
            pass

    def setze(self, feld, wert):
        if wert not in SCHREIBBAR[feld]:
            raise ValueError("Dieser Wert ist beim Wattpilot nicht möglich")
        self.nr += 1
        text = json.dumps({"type": "setValue", "requestId": self.nr, "key": feld, "value": wert})
        if self.hallo.get("secured"):
            h = hmac.new(self.schluessel.encode(), text.encode(), hashlib.sha256).hexdigest()
            text = json.dumps({"type": "securedMsg", "data": text, "requestId": f"{self.nr}sm", "hmac": h})
        self.ws.sende(text)
        ende = time.monotonic() + 8
        while (rest := ende - time.monotonic()) > 0:
            n = self.empfange(rest)
            if n and n.get("type") == "response" and str(n.get("requestId")).removesuffix("sm") == str(self.nr):
                if not n.get("success"):
                    raise ValueError(f"Der Wattpilot lehnt das ab ({n.get('message') or 'ohne Begründung'})")
                self.werte[feld] = wert
                return
        raise TimeoutError


def pruefe(ip, port):
    """Für die Suche im WLAN: {adresse, seriennr, name} oder None."""
    try:
        with Verbindung(f"http://{ip}:{port}", timeout=4) as v:
            h = v.hallo
            return {"adresse": f"http://{ip}" + ("" if port == 80 else f":{port}"), "seriennr": str(h["serial"]),
                    "name": str(h.get("friendly_name") or h.get("hostname") or "Wattpilot")[:60]}
    except (OSError, ValueError, AttributeError):
        return None


def verbinde(adresse, passwort):
    """Prüft das Passwort und liefert, was sich die App merkt. Das Passwort selbst gehört nicht dazu."""
    with Verbindung(adresse) as v:
        seriennr, art = str(v.hallo["serial"]), v.hash_art()
    schluessel = schluessel_aus(passwort, seriennr, art)  # dauert, darum ohne offene Verbindung
    with Verbindung(adresse) as v:
        v.anmelden(schluessel)
        name = v.werte.get("fna") or v.hallo.get("friendly_name") or v.hallo.get("hostname") or "Wattpilot"
    return {"art": "wattpilot", "adresse": adresse, "seriennr": seriennr, "name": str(name)[:60], "schluessel": schluessel}


def uebersicht(w):
    """Macht aus den Kürzeln des Geräts, was Oberfläche und Planung brauchen."""
    nrg = w.get("nrg") or []
    leistung = [(nrg[i] or 0) if len(nrg) > i else 0 for i in range(12)]
    return {
        # 3 „wartet auf Auto“ und 4 „fertig“ sagen nur: angesteckt, es fließt nichts.
        "zustand": {1: "leer", 2: "laedt", 3: "steckt", 4: "steckt"}.get(w.get("car"), "fehler"),
        "kw": leistung[11] / 1000, "phasen": sum(p > 50 for p in leistung[7:10]),
        "ampere": w.get("amp"), "ampere_max": w.get("ama"), "kwh": (w.get("wh") or 0) / 1000,
        "gesamt_kwh": (w.get("eto") or 0) / 1000, "modus": w.get("lmo"), "zwang": w.get("frc") or NEUTRAL,
    }


class Wallbox:
    """Hält die Verbindung, solange sie jemand braucht, und führt Befehle nacheinander aus."""

    NACHLAUF = 45  # Sekunden ohne Nachfrage, dann wird getrennt
    STILL, TOT = 20, 40  # Sekunden ohne Lebenszeichen: anklopfen, aufgeben

    def __init__(self, zugang):
        self.zugang = zugang  # liefert die Einstellungen der Wallbox
        self.fehler, self._stand = None, None
        self._bis, self._wecker, self._auftraege = 0, threading.Event(), queue.Queue()
        self.stopp = threading.Event()

    def gebraucht(self, sofort=False):
        neu = time.monotonic() > self._bis
        self._bis = time.monotonic() + self.NACHLAUF
        if neu or sofort:
            self._wecker.set()

    def stand(self):
        """Letzter Stand, höchstens zwei Minuten alt. Sonst None."""
        s = self._stand
        return s[1] if s and time.monotonic() - s[0] < 120 else None

    def verbunden(self):
        return self.stand() is not None

    def befehl(self, *werte, warte=25):
        """Setzt (feld, wert)-Paare und liefert danach den Stand. Ohne Paare nur lesen."""
        try:
            return self._befehl(werte, warte)
        except ConnectionError:  # alte Verbindung war tot: einmal mit einer frischen versuchen
            return self._befehl(werte, warte)

    def _befehl(self, werte, warte):
        f = Future()
        self._auftraege.put((werte, f))
        self.gebraucht(sofort=True)
        try:
            return f.result(warte)
        except ZuSpaet:
            f.cancel()
            raise TimeoutError from None

    def starte(self):
        threading.Thread(target=self._schleife, daemon=True).start()

    def _noetig(self):
        return not self.stopp.is_set() and time.monotonic() < self._bis and self.zugang()["art"] != "aus"

    def _schleife(self):
        while not self.stopp.is_set():
            self._wecker.clear()
            if not self._noetig():
                self._brich_ab(ValueError("Kein Wattpilot verbunden") if self.zugang()["art"] == "aus" else None)
                self._wecker.wait(30)
                continue
            try:
                self._sitzung(self.zugang())
                self.fehler = None
            except Exception as ex:
                self.fehler, self._stand = quellen.grund(ex), None
                log.info("Wattpilot: %s [%r]", self.fehler, ex)
                self._brich_ab(ex)
                # Mit falschem Passwort nicht dauernd anklopfen
                self._wecker.wait(300 if isinstance(ex, FalschesPasswort) else 15)

    def _brich_ab(self, ex):
        while ex and not self._auftraege.empty():
            f = self._auftraege.get()[1]
            if f.set_running_or_notify_cancel():
                f.set_exception(ex)

    def _sitzung(self, z):
        with Verbindung(z["adresse"]) as v:
            if z["seriennr"] and str(v.hallo["serial"]) != z["seriennr"]:
                raise ValueError("unter dieser Adresse ist jetzt ein anderer Wattpilot")
            v.anmelden(z["schluessel"])
            self.fehler, ping = None, 0
            try:
                while self._noetig() and self.zugang()["schluessel"] == z["schluessel"]:
                    self._stand = (v.ws.gehoert, uebersicht(v.werte))
                    self._erledige(v)
                    v.empfange(0.3)
                    jetzt = time.monotonic()
                    if jetzt - v.ws.gehoert > self.TOT:  # WLAN weg? Tote Verbindungen melden sich nicht
                        raise TimeoutError
                    if jetzt - max(v.ws.gehoert, ping) > self.STILL:
                        v.ws.ping()
                        ping = jetzt
            finally:
                self._stand = None

    def _erledige(self, v):
        while not self._auftraege.empty():
            werte, f = self._auftraege.get()
            if not f.set_running_or_notify_cancel():
                continue
            try:
                for feld, wert in werte:
                    v.setze(feld, wert)
                self._stand = (time.monotonic(), uebersicht(v.werte))
                f.set_result(self._stand[1])
            except Exception as ex:
                f.set_exception(ex)
                if not isinstance(ex, ValueError):
                    raise
