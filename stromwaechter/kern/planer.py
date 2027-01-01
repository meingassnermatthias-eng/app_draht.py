"""Sucht die billigsten Zeiten für Geräte und Auto.

Kostenmodell je Viertelstunde: Zusätzlicher Verbrauch nimmt zuerst den PV-Überschuss
(kostet nur die entgangene Einspeisung), erst der Rest kommt aus dem Netz. Dazu kommt
– sobald der Leistungspreis gilt – was eine höhere Monatsspitze kostet.
"""
import math
from dataclasses import dataclass

from .zeit import DT, VIERTEL, monat

EPS = 1e-9


@dataclass
class Slot:
    start: int
    netz_ct: float             # Netzstrom brutto ct/kWh
    einspeise_ct: float        # Erlös für eingespeiste kWh
    pv_kw: float
    last_kw: float             # Haus plus bereits verplante Geräte
    geschaetzt: bool = False   # Börsenpreis noch nicht veröffentlicht

    @property
    def netto_kw(self):
        return self.last_kw - self.pv_kw

    @property
    def ueberschuss_kw(self):
        return max(0.0, -self.netto_kw)

    def kosten_ct(self, kw):
        aus_pv = min(kw, self.ueberschuss_kw)
        return DT * (aus_pv * self.einspeise_ct + (kw - aus_pv) * self.netz_ct)


class Spitze:
    """Was kostet es, wenn der Plan die Monatsspitze anhebt?

    basis: Monat -> kW, die ohnehin anfallen (gemessen oder übliche Haushaltsspitze).
    """

    def __init__(self, tarif, basis, grundspitze_kw):
        self.tarif, self.basis, self.grund = tarif, basis, grundspitze_kw

    def basis_kw(self, ts):
        return max(self.basis.get(monat(ts), 0.0), self.grund)

    def mehrkosten_ct(self, belegung):
        """belegung: Liste (Slot, zusätzliche kW)."""
        neu, alt = {}, {}
        for s, kw in belegung:
            if kw <= EPS or not self.tarif.lp_aktiv(s.start):
                continue
            m = monat(s.start)
            grund = self.basis_kw(s.start)
            alt[m] = max(alt.get(m, grund), s.netto_kw)
            neu[m] = max(neu.get(m, grund), s.netto_kw + kw)
        k = self.tarif.lp_monatskosten
        return sum((k(neu[m]) - k(alt[m])) * 100 for m in neu)


def _bewerte(belegung, spitze):
    return sum(s.kosten_ct(kw) for s, kw in belegung) + spitze.mehrkosten_ct(belegung)


def _ergebnis(belegung, kosten, kwh):
    aktiv = [(s, kw) for s, kw in belegung if kw > EPS]
    bloecke = []
    for s, kw in aktiv:
        if bloecke and bloecke[-1]["ende"] == s.start:
            b = bloecke[-1]
            b["ende"] = s.start + VIERTEL
            b["kw_max"] = max(b["kw_max"], kw)
        else:
            bloecke.append({"start": s.start, "ende": s.start + VIERTEL, "kw_max": kw})
    aus_pv = sum(min(kw, s.ueberschuss_kw) * DT for s, kw in aktiv)
    return {
        "start": aktiv[0][0].start, "ende": aktiv[-1][0].start + VIERTEL,
        "kosten_ct": kosten, "kwh": kwh, "ct_kwh": kosten / kwh if kwh else 0.0,
        "pv_anteil": aus_pv / kwh if kwh else 0.0,
        "netz_spitze_kw": max(s.netto_kw + kw for s, kw in aktiv),
        "geschaetzt": any(s.geschaetzt for s, _ in aktiv),
        "bloecke": bloecke, "belegung": [(s.start, kw) for s, kw in aktiv],
    }


# --- Geräte mit festem Programm ------------------------------------------------

def geraete_profil(kwh, dauer_min, heizt=True):
    """Leistung je Viertelstunde. Waschmaschine & Co. heizen am Anfang: 65 % der
    Energie fallen im ersten Viertel des Programms an."""
    n = max(1, math.ceil(dauer_min / 15))
    if not heizt or n < 4:
        return [kwh / DT / n] * n
    vorne = math.ceil(n / 4)
    return [kwh * 0.65 / DT / vorne] * vorne + [kwh * 0.35 / DT / (n - vorne)] * (n - vorne)


def plane_geraet(slots, profil, erlaubt, spitze):
    """Billigster Start für ein durchlaufendes Programm.

    erlaubt(start, ende) -> bool. Liefert None, wenn nichts passt.
    """
    bestes = None
    n = len(profil)
    for i in range(len(slots) - n + 1):
        stueck = slots[i:i + n]
        if stueck[-1].start - stueck[0].start != (n - 1) * VIERTEL:
            continue  # Lücke in den Daten
        if not erlaubt(stueck[0].start, stueck[-1].start + VIERTEL):
            continue
        belegung = list(zip(stueck, profil))
        kosten = _bewerte(belegung, spitze)
        if bestes is None or kosten < bestes[0] - 0.05:  # bei Gleichstand: früher
            bestes = (kosten, belegung)
    if bestes is None:
        return None
    return _ergebnis(bestes[1], bestes[0], sum(profil) * DT)


# --- Auto ----------------------------------------------------------------------

def ladestufen(phasen, ampere_max):
    """Ladeleistung je Stromstärke (ab 6 A, darunter lädt kein Auto)."""
    return [(a, round(a * 0.23 * phasen, 2)) for a in range(6, ampere_max + 1)]


def plane_auto_durchgehend(slots, kwh, stufen, spitze, max_bezug_kw=None):
    """Ein Ladefenster mit fester Ampere-Zahl – so, wie man es von Hand einstellt."""
    bestes = None
    for ampere, kw in stufen:
        n = math.ceil(kwh / (kw * DT) - EPS)
        rest = kwh - (n - 1) * kw * DT
        profil = [kw] * (n - 1) + [rest / DT]  # letzte Viertelstunde nur anteilig
        for i in range(len(slots) - n + 1):
            stueck = slots[i:i + n]
            if stueck[-1].start - stueck[0].start != (n - 1) * VIERTEL:
                continue
            if max_bezug_kw and any(s.netto_kw + kw > max_bezug_kw + EPS for s in stueck):
                continue
            belegung = list(zip(stueck, profil))
            kosten = _bewerte(belegung, spitze)
            if bestes is None or kosten < bestes[0] - 0.05:
                bestes = (kosten, belegung, ampere, kw)
    if bestes is None:
        return None
    return _ergebnis(bestes[1], bestes[0], kwh) | {"ampere": bestes[2], "kw": bestes[3]}


def _segmente(slot, kw_min, kw_max):
    """Untere konvexe Hülle der Kosten über (0, kw_min, PV-Knick, kw_max)."""
    punkte = {0.0, kw_min, kw_max}
    if kw_min < slot.ueberschuss_kw < kw_max:
        punkte.add(slot.ueberschuss_kw)
    huelle = []
    for p in sorted(punkte):
        pt = (p, slot.kosten_ct(p))
        while len(huelle) >= 2:
            (x1, y1), (x2, y2) = huelle[-2:]
            if (y2 - y1) * (pt[0] - x1) >= (pt[1] - y1) * (x2 - x1) - EPS:
                huelle.pop()
            else:
                break
        huelle.append(pt)
    return [((b[1] - a[1]) / ((b[0] - a[0]) * DT), b[0] - a[0]) for a, b in zip(huelle, huelle[1:])]


def _fuelle(teile, kwh, kw_min, neuer_block_fuer_rest):
    """Verteilt kwh auf die billigsten Segmente. -> {Slot-Nummer: kW} oder None"""
    leistung, offen = {}, kwh
    for _, i, _, kw in teile:
        if offen <= EPS:
            break
        nimm, bisher = min(kw, offen / DT), leistung.get(i, 0.0)
        if bisher + nimm < kw_min - EPS:  # darunter lädt das Auto nicht
            if not neuer_block_fuer_rest:
                continue
            nimm = kw_min - bisher
        leistung[i] = bisher + nimm
        offen -= nimm * DT
    if offen > 0.05:
        return None
    # Hat der letzte Block wegen der Mindestleistung zu viel geladen, die teuersten
    # übrigen Blöcke wieder zurücknehmen.
    for _, i, _, kw in reversed(teile):
        if offen >= -EPS:
            break
        runter = min(kw, leistung.get(i, 0.0) - kw_min, -offen / DT)
        if runter > 0:
            leistung[i] -= runter
            offen += runter * DT
    return leistung


def plane_auto_flexibel(slots, kwh, stufen, spitze, max_bezug_kw=None):
    """Mehrere Ladeblöcke mit wechselnder Leistung – für steuerbare Wallboxen.

    Für jede mögliche Spitzengrenze wird billigst aufgefüllt, dann gewinnt die Grenze
    mit den niedrigsten Gesamtkosten (Energie plus Leistungspreis).
    """
    kw_min, kw_max = stufen[0][1], stufen[-1][1]
    oben = max((s.netto_kw for s in slots), default=0) + kw_max
    grenzen = [max_bezug_kw or oben]
    if any(spitze.tarif.lp_aktiv(s.start) for s in slots):
        g = min((spitze.basis_kw(s.start) for s in slots), default=oben)
        while g < grenzen[0]:
            grenzen.append(g)
            g += 0.25
    bestes = None
    for grenze in grenzen:
        teile = []
        for i, s in enumerate(slots):
            moeglich = min(kw_max, grenze - s.netto_kw)
            if moeglich >= kw_min - EPS:
                teile += [(preis, i, k, kw) for k, (preis, kw) in
                          enumerate(_segmente(s, kw_min, moeglich))]
        teile.sort()
        # Für den Rest gibt es zwei Wege: einen neuen Block mit Mindestleistung beginnen
        # oder laufende Blöcke etwas höher stellen. Beide rechnen, der billigere gewinnt.
        for neuer_block in (True, False):
            leistung = _fuelle(teile, kwh, kw_min, neuer_block)
            if leistung is None:
                continue
            belegung = [(slots[i], leistung[i]) for i in sorted(leistung)]
            kosten = _bewerte(belegung, spitze)
            if bestes is None or kosten < bestes[0] - 0.05:
                bestes = (kosten, belegung)
    if bestes is None:
        return None
    geladen = sum(kw for _, kw in bestes[1]) * DT
    return _ergebnis(bestes[1], bestes[0], geladen) | {"kw": max(kw for _, kw in bestes[1])}


def verbuche(slots, plan):
    """Trägt den Verbrauch eines Plans in die Last ein, damit sich Geräte nicht stapeln."""
    dazu = dict(plan["belegung"])
    for s in slots:
        s.last_kw += dazu.get(s.start, 0.0)
