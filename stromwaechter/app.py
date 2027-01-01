#!/usr/bin/env python3
"""Stromwächter: sagt, wann Strom günstig ist, und warnt vor teuren Lastspitzen.

Start:  python3 app.py            (Oberfläche: http://<Rechner>:8088)
Demo:   python3 app.py --demo     (erfundene Daten, ohne Internet)
"""
import argparse
import logging
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path

from kern import demo, einstellungen
from kern.dienst import Dienst
from kern.server import macht_handler
from kern.speicher import Speicher

HIER = Path(__file__).resolve().parent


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
