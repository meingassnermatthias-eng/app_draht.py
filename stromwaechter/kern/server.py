"""Oberfläche und Schnittstelle über HTTP (am Handy nur intern für die App selbst)."""
import hmac
import json
import logging
import pkgutil
import threading
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

from . import einstellungen, quellen, suche, wattpilot, zaehler

DATEIEN = {"/": ("index.html", "text/html; charset=utf-8"),
           "/app.js": ("app.js", "text/javascript; charset=utf-8"),
           "/stil.css": ("stil.css", "text/css; charset=utf-8"),
           "/symbol.svg": ("symbol.svg", "image/svg+xml"),
           "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json")}
MAX_KOERPER = 20_000_000


def macht_handler(dienst, ist_demo=False, ist_handy=False, schluessel=None):
    """schluessel: Am Handy können auch andere Apps 127.0.0.1 erreichen. Dann muss jede
    Anfrage das Geheimnis mitbringen: erst in der Adresse (?k=…), danach als Cookie."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def antworte(self, code, daten, typ="application/json; charset=utf-8"):
            if not isinstance(daten, bytes):
                daten = json.dumps(daten, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", typ)
            self.send_header("Content-Length", str(len(daten)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if schluessel is not None and code == 200:
                self.send_header("Set-Cookie", f"k={schluessel}; HttpOnly; SameSite=Strict; Path=/")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(daten)

        def darf(self):
            if schluessel is None:
                return True
            try:
                keks = SimpleCookie(self.headers.get("Cookie") or "").get("k")
            except CookieError:
                keks = None
            # Beides prüfen: Android hebt das Cookie über einen Neustart der App auf, und
            # dann gilt nur noch das neue Geheimnis aus der Adresse.
            k = parse_qs(urlsplit(self.path).query).get("k", [""])[0]
            return any(hmac.compare_digest(x.encode(), schluessel.encode())
                       for x in (k, keks.value if keks else ""))

        def do_GET(self):
            pfad = self.path.split("?")[0]
            if not self.darf():
                self.antworte(403, {"fehler": "Nicht erlaubt"})
            elif pfad in DATEIEN:
                name, typ = DATEIEN[pfad]
                self.antworte(200, pkgutil.get_data("web", name), typ)
            elif pfad == "/api/status":
                self.antworte(200, dienst.status() | {"demo": ist_demo, "handy": ist_handy})
            elif pfad == "/api/anlage":
                try:
                    self.antworte(200, dienst.anlage())
                except Exception as ex:
                    self.antworte(502, {"fehler": f"Keine Werte vom Wechselrichter ({quellen.grund(ex)})"})
            else:
                self.antworte(404, {"fehler": "Nicht gefunden"})

        def do_POST(self):
            # Eigener Header: Fremde Webseiten können ihn ohne CORS-Freigabe nicht setzen.
            if self.headers.get("X-Stromwaechter") != "1" or not self.darf():
                return self.antworte(403, {"fehler": "Nicht erlaubt"})
            try:
                laenge = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                laenge = -1
            if not 0 <= laenge <= MAX_KOERPER:
                return self.antworte(413, {"fehler": "Datei zu groß"})
            koerper = self.rfile.read(laenge)
            try:
                self.antworte(200, self.verarbeite(koerper))
            except ValueError as ex:  # auch Ungueltig, CsvFehler und JSON-Fehler
                self.antworte(400, {"fehler": str(ex)})
            except Exception as ex:
                logging.exception("Anfrage fehlgeschlagen")
                self.antworte(500, {"fehler": f"{type(ex).__name__}: {ex}"})

        def verarbeite(self, koerper):
            if self.path == "/api/einstellungen":
                neu = json.loads(koerper)
                if not isinstance(neu, dict):
                    raise ValueError("Falsches Format")
                dienst.uebernehme(einstellungen.pruefe(neu, dienst.e))
                if "zaehler" in neu:  # nicht erst bei der nächsten Runde
                    threading.Thread(target=dienst.frage_zaehler, daemon=True).start()
                return {"ok": True}
            if self.path == "/api/import":
                try:
                    text = koerper.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = koerper.decode("cp1252", "replace")
                werte = zaehler.lies_csv(text)
                dienst.sp.viertel_speichern([(t, kwh, None, None, "csv") for t, kwh in werte])
                dienst._plan = (0, None)
                return {"ok": True, "anzahl": len(werte), "von": werte[0][0], "bis": werte[-1][0]}
            if self.path == "/api/zaehlertest":
                e = einstellungen.pruefe({"zaehler": json.loads(koerper)}, dienst.e)
                if e["zaehler"]["art"] == "aus":
                    raise ValueError("Bitte zuerst ein Gerät auswählen.")
                try:
                    return {"ok": True, **zaehler.lies_live(e["zaehler"])}
                except Exception as ex:
                    raise ValueError(f"Keine Werte erhalten ({quellen.grund(ex)})") from ex
            if self.path == "/api/zaehlersuche":
                return {"funde": suche.suche(dienst.eigene_adresse())}
            if self.path == "/api/wallboxsuche":
                return {"funde": suche.suche(dienst.eigene_adresse(), wattpilot.pruefe)}
            if self.path == "/api/wallbox/verbinden":
                d = json.loads(koerper)
                return dienst.verbinde_wallbox(str(d["adresse"]), str(d.get("passwort") or ""), str(d.get("seriennr") or ""))
            if self.path == "/api/wallbox/trennen":
                return dienst.trenne_wallbox()
            if self.path == "/api/wallbox":
                return dienst.schalte_wallbox(json.loads(koerper))
            if self.path == "/api/testmeldung":
                if not ist_handy and not dienst.e["melden"]["thema"]:
                    raise ValueError("Bitte zuerst ein Thema eintragen und speichern.")
                try:
                    dienst._senden("Stromwächter", "Die Meldungen funktionieren.", 3, "white_check_mark")
                except Exception as ex:
                    raise ValueError(f"Nicht zugestellt ({quellen.grund(ex)})") from ex
                return {"ok": True}
            raise ValueError("Unbekannte Aktion")

    return Handler
