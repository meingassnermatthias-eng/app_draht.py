"""SQLite-Ablage für Viertelstundenwerte, Preise, Wetter und gesendete Meldungen."""
import json
import sqlite3
import threading
import time
from pathlib import Path

from .zeit import monat, tagesanfang, tagesminute


class Speicher:
    def __init__(self, ordner):
        pfad = ordner if ordner == ":memory:" else str(Path(ordner) / "strom.db")
        self.db = sqlite3.connect(pfad, check_same_thread=False)
        self.schloss = threading.RLock()
        with self.schloss, self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS viertel(
                    start INTEGER PRIMARY KEY, bezug REAL, lieferung REAL, pv REAL, quelle TEXT);
                CREATE TABLE IF NOT EXISTS preis(start INTEGER PRIMARY KEY, ct REAL);
                CREATE TABLE IF NOT EXISTS merker(name TEXT PRIMARY KEY, ts INTEGER, wert TEXT);
            """)

    def _frage(self, sql, *args):
        with self.schloss:
            return self.db.execute(sql, args).fetchall()

    # --- Viertelstunden (kWh) ---
    def viertel_speichern(self, zeilen):
        """zeilen: (start, bezug_kwh, lieferung_kwh|None, pv_kwh|None, quelle)"""
        with self.schloss, self.db:
            self.db.executemany("""
                INSERT INTO viertel VALUES(?,?,?,?,?) ON CONFLICT(start) DO UPDATE SET
                  bezug=excluded.bezug, lieferung=COALESCE(excluded.lieferung, lieferung),
                  pv=COALESCE(excluded.pv, pv), quelle=excluded.quelle""", zeilen)

    def monatsspitzen(self):
        """Monat -> {kw, start, kwh, anzahl}; kw ist der höchste Viertelstunden-Mittelwert."""
        out = {}
        for start, bezug in self._frage("SELECT start, bezug FROM viertel ORDER BY start"):
            m = out.setdefault(monat(start), {"kw": 0.0, "start": start, "kwh": 0.0, "anzahl": 0})
            m["kwh"] += bezug
            m["anzahl"] += 1
            if bezug * 4 > m["kw"]:
                m["kw"], m["start"] = bezug * 4, start
        return out

    def viertel_seit(self, ts):
        return self._frage("SELECT start, bezug, lieferung, pv FROM viertel WHERE start>=? ORDER BY start", ts)

    def lastprofil(self, jetzt, tage=21):
        """Üblicher Hausverbrauch (kW) je Viertelstunde des Tages, aus Messwerten.

        Nur möglich, wenn auch die PV-Erzeugung gemessen wird. Der Median blendet
        einzelne Ladevorgänge aus. Liefert None, solange zu wenig Daten da sind.
        """
        faecher = {}
        for start, bezug, lief, pv in self.viertel_seit(tagesanfang(jetzt, -tage)):
            if lief is None or pv is None:
                continue
            faecher.setdefault(tagesminute(start) // 15, []).append(max(0.0, bezug - lief + pv) * 4)
        if len(faecher) < 96 or min(len(v) for v in faecher.values()) < 5:
            return None
        return [sorted(faecher[i])[len(faecher[i]) // 2] for i in range(96)]

    # --- Preise (ct/kWh netto, Börse) ---
    def preise_speichern(self, preise):
        with self.schloss, self.db:
            self.db.executemany("INSERT OR REPLACE INTO preis VALUES(?,?)", preise.items())

    def preise_loeschen(self):
        with self.schloss, self.db:
            self.db.execute("DELETE FROM preis")

    def preise(self, von, bis):
        return dict(self._frage("SELECT start, ct FROM preis WHERE start>=? AND start<?", von, bis))

    # --- Merker: Wetter-Zwischenspeicher und gesendete Meldungen ---
    def merke(self, name, wert=None, ts=None):
        with self.schloss, self.db:
            self.db.execute("INSERT OR REPLACE INTO merker VALUES(?,?,?)",
                            (name, int(ts if ts is not None else time.time()), json.dumps(wert)))

    def merker(self, name):
        r = self._frage("SELECT ts, wert FROM merker WHERE name=?", name)
        return (r[0][0], json.loads(r[0][1])) if r else (0, None)

    def aufraeumen(self, jetzt):
        with self.schloss, self.db:
            self.db.execute("DELETE FROM merker WHERE name LIKE 'm:%' AND ts<?", (jetzt - 40 * 86400,))
