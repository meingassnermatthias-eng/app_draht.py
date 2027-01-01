"""Zeitraster: Alles rechnet in Viertelstunden, gespeichert als Unix-Sekunden (UTC)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

WIEN = ZoneInfo("Europe/Vienna")
VIERTEL = 900  # Sekunden
DT = 0.25      # Stunden


def viertel_start(ts):
    return int(ts) // VIERTEL * VIERTEL


def lokal(ts):
    return datetime.fromtimestamp(ts, WIEN)


def tag(ts):
    return lokal(ts).strftime("%Y-%m-%d")


def monat(ts):
    return lokal(ts).strftime("%Y-%m")


def uhr(ts):
    return lokal(ts).strftime("%H:%M")


def minuten(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def tagesminute(ts):
    d = lokal(ts)
    return d.hour * 60 + d.minute


def im_fenster(ts, von, bis):
    """Liegt ts im Tagesfenster von–bis? Fenster darf über Mitternacht gehen."""
    m, a, b = tagesminute(ts), minuten(von), minuten(bis)
    return a <= m < b if a <= b else (m >= a or m < b)


def tagesanfang(ts, plus_tage=0):
    d = lokal(ts).date() + timedelta(days=plus_tage)
    return int(datetime(d.year, d.month, d.day, tzinfo=WIEN).timestamp())


def naechste_uhrzeit(ts, hhmm):
    """Nächster Zeitpunkt nach ts, an dem die Uhr in Österreich hhmm zeigt."""
    h, m = divmod(minuten(hhmm), 60)
    for plus in range(3):
        d = lokal(ts).date() + timedelta(days=plus)
        kandidat = int(datetime(d.year, d.month, d.day, h, m, tzinfo=WIEN).timestamp())
        if kandidat > ts:
            return kandidat
    raise ValueError("keine passende Uhrzeit gefunden")
