"""Einstieg für die Android-App. Java ruft starte() und hintergrund() auf.

Die Brücke ist ein Java-Objekt mit melde(titel, text, wichtig), wacht(an)
und wlan(), der eigenen Adresse im WLAN.
"""
import secrets
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from .dienst import Dienst
from .einstellungen import Ablage
from .server import macht_handler
from .speicher import Speicher

_schloss = threading.Lock()
_dienst = _server = _adresse = None


def starte(ordner, bruecke):
    """Startet Dienst und interne Oberfläche einmal je Prozess. Liefert die Adresse."""
    global _dienst, _server, _adresse
    with _schloss:
        if _adresse:
            return _adresse
        Path(ordner).mkdir(parents=True, exist_ok=True)
        dienst = Dienst(Ablage(ordner), Speicher(ordner), nativ=True,
                        senden=lambda titel, text, wichtig, zeichen: bruecke.melde(titel, text, wichtig))

        def wacht(e):
            bruecke.wacht(e["zaehler"]["hintergrund"] and e["zaehler"]["art"] != "aus")

        geheim = secrets.token_urlsafe(24)
        server = ThreadingHTTPServer(("127.0.0.1", 0), macht_handler(dienst, ist_handy=True, schluessel=geheim))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        dienst.nach_aenderung = wacht
        dienst.eigene_adresse = lambda: str(bruecke.wlan() or "")
        wacht(dienst.e)
        dienst.starte()
        _dienst, _server = dienst, server
        _adresse = f"http://127.0.0.1:{server.server_port}/?k={geheim}"
        return _adresse


def hintergrund():
    """Vom Wecker zu jeder Viertelstunde: Daten auffrischen und fällige Meldungen schicken."""
    if _dienst:
        # Android erlaubt den Start der Zählerüberwachung nicht immer, kurz nach einem
        # genauen Wecker aber schon. Läuft sie bereits, passiert nichts.
        _dienst.nach_aenderung(_dienst.e)
        _dienst.steuere_wallbox()  # zuerst: Android gibt im Ruhezustand nur wenige Sekunden Netz
        _dienst.hole_daten()
        _dienst.pruefe_meldungen()


def beende():
    global _dienst, _server, _adresse
    with _schloss:
        if _dienst:
            _dienst.stopp.set()
            _dienst.wallbox.stopp.set()
            _server.shutdown()
            _server.server_close()
        _dienst = _server = _adresse = None
