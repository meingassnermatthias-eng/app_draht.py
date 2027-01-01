#!/usr/bin/env python3
"""Stromwächter: sagt, wann Strom günstig ist, und warnt vor teuren Lastspitzen.

Start:  python3 app.py            (Oberfläche: http://<Rechner>:8088)
Demo:   python3 app.py --demo     (erfundene Daten, ohne Internet)
"""
import argparse
import json
import logging
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from kern import demo, einstellungen, zaehler
from kern.dienst import Dienst
from kern.speicher import Speicher

HIER = Path(__file__).resolve().parent
DATEIEN = {"/": ("index.html", "text/html; charset=utf-8"),
           "/app.js": ("app.js", "text/javascript; charset=utf-8"),
           "/stil.css": ("stil.css", "text/css; charset=utf-8"),
           "/symbol.svg": ("symbol.svg", "image/svg+xml"),
           "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json")}
MAX_KOERPER = 20_000_000


def macht_handler(dienst, ist_demo):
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
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(daten)

        def do_GET(self):
            pfad = self.path.split("?")[0]
            if pfad in DATEIEN:
                name, typ = DATEIEN[pfad]
                self.antworte(200, (HIER / "web" / name).read_bytes(), typ)
            elif pfad == "/api/status":
                self.antworte(200, dienst.status() | {"demo": ist_demo})
            else:
                self.antworte(404, {"fehler": "Nicht gefunden"})

        def do_POST(self):
            # Eigener Header: Fremde Webseiten können ihn ohne CORS-Freigabe nicht setzen.
            if self.headers.get("X-Stromwaechter") != "1":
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
                    raise ValueError(f"Keine Werte erhalten ({type(ex).__name__}: {ex})") from ex
            if self.path == "/api/testmeldung":
                if not dienst.e["melden"]["thema"]:
                    raise ValueError("Bitte zuerst ein Thema eintragen und speichern.")
                try:
                    dienst._senden("Stromwächter", "Die Meldungen funktionieren.", 3, "white_check_mark")
                except Exception as ex:
                    raise ValueError(f"Nicht zugestellt ({ex})") from ex
                return {"ok": True}
            raise ValueError("Unbekannte Aktion")

    return Handler


def main():
    p = argparse.ArgumentParser(description="Stromwächter")
    p.add_argument("--port", type=int, default=8088)
    p.add_argument("--host", default="0.0.0.0", help="127.0.0.1 = nur dieser Rechner")
    p.add_argument("--daten", default=str(HIER / "daten"), help="Ordner für Einstellungen und Messwerte")
    p.add_argument("--demo", action="store_true", help="mit erfundenen Daten ausprobieren")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ordner = tempfile.mkdtemp(prefix="stromwaechter-demo-") if a.demo else a.daten
    Path(ordner).mkdir(parents=True, exist_ok=True)
    dienst = Dienst(einstellungen.Ablage(ordner), Speicher(ordner))
    if a.demo:
        demo.fuelle(dienst)
    dienst.starte()
    server = ThreadingHTTPServer((a.host, a.port), macht_handler(dienst, a.demo))
    print(f"Stromwächter läuft: http://localhost:{a.port}  (Strg+C beendet)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        dienst.stopp.set()


if __name__ == "__main__":
    main()
