"""Österreichische Stromkosten je Viertelstunde, inklusive Netzentgelt-Reform 2027.

Grundlage:
  * SNE-G-V (Grundsätze, Oktober 2026) und SNE-T-V 2027, BGBl. II 381/2026 (Beträge)
  * SNAP  = Sommer-Nieder-Arbeitspreis: 1.4.–30.9., 10–16 Uhr, Netz-Arbeitspreis −20 %
  * WiNAP = Winter-Nieder-Arbeitspreis: 1.10.–31.3., 23–5 Uhr, −20 %, erstmals ab 1.10.2027
  * Leistungspreis: höchste Viertelstunde des Kalendermonats, mindestens 2 kW,
    für den Teil über 10 kW um 50 % teurer

Alle Beträge netto. Die Zahlen stammen aus Sekundärquellen und Auszügen der Verordnung
(Stand 1.1.2027). Feld "stand" sagt, wie belastbar sie sind. None = nicht bekannt,
muss von der eigenen Netzrechnung eingetragen werden.
"""
from .zeit import lokal, tag

WINAP_AB = "2027-10-01"
LP_MINDEST_KW = 2.0
LP_STUFE_KW = 10.0

# ap: Netz-Arbeitspreis ct/kWh · lp/lp_ueber10: €/kW und Monat · lp_ab: Start Leistungspreis
# ap_neu: Arbeitspreis ab dem Umstieg auf den Leistungspreis
NETZBEREICHE = {
    "burgenland": dict(name="Burgenland", ap=8.44, stand="entwurf", lp_ab="2028-01-01"),
    "graz": dict(name="Graz", ap=None, stand="fehlt", lp_ab="2028-01-01"),
    "innsbruck": dict(name="Innsbruck", ap=None, stand="fehlt", lp_ab="2028-01-01"),
    "kaernten": dict(name="Kärnten", ap=10.52, ap_neu=7.79, verlust=0.667, lp=3.51, lp_ueber10=5.27,
                     stand="beschlossen", lp_ab="2027-07-01"),
    "klagenfurt": dict(name="Klagenfurt", ap=None, ap_neu=5.68, lp=2.50, lp_ueber10=3.75,
                       stand="beschlossen", lp_ab="2027-07-01"),
    "kleinwalsertal": dict(name="Kleinwalsertal", ap=16.67, stand="entwurf", lp_ab="2028-01-01"),
    "linz": dict(name="Linz", ap=None, stand="fehlt", lp_ab="2028-01-01"),
    "niederoesterreich": dict(name="Niederösterreich", ap=7.52, verlust=0.269, stand="beschlossen",
                              lp_ab="2028-01-01"),
    "oberoesterreich": dict(name="Oberösterreich", ap=None, stand="fehlt", lp_ab="2028-01-01"),
    "salzburg": dict(name="Salzburg", ap=None, ap_neu=5.18, lp=2.10, lp_ueber10=3.15,
                     stand="beschlossen", lp_ab="2027-10-01"),
    "steiermark": dict(name="Steiermark", ap=8.31, stand="entwurf", lp_ab="2028-01-01"),
    "tirol": dict(name="Tirol", ap=6.68, stand="entwurf", lp_ab="2028-01-01"),
    "vorarlberg": dict(name="Vorarlberg", ap=4.20, stand="entwurf", lp_ab="2028-01-01"),
    "wien": dict(name="Wien", ap=None, lp=2.46, lp_ueber10=3.69, stand="entwurf", lp_ab="2028-01-01"),
}
# Platzhalter, wenn für den Netzbereich nichts bekannt ist. Wird in der App als Schätzung markiert.
ERSATZ_AP = 7.0
ERSATZ_VERLUST = 0.5
ERSATZ_LP = 2.5


def snap_aktiv(ts):
    d = lokal(ts)
    return 4 <= d.month <= 9 and 10 <= d.hour < 16


def winap_aktiv(ts):
    d = lokal(ts)
    return tag(ts) >= WINAP_AB and (d.month >= 10 or d.month <= 3) and (d.hour >= 23 or d.hour < 5)


class Tarif:
    def __init__(self, e):
        self.e = e
        self.netz = NETZBEREICHE.get(e["netzbereich"], {})
        self.lp_ab = e["lp_ab"] or self.netz.get("lp_ab") or "2028-01-01"
        self.lp_geschaetzt = e["lp_eur_kw"] is None and self.netz.get("lp") is None
        self.lp1 = e["lp_eur_kw"] if e["lp_eur_kw"] is not None else self.netz.get("lp") or ERSATZ_LP
        ueber = self.netz.get("lp_ueber10") if e["lp_eur_kw"] is None else None
        self.lp2 = ueber or self.lp1 * 1.5
        self.verlust = e["netz_verlust_ct"]
        if self.verlust is None:
            self.verlust = self.netz.get("verlust", ERSATZ_VERLUST)

    def netz_ap(self, ts):
        """Netz-Arbeitspreis netto in ct/kWh, mit SNAP/WiNAP."""
        if self.e["netz_ap_ct"] is not None:
            ap = self.e["netz_ap_ct"]
        else:
            ap = self.netz.get("ap")
            if self.lp_aktiv(ts) and self.netz.get("ap_neu") is not None:
                ap = self.netz["ap_neu"]
            if ap is None:
                ap = ERSATZ_AP
        if self.e["viertelstunden_optin"] and (snap_aktiv(ts) or winap_aktiv(ts)):
            ap *= 0.8
        return ap

    def ap_geschaetzt(self):
        return self.e["netz_ap_ct"] is None and self.netz.get("ap") is None

    def energie(self, ts, spot_ct):
        if self.e["tarifart"] == "fix":
            return self.e["fixpreis_ct"]
        return spot_ct + abs(spot_ct) * self.e["aufschlag_prozent"] / 100 + self.e["aufschlag_ct"]

    def brutto(self, ts, spot_ct):
        """Was eine zusätzliche kWh aus dem Netz wirklich kostet, in ct inkl. aller Abgaben."""
        basis = self.energie(ts, spot_ct) + self.netz_ap(ts) + self.verlust
        basis += basis * self.e["gebrauchsabgabe_prozent"] / 100
        return (basis + self.e["elektrizitaetsabgabe_ct"] + self.e["foerderbeitrag_ct"]) * 1.2

    # --- Leistungspreis -------------------------------------------------------
    def lp_aktiv(self, ts):
        return tag(ts) >= self.lp_ab

    def lp_monatskosten(self, spitze_kw):
        """Brutto-Kosten in € für einen Monat mit dieser höchsten Viertelstunde."""
        kw = max(spitze_kw, LP_MINDEST_KW)
        netto = self.lp1 * min(kw, LP_STUFE_KW) + self.lp2 * max(0.0, kw - LP_STUFE_KW)
        return netto * 1.2
